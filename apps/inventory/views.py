from django.shortcuts import render

from apps.accounts.permissions import staff_required
from apps.inventory.models import StockItem


@staff_required
def stock_overview(request):
    """Staff-only inventory summary view."""
    stock_items = StockItem.objects.select_related("product", "product__category").all()
    return render(
        request,
        "inventory/stock_overview.html",
        {"stock_items": stock_items},
    )
