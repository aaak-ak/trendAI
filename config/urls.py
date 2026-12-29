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
ROBOTS_DISALLOW = [
    "/products/", "/admin/", "/dashboard/", "/ai/", "/api/", "/analytics/",
]


def _site_root(request):
    return settings.SITE_URL or request.build_absolute_uri("/").rstrip("/")


def robots_txt(request):
    lines = ["User-agent: *"]
    lines += [f"Disallow: {path}" for path in ROBOTS_DISALLOW]
    lines += ["", f"Sitemap: {_site_root(request)}/sitemap.xml", ""]

    return HttpResponse("\n".join(lines), content_type="text/plain")


SITEMAP_LIMIT = 5000


def sitemap_xml(request):
    """
    Карта сайту для пошуковиків: вітрина, bio-сторінки й сторінки
    товарів (/253/) — лише ті, що показуються публічно (є відео).
    """
    from xml.sax.saxutils import escape

    from product_engine.quality import is_blocked
    from product_engine.views import public_products

    root = _site_root(request)
    paths = ["/"] + [f"/{platform}/" for platform in settings.BIO_PLATFORMS]
    paths += [
        f"/{pk}/"
        for pk, title in public_products().values_list("pk", "title")[:SITEMAP_LIMIT]
        if not is_blocked(title)
    ]

    body = "".join(f"<url><loc>{escape(root + path)}</loc></url>" for path in paths)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{body}</urlset>"
    )

    return HttpResponse(xml, content_type="application/xml")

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
    path("sitemap.xml", sitemap_xml),                  # карта сайту (Google)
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
