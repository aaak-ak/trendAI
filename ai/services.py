import os
import json
import random
import re
import requests
import textwrap
import subprocess
import contextlib
import contextvars
from pathlib import Path

import anthropic
from django.conf import settings

from ai.models import Video
from ai.models import Content
from django.core.files import File
from product_engine.models import ProductImage


# --- Claude API ---

# Моделі, що підтримують server-side fallback: якщо модель відмовить
# (фільтри безпеки), API сам повторить запит на іншій моделі.
# Claude Haiku 5.5 його не підтримує — для нього параметр не передаємо.
FALLBACK_CAPABLE_MODELS = {
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
    "claude-fable-5-1",
    "claude-fable-5-2",
}

# Коли True — ask_gpt не робить запитів (використовуються шаблони)
_ai_disabled = contextvars.ContextVar("ai_disabled", default=False)

# Тимчасова заміна моделі (напр. Haiku в автоконвеєрі), див. use_ai_model
_model_override = contextvars.ContextVar("ai_model_override", default=None)


@contextlib.contextmanager
def use_ai_model(model):
    """
    Усі запити до Claude всередині блоку йдуть на вказану модель:

        with use_ai_model("claude-haiku-5-5"):
            generate_content_bundle(title)

    Без model (None/"") — звичайна settings.AI_MODEL.
    """
    token = _model_override.set(model or None)

    try:
        yield

    finally:
        _model_override.reset(token)

_client = None


class AIRefusalError(Exception):
    """Модель відмовилася відповідати (stop_reason == 'refusal')."""


def get_ai_client():
    """
    Клієнт створюється при першому використанні, а не під час імпорту,
    щоб Django запускався навіть без налаштованого ключа.
    Облікові дані: ANTHROPIC_API_KEY або профіль `ant auth login`.
    """
    global _client

    if _client is None:
        _client = anthropic.Anthropic()

    return _client


def _create_message(**params):
    model = _model_override.get() or settings.AI_MODEL
    client = get_ai_client()

    if model in FALLBACK_CAPABLE_MODELS:
        return client.beta.messages.create(
            model=model,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            **params,
        )

    return client.messages.create(model=model, **params)


def _response_text(response) -> str:
    if response.stop_reason == "refusal":
        raise AIRefusalError("model declined the request")

    for block in response.content:
        if block.type == "text":
            return block.text

    raise ValueError("no text block in AI response")


def ask_gpt(prompt: str) -> str:
    """
    Текстовий запит до Claude. Назва збережена для сумісності.
    Помилки прокидаються далі — функції генерації мають власні шаблони.
    """
    if _ai_disabled.get():
        raise RuntimeError("AI disabled: using templates")

    try:
        response = _create_message(
            max_tokens=16000,
            output_config={"effort": "low"},
            messages=[
                {
                    "role": "user",
                    "content": prompt
                }
            ],
        )

        return _response_text(response)

    except anthropic.AnthropicError as e:
        print("AI API ERROR:", e)
        raise

def generate_description(title: str) -> str:

    try:

        prompt = f"""
        Create a short affiliate product description for:
        {title}
        """

        return ask_gpt(prompt)

    except Exception:

        if "Air Pump" in title:

            return (
                "Portable air compressor for cars, motorcycles "
                "and bicycles. A practical emergency tool that "
                "every driver should keep in the vehicle."
            )

        if "MagSafe" in title:

            return (
                "Strong magnetic phone holder for iPhone users. "
                "Perfect for work, travel and everyday use."
            )

        if "Fan" in title:

            return (
                "Portable cooling gadget designed for summer, "
                "travel and outdoor activities."
            )

        if "LED" in title:

            return (
                "Create a unique atmosphere with a stunning "
                "starry night projection effect."
            )

        return (
            f"{title} is a trending product with strong market "
            f"potential and social media appeal."
        )


