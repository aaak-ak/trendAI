"""
Video Factory:
- план сцен і таймлайн (хук, переваги, ціна, CTA; зациклення);
- текст лише в безпечній зоні платформ;
- тексти для відео: з Content, з AI (дешева модель), запасні;
- стара ціна з AliExpress;
- музика: тиха доріжка або трек із папки;
- справжній рендер маленького відео через FFmpeg (якщо FFmpeg є).

Реальних запитів до AI, AliExpress і завантажень фото немає.
"""
import json
import sys
import shutil
import subprocess
from decimal import Decimal
from io import BytesIO
from unittest import mock

import pytest
from PIL import Image

from ai import services, video_factory
from ai.aliexpress_service import _original_price
from ai.models import Content
from ai.video_factory import VideoSpec, VideoTexts
from product_engine.models import Product, ProductImage

SMALL = VideoSpec(width=216, height=384, fps=10, preset="ultrafast", crf=30)

TEXTS = VideoTexts(
    hook="Why didn't I buy this sooner",
    benefits=["No drilling needed", "Fits any cabinet", "Holds 10 kg"],
)

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def make_image(color="red", size=(400, 300)):
    return Image.new("RGB", size, color)


@pytest.fixture
def product(db):
    return Product.objects.bulk_create([
        Product(
            title="Wall Mounted Kitchen Organizer Cabinet Storage Box",
            price=Decimal("12.50"),
            original_price=Decimal("24.99"),
            aliexpress_id="777",
            image_url="https://img.example.com/main.jpg",
        )
    ])[0]


@pytest.fixture
def images():
    return [make_image("red"), make_image("green"), make_image("blue")]


# ---------- План сцен ----------

def test_scene_plan_full(product, images):
    scenes = video_factory.build_scenes(product, images, TEXTS, SMALL)

    # За замовчуванням без ціни: «CHECK TODAY'S PRICE» замість цифр
    assert [scene.kind for scene in scenes] == [
        "hook", "benefit", "benefit", "benefit", "deal", "cta",
    ]
    # CTA на тому ж фото, що й хук — відео зациклюється
    assert scenes[-1].image is scenes[0].image


def test_price_scene_only_when_enabled(product, images):
    scenes = video_factory.build_scenes(
        product, images, TEXTS, SMALL, show_price=True
    )

    kinds = [scene.kind for scene in scenes]
    assert "price" in kinds and "deal" not in kinds


def test_render_follows_show_price_setting(settings, product, images, tmp_path):
    settings.VIDEO_SHOW_PRICE = False
    captured = {}

    def fake_build(product_, images_, texts_, spec_, show_price):
        captured["show_price"] = show_price
        raise RuntimeError("stop")

    with mock.patch.object(video_factory, "build_scenes", side_effect=fake_build):
        with pytest.raises(RuntimeError):
            video_factory.render_video(
                product, images, TEXTS, tmp_path / "v.mp4", spec=SMALL,
                music=None,
            )

    assert captured["show_price"] is False


def test_scene_plan_without_benefits(product, images):
    texts = VideoTexts(hook="Hook", benefits=[])

    scenes = video_factory.build_scenes(product, images, texts, SMALL)

    kinds = [scene.kind for scene in scenes]
    assert kinds[0] == "hook" and kinds[-1] == "cta"
    assert "price" not in kinds
    assert 1 <= kinds.count("benefit") <= 2


def test_single_image_is_enough(product):
    scenes = video_factory.build_scenes(
        product, [make_image()], TEXTS, SMALL
    )

    assert len(scenes) == 6


def test_timeline():
    spec = VideoSpec()
    scenes = [
        video_factory.Scene("hook", None, 2.6, "zoom_in"),
        video_factory.Scene("benefit", None, 2.4, "pan_right"),
        video_factory.Scene("cta", None, 2.6, "zoom_out"),
    ]

    offsets, total, cta_start = video_factory.timeline(scenes, spec)

    assert offsets == [2.25, 4.3]
    assert total == pytest.approx(2.6 + 2.4 + 2.6 - 2 * 0.35)
    assert cta_start == 4.3


