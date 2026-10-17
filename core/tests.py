from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from core.models import Usuario
from autoregistro.models import RegistroTemporal


class LoginThrottleTests(TestCase):
    def setUp(self):
        cache.clear()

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
