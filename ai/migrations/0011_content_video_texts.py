from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ai', '0010_alter_job_kind'),
    ]

    operations = [
        migrations.AddField(
            model_name='content',
            name='video_hook',
            field=models.TextField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='content',
            name='video_benefits',
            field=models.TextField(blank=True, null=True),
        ),
    ]
