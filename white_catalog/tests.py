import base64
import io
import json
import re
import tempfile
import urllib.error
from datetime import datetime, timezone as dt_timezone
from unittest.mock import patch

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import (
    WhiteCart,
    WhiteCartItem,
    WhiteCatalogUser,
    WhiteCategory,
    WhiteColor,
    WhiteColorVariant,
    WhiteFabricType,
    WhiteOrder,
    WhiteOrderItem,
    WhitePackType,
    WhiteProductVariant,
    WhiteSizeType,
    WhiteSubcategory,
    WhiteSubcategoryImage,
    WhiteSubcategoryPrice,
    apply_price_list,
)
from .templatetags.white_catalog_extras import has_price_discount
from .views import _product_gallery_images, send_white_order_notification


class WhiteCatalogAdminBridgeTests(TestCase):
    def setUp(self):
        self.django_admin = get_user_model().objects.create_user(
            username="admin",
            password="lior1234",
            is_staff=True,
            is_superuser=True,
        )

    def test_white_catalog_login_accepts_django_admin_credentials(self):
        response = self.client.post(
            reverse("white_catalog:login"),
            {
                "username": "admin",
                "password": "lior1234",
                "next": reverse("white_catalog:cart"),
            },
        )

        self.assertRedirects(response, reverse("white_catalog:cart"))
        catalog_user = WhiteCatalogUser.objects.get(username="admin")
        self.assertEqual(self.client.session["white_catalog_user_id"], catalog_user.id)
        self.assertTrue(catalog_user.check_password("lior1234"))
        self.assertTrue(catalog_user.is_active)

    def test_logged_in_django_admin_can_open_catalog_without_separate_login(self):
        self.client.force_login(self.django_admin)

        response = self.client.get(reverse("white_catalog:cart"))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(WhiteCatalogUser.objects.filter(username="admin", is_active=True).exists())

    def test_staff_catalog_logout_clears_session_and_shows_login(self):
        self.client.force_login(self.django_admin)
        self.client.get(reverse("white_catalog:home"))
        self.assertTrue(self.client.session.get("white_catalog_user_id"))

        response = self.client.get(reverse("white_catalog:logout"), follow=True)

        self.assertIsNone(self.client.session.get("white_catalog_user_id"))
        self.assertContains(response, reverse("white_catalog:login"))
        self.assertContains(response, "התחבר")
        self.assertNotContains(response, reverse("white_catalog:logout"))
        self.assertNotContains(response, "Admin Test Account")


class StaffLoginAsCustomerTests(TestCase):
    """צוות נכנס לקטלוג כלקוח, ממלא לו את דף ההזמנה, והלקוח שולח בעצמו."""

    def setUp(self):
        self.staff = get_user_model().objects.create_user(
            username="staff-impersonate", password="pass", is_staff=True, is_superuser=True,
        )
        self.customer = WhiteCatalogUser.objects.create(
            company_name="טוילנד",
            contact_name="ניר כהן",
            contact_phone="050-1234567",
            username="toyland",
        )
        self.customer.set_password("secret")
        self.customer.save()
        self.product = WhiteSubcategory.objects.create(
            name="סדין", slug="sheet", is_orderable=True, unit_price=Decimal("20.00"),
        )
        self.login_as_url = reverse("white_catalog:admin_login_as", args=[self.customer.pk])
        self.stop_url = reverse("white_catalog:admin_stop_login_as")

    def _staff_enters_as_customer(self):
        self.client.force_login(self.staff)
        return self.client.post(self.login_as_url)

    def test_staff_login_as_switches_catalog_session_without_touching_customer_activity(self):
        response = self._staff_enters_as_customer()

        self.assertRedirects(response, reverse("white_catalog:home"), fetch_redirect_response=False)
        self.assertEqual(self.client.session["white_catalog_user_id"], self.customer.id)
        self.assertTrue(self.client.session["white_catalog_impersonating"])
        self.assertEqual(self.client.session["white_catalog_impersonator"], "staff-impersonate")
        self.customer.refresh_from_db()
        self.assertIsNone(self.customer.last_login)
        self.assertEqual(self.customer.activities.count(), 0)

        home = self.client.get(reverse("white_catalog:home"))
        self.assertContains(home, "טוילנד")
        self.assertContains(home, "חזרה לאדמין")
        self.assertNotContains(home, reverse("white_catalog:logout"))
        # The browser-side quantity cache of the staff member is flushed on the first page.
        self.assertTrue(home.context["reset_cart"])

    def test_items_added_while_impersonating_land_in_customer_cart(self):
        self._staff_enters_as_customer()

        response = self.client.post(
            reverse("white_catalog:cart_add"),
            {"format": "json", "product_id": str(self.product.id), "simple_quantity": "4"},
        )

        self.assertEqual(response.status_code, 200)
        cart = WhiteCart.objects.get(user=self.customer, status=WhiteCart.STATUS_ACTIVE)
        self.assertEqual(cart.items.get(product=self.product).quantity, 4)
        self.assertFalse(WhiteCart.objects.filter(user__username="staff-impersonate").exists())

    def test_checkout_is_blocked_while_impersonating(self):
        self._staff_enters_as_customer()
        self.client.post(
            reverse("white_catalog:cart_add"),
            {"format": "json", "product_id": str(self.product.id), "simple_quantity": "2"},
        )

        cart_page = self.client.get(reverse("white_catalog:cart"))
        self.assertNotContains(cart_page, "שלח הזמנה ✓")
        self.assertContains(cart_page, "ההזמנה תישלח על ידי הלקוח")

        response = self.client.post(reverse("white_catalog:checkout"), {"notes": "x"})

        self.assertRedirects(response, reverse("white_catalog:cart"))
        self.assertEqual(WhiteOrder.objects.count(), 0)
        cart = WhiteCart.objects.get(user=self.customer)
        self.assertEqual(cart.status, WhiteCart.STATUS_ACTIVE)
        self.assertEqual(cart.items.count(), 1)

    def test_customer_sees_prepared_cart_and_can_submit_it(self):
        self._staff_enters_as_customer()
        self.client.post(
            reverse("white_catalog:cart_add"),
            {"format": "json", "product_id": str(self.product.id), "simple_quantity": "3"},
        )
        self.client.post(self.stop_url)
        self.client.logout()

        login = self.client.post(
            reverse("white_catalog:login"), {"username": "toyland", "password": "secret"},
        )
        self.assertRedirects(login, reverse("white_catalog:home"))
        cart_page = self.client.get(reverse("white_catalog:cart"))
        self.assertContains(cart_page, "שלח הזמנה ✓")
        self.assertContains(cart_page, self.product.name)

        with patch("white_catalog.views.send_white_order_notification"):
            response = self.client.post(reverse("white_catalog:checkout"), {"notes": ""})

        order = WhiteOrder.objects.get(user=self.customer)
        self.assertRedirects(response, reverse("white_catalog:order_confirm", args=[order.order_number]))
        self.assertEqual(order.items.get().quantity, 3)

    def test_stop_impersonation_clears_catalog_session_and_returns_to_admin(self):
        self._staff_enters_as_customer()

        response = self.client.post(self.stop_url)

        self.assertRedirects(
            response,
            reverse("admin:white_catalog_whitecataloguser_change", args=[self.customer.pk]),
            fetch_redirect_response=False,
        )
        self.assertIsNone(self.client.session.get("white_catalog_user_id"))
        self.assertIsNone(self.client.session.get("white_catalog_impersonating"))
        self.assertTrue(self.client.session.get("_auth_user_id"))

    def test_non_staff_cannot_login_as_customer(self):
        anonymous = self.client.post(self.login_as_url)
        self.assertEqual(anonymous.status_code, 302)
        self.assertIn("/admin/login/", anonymous["Location"])
        self.assertIsNone(self.client.session.get("white_catalog_user_id"))

        session = self.client.session
        session["white_catalog_user_id"] = self.customer.id
        session.save()
        as_customer = self.client.post(self.login_as_url)
        self.assertEqual(as_customer.status_code, 302)
        self.assertIn("/admin/login/", as_customer["Location"])
        self.assertIsNone(self.client.session.get("white_catalog_impersonating"))

    def test_login_as_requires_post(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.login_as_url).status_code, 405)
        self.assertIsNone(self.client.session.get("white_catalog_user_id"))

    def test_admin_customer_page_offers_login_as_and_whatsapp(self):
        self.client.force_login(self.staff)
        WhiteCartItem.objects.create(
            cart=WhiteCart.objects.create(user=self.customer),
            product=self.product, quantity=2, price_at_add=Decimal("20.00"),
        )

        response = self.client.get(
            reverse("admin:white_catalog_whitecataloguser_change", args=[self.customer.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.login_as_url)
        self.assertContains(response, "https://wa.me/972501234567?text=")
        self.assertContains(response, reverse("white_catalog:cart"))
        self.assertNotContains(response, reverse("white_catalog:login"))
        self.assertContains(response, "1 פריטים בדף ההזמנה")
        self.assertContains(response, "toyland")

        changelist = self.client.get(reverse("admin:white_catalog_whitecataloguser_changelist"))
        self.assertContains(changelist, self.login_as_url)
        self.assertContains(changelist, "1 פריטים")


@override_settings(WHITE_CATALOG_API_TOKEN="test-token", MEDIA_ROOT=tempfile.mkdtemp())
class ImportColorVariantsTests(TestCase):
    """ייבוא שורות צבע מהתוכנה השולחנית אל 'צבעים למוצר'."""

    def setUp(self):
        self.product = WhiteSubcategory.objects.create(name="סדין למיטת תינוק")
        self.url = reverse("white_catalog:api_import_variants")

    def _post(self, rows, fabric="טריקו ג'רזי"):
        return self.client.post(
            self.url,
            data=json.dumps({"product_id": self.product.id, "fabric_type": fabric, "rows": rows}),
            content_type="application/json",
            headers={"X-API-Token": "test-token"},
        )

    @staticmethod
    def _jpeg_b64():
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (600, 600), (115, 135, 168)).save(buf, "JPEG")
        return base64.b64encode(buf.getvalue()).decode("ascii")

    def test_color_rows_create_color_variants_without_size(self):
        rows = [
            {"barcode": "7297555022264", "unit_price": "21.3", "color": "תכלת קשי", "color_hex": "#7387a8"},
            {"barcode": "7297555022271", "unit_price": "21.3", "color": "ורוד קשי", "color_hex": "#FFA4A4"},
        ]
        response = self._post(rows)

        data = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["errors"], [])
        self.assertEqual(data["created"], 2)
        self.assertEqual(WhiteColorVariant.objects.filter(product=self.product).count(), 2)
        tchelet = WhiteColorVariant.objects.get(barcode="7297555022264")
        self.assertEqual(tchelet.color.name, "תכלת קשי")
        self.assertEqual(tchelet.color.hex_color, "#7387a8")
        self.assertIsNone(tchelet.size_id)
        self.assertEqual(str(tchelet.unit_price), "21.30")
        # המוצר סומן אוטומטית להזמנה לפי מניפת צבעים
        self.product.refresh_from_db()
        self.assertTrue(self.product.has_color_variants)
        self.assertTrue(self.product.is_orderable)
        # לא נוצרו וריאנטים לפי מידה מהשורות האלה
        self.assertEqual(WhiteProductVariant.objects.count(), 0)

    def test_color_rows_are_idempotent_and_update_price(self):
        self._post([{"barcode": "111", "unit_price": "20", "color": "תכלת"}])
        response = self._post([{"barcode": "111", "unit_price": "25", "color": "תכלת"}])

        data = response.json()
        self.assertEqual(data["created"], 0)
        self.assertEqual(data["updated"], 1)
        variant = WhiteColorVariant.objects.get(barcode="111")
        self.assertEqual(str(variant.unit_price), "25.00")
        self.assertEqual(WhiteColorVariant.objects.count(), 1)
        self.assertEqual(WhiteColor.objects.count(), 1)

    def test_color_row_saves_variant_image_and_color_swatch(self):
        rows = [{
            "barcode": "222",
            "unit_price": "21.3",
            "color": "תכלת",
            "color_hex": "#7387a8",
            "image_base64": self._jpeg_b64(),
            "image_format": "jpg",
        }]
        response = self._post(rows)

        self.assertEqual(response.json()["errors"], [])
        variant = WhiteColorVariant.objects.get(barcode="222")
        self.assertTrue(variant.image)
        self.assertTrue(variant.image.name.endswith(".jpg"))
        # התמונה נשמרת גם כדוגמית הצבע במניפה
        color = WhiteColor.objects.get(name="תכלת")
        self.assertTrue(color.swatch_image)
        self.assertTrue(color.swatch_image.name.endswith(".jpg"))
        self.product.refresh_from_db()
        self.assertTrue(self.product.image)
        self.assertTrue(self.product.image.name.endswith(".jpg"))

    def test_color_import_switches_product_from_order_variants_to_color_mode(self):
        self.product.has_order_variants = True
        self.product.save(update_fields=["has_order_variants"])

        response = self._post([{"barcode": "666", "unit_price": "21.3", "color": "תכלת"}])

        data = response.json()
        self.assertEqual(data["errors"], [])
        self.product.refresh_from_db()
        self.assertTrue(self.product.has_color_variants)
        self.assertFalse(self.product.has_order_variants)
        self.assertTrue(any("כובה" in w for w in data["warnings"]))

    def test_color_row_releases_barcode_from_stale_size_variant(self):
        fabric = WhiteFabricType.objects.create(name="טריקו ג'רזי")
        size = WhiteSizeType.objects.create(name="66x128")
        WhiteProductVariant.objects.create(
            product=self.product, fabric_type=fabric, size_type=size, barcode="333"
        )

        response = self._post([{"barcode": "333", "unit_price": "21.3", "color": "שמנת"}])

        self.assertEqual(response.json()["errors"], [])
        self.assertTrue(WhiteColorVariant.objects.filter(barcode="333").exists())
        stale = WhiteProductVariant.objects.get(product=self.product)
        self.assertIsNone(stale.barcode)

    def test_color_row_conflicting_barcode_on_other_product_is_rejected(self):
        other = WhiteSubcategory.objects.create(name="מוצר אחר")
        color = WhiteColor.objects.create(name="לבן")
        WhiteColorVariant.objects.create(product=other, color=color, barcode="444")

        response = self._post([{"barcode": "444", "unit_price": "10", "color": "לבן"}])

        data = response.json()
        self.assertEqual(data["created"], 0)
        self.assertEqual(len(data["errors"]), 1)
        self.assertIn("444", data["errors"][0])

    def test_clear_image_keeps_hex_only_display(self):
        rows = [{
            "barcode": "222",
            "unit_price": "21.3",
            "color": "תכלת",
            "color_hex": "#7387a8",
            "image_base64": self._jpeg_b64(),
            "image_format": "jpg",
        }]
        self._post(rows)
        variant = WhiteColorVariant.objects.get(barcode="222")
        self.assertTrue(variant.image)
        self.assertTrue(variant.color.swatch_image)

        response = self._post([{
            "barcode": "222",
            "unit_price": "21.3",
            "color": "תכלת",
            "color_hex": "#7387a8",
            "clear_image": True,
        }])
        self.assertEqual(response.json()["errors"], [])
        variant.refresh_from_db()
        color = WhiteColor.objects.get(name="תכלת")
        self.assertFalse(variant.image)
        self.assertFalse(color.swatch_image)
        self.assertEqual(color.hex_color, "#7387a8")

    def test_delete_color_variant_by_barcode(self):
        color = WhiteColor.objects.create(name="אפור עשן בהיר")
        WhiteColorVariant.objects.create(product=self.product, color=color, barcode="7297555022295")

        response = self._post([{"barcode": "7297555022295", "delete": True}])

        data = response.json()
        self.assertEqual(data["errors"], [])
        self.assertEqual(data["deleted"], 1)
        self.assertFalse(WhiteColorVariant.objects.filter(barcode="7297555022295").exists())

    def test_size_rows_still_work_as_before(self):
        rows = [
            {"size": "0-3", "barcode": "555", "unit_price": "12.5"},
            {"size": "3-6", "barcode": "556", "unit_price": "12.5"},
        ]
        response = self._post(rows)

        data = response.json()
        self.assertEqual(data["errors"], [])
        self.assertEqual(data["created"], 2)
        self.assertEqual(WhiteProductVariant.objects.count(), 2)
        self.product.refresh_from_db()
        self.assertTrue(self.product.has_order_variants)
        self.assertFalse(self.product.has_color_variants)


