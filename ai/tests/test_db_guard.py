"""
Запобіжник бази даних: локально (DEBUG=True) — лише локальна база.
"""
import pytest
from django.core.exceptions import ImproperlyConfigured

from config.db_guard import check_database_safety

REMOTE_URL = "postgresql://user:pass@example.proxy.rlwy.net:12345/railway"


@pytest.mark.parametrize("url", [
    "postgresql://trendai:trendai@localhost:5433/trendai",
    "postgresql://trendai:trendai@127.0.0.1:5433/trendai",
    "postgresql://postgres:postgres@db:5432/trendai",
    "sqlite:///db.sqlite3",
    "",
    None,
])
def test_local_database_allowed_in_debug(url):
    check_database_safety(url, debug=True)


def test_remote_database_blocked_in_debug():
    with pytest.raises(ImproperlyConfigured) as error:
        check_database_safety(REMOTE_URL, debug=True)

    # Пароль не потрапляє в текст помилки
    assert "pass" not in str(error.value)
    assert "ALLOW_REMOTE_DB" in str(error.value)


def test_remote_database_allowed_when_explicit():
    check_database_safety(REMOTE_URL, debug=True, allow_remote=True)


def test_remote_database_allowed_in_production():
    check_database_safety(REMOTE_URL, debug=False)
