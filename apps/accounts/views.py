import json

from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.accounts.firebase_auth import FirebaseAuthError, verify_firebase_id_token
from apps.accounts.forms import (
    CustomerLoginForm,
    CustomerRegistrationForm,
    ProfileUpdateForm,
    StyledPasswordChangeForm,
    UserAddressForm,
    _generate_unique_username,
)
from apps.accounts.models import UserAddress
from apps.cart.models import Cart, CartItem
from apps.cart.services import format_product_details
from apps.core.notifications import send_welcome_email
from apps.core.ratelimit import rate_limit
from apps.orders.models import Order
from apps.products.models import Wishlist, WishlistItem
from apps.reviews.models import ProductReview


def _merge_guest_session_data(request, user, session_key: str) -> None:
    """Merge guest cart (respecting stock & live prices) and wishlist items after login."""
    if not session_key:
        return

    guest_cart = Cart.objects.filter(
        session_key=session_key, user=None, is_active=True
    ).first()
    if guest_cart:
        user_cart, _ = Cart.objects.get_or_create(user=user, is_active=True)
        for guest_item in guest_cart.items.select_related("product", "product__stock"):
            product = guest_item.product
            if not product.is_available_for_purchase:
                continue
            existing = CartItem.objects.filter(cart=user_cart, product=product).first()
            combined_qty = guest_item.quantity + (existing.quantity if existing else 0)
            if not product.allow_backorder:
                combined_qty = min(combined_qty, product.available_stock)
            if combined_qty <= 0:
                continue

            details = format_product_details(product)
            if existing:
                existing.quantity = combined_qty
                existing.unit_price = product.price
                existing.selected_details = details
                existing.save(
                    update_fields=["quantity", "unit_price", "selected_details", "updated_at"]
                )
            else:
                CartItem.objects.create(
                    cart=user_cart,
                    product=product,
                    quantity=combined_qty,
                    unit_price=product.price,
                    selected_details=details,
                )

        if guest_cart.applied_coupon and not user_cart.applied_coupon:
            user_cart.applied_coupon = guest_cart.applied_coupon
            user_cart.save(update_fields=["applied_coupon", "updated_at"])

        guest_cart.is_active = False
        guest_cart.save(update_fields=["is_active", "updated_at"])

    user_wishlist, _ = Wishlist.objects.get_or_create(user=user)
    guest_wishlist = WishlistItem.objects.filter(session_key=session_key, user=None)
    for item in guest_wishlist:
        WishlistItem.objects.get_or_create(
            user=user,
            product=item.product,
            defaults={"wishlist": user_wishlist},
        )
    guest_wishlist.delete()
    Wishlist.objects.filter(session_key=session_key, user=None).delete()


@rate_limit("register", max_requests=8, window_seconds=600)
def register_view(request):
    """Register a new customer account with hashed password."""
    if request.user.is_authenticated:
        return redirect("accounts:profile")

    if request.method == "POST":
        form = CustomerRegistrationForm(request.POST)
        if form.is_valid():
            old_session_key = request.session.session_key
            user = form.save()
            login(
                request,
                user,
                backend="apps.accounts.backends.EmailOrUsernameBackend",
            )
            _merge_guest_session_data(request, user, old_session_key)
            send_welcome_email(user)
            messages.success(
                request,
                f"Welcome, {user.first_name or user.email}! Your account has been created.",
            )
            return redirect("accounts:profile")
        messages.error(request, "Please correct the highlighted errors below.")
    else:
        form = CustomerRegistrationForm()

    return render(request, "accounts/register.html", {"form": form})


