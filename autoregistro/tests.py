from datetime import date

from django.test import TestCase
from django.urls import reverse

from catalogos.models import Grado, TipoEstado, Unidad
from core.models import Usuario
from personal.models import PersonalPolicial
from .models import RegistroTemporal


class AltaTemporalDesdeCItests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Usuario.objects.create_user(
            username='admin_temporal', password='Admin-Temporal-123!', rol='admin'
        )
        cls.oficial = Usuario.objects.create_user(
            username='oficial_temporal', password='Oficial-Temporal-123!', rol='oficial_administrativo'
        )
        cls.grado = Grado.objects.create(nombre='Sargento', abreviatura='Sgto.', orden=1)
        cls.unidad = Unidad.objects.create(codigo='U-TEMP', nombre='Unidad Temporal')
        cls.estado, _ = TipoEstado.objects.get_or_create(nombre='Activo')

    def test_crea_acceso_solo_con_ci_y_password_y_permite_completar_perfil(self):
        self.client.force_login(self.oficial)
        alta_url = reverse('autoregistro:crear_temporal')

        pagina = self.client.get(alta_url)
        self.assertContains(pagina, 'id="id_ci"')
        self.assertContains(pagina, 'id="id_password"')
        self.assertNotContains(pagina, 'id="id_nombres"')

        response = self.client.post(alta_url, {
            'ci': '7654321',
            'password': 'K7!mV4#qP9xR2w',
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Acceso temporal creado')

        usuario = Usuario.objects.get(username='7654321')
        reg = RegistroTemporal.objects.get(usuario=usuario)
        self.assertTrue(usuario.check_password('K7!mV4#qP9xR2w'))
        self.assertIsNone(reg.personal)

        self.client.logout()
        login_response = self.client.post(reverse('login'), {
            'username': '7654321',
            'password': 'K7!mV4#qP9xR2w',
        })
        self.assertRedirects(login_response, reverse('autoregistro:completar_registro'))
        completar_pagina = self.client.get(reverse('autoregistro:completar_registro'))
        self.assertEqual(completar_pagina.status_code, 200)
        self.assertNotIn('estado_actual', completar_pagina.context['form'].fields)
        self.assertContains(completar_pagina, 'Fecha de ingreso a la institución')

        completar_response = self.client.post(reverse('autoregistro:completar_registro'), {
            'codigo_identificacion': 'COD-7654321',
            'nombres': 'Ana',
            'apellido_paterno': 'Mamani',
            'expedido': 'LP',
            'fecha_nacimiento': '1990-05-10',
            'genero': 'F',
            'grado': self.grado.pk,
            'unidad': self.unidad.pk,
            'fecha_ingreso': '2010-01-01',
        })
        self.assertRedirects(completar_response, reverse('autoregistro:completar_registro'))

        usuario.refresh_from_db()
        reg.refresh_from_db()
        personal = PersonalPolicial.objects.get(ci='7654321')
        self.assertEqual(reg.personal, personal)
        self.assertEqual(usuario.personal, personal)
        self.assertEqual(reg.estado, 'completado')
        self.assertEqual(personal.apellido_materno, '')
        self.assertEqual(personal.nombre_completo(), 'Ana Mamani')
        self.assertEqual(personal.estado_actual, self.estado)

        self.client.force_login(self.oficial)
        revisar_url = reverse('autoregistro:revisar_registro', args=[reg.pk])
        self.assertEqual(self.client.get(revisar_url).status_code, 200)
        aprobar = self.client.post(revisar_url, {
            'accion': 'aprobar',
            'codigo_identificacion': 'COD-7654321',
            'nombres': 'Ana',
            'apellido_paterno': 'Mamani',
            'expedido': 'LP',
            'fecha_nacimiento': '1990-05-10',
            'genero': 'F',
            'grado': self.grado.pk,
            'unidad': self.unidad.pk,
            'fecha_ingreso': '2010-01-01',
            'telefono_personal': '',
            'telefono_emergencia': '',
            'correo_institucional': '',
            'direccion_domicilio': '',
            'cargo': '',
            'otra_profesion': '',
        })
        self.assertRedirects(aprobar, reverse('autoregistro:lista_temporales'))
        usuario.refresh_from_db()
        self.assertEqual(usuario.rol, 'usuario_autorizado')

    def test_rechaza_password_temporal_corta(self):
        self.client.force_login(self.oficial)

        response = self.client.post(reverse('autoregistro:crear_temporal'), {
            'ci': '12345678',
            'password': 'corta',
        })

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors['password'])
        self.assertContains(response, 'id="toggle-password"')
        self.assertFalse(Usuario.objects.filter(username='12345678').exists())

    def test_usuario_temporal_sin_registro_puede_iniciar_el_autoregistro(self):
        usuario = Usuario.objects.create_user(
            username='temporal_sin_registro',
            password='Temporal-Seguro-2026!',
            rol='temporal',
        )
        respuesta_login = self.client.post(reverse('login'), {
            'username': usuario.username,
            'password': 'Temporal-Seguro-2026!',
        })
        self.assertRedirects(
            respuesta_login,
            reverse('autoregistro:completar_registro'),
            fetch_redirect_response=False,
        )

        respuesta = self.client.get(reverse('autoregistro:completar_registro'))

        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(RegistroTemporal.objects.filter(usuario=usuario).exists())

    def test_usuario_temporal_desactivado_no_puede_completar_su_registro(self):
        usuario = Usuario.objects.create_user(
            username='temporal_desactivado',
            password='Temporal-Seguro-2026!',
            rol='temporal',
            activo=False,
        )
        self.client.force_login(usuario)

        respuesta = self.client.get(reverse('autoregistro:completar_registro'))

        self.assertContains(respuesta, 'Cuenta Desactivada')
        self.assertFalse(RegistroTemporal.objects.filter(usuario=usuario).exists())

    def test_temporal_sin_estado_activo_cierra_sesion_y_muestra_error_en_login(self):
        TipoEstado.objects.filter(nombre='Activo').delete()
        usuario = Usuario.objects.create_user(
            username='temporal_sin_estado',
            password='Temporal-Seguro-2026!',
            rol='temporal',
        )

        respuesta = self.client.post(reverse('login'), {
            'username': usuario.username,
            'password': 'Temporal-Seguro-2026!',
        }, follow=True)

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(
            respuesta.redirect_chain,
            [
                (reverse('autoregistro:completar_registro'), 302),
                (reverse('login'), 302),
            ],
        )
        self.assertContains(respuesta, 'No existe el estado Activo en el catálogo')
        self.assertFalse(self.client.session.get('_auth_user_id'))

    def test_permite_cambiar_password_temporal_y_mostrarla_una_vez(self):
        self.client.force_login(self.oficial)
        self.client.post(reverse('autoregistro:crear_temporal'), {
            'ci': '8098765',
            'password': 'V8!mQ4#zL2pR7x',
        })
        reg = RegistroTemporal.objects.get(usuario__username='8098765')
        usuario = reg.usuario
        url = reverse('autoregistro:cambiar_password_temporal', args=[reg.pk])

        pagina = self.client.get(url)
        self.assertContains(pagina, 'id="toggle-password"')
        self.assertContains(pagina, usuario.username)

        nueva = 'N8!qLm5@P2rXv7'
        respuesta = self.client.post(url, {'password': nueva}, follow=True)
        usuario.refresh_from_db()
        self.assertRedirects(respuesta, reverse('autoregistro:lista_temporales'))
        self.assertTrue(usuario.check_password(nueva))
        self.assertFalse(usuario.check_password('V8!mQ4#zL2pR7x'))
        self.assertContains(respuesta, f'Nueva contraseña: {nueva}')

    def test_no_permite_cambiar_password_de_usuario_ya_aprobado(self):
        self.client.force_login(self.oficial)
        usuario = Usuario.objects.create_user(
            username='aprobado_ci', password='Anterior-Temporal-123!',
            rol='usuario_autorizado', activo=True,
        )
        reg = RegistroTemporal.objects.create(
            usuario=usuario, creado_por=self.admin, estado='aprobado'
        )

        respuesta = self.client.post(
            reverse('autoregistro:cambiar_password_temporal', args=[reg.pk]),
            {'password': 'Nueva-Muy-Segura-123!'}, follow=True,
        )

        usuario.refresh_from_db()
        self.assertTrue(usuario.check_password('Anterior-Temporal-123!'))
        self.assertContains(respuesta, 'Este acceso ya no es temporal')
