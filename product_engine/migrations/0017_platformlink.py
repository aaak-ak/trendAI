import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('product_engine', '0016_product_original_price'),
    ]

    operations = [
        migrations.CreateModel(
            name='PlatformLink',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('platform', models.CharField(max_length=30)),
                ('url', models.CharField(max_length=2048)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('product', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='platform_links', to='product_engine.product')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('product', 'platform'), name='unique_product_platform_link')],
            },
        ),
    ]