@rate_limit("login", max_requests=10, window_seconds=300)
def login_view(request):
    """Authenticate a customer or staff user by email or username."""
    if request.user.is_authenticated:
        return redirect("accounts:profile")

    next_url = request.POST.get("next") or request.GET.get("next") or ""

    if request.method == "POST":
        form = CustomerLoginForm(request, data=request.POST)
        if form.is_valid():
            old_session_key = request.session.session_key
            user = form.get_user()
            login(request, user)
            _merge_guest_session_data(request, user, old_session_key)
            messages.success(
                request, f"Welcome back, {user.first_name or user.username}."
            )
            if next_url and url_has_allowed_host_and_scheme(
                next_url,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return redirect(next_url)
            return redirect("accounts:profile")
        messages.error(request, "Invalid credentials. Please check your email/username and password.")
    else:
        form = CustomerLoginForm(request)

    return render(
        request,
        "accounts/login.html",
        {"form": form, "next": next_url},
    )


@require_POST
def logout_view(request):
    """Secure POST-only logout with CSRF protection."""
    logout(request)
    messages.info(request, "You have been signed out securely.")
    return redirect("core:home")


@login_required
def profile_view(request):
    """Customer account dashboard: profile, addresses, orders, wishlist, reviews, privacy."""
    if request.method == "POST":
        form = ProfileUpdateForm(request.POST, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Your profile and privacy settings have been saved.")
            return redirect("accounts:profile")
        messages.error(request, "Could not update profile. Please check the highlighted fields.")
    else:
        form = ProfileUpdateForm(instance=request.user)

    addresses = request.user.addresses.all()
    recent_orders = Order.objects.filter(user=request.user).prefetch_related("items")[:5]
    wishlist_items = WishlistItem.objects.filter(user=request.user).select_related(
        "product", "product__category"
    )[:6]
    review_history = ProductReview.objects.filter(user=request.user).select_related(
        "product"
    )

    return render(
        request,
        "accounts/profile.html",
        {
            "form": form,
            "addresses": addresses,
            "recent_orders": recent_orders,
            "wishlist_items": wishlist_items,
            "review_history": review_history,
        },
    )


@login_required
def address_create_view(request):
    """Create a new delivery address for the signed-in customer."""
    if request.method == "POST":
        form = UserAddressForm(request.POST)
        if form.is_valid():
            address = form.save(commit=False)
            address.user = request.user
            address.save()
            messages.success(request, f"Delivery address '{address.label}' saved.")
            return redirect("accounts:profile")
        messages.error(request, "Please correct the address fields below.")
    else:
        form = UserAddressForm(
            initial={"full_name": request.user.get_full_name(), "phone_number": request.user.phone_number}
        )

    return render(
        request,
        "accounts/address_form.html",
        {"form": form, "page_title": "Add Delivery Address"},
    )


@login_required
def address_edit_view(request, address_id):
    """Edit an existing delivery address owned by the signed-in customer."""
    address = get_object_or_404(UserAddress, pk=address_id, user=request.user)
    if request.method == "POST":
        form = UserAddressForm(request.POST, instance=address)
        if form.is_valid():
            form.save()
            messages.success(request, f"Delivery address '{address.label}' updated.")
            return redirect("accounts:profile")
        messages.error(request, "Please correct the address fields below.")
    else:
        form = UserAddressForm(instance=address)

    return render(
        request,
        "accounts/address_form.html",
        {"form": form, "address": address, "page_title": "Edit Delivery Address"},
    )


@login_required
@require_POST
def address_set_default_view(request, address_id):
    """Set one delivery address as the customer's default."""
    address = get_object_or_404(UserAddress, pk=address_id, user=request.user)
    address.is_default = True
    address.save()
    messages.success(request, f"'{address.label}' is now your default delivery address.")
    return redirect("accounts:profile")


@login_required
@require_POST
def address_delete_view(request, address_id):
    """Delete a customer's delivery address and reassign default if needed."""
    address = get_object_or_404(UserAddress, pk=address_id, user=request.user)
    was_default = address.is_default
    label = address.label
    address.delete()

    if was_default:
        replacement = request.user.addresses.first()
        if replacement:
            replacement.is_default = True
            replacement.save()

    messages.info(request, f"Removed delivery address '{label}'.")
    return redirect("accounts:profile")


@login_required
def password_change_view(request):
    """Allow an authenticated user to change their password securely."""
    if request.method == "POST":
        form = StyledPasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, "Your password has been updated securely.")
            return redirect("accounts:profile")
        messages.error(request, "Could not update password. Please check the errors below.")
    else:
        form = StyledPasswordChangeForm(request.user)

    return render(request, "accounts/password_change.html", {"form": form})


@require_POST
@rate_limit("firebase_login", max_requests=15, window_seconds=300)
def firebase_login_view(request):
    """
    Verify a Firebase ID token on the server, link or provision the customer account,
    merge any guest cart/wishlist, and establish an authenticated Django session.
    """
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"ok": False, "error": "Invalid JSON payload."}, status=400)

    id_token = payload.get("id_token", "")
    next_url = (payload.get("next") or "").strip()

    try:
        claims = verify_firebase_id_token(id_token)
    except FirebaseAuthError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=401)

    User = get_user_model()
    uid = claims["uid"]
    email = claims["email"]
    full_name = claims["name"]
    created = False

    with transaction.atomic():
        user = User.objects.filter(firebase_uid=uid).first()
        if user is None:
            user = User.objects.filter(email__iexact=email).first()
            if user is not None:
                user.firebase_uid = uid
                user.is_verified = True
                user.save(update_fields=["firebase_uid", "is_verified"])
            else:
                name_parts = full_name.split(None, 1) if full_name else []
                first_name = name_parts[0][:150] if len(name_parts) >= 1 else ""
                last_name = name_parts[1][:150] if len(name_parts) >= 2 else ""
                user = User(
                    username=_generate_unique_username(email),
                    email=email,
                    first_name=first_name,
                    last_name=last_name,
                    firebase_uid=uid,
                    is_verified=True,
                )
                user.set_unusable_password()
                user.save()
                created = True

    if not user.is_active:
        return JsonResponse(
            {"ok": False, "error": "This account is currently disabled."},
            status=403,
        )

    old_session_key = request.session.session_key
    login(request, user, backend="apps.accounts.backends.EmailOrUsernameBackend")
    _merge_guest_session_data(request, user, old_session_key)
    if created:
        send_welcome_email(user)

    messages.success(
        request,
        f"Welcome{' back' if not created else ''}, {user.first_name or user.email}.",
    )

    redirect_target = reverse("accounts:profile")
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        redirect_target = next_url

    return JsonResponse({"ok": True, "redirect_url": redirect_target})
