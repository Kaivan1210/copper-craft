from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.cart.models import CartItem
from apps.inventory.models import StockItem, StockMovement
from apps.products.models import Product, ProductCategory, ProductTag
from apps.products.validators import validate_product_image


class ProductCatalogTests(TestCase):
    def setUp(self):
        self.cat_pots = ProductCategory.objects.create(
            name="Copper Water Pots",
            slug="copper-water-pots",
            description="Handcrafted copper dispensers.",
        )
        self.cat_bottles = ProductCategory.objects.create(
            name="Copper Bottles",
            slug="copper-bottles",
            description="Seamless copper bottles.",
        )
        self.tag_hammered = ProductTag.objects.create(name="Hammered", slug="hammered")

        self.in_stock_product = Product.objects.create(
            category=self.cat_pots,
            name="Hammered Tamba Water Pot",
            slug="hammered-tamba-water-pot",
            sku="CC-POT-01",
            short_description="5L hand-hammered copper pot.",
            full_description="Heavy-gauge hammered copper matka with solid brass spigot.",
            regular_price=Decimal("140.00"),
            sale_price=Decimal("118.00"),
            stock_quantity=10,
            status=Product.Status.ACTIVE,
            is_featured=True,
            is_active=True,
            popularity_score=80,
        )
        self.in_stock_product.tags.add(self.tag_hammered)
        self.stock_in = StockItem.objects.create(
            product=self.in_stock_product, quantity_on_hand=10
        )

        self.out_of_stock_product = Product.objects.create(
            category=self.cat_bottles,
            name="Out of Stock Bottle",
            slug="out-of-stock-bottle",
            sku="CC-BTL-00",
            short_description="Sold out bottle.",
            full_description="Currently awaiting next workshop batch.",
            regular_price=Decimal("40.00"),
            stock_quantity=0,
            status=Product.Status.ACTIVE,
            is_featured=False,
            is_active=True,
            popularity_score=20,
        )
        self.stock_oos = StockItem.objects.create(
            product=self.out_of_stock_product, quantity_on_hand=0
        )

    def test_sale_price_must_be_less_than_regular_price(self):
        invalid = Product(
            category=self.cat_bottles,
            name="Invalid Price Bottle",
            slug="invalid-price-bottle",
            sku="CC-BAD-01",
            short_description="Test",
            full_description="Test",
            regular_price=Decimal("50.00"),
            sale_price=Decimal("55.00"),
        )
        with self.assertRaises(ValidationError):
            invalid.full_clean()

    def test_image_validator_rejects_non_image_extension(self):
        bad_file = SimpleUploadedFile("script.txt", b"hello", content_type="text/plain")
        with self.assertRaises(ValidationError):
            validate_product_image(bad_file)

    def test_search_by_sku_and_filters(self):
        response = self.client.get(
            reverse("products:product_list"),
            {"q": "CC-POT-01", "in_stock": "on", "featured": "on"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Hammered Tamba Water Pot")
        self.assertNotContains(response, "Out of Stock Bottle")

    def test_price_range_and_sorting(self):
        response = self.client.get(
            reverse("products:product_list"),
            {"min_price": "100", "max_price": "150", "sort": "price_asc"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Hammered Tamba Water Pot")
        self.assertNotContains(response, "Out of Stock Bottle")

    def test_category_page_and_pagination(self):
        for idx in range(13):
            p = Product.objects.create(
                category=self.cat_pots,
                name=f"Batch Copper Pot {idx}",
                slug=f"batch-copper-pot-{idx}",
                sku=f"CC-BATCH-{idx:02d}",
                short_description="Batch test item.",
                full_description="Batch test item.",
                regular_price=Decimal("90.00"),
                stock_quantity=5,
                status=Product.Status.ACTIVE,
                is_active=True,
            )
            StockItem.objects.create(product=p, quantity_on_hand=5)

        page_2 = self.client.get(
            reverse("products:category_detail", kwargs={"category_slug": self.cat_pots.slug}),
            {"page": 2},
        )
        self.assertEqual(page_2.status_code, 200)
        self.assertTrue(page_2.context["page_obj"].has_previous())

    def test_out_of_stock_product_cannot_be_added_to_cart(self):
        response = self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": self.out_of_stock_product.id}),
            {"quantity": 1},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(CartItem.objects.count(), 0)
        self.assertContains(response, "currently out of stock")

    def test_stock_adjustment_records_movement(self):
        StockItem.adjust_stock(
            product=self.in_stock_product,
            delta=5,
            movement_type=StockMovement.MovementType.INBOUND,
            reason="Workshop restock",
        )
        self.stock_in.refresh_from_db()
        self.in_stock_product.refresh_from_db()
        self.assertEqual(self.stock_in.quantity_on_hand, 15)
        self.assertEqual(self.in_stock_product.stock_quantity, 15)
        self.assertEqual(StockMovement.objects.count(), 1)
