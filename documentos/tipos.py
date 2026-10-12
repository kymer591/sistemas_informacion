"""
Redacción base de cada tipo de memorándum.

Cada constructor recibe el registro de origen y devuelve el texto PRECARGADO
(referencia + párrafos). El oficial lo revisa y puede editarlo antes de emitir.
Este módulo no importa Django: solo lee atributos de los modelos.

Convención de formato en los párrafos: **negrita**.
Los datos que el sistema NO puede saber se piden como CAMPOS OBLIGATORIOS aparte
("pendientes"): en el texto aparecen como [[clave]] y se reemplazan al emitir con lo
que la persona escriba en su campo. No se emite mientras falte alguno.
"""
from datetime import timedelta

MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio',
         'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
DIAS = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']



# ── Fechas ────────────────────────────────────────────────────────
def fecha_larga(d):
    """15 de julio de 2025"""
    return f'{d.day} de {MESES[d.month - 1]} de {d.year}'


def fecha_con_dia(d):
    """jueves 16 de noviembre de 2023"""
    return f'{DIAS[d.weekday()]} {d.day} de {MESES[d.month - 1]} de {d.year}'


def siguiente_dia_habil(d):
    """Día siguiente, saltando sábado y domingo (no considera feriados)."""
    d = d + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def anios_entre(desde, hasta):
    return hasta.year - desde.year - ((hasta.month, hasta.day) < (desde.month, desde.day))


# ── Género ────────────────────────────────────────────────────────
def _g(personal):
    f = personal.genero == 'F'
    return {
        'senor':   'Señora' if f else 'Señor',
        'a_el':    'A la señora:' if f else 'Al señor:',
        'o':       'a' if f else 'o',          # designad-o/a, destinad-o/a
    }


def tratamiento(personal):
    return _g(personal)['a_el']


def saludo(personal):
    return f"{_g(personal)['senor']} {personal.grado.nombre}:"


CIERRE = 'Con este motivo se le saluda a usted atentamente.'


def _nombre(personal):
    return f'{personal.grado.abreviatura} {personal.nombre_completo()}'


# ── Constructores ─────────────────────────────────────────────────
def _designacion_cargo(p, personal):
    g = _g(personal)
    pendientes = []
    if p.cargo:
        cargo = p.cargo.nombre.upper()
    else:
        cargo = '[[cargo]]'
        pendientes.append({'clave': 'cargo', 'etiqueta': 'Cargo con el que se designa',
                           'ayuda': 'Esta persona no tiene un cargo asignado en el sistema. Ej.: ENCARGADA DEL ÁREA DE INTELIGENCIA'})
    return {
        'pendientes': pendientes,
        'referencia': 'DESIGNACIÓN',
        'parrafos': [
            'Por disposición de este despacho y en razón de mejora de sus servicios, a partir de '
            f'la fecha es usted designad{g["o"]} como **{cargo}**, debiendo asumir el cargo con '
            'responsabilidad y celo funcional, en el término reglamentario establecido.',
            CIERRE,
        ],
    }


def _destino(d, personal):
    g = _g(personal)
    destino = (d.unidad_destino.nombre if d.unidad_destino else d.lugar_destino).upper()
    lugar = f' ({d.lugar_destino})' if d.unidad_destino and d.lugar_destino else ''
    vigencia = f'a partir del {fecha_larga(d.fecha_inicio)}'
    if d.fecha_fin:
        vigencia += f' hasta el {fecha_larga(d.fecha_fin)}'
    disposicion = (
        f'Por disposición de este despacho y en razón de mejor servicio, {_nombre(personal)} es '
        f'destinad{g["o"]} a **{destino}**{lugar}, {vigencia}, debiendo presentarse en el término '
        'establecido por reglamento.'
    )
    parrafos = []
    if d.numero_resolucion:
        referencia = 'TRANSCRIPCIÓN'
        parrafos.append(
            'Para su conocimiento y con el fin de dar estricto cumplimiento, a continuación transcribo '
            f'la parte pertinente del documento N° {d.numero_resolucion}, cuyo tenor literal es como sigue:'
        )
        parrafos.append(disposicion)
    else:
        referencia = 'DESTINO'
        parrafos.append(disposicion)
    if d.descripcion:
        parrafos.append(f'Motivo: {d.descripcion}')
    parrafos.append(CIERRE)
    return {'referencia': referencia, 'parrafos': parrafos}


