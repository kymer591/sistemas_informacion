from collections import OrderedDict

from catalogos.models import Cargo
from django.db.models import Q
from personal.models import (
    BajaPersonal, DestinoPolicial, Fallecimiento, KardexDigital,
    PermisoLicencia, PersonalPolicial,
)
from .formato_oficial import (
    CLAVES_GRADO, ENCABEZADOS_CARRERA, ENCABEZADOS_SERVICIO,
    SITUACIONES_OFICIALES, clave_grado, indice_situacion, nombres_split,
)


def _vacio():
    return OrderedDict((k, 0) for k in CLAVES_GRADO)


def _cuadro_por_cargo(unidad, solo_carrera=False, solo_cumple=False):
    """
    Motor común para FORM-01 (todo el personal que cumple funciones) y FORM-03 (solo de carrera).
    Filas = cargos de la unidad. Columnas = las 14 jerarquías oficiales, en dos bloques:
    personal de carrera y personal de servicio. Los grados del catálogo que no se
    puedan asociar a una columna oficial se informan en 'grados_sin_columna'.
    """
    cargos = list(Cargo.objects.filter(unidad=unidad, activo=True).order_by('orden'))

    qs = PersonalPolicial.objects.filter(
        unidad=unidad, activo=True, cargo__isnull=False,
    ).select_related('grado')
    if solo_cumple:
        qs = qs.filter(estado_actual__cumple_funciones=True)
    if solo_carrera:
        qs = qs.filter(tipo_carrera='carrera')

    filas = []
    totales_carrera, totales_servicio = _vacio(), _vacio()
    total_general = 0
    sin_columna = set()

    for cargo in cargos:
        conteo_carrera, conteo_servicio = _vacio(), _vacio()
        subtotal_fila = 0
        for persona in qs.filter(cargo=cargo):
            clave = clave_grado(persona.grado)
            if clave is None:
                sin_columna.add(persona.grado.nombre)
                continue
            if persona.tipo_carrera == 'servicio':
                conteo_servicio[clave] += 1
                totales_servicio[clave] += 1
            else:
                conteo_carrera[clave] += 1
                totales_carrera[clave] += 1
            subtotal_fila += 1
            total_general += 1

        filas.append({
            'cargo': cargo.nombre,
            'carrera': list(conteo_carrera.values()),
            'servicio': list(conteo_servicio.values()),
            'total': subtotal_fila,
        })

    # Personal de la unidad cuyo cargo NO está en el catálogo de cargos de esa unidad
    # (cargo de otra unidad, inactivo, etc.): se muestra en una fila aparte en vez de perderse.
    otros = qs.exclude(cargo__in=cargos)
    if otros.exists():
        conteo_carrera, conteo_servicio = _vacio(), _vacio()
        subtotal_fila = 0
        for persona in otros:
            clave = clave_grado(persona.grado)
            if clave is None:
                sin_columna.add(persona.grado.nombre)
                continue
            if persona.tipo_carrera == 'servicio':
                conteo_servicio[clave] += 1
                totales_servicio[clave] += 1
            else:
                conteo_carrera[clave] += 1
                totales_carrera[clave] += 1
            subtotal_fila += 1
            total_general += 1
        filas.append({
            'cargo': 'OTROS (cargo fuera del catálogo de la unidad)',
            'carrera': list(conteo_carrera.values()),
            'servicio': list(conteo_servicio.values()),
            'total': subtotal_fila,
        })

    return {
        # 'grados' se mantiene (14 encabezados de carrera) para la vista previa y el PDF
        'grados': list(ENCABEZADOS_CARRERA),
        'grados_servicio': list(ENCABEZADOS_SERVICIO),
        'filas': filas,
        'total_carrera': list(totales_carrera.values()),
        'total_servicio': list(totales_servicio.values()),
        'total_general': total_general,
        'grados_sin_columna': sorted(sin_columna),
    }


def generar_form_01(unidad):
    """CUADRO NUMERICO DEL PERSONAL POR UNIDADES (que cumplen funciones)."""
    return _cuadro_por_cargo(unidad, solo_carrera=False, solo_cumple=True)


def generar_form_03(unidad):
    """CUADRO NUMERICO CLASIFICADO POR UNIDADES (solo personal de carrera)."""
    return _cuadro_por_cargo(unidad, solo_carrera=True, solo_cumple=True)


