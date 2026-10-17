from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('personal', '0008_alter_personalpolicial_apellido_materno'),
    ]

    operations = [
        migrations.AlterField(
            model_name='destinopolicial',
            name='fecha_fin',
            field=models.DateField(
                blank=True,
                help_text='Obligatoria para destinos temporales; solo la asignación permanente puede quedar indefinida.',
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name='destinopolicial',
            name='tipo_destino',
            field=models.CharField(
                choices=[
                    ('asignacion', 'Asignación de Unidad (permanente)'),
                    ('comision', 'Comisión de Servicio'),
                    ('destacamento', 'Destacamento'),
                    ('capacitacion', 'Capacitación'),
                    ('comision_estudios', 'Comisión de Estudios'),
                    ('delegacion', 'Delegación'),
                    ('temporal', 'Otro Destino Temporal'),
                ],
                max_length=20,
            ),
        ),
    ]