def generate_hook(title: str) -> str:

    try:

        prompt = f"""
        Create a viral TikTok hook for:
        {title}
        """

        return ask_gpt(prompt)

    except Exception:

        if "Air Pump" in title:
            return "Every driver should keep this tool in the trunk."

        if "MagSafe" in title:
            return "This tiny gadget solves a problem every iPhone user has."

        if "Fan" in title:
            return "This gadget could become your summer essential."

        if "LED" in title:
            return "Your car interior will never look the same again."

        return f"You won't believe how useful this gadget is: {title}"


def generate_hashtags(title: str):

    try:

        prompt = f"""
        Generate 10 TikTok hashtags for:
        {title}

        The product is sold on AliExpress: never mention Amazon,
        Temu, Shein, eBay or other marketplaces.

        Return only hashtags.
        """

        result = ask_gpt(prompt)

        return _normalize_hashtags(result)

    except Exception:

        if "Air Pump" in title:

            return [
                "#car",
                "#cars",
                "#driver",
                "#carlife",
                "#automotive",
                "#roadtrip",
                "#gadgets",
                "#musthave",
                "#viral",
                "#aliexpress"
            ]

        if "MagSafe" in title:

            return [
                "#iphone",
                "#magsafe",
                "#apple",
                "#tech",
                "#gadgets",
                "#viral",
                "#musthave",
                "#aliexpressfinds",
                "#shopping",
                "#aliexpress"
            ]

        if "Fan" in title:

            return [
                "#summer",
                "#fan",
                "#cooling",
                "#travel",
                "#gadgets",
                "#viral",
                "#shopping",
                "#musthave",
                "#tiktokmademebuyit",
                "#aliexpress"
            ]

        return [
            "#trend",
            "#viral",
            "#gadgets",
            "#shopping",
            "#aliexpress",
            "#aliexpressfinds",
            "#tiktokmademebuyit",
            "#deals",
            "#musthave",
            "#tech"
        ]


def generate_captions(title: str, count: int = 5):

    try:

        prompt = f"""
        Create a short affiliate product description.

        Product:
        {title}

        Write:
        - 2-3 persuasive sentences
        - highlight benefits
        - suitable for affiliate marketing
        """

        result = ask_gpt(prompt)

        return [
            line.strip()
            for line in result.split("\n")
            if line.strip()
        ]

    except Exception:

        return [
            f"Trending product: {title}",
            f"One of the most interesting gadgets this year.",
            f"Affordable and practical solution.",
            f"Perfect for everyday use.",
            f"Popular product with growing demand."
        ]


def generate_hooks(title: str, count: int = 10):

    try:

        prompt = f"""
        Create {count} viral marketing hooks for:
        {title}
        """

        result = ask_gpt(prompt)

        return [
            line.strip()
            for line in result.split("\n")
            if line.strip()
        ]

    except Exception:

        return [
            f"You won't believe this gadget: {title}",
            f"This product is going viral right now",
            f"One of the smartest purchases this year",
            f"Why is everyone buying this?",
            f"This could solve a daily problem"
        ]


def generate_scripts(title: str, count: int = 3):

    try:

        prompt = f"""
        Create {count} TikTok marketing scripts for:
        {title}
        """

        result = ask_gpt(prompt)

        return [
            line.strip()
            for line in result.split("\n")
            if line.strip()
        ]

    except Exception:

        if "Air Pump" in title:

            return ["""
            Your tire pressure warning turns on.

            No gas station nearby.

            You grab this portable air pump.

            Connect it.

            Inflate your tire in minutes.

            Every driver should keep one in the trunk.
            """
            ]

        if "MagSafe" in title:

            return [
                """Your phone keeps falling from cheap holders.

                This MagSafe mount locks instantly.

                Simple.

                Strong.

                Perfect for everyday use.
                """
            ]

        if "LED" in title:

            return [
            """Want your car interior to look amazing?

            Plug in this mini LED projector.

            Instant starry sky effect.

            Cheap.

            Simple.

            Viral."""
            ]

        templates = [

            f"""AliExpress find.

        {title}

        Simple.
        Practical.
        Worth trying.

        Would you use it?""",

            f"""Problem solved.

        {title}

        Small gadget.

        Big convenience.

        One of the smartest finds I've seen lately.""",

            f"""I wish I found this sooner.

        {title}

        Easy to use.

        Affordable.

        Actually useful.""",

            f"""Under $5 gadget.

        {title}

        Simple idea.

        Useful every day.

        Worth checking out.""",

            f"""Useful everyday gadget.

        {title}

        Nothing fancy.

        Just practical.

        And that's why people love it."""
        ]

        return [random.choice(templates)]



