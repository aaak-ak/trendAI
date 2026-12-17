from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('product_engine', '0014_alter_product_affiliate_link'),
    ]

    operations = [
        migrations.AddField(
            model_name='product',
            name='tiktok_link',
            field=models.CharField(blank=True, max_length=2048, null=True),
        ),
    ]
