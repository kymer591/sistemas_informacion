from datetime import date

from django.test import TestCase
from django.urls import reverse

from catalogos.models import Grado, TipoEstado, Unidad
from core.models import Usuario
from documentos.models import FirmaFirmante
from .models import PersonalPolicial


class PersonalAutocompleteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.grado = Grado.objects.create(nombre='Sargento', abreviatura='Sgto.', orden=1)
        cls.estado = TipoEstado.objects.create(nombre='Activo')
        cls.unidad = Unidad.objects.create(codigo='U-1', nombre='Unidad Uno')
        cls.persona = cls.crear_persona('Ana', 'Mamani', '1001')
        cls.otra_persona = cls.crear_persona('Luis', 'Quispe', '1002')
        cls.admin = Usuario.objects.create_user('admin_autocomplete', password='test-pass', rol='admin')
        cls.oficial = Usuario.objects.create_user('oficial_autocomplete', password='test-pass',
                                                  rol='oficial_administrativo')
        cls.consulta = Usuario.objects.create_user('consulta_autocomplete', password='test-pass',
                                                   rol='usuario_autorizado')

    @classmethod
    def crear_persona(cls, nombres, apellido, ci):
        return PersonalPolicial.objects.create(
            codigo_identificacion=f'COD-{ci}', ci=ci, nombres=nombres,
            apellido_paterno=apellido, apellido_materno='', fecha_nacimiento=date(1990, 1, 1),
            genero='M', grado=cls.grado, unidad=cls.unidad, estado_actual=cls.estado,
            fecha_ingreso=date(2010, 1, 1),
        )

    def buscar(self, **params):
        return self.client.get(reverse('buscar_personal'), params)

    def test_busca_por_nombre_apellido_ci_y_codigo(self):
        self.client.force_login(self.admin)
        for campo, consulta in (('nombre', 'Ana'), ('apellido', 'Mamani'), ('ci', '1001'), ('codigo', 'COD-1001')):
            with self.subTest(campo=campo):
                response = self.buscar(q=consulta)
                self.assertEqual(response.status_code, 200)
                self.assertEqual([item['id'] for item in response.json()['results']], [self.persona.pk])

    def test_busqueda_corta_y_usuario_sin_permiso(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.buscar(q='A').json()['results'], [])
        self.client.force_login(self.consulta)
        self.assertEqual(self.buscar(q='Ana').status_code, 403)

    def test_texto_con_formato_de_inyeccion_sql_se_trata_como_busqueda(self):
        self.client.force_login(self.admin)
        response = self.buscar(q="' OR 1=1 --")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['results'], [])

    def test_busqueda_de_firmantes_filtra_personas_habilitadas(self):
        Unidad.objects.filter(pk=self.unidad.pk).update(comandante=self.persona)
        FirmaFirmante.objects.create(personal=self.otra_persona, imagen_png=b'png')
        self.client.force_login(self.admin)

        response = self.buscar(q='100', tipo='firmante')

        self.assertEqual(response.status_code, 200)
        self.assertEqual({item['id'] for item in response.json()['results']},
                         {self.persona.pk, self.otra_persona.pk})

    def test_formulario_no_renderiza_toda_la_lista_de_personal(self):
        self.client.force_login(self.oficial)

        response = self.client.get(reverse('permiso_create'))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Ana Mamani')
