"""
Аналітика заробітку: замовлення через наші партнерські посилання.

- sync_orders(): бере звіт AliExpress (aliexpress.affiliate.order.list)
  за останні EARNINGS_SYNC_DAYS днів по всіх статусах і оновлює
  AffiliateOrder. Відповідь 405 «The result is empty» = замовлень немає.
- build_report(): ранковий звіт для Telegram (вчора + 30 днів + топ
  + кліки людей і конверсія).
- summary(): цифри для сторінки /ai/earnings/ (з таблицею платформ).
- Кліки — події ClickEvent (analytics/tracking.py), без ботів.

Платформа визначається з tracking ID (telegram, tiktok, instagram…).
Поля замовлення читаються з кількох можливих назв, а вся відповідь
зберігається в raw — точні назви видно на першому реальному замовленні.
"""
import html
import time
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count, Sum
from django.utils import timezone

from ai.models import AffiliateOrder
from product_engine.models import Product

# AliExpress рахує час замовлень за тихоокеанським часом
ALIEXPRESS_TZ = ZoneInfo("America/Los_Angeles")
KYIV_TZ = ZoneInfo("Europe/Kyiv")
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

PAGE_SIZE = 50
MAX_PAGES = 20
REQUEST_PAUSE = 1.0

EMPTY_RESULT_CODE = 405

# Можливі назви полів у відповіді (перша непорожня перемагає)
FIELD_NAMES = {
    "order_id": ("order_id", "parent_order_number", "order_number"),
    "item_id": ("sub_order_id", "item_id", "sub_order_number"),
    "tracking_id": ("tracking_id",),
    "product_id": ("product_id",),
    "product_title": ("product_title",),
    "status": ("order_status", "status"),
    "paid_amount": ("paid_amount", "estimated_paid_amount", "order_amount"),
    "finished_commission": ("estimated_finished_commission", "finished_commission"),
    "paid_commission": ("estimated_paid_commission", "paid_commission", "commission"),
    "currency": ("settled_currency", "currency", "paid_currency"),
    "time": ("paid_time", "created_time", "order_time"),
}


class EarningsError(Exception):
    """Звіт AliExpress недоступний (помилка API, а не «немає замовлень»)."""


# ---------- Розбір відповіді ----------

def _field(item, name):
    for key in FIELD_NAMES[name]:
        value = item.get(key)

        if value not in (None, ""):
            return value

    return None


def _decimal(value):
    if value in (None, ""):
        return None

    try:
        return Decimal(str(value).replace(",", "")).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def _parse_time(value):
    if not value:
        return None

    try:
        naive = datetime.strptime(str(value)[:19], TIME_FORMAT)
    except ValueError:
        return None

    return naive.replace(tzinfo=ALIEXPRESS_TZ)


def platform_for_tracking_id(tracking_id):
    """telegram / tiktok / instagram / … або other."""
    if not tracking_id:
        return "other"

    known = {
        getattr(settings, "ALIEXPRESS_TRACKING_ID", None): "telegram",
        getattr(settings, "ALIEXPRESS_TIKTOK_TRACKING_ID", None): "tiktok",
        getattr(settings, "ALIEXPRESS_SITE_TRACKING_ID", None): "site",
    }

    for platform, config in getattr(settings, "BIO_PLATFORMS", {}).items():
        if config.get("tracking_id"):
            known[config["tracking_id"]] = platform

    known.pop(None, None)
    known.pop("", None)

    return known.get(tracking_id, "other")


