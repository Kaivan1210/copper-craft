from django import forms

from apps.cart.models import Coupon


class ApplyCouponForm(forms.Form):
    """Form for applying a promotional coupon code in the cart."""

    code = forms.CharField(
        max_length=40,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Enter coupon code",
                "aria-label": "Coupon code",
            }
        ),
    )


class DashboardCouponForm(forms.ModelForm):
    """Store manager form for creating and editing coupons."""

    class Meta:
        model = Coupon
        fields = [
            "code",
            "description",
            "discount_type",
            "discount_value",
            "max_discount_amount",
            "min_order_amount",
            "valid_from",
            "valid_until",
            "usage_limit",
            "per_customer_limit",
            "is_active",
        ]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g., COPPER10"}),
            "description": forms.TextInput(attrs={"class": "form-control"}),
            "discount_type": forms.Select(attrs={"class": "form-control"}),
            "discount_value": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0.01"}),
            "max_discount_amount": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0.01"}),
            "min_order_amount": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0.00"}),
            "valid_from": forms.DateTimeInput(attrs={"class": "form-control", "type": "datetime-local"}),
            "valid_until": forms.DateTimeInput(attrs={"class": "form-control", "type": "datetime-local"}),
            "usage_limit": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
            "per_customer_limit": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
        }
