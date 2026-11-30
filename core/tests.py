from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from catalogos.models import Grado, TipoEstado, Unidad
from core.models import Usuario
from autoregistro.models import RegistroTemporal
from personal.models import PersonalPolicial


class LoginThrottleTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_login_ofrece_verificacion_publica_de_documentos(self):
        response = self.client.get(reverse('login'))
        self.assertContains(response, 'Verificar documento con QR')
        self.assertContains(response, reverse('verificar_documento'))

    def test_bloquea_intentos_repetidos_desde_la_misma_ip(self):
        url = reverse('login')
        for _ in range(10):
            response = self.client.post(url, {'username': 'no-existe', 'password': 'incorrecta'})
            self.assertEqual(response.status_code, 200)

        response = self.client.post(url, {'username': 'no-existe', 'password': 'incorrecta'})

        self.assertEqual(response.status_code, 429)
        self.assertContains(response, 'Demasiados intentos', status_code=429)


class CambioContrasenaCuentaTests(TestCase):
    def setUp(self):
        self.user = Usuario.objects.create_user(
            username='cuenta_prueba', password='Anterior-1234',
            rol='temporal', activo=True,
        )
        self.client.force_login(self.user)
        self.url = reverse('configuracion_cuenta')

    def test_cambio_exige_contrasena_actual_confirmacion_y_reglas(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)

        datos = {
            'contrasena_actual': 'incorrecta',
            'nueva_contrasena': 'NuevaClave-123',
            'confirmar_contrasena': 'NuevaClave-123',
        }
        respuesta = self.client.post(self.url, datos)
        self.assertTrue(respuesta.context['form'].errors['contrasena_actual'])

        datos['contrasena_actual'] = 'Anterior-1234'
        datos['confirmar_contrasena'] = 'OtraClave-123'
        respuesta = self.client.post(self.url, datos)
        self.assertTrue(respuesta.context['form'].errors['confirmar_contrasena'])

        datos.update(nueva_contrasena='solominuscula1', confirmar_contrasena='solominuscula1')
        respuesta = self.client.post(self.url, datos)
        self.assertTrue(respuesta.context['form'].errors['nueva_contrasena'])

        datos.update(nueva_contrasena='NuevaClave-123', confirmar_contrasena='NuevaClave-123')
        respuesta = self.client.post(self.url, datos, follow=True)
        self.user.refresh_from_db()
        self.assertRedirects(respuesta, self.url)
        self.assertTrue(self.user.check_password('NuevaClave-123'))
        self.assertTrue('_auth_user_id' in self.client.session)


class AltaSuperusuarioTests(TestCase):
    def test_instalacion_inicial_crea_admin_con_contrasena_temporal(self):
        usuario = Usuario.objects.get(username='admin')

        self.assertEqual(usuario.rol, 'admin')
        self.assertTrue(usuario.is_staff)
        self.assertTrue(usuario.is_superuser)
        self.assertTrue(usuario.check_password('12345'))

    def test_superusuario_nuevo_recibe_rol_administrador_de_la_aplicacion(self):
        usuario = Usuario.objects.create_superuser(
            username='administrador_inicial',
            email='admin@example.com',
            password='Admin-Inicial-123!',
        )

        self.assertEqual(usuario.rol, 'admin')
        self.assertTrue(usuario.is_staff)
        self.assertTrue(usuario.is_superuser)

        self.client.force_login(usuario)
        respuesta = self.client.get(reverse('dashboard'))

        self.assertContains(respuesta, 'Gestión de Personal')
        self.assertContains(respuesta, 'Documentos')
        self.assertContains(respuesta, 'Autoregistro')
        self.assertContains(respuesta, 'Asignar Roles')


class AsignarRolesPersonalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Usuario.objects.create_user(
            username='admin_roles', password='Admin-Roles-123!',
            rol='admin', activo=True,
        )
        grado = Grado.objects.create(nombre='Grado de prueba', abreviatura='GPR', orden=1)
        unidad = Unidad.objects.create(codigo='UNI-ROLES', nombre='Unidad de prueba')
        estado = TipoEstado.objects.create(nombre='Activo prueba')
        cls.personal = PersonalPolicial.objects.create(
            codigo_identificacion='COD-ROLES',
            ci='12345678',
            nombres='Persona',
            apellido_paterno='Prueba',
            fecha_nacimiento='1990-01-01',
            genero='F',
            grado=grado,
            unidad=unidad,
            estado_actual=estado,
            fecha_ingreso='2020-01-01',
        )

    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse('asignar_rol', args=[self.personal.pk])

    def test_formulario_muestra_ci_como_usuario_y_oculta_rol_temporal(self):
        respuesta = self.client.get(self.url)

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'value="12345678"')
        self.assertContains(respuesta, 'disabled')
        self.assertContains(respuesta, 'Generar contraseña segura')
        self.assertNotContains(respuesta, '<option value="temporal">')

    def test_estado_de_cuenta_admin_no_es_editable(self):
        usuario_admin = Usuario.objects.create_user(
            username=self.personal.ci,
            password='Admin-Seguro-2026!',
            rol='admin',
            personal=self.personal,
        )

        respuesta = self.client.get(self.url)

        self.assertTrue(respuesta.context['form'].fields['activo'].disabled)
        respuesta = self.client.post(self.url, {
            'username': self.personal.ci,
            'rol': 'admin',
            'activo': '',
            'cambiar_password': '',
            'password': '',
        })

        self.assertRedirects(respuesta, reverse('asignar_rol_list'))
        usuario_admin.refresh_from_db()
        self.assertTrue(usuario_admin.activo)

    def test_estado_admin_no_se_puede_cambiar_desde_el_interruptor(self):
        usuario_admin = Usuario.objects.create_user(
            username=self.personal.ci,
            password='Admin-Seguro-2026!',
            rol='admin',
            personal=self.personal,
        )

        respuesta = self.client.post(
            reverse('toggle_usuario_activo', args=[usuario_admin.pk])
        )

        self.assertEqual(respuesta.status_code, 400)
        self.assertTrue(respuesta.json()['activo'])
        usuario_admin.refresh_from_db()
        self.assertTrue(usuario_admin.activo)

    def test_no_se_muestra_interruptor_para_admin_en_lista(self):
        usuario_admin = Usuario.objects.create_user(
            username=self.personal.ci,
            password='Admin-Seguro-2026!',
            rol='admin',
            personal=self.personal,
        )

        respuesta = self.client.get(reverse('asignar_rol_list'))

        self.assertNotContains(respuesta, 'Estado fijo para administradores')
        self.assertNotContains(respuesta, f'data-user-id="{usuario_admin.pk}"')

    def test_cuenta_nueva_con_rol_admin_se_guarda_activa(self):
        respuesta = self.client.post(self.url, {
            'username': self.personal.ci,
            'rol': 'admin',
            'activo': '',
            'password': 'UnaClaveSegura-2026!',
        })

        self.assertRedirects(respuesta, reverse('asignar_rol_list'))
        self.assertTrue(Usuario.objects.get(personal=self.personal).activo)

    def test_base_de_datos_rechaza_admin_inactivo(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Usuario.objects.filter(pk=self.admin.pk).update(activo=False)

    def test_guardar_admin_inactivo_lo_mantiene_activo(self):
        self.admin.activo = False
        self.admin.save(update_fields=['first_name'])

        self.admin.refresh_from_db()
        self.assertTrue(self.admin.activo)

    def test_crea_usuario_con_ci_aunque_se_envie_otro_nombre(self):
        respuesta = self.client.post(self.url, {
            'username': 'otro-usuario',
            'rol': 'usuario_autorizado',
            'activo': 'on',
            'password': 'UnaClaveSegura-2026!',
        })

        self.assertRedirects(respuesta, reverse('asignar_rol_list'))
        usuario = Usuario.objects.get(personal=self.personal)
        self.assertEqual(usuario.username, self.personal.ci)
        self.assertTrue(usuario.check_password('UnaClaveSegura-2026!'))

    def test_no_permite_asignar_rol_temporal_desde_esta_vista(self):
        respuesta = self.client.post(self.url, {
            'username': self.personal.ci,
            'rol': 'temporal',
            'activo': 'on',
            'password': 'UnaClaveSegura-2026!',
        })

        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(Usuario.objects.filter(personal=self.personal).exists())

    def test_usuario_temporal_se_gestiona_desde_su_seccion(self):
        temporal = Usuario.objects.create_user(
            username=self.personal.ci,
            password='Temporal-Seguro-2026!',
            rol='temporal',
            personal=self.personal,
        )
        respuesta = self.client.get(self.url)

        self.assertRedirects(
            respuesta,
            reverse('autoregistro:lista_temporales'),
            fetch_redirect_response=False,
        )
        temporal.refresh_from_db()
        self.assertEqual(temporal.rol, 'temporal')


class NotificacionesSolicitudesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Usuario.objects.create_user(
            username='admin_notificaciones', password='Admin-Notificaciones-123!',
            rol='admin', activo=True,
        )
        cls.oficial = Usuario.objects.create_user(
            username='oficial_notificaciones', password='Oficial-Notificaciones-123!',
            rol='oficial_administrativo', activo=True,
        )

    def test_dashboard_y_endpoint_de_alertas_estan_disponibles(self):
        self.client.force_login(self.oficial)

        usuario_temporal = Usuario.objects.create_user(
            username='temporal_notificaciones', password='Temporal-Notificaciones-123!',
            rol='temporal', activo=True,
        )
        RegistroTemporal.objects.create(
            usuario=usuario_temporal, creado_por=self.admin,
            estado='completado', fecha_completado=timezone.now(),
        )

        dashboard = self.client.get(reverse('dashboard'))
        self.assertContains(dashboard, 'id="solicitudes-toast"')
        self.assertContains(dashboard, reverse('notificaciones_solicitudes'))
        self.assertContains(dashboard, 'Solicitudes por revisar')

        respuesta = self.client.get(reverse('notificaciones_solicitudes'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json()['solicitudes_pendientes'], 0)
        self.assertEqual(respuesta.json()['autoregistros_pendientes'], 1)
        self.assertTrue(respuesta.json()['ultimo_autoregistro'])
