from django.urls import path, re_path

from . import views

app_name = 'kits'

urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('manuales/', views.biblioteca, name='biblioteca'),
    path('manuales/<int:pk>/', views.ver, name='ver'),
    path('entrar/<str:token>/', views.entrar, name='entrar'),
    path('salir/', views.salir, name='salir'),
    # Va al final: el código del QR (8 letras y números, con o sin guion).
    re_path(r'^(?P<codigo>[A-Za-z0-9-]{8,10})/?$', views.codigo, name='codigo'),
]
