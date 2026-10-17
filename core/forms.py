from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from .models import Usuario

class AsignarRolForm(forms.ModelForm):
    password = forms.CharField(
        widget=forms.PasswordInput(),
        required=False,
        help_text="Dejar en blanco para no cambiar la contraseña"
    )
    
    class Meta:
        model = Usuario
        fields = ['username', 'password', 'rol']


class CambiarContrasenaForm(forms.Form):
    contrasena_actual = forms.CharField(
        label='Contraseña actual',
        widget=forms.PasswordInput(attrs={
            'class': 'form-control', 'autocomplete': 'current-password',
        }),
    )
    nueva_contrasena = forms.CharField(
        label='Nueva contraseña',
        min_length=8,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control', 'autocomplete': 'new-password',
        }),
        help_text='Mínimo 8 caracteres, con mayúscula, minúscula y número.',
    )
    confirmar_contrasena = forms.CharField(
        label='Confirmar nueva contraseña',
        min_length=8,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control', 'autocomplete': 'new-password',
        }),
    )

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_contrasena_actual(self):
        password = self.cleaned_data['contrasena_actual']
        if not self.user.check_password(password):
            raise ValidationError('La contraseña actual no es correcta.')
        return password

    def clean_nueva_contrasena(self):
        password = self.cleaned_data['nueva_contrasena']
        if not any(char.islower() for char in password):
            raise ValidationError('Incluye al menos una letra minúscula.')
        if not any(char.isupper() for char in password):
            raise ValidationError('Incluye al menos una letra mayúscula.')
        if not any(char.isdigit() for char in password):
            raise ValidationError('Incluye al menos un número.')
        if self.user.check_password(password):
            raise ValidationError('La nueva contraseña debe ser distinta a la actual.')
        validate_password(password, self.user)
        return password

    def clean(self):
        cleaned_data = super().clean()
        nueva = cleaned_data.get('nueva_contrasena')
        confirmar = cleaned_data.get('confirmar_contrasena')
        if nueva and confirmar and nueva != confirmar:
            self.add_error('confirmar_contrasena', 'Las contraseñas no coinciden.')
        return cleaned_data
