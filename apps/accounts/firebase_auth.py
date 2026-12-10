import logging
from pathlib import Path

import firebase_admin
from django.conf import settings
from firebase_admin import auth as firebase_auth
from firebase_admin import credentials
from google.auth.exceptions import DefaultCredentialsError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token

logger = logging.getLogger(__name__)


class FirebaseAuthError(Exception):
    """Raised when Firebase Auth is unconfigured or ID token verification fails."""


def _resolve_service_account_path(raw_path: str) -> Path:
    """Resolve a Firebase service account JSON path relative to BASE_DIR if needed."""
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        base_dir = Path(getattr(settings, "BASE_DIR", "."))
        candidate = base_dir / candidate
    return candidate


def _auto_discover_service_account_path() -> Path | None:
    """Locate a Firebase service account JSON file in BASE_DIR when env path is unset."""
    base_dir = Path(getattr(settings, "BASE_DIR", "."))
    for pattern in ("firebase-service-account*.json", "*firebase*adminsdk*.json", "serviceAccountKey*.json"):
        matches = sorted(base_dir.glob(pattern))
        for match in matches:
            if match.is_file():
                return match
    return None


def get_firebase_app():
    """Return or initialize the Firebase Admin app using a service account JSON key or project ID."""
    project_id = getattr(settings, "FIREBASE_PROJECT_ID", "")
    key_path_setting = (getattr(settings, "FIREBASE_SERVICE_ACCOUNT_KEY_PATH", "") or "").strip()

    if not project_id and not key_path_setting:
        raise FirebaseAuthError(
            "Firebase authentication is not configured (missing FIREBASE_PROJECT_ID)."
        )

    app_name = f"copper_craft_{project_id or 'default'}"
    try:
        return firebase_admin.get_app(app_name)
    except ValueError:
        options = {"projectId": project_id} if project_id else None
        if key_path_setting:
            cred_path = _resolve_service_account_path(key_path_setting)
            if not cred_path.is_file():
                raise FirebaseAuthError(
                    "Configured FIREBASE_SERVICE_ACCOUNT_KEY_PATH file was not found."
                )
            cred = credentials.Certificate(str(cred_path))
            return firebase_admin.initialize_app(
                credential=cred,
                options=options,
                name=app_name,
            )

        discovered = _auto_discover_service_account_path()
        if discovered is not None:
            cred = credentials.Certificate(str(discovered))
            return firebase_admin.initialize_app(
                credential=cred,
                options=options,
                name=app_name,
            )

        return firebase_admin.initialize_app(
            options=options,
            name=app_name,
        )


def _raise_verification_error(exc: Exception, log_label: str) -> None:
    logger.warning("%s: %s", log_label, exc)
    if getattr(settings, "DEBUG", False):
        raise FirebaseAuthError(
            f"Invalid or expired Firebase sign-in token ({type(exc).__name__}: {exc})."
        ) from exc
    raise FirebaseAuthError("Invalid or expired Firebase sign-in token.") from exc


def verify_firebase_id_token(id_token: str) -> dict:
    """
    Cryptographically verify a Firebase ID token (JWT) on the server.
    Requires a verified email claim before allowing account sign-in or linking.
    """
    token = (id_token or "").strip()
    if not token:
        raise FirebaseAuthError("Missing Firebase ID token.")

    app = get_firebase_app()
    project_id = getattr(settings, "FIREBASE_PROJECT_ID", "") or getattr(app, "project_id", "")
    try:
        decoded = firebase_auth.verify_id_token(
            token, app=app, check_revoked=False, clock_skew_seconds=60
        )
    except DefaultCredentialsError:
        if not project_id:
            raise FirebaseAuthError(
                "Firebase project ID is missing for public certificate verification."
            )
        try:
            decoded = google_id_token.verify_firebase_token(
                token,
                google_requests.Request(),
                audience=project_id,
                clock_skew_in_seconds=60,
            )
        except Exception as exc:
            _raise_verification_error(exc, "Firebase public-cert ID token verification failed")
    except Exception as exc:
        _raise_verification_error(exc, "Firebase ID token verification failed")

    uid = (decoded.get("uid") or decoded.get("sub") or "").strip()
    email = (decoded.get("email") or "").strip().lower()
    email_verified = bool(decoded.get("email_verified", False))

    if not uid or not email:
        raise FirebaseAuthError("Firebase account did not provide a valid email address.")
    if not email_verified:
        raise FirebaseAuthError(
            "Your Firebase email address must be verified before signing in."
        )

    return {
        "uid": uid,
        "email": email,
        "name": (decoded.get("name") or "").strip(),
        "email_verified": True,
    }
