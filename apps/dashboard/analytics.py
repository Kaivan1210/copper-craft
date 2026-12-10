import csv
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Count, F, Q, Sum
from django.db.models.functions import Coalesce, TruncDate, TruncMonth, TruncYear
from django.http import HttpResponse
from django.utils import timezone

from apps.cart.models import Coupon, CouponUsage
from apps.inventory.models import StockItem
from apps.orders.models import Order, OrderItem
from apps.products.models import Product

User = get_user_model()

# Recognized revenue includes confirmed/fulfilled orders and excludes unpaid, cancelled, and refunded orders.
REVENUE_STATUSES = [
    Order.Status.PAID,
    Order.Status.PROCESSING,
    Order.Status.PACKED,
    Order.Status.SHIPPED,
    Order.Status.DELIVERED,
]

AWAITING_PROCESSING_STATUSES = [
    Order.Status.PAID,
    Order.Status.PROCESSING,
    Order.Status.PACKED,
]

CANCELLED_OR_REFUNDED_STATUSES = [
    Order.Status.CANCELLED,
    Order.Status.REFUND_PENDING,
    Order.Status.REFUNDED,
]

CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value) -> str:
    """Neutralize spreadsheet formula injection characters in CSV exports."""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in CSV_FORMULA_PREFIXES:
        return f"'{text}"
    return text


def build_csv_response(filename: str, headers: list[str], rows: list[list]) -> HttpResponse:
    """Create a UTF-8 CSV HttpResponse with formula-safe cells."""
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    writer.writerow([sanitize_csv_cell(h) for h in headers])
    for row in rows:
        writer.writerow([sanitize_csv_cell(cell) for cell in row])
    return response


def _filter_orders_by_date(queryset, date_from: date | None, date_to: date | None):
    if date_from:
        queryset = queryset.filter(created_at__date__gte=date_from)
    if date_to:
        queryset = queryset.filter(created_at__date__lte=date_to)
    return queryset


def get_dashboard_metrics(date_from: date | None = None, date_to: date | None = None) -> dict:
    """Compute live MySQL-backed dashboard KPIs for the selected date window."""
    orders_qs = _filter_orders_by_date(Order.objects.all(), date_from, date_to)
    revenue_orders = orders_qs.filter(status__in=REVENUE_STATUSES)

    recognized_revenue = revenue_orders.aggregate(
        total=Coalesce(Sum("total_amount"), Decimal("0.00"))
    )["total"]
    refunded_total = orders_qs.filter(status=Order.Status.REFUNDED).aggregate(
        total=Coalesce(Sum("total_amount"), Decimal("0.00"))
    )["total"]

    total_orders = orders_qs.count()
    awaiting_processing_count = orders_qs.filter(
        status__in=AWAITING_PROCESSING_STATUSES
    ).count()
    completed_orders_count = orders_qs.filter(status=Order.Status.DELIVERED).count()
    cancelled_orders_count = orders_qs.filter(
        status__in=CANCELLED_OR_REFUNDED_STATUSES
    ).count()
    pending_payment_count = orders_qs.filter(status=Order.Status.PENDING).count()

    registered_customers_count = User.objects.filter(
        is_staff=False, is_superuser=False
    ).count()
    active_products_count = Product.objects.filter(
        is_active=True, status=Product.Status.ACTIVE
    ).count()
    draft_products_count = Product.objects.filter(status=Product.Status.DRAFT).count()

    stock_annotated = StockItem.objects.select_related("product").annotate(
        available=F("quantity_on_hand") - F("reserved_quantity")
    )
    low_stock_count = stock_annotated.filter(
        available__gt=0, available__lte=F("low_stock_threshold")
    ).count()
    out_of_stock_count = stock_annotated.filter(available__lte=0).count()

    best_sellers_qs = OrderItem.objects.filter(order__status__in=REVENUE_STATUSES)
    if date_from:
        best_sellers_qs = best_sellers_qs.filter(order__created_at__date__gte=date_from)
    if date_to:
        best_sellers_qs = best_sellers_qs.filter(order__created_at__date__lte=date_to)

    best_selling_products = list(
        best_sellers_qs.values("product_id", "product_name", "product_sku")
        .annotate(
            units_sold=Coalesce(Sum("quantity"), 0),
            revenue=Coalesce(Sum("line_total"), Decimal("0.00")),
        )
        .order_by("-units_sold", "-revenue")[:6]
    )

    return {
        "recognized_revenue": recognized_revenue,
        "refunded_total": refunded_total,
        "total_orders": total_orders,
        "awaiting_processing_count": awaiting_processing_count,
        "completed_orders_count": completed_orders_count,
        "cancelled_orders_count": cancelled_orders_count,
        "pending_payment_count": pending_payment_count,
        "registered_customers_count": registered_customers_count,
        "active_products_count": active_products_count,
        "draft_products_count": draft_products_count,
        "low_stock_count": low_stock_count,
        "out_of_stock_count": out_of_stock_count,
        "best_selling_products": best_selling_products,
    }


