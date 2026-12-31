"""
Video Factory: вертикальне рекламне відео товару ~13–15 с, 1080×1920, 30 fps.
Одне відео для TikTok, Instagram/Facebook Reels і YouTube Shorts.

Сцени:
  1. Хук — великий текст, наближення камери.
  2. До 3 переваг — рух камери (Ken Burns), одна перевага на сцену.
  3. «CHECK TODAY'S PRICE» — без цифр: ціна у відео швидко застаріває.
     Лише з VIDEO_SHOW_PRICE=true: «$12.50», стара ціна, бейдж «-50%».
  4. CTA — «#241 / LINK IN PROFILE»; той самий кадр, що й на початку,
     тож відео зациклюється.
Бейдж «#241» — увесь час, крім CTA. Розмитий фон замість чорних смуг.
Текст — у безпечній зоні: не під кнопками й підписом жодної платформи.

Кадри й тексти малює Pillow; рух, переходи, звук і кодування — FFmpeg.
Музика: ліцензовані треки з папки Cloudinary (ai/music.py), для розробки —
VIDEO_MUSIC_DIR; без треків — тиха доріжка.
"""
import fcntl
import shutil
import signal
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import requests
from django.conf import settings
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from ai.models import Content
from product_engine.models import ProductImage

TRANSITIONS = ["fade", "slideleft", "slideup", "wipeleft", "fade"]

YELLOW = (255, 214, 10, 255)
WHITE = (255, 255, 255, 255)
BLACK = (0, 0, 0, 255)
GREY = (200, 200, 200, 255)
RED = (239, 35, 60, 255)


@dataclass
class VideoSpec:
    """
    Параметри відео. Тести рендерять маленьке відео (width=216, fps=10),
    усі розміри й відступи масштабуються від 1080 px.
    """
    width: int = 1080
    height: int = 1920
    fps: int = 30
    hook_duration: float = 2.6
    benefit_duration: float = 2.4
    price_duration: float = 2.8
    cta_duration: float = 2.6
    transition: float = 0.35
    # Запас розміру кадру для наближення без втрати якості
    headroom: float = 1.4
    preset: str = "medium"
    crf: int = 20

    @property
    def k(self):
        return self.width / 1080

    def px(self, value):
        return max(1, int(round(value * self.k)))

    # Безпечна зона (найсуворіші межі TikTok, Reels і Shorts)
    @property
    def safe_top(self):
        return self.px(250)

    @property
    def safe_bottom(self):
        """Y, нижче якого тексту бути не можна (підпис і кнопки)."""
        return self.height - self.px(560)

    @property
    def safe_side(self):
        """Відступ з боків для тексту в нижній половині (кнопки справа)."""
        return self.px(190)


@dataclass
class Scene:
    kind: str
    image: Image.Image
    duration: float
    motion: str
    text_layer: Image.Image = None
    darken: float = 1.0


@dataclass
class VideoTexts:
    hook: str
    benefits: list = field(default_factory=list)


# ---------- Шрифти й текст ----------

def font_path():
    for path in settings.VIDEO_FONT_PATHS:
        if Path(path).is_file():
            return str(path)

    return None


@lru_cache(maxsize=64)
def load_font(size):
    path = font_path()

    if path:
        return ImageFont.truetype(path, size)

    return ImageFont.load_default(size=size)


def _text_width(draw, text, font, stroke=0):
    left, _, right, _ = draw.textbbox((0, 0), text, font=font, stroke_width=stroke)
    return right - left


def wrap_text(draw, text, font, max_width, stroke=0):
    words = text.split()
    lines = []
    line = ""

    for word in words:
        candidate = f"{line} {word}".strip()

        if not line or _text_width(draw, candidate, font, stroke) <= max_width:
            line = candidate
        else:
            lines.append(line)
            line = word

    if line:
        lines.append(line)

    return lines


def fit_text(draw, text, size, max_width, max_lines, stroke_ratio=0.0,
             min_size=12):
    """Найбільший шрифт (≤ size), з яким текст вміщується в рядки й ширину."""
    while True:
        font = load_font(size)
        stroke = int(size * stroke_ratio)
        lines = wrap_text(draw, text, font, max_width, stroke)

        fits = len(lines) <= max_lines and all(
            _text_width(draw, line, font, stroke) <= max_width
            for line in lines
        )

        if fits or size <= min_size:
            return font, lines[:max_lines], stroke

        size = max(min_size, int(size * 0.9))


def _line_height(font):
    _, top, _, bottom = font.getbbox("Ag")
    return int((bottom - top) * 1.18)


