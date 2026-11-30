from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models


class UsuarioManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault('rol', 'admin')
        return super().create_superuser(username, email, password, **extra_fields)


class Usuario(AbstractUser):
    """
    Roles disponibles:
    - admin: Administrador del sistema (acceso completo)
    - oficial_administrativo: Oficial Administrativo (gestión de personal y catálogos)
    - usuario_autorizado: Usuario Autorizado (solo consulta)
    - temporal: Usuario Temporal (solo puede completar su propio registro)
    """
    ROL_CHOICES = [
        ('admin',                  'Administrador'),
        ('oficial_administrativo', 'Oficial Administrativo'),
        ('usuario_autorizado',     'Usuario Autorizado'),
        ('temporal',               'Usuario Temporal'),
    ]

    rol = models.CharField(
        max_length=25,
        choices=ROL_CHOICES,
        default='usuario_autorizado',
        help_text='Define el nivel de acceso del usuario en el sistema'
    )
    telefono = models.CharField(max_length=15, blank=True, null=True)
    unidad = models.ForeignKey(
        'catalogos.Unidad',
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    personal = models.OneToOneField(
        'personal.PersonalPolicial',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='usuario_acceso',
        verbose_name='Personal vinculado'
    )

    fecha_creacion      = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    activo              = models.BooleanField(default=True)

    objects = UsuarioManager()

    class Meta:
        verbose_name        = 'Usuario'
        verbose_name_plural = 'Usuarios'
        db_table            = 'usuarios'
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(rol='admin') | models.Q(activo=True),
                name='admin_users_must_be_active',
            ),
        ]

    def __str__(self):
        return f"{self.username} ({self.get_rol_display()})"

    def save(self, *args, **kwargs):
        if self.rol == 'admin' and not self.activo:
            self.activo = True
            update_fields = kwargs.get('update_fields')
            if update_fields is not None:
                kwargs['update_fields'] = set(update_fields) | {'activo'}
        super().save(*args, **kwargs)

    # rol ──────────────────────────────────────
    def es_administrador(self):
        return self.rol == 'admin'

    def es_oficial_administrativo(self):
        return self.rol == 'oficial_administrativo'

    def es_usuario_autorizado(self):
        return self.rol == 'usuario_autorizado'

    def es_temporal(self):
        return self.rol == 'temporal'

    # ── Permisos ──────────────────────────────────────────────────
    def puede_crear(self):
        return self.rol in ['admin', 'oficial_administrativo']

    def puede_editar(self):
        return self.rol in ['admin', 'oficial_administrativo']

    def puede_eliminar(self):
        return self.rol == 'admin'

    def puede_consultar(self):
        # Temporales NO pueden consultar el sistema normal
        return self.rol in ['admin', 'oficial_administrativo', 'usuario_autorizado']

    def puede_gestionar_usuarios(self):
        return self.rol == 'admin'

    def puede_aprobar_permisos(self):
        return self.rol in ['admin', 'oficial_administrativo']

    def puede_gestionar_sanciones(self):
        return self.rol in ['admin', 'oficial_administrativo']


class SistemaConfig(models.Model):
    nombre_institucion = models.CharField(max_length=200, default='UTEPPI')
    logo_url           = models.CharField(max_length=500, blank=True, null=True)
    tiempo_sesion      = models.IntegerField(
        default=60,
        help_text='Minutos de inactividad para cerrar sesión'
    )
    mantenimiento      = models.BooleanField(
        default=False,
        help_text='Activar modo mantenimiento'
    )

    class Meta:
        verbose_name        = 'Configuración del Sistema'
        verbose_name_plural = 'Configuraciones del Sistema'

    def __str__(self):
        return f"Configuración - {self.nombre_institucion}"