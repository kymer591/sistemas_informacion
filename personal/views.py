import io
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_GET
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from django.contrib.auth.mixins import LoginRequiredMixin

from django.urls import reverse, reverse_lazy
from django.views.generic import ListView, CreateView, UpdateView, DeleteView, DetailView
from django.utils import timezone
from django.db.models import BooleanField, Case, Count, Exists, Max, OuterRef, Prefetch, Q, Value, When
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from .models import PersonalPolicial, PermisoLicencia, SancionAplicada, FelicitacionAplicada, KardexDigital, DestinoPolicial, BajaPersonal, Fallecimiento

from .models import (
    PersonalPolicial,
    PermisoLicencia,
    SancionAplicada,
    FelicitacionAplicada,
    KardexDigital,
    ProfesionPersonal,
)
from .forms import (
    AsignarPersonalUnidadForm,
    DestinoPolicialForm,
    PersonalPolicialForm,
    ProfesionPersonalFormSet,
    UnidadTemporalForm,
)
from catalogos.models import TipoFelicitacion
from catalogos.models import Unidad

from core.mixins import (
    AdminRequiredMixin,
    OficialAdministrativoRequiredMixin,
    UsuarioAutorizadoRequiredMixin,
    PuedeCrearMixin,
    PuedeEditarMixin,
    PuedeEliminarMixin,
    PuedeAprobarPermisosMixin,
    PuedeGestionarSancionesMixin
)

from reportes.utils import BitacoraMixin, registrar_log


def _destino_vigente_por_personal():
    return DestinoPolicial.objects.filter(
        personal_id=OuterRef('pk'),
        activo=True,
    ).filter(
        Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=timezone.localdate())
    )


class AutocompletePersonalMixin:
    """Evita cargar todos los registros de personal en los select de formularios."""

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        field = form.fields.get('personal')
        if field:
            valor = (form.data.get(form.add_prefix('personal')) if form.is_bound
                     else form.initial.get('personal'))
            if hasattr(valor, 'pk'):
                valor = valor.pk
            if not valor:
                valor = getattr(form.instance, 'personal_id', None)
            queryset = PersonalPolicial.objects.select_related('grado', 'unidad')
            field.queryset = queryset.filter(pk=valor) if str(valor or '').isdigit() else queryset.none()
            field.widget.attrs.update({
                'data-personal-autocomplete': reverse('buscar_personal'),
                'class': 'form-select',
            })
        return form


def _puede_consultar_personal(user, personal_id):
    return user.puede_editar() or (
        user.puede_consultar() and user.personal_id == personal_id
    )


@login_required
@require_GET
def buscar_personal(request):
    """Búsqueda acotada para campos de personal; solo accesible a quienes pueden registrar."""
    if not request.user.puede_crear():
        return JsonResponse({'results': []}, status=403)

    consulta = request.GET.get('q', '').strip()[:100]
    tipo = request.GET.get('tipo', '')
    if len(consulta) < 2:
        return JsonResponse({'results': []})

    personas = PersonalPolicial.objects.select_related('grado', 'unidad', 'cargo')
    if tipo == 'firmante':
        personas = (personas.filter(Q(firma_imagen__isnull=False) | Q(unidades_comandadas__isnull=False))
                    .prefetch_related('firma_imagen', 'unidades_comandadas'))
    elif tipo == 'sin_firma':
        if not request.user.es_administrador():
            return JsonResponse({'results': []}, status=403)
        personas = personas.filter(firma_imagen__isnull=True)

    # Cada palabra puede coincidir con cualquiera de los componentes del nombre o con CI/código.
    for palabra in consulta.split():
        personas = personas.filter(
            Q(nombres__icontains=palabra) |
            Q(apellido_paterno__icontains=palabra) |
            Q(apellido_materno__icontains=palabra) |
            Q(ci__icontains=palabra) |
            Q(codigo_identificacion__icontains=palabra)
        )

    resultados = []
    for persona in personas.order_by('apellido_paterno', 'apellido_materno', 'nombres').distinct()[:20]:
        unidades = list(persona.unidades_comandadas.all()) if tipo == 'firmante' else []
        cargo = (f'COMANDANTE DE LA {unidades[0].nombre.upper()}' if unidades
                 else (persona.cargo.nombre.upper() if persona.cargo else ''))
        resultados.append({
            'id': persona.pk,
            'texto': f'{persona.grado.abreviatura} {persona.nombre_completo()}'.strip(),
            'detalle': f'CI: {persona.ci} · {persona.unidad.nombre}',
            'cargo': cargo,
            'firma': bool(tipo == 'firmante' and hasattr(persona, 'firma_imagen')),
        })
    return JsonResponse({'results': resultados})


@login_required
def descargar_respaldo_profesiones(request, pk, profesion_id):
    if not _puede_consultar_personal(request.user, pk):
        raise PermissionDenied
    profesion = get_object_or_404(
        ProfesionPersonal,
        pk=profesion_id,
        personal_id=pk,
    )
    if not profesion.respaldo_documento:
        raise Http404('No hay un documento de respaldo registrado.')
    try:
        documento = profesion.respaldo_documento.open('rb')
    except FileNotFoundError as error:
        raise Http404('El documento de respaldo no está disponible.') from error
    return FileResponse(
        documento,
        as_attachment=True,
        filename='respaldo_profesion.pdf',
        content_type='application/pdf',
    )


# ==========================================
# VISTAS PARA PERSONAL
# ==========================================

