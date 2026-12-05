from django.db import models
from django.core.exceptions import ValidationError
from django.utils import timezone

class Grado(models.Model):
    nombre = models.CharField(max_length=100)
    abreviatura = models.CharField(max_length=15)
    orden = models.IntegerField(help_text="Orden jerárquico (1 = mayor grado)")
    activo = models.BooleanField(default=True)
    
    class Meta:
        verbose_name = 'Grado'
        verbose_name_plural = 'Grados'
        ordering = ['orden']
    
    def __str__(self):
        return f"{self.nombre} ({self.abreviatura})"

class Unidad(models.Model):
    TIPO_TERRITORIAL_CHOICES = [
        ('', 'No aplica'),
        ('provincia', 'Provincia'),
        ('frontera', 'Frontera'),
    ]

    TEMPORARY_TYPE_CHOICES = [
        ('comision_estudios', 'Comisión de Estudios'),
        ('delegacion', 'Delegación'),
        ('comision', 'Comisión de Servicio'),
        ('destacamento', 'Destacamento'),
        ('capacitacion', 'Capacitación'),
        ('otro', 'Otro Destino Temporal'),
    ]

    codigo = models.CharField(max_length=20, unique=True)
    nombre = models.CharField(max_length=200)
    descripcion = models.TextField(blank=True, null=True)
    activa = models.BooleanField(default=True)
    es_temporal = models.BooleanField(default=False)
    tipo_temporal = models.CharField(max_length=20, choices=TEMPORARY_TYPE_CHOICES, blank=True)
    fecha_inicio = models.DateField(null=True, blank=True)
    fecha_fin = models.DateField(null=True, blank=True)

    ciudad = models.CharField(max_length=100, blank=True, null=True)
    tipo_territorial = models.CharField(
        max_length=12,
        choices=TIPO_TERRITORIAL_CHOICES,
        blank=True,
        default='',
        verbose_name='Clasificación territorial para Lista de Revista',
    )
    direccion = models.CharField(max_length=255, blank=True, null=True)
    correo_electronico = models.EmailField(blank=True, null=True)
    comandante = models.ForeignKey(
        'personal.PersonalPolicial',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='unidades_comandadas',
        help_text='Personal designado como comandante de esta unidad'
    )

    class Meta:
        verbose_name = 'Unidad'
        verbose_name_plural = 'Unidades'

    def clean(self):
        super().clean()
        if self.es_temporal and not self.fecha_fin:
            raise ValidationError({'fecha_fin': 'La fecha de finalización es obligatoria para una unidad temporal.'})
        if self.es_temporal and not self.fecha_inicio:
            raise ValidationError({'fecha_inicio': 'La fecha de inicio es obligatoria para una unidad temporal.'})
        if self.es_temporal and self.fecha_inicio and self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            raise ValidationError({'fecha_fin': 'La fecha de finalización no puede ser anterior a la fecha de inicio.'})
        if self.es_temporal and not self.tipo_temporal:
            raise ValidationError({'tipo_temporal': 'Selecciona el tipo de destino temporal.'})

    @property
    def vigente(self):
        return self.activa and not (
            self.es_temporal and self.fecha_fin and self.fecha_fin < timezone.localdate()
        )
    
    def __str__(self):
        return f"{self.codigo} - {self.nombre}"


class Cargo(models.Model):
    unidad = models.ForeignKey(Unidad, on_delete=models.CASCADE, related_name='cargos')
    nombre = models.CharField(max_length=150)
    orden = models.IntegerField(default=0, help_text='Orden de aparición en los reportes')
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'Cargo'
        verbose_name_plural = 'Cargos'
        ordering = ['unidad', 'orden']

    def __str__(self):
        return f"{self.nombre} ({self.unidad.codigo})"


class TipoEstado(models.Model):
    nombre = models.CharField(max_length=50)
    color = models.CharField(max_length=7, default='#007bff', help_text='Color en HEX')
    cumple_funciones = models.BooleanField(
        default=True,
        verbose_name='¿Cumple funciones en la unidad?',
        help_text='Desmarcar para estados como Retiro Temporal, Comisión, Baja Definitiva, Fallecido, etc.'
    )
    
    class Meta:
        verbose_name = 'Tipo de Estado'
        verbose_name_plural = 'Tipos de Estado'
    
    def __str__(self):
        return self.nombre

class TipoSancion(models.Model):
    GRAVEDAD_CHOICES = [
        ('leve', 'Leve'),
        ('grave', 'Grave'),
        ('muy_grave', 'Muy Grave'),
    ]
    
    nombre = models.CharField(max_length=100)
    gravedad = models.CharField(max_length=10, choices=GRAVEDAD_CHOICES)
    activo = models.BooleanField(default=True)
    
    class Meta:
        verbose_name = 'Tipo de Sanción'
        verbose_name_plural = 'Tipos de Sanción'
    
    def __str__(self):
        return f"{self.nombre} ({self.get_gravedad_display()})"

class TipoFelicitacion(models.Model):
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(blank=True, null=True)
    
    class Meta:
        verbose_name = 'Tipo de Felicitación'
        verbose_name_plural = 'Tipos de Felicitación'
    
    def __str__(self):
        return self.nombre
