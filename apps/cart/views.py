from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.cart.forms import ApplyCouponForm
from apps.cart.models import CartItem
from apps.cart.services import (
    format_product_details,
    get_or_create_cart,
    reconcile_cart,
    validate_coupon_for_cart,
)
from apps.core.ratelimit import rate_limit
from apps.products.models import Product


def cart_detail(request):
    """Display the shopping cart with live server-side totals, coupon discount, and shipping."""
    cart = get_or_create_cart(request)
    summary = reconcile_cart(cart, user=request.user)
    for warning in summary["warnings"]:
        messages.warning(request, warning)

    return render(
        request,
        "cart/cart_detail.html",
        {
            "cart": cart,
            "summary": summary,
            "items": summary["items"],
            "coupon_form": ApplyCouponForm(),
        },
    )


@require_POST
def add_to_cart(request, product_id):
    """Add a product to the active cart using authoritative DB price and stock validation."""
    product = get_object_or_404(Product, pk=product_id)

    if not product.is_available_for_purchase:
        messages.error(request, f"{product.name} is currently out of stock and cannot be purchased.")
        return redirect(product.get_absolute_url())

    try:
        quantity = int(request.POST.get("quantity", 1))
    except (TypeError, ValueError):
        messages.error(request, "Please enter a valid whole-number quantity.")
        return redirect(product.get_absolute_url())

    if quantity <= 0:
        messages.error(request, "Quantity must be at least 1.")
        return redirect(product.get_absolute_url())

    cart = get_or_create_cart(request)
    existing_item = CartItem.objects.filter(cart=cart, product=product).first()
    requested_total = quantity + (existing_item.quantity if existing_item else 0)

    if not product.allow_backorder and requested_total > product.available_stock:
        messages.error(
            request,
            f"Only {product.available_stock} unit(s) of {product.name} are currently available.",
        )
        return redirect(product.get_absolute_url())

    details = format_product_details(product)
    if existing_item:
        existing_item.quantity = requested_total
        existing_item.unit_price = product.price
        existing_item.selected_details = details
        existing_item.save(
            update_fields=["quantity", "unit_price", "selected_details", "updated_at"]
        )
    else:
        CartItem.objects.create(
            cart=cart,
            product=product,
            quantity=quantity,
            unit_price=product.price,
            selected_details=details,
        )

    messages.success(request, f"Added {product.name} to your cart.")
    return redirect("cart:cart_detail")


@require_POST
def buy_now_view(request, product_id):
    """Add product with server-side stock/price checks and proceed straight to checkout."""
    product = get_object_or_404(Product, pk=product_id)

    if not product.is_available_for_purchase:
        messages.error(request, f"{product.name} is currently out of stock and cannot be purchased.")
        return redirect(product.get_absolute_url())

    try:
        quantity = int(request.POST.get("quantity", 1))
    except (TypeError, ValueError):
        messages.error(request, "Please enter a valid whole-number quantity.")
        return redirect(product.get_absolute_url())

    if quantity <= 0:
        messages.error(request, "Quantity must be at least 1.")
        return redirect(product.get_absolute_url())

    cart = get_or_create_cart(request)
    existing_item = CartItem.objects.filter(cart=cart, product=product).first()
    requested_total = quantity + (existing_item.quantity if existing_item else 0)

    if not product.allow_backorder and requested_total > product.available_stock:
        messages.error(
            request,
            f"Only {product.available_stock} unit(s) of {product.name} are currently available.",
        )
        return redirect(product.get_absolute_url())

    details = format_product_details(product)
    if existing_item:
        existing_item.quantity = requested_total
        existing_item.unit_price = product.price
        existing_item.selected_details = details
        existing_item.save(
            update_fields=["quantity", "unit_price", "selected_details", "updated_at"]
        )
    else:
        CartItem.objects.create(
            cart=cart,
            product=product,
            quantity=quantity,
            unit_price=product.price,
            selected_details=details,
        )

    return redirect("orders:checkout")


@require_POST
def update_cart_item(request, item_id):
    """Update item quantity with strict integer & stock validation."""
    cart = get_or_create_cart(request)
    item = get_object_or_404(CartItem, pk=item_id, cart=cart)
    try:
        quantity = int(request.POST.get("quantity", 1))
    except (TypeError, ValueError):
        messages.error(request, "Please enter a valid whole-number quantity.")
        return redirect("cart:cart_detail")

    if quantity < 0:
        messages.error(request, "Quantity cannot be negative.")
        return redirect("cart:cart_detail")

    if quantity == 0:
        name = item.product.name
        item.delete()
        messages.info(request, f"Removed {name} from your cart.")
        return redirect("cart:cart_detail")

    if not item.product.is_available_for_purchase:
        item.delete()
        messages.error(
            request,
            f"{item.product.name} is no longer available and was removed from your cart.",
        )
        return redirect("cart:cart_detail")

    if not item.product.allow_backorder and quantity > item.product.available_stock:
        messages.error(
            request,
            f"Only {item.product.available_stock} unit(s) of {item.product.name} are available.",
        )
        return redirect("cart:cart_detail")

    item.quantity = quantity
    item.unit_price = item.product.price
    item.save(update_fields=["quantity", "unit_price", "updated_at"])
    messages.success(request, f"Updated quantity for {item.product.name}.")
    return redirect("cart:cart_detail")


@require_POST
def remove_cart_item(request, item_id):
    """Remove an item from the cart."""
    cart = get_or_create_cart(request)
    item = get_object_or_404(CartItem, pk=item_id, cart=cart)
    name = item.product.name
    item.delete()
    messages.info(request, f"Removed {name} from your cart.")
    return redirect("cart:cart_detail")


@require_POST
@rate_limit("apply_coupon", max_requests=15, window_seconds=300)
def apply_coupon_view(request):
    """Validate and apply a coupon code to the active cart on the server."""
    cart = get_or_create_cart(request)
    summary = reconcile_cart(cart, user=request.user)
    if not summary["items"]:
        messages.warning(request, "Add products to your cart before applying a coupon.")
        return redirect("cart:cart_detail")

    form = ApplyCouponForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Please enter a valid coupon code.")
        return redirect("cart:cart_detail")

    try:
        coupon, discount = validate_coupon_for_cart(
            form.cleaned_data["code"],
            summary["subtotal"],
            user=request.user,
        )
    except ValidationError as exc:
        messages.error(request, exc.message)
        return redirect("cart:cart_detail")

    cart.applied_coupon = coupon
    cart.save(update_fields=["applied_coupon", "updated_at"])
    messages.success(request, f"Coupon {coupon.code} applied (-{discount:.2f}).")
    return redirect("cart:cart_detail")


@require_POST
def remove_coupon_view(request):
    """Detach an applied coupon from the active cart."""
    cart = get_or_create_cart(request)
    if cart.applied_coupon:
        code = cart.applied_coupon.code
        cart.applied_coupon = None
        cart.save(update_fields=["applied_coupon", "updated_at"])
        messages.info(request, f"Removed coupon {code}.")
    return redirect("cart:cart_detail")
