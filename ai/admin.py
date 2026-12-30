from django.contrib import admin
from ai.models import AffiliateOrder, AIUsage, Content, Job, Publication, ReelInsight


@admin.action(description="Оновити статистику Reels з Meta (до 20)")
def refresh_insights(modeladmin, request, queryset):
    from django.contrib import messages

    from ai.insights import fetch_publication_insight

    updated, errors = 0, []

    for publication in queryset.filter(
        status=Publication.STATUS_PUBLISHED
    ).exclude(external_id="")[:20]:
        try:
            fields, raw = fetch_publication_insight(publication)
            ReelInsight.objects.update_or_create(
                publication=publication, defaults={**fields, "raw": raw, "error": ""}
            )
            updated += 1
        except Exception as e:
            errors.append(f"#{publication.product_id} {publication.platform}: {str(e)[:150]}")

    modeladmin.message_user(request, f"Оновлено: {updated}")

    for error in errors[:5]:
        modeladmin.message_user(request, error, level=messages.WARNING)


@admin.register(ReelInsight)
class ReelInsightAdmin(admin.ModelAdmin):
    list_display = (
        "publication", "views", "reach", "avg_watch_seconds", "likes",
        "comments", "shares", "saves", "error", "fetched_at",
    )
    list_filter = ("publication__platform",)
    search_fields = ("publication__product__title",)
    readonly_fields = [f.name for f in ReelInsight._meta.fields]

    def has_add_permission(self, request):
        return False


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
    actions = [refresh_insights]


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


