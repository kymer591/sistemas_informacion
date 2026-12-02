from datetime import date
from io import BytesIO
from unittest.mock import MagicMock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image, ImageDraw
from django.urls import reverse

from catalogos.models import Cargo, Grado, TipoEstado, Unidad
from core.models import Usuario
from catalogos.models import TipoSancion
from personal.models import DestinoPolicial, PersonalPolicial, SancionAplicada

from . import firmas, seguridad, servicios, tipos
from .models import DocumentoOficial, FirmaFirmante


def _datos(unidad, **extra):
    d = dict(unidad=unidad, numero=None, fecha=date(2025, 7, 15), seccion='Secc. Stria. Gral.',
             referencia='Designación', saludo='Señora Sargento Segundo:', cuerpo='Primer párrafo.\n\nSegundo.',
             lema='Disciplina', firmante=unidad.comandante_id, firmante_nombre='My. Fulano',
             firmante_cargo='COMANDANTE', iniciales='F/x', cc_arch=True,
             firma_tipo='manuscrita')
    d.update(extra)
    return d


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.grado = Grado.objects.create(nombre='Sargento Segundo', abreviatura='Sgto. 2do.', orden=13)
        cls.unidad = Unidad.objects.create(codigo='UTEPPI', nombre='Unidad Tecnológica', ciudad='Potosí')
        cls.estado = TipoEstado.objects.create(nombre='Activo')
        cls.personal = PersonalPolicial.objects.create(
            codigo_identificacion='1', ci='1234567', nombres='Erika', apellido_paterno='Aguilar',
            apellido_materno='Mayoral', fecha_nacimiento=date(1990, 1, 1), genero='F', grado=cls.grado,
            unidad=cls.unidad, estado_actual=cls.estado, fecha_ingreso=date(2012, 1, 1))
        Unidad.objects.filter(pk=cls.unidad.pk).update(comandante=cls.personal)
        cls.unidad.refresh_from_db()
        cls.admin = Usuario.objects.create_user('adm', password='x', rol='admin')
        cls.oficial = Usuario.objects.create_user('ofi', password='x', rol='oficial_administrativo')
        cls.raso = Usuario.objects.create_user('raso', password='x', rol='usuario_autorizado')

    def emitir(self, **extra):
        datos = _datos(self.unidad, **extra)
        if isinstance(datos.get('firmante'), int):
            datos['firmante'] = PersonalPolicial.objects.get(pk=datos['firmante'])
        return servicios.emitir(tipo='designacion_cargo', personal=self.personal, origen_key='personal',
                                origen_id=self.personal.pk, datos=datos, usuario=self.oficial)


class SeguridadTests(TestCase):
    def test_codigo_formato_y_normalizacion(self):
        c = seguridad.generar_codigo()
        self.assertRegex(c, r'^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$')
        self.assertEqual(seguridad.normalizar_codigo(c.lower().replace('-', ' ')), c)
        self.assertIsNone(seguridad.normalizar_codigo('abc'))

    def test_hash_y_sello_detectan_cambios(self):
        h = seguridad.hash_contenido({'a': 1, 'b': ['x']})
        self.assertEqual(h, seguridad.hash_contenido({'b': ['x'], 'a': 1}))
        self.assertNotEqual(h, seguridad.hash_contenido({'a': 2, 'b': ['x']}))
        s = seguridad.calcular_sello('AAAA-BBBB-CCCC', h)
        self.assertTrue(seguridad.sello_valido('AAAA-BBBB-CCCC', h, s))
        self.assertFalse(seguridad.sello_valido('AAAA-BBBB-CCCD', h, s))


class EmisionTests(Base):
    def test_numeracion_correlativa_por_gestion(self):
        a, b = self.emitir(), self.emitir()
        self.assertEqual((a.numero, b.numero), (1, 2))
        self.assertEqual(a.numero_formateado, '001/2025')
        c = self.emitir(fecha=date(2026, 1, 5))
        self.assertEqual(c.numero_formateado, '001/2026')

    def test_numero_manual_repetido_falla(self):
        self.emitir(numero=9)
        with self.assertRaises(ValueError):
            self.emitir(numero=9)

    def test_codigos_unicos_e_integridad(self):
        a, b = self.emitir(), self.emitir()
        self.assertNotEqual(a.codigo, b.codigo)
        self.assertTrue(a.es_integro())

    def test_alterar_contenido_rompe_integridad(self):
        d = self.emitir()
        d.contenido['parrafos'][0] = 'Texto cambiado'
        d.save()
        d.refresh_from_db()
        self.assertFalse(d.es_integro())


