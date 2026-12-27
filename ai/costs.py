"""
Витрати: AI-запити (оцінка за токенами) і постійні витрати (сервери тощо).

- Кожен запит до Claude записується в AIUsage (лише токени й модель).
- Ціна — оцінка за публічним прайсом Anthropic (USD за 1 млн токенів),
  не рахунок: точна сума — у кабінеті Anthropic.
- Постійні витрати задає MONTHLY_FIXED_COSTS_USD (Railway, Cloudinary,
  домен…); на добу — сума / 30.

Запис витрат ніколи не ламає генерацію контенту.
"""
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db.models import Count, Sum

MILLION = Decimal("1000000")

# USD за 1 млн токенів: input, output, cache read, cache write (5 хв).
# Прайс станом на 2026-11. Haiku 5.5 — ціна для запитів до 100K токенів.
PRICES = {
    "claude-haiku-5-5": ("0.10", "0.50", "0.01", "0.125"),
    "claude-sonnet-5-5": ("2", "10", "0.10", "2.50"),
    "claude-sonnet-5": ("2", "10", "0.20", "2.50"),
    "claude-opus-5-5": ("4", "20", "0.20", "5"),
    "claude-opus-5": ("5", "25", "0.50", "6.25"),
    "claude-opus-4-8": ("5", "25", "0.50", "6.25"),
    "claude-fable-5-2": ("8", "40", "0.20", "10"),
    "claude-fable-5-1": ("10", "50", "1", "12.50"),
}


def _price(model):
    """Ціни моделі; знає й ID з датою (claude-opus-5-5-2026…)."""
    model = (model or "").strip()

    for name in sorted(PRICES, key=len, reverse=True):
        if model == name or model.startswith(name + "-"):
            return [Decimal(value) for value in PRICES[name]]

    return None


def estimate_cost(model, input_tokens=0, output_tokens=0,
                  cache_read_tokens=0, cache_write_tokens=0):
    """Вартість у USD (Decimal) або None, якщо ціна моделі невідома."""
    price = _price(model)

    if price is None:
        return None

    tokens = (input_tokens, output_tokens, cache_read_tokens, cache_write_tokens)

    return sum(
        (Decimal(int(count or 0)) * rate for count, rate in zip(tokens, price)),
        Decimal("0"),
    ) / MILLION


def _int(value):
    try:
        return max(int(value or 0), 0)
    except (TypeError, ValueError):
        return 0


def record_usage(response, requested_model=""):
    """Записує токени відповіді Claude. Будь-яка помилка — лише в лог."""
    try:
        from ai.models import AIUsage

        usage = getattr(response, "usage", None)

        if usage is None:
            return None

        model = getattr(response, "model", None)
        model = model if isinstance(model, str) and model else requested_model

        counts = {
            "input_tokens": _int(getattr(usage, "input_tokens", 0)),
            "output_tokens": _int(getattr(usage, "output_tokens", 0)),
            "cache_read_tokens": _int(getattr(usage, "cache_read_input_tokens", 0)),
            "cache_write_tokens": _int(getattr(usage, "cache_creation_input_tokens", 0)),
        }

        return AIUsage.objects.create(
            model=(model or "unknown")[:100],
            cost_usd=estimate_cost(model, **counts),
            **counts,
        )

    except Exception as e:
        print(f"AI USAGE RECORD ERROR: {type(e).__name__}: {e}")
        return None


def ai_costs(since, until=None):
    """AI за період: запити, сума (USD), запити з невідомою ціною."""
    from ai.models import AIUsage

    usage = AIUsage.objects.filter(created_at__gte=since)

    if until is not None:
        usage = usage.filter(created_at__lt=until)

    totals = usage.order_by().aggregate(calls=Count("id"), cost=Sum("cost_usd"))

    return {
        "calls": totals["calls"] or 0,
        "cost": totals["cost"] or Decimal("0"),
        "unpriced": usage.filter(cost_usd__isnull=True).count(),
    }


def monthly_fixed_costs():
    """MONTHLY_FIXED_COSTS_USD як Decimal; не задано або помилка — 0."""
    raw = str(getattr(settings, "MONTHLY_FIXED_COSTS_USD", "") or "").strip()

    try:
        value = Decimal(raw.replace(",", ".")) if raw else Decimal("0")
    except InvalidOperation:
        return Decimal("0")

    return max(value, Decimal("0"))


def fixed_costs(days):
    """Постійні витрати за days днів (місяць = 30 днів)."""
    return monthly_fixed_costs() * Decimal(days) / Decimal(30)
