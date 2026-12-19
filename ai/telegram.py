"""
Публікація товару в Telegram-канал (для автоконвеєра).

Текст такий самий, як у кнопки Publish у Content Hub:
пост від AI + партнерське посилання з Tracking ID Telegram.
На відміну від кнопки, помилки тут не мовчать: без токена
чи при відповіді Telegram з помилкою кидається TelegramError.
"""
import os

import requests

from ai.models import Content


class TelegramError(Exception):
    """Telegram не налаштовано або він відхилив повідомлення."""


def build_product_message(product):
    content = (
        Content.objects.filter(product=product)
        .order_by("-created_at", "-id")
        .first()
    )

    if content and content.telegram_post:
        return f"{content.telegram_post}\n\n🔗 {product.affiliate_link}"

    return (
        f"🔥 Trending Product\n\n"
        f"{product.title}\n\n"
        f"🔗 {product.affiliate_link}"
    )


def send_message(text):
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        raise TelegramError(
            "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID are not set"
        )

    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": chat_id, "text": text},
        timeout=10,
    )

    if response.status_code != 200:
        # Текст відповіді Telegram не містить токена
        raise TelegramError(
            f"Telegram HTTP {response.status_code}: {response.text[:300]}"
        )


def publish_product(product):
    send_message(build_product_message(product))

    product.workflow_status = "PUBLISHED"
    product.save(update_fields=["workflow_status"])