def generar_form_02(unidad):
    seccion_a = _cuadro_por_cargo(unidad, solo_carrera=False, solo_cumple=True)

    personal_no_activo = PersonalPolicial.objects.filter(
        unidad=unidad, activo=True, estado_actual__cumple_funciones=False
    ).select_related('grado', 'estado_actual')

    filas_b = [{
        'situacion': etiqueta, 'color': color,
        'carrera': [0] * len(CLAVES_GRADO), 'servicio': [0] * len(CLAVES_GRADO),
        'total': 0,
    } for etiqueta, _claves, color in SITUACIONES_OFICIALES]

    estados_sin_fila, grados_sin_columna = set(), set()
    for persona in personal_no_activo:
        clave = clave_grado(persona.grado)
        if clave is None:
            grados_sin_columna.add(persona.grado.nombre)
            continue
        idx = indice_situacion(persona.estado_actual.nombre)
        if idx is None:
            estados_sin_fila.add(persona.estado_actual.nombre)
            idx = 10
        bloque = 'servicio' if persona.tipo_carrera == 'servicio' else 'carrera'
        filas_b[idx][bloque][CLAVES_GRADO.index(clave)] += 1
        filas_b[idx]['total'] += 1

    for f in filas_b:
        # compatibilidad con la vista previa / PDF: cantidades = carrera + servicio por jerarquía
        f['cantidades'] = [a + b for a, b in zip(f['carrera'], f['servicio'])]

    total_b = sum(f['total'] for f in filas_b)
    return {
        'grados': list(ENCABEZADOS_CARRERA),
        'grados_servicio': list(ENCABEZADOS_SERVICIO),
        'seccion_a': seccion_a,
        'seccion_b': {'filas': filas_b, 'total': total_b},
        'total_general': seccion_a['total_general'] + total_b,
        'estados_sin_fila': sorted(estados_sin_fila),
        'grados_sin_columna': sorted(grados_sin_columna | set(seccion_a['grados_sin_columna'])),
    }


def _datos_nominales(persona):
    return {
        'grado': persona.grado.abreviatura,
        'apellido_paterno': persona.apellido_paterno,
        'apellido_materno': persona.apellido_materno,
        'nombres': persona.nombres,
        'nombre1': nombres_split(persona.nombres)[0],
        'nombre2': nombres_split(persona.nombres)[1],
        'ci': persona.ci,
        'expedido': persona.expedido,
        'direccion': persona.direccion_domicilio or '',
        'cargo': persona.cargo.nombre if persona.cargo else '',
        'unidad_destino': persona.unidad.nombre,
        'fecha_destino': persona.fecha_ingreso,
        'destino_anterior': '',
        'celular': persona.telefono_personal or '',
        'correo': persona.correo_institucional or '',
        'otra_profesion': persona.profesiones_texto,
        'sexo': persona.get_genero_display(),
        'codigo': persona.codigo_identificacion,
    }


def generar_form_07(unidad, fecha_inicio, fecha_fin):
    """Altas a la unidad respaldadas por movimientos de Kardex y destinos registrados."""
    movimientos = KardexDigital.objects.filter(
        tipo_registro='traslado',
        unidad_nueva=unidad,
        fecha_registro__gte=fecha_inicio,
        fecha_registro__lte=fecha_fin,
    ).select_related(
        'personal', 'personal__grado', 'personal__cargo', 'personal__unidad', 'unidad_anterior'
    ).prefetch_related('personal__profesiones').order_by('fecha_registro', 'pk')

    filas = []
    vistos = set()
    for movimiento in movimientos:
        p = movimiento.personal
        vistos.add((p.pk, movimiento.fecha_registro))
        fila = _datos_nominales(p)
        fila.update({
            'unidad_destino': unidad.nombre,
            'fecha_destino': movimiento.fecha_registro,
            'destino_anterior': movimiento.unidad_anterior.nombre if movimiento.unidad_anterior else '',
        })
        filas.append(fila)

    destinos = DestinoPolicial.objects.filter(
        unidad_destino=unidad,
        fecha_inicio__gte=fecha_inicio,
        fecha_inicio__lte=fecha_fin,
    ).select_related('personal', 'personal__grado', 'personal__cargo', 'personal__unidad').prefetch_related(
        'personal__profesiones'
    ).order_by('fecha_inicio', 'pk')
    for destino in destinos:
        clave = (destino.personal_id, destino.fecha_inicio)
        if clave in vistos:
            continue
        fila = _datos_nominales(destino.personal)
        fila.update({
            'unidad_destino': unidad.nombre,
            'fecha_destino': destino.fecha_inicio,
        })
        filas.append(fila)
    return sorted(filas, key=lambda fila: (fila['fecha_destino'], fila['apellido_paterno']))


