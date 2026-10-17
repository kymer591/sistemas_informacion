from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('catalogos', '0005_unidad_temporal_fields'),
    ]

    operations = [
        migrations.AddField(
            model_name='unidad',
            name='fecha_inicio',
            field=models.DateField(blank=True, null=True),
        ),
    ]
