import re

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Max

from . import seguridad, tipos
from .models import DocumentoOficial, FirmaFirmante


def _iniciales(texto):
    return ''.join(p[0] for p in (texto or '').split() if p and p[0].isalpha())


def encabezado(unidad):
    """Líneas institucionales del encabezado. Se pueden cambiar con DOCUMENTOS_ENCABEZADO."""
    ciudad = (unidad.ciudad or getattr(settings, 'DOCUMENTOS_CIUDAD', '')).strip()
    plantilla = getattr(settings, 'DOCUMENTOS_ENCABEZADO', None) or [
        'POLICÍA BOLIVIANA',
        'COMANDO DEPARTAMENTAL DE POTOSÍ',
        'UNIDAD TECNOLÓGICA POLICIAL',
        'PREVENTIVA E INVESTIGATIVA',
        'Potosí – Bolivia',
    ]
    return [l.format(CIUDAD=ciudad.upper(), Ciudad=ciudad, UNIDAD=unidad.nombre.upper()) for l in plantilla]


def unidad_por_defecto(usuario, personal):
    from catalogos.models import Unidad
    return (getattr(usuario, 'unidad', None)
            or (personal.unidad if personal else None)
            or Unidad.objects.filter(activa=True).first())


def preparar_formulario(tipo, origen, personal, usuario):
    """Devuelve (valores iniciales, datos pendientes obligatorios, ¿falta el firmante?)."""
    inicial = valores_iniciales(tipo, origen, personal, usuario)
    pendientes = tipos.construir(tipo, origen, personal).get('pendientes', [])
    firmante_faltante = not (inicial['firmante_nombre'] and inicial['firmante_cargo'])
    return inicial, pendientes, firmante_faltante


def valores_iniciales(tipo, origen, personal, usuario):
    """Datos precargados del formulario de emisión."""
    from datetime import date
    base = tipos.construir(tipo, origen, personal)
    unidad = unidad_por_defecto(usuario, personal)
    cmd = unidad.comandante if unidad else None
    firmante_nombre = f'{cmd.grado.abreviatura} {cmd.nombre_completo()}' if cmd else ''
    firmante_cargo = f'COMANDANTE DE LA {unidad.nombre.upper()}' if unidad else ''
    elaborador = getattr(usuario, 'personal', None)
    ini_firma = _iniciales(cmd.nombre_completo()).upper() if cmd else ''
    ini_elab = (_iniciales(elaborador.nombre_completo()) if elaborador else (usuario.username[:3] or '')).lower()
    return {
        'unidad': unidad.pk if unidad else None,
        'fecha': date.today(),
        'seccion': getattr(settings, 'DOCUMENTOS_SECCION', 'Secc. Stria. Gral.'),
        'referencia': base['referencia'],
        'saludo': tipos.saludo(personal),
        'cuerpo': '\n\n'.join(base['parrafos']),
        'lema': getattr(settings, 'DOCUMENTOS_LEMA', 'DISCIPLINA, VALOR Y VOCACIÓN DE SERVICIO'),
        'firmante_nombre': firmante_nombre,
        'firmante_cargo': firmante_cargo,
        'iniciales': f'{ini_firma}/{ini_elab}' if ini_firma and ini_elab else '',
        'cc_arch': True,
        'firma_tipo': 'manuscrita',
        'firmante': cmd.pk if cmd else None,
        'aplicar_ahora': True,
    }


