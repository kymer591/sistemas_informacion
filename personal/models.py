from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.utils import timezone


def validar_fecha_nacimiento_mayor_edad(fecha_nacimiento):
    if fecha_nacimiento is None:
        return

    hoy = timezone.localdate()
    if fecha_nacimiento > hoy:
        raise ValidationError('La fecha de nacimiento no puede ser futura.')

    try:
        fecha_mayoria_edad = hoy.replace(year=hoy.year - 18)
    except ValueError:
        fecha_mayoria_edad = hoy.replace(year=hoy.year - 18, month=2, day=28)

    if fecha_nacimiento > fecha_mayoria_edad:
        raise ValidationError('El personal debe tener como mínimo 18 años.')

class PersonalPolicial(models.Model):
    GENERO_CHOICES = [
        ('M', 'Masculino'),
        ('F', 'Femenino'),
    ]
    # Información básica
    codigo_identificacion = models.CharField(max_length=20, unique=True)
    ci = models.CharField(max_length=15, unique=True)
    expedido = models.CharField(max_length=5, default='LP')
    nombres = models.CharField(max_length=100)
    apellido_paterno = models.CharField(max_length=100)
    apellido_materno = models.CharField(max_length=100, blank=True)
    fecha_nacimiento = models.DateField()
    genero = models.CharField(max_length=1, choices=GENERO_CHOICES)
    # Información laboral
    grado = models.ForeignKey('catalogos.Grado', on_delete=models.PROTECT)
    unidad = models.ForeignKey('catalogos.Unidad', on_delete=models.PROTECT)
    estado_actual = models.ForeignKey('catalogos.TipoEstado', on_delete=models.PROTECT)
    fecha_ingreso = models.DateField()
    # Contacto
    telefono_personal = models.CharField(max_length=15, blank=True, null=True)
    telefono_emergencia = models.CharField(max_length=15, blank=True, null=True)
    correo_institucional = models.EmailField(blank=True, null=True)
    direccion_domicilio = models.CharField(
        max_length=300,
        blank=True, null=True,
        verbose_name='Dirección del domicilio'
    )
    cargo = models.ForeignKey(
        'catalogos.Cargo',
        on_delete=models.SET_NULL,
        blank=True, null=True,
        verbose_name='Cargo actual',
        related_name='personal_asignado'
    )
    TIPO_CARRERA_CHOICES = [
        ('carrera', 'De Carrera'),
        ('servicio', 'De Servicio'),
    ]
    tipo_carrera = models.CharField(
        max_length=10,
        choices=TIPO_CARRERA_CHOICES,
        default='carrera',
        verbose_name='Tipo de Personal'
    )
    otra_profesion = models.CharField(
        max_length=200,
        blank=True, null=True,
        verbose_name='Otra profesión (Licenciatura/Técnico)',
        help_text='Profesión fuera de la institución policial'
    )

    # Control
    foto = models.ImageField(upload_to='personal/fotos/', blank=True, null=True)
    qr_code = models.CharField(max_length=50, unique=True, blank=True, null=True)
    activo = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Personal Policial'
        verbose_name_plural = 'Personal Policial'
        ordering = ['grado__orden', 'apellido_paterno']

    def __str__(self):
        return f"{self.grado.abreviatura} {self.nombres} {self.apellido_paterno}"

    def nombre_completo(self):
        return ' '.join(part for part in (
            self.nombres, self.apellido_paterno, self.apellido_materno
        ) if part)

    def clean(self):
        super().clean()
        validar_fecha_nacimiento_mayor_edad(self.fecha_nacimiento)


    @property
    def profesiones_texto(self):
        profesiones = [profesion.nombre for profesion in self.profesiones.all()]
        profesion_anterior = (self.otra_profesion or '').strip()
        if profesion_anterior and profesion_anterior not in profesiones:
            profesiones.append(profesion_anterior)
        return ', '.join(profesiones)