def get_analytics_chart_data(
    granularity: str = "daily",
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    """Return Chart.js-ready labels and datasets computed strictly from MySQL ORM."""
    if not date_to:
        date_to = timezone.localdate()
    if not date_from:
        if granularity == "daily":
            date_from = date_to - timedelta(days=29)
        elif granularity == "monthly":
            date_from = date_to - timedelta(days=365)
        else:
            date_from = date_to - timedelta(days=365 * 5)

    revenue_orders = _filter_orders_by_date(
        Order.objects.filter(status__in=REVENUE_STATUSES), date_from, date_to
    )

    trunc_map = {
        "daily": (TruncDate("created_at"), "%b %d"),
        "monthly": (TruncMonth("created_at"), "%b %Y"),
        "yearly": (TruncYear("created_at"), "%Y"),
    }
    trunc_expr, date_fmt = trunc_map.get(granularity, trunc_map["daily"])

    series = (
        revenue_orders.annotate(period=trunc_expr)
        .values("period")
        .annotate(
            revenue=Coalesce(Sum("total_amount"), Decimal("0.00")),
            orders=Count("id"),
        )
        .order_by("period")
    )

    sales_labels = []
    sales_revenue = []
    sales_orders = []
    for row in series:
        if row["period"] is not None:
            sales_labels.append(row["period"].strftime(date_fmt))
            sales_revenue.append(float(row["revenue"]))
            sales_orders.append(row["orders"])

    all_orders_period = _filter_orders_by_date(Order.objects.all(), date_from, date_to)
    status_lookup = dict(Order.Status.choices)
    status_rows = (
        all_orders_period.values("status")
        .annotate(total=Count("id"))
        .order_by("-total")
    )
    status_labels = [status_lookup.get(r["status"], r["status"]) for r in status_rows]
    status_counts = [r["total"] for r in status_rows]

    category_rows = (
        OrderItem.objects.filter(
            order__status__in=REVENUE_STATUSES,
            order__created_at__date__gte=date_from,
            order__created_at__date__lte=date_to,
        )
        .values("product__category__name")
        .annotate(
            revenue=Coalesce(Sum("line_total"), Decimal("0.00")),
            units=Coalesce(Sum("quantity"), 0),
        )
        .order_by("-revenue")
    )
    category_labels = [r["product__category__name"] or "Uncategorized" for r in category_rows]
    category_revenue = [float(r["revenue"]) for r in category_rows]

    return {
        "granularity": granularity,
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "sales_labels": sales_labels,
        "sales_revenue": sales_revenue,
        "sales_orders": sales_orders,
        "status_labels": status_labels,
        "status_counts": status_counts,
        "category_labels": category_labels,
        "category_revenue": category_revenue,
    }


def generate_report_dataset(
    report_type: str,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    """Generate headers, rows, and metadata for the 6 supported business reports."""
    if report_type == "sales":
        qs = _filter_orders_by_date(
            Order.objects.filter(status__in=REVENUE_STATUSES), date_from, date_to
        )
        grouped = (
            qs.annotate(day=TruncDate("created_at"))
            .values("day")
            .annotate(
                order_count=Count("id"),
                gross_subtotal=Coalesce(Sum("subtotal"), Decimal("0.00")),
                discounts=Coalesce(Sum("discount_amount"), Decimal("0.00")),
                shipping=Coalesce(Sum("shipping_cost"), Decimal("0.00")),
                taxes=Coalesce(Sum("tax_amount"), Decimal("0.00")),
                net_revenue=Coalesce(Sum("total_amount"), Decimal("0.00")),
            )
            .order_by("-day")
        )
        headers = ["Date", "Paid Orders", "Subtotal", "Discounts", "Shipping", "Tax", "Recognized Revenue"]
        rows = [
            [
                r["day"].isoformat() if r["day"] else "",
                r["order_count"],
                f"{r['gross_subtotal']:.2f}",
                f"{r['discounts']:.2f}",
                f"{r['shipping']:.2f}",
                f"{r['taxes']:.2f}",
                f"{r['net_revenue']:.2f}",
            ]
            for r in grouped
        ]
        return {"title": "Sales Report (Recognized Revenue)", "headers": headers, "rows": rows}

    if report_type == "orders":
        qs = _filter_orders_by_date(
            Order.objects.select_related("shipment").order_by("-created_at"),
            date_from,
            date_to,
        )
        headers = ["Order #", "Date", "Customer", "Email", "Status", "Shipment", "Subtotal", "Discount", "Shipping", "Total"]
        rows = [
            [
                o.order_number,
                o.created_at.strftime("%Y-%m-%d %H:%M"),
                o.shipping_full_name,
                o.email,
                o.get_status_display(),
                o.shipment.get_status_display() if hasattr(o, "shipment") else "—",
                f"{o.subtotal:.2f}",
                f"{o.discount_amount:.2f}",
                f"{o.shipping_cost:.2f}",
                f"{o.total_amount:.2f}",
            ]
            for o in qs
        ]
        return {"title": "Order Report", "headers": headers, "rows": rows}

    if report_type == "products":
        items_qs = OrderItem.objects.filter(order__status__in=REVENUE_STATUSES)
        if date_from:
            items_qs = items_qs.filter(order__created_at__date__gte=date_from)
        if date_to:
            items_qs = items_qs.filter(order__created_at__date__lte=date_to)
        grouped = (
            items_qs.values("product_sku", "product_name", "product__category__name")
            .annotate(
                units_sold=Coalesce(Sum("quantity"), 0),
                product_revenue=Coalesce(Sum("line_total"), Decimal("0.00")),
            )
            .order_by("-units_sold", "-product_revenue")
        )
        headers = ["SKU", "Product", "Category", "Units Sold", "Product Revenue"]
        rows = [
            [
                r["product_sku"],
                r["product_name"],
                r["product__category__name"] or "—",
                r["units_sold"],
                f"{r['product_revenue']:.2f}",
            ]
            for r in grouped
        ]
        return {"title": "Product Performance Report", "headers": headers, "rows": rows}

    if report_type == "inventory":
        stock_qs = StockItem.objects.select_related("product", "product__category").order_by(
            "product__name"
        )
        headers = ["SKU", "Product", "Category", "On Hand", "Reserved", "Available", "Low-Stock Threshold", "Status"]
        rows = []
        for s in stock_qs:
            if s.available_quantity <= 0:
                state = "Out of Stock"
            elif s.is_low_stock:
                state = "Low Stock"
            else:
                state = "Healthy"
            rows.append(
                [
                    s.product.sku,
                    s.product.name,
                    s.product.category.name,
                    s.quantity_on_hand,
                    s.reserved_quantity,
                    s.available_quantity,
                    s.low_stock_threshold,
                    state,
                ]
            )
        return {"title": "Inventory Report", "headers": headers, "rows": rows}

    if report_type == "coupons":
        usage_filter = Q()
        if date_from:
            usage_filter &= Q(usages__created_at__date__gte=date_from)
        if date_to:
            usage_filter &= Q(usages__created_at__date__lte=date_to)
        coupons_qs = Coupon.objects.annotate(
            period_uses=Count("usages", filter=usage_filter),
            total_discount_granted=Coalesce(
                Sum("usages__discount_amount", filter=usage_filter), Decimal("0.00")
            ),
        ).order_by("-period_uses", "code")
        headers = ["Code", "Type", "Value", "Min Order", "Uses (Period)", "Total Uses", "Discount Granted", "Active"]
        rows = [
            [
                c.code,
                c.get_discount_type_display(),
                f"{c.discount_value:.2f}",
                f"{c.min_order_amount:.2f}",
                c.period_uses,
                c.times_used,
                f"{c.total_discount_granted:.2f}",
                "Yes" if c.is_active else "No",
            ]
            for c in coupons_qs
        ]
        return {"title": "Coupon Usage Report", "headers": headers, "rows": rows}

    # customers report
    customers_qs = User.objects.filter(is_staff=False, is_superuser=False).annotate(
        order_count=Count("orders", filter=Q(orders__status__in=REVENUE_STATUSES)),
        lifetime_spend=Coalesce(
            Sum("orders__total_amount", filter=Q(orders__status__in=REVENUE_STATUSES)),
            Decimal("0.00"),
        ),
    )
    if date_from:
        customers_qs = customers_qs.filter(date_joined__date__gte=date_from)
    if date_to:
        customers_qs = customers_qs.filter(date_joined__date__lte=date_to)

    headers = ["Joined Date", "Name", "Email", "Phone", "Paid Orders", "Recognized Spend"]
    rows = [
        [
            u.date_joined.strftime("%Y-%m-%d"),
            u.get_full_name() or u.username,
            u.email,
            u.phone_number,
            u.order_count,
            f"{u.lifetime_spend:.2f}",
        ]
        for u in customers_qs.order_by("-date_joined")
    ]
    return {"title": "Customer Registration Report", "headers": headers, "rows": rows}
