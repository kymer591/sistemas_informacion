from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.db import transaction
from catalogos.models import TipoEstado

from core.models import Usuario
from personal.models import PersonalPolicial
from reportes.utils import registrar_log
from .models import RegistroTemporal
from .forms import CrearTemporalForm, CompletarRegistroForm, CambiarPasswordTemporalForm


# ══════════════════════════════════════════════════════════════════
#  ADMINISTRATIVO — Crear usuario temporal (solo CI + nombre)
# ══════════════════════════════════════════════════════════════════

@login_required
def crear_temporal(request):
    if not request.user.puede_crear():
        messages.error(request, ' No tienes permisos para crear personal.')
        return redirect('personal_list')

    if request.method == 'POST':
        form = CrearTemporalForm(request.POST)
        if form.is_valid():
            ci               = form.cleaned_data['ci']
            password         = form.cleaned_data['password']

            with transaction.atomic():
                usuario = Usuario.objects.create(
                    username   = ci,
                    email      = '',
                    rol        = 'temporal',
                    is_active  = True,
                    activo     = True,
                )
                usuario.set_password(password)
                usuario.save()

                RegistroTemporal.objects.create(
                    usuario    = usuario,
                    creado_por = request.user,
                )

                registrar_log(
                    request, 'CREAR', 'personal',
                    f'Creó acceso temporal para CI {ci}',
                    objeto=usuario,
                )

            messages.success(
                request,
                f'Acceso temporal creado. CI: {ci}. '
                f'Contraseña: {password}. Entrégala personalmente a la persona.'
            )
            return redirect('autoregistro:lista_temporales')
    else:
        form = CrearTemporalForm()

    return render(request, 'autoregistro/crear_temporal.html', {'form': form})


# ══════════════════════════════════════════════════════════════════
#  ADMINISTRATIVO — Lista de registros temporales
# ══════════════════════════════════════════════════════════════════

@login_required
def lista_temporales(request):
    if not request.user.puede_crear():
        messages.error(request, ' Acceso denegado.')
        return redirect('dashboard')

    estado = request.GET.get('estado', '')
    qs = RegistroTemporal.objects.select_related(
        'personal__grado', 'personal__unidad', 'usuario', 'creado_por'
    )
    if estado:
        qs = qs.filter(estado=estado)

    pendientes  = RegistroTemporal.objects.filter(estado='pendiente').count()
    completados = RegistroTemporal.objects.filter(estado='completado').count()

    return render(request, 'autoregistro/lista_temporales.html', {
        'registros'  : qs,
        'estado_sel' : estado,
        'pendientes' : pendientes,
        'completados': completados,
    })


@login_required
def cambiar_password_temporal(request, pk):
    if not request.user.puede_crear():
        messages.error(request, 'Acceso denegado.')
        return redirect('dashboard')

    reg = get_object_or_404(RegistroTemporal.objects.select_related('usuario'), pk=pk)
    usuario = reg.usuario
    if usuario.rol != 'temporal' or not usuario.activo or not usuario.is_active:
        messages.error(request, 'Este acceso ya no es temporal o está desactivado.')
        return redirect('autoregistro:lista_temporales')

    form = CambiarPasswordTemporalForm(request.POST or None, user=usuario)
    if request.method == 'POST' and form.is_valid():
        password = form.cleaned_data['password']
        usuario.set_password(password)
        usuario.save(update_fields=['password'])
        registrar_log(
            request, 'EDITAR', 'usuarios',
            f'Restableció la contraseña del acceso temporal CI {usuario.username}',
            objeto=usuario,
        )
        messages.success(
            request,
            f'Contraseña temporal actualizada. CI: {usuario.username}. '
            f'Nueva contraseña: {password}. Guárdala ahora; no podrá consultarse luego.'
        )
        return redirect('autoregistro:lista_temporales')

    return render(request, 'autoregistro/cambiar_password_temporal.html', {
        'form': form,
        'reg': reg,
    })


# ══════════════════════════════════════════════════════════════════
#  ADMINISTRATIVO — Revisar y aprobar registro completado
# ══════════════════════════════════════════════════════════════════

