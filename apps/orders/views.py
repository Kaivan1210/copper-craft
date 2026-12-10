import uuid
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import UserAddress
from apps.cart.models import Cart, Coupon, CouponUsage
from apps.cart.services import get_or_create_cart, reconcile_cart, validate_coupon_for_cart
from apps.core.notifications import send_order_confirmation_email
from apps.inventory.models import StockItem, StockMovement
from apps.orders.forms import CheckoutOrderForm
from apps.orders.models import Order, OrderItem, OrderStatusHistory, Shipment
from apps.orders.services import transition_order_status
from apps.payments.services import is_razorpay_configured
from apps.payments.upi_services import get_active_payment_settings, get_or_create_upi_payment


@login_required
def order_list(request):
    """List orders belonging to the authenticated customer."""
    orders = (
        Order.objects.filter(user=request.user)
        .select_related("shipment")
        .prefetch_related("items")
    )
    return render(request, "orders/order_list.html", {"orders": orders})


@login_required
def order_detail(request, order_number):
    """Display detail for a single customer order including shipment tracking."""
    order = get_object_or_404(
        Order.objects.select_related("shipment").prefetch_related(
            "items", "status_history", "payments"
        ),
        order_number=order_number,
        user=request.user,
    )
    return render(request, "orders/order_detail.html", {"order": order})