def _vacacion(pm, personal):
    inicio, fin = pm.fecha_inicio, pm.fecha_fin
    regreso = siguiente_dia_habil(fin)
    intro = ('Dando cumplimiento al Rol de Vacaciones programadas para la presente gestión y en '
             'atención al memorial presentado por su persona')
    if anios_entre(personal.fecha_ingreso, inicio) >= 11:
        intro += (', en cumplimiento al Reglamento de Personal de la Policía Nacional (hoy boliviana) '
                  'Art. 58, que la letra dice “…Por servicios de 11 años adelante; treinta días hábiles…”')
    intro += '.'
    concesion = (
        f'Este despacho concede a su persona **VACACIÓN ANUAL** desde el día **{fecha_con_dia(inicio)}** '
        f'hasta el día **{fecha_con_dia(fin)}**, debiendo presentarse el día **{fecha_con_dia(regreso)}** '
        'a horas 08:00 a.m., con uniforme del día, en la Sección de Personal de esta unidad para su '
        'correspondiente registro.'
    )
    return {'referencia': 'VACACIÓN ANUAL', 'parrafos': [intro, concesion]}


def _comision(o, personal):
    g = _g(personal)
    es_permiso = hasattr(o, 'tipo_permiso')
    if es_permiso:
        clase, motivo, doc = 'SERVICIO', o.motivo, o.numero_oficio
        lugar = ''
    else:
        clase = 'ESTUDIOS' if o.tipo_destino == 'capacitacion' else 'SERVICIO'
        motivo, doc = o.descripcion, o.numero_resolucion
        lugar = f', debiendo constituirse en {o.lugar_destino}' if o.lugar_destino else ''
    periodo = f'a partir del {fecha_larga(o.fecha_inicio)}'
    if o.fecha_fin:
        periodo += f' hasta el {fecha_larga(o.fecha_fin)}'
    base = (f'Por disposición de este despacho, {_nombre(personal)} es declarad{g["o"]} en '
            f'**COMISIÓN DE {clase}** {periodo}')
    if doc:
        base += f', de acuerdo al documento N° {doc}'
    base += f'{lugar}.'
    parrafos = [base]
    if motivo:
        parrafos.append(f'Motivo: {motivo}')
    parrafos.append(CIERRE)
    return {'referencia': f'COMISIÓN DE {clase}', 'parrafos': parrafos}


def _permiso(pm, personal):
    nombre = pm.get_tipo_permiso_display()
    regreso = siguiente_dia_habil(pm.fecha_fin)
    parrafos = [
        f'En atención al memorial presentado por su persona, este despacho concede **{nombre.upper()}** '
        f'desde el día **{fecha_con_dia(pm.fecha_inicio)}** hasta el día **{fecha_con_dia(pm.fecha_fin)}**, '
        f'debiendo presentarse el día **{fecha_con_dia(regreso)}** a horas 08:00 a.m., con uniforme del '
        'día, en la Sección de Personal de esta unidad para su correspondiente registro.',
    ]
    if pm.numero_oficio:
        parrafos.insert(0, f'Referencia: documento N° {pm.numero_oficio}.')
    return {'referencia': nombre.upper(), 'parrafos': parrafos}