def generar_form_08(unidad, fecha_inicio, fecha_fin):
    """Bajas de la unidad según el origen registrado en el movimiento de Kardex."""
    movimientos = KardexDigital.objects.filter(
        tipo_registro='traslado',
        unidad_anterior=unidad,
        fecha_registro__gte=fecha_inicio,
        fecha_registro__lte=fecha_fin,
    ).exclude(unidad_nueva=unidad).select_related(
        'personal', 'personal__grado', 'personal__cargo', 'personal__unidad', 'unidad_nueva'
    ).prefetch_related('personal__profesiones').order_by('fecha_registro', 'pk')

    filas = []
    for movimiento in movimientos:
        p = movimiento.personal
        fila = _datos_nominales(p)
        fila.update({
            'unidad_actual': unidad.nombre,
            'fecha_cambio': movimiento.fecha_registro,
            'unidad_destino_nueva': movimiento.unidad_nueva.nombre if movimiento.unidad_nueva else '',
        })
        filas.append(fila)
    return filas


def generar_form_11(unidad):
    """Listado nominal completo, ordenado por grado jerárquico."""
    personal = PersonalPolicial.objects.filter(
        unidad=unidad, activo=True
    ).select_related('grado', 'cargo').prefetch_related(
        'profesiones'
    ).order_by('grado__orden', 'apellido_paterno')

    filas = []
    for p in personal:
        fila = _datos_nominales(p)
        movimiento = p.kardex.filter(
            tipo_registro='traslado', unidad_nueva=unidad
        ).order_by('-fecha_registro', '-pk').first()
        destino_activo = p.destinos.filter(
            activo=True, unidad_destino=unidad
        ).order_by('-fecha_inicio', '-pk').first()
        fila.update({
            'unidad_destino': unidad.nombre,
            'fecha_destino': (
                movimiento.fecha_registro if movimiento
                else destino_activo.fecha_inicio if destino_activo
                else p.fecha_ingreso
            ),
            'destino_anterior': (
                movimiento.unidad_anterior.nombre if movimiento and movimiento.unidad_anterior
                else ''
            ),
        })
        filas.append(fila)
    return filas


def generar_form_12(unidad):
    """Listado nominal agrupado por Cargo (sección) dentro de la unidad."""
    cargos = Cargo.objects.filter(unidad=unidad, activo=True).order_by('orden')

    secciones = []
    numero_general = 0
    for cargo in cargos:
        personal = PersonalPolicial.objects.filter(
            unidad=unidad, activo=True, cargo=cargo
        ).select_related('grado').prefetch_related(
            'profesiones'
        ).order_by('apellido_paterno')

        filas = []
        for p in personal:
            numero_general += 1
            filas.append({
                'n_general': numero_general,
                **_datos_nominales(p),
            })

        if filas:
            secciones.append({'seccion': cargo.nombre, 'filas': filas})

    return secciones


