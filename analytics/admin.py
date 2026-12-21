from django.contrib import admin
from .models import Analytics, ClickEvent


@admin.register(ClickEvent)
class ClickEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "platform", "product", "is_bot", "user_agent")
    list_filter = ("platform", "is_bot")
    search_fields = ("product__title", "user_agent")
    raw_id_fields = ("product",)
    readonly_fields = (
        "created_at", "platform", "product", "is_bot", "visitor_hash", "user_agent",
    )

    def has_add_permission(self, request):
        return False


@admin.register(Analytics)
class AnalyticsAdmin(admin.ModelAdmin):

    list_display = (
        "product",
        "views",
        "clicks",
        "ctr_display",
        "conversions",
        "created_at",
    )

    def ctr_display(self, obj):
        return f"{obj.ctr:.2f}%"

    ctr_display.short_description = "CTR"