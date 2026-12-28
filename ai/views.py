import os
import requests

from django.shortcuts import (
    render,
    redirect,
    get_object_or_404,
)
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required

from rest_framework import viewsets

from django.conf import settings

from ai.jobs import enqueue_import, enqueue_pipeline, enqueue_video
from ai.models import Content, Job, Publication, Video
from ai.serializers import ContentSerializer

from .services import (
    generate_content_bundle,
    generate_telegram_post,
)

from product_engine.models import Product


def send_to_telegram(message, preview_url=None):
    """HTML-пост у канал; помилка пишеться в лог і не ламає сторінку."""
    from ai.telegram import TelegramError, send_message

    try:
        send_message(message, preview_url=preview_url)

    except (TelegramError, requests.RequestException) as e:
        print("TELEGRAM ERROR:", e)

# --- Django views для HTML ---
@login_required
def ai_generate(request):

    products = Product.objects.all()

    if request.method == "POST":

        title = request.POST.get("title")

        product = Product.objects.filter(title=title).first()

        # Один запит до AI замість чотирьох (повний TikTok-сценарій)
        bundle = generate_content_bundle(title)

        description = bundle["description"]

        hook = bundle["hook"]

        hashtags = bundle["hashtags"]

        tiktok_script = bundle["tiktok_script"]

        telegram_post = bundle.get("telegram_post") or generate_telegram_post(title)

        if product:

            content = Content.objects.filter(
                product=product
            ).order_by("-created_at").first()

            if content:

                content.hook = hook
                content.problem_solution = description
                content.cta = "Click the affiliate link to learn more."
                content.tiktok_script = tiktok_script
                content.telegram_post = telegram_post
                content.hashtags = " ".join(hashtags)
                content.video_hook = bundle.get("video_hook") or ""
                content.video_benefits = "\n".join(
                    bundle.get("video_benefits") or []
                )

                content.save()

                product.workflow_status = "READY"
                product.save()

            else:

                Content.objects.create(
                    product=product,
                    hook=hook,
                    problem_solution=description,
                    cta="Click the affiliate link to learn more.",
                    tiktok_script=tiktok_script,
                    telegram_post=telegram_post,
                    hashtags=" ".join(hashtags),
                    video_hook=bundle.get("video_hook") or "",
                    video_benefits="\n".join(
                        bundle.get("video_benefits") or []
                    ),
                )

                product.workflow_status = "READY"
                product.save()

        return render(
            request,
            "ai/result.html",
            {
                "title": title,
                "description": description,
                "hook": hook,
                "hashtags": hashtags,
                "tiktok_script": tiktok_script,
                "telegram_post": telegram_post
            }
        )

    return render(
        request,
        "ai/generate.html",
        {
            "products": products
        }
    )


def index(request):
    """
    Головна сторінка AI‑модуля.
    """
    return render(request, "ai/index.html")

@login_required
def import_products_page(request):

    jobs = list(
        Job.objects.filter(kind=Job.KIND_IMPORT)[:10]
    )

    return render(
        request,
        "ai/import_products.html",
        {
            "jobs": jobs,
            "latest_job": jobs[0] if jobs else None,
            "has_active_jobs": any(job.is_active for job in jobs),
        }
    )

@login_required
@require_POST
def import_products_submit(request):

    keyword = request.POST.get(
        "keyword",
        ""
    ).strip()

    if keyword:
        # Імпорт іде у фоні; статус — на сторінці імпорту
        enqueue_import(keyword, request.user)

    return redirect(
        "ai:import_products"
    )

@login_required
@require_POST
def generate_video(request, product_id):

    product = get_object_or_404(
        Product,
        id=product_id
    )

    # Відео + посилання TikTok генеруються у фоні (ai/tasks.py).
    # Повторний клік, поки задача активна, нічого не створює.
    enqueue_video(product, request.user)

    return redirect(
        "ai:content_hub"
    )

@login_required
def job_list(request):

    jobs = list(
        Job.objects.select_related("product")[:30]
    )

    return render(
        request,
        "ai/jobs.html",
        {
            "jobs": jobs,
            "has_active_jobs": any(job.is_active for job in jobs),
            "pipeline_enabled": settings.PIPELINE_ENABLED,
            "pipeline_hour": settings.PIPELINE_HOUR,
            "pipeline_count": settings.PIPELINE_DAILY_COUNT,
        }
    )

@login_required
def earnings(request):
    from ai.earnings import summary

    return render(
        request,
        "ai/earnings.html",
        {
            **summary(),
            "report_hour": settings.EARNINGS_REPORT_HOUR,
        }
    )

