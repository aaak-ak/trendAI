"""
Схожі товари (той самий виріб від різних продавців AliExpress).

На AliExpress один товар продають десятки магазинів під різними
product_id — перевірка за aliexpress_id таких дублікатів не ловить.
Дублікат, якщо:
- те саме головне фото (однакове ім'я файлу зображення), або
- назви збігаються щонайменше на TITLE_SIMILARITY (Jaccard за словами).
"""
import re
from urllib.parse import urlparse

TITLE_SIMILARITY = 0.7

# Слова, що є майже в кожній назві AliExpress і нічого не кажуть про товар
STOPWORDS = {
    "and", "for", "with", "the", "new", "hot", "sale", "free", "shipping",
    "high", "quality", "mini", "portable", "pcs", "set", "pc", "piece",
    "2023", "2024", "2025", "2026", "2027", "original", "fashion", "style",
    "women", "men", "home", "use", "from", "to", "of", "in", "on", "a",
}

_WORD = re.compile(r"[a-z0-9]+")


def _singular(word):
    # clips → clip, holders → holder (але не glass → glas)
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def title_words(title):
    words = _WORD.findall((title or "").lower())
    return {
        _singular(w) for w in words
        if len(w) >= 2 and w not in STOPWORDS and not w.isdigit()
    }


def image_key(url):
    """Ім'я файлу головного фото без розміру/формату: однакове в різних продавців."""
    if not url:
        return ""

    name = urlparse(str(url)).path.rsplit("/", 1)[-1].lower()
    # Sxxxx.jpg_220x220.jpg → sxxxx
    return name.split(".", 1)[0]


def title_similarity(a, b):
    words_a, words_b = title_words(a), title_words(b)

    if not words_a or not words_b:
        return 0.0

    return len(words_a & words_b) / len(words_a | words_b)


def is_similar(title_a, image_a, title_b, image_b):
    key_a, key_b = image_key(image_a), image_key(image_b)

    if key_a and key_a == key_b:
        return True

    return title_similarity(title_a, title_b) >= TITLE_SIMILARITY


def has_similar(title, image, others):
    """Чи є серед others ((title, image), …) схожий товар."""
    return any(
        is_similar(title, image, other_title, other_image)
        for other_title, other_image in others
    )


def find_similar(title, image, others):
    """Перший схожий із others ((title, image, obj), …) або None."""
    for other_title, other_image, obj in others:
        if is_similar(title, image, other_title, other_image):
            return obj

    return None


def dedupe_products(products):
    """Лише перший товар із кожної групи схожих (порядок збережено)."""
    kept = []

    for product in products:
        if find_similar(
            product.title, product.image_url,
            ((p.title, p.image_url, p) for p in kept),
        ) is None:
            kept.append(product)

    return kept
