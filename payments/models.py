from django.db import models
from django.conf import settings
from catalog.models import Product
import uuid

class Order(models.Model):
    STATUS_CHOICES = (
        ('PENDING', 'Pendiente de Pago'),
        ('PAID', 'Pagado'),
        ('FAILED', 'Pago Fallido o Rechazado'),
        # No es lo mismo "el pago se rechazó" que "no sabemos si se cobró".
        # Si la red se corta DESPUÉS de que Transbank autorizó, el token es de
        # un solo uso y no hay forma de re-confirmar: marcarla FAILED daba por
        # perdida una compra que sí se cobró. Estas quedan acá para revisarlas
        # a mano contra el portal de Transbank.
        ('REVIEW', 'Requiere revisión manual'),
    )

    # Identificador único para Webpay (buy_order)
    order_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)

    #: N.º de pedido correlativo, como en WooCommerce (#63705, #63706...). Se
    #: da al pagarse (ver asignar_numero), así no quedan huecos por los pagos
    #: abandonados. Sigue la numeración del WordPress, que terminó en 63704.
    numero = models.PositiveIntegerField('N.º de pedido', null=True, blank=True, unique=True)
    
    # Usuario (opcional por ahora, lo asociaremos cuando armemos el LMS)
    # user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    
    # Productos (simplificado para MVP: asumimos un producto por orden para no complicar el carrito aún, o usamos M2M)
    products = models.ManyToManyField(Product, related_name='orders')
    
    total_amount = models.DecimalField(max_digits=10, decimal_places=0)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default='PENDING', db_index=True,
    )

    # Transbank Token. unique=True porque el commit del pago busca la orden por
    # este campo: dos órdenes con el mismo token reventaban con
    # MultipleObjectsReturned (error 500) justo en el retorno de Transbank.
    # Varios NULL conviven sin problema (es lo que hay mientras no se paga).
    tbk_token = models.CharField(max_length=255, blank=True, null=True, unique=True)

    # Datos de facturación / envío (Básicos)
    customer_email = models.EmailField(db_index=True)

    # Nombres capturados en el checkout. Viven en la Order (y no solo en el
    # Shipment) porque los productos digitales no generan envío, y de ahí se
    # copian a la Membership al aprobarse el pago: el DIPLOMA sale a nombre del
    # alumno, así que ese dato tiene que sobrevivir al proceso de pago.
    customer_name = models.CharField(
        max_length=200, blank=True, help_text="Nombre del apoderado que compra",
    )
    student_name = models.CharField(
        max_length=200, blank=True, help_text="Nombre del niño/a (va en el diploma)",
    )
    customer_phone = models.CharField(max_length=30, blank=True)

    # --- Cómo recibe el pedido ---
    #
    # Solo importa cuando hay algo físico. Con RETIRO no se crea Shipment: no
    # hay courier, ni tracking, ni costo de despacho que cotizar, y crear uno
    # vacío ensuciaba los listados de "pendientes de despacho" con pedidos que
    # nadie va a despachar.
    DESPACHO = 'SHIPPING'
    RETIRO = 'PICKUP'
    ENTREGA_CHOICES = (
        (DESPACHO, 'Despacho a domicilio'),
        (RETIRO, 'Retiro en tienda'),
    )
    delivery_method = models.CharField(
        max_length=10, choices=ENTREGA_CHOICES, default=DESPACHO,
    )
    #: Cuándo se le avisó al cliente que su pedido está listo para retirar.
    pickup_ready_at = models.DateTimeField(null=True, blank=True)
    #: Cuándo se lo llevó. Es el equivalente a "entregado" de un despacho.
    picked_up_at = models.DateTimeField(null=True, blank=True)

    # Cupón usado, si hubo. PROTECT y no SET_NULL: si se borrara el cupón, las
    # ventas quedarían sin saber con qué descuento se vendieron. Un cupón usado
    # se desactiva, no se borra (mismo criterio que los productos vendidos).
    coupon = models.ForeignKey(
        'Coupon', related_name='orders', on_delete=models.PROTECT,
        null=True, blank=True,
    )
    #: Pesos descontados por el cupón. Se guarda aparte del total porque el
    #: total ya viene rebajado y, sin esto, no habría cómo saber cuánto se
    #: regaló ni reconstruir el precio de lista.
    discount_amount = models.PositiveIntegerField(default=0)

    #: Por dónde se pagó. Vacío en las órdenes anteriores a este campo.
    WEBPAY = 'WEBPAY'
    MERCADOPAGO = 'MERCADOPAGO'
    ONECLICK = 'ONECLICK'
    PASARELAS = (
        (WEBPAY, 'Webpay Plus'),
        (MERCADOPAGO, 'MercadoPago'),
        (ONECLICK, 'Tarjeta (Transbank Oneclick)'),
    )
    pasarela = models.CharField(max_length=12, choices=PASARELAS, blank=True, default='')

    #: Si es el cobro mensual de una suscripción, cuál. La orden con que se
    #: contrató la suscripción NO lo lleva: esa es una compra normal.
    suscripcion = models.ForeignKey(
        'Suscripcion', related_name='cobros', on_delete=models.PROTECT,
        null=True, blank=True,
    )

    #: Con Mercado Pago la suscripción la cobra Mercado Pago, no nosotros. La
    #: orden con que se contrata guarda el id de esa suscripción (preapproval)
    #: para poder reconocer sus cobros cuando lleguen.
    mp_preapproval_id = models.CharField(max_length=64, blank=True, null=True, db_index=True)
    #: El pago de Mercado Pago que pagó esta orden, cuando es un cobro de
    #: suscripción. unique: el mismo cobro avisa por varios caminos (webhook,
    #: vuelta del navegador, revisión diaria) y tiene que entregarse una vez.
    mp_payment_id = models.CharField(max_length=64, blank=True, null=True, unique=True)

    # Indexado porque es el orden por defecto de los listados del panel.
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Order {self.order_id} - {self.status}"

    @property
    def numero_pedido(self):
        """Lo que se muestra como número de pedido: el correlativo, o el
        código corto para los que aún no se pagan."""
        return str(self.numero) if self.numero else str(self.order_id)[:8]

    @property
    def es_retiro(self):
        return self.delivery_method == self.RETIRO

    @property
    def estado_retiro(self):
        """En qué va el retiro: 'RETIRADO', 'AVISADO' o 'PREPARANDO'.

        Se deriva de las dos fechas en vez de guardarse como un campo aparte,
        así no hay forma de que el estado y las fechas se contradigan.
        """
        if self.picked_up_at:
            return 'RETIRADO'
        if self.pickup_ready_at:
            return 'AVISADO'
        return 'PREPARANDO'



