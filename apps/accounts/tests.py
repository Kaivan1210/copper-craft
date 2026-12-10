import json
import re
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.firebase_auth import FirebaseAuthError
from apps.accounts.models import UserAddress

User = get_user_model()


class AccountsAuthSecurityTests(TestCase):
    def setUp(self):
        self.customer_password = "CopperCraft!2026"
        self.customer = User.objects.create_user(
            username="elena_rao",
            email="elena@example.com",
            password=self.customer_password,
            first_name="Elena",
            last_name="Rao",
        )
        self.staff_user = User.objects.create_user(
            username="artisan_staff",
            email="staff@coppercraft.example",
            password=self.customer_password,
            is_staff=True,
        )

    def test_registration_hashes_password_and_normalizes_email(self):
        raw_pw = "StrongHammer#99"
        response = self.client.post(
            reverse("accounts:register"),
            {
                "first_name": "Kabir",
                "last_name": "Sen",
                "email": "Kabir.Sen@Example.com",
                "phone_number": "+1 555 202 3300",
                "password1": raw_pw,
                "password2": raw_pw,
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        user = User.objects.get(email="kabir.sen@example.com")
        self.assertNotEqual(user.password, raw_pw)
        self.assertTrue(user.check_password(raw_pw))

    def test_duplicate_email_registration_is_rejected(self):
        raw_pw = "StrongHammer#99"
        response = self.client.post(
            reverse("accounts:register"),
            {
                "first_name": "Duplicate",
                "last_name": "User",
                "email": "ELENA@example.com",
                "password1": raw_pw,
                "password2": raw_pw,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.filter(email__iexact="elena@example.com").count(), 1)
        self.assertContains(response, "already exists")

    def test_login_with_email_or_username_and_open_redirect_protection(self):
        response = self.client.post(
            f"{reverse('accounts:login')}?next=https://malicious.example/phish",
            {
                "username": "elena@example.com",
                "password": self.customer_password,
            },
        )
        self.assertRedirects(response, reverse("accounts:profile"))

    def test_logout_requires_post_and_clears_session(self):
        self.client.force_login(self.customer)
        get_resp = self.client.get(reverse("accounts:logout"))
        self.assertEqual(get_resp.status_code, 405)

        post_resp = self.client.post(reverse("accounts:logout"), follow=True)
        self.assertEqual(post_resp.status_code, 200)
        self.assertFalse(post_resp.wsgi_request.user.is_authenticated)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_password_reset_flow_sends_token_and_updates_password(self):
        response = self.client.post(
            reverse("accounts:password_reset"),
            {"email": "elena@example.com"},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

        body = mail.outbox[0].body
        match = re.search(r"(/accounts/reset/[^\s]+)", body)
        self.assertIsNotNone(match)
        reset_url = match.group(1)

        # Follow reset link (Django redirects to set-password token URL)
        confirm_page = self.client.get(reset_url, follow=True)
        self.assertEqual(confirm_page.status_code, 200)

        new_pw = "NewCopperVessel#2026"
        post_confirm = self.client.post(
            confirm_page.redirect_chain[-1][0],
            {"new_password1": new_pw, "new_password2": new_pw},
            follow=True,
        )
        self.assertEqual(post_confirm.status_code, 200)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.check_password(new_pw))

    def test_password_change_requires_login_and_updates_hash(self):
        anon = self.client.get(reverse("accounts:password_change"))
        self.assertEqual(anon.status_code, 302)

        self.client.force_login(self.customer)
        new_pw = "ChangedCopperKey#88"
        resp = self.client.post(
            reverse("accounts:password_change"),
            {
                "old_password": self.customer_password,
                "new_password1": new_pw,
                "new_password2": new_pw,
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.check_password(new_pw))

    def test_multiple_addresses_maintain_single_default(self):
        a1 = UserAddress.objects.create(
            user=self.customer,
            label="Home",
            full_name="Elena Rao",
            phone_number="555-0100",
            address_line1="101 Copper Ln",
            city="Austin",
            state="TX",
            postal_code="78701",
            is_default=False,
        )
        # First address automatically becomes default
        self.assertTrue(a1.is_default)

        a2 = UserAddress.objects.create(
            user=self.customer,
            label="Studio",
            full_name="Elena Rao",
            phone_number="555-0101",
            address_line1="202 Foundry St",
            city="Austin",
            state="TX",
            postal_code="78702",
            is_default=True,
        )
        a1.refresh_from_db()
        self.assertFalse(a1.is_default)
        self.assertTrue(a2.is_default)

    def test_anonymous_and_customer_access_restrictions(self):
        # Anonymous users are redirected from protected customer & staff routes
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 302)
        self.assertEqual(self.client.get(reverse("dashboard:index")).status_code, 302)
        self.assertEqual(self.client.get(reverse("inventory:stock_overview")).status_code, 302)

        # Authenticated customer must receive 403 Forbidden on staff routes
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("dashboard:index")).status_code, 403)
        self.assertEqual(self.client.get(reverse("inventory:stock_overview")).status_code, 403)

        # Staff user can access staff routes
        self.client.force_login(self.staff_user)
        self.assertEqual(self.client.get(reverse("dashboard:index")).status_code, 200)
        self.assertEqual(self.client.get(reverse("inventory:stock_overview")).status_code, 200)


class FirebaseAuthTests(TestCase):
    def setUp(self):
        cache.clear()
        self.existing_user = User.objects.create_user(
            username="existing_fb",
            email="existing@example.com",
            password="StrongPassword#1",
            first_name="Existing",
        )

    def tearDown(self):
        cache.clear()

    @override_settings(
        FIREBASE_PROJECT_ID="coppershop2011",
        FIREBASE_WEB_CONFIG={
            "apiKey": "test-key",
            "authDomain": "coppershop2011.firebaseapp.com",
            "projectId": "coppershop2011",
            "measurementId": "G-R3P7XZ82S5",
        },
    )
    def test_login_and_register_render_firebase_button_when_configured(self):
        for url_name in ("accounts:login", "accounts:register"):
            resp = self.client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, "Continue with Google")
            self.assertContains(resp, "firebase-web-config")

    @patch("apps.accounts.views.verify_firebase_id_token")
    def test_firebase_login_creates_new_customer_and_blocks_open_redirect(self, mock_verify):
        mock_verify.return_value = {
            "uid": "fb_uid_001",
            "email": "new.google@example.com",
            "name": "Maya Verma",
            "email_verified": True,
        }

        resp = self.client.post(
            reverse("accounts:firebase_login"),
            data=json.dumps(
                {
                    "id_token": "valid-jwt",
                    "next": "https://evil.example/phish",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["redirect_url"], reverse("accounts:profile"))

        user = User.objects.get(email="new.google@example.com")
        self.assertEqual(user.firebase_uid, "fb_uid_001")
        self.assertEqual(user.first_name, "Maya")
        self.assertEqual(user.last_name, "Verma")
        self.assertTrue(user.is_verified)
        self.assertFalse(user.has_usable_password())

    @patch("apps.accounts.views.verify_firebase_id_token")
    def test_firebase_login_links_existing_account_by_email(self, mock_verify):
        mock_verify.return_value = {
            "uid": "fb_uid_existing",
            "email": "existing@example.com",
            "name": "Existing User",
            "email_verified": True,
        }

        resp = self.client.post(
            reverse("accounts:firebase_login"),
            data=json.dumps({"id_token": "valid-jwt"}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        self.existing_user.refresh_from_db()
        self.assertEqual(self.existing_user.firebase_uid, "fb_uid_existing")
        self.assertEqual(User.objects.filter(email="existing@example.com").count(), 1)

    @patch("apps.accounts.views.verify_firebase_id_token")
    def test_firebase_login_rejects_invalid_or_unverified_token(self, mock_verify):
        mock_verify.side_effect = FirebaseAuthError("Invalid or expired Firebase sign-in token.")
        resp = self.client.post(
            reverse("accounts:firebase_login"),
            data=json.dumps({"id_token": "bad-token"}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 401)
        self.assertFalse(resp.json()["ok"])

    def test_firebase_app_uses_service_account_certificate_when_configured(self):
        import tempfile
        from pathlib import Path
        from apps.accounts.firebase_auth import get_firebase_app

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tmp:
            tmp.write('{"type": "service_account", "project_id": "coppershop2011"}')
            tmp_path = tmp.name

        try:
            with override_settings(
                FIREBASE_PROJECT_ID="coppershop2011",
                FIREBASE_SERVICE_ACCOUNT_KEY_PATH=tmp_path,
            ):
                with (
                    patch("apps.accounts.firebase_auth.firebase_admin.get_app", side_effect=ValueError),
                    patch("apps.accounts.firebase_auth.credentials.Certificate", return_value="MOCK_CRED") as mock_cert,
                    patch("apps.accounts.firebase_auth.firebase_admin.initialize_app", return_value="MOCK_APP") as mock_init,
                ):
                    app = get_firebase_app()
                    self.assertEqual(app, "MOCK_APP")
                    mock_cert.assert_called_once_with(tmp_path)
                    mock_init.assert_called_once_with(
                        credential="MOCK_CRED",
                        options={"projectId": "coppershop2011"},
                        name="copper_craft_coppershop2011",
                    )
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    @override_settings(
        FIREBASE_PROJECT_ID="coppershop2011",
        FIREBASE_SERVICE_ACCOUNT_KEY_PATH="missing-service-account.json",
    )
    def test_firebase_app_raises_when_service_account_file_missing(self):
        from apps.accounts.firebase_auth import get_firebase_app

        with patch("apps.accounts.firebase_auth.firebase_admin.get_app", side_effect=ValueError):
            with self.assertRaises(FirebaseAuthError):
                get_firebase_app()

    def test_login_page_sets_coop_allow_popups_for_google_signin(self):
        resp = self.client.get(reverse("accounts:login"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.headers.get("Cross-Origin-Opener-Policy"),
            "same-origin-allow-popups",
        )

    @override_settings(FIREBASE_PROJECT_ID="coppershop2011")
    def test_verify_firebase_id_token_tolerates_clock_skew(self):
        from apps.accounts.firebase_auth import verify_firebase_id_token

        with (
            patch("apps.accounts.firebase_auth.get_firebase_app", return_value="MOCK_APP"),
            patch(
                "apps.accounts.firebase_auth.firebase_auth.verify_id_token",
                return_value={
                    "uid": "u123",
                    "email": "user@example.com",
                    "email_verified": True,
                    "name": "Copper Buyer",
                },
            ) as mock_verify,
        ):
            claims = verify_firebase_id_token("jwt-sample")
            self.assertEqual(claims["uid"], "u123")
            mock_verify.assert_called_once_with(
                "jwt-sample", app="MOCK_APP", check_revoked=False, clock_skew_seconds=60
            )

    @override_settings(FIREBASE_PROJECT_ID="coppershop2011")
    def test_verify_firebase_id_token_falls_back_on_default_credentials_error(self):
        from google.auth.exceptions import DefaultCredentialsError
        from apps.accounts.firebase_auth import verify_firebase_id_token

        with (
            patch("apps.accounts.firebase_auth.get_firebase_app", return_value="MOCK_APP"),
            patch(
                "apps.accounts.firebase_auth.firebase_auth.verify_id_token",
                side_effect=DefaultCredentialsError("missing ADC"),
            ),
            patch(
                "apps.accounts.firebase_auth.google_id_token.verify_firebase_token",
                return_value={
                    "sub": "uid_public_cert",
                    "email": "public.cert@example.com",
                    "email_verified": True,
                    "name": "Cert Buyer",
                },
            ) as mock_public_verify,
        ):
            claims = verify_firebase_id_token("jwt-sample")
            self.assertEqual(claims["uid"], "uid_public_cert")
            self.assertEqual(claims["email"], "public.cert@example.com")
            mock_public_verify.assert_called_once()
            _, kwargs = mock_public_verify.call_args
            self.assertEqual(kwargs["audience"], "coppershop2011")
            self.assertEqual(kwargs["clock_skew_in_seconds"], 60)

