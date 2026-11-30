from django.contrib.auth.hashers import make_password
from django.db import migrations


def crear_administrador_inicial(apps, schema_editor):
    Usuario = apps.get_model('core', 'Usuario')
    usuarios = Usuario.objects.using(schema_editor.connection.alias)
    if usuarios.exists():
        return

    administrador = Usuario(
        username='admin',
        first_name='Administrador',
        last_name='del sistema',
        password=make_password('12345'),
        rol='admin',
        is_staff=True,
        is_superuser=True,
        is_active=True,
    )
    administrador.save(using=schema_editor.connection.alias)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0006_alter_usuario_managers'),
    ]

    operations = [
        migrations.RunPython(
            crear_administrador_inicial,
            migrations.RunPython.noop,
        ),
    ]
