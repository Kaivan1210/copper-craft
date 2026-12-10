from django import forms

from apps.reviews.models import ProductReview


class ProductReviewForm(forms.ModelForm):
    """Review submission form for authenticated shoppers."""

    RATING_CHOICES = [(i, f"{i} Star{'s' if i > 1 else ''}") for i in range(5, 0, -1)]

    rating = forms.ChoiceField(
        choices=RATING_CHOICES,
        widget=forms.Select(attrs={"class": "form-control"}),
    )

    class Meta:
        model = ProductReview
        fields = ["rating", "title", "comment"]
        widgets = {
            "title": forms.TextInput(
                attrs={"class": "form-control", "placeholder": "Summarize your experience"}
            ),
            "comment": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 4,
                    "placeholder": "Share craftsmanship, weight, or daily hydration notes...",
                }
            ),
        }
