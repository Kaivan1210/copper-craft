from django.core.cache import cache
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.core.models import NavigationLink, SiteSettings
from apps.products.models import ProductCategory

SITE_CONTEXT_CACHE_KEYS = (
    "cc:site_settings",
    "cc:nav_links",
    "cc:nav_categories",
)


@receiver([post_save, post_delete], sender=SiteSettings)
@receiver([post_save, post_delete], sender=NavigationLink)
@receiver([post_save, post_delete], sender=ProductCategory)
def invalidate_storefront_cache(**kwargs) -> None:
    """Clear cached storefront navigation and settings whenever CMS records change."""
    cache.delete_many(SITE_CONTEXT_CACHE_KEYS)