def test_full_video_length_is_short_form(product, images):
    scenes = video_factory.build_scenes(product, images, TEXTS, VideoSpec())
    _, total, _ = video_factory.timeline(scenes, VideoSpec())

    assert 12 <= total <= 16


# ---------- Безпечна зона ----------

def _bbox(layer):
    return layer.getbbox()  # межі непрозорих пікселів


def test_text_layers_stay_in_safe_zone(product):
    spec = VideoSpec()

    layers = {
        "hook": video_factory.hook_layer(
            "This is a very long hook that must wrap nicely on screen", spec
        ),
        "benefit": video_factory.benefit_layer("Fits any cabinet", spec),
        "price": video_factory.price_layer(
            Decimal("12.50"), Decimal("24.99"), spec
        ),
        "deal": video_factory.deal_layer(spec),
        "cta": video_factory.cta_layer(241, spec),
    }

    for name, layer in layers.items():
        left, top, right, bottom = _bbox(layer)

        assert top >= spec.safe_top - spec.px(10), name
        assert bottom <= spec.safe_bottom, name
        assert left >= spec.px(40), name
        assert right <= spec.width - spec.px(40), name

    # Нижній текст не заходить під кнопки праворуч
    _, _, right, _ = _bbox(layers["benefit"])
    assert right <= spec.width - spec.safe_side + spec.px(30)


def test_long_hook_fits_three_lines():
    spec = VideoSpec()
    layer = Image.new("RGBA", (spec.width, spec.height))
    draw = video_factory.ImageDraw.Draw(layer)

    _, lines, _ = video_factory.fit_text(
        draw, "word " * 30, spec.px(96), spec.width - spec.px(200),
        max_lines=3,
    )

    assert len(lines) <= 3


def test_price_without_discount_has_no_badge():
    spec = VideoSpec()

    with_discount = video_factory.price_layer(
        Decimal("12.50"), Decimal("24.99"), spec
    )
    without = video_factory.price_layer(Decimal("12.50"), None, spec)

    # Без знижки блок нижчий (немає бейджа й старої ціни)
    assert _bbox(without)[1] > _bbox(with_discount)[1]


# ---------- Тексти для відео ----------

def test_clean_video_text_removes_emoji_and_limits_length():
    assert services.clean_video_text('🔥 "Stop scrolling" 🔥', 60) == (
        "Stop scrolling"
    )
    assert len(services.clean_video_text("word " * 40, 32)) <= 32


def test_texts_from_content_without_ai(product):
    Content.objects.create(
        product=product,
        video_hook="Kitchen chaos ends here",
        video_benefits="No drilling\nFits any door",
    )

    with mock.patch.object(services, "generate_video_texts") as generate:
        texts = video_factory.resolve_video_texts(product)

    generate.assert_not_called()
    assert texts.hook == "Kitchen chaos ends here"
    assert texts.benefits == ["No drilling", "Fits any door"]


def test_missing_texts_generated_with_cheap_model_and_saved(settings, product):
    settings.PIPELINE_AI_MODEL = "claude-haiku-5-5"
    content = Content.objects.create(product=product, hook="Old long hook")
    models_used = []

    def fake_generate(title):
        models_used.append(services._model_override.get())
        return "Tidy kitchen fast", ["No tools", "Strong hold", "Easy clean"]

    with mock.patch.object(
        services, "generate_video_texts", side_effect=fake_generate
    ):
        texts = video_factory.resolve_video_texts(product)

    assert models_used == ["claude-haiku-5-5"]
    assert texts.hook == "Tidy kitchen fast"

    content.refresh_from_db()
    assert content.video_hook == "Tidy kitchen fast"
    assert content.video_benefit_list == [
        "No tools", "Strong hold", "Easy clean",
    ]