class LoteCupones(models.Model):
    """Un grupo de cupones únicos generados juntos para un convenio (ej. los
    que se le entregan a La Araucana para que los reparta)."""
    nombre = models.CharField('Nombre del lote', max_length=120)
    producto = models.ForeignKey('catalog.Product', on_delete=models.PROTECT, related_name='lotes_cupones')
    # Apagar el lote apaga todos sus cupones de una vez, sin tocar cada uno:
    # al reactivarlo, los que se desactivaron uno por uno siguen apagados.
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['-creado_en']
        verbose_name = 'lote de cupones'
        verbose_name_plural = 'lotes de cupones'

    def __str__(self):
        return self.nombre


class Coupon(models.Model):
    """Un cupón de descuento, del tipo que se reparte en un CyberMonday.

    Las reglas que se pueden configurar (fechas, tope de usos, un uso por
    correo, compra mínima) están todas acá; quién decide si se puede usar en
    una compra concreta es payments/coupons.py.

    El descuento se aplica SOLO a los productos, nunca al despacho.
    """

    PORCENTAJE = 'PERCENT'
    MONTO = 'AMOUNT'
    TIPOS = (
        (PORCENTAJE, 'Porcentaje de descuento'),
        (MONTO, 'Monto fijo en pesos'),
    )

    # Se guarda siempre en mayúsculas (ver save): el código que escribe el
    # cliente se compara normalizado, así "cyber25" y "CYBER25" son el mismo.
    code = models.CharField(
        max_length=30, unique=True, db_index=True,
        help_text='Lo que escribe el cliente al pagar. Ej: CYBER2026',
    )
    description = models.CharField(
        max_length=200, blank=True,
        help_text='Nota interna para acordarse de para qué era. No la ve el cliente.',
    )

    discount_type = models.CharField(max_length=10, choices=TIPOS, default=PORCENTAJE)
    value = models.PositiveIntegerField(
        help_text='Si es porcentaje, de 1 a 100. Si es monto fijo, los pesos a descontar.',
    )

    min_purchase = models.PositiveIntegerField(
        default=0, help_text='Compra mínima para poder usarlo. 0 = sin mínimo.',
    )
    starts_at = models.DateTimeField(
        null=True, blank=True, help_text='Desde cuándo sirve. Vacío = desde ya.',
    )
    ends_at = models.DateTimeField(
        null=True, blank=True, help_text='Hasta cuándo sirve. Vacío = sin vencimiento.',
    )
    max_uses = models.PositiveIntegerField(
        null=True, blank=True, help_text='Tope de compras que pueden usarlo. Vacío = sin tope.',
    )
    once_per_email = models.BooleanField(
        default=False, help_text='Cada correo puede usarlo una sola vez.',
    )

    # Cupones del convenio (generados de a muchos en Kits promoción → Cupones):
    # cada uno sirve UNA vez y SOLO para ese producto. No se muestran en la
    # lista general de cupones.
    producto = models.ForeignKey(
        'catalog.Product', null=True, blank=True, on_delete=models.PROTECT,
        related_name='cupones_exclusivos',
        help_text='Si se elige, el cupón solo sirve para comprar este producto.',
    )
    lote = models.ForeignKey(
        'payments.LoteCupones', null=True, blank=True, on_delete=models.PROTECT,
        related_name='cupones',
    )

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.code

    def save(self, *args, **kwargs):
        self.code = (self.code or '').strip().upper()
        return super().save(*args, **kwargs)

    @property
    def usos(self):
        """Cuántas compras PAGADAS lo usaron.

        Se cuenta sobre las pagadas y no con un contador propio a propósito: un
        contador que sube al crear la orden se queda alto para siempre cuando la
        persona abandona el pago a medio camino, y termina agotando un cupón que
        en realidad nadie usó. El costo es que dos compras simultáneas podrían
        pasarse del tope por una; a la escala de esta tienda eso no pasa, y
        regalar un descuento de más es mejor que no vender.

        Si la consulta ya vino con `usos_pagados` anotado (lo hace la lista del
        panel), se usa eso: sin el atajo, pintar 20 filas eran 20 consultas
        más las que gatillan `agotado` y `vigente` sobre cada una.
        """
        anotado = getattr(self, 'usos_pagados', None)
        if anotado is not None:
            return anotado
        return self.orders.filter(status='PAID').count()

    def descuento_sobre(self, subtotal):
        """Cuántos pesos descuenta sobre ese subtotal de productos.

        Nunca más que el subtotal: un cupón de $10.000 sobre una compra de
        $6.000 descuenta $6.000, no deja la orden en negativo.
        """
        subtotal = int(subtotal)
        if subtotal <= 0:
            return 0
        if self.discount_type == self.PORCENTAJE:
            bruto = subtotal * self.value // 100
        else:
            bruto = self.value
        return max(0, min(int(bruto), subtotal))

    @property
    def etiqueta(self):
        """Cómo se nombra el descuento en pantalla. Ej: "25%" o "$5.000"."""
        if self.producto_id:
            return 'cupón del convenio'
        if self.discount_type == self.PORCENTAJE:
            return f'{self.value}%'
        return '${:,.0f}'.format(self.value).replace(',', '.')

    @property
    def vencido(self):
        from django.utils import timezone
        return bool(self.ends_at and timezone.now() > self.ends_at)

    @property
    def agotado(self):
        return self.max_uses is not None and self.usos >= self.max_uses

    @property
    def por_empezar(self):
        from django.utils import timezone
        return bool(self.starts_at and timezone.now() < self.starts_at)

    @property
    def vigente(self):
        """True si hoy un cliente podría usarlo (sin mirar su compra)."""
        return self.is_active and not self.vencido and not self.agotado and not self.por_empezar


