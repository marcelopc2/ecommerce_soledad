"""Lógica del acceso con código: generar códigos, recordar el celular, links
para entrar sin contraseña, QR y límites contra abusos."""
import hashlib
import logging
import secrets
from datetime import timedelta

import segno
from django.conf import settings
from django.core import signing
from django.core.cache import caches
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from .models import ALFABETO, LARGO_CODIGO, CodigoKit, EnlaceKit, LoteKit

log = logging.getLogger('ingenioblocks.pagos')

MAXIMO_POR_LOTE = 500

# --------------------------------------------------------------------------
# Códigos
# --------------------------------------------------------------------------

def _codigo_nuevo():
    return ''.join(secrets.choice(ALFABETO) for _ in range(LARGO_CODIGO))


def generar_lote(nombre, cantidad, usuario=None):
    """Crea el lote con `cantidad` códigos que no se repiten nunca (ni con
    lotes anteriores). secrets y no random: no se pueden adivinar."""
    if not 1 <= cantidad <= MAXIMO_POR_LOTE:
        raise ValueError(f'La cantidad tiene que ser entre 1 y {MAXIMO_POR_LOTE}.')
    with transaction.atomic():
        lote = LoteKit.objects.create(nombre=nombre, creado_por=usuario)
        creados = 0
        while creados < cantidad:
            try:
                with transaction.atomic():
                    CodigoKit.objects.create(lote=lote, codigo=_codigo_nuevo())
                creados += 1
            except IntegrityError:
                continue   # choca con uno existente (casi imposible): se sortea otro
    return lote


def url_base(request=None):
    """Dirección pública del sitio de los kits, sin barra final.

    KIT_URL en el .env manda (ej. https://ingenioblocks.com/kit). Si no está,
    se arma con la dirección por la que entró quien pide (en local, el
    runserver)."""
    fija = getattr(settings, 'KIT_URL', '')
    if fija:
        return fija.rstrip('/')
    if request is not None:
        return request.build_absolute_uri(reverse('kits:inicio')).rstrip('/')
    return settings.FRONTEND_URL.rstrip('/') + '/kit'


def url_del_codigo(codigo, request=None):
    return f'{url_base(request)}/{codigo.codigo}'


def qr_archivo_svg(texto, color='#2f0053'):
    """El QR como archivo .svg suelto (con margen), para verlo o descargarlo."""
    import io
    buf = io.BytesIO()
    segno.make(texto, error='m', micro=False).save(buf, kind='svg', scale=10, border=2, dark=color, xmldecl=False)
    return buf.getvalue()


def qr_svg(texto, color='#2f0053'):
    """QR como <svg> para meterlo directo en la página (sin archivos ni JS).
    Corrección media (M): aguanta un sticker algo rayado."""
    qr = segno.make(texto, error='m', micro=False)
    return qr.svg_inline(scale=1, border=0, dark=color, omitsize=True)


# --------------------------------------------------------------------------
# Acceso recordado en el celular
# --------------------------------------------------------------------------

COOKIE = 'ib_kit'
_SAL_ACCESO = 'kits.acceso'
DURACION_ACCESO = timedelta(days=400)   # el máximo que respetan los navegadores


def dar_acceso(response, codigo):
    valor = signing.dumps({'c': codigo.pk, 'v': codigo.version}, salt=_SAL_ACCESO)
    response.set_cookie(
        COOKIE, valor, max_age=int(DURACION_ACCESO.total_seconds()),
        httponly=True, samesite='Lax', secure=not settings.DEBUG, path='/kit/')
    return response


def quitar_acceso(response):
    response.delete_cookie(COOKIE, path='/kit/', samesite='Lax')
    return response


def acceso_de(request):
    """El código con el que entró este celular, o None. Deja de servir solo si
    el código se desactiva o se le cambia el correo (sube la versión)."""
    valor = request.COOKIES.get(COOKIE)
    if not valor:
        return None
    try:
        datos = signing.loads(valor, salt=_SAL_ACCESO, max_age=DURACION_ACCESO)
    except signing.BadSignature:
        return None
    codigo = CodigoKit.objects.filter(pk=datos.get('c')).first()
    if (not codigo or codigo.desactivado or not codigo.email
            or codigo.version != datos.get('v')):
        return None
    return codigo


def anotar_visita(codigo):
    """Una vez por hora basta: no escribir en la base en cada página."""
    ahora = timezone.now()
    if not codigo.ultima_visita or ahora - codigo.ultima_visita > timedelta(hours=1):
        CodigoKit.objects.filter(pk=codigo.pk).update(ultima_visita=ahora)


# --------------------------------------------------------------------------
# Activar
# --------------------------------------------------------------------------

class YaActivado(Exception):
    pass


def activar(codigo, email, acepta_novedades=False):
    """Liga el código al correo. Con bloqueo: si dos personas escanean el mismo
    QR a la vez, solo una se queda con él."""
    with transaction.atomic():
        c = CodigoKit.objects.select_for_update().get(pk=codigo.pk)
        if c.desactivado or c.email:
            raise YaActivado
        c.email = email.strip().lower()
        c.activado_en = c.ultima_visita = timezone.now()
        c.acepta_novedades = bool(acepta_novedades)
        c.novedades_aceptadas_en = c.activado_en if acepta_novedades else None
        c.save(update_fields=['email', 'activado_en', 'ultima_visita',
                              'acepta_novedades', 'novedades_aceptadas_en'])
    return c


# --------------------------------------------------------------------------
# Links para entrar sin contraseña
# --------------------------------------------------------------------------

VIGENCIA_ENLACE = timedelta(minutes=30)


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def crear_enlace(codigo):
    token = secrets.token_urlsafe(32)
    EnlaceKit.objects.create(codigo=codigo, token_hash=_hash(token),
                             expira_en=timezone.now() + VIGENCIA_ENLACE)
    return token


