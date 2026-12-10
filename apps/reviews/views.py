from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from apps.orders.models import Order, OrderItem
from apps.products.models import Product
from apps.reviews.forms import ProductReviewForm
from apps.reviews.models import ProductReview


@login_required
@require_POST
def submit_review(request, slug):
    """Create or update the authenticated user's review for a product."""
    product = get_object_or_404(
        Product, slug=slug, is_active=True, status=Product.Status.ACTIVE
    )
    form = ProductReviewForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Please provide a valid rating, headline, and review.")
        return redirect(product.get_absolute_url())

    verified = OrderItem.objects.filter(
        order__user=request.user,
        product=product,
        order__status__in=[
            Order.Status.PAID,
            Order.Status.PROCESSING,
            Order.Status.PACKED,
            Order.Status.SHIPPED,
            Order.Status.DELIVERED,
        ],
    ).exists()

    ProductReview.objects.update_or_create(
        product=product,
        user=request.user,
        defaults={
            "rating": int(form.cleaned_data["rating"]),
            "title": form.cleaned_data["title"],
            "comment": form.cleaned_data["comment"],
            "is_verified_purchase": verified,
        },
    )
    messages.success(request, "Thank you! Your review has been saved.")
    return redirect(product.get_absolute_url())
