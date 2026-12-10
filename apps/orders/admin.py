from django.contrib import admin

from apps.orders.models import (
    Order,
    OrderItem,
    OrderStatusHistory,
    Shipment,
    ShippingSettings,
)


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = (
        "product",
        "product_name",
        "product_sku",
        "quantity",
        "unit_price",
        "tax_amount",
        "line_total",
    )


class OrderStatusHistoryInline(admin.TabularInline):
    model = OrderStatusHistory
    extra = 0


class ShipmentInline(admin.StackedInline):
    model = Shipment
    extra = 0


@admin.register(ShippingSettings)
class ShippingSettingsAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "carrier_name",
        "standard_rate",
        "free_shipping_threshold",
        "estimated_min_days",
        "estimated_max_days",
        "is_active",
    )
    list_editable = ("standard_rate", "free_shipping_threshold", "is_active")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "order_number",
        "shipping_full_name",
        "email",
        "status",
        "subtotal",
        "discount_amount",
        "shipping_cost",
        "total_amount",
        "created_at",
    )
    list_filter = ("status", "created_at")
    search_fields = ("order_number", "email", "shipping_full_name", "coupon_code")
    inlines = [OrderItemInline, ShipmentInline, OrderStatusHistoryInline]


@admin.register(Shipment)
class ShipmentAdmin(admin.ModelAdmin):
    list_display = ("order", "status", "carrier_name", "tracking_number", "shipped_at", "delivered_at")
    list_filter = ("status",)
    search_fields = ("order__order_number", "tracking_number", "carrier_name")
