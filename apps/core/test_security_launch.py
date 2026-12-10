from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import UserAddress
from apps.cart.models import Cart, CartItem
from apps.core.models import SiteSettings
from apps.orders.models import Order
from apps.products.models import Product, ProductCategory
from apps.products.validators import validate_product_image
from apps.reviews.models import ProductReview

User = get_user_model()


class SecurityAndLaunchReadinessTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user_a = User.objects.create_user(
            username="user_a",
            email="a@example.com",
            password="StrongPassword#1",
        )
        self.user_b = User.objects.create_user(
            username="user_b",
            email="b@example.com",
            password="StrongPassword#1",
        )
        self.addr_a = UserAddress.objects.create(
            user=self.user_a,
            label="Home",
            full_name="User A",
            phone_number="555-0101",
            address_line1="10 Copper Rd",
            city="Austin",
            state="TX",
            postal_code="78701",
        )
        self.cat = ProductCategory.objects.create(
            name="Copper Jugs", slug="copper-jugs", is_active=True
        )
        self.prod = Product.objects.create(
            category=self.cat,
            name="Copper Jug",
            slug="copper-jug",
            sku="CC-SEC-01",
            short_description="Test jug",
            full_description="Test jug",
            regular_price=Decimal("50.00"),
            stock_quantity=5,
            status=Product.Status.ACTIVE,
            is_active=True,
        )
        self.order_a = Order.objects.create(
            user=self.user_a,
            email=self.user_a.email,
            shipping_full_name="User A",
            shipping_phone="555-0101",
            shipping_address_line1="10 Copper Rd",
            shipping_city="Austin",
            shipping_state="TX",
            shipping_postal_code="78701",
            total_amount=Decimal("50.00"),
        )

    def tearDown(self):
        cache.clear()

    def test_xss_payload_is_escaped_in_reviews(self):
        xss = "<script>alert('xss')</script>"
        ProductReview.objects.create(
            product=self.prod,
            user=self.user_a,
            rating=5,
            title=xss,
            comment=xss,
            is_approved=True,
        )
        resp = self.client.get(self.prod.get_absolute_url())
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, "<script>alert('xss')</script>")
        self.assertContains(resp, "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;")

    def test_spoofed_image_bytes_with_png_extension_rejected(self):
        spoofed = SimpleUploadedFile(
            "fake.png", b"not-a-real-png-binary-payload", content_type="image/png"
        )
        with self.assertRaises(ValidationError):
            validate_product_image(spoofed)

    def test_idor_protections_across_addresses_orders_payments_and_cart(self):
        cart_a = Cart.objects.create(user=self.user_a, is_active=True)
        item_a = CartItem.objects.create(
            cart=cart_a,
            product=self.prod,
            quantity=1,
            unit_price=Decimal("50.00"),
        )

        self.client.force_login(self.user_b)

        # Address IDOR blocked
        self.assertEqual(
            self.client.get(
                reverse("accounts:address_edit", kwargs={"address_id": self.addr_a.id})
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                reverse("accounts:address_delete", kwargs={"address_id": self.addr_a.id})
            ).status_code,
            404,
        )

        # Order & Payment IDOR blocked
        self.assertEqual(
            self.client.get(
                reverse("orders:order_detail", kwargs={"order_number": self.order_a.order_number})
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                reverse("orders:order_invoice", kwargs={"order_number": self.order_a.order_number})
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                reverse("payments:payment_status", kwargs={"order_number": self.order_a.order_number})
            ).status_code,
            403,
        )

        # Cart item IDOR blocked
        self.assertEqual(
            self.client.post(
                reverse("cart:remove_cart_item", kwargs={"item_id": item_a.id})
            ).status_code,
            404,
        )

    def test_login_rate_limiting_returns_429(self):
        login_url = reverse("accounts:login")
        for _ in range(10):
            resp = self.client.post(
                login_url, {"username": "a@example.com", "password": "wrong"}
            )
            self.assertEqual(resp.status_code, 200)

        blocked = self.client.post(
            login_url, {"username": "a@example.com", "password": "wrong"}
        )
        self.assertEqual(blocked.status_code, 429)

    def test_site_settings_cache_invalidates_on_update(self):
        settings_obj = SiteSettings.objects.create(
            site_name="Copper Craft One",
            contact_email="one@coppercraft.example",
            copyright_holder="Copper Craft",
            is_active=True,
        )
        r1 = self.client.get(reverse("core:home"))
        self.assertContains(r1, "Copper Craft One")

        settings_obj.site_name = "Copper Craft Two"
        settings_obj.save()

        r2 = self.client.get(reverse("core:home"))
        self.assertContains(r2, "Copper Craft Two")

    def test_critical_pages_have_responsive_viewport_and_mobile_nav(self):
        for url in [
            reverse("core:home"),
            reverse("products:product_list"),
            reverse("cart:cart_detail"),
            reverse("accounts:login"),
        ]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, 'name="viewport"')
            self.assertContains(resp, "data-nav-toggle")
            self.assertContains(resp, "css/main.css")
