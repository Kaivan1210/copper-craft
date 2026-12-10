from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class ProductAuditLog(TimeStampedModel):
    """Audit trail recording staff changes to products and categories."""

    class Action(models.TextChoices):
        CREATED = "created", "Created"
        UPDATED = "updated", "Updated"
        PUBLISHED = "published", "Published"
        UNPUBLISHED = "unpublished", "Unpublished (Draft)"
        ARCHIVED = "archived", "Archived"
        DELETED = "deleted", "Deleted"
        BULK_ACTION = "bulk_action", "Bulk Action"

    entity_type = models.CharField(max_length=40, default="Product")
    entity_identifier = models.CharField(max_length=120)
    entity_name = models.CharField(max_length=180)
    action = models.CharField(max_length=24, choices=Action.choices)
    summary = models.CharField(max_length=255, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="product_audit_logs",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["entity_type", "-created_at"]),
            models.Index(fields=["action", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"[{self.action}] {self.entity_name} ({self.entity_identifier})"