@login_required
@transaction.atomic
def checkout_view(request):
    """
    Authenticated checkout with saved address selection/creation,
    idempotency protection against duplicate clicks, live stock/coupon checks,
    and server-side pricing.
    """
    if request.method == "POST":
        submitted_key = (request.POST.get("idempotency_key") or "").strip()
        if submitted_key:
            existing_order = Order.objects.filter(
                user=request.user, idempotency_key=submitted_key
            ).first()
            if existing_order:
                if existing_order.upi_payments.exists():
                    return redirect(
                        "payments:upi_payment", order_number=existing_order.order_number
                    )
                return redirect(
                    "payments:payment_checkout", order_number=existing_order.order_number
                )

    payment_settings = get_active_payment_settings()
    upi_qr_enabled = bool(payment_settings and payment_settings.enable_qr_payment)
    razorpay_enabled = is_razorpay_configured()

    cart = get_or_create_cart(request)
    cart = Cart.objects.select_for_update().get(pk=cart.pk)
    summary = reconcile_cart(cart, user=request.user)
    for warning in summary["warnings"]:
        messages.warning(request, warning)

    cart_items = summary["items"]
    if not cart_items:
        messages.warning(request, "Your cart is empty. Add copper products before checkout.")
        return redirect("products:product_list")

    saved_addresses = list(request.user.addresses.all())
    default_address = next((a for a in saved_addresses if a.is_default), None)

    initial = {
        "email": request.user.email,
        "shipping_full_name": request.user.get_full_name() or request.user.username,
        "shipping_phone": request.user.phone_number,
    }

    if request.method == "POST":
        selected_address_id = request.POST.get("selected_address", "new")
        chosen_address = None
        if selected_address_id and selected_address_id != "new":
            chosen_address = get_object_or_404(
                UserAddress, pk=selected_address_id, user=request.user
            )

        if chosen_address is not None:
            post_data = {
                "email": request.user.email,
                "shipping_full_name": chosen_address.full_name,
                "shipping_phone": chosen_address.phone_number,
                "shipping_address_line1": chosen_address.address_line1,
                "shipping_address_line2": chosen_address.address_line2,
                "shipping_city": chosen_address.city,
                "shipping_state": chosen_address.state,
                "shipping_postal_code": chosen_address.postal_code,
                "shipping_country": chosen_address.country,
                "notes": request.POST.get("notes", ""),
            }
            form = CheckoutOrderForm(post_data)
        else:
            form = CheckoutOrderForm(request.POST)

        if form.is_valid():
            locked_stocks = {}
            for item in cart_items:
                product = item.product
                if not product.is_active or product.status != product.Status.ACTIVE:
                    messages.error(
                        request,
                        f"{product.name} is currently unavailable for purchase.",
                    )
                    return redirect("cart:cart_detail")

                stock_item = (
                    StockItem.objects.select_for_update()
                    .filter(product=product)
                    .first()
                )
                available = stock_item.available_quantity if stock_item else product.stock_quantity
                allow_backorder = stock_item.allow_backorder if stock_item else False
                if not allow_backorder and item.quantity > available:
                    messages.error(
                        request,
                        f"Insufficient stock for {product.name} (only {available} available).",
                    )
                    return redirect("cart:cart_detail")
                if stock_item:
                    locked_stocks[product.pk] = stock_item

            order = form.save(commit=False)
            order.user = request.user
            order.status = Order.Status.PENDING
            if submitted_key:
                order.idempotency_key = submitted_key

            subtotal = summary["subtotal"]
            discount_amount = Decimal("0.00")
            locked_coupon = None

            if cart.applied_coupon_id:
                locked_coupon = (
                    Coupon.objects.select_for_update()
                    .filter(pk=cart.applied_coupon_id)
                    .first()
                )
                if locked_coupon:
                    try:
                        locked_coupon, discount_amount = validate_coupon_for_cart(
                            locked_coupon.code,
                            subtotal,
                            user=request.user,
                            email=order.email,
                        )
                    except ValidationError as exc:
                        cart.applied_coupon = None
                        cart.save(update_fields=["applied_coupon", "updated_at"])
                        messages.error(request, f"Coupon error: {exc.message}")
                        return redirect("cart:cart_detail")

            discounted_subtotal = max(subtotal - discount_amount, Decimal("0.00"))
            tax_amount = summary["tax_amount"]
            shipping_settings = summary["shipping_settings"]
            threshold = summary["free_shipping_threshold"]
            standard_rate = (
                shipping_settings.standard_rate if shipping_settings else Decimal("9.00")
            )
            shipping_cost = (
                Decimal("0.00")
                if (threshold and threshold > 0 and discounted_subtotal >= threshold)
                else standard_rate
            )

            order.subtotal = subtotal
            order.coupon = locked_coupon
            order.coupon_code = locked_coupon.code if locked_coupon else ""
            order.discount_amount = discount_amount
            order.shipping_cost = shipping_cost
            order.tax_amount = tax_amount
            order.total_amount = (discounted_subtotal + tax_amount + shipping_cost).quantize(
                Decimal("0.01")
            )
            order.save()

            if chosen_address is None and form.cleaned_data.get("save_address"):
                UserAddress.objects.create(
                    user=request.user,
                    label="Checkout Address",
                    full_name=order.shipping_full_name,
                    phone_number=order.shipping_phone,
                    address_line1=order.shipping_address_line1,
                    address_line2=order.shipping_address_line2,
                    city=order.shipping_city,
                    state=order.shipping_state,
                    postal_code=order.shipping_postal_code,
                    country=order.shipping_country,
                )

            for item in cart_items:
                live_price = item.product.price
                line_total = (live_price * item.quantity).quantize(Decimal("0.01"))
                item_tax = Decimal("0.00")
                if item.product.is_taxable and item.product.tax_rate > 0:
                    item_tax = (
                        line_total * item.product.tax_rate / Decimal("100.00")
                    ).quantize(Decimal("0.01"))

                OrderItem.objects.create(
                    order=order,
                    product=item.product,
                    product_name=item.product.name,
                    product_sku=item.product.sku,
                    quantity=item.quantity,
                    unit_price=live_price,
                    tax_amount=item_tax,
                    line_total=line_total,
                )
                stock_item = locked_stocks.get(item.product.pk)
                if stock_item:
                    stock_item.reserved_quantity += item.quantity
                    stock_item.save(update_fields=["reserved_quantity", "updated_at"])
                    stock_item.sync_product_stock()
                    StockMovement.objects.create(
                        stock_item=stock_item,
                        movement_type=StockMovement.MovementType.RESERVED,
                        quantity_delta=-item.quantity,
                        reason="Reserved at order checkout",
                        related_order=order,
                        reference=order.order_number,
                        performed_by=request.user,
                    )

            if locked_coupon:
                Coupon.objects.filter(pk=locked_coupon.pk).update(
                    times_used=F("times_used") + 1
                )
                CouponUsage.objects.create(
                    coupon=locked_coupon,
                    user=request.user,
                    email=order.email,
                    order=order,
                    discount_amount=discount_amount,
                )

            Shipment.objects.create(
                order=order,
                status=Shipment.Status.PENDING,
                carrier_name=(
                    shipping_settings.carrier_name
                    if shipping_settings
                    else "Standard Carrier"
                ),
            )

            OrderStatusHistory.objects.create(
                order=order,
                status=Order.Status.PENDING,
                note="Order created; awaiting payment verification.",
                changed_by=request.user,
            )

            cart.is_active = False
            cart.save(update_fields=["is_active", "updated_at"])

            request.session.pop("checkout_idempotency_key", None)
            send_order_confirmation_email(order)
            messages.info(
                request,
                f"Order {order.order_number} created. Complete payment securely below.",
            )
            payment_option = request.POST.get("payment_option", "")
            if upi_qr_enabled and payment_option != "razorpay":
                get_or_create_upi_payment(order, payment_settings)
                return redirect("payments:upi_payment", order_number=order.order_number)
            return redirect("payments:payment_checkout", order_number=order.order_number)

        messages.error(request, "Please review the delivery address fields and try again.")
    else:
        form = CheckoutOrderForm(initial=initial)

    idempotency_key = request.session.get("checkout_idempotency_key")
    if not idempotency_key or request.method == "GET":
        idempotency_key = uuid.uuid4().hex
        request.session["checkout_idempotency_key"] = idempotency_key

    return render(
        request,
        "orders/checkout.html",
        {
            "form": form,
            "cart": cart,
            "summary": summary,
            "items": cart_items,
            "saved_addresses": saved_addresses,
            "default_address": default_address,
            "idempotency_key": idempotency_key,
            "payment_settings": payment_settings,
            "upi_qr_enabled": upi_qr_enabled,
            "razorpay_enabled": razorpay_enabled,
        },
    )


