from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q

UserModel = get_user_model()


class EmailOrUsernameBackend(ModelBackend):
    """Authenticate customers and staff using either email address or username."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        identifier = (username or kwargs.get(UserModel.USERNAME_FIELD) or "").strip()
        if not identifier or not password:
            return None

        try:
            user = UserModel.objects.get(
                Q(email__iexact=identifier) | Q(username__iexact=identifier)
            )
        except (UserModel.DoesNotExist, UserModel.MultipleObjectsReturned):
            # Run the default password hasher once to mitigate timing enumeration.
            UserModel().set_password(password)
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
