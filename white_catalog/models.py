from decimal import Decimal, ROUND_HALF_UP

from django.core.validators import FileExtensionValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.text import slugify
from django.contrib.auth.hashers import make_password, check_password
from tinymce.models import HTMLField

_TWO_PLACES = Decimal("0.01")
_ONE_PLACE = Decimal("0.1")
_HUNDRED = Decimal("100")


def apply_price_list(unit_price, user):
	"""Return unit_price after the customer's discount percent.

	0 is the stored wholesale price. Missing user or percent leaves the
	price unchanged (still quantized to 2 decimal places). A discount
	rounds the result to one decimal place (nearest 10 agorot).
	"""
	if unit_price is None:
		return None
	price = unit_price if isinstance(unit_price, Decimal) else Decimal(str(unit_price))
	discount = getattr(user, "price_percent", None) if user is not None else None
	if discount is not None and discount != 0:
		price = price * (_HUNDRED - discount) / _HUNDRED
		return price.quantize(_ONE_PLACE, rounding=ROUND_HALF_UP)
	return price.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


class WhiteCategory(models.Model):
	"""Category model for white catalog."""
	name = models.CharField("שם קטגוריה", max_length=200)
	description = models.TextField("תיאור", blank=True)
	image = models.ImageField("תמונה", upload_to="white_catalog/categories/", blank=True, null=True)
	order = models.PositiveIntegerField("סדר תצוגה", default=0, help_text="מספר קטן = קודם")
	show_products_on_homepage = models.BooleanField(
		"הצג מוצרים בדף הבית",
		default=False,
		help_text="אם מסומן, בדף הבית יוצגו המוצרים של הקטגוריה במקום כרטיס הקטגוריה עצמה",
	)
	slug = models.SlugField("Slug", max_length=200, unique=True, blank=True, help_text="יוצר אוטומטית מהשם")
	created = models.DateTimeField(auto_now_add=True)
	updated = models.DateTimeField(auto_now=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("order", "name")
		verbose_name = "קטגוריה לבנה"
		verbose_name_plural = "קטגוריות לבנות"

	def __str__(self):
		return self.name

	def save(self, *args, **kwargs):
		if not self.slug:
			self.slug = slugify(self.name, allow_unicode=True)
		super().save(*args, **kwargs)


class WhiteSubcategory(models.Model):
	"""Subcategory model - belongs to a WhiteCategory."""
	is_orderable = models.BooleanField(
		"זמין להזמנה",
		default=False,
		help_text="האם מוצר זה זמין להזמנה בקטלוג הלבן"
	)
	has_order_variants = models.BooleanField(
		"יש לו גרסאות + מארזים",
		default=False,
		help_text="סמן אם המוצר מוזמן דרך גרסאות, מידות וסוגי מארזים"
	)
	has_color_variants = models.BooleanField(
		"הזמנה לפי מניפת צבעים",
		default=False,
		help_text="סמן אם המוצר מוזמן דרך מניפת צבעים (לכל צבע ברקוד משלו). לא לשלב עם גרסאות + מארזים"
	)
	sizes_share_quantity = models.BooleanField(
		"כמות אחת לכל המידות",
		default=True,
		help_text="כשצבע כולל כמה מידות, כמות אחת מועתקת לכל מידה. בטל כדי להזמין כל מידה בנפרד",
	)
	category = models.ForeignKey(
		WhiteCategory,
		on_delete=models.CASCADE,
		related_name="subcategories",
		verbose_name="קטגוריה",
		null=True,
		blank=True,
		help_text="השאר ריק אם תרצה שהתת-קטגוריה תופיע כקטגוריה בעמוד הראשי"
	)
	name = models.CharField("שם תת-קטגוריה", max_length=200)
	description = models.TextField("תיאור", blank=True)
	marketing_description = HTMLField("תיאור שיווקי", blank=True, help_text="תיאור שיווקי של המוצר")
	information = HTMLField("מידע", blank=True, help_text="מידע כללי על המוצר")
	pattern_and_branding = HTMLField("דפוס ומיתוג", blank=True, help_text="פרטים על דפוס ומיתוג")
	fabric_production = HTMLField("אפשרות ייצור בדים", blank=True, help_text="אפשרויות ייצור בדים")
	sizes = HTMLField("מידות", blank=True, help_text="מידות זמינות למוצר")
	unit_price = models.DecimalField("מחיר סיטונאי (לא כולל מע\"מ)", max_digits=10, decimal_places=2, blank=True, null=True, help_text="מחיר סיטונאי בשקלים - לא כולל מע\"מ")
	simple_price_label = models.CharField(
		"סוג מחיר למוצר פשוט",
		max_length=50,
		default="יחידה",
		blank=True,
		help_text="למשל: יחידה, מארז, סט"
	)
	online_price = models.DecimalField("מחיר לצרכן דיגיטלי (כולל מע\"מ)", max_digits=10, decimal_places=2, blank=True, null=True, help_text="מחיר מומלץ ללקוח הסופי במארז — כולל מע״מ. אם לגרסה יש מחיר משלה, הוא גובר בייצוא.")
	image = models.ImageField("תמונה ראשית", upload_to="white_catalog/subcategories/", blank=True, null=True, help_text="תמונה ראשית - מוצגת בכרטיס התת-קטגוריה")
	video_desktop = models.FileField(
		"סרטון דסקטופ (לרוחב)",
		upload_to="white_catalog/subcategories/videos/",
		blank=True,
		validators=[FileExtensionValidator(["mp4", "webm", "mov"])],
		help_text="סרטון 16:9 שמוצג ראשון בגלריה במחשב. אם אין סרטון מובייל, יוצג גם בטלפון",
	)
	video_mobile = models.FileField(
		"סרטון מובייל (לגובה)",
		upload_to="white_catalog/subcategories/videos/",
		blank=True,
		validators=[FileExtensionValidator(["mp4", "webm", "mov"])],
		help_text="סרטון 9:16 שמוצג ראשון בגלריה בטלפון. אם אין סרטון דסקטופ, יוצג גם במחשב",
	)
	video_poster = models.ImageField(
		"תמונת פתיחה לסרטון",
		upload_to="white_catalog/subcategories/videos/",
		blank=True,
		help_text="אופציונלי — מוצגת עד שהסרטון נטען וכתמונה הממוזערת שלו",
	)
	order = models.PositiveIntegerField("סדר תצוגה", default=0, help_text="מספר קטן = קודם")
	slug = models.SlugField("Slug", max_length=200, unique=True, blank=True, help_text="יוצר אוטומטית מהשם")
	created = models.DateTimeField(auto_now_add=True)
	updated = models.DateTimeField(auto_now=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("order", "name")
		verbose_name = "מוצר"
		verbose_name_plural = "מוצרים"

	def __str__(self):
		if self.category:
			return f"{self.category.name} - {self.name}"
		return self.name

	def save(self, *args, **kwargs):
		if not self.slug:
			self.slug = slugify(self.name, allow_unicode=True)
		super().save(*args, **kwargs)

	def get_main_image(self):
		"""Get the main image for the subcategory - either the primary image field or first WhiteSubcategoryImage."""
		if self.image:
			return self.image.url
		# Try to get first subcategory image
		first_image = self.images.first()
		if first_image:
			return first_image.image.url
		return None

	def get_all_images(self):
		"""Get all images for the subcategory including the main image."""
		images = []
		if self.image:
			images.append({'url': self.image.url, 'alt': self.name, 'is_main': True})
		for img in self.images.all():
			images.append({'url': img.image.url, 'alt': img.alt_text or self.name, 'is_main': False})
		return images

	def has_size_prices(self):
		"""Check if this subcategory has size-based pricing."""
		return self.size_prices.exists()

	def get_price_range(self):
		"""Get the min and max price range for size-based pricing.
		
		Returns:
			tuple: (min_price, max_price) or None if no size prices exist
		"""
		prices = self.size_prices.all()
		if not prices:
			return None
		
		price_values = [p.price for p in prices]
		return (min(price_values), max(price_values))

	@property
	def simple_price_label_display(self):
		label = (self.simple_price_label or "").strip() or "יחידה"
		if label.startswith("ל") and len(label) > 1:
			return label[1:]
		return label


class WhiteSubcategoryImage(models.Model):
	"""Additional images for a white subcategory."""
	subcategory = models.ForeignKey(
		WhiteSubcategory,
		on_delete=models.CASCADE,
		related_name="images",
		verbose_name="תת-קטגוריה"
	)
	image = models.ImageField("תמונה", upload_to="white_catalog/subcategories/gallery/")
	alt_text = models.CharField("טקסט חלופי", max_length=200, blank=True, help_text="תיאור התמונה - מומלץ למילוי")
	order = models.PositiveIntegerField("סדר תצוגה", default=0, help_text="מספר קטן = קודם")
	created = models.DateTimeField(auto_now_add=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("order", "created")
		verbose_name = "תמונת תת-קטגוריה לבנה"
		verbose_name_plural = "תמונות תת-קטגוריה לבנה"

	def __str__(self):
		return f"{self.subcategory.name} - תמונה {self.order}"


class WhiteSubcategoryPrice(models.Model):
	"""Price per size for a white subcategory."""
	subcategory = models.ForeignKey(
		WhiteSubcategory,
		on_delete=models.CASCADE,
		related_name="size_prices",
		verbose_name="תת-קטגוריה"
	)
	size_name = models.CharField("שם המידה", max_length=50, help_text="למשל: S, M, L, XL, 2-4, 6-8")
	price = models.DecimalField("מחיר (לא כולל מע\"מ)", max_digits=10, decimal_places=2, help_text="מחיר למידה זו בשקלים - לא כולל מע\"מ")
	order = models.PositiveIntegerField("סדר תצוגה", default=0, help_text="מספר קטן = קודם")
	created = models.DateTimeField(auto_now_add=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("order", "id")
		verbose_name = "מחיר למידה"
		verbose_name_plural = "מחירים למידות"

	def __str__(self):
		return f"{self.subcategory.name} - {self.size_name}: ₪{self.price}"


class WhiteCatalogUser(models.Model):
	"""White catalog user model for managing access to white catalog pages."""
	ROUTE_BOTH = "both"
	ROUTE_THREES = "threes"
	ROUTE_FIVES = "fives"
	PACK_ROUTE_CHOICES = [
		(ROUTE_BOTH, "גם שלישיות וגם חמישיות"),
		(ROUTE_THREES, "שלישיות בלבד"),
		(ROUTE_FIVES, "חמישיות בלבד"),
	]

	company_name = models.CharField("שם העסק", max_length=200)
	contact_name = models.CharField("שם איש קשר", max_length=200)
	contact_phone = models.CharField("טלפון איש קשר", max_length=20)
	username = models.CharField("שם משתמש", max_length=150, unique=True)
	password_hash = models.CharField("סיסמא", max_length=128)
	pack_route = models.CharField(
		"מסלול מוצרים",
		max_length=10,
		choices=PACK_ROUTE_CHOICES,
		default=ROUTE_THREES,
		help_text="ביגוד מוזמן בשלישיות בלבד. חמישיות לא בשימוש."
	)
	price_percent = models.DecimalField(
		"אחוז הנחה ממחיר הקטלוג",
		max_digits=6,
		decimal_places=2,
		default=Decimal("0.00"),
		validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("100.00"))],
		help_text="0 = מחיר מלא. 10 = 10% הנחה (13 ₪ הופך ל־11.7). המחיר אחרי הנחה מעוגל לעשירית השקל.",
	)
	is_active = models.BooleanField("פעיל", default=True, help_text="האם המשתמש יכול להתחבר")
	hidden_categories = models.ManyToManyField(
		WhiteCategory,
		blank=True,
		related_name="hidden_from_users",
		verbose_name="קטגוריות מוסתרות",
		help_text="ברירת מחדל: הכל גלוי. סמן רק קטגוריות שהמשתמש לא יראה.",
	)
	hidden_products = models.ManyToManyField(
		WhiteSubcategory,
		blank=True,
		related_name="hidden_from_users",
		verbose_name="מוצרים מוסתרים",
		help_text="ברירת מחדל: הכל גלוי. סמן רק מוצרים שהמשתמש לא יראה.",
	)
	last_login = models.DateTimeField("כניסה אחרונה", null=True, blank=True)
	last_activity_at = models.DateTimeField("פעילות אחרונה", null=True, blank=True)
	rivhit_customer_id = models.PositiveIntegerField(
		"מזהה לקוח בריווחית",
		null=True,
		blank=True,
		help_text="כרטיס הלקוח בריווחית אונליין. נשמר אוטומטית בהפקת הצעת מחיר ראשונה.",
	)
	created = models.DateTimeField(auto_now_add=True)
	updated = models.DateTimeField(auto_now=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("company_name", "username")
		verbose_name = "משתמש קטלוג לבן"
		verbose_name_plural = "משתמשי קטלוג לבן"

	def __str__(self):
		return f"{self.company_name} ({self.username})"

	def set_password(self, raw_password):
		"""Hash and set the password."""
		self.password_hash = make_password(raw_password)

	def check_password(self, raw_password):
		"""Check if the provided password matches the stored hash."""
		return check_password(raw_password, self.password_hash)

	def get_allowed_pack_types(self):
		"""Return pack types allowed for new clothing orders.

		Clothing is sold in threes only — fives are never offered, regardless
		of the user's stored pack_route.
		"""
		return WhitePackType.objects.filter(is_active=True, quantity=3)

	def update_activity(self):
		"""Update the last activity timestamp."""
		from django.utils import timezone
		self.last_activity_at = timezone.now()
		self.save(update_fields=['last_activity_at'])


def can_see_category(user, category):
	"""True when the category is visible for this catalog user (or guest)."""
	if user is None or category is None:
		return True
	return not user.hidden_categories.filter(pk=category.pk).exists()


def can_see_product(user, product):
	"""True when the product is visible for this catalog user (or guest).

	A product is hidden if it was marked hidden, or its category was.
	"""
	if user is None or product is None:
		return True
	if user.hidden_products.filter(pk=product.pk).exists():
		return False
	if product.category_id and user.hidden_categories.filter(pk=product.category_id).exists():
		return False
	return True


def visible_categories(user):
	"""Categories the user may browse. Guests and unset hides see the full catalog."""
	qs = WhiteCategory.objects.all()
	if user is None:
		return qs
	return qs.exclude(pk__in=user.hidden_categories.values("pk"))


def visible_products(user):
	"""Products the user may browse. Guests and unset hides see the full catalog."""
	qs = WhiteSubcategory.objects.all()
	if user is None:
		return qs
	return qs.exclude(
		models.Q(pk__in=user.hidden_products.values("pk"))
		| models.Q(category_id__in=user.hidden_categories.values("pk"))
	)


class WhiteCatalogUserActivity(models.Model):
	"""Activity log for white catalog users - tracks every page visit."""
	user = models.ForeignKey(
		WhiteCatalogUser,
		on_delete=models.CASCADE,
		related_name="activities",
		verbose_name="משתמש"
	)
	timestamp = models.DateTimeField("זמן", auto_now_add=True, db_index=True)
	ip_address = models.GenericIPAddressField("כתובת IP", null=True, blank=True)
	user_agent = models.TextField("דפדפן", blank=True)
	page_url = models.CharField("דף", max_length=500)
	
	class Meta:
		app_label = "white_catalog"
		ordering = ("-timestamp",)
		verbose_name = "פעילות משתמש"
		verbose_name_plural = "פעילויות משתמשים"
		indexes = [
			models.Index(fields=['-timestamp', 'user']),
		]
	
	def __str__(self):
		return f"{self.user.username} - {self.timestamp.strftime('%Y-%m-%d %H:%M:%S')}"


# ---------------------------------------------------------------------------
# Ordering system models
# ---------------------------------------------------------------------------

class WhitePackType(models.Model):
	"""Global pack type definition — e.g. מארז שלישיות (x3), מארז חמישיות (x5)."""
	name = models.CharField("שם מארז", max_length=100, help_text="למשל: מארז שלישיות, מארז חמישיות")
	quantity = models.PositiveIntegerField("כמות יחידות במארז", help_text="למשל: 3 או 5")
	order = models.PositiveIntegerField("סדר תצוגה", default=0)
	is_active = models.BooleanField("פעיל", default=True)
	created = models.DateTimeField(auto_now_add=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("order", "quantity")
		verbose_name = "סוג מארז"
		verbose_name_plural = "סוגי מארזים"

	def __str__(self):
		return f"{self.name} (x{self.quantity})"


class WhiteFabricType(models.Model):
	"""Global catalog of fabric/material types — defined once, reused across all products."""
	name = models.CharField("שם הבד", max_length=100, unique=True, help_text="למשל: טריקו ג'רזי, פלנל, כותנה")
	description = models.TextField("תיאור הבד", blank=True, help_text="הרכב הבד, עונתיות, תכונות...")
	is_active = models.BooleanField("פעיל", default=True)
	order = models.PositiveIntegerField("סדר תצוגה", default=0)
	created = models.DateTimeField(auto_now_add=True)
	updated = models.DateTimeField(auto_now=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("order", "name")
		verbose_name = "סוג בד"
		verbose_name_plural = "סוגי בדים"

	def __str__(self):
		return self.name


class WhiteColor(models.Model):
	"""Global color-fan entry — defined once, reused across all products."""
	name = models.CharField("שם צבע", max_length=80, unique=True, help_text="שם קצר לתצוגה, למשל: ורוד, תכלת, אפור עשן")
	notes = models.CharField(
		"הערות",
		max_length=200,
		blank=True,
		help_text="פירוט לזיהוי הצבע, למשל: קשי ורוד 2026 אינטרלוק",
	)
	hex_color = models.CharField(
		"קוד HEX",
		max_length=9,
		blank=True,
		help_text='קוד צבע ל-CSS, למשל "#ffffff" — משמש לתצוגת הדוגמית'
	)
	swatch_image = models.ImageField(
		"תמונת דוגמית",
		upload_to="white_catalog/color_swatches/",
		blank=True,
		null=True,
		help_text="אופציונלי — תמונה קטנה שתוצג כדוגמית במקום צבע אחיד"
	)
	order = models.PositiveIntegerField("סדר תצוגה", default=0)
	is_active = models.BooleanField("פעיל", default=True)
	created = models.DateTimeField(auto_now_add=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("order", "name")
		verbose_name = "צבע (מניפה)"
		verbose_name_plural = "מניפת צבעים"

	def __str__(self):
		label = self.name
		if self.notes:
			label = f"{label} — {self.notes}"
		if self.hex_color:
			return f"{label} ({self.hex_color})"
		return label

	def save(self, *args, **kwargs):
		# Normalize "#fff" / "fff" / " #AABBCC " → "#aabbcc"
		raw = (self.hex_color or "").strip()
		if raw:
			if not raw.startswith("#"):
				raw = f"#{raw}"
			if len(raw) == 4:  # #RGB → #RRGGBB
				raw = f"#{raw[1]*2}{raw[2]*2}{raw[3]*2}"
			self.hex_color = raw.lower()
		else:
			self.hex_color = ""
		super().save(*args, **kwargs)


class WhiteColorVariant(models.Model):
	"""One row = one product color from the color fan, with its own barcode."""
	product = models.ForeignKey(
		WhiteSubcategory,
		on_delete=models.CASCADE,
		related_name="color_variants",
		verbose_name="מוצר"
	)
	color = models.ForeignKey(
		WhiteColor,
		on_delete=models.PROTECT,
		related_name="product_variants",
		verbose_name="צבע"
	)
	size = models.ForeignKey(
		"WhiteSizeType",
		on_delete=models.PROTECT,
		related_name="color_variants",
		verbose_name="מידה",
		null=True,
		blank=True,
		help_text="אפשר להשאיר ריק. אם למוצר כבר יש מידות, השמירה תוסיף את הצבע לכל המידות האלה",
	)
	barcode = models.CharField("ברקוד", max_length=64, blank=True, null=True)
	unit_price = models.DecimalField(
		'מחיר ליחידה (לא כולל מע"מ)',
		max_digits=10,
		decimal_places=2,
		null=True,
		blank=True,
		help_text="אם ריק — ייעשה שימוש במחיר הסיטונאי של המוצר"
	)
	image = models.ImageField(
		"תמונת צבע",
		upload_to="white_catalog/color_variants/",
		blank=True,
		null=True,
		help_text="אופציונלי — בחירת הצבע בעמוד המוצר תחליף את התמונה הראשית"
	)
	is_active = models.BooleanField("פעיל", default=True)
	order = models.PositiveIntegerField("סדר תצוגה", default=0)
	created = models.DateTimeField(auto_now_add=True)
	updated = models.DateTimeField(auto_now=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("order", "color__order", "color__name", "size__order", "size__name")
		verbose_name = "צבע למוצר"
		verbose_name_plural = "צבעים למוצר"
		constraints = [
			models.UniqueConstraint(
				fields=["product", "color"],
				condition=models.Q(size__isnull=True),
				name="unique_color_variant_without_size",
				violation_error_message="לצבע הזה כבר יש שורה בלי מידה",
			),
			models.UniqueConstraint(
				fields=["product", "color", "size"],
				condition=models.Q(size__isnull=False),
				name="unique_color_variant_with_size",
				violation_error_message="לצבע הזה כבר יש שורה במידה הזו",
			),
			models.UniqueConstraint(
				fields=["barcode"],
				condition=models.Q(barcode__isnull=False) & ~models.Q(barcode=""),
				name="unique_color_variant_barcode",
				violation_error_message="ברקוד זה כבר קיים בצבע מוצר אחר",
			),
		]

	def save(self, *args, **kwargs):
		# Normalize empty/whitespace barcodes to NULL so they never collide.
		self.barcode = (self.barcode or "").strip() or None
		super().save(*args, **kwargs)

	def __str__(self):
		label = f"{self.product.name} — {self.color.name}"
		if self.size_id:
			label = f"{label} · {self.size.name}"
		return label

	@property
	def name(self):
		return self.color.name

	def get_effective_price(self):
		return self.unit_price if self.unit_price is not None else self.product.unit_price


def product_color_sizes(product):
	"""Sizes this product already sells, from its colors or its size prices."""
	if product is None or not getattr(product, "pk", None):
		return []
	size_ids = set(
		WhiteColorVariant.objects.filter(product=product, size__isnull=False)
		.values_list("size_id", flat=True)
	)
	price_names = [
		name.strip()
		for name in product.size_prices.values_list("size_name", flat=True)
		if (name or "").strip()
	]
	return list(
		WhiteSizeType.objects.filter(
			models.Q(pk__in=size_ids) | models.Q(name__in=price_names, is_active=True)
		).order_by("order", "name")
	)


def fill_missing_color_sizes(product, color_ids):
	"""Add one row per product size for each color that was entered once."""
	sizes = product_color_sizes(product)
	if not sizes:
		return
	for color_id in dict.fromkeys(color_ids):
		rows = list(
			WhiteColorVariant.objects.filter(product=product, color_id=color_id).order_by("id")
		)
		if not rows:
			continue
		missing = [size for size in sizes if size.pk not in {row.size_id for row in rows if row.size_id}]
		source = max(rows, key=lambda row: row.pk or 0)
		unsized = [row for row in rows if row.size_id is None]
		if unsized and missing:
			row = unsized.pop(0)
			row.size = missing.pop(0)
			row.order = row.size.order
			row.save()
		elif unsized and not missing:
			_drop_unsized_color_rows(unsized, rows)
			unsized = []
		for extra in unsized:
			extra.delete()
		image_name = source.image.name if source.image else ""
		for size in missing:
			created = WhiteColorVariant(
				product=product,
				color_id=color_id,
				size=size,
				barcode=None,
				unit_price=source.unit_price,
				is_active=source.is_active,
				order=size.order,
			)
			if image_name:
				created.image.name = image_name
			created.save()


def _drop_unsized_color_rows(unsized, rows):
	sized = [row for row in rows if row.size_id]
	for extra in unsized:
		if extra.barcode:
			target = next((row for row in sized if not row.barcode), None)
			if target is not None:
				target.barcode = extra.barcode
				target.save(update_fields=["barcode"])
		extra.delete()


class WhiteProductVariant(models.Model):
	"""One row = one combination of product + fabric type + size."""
	product = models.ForeignKey(
		WhiteSubcategory,
		on_delete=models.CASCADE,
		related_name="variants",
		verbose_name="מוצר"
	)
	fabric_type = models.ForeignKey(
		WhiteFabricType,
		on_delete=models.PROTECT,
		related_name="product_variants",
		verbose_name="סוג בד"
	)
	size_type = models.ForeignKey(
		"WhiteSizeType",
		on_delete=models.PROTECT,
		related_name="product_variants",
		verbose_name="מידה"
	)
	pack_types = models.ManyToManyField(
		"WhitePackType",
		blank=True,
		related_name="variants",
		verbose_name="צורת אריזה",
		help_text="באילו מארזים הגרסה נמכרת. ריק = כל המארזים"
	)
	unit_price = models.DecimalField(
		'מחיר ליחידה (לא כולל מע"מ)',
		max_digits=10,
		decimal_places=2,
		null=True,
		blank=True,
		help_text='מחיר ליחידה בודדת — המחיר למארז יחושב אוטומטית לפי הכמות'
	)
	digital_price = models.DecimalField(
		'מחיר לצרכן דיגיטלי (כולל מע"מ)',
		max_digits=10,
		decimal_places=2,
		null=True,
		blank=True,
		help_text='מחיר מארז ללקוח הסופי כולל מע״מ. ריק = מחיר המוצר.',
	)
	barcode = models.CharField("ברקוד", max_length=64, blank=True, null=True)
	is_active = models.BooleanField("פעיל", default=True)
	order = models.PositiveIntegerField("סדר תצוגה", default=0)
	created = models.DateTimeField(auto_now_add=True)
	updated = models.DateTimeField(auto_now=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("order", "fabric_type__name", "size_type__order")
		verbose_name = "גרסת מוצר"
		verbose_name_plural = "גרסאות מוצר"
		unique_together = ("product", "fabric_type", "size_type")
		constraints = [
			models.UniqueConstraint(
				fields=["barcode"],
				condition=models.Q(barcode__isnull=False) & ~models.Q(barcode=""),
				name="unique_variant_barcode",
				violation_error_message="ברקוד זה כבר קיים בגרסת מוצר אחרת",
			),
		]

	def save(self, *args, **kwargs):
		# Normalize empty/whitespace barcodes to NULL so they never collide.
		self.barcode = (self.barcode or "").strip() or None
		super().save(*args, **kwargs)

	def __str__(self):
		return f"{self.product.name} — {self.fabric_type.name} {self.size_type.name}"

	@property
	def name(self):
		return f"{self.fabric_type.name} {self.size_type.name}"


class WhiteSizeType(models.Model):
	"""Global catalog of sizes — defined once, reused across all variants."""
	name = models.CharField("שם מידה", max_length=50, unique=True, help_text="למשל: 0-3, 3-6, 6-12, 12-18, 18-24")
	order = models.PositiveIntegerField("סדר תצוגה", default=0)
	is_active = models.BooleanField("פעיל", default=True)
	created = models.DateTimeField(auto_now_add=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("order", "name")
		verbose_name = "מידה"
		verbose_name_plural = "מידות"

	def __str__(self):
		return self.name


class WhiteVariantPackPrice(models.Model):
	"""Price per pack-type for a specific variant (product + fabric + size)."""
	variant = models.ForeignKey(
		WhiteProductVariant,
		on_delete=models.CASCADE,
		related_name="pack_prices",
		verbose_name="גרסה"
	)
	pack_type = models.ForeignKey(
		WhitePackType,
		on_delete=models.CASCADE,
		related_name="variant_prices",
		verbose_name="סוג מארז"
	)
	price = models.DecimalField(
		"מחיר (לא כולל מע\"מ)",
		max_digits=10,
		decimal_places=2,
		help_text="מחיר למארז בשקלים — לא כולל מע\"מ"
	)
	created = models.DateTimeField(auto_now_add=True)
	updated = models.DateTimeField(auto_now=True)

	class Meta:
		app_label = "white_catalog"
		verbose_name = "מחיר מארז"
		verbose_name_plural = "מחירי מארזים"
		unique_together = ("variant", "pack_type")

	def __str__(self):
		return f"{self.variant} | {self.pack_type} = ₪{self.price}"


class WhiteCart(models.Model):
	"""Server-side shopping cart for a logged-in B2B user."""
	STATUS_ACTIVE = "active"
	STATUS_SUBMITTED = "submitted"
	STATUS_ABANDONED = "abandoned"
	STATUS_CHOICES = [
		(STATUS_ACTIVE, "פעיל"),
		(STATUS_SUBMITTED, "הוגש"),
		(STATUS_ABANDONED, "נטוש"),
	]

	user = models.ForeignKey(
		WhiteCatalogUser,
		on_delete=models.CASCADE,
		related_name="carts",
		verbose_name="משתמש"
	)
	status = models.CharField("סטטוס", max_length=20, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
	created = models.DateTimeField(auto_now_add=True)
	updated = models.DateTimeField(auto_now=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("-created",)
		verbose_name = "עגלת קניות"
		verbose_name_plural = "עגלות קניות"

	def __str__(self):
		return f"עגלה #{self.pk} — {self.user.company_name} ({self.get_status_display()})"

	def get_total(self):
		return sum(item.get_line_total() for item in self.items.select_related("pack_type"))

	def get_item_count(self):
		return self.items.count()


class WhiteCartItem(models.Model):
	"""One line in the cart: either a simple product or a variant + pack combination."""
	cart = models.ForeignKey(WhiteCart, on_delete=models.CASCADE, related_name="items", verbose_name="עגלה")
	product = models.ForeignKey(WhiteSubcategory, on_delete=models.CASCADE, related_name="cart_items", verbose_name="מוצר")
	variant = models.ForeignKey(WhiteProductVariant, on_delete=models.CASCADE, related_name="cart_items", verbose_name="גרסה", null=True, blank=True)
	color_variant = models.ForeignKey(WhiteColorVariant, on_delete=models.CASCADE, related_name="cart_items", verbose_name="צבע", null=True, blank=True)
	pack_type = models.ForeignKey(WhitePackType, on_delete=models.CASCADE, related_name="cart_items", verbose_name="סוג מארז", null=True, blank=True)
	quantity = models.PositiveIntegerField("כמות", default=1)
	price_at_add = models.DecimalField("מחיר בעת הוספה", max_digits=10, decimal_places=2)
	created = models.DateTimeField(auto_now_add=True)
	updated = models.DateTimeField(auto_now=True)

	class Meta:
		app_label = "white_catalog"
		verbose_name = "פריט בעגלה"
		verbose_name_plural = "פריטים בעגלה"
		unique_together = ("cart", "variant", "pack_type")
		constraints = [
			models.UniqueConstraint(
				fields=["cart", "color_variant"],
				condition=models.Q(color_variant__isnull=False),
				name="unique_cart_color_variant",
			),
		]

	def __str__(self):
		if self.color_variant_id:
			label = self.color_variant.color.name
			if self.color_variant.size_id:
				label = f"{label} · {self.color_variant.size.name}"
			return f"{self.product.name} | צבע {label} x{self.quantity}"
		if self.variant and self.pack_type:
			return (
				f"{self.product.name} | {self.variant.fabric_type.name} | "
				f"{self.variant.size_type.name} | {self.pack_type.name} x{self.quantity}"
			)
		return f"{self.product.name} | הזמנה פשוטה x{self.quantity}"

	def get_line_total(self):
		return self.price_at_add * self.quantity

	@property
	def is_simple_item(self):
		return not self.variant_id and not self.pack_type_id and not self.color_variant_id

	@property
	def is_color_item(self):
		return bool(self.color_variant_id)

	@property
	def display_fabric_name(self):
		if self.color_variant_id:
			return "מניפת צבעים"
		if self.variant_id and self.variant and self.variant.fabric_type_id:
			return self.variant.fabric_type.name
		return "ללא גרסאות"

	@property
	def display_size_name(self):
		if self.color_variant_id and self.color_variant:
			if self.color_variant.size_id:
				return self.color_variant.size.name
			return self.color_variant.color.name
		if self.variant_id and self.variant and self.variant.size_type_id:
			return self.variant.size_type.name
		return "-"

	@property
	def display_color_and_size(self):
		"""Cart label: the color name, and the garment size when the row has one."""
		if self.color_variant_id and self.color_variant:
			color_name = self.color_variant.color.name
			if self.color_variant.size_id:
				return f"{color_name} · {self.color_variant.size.name}"
			return color_name
		return self.display_size_name()

	@property
	def display_pack_name(self):
		if self.color_variant_id:
			return "יחידה"
		if self.pack_type_id and self.pack_type:
			return self.pack_type.name
		return self.product.simple_price_label_display

	@property
	def display_variant_name(self):
		if self.color_variant_id and self.color_variant:
			return self.color_variant.color.name
		if self.variant_id and self.variant:
			return self.variant.name
		return "הזמנה פשוטה"


class WhiteOrder(models.Model):
	"""A submitted order created when the user checks out."""
	STATUS_PENDING = "pending"
	STATUS_CONFIRMED = "confirmed"
	STATUS_PROCESSING = "processing"
	STATUS_SHIPPED = "shipped"
	STATUS_DELIVERED = "delivered"
	STATUS_CANCELLED = "cancelled"
	STATUS_CHOICES = [
		(STATUS_PENDING, "ממתין לאישור"),
		(STATUS_CONFIRMED, "אושר"),
		(STATUS_PROCESSING, "בטיפול"),
		(STATUS_SHIPPED, "נשלח"),
		(STATUS_DELIVERED, "נמסר"),
		(STATUS_CANCELLED, "בוטל"),
	]

	user = models.ForeignKey(
		WhiteCatalogUser,
		on_delete=models.PROTECT,
		related_name="orders",
		verbose_name="לקוח"
	)
	cart = models.OneToOneField(
		WhiteCart,
		on_delete=models.SET_NULL,
		null=True,
		blank=True,
		related_name="order",
		verbose_name="עגלה מקורית"
	)
	order_number = models.CharField("מספר הזמנה", max_length=50, unique=True, blank=True)
	status = models.CharField("סטטוס", max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
	notes = models.TextField("הערות לקוח", blank=True)
	admin_notes = models.TextField("הערות פנימיות", blank=True)
	total_amount = models.DecimalField("סה\"כ (לא כולל מע\"מ)", max_digits=12, decimal_places=2)
	created = models.DateTimeField(auto_now_add=True)
	updated = models.DateTimeField(auto_now=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("-created",)
		verbose_name = "הזמנה"
		verbose_name_plural = "הזמנות"

	def __str__(self):
		return f"הזמנה {self.order_number} — {self.user.company_name}"

	def save(self, *args, **kwargs):
		super().save(*args, **kwargs)
		if not self.order_number:
			from django.utils import timezone as tz
			self.order_number = f"ORD-{tz.now().strftime('%Y%m%d')}-{self.pk:05d}"
			WhiteOrder.objects.filter(pk=self.pk).update(order_number=self.order_number)


class WhiteOrderItem(models.Model):
	"""Immutable line item on a submitted order — all values snapshotted."""
	order = models.ForeignKey(WhiteOrder, on_delete=models.CASCADE, related_name="items", verbose_name="הזמנה")
	# Live FK references (nullable — for admin drill-through only)
	product = models.ForeignKey(WhiteSubcategory, on_delete=models.SET_NULL, null=True, blank=True, related_name="order_items", verbose_name="מוצר")
	variant = models.ForeignKey(WhiteProductVariant, on_delete=models.SET_NULL, null=True, blank=True, related_name="order_items", verbose_name="גרסה")
	color_variant = models.ForeignKey(WhiteColorVariant, on_delete=models.SET_NULL, null=True, blank=True, related_name="order_items", verbose_name="צבע")
	# Snapshot fields — never change after creation
	product_name = models.CharField("שם מוצר", max_length=200)
	variant_name = models.CharField("גרסה", max_length=100)
	color_name = models.CharField("צבע", max_length=80, blank=True, default="")
	barcode = models.CharField("ברקוד", max_length=64, blank=True, default="")
	size_name = models.CharField("מידה", max_length=50)
	pack_type_name = models.CharField("סוג מארז", max_length=100)
	pack_quantity = models.PositiveIntegerField("יחידות במארז")
	quantity = models.PositiveIntegerField("כמות מארזים")
	unit_price = models.DecimalField("מחיר למארז (לא כולל מע\"מ)", max_digits=10, decimal_places=2)

	class Meta:
		app_label = "white_catalog"
		verbose_name = "פריט הזמנה"
		verbose_name_plural = "פריטי הזמנה"

	def __str__(self):
		return (
			f"{self.product_name} | {self.variant_name} | "
			f"{self.size_name} | {self.pack_type_name} x{self.quantity}"
		)

	def get_line_total(self):
		return self.unit_price * self.quantity


class WhiteQuote(models.Model):
	"""A Rivhit quotation produced from a white catalog order. Does not mutate the order."""

	order = models.ForeignKey(
		WhiteOrder,
		on_delete=models.CASCADE,
		related_name="quotes",
		verbose_name="הזמנה",
	)
	rivhit_customer_id = models.PositiveIntegerField("מזהה לקוח בריווחית", null=True, blank=True)
	rivhit_document_type = models.PositiveIntegerField("סוג מסמך ריווחית", null=True, blank=True)
	rivhit_document_number = models.CharField("מספר הצעה בריווחית", max_length=50, blank=True)
	rivhit_document_identity = models.CharField("מזהה מסמך", max_length=80, blank=True)
	rivhit_document_link = models.URLField("קישור PDF", max_length=500, blank=True)
	lines = models.JSONField(
		"שורות שנשלחו",
		default=list,
		blank=True,
		help_text="הכמויות והמחירים שנשלחו לריווחית. ההזמנה המקורית לא משתנה.",
	)
	created = models.DateTimeField("נוצר", auto_now_add=True)

	class Meta:
		app_label = "white_catalog"
		ordering = ("-created",)
		verbose_name = "הצעת מחיר"
		verbose_name_plural = "הצעות מחיר"

	def __str__(self):
		number = self.rivhit_document_number or "?"
		return f"הצעה {number} — {self.order.order_number}"

