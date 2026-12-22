"""
Спільні налаштування pytest для всього проєкту.
"""
import pytest

from config.celery import app as celery_app


@pytest.fixture(autouse=True)
def _celery_eager():
    """
    У тестах Celery завжди виконує задачі одразу, без Redis —
    навіть якщо в локальному .env задано REDIS_URL.
    """
    previous = (
        celery_app.conf.task_always_eager,
        celery_app.conf.broker_url,
    )

    celery_app.conf.task_always_eager = True
    celery_app.conf.broker_url = "memory://"

    yield

    celery_app.conf.task_always_eager, celery_app.conf.broker_url = previous


@pytest.fixture(autouse=True)
def _no_real_cloudinary_music(settings):
    """
    Тести не звертаються до справжнього Cloudinary по музику:
    без папки Cloudinary і з порожнім кешем каталогу.
    """
    from ai import music

    settings.VIDEO_MUSIC_CLOUDINARY_FOLDER = ""
    music.reset_cache()

    yield

    music.reset_cache()


@pytest.fixture(autouse=True)
def _no_real_telegram(settings, monkeypatch):
    """
    Тести ніколи не пишуть у справжній Telegram, навіть якщо
    в локальному .env є токен і чати.
    """
    settings.TELEGRAM_ADMIN_CHAT_ID = ""
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
