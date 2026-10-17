# core/middleware.py — reemplazar el archivo completo

from django.shortcuts import render, redirect


class CheckActiveUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:

            # Rutas que NUNCA se interceptan
            excluded = [
                '/logout/',
                '/admin/',
                '/static/',
                '/autoregistro/completar/',
                '/configuracion-cuenta/',
                '/verificar/',
            ]

            if not any(request.path.startswith(p) for p in excluded):

                # 1. Usuario desactivado
                if not request.user.activo:
                    return render(request, 'core/cuenta_desactivada.html',
                                  {'user': request.user})

                # 2. Usuario temporal → solo puede ir a completar su registro
                if request.user.rol == 'temporal':
                    return redirect('autoregistro:completar_registro')

        return self.get_response(request)


class AdminScopeMiddleware:
    """Limit the admin role to its approved application sections."""

    PERSONAL_VIEWS = {
        'buscar_personal',
        'personal_list', 'personal_detail',
        'destino_list', 'destino_detail', 'destino_personal_list',
        'destino_temporal_create',
        'destino_unidad_personal_list',
        'destino_lugar_personal_list',
        'antecedentes_buscar', 'antecedentes_personal',
        'reporte_personal', 'exportar_personal_excel',
    }
    REPORT_VIEWS = {
        'reporte_personal', 'exportar_personal_excel',
        'lista_revista_preview', 'exportar_lista_revista_excel',
        'exportar_lista_revista_pdf', 'bitacora', 'exportar_bitacora_pdf',
    }
    ROLE_MANAGEMENT_VIEWS = {
        'asignar_rol_list', 'asignar_rol', 'toggle_usuario_activo',
    }
    PROFILE_DOCUMENT_VIEWS = {
        'panel', 'vista', 'pdf', 'firma_imagen',
        # La administración de la imagen de firma se realiza desde el perfil
        # del personal; no habilita el listado ni la emisión de documentos.
        'subir_firma', 'quitar_firma',
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = request.user
        if not user.is_authenticated or not user.es_administrador():
            return None

        match = request.resolver_match
        name = match.url_name if match else None
        namespace = match.namespace if match else ''
        path = request.path

        permitido = (
            name in {'dashboard', 'logout'}
            or path.startswith('/catalogos/')
            or (namespace == 'reportes' and name in self.REPORT_VIEWS)
            or (namespace == 'documentos' and name in self.PROFILE_DOCUMENT_VIEWS)
            or (namespace == '' and name in self.ROLE_MANAGEMENT_VIEWS)
            or (namespace == '' and path.startswith('/reportes/') and name in self.REPORT_VIEWS)
            or (namespace == '' and path.startswith('/personal/') and name in self.PERSONAL_VIEWS)
        )
        if permitido:
            return None

        return render(request, 'core/access_denied.html', status=403)