def draw_text_block(draw, lines, font, center_x, top, fill, stroke=0,
                    stroke_fill=BLACK):
    """Рядки по центру від top. Повертає нижню межу блоку."""
    line_height = _line_height(font)
    y = top

    for line in lines:
        draw.text(
            (center_x, y), line, font=font, fill=fill, anchor="ma",
            stroke_width=stroke, stroke_fill=stroke_fill,
        )
        y += line_height

    return y


def draw_label(draw, lines, font, center_x, top, spec, fill=BLACK,
               box=WHITE, pad=24, radius=22):
    """Текст на білій заокругленій плашці (стиль субтитрів TikTok)."""
    line_height = _line_height(font)
    width = max(_text_width(draw, line, font) for line in lines)
    height = line_height * len(lines)
    pad = spec.px(pad)

    draw.rounded_rectangle(
        (
            center_x - width / 2 - pad, top - pad * 0.6,
            center_x + width / 2 + pad, top + height + pad * 0.4,
        ),
        radius=spec.px(radius),
        fill=box,
    )

    return draw_text_block(draw, lines, font, center_x, top, fill)


# ---------- Шари з текстом (прозорі, розміру кадру) ----------

def _layer(spec):
    image = Image.new("RGBA", (spec.width, spec.height), (0, 0, 0, 0))
    return image, ImageDraw.Draw(image)


def hook_layer(text, spec):
    layer, draw = _layer(spec)

    if text:
        font, lines, stroke = fit_text(
            draw, text, spec.px(96), spec.width - spec.px(200),
            max_lines=3, stroke_ratio=0.09,
        )
        draw_text_block(
            draw, lines, font, spec.width / 2, spec.safe_top + spec.px(40),
            WHITE, stroke,
        )

    return layer


def benefit_layer(text, spec):
    layer, draw = _layer(spec)

    if text:
        font, lines, _ = fit_text(
            draw, text, spec.px(74), spec.width - 2 * spec.safe_side,
            max_lines=2,
        )
        height = _line_height(font) * len(lines)
        draw_label(
            draw, lines, font, spec.width / 2,
            spec.safe_bottom - height - spec.px(40), spec,
        )

    return layer


def format_price(value):
    return f"${Decimal(value):.2f}"


def price_layer(price, original_price, spec):
    layer, draw = _layer(spec)
    center_x = spec.width / 2

    font = load_font(spec.px(150))
    stroke = spec.px(10)
    price_text = format_price(price)
    price_height = _line_height(font)
    top = spec.safe_bottom - price_height - spec.px(60)

    if original_price and Decimal(original_price) > Decimal(price):
        discount = round((1 - Decimal(price) / Decimal(original_price)) * 100)

        # Стара ціна, перекреслена
        old_font = load_font(spec.px(68))
        old_text = format_price(original_price)
        old_top = top - _line_height(old_font) - spec.px(10)
        draw_text_block(
            draw, [old_text], old_font, center_x, old_top, GREY, spec.px(5),
        )
        old_width = _text_width(draw, old_text, old_font)
        strike_y = old_top + _line_height(old_font) * 0.45
        draw.line(
            (center_x - old_width / 2 - spec.px(6), strike_y,
             center_x + old_width / 2 + spec.px(6), strike_y),
            fill=RED, width=spec.px(7),
        )

        # Бейдж знижки
        if discount >= 5:
            badge_font = load_font(spec.px(64))
            badge_text = f"-{discount}%"
            badge_width = _text_width(draw, badge_text, badge_font)
            badge_top = old_top - _line_height(badge_font) - spec.px(40)
            pad = spec.px(22)
            draw.rounded_rectangle(
                (center_x - badge_width / 2 - pad, badge_top - pad * 0.5,
                 center_x + badge_width / 2 + pad,
                 badge_top + _line_height(badge_font) + pad * 0.2),
                radius=spec.px(18), fill=RED,
            )
            draw_text_block(
                draw, [badge_text], badge_font, center_x, badge_top, WHITE,
            )

    draw_text_block(draw, [price_text], font, center_x, top, YELLOW, stroke)

    return layer


DEAL_TEXT = "CHECK TODAY'S PRICE"


def deal_layer(spec):
    """Сцена замість ціни: заклик перевірити ціну, без цифр і знижок."""
    layer, draw = _layer(spec)

    font, lines, stroke = fit_text(
        draw, DEAL_TEXT, spec.px(120), spec.width - spec.px(200),
        max_lines=2, stroke_ratio=0.08,
    )
    height = _line_height(font) * len(lines)
    draw_text_block(
        draw, lines, font, spec.width / 2,
        spec.safe_bottom - height - spec.px(60), YELLOW, stroke,
    )

    return layer


