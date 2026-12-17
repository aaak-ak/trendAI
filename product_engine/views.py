import os
import requests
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

    content = Content.objects.filter(
        product=product
    ).order_by("-created_at").first()

    if content and content.telegram_post:
        message = f"""
        {content.telegram_post}

        {product.affiliate_link}
        """
    else:
            message = f"""
        🔥 Trending Product

        {product.title}

        ✅ Check it out below 👇

        {product.affiliate_link}
        """

    send_to_telegram(message)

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

    analytics, created = Analytics.objects.get_or_create(
        product=product
    )

    analytics.clicks += 1

    analytics.save(
        update_fields=["clicks"]
    )

    return redirect(
        product.affiliate_link
    )

def send_to_telegram(message):
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    url = f"https://api.telegram.org/bot{token}/sendMessage"

    response = requests.post(
        url,
        data={
            "chat_id": chat_id,
            "text": message,
        },
        timeout=10,
    )

    print("TELEGRAM STATUS:", response.status_code)
    print("TELEGRAM RESPONSE:", response.text)