class ProfesionPersonal(models.Model):
    personal = models.ForeignKey(
        PersonalPolicial,
        on_delete=models.CASCADE,
        related_name='profesiones',
    )
    nombre = models.CharField(max_length=200, verbose_name='Profesión')
    respaldo_documento = models.FileField(
        upload_to='personal/profesiones/respaldo/',
        blank=True,
        null=True,
        validators=[FileExtensionValidator(['pdf'])],
        verbose_name='Documento PDF de respaldo',
    )

    class Meta:
        verbose_name = 'Profesión adicional'
        verbose_name_plural = 'Profesiones adicionales'
        ordering = ['id']

    def __str__(self):
        return self.nombre


class KardexDigital(models.Model):
    TIPO_REGISTRO_CHOICES = [
        ('ingreso', 'Ingreso a la Institución'),
        ('ascenso', 'Ascenso de Grado'),
        ('traslado', 'Traslado de Unidad'),
        ('estado', 'Cambio de Estado'),
        ('sancion', 'Sanción Aplicada'),
        ('felicitacion', 'Felicitación'),
        ('permiso', 'Permiso o Licencia'),
        ('otro', 'Otro'),
    ]

    personal = models.ForeignKey(PersonalPolicial, on_delete=models.CASCADE, related_name='kardex')
    tipo_registro = models.CharField(max_length=15, choices=TIPO_REGISTRO_CHOICES)
    fecha_registro = models.DateField()
    descripcion = models.TextField()
    documento_referencia = models.CharField(max_length=100, blank=True, null=True)
    observaciones = models.TextField(blank=True, null=True)
    
    # Campos específicos según tipo
    grado_anterior = models.ForeignKey('catalogos.Grado', on_delete=models.SET_NULL, null=True, blank=True, related_name='kardex_anterior')
    grado_nuevo = models.ForeignKey('catalogos.Grado', on_delete=models.SET_NULL, null=True, blank=True, related_name='kardex_nuevo')
    unidad_anterior = models.ForeignKey('catalogos.Unidad', on_delete=models.SET_NULL, null=True, blank=True, related_name='kardex_anterior')
    unidad_nueva = models.ForeignKey('catalogos.Unidad', on_delete=models.SET_NULL, null=True, blank=True, related_name='kardex_nuevo')
    estado_anterior = models.ForeignKey('catalogos.TipoEstado', on_delete=models.SET_NULL, null=True, blank=True, related_name='kardex_anterior')
    estado_nuevo = models.ForeignKey('catalogos.TipoEstado', on_delete=models.SET_NULL, null=True, blank=True, related_name='kardex_nuevo')
    
    # Control - CORREGIDO
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Registro de Kardex'
        verbose_name_plural = 'Registros de Kardex'
        ordering = ['-fecha_registro', '-fecha_creacion']

    def __str__(self):
        return f"Kardex {self.personal} - {self.get_tipo_registro_display()}"

class PermisoLicencia(models.Model):
    TIPO_PERMISO_CHOICES = [
        ('administrativo', 'Permiso Administrativo'),
        ('medico', 'Permiso Médico'),
        ('personal', 'Permiso Personal'),
        ('comision', 'Comisión de Servicio'),
        ('vacaciones', 'Vacaciones'),
    ]

    ESTADO_CHOICES = [
        ('pendiente', 'Pendiente'),
        ('aprobado', 'Aprobado'),
        ('rechazado', 'Rechazado'),
        ('cancelado', 'Cancelado'),
    ]

    personal = models.ForeignKey(PersonalPolicial, on_delete=models.CASCADE, related_name='permisos')
    tipo_permiso = models.CharField(max_length=15, choices=TIPO_PERMISO_CHOICES)
    fecha_solicitud = models.DateTimeField(auto_now_add=True)
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField()
    dias_solicitados = models.IntegerField(editable=False)
    motivo = models.TextField()
    estado = models.CharField(max_length=10, choices=ESTADO_CHOICES, default='pendiente')
    
    # Aprobación - CORREGIDO
    aprobado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='permisos_aprobados')
    fecha_aprobacion = models.DateTimeField(null=True, blank=True)
    observaciones_aprobacion = models.TextField(blank=True, null=True)
    
    # Documentación
    documento_adjunto = models.FileField(upload_to='permisos/documentos/', blank=True, null=True)
    numero_oficio = models.CharField(max_length=50, blank=True, null=True)

    class Meta:
        verbose_name = 'Permiso o Licencia'
        verbose_name_plural = 'Permisos y Licencias'
        ordering = ['-fecha_solicitud']

    def __str__(self):
        return f"Permiso {self.personal} - {self.get_tipo_permiso_display()}"

    def save(self, *args, **kwargs):
        if self.fecha_inicio and self.fecha_fin:
            delta = self.fecha_fin - self.fecha_inicio
            self.dias_solicitados = delta.days + 1
        super().save(*args, **kwargs)