def armar_contenido(*, tipo, personal, datos):
    """Copia inmutable de lo que se imprime. Solo str/bool/list/dict (serializable y hasheable)."""
    unidad = datos['unidad']
    cargo = personal.cargo.nombre.upper() if getattr(personal, 'cargo', None) else f'PERSONAL DE {unidad.nombre.upper()}'
    fecha = datos['fecha']
    firma_tipo = datos.get('firma_tipo') or 'manuscrita'
    firmante = {'nombre': (datos.get('firmante_nombre') or '').strip(), 'cargo': datos['firmante_cargo'].strip()}
    # Responsable elegido en la lista; en firma electrónica, sin elección, se usa el comandante de la unidad
    persona = datos.get('firmante') or (unidad.comandante if firma_tipo == 'electronica' else None)
    if persona:
        # el nombre sale de la ficha de la persona, no de un texto escrito a mano
        firmante['nombre'] = f'{persona.grado.abreviatura} {persona.nombre_completo()}'
        firmante['personal_id'] = persona.pk
    return {
        'tipo': tipo,
        'encabezado': encabezado(unidad),
        'ciudad': (unidad.ciudad or getattr(settings, 'DOCUMENTOS_CIUDAD', '')).strip(),
        'fecha': fecha.isoformat(),
        'fecha_texto': tipos.fecha_larga(fecha),
        'seccion': datos['seccion'].strip(),
        'destinatario': {
            'tratamiento': tipos.tratamiento(personal),
            'grado': personal.grado.abreviatura,
            'nombre': personal.nombre_completo(),
            'cargo': cargo,
        },
        'referencia': datos['referencia'].strip().upper(),
        'saludo': datos['saludo'].strip(),
        'parrafos': [p.strip() for p in re.split(r'\n\s*\n', datos['cuerpo'].strip()) if p.strip()],
        'lema': datos['lema'].strip().upper(),
        'firmante': firmante,
        'firma_tipo': firma_tipo,
        'iniciales': datos.get('iniciales', '').strip(),
        'cc_arch': bool(datos.get('cc_arch')),
        'publico_cuerpo': tipos.TIPOS[tipo]['publico_cuerpo'],
    }


def emitir(*, tipo, personal, origen_key, origen_id, datos, usuario):
    """
    Crea el documento: asigna número correlativo (por unidad y gestión), genera el código
    único y calcula hash + sello. Reintenta si dos personas emiten a la vez.
    """
    unidad = datos['unidad']
    fecha = datos['fecha']
    gestion = fecha.year
    numero_manual = datos.get('numero')
    contenido = armar_contenido(tipo=tipo, personal=personal, datos=datos)

    for _ in range(5):
        if numero_manual:
            numero = numero_manual
        else:
            ultimo = (DocumentoOficial.objects.filter(unidad=unidad, gestion=gestion)
                      .aggregate(m=Max('numero'))['m'] or 0)
            numero = ultimo + 1
        snap = dict(contenido, numero=f'{numero:03d}/{gestion}')
        h = seguridad.hash_contenido(snap)
        codigo = seguridad.generar_codigo()
        try:
            with transaction.atomic():
                return DocumentoOficial.objects.create(
                    unidad=unidad, gestion=gestion, numero=numero, tipo=tipo,
                    personal=personal,
                    destinatario_texto=f"{personal.grado.abreviatura} {personal.nombre_completo()}",
                    origen_modelo=origen_key, origen_id=origen_id,
                    contenido=snap, hash_contenido=h, codigo=codigo, firma_tipo=snap['firma_tipo'],
                    sello=seguridad.calcular_sello(codigo, h),
                    emitido_por=usuario,
                )
        except IntegrityError:
            if numero_manual:
                raise ValueError(f'El N° {numero:03d}/{gestion} ya fue emitido por esa unidad.')
            continue          # choque de número o de código: volver a intentar
    raise RuntimeError('No se pudo asignar un número de documento. Intente nuevamente.')


def firmar_documento(doc, usuario):
    """Aplica la firma electrónica: registra quién, cuándo, y el sello que lo une al documento."""
    from django.utils import timezone
    ahora = timezone.now().replace(microsecond=0)
    firmante_id = (doc.contenido.get('firmante') or {}).get('personal_id')
    imagen = FirmaFirmante.objects.filter(personal_id=firmante_id).first() if firmante_id else None
    png = bytes(imagen.imagen_png) if imagen else None      # se copia: queda fija en este documento
    doc.firmado_por = usuario
    doc.fecha_firma = ahora
    doc.firma_png = png
    doc.sello_firma = seguridad.calcular_sello_firma(doc.codigo, doc.hash_contenido, usuario.pk, ahora,
                                                     seguridad.sha256_bytes(png))
    doc.save(update_fields=['firmado_por', 'fecha_firma', 'sello_firma', 'firma_png'])
    return doc


def info_firma(usuario, personal):
    """Para avisar en el formulario si el comandante de la unidad tiene su firma cargada."""
    unidad = unidad_por_defecto(usuario, personal)
    cmd = unidad.comandante if unidad else None
    if not cmd:
        return {'comandante': None, 'tiene_imagen': False}
    return {'comandante': f'{cmd.grado.abreviatura} {cmd.nombre_completo()}',
            'tiene_imagen': FirmaFirmante.objects.filter(personal=cmd).exists()}


def url_verificacion(request, codigo):
    base = getattr(settings, 'SITE_URL', '') or request.build_absolute_uri('/')
    return f"{base.rstrip('/')}/verificar/{codigo}/"
