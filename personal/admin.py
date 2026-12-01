from django.contrib import admin

from .forms import (
    PersonalPolicialForm,
    ProfesionPersonalForm,
    ProfesionPersonalFormSetBase,
)
from .models import PersonalPolicial, ProfesionPersonal


class ProfesionPersonalInline(admin.TabularInline):
    model = ProfesionPersonal
    form = ProfesionPersonalForm
    formset = ProfesionPersonalFormSetBase
    extra = 1


@admin.register(PersonalPolicial)
class PersonalPolicialAdmin(admin.ModelAdmin):
    form = PersonalPolicialForm
    inlines = [ProfesionPersonalInline]
    list_display = [
        'codigo_identificacion',
        'ci',
        'nombres',
        'apellido_paterno',
        'grado',
        'unidad',
        'activo',
    ]
    list_filter = ['activo', 'tipo_carrera', 'genero', 'grado', 'unidad', 'estado_actual']
    list_select_related = ['grado', 'unidad', 'estado_actual']
    search_fields = [
        'codigo_identificacion',
        'ci',
        'nombres',
        'apellido_paterno',
        'apellido_materno',
    ]

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        form.instance.otra_profesion = (
            form.instance.profesiones.values_list('nombre', flat=True).first() or None
        )
        form.instance.save(update_fields=['otra_profesion'])
