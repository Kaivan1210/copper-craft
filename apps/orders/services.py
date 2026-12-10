import uuid

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.notifications import send_order_status_email
from apps.inventory.models import StockItem, StockMovement
from apps.orders.models import Order, OrderStatusHistory, Shipment, ShippingSettings
from apps.payments.models import PaymentTransaction, RefundRecord


@transaction.atomic
def deduct_order_stock(order: Order, actor=None, reason: str = "Order payment confirmed") -> bool:
    """
    Idempotently convert reserved stock into sold stock for a confirmed order.
    Returns True if stock was deducted now, False if already deducted.
    """
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.stock_deducted:
        return False

    for item in order.items.select_related("product"):
        stock_item = (
            StockItem.objects.select_for_update()
            .filter(product=item.product)
            .first()
        )
        if stock_item:
            release_qty = min(stock_item.reserved_quantity, item.quantity)
            stock_item.reserved_quantity -= release_qty
            stock_item.quantity_on_hand = max(
                stock_item.quantity_on_hand - item.quantity, 0
            )
            stock_item.save(
                update_fields=["reserved_quantity", "quantity_on_hand", "updated_at"]
            )
            stock_item.sync_product_stock()
            StockMovement.objects.create(
                stock_item=stock_item,
                movement_type=StockMovement.MovementType.SOLD,
                quantity_delta=-item.quantity,
                reason=reason,
                related_order=order,
                reference=order.order_number,
                performed_by=actor or order.user,
            )

    order.stock_deducted = True
    order.save(update_fields=["stock_deducted", "updated_at"])
    return True


@transaction.atomic
def restore_order_stock(order: Order, actor=None, reason: str = "Order cancelled/refunded") -> bool:
    """
    Idempotently restore on-hand stock (if already deducted) or release reservation
    (if unpaid) when an order is cancelled or refunded.
    """
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.stock_restored:
        return False

    for item in order.items.select_related("product"):
        stock_item = (
            StockItem.objects.select_for_update()
            .filter(product=item.product)
            .first()
        )
        if not stock_item:
            continue

        if order.stock_deducted:
            stock_item.quantity_on_hand += item.quantity
            stock_item.save(update_fields=["quantity_on_hand", "updated_at"])
            delta = item.quantity
            move_reason = f"Restored stock: {reason}"
        else:
            release_qty = min(stock_item.reserved_quantity, item.quantity)
            stock_item.reserved_quantity -= release_qty
            stock_item.save(update_fields=["reserved_quantity", "updated_at"])
            delta = release_qty
            move_reason = f"Released reservation: {reason}"

        stock_item.sync_product_stock()
        if delta > 0:
            StockMovement.objects.create(
                stock_item=stock_item,
                movement_type=StockMovement.MovementType.RELEASED,
                quantity_delta=delta,
                reason=move_reason,
                related_order=order,
                reference=order.order_number,
                performed_by=actor or order.user,
            )

    order.stock_restored = True
    order.save(update_fields=["stock_restored", "updated_at"])
    return True


def _ensure_refund_record(order: Order, target_status: str, reason: str) -> None:
    """Create or update RefundRecord when an order with succeeded payment enters refund stages."""
    succeeded_txn = order.payments.filter(status=PaymentTransaction.Status.SUCCEEDED).first()
    if not succeeded_txn:
        return

    refund = succeeded_txn.refunds.first()
    if not refund:
        refund = RefundRecord.objects.create(
            transaction=succeeded_txn,
            refund_reference=f"RF-{uuid.uuid4().hex[:10].upper()}",
            amount=order.total_amount,
            reason=reason or "Order cancellation/refund",
            status=(
                RefundRecord.Status.COMPLETED
                if target_status == Order.Status.REFUNDED
                else RefundRecord.Status.PENDING
            ),
        )
    elif target_status == Order.Status.REFUNDED and refund.status != RefundRecord.Status.COMPLETED:
        refund.status = RefundRecord.Status.COMPLETED
        refund.save(update_fields=["status", "updated_at"])

    if target_status == Order.Status.REFUNDED:
        succeeded_txn.status = PaymentTransaction.Status.REFUNDED
        succeeded_txn.save(update_fields=["status", "updated_at"])


@transaction.atomic
def transition_order_status(
    order: Order,
    new_status: str,
    actor=None,
    note: str = "",
    notify: bool = True,
) -> Order:
    """
    Validate and apply an order status transition atomically, enforcing
    ALLOWED_TRANSITIONS, stock deduction/restoration, refund tracking, and email alerts.
    """
    order = Order.objects.select_for_update().get(pk=order.pk)
    if new_status == order.status:
        return order

    if not order.can_transition_to(new_status):
        raise ValidationError(
            f"Invalid status transition from '{order.get_status_display()}' to '{dict(Order.Status.choices).get(new_status, new_status)}'."
        )

    order.status = new_status
    update_fields = ["status", "updated_at"]

    if new_status == Order.Status.CANCELLED and not order.cancelled_at:
        order.cancelled_at = timezone.now()
        update_fields.append("cancelled_at")
    if new_status == Order.Status.REFUNDED and not order.refunded_at:
        order.refunded_at = timezone.now()
        update_fields.append("refunded_at")

    order.save(update_fields=update_fields)

    OrderStatusHistory.objects.create(
        order=order,
        status=new_status,
        note=note or f"Status updated to {order.get_status_display()}.",
        changed_by=actor,
    )

    if new_status == Order.Status.PAID:
        deduct_order_stock(order, actor=actor)
        shipping_settings = ShippingSettings.objects.filter(is_active=True).first()
        Shipment.objects.get_or_create(
            order=order,
            defaults={
                "status": Shipment.Status.PENDING,
                "carrier_name": (
                    shipping_settings.carrier_name
                    if shipping_settings
                    else "Standard Carrier"
                ),
            },
        )
    elif new_status in {Order.Status.CANCELLED, Order.Status.REFUND_PENDING, Order.Status.REFUNDED}:
        restore_order_stock(order, actor=actor, reason=note or order.get_status_display())
        if new_status in {Order.Status.REFUND_PENDING, Order.Status.REFUNDED}:
            _ensure_refund_record(order, new_status, note)
        if new_status == Order.Status.CANCELLED:
            Shipment.objects.filter(order=order).update(status=Shipment.Status.CANCELLED)

    if notify and new_status in {
        Order.Status.PROCESSING,
        Order.Status.PACKED,
        Order.Status.SHIPPED,
        Order.Status.DELIVERED,
        Order.Status.CANCELLED,
        Order.Status.REFUND_PENDING,
        Order.Status.REFUNDED,
    }:
        send_order_status_email(order)

    return order