class VerificacionPublicaTests(Base):
    def test_pagina_publica_ofrece_escaneo_qr_sin_login(self):
        response = self.client.get(reverse('verificar_documento'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Abrir cámara y escanear')
        self.assertContains(response, 'form-verificar')

    def test_valido_sin_login(self):
        d = self.emitir()
        r = self.client.get(reverse('verificar_documento', args=[d.codigo]))
        self.assertContains(r, 'AUTÉNTICO Y VIGENTE')
        self.assertNotContains(r, self.personal.ci)          # no se expone el CI

    def test_codigo_inexistente(self):
        r = self.client.get(reverse('verificar_documento', args=['AAAA-BBBB-CCCC']))
        self.assertContains(r, 'NO SE ENCONTRÓ')

    def test_anulado_y_alterado(self):
        d = self.emitir()
        d.estado = 'anulado'
        d.save()
        self.assertContains(self.client.get(reverse('verificar_documento', args=[d.codigo])), 'ANULADO')
        d.contenido['referencia'] = 'OTRA'
        d.save()
        self.assertContains(self.client.get(reverse('verificar_documento', args=[d.codigo])), 'NO ES CONFIABLE')

    def test_cuerpo_oculto_en_sanciones(self):
        d = self.emitir()
        d.contenido['publico_cuerpo'] = False
        d.hash_contenido = seguridad.hash_contenido(d.contenido)
        d.sello = seguridad.calcular_sello(d.codigo, d.hash_contenido)
        d.save()
        self.assertNotContains(self.client.get(reverse('verificar_documento', args=[d.codigo])), 'Primer párrafo')


class PermisosYPdfTests(Base):
    def test_pdf_requiere_rol(self):
        d = self.emitir()
        url = reverse('documentos:pdf', args=[d.pk])
        self.assertEqual(self.client.get(url).status_code, 302)            # sin login
        usuario_autorizado = Usuario.objects.create_user(
            'guardar_documentos',
            password='x',
            rol='usuario_autorizado',
            personal=self.personal,
        )
        self.client.force_login(usuario_autorizado)
        descarga = self.client.get(f'{url}?descargar=1')
        self.assertEqual(descarga.status_code, 200)
        self.assertEqual(descarga['Content-Type'], 'application/pdf')
        self.assertTrue(descarga['Content-Disposition'].startswith('attachment;'))
        d.refresh_from_db()
        self.assertEqual(d.impresiones, 0)
        self.client.force_login(self.oficial)
        r = self.client.get(url)
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertTrue(r.content.startswith(b'%PDF'))
        d.refresh_from_db()
        self.assertEqual(d.impresiones, 1)

    def test_usuario_autorizado_solo_guarda_documentos_de_su_ficha(self):
        documento_propio = self.emitir()
        otro_personal = PersonalPolicial.objects.create(
            codigo_identificacion='2',
            ci='7654321',
            nombres='María',
            apellido_paterno='Rojas',
            apellido_materno='López',
            fecha_nacimiento=date(1990, 1, 1),
            genero='F',
            grado=self.grado,
            unidad=self.unidad,
            estado_actual=self.estado,
            fecha_ingreso=date(2012, 1, 1),
        )
        documento_ajeno = servicios.emitir(
            tipo='designacion_cargo',
            personal=otro_personal,
            origen_key='personal',
            origen_id=otro_personal.pk,
            datos=_datos(self.unidad, firmante=otro_personal),
            usuario=self.oficial,
        )
        usuario_autorizado = Usuario.objects.create_user(
            'guardar_solo_propios',
            password='x',
            rol='usuario_autorizado',
            personal=self.personal,
        )
        self.client.force_login(usuario_autorizado)

        listado = self.client.get(reverse('documentos:lista'))
        self.assertEqual(listado.status_code, 200)
        self.assertContains(listado, documento_propio.codigo)
        self.assertNotContains(listado, documento_ajeno.codigo)
        self.assertContains(listado, reverse('documentos:lista'))
        self.assertContains(listado, 'Guardar PDF')

        detalle_propio = self.client.get(
            reverse('documentos:detalle', args=[documento_propio.pk])
        )
        self.assertEqual(detalle_propio.status_code, 200)
        self.assertContains(detalle_propio, 'Guardar PDF')
        self.assertEqual(
            self.client.get(reverse('documentos:detalle', args=[documento_ajeno.pk])).status_code,
            302,
        )
        self.assertEqual(
            self.client.get(
                f'{reverse("documentos:pdf", args=[documento_ajeno.pk])}?descargar=1'
            ).status_code,
            302,
        )
        self.assertEqual(
            self.client.get(
                reverse('documentos:preparar', args=['personal', self.personal.pk])
            ).status_code,
            302,
        )

    def test_usuario_autorizado_no_puede_firmar_documentos(self):
        documento = self.emitir(firma_tipo='electronica')
        usuario_autorizado = Usuario.objects.create_user(
            'sin_firma_electronica',
            password='clave-123',
            rol='usuario_autorizado',
            personal=self.personal,
        )
        self.client.force_login(usuario_autorizado)

        detalle = self.client.get(reverse('documentos:detalle', args=[documento.pk]))
        self.assertNotContains(detalle, 'Firmar electrónicamente')

        respuesta = self.client.post(
            reverse('documentos:firmar', args=[documento.pk]),
            {'password': 'clave-123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(respuesta.status_code, 400)
        documento.refresh_from_db()
        self.assertTrue(documento.firma_pendiente)
        self.assertIsNone(documento.firmado_por)

    def test_vista_previa_no_cuenta_impresion(self):
        d = self.emitir()
        self.client.force_login(self.oficial)
        self.client.get(reverse('documentos:pdf', args=[d.pk]) + '?vista=1')
        d.refresh_from_db()
        self.assertEqual(d.impresiones, 0)

    def test_solo_admin_anula(self):
        d = self.emitir()
        url = reverse('documentos:anular', args=[d.pk])
        self.client.force_login(self.oficial)
        self.client.post(url, {'motivo': 'x'})
        d.refresh_from_db()
        self.assertTrue(d.es_vigente)
        self.client.force_login(self.admin)
        respuesta = self.client.post(url, {'motivo': 'x'})
        self.assertEqual(respuesta.status_code, 302)
        d.refresh_from_db()
        self.assertEqual(d.estado, 'anulado')

    def test_preparar_y_emitir_desde_destino(self):
        dest = DestinoPolicial.objects.create(personal=self.personal, tipo_destino='asignacion', lugar_destino='Sucre',
                                              fecha_inicio=date(2025, 7, 29), descripcion='Mejor servicio')
        self.client.force_login(self.oficial)
        url = reverse('documentos:preparar', args=['destino', dest.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        post = _datos(self.unidad)
        post.update(unidad=self.unidad.pk, fecha='2025-07-29', numero='', cc_arch='on')
        r = self.client.post(url, post)
        self.assertEqual(DocumentoOficial.objects.count(), 1)
        self.assertEqual(r.status_code, 302)

    def _sancion(self):
        ts = TipoSancion.objects.create(nombre='Arresto', gravedad='leve')
        return SancionAplicada.objects.create(personal=self.personal, tipo_sancion=ts, fecha_sancion=date(2025, 1, 2),
                                              fecha_inicio=date(2025, 1, 2), motivo='inasistencia')

    def test_sancion_exige_base_legal_como_campo_aparte(self):
        sa = self._sancion()
        self.client.force_login(self.oficial)
        url = reverse('documentos:preparar', args=['sancion', sa.pk]) + '?modal=1'
        r = self.client.get(url)
        self.assertContains(r, 'Complete estos datos')            # bloque obligatorio visible
        self.assertContains(r, 'pend_base_legal')
        base = {k: v for k, v in self.client.get(url).context['form'].initial.items() if v is not None}
        post = dict(base, unidad=self.unidad.pk, fecha='2025-01-02', numero='', cc_arch='on')
        r = self.client.post(url, post)                           # sin completar el dato
        self.assertEqual(r.status_code, 400)
        self.assertEqual(DocumentoOficial.objects.count(), 0)
        post.update(pend_base_legal='Art. 10 del Reglamento Disciplinario',
                    firmante_nombre='My. Fulano', firmante_cargo='COMANDANTE')
        r = self.client.post(url, post)
        self.assertEqual(r.status_code, 200)
        doc = DocumentoOficial.objects.get()
        self.assertIn('Art. 10 del Reglamento Disciplinario', ' '.join(doc.contenido['parrafos']))
        self.assertNotIn('[[', ' '.join(doc.contenido['parrafos']))

    def test_destino_no_muestra_bloque_obligatorio(self):
        Unidad.objects.filter(pk=self.unidad.pk).update(comandante=self.personal)
        dest = DestinoPolicial.objects.create(personal=self.personal, tipo_destino='asignacion', lugar_destino='Sucre',
                                              fecha_inicio=date(2025, 7, 29), descripcion='x')
        self.client.force_login(self.oficial)
        r = self.client.get(reverse('documentos:preparar', args=['destino', dest.pk]) + '?modal=1')
        self.assertNotContains(r, 'Complete estos datos')

    def test_no_emite_con_marca_sin_resolver(self):
        dest = DestinoPolicial.objects.create(personal=self.personal, tipo_destino='asignacion', lugar_destino='Sucre',
                                              fecha_inicio=date(2025, 7, 29), descripcion='x')
        self.client.force_login(self.oficial)
        post = _datos(self.unidad)
        post.update(unidad=self.unidad.pk, fecha='2025-07-29', numero='', cuerpo='Base legal [[algo]]')
        self.client.post(reverse('documentos:preparar', args=['destino', dest.pk]), post)
        self.assertEqual(DocumentoOficial.objects.count(), 0)


class PerfilModalTests(Base):
    def _destino(self):
        return DestinoPolicial.objects.create(personal=self.personal, tipo_destino='asignacion', lugar_destino='Sucre',
                                              fecha_inicio=date(2025, 7, 29), descripcion='Mejor servicio')

    def test_panel_del_perfil_lista_registros_y_emitidos(self):
        self._destino()
        self.client.force_login(self.oficial)
        r = self.client.get(reverse('documentos:panel', args=[self.personal.pk]))
        self.assertContains(r, 'Sucre')
        self.assertContains(r, 'Emitir')
        d = self.emitir()
        r = self.client.get(reverse('documentos:panel', args=[self.personal.pk]))
        self.assertContains(r, d.codigo)

    def test_panel_denegado_a_usuario_autorizado(self):
        self.client.force_login(self.raso)
        self.assertEqual(self.client.get(reverse('documentos:panel', args=[self.personal.pk])).status_code, 403)

    def test_emitir_desde_modal_devuelve_json(self):
        dest = self._destino()
        self.client.force_login(self.oficial)
        url = reverse('documentos:preparar', args=['destino', dest.pk]) + '?modal=1'
        self.assertContains(self.client.get(url), 'formMemo')                 # parcial, sin la página completa
        post = _datos(self.unidad)
        post.update(unidad=self.unidad.pk, fecha='2025-07-29', numero='', cc_arch='on')
        r = self.client.post(url, post)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['ok'])
        self.assertEqual(DocumentoOficial.objects.count(), 1)

    def test_modal_con_error_devuelve_400_con_formulario(self):
        dest = self._destino()
        self.client.force_login(self.oficial)
        url = reverse('documentos:preparar', args=['destino', dest.pk]) + '?modal=1'
        post = _datos(self.unidad, cuerpo='Falta [COMPLETAR: algo]')
        post.update(unidad=self.unidad.pk, fecha='2025-07-29', numero='')
        r = self.client.post(url, post)
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, 'COMPLETAR', status_code=400)

    def test_vista_modal_del_documento(self):
        d = self.emitir()
        self.client.force_login(self.oficial)
        self.assertContains(self.client.get(reverse('documentos:vista', args=[d.pk])), 'Imprimir')


class FirmaElectronicaTests(Base):
    def setUp(self):
        # el comandante de la unidad es 'personal' y tiene su propia cuenta (sin rol de oficial)
        Unidad.objects.filter(pk=self.unidad.pk).update(comandante=self.personal)
        self.unidad.refresh_from_db()
        self.cmd = Usuario.objects.create_user(
            'cmd',
            password='clave-123',
            rol='oficial_administrativo',
            personal=self.personal,
        )

    def pendiente(self):
        return self.emitir(firma_tipo='electronica')

    def test_electronica_exige_comandante_en_la_unidad(self):
        Unidad.objects.filter(pk=self.unidad.pk).update(comandante=None)
        dest = DestinoPolicial.objects.create(personal=self.personal, tipo_destino='asignacion', lugar_destino='Sucre',
                                              fecha_inicio=date(2025, 7, 29), descripcion='x')
        self.client.force_login(self.oficial)
        post = _datos(self.unidad, firma_tipo='electronica')
        post.update(unidad=self.unidad.pk, fecha='2025-07-29', numero='')
        r = self.client.post(reverse('documentos:preparar', args=['destino', dest.pk]) + '?modal=1', post)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(DocumentoOficial.objects.count(), 0)

    def test_queda_pendiente_y_toma_el_firmante_de_la_ficha(self):
        d = self.pendiente()
        self.assertTrue(d.firma_pendiente)
        self.assertEqual(d.contenido['firmante']['personal_id'], self.personal.pk)
        self.assertIn('Aguilar', d.contenido['firmante']['nombre'])        # sale de la ficha, no de lo escrito
        self.assertTrue(d.es_integro())

    def test_pendiente_no_se_imprime_pero_si_se_previsualiza(self):
        d = self.pendiente()
        self.client.force_login(self.oficial)
        self.assertEqual(self.client.get(reverse('documentos:pdf', args=[d.pk])).status_code, 409)
        self.assertEqual(self.client.get(reverse('documentos:pdf', args=[d.pk]) + '?vista=1').status_code, 200)
        d.refresh_from_db()
        self.assertEqual(d.impresiones, 0)

    def test_solo_el_firmante_firma_con_su_contrasena(self):
        d = self.pendiente()
        url = reverse('documentos:firmar', args=[d.pk])
        self.client.force_login(self.oficial)                              # emite, pero NO es el firmante
        self.assertEqual(self.client.post(url, {'password': 'x'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 400)
        self.client.force_login(self.cmd)
        r = self.client.post(url, {'password': 'mala'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r.status_code, 400)
        d.refresh_from_db()
        self.assertTrue(d.firma_pendiente)
        r = self.client.post(
            url,
            {'password': 'clave-123'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(r.status_code, 200)
        d.refresh_from_db()
        self.assertTrue(d.firmado_electronicamente)
        self.assertEqual(d.firmado_por, self.cmd)
        self.assertTrue(d.es_integro())

    def test_tras_firmar_se_imprime_y_la_verificacion_lo_refleja(self):
        d = self.pendiente()
        url_v = reverse('verificar_documento', args=[d.codigo])
        self.assertContains(self.client.get(url_v), 'PENDIENTE DE FIRMA')
        servicios.firmar_documento(d, self.cmd)
        self.assertContains(self.client.get(url_v), 'AUTÉNTICO Y VIGENTE')
        self.client.force_login(self.oficial)
        r = self.client.get(reverse('documentos:pdf', args=[d.pk]))
        self.assertEqual(r.status_code, 200)

    def test_alterar_la_firma_la_invalida(self):
        d = self.pendiente()
        servicios.firmar_documento(d, self.cmd)
        d.refresh_from_db()
        d.sello_firma = 'AAAAAAAAAAAAAAAA'
        d.save()
        self.assertFalse(d.es_integro())
        self.assertContains(self.client.get(reverse('verificar_documento', args=[d.codigo])), 'NO ES CONFIABLE')

    def test_oficial_vinculado_ve_documentos_emitidos(self):
        d = self.pendiente()
        otro = self.emitir()
        self.client.force_login(self.cmd)
        r = self.client.get(reverse('documentos:lista'))
        self.assertContains(r, d.codigo)
        self.assertContains(r, otro.codigo)
        self.assertEqual(self.client.get(reverse('documentos:detalle', args=[otro.pk])).status_code, 200)

    def test_firma_en_blanco_no_requiere_nada(self):
        d = self.emitir()
        self.assertEqual(d.firma_tipo, 'manuscrita')
        self.assertFalse(d.firma_pendiente)
        self.client.force_login(self.oficial)
        self.assertEqual(self.client.get(reverse('documentos:pdf', args=[d.pk])).status_code, 200)


def _foto_firma():
    im = Image.new('RGB', (600, 240), (250, 250, 250))
    d = ImageDraw.Draw(im)
    d.line([(40, 180), (150, 60), (240, 190), (380, 50), (560, 170)], fill=(20, 40, 150), width=8)
    b = BytesIO()
    im.save(b, 'JPEG')
    return SimpleUploadedFile('firma.jpg', b.getvalue(), content_type='image/jpeg')


class ImagenFirmaTests(Base):
    def setUp(self):
        Unidad.objects.filter(pk=self.unidad.pk).update(comandante=self.personal)
        self.unidad.refresh_from_db()
        self.cmd = Usuario.objects.create_user('cmd', password='clave-123', rol='usuario_autorizado', personal=self.personal)
        self.url_subir = reverse('documentos:subir_firma', args=[self.personal.pk])

    def test_solo_admin_sube_y_ve_la_imagen(self):
        self.client.force_login(self.oficial)
        self.assertEqual(self.client.post(self.url_subir, {'imagen': _foto_firma()}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.url_subir, {'imagen': _foto_firma()}).status_code, 200)
        f = FirmaFirmante.objects.get(personal=self.personal)
        self.assertTrue(bytes(f.imagen_png).startswith(b'\x89PNG'))          # se guarda normalizada en PNG
        self.assertEqual(self.client.get(reverse('documentos:firma_imagen', args=[self.personal.pk])).status_code, 200)
        self.client.force_login(self.oficial)
        self.assertEqual(self.client.get(reverse('documentos:firma_imagen', args=[self.personal.pk])).status_code, 403)

    def test_rechaza_archivos_que_no_son_imagen(self):
        self.client.force_login(self.admin)
        malo = SimpleUploadedFile('x.png', b'no soy una imagen', content_type='image/png')
        r = self.client.post(self.url_subir, {'imagen': malo})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(FirmaFirmante.objects.count(), 0)

    def test_rechaza_imagenes_de_muchos_pixeles_antes_de_decodificar(self):
        imagen = MagicMock(format='PNG', width=firmas.MAX_PIXELES + 1, height=1)
        with patch('documentos.firmas.Image.open', return_value=imagen):
            with self.assertRaisesRegex(ValueError, 'demasiados píxeles'):
                firmas.normalizar_firma(b'png')
        imagen.load.assert_not_called()

    def test_la_imagen_sale_en_el_documento_firmado_y_queda_fija(self):
        self.client.force_login(self.admin)
        self.client.post(self.url_subir, {'imagen': _foto_firma()})
        d = self.emitir(firma_tipo='electronica')
        servicios.firmar_documento(d, self.cmd)
        d.refresh_from_db()
        self.assertTrue(d.firma_png)
        self.assertTrue(d.es_integro())
        # reemplazar la imagen después NO cambia el documento ya firmado
        original = bytes(d.firma_png)
        self.client.post(self.url_subir, {'imagen': _foto_firma()})
        d.refresh_from_db()
        self.assertEqual(bytes(d.firma_png), original)
        self.client.force_login(self.oficial)
        self.assertEqual(self.client.get(reverse('documentos:pdf', args=[d.pk])).status_code, 200)

    def test_cambiar_la_imagen_guardada_invalida_la_firma(self):
        self.client.force_login(self.admin)
        self.client.post(self.url_subir, {'imagen': _foto_firma()})
        d = self.emitir(firma_tipo='electronica')
        servicios.firmar_documento(d, self.cmd)
        d.refresh_from_db()
        d.firma_png = b'otra imagen'
        d.save()
        self.assertFalse(d.es_integro())

    def test_sin_imagen_se_firma_igual_solo_con_sello(self):
        d = self.emitir(firma_tipo='electronica')
        servicios.firmar_documento(d, self.cmd)
        d.refresh_from_db()
        self.assertFalse(d.firma_png)
        self.assertTrue(d.es_integro())


class VariosFirmantesTests(Base):
    """El administrador aplica la firma al emitir, y el responsable puede ser otra persona (no solo el comandante)."""

    def setUp(self):
        Unidad.objects.filter(pk=self.unidad.pk).update(comandante=self.personal)
        self.unidad.refresh_from_db()
        cargo_encargada = Cargo.objects.create(unidad=self.unidad, nombre='Encargada', orden=1)
        self.otro = PersonalPolicial.objects.create(
            codigo_identificacion='2', ci='7654321', nombres='Luis', apellido_paterno='Mamani', apellido_materno='Quispe',
            fecha_nacimiento=date(1985, 5, 5), genero='M', grado=self.grado, unidad=self.unidad,
            estado_actual=self.estado, fecha_ingreso=date(2010, 1, 1), cargo=cargo_encargada)
        self.dest = DestinoPolicial.objects.create(personal=self.personal, tipo_destino='asignacion', lugar_destino='Sucre',
                                                   fecha_inicio=date(2025, 7, 29), descripcion='x')
        self.url = reverse('documentos:preparar', args=['destino', self.dest.pk]) + '?modal=1'

    def _subir(self, personal):
        self.client.force_login(self.admin)
        self.client.post(reverse('documentos:subir_firma', args=[personal.pk]), {'imagen': _foto_firma()})

    def _post(self, **extra):
        post = _datos(self.unidad)
        post.update(unidad=self.unidad.pk, fecha='2025-07-29', numero='', cc_arch='on')
        post.update(extra)
        return post

    def test_oficial_administrativo_aplica_la_firma_al_emitir(self):
        self._subir(self.personal)
        self.client.force_login(self.oficial)
        r = self.client.post(self.url, self._post(firma_tipo='electronica', firmante=self.personal.pk, aplicar_ahora='on'))
        self.assertEqual(r.status_code, 200)
        d = DocumentoOficial.objects.get()
        self.assertTrue(d.firmado_electronicamente)
        self.assertEqual(d.firmado_por, self.oficial)
        self.assertTrue(d.firma_png)
        self.assertTrue(d.es_integro())

    def test_oficial_sin_marcar_aplicar_ahora_deja_pendiente(self):
        self._subir(self.personal)
        Usuario.objects.create_user('cmd', password='x', rol='usuario_autorizado', personal=self.personal)
        self.client.force_login(self.oficial)
        self.client.post(self.url, self._post(firma_tipo='electronica', firmante=self.personal.pk))
        self.assertTrue(DocumentoOficial.objects.get().firma_pendiente)

    def test_aplicar_ahora_exige_imagen_cargada(self):
        self.client.force_login(self.oficial)
        r = self.client.post(self.url, self._post(firma_tipo='electronica', firmante=self.personal.pk, aplicar_ahora='on'))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(DocumentoOficial.objects.count(), 0)

    def test_oficial_administrativo_puede_aplicar_una_firma_ya_cargada(self):
        self._subir(self.personal)                                           # la sube el administrador
        self.client.force_login(self.oficial)
        r = self.client.post(self.url, self._post(firma_tipo='electronica', firmante=self.personal.pk, aplicar_ahora='on'))
        self.assertEqual(r.status_code, 200)
        d = DocumentoOficial.objects.get()
        self.assertTrue(d.firmado_electronicamente)
        self.assertEqual(d.firmado_por, self.oficial)
        self.assertEqual(self.client.get(reverse('documentos:pdf', args=[d.pk])).status_code, 200)   # lo imprime

    def test_oficial_imprime_tambien_en_blanco(self):
        self.client.force_login(self.oficial)
        self.client.post(self.url, self._post(firma_tipo='manuscrita'))
        d = DocumentoOficial.objects.get()
        self.assertEqual(self.client.get(reverse('documentos:pdf', args=[d.pk])).status_code, 200)

    def test_oficial_no_puede_subir_quitar_ver_firmas_ni_anular(self):
        self._subir(self.personal)
        self.client.force_login(self.admin)
        d = DocumentoOficial.objects.create(
            unidad=self.unidad, gestion=2025, numero=1, tipo='destino', contenido={'a': 1}, hash_contenido='x',
            codigo='AAAA-BBBB-CCCC', sello='x')
        self.client.force_login(self.oficial)
        self.assertEqual(self.client.post(reverse('documentos:subir_firma', args=[self.personal.pk]),
                                          {'imagen': _foto_firma()}).status_code, 403)
        self.assertEqual(self.client.post(reverse('documentos:quitar_firma', args=[self.personal.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('documentos:firma_imagen', args=[self.personal.pk])).status_code, 403)
        self.client.post(reverse('documentos:anular', args=[d.pk]), {'motivo': 'x'})
        d.refresh_from_db()
        self.assertTrue(d.es_vigente)
        self.assertEqual(FirmaFirmante.objects.count(), 1)                   # la firma sigue ahí

    def test_pendiente_exige_que_el_responsable_tenga_cuenta(self):
        self._subir(self.otro)                                               # tiene imagen pero no cuenta de usuario
        self.client.force_login(self.oficial)
        r = self.client.post(self.url, self._post(firma_tipo='electronica', firmante=self.otro.pk))
        self.assertEqual(r.status_code, 400)

    def test_el_responsable_puede_ser_otra_persona(self):
        self._subir(self.otro)
        self.client.force_login(self.oficial)
        r = self.client.post(self.url, self._post(firma_tipo='electronica', firmante=self.otro.pk, aplicar_ahora='on',
                                                  firmante_cargo='JEFE DE SECCIÓN'))
        self.assertEqual(r.status_code, 200)
        d = DocumentoOficial.objects.get()
        self.assertIn('Mamani', d.contenido['firmante']['nombre'])
        self.assertIn('ENCARGADA', d.contenido['firmante']['cargo'])
        self.assertEqual(d.contenido['firmante']['personal_id'], self.otro.pk)
        self.assertTrue(d.firmado_electronicamente)

    def test_firma_en_blanco_con_otro_responsable_escrito_a_mano(self):
        self.client.force_login(self.oficial)
        r = self.client.post(self.url, self._post(firma_tipo='manuscrita', firmante=self.personal.pk,
                                                   firmante_nombre='Cap. Fulano de Tal'))
        self.assertEqual(r.status_code, 200)
        d = DocumentoOficial.objects.get()
        self.assertIn('Aguilar', d.contenido['firmante']['nombre'])
        self.assertFalse(d.firma_pendiente)

    def test_el_listado_muestra_la_gestion_de_firmas_solo_al_admin(self):
        self._subir(self.personal)
        respuesta_admin = self.client.get(reverse('documentos:lista'))
        self.assertEqual(respuesta_admin.status_code, 200)
        self.assertContains(respuesta_admin, 'Firmas electrónicas (imágenes)')
        self.client.force_login(self.oficial)
        self.assertNotContains(self.client.get(reverse('documentos:lista')), 'Firmas electrónicas (imágenes)')

    def test_la_verificacion_dice_si_la_aplico_la_administracion(self):
        self._subir(self.personal)
        self.client.force_login(self.oficial)
        self.client.post(self.url, self._post(firma_tipo='electronica', firmante=self.personal.pk, aplicar_ahora='on'))
        d = DocumentoOficial.objects.get()
        self.assertContains(self.client.get(reverse('verificar_documento', args=[d.codigo])), 'por la administración del sistema')


class TiposTests(TestCase):
    def test_fechas(self):
        self.assertEqual(tipos.fecha_larga(date(2025, 7, 15)), '15 de julio de 2025')
        self.assertEqual(tipos.fecha_con_dia(date(2023, 11, 16)), 'jueves 16 de noviembre de 2023')
        self.assertEqual(tipos.siguiente_dia_habil(date(2023, 12, 28)), date(2023, 12, 29))     # jue -> vie
        self.assertEqual(tipos.siguiente_dia_habil(date(2023, 12, 29)), date(2024, 1, 1))       # vie -> lun
