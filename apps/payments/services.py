import hashlib
import hmac
from decimal import Decimal

try:
    import razorpay
except ImportError:
    razorpay = None
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.notifications import send_payment_result_email
from apps.orders.models import Order, OrderStatusHistory
from apps.orders.services import transition_order_status
from apps.payments.models import PaymentTransaction, PaymentWebhookEvent


class PaymentConfigurationError(Exception):
    """Raised when Razorpay API or webhook credentials are missing."""


class PaymentVerificationError(Exception):
    """Raised when a payment signature, amount, or status fails server verification."""


def is_razorpay_configured() -> bool:
    return bool(
        getattr(settings, "RAZORPAY_KEY_ID", "")
        and getattr(settings, "RAZORPAY_KEY_SECRET", "")
    )


def get_razorpay_client():
    """Return an official Razorpay SDK client configured from environment variables."""
    if razorpay is None:
        raise PaymentConfigurationError(
            "Razorpay SDK dependency is missing (install setuptools<81 for pkg_resources support)."
        )
    key_id = getattr(settings, "RAZORPAY_KEY_ID", "")
    key_secret = getattr(settings, "RAZORPAY_KEY_SECRET", "")
    if not key_id or not key_secret:
        raise PaymentConfigurationError(
            "Razorpay API credentials (RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET) are not configured."
        )
    return razorpay.Client(auth=(key_id, key_secret))


def amount_to_subunits(amount: Decimal) -> int:
    """Convert decimal currency amount to integer smallest unit (e.g., paise/cents)."""
    return int((amount * Decimal("100")).quantize(Decimal("1")))


def _sanitize_payment_payload(payload: dict) -> dict:
    """Persist only safe gateway metadata; never store card numbers, CVV, or secrets."""
    allowed_keys = ("id", "order_id", "status", "method", "currency", "amount", "error_description")
    return {k: payload[k] for k in allowed_keys if k in payload}


def create_razorpay_order(order: Order) -> PaymentTransaction:
    """Create (or reuse) a server-side Razorpay order for an unpaid Order."""
    existing = (
        order.payments.filter(
            provider="razorpay",
            status__in=[
                PaymentTransaction.Status.INITIATED,
                PaymentTransaction.Status.PENDING,
            ],
            amount=order.total_amount,
        )
        .exclude(provider_order_id="")
        .first()
    )
    if existing:
        return existing

    client = get_razorpay_client()
    currency = getattr(settings, "RAZORPAY_CURRENCY", "INR") or "INR"
    amount_subunits = amount_to_subunits(order.total_amount)

    rp_order = client.order.create(
        {
            "amount": amount_subunits,
            "currency": currency,
            "receipt": order.order_number,
            "notes": {"order_number": order.order_number},
        }
    )

    return PaymentTransaction.objects.create(
        order=order,
        provider="razorpay",
        provider_order_id=rp_order["id"],
        amount=order.total_amount,
        currency=currency,
        status=PaymentTransaction.Status.INITIATED,
        raw_payload={"razorpay_order_id": rp_order["id"], "status": rp_order.get("status", "")},
    )


def verify_razorpay_signature(
    razorpay_order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
) -> bool:
    """Verify Razorpay Checkout HMAC-SHA256 signature on the server."""
    key_secret = getattr(settings, "RAZORPAY_KEY_SECRET", "")
    if not key_secret or not razorpay_order_id or not razorpay_payment_id or not razorpay_signature:
        return False

    message = f"{razorpay_order_id}|{razorpay_payment_id}".encode("utf-8")
    expected = hmac.new(
        key_secret.encode("utf-8"), message, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, razorpay_signature)


def verify_webhook_signature(raw_body: bytes, signature_header: str) -> bool:
    """Verify Razorpay webhook HMAC-SHA256 signature using RAZORPAY_WEBHOOK_SECRET."""
    webhook_secret = getattr(settings, "RAZORPAY_WEBHOOK_SECRET", "")
    if not webhook_secret or not signature_header:
        return False

    expected = hmac.new(
        webhook_secret.encode("utf-8"), raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header)


@transaction.atomic
def mark_order_paid(
    order: Order,
    txn: PaymentTransaction,
    payment_data: dict,
    signature: str = "",
) -> PaymentTransaction:
    """
    Idempotently transition PaymentTransaction -> SUCCEEDED and Order -> PAID,
    finalize reserved stock into SOLD movements, and ensure Shipment record exists.
    """
    order = Order.objects.select_for_update().get(pk=order.pk)
    txn = PaymentTransaction.objects.select_for_update().get(pk=txn.pk)

    if txn.status == PaymentTransaction.Status.SUCCEEDED and order.status == Order.Status.PAID:
        return txn

    txn.provider_payment_id = payment_data.get("id", txn.provider_payment_id)
    if signature:
        txn.provider_signature = signature
    txn.status = PaymentTransaction.Status.SUCCEEDED
    txn.paid_at = timezone.now()
    txn.raw_payload = _sanitize_payment_payload(payment_data)
    txn.save()

    if order.status == Order.Status.PENDING:
        transition_order_status(
            order,
            Order.Status.PAID,
            actor=order.user,
            note=f"Payment verified ({txn.provider_payment_id}).",
            notify=False,
        )
        send_payment_result_email(order, succeeded=True)

    return txn


