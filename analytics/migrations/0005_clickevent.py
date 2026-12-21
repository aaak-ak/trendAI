import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('product_engine', '0017_platformlink'),
        ('analytics', '0004_alter_analytics_created_at_alter_analytics_product'),
    ]

    operations = [
        migrations.CreateModel(
            name='ClickEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('platform', models.CharField(db_index=True, max_length=30)),
                ('is_bot', models.BooleanField(db_index=True, default=False)),
                ('visitor_hash', models.CharField(blank=True, default='', max_length=64)),
                ('user_agent', models.CharField(blank=True, default='', max_length=300)),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('product', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='click_events', to='product_engine.product')),
            ],
            options={
                'ordering': ['-created_at', '-id'],
            },
        ),
    ]
