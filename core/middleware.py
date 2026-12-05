# core/middleware.py — reemplazar el archivo completo

from django.shortcuts import render, redirect


class CheckActiveUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            inactive_exceptions = [
                '/logout/',
                '/static/',
                '/verificar/',
            ]
            if (
                not request.user.activo
                and not any(request.path.startswith(path) for path in inactive_exceptions)
            ):
                return render(request, 'core/cuenta_desactivada.html',
                              {'user': request.user})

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
                # Usuario temporal → solo puede ir a completar su registro
                if request.user.rol == 'temporal':
                    return redirect('autoregistro:completar_registro')

        return self.get_response(request)
