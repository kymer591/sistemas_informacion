from datetime import date
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from catalogos.models import Grado, TipoEstado, TipoSancion, Unidad
from core.models import Usuario
from documentos.models import FirmaFirmante
from .forms import PersonalPolicialForm, ProfesionPersonalForm
from .models import (
    DestinoPolicial,
    KardexDigital,
    PersonalPolicial,
    PermisoLicencia,
    ProfesionPersonal,
    SancionAplicada,
)


class PersonalPolicialAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.administrador = Usuario.objects.create_superuser(
            username='admin_personal_test',
            email='admin-personal@example.test',
            password='test-admin-password',
        )

    def test_admin_muestra_acceso_para_agregar_personal(self):
        self.client.force_login(self.administrador)

        respuesta = self.client.get(reverse('admin:index'))
        self.assertContains(
            respuesta,
            reverse('admin:personal_personalpolicial_add'),
        )

        formulario = self.client.get(reverse('admin:personal_personalpolicial_add'))
        self.assertEqual(formulario.status_code, 200)
        self.assertContains(formulario, 'name="profesiones-0-nombre"')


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

    def setUp(self):
        media_dir = TemporaryDirectory()
        self.addCleanup(media_dir.cleanup)
        settings_override = override_settings(MEDIA_ROOT=media_dir.name)
        settings_override.enable()
        self.addCleanup(settings_override.disable)

    def datos_formulario_personal(self, persona=None):
        return {
            'codigo_identificacion': persona.codigo_identificacion if persona else 'COD-2001',
            'ci': persona.ci if persona else '2001',
            'expedido': persona.expedido if persona else 'LP',
            'nombres': persona.nombres if persona else 'Maria',
            'apellido_paterno': persona.apellido_paterno if persona else 'Rojas',
            'apellido_materno': persona.apellido_materno if persona else 'Lopez',
            'fecha_nacimiento': persona.fecha_nacimiento.isoformat() if persona else '1990-01-01',
            'genero': persona.genero if persona else 'F',
            'grado': persona.grado_id if persona else self.grado.pk,
            'unidad': persona.unidad_id if persona else self.unidad.pk,
            'estado_actual': persona.estado_actual_id if persona else self.estado.pk,
            'fecha_ingreso': persona.fecha_ingreso.isoformat() if persona else '2010-01-01',
            'cargo': persona.cargo_id if persona and persona.cargo_id else '',
            'tipo_carrera': persona.tipo_carrera if persona else 'carrera',
            'telefono_personal': (persona.telefono_personal or '') if persona else '',
            'telefono_emergencia': (persona.telefono_emergencia or '') if persona else '',
            'correo_institucional': (persona.correo_institucional or '') if persona else '',
            'direccion_domicilio': (persona.direccion_domicilio or '') if persona else '',
            'activo': 'on' if persona is None or persona.activo else '',
            'profesiones-TOTAL_FORMS': '2',
            'profesiones-INITIAL_FORMS': '0',
            'profesiones-MIN_NUM_FORMS': '0',
            'profesiones-MAX_NUM_FORMS': '1000',
            'profesiones-0-nombre': 'Licenciatura en Derecho',
            'profesiones-1-nombre': 'Técnico en Sistemas',
        }

    def buscar(self, **params):
        return self.client.get(reverse('buscar_personal'), params)

    def test_busca_por_nombre_apellido_ci_y_codigo(self):
        self.client.force_login(self.admin)
        for campo, consulta in (('nombre', 'Ana'), ('apellido', 'Mamani'), ('ci', '1001'), ('codigo', 'COD-1001')):
            with self.subTest(campo=campo):
                response = self.buscar(q=consulta)
                self.assertEqual(response.status_code, 200)
                self.assertEqual([item['id'] for item in response.json()['results']], [self.persona.pk])

    def test_admin_puede_abrir_el_formulario_de_registro_de_personal(self):
        self.client.force_login(self.admin)

        listado = self.client.get(reverse('personal_list'))
        self.assertContains(listado, reverse('personal_create'))
        self.assertContains(listado, 'Agregar Personal')

        respuesta = self.client.get(reverse('personal_create'))

        self.assertEqual(respuesta.status_code, 200)

    def test_listado_de_unidad_incluye_personal_registrado_con_unidad_actual(self):
        self.client.force_login(self.admin)

        respuesta = self.client.get(
            reverse('destino_unidad_personal_list', args=[self.unidad.pk])
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertCountEqual(
            [destino.personal_id for destino in respuesta.context['destinos']],
            [self.persona.pk, self.otra_persona.pk],
        )

        listado_unidades = self.client.get(reverse('destino_list'))
        unidad_listada = next(
            unidad for unidad in listado_unidades.context['unidades']
            if unidad.pk == self.unidad.pk
        )
        self.assertEqual(unidad_listada.personal_activo_count, 2)

    def test_destino_vigente_en_otra_unidad_reemplaza_la_asignacion_directa(self):
        unidad_destino = Unidad.objects.create(codigo='U-2', nombre='Unidad Dos')
        DestinoPolicial.objects.create(
            personal=self.persona,
            tipo_destino='asignacion',
            unidad_destino=unidad_destino,
            lugar_destino=unidad_destino.nombre,
            fecha_inicio=date.today(),
            activo=True,
            descripcion='Asignación de prueba.',
        )
        self.client.force_login(self.admin)

        respuesta_unidad_base = self.client.get(
            reverse('destino_unidad_personal_list', args=[self.unidad.pk])
        )
        respuesta_unidad_destino = self.client.get(
            reverse('destino_unidad_personal_list', args=[unidad_destino.pk])
        )

        ids_base = [
            destino.personal_id for destino in respuesta_unidad_base.context['destinos']
        ]
        ids_destino = [
            destino.personal_id for destino in respuesta_unidad_destino.context['destinos']
        ]
        self.assertEqual(ids_base, [self.otra_persona.pk])
        self.assertEqual(ids_destino, [self.persona.pk])

    def test_usuario_autorizado_solo_consulta_su_kardex_y_destinos(self):
        destino_propio = DestinoPolicial.objects.create(
            personal=self.persona,
            tipo_destino='asignacion',
            unidad_destino=self.unidad,
            lugar_destino=self.unidad.nombre,
            fecha_inicio=date.today(),
            activo=True,
            descripcion='Destino propio.',
        )
        destino_ajeno = DestinoPolicial.objects.create(
            personal=self.otra_persona,
            tipo_destino='asignacion',
            unidad_destino=self.unidad,
            lugar_destino=self.unidad.nombre,
            fecha_inicio=date.today(),
            activo=True,
            descripcion='Destino ajeno.',
        )
        KardexDigital.objects.create(
            personal=self.persona,
            tipo_registro='ingreso',
            fecha_registro=date(2010, 1, 1),
            descripcion='Kardex propio.',
            registrado_por=self.admin,
        )
        KardexDigital.objects.create(
            personal=self.otra_persona,
            tipo_registro='ingreso',
            fecha_registro=date(2010, 1, 1),
            descripcion='Kardex ajeno.',
            registrado_por=self.admin,
        )
        self.consulta.personal = self.persona
        self.consulta.save(update_fields=['personal'])
        self.client.force_login(self.consulta)

        self.assertEqual(
            self.client.get(reverse('kardex_list', args=[self.persona.pk])).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse('kardex_list', args=[self.otra_persona.pk])).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                reverse('destino_personal_list', args=[self.persona.pk])
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse('destino_personal_list', args=[self.otra_persona.pk])
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(reverse('destino_detail', args=[destino_propio.pk])).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse('destino_detail', args=[destino_ajeno.pk])).status_code,
            404,
        )
        for route in (
            reverse('destino_list'),
            reverse('destino_unidad_personal_list', args=[self.unidad.pk]),
            reverse('destino_lugar_personal_list') + '?lugar=Unidad+Uno',
        ):
            with self.subTest(route=route):
                self.assertEqual(self.client.get(route).status_code, 403)

        self.client.force_login(self.oficial)
        self.assertEqual(
            self.client.get(
                reverse('destino_personal_list', args=[self.otra_persona.pk])
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse('destino_detail', args=[destino_ajeno.pk])).status_code,
            200,
        )

    def test_personal_no_puede_tener_menos_de_18_anios(self):
        hoy = date.today()
        try:
            fecha_menor = hoy.replace(year=hoy.year - 17)
        except ValueError:
            fecha_menor = hoy.replace(year=hoy.year - 17, month=2, day=28)

        datos = self.datos_formulario_personal()
        datos['fecha_nacimiento'] = fecha_menor.isoformat()
        formulario = PersonalPolicialForm(data=datos)

        self.assertFalse(formulario.is_valid())
        self.assertIn('fecha_nacimiento', formulario.errors)
        self.assertIn('18 años', formulario.errors['fecha_nacimiento'][0])

    def test_personal_puede_tener_exactamente_18_anios(self):
        hoy = date.today()
        try:
            fecha_mayoria = hoy.replace(year=hoy.year - 18)
        except ValueError:
            fecha_mayoria = hoy.replace(year=hoy.year - 18, month=2, day=28)

        datos = self.datos_formulario_personal()
        datos['fecha_nacimiento'] = fecha_mayoria.isoformat()
        formulario = PersonalPolicialForm(data=datos)

        self.assertTrue(formulario.is_valid(), formulario.errors)

    def test_oficial_puede_abrir_el_formulario_de_edicion_de_personal(self):
        self.client.force_login(self.oficial)

        respuesta = self.client.get(reverse('personal_update', args=[self.persona.pk]))

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Editar Personal')
        self.assertContains(respuesta, reverse('personal_detail', args=[self.persona.pk]))
        self.assertNotContains(respuesta, 'profesiones-0-DELETE')

    def test_crea_personal_con_varias_profesiones_y_documento_pdf(self):
        self.client.force_login(self.admin)
        datos = self.datos_formulario_personal()
        datos['profesiones-0-respaldo_documento'] = SimpleUploadedFile(
            'respaldo.pdf', b'%PDF-1.4\ncontenido de prueba',
            content_type='application/pdf',
        )
        datos['profesiones-1-respaldo_documento'] = SimpleUploadedFile(
            'respaldo-2.pdf', b'%PDF-1.4\nsegundo respaldo',
            content_type='application/pdf',
        )

        respuesta = self.client.post(reverse('personal_create'), datos)

        self.assertRedirects(respuesta, reverse('personal_list'))
        persona = PersonalPolicial.objects.get(ci='2001')
        self.assertEqual(
            list(persona.profesiones.values_list('nombre', flat=True)),
            ['Licenciatura en Derecho', 'Técnico en Sistemas'],
        )
        profesiones = list(persona.profesiones.all())
        self.assertTrue(profesiones[0].respaldo_documento.name.endswith('.pdf'))
        self.assertTrue(profesiones[1].respaldo_documento.name.endswith('.pdf'))
        self.assertEqual(persona.otra_profesion, 'Licenciatura en Derecho')
        descarga = self.client.get(
            reverse(
                'descargar_respaldo_profesiones',
                args=[persona.pk, profesiones[0].pk],
            )
        )
        self.assertEqual(descarga['Content-Type'], 'application/pdf')
        self.assertTrue(b''.join(descarga.streaming_content).startswith(b'%PDF-1.4'))

    def test_edita_profesiones_y_reemplaza_el_pdf(self):
        self.client.force_login(self.oficial)
        datos = self.datos_formulario_personal(self.persona)
        datos['profesiones-0-respaldo_documento'] = SimpleUploadedFile(
            'respaldo.pdf', b'%PDF-1.7\ncontenido de prueba',
            content_type='application/pdf',
        )
        datos['profesiones-1-respaldo_documento'] = SimpleUploadedFile(
            'respaldo-2.pdf', b'%PDF-1.7\nsegundo respaldo',
            content_type='application/pdf',
        )

        respuesta = self.client.post(
            reverse('personal_update', args=[self.persona.pk]),
            datos,
        )

        self.assertRedirects(respuesta, reverse('personal_list'))
        self.persona.refresh_from_db()
        self.assertEqual(self.persona.profesiones.count(), 2)
        self.assertTrue(all(
            profesion.respaldo_documento.name.endswith('.pdf')
            for profesion in self.persona.profesiones.all()
        ))

    def test_usuario_autorizado_solo_descarga_respaldo_profesional_propio(self):
        profesion_propia = ProfesionPersonal.objects.create(
            personal=self.persona,
            nombre='Profesión propia',
        )
        profesion_propia.respaldo_documento.save(
            'propio.pdf',
            SimpleUploadedFile('propio.pdf', b'%PDF-1.4\npropio'),
        )
        profesion_ajena = ProfesionPersonal.objects.create(
            personal=self.otra_persona,
            nombre='Profesión ajena',
        )
        profesion_ajena.respaldo_documento.save(
            'ajeno.pdf',
            SimpleUploadedFile('ajeno.pdf', b'%PDF-1.4\najeno'),
        )
        self.consulta.personal = self.persona
        self.consulta.save(update_fields=['personal'])
        self.client.force_login(self.consulta)

        propia = self.client.get(
            reverse(
                'descargar_respaldo_profesiones',
                args=[self.persona.pk, profesion_propia.pk],
            )
        )
        self.assertEqual(propia.status_code, 200)
        self.assertTrue(b''.join(propia.streaming_content).startswith(b'%PDF-1.4'))
        self.assertEqual(
            self.client.get(
                reverse(
                    'descargar_respaldo_profesiones',
                    args=[self.otra_persona.pk, profesion_ajena.pk],
                )
            ).status_code,
            403,
        )

    def test_edicion_conserva_el_pdf_existente_si_no_se_reemplaza(self):
        profesion = ProfesionPersonal.objects.create(
            personal=self.persona,
            nombre='Licenciatura en Derecho',
        )
        profesion.respaldo_documento.save(
            'respaldo_existente.pdf',
            SimpleUploadedFile('respaldo_existente.pdf', b'%PDF-1.4\nrespaldo'),
        )
        nombre_archivo = profesion.respaldo_documento.name
        self.client.force_login(self.oficial)
        datos = self.datos_formulario_personal(self.persona)
        datos['profesiones-TOTAL_FORMS'] = '1'
        datos['profesiones-INITIAL_FORMS'] = '1'
        datos['profesiones-0-id'] = str(profesion.pk)
        datos['profesiones-0-nombre'] = profesion.nombre
        datos.pop('profesiones-1-nombre')

        respuesta = self.client.post(
            reverse('personal_update', args=[self.persona.pk]),
            datos,
        )

        self.assertRedirects(respuesta, reverse('personal_list'))
        profesion.refresh_from_db()
        self.assertEqual(profesion.respaldo_documento.name, nombre_archivo)

    def test_cada_profesion_requiere_un_pdf_valido(self):
        formulario_sin_archivo = ProfesionPersonalForm(
            data={'nombre': 'Licenciatura en Derecho'},
        )
        self.assertFalse(formulario_sin_archivo.is_valid())
        self.assertIn('respaldo_documento', formulario_sin_archivo.errors)

        formulario_archivo_invalido = ProfesionPersonalForm(
            data={'nombre': 'Licenciatura en Derecho'},
            files={
                'respaldo_documento': SimpleUploadedFile(
                    'respaldo.pdf', b'no es un PDF',
                    content_type='application/pdf',
                ),
            },
        )
        self.assertFalse(formulario_archivo_invalido.is_valid())
        self.assertIn('respaldo_documento', formulario_archivo_invalido.errors)

        formulario_extension_invalida = ProfesionPersonalForm(
            data={'nombre': 'Licenciatura en Derecho'},
            files={
                'respaldo_documento': SimpleUploadedFile(
                    'respaldo.txt', b'%PDF-1.4\ncontenido',
                    content_type='application/pdf',
                ),
            },
        )
        self.assertFalse(formulario_extension_invalida.is_valid())
        self.assertIn('respaldo_documento', formulario_extension_invalida.errors)

    def test_borrar_el_nombre_de_profesion_elimina_el_registro_y_su_pdf(self):
        profesion = ProfesionPersonal.objects.create(
            personal=self.persona,
            nombre='Licenciatura en Derecho',
        )
        profesion.respaldo_documento.save(
            'respaldo.pdf',
            SimpleUploadedFile('respaldo.pdf', b'%PDF-1.4\nrespaldo'),
        )
        nombre_archivo = profesion.respaldo_documento.name
        datos = self.datos_formulario_personal(self.persona)
        datos['profesiones-TOTAL_FORMS'] = '1'
        datos['profesiones-INITIAL_FORMS'] = '1'
        datos['profesiones-0-id'] = str(profesion.pk)
        datos['profesiones-0-nombre'] = ''
        datos.pop('profesiones-1-nombre')
        self.client.force_login(self.oficial)

        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.client.post(
                reverse('personal_update', args=[self.persona.pk]),
                datos,
            )

        self.assertRedirects(respuesta, reverse('personal_list'))
        self.assertFalse(ProfesionPersonal.objects.filter(pk=profesion.pk).exists())
        self.assertFalse(profesion.respaldo_documento.storage.exists(nombre_archivo))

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

    def test_solicitudes_generales_requieren_rol_de_gestion_y_mis_solicitudes_son_personales(self):
        propia = PermisoLicencia.objects.create(
            personal=self.persona,
            tipo_permiso='personal',
            fecha_inicio=date(2025, 1, 1),
            fecha_fin=date(2025, 1, 1),
            motivo='Solicitud propia',
        )
        ajena = PermisoLicencia.objects.create(
            personal=self.otra_persona,
            tipo_permiso='personal',
            fecha_inicio=date(2025, 1, 2),
            fecha_fin=date(2025, 1, 2),
            motivo='Solicitud de otra persona',
        )
        self.consulta.personal = self.persona
        self.consulta.save(update_fields=['personal'])
        self.client.force_login(self.consulta)

        self.assertEqual(self.client.get(reverse('permiso_list')).status_code, 403)
        self.assertEqual(
            self.client.get(reverse('permiso_detail', args=[ajena.pk])).status_code,
            403,
        )
        propias = self.client.get(reverse('mis_solicitudes'))
        self.assertEqual(propias.status_code, 200)
        self.assertEqual(
            list(propias.context['permisos'].values_list('pk', flat=True)),
            [propia.pk],
        )
        self.assertEqual(
            self.client.get(reverse('personal_detail', args=[self.persona.pk])).status_code,
            403,
        )

        self.client.force_login(self.oficial)
        self.assertEqual(self.client.get(reverse('permiso_list')).status_code, 200)
        self.assertEqual(
            self.client.get(reverse('permiso_detail', args=[ajena.pk])).status_code,
            200,
        )

    def test_sanciones_se_limitan_a_roles_de_gestion_en_perfil_y_antecedentes(self):
        tipo_sancion = TipoSancion.objects.create(nombre='Arresto', gravedad='leve')
        sancion = SancionAplicada.objects.create(
            personal=self.persona,
            tipo_sancion=tipo_sancion,
            fecha_sancion=date(2025, 1, 2),
            fecha_inicio=date(2025, 1, 2),
            motivo='Motivo disciplinario confidencial',
        )
        self.consulta.personal = self.persona
        self.consulta.save(update_fields=['personal'])
        self.client.force_login(self.consulta)

        perfil = self.client.get(reverse('personal_detail', args=[self.persona.pk]))
        self.assertEqual(perfil.status_code, 403)
        kardex = self.client.get(reverse('kardex_list', args=[self.persona.pk]))
        self.assertNotContains(kardex, 'Motivo disciplinario confidencial')
        self.assertEqual(
            self.client.get(
                reverse('antecedentes_personal', args=[self.persona.pk])
            ).status_code,
            403,
        )

        self.client.force_login(self.oficial)
        perfil_oficial = self.client.get(reverse('personal_detail', args=[self.persona.pk]))
        self.assertContains(perfil_oficial, 'Motivo disciplinario confidencial')
        kardex_oficial = self.client.get(reverse('kardex_list', args=[self.persona.pk]))
        self.assertContains(kardex_oficial, 'Motivo disciplinario confidencial')
        antecedentes = self.client.get(
            reverse('antecedentes_personal', args=[self.persona.pk])
        )
        self.assertEqual(antecedentes.status_code, 200)
        self.assertEqual(antecedentes.context['sanciones'].get().pk, sancion.pk)

    def test_usuario_autorizado_no_accede_a_listados_o_detalles_globales(self):
        self.client.force_login(self.consulta)

        urls = [
            reverse('personal_list'),
            reverse('personal_detail', args=[self.persona.pk]),
            reverse('antecedentes_buscar'),
            reverse('felicitacion_list'),
            reverse('felicitacion_detail', args=[1]),
            reverse('baja_list'),
            reverse('fallecimiento_list'),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

        self.client.force_login(self.oficial)
        for name in (
            'personal_list',
            'felicitacion_list',
            'baja_list',
            'fallecimiento_list',
        ):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
