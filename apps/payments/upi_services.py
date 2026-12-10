from urllib.parse import quote, urlencode

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import SiteSettings
from apps.core.notifications import send_payment_result_email
from apps.orders.models import Order
from apps.orders.services import transition_order_status
from apps.payments.models import (
    Payment,
    PaymentScreenshot,
    PaymentSettings,
    PaymentVerification,
)


def get_active_payment_settings() -> PaymentSettings | None:
    """Return the active admin-configured UPI & WhatsApp payment settings."""
    return PaymentSettings.objects.filter(is_active=True).first()


def get_or_create_upi_payment(
    order: Order,
    payment_settings: PaymentSettings | None = None,
    payment_method: str = "UPI / QR",
) -> Payment:
    """Retrieve or create a pending Payment record for an order."""
    existing = order.upi_payments.first()
    if existing:
        return existing

    site_settings = SiteSettings.objects.filter(is_active=True).first()
    currency = site_settings.currency_code if site_settings else "INR"
    return Payment.objects.create(
        order=order,
        payment_method=payment_method,
        upi_id_used=payment_settings.upi_id if payment_settings else "",
        amount=order.total_amount,
        currency=currency,
        status=Payment.Status.PAYMENT_PENDING,
    )


def build_upi_deep_link(payment_settings: PaymentSettings | None, order: Order) -> str:
    """Build a standards-compliant UPI deep link using admin UPI ID and exact order amount."""
    if not payment_settings or not payment_settings.upi_id:
        return ""
    params = urlencode(
        {
            "pa": payment_settings.upi_id,
            "pn": payment_settings.merchant_name,
            "am": f"{order.total_amount:.2f}",
            "cu": "INR",
            "tn": f"Order {order.order_number}",
        }
    )
    return f"upi://pay?{params}"


def build_whatsapp_message(
    order: Order,
    payment: Payment | None = None,
    currency_symbol: str = "₹",
    utr_override: str | None = None,
) -> str:
    """Build dynamic WhatsApp payment confirmation text using actual order details."""
    items = list(order.items.all())
    if len(items) == 1:
        product_line = f"Product: {items[0].product_name}\nQuantity: {items[0].quantity}"
    elif items:
        joined = ", ".join(f"{i.product_name} (x{i.quantity})" for i in items)
        total_qty = sum(i.quantity for i in items)
        product_line = f"Products: {joined}\nTotal Quantity: {total_qty}"
    else:
        product_line = "Products: Order items"

    utr_val = (
        utr_override
        if utr_override is not None
        else (payment.utr_reference if payment and payment.utr_reference else "[Enter UTR / Transaction ID]")
    )
    method_label = payment.payment_method if payment else "UPI / Google Pay"
    site_settings = SiteSettings.objects.filter(is_active=True).first()
    brand_name = site_settings.site_name if site_settings else "Copper Craft"
    symbol = site_settings.currency_symbol if site_settings else currency_symbol

    return (
        f"Hello {brand_name} Team!\n\n"
        f"I have completed my UPI payment.\n\n"
        f"Order Details:\n"
        f"Order ID: {order.order_number}\n"
        f"Customer Name: {order.shipping_full_name}\n"
        f"{product_line}\n"
        f"Total Amount: {symbol}{order.total_amount:.2f}\n"
        f"Payment Method: {method_label}\n\n"
        f"UPI Transaction Reference / UTR: {utr_val}\n\n"
        f"Please verify my payment and confirm my order.\n\n"
        f"Thank you!"
    )


def build_whatsapp_url(
    payment_settings: PaymentSettings | None,
    order: Order,
    payment: Payment | None = None,
    utr_override: str | None = None,
) -> str:
    """Return official WhatsApp click-to-chat URL with URL-encoded message."""
    if not payment_settings or not payment_settings.whatsapp_digits:
        return ""
    text = build_whatsapp_message(order, payment=payment, utr_override=utr_override)
    return f"https://wa.me/{payment_settings.whatsapp_digits}?text={quote(text)}"


