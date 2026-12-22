"""
Музика з Cloudinary (ai/music.py):
- лише аудіо з папки; обидва режими папок (asset_folder і prefix);
- каталог кешується на годину, трек завантажується один раз;
- будь-яка помилка Cloudinary → локальна папка → тиша, рендер не ламається;
- порожнє VIDEO_MUSIC_CLOUDINARY_FOLDER вимикає Cloudinary.

Реальних запитів до Cloudinary немає.
"""
from unittest import mock

import pytest

from ai import music, video_factory

AUDIO = {
    "public_id": "music/happy_upbeat",
    "secure_url": "https://res.cloudinary.com/demo/video/upload/music/happy_upbeat.mp3",
    "format": "mp3",
}
VIDEO = {
    "public_id": "music/clip",
    "secure_url": "https://res.cloudinary.com/demo/video/upload/music/clip.mp4",
    "format": "mp4",
}


@pytest.fixture
def folder(settings, tmp_path, monkeypatch):
    settings.VIDEO_MUSIC_CLOUDINARY_FOLDER = "music"
    settings.VIDEO_MUSIC_DIR = tmp_path / "no-local-music"
    monkeypatch.setattr(music, "CACHE_DIR", tmp_path / "cache")
    return "music"


def fake_api(by_folder=None, by_prefix=None, folder_error=None):
    api = mock.Mock()

    if folder_error:
        api.resources_by_asset_folder.side_effect = folder_error
    else:
        api.resources_by_asset_folder.return_value = {"resources": by_folder or []}

    api.resources.return_value = {"resources": by_prefix or []}
    return api


# ---------- Каталог ----------

def test_tracks_only_audio_from_dynamic_folder(folder):
    api = fake_api(by_folder=[AUDIO, VIDEO])

    with mock.patch.object(music, "_api", return_value=api):
        tracks = music.cloudinary_tracks()

    assert tracks == [{
        "public_id": "music/happy_upbeat",
        "url": AUDIO["secure_url"],
        "format": "mp3",
    }]
    api.resources_by_asset_folder.assert_called_once_with(
        "music", resource_type="video", max_results=100
    )
    api.resources.assert_not_called()


def test_fixed_folders_fallback_to_prefix(folder):
    api = fake_api(by_folder=[], by_prefix=[AUDIO])

    with mock.patch.object(music, "_api", return_value=api):
        tracks = music.cloudinary_tracks()

    assert len(tracks) == 1
    api.resources.assert_called_once_with(
        type="upload", resource_type="video", prefix="music/", max_results=100
    )


def test_asset_folder_error_falls_back_to_prefix(folder):
    api = fake_api(by_prefix=[AUDIO], folder_error=RuntimeError("not supported"))

    with mock.patch.object(music, "_api", return_value=api):
        assert len(music.cloudinary_tracks()) == 1


def test_catalog_is_cached_for_an_hour(folder):
    api = fake_api(by_folder=[AUDIO])

    with mock.patch.object(music, "_api", return_value=api):
        music.cloudinary_tracks(now=1000)
        music.cloudinary_tracks(now=1000 + music.CATALOG_TTL - 1)
        assert api.resources_by_asset_folder.call_count == 1

        music.cloudinary_tracks(now=1000 + music.CATALOG_TTL + 1)
        assert api.resources_by_asset_folder.call_count == 2


def test_empty_folder_setting_skips_cloudinary(settings):
    settings.VIDEO_MUSIC_CLOUDINARY_FOLDER = ""

    with mock.patch.object(music, "_api") as api:
        assert music.cloudinary_tracks() == []

    api.assert_not_called()


# ---------- Завантаження ----------

def test_track_downloaded_once(folder):
    track = {"public_id": "music/happy upbeat", "url": AUDIO["secure_url"], "format": "mp3"}
    response = mock.Mock(content=b"ID3-audio")

    with mock.patch.object(music.requests, "get", return_value=response) as get:
        first = music.download_track(track)
        second = music.download_track(track)

    assert first == second
    assert first.read_bytes() == b"ID3-audio"
    # Безпечне ім'я файлу: без «/» і пробілів
    assert first.name == "music_happy_upbeat.mp3"
    get.assert_called_once()


def test_pick_track_from_cloudinary(folder):
    api = fake_api(by_folder=[AUDIO])

    with mock.patch.object(music, "_api", return_value=api), \
         mock.patch.object(music.requests, "get", return_value=mock.Mock(content=b"x")):
        path = music.pick_track()

    assert path.name == "music_happy_upbeat.mp3"
    assert path.is_file()


# ---------- Запасні варіанти ----------

def test_cloudinary_error_uses_local_folder(folder, settings, tmp_path):
    local = tmp_path / "local"
    local.mkdir()
    (local / "track.mp3").write_bytes(b"x")
    settings.VIDEO_MUSIC_DIR = local

    with mock.patch.object(music, "_api", side_effect=RuntimeError("Cloudinary down")):
        assert music.pick_track() == local / "track.mp3"


def test_download_error_uses_local_folder_or_silence(folder):
    api = fake_api(by_folder=[AUDIO])

    with mock.patch.object(music, "_api", return_value=api), \
         mock.patch.object(music.requests, "get", side_effect=OSError("timeout")):
        # Локальної папки немає — тиха доріжка, без винятку
        assert music.pick_track() is None


def test_no_tracks_anywhere_is_silence(folder):
    api = fake_api()

    with mock.patch.object(music, "_api", return_value=api):
        assert music.pick_track() is None


def test_video_factory_uses_music_module():
    with mock.patch.object(music, "pick_track", return_value="track.mp3") as pick:
        assert video_factory.pick_music() == "track.mp3"

    pick.assert_called_once()
