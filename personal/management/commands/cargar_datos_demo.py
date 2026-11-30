from datetime import date, datetime, time, timedelta
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone
from django.utils.crypto import get_random_string

from autoregistro.models import RegistroTemporal
from catalogos.models import (
    Cargo,
    Grado,
    TipoEstado,
    TipoFelicitacion,
    TipoSancion,
    Unidad,
)
from core.models import Usuario
from personal.models import (
    BajaPersonal,
    DestinoPolicial,
    Fallecimiento,
    FelicitacionAplicada,
    KardexDigital,
    PermisoLicencia,
    PersonalPolicial,
    SancionAplicada,
)


class Command(BaseCommand):
    help = 'Carga datos sintéticos de demostración en la base local de pruebas.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--confirmar-base-pruebas',
            action='store_true',
            help='Confirma que se autoriza insertar datos en la base local de pruebas.',
        )

    def handle(self, *args, **options):
        self._validar_destino(options['confirmar_base_pruebas'])
        self._password_demo = get_random_string(20)
        self._credenciales_nuevas = []

        with transaction.atomic():
            datos = self._crear_datos()

        self.stdout.write(self.style.SUCCESS('Carga de demostración completada.'))
        self.stdout.write(
            'Registros de demostración: '
            f'{PersonalPolicial.objects.filter(codigo_identificacion__startswith="DEMO-").count()} '
            'personas; '
            f'{KardexDigital.objects.filter(documento_referencia__startswith="DEMO-").count()} '
            'movimientos de kardex; '
            f'{PermisoLicencia.objects.filter(numero_oficio__startswith="DEMO-").count()} '
            'permisos/licencias; '
            f'{DestinoPolicial.objects.filter(numero_resolucion__startswith="DEMO-").count()} '
            'destinos; '
            f'{SancionAplicada.objects.filter(documento_referencia__startswith="DEMO-").count()} '
            'sanciones; '
            f'{FelicitacionAplicada.objects.filter(documento_referencia__startswith="DEMO-").count()} '
            'felicitaciones.'
        )

        if self._credenciales_nuevas:
            self.stdout.write(self.style.WARNING(
                'Contraseña temporal común para las cuentas nuevas (guárdala; no se volverá a mostrar): '
                f'{self._password_demo}'
            ))
            for username in self._credenciales_nuevas:
                self.stdout.write(f'  Usuario: {username}')
        self.stdout.write(
            f'Cuenta temporal registrada: {datos["temporal"].username} '
            f'({datos["registro_temporal"].get_estado_display()}).'
        )

    def _validar_destino(self, confirmado):
        if not confirmado:
            raise CommandError(
                'No se realizaron cambios. Confirma la carga con --confirmar-base-pruebas.'
            )
        if not settings.DEBUG or os.environ.get('DATABASE_URL'):
            raise CommandError(
                'La carga solo se permite con DEBUG activo y sin DATABASE_URL.'
            )

        database = connection.settings_dict
        if (
            database.get('ENGINE') != 'django.db.backends.postgresql'
            or database.get('NAME') != 'Gestion_Policial'
            or database.get('HOST') not in ('localhost', '127.0.0.1')
        ):
            raise CommandError(
                'La carga solo se permite en la base PostgreSQL local '
                'Gestion_Policial configurada para desarrollo.'
            )

    def _crear_datos(self):
        hoy = timezone.localdate()
        inicio_comision = hoy - timedelta(days=20)
        fin_comision = hoy + timedelta(days=20)

        for indice in range(1, 12):
            ci = f'999990{indice:02d}'
            codigo = f'DEMO-{indice:03d}'
            persona_por_ci = PersonalPolicial.objects.filter(ci=ci).first()
            persona_por_codigo = PersonalPolicial.objects.filter(
                codigo_identificacion=codigo
            ).first()
            usuario_por_ci = Usuario.objects.filter(username=ci).first()
            if (
                (persona_por_ci and persona_por_ci.codigo_identificacion != codigo)
                or (persona_por_codigo and persona_por_codigo.ci != ci)
                or (
                    usuario_por_ci
                    and (
                        not persona_por_ci
                        or usuario_por_ci.personal_id != persona_por_ci.pk
                    )
                )
            ):
                raise CommandError(
                    'Se encontró un registro existente que coincide con los identificadores '
                    'reservados para demostración. No se realizaron cambios.'
                )

        grado_subteniente, _ = Grado.objects.get_or_create(
            nombre='Subteniente (Demo)',
            defaults={'abreviatura': 'STTE-D', 'orden': 90},
        )
        grado_teniente, _ = Grado.objects.get_or_create(
            nombre='Teniente (Demo)',
            defaults={'abreviatura': 'TTE-D', 'orden': 91},
        )
        estado_activo, _ = TipoEstado.objects.get_or_create(
            nombre='Servicio activo (Demo)',
            defaults={'color': '#198754', 'cumple_funciones': True},
        )
        estado_licencia, _ = TipoEstado.objects.get_or_create(
            nombre='Licencia (Demo)',
            defaults={'color': '#0dcaf0', 'cumple_funciones': False},
        )
        estado_baja, _ = TipoEstado.objects.get_or_create(
            nombre='Baja (Demo)',
            defaults={'color': '#6c757d', 'cumple_funciones': False},
        )
        estado_fallecido, _ = TipoEstado.objects.get_or_create(
            nombre='Fallecido (Demo)',
            defaults={'color': '#212529', 'cumple_funciones': False},
        )

        unidad, _ = Unidad.objects.get_or_create(
            codigo='DEMO-UTEPPI',
            defaults={
                'nombre': 'Unidad de Pruebas UTEPPI',
                'descripcion': 'Unidad sintética para probar las funciones del sistema.',
                'activa': True,
                'ciudad': 'Potosí',
                'direccion': 'Dirección ficticia de demostración',
                'correo_electronico': 'unidad@demo.uteppi.test',
            },
        )
        unidad_destino, _ = Unidad.objects.get_or_create(
            codigo='DEMO-ARCHIVO',
            defaults={
                'nombre': 'Archivo Institucional (Demo)',
                'descripcion': 'Unidad sintética de destino para pruebas.',
                'activa': True,
                'ciudad': 'Potosí',
            },
        )
        unidad_comision, _ = Unidad.objects.get_or_create(
            codigo='DEMO-COMISION',
            defaults={
                'nombre': 'Comisión de Servicio (Demo)',
                'descripcion': 'Destino temporal sintético para pruebas.',
                'activa': True,
                'es_temporal': True,
                'tipo_temporal': 'comision',
                'fecha_inicio': inicio_comision,
                'fecha_fin': fin_comision,
                'ciudad': 'Sucre',
            },
        )

        cargo_comando, _ = Cargo.objects.get_or_create(
            unidad=unidad,
            nombre='Responsable de Unidad (Demo)',
            defaults={'orden': 1},
        )
        cargo_operaciones, _ = Cargo.objects.get_or_create(
            unidad=unidad,
            nombre='Operaciones (Demo)',
            defaults={'orden': 2},
        )
        cargo_administracion, _ = Cargo.objects.get_or_create(
            unidad=unidad,
            nombre='Administración (Demo)',
            defaults={'orden': 3},
        )

        admin = self._obtener_usuario(
            'demo.admin',
            rol='admin',
            first_name='Administrador',
            last_name='Demostración',
            email='demo.admin@uteppi.test',
            unidad=unidad,
            is_staff=True,
        )
        if admin.personal_id and admin.personal.codigo_identificacion != 'DEMO-011':
            raise CommandError(
                'La cuenta demo.admin ya está vinculada a otro registro de personal; '
                'no se realizaron cambios.'
            )
        oficial = self._obtener_usuario(
            'demo.oficial',
            rol='oficial_administrativo',
            first_name='Oficial',
            last_name='Administrativo Demo',
            email='demo.oficial@uteppi.test',
            unidad=unidad,
        )
        temporal = self._obtener_usuario(
            'demo.temporal',
            rol='temporal',
            first_name='Usuario',
            last_name='Temporal Demo',
            email='demo.temporal@uteppi.test',
            unidad=unidad,
        )

        datos_personal = [
            ('99999001', 'DEMO-001', 'Ana', 'Quispe', 'Rojas', 'F', grado_teniente, estado_activo, cargo_comando),
            ('99999002', 'DEMO-002', 'Luis', 'Mamani', 'Flores', 'M', grado_subteniente, estado_activo, cargo_operaciones),
            ('99999003', 'DEMO-003', 'Carla', 'Vargas', 'Choque', 'F', grado_subteniente, estado_activo, cargo_administracion),
            ('99999004', 'DEMO-004', 'Marco', 'Condori', 'Paredes', 'M', grado_subteniente, estado_activo, cargo_operaciones),
            ('99999005', 'DEMO-005', 'Elena', 'Rojas', 'Cruz', 'F', grado_teniente, estado_activo, cargo_administracion),
            ('99999006', 'DEMO-006', 'Diego', 'Flores', 'Aguilar', 'M', grado_teniente, estado_activo, cargo_operaciones),
            ('99999007', 'DEMO-007', 'Sofia', 'Lima', 'Mendoza', 'F', grado_teniente, estado_licencia, cargo_administracion),
            ('99999008', 'DEMO-008', 'Pablo', 'Choque', 'Rojas', 'M', grado_teniente, estado_licencia, cargo_operaciones),
            ('99999009', 'DEMO-009', 'Julia', 'Mendoza', 'Vega', 'F', grado_subteniente, estado_baja, cargo_administracion),
            ('99999010', 'DEMO-010', 'Andres', 'Aguilar', 'Lima', 'M', grado_subteniente, estado_fallecido, cargo_operaciones),
            ('99999011', 'DEMO-011', 'Rene', 'Administrador', 'Demo', 'M', grado_teniente, estado_activo, cargo_administracion),
        ]
        personas = []
        for indice, registro in enumerate(datos_personal, start=1):
            ci, codigo, nombres, paterno, materno, genero, grado, estado, cargo = registro
            persona, _ = PersonalPolicial.objects.get_or_create(
                ci=ci,
                defaults={
                    'codigo_identificacion': codigo,
                    'expedido': 'PT',
                    'nombres': nombres,
                    'apellido_paterno': paterno,
                    'apellido_materno': materno,
                    'fecha_nacimiento': date(1985 + indice, 1 + (indice % 12), 10 + (indice % 18)),
                    'genero': genero,
                    'grado': grado,
                    'unidad': unidad,
                    'estado_actual': estado,
                    'fecha_ingreso': date(2015 + (indice % 8), 3, 1),
                    'telefono_personal': f'700000{indice:02d}',
                    'correo_institucional': (
                        'demo.consulta@uteppi.test' if indice == 1 else None
                    ),
                    'cargo': cargo,
                    'tipo_carrera': 'servicio' if indice in (3, 7) else 'carrera',
                    'otra_profesion': (
                        'Administración de Empresas' if indice == 3
                        else 'Administración institucional' if indice == 11
                        else None
                    ),
                    'activo': True,
                },
            )
            personas.append(persona)

        if not unidad.comandante_id:
            unidad.comandante = personas[0]
            unidad.save(update_fields=['comandante'])

        admin.personal = personas[10]
        admin.save(update_fields=['personal'])

        persona_consulta = personas[0]
        usuario_consulta = Usuario.objects.get(personal=persona_consulta)
        self._activar_cuenta_demo(usuario_consulta)

        BajaPersonal.objects.get_or_create(
            personal=personas[8],
            defaults={
                'tipo_baja': 'retiro_temporal',
                'fecha_baja': hoy - timedelta(days=12),
                'motivo': 'Registro sintético para probar el flujo de baja.',
                'resolucion_tds': 'DEMO-RES-001',
                'autoridad_firma': 'Autoridad de prueba',
                'cargo_autoridad_firma': 'Dirección de prueba',
                'registrado_por': admin,
            },
        )
        Fallecimiento.objects.get_or_create(
            personal=personas[9],
            defaults={
                'fecha_fallecimiento': hoy - timedelta(days=45),
                'causa_deceso': 'Dato ficticio de demostración.',
                'numero_certificado_defuncion': 'DEMO-CERT-001',
                'entidad': 'Entidad ficticia de prueba',
                'registrado_por': admin,
            },
        )

        self._crear_movimientos(
            hoy,
            personas,
            unidad_destino,
            unidad_comision,
            grado_subteniente,
            grado_teniente,
            estado_activo,
            estado_licencia,
            admin,
            oficial,
        )
        registro_temporal, _ = RegistroTemporal.objects.get_or_create(
            usuario=temporal,
            defaults={
                'estado': 'pendiente',
                'creado_por': admin,
                'observaciones_rev': 'Registro sintético para probar el flujo de auto-registro.',
            },
        )
        return {'temporal': temporal, 'registro_temporal': registro_temporal}

    def _obtener_usuario(self, username, **defaults):
        usuario = Usuario.objects.filter(username=username).first()
        if usuario:
            if usuario.rol != defaults['rol'] or usuario.email != defaults['email']:
                raise CommandError(
                    f'El usuario {username} ya existe con datos distintos; '
                    'no se realizaron cambios.'
                )
            return usuario
        usuario = Usuario.objects.create_user(
            username=username,
            password=self._password_demo,
            **defaults,
        )
        self._credenciales_nuevas.append(username)
        return usuario

    def _activar_cuenta_demo(self, usuario):
        if usuario.has_usable_password():
            return
        usuario.set_password(self._password_demo)
        usuario.save(update_fields=['password'])
        self._credenciales_nuevas.append(usuario.username)

    def _crear_movimientos(
        self,
        hoy,
        personas,
        unidad_destino,
        unidad_comision,
        grado_anterior,
        grado_nuevo,
        estado_anterior,
        estado_nuevo,
        admin,
        oficial,
    ):
        sancion_leve, _ = TipoSancion.objects.get_or_create(
            nombre='Amonestación escrita (Demo)',
            defaults={'gravedad': 'leve', 'activo': True},
        )
        sancion_grave, _ = TipoSancion.objects.get_or_create(
            nombre='Suspensión temporal (Demo)',
            defaults={'gravedad': 'grave', 'activo': True},
        )
        felicitacion_servicio, _ = TipoFelicitacion.objects.get_or_create(
            nombre='Reconocimiento por servicio (Demo)',
            defaults={'descripcion': 'Reconocimiento sintético por servicio destacado.'},
        )
        felicitacion_merito, _ = TipoFelicitacion.objects.get_or_create(
            nombre='Reconocimiento por mérito (Demo)',
            defaults={'descripcion': 'Reconocimiento sintético por mérito.'},
        )

        destinos = [
            (
                personas[1],
                'comision',
                unidad_comision,
                'Sucre',
                hoy - timedelta(days=20),
                hoy + timedelta(days=20),
                'DEMO-DEST-001',
                'Comisión de servicio de demostración.',
            ),
            (
                personas[2],
                'asignacion',
                unidad_destino,
                'Potosí',
                hoy - timedelta(days=42),
                None,
                'DEMO-DEST-002',
                'Asignación permanente de demostración.',
            ),
        ]
        for persona, tipo, destino, lugar, inicio, fin, referencia, descripcion in destinos:
            DestinoPolicial.objects.get_or_create(
                personal=persona,
                numero_resolucion=referencia,
                defaults={
                    'tipo_destino': tipo,
                    'unidad_destino': destino,
                    'lugar_destino': lugar,
                    'fecha_inicio': inicio,
                    'fecha_fin': fin,
                    'activo': True,
                    'descripcion': descripcion,
                    'registrado_por': oficial,
                },
            )

        permisos = [
            (personas[0], 'administrativo', 50, 48, 'aprobado', 'DEMO-PERM-001'),
            (personas[3], 'medico', 35, 30, 'rechazado', 'DEMO-PERM-002'),
            (personas[4], 'vacaciones', 20, 15, 'aprobado', 'DEMO-PERM-003'),
            (personas[5], 'personal', 3, -5, 'pendiente', 'DEMO-PERM-004'),
            (personas[6], 'comision', 28, 24, 'cancelado', 'DEMO-PERM-005'),
        ]
        for persona, tipo, solicitud_hace, inicio_hace, estado, oficio in permisos:
            inicio = hoy + timedelta(days=inicio_hace)
            fin = inicio + timedelta(days=2)
            solicitado = self._fecha_historica(hoy - timedelta(days=solicitud_hace))
            fecha_aprobacion = solicitado + timedelta(days=1) if estado == 'aprobado' else None
            permiso, creado = PermisoLicencia.objects.get_or_create(
                personal=persona,
                numero_oficio=oficio,
                defaults={
                    'tipo_permiso': tipo,
                    'fecha_inicio': inicio,
                    'fecha_fin': fin,
                    'motivo': 'Solicitud sintética para probar el flujo de permisos.',
                    'estado': estado,
                    'aprobado_por': admin if estado == 'aprobado' else None,
                    'fecha_aprobacion': fecha_aprobacion,
                    'observaciones_aprobacion': (
                        'Aprobación de demostración.' if estado == 'aprobado' else ''
                    ),
                },
            )
            if creado:
                PermisoLicencia.objects.filter(pk=permiso.pk).update(fecha_solicitud=solicitado)

        sanciones = [
            (personas[1], sancion_leve, 55, 'cumplida', 'DEMO-SANC-001'),
            (personas[4], sancion_grave, 18, 'activa', 'DEMO-SANC-002'),
            (personas[5], sancion_leve, 40, 'anulada', 'DEMO-SANC-003'),
        ]
        for persona, tipo, dias, estado, referencia in sanciones:
            fecha_sancion = hoy - timedelta(days=dias)
            SancionAplicada.objects.get_or_create(
                personal=persona,
                documento_referencia=referencia,
                defaults={
                    'tipo_sancion': tipo,
                    'fecha_sancion': fecha_sancion,
                    'fecha_inicio': fecha_sancion,
                    'fecha_fin': fecha_sancion + timedelta(days=2),
                    'motivo': 'Registro sintético para probar sanciones.',
                    'estado': estado,
                    'observaciones': 'Movimiento de demostración.',
                    'registrado_por': oficial,
                },
            )

        felicitaciones = [
            (personas[0], felicitacion_servicio, 52, 'DEMO-FEL-001'),
            (personas[3], felicitacion_merito, 10, 'DEMO-FEL-002'),
        ]
        for persona, tipo, dias, referencia in felicitaciones:
            FelicitacionAplicada.objects.get_or_create(
                personal=persona,
                documento_referencia=referencia,
                defaults={
                    'tipo_felicitacion': tipo,
                    'fecha_felicitacion': hoy - timedelta(days=dias),
                    'motivo': 'Reconocimiento sintético de demostración.',
                    'observaciones': 'Registro de prueba.',
                    'registrado_por': admin,
                },
            )

        registros_kardex = [
            {
                'personal': personas[0],
                'tipo_registro': 'ascenso',
                'fecha_registro': hoy - timedelta(days=60),
                'descripcion': 'Ascenso sintético de Subteniente a Teniente.',
                'documento_referencia': 'DEMO-KARDEX-001',
                'grado_anterior': grado_anterior,
                'grado_nuevo': grado_nuevo,
            },
            {
                'personal': personas[7],
                'tipo_registro': 'estado',
                'fecha_registro': hoy - timedelta(days=25),
                'descripcion': 'Cambio sintético de estado para prueba de kardex.',
                'documento_referencia': 'DEMO-KARDEX-002',
                'estado_anterior': estado_anterior,
                'estado_nuevo': estado_nuevo,
            },
        ]
        for registro in registros_kardex:
            defaults = dict(registro)
            KardexDigital.objects.get_or_create(
                personal=registro['personal'],
                documento_referencia=registro['documento_referencia'],
                defaults=defaults,
            )

    @staticmethod
    def _fecha_historica(fecha):
        return timezone.make_aware(datetime.combine(fecha, time(10, 0)))
