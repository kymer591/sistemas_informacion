import re

from django import forms

from catalogos.models import Unidad
from core.models import Usuario
from personal.models import PersonalPolicial
from .models import FirmaFirmante

_c = {'class': 'form-control'}

# Campos que casi nunca hace falta tocar: van plegados en «Ajustes opcionales».
ORDEN_OPCIONALES = ['fecha', 'numero', 'unidad', 'seccion', 'saludo', 'referencia', 'lema',
                    'iniciales', 'cc_arch']


class ResponsableFirmaField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        cargo = getattr(obj, '_cargo_firma_label', 'RESPONSABLE DE FIRMA')
        return f'{cargo} — {obj.grado.abreviatura} {obj.nombre_completo()}'


class MemoForm(forms.Form):
    unidad = forms.ModelChoiceField(
        queryset=Unidad.objects.filter(activa=True), label='Unidad que emite',
        widget=forms.Select(attrs={'class': 'form-select'}))
    numero = forms.IntegerField(
        required=False, min_value=1, label='N° de memorándum',
        help_text='Vacío = el sistema asigna el siguiente correlativo de la gestión.',
        widget=forms.NumberInput(attrs=_c))
    fecha = forms.DateField(label='Fecha del memorándum', widget=forms.DateInput(attrs={**_c, 'type': 'date'}, format='%Y-%m-%d'))
    seccion = forms.CharField(label='Sección emisora', max_length=100, widget=forms.TextInput(attrs=_c))
    referencia = forms.CharField(label='REF.', max_length=120, widget=forms.TextInput(attrs=_c))
    saludo = forms.CharField(label='Saludo inicial', max_length=120, widget=forms.TextInput(attrs=_c))
    cuerpo = forms.CharField(
        label='Texto del memorándum',
        help_text='Separe los párrafos con una línea en blanco. Use **texto** para negrita.',
        widget=forms.Textarea(attrs={**_c, 'rows': 10}))
    firma_tipo = forms.ChoiceField(
        label='Firma',
        choices=[
            ('manuscrita',  'En blanco: la firmaré a mano después de imprimir'),
            ('electronica', 'Firma electrónica: la aplica el comandante con su contraseña'),
        ],
        initial='manuscrita', widget=forms.RadioSelect(attrs={'class': 'form-check-input'}))
    lema = forms.CharField(label='Lema', max_length=150, widget=forms.TextInput(attrs=_c))
    firmante = ResponsableFirmaField(
        queryset=PersonalPolicial.objects.none(), required=True, label='Cargo y responsable de firma',
        empty_label='Seleccione el cargo', widget=forms.Select(attrs={'class': 'form-select'}))
    aplicar_ahora = forms.BooleanField(
        required=False, initial=True, label='Aplicar la firma electrónica ahora',
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))
    iniciales = forms.CharField(label='Iniciales (ej. RJS/dgp)', required=False, max_length=30, widget=forms.TextInput(attrs=_c))
    cc_arch = forms.BooleanField(label='Incluir «Cc. Arch.»', required=False,
                                 widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))

    def __init__(self, *args, pendientes=(), firmante_faltante=False, puede_aplicar=False, **kwargs):
        super().__init__(*args, **kwargs)
        # puede_aplicar: quien emite (administrador u oficial administrativo) puede estampar una firma ya cargada
        self.puede_aplicar = puede_aplicar
        unidad_id = (self.data.get(self.add_prefix('unidad')) if self.is_bound
                     else self.initial.get('unidad'))
        unidad_emisora = Unidad.objects.filter(pk=unidad_id).first() if str(unidad_id or '').isdigit() else None
        unidad_firma = Unidad.objects.filter(
            nombre__icontains='Tecnológica Policial Preventiva e Investigativa', activa=True
        ).first() or Unidad.objects.filter(nombre__icontains='Tecnologica Policial Preventiva e Investigativa', activa=True).first()
        unidad_firma = unidad_firma or unidad_emisora
        responsables = []
        if unidad_firma:
            if unidad_firma.comandante_id:
                responsables.append((unidad_firma.comandante, f'COMANDANTE DE LA {unidad_firma.nombre.upper()}'))
            for clave, etiqueta in [('encargad', 'ENCARGADA'), ('secretari', 'SECRETARIA')]:
                ocupantes = PersonalPolicial.objects.filter(
                    unidad=unidad_firma, cargo__nombre__icontains=clave
                ).select_related('grado', 'cargo').order_by('grado__orden', 'apellido_paterno', 'nombres')
                persona = ocupantes.first()
                if persona and all(persona.pk != p.pk for p, _ in responsables):
                    responsables.append((persona, f'{etiqueta} — {persona.cargo.nombre.upper()}'))
        for persona, etiqueta in responsables:
            persona._cargo_firma_label = etiqueta
        firmantes = PersonalPolicial.objects.filter(pk__in=[p.pk for p, _ in responsables]).select_related('grado')
        self.fields['firmante'].queryset = firmantes
        self.fields['firmante'].label_from_instance = lambda obj: next(
            (etiqueta + ' — ' + f'{obj.grado.abreviatura} {obj.nombre_completo()}'
             for persona, etiqueta in responsables if persona.pk == obj.pk), str(obj))
        valor = (self.data.get(self.add_prefix('firmante')) if self.is_bound
                 else self.initial.get('firmante'))
        if hasattr(valor, 'pk'):
            valor = valor.pk
        if str(valor or '').isdigit():
            self.fields['firmante'].queryset = firmantes
        elif responsables:
            self.initial['firmante'] = responsables[0][0].pk
        if not self.is_bound and responsables:
            self.initial['firmante'] = responsables[0][0].pk
        if not puede_aplicar:
            del self.fields['aplicar_ahora']
        self.pendientes = list(pendientes)
        self._necesarios = []
        for p in self.pendientes:
            nombre = f"pend_{p['clave']}"
            self.fields[nombre] = forms.CharField(
                label=p['etiqueta'], help_text=p.get('ayuda', ''), required=False,
                widget=forms.TextInput(attrs=_c))
            self._necesarios.append(nombre)
        self._cargo_firma_por_persona = {p.pk: cargo for p, cargo in responsables}

    # ── Agrupación para la pantalla ───────────────────────────────
    @property
    def muestra_aplicar_ahora(self):
        return 'aplicar_ahora' in self.fields

    @property
    def necesarios(self):
        return [self[n] for n in self._necesarios]

    @property
    def opcionales(self):
        return [self[n] for n in ORDEN_OPCIONALES if n not in self._necesarios]

    @property
    def opcionales_con_error(self):
        return any(c.errors for c in self.opcionales)

    # ── Validación ────────────────────────────────────────────────
    def clean(self):
        datos = super().clean()
        cuerpo = datos.get('cuerpo') or ''
        # Cada dato obligatorio solo se exige si su [[clave]] sigue en el texto
        for p in self.pendientes:
            nombre, marca = f"pend_{p['clave']}", f"[[{p['clave']}]]"
            if marca in cuerpo:
                valor = (datos.get(nombre) or '').strip()
                if valor:
                    cuerpo = cuerpo.replace(marca, valor)
                else:
                    self.add_error(nombre, 'Complete este dato para poder emitir.')
        if (re.search(r'\[\[\w+\]\]', cuerpo)
                or re.search(r'\[\s*COMPLETAR\b[^\]]*\]', cuerpo, flags=re.IGNORECASE)):
            self.add_error('cuerpo', 'En el texto quedó una marca de dato pendiente. '
                                     'Complete el dato o borre esa marca.')
        if 'cuerpo' in datos:
            datos['cuerpo'] = cuerpo
        firmante = datos.get('firmante')
        if firmante:
            cargo = self._cargo_firma_por_persona.get(firmante.pk)
            if cargo:
                datos['firmante_cargo'] = cargo
                datos['firmante_nombre'] = f'{firmante.grado.abreviatura} {firmante.nombre_completo()}'
        if datos.get('firma_tipo') == 'electronica':
            if not firmante:
                self.add_error('firmante', 'Para la firma electrónica elija a la persona que firma en la lista.')
            else:
                nombre = f'{firmante.grado.abreviatura} {firmante.nombre_completo()}'
                ahora = self.puede_aplicar and datos.get('aplicar_ahora')
                if ahora and not FirmaFirmante.objects.filter(personal=firmante).exists():
                    self.add_error('firmante', f'{nombre} no tiene imagen de firma cargada. Cárguela primero '
                                               '(Documentos → Firmas electrónicas) para aplicar la firma ahora.')
                elif not ahora and not Usuario.objects.filter(personal=firmante, is_active=True).exists():
                    self.add_error('firmante', f'{nombre} no tiene una cuenta de usuario para firmar con su contraseña. '
                                               'Un administrador puede aplicar la firma ahora, o elija firma en blanco.')
        return datos
