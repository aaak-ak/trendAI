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
