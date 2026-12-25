"""
Публічні сторінки й короткі посилання:
- вітрина / : свіжі товари з відео, пошук за номером → сторінка товару;
- короткий лінк /253/ : сторінка товару з кнопкою на AliExpress
  (платформа з ?src= лише з відомих), перегляди без ботів;
- рядок товару в підписах без «#» з коротким посиланням;
- дія адмінки перегенерує контент одним запитом.
"""
from unittest import mock

import pytest
from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import User
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory

from ai.models import Content, Video
from analytics.models import Analytics
from product_engine import links
from product_engine.admin import ProductAdmin, generate_ai_content
from product_engine.models import Product

LINK = "https://s.click.aliexpress.com/e/_deal"
BROWSER = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.SECURE_SSL_REDIRECT = False
    settings.SITE_URL = "https://www.tendai.site"
    settings.SHORT_LINK_HOST = ""


def make_product(title="Phone Mat", video=True, **kwargs):
    data = dict(title=title, price=5, affiliate_link=LINK,
                image_url=f"https://img.example.com/{title.replace(' ', '_')}.jpg")
    data.update(kwargs)
    product = Product.objects.bulk_create([Product(**data)])[0]

    if video:
        Video.objects.create(product=product, status="READY", video_path="x.mp4")

    return product


# ---------- Короткі посилання й підписи ----------

def test_short_link_from_site_url():
    assert links.short_link(253) == "www.tendai.site/253"


def test_short_link_host_override(settings):
    settings.SHORT_LINK_HOST = "trend.deals/"
    assert links.short_link(7) == "trend.deals/7"


def test_caption_line_has_no_hashtag():
    line = links.caption_line(253)
    assert line == "🛒 Product 253 → www.tendai.site/253 (link in bio)"
    assert "#" not in line


def test_caption_line_without_site(settings):
    settings.SITE_URL = ""
    assert links.caption_line(5) == "🛒 Product 5 — link in bio"


# ---------- Вітрина ----------

@pytest.mark.django_db
def test_storefront_lists_products_with_video(client):
    shown = make_product("Shown")
    hidden = make_product("Hidden", video=False)

    html = client.get("/").content.decode()

    assert f"/products/{shown.pk}/buy/" in html
    assert f"/{shown.pk}/" in html
    assert f"/products/{hidden.pk}/buy/" not in html
    assert "Privacy Policy" in html


@pytest.mark.django_db
def test_storefront_shows_similar_products_once(client):
    # 243 і 244: той самий виріб від різних продавців
    older = make_product("Silicone Suction Phone Holder Mat")
    newer = make_product("Silicone Suction Phone Holder Mats Hands Free")

    html = client.get("/").content.decode()

    assert f"/products/{newer.pk}/buy/" in html
    assert f"/products/{older.pk}/buy/" not in html
    # Обидва номери працюють — старі відео не ламаються
    assert client.get(f"/{older.pk}/").status_code == 200


@pytest.mark.django_db
def test_bio_hides_similar_to_found(client):
    older = make_product("Silicone Suction Phone Holder Mat")
    newer = make_product("Silicone Suction Phone Holder Mats Hands Free")

    html = client.get(f"/instagram/?n={older.pk}").content.decode()

    assert f"/products/{older.pk}/buy/?src=instagram" in html
    assert f"/products/{newer.pk}/buy/" not in html


@pytest.mark.django_db
@pytest.mark.parametrize("query", ["{pk}", "%23{pk}"])
def test_storefront_search_goes_to_product(client, query):
    product = make_product()

    response = client.get("/?n=" + query.format(pk=product.pk))

    assert response.status_code == 302
    assert response.url == f"/{product.pk}/"


@pytest.mark.django_db
def test_storefront_search_not_found(client):
    response = client.get("/?n=999999")

    assert response.status_code == 200
    assert response.context["not_found"] is True


@pytest.mark.django_db
def test_storefront_handles_hash_in_url(client):
    # tendai.site/#253 — фрагмент обробляє скрипт на сторінці
    assert b'window.location.replace("/" + n + "/")' in client.get("/").content


# ---------- Сторінка товару (короткий лінк) ----------

@pytest.mark.django_db
def test_landing_page(client):
    product = make_product()
    Content.objects.create(
        product=product, hook="h", problem_solution="Sticks anywhere.",
        video_benefits="Washable\nStrong grip",
    )

    response = client.get(f"/{product.pk}/", HTTP_USER_AGENT=BROWSER)
    html = response.content.decode()

    assert response.status_code == 200
    assert product.title in html
    assert "Sticks anywhere." in html
    assert "✅ Washable" in html
    assert f'href="/products/{product.pk}/buy/"' in html
    assert "/admin/" not in html


@pytest.mark.django_db
def test_short_link_without_slash_redirects(client):
    product = make_product()

    response = client.get(f"/{product.pk}")

    assert response.status_code == 301
    assert response.url == f"/{product.pk}/"


@pytest.mark.django_db
@pytest.mark.parametrize("src, expected", [
    ("instagram", "?src=instagram"),
    ("telegram", "?src=telegram"),
    ("evil", ""),
])
def test_landing_passes_only_known_source(client, src, expected):
    product = make_product()

    html = client.get(f"/{product.pk}/?src={src}").content.decode()

    assert f'href="/products/{product.pk}/buy/{expected}"' in html


@pytest.mark.django_db
def test_landing_404_without_affiliate_link(client):
    product = make_product(affiliate_link="")

    assert client.get(f"/{product.pk}/").status_code == 404
    assert client.get("/99999999/").status_code == 404


@pytest.mark.django_db
def test_landing_counts_views_but_not_bots(client):
    product = make_product()

    client.get(f"/{product.pk}/", HTTP_USER_AGENT=BROWSER)
    client.get(f"/{product.pk}/", HTTP_USER_AGENT="facebookexternalhit/1.1")

    assert Analytics.objects.get(product=product).views == 1


# ---------- Дія адмінки ----------

@pytest.mark.django_db
def test_admin_action_regenerates_with_one_request_per_product():
    products = [make_product("A"), make_product("B")]
    request = RequestFactory().post("/admin/")
    request.user = User.objects.create_superuser("boss", "b@example.com", "pass-12345")
    request.session = {}
    request._messages = FallbackStorage(request)

    with mock.patch(
        "ai.aliexpress_service.create_content"
    ) as create:
        generate_ai_content(
            ProductAdmin(Product, AdminSite()), request,
            Product.objects.filter(pk__in=[p.pk for p in products]),
        )

    assert create.call_count == 2