def generar_form_13(unidad, fecha_inicio, fecha_fin):
    """Bajas definitivas / retiro / licencia indefinida, y fallecidos, en el periodo."""
    bajas = BajaPersonal.objects.filter(
        personal__unidad=unidad,
        fecha_baja__gte=fecha_inicio,
        fecha_baja__lte=fecha_fin,
    ).select_related('personal', 'personal__grado').order_by('fecha_baja')

    fallecidos = Fallecimiento.objects.filter(
        personal__unidad=unidad,
        fecha_fallecimiento__gte=fecha_inicio,
        fecha_fallecimiento__lte=fecha_fin,
    ).select_related('personal', 'personal__grado').order_by('fecha_fallecimiento')

    filas_bajas = [{
        'grado': b.personal.grado.abreviatura,
        'apellido_paterno': b.personal.apellido_paterno,
        'apellido_materno': b.personal.apellido_materno,
        'nombres': b.personal.nombres,
        'nombre1': nombres_split(b.personal.nombres)[0],
        'nombre2': nombres_split(b.personal.nombres)[1],
        'ci': b.personal.ci,
        'expedido': b.personal.expedido,
        'fecha_baja': b.fecha_baja,
        'motivo': b.get_tipo_baja_display(),
        'resolucion_tds': b.resolucion_tds,
        'numero_memo': b.numero_memo_escalafon,
        'autoridad_firma': b.autoridad_firma,
        'cargo_autoridad': b.cargo_autoridad_firma,
        'fecha_notificacion': b.fecha_notificacion,
        'observaciones': b.observaciones,
    } for b in bajas]

    filas_fallecidos = [{
        'grado': f.personal.grado.abreviatura,
        'apellido_paterno': f.personal.apellido_paterno,
        'apellido_materno': f.personal.apellido_materno,
        'nombres': f.personal.nombres,
        'nombre1': nombres_split(f.personal.nombres)[0],
        'nombre2': nombres_split(f.personal.nombres)[1],
        'ci': f.personal.ci,
        'expedido': f.personal.expedido,
        'fecha_fallecimiento': f.fecha_fallecimiento,
        'causa': f.causa_deceso,
        'numero_certificado': f.numero_certificado_defuncion,
        'entidad': f.entidad,
        'autoridad_firma': f.autoridad_firma,
        'numero_informe': f.numero_informe_trabajo_social,
        'fecha_informe': f.fecha_informe,
        'dir_salud': f.direccion_departamental_salud,
    } for f in fallecidos]

    return {'bajas': filas_bajas, 'fallecidos': filas_fallecidos}


def _personas_por_destino_territorial(unidad, categoria):
    destinos = DestinoPolicial.objects.filter(
        personal__unidad=unidad,
        personal__activo=True,
        activo=True,
        unidad_destino__tipo_territorial=categoria,
    ).select_related(
        'personal', 'personal__grado', 'personal__cargo', 'unidad_destino'
    ).prefetch_related('personal__profesiones').order_by(
        'personal_id', '-fecha_inicio', '-pk'
    )
    filas = []
    vistos = set()
    for destino in destinos:
        p = destino.personal
        if p.pk in vistos:
            continue
        vistos.add(p.pk)
        fila = _datos_nominales(p)
        fila.update({
            'unidad_territorial': destino.unidad_destino.nombre,
            'unidad_destino': destino.unidad_destino.nombre,
            'cargo_actual': fila['cargo'],
            'unidad_destino_actual': destino.unidad_destino.nombre,
            'fecha_destino_actual': destino.fecha_inicio,
            '_grado': p.grado,
            '_tipo_carrera': p.tipo_carrera,
        })
        filas.append(fila)

    if unidad.tipo_territorial == categoria:
        personal_local = PersonalPolicial.objects.filter(
            unidad=unidad, activo=True
        ).select_related('grado', 'cargo').prefetch_related('profesiones').order_by(
            'grado__orden', 'apellido_paterno'
        )
        for p in personal_local:
            if p.pk in vistos:
                continue
            fila = _datos_nominales(p)
            fila.update({
                'unidad_territorial': unidad.nombre,
                'unidad_destino': unidad.nombre,
                'cargo_actual': fila['cargo'],
                'unidad_destino_actual': unidad.nombre,
                'fecha_destino_actual': p.fecha_ingreso,
                '_grado': p.grado,
                '_tipo_carrera': p.tipo_carrera,
            })
            filas.append(fila)

    filas.sort(key=lambda fila: (
            fila['unidad_territorial'], fila['_grado'].orden or 0,
            fila['apellido_paterno'], fila['nombre1'],
    ))
    return filas


def _conteo_por_unidad(filas, incluir_servicio=True):
    conteos = {}
    for fila in filas:
        nombre = fila['unidad_territorial']
        conteo = conteos.setdefault(nombre, {'carrera': _vacio(), 'servicio': _vacio()})
        clave = clave_grado(fila.get('_grado'))
        if clave:
            tipo = fila.get('_tipo_carrera')
            bloque = 'servicio' if tipo == 'servicio' else 'carrera'
            conteo[bloque][clave] += 1

    resultado = []
    for nombre, conteo in conteos.items():
        cantidades = list(conteo['servicio'].values())
        if incluir_servicio:
            cantidades = list(conteo['carrera'].values()) + cantidades
        resultado.append({
            'unidad': nombre,
            'carrera': list(conteo['carrera'].values()),
            'servicio': list(conteo['servicio'].values()),
            'cantidades': cantidades,
            'total': sum(cantidades),
        })
    return resultado


