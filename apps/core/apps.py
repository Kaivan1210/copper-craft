from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    verbose_name = "Core & Storefront Configuration"

    def ready(self):
        import apps.core.signals  # noqa: F401
        from apps.core.asset_sync import sync_static_images

        sync_static_images()
