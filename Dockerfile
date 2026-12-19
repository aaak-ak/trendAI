FROM python:3.11-slim

WORKDIR /app

# print() одразу потрапляє в логи Railway (без буферизації в gunicorn)
ENV PYTHONUNBUFFERED=1

# FFmpeg і шрифти для Video Factory (генерація відео на сайті)
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

# Скопіювати requirements.txt і встановити залежності
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Скопіювати весь код
COPY . .

# AliExpress SDK (пакет iop) з репозиторію — потрібен для імпорту товарів
# і партнерських посилань на сайті (локально встановлений через pip -e)
RUN pip install --no-cache-dir ./aliexpress_sdk/python

# команда виконає міграції та збір статики перед запуском Gunicorn.
# --timeout 120: імпорт товарів і генерація відео довші за типові 30 с.
CMD ["bash", "-c", "python manage.py migrate --noinput && python manage.py collectstatic --noinput && gunicorn config.wsgi:application --bind 0.0.0.0:10000 --timeout 120"]
