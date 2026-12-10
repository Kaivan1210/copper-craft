from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.cart.models import Cart, Coupon, CouponUsage
from apps.core.models import SiteSettings
from apps.orders.models import ShippingSettings


def get_or_create_cart(request) -> Cart:
    """Retrieve or create an active Cart for the current user or session."""
    if request.user.is_authenticated:
        cart, _ = Cart.objects.get_or_create(user=request.user, is_active=True)
        return cart

    if not request.session.session_key:
        request.session.create()
    session_key = request.session.session_key
    cart, _ = Cart.objects.get_or_create(
        session_key=session_key, user=None, is_active=True
    )
    return cart


def format_product_details(product) -> str:
    """Build a concise summary of product finish, capacity, and weight."""
    parts = [product.finish_type] if product.finish_type else []
    if product.capacity_ml:
        parts.append(f"{product.capacity_ml} ml")
    if product.weight_grams:
        parts.append(f"{product.weight_grams} g")
    return " • ".join(parts)


def validate_coupon_for_cart(
    code: str,
    subtotal: Decimal,
    user=None,
    email: str = "",
) -> tuple[Coupon, Decimal]:
    """Validate coupon eligibility on the server and return (coupon, discount_amount)."""
    normalized = (code or "").strip().upper()
    if not normalized:
        raise ValidationError("Please enter a coupon code.")

    coupon = Coupon.objects.filter(code__iexact=normalized).first()
    if not coupon:
        raise ValidationError("This coupon code does not exist.")
    if not coupon.is_active:
        raise ValidationError("This coupon is currently inactive.")

    now = timezone.now()
    if now < coupon.valid_from:
        raise ValidationError("This coupon is not active yet.")
    if now > coupon.valid_until:
        raise ValidationError("This coupon has expired.")

    if subtotal < coupon.min_order_amount:
        raise ValidationError(
            f"Minimum order value of {coupon.min_order_amount:.2f} is required for coupon {coupon.code}."
        )

    if coupon.usage_limit is not None and coupon.times_used >= coupon.usage_limit:
        raise ValidationError("This coupon has reached its maximum usage limit.")

    if coupon.per_customer_limit and coupon.per_customer_limit > 0:
        usage_qs = CouponUsage.objects.filter(coupon=coupon)
        used_count = 0
        if user is not None and getattr(user, "is_authenticated", False):
            used_count = usage_qs.filter(user=user).count()
        elif email:
            used_count = usage_qs.filter(email__iexact=email.strip()).count()
        if used_count >= coupon.per_customer_limit:
            raise ValidationError(
                f"You have already reached the per-customer limit for coupon {coupon.code}."
            )

    discount_amount = coupon.compute_discount(subtotal)
    return coupon, discount_amount


def reconcile_cart(cart: Cart, user=None, email: str = "") -> dict:
    """
    Synchronize cart items against live database prices and inventory,
    recalculate subtotal, validate any applied coupon, and compute shipping & final total.
    """
    warnings: list[str] = []
    valid_items = []

    raw_items = list(
        cart.items.select_related("product", "product__category", "product__stock")
        .prefetch_related("product__images")
    )

    for item in raw_items:
        product = item.product
        if not product.is_available_for_purchase:
            warnings.append(
                f"'{product.name}' is no longer available and was removed from your cart."
            )
            item.delete()
            continue

        updated_fields = []
        if not product.allow_backorder and item.quantity > product.available_stock:
            item.quantity = product.available_stock
            updated_fields.append("quantity")
            warnings.append(
                f"Quantity for '{product.name}' was adjusted to {product.available_stock} based on available stock."
            )

        live_price = product.price
        if item.unit_price != live_price:
            item.unit_price = live_price
            updated_fields.append("unit_price")
            warnings.append(
                f"Price for '{product.name}' was updated to current catalog pricing."
            )

        details = format_product_details(product)
        if details and item.selected_details != details:
            item.selected_details = details
            updated_fields.append("selected_details")

        if updated_fields:
            updated_fields.append("updated_at")
            item.save(update_fields=updated_fields)

        valid_items.append(item)

    subtotal = sum((item.line_total for item in valid_items), Decimal("0.00"))
    discount_amount = Decimal("0.00")
    applied_coupon = cart.applied_coupon

    if applied_coupon is not None:
        if not valid_items:
            cart.applied_coupon = None
            cart.save(update_fields=["applied_coupon", "updated_at"])
            applied_coupon = None
        else:
            try:
                applied_coupon, discount_amount = validate_coupon_for_cart(
                    applied_coupon.code, subtotal, user=user, email=email
                )
            except ValidationError as exc:
                warnings.append(f"Coupon removed: {exc.message}")
                cart.applied_coupon = None
                cart.save(update_fields=["applied_coupon", "updated_at"])
                applied_coupon = None
                discount_amount = Decimal("0.00")

    discounted_subtotal = max(subtotal - discount_amount, Decimal("0.00"))
    tax_amount = Decimal("0.00")
    for item in valid_items:
        if item.product.is_taxable and item.product.tax_rate > 0:
            tax_amount += (
                item.line_total * item.product.tax_rate / Decimal("100.00")
            ).quantize(Decimal("0.01"))

    shipping_settings = ShippingSettings.objects.filter(is_active=True).first()
    site_settings = SiteSettings.objects.filter(is_active=True).first()

    if shipping_settings:
        threshold = shipping_settings.free_shipping_threshold
        standard_rate = shipping_settings.standard_rate
    else:
        threshold = site_settings.free_shipping_threshold if site_settings else Decimal("0.00")
        standard_rate = Decimal("9.00")

    if not valid_items:
        shipping_estimate = Decimal("0.00")
        amount_to_free_shipping = threshold
    elif threshold and threshold > 0 and discounted_subtotal >= threshold:
        shipping_estimate = Decimal("0.00")
        amount_to_free_shipping = Decimal("0.00")
    else:
        shipping_estimate = standard_rate
        amount_to_free_shipping = (
            max(threshold - discounted_subtotal, Decimal("0.00"))
            if threshold and threshold > 0
            else Decimal("0.00")
        )

    final_total = (discounted_subtotal + tax_amount + shipping_estimate).quantize(
        Decimal("0.01")
    )

    return {
        "items": valid_items,
        "subtotal": subtotal.quantize(Decimal("0.01")),
        "applied_coupon": applied_coupon,
        "discount_amount": discount_amount.quantize(Decimal("0.01")),
        "tax_amount": tax_amount.quantize(Decimal("0.01")),
        "shipping_estimate": shipping_estimate.quantize(Decimal("0.01")),
        "shipping_settings": shipping_settings,
        "free_shipping_threshold": threshold,
        "amount_to_free_shipping": amount_to_free_shipping,
        "final_total": final_total,
        "warnings": warnings,
    }
