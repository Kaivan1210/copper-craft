from django.db import models
from django.urls import NoReverseMatch, reverse


class TimeStampedModel(models.Model):
    """Abstract base model providing audit timestamps for all domain models."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SiteSettings(TimeStampedModel):
    """Database-driven global storefront configuration (no hardcoded template copy)."""

    site_name = models.CharField(max_length=120)
    tagline = models.CharField(max_length=255, blank=True)
    announcement_text = models.CharField(max_length=255, blank=True)
    announcement_url = models.CharField(max_length=255, blank=True)
    contact_email = models.EmailField()
    contact_phone = models.CharField(max_length=40, blank=True)
    business_address = models.TextField(blank=True)
    business_hours = models.CharField(max_length=160, blank=True)
    currency_symbol = models.CharField(max_length=8, default="₹")
    currency_code = models.CharField(max_length=8, default="INR")
    free_shipping_threshold = models.DecimalField(
        max_digits=10, decimal_places=2, default=0
    )
    footer_about_text = models.TextField(blank=True)
    copyright_holder = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Site Settings"
        verbose_name_plural = "Site Settings"
        ordering = ["-is_active", "-updated_at"]

    def __str__(self) -> str:
        return self.site_name


class NavigationLink(TimeStampedModel):
    """Managed navigation links for header and footer sections."""

    class Location(models.TextChoices):
        HEADER = "header", "Header Navigation"
        FOOTER_SHOP = "footer_shop", "Footer — Shop"
        FOOTER_SUPPORT = "footer_support", "Footer — Support"
        FOOTER_POLICIES = "footer_policies", "Footer — Policies"
        SOCIAL = "social", "Social Links"

    label = models.CharField(max_length=80)
    url_name = models.CharField(
        max_length=120,
        blank=True,
        help_text="Django named URL (e.g., products:product_list).",
    )
    custom_path = models.CharField(
        max_length=255,
        blank=True,
        help_text="Fallback relative path or URL if url_name is empty.",
    )
    location = models.CharField(
        max_length=24, choices=Location.choices, default=Location.HEADER
    )
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["location", "display_order", "label"]

    def __str__(self) -> str:
        return f"{self.label} ({self.get_location_display()})"

    def get_href(self) -> str:
        if self.url_name:
            try:
                return reverse(self.url_name)
            except NoReverseMatch:
                pass
        return self.custom_path or "#"


class HeroBanner(TimeStampedModel):
    """Database-driven hero banner for the storefront home page."""

    eyebrow = models.CharField(max_length=100, blank=True)
    headline = models.CharField(max_length=180)
    subheadline = models.TextField(blank=True)
    cta_label = models.CharField(max_length=60, blank=True)
    cta_url_name = models.CharField(max_length=120, blank=True)
    cta_custom_path = models.CharField(max_length=255, blank=True)
    image = models.ImageField(upload_to="banners/", blank=True, null=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "-created_at"]

    def __str__(self) -> str:
        return self.headline

    def get_cta_href(self) -> str:
        if self.cta_url_name:
            try:
                return reverse(self.cta_url_name)
            except NoReverseMatch:
                pass
        return self.cta_custom_path or "#"


class ValueProposition(TimeStampedModel):
    """Highlight cards displayed on the storefront (craftsmanship, purity, care)."""

    badge_label = models.CharField(max_length=40, blank=True)
    title = models.CharField(max_length=120)
    description = models.TextField()
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "title"]

    def __str__(self) -> str:
        return self.title


class ContactInquiry(TimeStampedModel):
    """Customer contact messages persisted in MySQL."""

    full_name = models.CharField(max_length=120)
    email = models.EmailField()
    subject = models.CharField(max_length=160)
    message = models.TextField()
    is_resolved = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = "Contact Inquiries"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.subject} — {self.email}"


class BrandStory(TimeStampedModel):
    """Editorial brand story and craftsmanship section managed in Django Admin."""

    eyebrow = models.CharField(max_length=100, blank=True)
    headline = models.CharField(max_length=180)
    narrative = models.TextField()
    craftsmanship_quote = models.CharField(max_length=255, blank=True)
    image = models.ImageField(upload_to="story/", blank=True, null=True)
    cta_label = models.CharField(max_length=60, blank=True)
    cta_url_name = models.CharField(max_length=120, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "Brand Stories"
        ordering = ["-is_active", "-updated_at"]

    def __str__(self) -> str:
        return self.headline

    def get_cta_href(self) -> str:
        if self.cta_url_name:
            try:
                return reverse(self.cta_url_name)
            except NoReverseMatch:
                pass
        return "#"


class CareGuideItem(TimeStampedModel):
    """Material specifications and copper care steps (non-medical)."""

    step_label = models.CharField(max_length=24, blank=True)
    title = models.CharField(max_length=120)
    description = models.TextField()
    material_note = models.CharField(max_length=160, blank=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "title"]

    def __str__(self) -> str:
        return self.title


class PromotionalBanner(TimeStampedModel):
    """Admin-managed promotional banner for seasonal offers or releases."""

    eyebrow = models.CharField(max_length=100, blank=True)
    title = models.CharField(max_length=180)
    subtitle = models.TextField(blank=True)
    promo_code = models.CharField(max_length=40, blank=True)
    cta_label = models.CharField(max_length=60, blank=True)
    cta_url_name = models.CharField(max_length=120, blank=True)
    cta_custom_path = models.CharField(max_length=255, blank=True)
    background_image = models.ImageField(upload_to="promos/", blank=True, null=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "-updated_at"]

    def __str__(self) -> str:
        return self.title

    def get_cta_href(self) -> str:
        if self.cta_url_name:
            try:
                return reverse(self.cta_url_name)
            except NoReverseMatch:
                pass
        return self.cta_custom_path or "#"


class NewsletterSubscriber(TimeStampedModel):
    """Newsletter email subscriber list."""

    email = models.EmailField(unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.email


class PolicyPage(TimeStampedModel):
    """Database-managed store policy pages (Shipping, Care, Privacy, Terms)."""

    title = models.CharField(max_length=140)
    slug = models.SlugField(max_length=160, unique=True)
    summary = models.CharField(max_length=255, blank=True)
    content = models.TextField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["title"]

    def __str__(self) -> str:
        return self.title

    def get_absolute_url(self) -> str:
        return reverse("core:policy_detail", kwargs={"slug": self.slug})
