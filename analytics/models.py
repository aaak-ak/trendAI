from django.db import models
from django.utils import timezone
from product_engine.models import Product


class Analytics(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="analytics"
    )
    views = models.PositiveIntegerField(default=0)
    clicks = models.PositiveIntegerField(default=0)
    conversions = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)  # ✅ дефолт для міграцій

    @property
    def ctr(self):
        return (self.clicks / self.views) * 100 if self.views else 0

    def __str__(self):
        return f"Analytics for {self.product.title}"


class ClickEvent(models.Model):
    """
    Один клік «Buy» (наш редирект /products/<id>/buy/).
    Подія, а не лічильник: будь-який звіт можна побудувати пізніше.
    IP не зберігається — лише visitor_hash (IP + браузер + добова «сіль»),
    з якого людину не відновити; він потрібен для унікальних відвідувачів.
    """
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="click_events",
    )
    # tiktok / instagram / facebook / youtube / telegram / site / other
    platform = models.CharField(max_length=30, db_index=True)
    # Магазин, куди пішов клік: aliexpress / amazon / ebay / …
    merchant = models.CharField(max_length=20, default="aliexpress", db_index=True)
    is_bot = models.BooleanField(default=False, db_index=True)
    visitor_hash = models.CharField(max_length=64, blank=True, default="")
    user_agent = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.product_id} · {self.platform} · {self.created_at:%d.%m %H:%M}"


class Click(models.Model):
    url = models.URLField()
    count = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.url} ({self.count})"
