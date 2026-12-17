"""
Тести імпорту AliExpress:
- Tracking ID передається в API;
- зберігається партнерське посилання (promotion_link);
- імпортуються всі знайдені товари, а не лише перший;
- лічильники imported / updated / skipped коректні;
- без Tracking ID імпорт зупиняється.

Реальні запити до AliExpress та AI не виконуються (усе замінено заглушками).
"""
from unittest import mock

import pytest

from ai import aliexpress_service
from ai.aliexpress_service import AliExpressConfigError, import_products
from product_engine.models import Product

TRACKING_ID = "trendai_test"


def make_item(n, promotion_link=True):
    item = {
        "product_id": 1000 + n,
        "product_title": f"Test product {n}",
        "sale_price": "12.50",
        "original_price": "20.00",
        "product_main_image_url": f"https://img.example.com/{n}.jpg",
        "product_detail_url": f"https://www.aliexpress.com/item/{1000 + n}.html",
        "commission_rate": "7.0%",
    }
    if promotion_link:
        item["promotion_link"] = f"https://s.click.aliexpress.com/e/_promo{n}"
    return item


def api_body(items):
    return {
        "aliexpress_affiliate_product_query_response": {
            "resp_result": {
                "result": {
                    "products": {
                        "product": items,
                    }
                }
            }
        }
    }


@pytest.fixture
def aliexpress(settings):
    """
    Заглушки для AliExpress API, AI-генерації та галереї.
    Повертає функцію, що задає відповідь API, і mock клієнта.
    """
    settings.ALIEXPRESS_TRACKING_ID = TRACKING_ID

    client = mock.Mock()

    with mock.patch.object(
        aliexpress_service, "get_client", return_value=client
    ), mock.patch.object(
        aliexpress_service, "generate_initial_content"
    ) as generate_content, mock.patch.object(
        aliexpress_service, "import_product_images", return_value=0
    ):

        def set_items(items):
            client.execute.return_value = mock.Mock(body=api_body(items))

        yield mock.Mock(
            set_items=set_items,
            client=client,
            generate_content=generate_content,
        )


@pytest.mark.django_db
def test_tracking_id_sent_to_api(aliexpress):
    aliexpress.set_items([make_item(1)])

    import_products("phone")

    request = aliexpress.client.execute.call_args[0][0]
    assert request._api_params["tracking_id"] == TRACKING_ID


@pytest.mark.django_db
def test_affiliate_link_is_promotion_link(aliexpress):
    aliexpress.set_items([make_item(1)])

    import_products("phone")

    product = Product.objects.get(aliexpress_id="1001")
    assert product.affiliate_link == "https://s.click.aliexpress.com/e/_promo1"
    assert "aliexpress.com/item" not in product.affiliate_link


@pytest.mark.django_db
def test_all_found_products_are_imported(aliexpress):
    aliexpress.set_items([make_item(1), make_item(2), make_item(3)])

    result = import_products("phone")

    assert result == {
        "found": 3, "imported": 3, "updated": 0, "skipped": 0, "failed": 0
    }
    assert Product.objects.filter(platform="AliExpress").count() == 3
    assert aliexpress.generate_content.call_count == 3


@pytest.mark.django_db
def test_reimport_updates_existing_and_their_links(aliexpress):
    aliexpress.set_items([make_item(1), make_item(2), make_item(3)])
    import_products("phone")

    # Старий товар з непартнерським посиланням
    Product.objects.filter(aliexpress_id="1001").update(
        affiliate_link="https://www.aliexpress.com/item/1001.html"
    )

    result = import_products("phone")

    assert result == {
        "found": 3, "imported": 0, "updated": 3, "skipped": 0, "failed": 0
    }
    product = Product.objects.get(aliexpress_id="1001")
    assert product.affiliate_link == "https://s.click.aliexpress.com/e/_promo1"
    # Контент повторно не генерується
    assert aliexpress.generate_content.call_count == 3


@pytest.mark.django_db
def test_items_without_promotion_link_are_skipped(aliexpress):
    aliexpress.set_items([make_item(1), make_item(2, promotion_link=False)])

    result = import_products("phone")

    assert result == {
        "found": 2, "imported": 1, "updated": 0, "skipped": 1, "failed": 0
    }
    assert not Product.objects.filter(aliexpress_id="1002").exists()


@pytest.mark.django_db
def test_long_promotion_link_is_saved(aliexpress):
    long_link = "https://s.click.aliexpress.com/e/_promo?" + "a" * 1500
    item = make_item(1)
    item["promotion_link"] = long_link
    aliexpress.set_items([item])

    result = import_products("phone")

    assert result["imported"] == 1
    product = Product.objects.get(aliexpress_id="1001")
    assert product.affiliate_link == long_link


@pytest.mark.django_db
def test_one_failing_product_does_not_stop_import(aliexpress):
    bad = make_item(2)
    bad["sale_price"] = "not-a-price"  # помилка при збереженні
    aliexpress.set_items([make_item(1), bad, make_item(3)])

    result = import_products("phone")

    assert result == {
        "found": 3, "imported": 2, "updated": 0, "skipped": 0, "failed": 1
    }
    assert Product.objects.filter(aliexpress_id="1001").exists()
    assert not Product.objects.filter(aliexpress_id="1002").exists()
    assert Product.objects.filter(aliexpress_id="1003").exists()


@pytest.mark.django_db
def test_missing_tracking_id_stops_import(aliexpress, settings):
    settings.ALIEXPRESS_TRACKING_ID = None
    aliexpress.set_items([make_item(1)])

    with pytest.raises(AliExpressConfigError):
        import_products("phone")

    aliexpress.client.execute.assert_not_called()
    assert not Product.objects.filter(aliexpress_id="1001").exists()