def _draw_up_arrow(draw, center_x, top, size, fill):
    draw.polygon(
        [(center_x, top), (center_x - size, top + size),
         (center_x + size, top + size)],
        fill=fill,
    )


def cta_layer(product_id, spec):
    layer, draw = _layer(spec)
    center_x = spec.width / 2

    number_font = load_font(spec.px(230))
    number_height = _line_height(number_font)
    top = spec.height * 0.36 - number_height / 2

    _draw_up_arrow(draw, center_x, top - spec.px(140), spec.px(46), WHITE)

    bottom = draw_text_block(
        draw, [f"#{product_id}"], number_font, center_x, top, YELLOW,
        spec.px(12),
    )

    sub_font = load_font(spec.px(70))
    draw_label(
        draw, ["LINK IN PROFILE"], sub_font, center_x,
        bottom + spec.px(50), spec,
    )

    return layer


def badge_layer(product_id, spec):
    """Маленький бейдж «#241» угорі ліворуч — увесь час, крім CTA."""
    layer, draw = _layer(spec)
    font = load_font(spec.px(54))
    text = f"#{product_id}"
    width = _text_width(draw, text, font)
    pad = spec.px(20)
    left = spec.px(70)
    top = spec.safe_top + spec.px(10)

    draw.rounded_rectangle(
        (left, top, left + width + 2 * pad, top + _line_height(font) + pad),
        radius=spec.px(16), fill=(0, 0, 0, 170),
    )
    draw.text((left + pad, top + pad / 2), text, font=font, fill=WHITE)

    return layer


# ---------- Кадри ----------

def compose_frame(image, spec, darken=1.0):
    """
    Кадр сцени з запасом розміру (headroom) для руху камери:
    розмитий фон на весь кадр + товар повністю, по центру.
    """
    # Парні розміри — вимога формату yuv420p
    width = int(spec.width * spec.headroom) // 2 * 2
    height = int(spec.height * spec.headroom) // 2 * 2
    image = image.convert("RGB")

    background = ImageOps.fit(image, (width, height), Image.LANCZOS)
    background = background.filter(ImageFilter.GaussianBlur(width / 28))
    background = ImageEnhance.Brightness(background).enhance(0.55)

    foreground = ImageOps.contain(
        image, (int(width * 0.94), int(height * 0.6)), Image.LANCZOS
    )
    x = (width - foreground.width) // 2
    y = int(height * 0.46) - foreground.height // 2
    background.paste(foreground, (x, y))

    if darken != 1.0:
        background = ImageEnhance.Brightness(background).enhance(darken)

    return background


# ---------- Тексти для відео ----------

def resolve_video_texts(product):
    """
    Хук і переваги для відео. Якщо їх ще немає в Content — генерує
    дешевою моделлю (PIPELINE_AI_MODEL) і зберігає. Без AI — запасний хук.
    """
    from ai.services import (
        VIDEO_HOOK_MAX_CHARS,
        clean_video_text,
        generate_video_texts,
        use_ai_model,
    )

    content = (
        Content.objects.filter(product=product)
        .order_by("-created_at", "-id")
        .first()
    )

    if content and content.video_hook:
        return VideoTexts(content.video_hook, content.video_benefit_list)

    with use_ai_model(settings.PIPELINE_AI_MODEL):
        hook, benefits = generate_video_texts(product.title)

    if hook and content:
        content.video_hook = hook
        content.video_benefits = "\n".join(benefits)
        content.save(update_fields=["video_hook", "video_benefits"])

    if not hook:
        source = (content.hook if content and content.hook else product.title)
        hook = clean_video_text(
            " ".join(source.split()[:7]), VIDEO_HOOK_MAX_CHARS
        )

    return VideoTexts(hook, benefits)


# ---------- Фото товару ----------

def download_images(product, limit=6):
    urls = list(
        ProductImage.objects.filter(product=product)
        .order_by("order")
        .values_list("image_url", flat=True)[:limit]
    )

    if not urls and product.image_url:
        urls = [product.image_url]

    images = []

    for url in urls:
        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            image = Image.open(BytesIO(response.content))
            image.load()
            images.append(image.convert("RGB"))

        except Exception as e:
            print(f"VIDEO IMAGE SKIPPED (product {product.id}): {url}: {e}")

    if not images:
        raise ValueError(f"Product {product.id} has no usable images")

    return images


