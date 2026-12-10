from django import forms
from django.core.exceptions import ValidationError


class ProductFilterForm(forms.Form):
    """Search, filter, and sort form for the dynamic product catalog."""

    SORT_CHOICES = [
        ("featured", "Featured"),
        ("newest", "Newest Arrivals"),
        ("price_asc", "Price: Low to High"),
        ("price_desc", "Price: High to Low"),
        ("popularity", "Most Popular"),
    ]

    q = forms.CharField(
        required=False,
        label="Search",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Search name, SKU, or description...",
            }
        ),
    )
    min_price = forms.DecimalField(
        required=False,
        min_value=0,
        decimal_places=2,
        label="Min Price",
        widget=forms.NumberInput(
            attrs={"class": "form-control", "placeholder": "Min ₹", "step": "0.01", "min": "0"}
        ),
    )
    max_price = forms.DecimalField(
        required=False,
        min_value=0,
        decimal_places=2,
        label="Max Price",
        widget=forms.NumberInput(
            attrs={"class": "form-control", "placeholder": "Max ₹", "step": "0.01", "min": "0"}
        ),
    )
    in_stock = forms.BooleanField(
        required=False,
        label="In stock only",
        widget=forms.CheckboxInput(attrs={"class": "form-checkbox"}),
    )
    featured = forms.BooleanField(
        required=False,
        label="Featured only",
        widget=forms.CheckboxInput(attrs={"class": "form-checkbox"}),
    )
    tag = forms.CharField(required=False, widget=forms.HiddenInput())
    sort = forms.ChoiceField(
        required=False,
        choices=SORT_CHOICES,
        widget=forms.Select(attrs={"class": "form-control"}),
    )

    def clean(self):
        cleaned = super().clean()
        min_p = cleaned.get("min_price")
        max_p = cleaned.get("max_price")
        if min_p is not None and max_p is not None and min_p > max_p:
            raise ValidationError("Minimum price cannot exceed maximum price.")
        return cleaned
