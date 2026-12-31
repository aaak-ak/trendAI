from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone
from product_engine.models import Product
from trends.models import Trend   # імпортуємо модель Trend з додатку trends
from cloudinary_storage.storage import VideoMediaCloudinaryStorage

class Content(models.Model):
    # Зв’язок із продуктом: кожен контент належить конкретному продукту
    product = models.ForeignKey(Product, on_delete=models.CASCADE)

    # Основні блоки AI‑контенту
    hook = models.TextField(blank=True, null=True)              # рекламний хук
    problem_solution = models.TextField(blank=True, null=True)  # опис проблеми та рішення
    cta = models.TextField(blank=True, null=True)  
    tiktok_script = models.TextField(blank=True, null=True)
    telegram_post = models.TextField(blank=True, null=True)             # заклик до дії (Call To Action)
    hashtags = models.TextField(blank=True, null=True)          # список хештегів

    # Короткі тексти поверх відео (Video Factory): хук до ~6 слів
    # і переваги — по одній на рядок (до 3, кожна до ~4 слів)
    video_hook = models.TextField(blank=True, null=True)
    video_benefits = models.TextField(blank=True, null=True)

    # Прив’язка до тренду (може бути пустою)
    trend = models.ForeignKey(Trend, on_delete=models.SET_NULL, null=True, blank=True)

    # Дата створення запису
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # Сортування за датою створення (новіші зверху)
        ordering = ["-created_at"]
        # Назви для адмінки
        verbose_name = "AI Content"
        verbose_name_plural = "AI Contents"
        # Індекси для швидкого пошуку по продукту та тренду
        indexes = [
            models.Index(fields=["product"]),
            models.Index(fields=["trend"]),
        ]

    def __str__(self):
        # У адмінці буде видно назву продукту та тренд (якщо є)
        return f"{self.product.title} — {self.trend.name if self.trend else 'No Trend'}"

    @property
    def tiktok_caption(self):
        """
        Готовий підпис для коротких відео (TikTok, Reels, Shorts):
        хук, номер товару (= id) з коротким посиланням і хештеги.
        Номер без «#», інакше він стає хештегом. Властивість, а не поле.
        """
        from product_engine.links import caption_line

        parts = [
            (self.hook or "").strip(),
            caption_line(self.product_id),
            (self.hashtags or "").strip(),
        ]

        return "\n\n".join(part for part in parts if part)

    YOUTUBE_TITLE_LIMIT = 100

    @property
    def youtube_title(self):
        """Назва Shorts (≤100 символів): хук + #shorts."""
        title = " ".join((self.hook or self.product.title or "").split())
        tag = " #shorts"
        limit = self.YOUTUBE_TITLE_LIMIT - len(tag)

        if len(title) > limit:
            title = title[: limit - 1].rsplit(" ", 1)[0].rstrip(",.;:-") + "…"

        return title + tag

    @property
    def youtube_description(self):
        """
        Опис Shorts. Посилання в описі Shorts YouTube не робить клікабельними,
        тому — номер товару й адреса сторінки каналу (/youtube/).
        """
        from product_engine.links import short_link_host

        host = short_link_host()
        where = f"{host}/youtube/" if host else "the link on our channel page"
        parts = [
            (self.hook or "").strip(),
            f"🛒 Product {self.product_id}: open {where} and enter {self.product_id}",
            (self.hashtags or "").strip(),
        ]

        return "\n\n".join(part for part in parts if part)

    @property
    def video_benefit_list(self):
        return [
            line.strip()
            for line in (self.video_benefits or "").splitlines()
            if line.strip()
        ]


def cloudinary_download_url(url):
    """
    Посилання Cloudinary, яке одразу завантажує файл (fl_attachment),
    а не відкриває його в браузері.
    """
    if not url or "/upload/" not in url or "/fl_attachment" in url:
        return url

    return url.replace("/upload/", "/upload/fl_attachment/", 1)

class Video(models.Model):

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="videos"
    )

    video_file = models.FileField(
        upload_to="videos/",
        storage=VideoMediaCloudinaryStorage(),
        blank=True,
        null=True
    )

    status = models.CharField(
        max_length=20,
        default="PENDING"
    )

    video_path = models.CharField(
        max_length=500,
        blank=True,
        null=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"Video for {self.product.title}"

    @property
    def download_url(self):
        if not self.video_file:
            return ""

        return cloudinary_download_url(self.video_file.url)


class Job(models.Model):
    """
    Фонова задача (імпорт товарів, генерація відео).
    Статус зберігається тут, тож сторінки показують прогрес
    без окремого result backend у Celery.
    """

    KIND_IMPORT = "IMPORT"
    KIND_VIDEO = "VIDEO"
    KIND_PIPELINE = "PIPELINE"

    KIND_CHOICES = [
        (KIND_IMPORT, "Import products"),
        (KIND_VIDEO, "Generate video"),
        (KIND_PIPELINE, "Daily pipeline"),
    ]

    STATUS_QUEUED = "QUEUED"
    STATUS_RUNNING = "RUNNING"
    STATUS_DONE = "DONE"
    STATUS_FAILED = "FAILED"

    STATUS_CHOICES = [
        (STATUS_QUEUED, "Queued"),
        (STATUS_RUNNING, "Running"),
        (STATUS_DONE, "Done"),
        (STATUS_FAILED, "Failed"),
    ]

    ACTIVE_STATUSES = (STATUS_QUEUED, STATUS_RUNNING)

    # Задача, що «висить» довше, вважається завислою (наприклад, worker
    # перезапустився) і більше не блокує повторний запуск
    STALE_AFTER = timedelta(minutes=30)

    kind = models.CharField(max_length=20, choices=KIND_CHOICES)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_QUEUED,
        db_index=True,
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="jobs",
        blank=True,
        null=True,
    )

    params = models.JSONField(default=dict, blank=True)

    result = models.JSONField(blank=True, null=True)

    error = models.TextField(blank=True, default="")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    started_at = models.DateTimeField(blank=True, null=True)

    finished_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.kind} #{self.pk} ({self.status})"

    @property
    def is_active(self):
        return self.status in self.ACTIVE_STATUSES

    @classmethod
    def active(cls):
        """Задачі в черзі або в роботі, крім завислих."""
        return cls.objects.filter(
            status__in=cls.ACTIVE_STATUSES,
            created_at__gte=timezone.now() - cls.STALE_AFTER,
        )


