from django.contrib.auth.models import AbstractUser
from django.db import models, transaction

from apps.core.models import TimeStampedModel


class User(AbstractUser):
    """Custom user model supporting customer, staff, and superuser roles."""

    email = models.EmailField(unique=True)
    phone_number = models.CharField(max_length=30, blank=True)
    firebase_uid = models.CharField(
        max_length=128, unique=True, null=True, blank=True, db_index=True
    )
    is_verified = models.BooleanField(default=False)
    marketing_opt_in = models.BooleanField(
        default=False,
        help_text="Allow Copper Craft product updates and seasonal workshop dispatches.",
    )

    REQUIRED_FIELDS = ["email"]

    class Meta:
        ordering = ["-date_joined"]

    def __str__(self) -> str:
        return self.get_full_name() or self.email or self.username

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    @property
    def role_label(self) -> str:
        if self.is_superuser:
            return "Superuser"
        if self.is_staff:
            return "Staff"
        return "Customer"


class UserAddress(TimeStampedModel):
    """Saved delivery address belonging to a customer with single-default invariant."""

    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="addresses"
    )
    label = models.CharField(max_length=60, default="Home")
    full_name = models.CharField(max_length=120)
    phone_number = models.CharField(max_length=30)
    address_line1 = models.CharField(max_length=255)
    address_line2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=20)
    country = models.CharField(max_length=80, default="United States")
    is_default = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = "User Addresses"
        ordering = ["-is_default", "-updated_at"]

    def __str__(self) -> str:
        return f"{self.label} — {self.full_name} ({self.city})"

    @transaction.atomic
    def save(self, *args, **kwargs):
        if not self.user.addresses.exclude(pk=self.pk).exists():
            self.is_default = True
        if self.is_default:
            self.user.addresses.exclude(pk=self.pk).filter(is_default=True).update(
                is_default=False
            )
        super().save(*args, **kwargs)
