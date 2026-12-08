import logging
import uuid
from datetime import timedelta
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse
from django.conf import settings
from django.utils import timezone
from catalog.models import Product
from . import coupons
from .models import Order
from .orders import build_order_from_request
from .services import create_webpay_transaction, commit_webpay_transaction
from invoicing.services import issue_invoice_for_order
from lms.services import grant_access_for_order
from core.emails import enviar_email, formato_clp

# Va al archivo pagos.log, separado del log general: es el rastro que permite
# reconstruir qué pasó cuando alguien reclama "pagué y no me llegó nada".
log = logging.getLogger('ingenioblocks.pagos')


def _entregar_compra(order):
    """Emite la boleta, otorga el acceso al LMS y avisa por correo de una orden ya pagada.

    Cada paso va en su propio try: que falle uno no puede impedir los demás.
    La orden ya está en PAID y guardada antes de llegar acá, así que un fallo
    de estos deja la venta registrada y recuperable a mano desde el panel.
    """
    # Primero el n.º de pedido: lo usan la boleta, los correos y Shipit.
    try:
        from payments.models import asignar_numero
        asignar_numero(order)
    except Exception:
        log.exception('No se pudo numerar la orden %s', order.order_id)

    try:
        issue_invoice_for_order(order)
    except Exception:
        log.exception('Falló la emisión de boleta de la orden %s', order.order_id)

    membership = None
    try:
        membership = grant_access_for_order(order)
    except Exception:
        log.exception('Falló el otorgamiento de acceso de la orden %s', order.order_id)

    # Kit del convenio: acceso a los manuales de Kits promoción (no al Aula).
    try:
        from kits.servicios import acceso_por_compra
        acceso_por_compra(order)
    except Exception:
        log.exception('Falló el acceso a los manuales del kit de la orden %s', order.order_id)

    try:
        _send_order_confirmation(order, tiene_acceso=membership is not None)
    except Exception:
        log.exception('Falló el correo de confirmación de la orden %s', order.order_id)

    # El despacho a Shipit, como hacía el WordPress. Si falla, el pedido queda
    # con el error a la vista en el panel y se reintenta con un botón.
    try:
        from shipments.models import AjustesEnvios
        from shipments.services import enviar_pedido_a_shipit
        if AjustesEnvios.obtener().enviar_a_shipit_al_pagar:
            enviar_pedido_a_shipit(order)
    except Exception:
        log.exception('Falló el envío a Shipit de la orden %s', order.order_id)

    # Al final, para que el aviso ya diga si salió la boleta y cómo se entrega.
    try:
        _avisar_a_la_tienda(order)
    except Exception:
        log.exception('Falló el aviso a la tienda de la orden %s', order.order_id)


def _avisar_a_la_tienda(order):
    """Correo a la tienda por cada compra y cada renovación.

    Como el "Nuevo pedido" que mandaba WooCommerce: el equipo tiene el correo
    siempre abierto y no siempre el panel. Responderlo le llega al cliente.
    """
    from django.utils import timezone as tz
    s = order.suscripcion
    inicial = getattr(order, 'suscripcion_iniciada', None)
    if s is not None:
        tipo = 'Renovación automática'
        explicacion = f'Se cobró la suscripción de {order.customer_name or order.customer_email}.'
    elif inicial is not None:
        tipo = 'Nueva suscripción'
        explicacion = 'Compra con cobro automático: desde ahora se le cobra solo.'
    else:
        tipo = 'Nueva compra'
        explicacion = 'Entró una compra en la tienda.'

    sus = s or inicial
    detalle_sus = ''
    if sus is not None:
        cada = 'al mes' if sus.cada_meses == 1 else f'cada {sus.cada_meses} meses'
        detalle_sus = (f'{formato_clp(sus.monto)} {cada} con {sus.medio_de_pago}. '
                       f'Próximo cobro: {sus.proximo_cobro:%d-%m-%Y}.')

    shipment = getattr(order, 'shipment', None)
    if order.es_retiro:
        entrega = 'Retiro en tienda'
    elif shipment is not None:
        entrega = f'Despacho {shipment.courier} ({formato_clp(shipment.shipping_cost)}) a {shipment.commune}'
    else:
        entrega = 'Digital (Aula Virtual)'

    factura = getattr(order, 'invoice', None)
    if factura is not None and factura.status == 'ISSUED':
        boleta = f'Emitida, folio {factura.folio}'
    else:
        boleta = 'Pendiente (revisar en el panel)'

    membresia = None
    try:
        from lms.models import Membership
        membresia = Membership.objects.filter(user__email__iexact=order.customer_email).first()
    except Exception:
        pass

    cliente = order.customer_name or order.customer_email
    enviar_email(
        'pedido_interno',
        asunto=f'{tipo} · {cliente} · {formato_clp(order.total_amount)}',
        destinatarios=[settings.CONTACT_EMAIL],
        contexto={
            'tipo': tipo,
            'explicacion': explicacion,
            'numero_pedido': order.numero_pedido,
            'fecha': tz.localtime(order.created_at).strftime('%d-%m-%Y %H:%M'),
            'cliente': cliente,
            'email': order.customer_email,
            'telefono': order.customer_phone,
            'alumno': order.student_name or (membresia.student_name if membresia else ''),
            'productos': [{'nombre': i.name, 'precio': formato_clp(i.subtotal)} for i in order.items.all()],
            'descuento': formato_clp(order.discount_amount) if order.discount_amount else '',
            'cupon': order.coupon.code if order.coupon_id else '',
            'entrega': entrega,
            'medio_pago': order.get_pasarela_display() or '—',
            'boleta': boleta,
            'total': formato_clp(order.total_amount),
            'suscripcion': detalle_sus,
            'link': f'{settings.BACKEND_PUBLIC_URL or settings.FRONTEND_URL}/gestion/pedidos/{order.pk}/detalle/',
        },
        reply_to=[order.customer_email],
    )


