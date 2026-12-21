from django.contrib import admin
from product_engine.models import PlatformLink, Product
from ai.models import Content
from ai.services import generate_hooks, generate_captions, generate_scripts
from django.utils.html import format_html

# Inline‑редагування контенту прямо всередині продукту
class ContentInline(admin.TabularInline):
    model = Content
    extra = 0
    fields = ("hook", "problem_solution", "cta", "hashtags", "trend", "created_at")
    readonly_fields = ("created_at",)

# Посилання з Tracking ID платформ (створюються при першому кліку)
class PlatformLinkInline(admin.TabularInline):
    model = PlatformLink
    extra = 0
    fields = ("platform", "url", "created_at")
    readonly_fields = ("platform", "url", "created_at")
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.action(description="Згенерувати AI‑контент")
def generate_ai_content(modeladmin, request, queryset):
    for product in queryset:
        hooks = generate_hooks(product.title, count=3)
        captions = generate_captions(product.title, count=2)
        scripts = generate_scripts(product.title, count=1)

        Content.objects.create(
            product=product,
            hook=hooks[0] if hooks else "",
            problem_solution=captions[0] if captions else "",
            cta=scripts[0] if scripts else "",
        )

@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "product_image",
        "title",
        "platform",
        "price",
        "commission_rate",
        "aliexpress_id",
        "workflow_status",
        "has_content",
    )

    list_editable = (
        "price",
        "workflow_status",
    )

    search_fields = (
        "title",
        "aliexpress_id",
        "asin",
    )

    list_filter = (
        "platform",
        "workflow_status",
    )

    ordering = ("-id",)

    readonly_fields = (
        "affiliate_link",
        "aliexpress_id",
        "asin",
        "ebay_id",
        "etsy_id",
    )

    inlines = [ContentInline, PlatformLinkInline]

    actions = [generate_ai_content]

    def product_image(self, obj):
        if obj.image_url:
            return format_html(
                '<img src="{}" width="70" height="70" style="object-fit:contain;border-radius:6px;" />',
                obj.image_url,
            )
        return "-"

    product_image.short_description = "Photo"


    def has_content(self, obj):
        return Content.objects.filter(product=obj).exists()

    has_content.boolean = True
    has_content.short_description = "Has Content?"

    