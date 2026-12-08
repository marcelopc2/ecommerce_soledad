from django.urls import path
from kits import panel_views as kits
from . import promos, views

app_name = 'panel'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('ingresar/', views.login_view, name='login'),
    path('salir/', views.logout_view, name='logout'),

    path('productos/', views.products, name='products'),
    path('productos/nuevo/', views.product_form, name='product_new'),
    path('productos/<int:pk>/editar/', views.product_form, name='product_edit'),
    path('productos/<int:pk>/eliminar/', views.product_delete, name='product_delete'),
    path('productos/portada/reordenar/', views.products_reorder, name='products_reorder'),
    path('productos/<int:pk>/portada/', views.product_toggle_landing, name='product_toggle_landing'),

    path('pedidos/', views.orders, name='orders'),
    path('pedidos/<int:pk>/detalle/', views.order_detail, name='order_detail'),
    path('pedidos/<int:pk>/emitir-boleta/', views.order_invoice_issue, name='order_invoice_issue'),
    path('pedidos/<int:pk>/despachar/', views.order_shipment_dispatch, name='order_shipment_dispatch'),
    path('pedidos/<int:pk>/shipit/', views.order_enviar_shipit, name='order_enviar_shipit'),
    path('pedidos/envios-automaticos/', views.envios_ajustes, name='envios_ajustes'),
    path('pedidos/<int:pk>/eliminar/', views.order_delete, name='order_delete'),

    path('retiro-en-tienda/', views.punto_retiro, name='punto_retiro'),
    path('pedidos/<int:pk>/listo-para-retiro/', views.order_pickup_ready, name='order_pickup_ready'),
    path('pedidos/<int:pk>/retirado/', views.order_picked_up, name='order_picked_up'),

    path('kits/', kits.lotes, name='kits'),
    path('kits/lotes/nuevo/', kits.lote_nuevo, name='kit_lote_nuevo'),
    path('kits/lotes/<int:pk>/', kits.lote, name='kit_lote'),
    path('kits/lotes/<int:pk>/stickers/', kits.lote_stickers, name='kit_lote_stickers'),
    path('kits/lotes/<int:pk>/planilla/', kits.lote_planilla, name='kit_lote_planilla'),
    path('kits/lotes/<int:pk>/accion/', kits.lote_accion, name='kit_lote_accion'),
    path('kits/codigos/<int:pk>/', kits.codigo_accion, name='kit_codigo_accion'),
    path('kits/codigos/<int:pk>/qr.svg', kits.codigo_qr, name='kit_codigo_qr'),
    path('kits/cupones/', kits.cupones, name='kit_cupones'),
    path('kits/cupones/nuevo/', kits.cupones_nuevo, name='kit_cupones_nuevo'),
    path('kits/cupones/<int:pk>/', kits.cupones_lote, name='kit_cupones_lote'),
    path('kits/cupones/<int:pk>/planilla/', kits.cupones_planilla, name='kit_cupones_planilla'),
    path('kits/cupones/<int:pk>/accion/', kits.cupones_accion, name='kit_cupones_accion'),
    path('kits/cupones/cupon/<int:pk>/', kits.cupon_accion, name='kit_cupon_accion'),
    path('kits/clientes/', kits.clientes, name='kit_clientes'),
    path('kits/clientes/planilla/', kits.clientes_planilla, name='kit_clientes_planilla'),
    path('kits/manuales/', kits.manuales, name='kit_manuales'),
    path('kits/manuales/traer/', kits.manuales_traer, name='kit_manuales_traer'),
    path('kits/manuales/nuevo/', kits.manual_form, name='kit_manual_nuevo'),
    path('kits/manuales/<int:pk>/', kits.manual_form, name='kit_manual_edit'),
    path('kits/manuales/<int:pk>/eliminar/', kits.manual_eliminar, name='kit_manual_eliminar'),
    path('kits/manuales/<int:pk>/pdf/', kits.manual_pdf, name='kit_manual_pdf'),

    path('correos/', views.correos, name='correos'),
    path('correos/nuevo/', views.correo_form, name='correo_new'),
    path('correos/<int:pk>/', views.correo_detalle, name='correo_detalle'),
    path('correos/<int:pk>/editar/', views.correo_form, name='correo_edit'),
    path('correos/<int:pk>/vista-previa/', views.correo_vista_previa, name='correo_vista_previa'),
    path('correos/<int:pk>/prueba/', views.correo_prueba, name='correo_prueba'),
    path('correos/<int:pk>/enviar/', views.correo_confirmar, name='correo_confirmar'),
    path('correos/<int:pk>/cancelar/', views.correo_cancelar, name='correo_cancelar'),
    path('correos/<int:pk>/desprogramar/', views.correo_desprogramar, name='correo_desprogramar'),
    path('correos/<int:pk>/eliminar/', views.correo_eliminar, name='correo_eliminar'),
    path('correos/imagen/', views.correo_imagen, name='correo_imagen'),
    path('suscripciones/', views.suscripciones, name='suscripciones'),
    path('suscripciones/<int:pk>/cancelar/', views.suscripcion_cancelar, name='suscripcion_cancelar'),
    path('suscripciones/<int:pk>/', views.suscripcion_detalle, name='suscripcion_detalle'),
    path('suscripciones/<int:pk>/pausar/', views.suscripcion_pausar, name='suscripcion_pausar'),
    path('suscripciones/<int:pk>/reanudar/', views.suscripcion_reanudar, name='suscripcion_reanudar'),
    path('suscripciones/cobros/', views.cobros_ajustes, name='cobros_ajustes'),
    path('cupones/', views.coupons, name='coupons'),
    path('cupones/nuevo/', views.coupon_form, name='coupon_new'),
    path('cupones/<int:pk>/editar/', views.coupon_form, name='coupon_edit'),
    path('cupones/<int:pk>/estado/', views.coupon_toggle_active, name='coupon_toggle_active'),
    path('cupones/<int:pk>/eliminar/', views.coupon_delete, name='coupon_delete'),

    path('categorias/', views.categories, name='categories'),
    path('categorias/nueva/', views.category_form, name='category_new'),
    path('categorias/<int:pk>/editar/', views.category_form, name='category_edit'),
    path('categorias/<int:pk>/eliminar/', views.category_delete, name='category_delete'),
    path('categorias/<int:pk>/reordenar/', views.category_courses_reorder, name='category_courses_reorder'),

    path('cursos/', views.courses, name='courses'),
    path('cursos/reordenar/', views.courses_reorder, name='courses_reorder'),
    path('cursos/nuevo/', views.course_form, name='course_new'),
    path('cursos/<int:pk>/editar/', views.course_form, name='course_edit'),
    path('cursos/<int:pk>/eliminar/', views.course_delete, name='course_delete'),
    path('cursos/<int:pk>/mostrar/', views.course_toggle_active, name='course_toggle_active'),
    path('cursos/<int:pk>/recursos/reordenar/', views.lessons_reorder, name='lessons_reorder'),
    path('recursos/<int:pk>/editar/', views.lesson_edit, name='lesson_edit'),
    path('recursos/<int:pk>/eliminar/', views.lesson_delete, name='lesson_delete'),
    path('recursos/<int:pk>/vista-previa/', views.lesson_preview, name='lesson_preview'),
    path('recursos/<int:pk>/vista-previa/imagen/', views.lesson_preview_image, name='lesson_preview_image'),
    path('recursos/<int:pk>/vista-previa/pdf/', views.lesson_preview_pdf, name='lesson_preview_pdf'),

    path('diplomas/nuevo/', views.diploma_form, name='diploma_new'),
    path('diplomas/<int:pk>/editar/', views.diploma_form, name='diploma_edit'),
    path('diplomas/<int:pk>/eliminar/', views.diploma_delete, name='diploma_delete'),
    path('diplomas/<int:pk>/vista-previa/', views.diploma_preview, name='diploma_preview'),
    path('diplomas/<int:pk>/mostrar/', views.diploma_toggle_active, name='diploma_toggle_active'),

    path('membresias/', views.memberships, name='memberships'),
    path('membresias/nuevo/', views.membership_new, name='membership_new'),
    path('membresias/<int:pk>/detalle/', views.membership_detail, name='membership_detail'),
    path('membresias/<int:pk>/aula/', views.membership_aula, name='membership_aula'),
    path('membresias/<int:pk>/avance/', views.membership_avance, name='membership_avance'),
    path('membresias/<int:pk>/soporte/', views.membership_soporte, name='membership_soporte'),
    path('membresias/<int:pk>/nombres/', views.membership_names_update, name='membership_names_update'),
    path('membresias/<int:pk>/vencimiento/', views.membership_expiry_update, name='membership_expiry_update'),
    path('membresias/<int:pk>/pausar/', views.membership_toggle_pause, name='membership_toggle_pause'),
    path('membresias/<int:pk>/usuario/', views.membership_toggle_user, name='membership_toggle_user'),
    path('membresias/<int:pk>/eliminar/', views.membership_delete, name='membership_delete'),
    path('membresias/<int:pk>/enviar-clave/', views.membership_send_reset, name='membership_send_reset'),
    path('membresias/<int:pk>/asignar-clave/', views.membership_set_password, name='membership_set_password'),

    path('facturas/<int:pk>/pdf/', views.invoice_pdf, name='invoice_pdf'),

    path('visitas/', views.visitas, name='visitas'),
    path('accesos/', views.accesos, name='accesos'),
    path('mi-cuenta/', views.mi_cuenta, name='mi_cuenta'),
    path('mi-cuenta/quitar-foto/', views.mi_cuenta_quitar_foto, name='mi_cuenta_quitar_foto'),

    # Contenido del sitio público: una entrada de menú por sección, en vez de
    # seis pestañas dentro de un cajón llamado "Configuración". Todas apuntan a
    # la misma vista; el `tab` decide qué se edita (ver SECCIONES_CONTENIDO).
    path('portada/como-funciona/', views.configuracion, {'tab': 'pasos'}, name='cfg_pasos'),
    # "Videos" ya no existe como pantalla: la seccion "Sobre el Mundo Ingenio
    # Blocks" de la portada dejo de leer LandingVideo y ahora muestra los
    # modelos del Aula con su trailer (ver catalog.views.VitrinaModelosView).
    # La ruta se deja redirigiendo para no matar un favorito, y porque las
    # vistas de guardar/borrar un video siguen apuntando aca.
    path('portada/videos/', views.cfg_videos_legacy, name='cfg_videos'),
    path('portada/testimonios/', views.configuracion, {'tab': 'testimonios'}, name='cfg_testimonios'),
    path('portada/preguntas-frecuentes/', views.configuracion, {'tab': 'faqs'}, name='cfg_faqs'),
    path('pedidos/pagina-anterior/', views.pedidos_wordpress, name='pedidos_wordpress'),
    path('mensajes/', views.mensajes, name='mensajes'),
    path('mensajes/<int:pk>/leido/', views.mensaje_leido, name='mensaje_leido'),
    path('buscar/', views.buscar, name='buscar'),
    path('ajustes/', views.interruptores, name='interruptores'),
    path('ajustes/correos/', views.correos_interruptor, name='correos_interruptor'),
    path('ajustes/club/', views.club_interruptor, name='club_interruptor'),
    path('portada/textos/', views.textos_portada, name='textos_portada'),
    path('portada/club/', views.configuracion, {'tab': 'club'}, name='cfg_club'),
    path('portada/concurso/', views.configuracion, {'tab': 'concurso'}, name='cfg_concurso'),
    path('portada/ventana/', promos.lista, name='promos'),
    path('portada/ventana/nueva/', promos.formulario, name='promo_nueva'),
    path('portada/ventana/<int:pk>/', promos.formulario, name='promo_edit'),
    path('portada/ventana/<int:pk>/prender/', promos.prender_apagar, name='promo_prender'),
    path('portada/ventana/<int:pk>/eliminar/', promos.eliminar, name='promo_eliminar'),

    # El ritmo de entrega es del Aula, no de la portada: vive bajo Academia.
    path('academia/ritmo-de-entrega/', views.configuracion, {'tab': 'aula'}, name='cfg_aula'),

    # La antigua "Configuración" ya no existe como pantalla. Se deja la ruta
    # redirigiendo para que no muera un enlace guardado en favoritos.
    path('configuracion/', views.configuracion_legacy, name='config'),

    # Cuentas de gestión (solo superusuario)
    path('cuentas/', views.staff_users, name='staff_users'),
    path('cuentas/<int:pk>/activar/', views.staff_user_toggle, name='staff_user_toggle'),
    path('cuentas/<int:pk>/clave/', views.staff_user_password, name='staff_user_password'),
    path('cuentas/<int:pk>/eliminar/', views.staff_user_delete, name='staff_user_delete'),

    path('preguntas-frecuentes/nueva/', views.faq_form, name='faq_new'),
    path('preguntas-frecuentes/<int:pk>/editar/', views.faq_form, name='faq_edit'),
    path('preguntas-frecuentes/<int:pk>/estado/', views.faq_toggle_active, name='faq_toggle_active'),
    path('preguntas-frecuentes/<int:pk>/eliminar/', views.faq_delete, name='faq_delete'),
    path('preguntas-frecuentes/restaurar/', views.faq_restore_defaults, name='faq_restore_defaults'),

    path('concurso/ganadores/nuevo/', views.ganador_form, name='ganador_new'),
    path('concurso/ganadores/<int:pk>/editar/', views.ganador_form, name='ganador_edit'),
    path('concurso/ganadores/<int:pk>/eliminar/', views.ganador_delete, name='ganador_delete'),
    path('testimonios/nuevo/', views.testimonial_form, name='testimonial_new'),
    path('testimonios/<int:pk>/editar/', views.testimonial_form, name='testimonial_edit'),
    path('testimonios/<int:pk>/estado/', views.testimonial_toggle_active, name='testimonial_toggle_active'),
    path('testimonios/<int:pk>/eliminar/', views.testimonial_delete, name='testimonial_delete'),
    path('testimonios/restaurar/', views.testimonial_restore_defaults, name='testimonial_restore_defaults'),

    path('videos/nuevo/', views.video_form, name='video_new'),
    path('videos/<int:pk>/editar/', views.video_form, name='video_edit'),
    path('videos/<int:pk>/estado/', views.video_toggle_active, name='video_toggle_active'),
    path('videos/<int:pk>/eliminar/', views.video_delete, name='video_delete'),
    path('videos/restaurar/', views.video_restore_defaults, name='video_restore_defaults'),

    path('pasos/nuevo/', views.step_form, name='step_new'),
    path('pasos/<int:pk>/editar/', views.step_form, name='step_edit'),
    path('pasos/<int:pk>/estado/', views.step_toggle_active, name='step_toggle_active'),
    path('pasos/<int:pk>/eliminar/', views.step_delete, name='step_delete'),
    path('pasos/restaurar/', views.step_restore_defaults, name='step_restore_defaults'),
]
