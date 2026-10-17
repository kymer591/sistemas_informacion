from django.urls import path

from . import views

app_name = 'documentos'

urlpatterns = [
    path('', views.lista, name='lista'),
    path('nuevo/<str:origen>/<int:pk>/', views.preparar, name='preparar'),
    path('personal/<int:personal_pk>/panel/', views.panel_perfil, name='panel'),
    path('personal/<int:personal_pk>/firma/subir/', views.subir_firma, name='subir_firma'),
    path('personal/<int:personal_pk>/firma/quitar/', views.quitar_firma, name='quitar_firma'),
    path('personal/<int:personal_pk>/firma/imagen/', views.ver_firma, name='firma_imagen'),
    path('<int:pk>/vista/', views.vista_documento, name='vista'),
    path('<int:pk>/', views.detalle, name='detalle'),
    path('<int:pk>/pdf/', views.pdf_documento, name='pdf'),
    path('<int:pk>/firmar/', views.firmar, name='firmar'),
    path('<int:pk>/anular/', views.anular, name='anular'),
]
