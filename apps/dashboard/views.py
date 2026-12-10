from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.permissions import staff_required
from apps.cart.forms import DashboardCouponForm
from apps.cart.models import Coupon
from apps.core.models import ContactInquiry
from apps.core.notifications import send_order_status_email
from apps.dashboard.analytics import get_dashboard_metrics
from apps.dashboard.forms import (
    DashboardCategoryForm,
    DashboardProductFilterForm,
    DashboardProductForm,
    DateRangeFilterForm,
    ProductSpecificationFormSet,
    StockAdjustmentForm,
)
from apps.dashboard.models import ProductAuditLog
from apps.inventory.models import StockItem, StockMovement
from apps.orders.forms import (
    DashboardOrderFilterForm,
    ShippingSettingsForm,
    StaffShipmentUpdateForm,
)
from apps.orders.models import Order, OrderItem, Shipment, ShippingSettings
from apps.orders.services import transition_order_status
from apps.products.models import Product, ProductCategory, ProductImage
from apps.products.validators import validate_product_image
from apps.reviews.models import ProductReview


def _record_audit(user, entity_type: str, identifier: str, name: str, action: str, summary: str = "") -> None:
    ProductAuditLog.objects.create(
        entity_type=entity_type,
        entity_identifier=identifier,
        entity_name=name,
        action=action,
        summary=summary[:255],
        actor=user if user and user.is_authenticated else None,
    )


def _apply_product_gallery_updates(request, product: Product, uploaded_files: list) -> None:
    """Validate and apply gallery deletes, sort orders, primary selection, and new uploads."""
    for file_obj in uploaded_files:
        validate_product_image(file_obj)

    delete_ids = request.POST.getlist("delete_image_ids")
    if delete_ids:
        product.images.filter(pk__in=delete_ids).delete()

    for img in product.images.all():
        raw_order = request.POST.get(f"sort_order_{img.pk}")
        if raw_order is not None:
            try:
                img.sort_order = max(int(raw_order), 0)
                img.save(update_fields=["sort_order", "updated_at"])
            except ValueError:
                pass

    primary_id = request.POST.get("primary_image_id")
    if primary_id:
        selected = product.images.filter(pk=primary_id).first()
        if selected:
            selected.is_primary = True
            selected.save()

    has_primary = product.images.filter(is_primary=True).exists()
    existing_count = product.images.count()
    for index, file_obj in enumerate(uploaded_files):
        ProductImage.objects.create(
            product=product,
            image=file_obj,
            alt_text=product.name,
            sort_order=existing_count + index,
            is_primary=(not has_primary and index == 0),
        )


@staff_required
def dashboard_index(request):
    """Branded Copper Craft store management overview powered by live MySQL metrics."""
    filter_form = DateRangeFilterForm(request.GET or None)
    date_from = None
    date_to = None
    if filter_form.is_valid():
        date_from = filter_form.cleaned_data.get("date_from")
        date_to = filter_form.cleaned_data.get("date_to")

    metrics = get_dashboard_metrics(date_from=date_from, date_to=date_to)

    low_stock_items = (
        StockItem.objects.select_related("product")
        .annotate(available=F("quantity_on_hand") - F("reserved_quantity"))
        .filter(available__lte=F("low_stock_threshold"))
        .order_by("available")[:8]
    )
    recent_orders = Order.objects.order_by("-created_at")[:8]
    unresolved_inquiries = ContactInquiry.objects.filter(is_resolved=False)[:6]
    recent_reviews = ProductReview.objects.select_related("product", "user")[:6]
    recent_audits = ProductAuditLog.objects.select_related("actor")[:8]

    return render(
        request,
        "dashboard/index.html",
        {
            "filter_form": filter_form,
            "metrics": metrics,
            "active_products_count": metrics["active_products_count"],
            "draft_products_count": metrics["draft_products_count"],
            "total_orders_count": metrics["total_orders"],
            "total_revenue": metrics["recognized_revenue"],
            "low_stock_items": low_stock_items,
            "recent_orders": recent_orders,
            "unresolved_inquiries": unresolved_inquiries,
            "recent_reviews": recent_reviews,
            "recent_audits": recent_audits,
        },
    )