def _send_order_confirmation(order, tiene_acceso):
    """Correo con el detalle del pedido. El de 'bienvenida'/'acceso_extendido'
    (definir clave o ir a mis cursos) ya lo manda grant_access_for_order aparte;
    este es el resumen de qué se compró y cuánto se pagó."""
    shipment = getattr(order, 'shipment', None)
    productos = [
        {'nombre': item.name, 'precio': formato_clp(item.subtotal)}
        for item in order.items.all()
    ] or [
        {'nombre': p.name, 'precio': formato_clp(p.price)}
        for p in order.products.all()
    ]
    tiene_envio = bool(shipment and shipment.shipping_cost)
    # Con retiro en tienda no hay despacho que anunciar, y decir "te avisamos
    # cuando lo despachemos" mandaría a la persona a esperar un paquete que
    # nunca va a salir. Se le dice lo que sí va a pasar: que la avisaremos
    # cuando pueda pasar a buscarlo.
    es_retiro = order.es_retiro
    # Kit del convenio: no hay Aula; el botón lleva a los manuales del kit
    # (el código para entrar llega en otro correo, ver kits.servicios).
    es_convenio = order.products.filter(solo_convenio=True).exists()
    if es_convenio:
        from kits.servicios import url_base
        link = url_base() + '/'
    else:
        link = f'{settings.FRONTEND_URL}/mis-cursos'
    enviar_email(
        'compra_confirmada',
        asunto='Confirmación de tu compra · Ingenio Blocks',
        destinatarios=[order.customer_email],
        contexto={
            'numero_pedido': order.numero_pedido,
            'productos': productos,
            'envio_costo': formato_clp(shipment.shipping_cost) if tiene_envio else '',
            'envio_courier': shipment.courier if tiene_envio else '',
            'total': formato_clp(order.total_amount),
            'tiene_envio': tiene_envio,
            'es_retiro': es_retiro,
            'tiene_acceso': tiene_acceso,
            'es_convenio': es_convenio,
            'link': link,
        },
    )

