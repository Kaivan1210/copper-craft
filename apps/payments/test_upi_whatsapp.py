from decimal import Decimal
from io import BytesIO
from urllib.parse import unquote

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import UserAddress
from apps.inventory.models import StockItem, StockMovement
from apps.orders.models import Order
from apps.payments.models import (
    Payment,
    PaymentScreenshot,
    PaymentSettings,
    PaymentVerification,
)
from apps.products.models import Product, ProductCategory

User = get_user_model()


def _make_png(name="qr.png", color=(36, 25, 20)) -> SimpleUploadedFile:
    buf = BytesIO()
    img = Image.new("RGB", (60, 60), color=color)
    img.save(buf, format="PNG")
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type="image/png")


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class UpiQrAndWhatsAppWorkflowTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="store_admin",
            email="admin@coppercraft.example",
            password="StrongPassword#1",
            is_staff=True,
        )
        self.customer = User.objects.create_user(
            username="kaivan",
            email="kaivan@example.com",
            password="StrongPassword#1",
            first_name="Kaivan",
            phone_number="+919876500001",
        )
        self.other_customer = User.objects.create_user(
            username="stranger",
            email="stranger@example.com",
            password="StrongPassword#1",
        )
        self.address = UserAddress.objects.create(
            user=self.customer,
            label="Home",
            full_name="Kaivan",
            phone_number="+919876500001",
            address_line1="18 Brass Bazaar",
            city="Jaipur",
            state="RJ",
            postal_code="302001",
            country="India",
            is_default=True,
        )
        self.category = ProductCategory.objects.create(
            name="Copper Water Pots", slug="copper-water-pots", is_active=True
        )
        self.pot = Product.objects.create(
            category=self.category,
            name="Copper Water Pot",
            slug="copper-water-pot",
            sku="CC-POT-2000",
            short_description="Handcrafted copper pot.",
            full_description="Heavy-gauge copper water pot.",
            regular_price=Decimal("1000.00"),
            stock_quantity=10,
            status=Product.Status.ACTIVE,
            is_active=True,
        )
        self.stock = StockItem.objects.create(product=self.pot, quantity_on_hand=10)

    def test_customer_cannot_access_payment_settings_or_verification_dashboard(self):
        self.client.force_login(self.customer)
        self.assertEqual(
            self.client.get(reverse("dashboard:payment_settings")).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse("dashboard:payment_verification_list")).status_code,
            403,
        )

    def test_full_upi_qr_screenshot_whatsapp_and_admin_verification_workflow(self):
        # 1-3. Admin logs in, uploads QR code, and saves UPI ID + WhatsApp number
        self.client.force_login(self.admin)
        settings_resp = self.client.post(
            reverse("dashboard:payment_settings"),
            {
                "merchant_name": "Copper Craft",
                "upi_id": "coppercraft@okaxis",
                "qr_code_image": _make_png("merchant_qr.png"),
                "whatsapp_number": "+919876543210",
                "payment_instructions": "Pay exact order total and include order number in remarks.",
                "enable_qr_payment": "on",
                "enable_whatsapp_confirmation": "on",
                "is_active": "on",
            },
            follow=True,
        )
        self.assertEqual(settings_resp.status_code, 200)
        ps = PaymentSettings.objects.get(is_active=True)
        self.assertEqual(ps.upi_id, "coppercraft@okaxis")
        self.assertTrue(bool(ps.qr_code_image))

        # 4-5. Customer uses Buy Now (qty 2 -> 2000.00 + 9.00 shipping) and confirms order
        self.client.force_login(self.customer)
        buy_resp = self.client.post(
            reverse("cart:buy_now", kwargs={"product_id": self.pot.id}),
            {"quantity": 2},
        )
        self.assertRedirects(buy_resp, reverse("orders:checkout"))

        checkout_resp = self.client.post(
            reverse("orders:checkout"),
            {
                "selected_address": str(self.address.id),
                "idempotency_key": "upi-e2e-001",
                "payment_option": "upi_qr",
            },
        )
        order = Order.objects.get(user=self.customer)
        upi_url = reverse("payments:upi_payment", kwargs={"order_number": order.order_number})
        self.assertRedirects(checkout_resp, upi_url, fetch_redirect_response=False)

        # 6. Customer sees dynamic admin-uploaded QR, UPI ID, and required prompt text
        upi_page = self.client.get(upi_url)
        self.assertEqual(upi_page.status_code, 200)
        self.assertContains(upi_page, "coppercraft@okaxis")
        self.assertContains(upi_page, ps.qr_code_image.url)
        self.assertContains(
            upi_page,
            "Scan this QR code using Google Pay, PhonePe, Paytm or another supported UPI application to complete your payment.",
        )

        # 7-8. Customer submits UTR and payment screenshot (never auto-marks order paid!)
        submit_resp = self.client.post(
            upi_url,
            {
                "payment_method": "UPI / Google Pay",
                "utr_reference": "423198765432",
                "screenshot": _make_png("gpay_receipt.png", color=(37, 165, 90)),
            },
            follow=True,
        )
        self.assertEqual(submit_resp.status_code, 200)

        payment = Payment.objects.get(order=order)
        order.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.CONFIRMATION_SUBMITTED)
        self.assertEqual(payment.utr_reference, "423198765432")
        self.assertEqual(order.status, Order.Status.PENDING)
        screenshot = PaymentScreenshot.objects.get(payment=payment)

        # Protected screenshot access: owner OK, unrelated customer 403
        shot_url = reverse("payments:view_screenshot", kwargs={"screenshot_id": screenshot.id})
        self.assertEqual(self.client.get(shot_url).status_code, 200)
        self.client.force_login(self.other_customer)
        self.assertEqual(self.client.get(shot_url).status_code, 403)

        # 9-10. Customer clicks "PAYMENT DONE — SEND CONFIRMATION ON WHATSAPP"
        self.client.force_login(self.customer)
        wa_resp = self.client.post(
            reverse("payments:upi_whatsapp", kwargs={"order_number": order.order_number}),
            {"utr_reference": "423198765432"},
        )
        self.assertEqual(wa_resp.status_code, 302)
        wa_target = wa_resp["Location"]
        self.assertTrue(wa_target.startswith("https://wa.me/919876543210?text="))
        decoded_msg = unquote(wa_target.split("text=", 1)[1])
        self.assertIn(order.order_number, decoded_msg)
        self.assertIn("Kaivan", decoded_msg)
        self.assertIn("Copper Water Pot", decoded_msg)
        self.assertIn("423198765432", decoded_msg)

        # 11-12. Staff views verification detail and tests reject -> customer retry -> approve
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(shot_url).status_code, 200)
        verify_url = reverse(
            "dashboard:payment_verification_detail", kwargs={"payment_id": payment.id}
        )
        verify_page = self.client.get(verify_url)
        self.assertContains(verify_page, "423198765432")
        self.assertContains(verify_page, shot_url)

        # Reject without reason is blocked by validation
        self.client.post(verify_url, {"decision": "reject", "rejection_reason": ""})
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.CONFIRMATION_SUBMITTED)

        # Reject with reason notifies customer and lets customer retry
        mail.outbox.clear()
        self.client.post(
            verify_url,
            {
                "decision": "reject",
                "rejection_reason": "UTR mismatch on bank statement",
                "internal_notes": "Asked customer to re-check UTR",
            },
        )
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PAYMENT_REJECTED)
        self.assertEqual(len(mail.outbox), 1)

        # Customer sees rejection reason and resubmits corrected UTR
        self.client.force_login(self.customer)
        rejected_page = self.client.get(upi_url)
        self.assertContains(rejected_page, "UTR mismatch on bank statement")
        self.client.post(
            upi_url,
            {
                "payment_method": "UPI / Google Pay",
                "utr_reference": "423199998888",
            },
        )

        # 13-14. Admin approves payment -> marks order PAID, deducts stock once, notifies customer
        self.client.force_login(self.admin)
        mail.outbox.clear()
        self.client.post(
            verify_url,
            {
                "decision": "approve",
                "bank_reference_checked": "423199998888",
                "internal_notes": "Matched against HDFC UPI settlement",
            },
        )
        payment.refresh_from_db()
        order.refresh_from_db()
        self.stock.refresh_from_db()

        self.assertEqual(payment.status, Payment.Status.PAYMENT_VERIFIED)
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(self.stock.quantity_on_hand, 8)
        self.assertEqual(self.stock.reserved_quantity, 0)
        self.assertEqual(
            StockMovement.objects.filter(
                related_order=order, movement_type=StockMovement.MovementType.SOLD
            ).count(),
            1,
        )
        self.assertGreaterEqual(PaymentVerification.objects.filter(payment=payment).count(), 3)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Confirmed", mail.outbox[0].subject)

    def test_payment_checkout_redirects_to_upi_qr_when_razorpay_unconfigured(self):
        PaymentSettings.objects.create(
            merchant_name="Kaivan Shah",
            upi_id="kaivanshah71@oksbi",
            qr_code_image=_make_png("kaivan-qr.png"),
            whatsapp_number="+919829045120",
            enable_qr_payment=True,
            enable_whatsapp_confirmation=True,
            is_active=True,
        )
        order = Order.objects.create(
            user=self.customer,
            email=self.customer.email,
            shipping_full_name="Test Buyer",
            shipping_phone="+91 9876543210",
            shipping_address_line1="12 Copper Lane",
            shipping_city="Jaipur",
            shipping_state="RJ",
            shipping_postal_code="302001",
            total_amount=Decimal("3899.00"),
            status=Order.Status.PENDING,
        )
        self.client.force_login(self.customer)
        resp = self.client.get(
            reverse("payments:payment_checkout", kwargs={"order_number": order.order_number}),
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "kaivanshah71@oksbi")
        self.assertContains(resp, "Copy UPI ID")
        self.assertContains(resp, "Kaivan Shah")
