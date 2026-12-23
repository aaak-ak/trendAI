"""
Тести AI-генерації контенту (Claude API):
- створення Product не запускає AI;
- generate_content_bundle робить один запит і розбирає JSON;
- Opus іде з server-side fallback, Haiku — без нього;
- відмова моделі, помилка API чи некоректна відповідь → шаблони,
  без повторних запитів;
- імпорт генерує контент одним запитом на товар.

Реальних запитів до Claude немає: клієнт замінено заглушкою.
"""
import json
from unittest import mock

import anthropic
import pytest

from ai import services
from ai.aliexpress_service import generate_initial_content
from ai.models import Content
from ai.services import generate_content_bundle, generate_hook
from product_engine.models import Product

VALID_RESPONSE = {
    "description": "Compact and useful gadget.",
    "hook": "You need this in your car.",
    "hashtags": ["#car", "gadgets", "#viral"],
    "tiktok_script": "Line one.\nLine two.\nLine three.",
}


def claude_reply(text, stop_reason="end_turn"):
    return mock.Mock(
        stop_reason=stop_reason,
        content=[
            mock.Mock(type="thinking"),
            mock.Mock(type="text", text=text),
        ],
    )


@pytest.fixture
def ai(settings):
    """Заглушка клієнта Claude. За замовчуванням модель — Opus."""
    settings.AI_MODEL = "claude-opus-5-5"

    client = mock.Mock()

    with mock.patch.object(services, "get_ai_client", return_value=client):
        yield client


def all_calls(client):
    return (
        client.beta.messages.create.call_count
        + client.messages.create.call_count
    )


@pytest.mark.django_db
def test_product_create_does_not_call_ai(ai):
    product = Product.objects.create(title="Plain product", price=5)

    assert all_calls(ai) == 0
    assert not Content.objects.filter(product=product).exists()


def test_bundle_single_request_and_parsed(ai):
    ai.beta.messages.create.return_value = claude_reply(
        json.dumps(VALID_RESPONSE)
    )

    bundle = generate_content_bundle("Car gadget")

    assert all_calls(ai) == 1
    kwargs = ai.beta.messages.create.call_args.kwargs
    assert kwargs["model"] == "claude-opus-5-5"
    assert kwargs["output_config"]["format"]["type"] == "json_schema"
    assert kwargs["output_config"]["effort"] == "low"

    assert bundle["description"] == "Compact and useful gadget."
    assert bundle["hook"] == "You need this in your car."
    assert bundle["hashtags"] == ["#car", "#gadgets", "#viral"]
    assert bundle["tiktok_script"] == "Line one.\nLine two.\nLine three."


def test_opus_uses_server_side_fallback(ai):
    ai.beta.messages.create.return_value = claude_reply(
        json.dumps(VALID_RESPONSE)
    )

    generate_content_bundle("x")

    kwargs = ai.beta.messages.create.call_args.kwargs
    assert kwargs["fallbacks"] == "default"
    assert kwargs["betas"] == ["server-side-fallback-2026-07-01"]


def test_haiku_without_fallback_param(ai, settings):
    settings.AI_MODEL = "claude-haiku-5-5"
    ai.messages.create.return_value = claude_reply(json.dumps(VALID_RESPONSE))

    generate_content_bundle("x")

    ai.beta.messages.create.assert_not_called()
    kwargs = ai.messages.create.call_args.kwargs
    assert kwargs["model"] == "claude-haiku-5-5"
    assert "fallbacks" not in kwargs


def test_bundle_hashtags_as_string(ai):
    data = dict(VALID_RESPONSE, hashtags="#a, b #c")
    ai.beta.messages.create.return_value = claude_reply(json.dumps(data))

    assert generate_content_bundle("x")["hashtags"] == ["#a", "#b", "#c"]


def test_bundle_drops_other_marketplace_hashtags(ai):
    data = dict(
        VALID_RESPONSE,
        hashtags=["#gadgets", "#AmazonFinds", "#temufinds", "#aliexpress"],
    )
    ai.beta.messages.create.return_value = claude_reply(json.dumps(data))

    assert generate_content_bundle("x")["hashtags"] == [
        "#gadgets",
        "#aliexpress",
    ]


@pytest.mark.parametrize("title", ["MagSafe Holder", "Some Gadget"])
def test_template_hashtags_have_no_amazon(title):
    with mock.patch.object(
        services, "ask_gpt", side_effect=RuntimeError("no AI")
    ):
        tags = services.generate_hashtags(title)

    assert tags
    assert all("amazon" not in tag.lower() for tag in tags)