def parse_order(item, status_hint=""):
    """dict із полями AffiliateOrder (без product) або None."""
    if not isinstance(item, dict):
        return None

    order_id = _field(item, "order_id")

    if not order_id:
        return None

    order_id = str(order_id)
    product_id = str(_field(item, "product_id") or "")
    item_id = str(_field(item, "item_id") or product_id or "")
    status = str(_field(item, "status") or status_hint)

    # Нараховану комісію беремо, коли вона вже є; інакше — очікувану
    commission = _decimal(_field(item, "finished_commission"))
    if commission is None or (
        commission == 0 and status != AffiliateOrder.STATUS_SETTLED
    ):
        commission = _decimal(_field(item, "paid_commission")) or commission

    tracking_id = str(_field(item, "tracking_id") or "")

    return {
        "order_key": f"{order_id}:{item_id}"[:100],
        "order_id": order_id[:50],
        "tracking_id": tracking_id[:100],
        "platform": platform_for_tracking_id(tracking_id),
        "aliexpress_product_id": product_id[:50],
        "product_title": str(_field(item, "product_title") or "")[:500],
        "status": status[:50],
        "paid_amount": _decimal(_field(item, "paid_amount")),
        "commission": commission,
        "currency": str(_field(item, "currency") or "")[:10],
        "ordered_at": _parse_time(_field(item, "time")),
        "raw": item,
    }


def extract_orders(body):
    """
    (список замовлень, total) з відповіді API.
    Порожній результат (405) — ([], 0). Помилка API — EarningsError.
    """
    from ai.aliexpress_service import _describe_api_response

    if not isinstance(body, dict):
        raise EarningsError(f"Unexpected response: {type(body).__name__}")

    if "error_response" in body:
        raise EarningsError(
            f"AliExpress error: {_describe_api_response(body, 300)}"
        )

    response = body.get("aliexpress_affiliate_order_list_response") or {}
    resp = response.get("resp_result") or {}
    code = resp.get("resp_code")

    if str(code) == str(EMPTY_RESULT_CODE):
        return [], 0

    if str(code) != "200":
        raise EarningsError(
            f"AliExpress resp_code {code}: {resp.get('resp_msg')}"
        )

    result = resp.get("result") or {}
    orders = (result.get("orders") or {}).get("order") or []

    if isinstance(orders, dict):
        orders = [orders]

    total = result.get("total_record_count")

    try:
        total = int(total)
    except (TypeError, ValueError):
        total = len(orders)

    return orders, total


# ---------- Запит і синхронізація ----------

def request_orders(start_time, end_time, status, page_no):
    from iop.base import IopRequest

    from ai.aliexpress_service import get_client

    request = IopRequest("aliexpress.affiliate.order.list")
    request.add_api_param("start_time", start_time)
    request.add_api_param("end_time", end_time)
    request.add_api_param("status", status)
    request.add_api_param("page_no", str(page_no))
    request.add_api_param("page_size", str(PAGE_SIZE))

    return get_client().execute(request).body


def _fetch_status(status, start_time, end_time):
    from ai.aliexpress_service import _call_with_rate_limit_retry

    items = []

    for page_no in range(1, MAX_PAGES + 1):
        body = _call_with_rate_limit_retry(
            request_orders, start_time, end_time, status, page_no,
            label=f"orders {status} p{page_no}",
        )
        orders, total = extract_orders(body)
        items.extend(orders)

        if len(orders) < PAGE_SIZE or len(items) >= total:
            break

        time.sleep(REQUEST_PAUSE)

    return items


def sync_orders(days=None, now=None):
    """
    Оновлює AffiliateOrder за останні days днів.
    Повертає {"fetched", "created", "updated", "errors"}.
    Якщо впали всі статуси — EarningsError.
    """
    days = days or getattr(settings, "EARNINGS_SYNC_DAYS", 30)
    now = (now or timezone.now()).astimezone(ALIEXPRESS_TZ)
    start_time = (now - timedelta(days=days)).strftime(TIME_FORMAT)
    end_time = now.strftime(TIME_FORMAT)

    stats = {"fetched": 0, "created": 0, "updated": 0, "errors": []}
    products = {}

    for index, status in enumerate(AffiliateOrder.STATUSES):
        if index:
            time.sleep(REQUEST_PAUSE)

        try:
            items = _fetch_status(status, start_time, end_time)
        except Exception as e:
            message = f"{status}: {e}"
            print(f"EARNINGS SYNC ERROR: {message}")
            stats["errors"].append(message[:300])
            continue

        for item in items:
            data = parse_order(item, status_hint=status)

            if data is None:
                continue

            stats["fetched"] += 1
            product_id = data["aliexpress_product_id"]

            if product_id and product_id not in products:
                products[product_id] = (
                    Product.objects.filter(aliexpress_id=product_id)
                    .order_by("id")
                    .first()
                )

            data["product"] = products.get(product_id)
            key = data.pop("order_key")

            _, created = AffiliateOrder.objects.update_or_create(
                order_key=key, defaults=data
            )
            stats["created" if created else "updated"] += 1

    if len(stats["errors"]) == len(AffiliateOrder.STATUSES):
        raise EarningsError("; ".join(stats["errors"]))

    return stats


