import os
import json
import random
import requests
import textwrap
import subprocess
from pathlib import Path
from openai import OpenAI
from ai.models import Video
from ai.models import Content
from django.core.files import File
from product_engine.models import ProductImage

client = OpenAI(
    api_key=os.getenv("OPENAI_API_KEY")
)


def ask_gpt(prompt: str) -> str:

    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {
                    "role": "user",
                    "content": prompt
                }
            ]
        )

        return response.choices[0].message.content

    except Exception as e:
        print("OPENAI ERROR:", e)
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
        Generate 10 hashtags for:
        {title}

        Return only hashtags.
        """

        result = ask_gpt(prompt)

        return result.split()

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
                "#amazonfinds",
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
            "#amazonfinds",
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



def _normalize_hashtags(value):
    """Приводить хештеги до списку рядків, що починаються з '#'."""
    if isinstance(value, str):
        value = value.replace(",", " ").split()

    hashtags = []

    for tag in value:
        tag = str(tag).strip()
        if not tag:
            continue
        hashtags.append(tag if tag.startswith("#") else f"#{tag}")

    return hashtags


def generate_content_bundle(title: str) -> dict:
    """
    Увесь AI-контент для товару одним запитом до GPT (JSON),
    замість окремого запиту на кожне поле.

    Повертає dict: description, hook, hashtags (list), tiktok_script.
    Якщо відповідь некоректна — використовує наявні окремі функції
    (у них є власні запасні шаблони).
    """
    prompt = f"""
    You are an affiliate marketing copywriter.

    Product:
    {title}

    Return a JSON object with exactly these keys:
    - "description": short affiliate product description, 2-3 persuasive sentences highlighting benefits
    - "hook": one viral TikTok hook, one sentence
    - "hashtags": array of 10 hashtags, each starting with #
    - "tiktok_script": one short TikTok marketing script, 5-8 short lines separated by newlines
    """

    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            response_format={"type": "json_object"},
        )

        data = json.loads(response.choices[0].message.content)

        bundle = {
            "description": str(data["description"]).strip(),
            "hook": str(data["hook"]).strip(),
            "hashtags": _normalize_hashtags(data["hashtags"]),
            "tiktok_script": str(data["tiktok_script"]).strip(),
        }

        if not all(bundle.values()):
            raise ValueError("empty field in AI response")

        return bundle

    except Exception as e:

        print("CONTENT BUNDLE FALLBACK:", e)

        return {
            "description": generate_description(title),
            "hook": generate_hook(title),
            "hashtags": generate_hashtags(title),
            "tiktok_script": generate_scripts(title)[0],
        }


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

    media_dir = Path("media/videos")
    media_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    content = (
        Content.objects
        .filter(product=product)
        .exclude(hook__isnull=True)
        .exclude(hook="")
        .order_by("-created_at", "-id")
        .first()
    )

    if content and content.hook:

        overlay_text = content.hook.split(":")[0]

        overlay_text = overlay_text[:50]

    else:
        overlay_text = product.title[:50]

    images = ProductImage.objects.filter(
        product=product
    ).order_by("order")

    image_paths = []

    for image in images:

        image_path = (
            media_dir /
            f"product_{product.id}_{image.order}.jpg"
        )

        response = requests.get(
            image.image_url,
            timeout=30
        )

        response.raise_for_status()

        with open(image_path, "wb") as f:
            f.write(response.content)

        image_paths.append(
            image_path
        )

            # Fallback: використовуємо головне фото товару
    if not image_paths:

        if not product.image_url:
            raise ValueError(
                f"Product {product.id} has no images"
            )

        fallback_path = (
            media_dir /
            f"product_{product.id}_main.jpg"
        )

        response = requests.get(
            product.image_url,
            timeout=30
        )

        response.raise_for_status()

        with open(fallback_path, "wb") as f:
            f.write(response.content)

        # Повторюємо головне фото для slideshow
        image_paths = [fallback_path] * 5

    list_file = (
        media_dir /
        f"product_{product.id}_list.txt"
    )

    with open(list_file, "w") as f:

        for image_path in image_paths:

            f.write(
                f"file '{image_path.resolve()}'\n"
            )

            f.write(
                "duration 3\n"
            )

        f.write(
            f"file '{image_paths[-1].resolve()}'\n"
        )

    output_video = (
        media_dir /
        f"product_{product.id}.mp4"
    )

    overlay_text = " ".join(overlay_text.split())

    lines = textwrap.wrap(
        overlay_text,
        width=25,
        max_lines=2,
        placeholder="..."
    )

    overlay_text = "\n".join(lines)

    text_file = (
        media_dir /
        f"product_{product.id}_hook.txt"
    )

    text_file.write_text(
        overlay_text,
        encoding="utf-8"
    )

        # Готуємо AI Hook для відео
    overlay_text = " ".join(overlay_text.split())

    lines = textwrap.wrap(
        overlay_text,
        width=25,
        max_lines=2,
        placeholder="..."
    )

    overlay_text = "\n".join(lines)

    # Зберігаємо текст в окремий файл
    text_file = (
        media_dir /
        f"product_{product.id}_hook.txt"
    )

    text_file.write_text(
        overlay_text,
        encoding="utf-8"
    )

    command = [
        "ffmpeg",
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(list_file),
        "-vf",
        (
            "scale=1080:1920:"
            "force_original_aspect_ratio=decrease,"
            "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,"
            f"drawtext=textfile='{text_file.resolve()}':"
            "expansion=none:"
            "fontcolor=white:"
            "fontsize=52:"
            "line_spacing=12:"
            "box=1:"
            "boxcolor=black@0.90:"
            "boxborderw=20:"
            "x=(w-text_w)/2:"
            "y=200"
        ),
        "-pix_fmt", "yuv420p",
        str(output_video)
    ]


    subprocess.run(
        command,
        check=True
    )

    return output_video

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