def enlace_vigente(token):
    """El enlace si todavía sirve (sin usarlo), o None."""
    e = (EnlaceKit.objects.select_related('codigo')
         .filter(token_hash=_hash(token or ''), usado_en__isnull=True,
                 expira_en__gt=timezone.now()).first())
    if not e or e.codigo.desactivado or not e.codigo.email:
        return None
    return e


def usar_enlace(token):
    """Lo marca usado (una sola vez) y devuelve el código, o None."""
    e = enlace_vigente(token)
    if not e:
        return None
    usados = EnlaceKit.objects.filter(pk=e.pk, usado_en__isnull=True).update(usado_en=timezone.now())
    return e.codigo if usados else None


def mandar_enlace(codigo, request):
    from core.emails import enviar_email
    token = crear_enlace(codigo)
    link = request.build_absolute_uri(reverse('kits:entrar', args=[token]))
    enviar_email('kit_entrar', 'Tu link para entrar a tus manuales de Ingenio Blocks',
                 [codigo.email], {'link': link, 'minutos': int(VIGENCIA_ENLACE.total_seconds() // 60)})


def mandar_bienvenida(codigo, request):
    from core.emails import enviar_email
    enviar_email('kit_activado', 'Tu kit Ingenio Blocks quedó activado',
                 [codigo.email], {'link': request.build_absolute_uri(reverse('kits:inicio')),
                                  'codigo': codigo.formateado})


# --------------------------------------------------------------------------
# Compra del kit del convenio en la tienda (con cupón)
# --------------------------------------------------------------------------

LOTE_COMPRAS = 'Compras en la tienda (convenio)'


def acceso_por_compra(order):
    """Si la orden pagada trae un producto «solo convenio», le crea a la
    persona su código ya activado con el correo de la compra y le manda el
    correo con el código. No da acceso al Aula (ese producto no trae cursos).

    Idempotente: el webhook y el retorno pueden llegar los dos; el código queda
    ligado a la orden y la segunda vez no hace nada. Devuelve el código o None."""
    if not order.products.filter(solo_convenio=True).exists():
        return None
    email = (order.customer_email or '').strip().lower()
    if not email:
        return None
    with transaction.atomic():
        ya = CodigoKit.objects.select_for_update().filter(orden=order).first()
        if ya:
            return ya
        lote, _ = LoteKit.objects.get_or_create(nombre=LOTE_COMPRAS)
        ahora = timezone.now()
        while True:
            try:
                with transaction.atomic():
                    codigo = CodigoKit.objects.create(
                        lote=lote, codigo=_codigo_nuevo(), email=email,
                        activado_en=ahora, orden=order)
                break
            except IntegrityError:
                if CodigoKit.objects.filter(orden=order).exists():
                    return CodigoKit.objects.get(orden=order)
                continue   # el código sorteado ya existía: se sortea otro
    try:
        from core.emails import enviar_email
        enviar_email('kit_comprado', 'Tus manuales de Ingenio Blocks ya están listos',
                     [codigo.email], {'link': url_del_codigo(codigo), 'codigo': codigo.formateado,
                                      'web': url_base().split('://', 1)[-1]})
    except Exception:
        log.exception('No se pudo mandar el correo del kit de la orden %s', order.order_id)
    return codigo


# --------------------------------------------------------------------------
# Límites contra abusos (probar códigos al azar, llenar a alguien de correos)
# --------------------------------------------------------------------------

def ip_de(request):
    # nginx manda la IP real en X-Real-IP; detrás de él REMOTE_ADDR es 127.0.0.1.
    return request.META.get('HTTP_X_REAL_IP') or request.META.get('REMOTE_ADDR', '')


def demasiados(clave, maximo, ventana=3600):
    """Suma un intento y dice si ya se pasó del máximo en la ventana.

    Usa el caché en disco ('alertas') y no el de memoria: lo comparten todos
    los procesos del sitio, así que el límite es uno solo y no uno por proceso."""
    cache = caches['alertas']
    clave = 'kits:' + hashlib.sha256(clave.encode()).hexdigest()[:32]
    if cache.add(clave, 1, ventana):
        return False
    try:
        n = cache.incr(clave)
    except ValueError:
        cache.set(clave, 1, ventana)
        n = 1
    return n > maximo


# --------------------------------------------------------------------------
# Cupones únicos del convenio (se le entregan a La Araucana para repartir)
# --------------------------------------------------------------------------

LARGO_CUPON = 10


def generar_cupones(nombre, cantidad, producto, usuario=None):
    """Crea el lote con `cantidad` cupones de un solo uso, solo para
    `producto`. No vencen; se apagan desde el panel. No descuentan nada: el
    precio del convenio es el del producto, el cupón es la llave."""
    from payments.models import Coupon, LoteCupones
    if not 1 <= cantidad <= MAXIMO_POR_LOTE:
        raise ValueError(f'La cantidad tiene que ser entre 1 y {MAXIMO_POR_LOTE}.')
    with transaction.atomic():
        lote = LoteCupones.objects.create(nombre=nombre, producto=producto, creado_por=usuario)
        creados = 0
        while creados < cantidad:
            codigo = ''.join(secrets.choice(ALFABETO) for _ in range(LARGO_CUPON))
            try:
                with transaction.atomic():
                    Coupon.objects.create(
                        code=codigo, description=f'Convenio · {nombre}', value=0,
                        discount_type=Coupon.PORCENTAJE, max_uses=1,
                        producto=producto, lote=lote)
                creados += 1
            except IntegrityError:
                continue   # ya existía un cupón con ese código: se sortea otro
    return lote
