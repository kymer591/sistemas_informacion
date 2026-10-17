from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('catalogos', '0004_alter_grado_abreviatura'),
    ]

    operations = [
        migrations.AddField(
            model_name='unidad',
            name='es_temporal',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='unidad',
            name='tipo_temporal',
            field=models.CharField(
                blank=True,
                choices=[
                    ('comision_estudios', 'Comisión de Estudios'),
                    ('delegacion', 'Delegación'),
                    ('comision', 'Comisión de Servicio'),
                    ('destacamento', 'Destacamento'),
                    ('capacitacion', 'Capacitación'),
                    ('otro', 'Otro Destino Temporal'),
                ],
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name='unidad',
            name='fecha_fin',
            field=models.DateField(blank=True, null=True),
        ),
    ]
