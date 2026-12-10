from django import forms
from django.core.exceptions import ValidationError
from django.forms import inlineformset_factory
from django.utils.text import slugify

from apps.core.models import BrandStory, PromotionalBanner, SiteSettings
from apps.products.models import (
    Product,
    ProductCategory,
    ProductSpecification,
    ProductTag,
)


class DashboardProductFilterForm(forms.Form):
    """Search, filter, and sort form for staff product management."""

    SORT_CHOICES = [
        ("-created_at", "Newest First"),
        ("name", "Name (A–Z)"),
        ("regular_price", "Price: Low to High"),
        ("-regular_price", "Price: High to Low"),
        ("stock_quantity", "Stock: Low to High"),
    ]

    q = forms.CharField(
        required=False,
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "Search name, SKU, or description..."}
        ),
    )
    category = forms.ModelChoiceField(
        required=False,
        queryset=ProductCategory.objects.all(),
        empty_label="All Categories",
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    status = forms.ChoiceField(
        required=False,
        choices=[("", "All Statuses")] + list(Product.Status.choices),
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    low_stock = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-checkbox"}),
    )
    sort = forms.ChoiceField(
        required=False,
        choices=SORT_CHOICES,
        widget=forms.Select(attrs={"class": "form-control"}),
    )


class DashboardProductForm(forms.ModelForm):
    """User-friendly product creation and editing form for store managers."""

    slug = forms.SlugField(
        required=False,
        max_length=200,
        help_text="Leave blank to generate automatically from product name.",
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    available_stock = forms.IntegerField(
        min_value=0,
        initial=0,
        label="Available Stock Quantity",
        widget=forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
    )
    low_stock_threshold = forms.IntegerField(
        min_value=0,
        initial=5,
        label="Low-Stock Alert Threshold",
        widget=forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
    )
    allow_backorder = forms.BooleanField(
        required=False,
        label="Allow backorders when stock reaches zero",
        widget=forms.CheckboxInput(attrs={"class": "form-checkbox"}),
    )

    class Meta:
        model = Product
        fields = [
            "name",
            "sku",
            "slug",
            "category",
            "tags",
            "short_description",
            "full_description",
            "regular_price",
            "sale_price",
            "is_taxable",
            "tax_rate",
            "weight_grams",
            "dimensions",
            "capacity_ml",
            "finish_type",
            "material_details",
            "care_instructions",
            "is_featured",
            "is_best_seller",
            "seo_title",
            "meta_description",
            "status",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "sku": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., CC-POT-5000"}),
            "category": forms.Select(attrs={"class": "form-control"}),
            "tags": forms.CheckboxSelectMultiple(),
            "short_description": forms.TextInput(attrs={"class": "form-control"}),
            "full_description": forms.Textarea(attrs={"class": "form-control", "rows": 5}),
            "regular_price": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0.01"}),
            "sale_price": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0.01"}),
            "is_taxable": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
            "tax_rate": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0", "max": "100"}),
            "weight_grams": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "dimensions": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., 20 cm x 20 cm x 28 cm"}),
            "capacity_ml": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "finish_type": forms.TextInput(attrs={"class": "form-control", "placeholder": "Hammered, Satin, Matte"}),
            "material_details": forms.TextInput(attrs={"class": "form-control"}),
            "care_instructions": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "is_featured": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
            "is_best_seller": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
            "seo_title": forms.TextInput(attrs={"class": "form-control"}),
            "meta_description": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "status": forms.Select(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tags"].queryset = ProductTag.objects.filter(is_active=True)
        if self.instance and self.instance.pk:
            stock_item = getattr(self.instance, "stock", None)
            if stock_item is not None:
                self.fields["available_stock"].initial = stock_item.quantity_on_hand
                self.fields["low_stock_threshold"].initial = stock_item.low_stock_threshold
                self.fields["allow_backorder"].initial = stock_item.allow_backorder
            else:
                self.fields["available_stock"].initial = self.instance.stock_quantity

    def clean_sku(self):
        sku = (self.cleaned_data.get("sku") or "").strip().upper()
        qs = Product.objects.filter(sku__iexact=sku)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("A product with this SKU already exists.")
        return sku

    def clean_slug(self):
        raw_slug = (self.cleaned_data.get("slug") or "").strip()
        name = (self.cleaned_data.get("name") or "").strip()
        base_slug = slugify(raw_slug or name) or "copper-product"
        candidate = base_slug
        counter = 1
        qs = Product.objects.all()
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if raw_slug and qs.filter(slug=raw_slug).exists():
            raise ValidationError("This URL slug is already in use by another product.")
        while qs.filter(slug=candidate).exists():
            counter += 1
            candidate = f"{base_slug}-{counter}"
        return candidate


ProductSpecificationFormSet = inlineformset_factory(
    Product,
    ProductSpecification,
    fields=("label", "value", "display_order"),
    extra=2,
    can_delete=True,
    widgets={
        "label": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Handle Material"}),
        "value": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., Solid Cast Brass"}),
        "display_order": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
    },
)


class DashboardCategoryForm(forms.ModelForm):
    """Create and edit ProductCategory records."""

    slug = forms.SlugField(
        required=False,
        max_length=140,
        help_text="Leave blank to generate automatically from category name.",
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )

    class Meta:
        model = ProductCategory
        fields = ["name", "slug", "parent", "description", "image", "display_order", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "parent": forms.Select(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "image": forms.ClearableFileInput(attrs={"class": "form-control"}),
            "display_order": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["parent"].queryset = ProductCategory.objects.exclude(pk=self.instance.pk)

    def clean_slug(self):
        raw_slug = (self.cleaned_data.get("slug") or "").strip()
        name = (self.cleaned_data.get("name") or "").strip()
        base_slug = slugify(raw_slug or name) or "category"
        qs = ProductCategory.objects.all()
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if raw_slug and qs.filter(slug=raw_slug).exists():
            raise ValidationError("This category slug is already in use.")
        candidate = base_slug
        counter = 1
        while qs.filter(slug=candidate).exists():
            counter += 1
            candidate = f"{base_slug}-{counter}"
        return candidate


class StockAdjustmentForm(forms.Form):
    """Staff inventory adjustment form with mandatory audit reason."""

    MODE_CHOICES = [
        ("add", "Add Stock (+)"),
        ("deduct", "Deduct Stock (-)"),
        ("set", "Set Exact On-Hand Quantity"),
    ]

    adjustment_mode = forms.ChoiceField(
        choices=MODE_CHOICES,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    quantity = forms.IntegerField(
        min_value=0,
        widget=forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
    )
    reason = forms.CharField(
        min_length=3,
        max_length=255,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., Received workshop batch #42 or damaged inspection",
            }
        ),
    )
    low_stock_threshold = forms.IntegerField(
        min_value=0,
        widget=forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
    )
    allow_backorder = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-checkbox"}),
    )


class DateRangeFilterForm(forms.Form):
    """Selectable date range and granularity filter for analytics and reports."""

    GRANULARITY_CHOICES = [
        ("daily", "Daily"),
        ("monthly", "Monthly"),
        ("yearly", "Yearly"),
    ]

    date_from = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )
    date_to = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )
    granularity = forms.ChoiceField(
        required=False,
        choices=GRANULARITY_CHOICES,
        widget=forms.Select(attrs={"class": "form-control"}),
    )


class PromotionalBannerForm(forms.ModelForm):
    """Manage homepage promotional banners."""

    class Meta:
        model = PromotionalBanner
        fields = [
            "eyebrow",
            "title",
            "subtitle",
            "promo_code",
            "cta_label",
            "cta_url_name",
            "cta_custom_path",
            "background_image",
            "display_order",
            "is_active",
        ]
        widgets = {
            "eyebrow": forms.TextInput(attrs={"class": "form-control"}),
            "title": forms.TextInput(attrs={"class": "form-control"}),
            "subtitle": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "promo_code": forms.TextInput(attrs={"class": "form-control"}),
            "cta_label": forms.TextInput(attrs={"class": "form-control"}),
            "cta_url_name": forms.TextInput(attrs={"class": "form-control"}),
            "cta_custom_path": forms.TextInput(attrs={"class": "form-control"}),
            "background_image": forms.ClearableFileInput(attrs={"class": "form-control"}),
            "display_order": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
        }


class BrandStoryForm(forms.ModelForm):
    """Manage About-page and homepage brand craftsmanship narrative."""

    class Meta:
        model = BrandStory
        fields = [
            "eyebrow",
            "headline",
            "narrative",
            "craftsmanship_quote",
            "image",
            "cta_label",
            "cta_url_name",
            "is_active",
        ]
        widgets = {
            "eyebrow": forms.TextInput(attrs={"class": "form-control"}),
            "headline": forms.TextInput(attrs={"class": "form-control"}),
            "narrative": forms.Textarea(attrs={"class": "form-control", "rows": 5}),
            "craftsmanship_quote": forms.TextInput(attrs={"class": "form-control"}),
            "image": forms.ClearableFileInput(attrs={"class": "form-control"}),
            "cta_label": forms.TextInput(attrs={"class": "form-control"}),
            "cta_url_name": forms.TextInput(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
        }


class SiteSettingsForm(forms.ModelForm):
    """Manage storefront contact details, currency, and global info."""

    class Meta:
        model = SiteSettings
        fields = [
            "site_name",
            "tagline",
            "announcement_text",
            "announcement_url",
            "contact_email",
            "contact_phone",
            "business_address",
            "business_hours",
            "currency_symbol",
            "currency_code",
            "free_shipping_threshold",
            "footer_about_text",
            "copyright_holder",
            "is_active",
        ]
        widgets = {
            "site_name": forms.TextInput(attrs={"class": "form-control"}),
            "tagline": forms.TextInput(attrs={"class": "form-control"}),
            "announcement_text": forms.TextInput(attrs={"class": "form-control"}),
            "announcement_url": forms.TextInput(attrs={"class": "form-control"}),
            "contact_email": forms.EmailInput(attrs={"class": "form-control"}),
            "contact_phone": forms.TextInput(attrs={"class": "form-control"}),
            "business_address": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "business_hours": forms.TextInput(attrs={"class": "form-control"}),
            "currency_symbol": forms.TextInput(attrs={"class": "form-control"}),
            "currency_code": forms.TextInput(attrs={"class": "form-control"}),
            "free_shipping_threshold": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "footer_about_text": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "copyright_holder": forms.TextInput(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
        }