def test_texts_fallback_when_ai_fails(product):
    Content.objects.create(
        product=product, hook="Your kitchen deserves this amazing upgrade today"
    )

    with mock.patch.object(
        services, "generate_video_texts", return_value=("", [])
    ):
        texts = video_factory.resolve_video_texts(product)

    assert texts.hook == "Your kitchen deserves this amazing upgrade today"
    assert texts.benefits == []


def test_bundle_returns_video_texts():
    data = {
        "description": "Nice.",
        "hook": "Hook.",
        "hashtags": ["#a"],
        "tiktok_script": "Line.",
        "video_hook": "🔥 Tidy kitchen fast",
        "video_benefits": ["No tools", "", "Strong hold 💪", "Extra", "More"],
    }
    response = mock.Mock(
        stop_reason="end_turn",
        content=[mock.Mock(type="text", text=json.dumps(data))],
    )

    with mock.patch.object(services, "_create_message", return_value=response):
        bundle = services.generate_content_bundle("x")

    assert bundle["video_hook"] == "Tidy kitchen fast"
    assert bundle["video_benefits"] == ["No tools", "Strong hold", "Extra"]


# ---------- Стара ціна ----------

@pytest.mark.parametrize("item, expected", [
    ({"price": "12.50", "original_price": "24.99"}, Decimal("24.99")),
    ({"price": "12.50", "original_price": "12.50"}, None),
    ({"price": "12.50", "original_price": None}, None),
    ({"price": "12.50"}, None),
    ({"price": "12.50", "original_price": "abc"}, None),
])
def test_original_price(item, expected):
    assert _original_price(item) == expected


# ---------- Фото ----------

def _jpeg_bytes():
    buffer = BytesIO()
    make_image().save(buffer, "JPEG")
    return buffer.getvalue()


def test_download_skips_broken_images(product):
    ProductImage.objects.create(product=product, image_url="https://x/1.jpg", order=0)
    ProductImage.objects.create(product=product, image_url="https://x/2.jpg", order=1)

    good = mock.Mock(content=_jpeg_bytes())
    bad = mock.Mock(content=b"not an image")

    with mock.patch.object(
        video_factory.requests, "get", side_effect=[bad, good]
    ):
        images = video_factory.download_images(product)

    assert len(images) == 1


def test_download_falls_back_to_main_image(product):
    with mock.patch.object(
        video_factory.requests, "get",
        return_value=mock.Mock(content=_jpeg_bytes()),
    ) as get:
        images = video_factory.download_images(product)

    assert len(images) == 1
    assert get.call_args.args[0] == "https://img.example.com/main.jpg"


def test_download_without_images_raises(db):
    product = Product.objects.bulk_create([Product(title="X", price=1)])[0]

    with pytest.raises(ValueError):
        video_factory.download_images(product)


# ---------- Команда FFmpeg і музика ----------

def _command(product, images, music=None):
    scenes = video_factory.build_scenes(product, images, TEXTS, SMALL)
    files = [(f"f{i}.png", f"t{i}.png") for i in range(len(scenes))]

    command = video_factory.build_command(
        files, "badge.png", music, "out.mp4", scenes, SMALL
    )

    return scenes, command


def test_command_structure(product, images):
    scenes, command = _command(product, images)
    graph = command[command.index("-filter_complex") + 1]
    _, _, cta_start = video_factory.timeline(scenes, SMALL)

    assert graph.count("zoompan=") == len(scenes)
    assert graph.count("xfade=") == len(scenes) - 1
    assert f"enable='lt(t,{cta_start:.3f})'" in graph
    assert "anullsrc" in " ".join(command)
    assert "+faststart" in command
    assert command[-1] == "out.mp4"


