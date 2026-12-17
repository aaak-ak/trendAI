from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from product_engine.models import Product
from analytics.scoring import score
from .models import Click, Analytics
from .serializers import AnalyticsSerializer
from rest_framework import viewsets

class AnalyticsViewSet(viewsets.ModelViewSet):
    queryset = Analytics.objects.all()
    serializer_class = AnalyticsSerializer


@login_required
def dashboard(request):
    # Отримуємо всі продукти
    products = Product.objects.all()

    # Формуємо список даних для шаблону
    data = []

    for p in products:
        # беремо перший об'єкт аналітики для продукту (або None)
        analytics = p.analytics.first()

        # обчислюємо CTR
        ctr = (
            analytics.clicks / analytics.views * 100
            if analytics and analytics.views > 0
            else 0
        )

        clicks = analytics.clicks if analytics else 0
        views = analytics.views if analytics else 0

        if (
            p.workflow_status == "PUBLISHED"
            and ctr >= 10
            and clicks >= 2
        ):
            p.workflow_status = "WINNER"
            p.save()

        data.append({
            "id": p.id,
            "title": p.title,
            "views": views,
            "ctr": ctr,
            "clicks": clicks,
            "decision": score(p),
        })

    data = sorted(
        data,
        key=lambda x: x["ctr"],
        reverse=True
    )

    winner_candidates = [
        p for p in data
        if p["ctr"] >= 10
        and p["clicks"] >= 2
    ]

    total_views = sum(
    d["views"] for d in data
    )

    total_clicks = sum(
        d["clicks"] for d in data
    )

    avg_ctr = (
        total_clicks / total_views * 100
        if total_views > 0
        else 0
    )

    best_ctr = max(
        data,
        key=lambda x: x["ctr"],
        default=None
    )

    most_viewed = max(
        data,
        key=lambda x: x["views"],
        default=None
    )

    most_clicked = max(
        data,
        key=lambda x: x["clicks"],
        default=None
    )

    # Підрахунок для summary
    summary = {
        "scale": sum(1 for d in data if d["decision"] == "SCALE"),
        "test": sum(1 for d in data if d["decision"] == "TEST"),
        "kill": sum(1 for d in data if d["decision"] == "KILL"),
    }

    winner_products = Product.objects.filter(
    workflow_status="WINNER"
    )
    
    return render(
        request,
        "analytics/dashboard.html",
        {
            "products": data,
            "summary": summary,
            "total_views": total_views,
            "total_clicks": total_clicks,
            "avg_ctr": round(avg_ctr, 2),
            "best_ctr": best_ctr,
            "most_viewed": most_viewed,
            "most_clicked": most_clicked,
            "winner_candidates": winner_candidates,
            "winner_products": winner_products,
        },
    )


def track_click(request, pk):
    click = get_object_or_404(Click, pk=pk)
    # Логіка: збільшити лічильник кліків
    click.count += 1
    click.save()
    # Перенаправити користувача на збережений URL
    return redirect(click.url)

