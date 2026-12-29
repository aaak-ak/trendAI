from django.db import models
from django.contrib.auth.models import User


class Product(models.Model):
    title = models.CharField(max_length=255)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    # Ціна до знижки (AliExpress original_price) — для «-50%» у відео
    original_price = models.DecimalField(
        max_digits=10, decimal_places=2, blank=True, null=True
    )
    description = models.TextField(blank=True)
    scoring_result = models.FloatField(null=True, blank=True)

    # універсальні поля для монетизації
    platform = models.CharField(
        max_length=50,
        choices=[
            ("Amazon", "Amazon"),
            ("AliExpress", "AliExpress"),
            ("eBay", "eBay"),
            ("Etsy", "Etsy"),
        ],
        default="Amazon"
    )

    # окремі ID для кожної платформи
    asin = models.CharField(max_length=20, blank=True, null=True)       # Amazon ASIN
    aliexpress_id = models.CharField(max_length=50, blank=True, null=True)
    ebay_id = models.CharField(max_length=50, blank=True, null=True)
    etsy_id = models.CharField(max_length=50, blank=True, null=True)

    # партнерське посилання (promotion_link AliExpress може бути > 500 символів)
    affiliate_link = models.CharField(max_length=2048, blank=True, null=True)
    # окреме партнерське посилання для трафіку з TikTok (tracking ID trendai_tiktok)
    tiktok_link = models.CharField(max_length=2048, blank=True, null=True)
    image = models.ImageField(upload_to='products/', blank=True, null=True)
    likes = models.PositiveIntegerField(default=0)

    WORKFLOW_STATUS_CHOICES = (
        ("NEW", "🆕 NEW"),
        ("READY", "🤖 CONTENT READY"),
        ("PUBLISHED", "📤 PUBLISHED"),
        ("WINNER", "💰 WINNER"),
    )

    workflow_status = models.CharField(
        max_length=20,
        choices=WORKFLOW_STATUS_CHOICES,
        default="NEW",
    )

    image_url = models.URLField(
        blank=True,
        null=True
    )

    commission_rate = models.CharField(
        max_length=50,
        blank=True,
        null=True
    )

    def save(self, *args, **kwargs):
        # генеруємо affiliate_link тільки якщо воно пусте
        if not self.affiliate_link:
            if self.platform == "Amazon" and self.asin:
                self.affiliate_link = f"https://www.amazon.de/dp/{self.asin}?tag=trendai-21"
            elif self.platform == "AliExpress" and self.aliexpress_id:
                self.affiliate_link = f"https://www.aliexpress.com/item/{self.aliexpress_id}.html?aff_id=YOUR_ID"
            elif self.platform == "eBay" and self.ebay_id:
                self.affiliate_link = f"https://www.ebay.com/itm/{self.ebay_id}?campid=YOUR_ID"
            elif self.platform == "Etsy" and self.etsy_id:
                self.affiliate_link = f"https://www.etsy.com/listing/{self.etsy_id}?ref=YOUR_ID"

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.title} ({self.platform})"


class Content(models.Model):
    product = models.OneToOneField(Product, on_delete=models.CASCADE, related_name="engine_content")
    hook = models.TextField()
    caption = models.TextField()
    video_script = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Engine Content for {self.product.title}"


class Favorite(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="favorites")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="favorited_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'product')

    def __str__(self):
        return f"{self.user.username} → {self.product.title}"

class PlatformLink(models.Model):
    """
    Партнерське посилання товару з Tracking ID конкретної платформи
    (instagram, facebook, youtube…). Створюється при першому кліку
    з bio-сторінки цієї платформи.
    """
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="platform_links",
    )
    platform = models.CharField(max_length=30)
    url = models.CharField(max_length=2048)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["product", "platform"],
                name="unique_product_platform_link",
            )
        ]

    def __str__(self):
        return f"{self.product_id} · {self.platform}"


class ProductImage(models.Model):

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="images"
    )

    image_url = models.URLField()

    order = models.PositiveIntegerField(
        default=0
    )

    def __str__(self):
        return f"{self.product.title} Image"


class ProductOffer(models.Model):
    """
    Той самий товар в іншому магазині (Amazon, eBay…): партнерське
    посилання, яке власник додає в адмінці (поки немає API магазину).
    На сторінці товару — додаткова кнопка поруч з AliExpress.
    """
    AMAZON = "amazon"
    EBAY = "ebay"
    WALMART = "walmart"
    TEMU = "temu"

    MERCHANTS = [
        (AMAZON, "Amazon"),
        (EBAY, "eBay"),
        (WALMART, "Walmart"),
        (TEMU, "Temu"),
    ]

    # Дозволені домени посилань кожного магазину (лише https)
    HOSTS = {
        AMAZON: ("amazon.com", "amzn.to", "amzn.com"),
        EBAY: ("ebay.com", "ebay.us"),
        WALMART: ("walmart.com",),
        TEMU: ("temu.com",),
    }

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="offers",
    )
    merchant = models.CharField(max_length=20, choices=MERCHANTS)
    url = models.URLField(max_length=2048)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["product", "merchant"],
                name="unique_product_merchant_offer",
            )
        ]
        ordering = ["merchant"]

    def __str__(self):
        return f"{self.product_id} · {self.get_merchant_display()}"

    def clean(self):
        from django.core.exceptions import ValidationError

        from product_engine.offers import offer_url_error

        error = offer_url_error(self.merchant, self.url)

        if error:
            raise ValidationError({"url": error})
