"""
Тести безпеки TrendAI:
- REST API доступне лише staff-користувачам;
- небезпечні дії вимагають входу;
- дані не змінюються через GET;
- немає суперкористувача за замовчуванням;
- публічні маршрути працюють як раніше.
"""
from unittest import mock

import pytest
from django.contrib.auth.models import User

from analytics.models import Analytics
from product_engine.models import Product

LOGIN_URL = "/admin/login/"


@pytest.fixture(autouse=True)
def _no_ssl_redirect(settings):
    # У продакшн-налаштуваннях увімкнено SECURE_SSL_REDIRECT
    settings.SECURE_SSL_REDIRECT = False


@pytest.fixture
def product(db):
    # bulk_create не викликає post_save, тож AI-сигнали не запускаються
    return Product.objects.bulk_create([
        Product(
            title="Security Test Product",
            price=10,
            affiliate_link="https://example.com/item",
            workflow_status="READY",
        )
    ])[0]


@pytest.fixture
def user(db):
    return User.objects.create_user(username="regular", password="pass-12345")


@pytest.fixture
def staff(db):
    return User.objects.create_user(
        username="staff", password="pass-12345", is_staff=True
    )


def _status(product):
    product.refresh_from_db()
    return product.workflow_status


# ---------- 1. REST API ----------

@pytest.mark.django_db
@pytest.mark.parametrize("url", [
    "/api/products/",
    "/api/analytics/",
    "/api/trends/",
    "/api/trend_candidates/",
    "/ai/api/content/",
])
def test_api_anonymous_forbidden(client, url):
    assert client.get(url).status_code == 403


@pytest.mark.django_db
def test_api_anonymous_cannot_create(client):
    response = client.post(
        "/api/products/", {"title": "x", "price": "1.00"}
    )
    assert response.status_code == 403
    assert not Product.objects.filter(title="x").exists()


@pytest.mark.django_db
def test_api_anonymous_cannot_delete(client, product):
    response = client.delete(f"/api/products/{product.pk}/")
    assert response.status_code == 403
    assert Product.objects.filter(pk=product.pk).exists()


def test_api_regular_user_forbidden(client, user):
    client.force_login(user)
    assert client.get("/api/products/").status_code == 403


def test_api_staff_allowed(client, staff):
    client.force_login(staff)
    assert client.get("/api/products/").status_code == 200


# ---------- 2. Авторизація для небезпечних дій ----------

@pytest.mark.django_db
@pytest.mark.parametrize("path", [
    "/ai/generate/",
    "/ai/content-hub/",
    "/ai/import-products/",
    "/analytics/dashboard/",
])
def test_internal_pages_require_login(client, path):
    response = client.get(path)
    assert response.status_code == 302
    assert response.url.startswith(LOGIN_URL)


@mock.patch("ai.views.send_to_telegram")
def test_publish_requires_login(send, client, product):
    response = client.post(f"/ai/publish/{product.pk}/")
    assert response.status_code == 302
    assert response.url.startswith(LOGIN_URL)
    send.assert_not_called()
    assert _status(product) == "READY"


@mock.patch("ai.views.send_to_telegram")
def test_bulk_publish_requires_login(send, client, product):
    response = client.post("/ai/bulk-publish/", {"product_ids": [product.pk]})
    assert response.url.startswith(LOGIN_URL)
    send.assert_not_called()
    assert _status(product) == "READY"


def test_mark_winner_requires_login(client, product):
    response = client.post(f"/ai/winner/{product.pk}/")
    assert response.url.startswith(LOGIN_URL)
    assert _status(product) == "READY"


@mock.patch("ai.aliexpress_service.import_products")
def test_import_requires_login(import_products, client, db):
    response = client.post("/ai/import-products/run/", {"keyword": "phone"})
    assert response.url.startswith(LOGIN_URL)
    import_products.assert_not_called()


@mock.patch("ai.views.send_to_telegram")
def test_publish_logged_in_works(send, client, user, product):
    client.force_login(user)
    response = client.post(f"/ai/publish/{product.pk}/")
    assert response.status_code == 302
    send.assert_called_once()
    assert _status(product) == "PUBLISHED"