def _sancion(s, personal):
    vigencia = f'a partir del {fecha_larga(s.fecha_inicio)}'
    if s.fecha_fin:
        vigencia += f' hasta el {fecha_larga(s.fecha_fin)}'
    base_legal = '[[base_legal]]'
    if s.documento_referencia:
        base_legal += f'. Documento de referencia: {s.documento_referencia}'
    return {
        'pendientes': [{'clave': 'base_legal', 'etiqueta': 'Base legal / norma disciplinaria aplicable',
                        'ayuda': 'Artículo y norma en que se funda la sanción (el sistema no la inventa).'}],
        'referencia': 'SANCIÓN DISCIPLINARIA',
        'parrafos': [
            f'Por disposición de este despacho, y por haber incurrido en lo siguiente: {s.motivo}, '
            f'se le aplica la sanción de **{s.tipo_sancion.nombre.upper()}** '
            f'(falta {s.tipo_sancion.get_gravedad_display().lower()}), {vigencia}.',
            f'De conformidad a {base_legal}.',
            'La presente sanción será registrada en su kardex personal.',
        ],
    }


def _felicitacion(f, personal):
    return {
        'referencia': 'FELICITACIÓN',
        'parrafos': [
            f'Este despacho tiene a bien felicitar a su persona (**{f.tipo_felicitacion.nombre}**) '
            f'por lo siguiente: {f.motivo}',
            'El presente memorándum será registrado en su kardex personal.',
            CIERRE,
        ],
    }


def _baja(b, personal):
    detalle = f'**{b.get_tipo_baja_display().upper()}** a partir del {fecha_larga(b.fecha_baja)}'
    if b.resolucion_tds:
        detalle += f', conforme a la Resolución TDS N° {b.resolucion_tds}'
    if b.numero_memo_escalafon:
        detalle += f' y Memorándum de Escalafón N° {b.numero_memo_escalafon}'
    if b.autoridad_firma:
        cargo = f' – {b.cargo_autoridad_firma}' if b.cargo_autoridad_firma else ''
        detalle += f', suscrito por {b.autoridad_firma}{cargo}'
    parrafos = [
        'Para su conocimiento y fines consiguientes, a continuación transcribo lo dispuesto '
        'respecto a su situación institucional:',
        f'Se dispone su {detalle}.',
    ]
    if b.motivo:
        parrafos.append(f'Motivo: {b.motivo}')
    parrafos.append(CIERRE)
    return {'referencia': 'BAJA', 'parrafos': parrafos}


# ── Registro de tipos ─────────────────────────────────────────────
# publico_cuerpo: si la página pública de verificación puede mostrar el texto.
TIPOS = {
    'designacion_cargo': {'constructor': _designacion_cargo, 'publico_cuerpo': True},
    'destino':           {'constructor': _destino,           'publico_cuerpo': True},
    'vacacion':          {'constructor': _vacacion,          'publico_cuerpo': True},
    'comision':          {'constructor': _comision,          'publico_cuerpo': True},
    'permiso':           {'constructor': _permiso,           'publico_cuerpo': False},
    'sancion':           {'constructor': _sancion,           'publico_cuerpo': False},
    'felicitacion':      {'constructor': _felicitacion,      'publico_cuerpo': True},
    'baja':              {'constructor': _baja,              'publico_cuerpo': False},
}


def resolver_tipo(origen_key, obj):
    """A partir del registro de origen decide qué tipo de memorándum corresponde."""
    if origen_key == 'personal':
        return 'designacion_cargo'
    if origen_key == 'permiso':
        return {'vacaciones': 'vacacion', 'comision': 'comision'}.get(obj.tipo_permiso, 'permiso')
    if origen_key == 'destino':
        return 'comision' if obj.tipo_destino in ('comision', 'capacitacion') else 'destino'
    return {'sancion': 'sancion', 'felicitacion': 'felicitacion', 'baja': 'baja'}[origen_key]


def personal_de(origen_key, obj):
    return obj if origen_key == 'personal' else obj.personal


def construir(tipo, obj, personal):
    return TIPOS[tipo]['constructor'](obj, personal)