@staff_required
def product_list_view(request):
    """Searchable, filterable, paginated staff product management table with bulk actions."""
    products = Product.objects.select_related("category", "stock").prefetch_related("images")
    form = DashboardProductFilterForm(request.GET or None)

    if form.is_valid():
        q = (form.cleaned_data.get("q") or "").strip()
        category = form.cleaned_data.get("category")
        status = form.cleaned_data.get("status")
        low_stock = form.cleaned_data.get("low_stock")
        sort_by = form.cleaned_data.get("sort") or "-created_at"

        if q:
            products = products.filter(
                Q(name__icontains=q)
                | Q(sku__icontains=q)
                | Q(short_description__icontains=q)
            )
        if category:
            products = products.filter(category=category)
        if status:
            products = products.filter(status=status)
        if low_stock:
            products = products.filter(
                stock__quantity_on_hand__lte=F("stock__low_stock_threshold") + F("stock__reserved_quantity")
            )
        allowed_sorts = {"-created_at", "name", "regular_price", "-regular_price", "stock_quantity"}
        if sort_by in allowed_sorts:
            products = products.order_by(sort_by)

    paginator = Paginator(products, 15)
    page_obj = paginator.get_page(request.GET.get("page"))

    query_params = request.GET.copy()
    query_params.pop("page", None)

    return render(
        request,
        "dashboard/product_list.html",
        {
            "filter_form": form,
            "page_obj": page_obj,
            "products": page_obj.object_list,
            "query_string": query_params.urlencode(),
        },
    )


@staff_required
@transaction.atomic
def product_create_view(request):
    """Create a new product as Draft or Published with gallery images and specs."""
    if request.method == "POST":
        form = DashboardProductForm(request.POST)
        spec_formset = ProductSpecificationFormSet(request.POST, prefix="specs")
        uploaded_files = request.FILES.getlist("images")

        if form.is_valid() and spec_formset.is_valid():
            try:
                for f in uploaded_files:
                    validate_product_image(f)
            except ValidationError as exc:
                messages.error(request, exc.message)
                return render(
                    request,
                    "dashboard/product_form.html",
                    {
                        "form": form,
                        "spec_formset": spec_formset,
                        "page_title": "Add New Copper Product",
                    },
                )

            product = form.save(commit=False)
            submit_action = request.POST.get("submit_action", "")
            if submit_action == "save_draft":
                product.status = Product.Status.DRAFT
                product.is_active = False
            elif submit_action == "publish":
                product.status = Product.Status.ACTIVE
                product.is_active = True
            else:
                product.is_active = product.status == Product.Status.ACTIVE

            available_stock = form.cleaned_data["available_stock"]
            product.stock_quantity = available_stock
            product.save()
            form.save_m2m()

            spec_formset.instance = product
            spec_formset.save()

            stock_item = StockItem.objects.create(
                product=product,
                quantity_on_hand=available_stock,
                low_stock_threshold=form.cleaned_data["low_stock_threshold"],
                allow_backorder=form.cleaned_data["allow_backorder"],
            )
            if available_stock > 0:
                StockMovement.objects.create(
                    stock_item=stock_item,
                    movement_type=StockMovement.MovementType.INBOUND,
                    quantity_delta=available_stock,
                    reason="Initial stock set on product creation",
                    performed_by=request.user,
                )

            _apply_product_gallery_updates(request, product, uploaded_files)
            action = (
                ProductAuditLog.Action.PUBLISHED
                if product.is_active
                else ProductAuditLog.Action.CREATED
            )
            _record_audit(
                request.user,
                "Product",
                product.sku,
                product.name,
                action,
                f"Status={product.status}, Stock={available_stock}",
            )
            messages.success(
                request,
                f"Product '{product.name}' saved ({product.get_status_display()}).",
            )
            if submit_action == "save_preview":
                return redirect("dashboard:product_preview", product_id=product.pk)
            return redirect("dashboard:product_edit", product_id=product.pk)

        messages.error(request, "Please correct the highlighted fields below.")
    else:
        form = DashboardProductForm(initial={"status": Product.Status.DRAFT})
        spec_formset = ProductSpecificationFormSet(prefix="specs")

    return render(
        request,
        "dashboard/product_form.html",
        {
            "form": form,
            "spec_formset": spec_formset,
            "page_title": "Add New Copper Product",
        },
    )


