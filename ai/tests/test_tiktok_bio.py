"""
Тести етапу 2 TikTok:
- генерація партнерського посилання (aliexpress.affiliate.link.generate);
- ensure_tiktok_link створює посилання один раз;
- /products/<id>/buy/?src=tiktok веде на посилання TikTok;
- публічна сторінка /tiktok/ і пошук за номером;
- «Generate Video» створює посилання для TikTok.

Реальних запитів до AliExpress немає.
"""
from unittest import mock

import pytest
from django.contrib.auth.models import User

from ai import aliexpress_service
from ai.aliexpress_service import ensure_tiktok_link, generate_promotion_link
from ai.models import Video
from product_engine.models import Product

TIKTOK_LINK = "https://s.click.aliexpress.com/e/_tiktok"
TELEGRAM_LINK = "https://s.click.aliexpress.com/e/_telegram"


def link_body(link):
    return {
        "aliexpress_affiliate_link_generate_response": {
            "resp_result": {
                "result": {
                    "promotion_links": {
                        "promotion_link": [
                            {"promotion_link": link, "source_value": "x"}
                        ]
                    }
                }
            }
        }
    }


RATE_LIMIT = {"error_response": {"code": "ApiCallLimit", "msg": "slow down"}}


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.SECURE_SSL_REDIRECT = False
    settings.ALIEXPRESS_TIKTOK_TRACKING_ID = "trendai_tiktok"


def make_product(pk_hint="", **kwargs):
    data = dict(
        title=f"Gadget {pk_hint}",
        price=5,
        aliexpress_id="7777",
        affiliate_link=TELEGRAM_LINK,
        image_url="https://img.example.com/g.jpg",
        workflow_status="READY",
    )
    data.update(kwargs)
    return Product.objects.bulk_create([Product(**data)])[0]


@pytest.fixture
def product(db):
    return make_product("A")


# ---------- generate_promotion_link ----------

def test_generate_promotion_link_parses_response():
    with mock.patch.object(
        aliexpress_service,
        "request_promotion_link",
        return_value=link_body(TIKTOK_LINK),
    ) as request:
        link = generate_promotion_link(
            "https://www.aliexpress.com/item/7777.html", "trendai_tiktok"
        )

    assert link == TIKTOK_LINK
    request.assert_called_once_with(
        "https://www.aliexpress.com/item/7777.html", "trendai_tiktok"
    )


@mock.patch.object(aliexpress_service.time, "sleep")
def test_generate_promotion_link_retries_on_rate_limit(sleep):
    with mock.patch.object(
        aliexpress_service,
        "request_promotion_link",
        side_effect=[RATE_LIMIT, link_body(TIKTOK_LINK)],
    ) as request:
        assert generate_promotion_link("u", "t") == TIKTOK_LINK

    assert request.call_count == 2
    sleep.assert_called_once()


def test_generate_promotion_link_error_returns_none(capsys):
    error = {"error_response": {"code": "InvalidParameter", "msg": "bad url"}}

    with mock.patch.object(
        aliexpress_service, "request_promotion_link", return_value=error
    ):
        assert generate_promotion_link("u", "t") is None

    assert "bad url" in capsys.readouterr().out


# ---------- ensure_tiktok_link ----------

def test_ensure_tiktok_link_generates_once(product):
    with mock.patch.object(
        aliexpress_service,
        "generate_promotion_link",
        return_value=TIKTOK_LINK,
    ) as generate:
        assert ensure_tiktok_link(product) == TIKTOK_LINK
        assert ensure_tiktok_link(product) == TIKTOK_LINK

    generate.assert_called_once_with(
        "https://www.aliexpress.com/item/7777.html", "trendai_tiktok"
    )
    product.refresh_from_db()
    assert product.tiktok_link == TIKTOK_LINK


@pytest.mark.parametrize("behaviour", ["none", "exception"])
def test_ensure_tiktok_link_failure_is_safe(product, behaviour):
    kwargs = (
        {"return_value": None}
        if behaviour == "none"
        else {"side_effect": RuntimeError("network down")}
    )

    with mock.patch.object(
        aliexpress_service, "generate_promotion_link", **kwargs
    ):
        assert ensure_tiktok_link(product) is None

    product.refresh_from_db()
    assert product.tiktok_link is None


def test_ensure_tiktok_link_skips_without_aliexpress_id(db):
    product = make_product("B", aliexpress_id=None)

    with mock.patch.object(
        aliexpress_service, "generate_promotion_link"
    ) as generate:
        assert ensure_tiktok_link(product) is None

    generate.assert_not_called()


# ---------- Кнопка Buy ----------

def test_buy_from_tiktok_uses_tiktok_link(client, db):
    product = make_product("C", tiktok_link=TIKTOK_LINK)

    response = client.get(f"/products/{product.pk}/buy/?src=tiktok")

    assert response.status_code == 302
    assert response.url == TIKTOK_LINK


def test_buy_from_tiktok_falls_back_to_affiliate_link(client, product):
    response = client.get(f"/products/{product.pk}/buy/?src=tiktok")

    assert response.url == TELEGRAM_LINK


def test_buy_without_src_unchanged(client, db):
    product = make_product("D", tiktok_link=TIKTOK_LINK)

    response = client.get(f"/products/{product.pk}/buy/")

    assert response.url == TELEGRAM_LINK


# ---------- Сторінка /tiktok/ ----------

@pytest.fixture
def with_video(db):
    product = make_product("Video")
    Video.objects.create(product=product, status="READY", video_path="x.mp4")
    return product


def test_tiktok_page_public_lists_products_with_video(client, with_video, db):
    without_video = make_product("NoVideo")

    response = client.get("/tiktok/")
    html = response.content.decode()

    assert response.status_code == 200
    assert f'<div class="number">{with_video.pk}</div>' in html
    assert f"/products/{with_video.pk}/buy/?src=tiktok" in html
    # Публічна сторінка без внутрішнього меню адмінки
    assert "/admin/" not in html
    assert f"/products/{without_video.pk}/buy/" not in html


def test_tiktok_page_search_by_number(client, with_video):
    response = client.get(f"/tiktok/?n=%23{with_video.pk}")
    html = response.content.decode()

    assert response.status_code == 200
    assert response.context["found"] == with_video
    assert "border:2px solid #84cc16" in html


def test_tiktok_page_search_not_found(client, with_video):
    response = client.get("/tiktok/?n=99999999")

    assert response.context["not_found"] is True
    assert b"not found" in response.content


def test_tiktok_page_search_non_numeric(client, with_video):
    response = client.get("/tiktok/?n=abc")

    assert response.status_code == 200
    assert response.context["not_found"] is True


# ---------- Generate Video створює посилання TikTok ----------

@mock.patch.object(
    aliexpress_service, "ensure_tiktok_link", return_value=TIKTOK_LINK
)
@mock.patch("ai.services.generate_and_save_video", return_value=None)
def test_generate_video_creates_tiktok_link(generate, ensure, client, product):
    user = User.objects.create_user(username="editor", password="pass-12345")
    client.force_login(user)

    response = client.post(f"/ai/video/generate/{product.pk}/")

    assert response.status_code == 302
    generate.assert_called_once_with(product)
    ensure.assert_called_once_with(product)