class ProfesionesPersonalMixin:
    def get_profesiones_formset(self, instance):
        kwargs = {'instance': instance}
        if self.request.method == 'POST':
            kwargs.update(data=self.request.POST, files=self.request.FILES)
        return ProfesionPersonalFormSet(**kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        form = kwargs.get('form', context.get('form'))
        instance = form.instance if form else (self.object or PersonalPolicial())
        context['profesiones_formset'] = self.get_profesiones_formset(instance)
        return context

    def form_valid(self, form):
        formset = self.get_profesiones_formset(form.instance)
        if not formset.is_valid():
            return self.form_invalid(form)

        with transaction.atomic():
            response = super().form_valid(form)
            formset.instance = self.object
            formset.save()
            self.object.otra_profesion = (
                self.object.profesiones.values_list('nombre', flat=True).first() or None
            )
            self.object.save(update_fields=['otra_profesion'])
        return response


class PersonalListView(OficialAdministrativoRequiredMixin, ListView):
    model = PersonalPolicial
    template_name = 'personal/personal_list.html'
    context_object_name = 'personal'
    paginate_by = 20

    def get_queryset(self):
        queryset = PersonalPolicial.objects.select_related(
            'grado', 'unidad', 'estado_actual'
        )

        buscar = self.request.GET.get('buscar', '').strip()
        if buscar:
            queryset = queryset.filter(
                Q(nombres__icontains=buscar)          |
                Q(apellido_paterno__icontains=buscar) |
                Q(apellido_materno__icontains=buscar) |
                Q(ci__icontains=buscar)               |
                Q(codigo_identificacion__icontains=buscar)
            )

        grado_id = self.request.GET.get('grado', '')
        if grado_id:
            queryset = queryset.filter(grado_id=grado_id)

        unidad_id = self.request.GET.get('unidad', '')
        if unidad_id:
            queryset = queryset.filter(unidad_id=unidad_id)

        estado_id = self.request.GET.get('estado', '')
        if estado_id:
            queryset = queryset.filter(estado_actual_id=estado_id)

        genero = self.request.GET.get('genero', '')
        if genero:
            queryset = queryset.filter(genero=genero)

        activo = self.request.GET.get('activo', '')
        if activo == '1':
            queryset = queryset.filter(activo=True)
        elif activo == '0':
            queryset = queryset.filter(activo=False)

        return queryset.order_by('grado__orden', 'apellido_paterno', 'nombres')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['buscar']     = self.request.GET.get('buscar', '')
        context['grado_sel']  = self.request.GET.get('grado', '')
        context['unidad_sel'] = self.request.GET.get('unidad', '')
        context['estado_sel'] = self.request.GET.get('estado', '')
        context['genero_sel'] = self.request.GET.get('genero', '')
        context['activo_sel'] = self.request.GET.get('activo', '')

        from catalogos.models import Grado, Unidad, TipoEstado
        context['grados']         = Grado.objects.filter(activo=True).order_by('orden')
        context['unidades']       = Unidad.objects.filter(activa=True).order_by('nombre')
        context['estados']        = TipoEstado.objects.all()
        context['total_general']  = PersonalPolicial.objects.count()
        return context


class PersonalCreateView(ProfesionesPersonalMixin, BitacoraMixin, PuedeCrearMixin, CreateView):
    bitacora_modulo = 'personal'
    model = PersonalPolicial
    template_name = 'personal/personal_form.html'
    form_class = PersonalPolicialForm
    success_url = reverse_lazy('personal_list')


class PersonalUpdateView(ProfesionesPersonalMixin, BitacoraMixin, PuedeEditarMixin, UpdateView):
    bitacora_modulo = 'personal'
    model = PersonalPolicial
    context_object_name = 'persona'
    template_name = 'personal/personal_form.html'
    form_class = PersonalPolicialForm
    success_url = reverse_lazy('personal_list')


class PersonalDetailView(OficialAdministrativoRequiredMixin, DetailView):
    model = PersonalPolicial
    template_name = 'personal/personal_detail.html'
    context_object_name = 'persona'

    def get_queryset(self):
        kardex = KardexDigital.objects.all()
        if not self.request.user.puede_gestionar_sanciones():
            kardex = kardex.exclude(tipo_registro='sancion')
        queryset = PersonalPolicial.objects.select_related(
            'grado', 'cargo', 'unidad', 'estado_actual'
        ).prefetch_related(
            'profesiones',
            'destinos__unidad_destino',
            Prefetch('kardex', queryset=kardex),
            'felicitaciones_aplicadas__tipo_felicitacion',
        )
        if self.request.user.puede_aprobar_permisos():
            queryset = queryset.prefetch_related('permisos')
        if self.request.user.puede_gestionar_sanciones():
            queryset = queryset.prefetch_related('sanciones_aplicadas__tipo_sancion')
        return queryset


class PersonalDeleteView(BitacoraMixin, PuedeEliminarMixin, DeleteView):
    bitacora_modulo = 'personal'
    model = PersonalPolicial
    template_name = 'personal/personal_confirm_delete.html'
    success_url = reverse_lazy('personal_list')


# ==========================================
# VISTAS PARA KARDEX
# ==========================================

class KardexPersonalListView(UsuarioAutorizadoRequiredMixin, ListView):
    model = KardexDigital
    template_name = 'personal/kardex_list.html'
    context_object_name = 'registros'

    def get_queryset(self):
        personal_id = self.kwargs['personal_id']
        if not _puede_consultar_personal(self.request.user, personal_id):
            raise PermissionDenied
        queryset = KardexDigital.objects.filter(personal_id=personal_id)
        if not self.request.user.puede_gestionar_sanciones():
            queryset = queryset.exclude(tipo_registro='sancion')
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['persona'] = PersonalPolicial.objects.get(pk=self.kwargs['personal_id'])
        return context


class KardexCreateView(BitacoraMixin, PuedeCrearMixin, CreateView):
    bitacora_modulo = 'kardex'
    model = KardexDigital
    template_name = 'personal/kardex_form.html'
    fields = [
        'tipo_registro',
        'fecha_registro',
        'descripcion',
        'documento_referencia',
        'observaciones',
        'grado_anterior', 'grado_nuevo',
        'unidad_anterior', 'unidad_nueva',
        'estado_anterior', 'estado_nuevo',
    ]

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields['grado_anterior'].required  = False
        form.fields['grado_nuevo'].required     = False
        form.fields['unidad_anterior'].required = False
        form.fields['unidad_nueva'].required    = False
        form.fields['estado_anterior'].required = False
        form.fields['estado_nuevo'].required    = False

        personal = PersonalPolicial.objects.get(pk=self.kwargs['personal_id'])
        form.fields['grado_anterior'].initial  = personal.grado
        form.fields['unidad_anterior'].initial = personal.unidad
        form.fields['estado_anterior'].initial = personal.estado_actual
        return form

    def form_valid(self, form):
        personal_id = self.kwargs['personal_id']
        form.instance.personal_id    = personal_id
        form.instance.registrado_por = self.request.user
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy('kardex_list', kwargs={'personal_id': self.kwargs['personal_id']})

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['persona'] = PersonalPolicial.objects.get(pk=self.kwargs['personal_id'])
        return context


# ==========================================
# VISTAS PARA PERMISOS
# ==========================================

class PermisoListView(PuedeAprobarPermisosMixin, ListView):
    model = PermisoLicencia
    template_name = 'personal/permiso_list.html'
    context_object_name = 'permisos'
    ordering = ['-fecha_solicitud']


class PermisoCreateView(BitacoraMixin, PuedeCrearMixin, AutocompletePersonalMixin, CreateView):
    bitacora_modulo = 'permisos'
    model = PermisoLicencia
    template_name = 'personal/permiso_form.html'
    fields = [
        'personal', 'tipo_permiso', 'fecha_inicio', 'fecha_fin',
        'motivo', 'documento_adjunto', 'numero_oficio'
    ]
    success_url = reverse_lazy('permiso_list')

    def form_valid(self, form):
        form.instance.solicitado_por = self.request.user
        return super().form_valid(form)


class PermisoUpdateView(BitacoraMixin, PuedeEditarMixin, AutocompletePersonalMixin, UpdateView):
    bitacora_modulo = 'permisos'
    model = PermisoLicencia
    template_name = 'personal/permiso_form.html'
    fields = [
        'personal', 'tipo_permiso', 'fecha_inicio', 'fecha_fin',
        'motivo', 'documento_adjunto', 'numero_oficio'
    ]
    success_url = reverse_lazy('permiso_list')


class PermisoAprobarView(PuedeAprobarPermisosMixin, UpdateView):
    model = PermisoLicencia
    template_name = 'personal/permiso_aprobar.html'
    fields = ['estado', 'observaciones_aprobacion']

    def form_valid(self, form):
        if form.cleaned_data['estado'] == 'aprobado':
            form.instance.aprobado_por      = self.request.user
            form.instance.fecha_aprobacion  = timezone.now()

        # Log manual porque la acción es "aprobar", no un CRUD estándar
        registrar_log(
            self.request, 'EDITAR', 'permisos',
            f'Cambió estado de permiso a "{form.cleaned_data["estado"]}" '
            f'— {form.instance.personal}',
            objeto=form.instance,
        )
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy('permiso_list')


class PermisoDetailView(PuedeAprobarPermisosMixin, DetailView):
    model = PermisoLicencia
    template_name = 'personal/permiso_detail.html'
    context_object_name = 'permiso'


# ==========================================
# VISTAS PARA SANCIONES
# ==========================================

class SancionListView(PuedeGestionarSancionesMixin, ListView):
    model = SancionAplicada
    template_name = 'personal/sancion_list.html'
    context_object_name = 'sanciones'
    ordering = ['-fecha_sancion']


class SancionCreateView(BitacoraMixin, PuedeGestionarSancionesMixin, AutocompletePersonalMixin, CreateView):
    bitacora_modulo = 'sanciones'
    model = SancionAplicada
    template_name = 'personal/sancion_form.html'
    fields = [
        'personal', 'tipo_sancion', 'fecha_sancion', 'fecha_inicio', 'fecha_fin',
        'motivo', 'estado', 'observaciones', 'documento_referencia'
    ]
    success_url = reverse_lazy('sancion_list')

    def form_valid(self, form):
        form.instance.registrado_por = self.request.user
        return super().form_valid(form)


class SancionUpdateView(BitacoraMixin, PuedeGestionarSancionesMixin, AutocompletePersonalMixin, UpdateView):
    bitacora_modulo = 'sanciones'
    model = SancionAplicada
    template_name = 'personal/sancion_form.html'
    fields = [
        'personal', 'tipo_sancion', 'fecha_sancion', 'fecha_inicio', 'fecha_fin',
        'motivo', 'estado', 'observaciones', 'documento_referencia'
    ]
    success_url = reverse_lazy('sancion_list')


class SancionDetailView(PuedeGestionarSancionesMixin, DetailView):
    model = SancionAplicada
    template_name = 'personal/sancion_detail.html'
    context_object_name = 'sancion'


# ==========================================
# VISTAS PARA FELICITACIONES
# ==========================================

class FelicitacionListView(OficialAdministrativoRequiredMixin, ListView):
    model = FelicitacionAplicada
    template_name = 'personal/felicitacion_list.html'
    context_object_name = 'felicitaciones'
    ordering = ['-fecha_felicitacion']

    def get_queryset(self):
        queryset = super().get_queryset()
        tipo_id = self.request.GET.get('tipo')
        if tipo_id:
            queryset = queryset.filter(tipo_felicitacion_id=tipo_id)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['tipos_felicitacion'] = TipoFelicitacion.objects.all()
        return context


class FelicitacionCreateView(BitacoraMixin, PuedeCrearMixin, AutocompletePersonalMixin, CreateView):
    bitacora_modulo = 'felicitaciones'
    model = FelicitacionAplicada
    template_name = 'personal/felicitacion_form.html'
    fields = [
        'personal', 'tipo_felicitacion', 'fecha_felicitacion',
        'motivo', 'documento_referencia', 'observaciones'
    ]
    success_url = reverse_lazy('felicitacion_list')

    def form_valid(self, form):
        form.instance.registrado_por = self.request.user
        return super().form_valid(form)


class FelicitacionUpdateView(BitacoraMixin, PuedeEditarMixin, AutocompletePersonalMixin, UpdateView):
    bitacora_modulo = 'felicitaciones'
    model = FelicitacionAplicada
    template_name = 'personal/felicitacion_form.html'
    fields = [
        'personal', 'tipo_felicitacion', 'fecha_felicitacion',
        'motivo', 'documento_referencia', 'observaciones'
    ]
    success_url = reverse_lazy('felicitacion_list')


class FelicitacionDetailView(OficialAdministrativoRequiredMixin, DetailView):
    model = FelicitacionAplicada
    template_name = 'personal/felicitacion_detail.html'
    context_object_name = 'felicitacion'


# ==========================================
# VISTAS PARA DESTINOS
# ==========================================

class DestinoListView(OficialAdministrativoRequiredMixin, ListView):
    model = Unidad
    template_name = 'personal/destino_list.html'
    context_object_name = 'unidades'
    paginate_by = 20

    def get_queryset(self):
        queryset = Unidad.objects.all().annotate(
            personal_activo_count=Count(
                'destinos_asignados__personal',
                filter=(
                    Q(destinos_asignados__activo=True)
                    & (
                        Q(destinos_asignados__fecha_fin__isnull=True)
                        | Q(destinos_asignados__fecha_fin__gte=timezone.localdate())
                    )
                ),
                distinct=True,
            ),
            destinos_abiertos=Count(
                'destinos_asignados',
                filter=Q(destinos_asignados__activo=True, destinos_asignados__fecha_fin__isnull=True),
                distinct=True,
            ),
            fecha_fin_resumen=Max('destinos_asignados__fecha_fin'),
            vigencia_query=Case(
                When(es_temporal=True, fecha_fin__lt=timezone.localdate(), then=Value(False)),
                When(activa=True, then=Value(True)),
                default=Value(False),
                output_field=BooleanField(),
            ),
        ).distinct()
        estado = self.request.GET.get('estado', '')
        if estado == 'activo':
            queryset = queryset.filter(vigencia_query=True)
        elif estado == 'inactivo':
            queryset = queryset.filter(vigencia_query=False)

        buscar = self.request.GET.get('buscar', '')
        if buscar:
            queryset = queryset.filter(
                Q(nombre__icontains=buscar) |
                Q(codigo__icontains=buscar) |
                Q(tipo_temporal__icontains=buscar) |
                Q(ciudad__icontains=buscar) |
                Q(destinos_asignados__lugar_destino__icontains=buscar)
            )
        return queryset.order_by('nombre', 'codigo')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['buscar']        = self.request.GET.get('buscar', '')
        context['estado']        = self.request.GET.get('estado', '')
        context['total_activos'] = Unidad.objects.filter(
            activa=True,
        ).exclude(
            es_temporal=True, fecha_fin__lt=timezone.localdate(),
        ).count()
        personal_sin_destino_vigente = (
            PersonalPolicial.objects.filter(activo=True)
            .annotate(tiene_destino_vigente=Exists(_destino_vigente_por_personal()))
            .filter(tiene_destino_vigente=False)
            .values('unidad_id')
            .annotate(total=Count('pk'))
        )
        asignaciones_directas = {
            fila['unidad_id']: fila['total']
            for fila in personal_sin_destino_vigente
        }
        for unidad in context['unidades']:
            unidad.personal_activo_count += asignaciones_directas.get(unidad.pk, 0)

        destinos_lugar = DestinoPolicial.objects.filter(
            unidad_destino__isnull=True,
            tipo_destino__in={
                'comision', 'destacamento', 'capacitacion',
                'comision_estudios', 'delegacion', 'temporal',
            },
        )
        if context['buscar']:
            destinos_lugar = destinos_lugar.filter(lugar_destino__icontains=context['buscar'])
        lugares = destinos_lugar.values('lugar_destino').annotate(
            personal_activo_count=Count(
                'personal',
                filter=(
                    Q(activo=True)
                    & (Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=timezone.localdate()))
                ),
                distinct=True,
            ),
            destinos_abiertos=Count(
                'pk',
                filter=Q(activo=True, fecha_fin__isnull=True),
                distinct=True,
            ),
            fecha_fin_resumen=Max('fecha_fin'),
        )
        if context['estado'] == 'activo':
            lugares = lugares.filter(personal_activo_count__gt=0)
        elif context['estado'] == 'inactivo':
            lugares = lugares.filter(personal_activo_count=0)
        context['destinos_lugar'] = lugares.order_by('lugar_destino')
        return context


