"""
Облік витрат: оцінка вартості AI-запитів, запис токенів, постійні
витрати й рядки прибутку в ранковому звіті. Реальних запитів до AI немає.
"""
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

import pytest

from ai import costs, earnings, services
from ai.models import AffiliateOrder, AIUsage

KYIV = ZoneInfo("Europe/Kyiv")
NOW = datetime(2026, 12, 21, 7, 0, tzinfo=KYIV)
YESTERDAY = datetime(2026, 12, 20, 12, 0, tzinfo=KYIV)


def fake_response(model="claude-haiku-5-5", input_tokens=1000, output_tokens=2000,
                  **usage):
    return SimpleNamespace(
        model=model,
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text="ok")],
        usage=SimpleNamespace(
            input_tokens=input_tokens, output_tokens=output_tokens, **usage
        ),
    )


# ---------- Оцінка вартості ----------

def test_estimate_cost_haiku():
    # 1000 × $0.10/1M + 2000 × $0.50/1M = $0.0011
    assert costs.estimate_cost("claude-haiku-5-5", 1000, 2000) == Decimal("0.0011")


def test_estimate_cost_includes_cache_tokens():
    cost = costs.estimate_cost("claude-opus-5-5", 0, 0, 1_000_000, 1_000_000)

    assert cost == Decimal("5.20")


def test_estimate_cost_accepts_dated_model_id():
    assert costs.estimate_cost("claude-opus-5-5-20260401", 1_000_000) == Decimal("4")


def test_estimate_cost_unknown_model_is_none():
    assert costs.estimate_cost("gpt-x", 1000, 1000) is None


# ---------- Запис токенів ----------

@pytest.mark.django_db
def test_record_usage_saves_tokens_and_cost():
    row = costs.record_usage(
        fake_response(cache_read_input_tokens=10, cache_creation_input_tokens=None)
    )

    assert row.model == "claude-haiku-5-5"
    assert (row.input_tokens, row.output_tokens) == (1000, 2000)
    assert (row.cache_read_tokens, row.cache_write_tokens) == (10, 0)
    # 0.0011 + 10 × $0.01/1M; у базі — 6 знаків після коми
    assert row.cost_usd == Decimal("0.0011001")
    row.refresh_from_db()
    assert row.cost_usd == Decimal("0.001100")


@pytest.mark.django_db
def test_record_usage_unknown_model_keeps_tokens_without_cost():
    row = costs.record_usage(fake_response(model="mystery-model"))

    assert row.cost_usd is None
    assert costs.ai_costs(datetime(2000, 1, 1, tzinfo=KYIV))["unpriced"] == 1


@pytest.mark.django_db
def test_record_usage_uses_requested_model_when_response_has_none():
    row = costs.record_usage(fake_response(model=None), "claude-opus-5-5")

    assert row.model == "claude-opus-5-5"


def test_record_usage_never_raises():
    # Без доступу до БД і з дивною відповіддю — лише None
    assert costs.record_usage(object()) is None
    assert costs.record_usage(fake_response()) is None


@pytest.mark.django_db
def test_ask_gpt_records_usage(settings):
    settings.AI_MODEL = "claude-haiku-5-5"
    client = mock.Mock()
    client.messages.create.return_value = fake_response()

    with mock.patch.object(services, "get_ai_client", return_value=client):
        assert services.ask_gpt("hello") == "ok"

    row = AIUsage.objects.get()
    assert row.model == "claude-haiku-5-5"
    assert row.cost_usd == Decimal("0.001100")


@pytest.mark.django_db
def test_ask_gpt_works_when_usage_record_fails(settings):
    settings.AI_MODEL = "claude-haiku-5-5"
    client = mock.Mock()
    client.messages.create.return_value = fake_response()

    with mock.patch.object(services, "get_ai_client", return_value=client), \
         mock.patch.object(AIUsage.objects, "create", side_effect=RuntimeError("db")):
        assert services.ask_gpt("hello") == "ok"


# ---------- Постійні витрати ----------

@pytest.mark.parametrize("raw, monthly", [
    ("", Decimal("0")),
    ("30", Decimal("30")),
    ("12,5", Decimal("12.5")),
    ("abc", Decimal("0")),
    ("-5", Decimal("0")),
])
def test_monthly_fixed_costs(settings, raw, monthly):
    settings.MONTHLY_FIXED_COSTS_USD = raw

    assert costs.monthly_fixed_costs() == monthly


def test_fixed_costs_per_day(settings):
    settings.MONTHLY_FIXED_COSTS_USD = "30"

    assert costs.fixed_costs(1) == Decimal("1")
    assert costs.fixed_costs(30) == Decimal("30")


# ---------- Звіт ----------

def _usage(cost, when):
    row = AIUsage.objects.create(model="claude-haiku-5-5", cost_usd=Decimal(cost))
    AIUsage.objects.filter(pk=row.pk).update(created_at=when)


def _order(key, commission, status="Payment Completed"):
    AffiliateOrder.objects.create(
        order_key=key, platform="telegram", status=status,
        commission=Decimal(commission), ordered_at=YESTERDAY,
    )


@pytest.mark.django_db
def test_report_shows_costs_and_profit(settings):
    settings.MONTHLY_FIXED_COSTS_USD = "30"
    _usage("0.40", YESTERDAY)
    _usage("0.10", YESTERDAY)
    _usage("5.00", datetime(2026, 12, 1, tzinfo=KYIV))   # у 30 днях, не вчора
    _order("1", "10.00")
    _order("2", "4.00", status="Completed Settlement")

    text = earnings.build_report(now=NOW)

    assert "🧾 Витрати вчора: AI $0.50 (2 запити) · постійні $1.00" in text
    # 14.00 − (5.50 AI + 30.00 постійні) = −21.50
    assert "💵 Прибуток 30 днів (оцінка): −$21.50 = комісія $14.00 − витрати $35.50" in text
    assert "з нарахованої комісії: −$31.50" in text


@pytest.mark.django_db
def test_report_warns_about_unpriced_calls():
    row = AIUsage.objects.create(model="mystery", cost_usd=None)
    AIUsage.objects.filter(pk=row.pk).update(created_at=YESTERDAY)

    assert "⚠️ 1 AI-запит(ів) без ціни моделі" in earnings.build_report(now=NOW)
