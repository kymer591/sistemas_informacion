from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db.models import F, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from personal.models import (BajaPersonal, DestinoPolicial, FelicitacionAplicada,
                             PermisoLicencia, PersonalPolicial, SancionAplicada)
from reportes.utils import get_ip, registrar_log

from . import firmas, pdf, seguridad, servicios, tipos
from .forms import MemoForm
from .models import DocumentoOficial, FirmaFirmante

# clave de URL -> (modelo, ruta de regreso)
ORIGENES = {
    'personal':     PersonalPolicial,
    'permiso':      PermisoLicencia,
    'destino':      DestinoPolicial,
    'sancion':      SancionAplicada,
    'felicitacion': FelicitacionAplicada,
    'baja':         BajaPersonal,
}
VOLVER = {
    'personal': 'personal_detail', 'permiso': 'permiso_detail', 'destino': 'destino_detail',
    'sancion': 'sancion_detail', 'felicitacion': 'felicitacion_detail', 'baja': 'baja_list',
}


def _puede_emitir(user):
    return user.is_authenticated and user.puede_crear()


def _puede_guardar(user, doc):
    return (
        user.is_authenticated
        and user.es_usuario_autorizado()
        and user.personal_id is not None
        and doc.personal_id == user.personal_id
    )


def _puede_firmar(user, doc):
    return (
        user.is_authenticated
        and not user.es_usuario_autorizado()
        and doc.puede_firmar(user)
    )


def _puede_ver(user, doc):
    """Emisores, dueño del documento autorizado o firmante designado."""
    return _puede_emitir(user) or _puede_guardar(user, doc) or _puede_firmar(user, doc)


def _denegar(request):
    messages.error(request, '❌ No tienes permisos para emitir o imprimir documentos oficiales.')
    return redirect('dashboard')


# ══════════════════════════════════════════════════════════════════
#  Preparar (revisar/editar el texto) y emitir
# ══════════════════════════════════════════════════════════════════
@login_required
def preparar(request, origen, pk):
    if not _puede_emitir(request.user):
        return _denegar(request)
    modelo = ORIGENES.get(origen)
    if modelo is None:
        return redirect('dashboard')
    obj = get_object_or_404(modelo, pk=pk)
    personal = tipos.personal_de(origen, obj)

    if origen == 'permiso' and obj.estado != 'aprobado':
        messages.warning(request, '⚠️ Solo se puede emitir el memorándum de un permiso aprobado.')
        return redirect('permiso_detail', pk=obj.pk)

    tipo = tipos.resolver_tipo(origen, obj)
    previos = DocumentoOficial.objects.filter(origen_modelo=origen, origen_id=obj.pk).order_by('-fecha_emision')

    es_modal = request.GET.get('modal') == '1'      # se pide desde el perfil, dentro de una ventana emergente
    inicial, pendientes, firmante_faltante = servicios.preparar_formulario(tipo, obj, personal, request.user)
    opciones = {'pendientes': pendientes, 'firmante_faltante': firmante_faltante,
                'puede_aplicar': _puede_emitir(request.user)}

    if request.method == 'POST':
        form = MemoForm(request.POST, **opciones)
        if form.is_valid():
            try:
                doc = servicios.emitir(tipo=tipo, personal=personal, origen_key=origen, origen_id=obj.pk,
                                       datos=form.cleaned_data, usuario=request.user)
            except ValueError as e:
                form.add_error('numero', str(e))
            else:
                registrar_log(request, 'CREAR', 'reportes',
                              f'Emitió {doc} ({doc.get_tipo_display()}) para {doc.destinatario_texto} — código {doc.codigo}',
                              objeto=doc)
                if (doc.firma_tipo == 'electronica' and _puede_emitir(request.user)
                        and form.cleaned_data.get('aplicar_ahora')):
                    servicios.firmar_documento(doc, request.user)      # quien emite aplica la firma ya cargada
                    registrar_log(request, 'EDITAR', 'reportes',
                                  f"Aplicó la firma electrónica de {doc.contenido['firmante']['nombre']} en {doc} "
                                  '(por encargo del firmante)', objeto=doc)
                if es_modal:
                    return JsonResponse({'ok': True, 'doc': doc.pk, 'numero': doc.numero_formateado,
                                         'vista_url': reverse('documentos:vista', args=[doc.pk])})
                messages.success(request, f'✅ {doc} emitido. Código de verificación: {doc.codigo}')
                return redirect('documentos:detalle', pk=doc.pk)
    else:
        form = MemoForm(initial=inicial, **opciones)

    contexto = {
        'form': form, 'tipo_label': dict(DocumentoOficial.TIPO_CHOICES)[tipo],
        'personal': personal, 'previos': previos, 'es_modal': es_modal,
        'origen': origen, 'obj_pk': obj.pk, 'firma_info': servicios.info_firma(request.user, personal),
        'volver_url': VOLVER[origen], 'volver_pk': None if origen == 'baja' else obj.pk,
    }
    if es_modal:
        # En error de validación se devuelve 400 para que el perfil vuelva a mostrar el formulario con sus avisos
        return render(request, 'documentos/_form_modal.html', contexto, status=400 if form.errors else 200)
    return render(request, 'documentos/preparar.html', contexto)


