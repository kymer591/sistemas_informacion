from django.db import migrations, models
from django.db.models import Q


def activar_administradores(apps, schema_editor):
    Usuario = apps.get_model('core', 'Usuario')
    Usuario.objects.using(schema_editor.connection.alias).filter(
        rol='admin',
        activo=False,
    ).update(activo=True)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0007_crear_administrador_inicial'),
    ]

    operations = [
        migrations.RunPython(activar_administradores, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='usuario',
            constraint=models.CheckConstraint(
                condition=~Q(rol='admin') | Q(activo=True),
                name='admin_users_must_be_active',
            ),
        ),
    ]
