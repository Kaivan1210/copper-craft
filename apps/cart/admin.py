from django.contrib import admin

from apps.cart.models import Cart, CartItem, Coupon, CouponUsage


class CartItemInline(admin.TabularInline):
    model = CartItem
    extra = 0


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "session_key", "applied_coupon", "is_active", "updated_at")
    list_filter = ("is_active",)
    inlines = [CartItemInline]


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "discount_type",
        "discount_value",
        "min_order_amount",
        "times_used",
        "usage_limit",
        "valid_from",
        "valid_until",
        "is_active",
    )
    list_filter = ("discount_type", "is_active")
    search_fields = ("code", "description")
    list_editable = ("is_active",)


@admin.register(CouponUsage)
class CouponUsageAdmin(admin.ModelAdmin):
    list_display = ("coupon", "user", "email", "order", "discount_amount", "created_at")
    search_fields = ("coupon__code", "user__username", "email", "order__order_number")
