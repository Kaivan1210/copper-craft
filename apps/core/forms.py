from django import forms

from apps.core.models import ContactInquiry, NewsletterSubscriber


class ContactInquiryForm(forms.ModelForm):
    """Customer inquiry form backed by ContactInquiry."""

    class Meta:
        model = ContactInquiry
        fields = ["full_name", "email", "subject", "message"]
        widgets = {
            "full_name": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "Your full name"}
            ),
            "email": forms.EmailInput(
                attrs={"class": "form-control", "placeholder": "you@example.com"}
            ),
            "subject": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "How can we help?"}
            ),
            "message": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 5,
                    "placeholder": "Share your question about sizing, care, or an order...",
                }
            ),
        }


class NewsletterForm(forms.ModelForm):
    """Email capture form for the homepage newsletter subscription."""

    class Meta:
        model = NewsletterSubscriber
        fields = ["email"]
        widgets = {
            "email": forms.EmailInput(
                attrs={
                    "class": "form-control newsletter-form__input",
                    "placeholder": "Enter your email address",
                    "aria-label": "Email address for newsletter",
                }
            )
        }
