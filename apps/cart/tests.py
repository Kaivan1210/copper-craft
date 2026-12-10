from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.cart.models import Cart, CartItem, Coupon, CouponUsage
from apps.inventory.models import StockItem
from apps.orders.models import Order
from apps.products.models import Product, ProductCategory, WishlistItem

User = get_user_model()


class CartWishlistCouponTests(TestCase):
    def setUp(self):
        self.password = "CopperCraft#2026"
        self.user = User.objects.create_user(
            username="buyer1",
            email="buyer@example.com",
            password=self.password,
        )
        self.category = ProductCategory.objects.create(
            name="Copper Bottles", slug="copper-bottles", is_active=True
        )
        self.bottle = Product.objects.create(
            category=self.category,
            name="Hammered Copper Bottle",
            slug="hammered-copper-bottle",
            sku="CC-BTL-99",
            short_description="1L pure copper bottle.",
            full_description="Seamless 1L hammered bottle.",
            regular_price=Decimal("45.00"),
            sale_price=Decimal("40.00"),
            stock_quantity=5,
            status=Product.Status.ACTIVE,
            is_active=True,
        )
        self.stock = StockItem.objects.create(product=self.bottle, quantity_on_hand=5)

        self.oos_product = Product.objects.create(
            category=self.category,
            name="Sold Out Jug",
            slug="sold-out-jug",
            sku="CC-JUG-00",
            short_description="Currently unavailable.",
            full_description="Currently unavailable.",
            regular_price=Decimal("65.00"),
            stock_quantity=0,
            status=Product.Status.ACTIVE,
            is_active=True,
        )
        StockItem.objects.create(product=self.oos_product, quantity_on_hand=0)

    def test_price_tampering_is_ignored_and_server_recalculates(self):
        self.client.force_login(self.user)
        # Attempt to inject manipulated price & total in POST body
        self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": self.bottle.id}),
            {"quantity": 2, "unit_price": "0.01", "total": "0.02"},
        )
        item = CartItem.objects.get(product=self.bottle)
        self.assertEqual(item.unit_price, Decimal("40.00"))
        self.assertEqual(item.line_total, Decimal("80.00"))

        # Even if DB price changes afterward, cart_detail recalculates from live product price
        self.bottle.sale_price = Decimal("35.00")
        self.bottle.save()
        resp = self.client.get(reverse("cart:cart_detail"))
        self.assertEqual(resp.context["summary"]["subtotal"], Decimal("70.00"))

    def test_invalid_quantities_and_insufficient_stock_are_blocked(self):
        self.client.force_login(self.user)

        # Negative and non-numeric quantities on add
        self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": self.bottle.id}),
            {"quantity": -3},
        )
        self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": self.bottle.id}),
            {"quantity": "abc"},
        )
        self.assertEqual(CartItem.objects.count(), 0)

        # Exceeding available stock (5) is blocked
        resp = self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": self.bottle.id}),
            {"quantity": 8},
            follow=True,
        )
        self.assertEqual(CartItem.objects.count(), 0)
        self.assertContains(resp, "Only 5 unit(s)")

        # Add valid qty (2), then try updating to negative (-1) or over stock (7)
        self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": self.bottle.id}),
            {"quantity": 2},
        )
        item = CartItem.objects.get(product=self.bottle)
        self.client.post(
            reverse("cart:update_cart_item", kwargs={"item_id": item.id}),
            {"quantity": -1},
        )
        self.client.post(
            reverse("cart:update_cart_item", kwargs={"item_id": item.id}),
            {"quantity": 7},
        )
        item.refresh_from_db()
        self.assertEqual(item.quantity, 2)

    def test_expired_inactive_and_minimum_order_coupons_rejected(self):
        self.client.force_login(self.user)
        self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": self.bottle.id}),
            {"quantity": 1},  # $40.00 subtotal
        )

        now = timezone.now()
        expired = Coupon.objects.create(
            code="EXPIRED10",
            discount_type=Coupon.DiscountType.PERCENTAGE,
            discount_value=Decimal("10.00"),
            valid_from=now - timedelta(days=10),
            valid_until=now - timedelta(days=1),
            is_active=True,
        )
        min_order = Coupon.objects.create(
            code="HIGHMIN",
            discount_type=Coupon.DiscountType.FIXED,
            discount_value=Decimal("15.00"),
            min_order_amount=Decimal("100.00"),
            valid_from=now - timedelta(days=1),
            valid_until=now + timedelta(days=5),
            is_active=True,
        )

        r1 = self.client.post(
            reverse("cart:apply_coupon"), {"code": expired.code}, follow=True
        )
        self.assertContains(r1, "expired")

        r2 = self.client.post(
            reverse("cart:apply_coupon"), {"code": min_order.code}, follow=True
        )
        self.assertContains(r2, "Minimum order value")

        cart = Cart.objects.get(user=self.user, is_active=True)
        self.assertIsNone(cart.applied_coupon)

    def test_valid_coupon_caps_discount_and_enforces_per_customer_limit_at_checkout(self):
        now = timezone.now()
        coupon = Coupon.objects.create(
            code="COPPER20",
            discount_type=Coupon.DiscountType.PERCENTAGE,
            discount_value=Decimal("20.00"),
            max_discount_amount=Decimal("12.00"),
            min_order_amount=Decimal("50.00"),
            valid_from=now - timedelta(days=1),
            valid_until=now + timedelta(days=5),
            usage_limit=10,
            per_customer_limit=1,
            is_active=True,
        )

        self.client.force_login(self.user)
        self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": self.bottle.id}),
            {"quantity": 2},  # $80.00 subtotal -> 20% = $16, capped at $12.00
        )
        self.client.post(reverse("cart:apply_coupon"), {"code": "copper20"})
        cart_page = self.client.get(reverse("cart:cart_detail"))
        self.assertEqual(cart_page.context["summary"]["discount_amount"], Decimal("12.00"))

        # Checkout records discount & usage
        self.client.post(
            reverse("orders:checkout"),
            {
                "email": self.user.email,
                "shipping_full_name": "Buyer One",
                "shipping_phone": "555-1234",
                "shipping_address_line1": "100 Copper St",
                "shipping_city": "Austin",
                "shipping_state": "TX",
                "shipping_postal_code": "78701",
                "shipping_country": "United States",
            },
        )
        order = Order.objects.get(user=self.user)
        self.assertEqual(order.coupon_code, "COPPER20")
        self.assertEqual(order.discount_amount, Decimal("12.00"))
        self.assertEqual(CouponUsage.objects.filter(coupon=coupon, user=self.user).count(), 1)

        # Second attempt by same customer exceeds per_customer_limit=1
        self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": self.bottle.id}),
            {"quantity": 2},
        )
        retry = self.client.post(
            reverse("cart:apply_coupon"), {"code": "COPPER20"}, follow=True
        )
        self.assertContains(retry, "per-customer limit")

    def test_guest_cart_merges_on_login_and_wishlist_move_to_cart_checks_stock(self):
        # Guest adds 2 bottles to cart and saves oos_product + bottle to wishlist
        self.client.post(
            reverse("cart:add_to_cart", kwargs={"product_id": self.bottle.id}),
            {"quantity": 2},
        )
        self.client.post(
            reverse("products:toggle_wishlist", kwargs={"product_id": self.bottle.id})
        )
        self.client.post(
            reverse("products:toggle_wishlist", kwargs={"product_id": self.oos_product.id})
        )

        # Login merges guest cart & wishlist
        self.client.post(
            reverse("accounts:login"),
            {"username": self.user.email, "password": self.password},
        )
        merged_cart = Cart.objects.get(user=self.user, is_active=True)
        self.assertEqual(merged_cart.items.get(product=self.bottle).quantity, 2)
        self.assertEqual(WishlistItem.objects.filter(user=self.user).count(), 2)

        # Moving out-of-stock wishlist item fails
        oos_resp = self.client.post(
            reverse("products:move_wishlist_to_cart", kwargs={"product_id": self.oos_product.id}),
            follow=True,
        )
        self.assertContains(oos_resp, "currently out of stock")

        # Moving in-stock wishlist item adds to cart and removes from wishlist
        self.client.post(
            reverse("products:move_wishlist_to_cart", kwargs={"product_id": self.bottle.id}),
            follow=True,
        )
        self.assertEqual(merged_cart.items.get(product=self.bottle).quantity, 3)
        self.assertFalse(
            WishlistItem.objects.filter(user=self.user, product=self.bottle).exists()
        )
