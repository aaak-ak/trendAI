import os
import requests
from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import (render, get_object_or_404, redirect)
from django.urls import reverse
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework import viewsets
from ai.models import Content

from .models import Product
from .serializers import ProductSerializer

from analytics.models import Analytics


class ProductViewSet(viewsets.ModelViewSet):
    queryset = Product.objects.all()
    serializer_class = ProductSerializer


PUBLIC_LIST_LIMIT = 60
LANDING_MORE_LIMIT = 6


def public_products():
    """Товари для публічних сторінок: є готове відео й партнерське посилання."""
    return (
        Product.objects.filter(
            videos__status="READY",
            affiliate_link__isnull=False,
        )
        .exclude(affiliate_link="")
        .distinct()
        .order_by("-id")
    )


def public_list(limit, exclude_pk=None):
    """
    Свіжі товари для сітки на публічних сторінках, без схожих
    (той самий виріб від різних продавців показується один раз).
    Пошук за номером працює для всіх — старі відео не ламаються.
    """
    from product_engine.quality import is_blocked
    from product_engine.similarity import dedupe_products

    products = public_products()

    if exclude_pk:
        products = products.exclude(pk=exclude_pk)

    shown = [p for p in products[: limit * 3] if not is_blocked(p.title)]

    return dedupe_products(shown)[:limit]


def _find_by_number(query):
    """Товар за номером із відео («253» або «#253») або None."""
    query = (query or "").strip().lstrip("#")

    if not query.isdigit():
        return None

    return (
        Product.objects.filter(pk=int(query))
        .exclude(affiliate_link__isnull=True)
        .exclude(affiliate_link="")
        .first()
    )


def storefront(request):
    """
    Публічна головна (/): пошук за номером із відео + свіжі товари.
    Знайдений номер → сторінка товару /<номер>/.
    """
    query = request.GET.get("n", "").strip().lstrip("#")
    not_found = False

    if query:
        found = _find_by_number(query)

        if found:
            return redirect("product_landing", pk=found.pk)

        not_found = True

    return render(
        request,
        "product_engine/storefront.html",
        {
            "products": public_list(PUBLIC_LIST_LIMIT),
            "query": query,
            "not_found": not_found,
        },
    )


def product_landing(request, pk):
    """
    Публічна сторінка товару за коротким посиланням (www.trendaideals.com/253):
    відео, переваги, кнопка на AliExpress. Клік рахується на /buy/
    з платформою з ?src= (без нього — "site").
    """
    product = _find_by_number(str(pk))

    if not product:
        raise Http404("Product not found")

    from ai.models import Video
    from analytics.tracking import known_platforms

    src = request.GET.get("src", "").strip().lower()
    src = src if src in known_platforms() else ""

    content = (
        Content.objects.filter(product=product)
        .order_by("-created_at", "-id")
        .first()
    )

    video = (
        Video.objects.filter(product=product, status="READY")
        .exclude(video_file="")
        .order_by("-id")
        .first()
    )

    buy_url = reverse("buy_product", args=[product.pk])
    if src:
        buy_url += f"?src={src}"

    offers = _store_offers(product, src)

    _count_view(request, product)

    return render(
        request,
        "product_engine/landing.html",
        {
            "product": product,
            "description": (content.problem_solution or "").strip() if content else "",
            "benefits": content.video_benefit_list if content else [],
            "video_url": _safe_video_url(video),
            "buy_url": buy_url,
            "offers": offers,
            "has_amazon": any(o["merchant"] == "amazon" for o in offers),
            "src": src,
            "more": [
                p for p in public_list(LANDING_MORE_LIMIT + 1, exclude_pk=product.pk)
                if not _similar_to(product, p)
            ][:LANDING_MORE_LIMIT],
        },
    )


def _similar_to(product, other):
    from product_engine.similarity import is_similar

    return is_similar(product.title, product.image_url, other.title, other.image_url)


def _count_view(request, product):
    """Перегляд сторінки товару (для CTR = кліки / перегляди); боти не рахуються."""
    from django.db.models import F

    from analytics.tracking import is_bot

    try:
        if is_bot(request.META.get("HTTP_USER_AGENT", "")):
            return

        analytics = (
            Analytics.objects.filter(product=product).order_by("id").first()
            or Analytics.objects.create(product=product)
        )
        Analytics.objects.filter(pk=analytics.pk).update(views=F("views") + 1)

    except Exception as e:
        print(f"VIEW COUNT ERROR (product {product.pk}): {type(e).__name__}: {e}")


