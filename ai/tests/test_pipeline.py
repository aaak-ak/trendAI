"""
Щоденний автоконвеєр:
- ротація категорій;
- бал товару й відбір (без дублів і товарів, що вже є в базі);
- повний запуск: імпорт на Haiku, Telegram, задачі на відео;
- помилка Telegram чи пошуку не зупиняє решту;
- розклад: вимкнено без PIPELINE_ENABLED, не частіше разу на день;
- ручний запуск лише для залогінених і лише POST.

Реальних запитів до AliExpress, Claude і Telegram немає.
"""
from datetime import date
from unittest import mock

import pytest
from django.contrib.auth.models import User

from ai import aliexpress_service, jobs, pipeline, services, telegram
from ai.models import Job
from ai.tasks import run_daily_pipeline
from product_engine.models import Product

KEYWORDS = ["a", "b", "c", "d", "e"]


def make_item(product_id, commission="7.0%", volume="500",
              rating="97.0%", price="12.50", link=True):
    return {
        "product_id": product_id,
        # Різні назви й фото: однакові вважалися б тим самим товаром
        "title": f"Gadget model{product_id}",
        "price": price,
        "original_price": price,
        "image": f"https://img.example.com/S{product_id}.jpg",
        "url": "https://www.aliexpress.com/item/x.html",
        "promotion_link": (
            f"https://s.click.aliexpress.com/e/_{product_id}" if link else ""
        ),
        "commission_rate": commission,
        "volume": volume,
        "rating": rating,
        "discount": "20%",
    }


@pytest.fixture(autouse=True)
def _settings(settings):
    settings.SECURE_SSL_REDIRECT = False
    settings.PIPELINE_KEYWORDS = KEYWORDS
    settings.PIPELINE_KEYWORDS_PER_DAY = 2
    settings.PIPELINE_DAILY_COUNT = 2
    settings.PIPELINE_AI_MODEL = "claude-haiku-5-5"
    settings.PIPELINE_ENABLED = True


# ---------- Ротація категорій ----------

def test_keywords_rotate_over_days():
    day = date(2026, 12, 20)

    first = pipeline.keywords_for_day(day=day)
    second = pipeline.keywords_for_day(day=date(2026, 12, 21))

    assert len(first) == 2
    assert first != second

    # За кілька днів проходимо весь список
    seen = set()
    for offset in range(5):
        seen.update(pipeline.keywords_for_day(
            day=date.fromordinal(day.toordinal() + offset)
        ))
    assert seen == set(KEYWORDS)


def test_keywords_empty_list():
    assert pipeline.keywords_for_day(keywords=[]) == []


# ---------- Бал ----------

def test_score_prefers_more_sales():
    low = pipeline.score_candidate(make_item(1, volume="10"))
    high = pipeline.score_candidate(make_item(2, volume="5000"))

    assert high > low > 0


@pytest.mark.parametrize("item", [
    make_item(1, price="1.00"),      # дешевше мінімуму
    make_item(2, price="250.00"),    # дорожче максимуму
    make_item(3, price=None),
    make_item(4, rating="80.0%"),    # поганий рейтинг
])
def test_score_rejects_unsuitable(item):
    assert pipeline.score_candidate(item) is None


def test_score_without_volume_and_rating_still_works():
    item = make_item(1, volume=None, rating=None)

    assert pipeline.score_candidate(item) > 0


# ---------- Відбір ----------

def test_select_skips_existing_duplicates_and_no_link(db):
    Product.objects.bulk_create([
        Product(title="Old", price=1, aliexpress_id="100")
    ])

    results = {
        "a": [make_item(100), make_item(101, volume="50"),
              make_item(102, link=False)],
        "b": [make_item(101), make_item(103, volume="9000")],
    }

    with mock.patch.object(
        aliexpress_service, "search_products",
        side_effect=lambda keyword, **kwargs: results[keyword],
    ):
        candidates, errors = pipeline.select_candidates(["a", "b"], limit=5)

    ids = [item["product_id"] for _, _, item in candidates]

    assert ids == [103, 101]          # найкращий бал першим, без дублів
    assert errors == []


def test_select_skips_same_product_from_other_sellers(db):
    # Той самий виріб, інші продавці → інші product_id
    Product.objects.bulk_create([Product(
        title="Silicone Suction Phone Holder Mat Hands Free",
        price=1, aliexpress_id="500",
        image_url="https://ae01.alicdn.com/kf/Sabc123.jpg",
    )])

    same_title = dict(make_item(501), title="Silicone Suction Phone Holder Mat Hands-Free 2026")
    same_photo = dict(make_item(502), image="https://ae-pic-a1.aliexpress-media.com/kf/Sabc123.jpg_220x220.jpg")
    twin_a = dict(make_item(503, volume="9000"), title="Magnetic Cable Organizer Desk Clip")
    twin_b = dict(make_item(504, volume="50"), title="Magnetic Cable Organizer Desk Clips")
    other = make_item(505)

    with mock.patch.object(
        aliexpress_service, "search_products",
        return_value=[same_title, same_photo, twin_a, twin_b, other],
    ):
        candidates, _ = pipeline.select_candidates(["a"], limit=5)

    ids = [item["product_id"] for _, _, item in candidates]

    assert ids == [503, 505]   # з пари схожих — кращий бал; схожих на старі немає


def test_select_search_error_does_not_stop_other_keywords(db):
    def search(keyword, **kwargs):
        if keyword == "a":
            raise RuntimeError("api down")
        return [make_item(200)]

    with mock.patch.object(
        aliexpress_service, "search_products", side_effect=search
    ):
        candidates, errors = pipeline.select_candidates(["a", "b"], limit=5)

    assert len(candidates) == 1
    assert "api down" in errors[0]