# Товари з AliExpress — хештеги інших маркетплейсів вводять в оману
FORBIDDEN_HASHTAG_WORDS = ("amazon", "temu", "shein", "ebay")


def _normalize_hashtags(value):
    """
    Приводить хештеги до списку рядків, що починаються з '#'.
    Прибирає хештеги інших маркетплейсів (#amazonfinds тощо).
    """
    if isinstance(value, str):
        value = value.replace(",", " ").split()

    hashtags = []

    for tag in value:
        tag = str(tag).strip()
        if not tag:
            continue
        if any(word in tag.lower() for word in FORBIDDEN_HASHTAG_WORDS):
            continue
        hashtags.append(tag if tag.startswith("#") else f"#{tag}")

    return hashtags


CONTENT_BUNDLE_SCHEMA = {
    "type": "object",
    "properties": {
        "description": {"type": "string"},
        "hook": {"type": "string"},
        "hashtags": {
            "type": "array",
            "items": {"type": "string"},
        },
        "tiktok_script": {"type": "string"},
        "telegram_post": {"type": "string"},
        "video_hook": {"type": "string"},
        "video_benefits": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": [
        "description", "hook", "hashtags", "tiktok_script",
        "telegram_post", "video_hook", "video_benefits",
    ],
    "additionalProperties": False,
}

