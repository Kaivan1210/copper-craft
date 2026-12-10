from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction

from apps.core.models import TimeStampedModel


class StockItem(TimeStampedModel):
    """Real-time inventory state for each Product (1:1 relationship)."""

    product = models.OneToOneField(
        "products.Product", on_delete=models.CASCADE, related_name="stock"
    )
    quantity_on_hand = models.PositiveIntegerField(default=0)
    reserved_quantity = models.PositiveIntegerField(default=0)
    low_stock_threshold = models.PositiveIntegerField(default=5)
    allow_backorder = models.BooleanField(default=False)

    class Meta:
        ordering = ["product__name"]

    def __str__(self) -> str:
        return f"{self.product.sku} — {self.available_quantity} available"

    def clean(self):
        super().clean()
        if self.reserved_quantity > self.quantity_on_hand:
            raise ValidationError(
                {"reserved_quantity": "Reserved quantity cannot exceed quantity on hand."}
            )

    @property
    def available_quantity(self) -> int:
        return max(self.quantity_on_hand - self.reserved_quantity, 0)

    @property
    def is_in_stock(self) -> bool:
        return self.available_quantity > 0 or self.allow_backorder

    @property
    def is_low_stock(self) -> bool:
        return self.available_quantity <= self.low_stock_threshold

    def sync_product_stock(self) -> None:
        """Keep Product.stock_quantity synchronized with available stock."""
        self.product.stock_quantity = self.available_quantity
        self.product.save(update_fields=["stock_quantity", "updated_at"])

    @classmethod
    @transaction.atomic
    def adjust_stock(
        cls,
        product,
        delta: int,
        movement_type: str,
        reason: str = "",
        related_order=None,
        performed_by=None,
    ) -> "StockItem":
        """Atomically adjust on-hand stock and record an immutable StockMovement."""
        stock_item, _ = cls.objects.select_for_update().get_or_create(
            product=product,
            defaults={"quantity_on_hand": product.stock_quantity},
        )
        new_quantity = stock_item.quantity_on_hand + delta
        if new_quantity < 0:
            raise ValidationError("Insufficient stock on hand for this adjustment.")

        stock_item.quantity_on_hand = new_quantity
        stock_item.save(update_fields=["quantity_on_hand", "updated_at"])
        stock_item.sync_product_stock()

        StockMovement.objects.create(
            stock_item=stock_item,
            movement_type=movement_type,
            quantity_delta=delta,
            reason=reason,
            related_order=related_order,
            reference=related_order.order_number if related_order else "",
            performed_by=performed_by,
        )
        return stock_item


class StockMovement(TimeStampedModel):
    """Immutable audit log of stock changes."""

    class MovementType(models.TextChoices):
        INBOUND = "inbound", "Inbound Restock"
        RESERVED = "reserved", "Order Reservation"
        RELEASED = "released", "Reservation Released"
        SOLD = "sold", "Order Fulfilled"
        ADJUSTMENT = "adjustment", "Manual Adjustment"

    stock_item = models.ForeignKey(
        StockItem, on_delete=models.CASCADE, related_name="movements"
    )
    movement_type = models.CharField(
        max_length=20, choices=MovementType.choices, default=MovementType.ADJUSTMENT
    )
    quantity_delta = models.IntegerField()
    reason = models.CharField(max_length=255, blank=True)
    related_order = models.ForeignKey(
        "orders.Order",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stock_movements",
    )
    reference = models.CharField(max_length=120, blank=True)
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stock_movements",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["stock_item", "-created_at"]),
            models.Index(fields=["movement_type"]),
        ]

    def __str__(self) -> str:
        return f"{self.stock_item.product.sku}: {self.quantity_delta:+d} ({self.movement_type})"
