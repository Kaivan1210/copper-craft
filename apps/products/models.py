from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils.text import slugify

from apps.core.models import TimeStampedModel
from apps.products.validators import (
    optimize_image_file,
    safe_product_image_path,
    validate_product_image,
)


class ProductCategory(TimeStampedModel):
    """Dynamic product category (e.g., Copper Water Pots, Bottles, Jugs, Glasses, Utensils)."""

    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="children",
    )
    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True)
    description = models.TextField(blank=True)
    image = models.ImageField(
        upload_to="categories/",
        blank=True,
        null=True,
        validators=[validate_product_image],
    )
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        verbose_name = "Product Category"
        verbose_name_plural = "Product Categories"
        ordering = ["display_order", "name"]
        indexes = [
            models.Index(fields=["is_active", "display_order"]),
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def get_absolute_url(self) -> str:
        return reverse("products:category_detail", kwargs={"category_slug": self.slug})


# Backward-compatible alias for existing imports
Category = ProductCategory


class ProductTag(TimeStampedModel):
    """Descriptive tags for grouping copper products (e.g., Hammered, Gift Set, Kalai-Lined)."""

    name = models.CharField(max_length=60, unique=True)
    slug = models.SlugField(max_length=80, unique=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)


class Product(TimeStampedModel):
    """Core copper product record backed by MySQL via Django ORM."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ACTIVE = "active", "Active"
        OUT_OF_STOCK = "out_of_stock", "Out of Stock"
        ARCHIVED = "archived", "Archived"

    category = models.ForeignKey(
        ProductCategory, on_delete=models.PROTECT, related_name="products"
    )
    tags = models.ManyToManyField(ProductTag, blank=True, related_name="products")
    name = models.CharField(max_length=180)
    slug = models.SlugField(max_length=200, unique=True)
    sku = models.CharField(max_length=64, unique=True)
    short_description = models.CharField(max_length=280)
    full_description = models.TextField()

    regular_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    sale_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    is_taxable = models.BooleanField(default=True)
    tax_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("100.00"))],
        help_text="Applicable tax percentage (0 to 100).",
    )

    material_details = models.CharField(
        max_length=180, default="Handcrafted heavy-gauge copper"
    )
    purity_grade = models.CharField(max_length=80, blank=True, default="Heavy-gauge copper")
    capacity_ml = models.PositiveIntegerField(
        null=True, blank=True, help_text="Volume in milliliters (if applicable)."
    )
    weight_grams = models.PositiveIntegerField(
        null=True, blank=True, help_text="Approximate weight in grams."
    )
    dimensions = models.CharField(
        max_length=120,
        blank=True,
        help_text="Product dimensions (e.g., 18 cm x 18 cm x 28 cm).",
    )
    finish_type = models.CharField(max_length=60, default="Hammered")
    care_instructions = models.TextField(blank=True)

    stock_quantity = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.ACTIVE, db_index=True
    )
    is_best_seller = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)
    popularity_score = models.PositiveIntegerField(default=0)

    seo_title = models.CharField(max_length=70, blank=True)
    meta_description = models.CharField(max_length=160, blank=True)

    class Meta:
        ordering = ["-is_featured", "-created_at"]
        indexes = [
            models.Index(fields=["is_active", "status", "is_featured"]),
            models.Index(fields=["is_active", "status", "is_best_seller"]),
            models.Index(fields=["category", "is_active"]),
            models.Index(fields=["regular_price"]),
            models.Index(fields=["sale_price"]),
            models.Index(fields=["-popularity_score", "-created_at"]),
            models.Index(fields=["sku"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.sku})"

    def clean(self):
        super().clean()
        if self.sku:
            self.sku = self.sku.strip().upper()
        if self.regular_price is not None and self.regular_price <= 0:
            raise ValidationError({"regular_price": "Regular price must be greater than zero."})
        if self.sale_price is not None:
            if self.sale_price <= 0:
                raise ValidationError({"sale_price": "Sale price must be greater than zero."})
            if self.regular_price is not None and self.sale_price >= self.regular_price:
                raise ValidationError(
                    {"sale_price": "Sale price must be strictly lower than regular price."}
                )

    def save(self, *args, **kwargs):
        if self.sku:
            self.sku = self.sku.strip().upper()
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def get_absolute_url(self) -> str:
        return reverse("products:product_detail", kwargs={"slug": self.slug})

    @property
    def description(self) -> str:
        return self.full_description

    @property
    def is_on_sale(self) -> bool:
        return bool(self.sale_price is not None and self.sale_price < self.regular_price)

    @property
    def price(self) -> Decimal:
        """Return effective selling price (sale_price when active, else regular_price)."""
        return self.sale_price if self.is_on_sale else self.regular_price

    @property
    def compare_at_price(self):
        return self.regular_price if self.is_on_sale else None

    @property
    def available_stock(self) -> int:
        stock = getattr(self, "stock", None)
        if stock is not None:
            return stock.available_quantity
        return self.stock_quantity

    @property
    def allow_backorder(self) -> bool:
        stock = getattr(self, "stock", None)
        return bool(stock.allow_backorder) if stock is not None else False

    @property
    def is_available_for_purchase(self) -> bool:
        if not self.is_active or self.status != self.Status.ACTIVE:
            return False
        return self.available_stock > 0 or self.allow_backorder

    @property
    def primary_image(self):
        return (
            self.images.filter(is_primary=True).first()
            or self.images.order_by("sort_order", "id").first()
        )


class ProductImage(TimeStampedModel):
    """Gallery images associated with a Product."""

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="images"
    )
    image = models.ImageField(
        upload_to=safe_product_image_path, validators=[validate_product_image]
    )
    alt_text = models.CharField(max_length=160, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_primary", "sort_order", "id"]
        indexes = [
            models.Index(fields=["product", "is_primary", "sort_order"]),
        ]

    def __str__(self) -> str:
        return f"Image for {self.product.name}"

    @property
    def display_url(self) -> str:
        """Serve direct static CDN path on Vercel when ephemeral /tmp media does not persist."""
        if getattr(settings, "IS_VERCEL", False):
            rel = str(self.image.name or "").lstrip("/")
            if not (Path(settings.MEDIA_ROOT) / rel).is_file():
                static_url = settings.STATIC_URL.rstrip("/")
                sku = (self.product.sku or "").strip().lower()
                if sku.startswith("cc-wp-"):
                    return f"{static_url}/images/products/{sku}.jpg"
                if self.product and self.product.category_id:
                    return f"{static_url}/images/cat-{self.product.category.slug}.jpg"
        return self.image.url

    def save(self, *args, **kwargs):
        if not self.pk and self.image and hasattr(self.image, "file"):
            optimized = optimize_image_file(self.image.file)
            if optimized is not None:
                self.image.save(self.image.name, optimized, save=False)
        super().save(*args, **kwargs)
        if self.is_primary:
            ProductImage.objects.filter(product=self.product, is_primary=True).exclude(
                pk=self.pk
            ).update(is_primary=False)


class ProductSpecification(TimeStampedModel):
    """Key-value specification table rows for a Product."""

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="specifications"
    )
    label = models.CharField(max_length=80)
    value = models.CharField(max_length=160)
    display_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["display_order", "id"]

    def __str__(self) -> str:
        return f"{self.product.name}: {self.label}={self.value}"


class Wishlist(TimeStampedModel):
    """Normalized wishlist container for a customer or guest session."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="wishlist",
    )
    session_key = models.CharField(max_length=64, blank=True, db_index=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self) -> str:
        owner = self.user.username if self.user else self.session_key or "Guest"
        return f"Wishlist ({owner})"


class WishlistItem(TimeStampedModel):
    """Saved wishlist item supporting authenticated users and guest sessions."""

    wishlist = models.ForeignKey(
        Wishlist,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="items",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="wishlist_items",
    )
    session_key = models.CharField(max_length=64, blank=True, db_index=True)
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="wishlisted_by"
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        owner = self.user.username if self.user else self.session_key or "Guest"
        return f"{owner} -> {self.product.name}"
