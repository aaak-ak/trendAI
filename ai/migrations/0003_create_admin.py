from django.db import migrations


def create_admin(apps, schema_editor):
    # Безпека: раніше тут створювався суперкористувач з відомим паролем.
    # Тепер міграція нічого не робить. Створюйте адміністратора через
    # `python manage.py createsuperuser`.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('ai', '0002_alter_content_options_content_trend_and_more'),
    ]

    operations = [
        migrations.RunPython(create_admin, migrations.RunPython.noop),
    ]