@transaction.atomic
def mark_payment_failed_or_cancelled(
    order: Order,
    txn: PaymentTransaction,
    status: str,
    reason: str = "",
) -> PaymentTransaction:
    """Record a failed or cancelled payment attempt without marking the order paid."""
    txn = PaymentTransaction.objects.select_for_update().get(pk=txn.pk)
    if txn.status == PaymentTransaction.Status.SUCCEEDED:
        return txn

    txn.status = status
    txn.failure_reason = reason[:255]
    txn.save(update_fields=["status", "failure_reason", "updated_at"])

    OrderStatusHistory.objects.create(
        order=order,
        status=order.status,
        note=f"Payment {status}: {reason or 'Customer cancelled or gateway declined.'}",
        changed_by=order.user,
    )
    if status == PaymentTransaction.Status.FAILED:
        send_payment_result_email(order, succeeded=False, reason=reason)
    return txn


def verify_and_finalize_payment(
    order: Order,
    razorpay_order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
) -> PaymentTransaction:
    """
    Verify Razorpay signature AND fetch live payment status from Razorpay API
    before updating order status.
    """
    txn = order.payments.filter(
        provider="razorpay", provider_order_id=razorpay_order_id
    ).first()
    if not txn:
        raise PaymentVerificationError("No matching Razorpay order transaction found.")

    if not verify_razorpay_signature(
        razorpay_order_id, razorpay_payment_id, razorpay_signature
    ):
        mark_payment_failed_or_cancelled(
            order, txn, PaymentTransaction.Status.FAILED, "Invalid payment signature."
        )
        raise PaymentVerificationError("Payment signature verification failed.")

    client = get_razorpay_client()
    payment_data = client.payment.fetch(razorpay_payment_id)

    expected_subunits = amount_to_subunits(order.total_amount)
    if payment_data.get("order_id") != razorpay_order_id:
        raise PaymentVerificationError("Razorpay order mismatch.")
    if int(payment_data.get("amount", 0)) != expected_subunits:
        raise PaymentVerificationError("Payment amount mismatch.")

    rp_status = payment_data.get("status", "").lower()
    if rp_status == "captured":
        return mark_order_paid(order, txn, payment_data, signature=razorpay_signature)
    if rp_status == "authorized":
        txn.provider_payment_id = razorpay_payment_id
        txn.provider_signature = razorpay_signature
        txn.status = PaymentTransaction.Status.AUTHORIZED
        txn.raw_payload = _sanitize_payment_payload(payment_data)
        txn.save()
        return txn
    if rp_status in {"created"}:
        txn.provider_payment_id = razorpay_payment_id
        txn.status = PaymentTransaction.Status.PENDING
        txn.raw_payload = _sanitize_payment_payload(payment_data)
        txn.save()
        return txn

    reason = payment_data.get("error_description") or f"Gateway status: {rp_status}"
    mark_payment_failed_or_cancelled(order, txn, PaymentTransaction.Status.FAILED, reason)
    raise PaymentVerificationError(reason)


@transaction.atomic
def process_razorpay_webhook(event_id: str, payload: dict) -> bool:
    """
    Idempotently process a verified Razorpay webhook payload.
    Returns True if processed now, False if duplicate event_id already processed.
    """
    event_type = payload.get("event", "")
    payment_entity = (
        payload.get("payload", {}).get("payment", {}).get("entity", {})
    )
    order_entity = (
        payload.get("payload", {}).get("order", {}).get("entity", {})
    )
    rp_order_id = payment_entity.get("order_id") or order_entity.get("id") or ""
    rp_payment_id = payment_entity.get("id") or ""

    webhook_record, created = PaymentWebhookEvent.objects.select_for_update().get_or_create(
        event_id=event_id,
        defaults={
            "event_type": event_type,
            "provider_order_id": rp_order_id,
            "provider_payment_id": rp_payment_id,
            "payload_summary": _sanitize_payment_payload(payment_entity),
        },
    )
    if not created and webhook_record.processed_successfully:
        return False

    txn = PaymentTransaction.objects.filter(
        provider="razorpay", provider_order_id=rp_order_id
    ).select_related("order").first()

    if txn:
        if event_type in {"payment.captured", "order.paid"}:
            expected_subunits = amount_to_subunits(txn.order.total_amount)
            paid_subunits = int(
                payment_entity.get("amount") or order_entity.get("amount_paid") or 0
            )
            if paid_subunits == expected_subunits:
                mark_order_paid(txn.order, txn, payment_entity or order_entity)
        elif event_type == "payment.failed":
            reason = payment_entity.get("error_description") or "Payment failed via webhook."
            mark_payment_failed_or_cancelled(
                txn.order, txn, PaymentTransaction.Status.FAILED, reason
            )

    webhook_record.processed_successfully = True
    webhook_record.save(update_fields=["processed_successfully", "updated_at"])
    return True
