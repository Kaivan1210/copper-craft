from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from apps.accounts.models import User, UserAddress


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = (
        "username",
        "email",
        "first_name",
        "last_name",
        "role_label",
        "is_staff",
        "is_verified",
        "marketing_opt_in",
    )
    list_filter = ("is_staff", "is_superuser", "is_active", "is_verified")
    search_fields = ("username", "email", "first_name", "last_name")
    fieldsets = UserAdmin.fieldsets + (
        (
            "Customer Details & Privacy",
            {"fields": ("phone_number", "firebase_uid", "is_verified", "marketing_opt_in")},
        ),
    )


@admin.register(UserAddress)
class UserAddressAdmin(admin.ModelAdmin):
    list_display = ("user", "label", "full_name", "city", "country", "is_default")
    list_filter = ("country", "is_default")
    search_fields = ("user__username", "user__email", "full_name", "city")
