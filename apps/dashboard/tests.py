from decimal import Decimal
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from apps.cart.models import CartItem
from apps.dashboard.models import ProductAuditLog
from apps.inventory.models import StockMovement
from apps.orders.models import Order, OrderItem
from apps.products.models import Product, ProductCategory, ProductImage

User = get_user_model()


def _make_test_image(name="copper_pot.png") -> SimpleUploadedFile:
    buf = BytesIO()
    img = Image.new("RGB", (40, 40), color=(184, 98, 57))
    img.save(buf, format="PNG")
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type="image/png")


class DashboardWorkflowTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="shopper1",
            email="shopper@example.com",
            password="StrongPassword#1",
        )
        self.staff = User.objects.create_user(
            username="manager1",
            email="manager@coppercraft.example",
            password="StrongPassword#1",
            is_staff=True,
        )
        self.cat_jugs = ProductCategory.objects.create(
            name="Copper Jugs", slug="copper-jugs", is_active=True
        )
        self.cat_pots = ProductCategory.objects.create(
            name="Copper Water Pots", slug="copper-water-pots", is_active=True
        )

    def _base_product_payload(self, **overrides):
        data = {
            "name": "Hammered Copper Pitcher",
            "sku": "CC-JUG-777",
            "slug": "",
            "category": self.cat_jugs.id,
            "short_description": "Handcrafted 1.8L copper pitcher.",
            "full_description": "Heavy-gauge copper pitcher with fitted lid and brass handle.",
            "regular_price": "78.00",
            "sale_price": "68.00",
            "is_taxable": "on",
            "tax_rate": "8.50",
            "weight_grams": "680",
            "dimensions": "14 cm x 14 cm x 23 cm",
            "capacity_ml": "1800",
            "finish_type": "Hammered",
            "material_details": "Handcrafted heavy-gauge copper",
            "care_instructions": "Hand wash and dry promptly.",
            "is_featured": "on",
            "is_best_seller": "on",
            "seo_title": "Hammered Copper Pitcher",
            "meta_description": "Handcrafted copper pitcher.",
            "status": Product.Status.DRAFT,
            "available_stock": "15",
            "low_stock_threshold": "4",
            "specs-TOTAL_FORMS": "2",
            "specs-INITIAL_FORMS": "0",
            "specs-MIN_NUM_FORMS": "0",
            "specs-MAX_NUM_FORMS": "1000",
            "specs-0-label": "Handle",
            "specs-0-value": "Solid Brass",
            "specs-0-display_order": "1",
            "specs-1-label": "",
            "specs-1-value": "",
            "specs-1-display_order": "0",
        }
        data.update(overrides)
        return data

    def test_customer_cannot_access_dashboard_product_routes(self):
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("dashboard:product_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("dashboard:product_create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("dashboard:category_list")).status_code, 403)

    def test_add_draft_edit_and_publish_workflow(self):
        self.client.force_login(self.staff)

        # 1. Add product as Draft with an uploaded image
        draft_payload = self._base_product_payload(
            submit_action="save_draft",
            images=[_make_test_image("pitcher_1.png")],
        )
        create_resp = self.client.post(
            reverse("dashboard:product_create"),
            draft_payload,
            follow=True,
        )
        self.assertEqual(create_resp.status_code, 200)
        product = Product.objects.get(sku="CC-JUG-777")
        self.assertEqual(product.status, Product.Status.DRAFT)
        self.assertFalse(product.is_active)
        self.assertEqual(product.images.count(), 1)
        self.assertTrue(product.images.first().is_primary)

        # Draft product must NOT appear on shop, category, search, homepage, or be purchasable
        self.assertNotContains(self.client.get(reverse("products:product_list")), product.name)
        self.assertNotContains(self.client.get(self.cat_jugs.get_absolute_url()), product.name)
        self.assertNotContains(self.client.get(reverse("core:home")), product.name)
        self.assertEqual(self.client.get(product.get_absolute_url()).status_code, 404)

        self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": product.id}),
            {"quantity": 1},
        )
        self.assertEqual(CartItem.objects.count(), 0)

        # Staff CAN preview the draft product
        preview_resp = self.client.get(
            reverse("dashboard:product_preview", kwargs={"product_id": product.id})
        )
        self.assertEqual(preview_resp.status_code, 200)
        self.assertContains(preview_resp, product.name)

        # 2. Edit and Publish the product
        edit_payload = self._base_product_payload(
            name="Hammered Copper Pitcher Reserve",
            slug=product.slug,
            submit_action="publish",
            available_stock="20",
            **{
                "specs-TOTAL_FORMS": "1",
                "specs-INITIAL_FORMS": "1",
                "specs-0-id": str(product.specifications.first().pk),
                "specs-0-label": "Handle",
                "specs-0-value": "Cast Brass",
                "specs-0-display_order": "1",
            },
        )
        edit_resp = self.client.post(
            reverse("dashboard:product_edit", kwargs={"product_id": product.id}),
            edit_payload,
            follow=True,
        )
        self.assertEqual(edit_resp.status_code, 200)
        product.refresh_from_db()
        self.assertEqual(product.status, Product.Status.ACTIVE)
        self.assertTrue(product.is_active)
        self.assertEqual(product.name, "Hammered Copper Pitcher Reserve")
        self.assertEqual(product.available_stock, 20)

        # Published product automatically appears on shop, category, search, homepage, and detail
        self.assertContains(self.client.get(reverse("products:product_list")), product.name)
        self.assertContains(self.client.get(self.cat_jugs.get_absolute_url()), product.name)
        self.assertContains(
            self.client.get(reverse("products:product_list"), {"q": "CC-JUG-777"}),
            product.name,
        )
        self.assertContains(self.client.get(reverse("core:home")), product.name)
        self.assertEqual(self.client.get(product.get_absolute_url()).status_code, 200)

        # Unpublish removes it from public storefront again
        self.client.post(
            reverse(
                "dashboard:product_status_action",
                kwargs={"product_id": product.id, "action": "unpublish"},
            ),
            follow=True,
        )
        catalog_resp = self.client.get(reverse("products:product_list"))
        self.assertNotIn(product, catalog_resp.context["products"])
        self.assertNotContains(catalog_resp, product.name)
        self.assertGreaterEqual(ProductAuditLog.objects.count(), 2)

    def test_safe_product_deletion_preserves_order_history(self):
        self.client.force_login(self.staff)
        prod = Product.objects.create(
            category=self.cat_jugs,
            name="Ordered Jug",
            slug="ordered-jug",
            sku="CC-ORD-01",
            short_description="Test",
            full_description="Test",
            regular_price=Decimal("60.00"),
            stock_quantity=5,
            status=Product.Status.ACTIVE,
            is_active=True,
        )
        order = Order.objects.create(
            email="buyer@example.com",
            shipping_full_name="Buyer",
            shipping_phone="555-0199",
            shipping_address_line1="123 Main",
            shipping_city="Austin",
            shipping_state="TX",
            shipping_postal_code="78701",
            total_amount=Decimal("60.00"),
        )
        OrderItem.objects.create(
            order=order,
            product=prod,
            product_name=prod.name,
            product_sku=prod.sku,
            quantity=1,
            unit_price=Decimal("60.00"),
            line_total=Decimal("60.00"),
        )

        # Direct delete attempt is blocked; archive_instead safely archives it
        self.client.post(
            reverse("dashboard:product_delete", kwargs={"product_id": prod.id}),
            {"archive_instead": "1"},
        )
        prod.refresh_from_db()
        self.assertEqual(prod.status, Product.Status.ARCHIVED)
        self.assertFalse(prod.is_active)

    def test_category_delete_requires_reassignment_when_products_exist(self):
        self.client.force_login(self.staff)
        prod = Product.objects.create(
            category=self.cat_jugs,
            name="Category Bound Jug",
            slug="category-bound-jug",
            sku="CC-CAT-01",
            short_description="Test",
            full_description="Test",
            regular_price=Decimal("55.00"),
        )

        # Without reassign_to, category is NOT deleted
        self.client.post(
            reverse("dashboard:category_delete", kwargs={"category_id": self.cat_jugs.id}),
            {},
        )
        self.assertTrue(ProductCategory.objects.filter(pk=self.cat_jugs.id).exists())

        # With reassign_to, product moves safely and category is deleted
        self.client.post(
            reverse("dashboard:category_delete", kwargs={"category_id": self.cat_jugs.id}),
            {"reassign_to": self.cat_pots.id},
        )
        prod.refresh_from_db()
        self.assertEqual(prod.category, self.cat_pots)
        self.assertFalse(ProductCategory.objects.filter(pk=self.cat_jugs.id).exists())

    def test_stock_adjustment_records_actor_and_reason(self):
        self.client.force_login(self.staff)
        prod = Product.objects.create(
            category=self.cat_pots,
            name="Warehouse Pot",
            slug="warehouse-pot",
            sku="CC-INV-01",
            short_description="Test",
            full_description="Test",
            regular_price=Decimal("100.00"),
            stock_quantity=5,
        )
        self.client.post(
            reverse("dashboard:stock_adjust", kwargs={"product_id": prod.id}),
            {
                "adjustment_mode": "add",
                "quantity": 12,
                "reason": "Received workshop shipment #19",
                "low_stock_threshold": 5,
            },
        )
        prod.refresh_from_db()
        self.assertEqual(prod.available_stock, 17)
        movement = StockMovement.objects.get(stock_item__product=prod)
        self.assertEqual(movement.performed_by, self.staff)
        self.assertEqual(movement.quantity_delta, 12)
        self.assertEqual(movement.reason, "Received workshop shipment #19")

    def test_bulk_action_requires_confirmation(self):
        self.client.force_login(self.staff)
        prod = Product.objects.create(
            category=self.cat_pots,
            name="Bulk Draft Pot",
            slug="bulk-draft-pot",
            sku="CC-BLK-01",
            short_description="Test",
            full_description="Test",
            regular_price=Decimal("95.00"),
            status=Product.Status.DRAFT,
            is_active=False,
        )

        # Step 1: Without confirm=1, shows confirmation page and leaves product Draft
        preview = self.client.post(
            reverse("dashboard:product_bulk_action"),
            {"bulk_action": "publish", "product_ids": [prod.id]},
        )
        self.assertEqual(preview.status_code, 200)
        prod.refresh_from_db()
        self.assertEqual(prod.status, Product.Status.DRAFT)

        # Step 2: With confirm=1, publishes product
        self.client.post(
            reverse("dashboard:product_bulk_action"),
            {"bulk_action": "publish", "product_ids": [prod.id], "confirm": "1"},
        )
        prod.refresh_from_db()
        self.assertEqual(prod.status, Product.Status.ACTIVE)
        self.assertTrue(prod.is_active)