class SancionAplicada(models.Model):
    ESTADO_CHOICES = [
        ('activa', 'Activa'),
        ('cumplida', 'Cumplida'),
        ('anulada', 'Anulada'),
    ]

    personal = models.ForeignKey(PersonalPolicial, on_delete=models.CASCADE, related_name='sanciones_aplicadas')
    tipo_sancion = models.ForeignKey('catalogos.TipoSancion', on_delete=models.PROTECT)
    fecha_sancion = models.DateField()
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField(null=True, blank=True)
    motivo = models.TextField()
    estado = models.CharField(max_length=10, choices=ESTADO_CHOICES, default='activa')
    observaciones = models.TextField(blank=True, null=True)
    documento_referencia = models.CharField(max_length=100, blank=True, null=True)
    
    # Control - CORREGIDO
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Sanción Aplicada'
        verbose_name_plural = 'Sanciones Aplicadas'
        ordering = ['-fecha_sancion']

    def __str__(self):
        return f"Sanción {self.personal} - {self.tipo_sancion.nombre}"

class FelicitacionAplicada(models.Model):
    personal = models.ForeignKey(PersonalPolicial, on_delete=models.CASCADE, related_name='felicitaciones_aplicadas')
    tipo_felicitacion = models.ForeignKey('catalogos.TipoFelicitacion', on_delete=models.PROTECT)
    fecha_felicitacion = models.DateField()
    motivo = models.TextField()
    documento_referencia = models.CharField(max_length=100, blank=True, null=True)
    observaciones = models.TextField(blank=True, null=True)
    
    # Control - CORREGIDO
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Felicitación Aplicada'
        verbose_name_plural = 'Felicitaciones Aplicadas'
        ordering = ['-fecha_felicitacion']

    def __str__(self):
        return f"Felicitación {self.personal} - {self.tipo_felicitacion.nombre}"

class DestinoPolicial(models.Model):
    TIPO_DESTINO_CHOICES = [
        ('asignacion',   'Asignación de Unidad (permanente)'),
        ('comision',     'Comisión de Servicio'),
        ('destacamento', 'Destacamento'),
        ('capacitacion', 'Capacitación'),
        ('comision_estudios', 'Comisión de Estudios'),
        ('delegacion',   'Delegación'),
        ('temporal',     'Otro Destino Temporal'),
    ]

    personal        = models.ForeignKey(PersonalPolicial, on_delete=models.CASCADE, related_name='destinos')
    tipo_destino    = models.CharField(max_length=20, choices=TIPO_DESTINO_CHOICES)
    unidad_destino  = models.ForeignKey('catalogos.Unidad', on_delete=models.PROTECT, null=True, blank=True, related_name='destinos_asignados')
    lugar_destino   = models.CharField(max_length=200, help_text='Ciudad, departamento o lugar específico')
    fecha_inicio    = models.DateField()
    fecha_fin       = models.DateField(
        null=True,
        blank=True,
        help_text='Obligatoria para destinos temporales; solo la asignación permanente puede quedar indefinida.',
    )
    activo          = models.BooleanField(default=True)
    descripcion     = models.TextField(help_text='Motivo o detalle del destino')
    numero_resolucion = models.CharField(max_length=100, blank=True, null=True, help_text='N° de resolución o documento')
    observaciones   = models.TextField(blank=True, null=True)
    registrado_por  = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    fecha_registro  = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = 'Destino Policial'
        verbose_name_plural = 'Destinos Policiales'
        ordering            = ['-fecha_inicio']

    def __str__(self):
        return f"{self.personal} → {self.lugar_destino} ({self.get_tipo_destino_display()})"

    def clean(self):
        super().clean()
        es_temporal = (
            self.tipo_destino != 'asignacion'
            or (self.unidad_destino_id and self.unidad_destino.es_temporal)
        )
        if es_temporal and not self.fecha_fin:
            raise ValidationError({'fecha_fin': 'La fecha de finalización es obligatoria para los destinos temporales.'})
        if self.fecha_inicio and self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            raise ValidationError({'fecha_fin': 'La fecha de finalización no puede ser anterior a la fecha de inicio.'})
        if (
            self.unidad_destino_id
            and self.unidad_destino.es_temporal
            and self.fecha_fin
            and self.unidad_destino.fecha_fin
            and self.fecha_fin > self.unidad_destino.fecha_fin
        ):
            raise ValidationError({'fecha_fin': 'La asignación no puede finalizar después de la vigencia del destino temporal.'})

    @property
    def duracion(self):
        if self.fecha_fin:
            delta = self.fecha_fin - self.fecha_inicio
            return f"{delta.days} días"
        return "Indefinido"

    @property
    def estado_badge(self):
        return 'success' if self.activo else 'secondary'