# ---------- Підсумки ----------

def _money(value):
    value = value or Decimal("0")
    sign = "−" if value < 0 else ""
    return f"{sign}${abs(value):.2f}"


def _totals(queryset):
    valid = queryset.exclude(status=AffiliateOrder.STATUS_INVALID)
    totals = valid.aggregate(orders=Count("id"), commission=Sum("commission"))

    return {
        "orders": totals["orders"] or 0,
        "commission": totals["commission"] or Decimal("0"),
        "settled": valid.filter(status=AffiliateOrder.STATUS_SETTLED)
        .aggregate(total=Sum("commission"))["total"] or Decimal("0"),
        "by_platform": list(
            valid.values("platform")
            .annotate(orders=Count("id"), commission=Sum("commission"))
            .order_by("-orders", "platform")
        ),
    }


def _top_products(queryset, limit=5):
    counter = Counter()
    titles = {}

    for order in queryset.exclude(status=AffiliateOrder.STATUS_INVALID):
        key = order.product_id or f"ae:{order.aliexpress_product_id}"
        counter[key] += 1
        titles[key] = order.product_title

    return [
        {
            "product_id": key if isinstance(key, int) else None,
            "title": titles[key],
            "orders": count,
        }
        for key, count in counter.most_common(limit)
    ]


def _since(days, now=None):
    return (now or timezone.now()) - timedelta(days=days)


# ---------- Кліки й конверсія ----------

def uk_plural(number, forms):
    """uk_plural(3, ("клік", "кліки", "кліків")) → "кліки"."""
    if number % 10 == 1 and number % 100 != 11:
        return forms[0]

    if 2 <= number % 10 <= 4 and not 12 <= number % 100 <= 14:
        return forms[1]

    return forms[2]


def clicks_stats(since, until=None):
    """Кліки людей (без ботів): всього, унікальних за добу, по платформах."""
    from analytics.models import ClickEvent

    clicks = ClickEvent.objects.filter(is_bot=False, created_at__gte=since)

    if until is not None:
        clicks = clicks.filter(created_at__lt=until)

    # order_by() — щоб Meta.ordering не зіпсував DISTINCT і GROUP BY
    clicks = clicks.order_by()

    return {
        "clicks": clicks.count(),
        "people": clicks.exclude(visitor_hash="")
        .values("visitor_hash").distinct().count(),
        "by_platform": list(
            clicks.values("platform")
            .annotate(clicks=Count("id"))
            .order_by("-clicks", "platform")
        ),
        "by_merchant": list(
            clicks.values("merchant")
            .annotate(clicks=Count("id"))
            .order_by("-clicks", "merchant")
        ),
    }


def conversion(orders, clicks):
    """Відсоток замовлень від кліків або None, якщо кліків немає."""
    return round(orders * 100 / clicks, 1) if clicks else None


