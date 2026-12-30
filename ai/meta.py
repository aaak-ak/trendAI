"""
Meta Graph API: публікація Reels в Instagram і на сторінку Facebook.

Instagram (контейнер):
  POST /{ig-user-id}/media (media_type=REELS, video_url) → id контейнера
  GET  /{container-id}?fields=status_code — чекаємо FINISHED
  POST /{ig-user-id}/media_publish (creation_id) → id поста

Facebook Page Reels:
  POST /{page-id}/video_reels upload_phase=start → video_id
  POST rupload.facebook.com/video-upload/... з заголовком file_url
  POST /{page-id}/video_reels upload_phase=finish, video_state=PUBLISHED

Відео Meta забирає сама за посиланням (Cloudinary).
Токен іде лише в заголовку Authorization — у тексти помилок, логи
й Telegram він не потрапляє.
"""
import time

import requests
from django.conf import settings

GRAPH_HOST = "https://graph.facebook.com"
RUPLOAD_HOST = "https://rupload.facebook.com"

IG_POLL_INTERVAL = 5
IG_POLL_TIMEOUT = 300
REQUEST_TIMEOUT = 60


class MetaError(Exception):
    """Meta відхилила запит або не налаштовано доступ."""


def _token():
    token = getattr(settings, "META_PAGE_ACCESS_TOKEN", "")

    if not token:
        raise MetaError("META_PAGE_ACCESS_TOKEN is not set")

    return token


def _graph_url(path):
    return f"{GRAPH_HOST}/{settings.META_GRAPH_VERSION}/{path}"


def _describe_error(data, status_code):
    error = data.get("error") if isinstance(data, dict) else None

    if isinstance(error, dict):
        parts = [
            str(error.get("message") or ""),
            f"code {error.get('code')}" if error.get("code") else "",
            f"subcode {error.get('error_subcode')}" if error.get("error_subcode") else "",
        ]
        return f"HTTP {status_code}: " + " · ".join(p for p in parts if p)

    return f"HTTP {status_code}"


def _request(method, url, headers=None, **kwargs):
    all_headers = {"Authorization": f"OAuth {_token()}"}
    all_headers.update(headers or {})

    try:
        response = requests.request(
            method, url, headers=all_headers, timeout=REQUEST_TIMEOUT, **kwargs
        )
    except requests.RequestException as e:
        # Лише тип помилки: текст винятку може містити адресу запиту
        raise MetaError(f"Network error: {type(e).__name__}") from None

    try:
        data = response.json()
    except ValueError:
        data = {}

    if response.status_code >= 400 or (isinstance(data, dict) and "error" in data):
        raise MetaError(_describe_error(data, response.status_code))

    return data


def check_page_token():
    """
    Легка перевірка токена сторінки (GET /me) для щоденного «пульсу».
    → назва сторінки; помилка — MetaError (текст без токена).
    """
    data = _request("GET", _graph_url("me"), params={"fields": "id,name"})

    page_id = str(getattr(settings, "META_PAGE_ID", "") or "")

    if page_id and str(data.get("id")) != page_id:
        raise MetaError("token belongs to another object, not META_PAGE_ID")

    return data.get("name") or str(data.get("id") or "")


# ---------- Статистика ----------

def _metric_value(item):
    """Значення метрики: total_value.value або values[0].value."""
    total = item.get("total_value")

    if isinstance(total, dict) and "value" in total:
        return total["value"]

    values = item.get("values") or []

    return values[0].get("value") if values and isinstance(values[0], dict) else None


def _parse_metrics(data):
    return {
        item.get("name"): _metric_value(item)
        for item in (data.get("data") or [])
        if isinstance(item, dict) and item.get("name")
    }


def fetch_metrics(object_id, edge, metrics):
    """
    {метрика: значення} для поста (edge: insights / video_insights).
    Meta іноді перейменовує метрики: якщо запит відхилено як «invalid
    metric» (code 100), метрики запитуються по одній і невідомі
    пропускаються. Помилка доступу (немає дозволу) — MetaError.
    """
    url = _graph_url(f"{object_id}/{edge}")

    try:
        return _parse_metrics(_request("GET", url, params={"metric": ",".join(metrics)}))

    except MetaError as e:
        if len(metrics) == 1 or "code 100" not in str(e):
            raise

    result, errors = {}, []

    for metric in metrics:
        try:
            result.update(_parse_metrics(_request("GET", url, params={"metric": metric})))
        except MetaError as e:
            errors.append(str(e))

    if not result and errors:
        raise MetaError(errors[0])

    return result


# ---------- Instagram ----------

def publish_instagram_reel(video_url, caption, poll_interval=None, timeout=None):
    """(media_id, permalink). Помилка — MetaError."""
    ig_user_id = settings.META_IG_USER_ID

    if not ig_user_id:
        raise MetaError("META_IG_USER_ID is not set")

    poll_interval = IG_POLL_INTERVAL if poll_interval is None else poll_interval
    timeout = IG_POLL_TIMEOUT if timeout is None else timeout

    container = _request("POST", _graph_url(f"{ig_user_id}/media"), data={
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption,
        "share_to_feed": "true",
    })
    container_id = container["id"]

    deadline = time.monotonic() + timeout

    while True:
        state = _request(
            "GET", _graph_url(container_id), params={"fields": "status_code,status"}
        )
        code = state.get("status_code")

        if code == "FINISHED":
            break

        if code in ("ERROR", "EXPIRED"):
            raise MetaError(
                f"Instagram processing {code}: {str(state.get('status', ''))[:200]}"
            )

        if time.monotonic() >= deadline:
            raise MetaError("Instagram processing timeout")

        time.sleep(poll_interval)

    published = _request(
        "POST", _graph_url(f"{ig_user_id}/media_publish"),
        data={"creation_id": container_id},
    )
    media_id = published["id"]

    permalink = ""
    try:
        permalink = _request(
            "GET", _graph_url(media_id), params={"fields": "permalink"}
        ).get("permalink", "")
    except MetaError as e:
        print(f"INSTAGRAM PERMALINK SKIPPED ({media_id}): {e}")

    return media_id, permalink


# ---------- Facebook Page ----------

def publish_facebook_reel(video_url, description):
    """(video_id, permalink). Помилка — MetaError."""
    page_id = settings.META_PAGE_ID

    if not page_id:
        raise MetaError("META_PAGE_ID is not set")

    start = _fb_step(
        "start", "POST", _graph_url(f"{page_id}/video_reels"),
        data={"upload_phase": "start"},
    )
    video_id = start["video_id"]
    upload_url = start.get("upload_url") or (
        f"{RUPLOAD_HOST}/video-upload/{settings.META_GRAPH_VERSION}/{video_id}"
    )

    # Facebook сам завантажує відео за посиланням
    _fb_step("upload", "POST", upload_url, headers={"file_url": video_url})

    _fb_step("finish", "POST", _graph_url(f"{page_id}/video_reels"), data={
        "upload_phase": "finish",
        "video_id": video_id,
        "video_state": "PUBLISHED",
        "description": description,
    })

    return video_id, f"https://www.facebook.com/reel/{video_id}"


def _fb_step(step, method, url, **kwargs):
    """_request, але в тексті помилки видно, на якому кроці відмова."""
    try:
        return _request(method, url, **kwargs)
    except MetaError as e:
        raise MetaError(f"facebook {step}: {e}") from None