def _safe_video_url(video):
    try:
        return video.video_file.url if video and video.video_file else ""
    except Exception:
        return ""


@login_required
def home(request):
    """Внутрішній дашборд (/dashboard/, /products/) — лише після входу."""
    from django.db.models import Sum

    analytics_rows = list(Analytics.objects.values("clicks", "views"))

    winners_count = sum(
        1 for row in analytics_rows
        if row["views"] and row["clicks"] / row["views"] * 100 > 5
    )

    context = {
        "products": Product.objects.order_by("-id")[:200],
        "winner_products": Product.objects.filter(workflow_status="WINNER")[:5],
        "products_count": Product.objects.count(),
        "content_count": Content.objects.count(),
        "winners_count": winners_count,
        "total_clicks": Analytics.objects.aggregate(total=Sum("clicks"))["total"] or 0,
    }

    return render(
        request,
        "product_engine/home.html",
        context
    )


def product_detail(request, pk):

    # Публічно — сторінка товару для покупців; внутрішня картка — після входу
    if not request.user.is_authenticated:
        return redirect("product_landing", pk=pk)

    product = get_object_or_404(
        Product,
        pk=pk
    )

    # Перегляди власника не рахуються — лише покупців (product_landing)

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
    from ai.telegram import preview_url as telegram_preview_url

    send_to_telegram(
        build_product_message(product), preview_url=telegram_preview_url(product)
    )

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


@csrf_exempt
@require_POST
def offer_click(request, pk, merchant):
    """
    Лічильник кліку по кнопці іншого магазину (Amazon, eBay…).
    Кнопка веде прямо в магазин, а сторінка надсилає сюди
    navigator.sendBeacon — посилання магазину не підміняється.
    """
    from analytics.tracking import record_click
    from product_engine.models import ProductOffer

    product = get_object_or_404(Product, pk=pk)

    if merchant not in dict(ProductOffer.MERCHANTS):
        raise Http404("Unknown store")

    record_click(request, product, request.GET.get("src", ""), merchant=merchant)

    return HttpResponse(status=204)


def _platform_link(product, source):
    """
    Посилання з Tracking ID платформи або None (тоді — звичайне).
    TikTok: готове Product.tiktok_link (створюється разом із відео).
    Telegram: звичайне посилання (основний ALIEXPRESS_TRACKING_ID).
    Bio-платформи: створюється при першому кліку (ensure_platform_link).
    Решта (сайт, короткі посилання): ALIEXPRESS_SITE_TRACKING_ID, якщо задано.
    """
    if source == "tiktok":
        return product.tiktok_link

    if source == "telegram":
        return None

    from ai.aliexpress_service import ensure_platform_link

    if source in settings.BIO_PLATFORMS:
        return ensure_platform_link(product, source)

    if getattr(settings, "ALIEXPRESS_SITE_TRACKING_ID", ""):
        return ensure_platform_link(product, "site")

    return None


BIO_PAGE_LIMIT = 60


def _store_offers(product, src=""):
    """Кнопки інших магазинів з адресою лічильника кліків (src — джерело)."""
    from product_engine.offers import offers_with_fallback

    offers = offers_with_fallback(product)

    for offer in offers:
        offer["track_url"] = reverse("offer_click", args=[product.pk, offer["merchant"]])
        if src:
            offer["track_url"] += f"?src={src}"

    return offers


def bio_page(request, platform):
    """
    Публічна сторінка для посилання в профілі платформи (/tiktok/,
    /instagram/, …): товари з готовим відео + пошук за номером (= id).
    """
    config = settings.BIO_PLATFORMS.get(platform)

    if not config:
        raise Http404("Unknown platform")

    query = request.GET.get("n", "").strip().lstrip("#")

    found = _find_by_number(query) if query else None
    not_found = bool(query) and not found

    # Знайдений — окремою карткою зверху, у сітці не дублюється
    products = public_list(BIO_PAGE_LIMIT, exclude_pk=found.pk if found else None)

    if found:
        products = [p for p in products if not _similar_to(found, p)]

    offers = _store_offers(found, platform) if found else []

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
            "offers": offers,
            "has_amazon": any(o["merchant"] == "amazon" for o in offers),
        },
    )


PRIVACY_UPDATED = "December 31, 2026"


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


def send_to_telegram(message, preview_url=None):
    """HTML-пост у канал; помилка пишеться в лог і не ламає сторінку."""
    from ai.telegram import TelegramError, send_message

    try:
        send_message(message, preview_url=preview_url)

    except (TelegramError, requests.RequestException) as e:
        print("TELEGRAM ERROR:", e)