from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.cart.models import Coupon, CouponUsage
from apps.core.models import (
    BrandStory,
    NewsletterSubscriber,
    PromotionalBanner,
    SiteSettings,
)
from apps.dashboard.analytics import (
    get_analytics_chart_data,
    get_dashboard_metrics,
    sanitize_csv_cell,
)
from apps.inventory.models import StockItem
from apps.orders.models import Order, OrderItem
from apps.products.models import Product, ProductCategory

User = get_user_model()


class AnalyticsReportsAndCMSTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="cust1",
            email="cust1@example.com",
            password="StrongPassword#1",
            first_name="=CMD('calc')",  # Formula injection test payload
        )
        self.staff = User.objects.create_user(
            username="owner_staff",
            email="owner@coppercraft.example",
            password="StrongPassword#1",
            is_staff=True,
        )
        self.category = ProductCategory.objects.create(
            name="Copper Water Pots", slug="copper-water-pots", is_active=True
        )
        self.pot = Product.objects.create(
            category=self.category,
            name="Hammered Matka 5L",
            slug="hammered-matka-5l",
            sku="CC-POT-5L",
            short_description="5L copper dispenser.",
            full_description="Handcrafted 5L copper water pot.",
            regular_price=Decimal("100.00"),
            stock_quantity=10,
            status=Product.Status.ACTIVE,
            is_active=True,
        )
        self.low_pot = Product.objects.create(
            category=self.category,
            name="Low Stock Bottle",
            slug="low-stock-bottle",
            sku="CC-BTL-LOW",
            short_description="Bottle",
            full_description="Bottle",
            regular_price=Decimal("30.00"),
            stock_quantity=2,
            status=Product.Status.ACTIVE,
            is_active=True,
        )
        self.oos_pot = Product.objects.create(
            category=self.category,
            name="Out of Stock Jug",
            slug="oos-jug",
            sku="CC-JUG-OOS",
            short_description="Jug",
            full_description="Jug",
            regular_price=Decimal("50.00"),
            stock_quantity=0,
            status=Product.Status.ACTIVE,
            is_active=True,
        )
        StockItem.objects.create(product=self.pot, quantity_on_hand=10, low_stock_threshold=3)
        StockItem.objects.create(product=self.low_pot, quantity_on_hand=2, low_stock_threshold=5)
        StockItem.objects.create(product=self.oos_pot, quantity_on_hand=0, low_stock_threshold=5)

        # Orders across different statuses
        self.paid_order = Order.objects.create(
            user=self.customer,
            email=self.customer.email,
            shipping_full_name="=EVIL()",
            shipping_phone="555-0100",
            shipping_address_line1="101 Copper Ln",
            shipping_city="Austin",
            shipping_state="TX",
            shipping_postal_code="78701",
            status=Order.Status.DELIVERED,
            subtotal=Decimal("200.00"),
            total_amount=Decimal("200.00"),
        )
        OrderItem.objects.create(
            order=self.paid_order,
            product=self.pot,
            product_name=self.pot.name,
            product_sku=self.pot.sku,
            quantity=2,
            unit_price=Decimal("100.00"),
            line_total=Decimal("200.00"),
        )

        self.awaiting_order = Order.objects.create(
            user=self.customer,
            email=self.customer.email,
            shipping_full_name="Customer",
            shipping_phone="555-0100",
            shipping_address_line1="101 Copper Ln",
            shipping_city="Austin",
            shipping_state="TX",
            shipping_postal_code="78701",
            status=Order.Status.PAID,
            subtotal=Decimal("100.00"),
            total_amount=Decimal("100.00"),
        )
        OrderItem.objects.create(
            order=self.awaiting_order,
            product=self.pot,
            product_name=self.pot.name,
            product_sku=self.pot.sku,
            quantity=1,
            unit_price=Decimal("100.00"),
            line_total=Decimal("100.00"),
        )

        Order.objects.create(
            user=self.customer,
            email=self.customer.email,
            shipping_full_name="Cancelled",
            shipping_phone="555-0100",
            shipping_address_line1="101 Copper Ln",
            shipping_city="Austin",
            shipping_state="TX",
            shipping_postal_code="78701",
            status=Order.Status.CANCELLED,
            subtotal=Decimal("500.00"),
            total_amount=Decimal("500.00"),
        )
        Order.objects.create(
            user=self.customer,
            email=self.customer.email,
            shipping_full_name="Refunded",
            shipping_phone="555-0100",
            shipping_address_line1="101 Copper Ln",
            shipping_city="Austin",
            shipping_state="TX",
            shipping_postal_code="78701",
            status=Order.Status.REFUNDED,
            subtotal=Decimal("75.00"),
            total_amount=Decimal("75.00"),
        )

    def test_customers_cannot_access_analytics_reports_or_cms(self):
        self.client.force_login(self.customer)
        for url_name in [
            "dashboard:analytics",
            "dashboard:reports",
            "dashboard:inventory_export_csv",
            "dashboard:content_hub",
            "dashboard:site_settings_edit",
            "dashboard:newsletter_list",
        ]:
            self.assertEqual(self.client.get(reverse(url_name)).status_code, 403)

    def test_metrics_exclude_cancelled_and_refunded_from_recognized_revenue(self):
        metrics = get_dashboard_metrics()
        self.assertEqual(metrics["recognized_revenue"], Decimal("300.00"))
        self.assertEqual(metrics["refunded_total"], Decimal("75.00"))
        self.assertEqual(metrics["total_orders"], 4)
        self.assertEqual(metrics["awaiting_processing_count"], 1)
        self.assertEqual(metrics["completed_orders_count"], 1)
        self.assertEqual(metrics["cancelled_orders_count"], 2)
        self.assertEqual(metrics["registered_customers_count"], 1)
        self.assertEqual(metrics["active_products_count"], 3)
        self.assertEqual(metrics["low_stock_count"], 1)
        self.assertEqual(metrics["out_of_stock_count"], 1)
        self.assertEqual(metrics["best_selling_products"][0]["units_sold"], 3)

    def test_analytics_chart_data_and_view(self):
        chart_data = get_analytics_chart_data(granularity="monthly")
        self.assertEqual(sum(chart_data["sales_revenue"]), 300.0)
        self.assertIn("Copper Water Pots", chart_data["category_labels"])

        self.client.force_login(self.staff)
        resp = self.client.get(reverse("dashboard:analytics"), {"granularity": "daily"})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "analytics-chart-data")

    def test_csv_formula_sanitization_and_all_six_reports(self):
        self.assertEqual(sanitize_csv_cell("=1+1"), "'=1+1")
        self.assertEqual(sanitize_csv_cell("+SUM(A1)"), "'+SUM(A1)")
        self.assertEqual(sanitize_csv_cell("@cmd"), "'@cmd")
        self.assertEqual(sanitize_csv_cell("Normal Text"), "Normal Text")

        now = timezone.now()
        coupon = Coupon.objects.create(
            code="COPPER15",
            discount_type=Coupon.DiscountType.FIXED,
            discount_value=Decimal("15.00"),
            valid_from=now - timedelta(days=1),
            valid_until=now + timedelta(days=5),
            times_used=1,
        )
        CouponUsage.objects.create(
            coupon=coupon,
            user=self.customer,
            order=self.paid_order,
            discount_amount=Decimal("15.00"),
        )

        self.client.force_login(self.staff)
        for report_type in ["sales", "orders", "products", "inventory", "coupons", "customers"]:
            resp = self.client.get(
                reverse("dashboard:reports"),
                {"type": report_type, "export": "csv"},
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn("text/csv", resp["Content-Type"])

        # Verify order CSV neutralized "=EVIL()"
        order_csv = self.client.get(
            reverse("dashboard:reports"), {"type": "orders", "export": "csv"}
        ).content.decode("utf-8")
        self.assertIn("'=EVIL()", order_csv)

        inv_csv = self.client.get(reverse("dashboard:inventory_export_csv"))
        self.assertEqual(inv_csv.status_code, 200)
        self.assertIn("CC-BTL-LOW", inv_csv.content.decode("utf-8"))

    def test_staff_content_management_updates_storefront_models(self):
        SiteSettings.objects.create(
            site_name="Copper Craft",
            contact_email="old@coppercraft.example",
            copyright_holder="Copper Craft",
            is_active=True,
        )
        BrandStory.objects.create(
            headline="Old Story", narrative="Old narrative", is_active=True
        )
        NewsletterSubscriber.objects.create(email="reader@example.com")

        self.client.force_login(self.staff)
        self.client.post(
            reverse("dashboard:promo_banner_create"),
            {
                "eyebrow": "Showcase",
                "title": "Atelier Copper Bundle",
                "subtitle": "Limited seasonal pairing.",
                "promo_code": "BUNDLE10",
                "cta_label": "Shop",
                "cta_url_name": "products:product_list",
                "display_order": 1,
                "is_active": "on",
            },
        )
        self.assertTrue(PromotionalBanner.objects.filter(promo_code="BUNDLE10").exists())

        self.client.post(
            reverse("dashboard:toggle_featured_product", kwargs={"product_id": self.pot.id}),
            {"flag": "is_featured"},
        )
        self.pot.refresh_from_db()
        self.assertTrue(self.pot.is_featured)

        self.client.post(
            reverse("dashboard:brand_story_edit"),
            {
                "eyebrow": "Craft",
                "headline": "Updated Copper Craft Story",
                "narrative": "Updated workshop narrative.",
                "is_active": "on",
            },
        )
        self.assertEqual(BrandStory.objects.filter(is_active=True).first().headline, "Updated Copper Craft Story")

        news_csv = self.client.get(
            reverse("dashboard:newsletter_list"), {"export": "csv"}
        )
        self.assertIn("reader@example.com", news_csv.content.decode("utf-8"))
