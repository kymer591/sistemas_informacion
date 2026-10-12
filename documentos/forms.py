import re

from django import forms

from catalogos.models import Unidad

_c = {'class': 'form-control'}

# Campos que casi nunca hace falta tocar: van plegados en «Ajustes opcionales».
ORDEN_OPCIONALES = ['fecha', 'numero', 'unidad', 'seccion', 'saludo', 'referencia', 'lema',
                    'firmante_nombre', 'firmante_cargo', 'iniciales', 'cc_arch']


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
    firmante_nombre = forms.CharField(label='Firma: grado y nombre', max_length=150, widget=forms.TextInput(attrs=_c))
    firmante_cargo = forms.CharField(
        label='Firma: cargo', widget=forms.Textarea(attrs={**_c, 'rows': 2}),
        help_text='Una línea por renglón del cargo.')
    iniciales = forms.CharField(label='Iniciales (ej. RJS/dgp)', required=False, max_length=30, widget=forms.TextInput(attrs=_c))
    cc_arch = forms.BooleanField(label='Incluir «Cc. Arch.»', required=False,
                                 widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))

    def __init__(self, *args, pendientes=(), firmante_faltante=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.pendientes = list(pendientes)
        self._necesarios = []
        for p in self.pendientes:
            nombre = f"pend_{p['clave']}"
            self.fields[nombre] = forms.CharField(
                label=p['etiqueta'], help_text=p.get('ayuda', ''), required=False,
                widget=forms.TextInput(attrs=_c))
            self._necesarios.append(nombre)
        if firmante_faltante:                     # la unidad no tiene comandante cargado: hay que indicar quién firma
            self._necesarios += ['firmante_nombre', 'firmante_cargo']

    # ── Agrupación para la pantalla ───────────────────────────────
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
        if re.search(r'\[\[\w+\]\]', cuerpo):
            self.add_error('cuerpo', 'En el texto quedó una marca «[[...]]» sin completar. '
                                     'Escriba el dato o borre esa marca.')
        if 'cuerpo' in datos:
            datos['cuerpo'] = cuerpo
        unidad = datos.get('unidad')
        if datos.get('firma_tipo') == 'electronica' and unidad is not None and not unidad.comandante_id:
            self.add_error('firma_tipo', 'La unidad no tiene un comandante registrado, así que no se puede usar firma '
                                         'electrónica. Asigne el comandante a la unidad o elija firma en blanco.')
        return datos