# ---------- План сцен ----------

def build_scenes(product, images, texts, spec, show_price=False):
    scenes = [
        Scene("hook", images[0], spec.hook_duration, "zoom_in",
              hook_layer(texts.hook, spec)),
    ]

    motions = ["pan_right", "zoom_out", "pan_left"]
    benefits = texts.benefits or [""] * min(2, max(1, len(images) - 1))

    for index, benefit in enumerate(benefits[:3]):
        image = images[(index + 1) % len(images)]
        scenes.append(Scene(
            "benefit", image, spec.benefit_duration,
            motions[index % len(motions)], benefit_layer(benefit, spec),
        ))

    image = images[min(len(benefits[:3]) + 1, len(images) - 1)]

    if show_price and product.price:
        scenes.append(Scene(
            "price", image, spec.price_duration, "zoom_in",
            price_layer(product.price, product.original_price, spec),
        ))
    else:
        scenes.append(Scene(
            "deal", image, spec.price_duration, "zoom_in", deal_layer(spec),
        ))

    # CTA на тому ж фото, що й хук: кінець переходить у початок
    scenes.append(Scene(
        "cta", images[0], spec.cta_duration, "zoom_out",
        cta_layer(product.id, spec), darken=0.5,
    ))

    return scenes


def timeline(scenes, spec):
    """(зсуви переходів, загальна тривалість, початок CTA)."""
    offsets = []
    position = 0.0

    for scene in scenes[:-1]:
        position += scene.duration - spec.transition
        offsets.append(round(position, 3))

    total = sum(scene.duration for scene in scenes) - spec.transition * (
        len(scenes) - 1
    )

    cta_start = offsets[-1] if offsets else 0.0

    return offsets, round(total, 3), cta_start


# ---------- FFmpeg ----------

def _zoompan(motion, frames, spec):
    zoom_max = 1.15
    n = max(frames - 1, 1)

    if motion == "zoom_in":
        zoom = f"1+{zoom_max - 1:.3f}*on/{n}"
        x, y = "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"
    elif motion == "zoom_out":
        zoom = f"{zoom_max:.3f}-{zoom_max - 1:.3f}*on/{n}"
        x, y = "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"
    elif motion == "pan_right":
        zoom = "1.12"
        x, y = f"(iw-iw/zoom)*on/{n}", "(ih-ih/zoom)/2"
    else:  # pan_left
        zoom = "1.12"
        x, y = f"(iw-iw/zoom)*(1-on/{n})", "(ih-ih/zoom)/2"

    return (
        f"zoompan=z='{zoom}':x='{x}':y='{y}':d=1:"
        f"s={spec.width}x{spec.height}:fps={spec.fps}"
    )


def pick_music():
    """Трек із Cloudinary (або локальної папки) — див. ai/music.py."""
    from ai.music import pick_track

    return pick_track()


def build_command(scene_files, badge_file, music, output, scenes, spec):
    """
    scene_files: [(кадр.png, текст.png)] у порядку scenes.
    """
    offsets, total, cta_start = timeline(scenes, spec)
    inputs = []
    filters = []

    for index, (scene, (frame_file, text_file)) in enumerate(
        zip(scenes, scene_files)
    ):
        frames = int(round(scene.duration * spec.fps))

        inputs += ["-loop", "1", "-framerate", str(spec.fps),
                   "-t", f"{scene.duration:.3f}", "-i", str(frame_file)]
        inputs += ["-loop", "1", "-framerate", str(spec.fps),
                   "-t", f"{scene.duration:.3f}", "-i", str(text_file)]

        frame_input, text_input = 2 * index, 2 * index + 1

        filters.append(
            f"[{frame_input}:v]format=yuv420p,"
            f"{_zoompan(scene.motion, frames, spec)},"
            f"format=yuv420p,setsar=1[z{index}]"
        )
        filters.append(
            f"[{text_input}:v]format=rgba,"
            f"fade=t=in:st=0.15:d=0.3:alpha=1[t{index}]"
        )
        filters.append(
            f"[z{index}][t{index}]overlay=0:0:shortest=1,"
            f"fps={spec.fps},format=yuv420p,settb=AVTB[s{index}]"
        )

    previous = "s0"

    for index, offset in enumerate(offsets, start=1):
        transition = TRANSITIONS[(index - 1) % len(TRANSITIONS)]
        filters.append(
            f"[{previous}][s{index}]xfade=transition={transition}:"
            f"duration={spec.transition:.3f}:offset={offset:.3f}[x{index}]"
        )
        previous = f"x{index}"

    badge_input = 2 * len(scenes)
    inputs += ["-loop", "1", "-framerate", str(spec.fps),
               "-t", f"{total:.3f}", "-i", str(badge_file)]

    filters.append(
        f"[{previous}][{badge_input}:v]overlay=0:0:"
        f"enable='lt(t,{cta_start:.3f})':eof_action=pass,"
        f"format=yuv420p[vout]"
    )

    audio_input = badge_input + 1

    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        fade_out = max(total - 1.2, 0)
        filters.append(
            f"[{audio_input}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d=0.6,afade=t=out:st={fade_out:.3f}:d=1.2,"
            f"volume={settings.VIDEO_MUSIC_VOLUME}[aout]"
        )
        audio_map = "[aout]"
    else:
        # Тиха доріжка: деякі платформи погано приймають відео без звуку
        inputs += ["-f", "lavfi", "-t", f"{total:.3f}",
                   "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
        audio_map = f"{audio_input}:a"

    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        *inputs,
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", audio_map,
        "-c:v", "libx264", "-preset", spec.preset, "-crf", str(spec.crf),
        "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", str(spec.fps),
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
        "-t", f"{total:.3f}",
        "-movflags", "+faststart",
        str(output),
    ]


