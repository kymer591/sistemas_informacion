from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.forms import inlineformset_factory
from django.forms.models import BaseInlineFormSet
from uuid import uuid4

from .models import (
    DestinoPolicial,
    PersonalPolicial,
    ProfesionPersonal,
    validar_fecha_nacimiento_mayor_edad,
)
from catalogos.models import Unidad


class PersonalPolicialForm(forms.ModelForm):
    class Meta:
        model = PersonalPolicial
        fields = [
            'codigo_identificacion', 'ci', 'expedido',
            'nombres', 'apellido_paterno', 'apellido_materno',
            'fecha_nacimiento', 'genero',
            'grado', 'unidad', 'estado_actual', 'fecha_ingreso',
            'cargo', 'tipo_carrera',
            'telefono_personal', 'telefono_emergencia',
            'correo_institucional', 'direccion_domicilio',
            'activo',
        ]
        widgets = {
            'fecha_nacimiento': forms.DateInput(attrs={'type': 'date'}),
            'fecha_ingreso': forms.DateInput(attrs={'type': 'date'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        hoy = timezone.localdate()
        try:
            fecha_mayoria_edad = hoy.replace(year=hoy.year - 18)
        except ValueError:
            fecha_mayoria_edad = hoy.replace(year=hoy.year - 18, month=2, day=28)
        self.fields['fecha_nacimiento'].widget.attrs['max'] = fecha_mayoria_edad.isoformat()

    def clean_fecha_nacimiento(self):
        fecha_nacimiento = self.cleaned_data.get('fecha_nacimiento')
        validar_fecha_nacimiento_mayor_edad(fecha_nacimiento)
        return fecha_nacimiento


class ProfesionPersonalForm(forms.ModelForm):
    class Meta:
        model = ProfesionPersonal
        fields = ['nombre', 'respaldo_documento']
        widgets = {
            'nombre': forms.TextInput(attrs={'placeholder': 'Ej.: Licenciatura en Derecho'}),
            'respaldo_documento': forms.FileInput(attrs={'accept': 'application/pdf,.pdf'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['nombre'].required = False
        self.fields['respaldo_documento'].required = False
        self.fields['respaldo_documento'].help_text = (
            'PDF obligatorio para cada profesión registrada.'
        )

    def clean_respaldo_documento(self):
        respaldo = self.cleaned_data.get('respaldo_documento')
        if isinstance(respaldo, UploadedFile):
            if not respaldo.name.lower().endswith('.pdf'):
                raise forms.ValidationError('El documento de respaldo debe tener formato PDF.')
            if b'%PDF-' not in respaldo.read(1024):
                raise forms.ValidationError('El archivo seleccionado no es un documento PDF válido.')
            respaldo.seek(0)
        return respaldo

    def clean(self):
        cleaned_data = super().clean()
        nombre = (cleaned_data.get('nombre') or '').strip()
        respaldo = cleaned_data.get('respaldo_documento')
        if nombre and not respaldo and not self.instance.respaldo_documento:
            self.add_error(
                'respaldo_documento',
                'Adjunta un documento PDF para esta profesión.',
            )
        return cleaned_data


class ProfesionPersonalFormSetBase(BaseInlineFormSet):
    def _should_delete_form(self, form):
        if not (form.cleaned_data.get('nombre') or '').strip():
            return True
        return super()._should_delete_form(form)

    def save_existing(self, form, obj, commit=True):
        archivo_anterior = obj.respaldo_documento.name
        obj = super().save_existing(form, obj, commit)
        archivo_nuevo = obj.respaldo_documento.name
        if commit and archivo_anterior and archivo_anterior != archivo_nuevo:
            storage = obj.respaldo_documento.storage
            transaction.on_commit(lambda: storage.delete(archivo_anterior))
        return obj

    def delete_existing(self, obj, commit=True):
        if commit and obj.respaldo_documento:
            storage = obj.respaldo_documento.storage
            nombre_archivo = obj.respaldo_documento.name
            transaction.on_commit(lambda: storage.delete(nombre_archivo))
        return super().delete_existing(obj, commit)


ProfesionPersonalFormSet = inlineformset_factory(
    PersonalPolicial,
    ProfesionPersonal,
    form=ProfesionPersonalForm,
    formset=ProfesionPersonalFormSetBase,
    fields=['nombre', 'respaldo_documento'],
    extra=1,
    can_delete=True,
)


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

