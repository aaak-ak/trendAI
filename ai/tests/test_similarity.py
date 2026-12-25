"""
Схожі товари (product_engine/similarity.py): той самий виріб від різних
продавців AliExpress має інший product_id, але схожу назву або те саме фото.
"""
from types import SimpleNamespace

import pytest

from product_engine import similarity


@pytest.mark.parametrize("a, b", [
    ("Silicone Suction Phone Holder Mat", "Silicone Suction Phone Holder Mats Hands Free 2026"),
    ("Magnetic Cable Organizer Desk Clip", "NEW Magnetic Cable Organizer Desk Clips for Home"),
])
def test_similar_titles(a, b):
    assert similarity.is_similar(a, "", b, "")


@pytest.mark.parametrize("a, b", [
    ("Silicone Suction Phone Holder Mat", "Wireless Car Charger Phone Holder"),
    ("LED Strip Lights RGB", "Car Air Pump Tire Inflator"),
])
def test_different_titles(a, b):
    assert not similarity.is_similar(a, "", b, "")


def test_same_photo_from_different_cdn_is_similar():
    assert similarity.is_similar(
        "Thing A", "https://ae01.alicdn.com/kf/Sabc123.jpg",
        "Totally other words", "https://ae-pic-a1.aliexpress-media.com/kf/Sabc123.jpg_220x220.jpg",
    )


def test_empty_titles_are_not_similar():
    assert not similarity.is_similar("", "", "", "")


def test_dedupe_keeps_first_of_group():
    items = [
        SimpleNamespace(title="Silicone Suction Phone Holder Mat", image_url="a.jpg"),
        SimpleNamespace(title="Car Air Pump Tire Inflator", image_url="b.jpg"),
        SimpleNamespace(title="Silicone Suction Phone Holder Mats", image_url="c.jpg"),
    ]

    kept = similarity.dedupe_products(items)

    assert kept == items[:2]