# ══════════════════════════════════════════════════════════════════
#  Panel dentro del PERFIL del personal (se carga sin salir de la ficha)
# ══════════════════════════════════════════════════════════════════
@login_required
def panel_perfil(request, personal_pk):
    if not _puede_emitir(request.user):
        return HttpResponse(status=403)
    p = get_object_or_404(PersonalPolicial.objects.select_related('grado', 'cargo'), pk=personal_pk)

    docs = list(DocumentoOficial.objects.filter(personal=p).order_by('-fecha_emision'))
    emitidos = {}                                    # (origen, id) -> cantidad de documentos vigentes
    for d in docs:
        if d.es_vigente and d.origen_id:
            emitidos[(d.origen_modelo, d.origen_id)] = emitidos.get((d.origen_modelo, d.origen_id), 0) + 1

    etiquetas = dict(DocumentoOficial.TIPO_CHOICES)
    registros = []

    def agregar(origen, obj, detalle, fecha):
        registros.append({
            'origen': origen, 'pk': obj.pk, 'tipo': etiquetas[tipos.resolver_tipo(origen, obj)],
            'detalle': detalle, 'fecha': fecha, 'ya_emitidos': emitidos.get((origen, obj.pk), 0),
        })

    if p.cargo:
        agregar('personal', p, p.cargo.nombre, None)
    for x in p.permisos.filter(estado='aprobado').order_by('-fecha_inicio'):
        agregar('permiso', x, f'{x.get_tipo_permiso_display()} ({x.fecha_inicio:%d/%m/%Y} al {x.fecha_fin:%d/%m/%Y})', x.fecha_inicio)
    for x in p.destinos.select_related('unidad_destino').order_by('-fecha_inicio'):
        agregar('destino', x, f'{x.get_tipo_destino_display()}: {x.lugar_destino}', x.fecha_inicio)
    for x in p.sanciones_aplicadas.select_related('tipo_sancion').exclude(estado='anulada').order_by('-fecha_sancion'):
        agregar('sancion', x, x.tipo_sancion.nombre, x.fecha_sancion)
    for x in p.felicitaciones_aplicadas.select_related('tipo_felicitacion').order_by('-fecha_felicitacion'):
        agregar('felicitacion', x, x.tipo_felicitacion.nombre, x.fecha_felicitacion)
    baja = BajaPersonal.objects.filter(personal=p).first()
    if baja:
        agregar('baja', baja, baja.get_tipo_baja_display(), baja.fecha_baja)

    es_admin = request.user.es_administrador()
    firma = FirmaFirmante.objects.filter(personal=p).first() if es_admin else None
    return render(request, 'documentos/_panel_lista.html', {
        'persona': p, 'docs': docs, 'registros': registros, 'es_admin': es_admin,
        'firma': firma, 'solo_consulta': request.user.es_administrador()})


@login_required
def vista_documento(request, pk):
    """Vista previa + botones de impresión, para mostrar dentro de la ventana emergente del perfil."""
    doc = get_object_or_404(DocumentoOficial, pk=pk)
    if not _puede_ver(request.user, doc):
        return HttpResponse(status=403)
    return render(request, 'documentos/_vista_modal.html', {
        'doc': doc, 'integro': doc.es_integro(), 'puede_firmar': _puede_firmar(request.user, doc)})


# ══════════════════════════════════════════════════════════════════
#  Lista / detalle / PDF / anular
# ══════════════════════════════════════════════════════════════════
POR_FIRMAR = Q(firma_tipo='electronica', fecha_firma__isnull=True, estado='vigente')