def test_command_with_music(product, images, settings):
    settings.VIDEO_MUSIC_VOLUME = 0.3

    _, command = _command(product, images, music="track.mp3")
    graph = command[command.index("-filter_complex") + 1]

    assert "track.mp3" in command
    assert "afade=t=out" in graph
    assert "volume=0.3" in graph
    assert "anullsrc" not in " ".join(command)


def test_pick_music(settings, tmp_path):
    settings.VIDEO_MUSIC_DIR = tmp_path

    assert video_factory.pick_music() is None

    (tmp_path / "notes.txt").write_text("not music")
    (tmp_path / "track.mp3").write_bytes(b"")

    assert video_factory.pick_music() == tmp_path / "track.mp3"


def test_pick_music_missing_folder(settings, tmp_path):
    settings.VIDEO_MUSIC_DIR = tmp_path / "missing"

    assert video_factory.pick_music() is None


# ---------- Справжній рендер ----------

def _probe(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,width,height:format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout)


@pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg is not installed")
def test_real_render(product, images, tmp_path):
    output = tmp_path / "video.mp4"

    video_factory.render_video(
        product, images, TEXTS, output, spec=SMALL, music=None
    )

    assert output.is_file()
    # Проміжні файли прибрано
    assert not (tmp_path / "video_work").exists()

    info = _probe(output)
    streams = {stream["codec_type"]: stream for stream in info["streams"]}

    assert streams["video"]["width"] == 216
    assert streams["video"]["height"] == 384
    assert "audio" in streams

    scenes = video_factory.build_scenes(product, images, TEXTS, SMALL)
    _, total, _ = video_factory.timeline(scenes, SMALL)
    assert float(info["format"]["duration"]) == pytest.approx(total, abs=0.3)


@pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg is not installed")
def test_real_render_with_music(product, images, tmp_path):
    music = tmp_path / "tone.wav"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=3", str(music)],
        check=True,
    )
    output = tmp_path / "video.mp4"

    video_factory.render_video(
        product, images, TEXTS, output, spec=SMALL, music=music,
    )

    streams = {s["codec_type"] for s in _probe(output)["streams"]}
    assert streams == {"video", "audio"}


# ---------- Помилки FFmpeg ----------

def test_ffmpeg_reason_shows_stderr_tail_and_kill():
    reason = video_factory._ffmpeg_reason(1, "line1\n\nline2\nline3\nInvalid data found\n")
    assert reason == "line2 | line3 | Invalid data found"

    assert "out of memory" in video_factory._ffmpeg_reason(-9, "")


def test_run_ffmpeg_error_starts_with_reason():
    command = [sys.executable, "-c", "import sys; sys.stderr.write('boom\\n'); sys.exit(3)"]

    with pytest.raises(video_factory.RenderError) as error:
        video_factory.run_ffmpeg(command)

    assert str(error.value) == "FFmpeg failed (exit 3): boom"


@pytest.mark.skipif(not HAS_FFMPEG, reason="FFmpeg is not installed")
def test_broken_music_falls_back_to_silent(product, images, tmp_path):
    music = tmp_path / "broken.mp3"
    music.write_bytes(b"not audio at all")
    output = tmp_path / "video.mp4"

    video_factory.render_video(
        product, images, TEXTS, output, spec=SMALL, music=music,
    )

    streams = {s["codec_type"] for s in _probe(output)["streams"]}
    assert streams == {"video", "audio"}


def test_render_slot_runs_one_render_at_a_time(tmp_path, monkeypatch):
    import threading
    import time

    monkeypatch.setattr(video_factory, "RENDER_LOCK", tmp_path / "render.lock")
    events = []

    def render(name):
        with video_factory.render_slot():
            events.append(f"{name}-start")
            time.sleep(0.2)
            events.append(f"{name}-end")

    threads = [threading.Thread(target=render, args=(n,)) for n in ("a", "b")]
    for thread in threads:
        thread.start()
        time.sleep(0.05)
    for thread in threads:
        thread.join()

    assert events == ["a-start", "a-end", "b-start", "b-end"]
