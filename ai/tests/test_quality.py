"""
Фільтр невдалих товарів за назвою (product_engine/quality.py):
- реальні назви з продакшну: сміття відсікається, корисні товари — ні;
- ціле слово: "bra" не чіпає "bracket", "teen" — "canteen";
- пайплайн не бере такі товари; вітрина й sitemap їх не показують,
  але сторінка за номером працює.
"""
from unittest import mock

import pytest

from ai import aliexpress_service, pipeline
from ai.models import Video
from product_engine.models import Product
from product_engine.quality import blocked_word, is_blocked

JUNK = [
    "for Huawei Smart Sports Watch GT1 motherboard FTN-B19 power on return "
    "button component accessories",
    "64G car USB new songs 2026 DJ Chinese MP3 classic music",
    "Official Merch Karin Arkria Laniaitte Tiara Anime Character Printed Mouse Pad",
    "Love and Deepspace Sylus Tamagotchi Smart Character Custom-made Card Chip",
    "New Teenage Girls Casual Pajama Set Short Sleeves Shorts Two-piece Set",
    "Hello Kitty Phone Case",
]

GOOD = [
    "Car Seat Back Organizer 10 Storage Pockets with Touch Screen Tablet "
    "Holder Protector for Kids Children Car Accessories",
    "Electric Cleaning Brush With 3 Replaceable Brush Heads Household Cordless",
    "Smart Home 1m Electric Foldable Drying Rack for Drying Pants",
    "Wall Mount Phone Holder Universal Cell Phone Storage Rack Bracket",
    "Stainless Steel Canteen Water Bottle",
    "Address Label Holder for Mailbox",
    "Cute Mushroom Table Lamp, Touch Control 3 Colors Dimmable",
    "Women's yoga elastic headband with polka dots",
]


@pytest.mark.parametrize("title", JUNK)
def test_junk_titles_are_blocked(title):
    assert is_blocked(title)


@pytest.mark.parametrize("title", GOOD)
def test_good_titles_pass(title):
    assert blocked_word(title) is None


def test_blocked_word_reports_match():
    assert blocked_word("Anime Mouse Pad") == "anime"
    assert blocked_word("") is None
    assert blocked_word(None) is None


def test_extra_words_from_settings(settings):
    settings.PIPELINE_BLOCKED_WORDS = ["fidget"]

    assert is_blocked("Fidget Spinner")
    assert not is_blocked("Anime Mouse Pad")


def test_empty_list_blocks_nothing(settings):
    settings.PIPELINE_BLOCKED_WORDS = []

    assert not is_blocked("Anime Mouse Pad")


# ---------- Пайплайн ----------

def _item(product_id, title):
    return {
        "product_id": product_id,
        "title": title,
        "price": "12.50",
        "image": f"https://img.example.com/S{product_id}.jpg",
        "promotion_link": f"https://s.click.aliexpress.com/e/_{product_id}",
        "commission_rate": "7.0%",
        "volume": "500",
        "rating": "97.0%",
    }


@pytest.mark.django_db
def test_pipeline_skips_blocked_titles():
    items = [
        _item(1, "Anime Character Mouse Pad Gaming"),
        _item(2, "Magnetic Spice Rack for Fridge"),
        _item(3, "Watch motherboard replacement"),
    ]

    with mock.patch.object(aliexpress_service, "search_products", return_value=items):
        candidates, errors = pipeline.select_candidates(["kitchen"], limit=5)

    assert [c[2]["product_id"] for c in candidates] == [2]
    assert errors == []


# ---------- Публічні сторінки ----------

@pytest.fixture
def public_products(db, settings):
    settings.SECURE_SSL_REDIRECT = False
    settings.SITE_URL = "https://www.trendaideals.com"

    def make(title):
        product = Product.objects.bulk_create([
            Product(title=title, price=5, affiliate_link="https://s.click.aliexpress.com/e/_x")
        ])[0]
        Video.objects.create(product=product, status="READY", video_path="x.mp4")
        return product

    return make("Magnetic Spice Rack for Fridge"), make("Anime Character Mouse Pad")


def test_storefront_and_sitemap_hide_blocked(client, public_products):
    good, junk = public_products

    storefront = client.get("/").context["products"]
    sitemap = client.get("/sitemap.xml").content.decode()

    assert good in storefront and junk not in storefront
    assert f"/{good.pk}/</loc>" in sitemap
    assert f"/{junk.pk}/</loc>" not in sitemap


def test_blocked_product_page_still_opens_by_number(client, public_products):
    _, junk = public_products

    assert client.get(f"/{junk.pk}/").status_code == 200
