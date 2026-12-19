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
        Готовий підпис для TikTok: хук, номер товару (= id) і хештеги.
        Посилання в підписі TikTok не клікаються, тому — «link in bio».
        Властивість, а не поле: міграція не потрібна.
        """
        parts = [
            (self.hook or "").strip(),
            f"🛒 Product #{self.product_id} — link in bio",
            (self.hashtags or "").strip(),
        ]

        return "\n\n".join(part for part in parts if part)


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
