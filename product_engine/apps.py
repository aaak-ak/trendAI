from django.apps import AppConfig

class ProductEngineConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "product_engine"
    # AI-контент генерується явно (імпорт AliExpress або /ai/generate/),
    # а не сигналом post_save — щоб уникнути подвійних AI-запитів.
