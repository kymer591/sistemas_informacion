import os
import subprocess
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Usuario
from .models import BitacoraLog
from .views import _pg_dump_environment


class PgDumpEnvironmentTests(TestCase):
    def test_mapea_la_clave_password_de_django_a_pgpassword(self):
        environment = _pg_dump_environment({
            'HOST': 'localhost',
            'PORT': '5432',
            'USER': 'postgres',
            'PASSWORD': '12345',
            'NAME': 'Gestion_Policial',
        })

        self.assertEqual(environment['PGHOST'], 'localhost')
        self.assertEqual(environment['PGPORT'], '5432')
        self.assertEqual(environment['PGUSER'], 'postgres')
        self.assertEqual(environment['PGPASSWORD'], '12345')
        self.assertEqual(environment['PGDATABASE'], 'Gestion_Policial')


class BackupBaseDatosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.administrador = Usuario.objects.create_user(
            username='admin_backup',
            password='test-password',
            rol='admin',
        )
        cls.oficial = Usuario.objects.create_user(
            username='oficial_backup',
            password='test-password',
            rol='oficial_administrativo',
        )
        cls.consulta = Usuario.objects.create_user(
            username='consulta_backup',
            password='test-password',
            rol='usuario_autorizado',
        )

    def setUp(self):
        self.url = reverse('reportes:descargar_backup_base_datos')

    def test_reporte_muestra_el_boton_de_respaldo_a_personal_administrativo(self):
        self.client.force_login(self.oficial)

        response = self.client.get(reverse('reportes:reporte_personal'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.url)

    def _fake_pg_dump(self, command, **kwargs):
        output_path = command[command.index('--file') + 1]
        self.fake_backup_path = output_path
        with open(output_path, 'wb') as backup_file:
            backup_file.write(b'fake postgres backup')
        return subprocess.CompletedProcess(command, 0, stdout=b'', stderr=b'')

    @override_settings(PG_DUMP_PATH='pg_dump')
    @patch('reportes.views.subprocess.run')
    def test_administrador_puede_descargar_y_se_audita_el_respaldo(self, run_pg_dump):
        run_pg_dump.side_effect = self._fake_pg_dump
        self.client.force_login(self.administrador)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Disposition'].endswith('.dump"'))
        self.assertEqual(b''.join(response.streaming_content), b'fake postgres backup')
        self.assertFalse(os.path.exists(self.fake_backup_path))
        run_pg_dump.assert_called_once()
        self.assertTrue(
            BitacoraLog.objects.filter(
                usuario=self.administrador,
                modulo='reportes',
                descripcion__contains='respaldo de la base de datos',
            ).exists()
        )

    @override_settings(PG_DUMP_PATH='pg_dump')
    @patch('reportes.views.subprocess.run')
    def test_oficial_administrativo_puede_descargar_el_respaldo(self, run_pg_dump):
        run_pg_dump.side_effect = self._fake_pg_dump
        self.client.force_login(self.oficial)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), b'fake postgres backup')
        self.assertFalse(os.path.exists(self.fake_backup_path))

    @patch('reportes.views.subprocess.run')
    def test_usuario_sin_rol_administrativo_no_puede_descargar_respaldo(self, run_pg_dump):
        self.client.force_login(self.consulta)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 403)
        run_pg_dump.assert_not_called()

    @override_settings(PG_DUMP_PATH='pg_dump')
    @patch('reportes.views.subprocess.run')
    def test_respaldo_no_se_genera_con_get(self, run_pg_dump):
        self.client.force_login(self.administrador)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 405)
        run_pg_dump.assert_not_called()

    @patch('reportes.views.glob.glob', return_value=[])
    @patch('reportes.views.shutil.which', return_value=None)
    def test_informa_si_pg_dump_no_esta_instalado(self, _which, _glob):
        self.client.force_login(self.administrador)

        response = self.client.post(self.url, follow=True)

        self.assertRedirects(response, reverse('reportes:reporte_personal'))
        self.assertContains(response, 'No se encontró pg_dump')
