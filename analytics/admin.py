from django.contrib import admin
from .models import Analytics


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