class ClothingThreesOnlyTests(TestCase):
    """ביגוד מוזמן בשלישיות בלבד — חמישיות לא מוצעות ולא מתקבלות."""

    def setUp(self):
        self.threes = WhitePackType.objects.create(name="שלישיות", quantity=3, is_active=True)
        self.fives = WhitePackType.objects.create(name="חמישיות", quantity=5, is_active=True)
        self.user = WhiteCatalogUser.objects.create(
            company_name="בדיקה",
            contact_name="בודק",
            contact_phone="050",
            username="tester",
            pack_route=WhiteCatalogUser.ROUTE_FIVES,
        )
        self.user.set_password("pass")
        self.user.save()
        session = self.client.session
        session["white_catalog_user_id"] = self.user.id
        session["white_catalog_username"] = self.user.username
        session.save()

        self.product = WhiteSubcategory.objects.create(
            name="בגד גוף",
            is_orderable=True,
            has_order_variants=True,
        )
        fabric = WhiteFabricType.objects.create(name="טריקו")
        size, _created = WhiteSizeType.objects.get_or_create(name="0-3")
        self.variant = WhiteProductVariant.objects.create(
            product=self.product,
            fabric_type=fabric,
            size_type=size,
            unit_price="12.00",
            barcode="111",
        )
        self.variant.pack_types.set([self.threes, self.fives])

    def test_allowed_pack_types_are_threes_even_if_user_route_is_fives(self):
        ids = list(self.user.get_allowed_pack_types().values_list("id", flat=True))
        self.assertEqual(ids, [self.threes.id])

    def test_cart_add_rejects_fives(self):
        response = self.client.post(
            reverse("white_catalog:cart_add"),
            {
                "format": "json",
                "pack_type_id": str(self.fives.id),
                f"qty_{self.variant.id}": "2",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("שלישיות", response.json()["error"])

    def test_cart_add_accepts_threes(self):
        response = self.client.post(
            reverse("white_catalog:cart_add"),
            {
                "format": "json",
                "pack_type_id": str(self.threes.id),
                f"qty_{self.variant.id}": "2",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class MergePrintedTetraPagesTests(TestCase):
    def setUp(self):
        self.category = WhiteCategory.objects.create(
            name="חיתולי בד / טטרה",
            slug="baby_diapers",
        )
        self.keep = WhiteSubcategory.objects.create(
            name="מארז 3 חיתולי טטרה - מודפס",
            slug="muslin_baby_diapers",
            category=self.category,
            is_orderable=True,
        )

    def test_legacy_hebrew_slug_redirects_to_muslin_page(self):
        response = self.client.get(
            reverse(
                "white_catalog:subcategory_detail",
                kwargs={
                    "category_slug": "baby_diapers",
                    "subcategory_slug": "מארז-חיתולי-טטרה-מודפס-3",
                },
            )
        )
        self.assertEqual(response.status_code, 301)
        self.assertEqual(
            response.url,
            reverse(
                "white_catalog:subcategory_detail",
                kwargs={
                    "category_slug": "baby_diapers",
                    "subcategory_slug": "muslin_baby_diapers",
                },
            ),
        )

    def test_gallery_includes_product_and_print_images_without_duplicates(self):
        self.keep.image.save("main.jpg", ContentFile(b"main"), save=True)
        color = WhiteColor.objects.create(name="ינשופים כחול")
        variant = WhiteColorVariant.objects.create(product=self.keep, color=color)
        variant.image.save("print.jpg", ContentFile(b"print"), save=True)
        gallery = _product_gallery_images(self.keep)
        urls = [item["url"] for item in gallery]
        self.assertEqual(len(urls), 2)
        self.assertEqual(len(set(urls)), 2)
        self.assertTrue(any("main" in url for url in urls))
        self.assertTrue(any("print" in url for url in urls))

    def test_gallery_hides_same_photo_stored_as_different_files(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (80, 80), (200, 160, 140)).save(buf, "JPEG", quality=90)
        photo = buf.getvalue()
        extra = WhiteSubcategoryImage.objects.create(subcategory=self.keep, order=1)
        extra.image.save("gallery.jpg", ContentFile(photo), save=True)
        color = WhiteColor.objects.create(name="אוהלים וכוכבים ורוד")
        variant = WhiteColorVariant.objects.create(product=self.keep, color=color)
        variant.image.save("variant.jpg", ContentFile(photo), save=True)
        gallery = _product_gallery_images(self.keep)
        self.assertEqual(len(gallery), 1)

    def test_gallery_hides_reencoded_copy_of_the_same_photo(self):
        from PIL import Image

        src = Image.new("RGB", (120, 80), (40, 90, 140))
        src.paste((220, 180, 160), (20, 10, 70, 60))
        high = io.BytesIO()
        low = io.BytesIO()
        src.save(high, "JPEG", quality=92)
        src.resize((1400, 933)).save(low, "JPEG", quality=88)
        extra = WhiteSubcategoryImage.objects.create(subcategory=self.keep, order=1)
        extra.image.save("orig.jpg", ContentFile(high.getvalue()), save=True)
        color = WhiteColor.objects.create(name="סוסים וזיגזגים כחול")
        variant = WhiteColorVariant.objects.create(product=self.keep, color=color)
        variant.image.save("export.jpg", ContentFile(low.getvalue()), save=True)
        gallery = _product_gallery_images(self.keep)
        self.assertEqual(len(gallery), 1)


class ApplyPriceListTests(TestCase):
    def test_catalog_keeps_list_price(self):
        user = WhiteCatalogUser(
            company_name="א",
            contact_name="ב",
            contact_phone="1",
            username="c1",
            price_percent=Decimal("0.00"),
        )
        self.assertEqual(apply_price_list(Decimal("13.00"), user), Decimal("13.00"))

    def test_ten_percent_discount_and_bodysuit_tiers(self):
        user_10 = WhiteCatalogUser(
            company_name="א",
            contact_name="ב",
            contact_phone="1",
            username="d10",
            price_percent=Decimal("10.00"),
        )
        user_l = WhiteCatalogUser(
            company_name="א",
            contact_name="ב",
            contact_phone="1",
            username="l",
            price_percent=Decimal("7.69"),
        )
        self.assertEqual(apply_price_list(Decimal("13.00"), user_10), Decimal("11.7"))
        self.assertEqual(apply_price_list(Decimal("13.00"), user_l), Decimal("12.0"))

    def test_discount_rounds_to_one_decimal(self):
        user_15 = WhiteCatalogUser(
            company_name="א",
            contact_name="ב",
            contact_phone="1",
            username="d15",
            price_percent=Decimal("15.00"),
        )
        self.assertEqual(apply_price_list(Decimal("12.80"), user_15), Decimal("10.9"))
        self.assertEqual(apply_price_list(Decimal("13.60"), user_15), Decimal("11.6"))
        self.assertEqual(str(apply_price_list(Decimal("12.80"), user_15)), "10.9")
        self.assertEqual(str(apply_price_list(Decimal("13.60"), user_15)), "11.6")
        self.assertEqual(apply_price_list(Decimal("12.80"), None), Decimal("12.80"))

    def test_none_price_stays_none(self):
        self.assertIsNone(apply_price_list(None, None))

    def test_has_price_discount_filter(self):
        user_0 = WhiteCatalogUser(price_percent=Decimal("0.00"))
        user_10 = WhiteCatalogUser(price_percent=Decimal("10.00"))
        self.assertFalse(has_price_discount(None))
        self.assertFalse(has_price_discount(user_0))
        self.assertTrue(has_price_discount(user_10))


class CustomerPriceListTests(TestCase):
    def setUp(self):
        self.threes = WhitePackType.objects.create(name="שלישיות", quantity=3, is_active=True)
        self.product = WhiteSubcategory.objects.create(
            name="בגד גוף שרוול ארוך",
            slug="Baby_long_bodysuit_test",
            is_orderable=True,
            has_order_variants=True,
            unit_price=Decimal("13.00"),
        )
        fabric = WhiteFabricType.objects.create(name="פלנל")
        size, _created = WhiteSizeType.objects.get_or_create(name="0-3")
        self.variant = WhiteProductVariant.objects.create(
            product=self.product,
            fabric_type=fabric,
            size_type=size,
            unit_price=Decimal("13.00"),
            barcode="7297555020987",
        )
        self.variant.pack_types.set([self.threes])

    def _login(self, username, price_percent):
        user = WhiteCatalogUser.objects.create(
            company_name="בדיקה",
            contact_name="בודק",
            contact_phone="050",
            username=username,
            price_percent=price_percent,
        )
        user.set_password("pass")
        user.save()
        session = self.client.session
        session["white_catalog_user_id"] = user.id
        session["white_catalog_username"] = user.username
        session.save()
        return user

    def test_catalog_customer_sees_13_and_cart_pack_is_39(self):
        user = self._login("shop", Decimal("0.00"))
        url = reverse(
            "white_catalog:standalone_subcategory_detail",
            kwargs={"subcategory_slug": self.product.slug},
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        sizes = response.context["variants_data"][0]["sizes"]
        self.assertEqual(sizes[0]["unit_price"], "13.00")
        self.assertEqual(sizes[0]["list_unit_price"], "13.00")
        self.assertNotContains(response, "המחירים המוצגים הם אחרי ההנחה")
        self.assertNotContains(response, "יש לך")

        add = self.client.post(
            reverse("white_catalog:cart_add"),
            {
                "format": "json",
                "pack_type_id": str(self.threes.id),
                f"qty_{self.variant.id}": "1",
            },
        )
        self.assertEqual(add.status_code, 200)
        item = WhiteCartItem.objects.get(cart__user=user, variant=self.variant)
        self.assertEqual(item.price_at_add, Decimal("39.00"))

    def test_ten_percent_customer_sees_11_70_and_cart_pack_is_35_10(self):
        user = self._login("disc10", Decimal("10.00"))
        url = reverse(
            "white_catalog:standalone_subcategory_detail",
            kwargs={"subcategory_slug": self.product.slug},
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        sizes = response.context["variants_data"][0]["sizes"]
        self.assertEqual(sizes[0]["unit_price"], "11.7")
        self.assertEqual(sizes[0]["list_unit_price"], "13.00")
        self.assertContains(response, "יש לך 10% הנחה")
        self.assertContains(response, "המחירים המוצגים הם אחרי ההנחה")

        add = self.client.post(
            reverse("white_catalog:cart_add"),
            {
                "format": "json",
                "pack_type_id": str(self.threes.id),
                f"qty_{self.variant.id}": "2",
            },
        )
        self.assertEqual(add.status_code, 200)
        item = WhiteCartItem.objects.get(cart__user=user, variant=self.variant)
        self.assertEqual(item.price_at_add, Decimal("35.10"))
        self.assertEqual(item.quantity, 2)


class PerUserCatalogVisibilityTests(TestCase):
    def setUp(self):
        self.category = WhiteCategory.objects.create(name="ביגוד", slug="clothing")
        self.other_category = WhiteCategory.objects.create(name="מצעים", slug="bedding")
        self.hidden_product = WhiteSubcategory.objects.create(
            name="בגד גוף מוסתר",
            slug="hidden-bodysuit",
            category=self.category,
            is_orderable=True,
            unit_price=Decimal("13.00"),
        )
        self.visible_product = WhiteSubcategory.objects.create(
            name="בגד גוף גלוי",
            slug="visible-bodysuit",
            category=self.category,
            is_orderable=True,
            unit_price=Decimal("13.00"),
        )
        self.other_product = WhiteSubcategory.objects.create(
            name="סדין",
            slug="sheet",
            category=self.other_category,
            is_orderable=True,
            unit_price=Decimal("20.00"),
        )

    def _login(self, username="shop-hide"):
        user = WhiteCatalogUser.objects.create(
            company_name="חנות בדיקה",
            contact_name="בודק",
            contact_phone="050",
            username=username,
        )
        user.set_password("pass")
        user.save()
        session = self.client.session
        session["white_catalog_user_id"] = user.id
        session["white_catalog_username"] = user.username
        session.save()
        return user

    def _category_url(self, category):
        return reverse("white_catalog:category_detail", kwargs={"category_slug": category.slug})

    def _product_url(self, product):
        return reverse(
            "white_catalog:subcategory_detail",
            kwargs={
                "category_slug": product.category.slug,
                "subcategory_slug": product.slug,
            },
        )

    def test_guest_sees_full_catalog(self):
        home = self.client.get(reverse("white_catalog:home"))
        self.assertEqual(home.status_code, 200)
        self.assertContains(home, self.category.name)
        self.assertContains(home, self.other_category.name)

        category_page = self.client.get(self._category_url(self.category))
        self.assertEqual(category_page.status_code, 200)
        self.assertContains(category_page, self.hidden_product.name)
        self.assertContains(category_page, self.visible_product.name)
        self.assertEqual(self.client.get(self._product_url(self.hidden_product)).status_code, 200)

    def test_user_without_hides_sees_full_catalog(self):
        self._login()
        home = self.client.get(reverse("white_catalog:home"))
        self.assertEqual(home.status_code, 200)
        nav_ids = list(home.context["all_categories"].values_list("id", flat=True))
        self.assertIn(self.category.id, nav_ids)
        self.assertIn(self.other_category.id, nav_ids)
        self.assertEqual(self.client.get(self._category_url(self.category)).status_code, 200)
        self.assertEqual(self.client.get(self._product_url(self.visible_product)).status_code, 200)

    def test_hidden_category_is_gone_for_that_user(self):
        user = self._login()
        user.hidden_categories.add(self.category)

        home = self.client.get(reverse("white_catalog:home"))
        nav_ids = list(home.context["all_categories"].values_list("id", flat=True))
        self.assertNotIn(self.category.id, nav_ids)
        self.assertIn(self.other_category.id, nav_ids)
        self.assertEqual(self.client.get(self._category_url(self.category)).status_code, 404)
        self.assertEqual(self.client.get(self._product_url(self.visible_product)).status_code, 404)
        self.assertEqual(self.client.get(self._product_url(self.other_product)).status_code, 200)

    def test_hidden_product_is_gone_and_cannot_be_added_to_cart(self):
        user = self._login()
        user.hidden_products.add(self.hidden_product)

        category_page = self.client.get(self._category_url(self.category))
        self.assertEqual(category_page.status_code, 200)
        names = [product.name for product in category_page.context["subcategories"]]
        self.assertNotIn(self.hidden_product.name, names)
        self.assertIn(self.visible_product.name, names)
        self.assertEqual(self.client.get(self._product_url(self.hidden_product)).status_code, 404)
        self.assertEqual(self.client.get(self._product_url(self.visible_product)).status_code, 200)

        add = self.client.post(
            reverse("white_catalog:cart_add"),
            {
                "format": "json",
                "product_id": str(self.hidden_product.id),
                "simple_quantity": "1",
            },
        )
        self.assertEqual(add.status_code, 400)
        self.assertFalse(
            WhiteCartItem.objects.filter(cart__user=user, product=self.hidden_product).exists()
        )


class StoreImportExportTests(TestCase):
    def setUp(self):
        self.threes = WhitePackType.objects.create(name="שלישיות", quantity=3, is_active=True)
        self.user = WhiteCatalogUser.objects.create(
            company_name="Toyland",
            contact_name="איילת",
            contact_phone="050",
            username="toyland_test",
        )
        self.user.set_password("pass")
        self.user.save()
        session = self.client.session
        session["white_catalog_user_id"] = self.user.id
        session["white_catalog_username"] = self.user.username
        session.save()

        self.category = WhiteCategory.objects.create(name="לבנים", slug="basics-test")
        fabric = WhiteFabricType.objects.create(name="פלנל")
        size_a, _created = WhiteSizeType.objects.get_or_create(name="0-3")
        size_b, _created = WhiteSizeType.objects.get_or_create(name="3-6")
        self.product = WhiteSubcategory.objects.create(
            name="בגד גוף חורף",
            slug="winter-bodysuit",
            category=self.category,
            is_orderable=True,
            has_order_variants=True,
            unit_price=Decimal("13.00"),
            online_price=Decimal("29.90"),
            marketing_description="לבנים לחורף",
        )
        self.v1 = WhiteProductVariant.objects.create(
            product=self.product,
            fabric_type=fabric,
            size_type=size_a,
            unit_price=Decimal("13.00"),
            barcode="1001",
        )
        self.v2 = WhiteProductVariant.objects.create(
            product=self.product,
            fabric_type=fabric,
            size_type=size_b,
            unit_price=Decimal("13.00"),
            barcode="1002",
        )
        self.hidden = WhiteSubcategory.objects.create(
            name="מוצר מוסתר",
            slug="hidden-item",
            is_orderable=True,
            unit_price=Decimal("5.00"),
        )
        self.user.hidden_products.add(self.hidden)

    def _csv_rows(self, response):
        import csv
        from io import StringIO

        text = response.content.decode("utf-8-sig")
        return list(csv.DictReader(StringIO(text)))

    def test_store_csv_groups_sizes_under_one_handle(self):
        response = self.client.get(reverse("white_catalog:export_store_import"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response["Content-Type"])
        rows = self._csv_rows(response)
        variant_rows = [r for r in rows if r["Variant Barcode"]]
        self.assertEqual({r["Handle"] for r in variant_rows}, {"winter-bodysuit"})
        self.assertEqual({r["Variant Barcode"] for r in variant_rows}, {"1001", "1002"})
        self.assertEqual(variant_rows[0]["Option1 Name"], "מידה")
        self.assertEqual(variant_rows[0]["Option2 Name"], "בד")
        self.assertEqual(variant_rows[0]["Variant Price"], "29.90")
        self.assertEqual(variant_rows[0]["Cost per item"], "13.00")
        self.assertNotIn("hidden-item", {r["Handle"] for r in rows})

    def test_product_scope_csv_and_excel(self):
        extra = WhiteSubcategory.objects.create(
            name="מוצר נוסף",
            slug="other-item",
            is_orderable=True,
            unit_price=Decimal("8.00"),
        )
        csv_response = self.client.get(
            reverse("white_catalog:export_store_import"),
            {"product": "winter-bodysuit"},
        )
        self.assertEqual(csv_response.status_code, 200)
        handles = {r["Handle"] for r in self._csv_rows(csv_response)}
        self.assertEqual(handles, {"winter-bodysuit"})
        self.assertNotIn(extra.slug, handles)

        excel_response = self.client.get(
            reverse("white_catalog:export_products"),
            {"product": "winter-bodysuit"},
        )
        self.assertEqual(excel_response.status_code, 200)
        self.assertIn("winter-bodysuit", excel_response["Content-Disposition"])
        from openpyxl import load_workbook
        from io import BytesIO
        wb = load_workbook(BytesIO(excel_response.content))
        barcodes = [row[0].value for row in wb.active.iter_rows(min_row=2, max_col=1)]
        self.assertEqual(set(barcodes), {"1001", "1002"})

    def test_order_scope_csv_only_ordered_size(self):
        order = WhiteOrder.objects.create(
            user=self.user,
            order_number="ORD-TEST-1",
            total_amount=Decimal("39.00"),
        )
        WhiteOrderItem.objects.create(
            order=order,
            product=self.product,
            variant=self.v1,
            product_name=self.product.name,
            variant_name="פלנל",
            barcode="1001",
            size_name="0-3",
            pack_type_name="שלישיות",
            pack_quantity=3,
            quantity=1,
            unit_price=Decimal("39.00"),
        )
        response = self.client.get(
            reverse("white_catalog:export_store_import"),
            {"order": "ORD-TEST-1"},
        )
        self.assertEqual(response.status_code, 200)
        barcodes = {r["Variant Barcode"] for r in self._csv_rows(response) if r["Variant Barcode"]}
        self.assertEqual(barcodes, {"1001"})

    def test_unknown_product_export_is_404(self):
        response = self.client.get(
            reverse("white_catalog:export_store_import"),
            {"product": "does-not-exist"},
        )
        self.assertEqual(response.status_code, 404)

    def _attach_jpegs(self, product, count=2):
        from PIL import Image

        for index in range(count):
            buf = io.BytesIO()
            Image.new("RGB", (160, 100), (30 * index, 90, 150)).save(buf, "JPEG")
            buf.seek(0)
            content = ContentFile(buf.getvalue(), name=f"export-{index}.jpg")
            if index == 0:
                product.image.save(f"export-{index}.jpg", content, save=True)
            else:
                WhiteSubcategoryImage.objects.create(
                    subcategory=product,
                    image=content,
                    alt_text=f"gallery-{index}",
                )

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_catalog_excel_splits_images_into_columns(self):
        self._attach_jpegs(self.product, 2)
        response = self.client.get(
            reverse("white_catalog:export_products"),
            {"product": "winter-bodysuit"},
        )
        self.assertEqual(response.status_code, 200)
        from openpyxl import load_workbook
        from io import BytesIO
        wb = load_workbook(BytesIO(response.content))
        ws = wb.active
        headers = [cell.value for cell in ws[1]]
        self.assertIn("תמונה 1", headers)
        self.assertIn("תמונה 2", headers)
        self.assertNotIn("קישורי תמונות", headers)
        img1_col = headers.index("תמונה 1") + 1
        img2_col = headers.index("תמונה 2") + 1
        first = ws.cell(2, img1_col).value
        second = ws.cell(2, img2_col).value
        self.assertTrue(first)
        self.assertTrue(second)
        self.assertNotIn("\n", first)
        self.assertNotIn("\n", second)
        self.assertEqual(len(ws._images), 0)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_order_excel_splits_image_columns(self):
        self._attach_jpegs(self.product, 2)
        order = WhiteOrder.objects.create(
            user=self.user,
            order_number="ORD-TEST-IMG",
            total_amount=Decimal("39.00"),
        )
        WhiteOrderItem.objects.create(
            order=order,
            product=self.product,
            variant=self.v1,
            product_name=self.product.name,
            variant_name="פלנל",
            barcode="1001",
            size_name="0-3",
            pack_type_name="שלישיות",
            pack_quantity=3,
            quantity=1,
            unit_price=Decimal("39.00"),
        )
        WhiteOrderItem.objects.create(
            order=order,
            product=self.product,
            variant=self.v2,
            product_name=self.product.name,
            variant_name="פלנל",
            barcode="1002",
            size_name="3-6",
            pack_type_name="שלישיות",
            pack_quantity=3,
            quantity=1,
            unit_price=Decimal("39.00"),
        )
        response = self.client.get(
            reverse("white_catalog:export_order", args=["ORD-TEST-IMG"]),
        )
        self.assertEqual(response.status_code, 200)
        from openpyxl import load_workbook
        from io import BytesIO
        wb = load_workbook(BytesIO(response.content))
        ws = wb.active
        headers = [cell.value for cell in ws[1]]
        self.assertIn("תמונה 1", headers)
        self.assertNotIn("קישורי תמונות", headers)
        img1 = ws.cell(2, headers.index("תמונה 1") + 1).value
        self.assertTrue(img1)
        self.assertNotIn("\n", img1)
        self.assertEqual(len(ws._images), 0)


class CheckoutResetsCartTests(TestCase):
    def setUp(self):
        self.threes = WhitePackType.objects.create(name="שלישיות", quantity=3, is_active=True)
        self.user = WhiteCatalogUser.objects.create(
            company_name="בדיקה",
            contact_name="בודק",
            contact_phone="050",
            username="checkout-tester",
            pack_route=WhiteCatalogUser.ROUTE_THREES,
        )
        self.user.set_password("pass")
        self.user.save()
        session = self.client.session
        session["white_catalog_user_id"] = self.user.id
        session["white_catalog_username"] = self.user.username
        session.save()

        self.category = WhiteCategory.objects.create(name="ביגוד", slug="clothing-reset")
        self.product = WhiteSubcategory.objects.create(
            name="בגד גוף לחורף",
            slug="winter-bodysuit-reset",
            category=self.category,
            is_orderable=True,
            has_order_variants=True,
            unit_price=Decimal("13.00"),
        )
        fabric = WhiteFabricType.objects.create(name="פלנל-reset")
        size = WhiteSizeType.objects.create(name="0-3-reset")
        self.variant = WhiteProductVariant.objects.create(
            product=self.product,
            fabric_type=fabric,
            size_type=size,
            unit_price=Decimal("13.00"),
            barcode="2001",
        )
        self.variant.pack_types.set([self.threes])

    def _product_url(self):
        return reverse(
            "white_catalog:subcategory_detail",
            args=[self.category.slug, self.product.slug],
        )

    def _variants_data(self, response):
        match = re.search(
            r'<script id="variants-data" type="application/json">(.*?)</script>',
            response.content.decode(),
            re.S,
        )
        self.assertIsNotNone(match)
        return json.loads(match.group(1))

    def test_checkout_clears_product_quantities_and_rejects_stale_cart_add(self):
        add_response = self.client.post(
            reverse("white_catalog:cart_add"),
            {
                "format": "json",
                "pack_type_id": str(self.threes.id),
                f"qty_{self.variant.id}": "2",
            },
        )
        self.assertEqual(add_response.status_code, 200)
        self.assertTrue(add_response.json()["ok"])

        before = self._variants_data(self.client.get(self._product_url()))
        self.assertEqual(before[0]["sizes"][0]["cart_quantities"][str(self.threes.id)], 2)

        checkout = self.client.post(reverse("white_catalog:checkout"))
        self.assertEqual(checkout.status_code, 302)
        confirm = self.client.get(checkout.url)
        self.assertEqual(confirm.status_code, 200)
        self.assertContains(confirm, "window.__WHITE_CATALOG_RESET_CART = true")
        self.assertIn("white_catalog_cart_reset_at", checkout.cookies)
        self.assertTrue(WhiteOrder.objects.filter(user=self.user).exists())
        self.assertFalse(
            WhiteCart.objects.filter(user=self.user, status=WhiteCart.STATUS_ACTIVE).exists()
        )

        after = self._variants_data(self.client.get(self._product_url()))
        self.assertEqual(after[0]["sizes"][0]["cart_quantities"][str(self.threes.id)], 0)
        self.assertNotContains(self.client.get(checkout.url), "window.__WHITE_CATALOG_RESET_CART = true")

        stale = self.client.post(
            reverse("white_catalog:cart_add"),
            {
                "format": "json",
                "cart_generation": "0",
                "pack_type_id": str(self.threes.id),
                f"qty_{self.variant.id}": "4",
            },
        )
        self.assertEqual(stale.status_code, 200)
        self.assertTrue(stale.json().get("stale"))
        self.assertFalse(
            WhiteCartItem.objects.filter(
                cart__user=self.user,
                cart__status=WhiteCart.STATUS_ACTIVE,
            ).exists()
        )

    @patch("white_catalog.views.send_white_order_notification")
    def test_checkout_notifies_by_email(self, notify):
        add_response = self.client.post(
            reverse("white_catalog:cart_add"),
            {
                "format": "json",
                "pack_type_id": str(self.threes.id),
                f"qty_{self.variant.id}": "2",
            },
        )
        self.assertEqual(add_response.status_code, 200)

        checkout = self.client.post(
            reverse("white_catalog:checkout"),
            {"notes": "בבקשה לארוז בנפרד"},
        )
        self.assertEqual(checkout.status_code, 302)
        notify.assert_called_once()
        order = notify.call_args.args[0]
        self.assertEqual(order.user, self.user)
        self.assertEqual(order.notes, "בבקשה לארוז בנפרד")
        self.assertEqual(order.items.count(), 1)


class WhiteOrderNotificationTests(TestCase):
    def setUp(self):
        self.user = WhiteCatalogUser.objects.create(
            company_name="חנות הדוגמה",
            contact_name="דנה",
            contact_phone="0501234567",
            username="dana-shop",
        )
        self.user.set_password("pass")
        self.user.save()
        self.order = WhiteOrder.objects.create(
            user=self.user,
            status=WhiteOrder.STATUS_PENDING,
            notes="דחוף",
            total_amount=Decimal("78.00"),
        )
        WhiteOrderItem.objects.create(
            order=self.order,
            product_name="בגד גוף",
            variant_name="פלנל",
            barcode="2001",
            size_name="0-3",
            pack_type_name="שלישיות",
            pack_quantity=3,
            quantity=2,
            unit_price=Decimal("39.00"),
        )

    @override_settings(RESEND_API_KEY="", WHITE_ORDER_NOTIFY_EMAIL="orders@example.com")
    @patch("white_catalog.views.resend.Emails.send")
    def test_skips_when_resend_is_not_configured(self, send):
        send_white_order_notification(self.order)
        send.assert_not_called()

    @override_settings(RESEND_API_KEY="test-key", WHITE_ORDER_NOTIFY_EMAIL="orders@example.com")
    @patch("white_catalog.views.resend.Emails.send")
    def test_sends_order_summary_to_notify_inbox(self, send):
        send_white_order_notification(self.order)

        send.assert_called_once()
        payload = send.call_args.args[0]
        self.assertEqual(payload["to"], ["orders@example.com"])
        self.assertEqual(payload["subject"], f"הזמנה חדשה מקטלוג לבנים: {self.order.order_number}")
        self.assertIn("חנות הדוגמה", payload["text"])
        self.assertIn("דנה", payload["text"])
        self.assertIn("0501234567", payload["text"])
        self.assertIn("בגד גוף", payload["text"])
        self.assertIn("6 יח'", payload["text"])
        self.assertIn("78.00", payload["text"])
        self.assertIn("דחוף", payload["text"])

    @override_settings(RESEND_API_KEY="test-key", WHITE_ORDER_NOTIFY_EMAIL="orders@example.com")
    @patch("white_catalog.views.resend.Emails.send", side_effect=RuntimeError("resend down"))
    def test_email_failure_does_not_raise(self, send):
        send_white_order_notification(self.order)
        send.assert_called_once()


class WhiteOrderPrintTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user(
            username="staff",
            password="pass",
            is_staff=True,
            is_superuser=True,
        )
        self.user = WhiteCatalogUser.objects.create(
            company_name="רן לתינוק",
            contact_name="רן",
            contact_phone="0520000000",
            username="ran-baby",
        )
        self.order = WhiteOrder.objects.create(
            user=self.user,
            status=WhiteOrder.STATUS_PENDING,
            notes="לארוז בנפרד",
            admin_notes="הערה פנימית",
            total_amount=Decimal("1131.10"),
        )
        WhiteOrderItem.objects.create(
            order=self.order,
            product_name="בגד גוף",
            variant_name="אינטרלוק",
            color_name="לבן",
            barcode="7290001",
            size_name="0-3",
            pack_type_name="שלישיות",
            pack_quantity=3,
            quantity=2,
            unit_price=Decimal("39.00"),
        )

    def test_change_form_links_to_printable_order(self):
        self.client.force_login(self.admin)
        response = self.client.get(
            reverse("admin:white_catalog_whiteorder_change", args=[self.order.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "הדפסת הזמנה")
        self.assertContains(
            response,
            reverse("admin:white_catalog_whiteorder_print", args=[self.order.pk]),
        )

    def test_print_page_lists_customer_and_line_items(self):
        self.client.force_login(self.admin)
        response = self.client.get(
            reverse("admin:white_catalog_whiteorder_print", args=[self.order.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.order.order_number)
        self.assertContains(response, "רן לתינוק")
        self.assertContains(response, "0520000000")
        self.assertContains(response, "בגד גוף")
        self.assertContains(response, "7290001")
        self.assertContains(response, "לארוז בנפרד")
        self.assertContains(response, "1131.10")
        self.assertContains(response, "window.print()")
        self.assertNotContains(response, "הערה פנימית")

    def test_print_page_requires_staff(self):
        response = self.client.get(
            reverse("admin:white_catalog_whiteorder_print", args=[self.order.pk])
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)


class WhiteOrderAdminEditTests(TestCase):
    """Staff can fix a submitted order from the admin: quantities, deletions, new lines."""

    def setUp(self):
        self.admin = get_user_model().objects.create_user(
            username="staff-edit",
            password="pass",
            is_staff=True,
            is_superuser=True,
        )
        self.threes = WhitePackType.objects.create(name="מארז שלישיות", quantity=3, is_active=True)
        self.user = WhiteCatalogUser.objects.create(
            company_name="רון לתינוק",
            contact_name="רון",
            contact_phone="0520000000",
            username="ron-baby-edit",
            price_percent=Decimal("15.00"),
        )
        fabric = WhiteFabricType.objects.create(name="פלנל-עריכה")
        size_36, _ = WhiteSizeType.objects.get_or_create(name="3-6")
        size_2430, _ = WhiteSizeType.objects.get_or_create(name="24-30")
        self.pants = WhiteSubcategory.objects.create(
            name="מכנס פתוח (געטקס)",
            slug="open-pants-edit",
            is_orderable=True,
            has_order_variants=True,
            unit_price=Decimal("11.40"),
        )
        self.pants_36 = WhiteProductVariant.objects.create(
            product=self.pants, fabric_type=fabric, size_type=size_36, barcode="5001",
        )
        self.pants_2430 = WhiteProductVariant.objects.create(
            product=self.pants, fabric_type=fabric, size_type=size_2430, barcode="5002",
        )
        self.color = WhiteColor.objects.create(name="חום עתיק")
        self.sheet = WhiteSubcategory.objects.create(
            name="סדין עגלה",
            slug="stroller-sheet-edit",
            is_orderable=True,
            has_color_variants=True,
            unit_price=Decimal("14.20"),
        )
        self.sheet_color = WhiteColorVariant.objects.create(
            product=self.sheet, color=self.color, barcode="6001",
        )
        self.order = WhiteOrder.objects.create(
            user=self.user,
            status=WhiteOrder.STATUS_PENDING,
            total_amount=Decimal("87.30"),
        )
        self.line = WhiteOrderItem.objects.create(
            order=self.order,
            product=self.pants,
            variant=self.pants_36,
            product_name=self.pants.name,
            variant_name="פלנל 3-6",
            size_name="3-6",
            pack_type_name="מארז שלישיות",
            pack_quantity=3,
            quantity=3,
            unit_price=Decimal("29.10"),
        )
        self.client.force_login(self.admin)
        self.url = reverse("admin:white_catalog_whiteorder_change", args=[self.order.pk])

    def _post(self, rows):
        """rows: list of dicts for the items formset (existing first, then new)."""
        data = {
            "status": self.order.status,
            "notes": "",
            "admin_notes": "",
            "items-TOTAL_FORMS": str(len(rows)),
            "items-INITIAL_FORMS": str(sum(1 for r in rows if r.get("id"))),
            "items-MIN_NUM_FORMS": "0",
            "items-MAX_NUM_FORMS": "1000",
            "_continue": "1",
        }
        for i, row in enumerate(rows):
            for key, value in row.items():
                data[f"items-{i}-{key}"] = value
        return self.client.post(self.url, data)

    def _existing(self, **overrides):
        row = {
            "id": self.line.pk,
            "order": self.order.pk,
            "quantity": "3",
            "unit_price": "29.10",
        }
        row.update(overrides)
        return row

    def test_change_form_shows_editable_quantity_and_delete(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="items-0-quantity"')
        self.assertContains(response, 'name="items-0-DELETE"')
        self.assertContains(response, 'name="items-1-variant"')

    def test_quantity_change_recalculates_total(self):
        response = self._post([self._existing(quantity="5")])
        self.assertEqual(response.status_code, 302, response.content.decode()[:2000])
        self.line.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.line.quantity, 5)
        self.assertEqual(self.order.total_amount, Decimal("145.50"))

    def test_delete_line_and_add_variant_line_with_catalog_price(self):
        response = self._post([
            self._existing(DELETE="on"),
            {"variant": self.pants_2430.pk, "quantity": "2", "unit_price": ""},
        ])
        self.assertEqual(response.status_code, 302, response.content.decode()[:2000])
        items = list(self.order.items.all())
        self.assertEqual(len(items), 1)
        added = items[0]
        self.assertEqual(added.product_name, "מכנס פתוח (געטקס)")
        self.assertEqual(added.variant_name, "פלנל-עריכה 24-30")
        self.assertEqual(added.size_name, "24-30")
        self.assertEqual(added.barcode, "5002")
        self.assertEqual(added.pack_type_name, "מארז שלישיות")
        self.assertEqual(added.pack_quantity, 3)
        # 11.40 minus 15% = 9.7 per unit, x3 per pack = 29.10, like the cart.
        self.assertEqual(added.unit_price, Decimal("29.10"))
        self.order.refresh_from_db()
        self.assertEqual(self.order.total_amount, Decimal("58.20"))

    def test_add_color_line_uses_unit_pack_and_discount(self):
        response = self._post([
            self._existing(),
            {"color_variant": self.sheet_color.pk, "quantity": "3", "unit_price": ""},
        ])
        self.assertEqual(response.status_code, 302, response.content.decode()[:2000])
        added = self.order.items.exclude(pk=self.line.pk).get()
        self.assertEqual(added.product_name, "סדין עגלה")
        self.assertEqual(added.variant_name, "מניפת צבעים")
        self.assertEqual(added.color_name, "חום עתיק")
        self.assertEqual(added.size_name, "חום עתיק")
        self.assertEqual(added.pack_type_name, "יחידה")
        self.assertEqual(added.pack_quantity, 1)
        self.assertEqual(added.unit_price, Decimal("12.10"))
        self.order.refresh_from_db()
        self.assertEqual(self.order.total_amount, Decimal("87.30") + Decimal("36.30"))

    def test_typed_price_wins_over_catalog(self):
        response = self._post([
            self._existing(),
            {"variant": self.pants_2430.pk, "quantity": "1", "unit_price": "25"},
        ])
        self.assertEqual(response.status_code, 302)
        added = self.order.items.exclude(pk=self.line.pk).get()
        self.assertEqual(added.unit_price, Decimal("25"))

    def test_new_row_without_catalog_pick_is_rejected(self):
        response = self._post([
            self._existing(),
            {"quantity": "2", "unit_price": "10"},
        ])
        # Row has no variant/color so it is treated as untouched and ignored.
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.order.items.count(), 1)

    def test_zero_quantity_is_rejected(self):
        response = self._post([self._existing(quantity="0")])
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "כמות חייבת להיות לפחות 1")
        self.line.refresh_from_db()
        self.assertEqual(self.line.quantity, 3)


class ColorfulHomePlacementTests(TestCase):
    def test_colorful_products_sit_below_categories_and_have_no_category_page(self):
        clothing = WhiteCategory.objects.create(name="ביגוד", slug="clothing", order=1)
        colorful = WhiteCategory.objects.create(
            name="צבעוני",
            slug="colorful",
            order=100,
            show_products_on_homepage=True,
        )
        WhiteSubcategory.objects.create(
            name="סט פיג'מה",
            slug="pajama-set",
            category=colorful,
        )

        home = self.client.get(reverse("white_catalog:home"))
        self.assertEqual(home.status_code, 200)
        html = home.content.decode()
        self.assertLess(html.find("ביגוד"), html.find("pajama-set"))
        nav_ids = list(home.context["all_categories"].values_list("id", flat=True))
        self.assertIn(clothing.id, nav_ids)
        self.assertNotIn(colorful.id, nav_ids)
        slugs = [product.slug for product in home.context["bottom_subcategories"]]
        self.assertIn("pajama-set", slugs)

        category_page = self.client.get(
            reverse("white_catalog:category_detail", kwargs={"category_slug": colorful.slug})
        )
        self.assertRedirects(category_page, reverse("white_catalog:home"))

        product = self.client.get(
            reverse(
                "white_catalog:subcategory_detail",
                kwargs={"category_slug": colorful.slug, "subcategory_slug": "pajama-set"},
            )
        )
        self.assertEqual(product.status_code, 200)
        self.assertNotContains(product, "צבעוני")


class ColorSizePerVariantTests(TestCase):
    def setUp(self):
        self.category = WhiteCategory.objects.create(name="צבעוני בדיקה", slug="colorful-sizes", order=1)
        self.product = WhiteSubcategory.objects.create(
            category=self.category,
            name="סט פיג'מה",
            slug="pajama-sizes",
            is_orderable=True,
            has_color_variants=True,
            unit_price=Decimal("23.00"),
            simple_price_label="סט",
        )
        self.color = WhiteColor.objects.create(name="ורוד בדיקה", hex_color="#ffc0cb")
        self.s1, _created = WhiteSizeType.objects.get_or_create(name="18-24", defaults={"order": 1})
        self.s2 = WhiteSizeType.objects.create(name="12-18-בדיקה", order=2)
        self.row1 = WhiteColorVariant.objects.create(
            product=self.product,
            color=self.color,
            size=self.s1,
            barcode="111222333",
            unit_price=Decimal("23.00"),
            order=1,
        )
        self.row2 = WhiteColorVariant.objects.create(
            product=self.product,
            color=self.color,
            size=self.s2,
            unit_price=Decimal("23.00"),
            order=2,
        )
        self.user = WhiteCatalogUser.objects.create(
            company_name="חנות",
            contact_name="בדיקה",
            contact_phone="0500000000",
            username="size-shop",
            password_hash="x",
        )
        session = self.client.session
        session["white_catalog_user_id"] = self.user.id
        session["white_catalog_username"] = self.user.username
        session.save()

    def test_product_page_asks_for_one_quantity_covering_every_size(self):
        response = self.client.get(
            reverse(
                "white_catalog:subcategory_detail",
                kwargs={"category_slug": self.category.slug, "subcategory_slug": self.product.slug},
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "18-24")
        self.assertContains(response, "12-18-בדיקה")
        self.assertContains(response, f'name="color_set_qty_{self.color.id}"')
        self.assertNotContains(response, f'name="color_qty_{self.row1.id}"')
        self.assertContains(response, "111222333")
        self.assertContains(response, "הכמות זהה בכל המידות")
        self.assertContains(response, "אותה כמות נלקחת מכל מידה")
        self.assertContains(response, "לסט")

    def test_one_quantity_is_copied_onto_every_size(self):
        added = self.client.post(
            reverse("white_catalog:cart_add"),
            {
                "format": "json",
                "product_id": str(self.product.id),
                f"color_set_qty_{self.color.id}": "2",
            },
        )
        self.assertEqual(added.status_code, 200)
        self.assertEqual(added.json()["added"], 1)
        lines = list(WhiteCartItem.objects.filter(cart__user=self.user).order_by("color_variant__order"))
        self.assertEqual([line.quantity for line in lines], [2, 2])
        self.assertEqual(
            [line.color_variant.size.name for line in lines],
            ["18-24", "12-18-בדיקה"],
        )

        page = self.client.get(
            reverse(
                "white_catalog:subcategory_detail",
                kwargs={"category_slug": self.category.slug, "subcategory_slug": self.product.slug},
            )
        )
        self.assertContains(page, "2 מכל מידה = 4 סטים")
        cart_page = self.client.get(reverse("white_catalog:cart"))
        self.assertContains(cart_page, "2 מכל מידה = 4 סטים")

    def test_separate_size_quantities_stay_independent(self):
        self.product.sizes_share_quantity = False
        self.product.simple_price_label = "אוברול"
        self.product.save(update_fields=["sizes_share_quantity", "simple_price_label"])

        page = self.client.get(
            reverse(
                "white_catalog:subcategory_detail",
                kwargs={"category_slug": self.category.slug, "subcategory_slug": self.product.slug},
            )
        )
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        self.assertIn(f'name="color_qty_{self.row1.id}"', html)
        self.assertIn(f'name="color_qty_{self.row2.id}"', html)
        self.assertNotIn(f'name="color_set_qty_{self.color.id}"', html)
        self.assertIn("18-24", html)
        self.assertIn("12-18-בדיקה", html)
        self.assertIn("לאוברול", html)
        self.assertNotIn("הכמות זהה בכל המידות", html)
        self.assertNotIn("אותה כמות נלקחת מכל מידה", html)

        added = self.client.post(
            reverse("white_catalog:cart_add"),
            {
                "format": "json",
                "product_id": str(self.product.id),
                f"color_qty_{self.row1.id}": "4",
                f"color_qty_{self.row2.id}": "4",
            },
        )
        self.assertEqual(added.status_code, 200)
        self.assertEqual(added.json()["added"], 2)
        self.assertEqual(
            list(
                WhiteCartItem.objects.filter(cart__user=self.user)
                .order_by("color_variant__order")
                .values_list("quantity", flat=True)
            ),
            [4, 4],
        )

        ignored = self.client.post(
            reverse("white_catalog:cart_add"),
            {
                "format": "json",
                "product_id": str(self.product.id),
                f"color_set_qty_{self.color.id}": "3",
            },
        )
        self.assertEqual(ignored.status_code, 200)
        self.assertEqual(
            list(
                WhiteCartItem.objects.filter(cart__user=self.user)
                .order_by("color_variant__order")
                .values_list("quantity", flat=True)
            ),
            [4, 4],
        )

        cart_page = self.client.get(reverse("white_catalog:cart"))
        cart_html = cart_page.content.decode()
        self.assertGreaterEqual(cart_html.count("ורוד בדיקה · 18-24"), 2)
        self.assertGreaterEqual(cart_html.count("ורוד בדיקה · 12-18-בדיקה"), 2)
        self.assertNotIn("מכל מידה", cart_html)
        self.assertNotIn("הכמות זהה בכל המידות", cart_html)

        first = WhiteCartItem.objects.get(cart__user=self.user, color_variant=self.row1)
        updated = self.client.post(
            reverse("white_catalog:cart_update"),
            {
                "format": "json",
                "action": "update",
                "item_id": str(first.id),
                "color_variant_id": str(self.row1.id),
                "quantity": "9",
            },
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(
            list(
                WhiteCartItem.objects.filter(cart__user=self.user)
                .order_by("color_variant__order")
                .values_list("quantity", flat=True)
            ),
            [9, 4],
        )

        checkout = self.client.post(reverse("white_catalog:checkout"), {"notes": ""}, follow=True)
        self.assertEqual(checkout.status_code, 200)
        saved = list(
            WhiteOrderItem.objects.filter(order__user=self.user).order_by("color_variant__order")
        )
        self.assertEqual([row.quantity for row in saved], [9, 4])
        self.assertEqual(
            [row.size_name for row in saved],
            ["ורוד בדיקה · 18-24", "ורוד בדיקה · 12-18-בדיקה"],
        )
        confirm_html = checkout.content.decode()
        self.assertNotIn("מכל מידה", confirm_html)
        self.assertIn("ורוד בדיקה · 18-24", confirm_html)
        self.assertIn("ורוד בדיקה · 12-18-בדיקה", confirm_html)

    def test_migrated_romper_is_ordered_per_size_and_pajama_still_shares(self):
        romper = WhiteSubcategory.objects.get(slug="colorful_double_zip_romper")
        self.assertEqual(romper.simple_price_label, "אוברול")
        self.assertFalse(romper.sizes_share_quantity)
        self.assertEqual(romper.unit_price, Decimal("26.00"))
        self.assertNotIn("כמות אחת", romper.sizes or "")
        self.assertIn("כל מידה מוזמנת בנפרד", romper.sizes or "")

        pajama = (
            WhiteSubcategory.objects.filter(slug="pijama_set").first()
            or WhiteSubcategory.objects.filter(name="סט פיג'מה").first()
        )
        self.assertIsNotNone(pajama)
        self.assertTrue(pajama.sizes_share_quantity)
        self.assertEqual(pajama.simple_price_label, "סט")

    def test_each_size_is_its_own_cart_and_order_line(self):
        added = self.client.post(
            reverse("white_catalog:cart_add"),
            {
                "format": "json",
                f"color_qty_{self.row1.id}": "2",
                f"color_qty_{self.row2.id}": "3",
            },
        )
        self.assertEqual(added.status_code, 200)
        self.assertEqual(added.json()["added"], 2)
        self.assertEqual(WhiteCartItem.objects.filter(cart__user=self.user).count(), 2)
        item = WhiteCartItem.objects.select_related("color_variant__color", "color_variant__size").get(
            color_variant=self.row1
        )
        self.assertEqual(item.display_size_name, "18-24")
        self.assertEqual(item.display_color_and_size, "ורוד בדיקה · 18-24")

        checkout = self.client.post(reverse("white_catalog:checkout"), {"notes": ""})
        self.assertEqual(checkout.status_code, 302)
        saved = WhiteOrderItem.objects.get(order__user=self.user, color_variant=self.row1)
        self.assertEqual(saved.color_name, "ורוד בדיקה")
        self.assertEqual(saved.size_name, "ורוד בדיקה · 18-24")

    def test_a_color_without_a_size_stays_a_single_row(self):
        other = WhiteColor.objects.create(name="לבן בדיקה")
        WhiteColorVariant.objects.create(product=self.product, color=other, unit_price=Decimal("10"))
        with self.assertRaises(IntegrityError):
            WhiteColorVariant.objects.create(product=self.product, color=other)

    def test_split_keeps_the_color_price_and_the_barcode_on_the_first_size(self):
        import importlib.util
        from pathlib import Path

        from django.apps import apps

        migration_path = Path(__file__).resolve().parent / "migrations" / "0032_color_variant_size.py"
        spec = importlib.util.spec_from_file_location("color_variant_size_migration", migration_path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)

        product = WhiteSubcategory.objects.create(
            category=self.category,
            name="מניפה",
            slug="fan-split",
            is_orderable=True,
            has_color_variants=True,
        )
        color = WhiteColor.objects.create(name="כחול בדיקה")
        original = WhiteColorVariant.objects.create(
            product=product,
            color=color,
            barcode="999888777",
            unit_price=Decimal("23.00"),
        )
        WhiteSubcategoryPrice.objects.create(
            subcategory=product, size_name="24-30", price=Decimal("10"), order=1
        )
        WhiteSubcategoryPrice.objects.create(
            subcategory=product, size_name="30-36", price=Decimal("10"), order=2
        )
        migration.split_colors_into_sizes(apps, None)
        rows = list(
            WhiteColorVariant.objects.filter(product=product, color=color).select_related("size").order_by("order", "id")
        )
        self.assertEqual([row.size.name for row in rows], ["24-30", "30-36"])
        self.assertFalse(WhiteColorVariant.objects.filter(pk=original.pk).exists())
        self.assertEqual(rows[0].barcode, "999888777")
        self.assertIsNone(rows[1].barcode)
        self.assertEqual(rows[0].unit_price, Decimal("23.00"))
        self.assertEqual(rows[1].unit_price, Decimal("23.00"))


class ColorFilledOntoProductSizesTests(TestCase):
    def setUp(self):
        self.category = WhiteCategory.objects.create(name="צבעוני מילוי", slug="colorful-fill", order=1)
        self.product = WhiteSubcategory.objects.create(
            category=self.category,
            name="סט פיג'מה",
            slug="pajama-fill",
            is_orderable=True,
            has_color_variants=True,
            unit_price=Decimal("23.00"),
        )
        self.sizes = [
            WhiteSizeType.objects.get_or_create(name=name, defaults={"order": index})[0]
            for index, name in enumerate(("12-18", "18-24", "24-30"), start=1)
        ]
        for size in self.sizes:
            WhiteSubcategoryPrice.objects.create(
                subcategory=self.product,
                size_name=size.name,
                price=Decimal("23.00"),
                order=size.order,
            )
        self.existing = WhiteColor.objects.create(name="ורוד קיים")
        for size in self.sizes:
            WhiteColorVariant.objects.create(
                product=self.product,
                color=self.existing,
                size=size,
                unit_price=Decimal("23.00"),
                order=size.order,
            )

    def test_one_new_color_is_copied_onto_every_product_size(self):
        from white_catalog.models import fill_missing_color_sizes

        color = WhiteColor.objects.create(name="מנומר חום בדיקה")
        entered = WhiteColorVariant.objects.create(
            product=self.product,
            color=color,
            barcode="555666777",
            unit_price=Decimal("23.00"),
        )
        fill_missing_color_sizes(self.product, [color.id])
        rows = list(
            WhiteColorVariant.objects.filter(product=self.product, color=color)
            .select_related("size")
            .order_by("size__order")
        )
        self.assertEqual([row.size.name for row in rows], ["12-18", "18-24", "24-30"])
        self.assertEqual(rows[0].pk, entered.pk)
        self.assertEqual(rows[0].barcode, "555666777")
        self.assertIsNone(rows[1].barcode)
        self.assertIsNone(rows[2].barcode)
        self.assertEqual({row.unit_price for row in rows}, {Decimal("23.00")})

    def test_a_color_without_product_sizes_stays_one_row(self):
        from white_catalog.models import fill_missing_color_sizes

        plain = WhiteSubcategory.objects.create(
            category=self.category,
            name="מגבת",
            slug="plain-towel",
            is_orderable=True,
            has_color_variants=True,
        )
        color = WhiteColor.objects.create(name="לבן מילוי")
        WhiteColorVariant.objects.create(product=plain, color=color)
        fill_missing_color_sizes(plain, [color.id])
        self.assertEqual(WhiteColorVariant.objects.filter(product=plain, color=color).count(), 1)
        self.assertFalse(WhiteColorVariant.objects.filter(product=plain, color=color, size__isnull=False).exists())

    def test_editing_an_existing_size_does_not_ask_to_fill_again(self):
        from white_catalog.admin import colors_to_expand

        class FakeForm:
            def __init__(self, color, size, pk=None, delete=False):
                self.cleaned_data = {"color": color, "size": size, "DELETE": delete}
                self.instance = type("Instance", (), {"pk": pk})()

        existing = FakeForm(self.existing, self.sizes[0], pk=10)
        removed = FakeForm(self.existing, self.sizes[2], pk=12, delete=True)
        fresh = WhiteColor.objects.create(name="תכלת מילוי")
        added = FakeForm(fresh, None, pk=None)
        self.assertEqual(colors_to_expand([existing, removed, added]), [fresh.id])


class ColorAutocompleteSwatchTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username="swatch-admin",
            email="swatch@example.com",
            password="secret",
        )
        self.client.force_login(self.admin)

    def test_color_search_returns_the_swatch_and_the_short_name(self):
        from django.core.files.base import ContentFile

        photo = WhiteColor.objects.create(name="מנומר תפריט", notes="בד אינטרלוק אריה מנומר")
        photo.swatch_image.save("swatch.gif", ContentFile(
            b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
            b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
        ), save=True)
        plain = WhiteColor.objects.create(name="אפור תפריט", notes="הערה ארוכה", hex_color="#dedede")
        WhiteSizeType.objects.create(name="12-18-תפריט")

        response = self.client.get(
            reverse("admin:autocomplete"),
            {
                "term": "תפריט",
                "app_label": "white_catalog",
                "model_name": "whitecolorvariant",
                "field_name": "color",
            },
        )
        self.assertEqual(response.status_code, 200)
        by_id = {row["id"]: row for row in response.json()["results"]}
        self.assertEqual(by_id[str(photo.pk)]["text"], "מנומר תפריט")
        self.assertNotIn("אינטרלוק", by_id[str(photo.pk)]["text"])
        self.assertIn("swatch.gif", by_id[str(photo.pk)]["swatch"])
        self.assertEqual(by_id[str(plain.pk)]["text"], "אפור תפריט")
        self.assertEqual(by_id[str(plain.pk)]["hex"], "#dedede")
        self.assertNotIn("swatch", by_id[str(plain.pk)])

        sizes = self.client.get(
            reverse("admin:autocomplete"),
            {
                "term": "12-18-תפריט",
                "app_label": "white_catalog",
                "model_name": "whitecolorvariant",
                "field_name": "size",
            },
        )
        self.assertEqual(sizes.status_code, 200)
        size_row = sizes.json()["results"][0]
        self.assertEqual(size_row["text"], "12-18-תפריט")
        self.assertNotIn("swatch", size_row)


class _FakeRivhitClient:
    """Stands in for RivhitOnlineClient: records Document.New payloads."""

    def __init__(self):
        self.payloads = []

    def document_type_list(self):
        return [{"document_type": 1, "document_name": "חשבונית מס"}, {"document_type": 6, "document_name": "הצעת מחיר"}]

    def customer_list(self):
        return [
            {"customer_id": 67, "last_name": "רון לתינוק-ראשון לציון", "first_name": "רמי", "phone": "0505779115", "city": "רמלה"},
            {"customer_id": 3794, "last_name": "רון לתינוק באר שבע", "first_name": "יוגב", "phone": "0532553199", "city": "באר שבע"},
            {"customer_id": 9, "last_name": "חנות אחרת", "first_name": "", "phone": "0500000000", "city": "חיפה"},
        ]

    def item_list(self):
        return [{"item_id": 2627, "item_name": "רגליות פלנל (3-6)", "barcode": "5001"}]

    def document_new(self, payload):
        self.payloads.append(payload)
        return {"document_number": 1234, "document_identity": "abc", "document_link": "https://rivhit.example/q/1234.pdf"}


@override_settings(RIVHIT_API_TOKEN="test-token", RIVHIT_QUOTE_DOCUMENT_TYPE="", CACHES={
    "default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"},
})
class WhiteOrderRivhitQuoteTests(TestCase):
    """Export a website order to a Rivhit quote from the order admin page."""

    def setUp(self):
        from .models import WhiteQuote  # noqa: F401 — ensures the model is registered

        self.admin = get_user_model().objects.create_user(
            username="staff-quote", password="pass", is_staff=True, is_superuser=True,
        )
        self.user = WhiteCatalogUser.objects.create(
            company_name="רון לתינוק",
            contact_name="רון",
            contact_phone="053-2553199",
            username="ron-baby-quote",
            price_percent=Decimal("15.00"),
        )
        self.order = WhiteOrder.objects.create(
            user=self.user, status=WhiteOrder.STATUS_PENDING, total_amount=Decimal("123.60"),
        )
        self.leggings = WhiteOrderItem.objects.create(
            order=self.order,
            product_name="רגליות לתינוק",
            variant_name="פלנל 3-6",
            size_name="3-6",
            barcode="5001",
            pack_type_name="מארז שלישיות",
            pack_quantity=3,
            quantity=3,
            unit_price=Decimal("29.10"),
        )
        self.sheet = WhiteOrderItem.objects.create(
            order=self.order,
            product_name="סדין עגלה",
            variant_name="מניפת צבעים",
            color_name="חום עתיק",
            size_name="חום עתיק",
            barcode="6001",
            pack_type_name="יחידה",
            pack_quantity=1,
            quantity=3,
            unit_price=Decimal("12.10"),
        )
        self.client.force_login(self.admin)
        self.url = reverse("admin:white_catalog_whiteorder_quote", args=[self.order.pk])
        self.fake = _FakeRivhitClient()
        patcher = patch("white_catalog.admin.get_rivhit_client", return_value=self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_order_page_links_to_quote(self):
        resp = self.client.get(reverse("admin:white_catalog_whiteorder_change", args=[self.order.pk]))
        self.assertContains(resp, self.url)
        self.assertContains(resp, "הצעת מחיר בריווחית")

    def test_quote_page_suggests_matching_customers_and_lines(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        choices = resp.context["customer_choices"]
        self.assertEqual([c["id"] for c in choices], [3794, 67])  # phone match first, then name
        self.assertContains(resp, "רגליות לתינוק")
        self.assertContains(resp, 'name="qty_%d"' % self.leggings.pk)
        self.assertEqual(resp.context["quote_amount_total"], Decimal("123.60"))

    def test_post_creates_quote_and_remembers_customer(self):
        resp = self.client.post(self.url, {
            "customer_id": "67",
            f"qty_{self.leggings.pk}": "2",
            f"qty_{self.sheet.pk}": "0",
        })
        self.assertRedirects(resp, reverse("admin:white_catalog_whiteorder_change", args=[self.order.pk]))
        self.assertEqual(len(self.fake.payloads), 1)
        payload = self.fake.payloads[0]
        self.assertEqual(payload["document_type"], 6)
        self.assertEqual(payload["customer_id"], 67)
        self.assertFalse(payload["price_include_vat"])
        self.assertTrue(payload["no_update_inventory"])
        self.assertEqual(payload["order"], self.order.order_number.replace("ORD-", ""))
        self.assertEqual(len(payload["items"]), 1)
        line = payload["items"][0]
        self.assertEqual(line["item_id"], 2627)  # barcode matched to the Rivhit item
        self.assertEqual(line["quantity"], 2.0)
        self.assertEqual(line["price_nis"], 29.10)
        self.assertIn("רגליות לתינוק", line["description"])
        self.assertIn("3-6", line["description"])
        self.assertIn("מארז שלישיות (3 יח')", line["description"])

        quote = self.order.quotes.get()
        self.assertEqual(quote.rivhit_document_number, "1234")
        self.assertEqual(quote.rivhit_customer_id, 67)
        self.assertEqual(quote.rivhit_document_link, "https://rivhit.example/q/1234.pdf")
        self.assertEqual(quote.lines[0]["quote_quantity"], 2)
        self.user.refresh_from_db()
        self.assertEqual(self.user.rivhit_customer_id, 67)

        # The order itself is untouched.
        self.leggings.refresh_from_db()
        self.assertEqual(self.leggings.quantity, 3)
        self.order.refresh_from_db()
        self.assertEqual(self.order.total_amount, Decimal("123.60"))

        # Next visit preselects the remembered customer and lists the quote.
        resp = self.client.get(self.url)
        self.assertEqual(resp.context["selected_customer"], 67)
        self.assertContains(resp, "הצעה 1234")

    def test_unmatched_barcode_is_sent_as_free_text(self):
        self.client.post(self.url, {
            "customer_id": "67",
            f"qty_{self.leggings.pk}": "0",
            f"qty_{self.sheet.pk}": "3",
        })
        line = self.fake.payloads[0]["items"][0]
        self.assertEqual(line["item_id"], 0)
        self.assertEqual(line["description"], "סדין עגלה | חום עתיק")

    def test_requires_customer_and_a_positive_line(self):
        resp = self.client.post(self.url, {
            "customer_id": "",
            f"qty_{self.leggings.pk}": "1",
            f"qty_{self.sheet.pk}": "0",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "צריך לבחור לקוח בריווחית")
        resp = self.client.post(self.url, {
            "customer_id": "67",
            f"qty_{self.leggings.pk}": "0",
            f"qty_{self.sheet.pk}": "0",
        })
        self.assertContains(resp, "לפחות שורה אחת")
        self.assertEqual(self.fake.payloads, [])
        self.assertFalse(self.order.quotes.exists())

    def test_rivhit_error_is_shown_not_saved(self):
        from .rivhit import RivhitApiError

        def boom(payload):
            raise RivhitApiError("לקוח לא קיים (קוד 7)", error_code=7)

        self.fake.document_new = boom
        resp = self.client.post(self.url, {
            "customer_id": "67",
            f"qty_{self.leggings.pk}": "1",
            f"qty_{self.sheet.pk}": "0",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "לקוח לא קיים")
        self.assertFalse(self.order.quotes.exists())

    @override_settings(RIVHIT_API_TOKEN="")
    def test_missing_token_disables_form(self):
        with patch.dict("os.environ", {"RIVHIT_API_TOKEN": ""}):
            resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "RIVHIT_API_TOKEN")
        self.assertContains(resp, "disabled")


class _FakeGitHubResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._raw


class _FakeGitHub:
    """Stands in for the GitHub Contents API of carton-lookup/orders.json."""

    def __init__(self, data=None, raw=None):
        if raw is None and data is not None:
            raw = json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
        self.raw = raw
        self.sha = "sha-0" if raw is not None else None
        self.gets = 0
        self.puts = []
        self.tokens = set()
        self.conflicts = 0  # reject this many writes first, as if someone else wrote in between

    def data(self):
        return json.loads(self.raw.decode("utf-8"))

    def _error(self, req, code, message):
        body = io.BytesIO(json.dumps({"message": message}).encode("utf-8"))
        return urllib.error.HTTPError(req.full_url, code, message, {}, body)

    def urlopen(self, req, timeout=None):
        self.tokens.add(req.get_header("Authorization"))
        if req.get_method() == "PUT":
            body = json.loads(req.data.decode("utf-8"))
            if self.conflicts:
                self.conflicts -= 1
                raise self._error(req, 409, "is at a different sha")
            if body.get("sha") != self.sha:
                raise self._error(req, 422, "sha wasn't supplied")
            self.raw = base64.b64decode(body["content"])
            self.puts.append(body)
            self.sha = f"sha-{len(self.puts)}"
            return _FakeGitHubResponse({"content": {"sha": self.sha}})
        self.gets += 1
        if self.raw is None:
            raise self._error(req, 404, "Not Found")
        return _FakeGitHubResponse({"content": base64.b64encode(self.raw).decode("ascii"), "sha": self.sha})


@override_settings(CARTON_LOOKUP_GITHUB_TOKEN="gh-test-token")
class WhiteOrderSendToFactoryTests(TestCase):
    """Send a website order to the factory's order list (FactorySync + carton-lookup phone page)."""

    def setUp(self):
        self.admin = get_user_model().objects.create_user(
            username="staff-factory", password="pass", is_staff=True, is_superuser=True,
        )
        self.user = WhiteCatalogUser.objects.create(
            company_name="טוילנד",
            contact_name="דנה",
            contact_phone="050-1234567",
            username="toyland-factory",
        )
        self.order = WhiteOrder.objects.create(
            user=self.user, status=WhiteOrder.STATUS_PENDING, total_amount=Decimal("300.00"),
            notes="לספק עד סוף החודש",
        )
        self.bodysuit = WhiteOrderItem.objects.create(
            order=self.order,
            product_name="בגד גוף שרוול ארוך",
            variant_name="פלנל 3-6",
            size_name="3-6",
            barcode="5001",
            pack_type_name="מארז שלישיות",
            pack_quantity=3,
            quantity=4,
            unit_price=Decimal("29.10"),
        )
        self.vest = WhiteOrderItem.objects.create(
            order=self.order,
            product_name="בגד גוף גופייה",
            variant_name="טריקו ג'רזי 12-18",
            size_name="12-18",
            barcode="5002",
            pack_type_name="מארז חמישיות",
            pack_quantity=5,
            quantity=2,
            unit_price=Decimal("40.00"),
        )
        self.sheet = WhiteOrderItem.objects.create(
            order=self.order,
            product_name="סדין עגלה",
            variant_name="מניפת צבעים",
            color_name="חום עתיק",
            size_name="חום עתיק",
            barcode="6001",
            pack_type_name="יחידה",
            pack_quantity=1,
            quantity=6,
            unit_price=Decimal("12.10"),
        )
        self.packed_order = {
            "id": 4,
            "order_number": "ORD-0001",
            "customer": "קניון עפולה",
            "date": "2026-11-09",
            "items": [{
                "product": "גטקס", "size": "6-12", "fabric_type": "פלנל", "fabric_color": "לבן",
                "quantity": 30, "packaging": "יחידים", "total_units": 30, "done": True, "sack": "4",
            }],
            "total_items": 1,
            "status": "פתוח",
            "notes": "",
            "created_at": "2026-11-09 10:19:33",
            "updated_at": "2026-11-09 13:38:28",
        }
        self.customers = [{"id": 3, "name": "קניון עפולה", "phone": "0505322893"}]
        self.github = _FakeGitHub({
            "updated": "2026-11-09 13:38:29",
            "customers": self.customers,
            "orders": [self.packed_order],
        })
        patcher = patch("white_catalog.factory_orders.urllib.request.urlopen", side_effect=self.github.urlopen)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client.force_login(self.admin)
        self.url = reverse("admin:white_catalog_whiteorder_send_to_factory", args=[self.order.pk])
        self.change_url = reverse("admin:white_catalog_whiteorder_change", args=[self.order.pk])

    def _sent(self):
        return next(o for o in self.github.data()["orders"] if o["order_number"] == self.order.order_number)

    @override_settings(WHITE_CATALOG_API_TOKEN="desk-token")
    def test_order_lines_api_returns_customer_prices_per_unit(self):
        url = reverse("white_catalog:api_order_lines", args=[self.order.order_number])
        self.assertEqual(self.client.get(url).status_code, 403)
        resp = self.client.get(url, HTTP_X_API_TOKEN="desk-token")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["order_number"], self.order.order_number)
        self.assertEqual(data["customer"], "טוילנד")
        lines = {(l["product"], l["size"]): l for l in data["lines"]}
        bodysuit = lines[("בגד גוף ש.א", "3-6")]
        self.assertEqual(bodysuit["fabric_type"], "פלנל")
        self.assertEqual(bodysuit["total_units"], 12)
        self.assertEqual(bodysuit["unit_price"], "9.70")  # 29.10 for a pack of 3
        self.assertEqual(bodysuit["pack_price"], "29.10")
        self.assertEqual(bodysuit["line_total"], "116.40")
        self.assertEqual(bodysuit["barcode"], "5001")
        sheet = lines[("סדין עגלה", "")]
        self.assertEqual(sheet["fabric_color"], "חום עתיק")
        self.assertEqual(sheet["unit_price"], "12.10")

    @override_settings(WHITE_CATALOG_API_TOKEN="desk-token")
    def test_order_lines_api_unknown_order(self):
        url = reverse("white_catalog:api_order_lines", args=["ORD-00000000-99999"])
        self.assertEqual(self.client.get(url, HTTP_X_API_TOKEN="desk-token").status_code, 404)

    def test_order_page_links_to_send_page(self):
        resp = self.client.get(self.change_url)
        self.assertContains(resp, f'<form method="post" action="{self.url}"')
        self.assertContains(resp, "שלח להזמנות")

    def test_preview_shows_factory_lines_without_writing(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "בגד גוף ש.א")
        self.assertContains(resp, "באתר: בגד גוף שרוול ארוך")
        self.assertContains(resp, "שלישיות")
        self.assertContains(resp, "חמישיות")
        self.assertContains(resp, "לספק עד סוף החודש")
        self.assertEqual(resp.context["total_units"], 12 + 10 + 6)
        self.assertTrue(resp.context["can_send"])
        self.assertFalse(resp.context["is_replace"])
        self.assertEqual(self.github.puts, [])

    def test_post_adds_order_and_keeps_the_rest_of_the_file(self):
        resp = self.client.post(self.url)
        self.assertRedirects(resp, self.change_url, fetch_redirect_response=False)
        self.assertEqual(len(self.github.puts), 1)
        self.assertEqual(self.github.tokens, {"Bearer gh-test-token"})
        self.assertEqual(self.github.puts[0]["branch"], "main")

        data = self.github.data()
        self.assertEqual(data["customers"], self.customers)
        self.assertEqual([o["id"] for o in data["orders"]], [4, 5])
        self.assertEqual(data["orders"][0], self.packed_order)  # other orders are written back untouched

        sent = data["orders"][1]
        self.assertEqual(sent["order_number"], self.order.order_number)
        self.assertEqual(sent["customer"], "טוילנד")
        self.assertEqual(sent["status"], "פתוח")
        self.assertEqual(sent["notes"], "לספק עד סוף החודש")
        self.assertEqual(sent["total_items"], 3)
        self.assertRegex(sent["updated_at"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
        self.assertEqual(sent["created_at"], sent["updated_at"])
        self.assertEqual(data["updated"], sent["updated_at"])
        self.assertNotIn("rivhit_quote", sent)
        self.assertEqual(sent["items"], [
            {
                "product": "בגד גוף ש.א", "size": "3-6", "fabric_type": "פלנל", "fabric_color": "לבן",
                "quantity": 4, "packaging": "שלישיות", "total_units": 12, "done": False, "sack": "",
            },
            {
                "product": "בגד גוף גופייה", "size": "12-18", "fabric_type": "טריקו", "fabric_color": "לבן",
                "quantity": 2, "packaging": "חמישיות", "total_units": 10, "done": False, "sack": "",
            },
            {
                "product": "סדין עגלה", "size": "", "fabric_type": "", "fabric_color": "חום עתיק",
                "quantity": 6, "packaging": "יחידים", "total_units": 6, "done": False, "sack": "",
            },
        ])

        # The success message links to the order on the phone page.
        resp = self.client.get(self.change_url)
        self.assertContains(resp, "orders.html?o=5")

    def test_creates_the_file_when_it_does_not_exist_yet(self):
        self.github.raw, self.github.sha = None, None
        self.client.post(self.url)
        data = self.github.data()
        self.assertEqual([o["id"] for o in data["orders"]], [1])
        self.assertEqual(data["customers"], [])

    def test_color_line_with_size_and_unusual_pack(self):
        self.sheet.size_name = "חום עתיק · 66x128"
        self.sheet.save()
        self.bodysuit.pack_quantity = 6
        self.bodysuit.pack_type_name = "מארז שישיות"
        self.bodysuit.save()
        self.client.post(self.url)
        lines = self._sent()["items"]
        self.assertEqual(lines[2]["size"], "66x128")
        self.assertEqual(lines[2]["fabric_color"], "חום עתיק")
        # The factory only counts packs of 5, 3 and 1: 4 packs of 6 become 24 singles.
        self.assertEqual((lines[0]["packaging"], lines[0]["quantity"], lines[0]["total_units"]), ("יחידים", 24, 24))

    def test_latest_rivhit_quote_travels_with_the_order(self):
        from .models import WhiteQuote

        WhiteQuote.objects.create(
            order=self.order, rivhit_customer_id=67, rivhit_document_type=6,
            rivhit_document_number="1234", rivhit_document_link="https://rivhit.example/q/1234.pdf",
        )
        self.client.post(self.url)
        quote = self._sent()["rivhit_quote"]
        self.assertEqual(quote["document_number"], 1234)
        self.assertEqual(quote["document_type"], 6)
        self.assertEqual(quote["document_link"], "https://rivhit.example/q/1234.pdf")

    def test_resend_replaces_an_order_nobody_started_packing(self):
        self.client.post(self.url)
        first = self._sent()
        self.bodysuit.quantity = 9
        self.bodysuit.save()
        self.sheet.delete()

        resp = self.client.get(self.url)
        self.assertTrue(resp.context["is_replace"])
        self.assertContains(resp, "עדכן בהזמנות")

        self.client.post(self.url)
        data = self.github.data()
        self.assertEqual([o["id"] for o in data["orders"]], [4, 5])
        second = data["orders"][1]
        self.assertEqual(second["created_at"], first["created_at"])
        self.assertEqual(len(second["items"]), 2)
        self.assertEqual(second["items"][0]["quantity"], 9)
        self.assertEqual(second["items"][0]["total_units"], 27)

    def test_resend_is_blocked_once_packing_started(self):
        self.client.post(self.url)
        data = self.github.data()
        data["orders"][1]["items"][0]["done"] = True
        data["orders"][1]["items"][0]["sack"] = "2"
        self.github.raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.bodysuit.quantity = 9
        self.bodysuit.save()

        resp = self.client.get(self.url)
        self.assertTrue(resp.context["is_blocked"])
        self.assertFalse(resp.context["can_send"])

        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "כבר בהכנה")
        self.assertEqual(len(self.github.puts), 1)  # only the first send was written
        kept = self._sent()["items"][0]
        self.assertEqual((kept["quantity"], kept["done"], kept["sack"]), (4, True, "2"))

    def test_write_conflict_is_retried_on_fresh_data(self):
        self.github.conflicts = 1
        resp = self.client.post(self.url)
        self.assertRedirects(resp, self.change_url)
        self.assertEqual(len(self.github.puts), 1)
        self.assertEqual([o["id"] for o in self.github.data()["orders"]], [4, 5])

    def test_repeated_conflicts_are_reported_not_written(self):
        self.github.conflicts = 5
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "נסו שוב")
        self.assertEqual(self.github.puts, [])

    def test_unreadable_file_is_never_overwritten(self):
        self.github.raw = b"{not json"
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "אינו JSON תקין")
        self.assertEqual(self.github.puts, [])
        self.assertEqual(self.github.raw, b"{not json")

    @override_settings(CARTON_LOOKUP_GITHUB_TOKEN="")
    def test_missing_token_disables_sending(self):
        with patch.dict("os.environ", {"CARTON_LOOKUP_GITHUB_TOKEN": ""}):
            resp = self.client.get(self.url)
            self.assertContains(resp, "CARTON_LOOKUP_GITHUB_TOKEN")
            self.assertContains(resp, "disabled")
            self.assertContains(resp, "בגד גוף ש.א")  # the preview still works
            self.client.post(self.url)
        self.assertEqual(self.github.gets, 0)
        self.assertEqual(self.github.puts, [])

    def test_non_staff_cannot_send(self):
        self.client.logout()
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.github.puts, [])

    def test_timestamps_are_israel_local_time(self):
        from . import factory_orders

        utc_now = datetime(2026, 11, 16, 6, 41, 5, tzinfo=dt_timezone.utc)
        with patch("white_catalog.factory_orders.timezone.now", return_value=utc_now):
            self.assertEqual(factory_orders.now_str(), "2026-11-16 08:41:05")
        summer = datetime(2026, 7, 1, 21, 30, 0, tzinfo=dt_timezone.utc)
        with patch("white_catalog.factory_orders.timezone.now", return_value=summer):
            self.assertEqual(factory_orders.now_str(), "2026-07-02 00:30:00")