@staff_required
@transaction.atomic
def product_edit_view(request, product_id):
    """Edit product details, pricing, stock threshold, specs, and image gallery."""
    product = get_object_or_404(Product.objects.select_related("stock"), pk=product_id)

    if request.method == "POST":
        form = DashboardProductForm(request.POST, instance=product)
        spec_formset = ProductSpecificationFormSet(
            request.POST, instance=product, prefix="specs"
        )
        uploaded_files = request.FILES.getlist("images")

        if form.is_valid() and spec_formset.is_valid():
            try:
                for f in uploaded_files:
                    validate_product_image(f)
            except ValidationError as exc:
                messages.error(request, exc.message)
                return render(
                    request,
                    "dashboard/product_form.html",
                    {
                        "form": form,
                        "spec_formset": spec_formset,
                        "product": product,
                        "page_title": f"Edit {product.name}",
                    },
                )

            product = form.save(commit=False)
            submit_action = request.POST.get("submit_action", "")
            if submit_action == "save_draft":
                product.status = Product.Status.DRAFT
                product.is_active = False
            elif submit_action == "publish":
                product.status = Product.Status.ACTIVE
                product.is_active = True
            elif submit_action == "archive":
                product.status = Product.Status.ARCHIVED
                product.is_active = False
            else:
                product.is_active = product.status == Product.Status.ACTIVE

            new_on_hand = form.cleaned_data["available_stock"]
            stock_item, _ = StockItem.objects.select_for_update().get_or_create(
                product=product,
                defaults={"quantity_on_hand": new_on_hand},
            )
            delta = new_on_hand - stock_item.quantity_on_hand
            stock_item.quantity_on_hand = new_on_hand
            stock_item.low_stock_threshold = form.cleaned_data["low_stock_threshold"]
            stock_item.allow_backorder = form.cleaned_data["allow_backorder"]
            stock_item.save()

            product.stock_quantity = stock_item.available_quantity
            product.save()
            form.save_m2m()
            spec_formset.save()

            if delta != 0:
                StockMovement.objects.create(
                    stock_item=stock_item,
                    movement_type=StockMovement.MovementType.ADJUSTMENT,
                    quantity_delta=delta,
                    reason="Updated via product edit form",
                    performed_by=request.user,
                )

            _apply_product_gallery_updates(request, product, uploaded_files)
            _record_audit(
                request.user,
                "Product",
                product.sku,
                product.name,
                ProductAuditLog.Action.UPDATED,
                f"Status={product.status}, Available={stock_item.available_quantity}",
            )
            messages.success(request, f"Updated '{product.name}' successfully.")
            if submit_action == "save_preview":
                return redirect("dashboard:product_preview", product_id=product.pk)
            return redirect("dashboard:product_edit", product_id=product.pk)

        messages.error(request, "Please correct the highlighted fields below.")
    else:
        form = DashboardProductForm(instance=product)
        spec_formset = ProductSpecificationFormSet(instance=product, prefix="specs")

    return render(
        request,
        "dashboard/product_form.html",
        {
            "form": form,
            "spec_formset": spec_formset,
            "product": product,
            "page_title": f"Edit {product.name}",
        },
    )


@staff_required
def product_preview_view(request, product_id):
    """Preview any product (including Draft/Archived) in the storefront layout."""
    product = get_object_or_404(
        Product.objects.select_related("category", "stock").prefetch_related(
            "images", "specifications", "tags"
        ),
        pk=product_id,
    )
    return render(
        request,
        "dashboard/product_preview.html",
        {
            "product": product,
            "gallery_images": list(product.images.all()),
            "stock_item": getattr(product, "stock", None),
        },
    )


@staff_required
@require_POST
def product_status_action_view(request, product_id, action):
    """Quickly publish, unpublish (draft), or archive a product."""
    product = get_object_or_404(Product, pk=product_id)
    action_map = {
        "publish": (Product.Status.ACTIVE, True, ProductAuditLog.Action.PUBLISHED, "Published"),
        "unpublish": (Product.Status.DRAFT, False, ProductAuditLog.Action.UNPUBLISHED, "Moved to Draft"),
        "archive": (Product.Status.ARCHIVED, False, ProductAuditLog.Action.ARCHIVED, "Archived"),
    }
    if action not in action_map:
        messages.error(request, "Unsupported product status action.")
        return redirect("dashboard:product_list")

    status_val, active_val, audit_action, label = action_map[action]
    product.status = status_val
    product.is_active = active_val
    product.save(update_fields=["status", "is_active", "updated_at"])

    _record_audit(
        request.user,
        "Product",
        product.sku,
        product.name,
        audit_action,
        f"Quick status change to {label}",
    )
    messages.success(request, f"'{product.name}' is now {label}.")
    return redirect("dashboard:product_list")


