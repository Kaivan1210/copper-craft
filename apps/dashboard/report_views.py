from django.db.models import F
from django.shortcuts import render

from apps.accounts.permissions import staff_required
from apps.dashboard.analytics import (
    build_csv_response,
    generate_report_dataset,
    get_analytics_chart_data,
    get_dashboard_metrics,
)
from apps.dashboard.forms import DateRangeFilterForm
from apps.inventory.models import StockItem

SUPPORTED_REPORTS = [
    ("sales", "Sales Report"),
    ("orders", "Order Report"),
    ("products", "Product Performance Report"),
    ("inventory", "Inventory Report"),
    ("coupons", "Coupon Usage Report"),
    ("customers", "Customer Registration Report"),
]


@staff_required
def analytics_view(request):
    """Interactive Chart.js sales, status distribution, and category performance dashboard."""
    form = DateRangeFilterForm(request.GET or None)
    granularity = "daily"
    date_from = None
    date_to = None

    if form.is_valid():
        granularity = form.cleaned_data.get("granularity") or "daily"
        date_from = form.cleaned_data.get("date_from")
        date_to = form.cleaned_data.get("date_to")

    metrics = get_dashboard_metrics(date_from=date_from, date_to=date_to)
    chart_data = get_analytics_chart_data(
        granularity=granularity, date_from=date_from, date_to=date_to
    )

    return render(
        request,
        "dashboard/analytics.html",
        {
            "filter_form": form,
            "metrics": metrics,
            "chart_data": chart_data,
        },
    )


@staff_required
def inventory_export_csv(request):
    """Export current inventory levels and stock status to a formula-safe CSV."""
    dataset = generate_report_dataset("inventory")
    return build_csv_response(
        "copper_craft_inventory.csv", dataset["headers"], dataset["rows"]
    )


@staff_required
def reports_view(request):
    """Render business reports and export any report safely as CSV."""
    report_type = request.GET.get("type", "sales")
    valid_keys = {k for k, _ in SUPPORTED_REPORTS}
    if report_type not in valid_keys:
        report_type = "sales"

    form = DateRangeFilterForm(request.GET or None)
    date_from = None
    date_to = None
    if form.is_valid():
        date_from = form.cleaned_data.get("date_from")
        date_to = form.cleaned_data.get("date_to")

    dataset = generate_report_dataset(
        report_type, date_from=date_from, date_to=date_to
    )

    if request.GET.get("export") == "csv":
        return build_csv_response(
            f"copper_craft_{report_type}_report.csv",
            dataset["headers"],
            dataset["rows"],
        )

    return render(
        request,
        "dashboard/reports.html",
        {
            "supported_reports": SUPPORTED_REPORTS,
            "report_type": report_type,
            "filter_form": form,
            "dataset": dataset,
        },
    )
