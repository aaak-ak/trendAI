import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# Брокер і режим роботи — з налаштувань Django (CELERY_*),
# див. блок «Фонові задачі» в config/settings.py
app = Celery("config")

app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
