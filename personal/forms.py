from django import forms
from django.db.models import Q
from django.utils import timezone
from uuid import uuid4

from .models import DestinoPolicial, PersonalPolicial
from catalogos.models import Unidad


class UnidadTemporalForm(forms.ModelForm):
    codigo = forms.CharField(
        required=False,
        max_length=20,
        help_text='Opcional. Si se deja vacío, el sistema asignará un código.',
    )

    class Meta:
        model = Unidad
        fields = [
            'nombre', 'tipo_temporal', 'ciudad', 'direccion',
            'descripcion', 'fecha_inicio', 'fecha_fin', 'activa',
        ]
        widgets = {
            'fecha_inicio': forms.DateInput(attrs={'type': 'date'}),
            'fecha_fin': forms.DateInput(attrs={'type': 'date'}),
        }

    def __init__(self, *args, **kwargs):
        instance = kwargs.get('instance')
        if instance is None:
            kwargs['instance'] = Unidad(es_temporal=True)
        else:
            instance.es_temporal = True
        super().__init__(*args, **kwargs)
        self.fields['nombre'].label = 'Nombre del destino'
        self.fields['tipo_temporal'].label = 'Tipo de destino temporal'
        self.fields['fecha_inicio'].required = True
        self.fields['fecha_fin'].required = True
        self.fields['activa'].label = 'Destino vigente'

    def clean_codigo(self):
        codigo = self.cleaned_data.get('codigo', '').strip()
        if codigo and Unidad.objects.filter(codigo=codigo).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ya existe una unidad con este código.')
        return codigo

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.es_temporal = True
        instance.codigo = self.cleaned_data['codigo'] or f'TMP-{uuid4().hex[:12].upper()}'
        if commit:
            instance.save()
            self.save_m2m()
        return instance


class AsignarPersonalUnidadForm(forms.ModelForm):
    class Meta:
        model = DestinoPolicial
        fields = ['personal', 'descripcion']
        widgets = {
            'descripcion': forms.TextInput(attrs={'placeholder': 'Motivo o detalle (opcional)'}),
        }

    def __init__(self, *args, unidad, **kwargs):
        self.unidad = unidad
        super().__init__(*args, **kwargs)
        self.instance.unidad_destino = unidad
        self.instance.lugar_destino = unidad.nombre
        self.fields['personal'].queryset = PersonalPolicial.objects.none()
        self.fields['personal'].label = 'Nombre o número de CI'
        self.fields['descripcion'].required = False
        self.fields['descripcion'].label = 'Detalle'
        self.fields['descripcion'].help_text = ''
        valor = self.data.get(self.add_prefix('personal')) if self.is_bound else self.initial.get('personal')
        if str(valor or '').isdigit():
            self.fields['personal'].queryset = PersonalPolicial.objects.select_related('grado').filter(pk=valor)

    def clean(self):
        cleaned_data = super().clean()
        self.instance.unidad_destino = self.unidad
        self.instance.lugar_destino = self.unidad.nombre
        tipo_temporal = self.unidad.tipo_temporal
        tipos_validos = {'comision', 'destacamento', 'capacitacion', 'comision_estudios', 'delegacion'}
        self.instance.tipo_destino = (
            tipo_temporal if self.unidad.es_temporal and tipo_temporal in tipos_validos
            else 'temporal' if self.unidad.es_temporal
            else 'asignacion'
        )
        self.instance.fecha_inicio = self.unidad.fecha_inicio or timezone.localdate()
        self.instance.fecha_fin = self.unidad.fecha_fin if self.unidad.es_temporal else None
        if not cleaned_data.get('descripcion'):
            cleaned_data['descripcion'] = f'Asignación a {self.unidad.nombre}'
            self.instance.descripcion = cleaned_data['descripcion']
        return cleaned_data


class DestinoPolicialForm(forms.ModelForm):
    class Meta:
        model = DestinoPolicial
        fields = [
            'personal', 'tipo_destino', 'unidad_destino', 'lugar_destino',
            'fecha_inicio', 'fecha_fin', 'activo', 'descripcion',
            'numero_resolucion', 'observaciones',
        ]
        widgets = {
            'fecha_inicio': forms.DateInput(attrs={'type': 'date'}),
            'fecha_fin': forms.DateInput(attrs={'type': 'date'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['fecha_fin'].required = False
        self.fields['fecha_fin'].help_text = (
            'Obligatoria para comisiones, destacamentos, estudios, delegaciones y otros destinos temporales.'
        )
        self.fields['unidad_destino'].help_text = (
            'Déjala vacía si el destino es un lugar temporal que no pertenece a una unidad registrada.'
        )
        self.fields['lugar_destino'].label = 'Nombre de destino o lugar'
        unidades_disponibles = Unidad.objects.filter(activa=True).filter(
            Q(es_temporal=False) | Q(fecha_fin__gte=timezone.localdate())
        )
        if self.instance.unidad_destino_id:
            unidades_disponibles = Unidad.objects.filter(
                Q(pk__in=unidades_disponibles.values('pk')) |
                Q(pk=self.instance.unidad_destino_id)
            )
        self.fields['unidad_destino'].queryset = unidades_disponibles.order_by('nombre')