VIDEO_TEXTS_SCHEMA = {
    "type": "object",
    "properties": {
        "video_hook": {"type": "string"},
        "video_benefits": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": ["video_hook", "video_benefits"],
    "additionalProperties": False,
}

VIDEO_TEXTS_INSTRUCTIONS = """
    - "video_hook": on-screen hook for a vertical short video ad, max 6 words,
      curiosity or a problem the product solves, no emoji, no hashtags, no quotes
    - "video_benefits": exactly 3 concrete benefits shown on screen,
      max 4 words each, no emoji
"""

VIDEO_HOOK_MAX_CHARS = 60
VIDEO_BENEFIT_MAX_CHARS = 32

# Символи, яких немає у шрифтах відео (емодзі, службові символи Unicode)
_NOT_RENDERABLE = re.compile(r"[^\w\s\-.,!?'%$&+/:()]", re.UNICODE)


def clean_video_text(text, max_chars):
    """Текст для відео: без емодзі й лапок, одним рядком, обмеженої довжини."""
    text = _NOT_RENDERABLE.sub("", str(text or ""))
    text = " ".join(text.split()).strip(" -.,:")

    if len(text) > max_chars:
        text = text[:max_chars].rsplit(" ", 1)[0]

    return text


def _video_texts_from(data):
    hook = clean_video_text(data.get("video_hook"), VIDEO_HOOK_MAX_CHARS)

    benefits = [
        clean_video_text(benefit, VIDEO_BENEFIT_MAX_CHARS)
        for benefit in (data.get("video_benefits") or [])
    ]

    return hook, [benefit for benefit in benefits if benefit][:3]


def generate_video_texts(title: str):
    """
    Короткі тексти для відео одним запитом до Claude.
    Повертає (hook, [benefits]); при помилці — ("", []).
    """
    prompt = f"""
    You write on-screen text for short vertical product video ads
    (TikTok, Instagram Reels, YouTube Shorts). English.

    Product:
    {title}

    Write:
    {VIDEO_TEXTS_INSTRUCTIONS}
    """

    try:
        response = _create_message(
            max_tokens=4000,
            output_config={
                "effort": "low",
                "format": {
                    "type": "json_schema",
                    "schema": VIDEO_TEXTS_SCHEMA,
                },
            },
            messages=[{"role": "user", "content": prompt}],
        )

        return _video_texts_from(json.loads(_response_text(response)))

    except Exception as e:

        print("VIDEO TEXTS FALLBACK:", type(e).__name__, e)

        return "", []


def _template_bundle(title: str) -> dict:
    """
    Запасний контент із наявних шаблонів, без жодного запиту до AI.
    """
    token = _ai_disabled.set(True)

    try:
        return {
            "description": generate_description(title),
            "hook": generate_hook(title),
            "hashtags": generate_hashtags(title),
            "tiktok_script": generate_scripts(title)[0],
            "telegram_post": generate_telegram_post(title),
            # Порожні — Video Factory згенерує їх перед рендером відео
            "video_hook": "",
            "video_benefits": [],
        }
    finally:
        _ai_disabled.reset(token)


def generate_content_bundle(title: str) -> dict:
    """
    Увесь AI-контент для товару одним запитом до Claude.
    Structured outputs (json_schema) гарантують відповідь за схемою.

    Повертає dict: description, hook, hashtags (list), tiktok_script.
    При будь-якій помилці (API недоступне, відмова моделі, некоректні
    дані) — шаблони, без повторних запитів.
    """
    prompt = f"""
    You are an affiliate marketing copywriter.

    Product:
    {title}

    Write:
    - "description": short affiliate product description, 2-3 persuasive sentences highlighting benefits
    - "hook": one viral TikTok hook, one sentence
    - "hashtags": 10 TikTok hashtags, each starting with #. The product is sold on AliExpress: never mention Amazon, Temu, Shein, eBay or other marketplaces
    - "tiktok_script": one short TikTok marketing script, 5-8 short lines separated by newlines
    - "telegram_post": a post for a Telegram deals channel in English, 4-7 short lines
      separated by newlines: an emoji headline, one line about the problem it solves,
      2-3 benefits each starting with ✅, and a last line ending with 👇.
      Plain text only: no prices, no discounts, no links, no hashtags, no markdown.
      Never mention Amazon, Temu, Shein, eBay or other marketplaces
    {VIDEO_TEXTS_INSTRUCTIONS}
    """

    try:
        response = _create_message(
            max_tokens=16000,
            output_config={
                "effort": "low",
                "format": {
                    "type": "json_schema",
                    "schema": CONTENT_BUNDLE_SCHEMA,
                },
            },
            messages=[
                {
                    "role": "user",
                    "content": prompt
                }
            ],
        )

        data = json.loads(_response_text(response))

        bundle = {
            "description": str(data["description"]).strip(),
            "hook": str(data["hook"]).strip(),
            "hashtags": _normalize_hashtags(data["hashtags"]),
            "tiktok_script": str(data["tiktok_script"]).strip(),
        }

        if not all(bundle.values()):
            raise ValueError("empty field in AI response")

        # Тексти для відео необов'язкові: без них Video Factory
        # згенерує їх окремо перед рендером
        # Пост для каналу необов'язковий: без нього — шаблон
        bundle["telegram_post"] = (
            _clean_telegram_post(data.get("telegram_post"))
            or generate_telegram_post(title)
        )

        bundle["video_hook"], bundle["video_benefits"] = _video_texts_from(data)

        return bundle

    except Exception as e:

        print("CONTENT BUNDLE FALLBACK:", type(e).__name__, e)

        return _template_bundle(title)


TELEGRAM_POST_MAX_CHARS = 1000

# Рядки з цінами, знижками чи посиланнями в пост не потрапляють:
# ціна на AliExpress змінюється, а посилання додає сам бот
_TELEGRAM_FORBIDDEN_LINE = re.compile(
    r"https?://|www\.|[$€£₴]|\d+\s*%|\b(usd|eur|uah|price|prices|discount|discounts|sale)\b",
    re.IGNORECASE,
)


def _clean_telegram_post(text):
    """Пост від AI для каналу: без цін, знижок і посилань. "" — якщо нічого не лишилось."""
    lines = [
        line.strip()
        for line in str(text or "").splitlines()
        if not _TELEGRAM_FORBIDDEN_LINE.search(line)
    ]
    post = "\n".join(lines).strip()

    # Без порожніх рядків підряд
    post = re.sub(r"\n{3,}", "\n\n", post)

    if len(post) > TELEGRAM_POST_MAX_CHARS:
        post = post[:TELEGRAM_POST_MAX_CHARS].rsplit("\n", 1)[0].strip()

    return post


def generate_telegram_post(title: str):

    if "Air Pump" in title:
        return """
🚗 Emergency Car Gadget

Low tire pressure during a trip?

This portable air compressor helps inflate tires in minutes.

✅ Compact
✅ Easy to use
✅ Perfect for road trips

Check it out below 👇
"""

    if "MagSafe" in title:
        return """
📱 Useful iPhone Accessory

This magnetic MagSafe holder provides a strong and secure grip.

✅ Minimalist design
✅ Strong magnet
✅ Everyday convenience

See more below 👇
"""

    if "LED" in title:
        return """
✨ Viral Car Upgrade

Transform your car interior with a mini star projector.

✅ Easy setup
✅ Atmospheric lighting
✅ Trending gadget

Check it out below 👇
"""

    return f"""
🔥 Trending Product

{title}

Discover why people are talking about it.

👇👇👇
"""

def download_product_image(product):

    media_dir = Path("media/videos")
    media_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    image_path = media_dir / f"product_{product.id}.jpg"

    response = requests.get(
        product.image_url,
        timeout=30
    )

    response.raise_for_status()

    with open(image_path, "wb") as f:
        f.write(response.content)

    return image_path

def create_video_from_image(image_path, product_id, title):

    media_dir = Path("media/videos")

    output_video = media_dir / f"product_{product_id}.mp4"

    words = title.split()

    safe_title = " ".join(words[:4])

    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel", "error",
        "-y",
        "-loop", "1",
        "-i", str(image_path),
        "-t", "5",
        "-vf",
        (
            "scale=1080:1920:"
            "force_original_aspect_ratio=decrease,"
            "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,"
            f"drawtext=text='{safe_title}':"
            "fontcolor=white:"
            "fontsize=48:"
            "box=1:"
            "boxcolor=black@0.5:"
            "boxborderw=10:"
            "x=(w-text_w)/2:"
            "y=100"
        ),
        "-pix_fmt", "yuv420p",
        str(output_video)
    ]

    subprocess.run(
        command,
        check=True
    )

    return output_video

def create_video_from_gallery(product):
    """
    Рекламне відео товару (Video Factory, ai/video_factory.py).
    Назва збережена: її використовують задачі, конвеєр і тести.
    """
    from ai.video_factory import render_product_video

    return render_product_video(product)

def save_video_record(product, video_path):

    video_path = Path(video_path)

    if not video_path.is_file():
        raise FileNotFoundError(
            f"Video file not found: {video_path}"
        )

    video = Video.objects.create(
        product=product,
        status="PENDING",
        video_path=str(video_path)
    )

    try:
        with open(video_path, "rb") as f:
            video.video_file.save(
                video_path.name,
                File(f),
                save=True
            )

        video.status = "READY"
        video.save(update_fields=["status"])

    except Exception:
        video.status = "ERROR"
        video.save(update_fields=["status"])
        raise

    return video

def generate_and_save_video(product):

    # 1. Створюємо slideshow з AI Hook
    video_path = create_video_from_gallery(product)

    # 2. Завантажуємо MP4 у Cloudinary
    video = save_video_record(
        product,
        video_path
    )

    # 3. Повертаємо запис Video
    return video
