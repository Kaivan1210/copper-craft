from django.contrib import admin

from apps.core.models import (
    BrandStory,
    CareGuideItem,
    ContactInquiry,
    HeroBanner,
    NavigationLink,
    NewsletterSubscriber,
    PolicyPage,
    PromotionalBanner,
    SiteSettings,
    ValueProposition,
)


@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    list_display = ("site_name", "contact_email", "currency_code", "is_active", "updated_at")
    list_filter = ("is_active", "currency_code")


@admin.register(NavigationLink)
class NavigationLinkAdmin(admin.ModelAdmin):
    list_display = ("label", "location", "url_name", "custom_path", "display_order", "is_active")
    list_filter = ("location", "is_active")
    list_editable = ("display_order", "is_active")


@admin.register(HeroBanner)
class HeroBannerAdmin(admin.ModelAdmin):
    list_display = ("headline", "cta_label", "display_order", "is_active")
    list_filter = ("is_active",)
    list_editable = ("display_order", "is_active")


@admin.register(BrandStory)
class BrandStoryAdmin(admin.ModelAdmin):
    list_display = ("headline", "eyebrow", "is_active", "updated_at")
    list_filter = ("is_active",)


@admin.register(CareGuideItem)
class CareGuideItemAdmin(admin.ModelAdmin):
    list_display = ("step_label", "title", "display_order", "is_active")
    list_filter = ("is_active",)
    list_editable = ("display_order", "is_active")


@admin.register(PromotionalBanner)
class PromotionalBannerAdmin(admin.ModelAdmin):
    list_display = ("title", "promo_code", "display_order", "is_active")
    list_filter = ("is_active",)
    list_editable = ("display_order", "is_active")


@admin.register(ValueProposition)
class ValuePropositionAdmin(admin.ModelAdmin):
    list_display = ("title", "badge_label", "display_order", "is_active")
    list_filter = ("is_active",)
    list_editable = ("display_order", "is_active")


@admin.register(NewsletterSubscriber)
class NewsletterSubscriberAdmin(admin.ModelAdmin):
    list_display = ("email", "is_active", "created_at")
    list_filter = ("is_active", "created_at")
    search_fields = ("email",)


@admin.register(PolicyPage)
class PolicyPageAdmin(admin.ModelAdmin):
    list_display = ("title", "slug", "is_active", "updated_at")
    prepopulated_fields = {"slug": ("title",)}
    list_filter = ("is_active",)


@admin.register(ContactInquiry)
class ContactInquiryAdmin(admin.ModelAdmin):
    list_display = ("subject", "full_name", "email", "is_resolved", "created_at")
    list_filter = ("is_resolved", "created_at")
    search_fields = ("full_name", "email", "subject", "message")
    list_editable = ("is_resolved",)
