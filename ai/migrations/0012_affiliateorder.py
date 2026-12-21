import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('product_engine', '0017_platformlink'),
        ('ai', '0011_content_video_texts'),
    ]

    operations = [
        migrations.CreateModel(
            name='AffiliateOrder',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('order_key', models.CharField(max_length=100, unique=True)),
                ('order_id', models.CharField(blank=True, default='', max_length=50)),
                ('tracking_id', models.CharField(blank=True, default='', max_length=100)),
                ('platform', models.CharField(blank=True, db_index=True, default='', max_length=30)),
                ('aliexpress_product_id', models.CharField(blank=True, default='', max_length=50)),
                ('product_title', models.CharField(blank=True, default='', max_length=500)),
                ('status', models.CharField(blank=True, db_index=True, default='', max_length=50)),
                ('paid_amount', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('commission', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('currency', models.CharField(blank=True, default='', max_length=10)),
                ('ordered_at', models.DateTimeField(blank=True, db_index=True, null=True)),
                ('raw', models.JSONField(blank=True, default=dict)),
                ('first_seen_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('product', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='affiliate_orders', to='product_engine.product')),
            ],
            options={
                'ordering': ['-ordered_at', '-id'],
            },
        ),
    ]
