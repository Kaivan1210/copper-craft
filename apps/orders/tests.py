from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserAddress
from apps.inventory.models import StockItem, StockMovement
from apps.orders.models import Order, Shipment
from apps.orders.services import deduct_order_stock, restore_order_stock, transition_order_status
from apps.payments.models import PaymentTransaction, RefundRecord
from apps.products.models import Product, ProductCategory

User = get_user_model()


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class OrderLifecycleAndNotificationTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="order_customer",
            email="customer@example.com",
            password="StrongPassword#1",
            first_name="Mira",
        )
        self.other_customer = User.objects.create_user(
            username="other_customer",
            email="other@example.com",
            password="StrongPassword#1",
        )
        self.staff = User.objects.create_user(
            username="fulfillment_staff",
            email="staff@coppercraft.example",
            password="StrongPassword#1",
            is_staff=True,
        )
        self.address = UserAddress.objects.create(
            user=self.customer,
            label="Home",
            full_name="Mira Kapoor",
            phone_number="555-0188",
            address_line1="44 Artisan Way",
            city="Austin",
            state="TX",
            postal_code="78701",
            is_default=True,
        )
        self.category = ProductCategory.objects.create(
            name="Copper Glasses", slug="copper-glasses", is_active=True
        )
        self.product = Product.objects.create(
            category=self.category,
            name="Planished Copper Tumbler",
            slug="planished-copper-tumbler",
            sku="CC-GLS-10",
            short_description="350ml hammered glass.",
            full_description="Hand-planished copper glass.",
            regular_price=Decimal("30.00"),
            stock_quantity=10,
            status=Product.Status.ACTIVE,
            is_active=True,
        )
        self.stock = StockItem.objects.create(product=self.product, quantity_on_hand=10)

    def _place_pending_order(self, qty=2) -> Order:
        self.client.force_login(self.customer)
        self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": self.product.id}),
            {"quantity": qty},
        )
        self.client.post(
            reverse("orders:checkout"),
            {"selected_address": str(self.address.id), "idempotency_key": f"idem-{Order.objects.count()}"},
        )
        return Order.objects.first()

    def test_order_creation_snapshot_preserved_after_product_edit(self):
        order = self._place_pending_order(qty=2)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(order.order_number, mail.outbox[0].subject)

        # Edit & archive the product later; OrderItem snapshot remains untouched
        self.product.name = "Renamed Tumbler"
        self.product.regular_price = Decimal("99.00")
        self.product.status = Product.Status.ARCHIVED
        self.product.is_active = False
        self.product.save()

        item = order.items.first()
        self.assertEqual(item.product_name, "Planished Copper Tumbler")
        self.assertEqual(item.unit_price, Decimal("30.00"))

    def test_valid_transitions_deduct_stock_once_and_reject_invalid_transitions(self):
        order = self._place_pending_order(qty=2)
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.reserved_quantity, 2)
        self.assertEqual(self.stock.quantity_on_hand, 10)

        # Confirm payment -> deducts stock once
        transition_order_status(order, Order.Status.PAID, actor=self.staff)
        deduct_order_stock(order, actor=self.staff)  # Idempotent repeat call
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity_on_hand, 8)
        self.assertEqual(self.stock.reserved_quantity, 0)
        self.assertEqual(
            StockMovement.objects.filter(
                related_order=order, movement_type=StockMovement.MovementType.SOLD
            ).count(),
            1,
        )

        # Processing -> Packed -> Shipped -> Delivered
        transition_order_status(order, Order.Status.PROCESSING, actor=self.staff)
        transition_order_status(order, Order.Status.PACKED, actor=self.staff)
        transition_order_status(order, Order.Status.SHIPPED, actor=self.staff)
        transition_order_status(order, Order.Status.DELIVERED, actor=self.staff)

        # Invalid backward transition DELIVERED -> PENDING raises ValidationError
        with self.assertRaises(ValidationError):
            transition_order_status(order, Order.Status.PENDING, actor=self.staff)

    def test_cancellation_and_refund_restore_stock_safely(self):
        # 1. Cancel unpaid order releases reservation
        unpaid = self._place_pending_order(qty=3)
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.reserved_quantity, 3)

        self.client.force_login(self.customer)
        self.client.post(
            reverse("orders:order_cancel", kwargs={"order_number": unpaid.order_number})
        )
        unpaid.refresh_from_db()
        self.stock.refresh_from_db()
        self.assertEqual(unpaid.status, Order.Status.CANCELLED)
        self.assertEqual(self.stock.reserved_quantity, 0)
        self.assertEqual(self.stock.quantity_on_hand, 10)

        # 2. Refund paid order restores on-hand stock once & tracks RefundRecord
        paid_order = self._place_pending_order(qty=2)
        PaymentTransaction.objects.create(
            order=paid_order,
            provider="razorpay",
            amount=paid_order.total_amount,
            status=PaymentTransaction.Status.SUCCEEDED,
        )
        transition_order_status(paid_order, Order.Status.PAID, actor=self.staff)
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.quantity_on_hand, 8)

        # Customer cancels paid order -> moves to REFUND_PENDING and restores stock
        self.client.post(
            reverse("orders:order_cancel", kwargs={"order_number": paid_order.order_number})
        )
        restore_order_stock(paid_order, actor=self.staff)  # Idempotent repeat call
        paid_order.refresh_from_db()
        self.stock.refresh_from_db()
        self.assertEqual(paid_order.status, Order.Status.REFUND_PENDING)
        self.assertEqual(self.stock.quantity_on_hand, 10)
        self.assertEqual(RefundRecord.objects.filter(transaction__order=paid_order).count(), 1)

        # Staff completes refund -> REFUNDED
        transition_order_status(paid_order, Order.Status.REFUNDED, actor=self.staff)
        self.assertEqual(
            RefundRecord.objects.get(transaction__order=paid_order).status,
            RefundRecord.Status.COMPLETED,
        )

    def test_printable_invoice_access_control_and_staff_order_search(self):
        order = self._place_pending_order(qty=1)

        # Owner can view invoice
        self.client.force_login(self.customer)
        owner_inv = self.client.get(
            reverse("orders:order_invoice", kwargs={"order_number": order.order_number})
        )
        self.assertEqual(owner_inv.status_code, 200)
        self.assertContains(owner_inv, order.order_number)

        # Another customer gets 403 Forbidden
        self.client.force_login(self.other_customer)
        other_inv = self.client.get(
            reverse("orders:order_invoice", kwargs={"order_number": order.order_number})
        )
        self.assertEqual(other_inv.status_code, 403)

        # Staff can search & update order status with notification email
        self.client.force_login(self.staff)
        transition_order_status(order, Order.Status.PAID, actor=self.staff)
        mail.outbox.clear()

        self.client.post(
            reverse("dashboard:order_manage", kwargs={"order_number": order.order_number}),
            {
                "order_status": Order.Status.PROCESSING,
                "status": Shipment.Status.PACKED,
                "carrier_name": "Copper Express",
                "tracking_number": "CE-554433",
                "status_note": "Packed and labeled",
            },
        )
        search_resp = self.client.get(
            reverse("dashboard:order_list"), {"q": "CE-554433", "status": Order.Status.PROCESSING}
        )
        self.assertContains(search_resp, order.order_number)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("CE-554433", mail.outbox[0].body)
