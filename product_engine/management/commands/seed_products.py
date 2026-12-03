from django.core.management.base import BaseCommand
from product_engine.models import Product


class Command(BaseCommand):
    help = "Create 50 demo products"

    def handle(self, *args, **kwargs):

        products = []

        categories = [
            "Smart Watch",
            "Wireless Earbuds",
            "Mini Projector",
            "Power Bank",
            "Gaming Mouse",
            "Mechanical Keyboard",
            "Laptop Stand",
            "Desk Lamp",
            "Smart Plug",
            "Smart Camera",
        ]

        for i in range(1, 51):
            category = categories[(i - 1) % len(categories)]

            products.append(
                Product(
                    title=f"{category} #{i}",
                    price=round(9.99 + i * 1.5, 2),
                    platform="Amazon",
                    asin=f"B0TEST{i:05d}",
                    workflow_status="NEW",
                )
            )

        Product.objects.bulk_create(products)

        self.stdout.write(
            self.style.SUCCESS("✅ 50 products created successfully")
        )