from django.contrib import admin

from apps.products.models import (
    Product,
    ProductCategory,
    ProductImage,
    ProductSpecification,
    ProductTag,
    WishlistItem,
)


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 1
    fields = ("image", "alt_text", "sort_order", "is_primary")


class ProductSpecificationInline(admin.TabularInline):
    model = ProductSpecification
    extra = 2


@admin.register(ProductCategory)
class ProductCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "parent", "display_order", "is_active", "created_at")
    list_filter = ("is_active", "parent")
    search_fields = ("name", "description")
    prepopulated_fields = {"slug": ("name",)}
    list_editable = ("display_order", "is_active")


@admin.register(ProductTag)
class ProductTagAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name",)
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "sku",
        "category",
        "regular_price",
        "sale_price",
        "stock_quantity",
        "status",
        "is_best_seller",
        "is_featured",
        "is_active",
    )
    list_filter = (
        "category",
        "status",
        "finish_type",
        "is_best_seller",
        "is_featured",
        "is_active",
        "tags",
    )
    search_fields = ("name", "sku", "short_description", "full_description")
    prepopulated_fields = {"slug": ("name",)}
    filter_horizontal = ("tags",)
    list_editable = ("regular_price", "sale_price", "status", "is_featured", "is_active")
    inlines = [ProductImageInline, ProductSpecificationInline]
    fieldsets = (
        (
            "Core Product Details",
            {
                "fields": (
                    "category",
                    "tags",
                    "name",
                    "slug",
                    "sku",
                    "short_description",
                    "full_description",
                )
            },
        ),
        (
            "Pricing & Inventory",
            {
                "fields": (
                    "regular_price",
                    "sale_price",
                    "stock_quantity",
                    "status",
                    "is_best_seller",
                    "is_featured",
                    "is_active",
                    "popularity_score",
                )
            },
        ),
        (
            "Copper Craft Specifications",
            {
                "fields": (
                    "material_details",
                    "purity_grade",
                    "finish_type",
                    "capacity_ml",
                    "weight_grams",
                    "dimensions",
                    "care_instructions",
                )
            },
        ),
        (
            "SEO Metadata",
            {
                "fields": ("seo_title", "meta_description"),
                "classes": ("collapse",),
            },
        ),
    )


@admin.register(WishlistItem)
class WishlistItemAdmin(admin.ModelAdmin):
    list_display = ("product", "user", "session_key", "created_at")
    search_fields = ("product__name", "user__username")