@login_required
def lista(request):
    es_usuario_autorizado = request.user.es_usuario_autorizado()
    solo_firmante = not _puede_emitir(request.user) and not es_usuario_autorizado
    if solo_firmante:
        if not getattr(request.user, 'personal_id', None):
            return _denegar(request)
        qs = DocumentoOficial.objects.select_related('unidad', 'emitido_por').filter(
            POR_FIRMAR, contenido__firmante__personal_id=request.user.personal_id)
    elif es_usuario_autorizado:
        if not request.user.personal_id:
            return _denegar(request)
        qs = DocumentoOficial.objects.select_related('unidad', 'emitido_por').filter(
            personal_id=request.user.personal_id)
    else:
        qs = DocumentoOficial.objects.select_related('unidad', 'emitido_por')
    q = request.GET.get('q', '').strip()
    tipo = request.GET.get('tipo', '')
    estado = request.GET.get('estado', '')
    gestion = request.GET.get('gestion', '')
    if q:
        filtro = Q(codigo__icontains=q.replace(' ', '')) | Q(destinatario_texto__icontains=q)
        if q.isdigit():
            filtro |= Q(numero=int(q))
        qs = qs.filter(filtro)
    if tipo:
        qs = qs.filter(tipo=tipo)
    if estado == 'por_firmar':
        qs = qs.filter(POR_FIRMAR)
    elif estado:
        qs = qs.filter(estado=estado)
    if gestion.isdigit():
        qs = qs.filter(gestion=int(gestion))
    page = Paginator(qs, 25).get_page(request.GET.get('page'))
    es_admin = request.user.es_administrador() and not solo_firmante
    firmas_cargadas = []
    if es_admin:
        firmas_cargadas = (FirmaFirmante.objects.select_related('personal__grado')
                           .prefetch_related('personal__unidades_comandadas')
                           .order_by('personal__apellido_paterno', 'personal__nombres'))
    return render(request, 'documentos/lista.html', {
        'es_admin': es_admin, 'firmas_cargadas': firmas_cargadas,
        'page': page, 'q': q, 'tipo_sel': tipo, 'estado_sel': estado, 'gestion_sel': gestion,
        'tipos': DocumentoOficial.TIPO_CHOICES,
        'estados': list(DocumentoOficial.ESTADO_CHOICES) + [('por_firmar', 'Por firmar')],
        'solo_firmante': solo_firmante,
    })


@login_required
def detalle(request, pk):
    doc = get_object_or_404(DocumentoOficial.objects.select_related('unidad', 'emitido_por', 'anulado_por', 'firmado_por'), pk=pk)
    if not _puede_ver(request.user, doc):
        return _denegar(request)
    return render(request, 'documentos/detalle.html', {
        'doc': doc, 'puede_firmar': _puede_firmar(request.user, doc),
        'url_verificacion': servicios.url_verificacion(request, doc.codigo),
        'integro': doc.es_integro(),
    })


@login_required
@xframe_options_sameorigin
def pdf_documento(request, pk):
    doc = get_object_or_404(DocumentoOficial.objects.select_related('firmado_por'), pk=pk)
    if not _puede_ver(request.user, doc):
        return _denegar(request)
    escudo = Path(settings.BASE_DIR) / 'static' / 'image' / 'reportes' / 'escudo_policia.png'
    vista = bool(request.GET.get('vista'))              # ?vista=1 = previsualización, no cuenta como impresión
    descargar = request.GET.get('descargar') == '1' or request.user.es_usuario_autorizado()

    if not doc.es_integro():
        messages.error(request, '❌ El registro de este documento no coincide con su sello. No se imprime.')
        return redirect('documentos:detalle', pk=doc.pk)
    if doc.firma_pendiente and (descargar or not vista):
        return HttpResponse('Falta la firma electrónica del firmante: aún no se puede imprimir.',
                            status=409, content_type='text/plain; charset=utf-8')

    firma = None
    if doc.firmado_electronicamente:
        firma = {'fecha_texto': timezone.localtime(doc.fecha_firma).strftime('%d/%m/%Y %H:%M'),
                 'sello': doc.sello_firma}
    marca = 'ANULADO' if not doc.es_vigente else ('SIN FIRMAR' if doc.firma_pendiente else None)

    contenido = pdf.generar_pdf(
        doc.contenido, doc.codigo, doc.sello, servicios.url_verificacion(request, doc.codigo),
        formato=settings.DOCUMENTOS_FORMATO, marca=marca, firma=firma,
        firma_imagen=bytes(doc.firma_png) if (firma and doc.firma_png) else None,
        escudo_path=str(escudo) if escudo.exists() else None,
        titulo=f'Memorándum {doc.numero_formateado}',
    )
    if descargar:
        registrar_log(request, 'OTRO', 'reportes', f'Descargó {doc} (código {doc.codigo})', objeto=doc)
    elif not vista:
        DocumentoOficial.objects.filter(pk=doc.pk).update(impresiones=F('impresiones') + 1,
                                                          ultima_impresion=timezone.now())
        registrar_log(request, 'OTRO', 'reportes', f'Imprimió {doc} (código {doc.codigo})', objeto=doc)
    resp = HttpResponse(contenido, content_type='application/pdf')
    disposicion = 'attachment' if descargar else 'inline'
    resp['Content-Disposition'] = (
        f'{disposicion}; filename="memorandum_{doc.gestion}_{doc.numero:03d}.pdf"'
    )
    return resp