def generar_form_04(unidad):
    """Cuadro de efectivos de servicio en destinos registrados para la unidad."""
    destinos = DestinoPolicial.objects.filter(
        personal__unidad=unidad, personal__activo=True, activo=True,
        personal__estado_actual__cumple_funciones=True,
    ).select_related('personal__grado', 'unidad_destino').order_by(
        'personal_id', '-fecha_inicio', '-pk'
    )
    conteos = {}
    vistos = set()
    for destino in destinos:
        if destino.personal_id in vistos:
            continue
        vistos.add(destino.personal_id)
        if destino.personal.tipo_carrera != 'servicio' or not destino.unidad_destino_id:
            continue
        nombre = destino.unidad_destino.nombre
        conteo = conteos.setdefault(nombre, _vacio())
        clave = clave_grado(destino.personal.grado)
        if clave:
            conteo[clave] += 1
    filas = [{
        'unidad': nombre,
        'cantidades': list(conteo.values()),
        'total': sum(conteo.values()),
    } for nombre, conteo in sorted(conteos.items())]
    return {'grados_servicio': list(ENCABEZADOS_SERVICIO), 'filas': filas}


def generar_form_05(unidad):
    """Personal de la unidad con destino activo en provincias y fronteras."""
    return {
        'provincias': _personas_por_destino_territorial(unidad, 'provincia'),
        'fronteras': _personas_por_destino_territorial(unidad, 'frontera'),
    }


def generar_form_06(unidad):
    """Conteos por grado del personal con destino provincial y fronterizo."""
    provincias = _personas_por_destino_territorial(unidad, 'provincia')
    fronteras = _personas_por_destino_territorial(unidad, 'frontera')
    return {
        'grados': list(ENCABEZADOS_CARRERA),
        'grados_servicio': list(ENCABEZADOS_SERVICIO),
        'provincias': _conteo_por_unidad(provincias),
        'fronteras': _conteo_por_unidad(fronteras),
    }


def _personal_con_estado(unidad, palabras):
    qs = PersonalPolicial.objects.filter(
        unidad=unidad, activo=True
    ).select_related('grado', 'cargo', 'estado_actual').prefetch_related(
        'profesiones'
    ).order_by('grado__orden', 'apellido_paterno')
    return [
        p for p in qs
        if any(palabra in p.estado_actual.nombre.lower() for palabra in palabras)
    ]


def _fila_situacion(persona, **extras):
    fila = _datos_nominales(persona)
    fila.update({
        'situacion': persona.estado_actual.nombre,
        'causal': persona.estado_actual.nombre,
        'motivo': '',
        'fecha_situacion': '',
        'fecha_falta': '',
        'fecha_reasignacion': '',
        'fecha_suspension': '',
        'fecha_disponibilidad': '',
        'documentacion': '',
        'resolucion': '',
        'memorandum': '',
        'fecha_notificacion': '',
        'destino_actual': persona.unidad.nombre,
        'ultimo_destino': persona.unidad.nombre,
        'distrito': persona.unidad.ciudad or '',
        'destino_anterior': '',
        'meses_anteriores': '',
        'meses_actual': '',
        'quien_ordena': '',
        'observaciones': '',
    })
    fila.update(extras)
    return fila


def generar_form_09(unidad, fecha_inicio, fecha_fin):
    movimientos = KardexDigital.objects.filter(
        personal__unidad=unidad,
        tipo_registro='estado',
        fecha_registro__gte=fecha_inicio,
        fecha_registro__lte=fecha_fin,
    ).select_related('personal', 'personal__grado', 'personal__cargo', 'personal__estado_actual').prefetch_related(
        'personal__profesiones'
    ).order_by('fecha_registro')
    filas = []
    for movimiento in movimientos:
        texto = movimiento.descripcion.lower()
        if 'reasign' not in texto or not any(palabra in texto for palabra in ('deserc', 'suspens')):
            continue
        filas.append(_fila_situacion(
            movimiento.personal,
            fecha_reasignacion=movimiento.fecha_registro,
            documentacion=movimiento.documento_referencia or '',
            observaciones=movimiento.observaciones or '',
        ))
    return {'filas': filas}


def generar_form_10(unidad):
    personas = _personal_con_estado(unidad, ('deserc', 'detencion', 'detenido', 'preventiva'))
    return {'filas': [_fila_situacion(p) for p in personas]}


