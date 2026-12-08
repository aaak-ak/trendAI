from django.core.management.base import BaseCommand

from ai.aliexpress_service import import_products


class Command(BaseCommand):
    help = "Import products from AliExpress"

    def add_arguments(self, parser):
        parser.add_argument(
            "keyword",
            type=str,
            help="Keyword for product search",
        )

    def handle(self, *args, **options):
        keyword = options["keyword"]

        imported = import_products(keyword)

        self.stdout.write(
            self.style.SUCCESS(
                f"Successfully imported {imported} products for '{keyword}'"
            )
        )