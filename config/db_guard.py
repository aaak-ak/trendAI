"""
Запобіжник: локальна розробка (DEBUG=True) не повинна працювати
з віддаленою (продовою) базою даних.

Свідомо підключитися до віддаленої бази локально можна лише
з ALLOW_REMOTE_DB=true.
"""
from urllib.parse import urlparse

from django.core.exceptions import ImproperlyConfigured

LOCAL_DB_HOSTS = {"localhost", "127.0.0.1", "::1", "db", ""}


def check_database_safety(database_url, debug, allow_remote=False):
    """
    Кидає ImproperlyConfigured, якщо DEBUG=True, а DATABASE_URL
    вказує не на локальну базу. На проді (DEBUG=False) нічого не робить.
    """
    if not debug or allow_remote or not database_url:
        return

    host = (urlparse(database_url).hostname or "").lower()

    if host in LOCAL_DB_HOSTS:
        return

    raise ImproperlyConfigured(
        f"DJANGO_DEBUG=true, but DATABASE_URL points to a remote host "
        f"({host}). Use the local database (docker-compose.dev.yml) "
        f"or set ALLOW_REMOTE_DB=true if this is intentional."
    )
