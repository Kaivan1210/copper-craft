import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel


def generate_order_number() -> str:
    return f"CC-{uuid.uuid4().hex[:10].upper()}"


class ShippingSettings(TimeStampedModel):
    """Admin-configurable shipping charges and delivery window."""

    name = models.CharField(max_length=100, default="Standard Insured Parcel")
    carrier_name = models.CharField(max_length=100, default="Copper Craft Courier")
    standard_rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("9.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    free_shipping_threshold = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("75.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
        help_text="Orders at or above this discounted subtotal qualify for free shipping (0 disables).",
    )
    estimated_min_days = models.PositiveSmallIntegerField(default=3)
    estimated_max_days = models.PositiveSmallIntegerField(default=7)
    dispatch_notes = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        verbose_name = "Shipping Settings"
        verbose_name_plural = "Shipping Settings"
        ordering = ["-is_active", "-updated_at"]

    def __str__(self) -> str:
        return f"{self.name} ({self.standard_rate})"


class Order(TimeStampedModel):
    """Customer purchase order with shipping snapshot and financial totals."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending payment"
        PAID = "paid", "Payment confirmed"
        PROCESSING = "processing", "Processing"
        PACKED = "packed", "Packed"
        SHIPPED = "shipped", "Shipped"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"
        REFUND_PENDING = "refund_pending", "Refund pending"
        REFUNDED = "refunded", "Refunded"

    ALLOWED_TRANSITIONS = {
        Status.PENDING: {Status.PAID, Status.CANCELLED},
        Status.PAID: {Status.PROCESSING, Status.PACKED, Status.SHIPPED, Status.CANCELLED, Status.REFUND_PENDING},
        Status.PROCESSING: {Status.PACKED, Status.SHIPPED, Status.CANCELLED, Status.REFUND_PENDING},
        Status.PACKED: {Status.SHIPPED, Status.CANCELLED, Status.REFUND_PENDING},
        Status.SHIPPED: {Status.DELIVERED, Status.REFUND_PENDING},
        Status.DELIVERED: {Status.REFUND_PENDING},
        Status.REFUND_PENDING: {Status.REFUNDED},
        Status.CANCELLED: set(),
        Status.REFUNDED: set(),
    }

    order_number = models.CharField(
        max_length=24, unique=True, default=generate_order_number, editable=False
    )
    idempotency_key = models.CharField(
        max_length=64, unique=True, null=True, blank=True
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
    )
    email = models.EmailField()
    shipping_full_name = models.CharField(max_length=120)
    shipping_phone = models.CharField(max_length=30)
    shipping_address_line1 = models.CharField(max_length=255)
    shipping_address_line2 = models.CharField(max_length=255, blank=True)
    shipping_city = models.CharField(max_length=100)
    shipping_state = models.CharField(max_length=100)
    shipping_postal_code = models.CharField(max_length=20)
    shipping_country = models.CharField(max_length=80, default="United States")
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    coupon = models.ForeignKey(
        "cart.Coupon",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
    )
    coupon_code = models.CharField(max_length=40, blank=True)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    shipping_cost = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    stock_deducted = models.BooleanField(default=False)
    stock_restored = models.BooleanField(default=False)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    refunded_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"]),
            models.Index(fields=["status", "-created_at"]),
        ]

    def __str__(self) -> str:
        return self.order_number

    def can_transition_to(self, new_status: str) -> bool:
        if new_status == self.status:
            return True
        return new_status in self.ALLOWED_TRANSITIONS.get(self.status, set())

    @property
    def allowed_next_statuses(self) -> list[tuple[str, str]]:
        allowed = self.ALLOWED_TRANSITIONS.get(self.status, set())
        choices = [(self.status, self.get_status_display())]
        for val, label in self.Status.choices:
            if val in allowed:
                choices.append((val, label))
        return choices

    @property
    def can_customer_cancel(self) -> bool:
        return self.status in {
            self.Status.PENDING,
            self.Status.PAID,
            self.Status.PROCESSING,
        }


class OrderItem(TimeStampedModel):
    """Immutable snapshot of a purchased line item."""

    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="items"
    )
    product = models.ForeignKey(
        "products.Product", on_delete=models.PROTECT, related_name="order_items"
    )
    product_name = models.CharField(max_length=180)
    product_sku = models.CharField(max_length=64)
    quantity = models.PositiveIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    line_total = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self) -> str:
        return f"{self.order.order_number} — {self.product_sku} x {self.quantity}"


class OrderStatusHistory(TimeStampedModel):
    """Audit trail for order lifecycle transitions."""

    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="status_history"
    )
    status = models.CharField(max_length=20, choices=Order.Status.choices)
    note = models.CharField(max_length=255, blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_status_changes",
    )

    class Meta:
        verbose_name_plural = "Order Status Histories"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.order.order_number} -> {self.status}"


class Shipment(TimeStampedModel):
    """Shipment tracking record managed by store staff."""

    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting Dispatch"
        PACKED = "packed", "Packed"
        SHIPPED = "shipped", "Shipped"
        IN_TRANSIT = "in_transit", "In Transit"
        OUT_FOR_DELIVERY = "out_for_delivery", "Out for Delivery"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"

    order = models.OneToOneField(
        Order, on_delete=models.CASCADE, related_name="shipment"
    )
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    carrier_name = models.CharField(max_length=100, blank=True)
    tracking_number = models.CharField(max_length=120, blank=True, db_index=True)
    tracking_url = models.URLField(blank=True)
    shipped_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    staff_notes = models.TextField(blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="updated_shipments",
    )

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self) -> str:
        return f"Shipment for {self.order.order_number} ({self.get_status_display()})"
