from pathlib import Path, PurePosixPath

from django.conf import settings
from django.contrib import messages
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.views.static import serve as static_serve

from apps.core.forms import ContactInquiryForm, NewsletterForm
from apps.core.ratelimit import rate_limit
from apps.core.models import (
    BrandStory,
    CareGuideItem,
    HeroBanner,
    NewsletterSubscriber,
    PolicyPage,
    PromotionalBanner,
    ValueProposition,
)
from apps.products.models import Category, Product, ProductImage
from apps.reviews.models import ProductReview


def home(request):
    """Render the 11-section luxury Copper Craft storefront from live DB data."""
    hero_banner = HeroBanner.objects.filter(is_active=True).first()
    featured_categories = Category.objects.filter(
        is_active=True, parent__isnull=True
    ).order_by("display_order", "name")[:6]

    best_sellers = (
        Product.objects.filter(
            is_active=True, status=Product.Status.ACTIVE, is_best_seller=True
        )
        .select_related("category", "stock")
        .prefetch_related("images")[:4]
    )
    if not best_sellers:
        best_sellers = (
            Product.objects.filter(is_active=True, status=Product.Status.ACTIVE)
            .select_related("category", "stock")
            .prefetch_related("images")[:4]
        )

    featured_products = (
        Product.objects.filter(
            is_active=True, status=Product.Status.ACTIVE, is_featured=True
        )
        .select_related("category", "stock")
        .prefetch_related("images")[:8]
    )
    if not featured_products:
        featured_products = (
            Product.objects.filter(is_active=True, status=Product.Status.ACTIVE)
            .select_related("category", "stock")
            .prefetch_related("images")[:8]
        )

    brand_story = BrandStory.objects.filter(is_active=True).first()
    value_propositions = ValueProposition.objects.filter(is_active=True)[:4]
    care_items = CareGuideItem.objects.filter(is_active=True)[:4]
    approved_reviews = (
        ProductReview.objects.filter(is_approved=True)
        .select_related("user", "product")
        .order_by("-is_verified_purchase", "-created_at")[:6]
    )
    promo_banner = PromotionalBanner.objects.filter(is_active=True).first()

    context = {
        "hero_banner": hero_banner,
        "featured_categories": featured_categories,
        "best_sellers": best_sellers,
        "featured_products": featured_products,
        "brand_story": brand_story,
        "value_propositions": value_propositions,
        "care_items": care_items,
        "approved_reviews": approved_reviews,
        "promo_banner": promo_banner,
        "newsletter_form": NewsletterForm(),
    }
    return render(request, "core/home.html", context)


def about(request):
    """Render the brand story and craftsmanship page."""
    brand_story = BrandStory.objects.filter(is_active=True).first()
    value_propositions = ValueProposition.objects.filter(is_active=True)
    care_items = CareGuideItem.objects.filter(is_active=True)
    return render(
        request,
        "core/about.html",
        {
            "brand_story": brand_story,
            "value_propositions": value_propositions,
            "care_items": care_items,
        },
    )


@rate_limit("contact", max_requests=5, window_seconds=600)
def contact(request):
    """Handle contact inquiry form submissions with friendly feedback."""
    if request.method == "POST":
        form = ContactInquiryForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(
                request,
                "Thank you for reaching out. Our team has received your inquiry.",
            )
            return redirect("core:contact")
        messages.error(
            request,
            "Please review the highlighted fields and try submitting again.",
        )
    else:
        form = ContactInquiryForm()

    return render(request, "core/contact.html", {"form": form})


@require_POST
@rate_limit("newsletter", max_requests=10, window_seconds=600)
def newsletter_subscribe(request):
    """Persist newsletter email subscriptions with duplicate-safe feedback."""
    email = (request.POST.get("email") or "").strip().lower()
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    existing = NewsletterSubscriber.objects.filter(email=email).first()
    if existing:
        if not existing.is_active:
            existing.is_active = True
            existing.save(update_fields=["is_active", "updated_at"])
            msg = "Your newsletter subscription has been reactivated."
            status = "success"
        else:
            msg = "This email is already subscribed to our journal and releases."
            status = "info"
        if is_ajax:
            return JsonResponse({"ok": True, "status": status, "message": msg})
        messages.info(request, msg)
        return redirect("core:home")

    form = NewsletterForm({"email": email})
    if form.is_valid():
        form.save()
        msg = "Welcome! You are subscribed to seasonal dispatches and care notes."
        if is_ajax:
            return JsonResponse({"ok": True, "status": "success", "message": msg})
        messages.success(request, msg)
    else:
        msg = "Please enter a valid email address."
        if is_ajax:
            return JsonResponse({"ok": False, "status": "error", "message": msg}, status=400)
        messages.error(request, msg)

    return redirect("core:home")