@staff_required
def product_delete_view(request, product_id):
    """Confirm deletion and protect historical OrderItem records."""
    product = get_object_or_404(Product, pk=product_id)
    order_item_count = OrderItem.objects.filter(product=product).count()

    if request.method == "POST":
        if order_item_count > 0:
            if request.POST.get("archive_instead"):
                product.status = Product.Status.ARCHIVED
                product.is_active = False
                product.save(update_fields=["status", "is_active", "updated_at"])
                _record_audit(
                    request.user,
                    "Product",
                    product.sku,
                    product.name,
                    ProductAuditLog.Action.ARCHIVED,
                    "Archived instead of deleted due to order history",
                )
                messages.info(
                    request,
                    f"'{product.name}' was archived to preserve {order_item_count} order record(s).",
                )
                return redirect("dashboard:product_list")

            messages.error(
                request,
                "Cannot delete a product referenced by existing orders. Archive it instead.",
            )
            return redirect("dashboard:product_delete", product_id=product.pk)

        sku = product.sku
        name = product.name
        try:
            product.delete()
        except ProtectedError:
            messages.error(
                request,
                "This product is referenced by existing records and cannot be deleted.",
            )
            return redirect("dashboard:product_delete", product_id=product.pk)

        _record_audit(
            request.user,
            "Product",
            sku,
            name,
            ProductAuditLog.Action.DELETED,
            "Deleted product with zero order history",
        )
        messages.success(request, f"Product '{name}' has been permanently deleted.")
        return redirect("dashboard:product_list")

    return render(
        request,
        "dashboard/product_confirm_delete.html",
        {"product": product, "order_item_count": order_item_count},
    )


@staff_required
@require_POST
def product_bulk_action_view(request):
    """Execute bulk product actions only after explicit confirmation."""
    action = request.POST.get("bulk_action", "")
    product_ids = request.POST.getlist("product_ids")
    allowed_actions = {
        "publish": "Publish selected products",
        "unpublish": "Move selected products to Draft",
        "archive": "Archive selected products",
        "feature": "Mark as Featured",
        "unfeature": "Remove Featured flag",
    }

    if action not in allowed_actions or not product_ids:
        messages.warning(request, "Select at least one product and a valid bulk action.")
        return redirect("dashboard:product_list")

    selected_products = list(Product.objects.filter(pk__in=product_ids))
    if not selected_products:
        messages.warning(request, "No matching products were found.")
        return redirect("dashboard:product_list")

    if request.POST.get("confirm") != "1":
        return render(
            request,
            "dashboard/product_bulk_confirm.html",
            {
                "action": action,
                "action_label": allowed_actions[action],
                "selected_products": selected_products,
            },
        )

    with transaction.atomic():
        qs = Product.objects.filter(pk__in=[p.pk for p in selected_products])
        if action == "publish":
            qs.update(status=Product.Status.ACTIVE, is_active=True)
        elif action == "unpublish":
            qs.update(status=Product.Status.DRAFT, is_active=False)
        elif action == "archive":
            qs.update(status=Product.Status.ARCHIVED, is_active=False)
        elif action == "feature":
            qs.update(is_featured=True)
        elif action == "unfeature":
            qs.update(is_featured=False)

        _record_audit(
            request.user,
            "Product",
            f"{len(selected_products)} items",
            allowed_actions[action],
            ProductAuditLog.Action.BULK_ACTION,
            f"SKUs: {', '.join(p.sku for p in selected_products[:5])}",
        )

    messages.success(
        request,
        f"Applied '{allowed_actions[action]}' to {len(selected_products)} product(s).",
    )
    return redirect("dashboard:product_list")


@staff_required
def category_list_view(request):
    """Manage Copper Craft categories."""
    categories = ProductCategory.objects.annotate(product_count=Count("products")).order_by(
        "display_order", "name"
    )
    return render(request, "dashboard/category_list.html", {"categories": categories})


@staff_required
def category_create_view(request):
    if request.method == "POST":
        form = DashboardCategoryForm(request.POST, request.FILES)
        if form.is_valid():
            cat = form.save()
            _record_audit(
                request.user,
                "Category",
                cat.slug,
                cat.name,
                ProductAuditLog.Action.CREATED,
            )
            messages.success(request, f"Category '{cat.name}' created.")
            return redirect("dashboard:category_list")
        messages.error(request, "Please correct the category fields below.")
    else:
        form = DashboardCategoryForm()

    return render(
        request,
        "dashboard/category_form.html",
        {"form": form, "page_title": "Add Category"},
    )