# ---------- Повний запуск ----------

@pytest.fixture
def pipeline_mocks(db):
    models_used = []

    def fake_content(product):
        models_used.append(services._model_override.get())

    items = [make_item(301, volume="900"), make_item(302, volume="100"),
             make_item(303, volume="10")]

    with mock.patch.object(
        aliexpress_service, "search_products", return_value=items
    ), mock.patch.object(
        aliexpress_service, "generate_initial_content",
        side_effect=fake_content,
    ), mock.patch.object(
        aliexpress_service, "import_product_images", return_value=0
    ), mock.patch.object(
        telegram, "send_message"
    ) as send, mock.patch.object(
        jobs, "enqueue_video", return_value=True
    ) as enqueue_video:
        yield {
            "send": send,
            "enqueue_video": enqueue_video,
            "models_used": models_used,
        }


def run_now():
    job = jobs.enqueue_pipeline(manual=True)
    job.refresh_from_db()
    return job


def test_pipeline_full_run(pipeline_mocks):
    job = run_now()

    assert job.status == Job.STATUS_DONE
    assert job.result["candidates"] == 2
    assert job.result["imported"] == 2
    assert job.result["published"] == 2
    assert job.result["videos_queued"] == 2
    assert job.result["failed"] == 0

    products = Product.objects.filter(aliexpress_id__in=["301", "302"])
    assert products.count() == 2
    assert all(p.workflow_status == "PUBLISHED" for p in products)
    assert all(p.scoring_result for p in products)

    # Слабший кандидат не імпортується
    assert not Product.objects.filter(aliexpress_id="303").exists()

    # AI-контент конвеєра — на дешевій моделі
    assert pipeline_mocks["models_used"] == ["claude-haiku-5-5"] * 2
    assert pipeline_mocks["send"].call_count == 2


def test_pipeline_telegram_error_does_not_stop(pipeline_mocks):
    pipeline_mocks["send"].side_effect = telegram.TelegramError("no token")

    job = run_now()

    assert job.status == Job.STATUS_DONE
    assert job.result["imported"] == 2
    assert job.result["published"] == 0
    assert job.result["videos_queued"] == 2
    assert any("no token" in error for error in job.result["errors"])


def test_model_override_is_reset_after_pipeline(pipeline_mocks):
    run_now()

    assert services._model_override.get() is None


# ---------- Розклад ----------

@pytest.fixture
def fake_run():
    with mock.patch.object(pipeline, "run_pipeline", return_value={}) as run:
        yield run


def test_daily_pipeline_disabled(settings, db, fake_run):
    settings.PIPELINE_ENABLED = False

    run_daily_pipeline()

    assert not Job.objects.exists()
    fake_run.assert_not_called()


def test_daily_pipeline_runs_once_per_day(db, fake_run):
    run_daily_pipeline()
    run_daily_pipeline()

    assert Job.objects.filter(kind=Job.KIND_PIPELINE).count() == 1
    assert fake_run.call_count == 1


def test_daily_pipeline_retries_after_failed_run(db, fake_run):
    Job.objects.create(kind=Job.KIND_PIPELINE, status=Job.STATUS_FAILED)

    run_daily_pipeline()

    assert Job.objects.filter(kind=Job.KIND_PIPELINE).count() == 2


def test_manual_run_allowed_after_daily(db, fake_run):
    run_daily_pipeline()

    assert jobs.enqueue_pipeline(manual=True) is not None


def test_no_second_pipeline_while_running(db, fake_run):
    Job.objects.create(kind=Job.KIND_PIPELINE, status=Job.STATUS_RUNNING)

    assert jobs.enqueue_pipeline(manual=True) is None


# ---------- Кнопка «Run pipeline now» ----------

def test_run_pipeline_now_requires_login(client, db, fake_run):
    response = client.post("/ai/jobs/run-pipeline/")

    assert response.url.startswith("/admin/login/")
    assert not Job.objects.exists()


def test_run_pipeline_now_get_not_allowed(client, db, fake_run):
    user = User.objects.create_user(username="u", password="pass-12345")
    client.force_login(user)

    assert client.get("/ai/jobs/run-pipeline/").status_code == 405


def test_run_pipeline_now_creates_job(client, db, fake_run):
    user = User.objects.create_user(username="u", password="pass-12345")
    client.force_login(user)

    response = client.post("/ai/jobs/run-pipeline/")

    assert response.status_code == 302
    job = Job.objects.get(kind=Job.KIND_PIPELINE)
    assert job.created_by == user
    assert job.params == {"manual": True}


# ---------- Telegram і модель ----------

def test_telegram_without_token_raises(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)

    with pytest.raises(telegram.TelegramError):
        telegram.send_message("hi")


def test_use_ai_model_switches_model(settings):
    settings.AI_MODEL = "claude-opus-5-5"
    client = mock.Mock()
    client.messages.create.return_value = mock.Mock(
        stop_reason="end_turn",
        content=[mock.Mock(type="text", text="ok")],
    )

    with mock.patch.object(services, "get_ai_client", return_value=client):
        with services.use_ai_model("claude-haiku-5-5"):
            assert services.ask_gpt("hi") == "ok"

    kwargs = client.messages.create.call_args.kwargs
    assert kwargs["model"] == "claude-haiku-5-5"
    assert "fallbacks" not in kwargs
    client.beta.messages.create.assert_not_called()