@login_required
@require_POST
def earnings_sync(request):
    from ai.jobs import _is_eager
    from ai.tasks import run_earnings_sync

    # Без Redis — одразу; з Redis — у worker (результат після оновлення)
    if _is_eager(run_earnings_sync):
        run_earnings_sync.apply()
    else:
        try:
            run_earnings_sync.delay()
        except Exception as e:
            print(f"EARNINGS SYNC NOT QUEUED: {type(e).__name__}: {e}")

    return redirect(
        "ai:earnings"
    )

@login_required
@require_POST
def run_pipeline_now(request):

    # Ручний запуск для перевірки; повторний, поки конвеєр працює, ігнорується
    enqueue_pipeline(request.user, manual=True)

    return redirect(
        "ai:job_list"
    )

@login_required
@require_POST
def publish_content(request, product_id):
    product = get_object_or_404(
        Product,
        id=product_id
    )

    from ai.telegram import build_product_message
    from ai.telegram import preview_url as telegram_preview_url

    send_to_telegram(
        build_product_message(product), preview_url=telegram_preview_url(product)
    )

    product.workflow_status = "PUBLISHED"

    product.save()

    return redirect(
        "ai:content_hub"
    )

@login_required
@require_POST
def bulk_publish(request):

    product_ids = request.POST.getlist(
        "product_ids"
    )

    products = Product.objects.filter(
        id__in=product_ids,
        workflow_status="READY",
    )

    from ai.telegram import build_product_message
    from ai.telegram import preview_url as telegram_preview_url

    for product in products:

        print("PUBLISHING:", product.id, product.title)

        send_to_telegram(
            build_product_message(product),
            preview_url=telegram_preview_url(product),
        )

        print("SENT:", product.id)

        product.workflow_status = "PUBLISHED"
        product.save()

    return redirect(
        "ai:content_hub"
    )

@login_required
@require_POST
def mark_winner(request, product_id):

    product = get_object_or_404(
        Product,
        id=product_id
    )

    product.workflow_status = "WINNER"

    product.save()

    return redirect(
        "ai:content_hub"
    )

@login_required
def content_hub(request):

    workflow_filter = request.GET.get(
        "status",
        "ALL"
    )

    latest_content_ids = []
    seen_products = set()

    # Get latest content for each product
    all_contents = Content.objects.select_related(
        "product"
    ).order_by("-created_at", "-id")

    for content in all_contents:

        if content.product_id not in seen_products:

            seen_products.add(content.product_id)
            latest_content_ids.append(content.id)

    contents = Content.objects.filter(
        id__in=latest_content_ids
    ).select_related(
        "product"
    )

    # Apply workflow filter
    if workflow_filter != "ALL":

        contents = contents.filter(
            product__workflow_status=workflow_filter
        )

    # Order before converting to list
    contents = list(
        contents.order_by("-created_at", "-id")
    )

    # Get product IDs
    product_ids = [
        content.product_id
        for content in contents
    ]

    # Get latest READY videos
    videos = Video.objects.filter(
        product_id__in=product_ids,
        status="READY",
    ).exclude(
        video_file=""
    ).order_by("-id")

    latest_videos = {}

    for video in videos:

        if video.product_id not in latest_videos:
            latest_videos[video.product_id] = video

    # Attach video to content
    # Товари, для яких відео зараз генерується у фоні
    video_in_progress = set(
        Job.active().filter(
            kind=Job.KIND_VIDEO,
            product_id__in=product_ids,
        ).values_list("product_id", flat=True)
    )

    # Автопублікації Reels (Instagram / Facebook) по товарах
    publications = {}

    for publication in Publication.objects.filter(
        product_id__in=product_ids
    ).order_by("platform"):
        publications.setdefault(publication.product_id, []).append(publication)

    for content in contents:

        content.latest_video = latest_videos.get(
            content.product_id
        )

        content.publications = publications.get(
            content.product_id, []
        )

        content.video_in_progress = (
            content.product_id in video_in_progress
        )

    # Workflow statistics
    new_count = Product.objects.filter(
        workflow_status="NEW"
    ).count()

    ready_count = Product.objects.filter(
        workflow_status="READY"
    ).count()

    published_count = Product.objects.filter(
        workflow_status="PUBLISHED"
    ).count()

    winner_count = Product.objects.filter(
        workflow_status="WINNER"
    ).count()

    # Return Content Hub page
    return render(
        request,
        "ai/content_hub.html",
        {
            "contents": contents,
            "new_count": new_count,
            "ready_count": ready_count,
            "published_count": published_count,
            "winner_count": winner_count,
            "workflow_filter": workflow_filter,
            "has_active_videos": bool(video_in_progress),
        }
    )

# --- DRF endpoint для API ---
class ContentViewSet(viewsets.ReadOnlyModelViewSet):
    """
    API endpoint для перегляду AI‑контенту.
    Повертає JSON зі списком контенту.
    """

    queryset = Content.objects.all().order_by(
        "-created_at"
    )

    serializer_class = ContentSerializer