from django.contrib import admin
from django.db.models import Exists, OuterRef
from product_engine.models import PlatformLink, Product, ProductOffer
from ai.models import Content
from django.contrib import messages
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


# Той самий товар в інших магазинах: посилання вставляється вручну
# (Amazon — з панелі SiteStripe на сторінці товару, з нашим тегом)
class ProductOfferInline(admin.TabularInline):
    model = ProductOffer
    extra = 1
    fields = ("merchant", "url", "is_active", "created_at")
    readonly_fields = ("created_at",)

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        # Галочка вже стоїть для нового рядка — назва пояснює, що це
        # «показувати кнопку», а не дія, яку треба натиснути
        field = super().formfield_for_dbfield(db_field, request, **kwargs)

        if db_field.name == "is_active" and field is not None:
            field.label = "Показувати на сайті"
            field.help_text = "Уже ввімкнено. Зніми, лише щоб сховати кнопку."
        elif db_field.name == "url" and field is not None:
            field.help_text = "Amazon: SiteStripe → Get Link → Full Link."

        return field


ADMIN_REGENERATE_LIMIT = 20


@admin.action(description="Перегенерувати AI-контент (хук, опис, пост Telegram, тексти відео)")
def generate_ai_content(modeladmin, request, queryset):
    """
    Один запит до Claude на товар (як в імпорті). Створює новий Content —
    Content Hub, підписи й пост у Telegram беруть найновіший.
    Ліміт — щоб випадково не витратити багато запитів за раз.
    """
    from ai.aliexpress_service import create_content

    products = list(queryset[:ADMIN_REGENERATE_LIMIT])

    for product in products:
        create_content(product)

    modeladmin.message_user(
        request,
        f"Згенеровано контент для {len(products)} товар(ів)"
        + (f" (ліміт {ADMIN_REGENERATE_LIMIT} за раз)" if queryset.count() > len(products) else ""),
        messages.SUCCESS,
    )

class AmazonOfferFilter(admin.SimpleListFilter):
    title = "Amazon"
    parameter_name = "amazon"

    def lookups(self, request, model_admin):
        return (("yes", "Є кнопка Amazon"), ("no", "Немає кнопки Amazon"))

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(amazon_offer=True)
        if self.value() == "no":
            return queryset.filter(amazon_offer=False)
        return queryset


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "product_image",
        "title",
        "platform",
        "price",
        "commission_rate",
        "aliexpress_id",
        "workflow_status",
        "has_content",
        "has_amazon",
    )

    list_display_links = ("id", "title")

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
        AmazonOfferFilter,
    )

    ordering = ("-id",)

    search_help_text = "Номер товару (266), назва, AliExpress ID або ASIN."

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            amazon_offer=Exists(
                ProductOffer.objects.filter(
                    product=OuterRef("pk"), merchant=ProductOffer.AMAZON, is_active=True
                )
            )
        )

    def get_search_results(self, request, queryset, search_term):
        # Номер товару з сайту (/266/ або #266) — точний збіг за ID;
        # довгі числа — це AliExpress ID, їх шукає звичайний пошук
        number = search_term.strip().lstrip("#").strip("/")

        if number.isdigit() and len(number) <= 7:
            return queryset.filter(pk=int(number)), False

        return super().get_search_results(request, queryset, search_term)

    @admin.display(boolean=True, description="Amazon", ordering="amazon_offer")
    def has_amazon(self, obj):
        return getattr(obj, "amazon_offer", False)

    readonly_fields = (
        "affiliate_link",
        "aliexpress_id",
        "asin",
        "ebay_id",
        "etsy_id",
    )

    inlines = [ContentInline, ProductOfferInline, PlatformLinkInline]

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

    