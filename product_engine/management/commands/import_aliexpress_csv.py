import csv

from django.core.management.base import BaseCommand
from product_engine.models import Product


class Command(BaseCommand):
    help = "Import AliExpress products from CSV"

    def add_arguments(self, parser):
        parser.add_argument("csv_file", type=str)

    def handle(self, *args, **options):
        csv_file = options["csv_file"]

        created = 0

        with open(csv_file, newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file)

            for row in reader:
                Product.objects.get_or_create(
                    aliexpress_id=row["aliexpress_id"],
                    defaults={
                        "title": row["title"],
                        "description": row.get("description", ""),
                        "price": row["price"],
                        "platform": "AliExpress",
                        "workflow_status": "NEW",
                    },
                )


                created += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"✅ Imported {created} products"
            )
        )