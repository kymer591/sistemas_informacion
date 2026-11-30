from django.test import TestCase
from catalogos.forms import CIUDADES_POTOSI, UnidadForm
from catalogos.models import Grado, TipoEstado, Unidad
from personal.models import PersonalPolicial


class UnidadFormTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.grado = Grado.objects.create(
            nombre='Teniente de prueba',
            abreviatura='TTE',
            orden=1,
        )
        cls.unidad = Unidad.objects.create(codigo='UNI-TEST', nombre='Unidad de prueba')
        cls.estado = TipoEstado.objects.create(nombre='Activo de prueba')
        cls.persona = PersonalPolicial.objects.create(
            codigo_identificacion='COD-TEST',
            ci='12345678',
            nombres='Ana',
            apellido_paterno='Prueba',
            fecha_nacimiento='1990-01-01',
            genero='F',
            grado=cls.grado,
            unidad=cls.unidad,
            estado_actual=cls.estado,
            fecha_ingreso='2020-01-01',
        )

    def datos_formulario(self, **overrides):
        datos = {
            'codigo': 'UNI-NUEVA',
            'nombre': 'Unidad nueva',
            'descripcion': '',
            'activa': 'on',
            'ciudad': 'Potosí',
            'direccion': '',
            'correo_electronico': '',
            'comandante': '',
        }
        datos.update(overrides)
        return datos

    def test_comandante_se_resuelve_por_ci_desde_sugerencia(self):
        etiqueta = f'TTE Ana Prueba (CI: {self.persona.ci})'
        form = UnidadForm(data=self.datos_formulario(comandante=etiqueta))

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['comandante'], self.persona)
        self.assertEqual(form.save(commit=False).comandante, self.persona)

    def test_rechaza_comandante_no_registrado(self):
        form = UnidadForm(data=self.datos_formulario(comandante='Persona inventada'))

        self.assertFalse(form.is_valid())
        self.assertIn('comandante', form.errors)

    def test_ciudad_solo_acepta_localidades_de_potosi(self):
        self.assertEqual(len(CIUDADES_POTOSI), 40)
        form = UnidadForm(data=self.datos_formulario(ciudad='Cochabamba'))

        self.assertFalse(form.is_valid())
        self.assertIn('ciudad', form.errors)

    def test_edicion_preserva_ciudad_existente_fuera_de_la_lista(self):
        unidad = Unidad.objects.create(
            codigo='UNI-LEGACY',
            nombre='Unidad con ciudad histórica',
            ciudad='Sucre',
        )
        form = UnidadForm(
            data=self.datos_formulario(codigo='UNI-LEGACY', ciudad='Sucre'),
            instance=unidad,
        )

        self.assertTrue(form.is_valid(), form.errors)