@staff_required
def category_edit_view(request, category_id):
    category = get_object_or_404(ProductCategory, pk=category_id)
    if request.method == "POST":
        form = DashboardCategoryForm(request.POST, request.FILES, instance=category)
        if form.is_valid():
            cat = form.save()
            _record_audit(
                request.user,
                "Category",
                cat.slug,
                cat.name,
                ProductAuditLog.Action.UPDATED,
            )
            messages.success(request, f"Category '{cat.name}' updated.")
            return redirect("dashboard:category_list")
        messages.error(request, "Please correct the category fields below.")
    else:
        form = DashboardCategoryForm(instance=category)

    return render(
        request,
        "dashboard/category_form.html",
        {"form": form, "category": category, "page_title": f"Edit {category.name}"},
    )


@staff_required
@require_POST
def category_toggle_view(request, category_id):
    category = get_object_or_404(ProductCategory, pk=category_id)
    category.is_active = not category.is_active
    category.save(update_fields=["is_active", "updated_at"])
    state_label = "activated" if category.is_active else "deactivated"
    messages.success(request, f"Category '{category.name}' {state_label}.")
    return redirect("dashboard:category_list")


@staff_required
def category_delete_view(request, category_id):
    """Safely delete a category, requiring reassignment if products depend on it."""
    category = get_object_or_404(ProductCategory, pk=category_id)
    dependent_products_count = category.products.count()
    child_count = category.children.count()
    other_categories = ProductCategory.objects.exclude(pk=category.pk)

    if request.method == "POST":
        if child_count > 0:
            messages.error(
                request,
                "Cannot delete a category that still has child categories. Reassign or delete child categories first.",
            )
            return redirect("dashboard:category_delete", category_id=category.pk)

        if dependent_products_count > 0:
            target_id = request.POST.get("reassign_to")
            if not target_id:
                messages.error(
                    request,
                    "Please choose a target category to reassign existing products before deleting.",
                )
                return redirect("dashboard:category_delete", category_id=category.pk)

            target_category = get_object_or_404(other_categories, pk=target_id)
            with transaction.atomic():
                category.products.update(category=target_category)
                cat_name = category.name
                cat_slug = category.slug
                category.delete()
                _record_audit(
                    request.user,
                    "Category",
                    cat_slug,
                    cat_name,
                    ProductAuditLog.Action.DELETED,
                    f"Reassigned {dependent_products_count} product(s) to {target_category.name}",
                )
            messages.success(
                request,
                f"Reassigned {dependent_products_count} product(s) to '{target_category.name}' and deleted '{cat_name}'.",
            )
            return redirect("dashboard:category_list")

        cat_name = category.name
        cat_slug = category.slug
        category.delete()
        _record_audit(
            request.user,
            "Category",
            cat_slug,
            cat_name,
            ProductAuditLog.Action.DELETED,
        )
        messages.success(request, f"Category '{cat_name}' deleted.")
        return redirect("dashboard:category_list")

    return render(
        request,
        "dashboard/category_confirm_delete.html",
        {
            "category": category,
            "dependent_products_count": dependent_products_count,
            "child_count": child_count,
            "other_categories": other_categories,
        },
    )


@staff_required
def inventory_list_view(request):
    """Inventory levels, low-stock & out-of-stock filters, and stock movement history."""
    stock_items = StockItem.objects.select_related("product", "product__category").annotate(
        available=F("quantity_on_hand") - F("reserved_quantity")
    )
    q = (request.GET.get("q") or "").strip()
    stock_filter = request.GET.get("stock_filter", "")
    if request.GET.get("low_stock") == "1" and not stock_filter:
        stock_filter = "low"

    if q:
        stock_items = stock_items.filter(
            Q(product__name__icontains=q) | Q(product__sku__icontains=q)
        )
    if stock_filter == "low":
        stock_items = stock_items.filter(
            available__gt=0, available__lte=F("low_stock_threshold")
        )
    elif stock_filter == "out":
        stock_items = stock_items.filter(available__lte=0)

    movements = StockMovement.objects.select_related(
        "stock_item__product", "performed_by", "related_order"
    )[:30]

    return render(
        request,
        "dashboard/inventory_list.html",
        {
            "stock_items": stock_items,
            "movements": movements,
            "query": q,
            "stock_filter": stock_filter,
        },
    )