@pytest.mark.parametrize("setup", [
    "api_error",
    "refusal",
    "not_json",
    "empty_field",
])
def test_bundle_falls_back_to_templates_without_extra_calls(ai, setup):
    create = ai.beta.messages.create

    if setup == "api_error":
        create.side_effect = anthropic.AnthropicError("no credits")
    elif setup == "refusal":
        create.return_value = claude_reply("", stop_reason="refusal")
    elif setup == "not_json":
        create.return_value = claude_reply("not a json")
    else:
        create.return_value = claude_reply(
            json.dumps(dict(VALID_RESPONSE, hook=""))
        )

    bundle = generate_content_bundle("Mystery item")

    # Лише один (невдалий) запит — шаблони без повторних звернень до AI
    assert all_calls(ai) == 1
    assert bundle["hook"] == (
        "You won't believe how useful this gadget is: Mystery item"
    )
    assert bundle["description"]
    assert bundle["hashtags"]
    assert bundle["tiktok_script"]


def test_ask_gpt_error_falls_back_in_field_functions(ai):
    ai.beta.messages.create.side_effect = anthropic.AnthropicError("down")

    assert generate_hook("Thing") == (
        "You won't believe how useful this gadget is: Thing"
    )


def test_ask_gpt_returns_text(ai):
    ai.beta.messages.create.return_value = claude_reply("Great hook!")

    assert generate_hook("Thing") == "Great hook!"


@pytest.mark.django_db
def test_initial_content_uses_one_ai_request(ai):
    ai.beta.messages.create.return_value = claude_reply(
        json.dumps(VALID_RESPONSE)
    )
    product = Product.objects.create(title="Car gadget", price=5)

    generate_initial_content(product)

    assert all_calls(ai) == 1

    content = Content.objects.get(product=product)
    assert content.hook == "You need this in your car."
    assert content.problem_solution == "Compact and useful gadget."
    assert content.hashtags == "#car #gadgets #viral"
    assert content.tiktok_script == "Line one.\nLine two.\nLine three."
    assert content.telegram_post  # шаблонний пост, без AI

    product.refresh_from_db()
    assert product.workflow_status == "READY"


# ---------- Пост для Telegram-каналу від AI ----------

AI_POST = (
    "📱 Hands-free scrolling\n"
    "Tired of holding your phone?\n"
    "✅ Sticks to any flat surface\n"
    "✅ Washable silicone\n"
    "Grab yours below 👇"
)


def test_telegram_post_is_in_schema_and_prompt(ai):
    ai.beta.messages.create.return_value = claude_reply(json.dumps(VALID_RESPONSE))

    generate_content_bundle("x")

    kwargs = ai.beta.messages.create.call_args.kwargs
    schema = kwargs["output_config"]["format"]["schema"]
    assert "telegram_post" in schema["required"]
    prompt = kwargs["messages"][0]["content"]
    assert '"telegram_post"' in prompt
    assert "no prices" in prompt


def test_bundle_returns_ai_telegram_post(ai):
    data = dict(VALID_RESPONSE, telegram_post=AI_POST)
    ai.beta.messages.create.return_value = claude_reply(json.dumps(data))

    assert generate_content_bundle("x")["telegram_post"] == AI_POST


@pytest.mark.parametrize("value", ["", "   ", None])
def test_empty_telegram_post_falls_back_to_template(ai, value):
    data = dict(VALID_RESPONSE, telegram_post=value)
    ai.beta.messages.create.return_value = claude_reply(json.dumps(data))

    post = generate_content_bundle("Mystery item")["telegram_post"]

    assert "Mystery item" in post  # шаблон з назвою товару


def test_template_bundle_has_telegram_post(ai):
    ai.beta.messages.create.side_effect = anthropic.AnthropicError("down")

    assert "Mystery item" in generate_content_bundle("Mystery item")["telegram_post"]


@pytest.mark.parametrize("line", [
    "Only $4.99 today!",
    "Now 50% cheaper",
    "Huge discount this week",
    "Price drop alert",
    "Order at https://aliexpress.com/item/1",
    "See www.example.com",
    "Just 120 UAH",
])
def test_telegram_post_drops_prices_and_links(ai, line):
    data = dict(VALID_RESPONSE, telegram_post=f"📱 Great gadget\n{line}\n✅ Handy 👇")
    ai.beta.messages.create.return_value = claude_reply(json.dumps(data))

    post = generate_content_bundle("x")["telegram_post"]

    assert post == "📱 Great gadget\n✅ Handy 👇"


def test_telegram_post_length_limited(ai):
    long_post = "\n".join(f"✅ Benefit number {i} is great" for i in range(200))
    data = dict(VALID_RESPONSE, telegram_post=long_post)
    ai.beta.messages.create.return_value = claude_reply(json.dumps(data))

    post = generate_content_bundle("x")["telegram_post"]

    assert 0 < len(post) <= services.TELEGRAM_POST_MAX_CHARS
    assert post.endswith("is great")  # обрізано по рядку, не посередині


@pytest.mark.django_db
def test_initial_content_saves_ai_telegram_post(ai):
    data = dict(VALID_RESPONSE, telegram_post=AI_POST)
    ai.beta.messages.create.return_value = claude_reply(json.dumps(data))
    product = Product.objects.create(title="Phone mat", price=5)

    generate_initial_content(product)

    assert all_calls(ai) == 1  # пост у тому самому запиті
    assert Content.objects.get(product=product).telegram_post == AI_POST
