import io
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from PIL import Image

from apps.core.asset_sync import sync_static_images
from apps.core.models import (
    BrandStory,
    CareGuideItem,
    HeroBanner,
    NavigationLink,
    PolicyPage,
    PromotionalBanner,
    SiteSettings,
    ValueProposition,
)
from apps.inventory.models import StockItem, StockMovement
from apps.orders.models import ShippingSettings
from apps.payments.models import PaymentSettings
from apps.products.models import (
    Product,
    ProductCategory,
    ProductImage,
    ProductSpecification,
    ProductTag,
)
from apps.reviews.models import ProductReview


def _safe_get_or_create(model, defaults=None, **lookup):
    """Return the first matching row or create one cleanly, avoiding MultipleObjectsReturned on re-seeds."""
    existing = model.objects.filter(**lookup).order_by("id").first()
    if existing is not None:
        return existing, False
    return model.objects.create(**lookup, **(defaults or {})), True


class Command(BaseCommand):
    help = "Seed initial Copper Craft storefront configuration and sample development products."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="Allow running even when DEBUG is False.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG and not options.get("force"):
            raise CommandError(
                "Refusing to seed sample development products when DEBUG=False. "
                "Use Django Admin or fixtures in production, or pass --force intentionally."
            )

        # Ensure all hero, category, and logo assets are present in static/images/
        static_images_dir = sync_static_images()

        SiteSettings.objects.filter(currency_symbol="$").update(
            currency_symbol="₹",
            currency_code="INR",
        )
        cache.delete("cc:site_settings")

        site_settings, site_created = _safe_get_or_create(
            SiteSettings,
            site_name="Copper Craft",
            defaults={
                "tagline": "Handcrafted 99.9% Pure Copper Drinkware & Utensils",
                "announcement_text": "Complimentary insured shipping on orders over ₹1,999 • Hand-forged to order",
                "announcement_url": "/products/",
                "contact_email": "kaivancs2024@gmail.com",
                "contact_phone": "+91 76009 39493",
                "business_address": "Ahmedabad",
                "business_hours": "Mon - Sat, 9:30 AM - 6:30 PM IST",
                "currency_symbol": "₹",
                "currency_code": "INR",
                "free_shipping_threshold": Decimal("1999.00"),
                "footer_about_text": (
                    "Heirloom-grade copper water pots, bottles, jugs, glasses, and "
                    "culinary utensils shaped from heavy-gauge, food-safe copper."
                ),
                "copyright_holder": "Kaivan Shah",
                "is_active": True,
            },
        )
        if not site_created:
            changed = False
            if site_settings.currency_symbol == "$":
                site_settings.currency_symbol = "₹"
                site_settings.currency_code = "INR"
                changed = True
            if site_settings.free_shipping_threshold == Decimal("75.00"):
                site_settings.free_shipping_threshold = Decimal("1999.00")
                changed = True
            if "$75" in site_settings.announcement_text:
                site_settings.announcement_text = (
                    "Complimentary insured shipping on orders over ₹1,999 • Hand-forged to order"
                )
                changed = True
            if site_settings.contact_email == "concierge@coppercraft.example":
                site_settings.contact_email = "kaivancs2024@gmail.com"
                changed = True
            if site_settings.contact_phone in {"+1 (555) 234-8910", "+91 98290 45120"}:
                site_settings.contact_phone = "+91 76009 39493"
                changed = True
            if site_settings.copyright_holder in {"Copper Craft Guild", "Kaivan Shah — Copper Craft"}:
                site_settings.copyright_holder = "Kaivan Shah"
                changed = True
            if site_settings.business_address in {
                "418 Artisan Foundry Way, Jaipur, Rajasthan 302001",
                "418 Artisan Foundry Way, Austin, TX",
            }:
                site_settings.business_address = "Ahmedabad"
                changed = True
            if changed:
                site_settings.save()
                cache.delete("cc:site_settings")

        ShippingSettings.objects.filter(free_shipping_threshold=Decimal("75.00")).update(
            standard_rate=Decimal("99.00"),
            free_shipping_threshold=Decimal("1999.00"),
        )

        if not ShippingSettings.objects.filter(is_active=True).exists():
            ShippingSettings.objects.create(
                name="Insured Artisan Parcel",
                carrier_name="Copper Craft Courier",
                standard_rate=Decimal("99.00"),
                free_shipping_threshold=Decimal("1999.00"),
                estimated_min_days=3,
                estimated_max_days=7,
                is_active=True,
            )

        upi_qr_src = static_images_dir / "upi-qr-default.jpg"
        payment_cfg = PaymentSettings.objects.filter(is_active=True).first()
        if payment_cfg is None:
            payment_cfg = PaymentSettings.objects.create(
                merchant_name="Kaivan Shah",
                upi_id="kaivanshah71@oksbi",
                whatsapp_number="+917600939493",
                payment_instructions=(
                    "Scan this QR code using Google Pay, PhonePe, Paytm or another supported UPI app, "
                    "or copy UPI ID kaivanshah71@oksbi. After paying, submit your UTR / screenshot and send confirmation on WhatsApp."
                ),
                enable_qr_payment=True,
                enable_whatsapp_confirmation=True,
                is_active=True,
            )
        elif payment_cfg.whatsapp_number == "+919829045120":
            payment_cfg.whatsapp_number = "+917600939493"
            payment_cfg.save(update_fields=["whatsapp_number", "updated_at"])
        if upi_qr_src.is_file() and not payment_cfg.qr_code_image:
            payment_cfg.qr_code_image.save(
                "kaivan-shah-upi-qr.jpg",
                ContentFile(upi_qr_src.read_bytes()),
                save=True,
            )

        policies_data = [
            (
                "Shipping & Returns",
                "shipping-returns",
                "Insured parcel dispatch and 30-day unused return policy.",
                (
                    "Orders ship within 2 business days in recyclable cushioned packaging. "
                    "Unused items in original condition may be returned within 30 days of delivery."
                ),
            ),
            (
                "Care & Patina Guide",
                "care-patina-guide",
                "How to clean, dry, and preserve hammered and satin copper finishes.",
                (
                    "Wash by hand with mild dish soap and warm water, then dry immediately with a soft cloth. "
                    "To brighten natural oxidation, rub gently with fresh lemon and fine salt, rinse, and dry."
                ),
            ),
            (
                "Privacy Policy",
                "privacy-policy",
                "How Copper Craft handles customer account and order information.",
                (
                    "We collect only the contact, shipping, and order details needed to fulfill "
                    "your purchases and respond to customer care inquiries."
                ),
            ),
            (
                "Terms of Service",
                "terms-of-service",
                "Storefront terms governing orders, pricing, and craft variations.",
                (
                    "Because each piece is hand-finished by skilled metalsmiths, subtle hammer marks "
                    "and natural color variations are authentic hallmarks of individual craftsmanship."
                ),
            ),
        ]
        for title, slug, summary, content in policies_data:
            _safe_get_or_create(
                PolicyPage,
                slug=slug,
                defaults={
                    "title": title,
                    "summary": summary,
                    "content": content,
                    "is_active": True,
                },
            )

        nav_seed = [
            ("Shop", "products:product_list", "", NavigationLink.Location.HEADER, 1),
            ("About", "core:about", "", NavigationLink.Location.HEADER, 2),
            ("Contact", "core:contact", "", NavigationLink.Location.HEADER, 3),
            ("All Products", "products:product_list", "", NavigationLink.Location.FOOTER_SHOP, 1),
            ("Wishlist", "products:wishlist", "", NavigationLink.Location.FOOTER_SHOP, 2),
            ("My Cart", "cart:cart_detail", "", NavigationLink.Location.FOOTER_SHOP, 3),
            ("My Orders", "orders:order_list", "", NavigationLink.Location.FOOTER_SUPPORT, 1),
            ("Customer Care", "core:contact", "", NavigationLink.Location.FOOTER_SUPPORT, 2),
            ("Shipping & Returns", "", "/policies/shipping-returns/", NavigationLink.Location.FOOTER_POLICIES, 1),
            ("Care & Patina Guide", "", "/policies/care-patina-guide/", NavigationLink.Location.FOOTER_POLICIES, 2),
            ("Privacy Policy", "", "/policies/privacy-policy/", NavigationLink.Location.FOOTER_POLICIES, 3),
            ("Terms of Service", "", "/policies/terms-of-service/", NavigationLink.Location.FOOTER_POLICIES, 4),
            ("Instagram", "", "https://instagram.com", NavigationLink.Location.SOCIAL, 1),
            ("Pinterest", "", "https://pinterest.com", NavigationLink.Location.SOCIAL, 2),
            ("YouTube", "", "https://youtube.com", NavigationLink.Location.SOCIAL, 3),
        ]
        for label, url_name, custom_path, location, order in nav_seed:
            _safe_get_or_create(
                NavigationLink,
                label=label,
                location=location,
                defaults={
                    "url_name": url_name,
                    "custom_path": custom_path,
                    "display_order": order,
                    "is_active": True,
                },
            )

        _safe_get_or_create(
            HeroBanner,
            headline="Heirloom Copperware Shaped by Fire, Hammer, and Time",
            defaults={
                "eyebrow": "Artisan Forged • 99.9% Pure Copper",
                "subheadline": (
                    "Hand-planished water pots, leak-proof bottles, bedside jugs, tumblers, "
                    "and heavy-gauge kitchen vessels crafted for enduring beauty on your table."
                ),
                "cta_label": "Shop Now",
                "cta_url_name": "products:product_list",
                "display_order": 1,
                "is_active": True,
            },
        )

        brand_story, _ = _safe_get_or_create(
            BrandStory,
            headline="Three Generations of Heavy-Gauge Metalwork",
            defaults={
                "eyebrow": "Our Craftsmanship",
                "narrative": (
                    "Every Copper Craft vessel starts as a thick sheet of certified 99.9% pure copper. "
                    "Rather than thin machine-stamped shells, our workshops anneal, raise, and hand-planish "
                    "each silhouette over steel stakes so every dimple catches warm ambient light and "
                    "strengthens the vessel walls for decades of daily service."
                ),
                "craftsmanship_quote": "True copper carries the rhythm of the hammer and deepens gracefully with age.",
                "cta_label": "Read Our Story",
                "cta_url_name": "core:about",
                "is_active": True,
            },
        )
        story_img_src = static_images_dir / "brand-story-craft.jpg"
        if story_img_src.is_file() and not brand_story.image:
            brand_story.image.save(
                "brand-story-craft.jpg",
                ContentFile(story_img_src.read_bytes()),
                save=True,
            )

        care_steps = [
            (
                "01",
                "Certified 99.9% Copper Gauge",
                "Hydration vessels are formed from unlined, food-grade pure copper with solid brass hardware.",
                "Thickness: 18–20 Gauge",
                1,
            ),
            (
                "02",
                "Traditional Tin-Lined Cookware",
                "Our cooking pots and handis feature hand-wiped pure tin (kalai) interiors for responsive heat control.",
                "Culinaire Grade Lining",
                2,
            ),
            (
                "03",
                "Simple Daily Rinsing",
                "Wash gently by hand with warm water and mild soap; wipe dry immediately to prevent water spots.",
                "Hand-Wash Only",
                3,
            ),
            (
                "04",
                "Natural Patina or Bright Shine",
                "Allow copper to mellow into a rich bronze tone, or brighten anytime with lemon juice and fine salt.",
                "Zero Harsh Abrasives",
                4,
            ),
        ]
        for step_label, title, desc, note, order in care_steps:
            _safe_get_or_create(
                CareGuideItem,
                title=title,
                defaults={
                    "step_label": step_label,
                    "description": desc,
                    "material_note": note,
                    "display_order": order,
                    "is_active": True,
                },
            )

        _safe_get_or_create(
            PromotionalBanner,
            title="Curate a Complete Table Set with Signature Hammered Vessels",
            defaults={
                "eyebrow": "Atelier Dispatch • Seasonal Showcase",
                "subtitle": (
                    "Pair a 5L Tamba Water Pot with matching planished tumblers for cohesive "
                    "dining room presentation and complimentary gift packaging."
                ),
                "promo_code": "ATELIER10",
                "cta_label": "Explore Featured Pieces",
                "cta_url_name": "products:product_list",
                "display_order": 1,
                "is_active": True,
            },
        )

        propositions = [
            (
                "01",
                "Heavy-Gauge Purity",
                "99.9% electrolytic copper sheets inspected for uniform wall thickness and seamless joints.",
                1,
            ),
            (
                "02",
                "Hand-Planished Texture",
                "Distinctive artisan hammer facets lend structural rigidity and warm visual depth.",
                2,
            ),
            (
                "03",
                "Precision Fitted Hardware",
                "Leak-tested silicone bottle seals and solid brass spigots built for daily handling.",
                3,
            ),
            (
                "04",
                "Care & Longevity",
                "Includes printed care instructions for preserving mirror shine or natural aged patina.",
                4,
            ),
        ]
        for badge, title, desc, order in propositions:
            _safe_get_or_create(
                ValueProposition,
                title=title,
                defaults={
                    "badge_label": badge,
                    "description": desc,
                    "display_order": order,
                    "is_active": True,
                },
            )

        categories_data = [
            ("Copper Water Pots", "copper-water-pots", "Countertop matkas and spigot dispensers for dining and kitchen spaces.", 1),
            ("Copper Bottles", "copper-bottles", "Leak-proof single-piece copper bottles crafted for desk and travel.", 2),
            ("Copper Jugs", "copper-jugs", "Balanced bedside and table pitchers with fitted copper lids.", 3),
            ("Copper Glasses", "copper-glasses", "Hammered and satin-finish tumblers with smooth rolled rims.", 4),
            ("Copper Utensils", "copper-utensils", "Tin-lined handis, lagans, serving bowls, and ladles for slow simmering.", 5),
        ]
        category_image_map = {
            "copper-water-pots": static_images_dir / "cat-copper-water-pots.jpg",
            "copper-bottles": static_images_dir / "cat-copper-bottles.jpg",
            "copper-jugs": static_images_dir / "cat-copper-jugs.jpg",
            "copper-glasses": static_images_dir / "cat-copper-glasses.jpg",
            "copper-utensils": static_images_dir / "cat-copper-utensils.jpg",
        }
        category_map = {}
        for name, slug, desc, order in categories_data:
            cat, _ = ProductCategory.objects.get_or_create(
                slug=slug,
                defaults={
                    "name": name,
                    "description": desc,
                    "display_order": order,
                    "is_active": True,
                },
            )
            cat_img_path = category_image_map.get(slug)
            if cat_img_path and cat_img_path.is_file() and not cat.image:
                cat.image.save(
                    f"{slug}.jpg",
                    ContentFile(cat_img_path.read_bytes()),
                    save=True,
                )
            category_map[slug] = cat
        cache.delete("cc:nav_categories")

        tag_hammered, _ = ProductTag.objects.get_or_create(
            slug="hammered", defaults={"name": "Hammered"}
        )
        tag_unlined, _ = ProductTag.objects.get_or_create(
            slug="unlined-copper", defaults={"name": "Unlined Copper"}
        )
        tag_culinary, _ = ProductTag.objects.get_or_create(
            slug="culinary", defaults={"name": "Culinary"}
        )

        products_data = [
            (
                "copper-water-pots",
                "Hammered Tamba Water Pot (Matka) — 5L",
                "hammered-tamba-water-pot-5l",
                "CC-POT-5000",
                "Hand-beaten 5-liter copper water dispenser with brass spigot and fitted lid.",
                "99.9% Electrolytic Pure Copper",
                5000,
                1650,
                "22 cm x 22 cm x 31 cm",
                "Hammered",
                Decimal("4499.00"),
                Decimal("3899.00"),
                24,
                True,
                True,
                95,
                [tag_hammered, tag_unlined],
            ),
            (
                "copper-bottles",
                "Artisan Hammered Copper Bottle — 1L",
                "artisan-hammered-copper-bottle-1l",
                "CC-BTL-1000",
                "Seamless single-piece 1000ml pure copper bottle with silicone-sealed cap.",
                "99.9% Electrolytic Pure Copper",
                1000,
                340,
                "7.5 cm x 7.5 cm x 27 cm",
                "Hammered",
                Decimal("1299.00"),
                Decimal("1099.00"),
                65,
                True,
                True,
                120,
                [tag_hammered, tag_unlined],
            ),
            (
                "copper-jugs",
                "Heritage Bedside Copper Jug — 1.5L",
                "heritage-bedside-copper-jug-1-5l",
                "CC-JUG-1500",
                "Balanced 1.5-liter pitcher with ergonomic brass handle and dust-proof lid.",
                "99.9% Electrolytic Pure Copper",
                1500,
                620,
                "13 cm x 13 cm x 22 cm",
                "Satin",
                Decimal("1899.00"),
                None,
                32,
                True,
                True,
                75,
                [tag_unlined],
            ),
            (
                "copper-glasses",
                "Planished Copper Tumbler Pair — 350ml",
                "planished-copper-tumbler-pair-350ml",
                "CC-GLS-0350",
                "Set of two hand-planished pure copper drinking glasses with rolled rims.",
                "99.9% Electrolytic Pure Copper",
                350,
                290,
                "8 cm x 8 cm x 10.5 cm",
                "Hammered",
                Decimal("1499.00"),
                Decimal("1249.00"),
                50,
                True,
                True,
                88,
                [tag_hammered, tag_unlined],
            ),
            (
                "copper-utensils",
                "Tin-Lined Copper Handi Cooking Pot — 2.5L",
                "tin-lined-copper-handi-2-5l",
                "CC-UTN-2500",
                "Heavy-bottom hammered copper handi traditionally kalai-lined for culinary simmering.",
                "99.9% Pure Copper with Pure Tin Lining",
                2500,
                1420,
                "23 cm x 23 cm x 14 cm",
                "Hammered",
                Decimal("3299.00"),
                None,
                18,
                False,
                True,
                60,
                [tag_hammered, tag_culinary],
            ),
        ]

        # 20 Signature Copper Water Pots matching the 5x4 collection grid (all priced in INR ₹)
        twenty_pots_specs = [
            ("Royal Hammered Copper Water Pot (5L)", "royal-hammered-copper-water-pot", "CC-WP-01", "Classic bulbous hammered pure copper matka pot with solid brass tap and domed lid.", 5000, 1650, "23 cm x 23 cm x 30 cm", "Hammered", Decimal("4499.00"), Decimal("3899.00"), 25, True, True, 99),
            ("Modern Cylinder Copper Water Dispenser with Stand (8L)", "modern-cylinder-copper-dispenser", "CC-WP-02", "Tall hammered cylindrical pure copper dispenser elevated on a sturdy wrought-iron stand.", 8000, 2150, "20 cm x 20 cm x 40 cm", "Hammered", Decimal("5499.00"), Decimal("4799.00"), 20, True, True, 96),
            ("Floral Engraved Heritage Copper Water Pot (6L)", "floral-engraved-copper-water-pot", "CC-WP-03", "Hand-engraved all-over botanical filigree copper matka water pot with fitted lid.", 6000, 1850, "24 cm x 24 cm x 31 cm", "Embossed", Decimal("5299.00"), Decimal("4599.00"), 18, True, True, 94),
            ("Black & Copper Dual-Tone Water Dispenser (7L)", "black-and-copper-water-dispenser", "CC-WP-04", "Matte obsidian outer body contrasted with a wide hammered pure copper center band.", 7000, 1980, "22 cm x 22 cm x 33 cm", "Dual-Tone", Decimal("5999.00"), Decimal("5199.00"), 22, True, True, 97),
            ("Antique Embossed Botanical Copper Pot with Stand (8L)", "antique-embossed-copper-pot-stand", "CC-WP-05", "Ornate embossed floral copper cylindrical dispenser paired with a golden brass ring stand.", 8000, 2240, "22 cm x 22 cm x 41 cm", "Antique Embossed", Decimal("6499.00"), Decimal("5699.00"), 15, False, True, 92),
            ("Designer Classic Banded Copper Water Pot (6L)", "designer-classic-copper-water-pot", "CC-WP-06", "Traditional bulbous copper pot accented with an intricate hand-chiseled central scroll belt.", 6000, 1780, "23 cm x 23 cm x 30 cm", "Engraved Band", Decimal("4899.00"), Decimal("4299.00"), 24, False, True, 89),
            ("Geometric Diamond Carved Copper Matka Pot (5L)", "geometric-design-copper-matka-pot", "CC-WP-07", "Crisp diamond lattice relief pattern hand-embossed across a generous pure copper vessel.", 5000, 1720, "24 cm x 24 cm x 29 cm", "Geometric", Decimal("4999.00"), Decimal("4399.00"), 19, False, True, 90),
            ("Royal Samovar Copper Water Pot with Wooden Handles (6L)", "wooden-handle-copper-water-pot", "CC-WP-08", "Chef-grade cylindrical copper dispenser with turned hardwood handles and wrought-iron stand.", 6000, 2100, "26 cm x 21 cm x 38 cm", "Satin & Wood", Decimal("6299.00"), Decimal("5499.00"), 14, False, True, 88),
            ("Royal Ribbed Fluted Copper Water Pot (5L)", "royal-ribbed-copper-water-pot", "CC-WP-09", "Sculptural melon-ribbed mirror-burnished copper matka crafted for dining table centerpieces.", 5000, 1690, "23 cm x 23 cm x 29 cm", "Ribbed Mirror", Decimal("5499.00"), Decimal("4699.00"), 17, True, True, 93),
            ("Tree of Life Hand-Etched Copper Water Pot (6L)", "tree-of-life-copper-water-pot", "CC-WP-10", "Hammered copper vessel featuring a blackened Tree of Life botanical etching and black collar.", 6000, 1820, "23 cm x 23 cm x 31 cm", "Etched", Decimal("5799.00"), Decimal("4999.00"), 21, False, True, 95),
            ("Luxury Matte & Baroque Copper Band Pot on Stand (7L)", "luxury-band-copper-pot-stand", "CC-WP-11", "Barrel-silhouette black finish dispenser wrapped in an engraved copper filigree band on black legs.", 7000, 2050, "21 cm x 21 cm x 39 cm", "Luxury Band", Decimal("6199.00"), Decimal("5399.00"), 16, False, True, 91),
            ("Ultra Premium Brushed Satin Copper Dispenser (8L)", "ultra-premium-satin-copper-dispenser", "CC-WP-12", "Minimalist heavy-gauge spun copper cylindrical dispenser with soft architectural satin sheen.", 8000, 2080, "22 cm x 22 cm x 35 cm", "Satin", Decimal("5699.00"), Decimal("4899.00"), 26, False, True, 87),
            ("Hammered Premium Deep Heritage Matka (8L)", "hammered-premium-heritage-matka", "CC-WP-13", "Extra-capacity deep hammered copper matka with stepped collar and heavy brass finial.", 8000, 2190, "25 cm x 25 cm x 33 cm", "Hammered", Decimal("5899.00"), Decimal("5099.00"), 20, True, True, 94),
            ("Floral Black Filigree Designer Copper Matka (6L)", "floral-black-copper-matka-pot", "CC-WP-14", "Oxidized black patina backdrop contrasting lustrous raised copper floral scrollwork.", 6000, 1840, "23 cm x 23 cm x 31 cm", "Oxidized Floral", Decimal("6399.00"), Decimal("5499.00"), 15, False, True, 92),
            ("Elegant Stripes Vertical Fluted Copper Stand Pot (8L)", "elegant-stripes-copper-stand-pot", "CC-WP-15", "Vertically fluted cylindrical hammered copper pot mounted on a slim golden brass stand.", 8000, 2160, "20 cm x 20 cm x 41 cm", "Fluted", Decimal("6099.00"), Decimal("5299.00"), 18, False, True, 86),
            ("Mountain Horizon Dual-Tone Copper Water Pot (6L)", "mountain-design-copper-water-pot", "CC-WP-16", "Matte obsidian crown meeting glowing satin copper engraved with a serene mountain range silhouette.", 6000, 1860, "23 cm x 23 cm x 31 cm", "Etched Dual-Tone", Decimal("5599.00"), Decimal("4899.00"), 22, False, True, 90),
            ("Micro-Textured Hammered Copper Dispenser on Stand (7L)", "texture-finish-copper-dispenser", "CC-WP-17", "Fine pebbled-dimple hand planishing all around the cylinder body on a wrought-iron pedestal.", 7000, 2020, "21 cm x 21 cm x 39 cm", "Micro-Hammered", Decimal("5299.00"), Decimal("4599.00"), 23, False, False, 84),
            ("Golden Royal Ornamental Embossed Copper Pot (7L)", "golden-royal-copper-water-pot", "CC-WP-18", "Baroque royal border bands framing finely stippled botanical relief across pure copper.", 7000, 1990, "22 cm x 22 cm x 34 cm", "Royal Embossed", Decimal("6499.00"), Decimal("5699.00"), 14, False, True, 91),
            ("Leaf Elegance Noir & Copper Etched Dispenser (7L)", "leaf-elegance-noir-copper-pot", "CC-WP-19", "Soft charcoal matte cylinder finished with a luminous etched copper leaf motif and lower brass band.", 7000, 1950, "22 cm x 22 cm x 34 cm", "Matte Etched", Decimal("5999.00"), Decimal("5199.00"), 19, False, True, 89),
            ("Diamond Luxe Lattice Copper Pot with Brass Stand (8L)", "diamond-luxe-copper-pot-stand", "CC-WP-20", "Geometric lattice-patterned heavy-gauge copper cylinder elevated on a champagne brass stand.", 8000, 2210, "21 cm x 21 cm x 40 cm", "Diamond Lattice", Decimal("6699.00"), Decimal("5899.00"), 16, False, True, 96),
        ]

        for (
            name,
            slug,
            sku,
            short_desc,
            capacity,
            weight,
            dimensions,
            finish,
            regular_price,
            sale_price,
            stock_qty,
            is_best_seller,
            is_featured,
            popularity,
        ) in twenty_pots_specs:
            products_data.append(
                (
                    "copper-water-pots",
                    name,
                    slug,
                    sku,
                    short_desc,
                    "99.9% Electrolytic Pure Copper",
                    capacity,
                    weight,
                    dimensions,
                    finish,
                    regular_price,
                    sale_price,
                    stock_qty,
                    is_best_seller,
                    is_featured,
                    popularity,
                    [tag_hammered, tag_unlined],
                )
            )

        # Slice individual pot photos from the 5x4 collection grid image if available
        grid_source_path = static_images_dir / "pot-collection-20.jpg"
        grid_image = None
        if grid_source_path.is_file():
            try:
                grid_image = Image.open(grid_source_path).convert("RGB")
            except Exception:
                grid_image = None

        created_products = []
        for (
            cat_slug,
            name,
            slug,
            sku,
            short_desc,
            purity,
            capacity,
            weight,
            dimensions,
            finish,
            regular_price,
            sale_price,
            stock_qty,
            is_best_seller,
            is_featured,
            popularity,
            prod_tags,
        ) in products_data:
            product, created = Product.objects.get_or_create(
                slug=slug,
                defaults={
                    "category": category_map[cat_slug],
                    "name": name,
                    "sku": sku,
                    "short_description": short_desc,
                    "full_description": (
                        f"{short_desc} Forged by Copper Craft artisans from heavy-gauge "
                        f"{purity} with a {finish.lower()} exterior finish."
                    ),
                    "material_details": purity,
                    "purity_grade": purity,
                    "capacity_ml": capacity,
                    "weight_grams": weight,
                    "dimensions": dimensions,
                    "finish_type": finish,
                    "regular_price": regular_price,
                    "sale_price": sale_price,
                    "stock_quantity": stock_qty,
                    "status": Product.Status.ACTIVE,
                    "care_instructions": (
                        "Rinse with warm water. Refresh exterior luster occasionally "
                        "using lemon juice and fine salt; avoid abrasive scrubbers or dishwashers."
                    ),
                    "is_best_seller": is_best_seller,
                    "is_featured": is_featured,
                    "is_active": True,
                    "popularity_score": popularity,
                    "seo_title": name[:70],
                    "meta_description": short_desc[:160],
                },
            )
            if created:
                product.tags.set(prod_tags)
            elif product.regular_price in {
                Decimal("138.00"),
                Decimal("42.00"),
                Decimal("58.00"),
                Decimal("45.00"),
                Decimal("94.00"),
            }:
                product.regular_price = regular_price
                product.sale_price = sale_price
                product.save(update_fields=["regular_price", "sale_price"])
            elif product.is_best_seller != is_best_seller and sku in {"CC-WP-10", "CC-WP-20"}:
                product.is_best_seller = is_best_seller
                product.save(update_fields=["is_best_seller"])
            created_products.append(product)
            stock_item, stock_created = StockItem.objects.get_or_create(
                product=product,
                defaults={"quantity_on_hand": stock_qty, "low_stock_threshold": 5},
            )
            if stock_created:
                StockMovement.objects.create(
                    stock_item=stock_item,
                    movement_type=StockMovement.MovementType.INBOUND,
                    quantity_delta=stock_qty,
                    reason="Initial development catalog seed",
                )
            if created:
                ProductSpecification.objects.create(
                    product=product,
                    label="Material",
                    value=purity,
                    display_order=1,
                )
                ProductSpecification.objects.create(
                    product=product,
                    label="Finish",
                    value=finish,
                    display_order=2,
                )

            hd_product_img = static_images_dir / "products" / f"{sku.lower()}.jpg"
            existing_primary = product.images.filter(is_primary=True).first()
            if sku.startswith("CC-WP-") and hd_product_img.is_file():
                hd_bytes = hd_product_img.read_bytes()
                needs_hd_upgrade = existing_primary is None
                if not needs_hd_upgrade and existing_primary.image:
                    try:
                        with existing_primary.image.open("rb") as cur_file:
                            needs_hd_upgrade = cur_file.read() != hd_bytes
                    except OSError:
                        needs_hd_upgrade = True
                if needs_hd_upgrade:
                    if existing_primary:
                        existing_primary.image.delete(save=False)
                        existing_primary.delete()
                    ProductImage.objects.create(
                        product=product,
                        image=ContentFile(hd_bytes, name=f"{sku.lower()}.jpg"),
                        alt_text=name,
                        sort_order=1,
                        is_primary=True,
                    )
            elif sku.startswith("CC-WP-") and grid_image is not None and not product.images.exists():
                idx = int(sku.split("-")[-1]) - 1
                row, col = divmod(idx, 5)
                img_w, img_h = grid_image.size
                cell_w = img_w / 5.0
                cell_h = img_h / 4.0
                left = int(col * cell_w + cell_w * 0.015)
                right = int((col + 1) * cell_w - cell_w * 0.015)
                top = int(row * cell_h + cell_h * 0.015)
                bottom = int((row + 1) * cell_h - cell_h * 0.105)
                cropped = grid_image.crop((left, top, right, bottom))
                buf = io.BytesIO()
                cropped.save(buf, format="JPEG", quality=96, subsampling=0)
                buf.seek(0)
                ProductImage.objects.create(
                    product=product,
                    image=ContentFile(buf.read(), name=f"{slug}.jpg"),
                    alt_text=name,
                    sort_order=1,
                    is_primary=True,
                )
            elif not product.images.exists():
                fallback_img = category_image_map.get(cat_slug)
                if fallback_img and fallback_img.is_file():
                    ProductImage.objects.create(
                        product=product,
                        image=ContentFile(fallback_img.read_bytes(), name=fallback_img.name),
                        alt_text=name,
                        sort_order=1,
                        is_primary=True,
                    )

        User = get_user_model()
        reviewer, _ = User.objects.get_or_create(
            username="atelier_patron",
            defaults={
                "email": "patron@coppercraft.example",
                "first_name": "Elena",
                "last_name": "Rao",
                "is_verified": True,
            },
        )
        if not reviewer.password:
            reviewer.set_unusable_password()
            reviewer.save(update_fields=["password"])

        sample_reviews = [
            (
                created_products[0],
                5,
                "Substantial weight and zero leaks",
                "The brass spigot feels rock solid and the hammered finish looks stunning on our walnut sideboard.",
            ),
            (
                created_products[1],
                5,
                "Daily desk essential",
                "Seamless bottle body with a snug cap seal. Keeps its warm glow with a quick lemon rinse every few weeks.",
            ),
            (
                created_products[2],
                5,
                "Elegant bedside pitcher",
                "Pouring balance is effortless and the satin finish pairs beautifully with our ceramicware.",
            ),
        ]
        for prod, rating, title, comment in sample_reviews:
            _safe_get_or_create(
                ProductReview,
                product=prod,
                user=reviewer,
                defaults={
                    "rating": rating,
                    "title": title,
                    "comment": comment,
                    "is_verified_purchase": True,
                    "is_approved": True,
                },
            )

        self.stdout.write(
            self.style.SUCCESS("Copper Craft storefront seed completed successfully.")
        )