def platform_table(days, now=None):
    """Рядки «платформа: кліки, замовлення, комісія, конверсія»."""
    since = _since(days, now)
    clicks = clicks_stats(since)
    orders = _totals(AffiliateOrder.objects.filter(ordered_at__gte=since))

    rows = {}

    def row(platform):
        return rows.setdefault(platform, {
            "platform": platform,
            "name": platform_name(platform),
            "clicks": 0,
            "orders": 0,
            "commission": Decimal("0"),
        })

    for item in clicks["by_platform"]:
        row(item["platform"])["clicks"] = item["clicks"]

    for item in orders["by_platform"]:
        target = row(item["platform"])
        target["orders"] = item["orders"]
        target["commission"] = item["commission"] or Decimal("0")

    for item in rows.values():
        item["conversion"] = conversion(item["orders"], item["clicks"])

    return {
        "rows": sorted(
            rows.values(), key=lambda r: (-r["clicks"], -r["orders"], r["platform"])
        ),
        "clicks": clicks["clicks"],
        "people": clicks["people"],
        "orders": orders["orders"],
        "conversion": conversion(orders["orders"], clicks["clicks"]),
    }


def summary(now=None):
    """Цифри для сторінки /ai/earnings/."""
    orders = AffiliateOrder.objects.all()
    month = orders.filter(ordered_at__gte=_since(30, now))

    return {
        "week": _totals(orders.filter(ordered_at__gte=_since(7, now))),
        "month": _totals(month),
        "week_table": platform_table(7, now),
        "month_table": platform_table(30, now),
        "top": _top_products(month),
        "recent": list(orders.select_related("product")[:30]),
        "last_sync": orders.order_by("-updated_at")
        .values_list("updated_at", flat=True).first(),
    }


def _yesterday_range(now=None):
    """Учора за Києвом: (початок, кінець)."""
    today = (now or timezone.now()).astimezone(KYIV_TZ).date()
    start = datetime.combine(today - timedelta(days=1), datetime.min.time(), KYIV_TZ)
    return start, start + timedelta(days=1)


MERCHANT_NAMES = {
    "aliexpress": "AliExpress",
    "amazon": "Amazon",
    "ebay": "eBay",
    "walmart": "Walmart",
    "temu": "Temu",
}


def platform_name(platform):
    config = getattr(settings, "BIO_PLATFORMS", {}).get(platform) or {}
    return config.get("name") or (platform or "other").capitalize()


def _platform_line(by_platform, key="orders"):
    return " · ".join(
        f"{platform_name(row['platform'])} {row[key]}" for row in by_platform
    )


def _cost_lines(start, end, month, now=None):
    """
    Витрати вчора і прибуток за 30 днів. Комісія включає ще не нараховані
    замовлення, тож прибуток — оцінка; окремо — з нарахованої комісії.
    """
    from ai.costs import ai_costs, fixed_costs, monthly_fixed_costs

    day_ai = ai_costs(start, end)
    month_ai = ai_costs(_since(30, now))
    fixed_set = monthly_fixed_costs() > 0

    fixed_day = (
        f"постійні {_money(fixed_costs(1))}" if fixed_set else "постійні не задано"
    )
    calls = day_ai["calls"]
    lines = [
        f"🧾 Витрати вчора: AI {_money(day_ai['cost'])} ({calls} "
        f"{uk_plural(calls, ('запит', 'запити', 'запитів'))}) · {fixed_day}"
    ]

    costs = month_ai["cost"] + fixed_costs(30)
    lines.append(
        f"💵 Прибуток 30 днів (оцінка): {_money(month['commission'] - costs)} "
        f"= комісія {_money(month['commission'])} − витрати {_money(costs)}"
    )
    lines.append(
        f"   з нарахованої комісії: {_money(month['settled'] - costs)}"
    )

    unpriced = day_ai["unpriced"]
    if unpriced:
        lines.append(f"⚠️ {unpriced} AI-запит(ів) без ціни моделі — не враховано")

    return lines