@login_required
def revisar_registro(request, pk):
    if not request.user.puede_editar():
        messages.error(request, ' No tienes permisos.')
        return redirect('dashboard')

    reg      = get_object_or_404(RegistroTemporal, pk=pk)
    personal = reg.personal
    if personal is None:
        messages.error(request, 'Este registro todavía no tiene información para revisar.')
        return redirect('autoregistro:lista_temporales')

    if request.method == 'POST':
        accion = request.POST.get('accion')

        if accion == 'aprobar':
            form = CompletarRegistroForm(request.POST, request.FILES, instance=personal)
            if form.is_valid():
                campos_editados = form.changed_data
                with transaction.atomic():
                    form.save()
                    reg.usuario.rol    = 'usuario_autorizado'
                    reg.usuario.activo = True
                    reg.usuario.save(update_fields=['rol', 'activo'])
                    reg.estado            = 'aprobado'
                    reg.revisado_por      = request.user
                    reg.fecha_aprobacion  = timezone.now()
                    reg.observaciones_rev = request.POST.get('observaciones_rev', '')
                    reg.save()

                    if campos_editados:
                        registrar_log(
                            request, 'EDITAR', 'personal',
                            f'Editó datos de {personal} durante la revisión. '
                            f'Campos modificados: {", ".join(campos_editados)}',
                            objeto=personal,
                        )

                    registrar_log(
                        request, 'EDITAR', 'personal',
                        f'Aprobó registro temporal de {personal}',
                        objeto=reg,
                    )
                messages.success(
                    request,
                    f'Registro de {personal.nombre_completo()} aprobado. '
                    f'Cuenta activada como Usuario Autorizado.'
                )
                return redirect('autoregistro:lista_temporales')

        elif accion == 'rechazar':
            with transaction.atomic():
                reg.estado            = 'rechazado'
                reg.revisado_por      = request.user
                reg.fecha_aprobacion  = timezone.now()
                reg.observaciones_rev = request.POST.get('observaciones_rev', '')
                reg.save()
                reg.usuario.activo = False
                reg.usuario.save(update_fields=['activo'])
                registrar_log(
                    request, 'EDITAR', 'personal',
                    f'Rechazó registro temporal de {personal}',
                    objeto=reg,
                )
            messages.warning(
                request,
                f' Registro de {personal.nombre_completo()} rechazado.'
            )
            return redirect('autoregistro:lista_temporales')

    form = CompletarRegistroForm(instance=personal)
    return render(request, 'autoregistro/revisar_registro.html', {
        'reg'     : reg,
        'personal': personal,
        'form'    : form,
    })


# ══════════════════════════════════════════════════════════════════
#  POLICÍA — Completar su propio registro
# ══════════════════════════════════════════════════════════════════

@login_required
def completar_registro(request):
    if request.user.rol != 'temporal':
        return redirect('dashboard')

    try:
        reg = request.user.registro_temporal
    except Exception:
        messages.error(request, ' No se encontró tu registro. Contacta al administrador.')
        return redirect('login')

    personal = reg.personal
    if personal is None:
        estado_activo = TipoEstado.objects.filter(nombre='Activo').first()
        if estado_activo is None:
            messages.error(request, 'No existe el estado Activo en el catálogo. Contacta al administrador.')
            return redirect('login')
        personal = PersonalPolicial(
            ci=request.user.username,
            codigo_identificacion=request.user.username,
            estado_actual=estado_activo,
        )

    if reg.estado == 'completado':
        return render(request, 'autoregistro/espera_aprobacion.html', {
            'personal': personal,
            'reg'     : reg,
        })

    if request.method == 'POST':
        form = CompletarRegistroForm(request.POST, request.FILES, instance=personal)
        if form.is_valid():
            with transaction.atomic():
                personal = form.save()
                request.user.personal = personal
                request.user.save(update_fields=['personal'])
                reg.personal = personal
                reg.estado = 'completado'
                reg.fecha_completado = timezone.now()
                reg.save(update_fields=['personal', 'estado', 'fecha_completado'])
            messages.success(request, ' Tu información fue enviada. Espera la aprobación.')
            return redirect('autoregistro:completar_registro')
    else:
        form = CompletarRegistroForm(instance=personal)

    return render(request, 'autoregistro/completar_registro.html', {
        'form'    : form,
        'personal': personal,
        'reg'     : reg,
    })

# ══════════════════════════════════════════════════════════════════
#  ADMINISTRATIVO — Habilitar autoregistro para personal YA existente
# ══════════════════════════════════════════════════════════════════

@login_required
@require_POST
def crear_usuario_temporal(request, personal_id):
    if not request.user.puede_crear():
        messages.error(request, 'No tienes permisos para crear usuarios.')
        return redirect('personal_list')

    personal = get_object_or_404(PersonalPolicial, pk=personal_id)

    if hasattr(personal, 'usuario_acceso') and personal.usuario_acceso:
        messages.error(request, f'{personal.nombre_completo()} ya tiene un usuario de acceso.')
        return redirect('personal_detail', pk=personal.pk)

    ci = personal.ci
    password = request.POST.get('password', '').strip()
    if len(password) < 12:
        messages.error(request, 'La contrasena temporal debe tener al menos 12 caracteres.')
        return redirect('personal_detail', pk=personal.pk)

    with transaction.atomic():
        usuario = Usuario.objects.create(
            username   = ci,
            first_name = personal.nombres,
            last_name  = f"{personal.apellido_paterno} {personal.apellido_materno}".strip(),
            email      = '',
            rol        = 'temporal',
            personal   = personal,
            is_active  = True,
            activo     = True,
        )
        usuario.set_password(password)
        usuario.save()

        RegistroTemporal.objects.create(
            personal   = personal,
            usuario    = usuario,
            creado_por = request.user,
        )

        registrar_log(
            request, 'CREAR', 'personal',
            f'Habilitó autoregistro para {personal} — usuario: {ci}',
            objeto=personal,
        )

    messages.success(
        request,
        f'Usuario temporal creado. Usuario: {ci} — Contraseña: {password}. '
        f'Entrégasela al policía.'
    )
    return redirect('personal_detail', pk=personal.pk)