class DestinoUnidadPersonalListView(OficialAdministrativoRequiredMixin, ListView):
    model = DestinoPolicial
    template_name = 'personal/destino_unidad_personal_list.html'
    context_object_name = 'destinos'
    paginate_by = 30

    def post(self, request, *args, **kwargs):
        if not request.user.puede_crear():
            messages.error(request, 'No tienes permisos para asignar personal.')
            return redirect('destino_unidad_personal_list', unidad_id=kwargs['unidad_id'])
        self.object_list = self.get_queryset()
        self.unidad = get_object_or_404(Unidad, pk=kwargs['unidad_id'])
        form = self.get_form()
        if form.is_valid():
            persona = form.cleaned_data['personal']
            DestinoPolicial.objects.filter(personal=persona, activo=True).update(activo=False)
            destino = form.save(commit=False)
            destino.registrado_por = request.user
            destino.activo = True
            destino.save()
            messages.success(request, f'{persona.nombre_completo()} fue asignado/a a {self.unidad.nombre}.')
            return redirect('destino_unidad_personal_list', unidad_id=self.unidad.pk)
        context = self.get_context_data(form=form)
        return self.render_to_response(context)

    def get_form(self):
        unidad = getattr(self, 'unidad', None) or get_object_or_404(Unidad, pk=self.kwargs['unidad_id'])
        form = AsignarPersonalUnidadForm(self.request.POST or None, unidad=unidad)
        form.fields['personal'].widget.attrs.update({
            'data-personal-autocomplete': reverse('buscar_personal'),
            'class': 'form-select',
        })
        return form

    def get_queryset(self):
        self.unidad = get_object_or_404(Unidad, pk=self.kwargs['unidad_id'])
        destinos = list(DestinoPolicial.objects.filter(
            unidad_destino_id=self.kwargs['unidad_id'],
            activo=True,
        ).filter(
            Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=timezone.localdate())
        ).select_related('personal', 'personal__grado', 'personal__unidad', 'unidad_destino').order_by(
            'personal__apellido_paterno', 'personal__apellido_materno', 'personal__nombres'
        ))

        personal_sin_destino_vigente = (
            PersonalPolicial.objects.filter(unidad_id=self.unidad.pk, activo=True)
            .annotate(tiene_destino_vigente=Exists(_destino_vigente_por_personal()))
            .filter(tiene_destino_vigente=False)
            .select_related('grado', 'unidad')
        )
        destinos.extend(
            DestinoPolicial(
                personal=persona,
                tipo_destino='asignacion',
                unidad_destino=self.unidad,
                lugar_destino=self.unidad.nombre,
                fecha_inicio=persona.fecha_ingreso,
                fecha_fin=None,
                activo=True,
                descripcion='Asignación según la unidad actual registrada para el personal.',
            )
            for persona in personal_sin_destino_vigente
        )
        return sorted(
            destinos,
            key=lambda destino: (
                destino.personal.apellido_paterno.casefold(),
                (destino.personal.apellido_materno or '').casefold(),
                destino.personal.nombres.casefold(),
            ),
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['unidad'] = get_object_or_404(Unidad, pk=self.kwargs['unidad_id'])
        context.setdefault('form', self.get_form())
        context['puede_crear'] = self.request.user.puede_crear()
        return context


class DestinoLugarPersonalListView(OficialAdministrativoRequiredMixin, ListView):
    model = DestinoPolicial
    template_name = 'personal/destino_unidad_personal_list.html'
    context_object_name = 'destinos'
    paginate_by = 30

    def get_queryset(self):
        self.lugar_destino = self.request.GET.get('lugar', '').strip()
        return DestinoPolicial.objects.filter(
            unidad_destino__isnull=True,
            lugar_destino=self.lugar_destino,
            activo=True,
        ).filter(
            Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=timezone.localdate())
        ).select_related('personal', 'personal__grado', 'personal__unidad').order_by(
            'personal__apellido_paterno', 'personal__apellido_materno', 'personal__nombres'
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['lugar_destino'] = getattr(self, 'lugar_destino', self.request.GET.get('lugar', ''))
        return context


class UnidadTemporalCreateView(BitacoraMixin, PuedeCrearMixin, CreateView):
    bitacora_modulo = 'destinos'
    model = Unidad
    form_class = UnidadTemporalForm
    template_name = 'personal/destino_temporal_form.html'
    success_url = reverse_lazy('destino_list')


class DestinoPersonalListView(UsuarioAutorizadoRequiredMixin, ListView):
    model = DestinoPolicial
    template_name = 'personal/destino_personal_list.html'
    context_object_name = 'destinos'

    def get_queryset(self):
        personal_id = self.kwargs['personal_id']
        if not _puede_consultar_personal(self.request.user, personal_id):
            raise PermissionDenied
        return DestinoPolicial.objects.filter(
            personal_id=personal_id
        ).select_related('unidad_destino')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['persona'] = get_object_or_404(PersonalPolicial, pk=self.kwargs['personal_id'])
        return context


class DestinoCreateView(BitacoraMixin, PuedeCrearMixin, AutocompletePersonalMixin, CreateView):
    bitacora_modulo = 'destinos'
    model = DestinoPolicial
    template_name = 'personal/destino_form.html'
    form_class = DestinoPolicialForm

    def get_initial(self):
        initial = super().get_initial()
        personal_id = self.kwargs.get('personal_id') or self.request.GET.get('personal')
        if personal_id:
            initial['personal'] = personal_id
        return initial

    def form_valid(self, form):
        form.instance.registrado_por = self.request.user
        if form.instance.activo:
            DestinoPolicial.objects.filter(
                personal=form.instance.personal,
                activo=True
            ).update(activo=False)
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy('destino_personal_list',
                            kwargs={'personal_id': self.object.personal_id})

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        personal_id = self.kwargs.get('personal_id') or self.request.GET.get('personal')
        if personal_id:
            context['persona'] = get_object_or_404(PersonalPolicial, pk=personal_id)
        return context


class DestinoUpdateView(BitacoraMixin, PuedeEditarMixin, AutocompletePersonalMixin, UpdateView):
    bitacora_modulo = 'destinos'
    model = DestinoPolicial
    template_name = 'personal/destino_form.html'
    form_class = DestinoPolicialForm

    def get_success_url(self):
        return reverse_lazy('destino_personal_list',
                            kwargs={'personal_id': self.object.personal_id})

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['persona'] = self.object.personal
        return context


class DestinoDetailView(UsuarioAutorizadoRequiredMixin, DetailView):
    model = DestinoPolicial
    template_name = 'personal/destino_detail.html'
    context_object_name = 'destino'

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.request.user.puede_editar():
            return queryset
        if not self.request.user.puede_consultar():
            return queryset.none()
        return queryset.filter(personal_id=self.request.user.personal_id)


class DestinoDeleteView(BitacoraMixin, PuedeEliminarMixin, DeleteView):
    bitacora_modulo = 'destinos'
    model = DestinoPolicial
    template_name = 'personal/destino_confirm_delete.html'

    def get_success_url(self):
        return reverse_lazy('destino_personal_list',
                            kwargs={'personal_id': self.object.personal_id})


# ==========================================
# REPORTE EXCEL
# ==========================================

def _build_workbook(queryset):
    HEADERS = [
        "GRADO", "APELLIDO PATERNO", "APELLIDO MATERNO",
        "1ER. NOMBRE", "2DO. NOMBRE", "C. I.", "EXP.", "SEXO",
        "DIRECCIÓN DEL DOMICILIO", "CARGO ACTUAL",
        "UNIDAD DE DESTINO ACTUAL", "FECHA DESTINO ACTUAL",
        "DESTINO ANTERIOR", "NÚMERO DE CELULAR",
        "CORREO ELECTRÓNICO", "OTRA PROFESIÓN (LIC./TÉC.)",
    ]
    COL_WIDTHS = [14, 18, 18, 14, 14, 12, 6, 6, 28, 22, 22, 16, 22, 16, 26, 24]

    h_font   = Font(name='Arial', bold=True, color='FFFFFF', size=10)
    h_fill   = PatternFill('solid', start_color='1F3864')
    h_align  = Alignment(horizontal='center', vertical='center', wrap_text=True)
    c_font   = Font(name='Arial', size=9)
    c_align  = Alignment(vertical='center', wrap_text=True)
    side     = Side(style='thin', color='AAAAAA')
    border   = Border(left=side, right=side, top=side, bottom=side)
    alt_fill = PatternFill('solid', start_color='EAF0FB')

    wb = Workbook()
    ws = wb.active
    ws.title = "Personal"

    ws.merge_cells(f'A1:{get_column_letter(len(HEADERS))}1')
    ws['A1'] = 'UTEPPI — REPORTE DE PERSONAL POLICIAL'
    ws['A1'].font      = Font(name='Arial', bold=True, size=13, color='1F3864')
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 28

    ws.append([''] * len(HEADERS))
    ws.row_dimensions[2].height = 6

    for col, header in enumerate(HEADERS, 1):
        cell           = ws.cell(row=3, column=col, value=header)
        cell.font      = h_font
        cell.fill      = h_fill
        cell.alignment = h_align
        cell.border    = border
    ws.row_dimensions[3].height = 36

    for row_idx, p in enumerate(queryset, start=4):
        destino_activo   = p.destinos.filter(activo=True).first()
        destino_anterior = p.destinos.filter(activo=False).order_by('-fecha_inicio').first()

        partes         = (p.nombres or '').split(' ', 1)
        primer_nombre  = partes[0] if partes else ''
        segundo_nombre = partes[1] if len(partes) > 1 else ''

        row_data = [
            p.grado.abreviatura,
            p.apellido_paterno,
            p.apellido_materno,
            primer_nombre,
            segundo_nombre,
            p.ci,
            p.expedido,
            p.get_genero_display(),
            p.direccion_domicilio or '',
            p.cargo.nombre if p.cargo else '',
            (destino_activo.unidad_destino.nombre
                if destino_activo and destino_activo.unidad_destino
                else (destino_activo.lugar_destino if destino_activo else '')),
            str(destino_activo.fecha_inicio) if destino_activo else '',
            (f"{destino_anterior.lugar_destino} "
             f"({destino_anterior.fecha_inicio} - "
             f"{destino_anterior.fecha_fin or 'actualidad'})")
                if destino_anterior else '',
            p.telefono_personal or '',
            p.correo_institucional or '',
            p.profesiones_texto,
        ]

        fill = alt_fill if row_idx % 2 == 0 else None
        for col, value in enumerate(row_data, 1):
            cell           = ws.cell(row=row_idx, column=col, value=value)
            cell.font      = c_font
            cell.alignment = c_align
            cell.border    = border
            if fill:
                cell.fill = fill
        ws.row_dimensions[row_idx].height = 18

    for i, width in enumerate(COL_WIDTHS, 1):
        ws.column_dimensions[get_column_letter(i)].width = width

    ws.freeze_panes = 'A4'
    ws.auto_filter.ref = f"A3:{get_column_letter(len(HEADERS))}3"
    return wb


class ReportePersonalView(OficialAdministrativoRequiredMixin, ListView):
    model               = PersonalPolicial
    template_name       = 'personal/reporte_personal.html'
    context_object_name = 'personal'
    paginate_by         = 50

    def get_queryset(self):
        return self._queryset_filtrado()

    def _queryset_filtrado(self):
        return _filtrar_reporte_personal(self.request.GET).select_related(
            'grado', 'unidad', 'estado_actual'
        ).prefetch_related('destinos__unidad_destino', 'profesiones').order_by(
            'grado__orden', 'apellido_paterno', 'nombres'
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from catalogos.models import Grado, TipoEstado, Unidad
        context.update({
            'grados'         : Grado.objects.filter(activo=True).order_by('orden'),
            'unidades'       : Unidad.objects.filter(activa=True).order_by('nombre'),
            'estados'        : TipoEstado.objects.all().order_by('nombre'),
            'buscar'         : self.request.GET.get('buscar', ''),
            'grado_sel'      : self.request.GET.get('grado', ''),
            'unidad_sel'     : self.request.GET.get('unidad', ''),
            'estado_sel'     : self.request.GET.get('estado', ''),
            'genero_sel'     : self.request.GET.get('genero', ''),
            'total_filtrado' : self._queryset_filtrado().count(),
            'query_string'   : self.request.GET.urlencode(),
        })
        return context


def _filtrar_reporte_personal(params):
    qs = PersonalPolicial.objects.all()
    buscar = params.get('buscar', '').strip()
    if buscar:
        qs = qs.filter(
            Q(nombres__icontains=buscar) |
            Q(apellido_paterno__icontains=buscar) |
            Q(apellido_materno__icontains=buscar) |
            Q(ci__icontains=buscar)
        )
    if params.get('grado'):
        qs = qs.filter(grado_id=params['grado'])
    if params.get('unidad'):
        qs = qs.filter(unidad_id=params['unidad'])
    if params.get('estado'):
        qs = qs.filter(estado_actual_id=params['estado'])
    if params.get('genero'):
        qs = qs.filter(genero=params['genero'])
    return qs


def exportar_personal_excel(request):
    if not request.user.is_authenticated or not (
        request.user.es_administrador() or request.user.es_oficial_administrativo()
    ):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied

    qs = _filtrar_reporte_personal(request.GET).select_related(
        'grado', 'unidad', 'estado_actual'
    ).prefetch_related('destinos__unidad_destino', 'profesiones').order_by(
        'grado__orden', 'apellido_paterno', 'nombres'
    )

    # Registrar descarga en bitácora
    registrar_log(
        request, 'OTRO', 'reportes',
        f'Descargó reporte Excel de personal ({qs.count()} registros)',
    )

    wb     = _build_workbook(qs)
    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    from datetime import date
    filename = f"reporte_personal_{date.today().strftime('%Y%m%d')}.xlsx"
    response = HttpResponse(
        output,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def exportar_resumen_personal_excel(request):
    if not request.user.is_authenticated or not (
        request.user.es_administrador() or request.user.es_oficial_administrativo()
    ):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied

    qs = _filtrar_reporte_personal(request.GET)
    total = qs.count()
    wb = Workbook()
    ws = wb.active
    ws.title = 'Resumen numérico'
    ws.merge_cells('A1:C1')
    ws['A1'] = 'REPORTE RESUMIDO DE PERSONAL'
    ws['A1'].font = Font(bold=True, size=15, color='FFFFFF')
    ws['A1'].fill = PatternFill('solid', fgColor='17365D')
    ws['A1'].alignment = Alignment(horizontal='center')
    ws['A2'], ws['B2'] = 'Personal incluido', total
    ws['A2'].font = Font(bold=True)

    fila = 4
    filtros = [
        ('Búsqueda', request.GET.get('buscar', '').strip() or 'Todas las personas'),
        ('Unidad', qs.first().unidad.nombre if request.GET.get('unidad') and qs.exists() else 'Todas las unidades'),
        ('Sexo', dict(PersonalPolicial.GENERO_CHOICES).get(request.GET.get('genero'), 'Todos')),
    ]
    for etiqueta, valor in filtros:
        ws.cell(fila, 1, etiqueta).font = Font(bold=True)
        ws.cell(fila, 2, valor)
        fila += 1

    fila += 1
    grupos = [
        ('Distribución por sexo', 'genero', dict(PersonalPolicial.GENERO_CHOICES)),
        ('Distribución por tipo de personal', 'tipo_carrera', dict(PersonalPolicial.TIPO_CARRERA_CHOICES)),
        ('Distribución por grado', 'grado__abreviatura', None),
        ('Distribución por estado', 'estado_actual__nombre', None),
        ('Distribución por unidad', 'unidad__nombre', None),
    ]
    for titulo, campo, etiquetas in grupos:
        ws.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=3)
        celda = ws.cell(fila, 1, titulo)
        celda.font = Font(bold=True, color='FFFFFF')
        celda.fill = PatternFill('solid', fgColor='4472C4')
        fila += 1
        for columna, texto in enumerate(['Categoría', 'Cantidad', 'Porcentaje'], 1):
            c = ws.cell(fila, columna, texto)
            c.font = Font(bold=True)
            c.fill = PatternFill('solid', fgColor='D9EAF7')
        fila += 1
        for dato in qs.values(campo).annotate(cantidad=Count('pk')).order_by('-cantidad', campo):
            valor = dato[campo]
            nombre = etiquetas.get(valor, valor) if etiquetas else (valor or 'Sin dato')
            ws.cell(fila, 1, nombre)
            ws.cell(fila, 2, dato['cantidad'])
            ws.cell(fila, 3, dato['cantidad'] / total if total else 0).number_format = '0.0%'
            fila += 1
        fila += 1

    ws.column_dimensions['A'].width = 36
    ws.column_dimensions['B'].width = 24
    ws.column_dimensions['C'].width = 16
    ws.freeze_panes = 'A2'
    registrar_log(request, 'OTRO', 'reportes', f'Descargó reporte resumido de personal ({total} registros)')

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    from datetime import date
    response = HttpResponse(
        output,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = (
        f'attachment; filename="reporte_resumido_personal_{date.today():%Y%m%d}.xlsx"'
    )
    return response

class MiKardexView(LoginRequiredMixin, ListView):
    model = KardexDigital
    template_name = 'personal/mi_kardex.html'
    context_object_name = 'registros'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.rol == 'temporal':
            messages.info(
                request,
                'Primero debes completar tu registro para poder ver tu kardex.'
            )
            return redirect('autoregistro:completar_registro')
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        personal = getattr(self.request.user, 'personal', None)
        if not personal:
            return KardexDigital.objects.none()
        return KardexDigital.objects.filter(personal=personal)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['persona'] = getattr(self.request.user, 'personal', None)
        return context

class MisSolicitudesListView(LoginRequiredMixin, ListView):
    model = PermisoLicencia
    template_name = 'personal/mis_solicitudes_list.html'
    context_object_name = 'permisos'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.rol == 'temporal':
            messages.info(
                request,
                'Primero debes completar tu registro para poder hacer solicitudes.'
            )
            return redirect('autoregistro:completar_registro')
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        personal = getattr(self.request.user, 'personal', None)
        if not personal:
            return PermisoLicencia.objects.none()
        return PermisoLicencia.objects.filter(personal=personal).order_by('-fecha_solicitud')


class MiSolicitudCreateView(LoginRequiredMixin, CreateView):
    model = PermisoLicencia
    template_name = 'personal/mis_solicitudes_form.html'
    fields = ['tipo_permiso', 'fecha_inicio', 'fecha_fin', 'motivo', 'documento_adjunto']
    success_url = reverse_lazy('mis_solicitudes')

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.rol == 'temporal':
            messages.info(
                request,
                'Primero debes completar tu registro para poder hacer solicitudes.'
            )
            return redirect('autoregistro:completar_registro')
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        personal = getattr(self.request.user, 'personal', None)
        if not personal:
            messages.error(self.request, ' Tu usuario no está vinculado a un registro de Personal.')
            return redirect('dashboard')
        form.instance.personal = personal
        messages.success(self.request, ' Tu solicitud fue enviada.')
        return super().form_valid(form)


class AntecedentesPersonalView(PuedeGestionarSancionesMixin, DetailView):
    model = PersonalPolicial
    pk_url_kwarg = 'personal_id'
    template_name = 'personal/antecedentes.html'
    context_object_name = 'persona'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['sanciones'] = self.object.sanciones_aplicadas.all()
        context['felicitaciones'] = self.object.felicitaciones_aplicadas.all()
        return context


class AntecedentesBuscarView(PersonalListView):
    template_name = 'personal/antecedentes_buscar.html'


# ===== BAJAS =====
class BajaCreateView(BitacoraMixin, PuedeCrearMixin, CreateView):
    bitacora_modulo = 'personal'
    model = BajaPersonal
    template_name = 'personal/baja_form.html'
    fields = [
        'tipo_baja', 'fecha_baja', 'motivo', 'resolucion_tds',
        'numero_memo_escalafon', 'autoridad_firma', 'cargo_autoridad_firma',
        'fecha_notificacion', 'observaciones',
    ]

    def dispatch(self, request, *args, **kwargs):
        self.persona = get_object_or_404(PersonalPolicial, pk=kwargs['personal_id'])
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['persona'] = self.persona
        return context

    def form_valid(self, form):
        form.instance.personal = self.persona
        form.instance.registrado_por = self.request.user
        messages.success(self.request, f'Baja registrada para {self.persona.nombre_completo()}.')
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy('personal_detail', kwargs={'pk': self.persona.pk})


class BajaListView(OficialAdministrativoRequiredMixin, ListView):
    model = BajaPersonal
    template_name = 'personal/baja_list.html'
    context_object_name = 'bajas'
    login_url = 'login'

    def get_queryset(self):
        return BajaPersonal.objects.select_related('personal', 'personal__grado').order_by('-fecha_baja')


# ===== FALLECIMIENTOS =====
class FallecimientoCreateView(BitacoraMixin, PuedeCrearMixin, CreateView):
    bitacora_modulo = 'personal'
    model = Fallecimiento
    template_name = 'personal/fallecimiento_form.html'
    fields = [
        'fecha_fallecimiento', 'causa_deceso', 'numero_certificado_defuncion',
        'entidad', 'autoridad_firma', 'numero_informe_trabajo_social',
        'fecha_informe', 'direccion_departamental_salud', 'observaciones',
    ]

    def dispatch(self, request, *args, **kwargs):
        self.persona = get_object_or_404(PersonalPolicial, pk=kwargs['personal_id'])
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['persona'] = self.persona
        return context

    def form_valid(self, form):
        form.instance.personal = self.persona
        form.instance.registrado_por = self.request.user
        messages.success(self.request, f'Fallecimiento registrado para {self.persona.nombre_completo()}.')
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy('personal_detail', kwargs={'pk': self.persona.pk})


class FallecimientoListView(OficialAdministrativoRequiredMixin, ListView):
    model = Fallecimiento
    template_name = 'personal/fallecimiento_list.html'
    context_object_name = 'fallecimientos'
    login_url = 'login'

    def get_queryset(self):
        return Fallecimiento.objects.select_related('personal', 'personal__grado').order_by('-fecha_fallecimiento')