class OrderItem(models.Model):
    """Una línea de la orden, con el precio y el nombre CONGELADOS al momento de
    la compra.

    Existe por dos motivos:

    1. La boleta y el historial deben reflejar lo que se cobró de verdad, no el
       precio actual del producto. Si mañana sube el precio, una boleta vieja
       re-emitida salía con el valor nuevo (leía Product.price en vivo).

    2. on_delete=PROTECT sobre el producto: mientras exista una venta de un
       producto, no se puede borrar ni desde el panel ni desde el admin de
       Django. Antes (M2M pelado) borrar un producto vaciaba en silencio los
       pedidos históricos que lo contenían.

    El M2M Order.products se conserva para lo que solo necesita la identidad del
    producto (otorgar cursos en el LMS, el panel). Esta tabla es la fuente de
    verdad de la plata.
    """
    order = models.ForeignKey(Order, related_name='items', on_delete=models.CASCADE)
    product = models.ForeignKey(Product, related_name='order_items', on_delete=models.PROTECT)
    name = models.CharField(max_length=200, help_text="Nombre del producto al momento de la compra")
    unit_price = models.DecimalField(max_digits=10, decimal_places=0, help_text="Precio cobrado por unidad")
    quantity = models.PositiveIntegerField(default=1)

    @property
    def subtotal(self):
        return int(self.unit_price) * self.quantity

    def __str__(self):
        return f"{self.quantity}x {self.name} (${self.unit_price})"


