import re
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models

from apps.core.models import TimeStampedModel
from apps.products.validators import (
    safe_payment_screenshot_path,
    safe_qr_image_path,
    validate_product_image,
)

UPI_ID_VALIDATOR = RegexValidator(
    regex=r"^[a-zA-Z0-9.\-_]{2,}@[a-zA-Z0-9.\-]{2,}$",
    message="Enter a valid UPI ID (e.g., coppercraft@upi or merchant@okaxis).",
)

WHATSAPP_NUMBER_VALIDATOR = RegexValidator(
    regex=r"^\+?[1-9]\d{7,14}$",
    message="Enter a WhatsApp number with country code (e.g., +919876543210).",
)


def generate_transaction_ref() -> str:
    return f"TXN-{uuid.uuid4().hex[:12].upper()}"


def generate_upi_payment_ref() -> str:
    return f"UPI-{uuid.uuid4().hex[:12].upper()}"


class PaymentSettings(TimeStampedModel):
    """Admin-managed UPI QR code, merchant VPA, and WhatsApp Business settings."""

    merchant_name = models.CharField(max_length=120)
    upi_id = models.CharField(max_length=120, validators=[UPI_ID_VALIDATOR])
    qr_code_image = models.ImageField(
        upload_to=safe_qr_image_path,
        blank=True,
        null=True,
        validators=[validate_product_image],
    )
    whatsapp_number = models.CharField(
        max_length=24,
        validators=[WHATSAPP_NUMBER_VALIDATOR],
        help_text="Include country code, e.g., +919876543210",
    )
    payment_instructions = models.TextField(
        blank=True,
        help_text="Clear instructions displayed to customers on the UPI payment page.",
    )
    enable_qr_payment = models.BooleanField(default=True)
    enable_whatsapp_confirmation = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        verbose_name = "Payment Settings"
        verbose_name_plural = "Payment Settings"
        ordering = ["-is_active", "-updated_at"]

    def __str__(self) -> str:
        return f"{self.merchant_name} ({self.upi_id})"

    @property
    def whatsapp_digits(self) -> str:
        """Return digits-only WhatsApp number for official https://wa.me/<digits> URLs."""
        return re.sub(r"\D", "", self.whatsapp_number or "")


class Payment(TimeStampedModel):
    """Customer UPI / QR payment record awaiting independent manual verification."""

    class Status(models.TextChoices):
        PAYMENT_PENDING = "payment_pending", "Payment Pending"
        CONFIRMATION_SUBMITTED = "confirmation_submitted", "Confirmation Submitted"
        UNDER_VERIFICATION = "under_verification", "Under Verification"
        PAYMENT_VERIFIED = "payment_verified", "Payment Verified"
        PAYMENT_REJECTED = "payment_rejected", "Payment Rejected"
        REFUND_PENDING = "refund_pending", "Refund Pending"
        REFUNDED = "refunded", "Refunded"

    order = models.ForeignKey(
        "orders.Order", on_delete=models.CASCADE, related_name="upi_payments"
    )
    payment_reference = models.CharField(
        max_length=64, unique=True, default=generate_upi_payment_ref
    )
    payment_method = models.CharField(max_length=50, default="UPI / QR")
    upi_id_used = models.CharField(max_length=120, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=8, default="INR")
    utr_reference = models.CharField(
        max_length=80,
        blank=True,
        db_index=True,
        help_text="Customer-submitted UPI Transaction ID / UTR reference.",
    )
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.PAYMENT_PENDING,
        db_index=True,
    )
    rejection_reason = models.CharField(max_length=255, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    whatsapp_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "-created_at"]),
            models.Index(fields=["utr_reference"]),
        ]

    def __str__(self) -> str:
        return f"{self.payment_reference} — {self.order.order_number} ({self.get_status_display()})"

    @property
    def can_submit_confirmation(self) -> bool:
        return self.status in {
            self.Status.PAYMENT_PENDING,
            self.Status.PAYMENT_REJECTED,
            self.Status.CONFIRMATION_SUBMITTED,
        }


class PaymentScreenshot(TimeStampedModel):
    """Customer-uploaded payment proof image protected by ownership/staff access."""

    payment = models.ForeignKey(
        Payment, on_delete=models.CASCADE, related_name="screenshots"
    )
    image = models.ImageField(
        upload_to=safe_payment_screenshot_path,
        validators=[validate_product_image],
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payment_screenshots",
    )
    original_filename = models.CharField(max_length=180, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Screenshot for {self.payment.order.order_number}"


class PaymentVerification(TimeStampedModel):
    """Immutable audit log of staff payment verification actions."""

    payment = models.ForeignKey(
        Payment, on_delete=models.CASCADE, related_name="verifications"
    )
    previous_status = models.CharField(max_length=32, choices=Payment.Status.choices)
    new_status = models.CharField(max_length=32, choices=Payment.Status.choices)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payment_verifications",
    )
    bank_reference_checked = models.CharField(max_length=120, blank=True)
    rejection_reason = models.CharField(max_length=255, blank=True)
    internal_notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.payment.order.order_number}: {self.previous_status} -> {self.new_status}"


class PaymentTransaction(TimeStampedModel):
    """Payment gateway record linked to an Order. Never stores raw card or CVV data."""

    class Status(models.TextChoices):
        INITIATED = "initiated", "Initiated"
        PENDING = "pending", "Pending Verification"
        AUTHORIZED = "authorized", "Authorized"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"
        REFUNDED = "refunded", "Refunded"

    order = models.ForeignKey(
        "orders.Order", on_delete=models.CASCADE, related_name="payments"
    )
    provider = models.CharField(max_length=40, default="razorpay")
    transaction_reference = models.CharField(
        max_length=64, unique=True, default=generate_transaction_ref
    )
    provider_order_id = models.CharField(max_length=120, blank=True, db_index=True)
    provider_payment_id = models.CharField(max_length=120, blank=True, db_index=True)
    provider_signature = models.CharField(max_length=255, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=8, default="INR")
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.INITIATED, db_index=True
    )
    failure_reason = models.CharField(max_length=255, blank=True)
    raw_payload = models.JSONField(default=dict, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["provider_order_id"]),
            models.Index(fields=["provider_payment_id"]),
        ]

    def __str__(self) -> str:
        return f"{self.transaction_reference} ({self.status})"


class PaymentWebhookEvent(TimeStampedModel):
    """Idempotency ledger for verified provider webhook events."""

    event_id = models.CharField(max_length=120, unique=True, db_index=True)
    event_type = models.CharField(max_length=80)
    provider_order_id = models.CharField(max_length=120, blank=True)
    provider_payment_id = models.CharField(max_length=120, blank=True)
    processed_successfully = models.BooleanField(default=False)
    payload_summary = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.event_id} ({self.event_type})"


class RefundRecord(TimeStampedModel):
    """Refund issued against a PaymentTransaction."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    transaction = models.ForeignKey(
        PaymentTransaction, on_delete=models.CASCADE, related_name="refunds"
    )
    refund_reference = models.CharField(max_length=64, unique=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    reason = models.CharField(max_length=255)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.refund_reference} — {self.amount}"
