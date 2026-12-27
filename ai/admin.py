from django.contrib import admin
from ai.models import AffiliateOrder, AIUsage, Content, Job, Publication


@admin.register(Publication)
class PublicationAdmin(admin.ModelAdmin):
    list_display = (
        "product", "platform", "status", "scheduled_at", "attempts",
        "published_at", "permalink",
    )
    list_filter = ("platform", "status")
    search_fields = ("product__title", "external_id")
    raw_id_fields = ("product", "video")
    readonly_fields = ("created_at", "published_at", "external_id", "permalink")


@admin.register(AffiliateOrder)
class AffiliateOrderAdmin(admin.ModelAdmin):
    list_display = (
        "ordered_at", "platform", "product_title", "status",
        "commission", "currency", "tracking_id",
    )
    list_filter = ("platform", "status")
    search_fields = ("order_id", "product_title", "aliexpress_product_id")
    raw_id_fields = ("product",)
    readonly_fields = ("first_seen_at", "updated_at")


@admin.register(AIUsage)
class AIUsageAdmin(admin.ModelAdmin):
    list_display = (
        "created_at", "model", "input_tokens", "output_tokens", "cost_usd",
    )
    list_filter = ("model",)
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ("id", "kind", "status", "product", "created_by", "created_at", "finished_at")
    list_filter = ("kind", "status")
    search_fields = ("error",)
    raw_id_fields = ("product",)
    readonly_fields = ("created_at", "started_at", "finished_at")


@admin.register(Content)
class AIContentAdmin(admin.ModelAdmin):
    # Поля, які будуть показані у списку
    list_display = (
        "product",          # назва продукту
        "hook",             # хук
        "problem_solution", # опис проблеми/рішення
        "cta",              # заклик до дії
        "tiktok_script",
        "hashtags",         # хештеги
        "trend",            # тренд, якщо є
        "created_at",       # дата створення
    )

    # Поля, по яких можна робити пошук
    search_fields = ("product__title", "hook", "problem_solution", "cta", "hashtags")

    # Фільтри праворуч у адмінці
    list_filter = ("trend", "created_at")

    # Сортування за замовчуванням
    ordering = ("-created_at",)

    # Кількість записів на сторінку
    list_per_page = 20