class BajaPersonal(models.Model):
    TIPO_BAJA_CHOICES = [
        ('baja_definitiva', 'Baja Definitiva de la Institución'),
        ('retiro_temporal', 'Retiro Temporal (Cat. B)'),
        ('licencia_indefinida', 'Licencia Indefinida'),
    ]

    personal = models.OneToOneField(PersonalPolicial, on_delete=models.CASCADE, related_name='baja')
    tipo_baja = models.CharField(max_length=20, choices=TIPO_BAJA_CHOICES)
    fecha_baja = models.DateField()
    motivo = models.TextField(blank=True, null=True)
    resolucion_tds = models.CharField(max_length=50, blank=True, null=True, verbose_name='Resolución TDS')
    numero_memo_escalafon = models.CharField(max_length=50, blank=True, null=True, verbose_name='N° Memo. Escalafón')
    autoridad_firma = models.CharField(max_length=200, blank=True, null=True, verbose_name='Autoridad que firma')
    cargo_autoridad_firma = models.CharField(max_length=150, blank=True, null=True, verbose_name='Cargo de la autoridad')
    fecha_notificacion = models.DateField(blank=True, null=True)
    observaciones = models.TextField(blank=True, null=True)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Baja de Personal'
        verbose_name_plural = 'Bajas de Personal'

    def __str__(self):
        return f"{self.get_tipo_baja_display()} - {self.personal.nombre_completo()}"


class Fallecimiento(models.Model):
    personal = models.OneToOneField(PersonalPolicial, on_delete=models.CASCADE, related_name='fallecimiento')
    fecha_fallecimiento = models.DateField()
    causa_deceso = models.CharField(max_length=255, blank=True, null=True)
    numero_certificado_defuncion = models.CharField(max_length=50, blank=True, null=True, verbose_name='N° Certificado de Defunción')
    entidad = models.CharField(max_length=200, blank=True, null=True, help_text='Entidad que emite el certificado')
    autoridad_firma = models.CharField(max_length=200, blank=True, null=True, verbose_name='Autoridad que firma')
    numero_informe_trabajo_social = models.CharField(max_length=50, blank=True, null=True, verbose_name='N° Informe de Trabajo Social')
    fecha_informe = models.DateField(blank=True, null=True)
    direccion_departamental_salud = models.CharField(max_length=200, blank=True, null=True, verbose_name='Dir. Dptal. Salud que remite')
    observaciones = models.TextField(blank=True, null=True)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Fallecimiento'
        verbose_name_plural = 'Fallecimientos'

    def __str__(self):
        return f"Fallecimiento - {self.personal.nombre_completo()}"
