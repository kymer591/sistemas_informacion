from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.validators import MinLengthValidator
from personal.models import PersonalPolicial, validar_fecha_nacimiento_mayor_edad


class CrearTemporalForm(forms.Form):
    """
    Solo CI, nombre completo y contraseña.
    El policía completará todo lo demás al iniciar sesión.
    """
    ci = forms.CharField(
        label='CI (Cédula de Identidad)',
        max_length=15,
        widget=forms.TextInput(attrs={
            'class'      : 'form-control form-control-lg',
            'placeholder': 'Ej: 12345678',
            'autofocus'  : True,
        }),
    )
    password = forms.CharField(
        label='Contraseña temporal',
        widget=forms.PasswordInput(attrs={
            'class'       : 'form-control form-control-lg',
            'placeholder' : 'Al menos 12 caracteres',
            'autocomplete': 'new-password',
        }),
        help_text='Use a random temporary password of at least 12 characters.',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['password'].required = True
        self.fields['password'].validators.append(MinLengthValidator(12))

    def clean_password(self):
        validate_password(self.cleaned_data['password'])
        return self.cleaned_data['password']

    def clean_ci(self):
        ci = self.cleaned_data['ci'].strip()
        from personal.models import PersonalPolicial
        from core.models import Usuario
        if PersonalPolicial.objects.filter(ci=ci).exists():
            raise forms.ValidationError(
                f'Ya existe un personal con el CI "{ci}" en el sistema.'
            )
        if Usuario.objects.filter(username=ci).exists():
            raise forms.ValidationError(
                f'Ya existe un usuario con el nombre "{ci}".'
            )
        return ci


class CompletarRegistroForm(forms.ModelForm):
    """
    Formulario que el policía completa al iniciar sesión.
    Usa commit=False internamente y solo actualiza los campos
    que el policía puede editar, sin tocar los campos base
    (grado, unidad, estado_actual, etc.) que ya puso el admin.
    """
    ci = forms.CharField(
        label='Carnet de identidad (CI)',
        disabled=True,
        widget=forms.TextInput(attrs={'class': 'form-control bg-light'}),
    )

    class Meta:
        model  = PersonalPolicial
        # Solo los campos que el policía puede completar
        fields = [
            'ci',
            'nombres',
            'apellido_paterno',
            'apellido_materno',
            'codigo_identificacion',
            'expedido',
            'fecha_nacimiento',
            'genero',
            'grado',
            'unidad',
            'fecha_ingreso',
            'telefono_personal',
            'telefono_emergencia',
            'correo_institucional',
            'direccion_domicilio',
            'cargo',
            'otra_profesion',
            'foto',
        ]
        widgets = {
            'nombres': forms.TextInput(attrs={'class': 'form-control'}),
            'apellido_paterno': forms.TextInput(attrs={'class': 'form-control'}),
            'apellido_materno': forms.TextInput(attrs={'class': 'form-control'}),
            'codigo_identificacion': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Código de identificación institucional',
            }),
            'expedido': forms.Select(
                choices=[
                    ('LP', 'La Paz'),   ('CB', 'Cochabamba'), ('SC', 'Santa Cruz'),
                    ('OR', 'Oruro'),    ('PT', 'Potosí'),     ('CH', 'Chuquisaca'),
                    ('TJ', 'Tarija'),   ('BE', 'Beni'),       ('PD', 'Pando'),
                ],
                attrs={'class': 'form-select'}
            ),
            'fecha_nacimiento'    : forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'genero'              : forms.Select(attrs={'class': 'form-select'}),
            'grado'               : forms.Select(attrs={'class': 'form-select'}),
            'unidad'              : forms.Select(attrs={'class': 'form-select'}),
            'estado_actual'       : forms.Select(attrs={'class': 'form-select'}),
            'fecha_ingreso'       : forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'telefono_personal'   : forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: 70012345'}),
            'telefono_emergencia' : forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ej: 72234567'}),
            'correo_institucional': forms.EmailInput(attrs={'class': 'form-control'}),
            'direccion_domicilio' : forms.TextInput(attrs={'class': 'form-control'}),
            'cargo'        : forms.TextInput(attrs={'class': 'form-control'}),
            'otra_profesion'      : forms.TextInput(attrs={'class': 'form-control'}),
            'foto'                : forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
        }
        labels = {
            'fecha_ingreso': 'Fecha de ingreso a la institución',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.utils import timezone
        hoy = timezone.localdate()
        try:
            fecha_mayoria_edad = hoy.replace(year=hoy.year - 18)
        except ValueError:
            fecha_mayoria_edad = hoy.replace(year=hoy.year - 18, month=2, day=28)
        self.fields['fecha_nacimiento'].widget.attrs['max'] = fecha_mayoria_edad.isoformat()
        self.fields['codigo_identificacion'].initial = (
            self.instance.codigo_identificacion or self.instance.ci
        )
        # Campos obligatorios para que el modelo pueda guardarse
        obligatorios = {
            'ci', 'codigo_identificacion', 'nombres',
            'apellido_paterno',
            'fecha_nacimiento', 'genero', 'grado',
            'unidad', 'fecha_ingreso',
        }
        for name, field in self.fields.items():
            if name not in obligatorios:
                field.required = False

    def clean_fecha_nacimiento(self):
        fecha_nacimiento = self.cleaned_data.get('fecha_nacimiento')
        validar_fecha_nacimiento_mayor_edad(fecha_nacimiento)
        return fecha_nacimiento


class CambiarPasswordTemporalForm(forms.Form):
    password = forms.CharField(
        label='Nueva contraseña temporal',
        min_length=12,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'autocomplete': 'new-password',
            'placeholder': 'Al menos 12 caracteres',
        }),
    )

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_password(self):
        password = self.cleaned_data['password']
        validate_password(password, self.user)
        return password
