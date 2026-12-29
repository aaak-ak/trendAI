"""
Щоденний автоконвеєр:

1. Категорії дня — ротація зі списку PIPELINE_KEYWORDS.
2. Пошук найпродаваніших товарів AliExpress у кожній категорії.
3. Відбір: бал за комісію, продажі й рейтинг; товари, що вже є в базі,
   і невдалі за назвою (запчастини, чужі бренди, одяг — quality.py)
   пропускаються.
4. Топ-N: імпорт (AI-контент на дешевій моделі PIPELINE_AI_MODEL),
   публікація в Telegram, задача на відео + посилання TikTok.

Помилка з одним товаром чи категорією не зупиняє решту.
"""
import math
import re

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from product_engine.models import Product

# Найпродаваніші товари за останній час
SEARCH_SORT = "LAST_VOLUME_DESC"
SEARCH_PAGE_SIZE = 50

# Мінімальний рейтинг (% позитивних відгуків), якщо AliExpress його дає
MIN_RATING = 90.0


# ---------- Категорії дня ----------

def keywords_for_day(day=None, per_day=None, keywords=None):
    """
    Наступні per_day категорій зі списку; щодня — нова порція,
    за кілька днів список проходиться повністю.
    """
    if keywords is None:
        keywords = settings.PIPELINE_KEYWORDS

    keywords = list(keywords)

    if not keywords:
        return []

    per_day = min(per_day or settings.PIPELINE_KEYWORDS_PER_DAY, len(keywords))
    day = day or timezone.localdate()
    start = (day.toordinal() * per_day) % len(keywords)

    return [keywords[(start + i) % len(keywords)] for i in range(per_day)]


# ---------- Бал товару ----------

def _number(value):
    """'7.0%' → 7.0, '1,234' → 1234.0, None/'' → None."""
    if value is None:
        return None

    match = re.search(r"-?\d+(?:\.\d+)?", str(value).replace(",", ""))

    return float(match.group()) if match else None


def score_candidate(item):
    """
    Бал товару або None, якщо товар не підходить.

    бал = комісія % × log10(продажі + 10) × рейтинг (0..1)
    Якщо продажів чи рейтингу немає у відповіді — нейтральні значення.
    """
    price = _number(item.get("price"))

    if price is None or not (
        settings.PIPELINE_MIN_PRICE <= price <= settings.PIPELINE_MAX_PRICE
    ):
        return None

    rating = _number(item.get("rating"))

    if rating is not None and rating < MIN_RATING:
        return None

    commission = _number(item.get("commission_rate")) or 0.0
    volume = _number(item.get("volume")) or 0.0
    rating_factor = rating / 100 if rating is not None else 0.9

    return round(commission * math.log10(volume + 10) * rating_factor, 3)


# ---------- Відбір ----------

def select_candidates(keywords, limit):
    """
    Повертає (кандидати, помилки):
    кандидати — до limit елементів (бал, категорія, item), найкращі першими.
    """
    from ai.aliexpress_service import search_products
    from product_engine.quality import is_blocked

    seen = set()
    candidates = []
    errors = []

    for keyword in keywords:

        try:
            items = search_products(
                keyword, page_size=SEARCH_PAGE_SIZE, sort=SEARCH_SORT
            )

        except Exception as e:
            errors.append(f"search '{keyword}': {type(e).__name__}: {e}")
            continue

        ids = [str(item.get("product_id")) for item in items]

        existing = set(
            Product.objects.filter(aliexpress_id__in=ids)
            .values_list("aliexpress_id", flat=True)
        )

        for item in items:
            product_id = str(item.get("product_id"))

            # Лише нові товари з партнерським посиланням
            if (
                not item.get("promotion_link")
                or product_id in existing
                or product_id in seen
                or is_blocked(item.get("title"))
            ):
                continue

            score = score_candidate(item)

            if score is None:
                continue

            seen.add(product_id)
            candidates.append((score, keyword, item))

    candidates.sort(key=lambda candidate: candidate[0], reverse=True)

    return _drop_similar(candidates, limit), errors


SIMILAR_CHECK_RECENT = 1000


def _drop_similar(candidates, limit):
    """
    Той самий виріб від різних продавців має різні product_id —
    лишаємо найкращого (кандидати вже відсортовані) і пропускаємо
    схожих на вже імпортовані товари.
    """
    from product_engine.similarity import has_similar

    seen = list(
        Product.objects.order_by("-id")
        .values_list("title", "image_url")[:SIMILAR_CHECK_RECENT]
    )
    kept = []

    for candidate in candidates:
        item = candidate[2]
        title, image = item.get("title"), item.get("image")

        if has_similar(title, image, seen):
            continue

        kept.append(candidate)
        seen.append((title, image))

        if len(kept) >= limit:
            break

    return kept


# ---------- Запуск ----------

def run_pipeline(job):
    from ai.aliexpress_service import import_single_product
    from ai.jobs import enqueue_video
    from ai.services import use_ai_model
    from ai.telegram import publish_product

    keywords = keywords_for_day()

    summary = {
        "keywords": keywords,
        "candidates": 0,
        "imported": 0,
        "published": 0,
        "videos_queued": 0,
        "failed": 0,
        "errors": [],
    }

    with use_ai_model(settings.PIPELINE_AI_MODEL):

        candidates, errors = select_candidates(
            keywords, settings.PIPELINE_DAILY_COUNT
        )

        summary["candidates"] = len(candidates)
        summary["errors"].extend(errors)

        for score, keyword, item in candidates:

            try:
                with transaction.atomic():
                    import_single_product(item, item["promotion_link"])

                product = Product.objects.get(
                    aliexpress_id=str(item["product_id"])
                )
                product.scoring_result = score
                product.save(update_fields=["scoring_result"])

            except Exception as e:
                summary["failed"] += 1
                summary["errors"].append(
                    f"import {item.get('product_id')}: {type(e).__name__}: {e}"
                )
                continue

            summary["imported"] += 1

            try:
                publish_product(product)
                summary["published"] += 1

            except Exception as e:
                summary["errors"].append(
                    f"telegram #{product.pk}: {type(e).__name__}: {e}"
                )

            if enqueue_video(product, job.created_by):
                summary["videos_queued"] += 1

    # Обмежуємо розмір, щоб запис Job лишався компактним
    summary["errors"] = [error[:300] for error in summary["errors"][:20]]

    print(f"PIPELINE JOB {job.pk}: {summary}")

    return summary
