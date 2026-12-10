import re

from django import forms
from django.core.exceptions import ValidationError

from apps.payments.models import Payment, PaymentSettings
from apps.products.validators import validate_product_image


class UpiConfirmationForm(forms.Form):
    """Customer form to submit UPI app used, UTR reference, and optional payment screenshot."""

    METHOD_CHOICES = [
        ("UPI / Google Pay", "Google Pay (GPay)"),
        ("UPI / PhonePe", "PhonePe"),
        ("UPI / Paytm", "Paytm"),
        ("UPI / BHIM & Other", "BHIM / Other UPI App"),
    ]

    payment_method = forms.ChoiceField(
        choices=METHOD_CHOICES,
        label="UPI Application Used",
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    utr_reference = forms.CharField(
        min_length=6,
        max_length=80,
        label="UPI Transaction Reference / UTR Number",
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "e.g., 423198765432",
                "data-utr-input": "true",
            }
        ),
    )
    screenshot = forms.ImageField(
        required=False,
        label="Payment Screenshot (Optional — JPG, PNG, WEBP, max 5 MB)",
        validators=[validate_product_image],
        widget=forms.ClearableFileInput(
            attrs={
                "class": "form-control",
                "accept": ".jpg,.jpeg,.png,.webp",
                "data-screenshot-input": "true",
            }
        ),
    )

    def clean_utr_reference(self):
        utr = (self.cleaned_data.get("utr_reference") or "").strip().upper()
        if not re.match(r"^[A-Z0-9\-_]{6,80}$", utr):
            raise ValidationError(
                "Enter a valid alphanumeric UPI Transaction ID / UTR (6–80 characters)."
            )
        return utr


class PaymentSettingsForm(forms.ModelForm):
    """Admin dashboard form for uploading UPI QR code and configuring merchant & WhatsApp settings."""

    delete_qr_code = forms.BooleanField(
        required=False,
        label="Delete existing QR code image",
        widget=forms.CheckboxInput(attrs={"class": "form-checkbox"}),
    )

    class Meta:
        model = PaymentSettings
        fields = [
            "merchant_name",
            "upi_id",
            "qr_code_image",
            "whatsapp_number",
            "payment_instructions",
            "enable_qr_payment",
            "enable_whatsapp_confirmation",
            "is_active",
        ]
        widgets = {
            "merchant_name": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "Copper Craft"}
            ),
            "upi_id": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "coppercraft@upi"}
            ),
            "qr_code_image": forms.ClearableFileInput(
                attrs={
                    "class": "form-control",
                    "accept": ".jpg,.jpeg,.png,.webp",
                    "data-qr-upload": "true",
                }
            ),
            "whatsapp_number": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "+919876543210"}
            ),
            "payment_instructions": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 4,
                    "placeholder": "Scan the QR code, complete payment, enter your UTR, and send confirmation on WhatsApp.",
                }
            ),
            "enable_qr_payment": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
            "enable_whatsapp_confirmation": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-checkbox"}),
        }


class StaffPaymentVerificationForm(forms.Form):
    """Admin form to manually verify, approve, reject, or refund a UPI payment."""

    DECISION_CHOICES = [
        ("under_verification", "Mark Under Verification"),
        ("approve", "Approve Payment (Verified in Bank/UPI Records)"),
        ("reject", "Reject Payment (Requires Reason)"),
        ("refund_pending", "Mark Refund Pending"),
        ("refunded", "Mark Refunded"),
    ]

    decision = forms.ChoiceField(
        choices=DECISION_CHOICES,
        label="Verification Action",
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    bank_reference_checked = forms.CharField(
        required=False,
        max_length=120,
        label="Bank / UPI Statement Reference Checked",
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "UTR / statement ref matched"}
        ),
    )
    rejection_reason = forms.CharField(
        required=False,
        max_length=255,
        label="Rejection Reason (shown to customer if rejected)",
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "e.g., UTR not found or amount mismatch"}
        ),
    )
    internal_notes = forms.CharField(
        required=False,
        label="Internal Staff Notes",
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}),
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("decision") == "reject" and not (cleaned.get("rejection_reason") or "").strip():
            raise ValidationError(
                {"rejection_reason": "A rejection reason is required when rejecting a payment."}
            )
        return cleaned