# ---------- Рендер ----------

class RenderError(RuntimeError):
    """FFmpeg завершився з помилкою; текст — код виходу й кінець stderr."""


def _ffmpeg_reason(returncode, stderr):
    if returncode < 0:
        try:
            name = signal.Signals(-returncode).name
        except ValueError:
            name = f"signal {-returncode}"

        hint = " (probably out of memory)" if returncode == -signal.SIGKILL else ""
        return f"killed by {name}{hint}"

    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    return " | ".join(lines[-3:])[:500] or "no error output"


RENDER_LOCK = Path(tempfile.gettempdir()) / "trendai_render.lock"


@contextmanager
def render_slot():
    """
    Один рендер FFmpeg на контейнер одночасно: worker має concurrency=2,
    і два паралельні рендери 1080×1920 вичерпували пам'ять (SIGKILL).
    Інше відео чекає (рендер ~1–2 хв, ліміт задачі 15 хв).
    """
    with open(RENDER_LOCK, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def run_ffmpeg(command):
    """
    Запускає FFmpeg. Помилка — RenderError з причиною на початку
    (а не з усією командою, як у CalledProcessError).
    """
    result = subprocess.run(command, capture_output=True, text=True, errors="replace")

    if result.returncode != 0:
        reason = _ffmpeg_reason(result.returncode, result.stderr)
        raise RenderError(f"FFmpeg failed (exit {result.returncode}): {reason}")

    return result


def render_video(product, images, texts, output, spec=None, show_price=None,
                 music="auto"):
    spec = spec or VideoSpec()

    if show_price is None:
        show_price = settings.VIDEO_SHOW_PRICE

    if music == "auto":
        music = pick_music()

    output = Path(output)
    work_dir = output.parent / f"{output.stem}_work"
    work_dir.mkdir(parents=True, exist_ok=True)

    try:
        scenes = build_scenes(product, images, texts, spec, show_price)
        scene_files = []

        for index, scene in enumerate(scenes):
            frame_file = work_dir / f"scene_{index}.png"
            text_file = work_dir / f"text_{index}.png"

            compose_frame(scene.image, spec, scene.darken).save(frame_file)
            scene.text_layer.save(text_file)

            scene_files.append((frame_file, text_file))

        badge_file = work_dir / "badge.png"
        badge_layer(product.id, spec).save(badge_file)

        command = build_command(
            scene_files, badge_file, music, output, scenes, spec
        )

        with render_slot():
            try:
                run_ffmpeg(command)
            except RenderError as e:
                if not music or "SIGKILL" in str(e):
                    raise

                # Музика не має ламати рендер (див. ai/music.py): ще раз без неї
                print(f"VIDEO: render with music failed, retrying silent: {e}")
                run_ffmpeg(build_command(
                    scene_files, badge_file, None, output, scenes, spec
                ))

    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    return output


def render_product_video(product):
    """Відео товару в media/videos/product_<id>.mp4."""
    media_dir = Path("media/videos")
    media_dir.mkdir(parents=True, exist_ok=True)

    images = download_images(product)
    texts = resolve_video_texts(product)

    return render_video(
        product, images, texts, media_dir / f"product_{product.id}.mp4"
    )