def generar_form_14(unidad, fecha_inicio, fecha_fin):
    permisos = PermisoLicencia.objects.filter(
        personal__unidad=unidad,
        personal__activo=True,
        tipo_permiso='vacaciones',
        estado='aprobado',
        fecha_inicio__lte=fecha_fin,
        fecha_fin__gte=fecha_inicio,
    ).select_related('personal', 'personal__grado', 'personal__cargo', 'personal__unidad').prefetch_related(
        'personal__profesiones'
    ).order_by('fecha_inicio')
    filas = []
    for permiso in permisos:
        fila = _datos_nominales(permiso.personal)
        fila.update({
            'numero_memorandum': permiso.numero_oficio or '',
            'fecha_vacacion': permiso.fecha_inicio,
            'hasta_fecha_vacacion': permiso.fecha_fin,
        })
        filas.append(fila)
    return {'filas': filas}


def generar_form_15(unidad, fecha_inicio, fecha_fin):
    destinos = DestinoPolicial.objects.filter(
        personal__unidad=unidad,
        personal__activo=True,
        tipo_destino__in=('comision', 'comision_estudios'),
        fecha_inicio__lte=fecha_fin,
    ).filter(
        Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=fecha_inicio)
    ).select_related('personal', 'personal__grado', 'personal__cargo', 'unidad_destino').prefetch_related(
        'personal__profesiones'
    ).order_by('fecha_inicio')
    filas = []
    vistos = set()
    for destino in destinos:
        p = destino.personal
        vistos.add(p.pk)
        fila = _datos_nominales(p)
        fila.update({
            'cargo_antes_comision': fila['cargo'],
            'unidad_destino': destino.unidad_destino.nombre if destino.unidad_destino else '',
            'lugar_comision': destino.lugar_destino,
            'fecha_comision': destino.fecha_inicio,
            'observaciones': destino.observaciones or destino.descripcion,
        })
        filas.append(fila)
    for persona in _personal_con_estado(unidad, ('item 0', 'gobernacion')):
        if persona.pk in vistos:
            continue
        fila = _datos_nominales(persona)
        fila.update({
            'cargo_antes_comision': fila['cargo'],
            'unidad_destino': persona.unidad.nombre,
            'lugar_comision': '',
            'fecha_comision': '',
            'observaciones': persona.estado_actual.nombre,
        })
        filas.append(fila)
    return {'filas': filas}


def generar_form_16(unidad):
    personas = _personal_con_estado(unidad, ('suspension', 'suspensión'))
    return {'filas': [_fila_situacion(p) for p in personas]}


def generar_form_17(unidad):
    personas = _personal_con_estado(unidad, ('disponibilidad',))
    return {'filas': [
        _fila_situacion(p, descripcion_disponibilidad=p.estado_actual.nombre)
        for p in personas
    ]}


def generar_form_18(unidad):
    personas = _personal_con_estado(unidad, ('didipi', 'fiscalia', 'fiscalía', 'disposicion', 'disposición'))
    return {'filas': [_fila_situacion(p) for p in personas]}


def generar_lista_revista(unidad, fecha_inicio, fecha_fin):
    """Punto de entrada único: arma los 18 formularios para una unidad y periodo."""
    return {
        'unidad': unidad,
        'periodo': {'inicio': fecha_inicio, 'fin': fecha_fin},
        'form_01': generar_form_01(unidad),
        'form_02': generar_form_02(unidad),
        'form_03': generar_form_03(unidad),
        'form_04': generar_form_04(unidad),
        'form_05': generar_form_05(unidad),
        'form_06': generar_form_06(unidad),
        'form_07': generar_form_07(unidad, fecha_inicio, fecha_fin),
        'form_08': generar_form_08(unidad, fecha_inicio, fecha_fin),
        'form_11': generar_form_11(unidad),
        'form_12': generar_form_12(unidad),
        'form_13': generar_form_13(unidad, fecha_inicio, fecha_fin),
        'form_09': generar_form_09(unidad, fecha_inicio, fecha_fin),
        'form_10': generar_form_10(unidad),
        'form_14': generar_form_14(unidad, fecha_inicio, fecha_fin),
        'form_15': generar_form_15(unidad, fecha_inicio, fecha_fin),
        'form_16': generar_form_16(unidad),
        'form_17': generar_form_17(unidad),
        'form_18': generar_form_18(unidad),
    }
    