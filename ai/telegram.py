"""
Telegram: пости в канал і особисті сповіщення власнику.

- Канал (TELEGRAM_CHAT_ID): пост від AI + коротке посилання-текст
  «🛒 Buy on AliExpress» → наш редирект ?src=telegram (клік рахується)
  → партнерське посилання.
- Особисто (TELEGRAM_ADMIN_CHAT_ID): готові відео з TikTok-підписом,
  підсумки конвеєра й помилки задач — див. ai/notifications.py.

Помилки не мовчать: без токена чи при відповіді Telegram з помилкою
кидається TelegramError (виклики з views/notifications її перехоплюють).
"""
import html
import json
import os

import requests
from django.conf import settings

from ai.models import Content

# Ліміт підпису до відео в Telegram
CAPTION_LIMIT = 1024


class TelegramError(Exception):
    """Telegram не налаштовано або він відхилив повідомлення."""


def _post(method, data):
    token = os.getenv("TELEGRAM_BOT_TOKEN")

    if not token:
        raise TelegramError("TELEGRAM_BOT_TOKEN is not set")

    response = requests.post(
        f"https://api.telegram.org/bot{token}/{method}",
        data=data,
        timeout=30,
    )

    if response.status_code != 200:
        # Текст відповіді Telegram не містить токена
        raise TelegramError(
            f"Telegram {method} HTTP {response.status_code}: "
            f"{response.text[:300]}"
        )


# ---------- Канал ----------

def build_product_message(product):
    """HTML-пост для каналу: текст від AI + посилання-кнопка."""
    content = (
        Content.objects.filter(product=product)
        .order_by("-created_at", "-id")
        .first()
    )

    if content and content.telegram_post and content.telegram_post.strip():
        text = html.escape(content.telegram_post.strip())
    else:
        text = f"🔥 Trending Product\n\n{html.escape(product.title)}"

    link = html.escape(channel_link(product), quote=True)

    return f'{text}\n\n🛒 <a href="{link}">Buy on AliExpress</a>'


def channel_link(product):
    """
    Посилання для поста в каналі: через наш редирект (клік рахується),
    або напряму на AliExpress, якщо SITE_URL порожній.
    """
    site_url = getattr(settings, "SITE_URL", "")

    if site_url and product.pk:
        return f"{site_url}/products/{product.pk}/buy/?src=telegram"

    return product.affiliate_link or ""


def preview_url(product):
    """
    Сторінка товару на нашому сайті для прев'ю посилання в пості
    (англійська назва, опис і фото з OG-тегів). Без цього Telegram іде
    за редиректом /buy/ на AliExpress і показує картку мовою свого
    сервера (напр. нідерландською). Порожній SITE_URL — None.
    """
    site_url = getattr(settings, "SITE_URL", "")

    if site_url and product.pk:
        return f"{site_url}/{product.pk}/"

    return None


def send_message(text, chat_id=None, preview_url=None):
    chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID")

    if not chat_id:
        raise TelegramError("TELEGRAM_CHAT_ID is not set")

    data = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
    }

    if preview_url:
        data["link_preview_options"] = json.dumps({
            "url": preview_url,
            "prefer_large_media": True,
        })

    _post("sendMessage", data)


def publish_product(product):
    send_message(build_product_message(product), preview_url=preview_url(product))

    product.workflow_status = "PUBLISHED"
    product.save(update_fields=["workflow_status"])


# ---------- Особисті сповіщення ----------

def admin_chat_id():
    return getattr(settings, "TELEGRAM_ADMIN_CHAT_ID", "") or ""


def send_admin_message(text):
    """HTML-повідомлення власнику. False, якщо чат не налаштовано."""
    chat_id = admin_chat_id()

    if not chat_id:
        return False

    send_message(text, chat_id=chat_id)

    return True


def send_admin_video(video_url, caption):
    """
    Відео власнику з підписом без форматування (зручно копіювати в TikTok).
    Довгий підпис іде окремим повідомленням. False, якщо чат не налаштовано.
    """
    chat_id = admin_chat_id()

    if not chat_id:
        return False

    caption = caption or ""
    fits = len(caption) <= CAPTION_LIMIT

    _post("sendVideo", {
        "chat_id": chat_id,
        "video": video_url,
        "caption": caption if fits else "",
    })

    if not fits:
        _post("sendMessage", {"chat_id": chat_id, "text": caption})

    return True