# ══════════════════════════════════════════════════════════════════
#  Imagen de la firma (solo administrador)
# ══════════════════════════════════════════════════════════════════
def _solo_admin_json(request):
    return JsonResponse({'ok': False, 'error': 'Solo un administrador puede gestionar firmas.'}, status=403)


@login_required
@require_POST
def subir_firma(request, personal_pk):
    if not request.user.es_administrador():
        return _solo_admin_json(request)
    p = get_object_or_404(PersonalPolicial, pk=personal_pk)
    archivo = request.FILES.get('imagen')
    if not archivo:
        return JsonResponse({'ok': False, 'error': 'Seleccione una imagen.'}, status=400)
    try:
        # Lee como máximo el límite permitido más un byte. Así un archivo grande no
        # se carga completo en memoria antes de que normalizar_firma lo rechace.
        png = firmas.normalizar_firma(archivo.read(firmas.MAX_BYTES + 1))
    except ValueError as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)
    FirmaFirmante.objects.update_or_create(personal=p, defaults={'imagen_png': png, 'subido_por': request.user})
    registrar_log(request, 'EDITAR', 'reportes', f'Cargó la imagen de firma de {p.grado.abreviatura} {p.nombre_completo()}', objeto=p)
    return JsonResponse({'ok': True})


@login_required
@require_POST
def quitar_firma(request, personal_pk):
    if not request.user.es_administrador():
        return _solo_admin_json(request)
    p = get_object_or_404(PersonalPolicial, pk=personal_pk)
    FirmaFirmante.objects.filter(personal=p).delete()
    registrar_log(request, 'ELIMINAR', 'reportes', f'Quitó la imagen de firma de {p.grado.abreviatura} {p.nombre_completo()}', objeto=p)
    return JsonResponse({'ok': True})


@login_required
def ver_firma(request, personal_pk):
    """La imagen solo se muestra a administradores (no hay una URL pública de la firma)."""
    if not request.user.es_administrador():
        return HttpResponse(status=403)
    f = get_object_or_404(FirmaFirmante, personal_id=personal_pk)
    resp = HttpResponse(bytes(f.imagen_png), content_type='image/png')
    resp['Cache-Control'] = 'private, no-store'
    return resp


MAX_FALLOS_FIRMA = 5      # contraseñas erróneas permitidas por usuario cada 10 minutos


@login_required
@require_POST
def firmar(request, pk):
    """Firma electrónica: la aplica el firmante (identificado por su cuenta) confirmando su contraseña."""
    doc = get_object_or_404(DocumentoOficial, pk=pk)
    ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    def responder(ok, mensaje):
        if ajax:
            return JsonResponse({'ok': ok, 'error': None if ok else mensaje,
                                 'vista_url': reverse('documentos:vista', args=[doc.pk])}, status=200 if ok else 400)
        (messages.success if ok else messages.error)(request, mensaje)
        return redirect('documentos:detalle', pk=doc.pk)

    if not _puede_firmar(request.user, doc):
        return responder(False, 'Este documento no está pendiente de su firma.')
    if not doc.es_integro():
        return responder(False, 'El registro del documento no coincide con su sello; no se puede firmar.')
    clave = f'firma_fallos:{request.user.pk}'
    if cache.get(clave, 0) >= MAX_FALLOS_FIRMA:
        return responder(False, 'Demasiados intentos fallidos. Espere unos minutos.')
    if not request.user.check_password(request.POST.get('password', '')):
        cache.set(clave, cache.get(clave, 0) + 1, 10 * 60)
        registrar_log(request, 'ERROR', 'reportes', f'Contraseña incorrecta al firmar {doc}', objeto=doc)
        return responder(False, 'Contraseña incorrecta.')
    cache.delete(clave)
    servicios.firmar_documento(doc, request.user)
    registrar_log(request, 'EDITAR', 'reportes', f'Firmó electrónicamente {doc} (código {doc.codigo})', objeto=doc)
    return responder(True, f'✅ {doc} firmado electrónicamente.')