def policy_detail(request, slug):
    """Display an admin-managed store policy page."""
    policy = get_object_or_404(PolicyPage, slug=slug, is_active=True)
    return render(request, "core/policy_detail.html", {"policy": policy})


def error_400(request, exception=None):
    return render(request, "errors/400.html", status=400)


def error_403(request, exception=None):
    return render(request, "errors/403.html", status=403)


def error_404(request, exception=None):
    return render(request, "errors/404.html", status=404)


def error_500(request):
    return render(request, "errors/500.html", status=500)


PUBLIC_MEDIA_PREFIXES = (
    "products/",
    "categories/",
    "story/",
    "banners/",
    "payments/qr_codes/",
)

SEEDED_MEDIA_FALLBACK_ALIASES = {
    "kaivan-shah-upi-qr.jpg": "upi-qr-default.jpg",
    "copper-water-pots.jpg": "cat-copper-water-pots.jpg",
    "copper-bottles.jpg": "cat-copper-bottles.jpg",
    "copper-jugs.jpg": "cat-copper-jugs.jpg",
    "copper-glasses.jpg": "cat-copper-glasses.jpg",
    "copper-utensils.jpg": "cat-copper-utensils.jpg",
}


def _resolve_static_image_subpath(normalized: str) -> str | None:
    """Resolve a public media path (including UUID-named seeded files) to a bundled static/images subpath."""
    static_images_root = Path(settings.BASE_DIR) / "static" / "images"

    if (static_images_root / normalized).is_file():
        return normalized

    filename = PurePosixPath(normalized).name
    mapped_name = SEEDED_MEDIA_FALLBACK_ALIASES.get(filename, filename)
    if (static_images_root / mapped_name).is_file():
        return mapped_name
    if (static_images_root / "products" / mapped_name).is_file():
        return f"products/{mapped_name}"

    # Look up UUID-renamed seeded database records so every product/category/QR maps dynamically
    if normalized.startswith("products/"):
        prod_img = (
            ProductImage.objects.select_related("product", "product__category")
            .filter(image=normalized)
            .first()
        )
        if prod_img and prod_img.product:
            sku = (prod_img.product.sku or "").strip().lower()
            if sku.startswith("cc-wp-"):
                return f"products/{sku}.jpg"
            if prod_img.product.category:
                return f"cat-{prod_img.product.category.slug}.jpg"
    elif normalized.startswith("categories/"):
        cat = Category.objects.filter(image=normalized).first()
        if cat:
            return f"cat-{cat.slug}.jpg"
    elif normalized.startswith("story/"):
        return "brand-story-craft.jpg"
    elif normalized.startswith("payments/qr_codes/"):
        return "upi-qr-default.jpg"

    if getattr(settings, "IS_VERCEL", False):
        if mapped_name.startswith("cc-wp-"):
            return f"products/{mapped_name}"
        if mapped_name.startswith(("cat-", "brand-story-", "upi-qr-", "hero-")):
            return mapped_name
    return None


def serve_public_media(request, path):
    """Serve public storefront/QR media in production while blocking private screenshots."""
    normalized = path.replace("\\", "/").lstrip("/")
    if not normalized or ".." in PurePosixPath(normalized).parts:
        raise Http404("Invalid media path.")
    if not any(normalized.startswith(prefix) for prefix in PUBLIC_MEDIA_PREFIXES):
        raise Http404("Media resource not publicly accessible.")

    media_root = Path(settings.MEDIA_ROOT)
    if (media_root / normalized).is_file():
        return static_serve(request, normalized, document_root=media_root)

    static_subpath = _resolve_static_image_subpath(normalized)
    if static_subpath:
        static_images_root = Path(settings.BASE_DIR) / "static" / "images"
        if (static_images_root / static_subpath).is_file():
            return static_serve(request, static_subpath, document_root=static_images_root)
        if getattr(settings, "IS_VERCEL", False):
            static_url = settings.STATIC_URL.rstrip("/")
            return redirect(f"{static_url}/images/{static_subpath}")

    return static_serve(request, normalized, document_root=media_root)
