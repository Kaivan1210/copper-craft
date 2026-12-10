from django.contrib import admin

from apps.payments.models import (
    Payment,
    PaymentScreenshot,
    PaymentSettings,
    PaymentTransaction,
    PaymentVerification,
    PaymentWebhookEvent,
    RefundRecord,
)


@admin.register(PaymentSettings)
class PaymentSettingsAdmin(admin.ModelAdmin):
    list_display = (
        "merchant_name",
        "upi_id",
        "whatsapp_number",
        "enable_qr_payment",
        "enable_whatsapp_confirmation",
        "is_active",
        "updated_at",
    )
    list_filter = ("is_active", "enable_qr_payment")


class PaymentScreenshotInline(admin.TabularInline):
    model = PaymentScreenshot
    extra = 0
    readonly_fields = ("uploaded_by", "original_filename", "created_at")


class PaymentVerificationInline(admin.TabularInline):
    model = PaymentVerification
    extra = 0
    readonly_fields = (
        "previous_status",
        "new_status",
        "verified_by",
        "bank_reference_checked",
        "rejection_reason",
        "internal_notes",
        "created_at",
    )


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "payment_reference",
        "order",
        "payment_method",
        "amount",
        "utr_reference",
        "status",
        "submitted_at",
        "verified_at",
    )
    list_filter = ("status", "payment_method")
    search_fields = ("payment_reference", "order__order_number", "utr_reference")
    inlines = [PaymentScreenshotInline, PaymentVerificationInline]


@admin.register(PaymentTransaction)
class PaymentTransactionAdmin(admin.ModelAdmin):
    list_display = (
        "transaction_reference",
        "order",
        "provider",
        "provider_order_id",
        "provider_payment_id",
        "amount",
        "currency",
        "status",
        "paid_at",
    )
    list_filter = ("status", "provider", "currency")
    search_fields = (
        "transaction_reference",
        "provider_order_id",
        "provider_payment_id",
        "order__order_number",
    )


@admin.register(PaymentWebhookEvent)
class PaymentWebhookEventAdmin(admin.ModelAdmin):
    list_display = ("event_id", "event_type", "provider_order_id", "processed_successfully", "created_at")
    list_filter = ("event_type", "processed_successfully")
    search_fields = ("event_id", "provider_order_id", "provider_payment_id")


@admin.register(RefundRecord)
class RefundRecordAdmin(admin.ModelAdmin):
    list_display = ("refund_reference", "transaction", "amount", "status", "created_at")
    list_filter = ("status",)
