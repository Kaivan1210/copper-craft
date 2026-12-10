from django import forms
from django.core.exceptions import ValidationError

from apps.orders.models import Order, Shipment, ShippingSettings


class CheckoutOrderForm(forms.ModelForm):
    """Shipping details collected during checkout (when adding a new address)."""

    save_address = forms.BooleanField(
        required=False,
        initial=True,
        label="Save this delivery address to my account",
        widget=forms.CheckboxInput(attrs={"class": "form-checkbox"}),
    )

    class Meta:
        model = Order
        fields = [
            "email",
            "shipping_full_name",
            "shipping_phone",
            "shipping_address_line1",
            "shipping_address_line2",
            "shipping_city",
            "shipping_state",
            "shipping_postal_code",
            "shipping_country",
            "notes",
        ]
        widgets = {
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "shipping_full_name": forms.TextInput(attrs={"class": "form-control"}),
            "shipping_phone": forms.TextInput(attrs={"class": "form-control"}),
            "shipping_address_line1": forms.TextInput(attrs={"class": "form-control"}),
            "shipping_address_line2": forms.TextInput(attrs={"class": "form-control"}),
            "shipping_city": forms.TextInput(attrs={"class": "form-control"}),
            "shipping_state": forms.TextInput(attrs={"class": "form-control"}),
            "shipping_postal_code": forms.TextInput(attrs={"class": "form-control"}),
            "shipping_country": forms.TextInput(attrs={"class": "form-control"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }


class DashboardOrderFilterForm(forms.Form):
    """Staff search and filter form for order management."""

    q = forms.CharField(
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Order #, email, name, or tracking #...",
            }
        ),
    )
    status = forms.ChoiceField(
        required=False,
        choices=[("", "All Statuses")] + list(Order.Status.choices),
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    date_from = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )
    date_to = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
    )


class StaffShipmentUpdateForm(forms.ModelForm):
    """Staff form for updating permitted order transitions and shipment tracking."""

    order_status = forms.ChoiceField(
        choices=Order.Status.choices,
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    status_note = forms.CharField(
        required=False,
        max_length=255,
        label="Status Update Note",
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "Optional customer/internal note"}
        ),
    )

    class Meta:
        model = Shipment
        fields = [
            "status",
            "carrier_name",
            "tracking_number",
            "tracking_url",
            "staff_notes",
        ]
        widgets = {
            "status": forms.Select(attrs={"class": "form-control"}),
            "carrier_name": forms.TextInput(attrs={"class": "form-control"}),
            "tracking_number": forms.TextInput(attrs={"class": "form-control"}),
            "tracking_url": forms.URLInput(attrs={"class": "form-control"}),
            "staff_notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }

    def __init__(self, *args, order: Order | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.order_obj = order or (self.instance.order if self.instance and self.instance.pk else None)
        if self.order_obj:
            self.fields["order_status"].choices = self.order_obj.allowed_next_statuses

    def clean_order_status(self):
        new_status = self.cleaned_data["order_status"]
        if self.order_obj and not self.order_obj.can_transition_to(new_status):
            raise ValidationError(
                f"Cannot transition order from '{self.order_obj.get_status_display()}' to '{dict(Order.Status.choices).get(new_status, new_status)}'."
            )
        return new_status


class ShippingSettingsForm(forms.ModelForm):
    """Staff form for configuring storefront shipping rates and delivery windows."""

    class Meta:
        model = ShippingSettings
        fields = [
            "name",
            "carrier_name",
            "standard_rate",
            "free_shipping_threshold",
            "estimated_min_days",
            "estimated_max_days",
            "dispatch_notes",
            "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "carrier_name": forms.TextInput(attrs={"class": "form-control"}),
            "standard_rate": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "free_shipping_threshold": forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "min": "0"}),
            "estimated_min_days": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
            "estimated_max_days": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
            "dispatch_notes": forms.TextInput(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
        }