@staff_required
@transaction.atomic
def stock_adjust_view(request, product_id):
    """Adjust stock with mandatory audit reason recorded under the staff user."""
    product = get_object_or_404(Product, pk=product_id)
    stock_item, _ = StockItem.objects.select_for_update().get_or_create(
        product=product,
        defaults={"quantity_on_hand": product.stock_quantity},
    )

    if request.method == "POST":
        form = StockAdjustmentForm(request.POST)
        if form.is_valid():
            mode = form.cleaned_data["adjustment_mode"]
            qty = form.cleaned_data["quantity"]
            reason = form.cleaned_data["reason"]

            if mode == "add":
                delta = qty
                movement_type = StockMovement.MovementType.INBOUND
            elif mode == "deduct":
                delta = -qty
                movement_type = StockMovement.MovementType.ADJUSTMENT
            else:
                delta = qty - stock_item.quantity_on_hand
                movement_type = StockMovement.MovementType.ADJUSTMENT

            new_on_hand = stock_item.quantity_on_hand + delta
            if new_on_hand < stock_item.reserved_quantity:
                messages.error(
                    request,
                    f"Cannot reduce on-hand stock below reserved quantity ({stock_item.reserved_quantity}).",
                )
            else:
                stock_item.quantity_on_hand = new_on_hand
                stock_item.low_stock_threshold = form.cleaned_data["low_stock_threshold"]
                stock_item.allow_backorder = form.cleaned_data["allow_backorder"]
                stock_item.save()
                stock_item.sync_product_stock()

                StockMovement.objects.create(
                    stock_item=stock_item,
                    movement_type=movement_type,
                    quantity_delta=delta,
                    reason=reason,
                    performed_by=request.user,
                )
                messages.success(
                    request,
                    f"Stock for '{product.name}' adjusted ({delta:+d}). New available: {stock_item.available_quantity}.",
                )
                return redirect("dashboard:inventory_list")
        else:
            messages.error(request, "Please correct the stock adjustment details.")
    else:
        form = StockAdjustmentForm(
            initial={
                "quantity": stock_item.quantity_on_hand,
                "low_stock_threshold": stock_item.low_stock_threshold,
                "allow_backorder": stock_item.allow_backorder,
            }
        )

    return render(
        request,
        "dashboard/stock_adjust.html",
        {"product": product, "stock_item": stock_item, "form": form},
    )


@staff_required
def coupon_list_view(request):
    """List all promotional coupons for staff management."""
    coupons = Coupon.objects.all()
    return render(request, "dashboard/coupon_list.html", {"coupons": coupons})


@staff_required
def coupon_create_view(request):
    """Create a new promotional coupon."""
    if request.method == "POST":
        form = DashboardCouponForm(request.POST)
        if form.is_valid():
            coupon = form.save()
            _record_audit(
                request.user,
                "Coupon",
                coupon.code,
                coupon.code,
                ProductAuditLog.Action.CREATED,
            )
            messages.success(request, f"Coupon '{coupon.code}' created.")
            return redirect("dashboard:coupon_list")
        messages.error(request, "Please correct the coupon fields below.")
    else:
        form = DashboardCouponForm()

    return render(
        request,
        "dashboard/coupon_form.html",
        {"form": form, "page_title": "Create Coupon"},
    )


@staff_required
def coupon_edit_view(request, coupon_id):
    """Edit an existing promotional coupon."""
    coupon = get_object_or_404(Coupon, pk=coupon_id)
    if request.method == "POST":
        form = DashboardCouponForm(request.POST, instance=coupon)
        if form.is_valid():
            coupon = form.save()
            _record_audit(
                request.user,
                "Coupon",
                coupon.code,
                coupon.code,
                ProductAuditLog.Action.UPDATED,
            )
            messages.success(request, f"Coupon '{coupon.code}' updated.")
            return redirect("dashboard:coupon_list")
        messages.error(request, "Please correct the coupon fields below.")
    else:
        form = DashboardCouponForm(instance=coupon)

    return render(
        request,
        "dashboard/coupon_form.html",
        {"form": form, "coupon": coupon, "page_title": f"Edit Coupon {coupon.code}"},
    )


