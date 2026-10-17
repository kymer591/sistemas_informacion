from django.conf import settings
from django.db import models

from . import seguridad


class DocumentoOficial(models.Model):
    """
    Documento oficial emitido por el sistema (memorándum).

    Al emitirse se guarda una COPIA INMUTABLE del contenido (`contenido`), de modo que
    reimprimir siempre produce el mismo documento aunque luego cambie el registro de origen
    (cambio de grado, de unidad, edición del destino, etc.).
    """
    TIPO_CHOICES = [
        ('designacion_cargo', 'Designación de cargo'),
        ('destino',           'Destino / transcripción de destino'),
        ('vacacion',          'Vacación anual'),
        ('comision',          'Comisión de servicio / estudios'),
        ('permiso',           'Permiso'),
        ('sancion',           'Sanción'),
        ('felicitacion',      'Felicitación'),
        ('baja',              'Baja / retiro'),
    ]
    ESTADO_CHOICES = [
        ('vigente', 'Vigente'),
        ('anulado', 'Anulado'),
    ]

    # Numeración correlativa por unidad emisora y gestión: 009/2025
    unidad  = models.ForeignKey('catalogos.Unidad', on_delete=models.PROTECT, related_name='documentos_emitidos')
    gestion = models.PositiveSmallIntegerField()
    numero  = models.PositiveIntegerField()

    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES)

    # Destinatario (se conserva el texto aunque el personal se elimine)
    personal = models.ForeignKey(
        'personal.PersonalPolicial', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='documentos',
    )
    destinatario_texto = models.CharField(max_length=300, blank=True)

    # Registro del que se originó (permiso, destino, sanción...) — referencia suelta
    origen_modelo = models.CharField(max_length=30, blank=True)
    origen_id     = models.PositiveIntegerField(null=True, blank=True)

    contenido      = models.JSONField()
    hash_contenido = models.CharField(max_length=64)
    codigo         = models.CharField(max_length=14, unique=True, db_index=True)
    sello          = models.CharField(max_length=16)

    # Firma: en blanco (se firma a mano al imprimir) o electrónica (la aplica el firmante con su contraseña)
    FIRMA_CHOICES = [
        ('manuscrita',  'En blanco (firma manuscrita)'),
        ('electronica', 'Firma electrónica'),
    ]
    firma_tipo  = models.CharField(max_length=12, choices=FIRMA_CHOICES, default='manuscrita')
    firmado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='documentos_firmados')
    fecha_firma = models.DateTimeField(null=True, blank=True)
    sello_firma = models.CharField(max_length=16, blank=True)
    # Copia de la imagen de firma tal como estaba al firmar: reimprimir nunca cambia aunque luego se reemplace la imagen
    firma_png   = models.BinaryField(null=True, blank=True, editable=False)

    estado             = models.CharField(max_length=10, choices=ESTADO_CHOICES, default='vigente')
    motivo_anulacion   = models.TextField(blank=True)
    anulado_por        = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                           null=True, blank=True, related_name='documentos_anulados')
    fecha_anulacion    = models.DateTimeField(null=True, blank=True)

    emitido_por    = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                       null=True, blank=True, related_name='documentos_emitidos')
    fecha_emision  = models.DateTimeField(auto_now_add=True)
    impresiones    = models.PositiveIntegerField(default=0)
    ultima_impresion = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Documento oficial'
        verbose_name_plural = 'Documentos oficiales'
        ordering = ['-gestion', '-numero']
        constraints = [
            models.UniqueConstraint(fields=['unidad', 'gestion', 'numero'], name='documento_numero_unico'),
        ]

    def __str__(self):
        return f'Memorándum {self.numero_formateado}'

    @property
    def numero_formateado(self):
        return f'{self.numero:03d}/{self.gestion}'

    @property
    def referencia(self):
        return self.contenido.get('referencia', '')

    @property
    def es_vigente(self):
        return self.estado == 'vigente'

    # ── Firma electrónica ─────────────────────────────────────────
    @property
    def firma_pendiente(self):
        return self.firma_tipo == 'electronica' and self.fecha_firma is None

    @property
    def firmado_electronicamente(self):
        return self.firma_tipo == 'electronica' and self.fecha_firma is not None

    def puede_firmar(self, usuario):
        """Solo firma quien está vinculado al personal que figura como firmante del documento."""
        firmante_id = (self.contenido.get('firmante') or {}).get('personal_id')
        return bool(self.firma_pendiente and self.es_vigente and usuario.is_authenticated
                    and usuario.is_active and firmante_id and usuario.personal_id == firmante_id)

    def firma_es_valida(self):
        if not self.firmado_electronicamente:
            return True
        return seguridad.firma_valida(self.codigo, self.hash_contenido, self.firmado_por_id,
                                      self.fecha_firma, self.sello_firma, seguridad.sha256_bytes(self.firma_png))

    # ── Integridad ────────────────────────────────────────────────
    def hash_coincide(self):
        return seguridad.hash_contenido(self.contenido) == self.hash_contenido

    def sello_es_valido(self):
        return seguridad.sello_valido(self.codigo, self.hash_contenido, self.sello)

    def es_integro(self):
        return self.hash_coincide() and self.sello_es_valido() and self.firma_es_valida()


class FirmaFirmante(models.Model):
    """
    Imagen de la firma de una persona (la sube un administrador). Se guarda en la base de datos,
    no en una carpeta pública: solo se muestra a administradores y se estampa en los documentos
    que esa persona firma electrónicamente.
    """
    personal = models.OneToOneField('personal.PersonalPolicial', on_delete=models.CASCADE, related_name='firma_imagen')
    imagen_png = models.BinaryField(editable=False)
    subido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='firmas_subidas')
    fecha_subida = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Firma (imagen)'
        verbose_name_plural = 'Firmas (imágenes)'

    def __str__(self):
        return f'Firma de {self.personal}'
