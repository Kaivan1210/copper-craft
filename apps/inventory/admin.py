from django.contrib import admin

from apps.inventory.models import StockItem, StockMovement


@admin.register(StockItem)
class StockItemAdmin(admin.ModelAdmin):
    list_display = (
        "product",
        "quantity_on_hand",
        "reserved_quantity",
        "available_quantity",
        "low_stock_threshold",
        "allow_backorder",
    )
    search_fields = ("product__name", "product__sku")
    list_editable = ("quantity_on_hand", "low_stock_threshold", "allow_backorder")


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = (
        "stock_item",
        "movement_type",
        "quantity_delta",
        "reason",
        "related_order",
        "performed_by",
        "created_at",
    )
    list_filter = ("movement_type", "created_at")
    search_fields = ("stock_item__product__sku", "reason", "reference")
