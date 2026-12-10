from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Avg, Count, F, Q
from django.db.models.functions import Coalesce
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.cart.models import CartItem
from apps.cart.services import format_product_details, get_or_create_cart
from apps.products.forms import ProductFilterForm
from apps.products.models import Product, ProductCategory, ProductTag, Wishlist, WishlistItem
from apps.reviews.forms import ProductReviewForm


def product_list(request, category_slug=None):
    """Display dynamic, filterable, sortable, and paginated copper product catalog."""
    categories = ProductCategory.objects.filter(is_active=True).order_by(
        "display_order", "name"
    )
    tags = ProductTag.objects.filter(is_active=True).order_by("name")
    active_category = None

    products = (
        Product.objects.filter(is_active=True, status=Product.Status.ACTIVE)
        .select_related("category", "stock")
        .prefetch_related("images", "tags")
        .annotate(
            effective_price=Coalesce("sale_price", "regular_price"),
            order_count=Count("order_items", distinct=True),
        )
    )

    if category_slug:
        active_category = get_object_or_404(
            ProductCategory, slug=category_slug, is_active=True
        )
        products = products.filter(
            Q(category=active_category) | Q(category__parent=active_category)
        )

    form = ProductFilterForm(request.GET or None)
    active_tag = None
    if form.is_valid():
        query = (form.cleaned_data.get("q") or "").strip()
        min_price = form.cleaned_data.get("min_price")
        max_price = form.cleaned_data.get("max_price")
        in_stock = form.cleaned_data.get("in_stock")
        featured = form.cleaned_data.get("featured")
        tag_slug = (form.cleaned_data.get("tag") or "").strip()
        sort_by = form.cleaned_data.get("sort") or "featured"

        if query:
            products = products.filter(
                Q(name__icontains=query)
                | Q(sku__icontains=query)
                | Q(short_description__icontains=query)
                | Q(full_description__icontains=query)
                | Q(material_details__icontains=query)
                | Q(finish_type__icontains=query)
                | Q(tags__name__icontains=query)
            ).distinct()

        if min_price is not None:
            products = products.filter(effective_price__gte=min_price)
        if max_price is not None:
            products = products.filter(effective_price__lte=max_price)

        if in_stock:
            products = products.filter(
                Q(stock__allow_backorder=True)
                | Q(stock__quantity_on_hand__gt=F("stock__reserved_quantity"))
                | Q(stock__isnull=True, stock_quantity__gt=0)
            )

        if featured:
            products = products.filter(is_featured=True)

        if tag_slug:
            active_tag = ProductTag.objects.filter(slug=tag_slug, is_active=True).first()
            if active_tag:
                products = products.filter(tags=active_tag)

        sort_map = {
            "featured": ["-is_featured", "-created_at"],
            "newest": ["-created_at"],
            "price_asc": ["effective_price", "name"],
            "price_desc": ["-effective_price", "name"],
            "popularity": ["-order_count", "-popularity_score", "-is_best_seller", "-created_at"],
        }
        products = products.order_by(*sort_map.get(sort_by, ["-is_featured", "-created_at", "-id"]))
    else:
        products = products.order_by("-is_featured", "-created_at", "-id")

    paginator = Paginator(products, 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    query_params = request.GET.copy()
    query_params.pop("page", None)

    context = {
        "categories": categories,
        "tags": tags,
        "active_category": active_category,
        "active_tag": active_tag,
        "page_obj": page_obj,
        "products": page_obj.object_list,
        "filter_form": form,
        "query_string": query_params.urlencode(),
    }
    return render(request, "products/product_list.html", context)


def product_detail(request, slug):
    """Display product gallery, specifications, stock status, reviews, and related products."""
    product = get_object_or_404(
        Product.objects.select_related("category", "stock").prefetch_related(
            "images", "specifications", "tags"
        ),
        slug=slug,
        is_active=True,
        status=Product.Status.ACTIVE,
    )
    approved_reviews = product.reviews.filter(is_approved=True).select_related("user")
    rating_summary = approved_reviews.aggregate(avg_rating=Avg("rating"))
    stock_item = getattr(product, "stock", None)
    gallery_images = list(product.images.all())

    related_products = (
        Product.objects.filter(
            category=product.category,
            is_active=True,
            status=Product.Status.ACTIVE,
        )
        .exclude(pk=product.pk)
        .select_related("category", "stock")
        .prefetch_related("images")[:4]
    )

    context = {
        "product": product,
        "gallery_images": gallery_images,
        "stock_item": stock_item,
        "reviews": approved_reviews,
        "avg_rating": rating_summary["avg_rating"],
        "review_form": ProductReviewForm(),
        "related_products": related_products,
    }
    return render(request, "products/product_detail.html", context)


def _get_or_create_wishlist(request) -> Wishlist:
    if request.user.is_authenticated:
        wishlist, _ = Wishlist.objects.get_or_create(user=request.user)
        return wishlist
    if not request.session.session_key:
        request.session.create()
    wishlist, _ = Wishlist.objects.get_or_create(
        session_key=request.session.session_key, user=None
    )
    return wishlist


def _wishlist_queryset(request):
    """Return WishlistItem queryset for authenticated user or current session."""
    if request.user.is_authenticated:
        return WishlistItem.objects.filter(user=request.user)
    if not request.session.session_key:
        return WishlistItem.objects.none()
    return WishlistItem.objects.filter(
        session_key=request.session.session_key, user=None
    )


def wishlist_view(request):
    """Display saved wishlist items."""
    items = (
        _wishlist_queryset(request)
        .select_related("product", "product__category", "product__stock")
        .prefetch_related("product__images")
    )
    return render(request, "products/wishlist.html", {"wishlist_items": items})


@require_POST
def toggle_wishlist(request, product_id):
    """Add or remove a product from the user's or guest session's wishlist."""
    product = get_object_or_404(Product, pk=product_id, is_active=True)
    wishlist = _get_or_create_wishlist(request)

    if request.user.is_authenticated:
        lookup = {"user": request.user, "product": product}
    else:
        lookup = {
            "session_key": request.session.session_key,
            "user": None,
            "product": product,
        }

    existing = WishlistItem.objects.filter(**lookup).first()
    if existing:
        existing.delete()
        added = False
        msg = f"Removed {product.name} from your wishlist."
    else:
        WishlistItem.objects.create(wishlist=wishlist, **lookup)
        added = True
        msg = f"Saved {product.name} to your wishlist."

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse(
            {
                "added": added,
                "message": msg,
                "wishlist_count": _wishlist_queryset(request).count(),
            }
        )

    messages.info(request, msg)
    next_url = (
        request.POST.get("next")
        or request.META.get("HTTP_REFERER")
        or product.get_absolute_url()
    )
    return redirect(next_url)


@require_POST
def move_wishlist_to_cart(request, product_id):
    """Move a saved wishlist product to the shopping cart after verifying stock."""
    product = get_object_or_404(Product, pk=product_id)

    if not product.is_available_for_purchase:
        messages.error(
            request,
            f"'{product.name}' is currently out of stock and cannot be moved to your cart.",
        )
        return redirect("products:wishlist")

    cart = get_or_create_cart(request)
    existing_item = CartItem.objects.filter(cart=cart, product=product).first()
    requested_total = 1 + (existing_item.quantity if existing_item else 0)

    if not product.allow_backorder and requested_total > product.available_stock:
        messages.error(
            request,
            f"Only {product.available_stock} unit(s) of '{product.name}' are available.",
        )
        return redirect("products:wishlist")

    details = format_product_details(product)
    if existing_item:
        existing_item.quantity = requested_total
        existing_item.unit_price = product.price
        existing_item.selected_details = details
        existing_item.save(
            update_fields=["quantity", "unit_price", "selected_details", "updated_at"]
        )
    else:
        CartItem.objects.create(
            cart=cart,
            product=product,
            quantity=1,
            unit_price=product.price,
            selected_details=details,
        )

    _wishlist_queryset(request).filter(product=product).delete()
    messages.success(request, f"Moved '{product.name}' from your wishlist to your cart.")
    return redirect("cart:cart_detail")
