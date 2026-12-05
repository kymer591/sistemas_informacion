from django import forms

from catalogos.models import Unidad
from personal.models import PersonalPolicial


CIUDADES_POTOSI = (
    'Acasio',
    'Arampampa',
    'Atocha',
    'Betanzos',
    'Caiza D',
    'Caripuyo',
    'Chaquí',
    'Chayanta',
    'Chuquihuta',
    'Ckochas',
    'Colcha K',
    'Colquechaca',
    'Cotagaita',
    'Llica',
    'Llallagua',
    'Mojinete',
    'Ocurí',
    'Pocoata',
    'Porco',
    'Potosí',
    'Puna',
    'Ravelo',
    'Sacaca',
    'San Agustín',
    'San Antonio de Esmoruco',
    'San Pablo de Lípez',
    'San Pedro de Buena Vista',
    'San Pedro de Quemes',
    'Tacobamba',
    'Tahua',
    'Tinguipaya',
    'Tomave',
    'Toro Toro',
    'Tupiza',
    'Uncía',
    'Urmiri',
    'Uyuni',
    'Villazón',
    'Vitichi',
    'Yocalla',
)


class UnidadForm(forms.ModelForm):
    comandante = forms.CharField(
        label='Comandante',
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'list': 'personal-comandante-opciones',
            'autocomplete': 'off',
            'placeholder': 'Escribe un nombre o CI para buscar personal',
        }),
        help_text='Selecciona una persona registrada; puedes buscarla por nombre o CI.',
    )
    ciudad = forms.ChoiceField(
        label='Ciudad',
        required=False,
        choices=[('', '---------')] + [(ciudad, ciudad) for ciudad in CIUDADES_POTOSI],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta:
        model = Unidad
        fields = [
            'codigo',
            'nombre',
            'descripcion',
            'activa',
            'ciudad',
            'tipo_territorial',
            'direccion',
            'correo_electronico',
            'comandante',
        ]
        widgets = {
            'codigo': forms.TextInput(attrs={'class': 'form-control'}),
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'activa': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'tipo_territorial': forms.Select(attrs={'class': 'form-select'}),
            'direccion': forms.TextInput(attrs={'class': 'form-control'}),
            'correo_electronico': forms.EmailInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.personal_sugerencias = (
            PersonalPolicial.objects.select_related('grado')
            .order_by('apellido_paterno', 'apellido_materno', 'nombres')
        )

        comandante = self.instance.comandante if self.instance.pk else None
        if comandante:
            self.fields['comandante'].initial = self._etiqueta_personal(comandante)

        ciudad_actual = self.instance.ciudad if self.instance.pk else None
        if ciudad_actual and ciudad_actual not in CIUDADES_POTOSI:
            self.fields['ciudad'].choices = [
                ('', '---------'),
                (ciudad_actual, f'{ciudad_actual} (actual)'),
                *[(ciudad, ciudad) for ciudad in CIUDADES_POTOSI],
            ]

    @staticmethod
    def _etiqueta_personal(persona):
        return (
            f'{persona.grado.abreviatura} {persona.nombre_completo()} '
            f'(CI: {persona.ci})'
        )

    def clean_comandante(self):
        valor = self.cleaned_data['comandante'].strip()
        if not valor:
            return None

        ci = valor
        if '(CI: ' in valor and valor.endswith(')'):
            ci = valor.rsplit('(CI: ', 1)[1][:-1].strip()

        try:
            return PersonalPolicial.objects.select_related('grado').get(ci=ci)
        except PersonalPolicial.DoesNotExist:
            raise forms.ValidationError(
                'Selecciona personal registrado de la lista de sugerencias.'
            )

    def clean_ciudad(self):
        ciudad = self.cleaned_data['ciudad']
        if ciudad and ciudad not in CIUDADES_POTOSI:
            if not self.instance.pk or ciudad != self.instance.ciudad:
                raise forms.ValidationError(
                    'Selecciona una ciudad del departamento de Potosí.'
                )
        return ciudad
