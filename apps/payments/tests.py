import hashlib
import hmac
import json
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserAddress
from apps.inventory.models import StockItem, StockMovement
from apps.orders.models import Order, Shipment, ShippingSettings
from apps.payments.models import PaymentTransaction, PaymentWebhookEvent
from apps.products.models import Product, ProductCategory

User = get_user_model()


@override_settings(
    RAZORPAY_KEY_ID="rzp_test_key123",
    RAZORPAY_KEY_SECRET="rzp_test_secret_abc",
    RAZORPAY_WEBHOOK_SECRET="whsec_test_xyz",
    RAZORPAY_CURRENCY="INR",
)
class CheckoutAndRazorpayTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="checkout_buyer",
            email="checkout@example.com",
            password="StrongPassword#1",
            first_name="Aarav",
            last_name="Patel",
            phone_number="+91 9876543210",
        )
        self.staff = User.objects.create_user(
            username="ops_staff",
            email="ops@coppercraft.example",
            password="StrongPassword#1",
            is_staff=True,
        )
        self.address = UserAddress.objects.create(
            user=self.customer,
            label="Home",
            full_name="Aarav Patel",
            phone_number="+91 9876543210",
            address_line1="12 Foundry Lane",
            city="Jaipur",
            state="RJ",
            postal_code="302001",
            country="India",
            is_default=True,
        )
        self.shipping_cfg = ShippingSettings.objects.create(
            name="Insured Parcel",
            carrier_name="BlueDart Artisan",
            standard_rate=Decimal("10.00"),
            free_shipping_threshold=Decimal("100.00"),
            is_active=True,
        )
        self.category = ProductCategory.objects.create(
            name="Copper Water Pots", slug="copper-water-pots", is_active=True
        )
        self.product = Product.objects.create(
            category=self.category,
            name="Hammered Matka 5L",
            slug="hammered-matka-5l",
            sku="CC-POT-500",
            short_description="5L hammered water pot.",
            full_description="Handcrafted 5L copper pot.",
            regular_price=Decimal("80.00"),
            stock_quantity=6,
            status=Product.Status.ACTIVE,
            is_active=True,
        )
        self.stock = StockItem.objects.create(product=self.product, quantity_on_hand=6)

    def _add_item_to_cart(self, qty=1):
        self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": self.product.id}),
            {"quantity": qty},
        )

    def test_checkout_requires_login_and_prevents_duplicate_orders(self):
        # Anonymous checkout redirects to login
        anon_resp = self.client.get(reverse("orders:checkout"))
        self.assertEqual(anon_resp.status_code, 302)

        self.client.force_login(self.customer)
        self._add_item_to_cart(qty=1)

        idempotency_key = "idem-test-key-001"
        payload = {
            "selected_address": str(self.address.id),
            "idempotency_key": idempotency_key,
            "notes": "Leave at reception",
        }

        first_resp = self.client.post(reverse("orders:checkout"), payload)
        self.assertEqual(Order.objects.count(), 1)
        order = Order.objects.first()
        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(order.shipping_cost, Decimal("10.00"))
        self.assertEqual(order.total_amount, Decimal("90.00"))
        self.assertEqual(order.items.first().product_sku, "CC-POT-500")
        self.assertRedirects(
            first_resp,
            reverse("payments:payment_checkout", kwargs={"order_number": order.order_number}),
            fetch_redirect_response=False,
        )

        # Duplicate click/retry with same idempotency_key does NOT create another order
        self.client.post(reverse("orders:checkout"), payload)
        self.assertEqual(Order.objects.count(), 1)

    @patch("apps.payments.services.get_razorpay_client")
    def test_razorpay_signature_verification_and_invalid_signature_rejection(self, mock_get_client):
        mock_client = MagicMock()
        mock_client.order.create.return_value = {"id": "order_rzp_123", "status": "created"}
        mock_client.payment.fetch.return_value = {
            "id": "pay_rzp_999",
            "order_id": "order_rzp_123",
            "amount": 9000,
            "currency": "INR",
            "status": "captured",
            "method": "upi",
        }
        mock_get_client.return_value = mock_client

        self.client.force_login(self.customer)
        self._add_item_to_cart(qty=1)
        self.client.post(
            reverse("orders:checkout"),
            {"selected_address": str(self.address.id), "idempotency_key": "idem-rzp-1"},
        )
        order = Order.objects.get()

        # Server creates Razorpay order on payment_checkout GET
        self.client.get(
            reverse("payments:payment_checkout", kwargs={"order_number": order.order_number})
        )
        txn = order.payments.first()
        self.assertEqual(txn.provider_order_id, "order_rzp_123")

        # Tampered signature must NOT mark order as paid
        self.client.post(
            reverse("payments:razorpay_callback", kwargs={"order_number": order.order_number}),
            {
                "razorpay_order_id": "order_rzp_123",
                "razorpay_payment_id": "pay_rzp_999",
                "razorpay_signature": "tampered_bad_sig",
            },
        )
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)

        # Valid HMAC signature + captured fetch marks order PAID and deducts stock as SOLD
        valid_sig = hmac.new(
            b"rzp_test_secret_abc",
            b"order_rzp_123|pay_rzp_999",
            hashlib.sha256,
        ).hexdigest()

        self.client.post(
            reverse("payments:razorpay_callback", kwargs={"order_number": order.order_number}),
            {
                "razorpay_order_id": "order_rzp_123",
                "razorpay_payment_id": "pay_rzp_999",
                "razorpay_signature": valid_sig,
            },
        )
        order.refresh_from_db()
        txn.refresh_from_db()
        self.stock.refresh_from_db()

        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(txn.status, PaymentTransaction.Status.SUCCEEDED)
        self.assertEqual(self.stock.quantity_on_hand, 5)
        self.assertEqual(self.stock.reserved_quantity, 0)
        self.assertTrue(
            StockMovement.objects.filter(
                related_order=order, movement_type=StockMovement.MovementType.SOLD
            ).exists()
        )

    def test_webhook_signature_and_idempotency(self):
        self.client.force_login(self.customer)
        self._add_item_to_cart(qty=1)
        self.client.post(
            reverse("orders:checkout"),
            {"selected_address": str(self.address.id), "idempotency_key": "idem-wh-1"},
        )
        order = Order.objects.get()
        txn = PaymentTransaction.objects.create(
            order=order,
            provider="razorpay",
            provider_order_id="order_wh_001",
            amount=order.total_amount,
            currency="INR",
            status=PaymentTransaction.Status.INITIATED,
        )

        body_dict = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_wh_001",
                        "order_id": "order_wh_001",
                        "amount": 9000,
                        "status": "captured",
                    }
                }
            },
        }
        raw_body = json.dumps(body_dict).encode("utf-8")

        # Invalid webhook signature rejected
        bad_resp = self.client.post(
            reverse("payments:razorpay_webhook"),
            data=raw_body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="invalid",
            HTTP_X_RAZORPAY_EVENT_ID="evt_001",
        )
        self.assertEqual(bad_resp.status_code, 400)

        # Valid webhook signature processed once
        sig = hmac.new(b"whsec_test_xyz", raw_body, hashlib.sha256).hexdigest()
        ok1 = self.client.post(
            reverse("payments:razorpay_webhook"),
            data=raw_body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=sig,
            HTTP_X_RAZORPAY_EVENT_ID="evt_001",
        )
        self.assertEqual(ok1.status_code, 200)
        order.refresh_from_db()
        self.stock.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(self.stock.quantity_on_hand, 5)

        # Duplicate webhook event_id is idempotent and does NOT deduct stock again
        ok2 = self.client.post(
            reverse("payments:razorpay_webhook"),
            data=raw_body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=sig,
            HTTP_X_RAZORPAY_EVENT_ID="evt_001",
        )
        self.assertEqual(ok2.status_code, 200)
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity_on_hand, 5)
        self.assertEqual(PaymentWebhookEvent.objects.filter(event_id="evt_001").count(), 1)

    def test_staff_can_update_shipment_tracking(self):
        order = Order.objects.create(
            user=self.customer,
            email=self.customer.email,
            shipping_full_name="Aarav Patel",
            shipping_phone="9876543210",
            shipping_address_line1="12 Foundry Lane",
            shipping_city="Jaipur",
            shipping_state="RJ",
            shipping_postal_code="302001",
            total_amount=Decimal("90.00"),
            status=Order.Status.PAID,
        )
        Shipment.objects.create(order=order, carrier_name="BlueDart Artisan")

        self.client.force_login(self.staff)
        self.client.post(
            reverse("dashboard:order_manage", kwargs={"order_number": order.order_number}),
            {
                "order_status": Order.Status.SHIPPED,
                "status": Shipment.Status.SHIPPED,
                "carrier_name": "BlueDart Artisan",
                "tracking_number": "BD-99887766",
                "tracking_url": "https://track.example/BD-99887766",
                "staff_notes": "Packed in cushioned crate",
            },
        )
        order.refresh_from_db()
        order.shipment.refresh_from_db()
        self.assertEqual(order.status, Order.Status.SHIPPED)
        self.assertEqual(order.shipment.tracking_number, "BD-99887766")
        self.assertIsNotNone(order.shipment.shipped_at)
