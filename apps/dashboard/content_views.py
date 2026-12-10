from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.permissions import staff_required
from apps.core.models import (
    BrandStory,
    NewsletterSubscriber,
    PromotionalBanner,
    SiteSettings,
)
from apps.dashboard.analytics import build_csv_response
from apps.dashboard.forms import (
    BrandStoryForm,
    PromotionalBannerForm,
    SiteSettingsForm,
)
from apps.products.models import Product


@staff_required
def content_hub_view(request):
    """Central Copper Craft CMS hub for banners, featured items, story, store info, and newsletter."""
    banners = PromotionalBanner.objects.all()
    brand_story = BrandStory.objects.filter(is_active=True).first()
    site_settings = SiteSettings.objects.filter(is_active=True).first()
    active_products = Product.objects.filter(
        is_active=True, status=Product.Status.ACTIVE
    ).select_related("category")
    subscriber_count = NewsletterSubscriber.objects.filter(is_active=True).count()

    return render(
        request,
        "dashboard/content_hub.html",
        {
            "banners": banners,
            "brand_story": brand_story,
            "site_settings_obj": site_settings,
            "active_products": active_products,
            "subscriber_count": subscriber_count,
        },
    )


@staff_required
@require_POST
def toggle_featured_product_view(request, product_id):
    """Toggle homepage Featured or Best-Seller flag directly from the CMS hub."""
    product = get_object_or_404(Product, pk=product_id)
    flag = request.POST.get("flag", "is_featured")
    if flag == "is_best_seller":
        product.is_best_seller = not product.is_best_seller
        product.save(update_fields=["is_best_seller", "updated_at"])
        label = "Best Seller" if product.is_best_seller else "Standard"
    else:
        product.is_featured = not product.is_featured
        product.save(update_fields=["is_featured", "updated_at"])
        label = "Featured" if product.is_featured else "Unfeatured"

    messages.success(request, f"Updated '{product.name}' ({label}).")
    return redirect("dashboard:content_hub")


@staff_required
def promo_banner_create_view(request):
    if request.method == "POST":
        form = PromotionalBannerForm(request.POST, request.FILES)
        if form.is_valid():
            banner = form.save()
            messages.success(request, f"Promotional banner '{banner.title}' created.")
            return redirect("dashboard:content_hub")
        messages.error(request, "Please correct the promotional banner fields.")
    else:
        form = PromotionalBannerForm()

    return render(
        request,
        "dashboard/cms_form.html",
        {"form": form, "page_title": "Add Promotional Banner"},
    )


@staff_required
def promo_banner_edit_view(request, banner_id):
    banner = get_object_or_404(PromotionalBanner, pk=banner_id)
    if request.method == "POST":
        form = PromotionalBannerForm(request.POST, request.FILES, instance=banner)
        if form.is_valid():
            form.save()
            messages.success(request, f"Updated promotional banner '{banner.title}'.")
            return redirect("dashboard:content_hub")
        messages.error(request, "Please correct the promotional banner fields.")
    else:
        form = PromotionalBannerForm(instance=banner)

    return render(
        request,
        "dashboard/cms_form.html",
        {"form": form, "page_title": f"Edit Banner: {banner.title}"},
    )


@staff_required
@require_POST
def promo_banner_toggle_view(request, banner_id):
    banner = get_object_or_404(PromotionalBanner, pk=banner_id)
    banner.is_active = not banner.is_active
    banner.save(update_fields=["is_active", "updated_at"])
    messages.success(
        request,
        f"Banner '{banner.title}' {'activated' if banner.is_active else 'deactivated'}.",
    )
    return redirect("dashboard:content_hub")


@staff_required
def brand_story_edit_view(request):
    """Edit About-page & homepage BrandStory content."""
    story = BrandStory.objects.filter(is_active=True).first()
    if request.method == "POST":
        form = BrandStoryForm(request.POST, request.FILES, instance=story)
        if form.is_valid():
            form.save()
            messages.success(request, "About & craftsmanship story updated.")
            return redirect("dashboard:content_hub")
        messages.error(request, "Please correct the brand story fields.")
    else:
        form = BrandStoryForm(instance=story)

    return render(
        request,
        "dashboard/cms_form.html",
        {"form": form, "page_title": "Edit Brand Story & About Content"},
    )


@staff_required
def site_settings_edit_view(request):
    """Edit global storefront contact details and store configuration."""
    settings_obj = SiteSettings.objects.filter(is_active=True).first()
    if request.method == "POST":
        form = SiteSettingsForm(request.POST, instance=settings_obj)
        if form.is_valid():
            form.save()
            messages.success(request, "Store information and contact details saved.")
            return redirect("dashboard:content_hub")
        messages.error(request, "Please correct the store settings fields.")
    else:
        form = SiteSettingsForm(instance=settings_obj)

    return render(
        request,
        "dashboard/cms_form.html",
        {"form": form, "page_title": "Store Contact & Global Settings"},
    )


@staff_required
def newsletter_subscribers_view(request):
    """Search, manage, and export newsletter subscribers."""
    subscribers = NewsletterSubscriber.objects.all()
    q = (request.GET.get("q") or "").strip()
    if q:
        subscribers = subscribers.filter(Q(email__icontains=q))

    if request.GET.get("export") == "csv":
        headers = ["Email", "Active", "Subscribed At"]
        rows = [
            [s.email, "Yes" if s.is_active else "No", s.created_at.strftime("%Y-%m-%d %H:%M")]
            for s in subscribers
        ]
        return build_csv_response("copper_craft_newsletter_subscribers.csv", headers, rows)

    return render(
        request,
        "dashboard/newsletter_list.html",
        {"subscribers": subscribers, "query": q},
    )


@staff_required
@require_POST
def newsletter_toggle_view(request, subscriber_id):
    sub = get_object_or_404(NewsletterSubscriber, pk=subscriber_id)
    sub.is_active = not sub.is_active
    sub.save(update_fields=["is_active", "updated_at"])
    messages.success(request, f"Updated subscription status for {sub.email}.")
    return redirect("dashboard:newsletter_list")