def test_mark_winner_logged_in_works(client, user, product):
    client.force_login(user)
    client.post(f"/ai/winner/{product.pk}/")
    assert _status(product) == "WINNER"


def test_publish_missing_product_returns_404(client, user):
    client.force_login(user)
    assert client.post("/ai/publish/999999/").status_code == 404


# ---------- 3. Заборона зміни даних через GET ----------

@mock.patch("product_engine.views.send_to_telegram")
def test_product_published_get_not_allowed(send, client, user, product):
    client.force_login(user)
    response = client.get(f"/products/{product.pk}/published/")
    assert response.status_code == 405
    send.assert_not_called()
    assert _status(product) == "READY"


def test_product_winner_get_not_allowed(client, user, product):
    client.force_login(user)
    response = client.get(f"/products/{product.pk}/winner/")
    assert response.status_code == 405
    assert _status(product) == "READY"


@mock.patch("product_engine.views.send_to_telegram")
def test_product_published_anonymous_post_redirects(send, client, product):
    response = client.post(f"/products/{product.pk}/published/")
    assert response.url.startswith(LOGIN_URL)
    send.assert_not_called()


@mock.patch("product_engine.views.send_to_telegram")
def test_product_published_post_works(send, client, user, product):
    client.force_login(user)
    response = client.post(f"/products/{product.pk}/published/")
    assert response.status_code == 302
    send.assert_called_once()
    assert _status(product) == "PUBLISHED"


@mock.patch("ai.views.send_to_telegram")
def test_ai_actions_get_not_allowed(send, client, user, product):
    client.force_login(user)
    assert client.get(f"/ai/publish/{product.pk}/").status_code == 405
    assert client.get(f"/ai/winner/{product.pk}/").status_code == 405
    assert client.get("/ai/bulk-publish/").status_code == 405
    send.assert_not_called()


# ---------- 4. Адміністраторський доступ ----------

@pytest.mark.django_db
def test_no_default_admin_user():
    assert not User.objects.filter(username="admin").exists()


@pytest.mark.django_db
def test_admin_requires_login(client):
    response = client.get("/admin/")
    assert response.status_code == 302
    assert response.url.startswith(LOGIN_URL)


# ---------- 5. OAuth callback не розкриває параметри ----------

@pytest.mark.django_db
def test_callback_removed_and_does_not_echo_code(client):
    response = client.get("/callback/?code=secret123&state=xyz")
    assert response.status_code == 404
    assert b"secret123" not in response.content


# ---------- Публічні маршрути працюють як раніше ----------

@pytest.mark.django_db
def test_health_check_public(client):
    assert client.get("/ping/").status_code == 200


@pytest.mark.django_db
def test_home_public(client):
    # Публічна вітрина, без внутрішнього меню
    response = client.get("/")
    assert response.status_code == 200
    assert b"/admin/" not in response.content


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/dashboard/", "/products/"])
def test_dashboard_requires_login(client, path):
    response = client.get(path)
    assert response.status_code == 302
    assert response.url.startswith(LOGIN_URL)


def test_dashboard_for_logged_in(client, user, product):
    client.force_login(user)
    response = client.get("/dashboard/")
    assert response.status_code == 200
    assert product.title.encode() in response.content


def test_product_detail_anonymous_goes_to_public_page(client, product):
    response = client.get(f"/products/{product.pk}/")
    assert response.status_code == 302
    assert response.url == f"/{product.pk}/"


def test_product_detail_shows_actions_for_logged_in(client, user, product):
    client.force_login(user)
    response = client.get(f"/products/{product.pk}/")
    assert b"Mark as Published" in response.content


def test_buy_product_public_counts_click(client, product):
    response = client.get(f"/products/{product.pk}/buy/")
    assert response.status_code == 302
    assert response.url == "https://example.com/item"
    assert Analytics.objects.get(product=product).clicks == 1