def _reels_lines(now=None):
    """Статистика Reels за 7 днів (дані Meta, не оцінки)."""
    from ai.insights import reels_summary

    try:
        summary = reels_summary(days=7, now=now)
    except Exception as e:
        return [f"⚠️ Статистика Reels: {type(e).__name__}"]

    lines = []

    if summary["reels"]:
        line = (
            f"🎬 Reels за 7 днів: {summary['reels']} · "
            f"{summary['views']} переглядів"
        )
        if summary["avg_watch_seconds"] is not None:
            line += f" · сер. перегляд {summary['avg_watch_seconds']} с"
        lines.append(line)

        top = summary["top"]
        if top and top.views:
            lines.append(
                f"   Топ: #{top.publication.product_id} "
                f"({platform_name(top.publication.platform)}) — {top.views}"
            )

    if summary["errors"]:
        lines.append(
            f"⚠️ Статистика Reels недоступна для {summary['errors']}: "
            f"{html.escape(summary['last_error'][:120])}"
        )

    return lines


def build_report(now=None):
    """HTML-текст ранкового звіту для Telegram."""
    start, end = _yesterday_range(now)
    orders = AffiliateOrder.objects.all()

    yesterday = _totals(orders.filter(ordered_at__gte=start, ordered_at__lt=end))
    month_qs = orders.filter(ordered_at__gte=_since(30, now))
    month = _totals(month_qs)

    if not yesterday["orders"]:
        lines = ["💰 Вчора: 0 замовлень"]
    else:
        lines = [
            f"💰 Вчора: {yesterday['orders']} замовл. · "
            f"{_money(yesterday['commission'])} комісії",
            f"   {_platform_line(yesterday['by_platform'])}",
        ]

    if month["orders"]:
        lines.append(
            f"📅 30 днів: {month['orders']} замовл. · "
            f"{_money(month['commission'])} (нараховано {_money(month['settled'])})"
        )

        top = _top_products(month_qs, limit=1)
        if top:
            label = f"#{top[0]['product_id']} " if top[0]["product_id"] else ""
            title = html.escape((top[0]["title"] or "")[:50])
            lines.append(f"🏆 Топ: {label}{title} — {top[0]['orders']}")

    lines.extend(_cost_lines(start, end, month, now))
    lines.extend(_reels_lines(now))

    # Кліки людей учора і конверсія за 30 днів
    day_clicks = clicks_stats(start, end)

    if day_clicks["clicks"]:
        count = day_clicks["clicks"]
        lines.append(
            f"👆 Вчора: {count} {uk_plural(count, ('клік', 'кліки', 'кліків'))}"
            f" · {day_clicks['people']} "
            f"{uk_plural(day_clicks['people'], ('людина', 'людини', 'людей'))}"
            f" ({_platform_line(day_clicks['by_platform'], key='clicks')})"
        )

        merchants = day_clicks["by_merchant"]

        # Лише коли є кліки не тільки на AliExpress (Amazon, eBay…)
        if any(row["merchant"] != "aliexpress" for row in merchants):
            lines.append("🛍 Магазини: " + " · ".join(
                f"{MERCHANT_NAMES.get(row['merchant'], row['merchant'])} {row['clicks']}"
                for row in merchants
            ))

    month_clicks = clicks_stats(_since(30, now))["clicks"]
    month_conversion = conversion(month["orders"], month_clicks)

    if month_conversion is not None:
        lines.append(
            f"📈 Конверсія 30 днів: {month_conversion}% "
            f"({month['orders']} замовл. / {month_clicks} "
            f"{uk_plural(month_clicks, ('клік', 'кліки', 'кліків'))})"
        )

    return "\n".join(lines)


def run_daily_report(now=None):
    """Синхронізація + звіт власнику. Помилка теж приходить у Telegram."""
    from ai.telegram import send_admin_message

    try:
        stats = sync_orders(now=now)
        text = build_report(now=now)

        if stats["errors"]:
            text += f"\n⚠️ Частина звіту недоступна: {len(stats['errors'])} статус(и)"

    except Exception as e:
        print(f"EARNINGS REPORT ERROR: {type(e).__name__}: {e}")
        stats = None
        text = f"❌ Звіт заробітку не вдався: {html.escape(str(e)[:300])}"

    try:
        send_admin_message(text)
    except Exception as e:
        print(f"EARNINGS NOTIFY ERROR: {type(e).__name__}: {e}")

    return stats
