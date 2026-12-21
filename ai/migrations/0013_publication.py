import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('product_engine', '0017_platformlink'),
        ('ai', '0012_affiliateorder'),
    ]

    operations = [
        migrations.CreateModel(
            name='Publication',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('platform', models.CharField(max_length=30)),
                ('status', models.CharField(choices=[('QUEUED', 'Queued'), ('PUBLISHING', 'Publishing'), ('PUBLISHED', 'Published'), ('FAILED', 'Failed')], db_index=True, default='QUEUED', max_length=20)),
                ('scheduled_at', models.DateTimeField(db_index=True)),
                ('attempts', models.PositiveSmallIntegerField(default=0)),
                ('external_id', models.CharField(blank=True, default='', max_length=100)),
                ('permalink', models.CharField(blank=True, default='', max_length=500)),
                ('error', models.TextField(blank=True, default='')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('published_at', models.DateTimeField(blank=True, null=True)),
                ('product', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='publications', to='product_engine.product')),
                ('video', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='publications', to='ai.video')),
            ],
            options={
                'ordering': ['scheduled_at', 'id'],
                'constraints': [models.UniqueConstraint(fields=('product', 'platform'), name='unique_product_platform_publication')],
            },
        ),
    ]
