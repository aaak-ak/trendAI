"""
Музика для відео: ліцензовані треки з папки Cloudinary (VIDEO_MUSIC_CLOUDINARY_FOLDER).

Треки не зберігаються в репозиторії (він публічний, а ліцензії
забороняють поширювати аудіофайли) — лише в Cloudinary.

- Список треків кешується на CATALOG_TTL (не запитуємо API для кожного відео).
- Вибраний трек завантажується в CACHE_DIR один раз і далі береться звідти.
- Порядок: Cloudinary → локальна VIDEO_MUSIC_DIR (для розробки) → тиша.
- Жодна помилка не ламає рендер: тоді відео з тихою доріжкою.

Cloudinary зберігає аудіо як resource_type="video".
Підтримано обидва режими папок: dynamic (asset_folder) і fixed (prefix).
"""
import random
import re
import tempfile
import time
from pathlib import Path

import requests
from django.conf import settings

MUSIC_EXTENSIONS = {".mp3", ".m4a", ".aac", ".wav", ".ogg"}
AUDIO_FORMATS = {ext.lstrip(".") for ext in MUSIC_EXTENSIONS}

CATALOG_TTL = 3600
CACHE_DIR = Path(tempfile.gettempdir()) / "trendai_music"
DOWNLOAD_TIMEOUT = 60

_catalog = {"tracks": None, "loaded_at": 0.0}


def _api():
    import cloudinary.api

    # Налаштовує cloudinary з CLOUDINARY_STORAGE (як і сховище відео)
    import cloudinary_storage.app_settings  # noqa: F401

    return cloudinary.api


def _is_audio(resource):
    return str(resource.get("format", "")).lower() in AUDIO_FORMATS


def _list_resources(folder):
    api = _api()

    # Нові акаунти (dynamic folders): папка — це asset_folder
    try:
        result = api.resources_by_asset_folder(
            folder, resource_type="video", max_results=100
        )
        resources = result.get("resources", [])

        if resources:
            return resources
    except Exception as e:
        print(f"MUSIC: asset_folder lookup skipped: {type(e).__name__}")

    # Старі акаунти (fixed folders): папка — частина public_id
    result = api.resources(
        type="upload", resource_type="video", prefix=f"{folder}/", max_results=100
    )
    return result.get("resources", [])


def cloudinary_tracks(now=None):
    """[{public_id, url, format}] аудіо з папки Cloudinary (з кешем)."""
    folder = getattr(settings, "VIDEO_MUSIC_CLOUDINARY_FOLDER", "")

    if not folder:
        return []

    now = time.monotonic() if now is None else now

    if (
        _catalog["tracks"] is not None
        and now - _catalog["loaded_at"] < CATALOG_TTL
    ):
        return _catalog["tracks"]

    tracks = [
        {
            "public_id": resource["public_id"],
            "url": resource.get("secure_url") or resource.get("url"),
            "format": str(resource.get("format", "mp3")).lower(),
        }
        for resource in _list_resources(folder)
        if _is_audio(resource) and (resource.get("secure_url") or resource.get("url"))
    ]

    _catalog["tracks"] = tracks
    _catalog["loaded_at"] = now

    return tracks


def _cache_path(track):
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", track["public_id"])
    return CACHE_DIR / f"{safe}.{track['format']}"


def download_track(track):
    """Локальний шлях до треку (завантажує один раз)."""
    path = _cache_path(track)

    if path.is_file() and path.stat().st_size > 0:
        return path

    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    response = requests.get(track["url"], timeout=DOWNLOAD_TIMEOUT)
    response.raise_for_status()

    # Спершу в тимчасовий файл: обірване завантаження не лишить «битий» трек
    partial = path.with_suffix(path.suffix + ".part")
    partial.write_bytes(response.content)
    partial.replace(path)

    return path


def local_track():
    folder = Path(getattr(settings, "VIDEO_MUSIC_DIR", ""))

    if not folder.is_dir():
        return None

    tracks = sorted(
        path for path in folder.iterdir()
        if path.suffix.lower() in MUSIC_EXTENSIONS
    )

    return random.choice(tracks) if tracks else None


def pick_track():
    """Шлях до випадкового треку або None (тоді відео з тихою доріжкою)."""
    try:
        tracks = cloudinary_tracks()

        if tracks:
            return download_track(random.choice(tracks))

    except Exception as e:
        print(f"MUSIC: Cloudinary unavailable, trying local folder: {type(e).__name__}: {e}")

    try:
        return local_track()
    except Exception as e:
        print(f"MUSIC: local folder unavailable: {type(e).__name__}: {e}")
        return None


def reset_cache():
    """Для тестів і після завантаження нових треків."""
    _catalog["tracks"] = None
    _catalog["loaded_at"] = 0.0
