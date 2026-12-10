from django.conf import settings
from django.core.cache import cache
from django.db.models import Sum
from django.db.utils import OperationalError, ProgrammingError

from apps.cart.models import Cart
from apps.core.models import NavigationLink, SiteSettings
from apps.products.models import Category, WishlistItem

CACHE_TTL_SECONDS = 300


def _get_cart_item_count(request) -> int:
    """Return total quantity of items in the active cart without creating empty rows."""
    if request.user.is_authenticated:
        cart = Cart.objects.filter(user=request.user, is_active=True).first()
    else:
        session_key = request.session.session_key
        if not session_key:
            return 0
        cart = Cart.objects.filter(session_key=session_key, is_active=True).first()

    if not cart:
        return 0
    total = cart.items.aggregate(total_qty=Sum("quantity"))["total_qty"]
    return total or 0


def _get_wishlist_product_ids(request) -> set[int]:
    """Return product IDs saved in the active wishlist."""
    if request.user.is_authenticated:
        qs = WishlistItem.objects.filter(user=request.user)
    else:
        session_key = request.session.session_key
        if not session_key:
            return set()
        qs = WishlistItem.objects.filter(session_key=session_key, user=None)
    return set(qs.values_list("product_id", flat=True))


def site_context(request):
    """Inject cached storefront settings, navigation, categories, wishlist, and cart."""
    try:
        site_settings = cache.get("cc:site_settings")
        if site_settings is None:
            site_settings = SiteSettings.objects.filter(is_active=True).first()
            if site_settings is not None:
                cache.set("cc:site_settings", site_settings, CACHE_TTL_SECONDS)

        nav_links = cache.get("cc:nav_links")
        if nav_links is None:
            nav_links = list(NavigationLink.objects.filter(is_active=True))
            cache.set("cc:nav_links", nav_links, CACHE_TTL_SECONDS)

        nav_categories = cache.get("cc:nav_categories")
        if nav_categories is None:
            nav_categories = list(
                Category.objects.filter(is_active=True, parent__isnull=True).order_by(
                    "display_order", "name"
                )[:8]
            )
            cache.set("cc:nav_categories", nav_categories, CACHE_TTL_SECONDS)

        cart_item_count = _get_cart_item_count(request)
        wishlist_product_ids = _get_wishlist_product_ids(request)
    except (OperationalError, ProgrammingError):
        site_settings = None
        nav_links = []
        nav_categories = []
        cart_item_count = 0
        wishlist_product_ids = set()

    return {
        "site_settings": site_settings,
        "header_links": [
            link for link in nav_links if link.location == NavigationLink.Location.HEADER
        ],
        "footer_shop_links": [
            link
            for link in nav_links
            if link.location == NavigationLink.Location.FOOTER_SHOP
        ],
        "footer_support_links": [
            link
            for link in nav_links
            if link.location == NavigationLink.Location.FOOTER_SUPPORT
        ],
        "footer_policy_links": [
            link
            for link in nav_links
            if link.location == NavigationLink.Location.FOOTER_POLICIES
        ],
        "social_links": [
            link for link in nav_links if link.location == NavigationLink.Location.SOCIAL
        ],
        "nav_categories": nav_categories,
        "cart_item_count": cart_item_count,
        "wishlist_product_ids": wishlist_product_ids,
        "wishlist_count": len(wishlist_product_ids),
        "firebase_config": (
            settings.FIREBASE_WEB_CONFIG
            if getattr(settings, "FIREBASE_WEB_CONFIG", {}).get("apiKey")
            and getattr(settings, "FIREBASE_WEB_CONFIG", {}).get("projectId")
            else None
        ),
    }