class CreateWebpayTransactionView(APIView):
    """Pago único con Webpay Plus (el kit, los packs).

    Una suscripción no puede ir por acá: Webpay Plus no deja la tarjeta
    guardada para volver a cobrar. Esa va por Oneclick.
    """
    throttle_scope = 'payment'

    def post(self, request):
        if _trae_suscripcion(request.data):
            return Response(
                {'error': 'Este producto es una suscripción y se paga registrando la tarjeta.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Arma la orden (+ envío si corresponde) y valida el costo de envío en el servidor.
        order, error = build_order_from_request(request.data, user=request.user)
        if error:
            return Response({'error': error}, status=status.HTTP_400_BAD_REQUEST)

        # Configurar URL de retorno (a este mismo servidor de Django)
        # request.build_absolute_uri() asegura que se incluye el dominio correcto (ej. http://127.0.0.1:8000)
        return_url = request.build_absolute_uri(reverse('webpay-commit'))

        # Llamar a Transbank
        try:
            response = create_webpay_transaction(
                buy_order=str(order.order_id)[:26], # TBK buy_order max length is 26
                session_id=str(order.id),
                amount=int(order.total_amount),
                return_url=return_url
            )
            
            # response contiene { "url": "https://webpay3gint...", "token": "..." }
            order.tbk_token = response['token']
            order.pasarela = Order.WEBPAY
            order.save()
            
            return Response({
                'url': response['url'],
                'token': response['token']
            })
        except Exception:
            # El detalle va al log, no al navegador: str(e) de la SDK de
            # Transbank puede traer credenciales y rutas internas.
            log.exception('No se pudo iniciar el pago Webpay de la orden %s', order.order_id)
            return Response(
                {'error': 'No pudimos conectar con Webpay. Intenta nuevamente en unos minutos.'},
                status=status.HTTP_502_BAD_GATEWAY,
            )

class CommitWebpayTransactionView(APIView):
    """
    Este endpoint recibe la redirección de Transbank después del pago.
    En Transbank Webpay Plus, la redirección puede ser GET o POST dependiendo de si el pago se anuló o aceptó.
    """
    def get(self, request):
        return self.process_commit(request)

    def post(self, request):
        return self.process_commit(request)

    def process_commit(self, request):
        """Los cuatro regresos posibles desde Webpay (manual de validación):

        - solo token_ws: pago terminado -> se confirma (commit).
        - solo TBK_TOKEN (+ TBK_ORDEN_COMPRA, TBK_ID_SESION): el cliente anuló
          en el formulario. NO se confirma.
        - token_ws Y TBK_TOKEN: hubo un error en el formulario y el cliente
          apretó "intentar nuevamente". NO se confirma.
        - sin ningún token, solo TBK_ORDEN_COMPRA y TBK_ID_SESION: se le acabó
          el tiempo (5 min sin hacer nada). NO se confirma.
        """
        datos = request.POST if request.method == 'POST' else request.GET
        token_ws = datos.get('token_ws') or request.GET.get('token_ws')
        tbk_token = datos.get('TBK_TOKEN') or request.GET.get('TBK_TOKEN')
        orden_tbk = datos.get('TBK_ORDEN_COMPRA') or request.GET.get('TBK_ORDEN_COMPRA')
        sesion = datos.get('TBK_ID_SESION') or request.GET.get('TBK_ID_SESION')

        if not token_ws or tbk_token:
            order = _orden_webpay_abandonada(token_ws or tbk_token, orden_tbk, sesion)
            motivo = 'error' if (token_ws and tbk_token) else 'aborted'
            if order is not None and order.status == 'PENDING':
                order.status = 'FAILED'
                order.save(update_fields=['status', 'updated_at'])
                log.info('Orden %s sin pagar por Webpay (%s)', order.order_id,
                         'error en el formulario' if motivo == 'error'
                         else 'anulada' if tbk_token else 'tiempo agotado')
            return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason={motivo}')

        # La fila queda bloqueada mientras se confirma: si el navegador vuelve
        # dos veces (recarga, doble envío), la segunda espera y encuentra la
        # orden ya pagada en vez de confirmar otra vez.
        entregar = False
        with transaction.atomic():
            order = Order.objects.select_for_update().filter(tbk_token=token_ws).first()
            if order is None:
                return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason=invalid_token')
            if order.status == 'PAID':
                return redirect(f'{settings.FRONTEND_URL}/checkout/success?order={order.order_id}')
            if order.status != 'PENDING':
                return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason=rejected')

            # OJO: commit es la llamada que COBRA. Si lanza una excepción no
            # sabemos de qué lado quedó, y el token es de un solo uso: la orden
            # queda en REVIEW y no en FAILED, para revisarla contra el portal.
            try:
                response = commit_webpay_transaction(token_ws)
            except Exception:
                order.status = 'REVIEW'
                order.save(update_fields=['status', 'updated_at'])
                log.exception(
                    'REVISAR A MANO: el commit de Webpay falló para la orden %s '
                    '(token %s, monto %s). Puede haberse cobrado igual: confirmar en '
                    'el portal de Transbank antes de decidir.',
                    order.order_id, token_ws, order.total_amount,
                )
                return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason=error')

            if response.get('status') == 'AUTHORIZED' and response.get('response_code') in (0, None):
                order.status = 'PAID'
                entregar = True
                log.info('Orden %s PAGADA por Webpay (monto %s)', order.order_id, order.total_amount)
            else:
                order.status = 'FAILED'
                log.info('Orden %s rechazada por Webpay (status %s)', order.order_id, response.get('status'))
            order.save(update_fields=['status', 'updated_at'])

        if entregar:
            _entregar_compra(order)
            return redirect(f'{settings.FRONTEND_URL}/checkout/success?order={order.order_id}')
        return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason=rejected')


def _orden_webpay_abandonada(token, orden_tbk, sesion):
    """La orden de un pago que no se terminó, por el token o, si no vino
    (tiempo agotado), por la sesión que se mandó al crear la transacción.
    Se cruza con la orden de compra para no marcar una orden ajena."""
    if token:
        return Order.objects.filter(tbk_token=token).first()
    if sesion and str(sesion).isdigit():
        order = Order.objects.filter(pk=int(sesion), pasarela=Order.WEBPAY).first()
        if order and (not orden_tbk or str(order.order_id)[:26] == orden_tbk):
            return order
    return None

from .services import create_mercadopago_preference, get_mercadopago_payment
from . import mp_suscripciones


def _es_uuid(texto):
    try:
        uuid.UUID(str(texto))
        return True
    except ValueError:
        return False

class CreateMercadoPagoTransactionView(APIView):
    throttle_scope = 'payment'

    def post(self, request):
        # Arma la orden (+ envío si corresponde) y valida el costo de envío en el servidor.
        # Una suscripción se cobra sola cada mes con la tarjeta inscrita en
        # Oneclick; MercadoPago no deja esa tarjeta, así que no puede partirla.
        if _trae_suscripcion(request.data):
            return Response(
                {'error': 'Este producto es una suscripción y se paga con tarjeta por Transbank.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        order, error = build_order_from_request(request.data, user=request.user)
        if error:
            return Response({'error': error}, status=status.HTTP_400_BAD_REQUEST)
        order.pasarela = Order.MERCADOPAGO
        order.save(update_fields=['pasarela'])

        # MercadoPago exige URLs públicas con HTTPS para el retorno y el webhook.
        # Usamos la URL del túnel (BACKEND_PUBLIC_URL); si no está configurada, caemos a la local.
        base_url = settings.BACKEND_PUBLIC_URL or request.build_absolute_uri('/').rstrip('/')
        return_url = f"{base_url}{reverse('mp-commit')}"
        notification_url = f"{base_url}{reverse('mp-webhook')}"

        try:
            init_point = create_mercadopago_preference(
                order_id=order.order_id,
                title=f"Pedido IngenioBlocks #{str(order.order_id)[:8]}",
                amount=order.total_amount,
                return_url=return_url,
                notification_url=notification_url
            )
            return Response({'url': init_point})
        except Exception:
            log.exception('No se pudo crear la preferencia de MercadoPago de la orden %s',
                          order.order_id)
            return Response(
                {'error': 'No pudimos conectar con MercadoPago. Intenta nuevamente en unos minutos.'},
                status=status.HTTP_502_BAD_GATEWAY,
            )

def _verify_and_update_order(payment_id):
    """
    Consulta el pago real en MercadoPago y actualiza la orden en consecuencia.
    FUENTE DE VERDAD: el estado lo decide la API de MercadoPago, no el navegador.
    Retorna (order, real_status) o (None, None) si no se pudo resolver.
    """
    if not payment_id or str(payment_id).lower() in ('', 'null', 'none'):
        return None, None

    try:
        payment = get_mercadopago_payment(payment_id)
    except Exception:
        log.exception('No se pudo consultar el pago %s en MercadoPago', payment_id)
        return None, None

    real_status = payment.get('status')  # approved / rejected / pending / in_process ...
    external_reference = payment.get('external_reference')

    if not external_reference:
        return None, real_status

    # Un cobro de una suscripción de Mercado Pago puede llegar también por el
    # tópico normal de pagos, con la referencia de la orden con que se
    # contrató. Ese se registra como cobro de la suscripción (una orden por
    # cobro), no como el pago de esa orden: si no, el primer cobro se
    # entregaba dos veces y los siguientes no se registraban.
    inicial = (Order.objects.filter(order_id=external_reference).exclude(mp_preapproval_id=None).first()
               if _es_uuid(external_reference) else None)
    if inicial is not None:
        try:
            preapproval = mp_suscripciones.obtener(inicial.mp_preapproval_id)
            order = mp_suscripciones.registrar_pago(preapproval, payment, _entregar_compra)
        except Exception:
            log.exception('No se pudo registrar el pago %s de la suscripción %s',
                          payment_id, inicial.mp_preapproval_id)
            return None, None
        return order or inicial, real_status

    # El webhook server-to-server y la vuelta del navegador llegan casi a la vez
    # y los dos entran acá. select_for_update serializa a los dos procesos sobre
    # la misma fila: sin esto ambos podían pasar el chequeo de idempotencia de
    # grant_access_for_order antes de que ninguno lo marcara, y la membresía
    # terminaba con el doble de meses.
    entregar = False
    with transaction.atomic():
        try:
            order = Order.objects.select_for_update().get(order_id=external_reference)
        except Order.DoesNotExist:
            return None, real_status

        # Verificamos que el monto cobrado coincida con el de la orden (anti-manipulación).
        paid_amount = payment.get('transaction_amount')
        if paid_amount is not None and int(paid_amount) != int(order.total_amount):
            order.status = 'FAILED'
            order.save(update_fields=['status', 'updated_at'])
            log.error(
                'MONTO NO COINCIDE en la orden %s: MercadoPago cobró %s y la orden dice %s',
                order.order_id, paid_amount, order.total_amount,
            )
            return order, 'amount_mismatch'

        if real_status == 'approved':
            # Solo entregamos si la orden NO estaba ya pagada. Así el segundo en
            # llegar (webhook o navegador, da igual el orden) no re-entrega.
            if order.status != 'PAID':
                order.status = 'PAID'
                order.save(update_fields=['status', 'updated_at'])
                entregar = True
                log.info('Orden %s PAGADA por MercadoPago (monto %s)',
                         order.order_id, order.total_amount)
        elif real_status in ('rejected', 'cancelled'):
            order.status = 'FAILED'
            order.save(update_fields=['status', 'updated_at'])
            log.info('Orden %s rechazada por MercadoPago (status %s)',
                     order.order_id, real_status)
        # pending / in_process: la orden queda como está (PENDING) hasta el webhook definitivo.

    # Fuera de la transacción: emitir boleta y otorgar acceso implican llamadas
    # HTTP y envío de correo, que no deben mantener abierto un bloqueo de fila.
    if entregar:
        _entregar_compra(order)

    return order, real_status


class CommitMercadoPagoTransactionView(APIView):
    """
    back_url: MercadoPago redirige aquí el navegador del usuario tras pagar.
    Solo lo usamos para UX (redirigir a success/failed). NO confiamos en el
    ?status de la URL: verificamos el pago real contra la API de MercadoPago.
    """
    def get(self, request):
        payment_id = request.GET.get('payment_id') or request.GET.get('collection_id')
        external_reference = request.GET.get('external_reference')

        order, real_status = _verify_and_update_order(payment_id)

        # Fallback: si no vino payment_id (usuario canceló antes de pagar), usamos la orden por referencia.
        if order is None and external_reference:
            try:
                order = Order.objects.get(order_id=external_reference)
            except Order.DoesNotExist:
                order = None

        if order is None:
            return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason=invalid_order')

        if real_status == 'approved':
            return redirect(f'{settings.FRONTEND_URL}/checkout/success?order={order.order_id}')
        else:
            return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason={real_status or "not_approved"}')


class MercadoPagoWebhookView(APIView):
    """
    Webhook server-to-server de MercadoPago. Es la confirmación DEFINITIVA del pago:
    llega aunque el usuario cierre el navegador antes de volver al sitio.
    """
    def post(self, request):
        topic = request.GET.get('type') or request.GET.get('topic') or (request.data.get('type') if hasattr(request.data, 'get') else None)

        # El id del recurso puede venir en el body (data.id) o en el query (data.id / id).
        payment_id = None
        data = request.data if hasattr(request.data, 'get') else {}
        if isinstance(data.get('data'), dict):
            payment_id = data['data'].get('id')
        payment_id = payment_id or request.GET.get('data.id') or request.GET.get('id')

        # Las suscripciones avisan por sus propios tópicos (se activan en el
        # panel de Mercado Pago, en Webhooks → "Planes y suscripciones").
        if topic in ('subscription_authorized_payment', 'subscription_preapproval') and payment_id:
            try:
                mp_suscripciones.procesar_notificacion(topic, payment_id, _entregar_compra)
            except Exception:
                # Igual 200: la revisión diaria (sincronizar_suscripciones_mp)
                # recoge lo que se haya perdido acá.
                log.exception('Falló el aviso %s %s de Mercado Pago', topic, payment_id)
            return Response(status=status.HTTP_200_OK)

        # Del resto solo nos interesan notificaciones de pago.
        if topic != 'payment':
            return Response(status=status.HTTP_200_OK)

        _verify_and_update_order(payment_id)

        # Siempre respondemos 200 para que MercadoPago no reintente indefinidamente.
        return Response(status=status.HTTP_200_OK)


class ValidarCuponView(APIView):
    """Dice si un código sirve para esta compra, ANTES de pagar.

    Existe para que la persona vea "-$5.000" en el resumen en vez de descubrir
    en la pasarela que el cupón no servía. No cobra ni reserva nada: la palabra
    final la tiene la creación de la orden, que vuelve a revisarlo todo con el
    mismo código (payments/coupons.py). Acá solo se informa.

    Con throttle propio porque un código de cupón es adivinable a fuerza bruta:
    sin tope, un script podría probar miles de combinaciones hasta dar con uno.
    """
    throttle_scope = 'cupon'

    def post(self, request):
        codigo = coupons.normalizar(request.data.get('code'))
        if not codigo:
            return Response({'ok': False, 'error': 'Escribe el código del cupón.'})

        product_ids = request.data.get('product_ids') or []
        if not isinstance(product_ids, list) or not product_ids:
            return Response({'ok': False, 'error': 'No hay productos en la compra.'},
                            status=status.HTTP_400_BAD_REQUEST)

        productos = list(Product.objects.filter(id__in=product_ids, is_active=True))
        if not productos:
            return Response({'ok': False, 'error': 'Productos no encontrados.'},
                            status=status.HTTP_400_BAD_REQUEST)

        subtotal = int(sum(p.effective_price for p in productos))

        cupon = coupons.buscar(codigo)
        if cupon is None or not cupon.is_active:
            # Un cupón apagado responde EXACTAMENTE igual que uno inexistente.
            # Distinguirlos le confirma a quien prueba códigos al azar cuáles
            # acertó, y los códigos se reciclan entre campañas: el de la
            # promoción pasada, apagado hoy, delataría el patrón de los nombres.
            return Response({'ok': False, 'error': 'Ese cupón no existe o ya no está disponible.'})

        # El correo puede no estar escrito todavía; en ese caso el límite "un uso
        # por correo" no se puede evaluar acá y se evalúa al crear la orden.
        email = (request.data.get('email') or '').strip()
        descuento, problema = coupons.revisar(
            cupon, subtotal, email, rebajable=coupons.subtotal_con_cupon(productos),
            productos=productos,
        )
        if not problema:
            problema = coupons.exige_cupon_de_convenio(productos, cupon)
        if problema:
            return Response({'ok': False, 'error': problema})

        return Response({
            'ok': True,
            'code': cupon.code,
            'label': cupon.etiqueta,
            'discount': descuento,
            'subtotal': subtotal,
        })


# --- TRANSBANK ONECLICK --- #
#
# La pasarela principal (ver payments/oneclick.py). El cliente inscribe su
# tarjeta en la página de Transbank y, al volver, se le cobra ahí mismo.

from rest_framework.permissions import AllowAny  # noqa: E402
from . import oneclick  # noqa: E402
from .models import Suscripcion, TarjetaOneclick  # noqa: E402


def _trae_suscripcion(datos):
    ids = datos.get('product_ids') or []
    if not isinstance(ids, list):
        return False
    return Product.objects.filter(id__in=ids, es_suscripcion=True).exists()


def _preparar_orden_oneclick(request):
    """Lo común a pagar con tarjeta nueva o guardada: revisa y arma la orden.

    Devuelve (order, None) o (None, Response de error).
    """
    return _preparar_orden_suscribible(request, Order.ONECLICK)


def _preparar_orden_suscribible(request, pasarela):
    """Arma la orden de algo que puede ser suscripción (Oneclick o Mercado Pago).

    Devuelve (order, None) o (None, Response de error).
    """
    suscripcion = _trae_suscripcion(request.data)
    # Un cobro que se repite solo necesita un sí explícito: no basta con que el
    # precio diga "mensual" en letra chica.
    if suscripcion and request.data.get('acepta_cobro_automatico') is not True:
        return None, Response(
            {'error': 'Para suscribirte tienes que aceptar el cobro automático.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    order, error = build_order_from_request(request.data, user=request.user)
    if error:
        return None, Response({'error': error}, status=status.HTTP_400_BAD_REQUEST)

    if suscripcion and Suscripcion.objects.filter(
            email__iexact=order.customer_email,
            estado__in=[Suscripcion.ACTIVA, Suscripcion.PAUSADA],
            producto__in=order.products.all()).exists():
        order.status = 'FAILED'
        order.save(update_fields=['status', 'updated_at'])
        return None, Response(
            {'error': 'Ya tienes esta suscripción activa. La puedes ver en tu perfil.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    order.pasarela = pasarela
    order.save(update_fields=['pasarela', 'updated_at'])
    return order, None


class CreateOneclickView(APIView):
    """Arma la orden y pide a Transbank la página para inscribir la tarjeta."""
    throttle_scope = 'payment'

    def post(self, request):
        order, error = _preparar_orden_oneclick(request)
        if error:
            return error

        base_url = settings.BACKEND_PUBLIC_URL or request.build_absolute_uri('/').rstrip('/')
        try:
            token, url = oneclick.iniciar_inscripcion(
                order.customer_email, f"{base_url}{reverse('oneclick-finish')}",
            )
        except Exception:
            log.exception('No se pudo iniciar la inscripción Oneclick de la orden %s', order.order_id)
            return Response(
                {'error': 'No pudimos conectar con Transbank. Intenta nuevamente en unos minutos.'},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        order.tbk_token = token
        order.pasarela = Order.ONECLICK
        order.save(update_fields=['tbk_token', 'pasarela', 'updated_at'])
        return Response({'url': url, 'token': token})


class FinishOneclickView(APIView):
    """Adonde vuelve el navegador desde Transbank, con TBK_TOKEN.

    Cierra la inscripción y cobra. La fila de la orden queda bloqueada durante
    todo el proceso: si la persona recarga la página o Transbank reenvía, la
    segunda vuelta espera a la primera y la encuentra ya pagada, en vez de
    cobrar otra vez.
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        return self._terminar(request)

    def post(self, request):
        return self._terminar(request)

    def _terminar(self, request):
        token = request.POST.get('TBK_TOKEN') or request.GET.get('TBK_TOKEN')
        if not token:
            return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason=aborted')

        entregar = False
        with transaction.atomic():
            order = Order.objects.select_for_update().filter(tbk_token=token).first()
            if order is None:
                return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason=invalid_token')
            if order.status == 'PAID':
                return redirect(f'{settings.FRONTEND_URL}/checkout/success?order={order.order_id}')
            if order.status != 'PENDING':
                return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason=rejected')

            try:
                tarjeta = oneclick.terminar_inscripcion(token, order.customer_email)
            except Exception:
                # Cerrar la inscripción no cobra nada: acá no hay plata en juego.
                log.exception('No se pudo cerrar la inscripción Oneclick de la orden %s', order.order_id)
                tarjeta = None
            if tarjeta is None:
                order.status = 'FAILED'
                order.save(update_fields=['status', 'updated_at'])
                return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason=card')

            resultado = oneclick.cobrar(order, tarjeta)
            oneclick.aplicar_resultado(order, resultado)
            if resultado == oneclick.AUTORIZADO:
                oneclick.crear_suscripcion(order, tarjeta)
                entregar = True
                log.info('Orden %s PAGADA por Oneclick (monto %s)', order.order_id, order.total_amount)
            else:
                log.info('Orden %s sin pagar por Oneclick (%s)', order.order_id, resultado)

        if entregar:
            _entregar_compra(order)
            return redirect(f'{settings.FRONTEND_URL}/checkout/success?order={order.order_id}')
        motivo = 'error' if order.status == 'REVIEW' else 'rejected'
        return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason={motivo}')


class CreateMercadoPagoSuscripcionView(APIView):
    """Suscripción pagada con Mercado Pago: la cobra Mercado Pago cada N meses.

    Crea la orden y la suscripción pendiente en Mercado Pago, y devuelve la
    página donde el cliente la autoriza (ahí mismo se hace el primer cobro).
    """
    throttle_scope = 'payment'

    def post(self, request):
        if not _trae_suscripcion(request.data):
            return Response({'error': 'Este producto no es una suscripción.'},
                            status=status.HTTP_400_BAD_REQUEST)
        # Mercado Pago cobra siempre el mismo monto: no hay cómo hacer que el
        # descuento del cupón valga solo para el primer pago, como en Oneclick.
        if (request.data.get('coupon_code') or '').strip():
            return Response(
                {'error': 'Los cupones en suscripciones se usan pagando con tarjeta (Transbank).'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        order, error = _preparar_orden_suscribible(request, Order.MERCADOPAGO)
        if error:
            return error
        producto = next(p for p in order.products.all() if p.es_suscripcion)
        if int(order.total_amount) != int(producto.effective_price) or order.products.count() != 1:
            order.status = 'FAILED'
            order.save(update_fields=['status', 'updated_at'])
            return Response({'error': 'La suscripción con Mercado Pago se compra sola, sin otros productos.'},
                            status=status.HTTP_400_BAD_REQUEST)

        # El correo de la cuenta de Mercado Pago puede no ser el de la tienda.
        correo_mp = str(request.data.get('mp_email') or order.customer_email).strip().lower()[:254]
        try:
            from django.core.validators import validate_email
            validate_email(correo_mp)
        except Exception:
            order.status = 'FAILED'
            order.save(update_fields=['status', 'updated_at'])
            return Response({'error': 'Escribe un correo válido para tu cuenta de Mercado Pago.',
                             'pedir_correo_mp': True}, status=status.HTTP_400_BAD_REQUEST)
        base_url = settings.BACKEND_PUBLIC_URL or request.build_absolute_uri('/').rstrip('/')
        vuelta = f"{base_url}{reverse('mp-suscripcion-vuelta')}?orden={order.order_id}"
        try:
            preapproval_id, url = mp_suscripciones.crear(order, producto, correo_mp, vuelta)
        except Exception as e:
            order.status = 'FAILED'
            order.save(update_fields=['status', 'updated_at'])
            if getattr(e, 'sin_cuenta', False):
                return Response({
                    'error': f'{correo_mp} no tiene cuenta de Mercado Pago. Escribe el correo con que '
                             'entras a Mercado Pago, o paga con tarjeta.',
                    'pedir_correo_mp': True,
                }, status=status.HTTP_400_BAD_REQUEST)
            log.exception('No se pudo crear la suscripción de Mercado Pago de la orden %s', order.order_id)
            return Response({'error': 'No pudimos conectar con Mercado Pago. Intenta nuevamente en unos minutos.'},
                            status=status.HTTP_502_BAD_GATEWAY)

        order.mp_preapproval_id = preapproval_id
        order.save(update_fields=['mp_preapproval_id', 'updated_at'])
        return Response({'url': url})


class MercadoPagoSuscripcionVueltaView(APIView):
    """Adonde vuelve el navegador después de autorizar la suscripción.

    No se cree nada de la URL: se usa nuestra orden para saber qué suscripción
    es, y se le pregunta a Mercado Pago si está autorizada y si ya cobró.
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        orden = request.GET.get('orden')
        order = Order.objects.filter(order_id=orden).first() if _es_uuid(orden) else None
        if order is None or not order.mp_preapproval_id:
            return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason=invalid_order')
        try:
            preapproval = mp_suscripciones.revisar(order.mp_preapproval_id, _entregar_compra)
        except Exception:
            log.exception('No se pudo revisar la suscripción %s al volver de Mercado Pago',
                          order.mp_preapproval_id)
            preapproval = {}
        order.refresh_from_db()
        if order.status == 'PAID':
            return redirect(f'{settings.FRONTEND_URL}/checkout/success?order={order.order_id}')
        if preapproval.get('status') == 'authorized':
            # Autorizada, pero el primer cobro todavía se está procesando: lo
            # registra el webhook (o la revisión diaria) apenas se apruebe.
            return redirect(f'{settings.FRONTEND_URL}/checkout/success?order={order.order_id}&confirmando=1')
        return redirect(f'{settings.FRONTEND_URL}/checkout/failed?reason=not_approved')


def _email_de(user):
    return (user.email or user.username or '').strip()


class MisSuscripcionesView(APIView):
    """Las suscripciones del usuario con sesión, para verlas y cancelarlas."""

    def get(self, request):
        if not request.user.is_authenticated:
            return Response(status=status.HTTP_401_UNAUTHORIZED)
        subs = (Suscripcion.objects.filter(email__iexact=_email_de(request.user))
                .select_related('producto', 'tarjeta'))
        return Response([_suscripcion_json(s) for s in subs])


class CancelarSuscripcionView(APIView):
    """El cliente cancela su propia suscripción.

    Deja de cobrarse desde ya, pero conserva el acceso hasta donde ya pagó: se
    cancela el cobro que viene, no el mes en curso.
    """

    def post(self, request, pk):
        if not request.user.is_authenticated:
            return Response(status=status.HTTP_401_UNAUTHORIZED)
        s = Suscripcion.objects.filter(pk=pk, email__iexact=_email_de(request.user)).first()
        if s is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        try:
            cancelar_suscripcion(s, por='el cliente')
        except Exception:
            log.exception('No se pudo cancelar en Mercado Pago la suscripción %s', s.pk)
            return Response({'error': 'No pudimos cancelarla en Mercado Pago. Intenta en unos minutos.'},
                            status=status.HTTP_502_BAD_GATEWAY)
        return Response(_suscripcion_json(s))


def cancelar_suscripcion(s, por):
    """Deja de cobrarle. Lo usan el cliente (perfil) y el panel.

    Con Mercado Pago hay que cancelarla allá, porque el que cobra es Mercado
    Pago: si eso falla se lanza la excepción y no se marca cancelada acá (sería
    mostrar cancelada una suscripción que se sigue cobrando).
    """
    if s.es_mercadopago and s.mp_preapproval_id and s.estado != Suscripcion.CANCELADA:
        mp_suscripciones.cambiar_estado(s.mp_preapproval_id, 'cancelled')
    if s.estado != Suscripcion.CANCELADA:
        s.estado = Suscripcion.CANCELADA
        s.cancelada_en = timezone.now()
        s.save(update_fields=['estado', 'cancelada_en'])
        log.info('Suscripción %s (%s) cancelada por %s', s.pk, s.email, por)


def _suscripcion_json(s):
    return {
        'id': s.pk,
        'producto': s.producto.name,
        'monto': s.monto,
        'cada_meses': s.cada_meses,
        'estado': s.estado,
        'estado_texto': s.get_estado_display(),
        'proximo_cobro': s.proximo_cobro if s.activa else None,
        'tarjeta': s.medio_de_pago,
    }


def _tarjetas_de(user):
    """Las tarjetas inscritas de la cuenta, sin repetir la misma tarjeta.

    Una persona que compró varias veces puede tener la misma tarjeta inscrita
    más de una vez; se muestra una sola (la más nueva).
    """
    vistas, salida = set(), []
    for t in TarjetaOneclick.objects.filter(email__iexact=_email_de(user)).order_by('-creada_en'):
        clave = (t.tipo, t.ultimos4)
        if clave not in vistas:
            vistas.add(clave)
            salida.append(t)
    return salida


class MisTarjetasView(APIView):
    """Las tarjetas guardadas, para ofrecer "Pagar con Visa ****6623"."""

    def get(self, request):
        if not request.user.is_authenticated:
            return Response([])
        return Response([
            {'id': t.pk, 'texto': f'{t.tipo or "Tarjeta"} terminada en {t.ultimos4}'}
            for t in _tarjetas_de(request.user)
        ])


class PagarConTarjetaGuardadaView(APIView):
    """Cobra con una tarjeta ya inscrita, sin volver a pasar por Transbank.

    Solo con sesión iniciada y solo con tarjetas de la propia cuenta: el id de
    la tarjeta viene del navegador, así que se busca junto con el correo de la
    sesión y no solo por id.

    Se bloquea la fila de la tarjeta mientras se cobra: si llegan dos pedidos
    seguidos (doble clic), el segundo espera y encuentra que la misma compra
    acaba de pagarse, en vez de cobrarla otra vez.
    """
    throttle_scope = 'payment'

    def post(self, request):
        if not request.user.is_authenticated:
            return Response({'error': 'Inicia sesión para pagar con tu tarjeta guardada.'},
                            status=status.HTTP_401_UNAUTHORIZED)
        ids = request.data.get('product_ids') or []
        entregar = False
        with transaction.atomic():
            tarjeta = (TarjetaOneclick.objects.select_for_update()
                       .filter(pk=request.data.get('tarjeta_id'), email__iexact=_email_de(request.user))
                       .first())
            if tarjeta is None:
                return Response({'error': 'No encontramos esa tarjeta en tu cuenta.'},
                                status=status.HTTP_400_BAD_REQUEST)

            hace_un_rato = timezone.now() - timedelta(minutes=2)
            if Order.objects.filter(
                    customer_email__iexact=_email_de(request.user), pasarela=Order.ONECLICK,
                    status='PAID', created_at__gte=hace_un_rato, products__in=ids).exists():
                return Response(
                    {'error': 'Esta compra se acaba de pagar. Revisa tu correo o tus cursos.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            order, error = _preparar_orden_oneclick(request)
            if error:
                return error
            resultado = oneclick.cobrar(order, tarjeta)
            oneclick.aplicar_resultado(order, resultado)
            if resultado == oneclick.AUTORIZADO:
                oneclick.crear_suscripcion(order, tarjeta)
                entregar = True
                log.info('Orden %s PAGADA con tarjeta guardada (monto %s)', order.order_id, order.total_amount)

        if entregar:
            _entregar_compra(order)
            return Response({'url': f'{settings.FRONTEND_URL}/checkout/success?order={order.order_id}'})
        motivo = 'error' if order.status == 'REVIEW' else 'rejected'
        return Response({'url': f'{settings.FRONTEND_URL}/checkout/failed?reason={motivo}'})
