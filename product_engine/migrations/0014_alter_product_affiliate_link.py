from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('product_engine', '0013_productimage'),
    ]

    operations = [
        migrations.AlterField(
            model_name='product',
            name='affiliate_link',
            field=models.CharField(blank=True, max_length=2048, null=True),
        ),
    ]
