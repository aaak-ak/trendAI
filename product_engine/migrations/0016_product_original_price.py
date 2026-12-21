from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('product_engine', '0015_product_tiktok_link'),
    ]

    operations = [
        migrations.AddField(
            model_name='product',
            name='original_price',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True),
        ),
    ]
