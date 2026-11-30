from django.db import migrations


def crear_estado_activo(apps, schema_editor):
    tipo_estado = apps.get_model('catalogos', 'TipoEstado')
    tipo_estado.objects.using(schema_editor.connection.alias).get_or_create(
        nombre='Activo',
        defaults={'color': '#28a745'},
    )


class Migration(migrations.Migration):

    dependencies = [
        ('catalogos', '0006_unidad_fecha_inicio'),
    ]

    operations = [
        migrations.RunPython(crear_estado_activo, migrations.RunPython.noop),
    ]