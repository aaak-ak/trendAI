import os
import requests
from django.conf import settings
from django.http import Http404
from django.shortcuts import (render, get_object_or_404, redirect)
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from rest_framework import viewsets
from ai.models import Content

from .models import Product
from .serializers import ProductSerializer

from analytics.models import Analytics


class ProductViewSet(viewsets.ModelViewSet):
    queryset = Product.objects.all()
    serializer_class = ProductSerializer


def home(request):

    products = Product.objects.all()

    winner_products = Product.objects.filter(
        workflow_status="WINNER"
    )[:5]

    products_count = Product.objects.count()

    content_count = Content.objects.count()

    winners_count = 0

    total_clicks = 0

    for product in products:

        analytics = Analytics.objects.filter(
            product=product
        ).first()

        if analytics:

            total_clicks += analytics.clicks

            ctr = 0

            if analytics.views > 0:

                ctr = (
                    analytics.clicks /
                    analytics.views
                ) * 100

            if ctr > 5:

                winners_count += 1

    context = {

        "products": products,

        "winner_products": winner_products,

        "products_count": products_count,

        "content_count": content_count,

        "winners_count": winners_count,

        "total_clicks": total_clicks,

    }

    return render(
        request,
        "product_engine/home.html",
        context
    )


def product_detail(request, pk):

    product = get_object_or_404(
        Product,
        pk=pk
    )

    analytics, created = Analytics.objects.get_or_create(
        product=product
    )

    analytics.views += 1

    analytics.save(
        update_fields=["views"]
    )

    latest_content = Content.objects.filter(
        product=product
    ).order_by("-created_at").first()

    return render(
        request,
        "product_engine/detail.html",
        {
            "product": product,
            "content": latest_content
        }
    )


@login_required
@require_POST
def mark_published(request, pk):

    product = get_object_or_404(
        Product,
        pk=pk
    )

    from ai.telegram import build_product_message

    send_to_telegram(build_product_message(product))

    product.workflow_status = "PUBLISHED"

    product.save()

    return redirect(
        "product_detail",
        pk=product.pk
    )


@login_required
@require_POST
def mark_winner(request, pk):

    product = get_object_or_404(
        Product,
        pk=pk
    )

    product.workflow_status = "WINNER"

    product.save()

    return redirect(
        "product_detail",
        pk=product.pk
    )

    
def buy_product(request, pk):

    product = get_object_or_404(
        Product,
        pk=pk
    )

    source = request.GET.get("src", "")

    # Подія кліку (платформа, бот чи людина); помилка не ламає перехід
    from analytics.tracking import record_click

    record_click(request, product, source)

    # Трафік із bio-сторінки платформи — посилання з її Tracking ID
    link = _platform_link(product, source)

    return redirect(
        link or product.affiliate_link
    )


def _platform_link(product, source):
    """
    Посилання з Tracking ID платформи або None (тоді — звичайне).
    TikTok: готове Product.tiktok_link (створюється разом із відео).
    Інші: створюється при першому кліку (ensure_platform_link).
    """
    if source == "tiktok":
        return product.tiktok_link

    if source not in settings.BIO_PLATFORMS:
        return None

    from ai.aliexpress_service import ensure_platform_link

    return ensure_platform_link(product, source)


BIO_PAGE_LIMIT = 60


def bio_page(request, platform):
    """
    Публічна сторінка для посилання в профілі платформи (/tiktok/,
    /instagram/, …): товари з готовим відео + пошук за номером (= id).
    """
    config = settings.BIO_PLATFORMS.get(platform)

    if not config:
        raise Http404("Unknown platform")

    query = request.GET.get("n", "").strip().lstrip("#")

    products = list(
        Product.objects.filter(
            videos__status="READY",
            affiliate_link__isnull=False,
        )
        .exclude(affiliate_link="")
        .distinct()
        .order_by("-id")[:BIO_PAGE_LIMIT]
    )

    found = None
    not_found = False

    if query:

        if query.isdigit():
            found = (
                Product.objects.filter(pk=int(query))
                .exclude(affiliate_link__isnull=True)
                .exclude(affiliate_link="")
                .first()
            )

        if found:
            products = [found] + [p for p in products if p.pk != found.pk]
        else:
            not_found = True

    return render(
        request,
        "product_engine/bio.html",
        {
            "platform": platform,
            "platform_name": config["name"],
            "products": products,
            "query": query,
            "found": found,
            "not_found": not_found,
        },
    )


PRIVACY_UPDATED = "December 23, 2026"


def privacy_page(request):
    """
    Публічна Privacy Policy з розділом Data deletion — потрібна Meta,
    щоб перевести застосунок TrendAI Publisher у режим Live.
    """
    return render(
        request,
        "product_engine/privacy.html",
        {
            "contact_email": settings.PRIVACY_CONTACT_EMAIL,
            "facebook_page_url": settings.PRIVACY_FACEBOOK_PAGE_URL,
            "updated": PRIVACY_UPDATED,
        },
    )


def send_to_telegram(message):
    """HTML-пост у канал; помилка пишеться в лог і не ламає сторінку."""
    from ai.telegram import TelegramError, send_message

    try:
        send_message(message)

    except (TelegramError, requests.RequestException) as e:
        print("TELEGRAM ERROR:", e)