class Publication(models.Model):
    """
    Автопублікація відео товару на платформу (Instagram / Facebook Reels).
    Черга: QUEUED (чекає свого слоту) → PUBLISHING → PUBLISHED / FAILED.
    Один товар публікується на платформу рівно один раз.
    """

    PLATFORM_INSTAGRAM = "instagram"
    PLATFORM_FACEBOOK = "facebook"

    STATUS_QUEUED = "QUEUED"
    STATUS_PUBLISHING = "PUBLISHING"
    STATUS_PUBLISHED = "PUBLISHED"
    STATUS_FAILED = "FAILED"

    STATUS_CHOICES = [
        (STATUS_QUEUED, "Queued"),
        (STATUS_PUBLISHING, "Publishing"),
        (STATUS_PUBLISHED, "Published"),
        (STATUS_FAILED, "Failed"),
    ]

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="publications"
    )
    video = models.ForeignKey(
        "Video", on_delete=models.CASCADE, related_name="publications"
    )
    platform = models.CharField(max_length=30)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_QUEUED,
        db_index=True,
    )
    scheduled_at = models.DateTimeField(db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)

    external_id = models.CharField(max_length=100, blank=True, default="")
    permalink = models.CharField(max_length=500, blank=True, default="")
    error = models.TextField(blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    published_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["scheduled_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "platform"],
                name="unique_product_platform_publication",
            )
        ]

    def __str__(self):
        return f"#{self.product_id} → {self.platform} ({self.status})"


class AffiliateOrder(models.Model):
    """
    Замовлення через наші партнерські посилання (звіт AliExpress
    aliexpress.affiliate.order.list). Оновлюється щодня: статус змінюється
    «оплачено» → «отримано» → «комісію нараховано» (або «недійсне»).
    raw — уся відповідь AliExpress, щоб поля можна було перерахувати.
    """

    STATUS_PAID = "Payment Completed"
    STATUS_RECEIVED = "Buyer Confirmed Receipt"
    STATUS_SETTLED = "Completed Settlement"
    STATUS_INVALID = "Invalid"

    STATUSES = [STATUS_PAID, STATUS_RECEIVED, STATUS_SETTLED, STATUS_INVALID]

    # Унікальний ключ: номер замовлення + позиція (товар) у ньому
    order_key = models.CharField(max_length=100, unique=True)
    order_id = models.CharField(max_length=50, blank=True, default="")

    tracking_id = models.CharField(max_length=100, blank=True, default="")
    platform = models.CharField(max_length=30, blank=True, default="", db_index=True)

    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        related_name="affiliate_orders",
        blank=True,
        null=True,
    )
    aliexpress_product_id = models.CharField(max_length=50, blank=True, default="")
    product_title = models.CharField(max_length=500, blank=True, default="")

    status = models.CharField(max_length=50, blank=True, default="", db_index=True)
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    commission = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    currency = models.CharField(max_length=10, blank=True, default="")

    ordered_at = models.DateTimeField(blank=True, null=True, db_index=True)

    raw = models.JSONField(default=dict, blank=True)

    first_seen_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-ordered_at", "-id"]

    def __str__(self):
        return f"{self.order_key} ({self.platform or '?'}, {self.status})"

    @property
    def is_valid(self):
        return self.status != self.STATUS_INVALID


class AIUsage(models.Model):
    """
    Один запит до AI-моделі: токени і оцінка вартості в USD за прайсом
    з ai/costs.py. cost_usd порожній — ціна моделі невідома.
    Текст запиту й відповіді не зберігається.
    """
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    model = models.CharField(max_length=100)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cache_read_tokens = models.PositiveIntegerField(default=0)
    cache_write_tokens = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=6, blank=True, null=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.model} · {self.created_at:%d.%m %H:%M} · ${self.cost_usd or 0}"


class ReelInsight(models.Model):
    """
    Статистика опублікованого Reels з Meta Graph API (за весь час поста),
    оновлюється щоранку (ai/insights.py). None — Meta не віддала метрику.
    """
    publication = models.OneToOneField(
        Publication, on_delete=models.CASCADE, related_name="insight"
    )
    views = models.PositiveIntegerField(blank=True, null=True)
    reach = models.PositiveIntegerField(blank=True, null=True)
    likes = models.PositiveIntegerField(blank=True, null=True)
    comments = models.PositiveIntegerField(blank=True, null=True)
    shares = models.PositiveIntegerField(blank=True, null=True)
    saves = models.PositiveIntegerField(blank=True, null=True)
    # Середній і загальний час перегляду, мілісекунди
    avg_watch_ms = models.PositiveIntegerField(blank=True, null=True)
    total_watch_ms = models.BigIntegerField(blank=True, null=True)

    raw = models.JSONField(default=dict, blank=True)
    error = models.CharField(max_length=300, blank=True, default="")
    fetched_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-fetched_at"]

    def __str__(self):
        return f"{self.publication} · {self.views or 0} views"

    @property
    def avg_watch_seconds(self):
        return round(self.avg_watch_ms / 1000, 1) if self.avg_watch_ms else None
