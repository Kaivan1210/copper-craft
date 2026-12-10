from django.contrib import admin

from apps.dashboard.models import ProductAuditLog


@admin.register(ProductAuditLog)
class ProductAuditLogAdmin(admin.ModelAdmin):
    list_display = ("action", "entity_type", "entity_name", "entity_identifier", "actor", "created_at")
    list_filter = ("action", "entity_type", "created_at")
    search_fields = ("entity_name", "entity_identifier", "summary")
