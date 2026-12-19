from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ai', '0009_job'),
    ]

    operations = [
        migrations.AlterField(
            model_name='job',
            name='kind',
            field=models.CharField(choices=[('IMPORT', 'Import products'), ('VIDEO', 'Generate video'), ('PIPELINE', 'Daily pipeline')], max_length=20),
        ),
    ]