@login_required
def order_invoice(request, order_number):
    """Render a printable order invoice/receipt for the owner or authorized staff."""
    order = get_object_or_404(
        Order.objects.select_related("shipment").prefetch_related("items", "payments"),
        order_number=order_number,
    )
    if order.user != request.user and not request.user.is_staff:
        raise PermissionDenied("You do not have permission to view this invoice.")

    latest_payment = order.payments.first()
    return render(
        request,
        "orders/order_invoice.html",
        {"order": order, "payment": latest_payment},
    )


@login_required
@require_POST
def order_cancel(request, order_number):
    """Allow customers to cancel eligible orders before packing/shipping."""
    order = get_object_or_404(Order, order_number=order_number, user=request.user)
    if not order.can_customer_cancel:
        messages.error(
            request,
            f"Order {order.order_number} ({order.get_status_display()}) can no longer be cancelled online.",
        )
        return redirect("orders:order_detail", order_number=order.order_number)

    target_status = (
        Order.Status.REFUND_PENDING
        if order.status in {Order.Status.PAID, Order.Status.PROCESSING}
        else Order.Status.CANCELLED
    )
    reason = (request.POST.get("reason") or "Cancelled by customer").strip()
    transition_order_status(
        order,
        target_status,
        actor=request.user,
        note=reason,
        notify=True,
    )
    messages.info(
        request,
        f"Order {order.order_number} updated to {dict(Order.Status.choices)[target_status]}.",
    )
    return redirect("orders:order_detail", order_number=order.order_number)