class TarjetaOneclick(models.Model):
    """Una tarjeta que el cliente inscribió en Transbank Oneclick.

    Acá NO está la tarjeta: Transbank la guarda y nos devuelve `tbk_user`, un
    identificador que solo sirve con nuestro código de comercio y junto al
    `username` con que se inscribió. Con esos dos se puede cobrar sin que el
    cliente vuelva a pasar por Transbank, que es lo que permite la suscripción.
    Los 4 últimos dígitos y el tipo son solo para mostrarle cuál es.
    """
    email = models.EmailField(db_index=True)
    username = models.CharField(max_length=40)
    tbk_user = models.CharField(max_length=40, unique=True)
    tipo = models.CharField(max_length=30, blank=True, help_text="Visa, Mastercard, Redcompra…")
    ultimos4 = models.CharField(max_length=4, blank=True)
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-creada_en']

    def __str__(self):
        return f'{self.tipo or "Tarjeta"} ****{self.ultimos4} ({self.email})'


class Suscripcion(models.Model):
    """Un cobro automático cada N meses.

    Nace cuando se paga la primera vez un producto marcado como suscripción
    (Product.es_suscripcion). Cada cobro es una Order normal: lleva su boleta y
    extiende la membresía igual que una compra hecha a mano.

    Hay dos maneras de cobrarla:
    - Oneclick: la tarjeta queda inscrita en Transbank y `manage.py
      cobrar_suscripciones` le cobra cuando llega `proximo_cobro`.
    - Mercado Pago: la cobra Mercado Pago solo, en sus fechas (preapproval), y
      nos avisa cada cobro (ver payments/mp_suscripciones.py). Acá
      `proximo_cobro` es solo informativo.
    """
    ACTIVA = 'ACTIVA'
    PAUSADA = 'PAUSADA'
    CANCELADA = 'CANCELADA'
    SUSPENDIDA = 'SUSPENDIDA'
    ESTADOS = (
        (ACTIVA, 'Activa'),
        # Desde el panel: no se cobra mientras esté así, y se puede reanudar.
        (PAUSADA, 'Pausada'),
        (CANCELADA, 'Cancelada'),
        # Después de varios cobros rechazados seguidos. No se sigue intentando:
        # insistir con una tarjeta rechazada puede terminar bloqueándola.
        (SUSPENDIDA, 'Suspendida por cobros rechazados'),
    )

    #: Cuántos rechazos seguidos antes de suspender, y cuántos días se espera
    #: entre un intento y el siguiente.
    INTENTOS_MAXIMOS = 3
    DIAS_ENTRE_INTENTOS = 3

    TIENDA = 'TIENDA'
    WORDPRESS = 'WORDPRESS'
    ORIGENES = (
        (TIENDA, 'Contratada en esta tienda'),
        # Traída del sitio viejo. Mientras el WordPress siga cobrando, estas NO
        # se cobran acá (ver cobrar_suscripciones): serían cobros dobles.
        (WORDPRESS, 'Traída de WordPress'),
    )

    email = models.EmailField(db_index=True)
    producto = models.ForeignKey(Product, related_name='suscripciones', on_delete=models.PROTECT)
    ONECLICK = 'ONECLICK'
    MERCADOPAGO = 'MERCADOPAGO'
    PASARELAS = (
        (ONECLICK, 'Tarjeta (Transbank Oneclick)'),
        (MERCADOPAGO, 'Mercado Pago'),
    )
    pasarela = models.CharField(max_length=12, choices=PASARELAS, default=ONECLICK, db_index=True)
    #: Solo las de Oneclick: con Mercado Pago la tarjeta la guarda Mercado Pago.
    tarjeta = models.ForeignKey(TarjetaOneclick, related_name='suscripciones', on_delete=models.PROTECT,
                                null=True, blank=True)
    #: El id de la suscripción en Mercado Pago (preapproval).
    mp_preapproval_id = models.CharField(max_length=64, blank=True, null=True, unique=True)
    #: La compra con que se contrató. Las traídas de WordPress no tienen.
    orden_inicial = models.OneToOneField(
        Order, related_name='suscripcion_iniciada', on_delete=models.PROTECT,
        null=True, blank=True,
    )
    #: El nombre que va en la boleta de cada cobro. Vacío = el del producto.
    nombre = models.CharField(max_length=200, blank=True)
    origen = models.CharField(max_length=10, choices=ORIGENES, default=TIENDA, db_index=True)
    #: El id de la suscripción en WordPress, para poder volver a importar
    #: (actualizar) sin duplicar.
    wp_id = models.PositiveIntegerField(null=True, blank=True, unique=True)
    #: Se congela al contratar: si después se cambia el precio del producto,
    #: a quien ya está suscrito se le sigue cobrando lo que aceptó.
    monto = models.PositiveIntegerField()
    cada_meses = models.PositiveSmallIntegerField(default=1)

    estado = models.CharField(max_length=12, choices=ESTADOS, default=ACTIVA, db_index=True)
    proximo_cobro = models.DateField(db_index=True)
    intentos_fallidos = models.PositiveSmallIntegerField(default=0)
    ultimo_error = models.CharField(max_length=200, blank=True)

    creada_en = models.DateTimeField(auto_now_add=True)
    cancelada_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-creada_en']

    def __str__(self):
        return f'{self.producto.name} · {self.email} · {self.get_estado_display()}'

    @property
    def activa(self):
        return self.estado == self.ACTIVA

    @property
    def es_mercadopago(self):
        return self.pasarela == self.MERCADOPAGO

    @property
    def medio_de_pago(self):
        """Con qué se cobra, para mostrarlo: "Visa terminada en 1234" o "Mercado Pago"."""
        if self.es_mercadopago:
            return 'Mercado Pago'
        if self.tarjeta is None:
            return 'Tarjeta'
        return f'{self.tarjeta.tipo or "Tarjeta"} terminada en {self.tarjeta.ultimos4}'


