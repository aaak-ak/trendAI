from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.http import HttpResponse, JsonResponse
from product_engine.views import (
    ProductViewSet,
    bio_page,
    home,
    privacy_page,
    product_landing,
    storefront,
)
from rest_framework import routers
from analytics.views import AnalyticsViewSet
from trends.views import TrendViewSet, TrendCandidateViewSet

# Health check endpoint
def health_check(request):
    return JsonResponse({"status": "ok"})


# Пошукові й соцмережеві роботи не ходять по кнопках «Buy» (/products/…/buy/)
# і службових розділах — інакше вони створюють «кліки» без людей.
# Вітрина, сторінки товарів (/253/) і bio-сторінки лишаються відкритими.
ROBOTS_TXT = "\n".join([
    "User-agent: *",
    "Disallow: /products/",
    "Disallow: /admin/",
    "Disallow: /dashboard/",
    "Disallow: /ai/",
    "Disallow: /api/",
    "Disallow: /analytics/",
    "",
])


def robots_txt(request):
    return HttpResponse(ROBOTS_TXT, content_type="text/plain")

# Router для DRF
router = routers.DefaultRouter()
router.register(r'products', ProductViewSet)          # API: /api/products/
router.register(r'analytics', AnalyticsViewSet)
router.register(r'trends', TrendViewSet)
router.register(r'trend_candidates', TrendCandidateViewSet)

urlpatterns = [
    path("", storefront, name="storefront"),           # публічна вітрина
    path("<int:pk>/", product_landing, name="product_landing"),  # короткий лінк: /253/
    path("dashboard/", home, name="home"),             # внутрішній дашборд (вхід)
    path("products/", include("product_engine.urls")), # каталог продуктів
    path("ping/", health_check),                       # health endpoint
    path("robots.txt", robots_txt),                    # правила для роботів
    path("privacy/", privacy_page, name="privacy"),    # Privacy Policy (Meta)
    path("admin/", admin.site.urls),                   # адмінка
    path("ai/", include(("ai.urls", "ai"), namespace="ai")),  # AI namespace
    path("analytics/", include("analytics.urls")),     # маршрути аналітики
    path("api/", include(router.urls)),                # API маршрути
]

# Bio-сторінки для посилання в профілі: /tiktok/, /instagram/, /facebook/, …
urlpatterns += [
    path(f"{platform}/", bio_page, {"platform": platform}, name=f"{platform}_bio")
    for platform in settings.BIO_PLATFORMS
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