@login_required
@require_POST
def anular(request, pk):
    if not request.user.es_administrador():
        messages.error(request, '❌ Solo un administrador puede anular documentos.')
        return redirect('documentos:detalle', pk=pk)
    doc = get_object_or_404(DocumentoOficial, pk=pk)
    motivo = request.POST.get('motivo', '').strip()
    if not motivo:
        messages.error(request, '❌ Indique el motivo de la anulación.')
    elif doc.es_vigente:
        doc.estado = 'anulado'
        doc.motivo_anulacion = motivo
        doc.anulado_por = request.user
        doc.fecha_anulacion = timezone.now()
        doc.save(update_fields=['estado', 'motivo_anulacion', 'anulado_por', 'fecha_anulacion'])
        registrar_log(request, 'EDITAR', 'reportes', f'Anuló {doc}: {motivo}', objeto=doc)
        messages.success(request, f'{doc} anulado. Quien escanee su QR verá que ya no es válido.')
    return redirect('documentos:detalle', pk=doc.pk)


# ══════════════════════════════════════════════════════════════════
#  Verificación PÚBLICA (sin inicio de sesión) — destino del código QR
# ══════════════════════════════════════════════════════════════════
MAX_FALLOS = 20          # búsquedas fallidas permitidas por IP...
VENTANA = 10 * 60        # ...cada 10 minutos


@never_cache
def verificar(request, codigo=None):
    codigo = codigo or request.GET.get('codigo', '')
    contexto = {'consultado': bool(codigo.strip()), 'doc': None, 'resultado': None}

    if contexto['consultado']:
        ip = get_ip(request) or 'desconocida'
        clave = f'verif_fallos:{ip}'
        if cache.get(clave, 0) >= MAX_FALLOS:
            contexto['resultado'] = 'bloqueado'
            return render(request, 'documentos/verificar.html', contexto, status=429)

        normal = seguridad.normalizar_codigo(codigo)
        doc = DocumentoOficial.objects.filter(codigo=normal).select_related('unidad').first() if normal else None
        if doc is None:
            cache.set(clave, cache.get(clave, 0) + 1, VENTANA)
            contexto['resultado'] = 'no_existe'
        else:
            contexto['doc'] = doc
            c = doc.contenido
            contexto['datos'] = {
                'destinatario': f"{c['destinatario']['grado']} {c['destinatario']['nombre']}",
                'firmante': c['firmante'], 'fecha': c['fecha_texto'], 'referencia': c['referencia'],
                'parrafos': [p.replace('**', '') for p in c['parrafos']] if c.get('publico_cuerpo') else None,
            }
            if doc.firmado_electronicamente:
                fecha = timezone.localtime(doc.fecha_firma).strftime('%d/%m/%Y %H:%M')
                por_si_mismo = bool(doc.firmado_por and doc.firmado_por.personal_id
                                    and doc.firmado_por.personal_id == c['firmante'].get('personal_id'))
                contexto['datos']['firma'] = (
                    f"Firma electrónica de {c['firmante']['nombre']} aplicada el {fecha}"
                    + ('' if por_si_mismo else ', por la administración del sistema por encargo del firmante'))
            elif doc.firma_pendiente:
                contexto['datos']['firma'] = 'Firma electrónica PENDIENTE: el firmante aún no la aplicó'
            else:
                contexto['datos']['firma'] = 'Firma manuscrita: compruebe que el papel esté firmado'
            if not doc.es_integro():
                contexto['resultado'] = 'alterado'
            elif not doc.es_vigente:
                contexto['resultado'] = 'anulado'
            elif doc.firma_pendiente:
                contexto['resultado'] = 'sin_firma'
            else:
                contexto['resultado'] = 'valido'
    return render(request, 'documentos/verificar.html', contexto)
