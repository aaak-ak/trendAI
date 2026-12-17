"""
Тести AI-генерації контенту:
- створення Product більше не запускає AI (сигнал post_save прибрано);
- generate_content_bundle робить один запит до GPT і розбирає JSON;
- при некоректній відповіді використовуються запасні функції;
- імпорт генерує контент одним запитом на товар.

Реальних запитів до OpenAI немає: клієнт замінено заглушкою.
"""
import json
from unittest import mock

import pytest

from ai import services
from ai.aliexpress_service import generate_initial_content
from ai.models import Content
from ai.services import generate_content_bundle
from product_engine.models import Product

VALID_RESPONSE = {
    "description": "Compact and useful gadget.",
    "hook": "You need this in your car.",
    "hashtags": ["#car", "gadgets", "#viral"],
    "tiktok_script": "Line one.\nLine two.\nLine three.",
}


def gpt_reply(content):
    response = mock.Mock()
    response.choices = [mock.Mock(message=mock.Mock(content=content))]
    return response


@pytest.fixture
def gpt():
    with mock.patch.object(services, "client") as client:
        yield client.chat.completions.create


@pytest.mark.django_db
def test_product_create_does_not_call_ai(gpt):
    product = Product.objects.create(title="Plain product", price=5)

    gpt.assert_not_called()
    assert not Content.objects.filter(product=product).exists()


def test_bundle_single_request_and_parsed(gpt):
    gpt.return_value = gpt_reply(json.dumps(VALID_RESPONSE))

    bundle = generate_content_bundle("Car gadget")

    assert gpt.call_count == 1
    assert gpt.call_args.kwargs["response_format"] == {"type": "json_object"}
    assert bundle["description"] == "Compact and useful gadget."
    assert bundle["hook"] == "You need this in your car."
    assert bundle["hashtags"] == ["#car", "#gadgets", "#viral"]
    # Увесь сценарій, а не лише перший рядок
    assert bundle["tiktok_script"] == "Line one.\nLine two.\nLine three."


def test_bundle_hashtags_as_string(gpt):
    data = dict(VALID_RESPONSE, hashtags="#a, b #c")
    gpt.return_value = gpt_reply(json.dumps(data))

    assert generate_content_bundle("x")["hashtags"] == ["#a", "#b", "#c"]


@pytest.mark.parametrize("content", [
    "not a json",
    json.dumps({"description": "only one field"}),
    json.dumps(dict(VALID_RESPONSE, hook="")),
])
def test_bundle_falls_back_on_bad_response(gpt, content):
    gpt.return_value = gpt_reply(content)

    with mock.patch.object(
        services, "generate_description", return_value="fb-description"
    ), mock.patch.object(
        services, "generate_hook", return_value="fb-hook"
    ), mock.patch.object(
        services, "generate_hashtags", return_value=["#fb"]
    ), mock.patch.object(
        services, "generate_scripts", return_value=["fb-script"]
    ):
        bundle = generate_content_bundle("x")

    assert bundle == {
        "description": "fb-description",
        "hook": "fb-hook",
        "hashtags": ["#fb"],
        "tiktok_script": "fb-script",
    }


@pytest.mark.django_db
def test_initial_content_uses_one_gpt_request(gpt):
    gpt.return_value = gpt_reply(json.dumps(VALID_RESPONSE))
    product = Product.objects.create(title="Car gadget", price=5)

    generate_initial_content(product)

    assert gpt.call_count == 1

    content = Content.objects.get(product=product)
    assert content.hook == "You need this in your car."
    assert content.problem_solution == "Compact and useful gadget."
    assert content.hashtags == "#car #gadgets #viral"
    assert content.tiktok_script == "Line one.\nLine two.\nLine three."
    assert content.telegram_post  # шаблонний пост, без GPT

    product.refresh_from_db()
    assert product.workflow_status == "READY"