@staff_required
@require_POST
def coupon_toggle_view(request, coupon_id):
    coupon = get_object_or_404(Coupon, pk=coupon_id)
    coupon.is_active = not coupon.is_active
    coupon.save(update_fields=["is_active", "updated_at"])
    messages.success(
        request,
        f"Coupon '{coupon.code}' {'activated' if coupon.is_active else 'deactivated'}.",
    )
    return redirect("dashboard:coupon_list")


@staff_required
def order_list_view(request):
    """Searchable, filterable staff order & shipment management list."""
    orders = Order.objects.select_related("user", "shipment").order_by("-created_at")
    form = DashboardOrderFilterForm(request.GET or None)

    if form.is_valid():
        q = (form.cleaned_data.get("q") or "").strip()
        status = form.cleaned_data.get("status")
        date_from = form.cleaned_data.get("date_from")
        date_to = form.cleaned_data.get("date_to")

        if q:
            orders = orders.filter(
                Q(order_number__icontains=q)
                | Q(email__icontains=q)
                | Q(shipping_full_name__icontains=q)
                | Q(shipment__tracking_number__icontains=q)
            )
        if status:
            orders = orders.filter(status=status)
        if date_from:
            orders = orders.filter(created_at__date__gte=date_from)
        if date_to:
            orders = orders.filter(created_at__date__lte=date_to)

    paginator = Paginator(orders, 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    query_params = request.GET.copy()
    query_params.pop("page", None)

    return render(
        request,
        "dashboard/order_list.html",
        {
            "filter_form": form,
            "page_obj": page_obj,
            "orders": page_obj.object_list,
            "query_string": query_params.urlencode(),
        },
    )


@staff_required
@transaction.atomic
def order_manage_view(request, order_number):
    """Staff order lifecycle transition & shipment tracking update view."""
    order = get_object_or_404(
        Order.objects.select_related("shipment").prefetch_related(
            "items", "payments", "status_history__changed_by"
        ),
        order_number=order_number,
    )
    shipment, _ = Shipment.objects.get_or_create(order=order)
    prev_tracking = shipment.tracking_number
    prev_shipment_status = shipment.status

    if request.method == "POST":
        form = StaffShipmentUpdateForm(request.POST, instance=shipment, order=order)
        if form.is_valid():
            shipment = form.save(commit=False)
            shipment.updated_by = request.user
            if shipment.status in {Shipment.Status.SHIPPED, Shipment.Status.IN_TRANSIT} and not shipment.shipped_at:
                shipment.shipped_at = timezone.now()
            if shipment.status == Shipment.Status.DELIVERED and not shipment.delivered_at:
                shipment.delivered_at = timezone.now()
            shipment.save()

            new_order_status = form.cleaned_data["order_status"]
            note = (form.cleaned_data.get("status_note") or "").strip()
            if new_order_status != order.status:
                try:
                    transition_order_status(
                        order,
                        new_order_status,
                        actor=request.user,
                        note=note or f"Updated by staff ({shipment.get_status_display()}).",
                        notify=True,
                    )
                except ValidationError as exc:
                    messages.error(request, exc.message)
                    return redirect("dashboard:order_manage", order_number=order.order_number)
            elif shipment.tracking_number != prev_tracking or shipment.status != prev_shipment_status:
                send_order_status_email(order, shipment=shipment)

            messages.success(request, f"Updated order & shipment for {order.order_number}.")
            return redirect("dashboard:order_manage", order_number=order.order_number)
        messages.error(request, "Please check the shipment fields below.")
    else:
        form = StaffShipmentUpdateForm(
            instance=shipment,
            order=order,
            initial={"order_status": order.status},
        )

    return render(
        request,
        "dashboard/order_manage.html",
        {"order": order, "shipment": shipment, "form": form},
    )


@staff_required
def shipping_settings_view(request):
    """Staff view to configure storefront shipping rates and delivery windows."""
    instance = ShippingSettings.objects.filter(is_active=True).first()
    if request.method == "POST":
        form = ShippingSettingsForm(request.POST, instance=instance)
        if form.is_valid():
            form.save()
            messages.success(request, "Shipping rates and delivery settings saved.")
            return redirect("dashboard:shipping_settings")
        messages.error(request, "Please correct the shipping configuration fields.")
    else:
        form = ShippingSettingsForm(instance=instance)

    return render(
        request,
        "dashboard/shipping_settings.html",
        {"form": form, "shipping_config": instance},
    )