@transaction.atomic
def submit_customer_upi_confirmation(
    payment: Payment,
    user,
    payment_method: str,
    utr_reference: str,
    screenshot_file=None,
) -> Payment:
    """
    Record customer-submitted UTR and optional screenshot.
    NEVER marks payment as verified or order as paid—awaits independent staff verification.
    """
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if not payment.can_submit_confirmation:
        raise ValidationError(
            "Payment confirmation can no longer be modified in the current status."
        )

    previous_status = payment.status
    payment.payment_method = payment_method
    payment.utr_reference = utr_reference.strip().upper()
    payment.status = Payment.Status.CONFIRMATION_SUBMITTED
    payment.rejection_reason = ""
    payment.submitted_at = timezone.now()
    payment.save()

    if screenshot_file is not None:
        PaymentScreenshot.objects.create(
            payment=payment,
            image=screenshot_file,
            uploaded_by=user if user and user.is_authenticated else None,
            original_filename=getattr(screenshot_file, "name", "")[:180],
        )

    PaymentVerification.objects.create(
        payment=payment,
        previous_status=previous_status,
        new_status=Payment.Status.CONFIRMATION_SUBMITTED,
        verified_by=user if user and user.is_authenticated else None,
        bank_reference_checked=payment.utr_reference,
        internal_notes="Customer submitted UTR / screenshot confirmation.",
    )
    return payment


@transaction.atomic
def staff_verify_payment(
    payment: Payment,
    staff_user,
    decision: str,
    bank_reference_checked: str = "",
    rejection_reason: str = "",
    internal_notes: str = "",
) -> Payment:
    """
    Staff-only payment verification workflow with immutable audit logging.
    """
    payment = Payment.objects.select_for_update().select_related("order").get(pk=payment.pk)
    order = Order.objects.select_for_update().get(pk=payment.order_id)
    previous_status = payment.status

    if decision == "under_verification":
        payment.status = Payment.Status.UNDER_VERIFICATION
        payment.save(update_fields=["status", "updated_at"])

    elif decision == "approve":
        if previous_status == Payment.Status.PAYMENT_VERIFIED:
            return payment
        payment.status = Payment.Status.PAYMENT_VERIFIED
        payment.verified_at = timezone.now()
        payment.rejection_reason = ""
        payment.save(update_fields=["status", "verified_at", "rejection_reason", "updated_at"])

        if order.status == Order.Status.PENDING:
            transition_order_status(
                order,
                Order.Status.PAID,
                actor=staff_user,
                note=f"UPI payment verified by {staff_user.username} (Ref: {bank_reference_checked or payment.utr_reference}).",
                notify=False,
            )
            send_payment_result_email(order, succeeded=True)

    elif decision == "reject":
        if not rejection_reason.strip():
            raise ValidationError("Please provide a rejection reason for the customer.")
        payment.status = Payment.Status.PAYMENT_REJECTED
        payment.rejection_reason = rejection_reason.strip()[:255]
        payment.save(update_fields=["status", "rejection_reason", "updated_at"])
        send_payment_result_email(order, succeeded=False, reason=payment.rejection_reason)

    elif decision == "refund_pending":
        payment.status = Payment.Status.REFUND_PENDING
        payment.save(update_fields=["status", "updated_at"])
        if order.can_transition_to(Order.Status.REFUND_PENDING):
            transition_order_status(
                order,
                Order.Status.REFUND_PENDING,
                actor=staff_user,
                note=internal_notes or "Marked refund pending by staff.",
            )

    elif decision == "refunded":
        payment.status = Payment.Status.REFUNDED
        payment.save(update_fields=["status", "updated_at"])
        if order.can_transition_to(Order.Status.REFUNDED):
            transition_order_status(
                order,
                Order.Status.REFUNDED,
                actor=staff_user,
                note=internal_notes or "Refund completed by staff.",
            )
    else:
        raise ValidationError("Invalid payment verification action.")

    PaymentVerification.objects.create(
        payment=payment,
        previous_status=previous_status,
        new_status=payment.status,
        verified_by=staff_user,
        bank_reference_checked=bank_reference_checked.strip()[:120],
        rejection_reason=rejection_reason.strip()[:255],
        internal_notes=internal_notes.strip(),
    )
    return payment
