"""
Фільтр невдалих товарів за назвою: запчастини, чужі бренди й персонажі,
одяг з розмірами, заборонене в рекламі (список — settings.PIPELINE_BLOCKED_WORDS).

- Пайплайн не бере такі товари в щоденну добірку.
- Вітрина, bio-сторінки й sitemap їх не показують.
- Сторінка за номером (/253/) працює як і раніше — старі відео не ламаються.
"""
import re
from functools import lru_cache

from django.conf import settings


@lru_cache(maxsize=8)
def _pattern(words):
    if not words:
        return None

    alternatives = "|".join(
        re.escape(word) for word in sorted(words, key=len, reverse=True)
    )

    # Ціле слово чи фраза: "bra" не чіпає "bracket", "dress" — "address"
    return re.compile(rf"(?<![a-z0-9])(?:{alternatives})(?![a-z0-9])", re.IGNORECASE)


def blocked_word(title):
    """Перше заборонене слово в назві або None."""
    words = tuple(getattr(settings, "PIPELINE_BLOCKED_WORDS", ()) or ())
    pattern = _pattern(words)

    if pattern is None or not title:
        return None

    match = pattern.search(str(title))

    return match.group().lower() if match else None


def is_blocked(title):
    return blocked_word(title) is not None
