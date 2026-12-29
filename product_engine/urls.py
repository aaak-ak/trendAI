from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="product_list"),  # список продуктів
    path("<int:pk>/", views.product_detail, name="product_detail"),  # деталі продукту
    path("<int:pk>/published/", views.mark_published, name="mark_published"),
    path("<int:pk>/winner/", views.mark_winner, name="mark_winner"),
    path("<int:pk>/buy/", views.buy_product, name="buy_product"),
    path("<int:pk>/go/<slug:merchant>/", views.offer_click, name="offer_click"),
]
