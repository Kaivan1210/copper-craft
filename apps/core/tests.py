from django.test import TestCase
from django.urls import reverse

from apps.core.models import (
    BrandStory,
    ContactInquiry,
    NewsletterSubscriber,
    PromotionalBanner,
    SiteSettings,
)


class CoreViewsTests(TestCase):
    def setUp(self):
        SiteSettings.objects.create(
            site_name="Copper Craft",
            tagline="Handcrafted Pure Copper Drinkware & Utensils",
            contact_email="care@coppercraft.example",
            copyright_holder="Copper Craft Artisans",
            is_active=True,
        )
        BrandStory.objects.create(
            eyebrow="Our Craft",
            headline="Forged by Hand",
            narrative="Heavy-gauge copper formed by third-generation artisans.",
            is_active=True,
        )
        PromotionalBanner.objects.create(
            title="Seasonal Collection Showcase",
            promo_code="ATELIER10",
            is_active=True,
        )

    def test_home_page_renders_database_sections(self):
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Copper Craft")
        self.assertContains(response, "Forged by Hand")
        self.assertContains(response, "brand-story-craft.jpg")
        self.assertContains(response, "Seasonal Collection Showcase")

    def test_home_page_uses_rupee_currency_pot_logo_and_hero_carousel(self):
        self.assertEqual(SiteSettings.objects.first().currency_symbol, "₹")
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "copper-craft-logo.png")
        self.assertContains(response, "brand-logo__img")
        self.assertContains(response, "data-hero-slider")
        self.assertContains(response, "Drink Pure")
        self.assertContains(response, "Live Healthy")
        self.assertContains(response, "Explore Our Collection")
        self.assertContains(response, "hero-pots-collection.jpg")
        self.assertContains(response, "hero-pot-1.jpg")
        self.assertContains(response, "hero-pot-4.jpg")

    def test_newsletter_subscription(self):
        response = self.client.post(
            reverse("core:newsletter_subscribe"),
            {"email": "collector@example.com"},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(NewsletterSubscriber.objects.count(), 1)

    def test_contact_inquiry_submission(self):
        response = self.client.post(
            reverse("core:contact"),
            {
                "full_name": "Aarav Mehta",
                "email": "aarav@example.com",
                "subject": "Copper Matka Care",
                "message": "How often should I clean a hammered copper water pot?",
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ContactInquiry.objects.count(), 1)

    def test_footer_and_contact_page_fallback_show_owner_contact_details(self):
        SiteSettings.objects.all().delete()
        contact_resp = self.client.get(reverse("core:contact"))
        self.assertEqual(contact_resp.status_code, 200)
        self.assertContains(contact_resp, "Kaivan Shah")
        self.assertContains(contact_resp, "+91 76009 39493")
        self.assertContains(contact_resp, "kaivancs2024@gmail.com")
        self.assertContains(contact_resp, "Ahmedabad")

    def test_home_page_renders_luxury_categories_section(self):
        from apps.products.models import ProductCategory

        ProductCategory.objects.create(
            name="Copper Water Pots",
            slug="copper-water-pots",
            description="Handcrafted copper matkas.",
            display_order=1,
            is_active=True,
        )
        resp = self.client.get(reverse("core:home"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Our Categories")
        self.assertContains(resp, "Copper Water Pots")
        self.assertContains(resp, "category-card__crest")

    def test_public_media_endpoint_blocks_private_payment_screenshots(self):
        from apps.core.views import serve_public_media
        from django.http import Http404
        from django.test import RequestFactory

        rf = RequestFactory()
        with self.assertRaises(Http404):
            serve_public_media(rf.get("/media/"), "payments/screenshots/secret.png")
        with self.assertRaises(Http404):
            serve_public_media(rf.get("/media/"), "../.env")

    def test_custom_404_page(self):
        response = self.client.get("/non-existent-copper-page/")
        self.assertEqual(response.status_code, 404)