class AjustesCobros(models.Model):
    """Los interruptores de los cobros automáticos, en el panel.

    Nacen APAGADOS. Para que se le cobre solo a una tarjeta tienen que darse
    todas estas condiciones a la vez:

    1. Que el sitio sea el de verdad (settings.COBROS_AUTOMATICOS). Eso está en
       el código a propósito y no acá: el sitio de revisión tiene las
       credenciales de producción, y un clic en su panel no puede bastar para
       cobrar plata real.
    2. `cobros_automaticos` prendido.
    3. Si la suscripción viene de WordPress, además `cobrar_wordpress`: el
       WordPress la sigue cobrando hasta que se apague su plugin, y cobrarla
       también acá sería un cobro doble.
    4. La suscripción ACTIVA (no pausada, cancelada ni suspendida).
    """
    cobros_automaticos = models.BooleanField(default=False)
    cobrar_wordpress = models.BooleanField(default=False)
    cambiado_por = models.CharField(max_length=200, blank=True)
    cambiado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'ajustes de cobros'

    @classmethod
    def obtener(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


#: Último número de pedido del WordPress (wp_wc_orders, 31-10-2026).
ULTIMO_NUMERO_WORDPRESS = 63704


class ContadorPedidos(models.Model):
    """El último n.º de pedido entregado. Una sola fila."""
    ultimo = models.PositiveIntegerField(default=ULTIMO_NUMERO_WORDPRESS)

    class Meta:
        verbose_name = 'contador de pedidos'


def asignar_numero(order):
    """Le da a una orden pagada el siguiente n.º de pedido (si no tiene)."""
    from django.db import transaction
    if order.numero:
        return order.numero
    with transaction.atomic():
        contador, _ = ContadorPedidos.objects.select_for_update().get_or_create(pk=1)
        actual = Order.objects.select_for_update().only('numero').get(pk=order.pk)
        if actual.numero:
            order.numero = actual.numero
            return order.numero
        contador.ultimo += 1
        contador.save(update_fields=['ultimo'])
        Order.objects.filter(pk=order.pk).update(numero=contador.ultimo)
    order.numero = contador.ultimo
    return order.numero
