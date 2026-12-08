import base64
import logging
from urllib.parse import quote
from datetime import datetime, time, timedelta
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.db.models import Q, Sum, Max, Count
from django.db.models.functions import Lower
from django.contrib.auth import authenticate, get_user_model, login, logout, update_session_auth_hash
from django.db import transaction
from django.http import HttpResponse, FileResponse, Http404
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError as DjangoValidationError
from django.shortcuts import render, redirect, get_object_or_404
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from catalog.models import (
    Product, FAQ, Testimonial, LandingVideo, LandingStep,
    SeccionClub, SeccionConcurso, GanadorConcurso,
)
from invoicing.models import Invoice
from invoicing.services import get_organization, issue_invoice_for_order
from lms.models import AjustesAula, Course, CourseCategory, Lesson, Membership, Diploma
from lms.services import (
    get_course_access, precargar_listado, reanudar_goteo, send_reset_email,
)
from comunicaciones import envio as masivos
from comunicaciones.models import BajaDeCorreo, DestinatarioMasivo, EnvioMasivo
from comunicaciones.preferencias import AULA, NOVEDADES, correos_de_gestion
from comunicaciones.plantillas import plantillas as plantillas_de_correo
from . import busqueda
from payments.models import AjustesCobros, Coupon, Order, Suscripcion
from shipments.models import PuntoRetiro
from shipments.services import send_dispatch_email, send_pickup_ready_email
from .forms import (
    LoginForm, ProductForm, CourseForm, CourseCategoryForm, LessonForm, MembershipForm,
    DiplomaForm, FAQForm, TestimonialForm, LandingVideoForm, LandingStepForm,
    MembershipExpiryForm, StaffUserForm, AjustesAulaForm, SeccionClubForm, SeccionConcursoForm, GanadorConcursoForm,
    CouponForm, PuntoRetiroForm,
    MiCuentaForm, EnvioMasivoForm,
)

log = logging.getLogger('ingenioblocks.pagos')


def staff_required(view):
    """Solo usuarios staff; si no hay sesión, manda al login del panel."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_staff:
            return redirect(f"{reverse('panel:login')}?next={request.path}")
        return view(request, *args, **kwargs)

    return wrapper


def is_search_request(request):
    """True si es una petición htmx dirigida (búsqueda en vivo), no una navegación boosted."""
    return request.headers.get('HX-Request') == 'true' and request.headers.get('HX-Boosted') != 'true'


# Alias genérico: mismo chequeo que is_search_request, pero para vistas que no
# son de búsqueda (ej. detalle de membresía). hx-boost pone HX-Request=true en
# TODA navegación de un <a> normal (heredan hx-boost del <body>), así que hay
# que distinguirlo de una petición htmx "real" con su propio hx-target: boost
# necesita recibir la página completa (con sidebar) para reemplazar el <body>
# correctamente; solo las acciones con hx-target propio quieren el fragmento.
is_htmx_partial_request = is_search_request


def is_htmx(request):
    return request.headers.get('HX-Request') == 'true'


def _sort_params(request, allowed):
    """Lee sort/dir de la query y los valida contra las columnas ordenables de la
    tabla. Devuelve además next_dir: la dirección que debe pedir cada cabecera en
    su próximo clic (la actual invertida si ya se está ordenando por ella)."""
    sort = request.GET.get('sort', '').strip()
    direction = request.GET.get('dir', 'asc').strip()
    if direction not in ('asc', 'desc'):
        direction = 'asc'
    if sort not in allowed:
        sort = ''
    next_dir = {col: ('desc' if sort == col and direction == 'asc' else 'asc') for col in allowed}
    return sort, direction, next_dir


# ---------- Autenticación ----------

def login_view(request):
    if request.user.is_authenticated and request.user.is_staff:
        return redirect('panel:dashboard')

    form = LoginForm(request.POST or None)
    error = ''
    if request.method == 'POST' and form.is_valid():
        # Si django-axes tiene bloqueada la combinación usuario+IP, su backend
        # lanza PermissionDenied, pero Django la ATRAPA dentro de authenticate()
        # y devuelve None (no se propaga acá). Quien corta la respuesta es
        # AxesMiddleware, que la reemplaza por la página de bloqueo
        # (AXES_LOCKOUT_TEMPLATE). Por eso acá no hay try/except: sería código
        # muerto y daría la falsa impresión de que el bloqueo se maneja aquí.
        user = authenticate(
            request,
            username=_username_de(form.cleaned_data['email']),
            password=form.cleaned_data['password'],
        )
        if user and user.is_staff:
            login(request, user)
            return redirect(_safe_next(request) or 'panel:dashboard')
        error = 'Credenciales incorrectas o la cuenta no tiene permisos de administración.'

    return render(request, 'panel/login.html', {'form': form, 'error': error})


def _username_de(correo):
    """Traduce el correo escrito en el formulario al `username` real de esa cuenta.

    El formulario pide el correo, pero `authenticate()` busca por el campo de
    identificación de Django, que es `username`. Las cuentas de alumno se crean
    con username=email y coincidían de casualidad; una creada con
    `createsuperuser` no (la del proyecto tiene username "admin"), así que su
    clave correcta era rechazada como si estuviera mala y no había forma de
    entrar con ella.

    Si el correo no existe se devuelve tal cual: authenticate() falla igual, pero
    recorriendo el mismo camino que una clave equivocada, sin delatar cuáles
    correos están registrados.
    """
    from django.contrib.auth.models import User
    cuenta = User.objects.filter(email__iexact=correo.strip()).order_by('pk').first()
    return cuenta.username if cuenta else correo


def _safe_next(request):
    """Devuelve ?next= solo si apunta a este mismo sitio.

    Sin validar, `?next=https://sitio-falso.cl` mandaría al staff -recién
    autenticado de verdad- a una copia del panel que le pide la clave otra vez.
    Es la misma comprobación que hace el LoginView de Django."""
    destino = request.GET.get('next') or ''
    if destino and url_has_allowed_host_and_scheme(
        destino, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        return destino
    return ''


def logout_view(request):
    logout(request)
    return redirect('panel:login')


# ---------- Dashboard ----------

@staff_required
def dashboard(request):
    now = timezone.now()
    paid_orders = Order.objects.filter(status='PAID')
    recent_orders = paid_orders.order_by('-created_at').prefetch_related('products')[:6]
    recent_memberships = Membership.objects.select_related('user').order_by('-updated_at')[:6]

    # Lo que hay que HACER hoy, con el botón que lleva directo a resolverlo.
    # Solo se muestran los que tienen algo: una bandeja con ceros es ruido.
    from catalog.models import MensajeContacto
    from comunicaciones.models import AjustesCorreos
    pendientes = [p for p in [
        (1 if (settings.ENVIAR_CORREOS and AjustesCorreos.obtener().pausar_correos_a_clientes) else 0,
         'bi-envelope-slash', 'Correos a clientes en pausa',
         'No le llega ningún correo a las familias (compras, claves, avisos). Quítala en Interruptores.',
         reverse('panel:interruptores'), 'red'),
        (MensajeContacto.objects.filter(leido=False, es_spam=False).count(), 'bi-chat-left-text', 'Mensajes sin leer',
         'Llegaron por el formulario de contacto de la portada.', reverse('panel:mensajes') + '?ver=sin_leer', 'purple'),
        (Order.objects.filter(ORDERS_POR_DESPACHAR).count(), 'bi-truck', 'Pedidos por despachar',
         'Pagados con envío que todavía no salen.', reverse('panel:orders') + '?estado=por_despachar', 'yellow'),
        (Order.objects.filter(ORDERS_SIN_BOLETA).count(), 'bi-receipt', 'Boletas sin emitir',
         'Pedidos cobrados cuya boleta falló o no se creó.', reverse('panel:orders') + '?estado=sin_boleta', 'red'),
        (Suscripcion.objects.filter(estado=Suscripcion.SUSPENDIDA).count(), 'bi-credit-card-2-back',
         'Suscripciones suspendidas', 'El cobro mensual falló y ya no se reintenta solo.',
         reverse('panel:suscripciones') + '?estado=' + Suscripcion.SUSPENDIDA, 'red'),
        (Membership.objects.filter(_por_vencer(now)).count(), 'bi-hourglass-bottom', 'Alumnos que vencen esta semana',
         'Sin cobro automático: un buen momento para escribirles.', reverse('panel:memberships') + '?estado=por_vencer', 'purple'),
    ] if p[0]]

    from .metricas import resumen
    return render(request, 'panel/dashboard.html', {
        'mes': resumen(),
        'pendientes': pendientes,
        'recent_orders': recent_orders,
        'recent_memberships': recent_memberships,
        'section': 'dashboard',
    })


# ---------- Productos ----------

def _products_queryset(q, orden_previo=None):
    """Productos de portada primero (ordenados por landing_order), luego el resto
    por más reciente. Así quedan agrupados y el drag & drop de la tabla no se
    mezcla con productos que no están en la portada.

    `orden_previo`: lista de pks tal como el navegador los tiene en pantalla (la
    manda el propio cliente, ver pnlOrdenDeFilas en products.html). Con ella las
    filas se devuelven en ese mismo orden en vez de reagruparse al instante:
    apagar un producto lo mandaba abajo y además renumeraba a los que quedaban,
    así que saltaban varias filas a la vez sin que nadie hubiera arrastrado
    nada. El reagrupado real se ve en la siguiente carga completa de la página."""
    items = Product.objects.select_related('category').order_by(
        '-show_on_landing', 'landing_order', '-created_at',
    )
    if q:
        items = items.filter(Q(name__icontains=q) | Q(slug__icontains=q) | Q(category__name__icontains=q))
    if not orden_previo:
        return items

    posicion = {pk: i for i, pk in enumerate(orden_previo)}
    # Un producto que no estaba en la lista previa (recién creado en otra
    # pestaña) va al final en vez de romper el orden.
    return sorted(items, key=lambda p: posicion.get(p.pk, len(posicion)))


@staff_required
def products(request):
    q = request.GET.get('q', '').strip()
    ctx = {
        'products': _products_queryset(q), 'section': 'products', 'q': q,
        # cuántos lugares de la portada están ocupados (ver product_toggle_landing)
        'en_portada': _en_portada(), 'portada_max': PORTADA_MAX,
    }
    if is_search_request(request):
        return render(request, 'panel/partials/products_rows.html', ctx)
    return render(request, 'panel/products.html', ctx)


@staff_required
def product_form(request, pk=None):
    product = get_object_or_404(Product, pk=pk) if pk else None
    form = ProductForm(request.POST or None, instance=product)
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(request, f'Producto "{obj.name}" guardado.')
        return redirect('panel:products')
    return render(request, 'panel/product_form.html', {
        'form': form, 'product': product, 'section': 'products',
    })


@staff_required
@require_POST
def product_delete(request, pk):
    """Elimina un producto, salvo que ya se haya vendido.

    `Order.products` es un M2M sin modelo intermedio: al borrar el producto
    desaparecen las filas de la tabla de unión y los pedidos históricos quedan
    con su total pero SIN líneas. Eso destruye el historial de ventas y hace
    imposible re-emitir una boleta. Un producto vendido se desactiva, no se borra.
    """
    product = get_object_or_404(Product, pk=pk)
    name = product.name

    pedidos = product.orders.count()
    if pedidos:
        messages.error(
            request,
            f'No se puede eliminar "{name}": aparece en {pedidos} pedido'
            f'{"s" if pedidos != 1 else ""} y se perdería ese historial de '
            f'ventas. Si ya no lo vendes, desmarca "Activo": deja de aparecer '
            f'en la tienda y los pedidos quedan intactos.'
        )
        return redirect('panel:products')

    # Los cupones del convenio apuntan al producto (PROTECT): borrarlo
    # reventaba con un error 500.
    if product.lotes_cupones.exists() or product.cupones_exclusivos.exists():
        messages.error(
            request,
            f'No se puede eliminar "{name}": tiene cupones del convenio. Si ya no '
            f'lo vendes, apaga su ojo en la lista.'
        )
        return redirect('panel:products')

    product.delete()
    if is_htmx(request):
        # devolvemos vacío: la fila se desvanece (swap con animación)
        return HttpResponse('')
    messages.success(request, f'Producto "{name}" eliminado.')
    return redirect('panel:products')


#: La portada muestra exactamente 4 tarjetas (3 normales + 1 ancha).
PORTADA_MAX = 4


@staff_required
@require_POST
def product_toggle_landing(request, pk):
    """Enciende o apaga un producto en la portada, desde la propia lista.

    Antes esto era un check dentro del formulario del producto, mientras el
    ORDEN se decidía arrastrando en la lista. Dos controles en dos pantallas
    para un mismo resultado, y con una trampa: se podía marcar el check, guardar
    y que el producto no apareciera igual, porque quedaba en una cola invisible
    más allá de los 4 lugares de la portada.

    Ahora se decide en un solo lugar y con un tope explícito: si ya hay 4, el
    ojo de los demás viene deshabilitado y el aviso dice qué hacer.

    El ojo mueve `is_active` junto con `show_on_landing`: en esta tienda los
    productos se venden desde la portada, así que "publicado" y "destacado" son
    la misma decisión. Tenerlas separadas permitía estados que no le sirven a
    nadie, como un producto a la venta que no aparece en ninguna parte."""
    product = get_object_or_404(Product, pk=pk)
    # El orden que se está viendo y la búsqueda activa viajan en la petición: sin
    # ellos la respuesta reagrupaba la tabla y borraba el filtro, o sea todo se
    # movía de lugar sin que nadie lo hubiera arrastrado (ver pnlOrdenDeFilas).
    q = request.POST.get('q', '').strip()
    orden_previo = [
        int(x) for x in request.POST.get('orden', '').split(',') if x.strip().isdigit()
    ]

    if product.solo_convenio:
        # No va en la portada: el ojo solo lo pone o lo saca de la venta.
        product.is_active = not product.is_active
        product.save(update_fields=['is_active'])
        messages.success(request, f'"{product.name}" ' + (
            'se puede comprar otra vez con los cupones del convenio.' if product.is_active
            else 'ya no se puede comprar, ni con cupón.'))
    elif product.show_on_landing:
        product.show_on_landing = False
        product.is_active = False
        product.landing_order = 0
        product.save(update_fields=['show_on_landing', 'is_active', 'landing_order'])
        messages.success(request, f'"{product.name}" ya no se vende ni se muestra.')
    elif _en_portada() >= PORTADA_MAX:
        messages.error(
            request,
            f'La portada muestra {PORTADA_MAX} productos y ya están los '
            f'{PORTADA_MAX}. Saca uno primero para poder poner este.'
        )
    else:
        product.show_on_landing = True
        product.is_active = True
        product.save(update_fields=['show_on_landing', 'is_active'])
        messages.success(request, f'"{product.name}" ya está a la venta en la portada.')

    _renumerar_portada(orden_previo)

    return render(request, 'panel/partials/products_panel.html', {
        'products': _products_queryset(q, orden_previo=orden_previo), 'q': q,
        'en_portada': _en_portada(), 'portada_max': PORTADA_MAX, 'oob': True,
    })


def _en_portada():
    return Product.objects.filter(show_on_landing=True).count()


def _renumerar_portada(orden_en_pantalla):
    """Numera del 1 al N los productos de la portada siguiendo el orden en que
    aparecen en la tabla.

    El número es SIEMPRE la posición que se ve, no un contador aparte. Antes se
    le asignaba al que se encendía "el último lugar libre", así que apagar el 2
    y volver a encenderlo lo dejaba de 3 mientras el de más abajo pasaba a 2:
    los números decían una cosa y las filas otra.

    `orden_en_pantalla` son los pks tal como los tiene el navegador. Un producto
    que no venga en esa lista (pantalla filtrada por una búsqueda) queda al final
    conservando su orden anterior."""
    posicion = {pk: i for i, pk in enumerate(orden_en_pantalla)}
    # sorted() es estable: los que no están en pantalla mantienen entre sí el
    # orden que traen de la consulta.
    en_portada = sorted(
        Product.objects.filter(show_on_landing=True).order_by('landing_order', 'id'),
        key=lambda p: posicion.get(p.pk, len(posicion)),
    )
    cambios = []
    for i, p in enumerate(en_portada, start=1):
        if p.landing_order != i:
            p.landing_order = i
            cambios.append(p)
    if cambios:
        Product.objects.bulk_update(cambios, ['landing_order'])


@staff_required
@require_POST
def products_reorder(request):
    """Guarda el nuevo orden (arrastrar y soltar) de los productos de la portada.
    Recibe 'order' como lista repetida de ids en el orden final; solo reordena
    los productos que ya están marcados para la portada (show_on_landing=True).
    Devuelve la tabla completa para reflejar el nuevo orden (sin recargar)."""
    # Misma regla que al prender el ojo: el número es la posición en la tabla.
    order_ids = [int(pid) for pid in request.POST.getlist('order') if pid.isdigit()]
    _renumerar_portada(order_ids)

    return render(request, 'panel/partials/products_panel.html', {
        'products': _products_queryset(''), 'q': '',
        'en_portada': _en_portada(), 'portada_max': PORTADA_MAX, 'oob': True,
    })


# ---------- Cursos ----------

def _sequence_items(q=''):
    """Cursos + diplomas mezclados por su `order` (la secuencia que arma el staff).
    Cada item: {'kind': 'course'|'diploma', 'obj': <modelo>, 'order': int}.
    Los cursos traen el desglose de recursos por tipo (pdf/video/imagen) ya
    contado en la consulta, para mostrarlo en la lista sin queries extra, y sus
    categorías prefetcheadas por lo mismo: son una columna de la lista."""
    courses = Course.objects.annotate(
        pdf_count=Count('lessons', filter=Q(lessons__lesson_type='PDF')),
        video_count=Count('lessons', filter=Q(lessons__lesson_type='VIDEO')),
        image_count=Count('lessons', filter=Q(lessons__lesson_type='IMAGE')),
    ).prefetch_related('categorias_del_curso__categoria')
    diplomas = Diploma.objects.all()
    if q:
        courses = courses.filter(Q(title__icontains=q) | Q(slug__icontains=q))
        diplomas = diplomas.filter(title__icontains=q)
    items = [{'kind': 'course', 'obj': c, 'order': c.order} for c in courses]
    items += [{'kind': 'diploma', 'obj': d, 'order': d.order} for d in diplomas]
    items.sort(key=lambda x: (x['order'], 0 if x['kind'] == 'course' else 1))
    return items


@staff_required
def courses(request):
    q = request.GET.get('q', '').strip()
    ctx = {'items': _sequence_items(q), 'section': 'courses', 'q': q}
    if is_search_request(request):
        return render(request, 'panel/partials/courses_rows.html', ctx)
    return render(request, 'panel/courses.html', ctx)


@staff_required
@require_POST
def courses_reorder(request):
    """Guarda el nuevo orden de la secuencia (cursos Y diplomas mezclados). Los
    ids vienen tipados: 'course-5' / 'diploma-2'. Renumera todo 1..N en un mismo
    espacio de orden, de modo que los diplomas queden intercalados entre cursos."""
    tokens = request.POST.getlist('order')
    course_updates, diploma_updates = [], []
    courses_by_id = {c.id: c for c in Course.objects.all()}
    diplomas_by_id = {d.id: d for d in Diploma.objects.all()}
    for i, tok in enumerate(tokens, start=1):
        kind, _, sid = tok.partition('-')
        if not sid.isdigit():
            continue
        pk = int(sid)
        if kind == 'course' and pk in courses_by_id:
            c = courses_by_id[pk]
            if c.order != i:
                c.order = i
                course_updates.append(c)
        elif kind == 'diploma' and pk in diplomas_by_id:
            d = diplomas_by_id[pk]
            if d.order != i:
                d.order = i
                diploma_updates.append(d)
    if course_updates:
        Course.objects.bulk_update(course_updates, ['order'])
    if diploma_updates:
        Diploma.objects.bulk_update(diploma_updates, ['order'])
    return render(request, 'panel/partials/courses_rows.html', {'items': _sequence_items(), 'q': ''})


@staff_required
def course_form(request, pk=None):
    """Página única para un curso: sus datos (nombre, descripción, etc.) y sus
    recursos (videos/PDF/imágenes) en dos secciones. La sección de recursos solo
    se muestra si el curso ya existe (hace falta su id para asociarlos).
    Dos formularios en la misma página, distinguidos por el campo oculto
    'form_name' para saber cuál se envió."""
    course = get_object_or_404(Course, pk=pk) if pk else None
    form = CourseForm(instance=course)
    lesson_form = LessonForm()

    if request.method == 'POST' and request.POST.get('form_name') == 'lesson' and course:
        lesson_form = LessonForm(request.POST, request.FILES)
        if lesson_form.is_valid():
            lesson = lesson_form.save(commit=False)
            lesson.course = course
            last = course.lessons.aggregate(m=Max('order'))['m'] or 0
            lesson.order = last + 1
            lesson.save()
            messages.success(request, f'Recurso "{lesson.title}" agregado.')
            return redirect('panel:course_edit', pk=course.pk)
    elif request.method == 'POST':
        form = CourseForm(request.POST, request.FILES, instance=course)
        if form.is_valid():
            obj = form.save()
            messages.success(request, f'Curso "{obj.title}" guardado.')
            return redirect('panel:course_edit', pk=obj.pk)

    return render(request, 'panel/course_form.html', {
        'form': form, 'lesson_form': lesson_form, 'course': course,
        'lessons': course.lessons.all() if course else None,
        'section': 'courses',
    })


@staff_required
@require_POST
def course_delete(request, pk):
    """Elimina un curso, salvo que ya lo tengan alumnos.

    Borrar el curso arrastra en cascada sus lecciones, el CourseProgress y el
    LessonProgress de TODOS los alumnos que lo tengan: gente que pagó pierde su
    avance, de forma irreversible y con un solo clic en un botón que tiene el
    mismo peso visual que "Editar". Se prefiere ocultarlo (is_active=False),
    que saca el curso de la vista del alumno sin destruir nada.
    """
    course = get_object_or_404(Course, pk=pk)
    title = course.title

    alumnos = Membership.objects.filter(courses=course).count()
    if alumnos:
        messages.error(
            request,
            f'No se puede eliminar "{title}": {alumnos} alumno'
            f'{"s lo tienen" if alumnos != 1 else " lo tiene"} asignado y se '
            f'perdería su avance. Si ya no quieres mostrarlo, desmarca '
            f'"Activo" en el curso: deja de aparecer y no se borra nada.'
        )
        # Se redirige (y no se devuelve vacío) también en htmx, para que la
        # fila NO desaparezca de la tabla y se vea el mensaje.
        return redirect('panel:courses')

    course.delete()
    if is_htmx(request):
        return HttpResponse('')
    messages.success(request, f'Curso "{title}" y sus lecciones eliminados.')
    return redirect('panel:courses')


@staff_required
@require_POST
def course_toggle_active(request, pk):
    """Muestra u oculta un modelo desde la propia lista — mismo ojo que en
    Productos, Videos y Testimonios. Devuelve la tabla completa y no solo la
    fila porque el orden es una secuencia: se lee mejor viéndola entera."""
    c = get_object_or_404(Course, pk=pk)
    c.is_active = not c.is_active
    c.save(update_fields=['is_active'])
    verbo = 'se muestra' if c.is_active else 'quedó oculto'
    messages.success(request, f'El modelo "{c.title}" {verbo} en el Aula.')
    q = request.POST.get('q', '').strip()
    return render(request, 'panel/partials/courses_rows.html',
                  {'items': _sequence_items(q), 'q': q})


@staff_required
@require_POST
def diploma_toggle_active(request, pk):
    """El mismo ojo para los diplomas: viven en la misma tabla que los modelos."""
    d = get_object_or_404(Diploma, pk=pk)
    d.is_active = not d.is_active
    d.save(update_fields=['is_active'])
    verbo = 'se puede ganar' if d.is_active else 'quedó oculto'
    messages.success(request, f'El diploma "{d.title}" {verbo}.')
    q = request.POST.get('q', '').strip()
    return render(request, 'panel/partials/courses_rows.html',
                  {'items': _sequence_items(q), 'q': q})


# ---------- Diplomas ----------

@staff_required
def diploma_form(request, pk=None):
    diploma = get_object_or_404(Diploma, pk=pk) if pk else None
    form = DiplomaForm(request.POST or None, request.FILES or None, instance=diploma)
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(request, f'Diploma "{obj.title}" guardado.')
        return redirect('panel:courses')
    return render(request, 'panel/diploma_form.html', {
        'form': form, 'diploma': diploma, 'section': 'courses',
    })


@staff_required
@require_POST
def diploma_delete(request, pk):
    diploma = get_object_or_404(Diploma, pk=pk)
    title = diploma.title
    diploma.delete()
    if is_htmx(request):
        return HttpResponse('')
    messages.success(request, f'Diploma "{title}" eliminado.')
    return redirect('panel:courses')


@staff_required
def diploma_preview(request, pk):
    """Vista previa del diploma con datos ficticios (nunca datos de un alumno
    real), para que el staff vea el diseño antes de publicarlo. La plantilla
    marca claramente que es una vista previa, no un diploma real."""
    diploma = get_object_or_404(Diploma, pk=pk)
    return render(request, 'lms/diploma.html', {
        'diploma': diploma,
        'student_name': 'Nombre de Ejemplo',
        # El mismo número que vería un alumno real: así la vista previa sirve
        # para comprobar que la categoría quedó bien elegida.
        'desafios': diploma.desafios,
        'awarded_at': timezone.now(),
        'is_preview': True,
    })


# ---------- Recursos (lecciones) ----------
# El alta de recursos vive en course_form (sección 2 de la página del curso).
# Acá solo quedan las acciones puntuales: reordenar y eliminar.

@staff_required
@require_POST
def lessons_reorder(request, pk):
    """Reordena los recursos de un curso (arrastrar y soltar)."""
    course = get_object_or_404(Course, pk=pk)
    order_ids = [int(lid) for lid in request.POST.getlist('order') if lid.isdigit()]
    by_id = {l.id: l for l in course.lessons.all()}
    to_update = []
    for i, lid in enumerate(order_ids, start=1):
        l = by_id.get(lid)
        if l and l.order != i:
            l.order = i
            to_update.append(l)
    if to_update:
        Lesson.objects.bulk_update(to_update, ['order'])
    return render(request, 'panel/partials/lessons_rows.html', {'course': course, 'lessons': course.lessons.all()})


#: Los archivos que puede traer un recurso. Al reemplazar o quitar uno, el
#: viejo se borra del disco: Django nunca borra archivos solo.
_ARCHIVOS_DE_RECURSO = ('video_file', 'pdf_file', 'image_file')


@staff_required
def lesson_edit(request, pk):
    """Editar un recurso sin tener que borrarlo y volver a crearlo.

    Borrar y recrear no era solo más trabajo: el recurso nuevo cae al final del
    curso y los alumnos que ya lo habían visto pierden esa marca. Editando se
    conservan el lugar en el orden y el avance.
    """
    lesson = get_object_or_404(Lesson.objects.select_related('course'), pk=pk)
    antes = {c: getattr(lesson, c).name for c in _ARCHIVOS_DE_RECURSO}

    if request.method == 'POST':
        lesson_form = LessonForm(request.POST, request.FILES, instance=lesson)
        if lesson_form.is_valid():
            lesson = lesson_form.save()
            for campo, nombre in antes.items():
                if nombre and getattr(lesson, campo).name != nombre:
                    getattr(lesson, campo).storage.delete(nombre)
            messages.success(request, f'Recurso "{lesson.title}" guardado.')
            return redirect('panel:course_edit', pk=lesson.course_id)
    else:
        lesson_form = LessonForm(instance=lesson)

    return render(request, 'panel/lesson_form.html', {
        'lesson': lesson, 'course': lesson.course, 'lesson_form': lesson_form,
        'section': 'courses',
    })


@staff_required
@require_POST
def lesson_delete(request, pk):
    lesson = get_object_or_404(Lesson, pk=pk)
    course_pk = lesson.course_id
    title = lesson.title
    lesson.delete()
    if is_htmx(request):
        return HttpResponse('')
    messages.success(request, f'Recurso "{title}" eliminado.')
    return redirect('panel:course_edit', pk=course_pk)


@staff_required
def lesson_preview(request, pk):
    """Fragmento para el modal de vista previa de un recurso (video/imagen/pdf)."""
    lesson = get_object_or_404(Lesson, pk=pk)
    return render(request, 'panel/partials/lesson_preview_modal.html', {'lesson': lesson})


@staff_required
def lesson_preview_image(request, pk):
    lesson = get_object_or_404(Lesson, pk=pk)
    if not lesson.image_file:
        raise Http404
    return FileResponse(lesson.image_file.open('rb'))


@staff_required
@xframe_options_sameorigin
def lesson_preview_pdf(request, pk):
    lesson = get_object_or_404(Lesson, pk=pk)
    if not lesson.pdf_file:
        raise Http404
    return FileResponse(lesson.pdf_file.open('rb'), content_type='application/pdf')


# ---------- Membresías ----------

MEMBERSHIP_DB_SORT_FIELDS = {
    'alumno': 'student_name',
    'apoderado': 'parent_name',
    'inicio': 'created_at',
    'vencimiento': 'expires_at',
}
# progreso y estado no son columnas de la base: se calculan por membresía, así que
# se ordenan en Python más abajo (después de armar las filas).
MEMBERSHIP_SORT_COLUMNS = ['alumno', 'apoderado', 'inicio', 'vencimiento', 'progreso', 'estado']


def _estado_para_buscar(fila):
    """Las palabras con que alguien buscaría a un alumno por su estado."""
    palabras = []
    if fila['paused_at']:
        palabras.append('pausada pausado en pausa')
    elif fila['sin_vencimiento'] or fila['expires_at'] > timezone.now():
        palabras.append('activa activo vigente')
    else:
        palabras.append('vencida vencido')
    if fila['sin_vencimiento']:
        palabras.append('sin vencimiento')
    if fila['es_legado']:
        palabras.append('legado migrado wordpress')
    return ' '.join(palabras)


# ---------- Alumnos <-> suscripciones ----------
#
# Son dos pantallas a propósito (el acceso al Aula y el cobro automático son
# cosas distintas, y la mayoría de los alumnos pagó una sola vez), pero es la
# misma persona: se cruzan por correo, que es lo que comparten. La suscripción
# no apunta al usuario porque las traídas de WordPress se importan antes que
# las cuentas y tienen que sobrevivir a una re-importación de alumnos.

def _correo_de(m):
    return (m.user.email or m.user.username or '').strip().lower()


def _historial_wp(m):
    """La historia de esta familia en la página anterior, con un resumen.

    PMPro abre un periodo nuevo en cada renovación y cada cambio de plan, así
    que contar periodos no dice nada: alguien que pagó 14 meses seguidos tiene
    14. Por eso se juntan en TRAMOS de acceso continuo (un corte de hasta 2 días
    no cuenta: es el reintento de un cobro). Cada tramo que se cerró es una vez
    que se le cortó el acceso; cada tramo después del primero, una vez que volvió.
    """
    from datetime import timedelta as _td
    from lms.models import HistorialWordPress as H, PerfilWordPress

    todo = list(H.objects.filter(email__iexact=_correo_de(m)))
    # Los correos van en su propia lista: son muchos (uno por cada aviso de
    # modelo nuevo) y en la tabla taparían las compras.
    correos = sorted((r for r in todo if r.tipo == H.CORREO), key=lambda r: r.fecha, reverse=True)
    registros = [r for r in todo if r.tipo != H.CORREO]
    perfil = PerfilWordPress.objects.filter(email__iexact=_correo_de(m)).first()
    if not registros and not correos and not perfil:
        return None
    datos = _perfil_legible(perfil.datos) if perfil else None
    if not registros:
        return {'registros': [], 'correos': correos, 'perfil': datos, 'solo_perfil': True}

    # Para la tabla: lo más nuevo arriba y, el mismo día, la compra antes que
    # el periodo que abrió. Los periodos de cero días son el rastro de un
    # cambio de plan en el mismo momento de la compra: no dicen nada y ensucian.
    orden = {H.COMPRA: 0, H.RENOVACION: 0, H.RESUSCRIPCION: 0, H.SUSCRIPCION: 1, H.PERIODO: 2}
    tabla = sorted(
        (r for r in registros
         if not (r.tipo == H.PERIODO and r.fecha_fin and (r.fecha_fin - r.fecha) < _td(days=1))),
        key=lambda r: (-r.fecha.date().toordinal(), orden[r.tipo]),
    )
    for r in tabla:
        producto, _, cada = r.detalle.partition(' · ')
        r.producto = producto or '—'
        r.extra = ' · '.join(x for x in (cada, r.medio_pago) if x)
        r.notas_legibles = [(_fecha_iso(f), t) for f, t in (r.notas or []) if t]
    compras = [r for r in registros if r.tipo in (H.COMPRA, H.RENOVACION, H.RESUSCRIPCION)]
    pagadas = [r for r in compras if r.pagado]
    ahora = timezone.now()
    tramos = []   # [inicio, fin]; fin None = sigue abierto
    for r in sorted((r for r in registros if r.tipo == H.PERIODO), key=lambda r: r.fecha):
        fin = r.fecha_fin if r.fecha_fin and r.fecha_fin < ahora else None
        if tramos and (tramos[-1][1] is None or r.fecha - tramos[-1][1] <= _td(days=2)):
            if tramos[-1][1] is not None:
                tramos[-1][1] = None if fin is None else max(tramos[-1][1], fin)
        else:
            tramos.append([r.fecha, fin])
    dias = sum(((fin or ahora) - inicio).days for inicio, fin in tramos)
    return {
        'registros': tabla,
        'compras': len(pagadas),
        'total': sum(r.monto for r in pagadas),
        'renovaciones': sum(1 for r in pagadas if r.tipo == H.RENOVACION),
        'fallidas': sum(1 for r in compras if r.estado == 'Falló el pago'),
        'meses': round(dias / 30.4),
        'cortes': sum(1 for _, fin in tramos if fin is not None),
        'reactivaciones': max(len(tramos) - 1, 0),
        'desde': min(r.fecha for r in registros),
        'ultima_compra': max((r.fecha for r in pagadas), default=None),
        'correos': correos,
        'perfil': datos,
    }


def _fecha_iso(texto):
    """'2025-07-07 14:32:21' o ISO -> datetime (o None). Para fechas guardadas como texto en JSON."""
    from django.utils.dateparse import parse_datetime
    try:
        return parse_datetime((texto or '').replace(' ', 'T', 1)) if texto else None
    except ValueError:
        return None


def _perfil_legible(datos):
    """Los datos de PerfilWordPress listos para la ficha."""
    def direccion(d):
        if not d:
            return None
        nombre = ' '.join(x for x in (d.get('first_name'), d.get('last_name')) if x)
        lugar = ', '.join(x for x in (d.get('address_1'), d.get('address_2'), d.get('city'), d.get('state')) if x)
        return {'nombre': nombre, 'lugar': lugar, 'telefono': d.get('phone', '')}
    return {
        'registrado': _fecha_iso(datos.get('registrado')),
        'ultima_actividad': _fecha_iso(datos.get('ultima_actividad')),
        'ingresos': datos.get('ingresos'),
        'ultimo_ingreso': datos.get('ultimo_ingreso'),
        'facturacion': direccion(datos.get('facturacion')),
        'despacho': direccion(datos.get('despacho')),
    }


def _suscripciones_por_correo(correos):
    """{correo: suscripción a mostrar} — la vigente si hay, si no la más nueva."""
    prioridad = {Suscripcion.ACTIVA: 0, Suscripcion.PAUSADA: 1, Suscripcion.SUSPENDIDA: 2,
                 Suscripcion.CANCELADA: 3}
    salida = {}
    subs = (Suscripcion.objects.filter(email__in={c for c in correos if c})
            .select_related('producto').order_by('-creada_en'))
    for s in subs:
        actual = salida.get(s.email)
        if actual is None or prioridad[s.estado] < prioridad[actual.estado]:
            salida[s.email] = s
    return salida


def _correos_con_suscripcion_vigente():
    return set(Suscripcion.objects.filter(estado__in=[Suscripcion.ACTIVA, Suscripcion.PAUSADA])
               .values_list('email', flat=True))


def _por_vencer(ahora, dias=7):
    """Vigentes que vencen en los próximos días (y no tienen cobro automático
    que las renueve sola: esas no hay que perseguirlas)."""
    correos = _correos_con_suscripcion_vigente()
    return (Q(paused_at__isnull=True, sin_vencimiento=False,
              expires_at__gte=ahora, expires_at__lte=ahora + timedelta(days=dias))
            & ~Q(user__email__in=correos))


@staff_required
def memberships(request):
    q = request.GET.get('q', '').strip()
    estado = request.GET.get('estado', '').strip()
    # Independiente de `estado`: un alumno migrado puede estar activo, pausado
    # o vencido, así que va aparte en vez de sumarse a ese grupo mutuamente
    # excluyente.
    legado = request.GET.get('legado', '').strip() == '1'
    # Mismo criterio que `legado`: tampoco es un estado, es cómo quedó la
    # membresía al migrarla, y se combina con los demás.
    sin_venc = request.GET.get('sin_venc', '').strip() == '1'
    # Los que pagan con cobro automático (activa o pausada). Se combina con
    # los demás filtros, igual que `legado`.
    con_sub = request.GET.get('con_sub', '').strip() == '1'
    sort, direction, next_dir = _sort_params(request, MEMBERSHIP_SORT_COLUMNS)

    base = Membership.objects.select_related('user').prefetch_related('courses')
    if q:
        # En todos los campos, sin tildes y en cualquier orden (ver busqueda.py).
        base = busqueda.filtrar(
            base, q,
            campos=('user__email', 'user__username', 'user__first_name', 'user__last_name',
                    'student_name', 'parent_name'),
            telefonos=('phone',),
            fechas=('created_at', 'expires_at'),
            etiquetas=_estado_para_buscar,
            extra=('paused_at', 'sin_vencimiento', 'es_legado'),
        )

    now = timezone.now()
    total_count = base.count()
    active_count = base.filter(Membership.VIGENTE).count()
    paused_count = base.filter(paused_at__isnull=False).count()
    expired_count = base.filter(paused_at__isnull=True).exclude(Membership.VIGENTE).count()
    legado_count = base.filter(es_legado=True).count()
    sin_venc_count = base.filter(sin_vencimiento=True).count()
    por_vencer_count = base.filter(_por_vencer(now)).count()
    correos_sub = _correos_con_suscripcion_vigente()
    con_sub_ids = list(base.annotate(_correo=Lower('user__email')).filter(_correo__in=correos_sub)
                       .values_list('pk', flat=True))
    con_sub_count = len(con_sub_ids)

    items = base
    if estado == 'activa':
        items = items.filter(Membership.VIGENTE)
    elif estado == 'pausada':
        items = items.filter(paused_at__isnull=False)
    elif estado == 'vencida':
        items = items.filter(paused_at__isnull=True).exclude(Membership.VIGENTE)
    elif estado == 'por_vencer':
        items = items.filter(_por_vencer(now))
    if legado:
        items = items.filter(es_legado=True)
    if sin_venc:
        items = items.filter(sin_vencimiento=True)
    if con_sub:
        items = items.filter(pk__in=con_sub_ids)

    from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger

    TAMANO_PAGINA = 30

    # `get_course_access` no es gratis: calcula el goteo semanal recorriendo
    # las categorías y cursos del alumno. Hacerlo para las 286 membresías en
    # cada carga de esta pantalla (para mostrar solo 30) era exactamente lo
    # que la hacía lenta. Cuando el orden lo puede resolver la base de datos
    # (todas las columnas salvo Progreso y Estado, que no existen como campo:
    # se calculan), se pagina ANTES de tocar el acceso, así que ese cálculo
    # corre solo para los 30 alumnos que de verdad se van a mostrar.
    # `sort` viene vacío cuando nadie hizo clic en ninguna columna (la carga
    # normal de la pantalla, con el orden por omisión `-updated_at`), y ese
    # caso también lo resuelve la base de datos. Solo progreso/estado no.
    ordenable_en_bd = sort not in ('progreso', 'estado')
    field = MEMBERSHIP_DB_SORT_FIELDS.get(sort)
    if field:
        items = items.order_by(field if direction == 'asc' else f'-{field}')
    else:
        items = items.order_by('-updated_at')

    if ordenable_en_bd:
        paginador = Paginator(items, TAMANO_PAGINA)
        try:
            pagina = paginador.page(int(request.GET.get('page', 1)))
        except (ValueError, EmptyPage, PageNotAnInteger):
            pagina = paginador.page(1)
        a_calcular = list(pagina.object_list)
    else:
        # Progreso y Estado sí necesitan el cálculo completo: para ordenar de
        # verdad (no solo dentro de cada página) hay que conocer el valor de
        # las 286 antes de poder decidir cuáles 30 van primero.
        a_calcular = list(items)

    today = timezone.localdate()
    # Los 44 cursos y sus pasos son los mismos para todos: se leen una vez para
    # toda la página en vez de una vez por alumno (ver precargar_listado).
    precarga = precargar_listado(a_calcular)
    sub_de = _suscripciones_por_correo({_correo_de(m) for m in a_calcular})
    rows = []
    for m in a_calcular:
        access = get_course_access(m, precarga)
        completed = sum(1 for a in access if a['completed'])
        abiertos = sum(1 for a in access if a['unlocked'])
        current = next((a for a in access if a['unlocked'] and not a['completed']), None)
        if m.is_paused:
            status_rank = 1
        elif m.is_active:
            status_rank = 0
        else:
            status_rank = 2
        # Con la membresía en pausa el conteo está congelado -no baja mientras
        # dure la pausa-, así que un número ahí sería falso: se muestra "En
        # pausa" en su lugar y no `dias_restantes`.
        dias = (m.expires_at.date() - today).days
        rows.append({
            'm': m,
            'completed': completed,
            'abiertos': abiertos,
            'total': len(access),
            'pct': round(completed / len(access) * 100) if access else 0,
            'current_course': current['course'] if current else None,
            'status_rank': status_rank,
            'dias_restantes': dias,
            'dias_vencida': -dias,
            'suscripcion': sub_de.get(_correo_de(m)),
        })

    if not ordenable_en_bd:
        if sort == 'progreso':
            rows.sort(key=lambda r: r['pct'], reverse=(direction == 'desc'))
        elif sort == 'estado':
            rows.sort(key=lambda r: r['status_rank'], reverse=(direction == 'desc'))
        paginador = Paginator(rows, TAMANO_PAGINA)
        try:
            pagina = paginador.page(int(request.GET.get('page', 1)))
        except (ValueError, EmptyPage, PageNotAnInteger):
            pagina = paginador.page(1)
        rows = pagina.object_list

    ctx = {
        'rows': rows,
        'pagina': pagina,
        'total_count': total_count,
        'active_count': active_count,
        'paused_count': paused_count,
        'expired_count': expired_count,
        'legado_count': legado_count,
        'por_vencer_count': por_vencer_count,
        'sin_venc_count': sin_venc_count,
        'con_sub_count': con_sub_count,
        'section': 'memberships',
        'q': q,
        'estado': estado,
        'legado': legado,
        'sin_venc': sin_venc,
        'con_sub': con_sub,
        # Para la pantalla de "no hay resultados": sin esto decía "aún no hay
        # membresías" aunque hubiera 296, y quien filtraba creía que el filtro
        # estaba roto en vez de ver que no calzaba nada.
        'hay_filtros': bool(q or estado or legado or sin_venc or con_sub),
        'sort': sort,
        'dir': direction,
        'next_dir': next_dir,
    }
    if is_search_request(request):
        return render(request, 'panel/partials/memberships_rows.html', ctx)
    return render(request, 'panel/memberships.html', ctx)


def _membership_context(m):
    """Datos derivados para el detalle de una membresía: progreso de cursos,
    facturas asociadas, qué compras otorgaron el acceso, y KPIs simples."""
    access = get_course_access(m)
    completed_count = sum(1 for a in access if a['completed'])
    current = next((a for a in access if a['unlocked'] and not a['completed']), None)

    orders = list(m.orders.order_by('-created_at'))
    invoices = []
    for order in orders:
        try:
            invoice = order.invoice
        except Invoice.DoesNotExist:
            invoice = None
        invoices.append({'order': order, 'invoice': invoice})

    # Productos que otorgaron acceso, para explicar de dónde sale el vencimiento.
    granting = []
    seen = set()
    for order in orders:
        for p in order.products.filter(access_months__gt=0):
            if p.id not in seen:
                seen.add(p.id)
                granting.append(p)

    days_as_member = (timezone.now().date() - m.created_at.date()).days
    total_spent = sum((o.total_amount for o in orders), 0)

    return {
        'completed_count': completed_count,
        'total_courses': len(access),
        'current_course': current['course'] if current else None,
        'invoices': invoices,
        'granting_products': granting,
        'days_as_member': days_as_member,
        'total_spent': total_spent,
    }


def _membership_detail_response(request, m, form=None, expiry_form=None):
    """Renderiza el detalle: la página completa (con sidebar) en una navegación
    normal O boosted, o solo el bloque de contenido cuando es una acción htmx
    con su propio hx-target (pausar, guardar nombres, etc.)."""
    ctx = {
        'm': m,
        'name_form': form or MembershipForm(instance=m),
        # Precargado con la fecha que ya tiene: cambiarla es lo habitual,
        # escribirla de cero no.
        'expiry_form': expiry_form or MembershipExpiryForm(initial={
            'hasta': timezone.localtime(m.expires_at).date(),
            'reanudar_goteo': AjustesAula.obtener().reanudar_goteo,
        }),
        # Del servidor y no del navegador: los atajos "+N meses" cuentan desde
        # hoy, y el reloj del computador de quien administra puede estar corrido.
        'hoy': timezone.localdate(),
        'section': 'memberships',
    }
    ctx.update(_membership_context(m))
    ctx['suscripciones'] = list(Suscripcion.objects.filter(email__iexact=_correo_de(m))
                                .select_related('producto', 'tarjeta'))
    ctx['historial_wp'] = _historial_wp(m)
    template = (
        'panel/partials/membership_detail_body.html'
        if is_htmx_partial_request(request)
        else 'panel/membership_detail.html'
    )
    return render(request, template, ctx)


@staff_required
def membership_detail(request, pk):
    m = get_object_or_404(
        Membership.objects.select_related('user').prefetch_related('courses', 'orders'), pk=pk,
    )
    return _membership_detail_response(request, m)


@staff_required
@require_POST
def membership_names_update(request, pk):
    """Guarda los datos de contacto del alumno: nombres, teléfono y correo.

    El correo se registra en el log igual que un cambio de vencimiento: cambia
    con qué inicia sesión la persona, así que si mañana alguien dice "no puedo
    entrar", esa línea es la única forma de saber que el correo se editó, cuándo
    y quién lo hizo.
    """
    m = get_object_or_404(Membership.objects.select_related('user'), pk=pk)
    antes = m.user.email or m.user.username
    form = MembershipForm(request.POST, instance=m)
    if form.is_valid():
        form.save()
        ahora = form.cleaned_data['email']
        if ahora != antes:
            log.info('Correo de la membresía %s cambiado de %s a %s por %s',
                     m.pk, antes, ahora, request.user.username)
            messages.success(
                request,
                f'Correo cambiado a {ahora}. Avísale: el anterior ya no sirve '
                f'para entrar.',
            )
        form = None
    return _membership_detail_response(request, m, form)


@staff_required
@require_POST
def membership_expiry_update(request, pk):
    """Cambia a mano hasta cuándo tiene acceso el alumno.

    Se registra en el log igual que un pago: es la misma decisión (dar o quitar
    acceso pagado), solo que tomada a mano, y si mañana alguien pregunta por qué
    una cuenta cambió de fecha, esa línea es la única forma de saberlo.
    """
    m = get_object_or_404(Membership.objects.select_related('user'), pk=pk)
    form = MembershipExpiryForm(request.POST)
    if not form.is_valid():
        return _membership_detail_response(request, m, expiry_form=form)

    estaba_vencida = not m.is_active and not m.is_paused
    antes = m.expires_at

    # Fin del día elegido y no su comienzo: si guardáramos las 00:00, "vence el
    # 10" dejaría a la familia sin acceso durante todo el día 10.
    hasta = form.cleaned_data['hasta']
    m.expires_at = timezone.make_aware(
        datetime.combine(hasta, time(23, 59, 59)),
        timezone.get_current_timezone(),
    )
    # Poner una fecha a mano es decir "esta sí vence": si venía abierta desde la
    # migración, deja de estarlo. Si no, se guardaba la fecha y seguía activa
    # para siempre, sin ninguna señal de por qué.
    m.sin_vencimiento = False
    m.save(update_fields=['expires_at', 'sin_vencimiento'])

    # Reanclar el calendario semanal solo al revivir una cuenta vencida: si no,
    # recibe de golpe todos los modelos cuya fecha pasó mientras no pagaba, y el
    # ritmo semanal -que es el producto- se pierde justo al recuperarla. Es la
    # misma decisión que toma una renovación comprada (ver lms.services).
    reanudado = False
    if estaba_vencida and m.is_active and form.cleaned_data['reanudar_goteo']:
        reanudar_goteo(m)
        reanudado = True

    log.info(
        'Vencimiento cambiado a mano por %s: %s pasa de %s a %s%s',
        request.user.email, m.user.email,
        timezone.localtime(antes).date(), timezone.localtime(m.expires_at).date(),
        ' (calendario semanal reanudado)' if reanudado else '',
    )
    messages.success(
        request,
        'Acceso de %s actualizado hasta el %s.' % (
            m.user.email, timezone.localtime(m.expires_at).strftime('%d-%m-%Y')),
    )
    return _membership_detail_response(request, m)


@staff_required
@require_POST
def membership_toggle_pause(request, pk):
    m = get_object_or_404(Membership.objects.select_related('user'), pk=pk)
    if m.is_paused:
        m.resume()
    else:
        m.pause()
    return _membership_detail_response(request, m)


@staff_required
@require_POST
def membership_toggle_user(request, pk):
    m = get_object_or_404(Membership.objects.select_related('user'), pk=pk)
    m.user.is_active = not m.user.is_active
    m.user.save(update_fields=['is_active'])
    return _membership_detail_response(request, m)


@staff_required
@require_POST
def membership_delete(request, pk):
    m = get_object_or_404(Membership.objects.select_related('user'), pk=pk)
    user = m.user
    email = user.email
    user.delete()  # cascada: borra también la Membership (OneToOne on_delete=CASCADE)
    messages.success(request, f'Cuenta de "{email}" eliminada.')
    # HX-Redirect hace que HTMX navegue a la lista (venimos de la página de detalle)
    if is_htmx(request):
        resp = HttpResponse()
        resp['HX-Redirect'] = reverse('panel:memberships')
        return resp
    return redirect('panel:memberships')


# ---------- Pedidos ----------

ORDER_SORT_FIELDS = {
    'cliente': 'customer_email',
    'folio': 'invoice__folio',
    'total': 'total_amount',
    'estado': 'status',
    'boleta': 'invoice__status',
    'fecha': 'created_at',
}
ORDER_STATUS_FILTERS = {'pagados': 'PAID', 'pendientes': 'PENDING', 'fallidos': 'FAILED'}

# Lo accionable del lado tributario: pedidos cobrados cuya boleta NO está emitida
# (nunca se creó, quedó pendiente, o falló). Se filtra explícito en vez de con
# exclude(invoice__status='ISSUED') porque el exclude sobre un join nullable
# también descartaría los pedidos que directamente no tienen boleta.
ORDERS_SIN_BOLETA = Q(status='PAID') & (
    Q(invoice__isnull=True) | Q(invoice__status__in=['PENDING', 'ERROR'])
)

# Pagados con despacho que todavía no salieron: ni mandados a Shipit ni
# entregados (o Shipit los rechazó). Es la primera tarea del día.
ORDERS_POR_DESPACHAR = Q(status='PAID') & Q(shipment__status__in=['PENDING_DISPATCH', 'ERROR'])


@staff_required
def orders(request):
    q = request.GET.get('q', '').strip()
    estado = request.GET.get('estado', '').strip()
    sort, direction, next_dir = _sort_params(request, ORDER_SORT_FIELDS)

    base = Order.objects.select_related('invoice').prefetch_related('products')
    if q:
        # El id corto que muestra la tabla se ve como «#a1b2c3d4»: se acepta con o sin #.
        base = base.filter(
            Q(customer_email__icontains=q)
            | Q(order_id__icontains=q.lstrip('#'))
            | Q(invoice__folio__icontains=q)
            | (Q(numero=int(q.lstrip('#'))) if q.lstrip('#').isdigit() and len(q.lstrip('#')) <= 9 else Q(pk__in=[]))
        )

    counts = {
        'total': base.count(),
        'pagados': base.filter(status='PAID').count(),
        'pendientes': base.filter(status='PENDING').count(),
        'fallidos': base.filter(status='FAILED').count(),
        'sin_boleta': base.filter(ORDERS_SIN_BOLETA).count(),
        'por_despachar': base.filter(ORDERS_POR_DESPACHAR).count(),
    }
    revenue = base.filter(status='PAID').aggregate(t=Sum('total_amount'))['t'] or 0

    items = base
    if estado == 'sin_boleta':
        items = items.filter(ORDERS_SIN_BOLETA)
    elif estado == 'por_despachar':
        items = items.filter(ORDERS_POR_DESPACHAR)
    elif estado in ORDER_STATUS_FILTERS:
        items = items.filter(status=ORDER_STATUS_FILTERS[estado])

    if sort:
        field = ORDER_SORT_FIELDS[sort]
        items = items.order_by(field if direction == 'asc' else f'-{field}')
    else:
        items = items.order_by('-created_at')

    ctx = {
        'orders': items,
        'counts': counts,
        'revenue': revenue,
        'section': 'orders',
        'q': q,
        'estado': estado,
        'sort': sort,
        'dir': direction,
        'next_dir': next_dir,
    }
    if is_search_request(request):
        return render(request, 'panel/partials/orders_rows.html', ctx)
    from shipments.models import AjustesEnvios
    ctx['ajustes_envios'] = AjustesEnvios.obtener()
    return render(request, 'panel/orders.html', ctx)


@staff_required
def order_detail(request, pk):
    order = get_object_or_404(
        Order.objects.prefetch_related('products', 'memberships__user'),
        pk=pk,
    )
    return render(request, 'panel/order_detail.html', {
        'order': order,
        # Reverse OneToOne: si la orden no tiene boleta/envío, el acceso lanza
        # DoesNotExist (que hereda de AttributeError), así que getattr da None.
        'invoice': getattr(order, 'invoice', None),
        'shipment': getattr(order, 'shipment', None),
        # Para los pedidos de retiro: la tarjeta muestra DÓNDE hay que ir, y eso
        # vive en la configuración de la tienda, no en la orden.
        'punto': PuntoRetiro.cargar() if order.es_retiro else None,
        'section': 'orders',
    })


# ---------- Boletas (OpenFactura) ----------
# No tienen lista propia: como Invoice es OneToOne con Order, viven como columna
# y acciones dentro de /gestion/pedidos/.

@staff_required
@require_POST
def order_invoice_issue(request, pk):
    """Emite (o reintenta) en OpenFactura la boleta de un pedido.

    Sirve para los dos casos que el panel deja accionar: el pedido nunca llegó a
    tener boleta, o la tiene pendiente/con error. issue_invoice_for_order hace
    get_or_create, así que cubre ambos.
    """
    order = get_object_or_404(Order, pk=pk)
    invoice = getattr(order, 'invoice', None)

    if order.status != 'PAID':
        # Una boleta es un documento tributario: no se emite por una venta que no se cobró.
        messages.error(request, 'Solo se puede emitir la boleta de un pedido pagado.')
    elif invoice and invoice.status == 'ISSUED':
        messages.info(request, f'La boleta {invoice.folio} ya estaba emitida.')
    else:
        invoice = issue_invoice_for_order(order)  # nunca lanza: deja ERROR si falla
        if invoice.status == 'ISSUED':
            messages.success(request, f'Boleta {invoice.folio} emitida correctamente.')
        else:
            messages.error(request, f'No se pudo emitir la boleta: {invoice.error_message[:200]}')

    # Recarga la página actual: así se ven el mensaje, el estado nuevo y los
    # contadores de los filtros, conservando el filtro/orden que tenía la tabla.
    if is_htmx(request):
        resp = HttpResponse()
        resp['HX-Refresh'] = 'true'
        return resp
    return redirect('panel:orders')


@staff_required
@require_POST
def order_shipment_dispatch(request, pk):
    """Marca el envío de un pedido como despachado: guarda el número de
    seguimiento a mano (hoy no hay integración que lo traiga sola, ver
    shipments/services.py) y avisa al cliente por correo."""
    order = get_object_or_404(Order.objects.select_related('shipment'), pk=pk)
    shipment = getattr(order, 'shipment', None)

    if not shipment:
        messages.error(request, 'Este pedido no tiene envío asociado.')
        return redirect('panel:order_detail', pk=pk)

    tracking = request.POST.get('tracking_number', '').strip()
    if not tracking:
        messages.error(request, 'Ingresa el número de seguimiento antes de marcar el despacho.')
        return redirect('panel:order_detail', pk=pk)

    shipment.tracking_number = tracking
    shipment.status = 'IN_TRANSIT'
    shipment.dispatched_at = timezone.now()
    shipment.save(update_fields=['tracking_number', 'status', 'dispatched_at'])

    try:
        send_dispatch_email(shipment)
        messages.success(request, 'Envío marcado como despachado. Se avisó al cliente por correo.')
    except Exception:
        log.exception('Falló el correo de despacho del pedido %s', order.order_id)
        messages.warning(request, 'Envío marcado como despachado, pero no se pudo enviar el correo de aviso.')

    return redirect('panel:order_detail', pk=pk)


@staff_required
def invoice_pdf(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    if not invoice.pdf_base64:
        raise Http404("La boleta no tiene PDF")
    pdf_bytes = base64.b64decode(invoice.pdf_base64)
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    filename = _nombre_de_boleta(invoice)
    # `inline` y no `attachment`: la boleta se abre en una pestaña y se mira. Casi
    # siempre lo que se necesita es revisar un folio o un monto, no guardar el
    # archivo; con `attachment` eso obligaba a bajarlo, abrirlo desde la carpeta
    # de descargas y después borrarlo. Quien sí la necesite la baja desde el
    # visor del navegador, que ya trae su botón. El filename se conserva para
    # que ese botón proponga el nombre correcto.
    # El nombre lleva "Nº", que no es ASCII, y una cabecera HTTP solo admite
    # ASCII: hay que mandarlo en las dos formas. La segunda (RFC 5987) es la que
    # de verdad usa el navegador; la primera queda de respaldo para los viejos,
    # que si no verían el nombre con caracteres rotos.
    ascii_seguro = filename.replace('º', 'o')
    response['Content-Disposition'] = (
        f'inline; filename="{ascii_seguro}"; '
        f"filename*=UTF-8''{quote(filename)}"
    )
    return response


def _nombre_de_boleta(invoice):
    """El mismo nombre de archivo que usa la clienta hoy.

    Sus boletas se llaman "DTE 39- Empresa 77915902 - Folio Nº 161.pdf": es el
    formato de Haulmer, y ella ya tiene meses de archivos guardados así. Si las
    nuestras se llamaran distinto, las dos series quedarían mezcladas en la
    misma carpeta sin poder ordenarse juntas.

    El RUT va sin dígito verificador, como en el original.
    """
    rut = ''
    try:
        rut = (get_organization().get('rut') or '').split('-')[0]
    except Exception:
        # El nombre del archivo no vale una excepción: si OpenFactura no
        # responde, se emite igual con el folio, que es lo que identifica.
        log.warning('No se pudo leer el RUT del emisor para nombrar la boleta')
    folio = invoice.folio or invoice.pk
    empresa = f'Empresa {rut} - ' if rut else ''
    return f'DTE {invoice.dte_type}- {empresa}Folio Nº {folio}.pdf'


# ---------- Contenido del sitio público (portada) + ritmo del Aula ----------

#: Cada sección editable del sitio público es ahora una entrada propia del menú.
#: Antes eran seis pestañas metidas dentro de "Configuración", un cajón que además
#: mezclaba el contenido de la portada con un ajuste del Aula Virtual que no tiene
#: nada que ver con la portada. Sigue siendo UNA vista y UNA plantilla: lo que
#: cambia es cómo se llega y cómo se llama cada cosa.
#:   tab -> (título, grupo del menú, url de "nuevo", etiqueta, url de "restaurar",
#:           texto de confirmación del restaurar)
SECCIONES_CONTENIDO = {
    # Sin 'nuevo': el diseño de la landing da por hecho exactamente 3 pasos y 3
    # videos (la grilla de "Cómo funciona" y los recuadros de "Sobre el Mundo
    # Ingenio Blocks" no tienen dónde poner un 4º). Por ahora el CMS acá es solo
    # de edición, no de alta/baja -si el cliente pide poder agregar más
    # adelante, basta con devolverle su 'panel:step_new'/'panel:video_new' y
    # 'Nuevo paso'/'Nuevo video' a esta tupla, y destapar el botón "Eliminar"
    # comentado en steps_rows.html / videos_rows.html-.
    'pasos': (
        'Cómo funciona', 'Portada', None, None,
        'panel:step_restore_defaults',
        '¿Restaurar los pasos a los valores por defecto? Se perderán las '
        'ediciones que hayas hecho, y las FOTOS habrá que volver a subirlas. '
        'Esta acción no se puede deshacer.',
    ),
    'videos': (
        'Videos', 'Portada', None, None,
        'panel:video_restore_defaults',
        '¿Restaurar los videos a los valores por defecto? Se perderán las '
        'ediciones que hayas hecho, y las PORTADAS habrá que volver a subirlas. '
        'Esta acción no se puede deshacer.',
    ),
    'testimonios': (
        'Testimonios', 'Portada', 'panel:testimonial_new', 'Nuevo testimonio',
        'panel:testimonial_restore_defaults',
        '¿Restaurar los testimonios a los valores por defecto? Se perderán todos '
        'los testimonios agregados y ediciones que hayas hecho. Esta acción no se '
        'puede deshacer.',
    ),
    'faqs': (
        'Preguntas frecuentes', 'Portada', 'panel:faq_new', 'Nueva pregunta',
        'panel:faq_restore_defaults',
        '¿Restaurar las preguntas frecuentes a los valores por defecto? Se perderán '
        'todas las preguntas agregadas y ediciones que hayas hecho. Esta acción no '
        'se puede deshacer.',
    ),
    # Estas dos no son listas: son un formulario de ajustes, no tienen "nuevo"
    # ni valores por defecto que restaurar.
    'concurso': ('Concurso', 'Portada', None, None, None, None),
    'club': ('Club Ingenio Blocks', 'Portada', None, None, None, None),
    'aula': ('Entrega semanal', 'Ajustes', None, None, None, None),
}


@staff_required
def cfg_videos_legacy(request):
    """La vieja pantalla de Videos de la portada, que ya no se usa.

    Esos videos alimentaban la seccion "Sobre el Mundo Ingenio Blocks" de la
    landing. Esa seccion ahora muestra los MODELOS del Aula con su trailer de
    YouTube (catalog.views.VitrinaModelosView), asi que la pantalla quedo
    administrando contenido que nadie ve.

    Se saca del menu y se redirige a Cursos, que es donde hoy se configura el
    trailer de cada modelo. No se borra el modelo LandingVideo ni sus filas:
    borrarlas no le devuelve nada a nadie y perderia las portadas subidas.
    """
    messages.info(
        request,
        'La sección "Videos" ya no se usa: la portada ahora muestra los modelos '
        'del Aula con su trailer. El trailer de cada modelo se configura al '
        'editar el curso.',
    )
    return redirect('panel:courses')


@staff_required
def textos_portada(request):
    """Los textos fijos de la portada (títulos, párrafos, contacto, redes)."""
    from catalog.models import TextosPortada
    from catalog.textos_portada import SECCIONES, textos_actuales
    from .forms import PortadaVisualForm, TextosPortadaForm

    # Fotos y temporada: ocultas por ahora (ver settings.PORTADA_FOTOS_Y_TEMPORADA).
    con_fotos = settings.PORTADA_FOTOS_Y_TEMPORADA
    fila = TextosPortada.obtener()
    form = TextosPortadaForm(request.POST or None, actuales=textos_actuales())
    visual = PortadaVisualForm(request.POST or None, request.FILES or None, instance=fila) if con_fotos else None
    if request.method == 'POST' and form.is_valid() and (visual is None or visual.is_valid()):
        if visual is not None:
            fila = visual.save(commit=False)
        fila.textos = form.cambiados()
        fila.actualizado_por = request.user.email or request.user.get_username()
        fila.save()
        vigente = fila.tema_vigente()
        aviso = 'Portada guardada. Ya se ven los cambios.'
        if fila.tema != fila.NORMAL and vigente == fila.NORMAL:
            aviso = (f'Portada guardada. La temporada «{fila.get_tema_display()}» '
                     f'se verá entre las fechas que pusiste.')
        messages.success(request, aviso)
        return redirect('panel:textos_portada')

    from catalog.textos_portada import ORIGINALES, fechas_sugeridas
    secciones = [(titulo, icono, slug, [form[clave] for clave, _, _ in campos])
                 for titulo, icono, slug, campos in SECCIONES]
    return render(request, 'panel/textos_portada.html', {
        'form': form, 'visual': visual, 'secciones': secciones, 'fila': fila, 'originales': ORIGINALES,
        'con_fotos': con_fotos,
        'sugeridas': fechas_sugeridas() if con_fotos else [], 'hoy': timezone.localdate(),
        'fotos': [(visual['hero_imagen'], visual['quitar_hero_imagen'], fila.hero_imagen),
                  (visual['quienes_imagen'], visual['quitar_quienes_imagen'], fila.quienes_imagen)] if con_fotos else [],
        'cambiados': len(fila.textos or {}),
        'section': 'cfg-textos',
    })


def configuracion_legacy(request):
    """La vieja pantalla única de Configuración, ahora repartida en el menú.

    Un favorito o un enlace pegado en un correo seguía apuntando acá, así que
    en vez de un 404 se manda a la sección que pedía el viejo `?tab=`."""
    tab = request.GET.get('tab', 'faqs')
    destino = {
        'pasos': 'panel:cfg_pasos', 'videos': 'panel:cfg_videos',
        'testimonios': 'panel:cfg_testimonios', 'faqs': 'panel:cfg_faqs',
        'concurso': 'panel:cfg_concurso', 'aula': 'panel:cfg_aula',
    }.get(tab, 'panel:cfg_faqs')
    return redirect(destino)


@staff_required
def configuracion(request, tab='faqs'):

    # Los ajustes del Aula son una fila única, así que se editan en la misma
    # página en vez de tener su propio formulario aparte.
    ajustes = AjustesAula.obtener()
    if request.method == 'POST' and request.POST.get('form') == 'aula':
        ajustes_form = AjustesAulaForm(request.POST, instance=ajustes)
        if ajustes_form.is_valid():
            ajustes_form.save()
            messages.success(request, 'Entrega semanal guardada.')
            return redirect('panel:cfg_aula')
    else:
        ajustes_form = AjustesAulaForm(instance=ajustes)

    # La franja del concurso también es fila única. request.FILES: sin esto la
    # imagen se descartaría en silencio.
    club = SeccionClub.obtener()
    if request.method == 'POST' and request.POST.get('form') == 'club':
        club_form = SeccionClubForm(request.POST, request.FILES, instance=club)
        if club_form.is_valid():
            club_form.save()
            messages.success(request, 'Sección del club guardada.'
                             + ('' if club_form.instance.visible else ' Está oculta: no aparece en la portada.'))
            return redirect('panel:cfg_club')
        tab = 'club'
    else:
        club_form = SeccionClubForm(instance=club)

    concurso = SeccionConcurso.obtener()
    if request.method == 'POST' and request.POST.get('form') == 'concurso':
        concurso_form = SeccionConcursoForm(request.POST, request.FILES, instance=concurso)
        if concurso_form.is_valid():
            concurso_form.save()
            messages.success(request, 'Sección del concurso guardada.')
            return redirect('panel:cfg_concurso')
        tab = 'concurso'   # que la página con el error quede a la vista
    else:
        concurso_form = SeccionConcursoForm(instance=concurso)

    titulo, grupo, nuevo_url, nuevo_label, restaurar_url, restaurar_confirm = \
        SECCIONES_CONTENIDO.get(tab, SECCIONES_CONTENIDO['faqs'])

    ctx = {
        'faqs': FAQ.objects.all(),
        'testimonials': Testimonial.objects.all(),
        'videos': LandingVideo.objects.all(),
        'steps': LandingStep.objects.all(),
        'ajustes_form': ajustes_form,
        'concurso_form': concurso_form,
        'club_form': club_form,
        'club_bloques': [(club_form[f'bloque{n}_titulo'], club_form[f'bloque{n}_puntos']) for n in (1, 2, 3)],
        'ganadores': GanadorConcurso.objects.all(),
        'total_cursos': Course.objects.filter(is_active=True).count(),
        'tab': tab if tab in SECCIONES_CONTENIDO else 'faqs',
        # el menú marca la entrada concreta, no un "config" genérico
        'section': f'cfg-{tab}',
        'titulo': titulo,
        'grupo': grupo,
        'nuevo_url': nuevo_url,
        'nuevo_label': nuevo_label,
        'restaurar_url': restaurar_url,
        'restaurar_confirm': restaurar_confirm,
    }
    return render(request, 'panel/configuracion.html', ctx)


@staff_required
def faq_form(request, pk=None):
    faq = get_object_or_404(FAQ, pk=pk) if pk else None
    form = FAQForm(request.POST or None, instance=faq)
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(request, f'Pregunta "{obj.question}" guardada.')
        return redirect(reverse('panel:cfg_faqs'))
    return render(request, 'panel/faq_form.html', {
        'form': form, 'faq': faq, 'section': 'cfg-faqs',
    })


@staff_required
@require_POST
def faq_toggle_active(request, pk):
    """Prende o apaga una pregunta frecuente desde la propia lista — mismo
    patrón que el ojo en Productos y Testimonios."""
    f = get_object_or_404(FAQ, pk=pk)
    f.is_active = not f.is_active
    f.save(update_fields=['is_active'])
    verbo = 'se muestra' if f.is_active else 'ya no se muestra'
    messages.success(request, f'La pregunta "{f.question}" {verbo} en la landing.')
    return render(request, 'panel/partials/faqs_panel.html', {
        'faqs': FAQ.objects.all(), 'oob': True,
    })


@staff_required
@require_POST
def faq_delete(request, pk):
    faq = get_object_or_404(FAQ, pk=pk)
    question = faq.question
    faq.delete()
    if is_htmx(request):
        return HttpResponse('')
    messages.success(request, f'Pregunta "{question}" eliminada.')
    return redirect(reverse('panel:cfg_faqs'))


@staff_required
@require_POST
def faq_restore_defaults(request):
    """Borra todas las preguntas actuales (personalizadas o editadas) y recrea
    el set original. Acción destructiva: el botón que la dispara lleva
    hx-confirm (modal de confirmación propio del panel, no el confirm() nativo)."""
    FAQ.objects.restore_defaults()
    messages.success(request, 'Preguntas frecuentes restauradas a los valores por defecto.')
    target = reverse('panel:cfg_faqs')
    if is_htmx(request):
        resp = HttpResponse()
        resp['HX-Redirect'] = target
        return resp
    return redirect(target)


@staff_required
def ganador_form(request, pk=None):
    ganador = get_object_or_404(GanadorConcurso, pk=pk) if pk else None
    # request.FILES: sin esto la foto se descarta en silencio.
    form = GanadorConcursoForm(request.POST or None, request.FILES or None, instance=ganador)
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(request, f'Ganador "{obj.nombre}" guardado.')
        return redirect(reverse('panel:cfg_concurso'))
    return render(request, 'panel/ganador_form.html', {
        'form': form, 'ganador': ganador, 'section': 'cfg-concurso',
    })


@staff_required
@require_POST
def ganador_delete(request, pk):
    ganador = get_object_or_404(GanadorConcurso, pk=pk)
    nombre = ganador.nombre
    ganador.delete()
    if is_htmx(request):
        return HttpResponse('')
    messages.success(request, f'Ganador "{nombre}" eliminado.')
    return redirect(reverse('panel:cfg_concurso'))


@staff_required
def testimonial_form(request, pk=None):
    testimonial = get_object_or_404(Testimonial, pk=pk) if pk else None
    form = TestimonialForm(request.POST or None, instance=testimonial)
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(request, f'Testimonio de "{obj.name}" guardado.')
        return redirect(reverse('panel:cfg_testimonios'))
    return render(request, 'panel/testimonial_form.html', {
        'form': form, 'testimonial': testimonial, 'section': 'cfg-testimonios',
    })


@staff_required
@require_POST
def testimonial_toggle_active(request, pk):
    """Prende o apaga un testimonio desde la propia lista — mismo patrón que el
    ojo de portada en Productos: antes esto solo se podía tocar abriendo el
    formulario de edición, un paso de más para algo que se hace a cada rato y
    que además duplicaba el control con el check "Visible en la landing" de
    ahí adentro."""
    t = get_object_or_404(Testimonial, pk=pk)
    t.is_active = not t.is_active
    t.save(update_fields=['is_active'])
    verbo = 'se muestra' if t.is_active else 'ya no se muestra'
    messages.success(request, f'El testimonio de "{t.name}" {verbo} en la landing.')
    return render(request, 'panel/partials/testimonials_panel.html', {
        'testimonials': Testimonial.objects.all(), 'oob': True,
    })


@staff_required
@require_POST
def testimonial_delete(request, pk):
    testimonial = get_object_or_404(Testimonial, pk=pk)
    name = testimonial.name
    testimonial.delete()
    if is_htmx(request):
        return HttpResponse('')
    messages.success(request, f'Testimonio de "{name}" eliminado.')
    return redirect(reverse('panel:cfg_testimonios'))


@staff_required
@require_POST
def testimonial_restore_defaults(request):
    """Borra todos los testimonios actuales (personalizados o editados) y recrea
    el set original. Acción destructiva: el botón que la dispara lleva
    hx-confirm (modal de confirmación propio del panel, no el confirm() nativo)."""
    Testimonial.objects.restore_defaults()
    messages.success(request, 'Testimonios restaurados a los valores por defecto.')
    target = reverse('panel:cfg_testimonios')
    if is_htmx(request):
        resp = HttpResponse()
        resp['HX-Redirect'] = target
        return resp
    return redirect(target)


@staff_required
def video_form(request, pk=None):
    video = get_object_or_404(LandingVideo, pk=pk) if pk else None
    # request.FILES: el formulario sube la portada, así que va multipart.
    form = LandingVideoForm(request.POST or None, request.FILES or None, instance=video)
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(request, f'Video "{obj.title}" guardado.')
        return redirect(reverse('panel:cfg_videos'))
    return render(request, 'panel/video_form.html', {
        'form': form, 'video': video, 'section': 'cfg-videos',
    })


@staff_required
@require_POST
def video_toggle_active(request, pk):
    """Prende o apaga un video desde la propia lista — mismo patrón que el ojo
    en Productos, Testimonios y Preguntas frecuentes.

    Sin ningún botón que la llame por ahora: el ojo de Videos está comentado
    en videos_rows.html (grilla rígida de 3 columnas, ver la nota ahí). La
    vista se deja viva por si se reactiva."""
    v = get_object_or_404(LandingVideo, pk=pk)
    v.is_active = not v.is_active
    v.save(update_fields=['is_active'])
    verbo = 'se muestra' if v.is_active else 'ya no se muestra'
    messages.success(request, f'El video "{v.title}" {verbo} en la landing.')
    return render(request, 'panel/partials/videos_panel.html', {
        'videos': LandingVideo.objects.all(), 'oob': True,
    })


@staff_required
@require_POST
def video_delete(request, pk):
    video = get_object_or_404(LandingVideo, pk=pk)
    title = video.title
    # Borra también la portada del disco: si no, MEDIA_ROOT se llena de
    # imágenes huérfanas cada vez que la clienta reemplaza un video.
    video.cover.delete(save=False)
    video.delete()
    if is_htmx(request):
        return HttpResponse('')
    messages.success(request, f'Video "{title}" eliminado.')
    return redirect(reverse('panel:cfg_videos'))


@staff_required
@require_POST
def video_restore_defaults(request):
    """Vuelve a los 3 videos originales. Acción destructiva: el botón que la
    dispara lleva hx-confirm (modal propio del panel, no el confirm() nativo).
    Las portadas NO se recuperan (son archivos subidos), y el modal lo avisa."""
    LandingVideo.objects.restore_defaults()
    messages.success(
        request,
        'Videos restaurados a los valores por defecto. Recuerda volver a subir las portadas.',
    )
    target = reverse('panel:cfg_videos')
    if is_htmx(request):
        resp = HttpResponse()
        resp['HX-Redirect'] = target
        return resp
    return redirect(target)


@staff_required
def step_form(request, pk=None):
    step = get_object_or_404(LandingStep, pk=pk) if pk else None
    # request.FILES: el formulario sube la foto, así que va multipart.
    form = LandingStepForm(request.POST or None, request.FILES or None, instance=step)
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(request, f'Paso "{obj.title}" guardado.')
        return redirect(reverse('panel:cfg_pasos'))
    return render(request, 'panel/step_form.html', {
        'form': form, 'step': step, 'section': 'cfg-pasos',
    })


@staff_required
@require_POST
def step_toggle_active(request, pk):
    """Prende o apaga un paso desde la propia lista — mismo patrón que el ojo
    en Productos, Testimonios y Preguntas frecuentes.

    Sin ningún botón que la llame por ahora: el ojo de Cómo funciona está
    comentado en steps_rows.html (grilla rígida de 3 columnas, ver la nota
    ahí). La vista se deja viva por si se reactiva."""
    s = get_object_or_404(LandingStep, pk=pk)
    s.is_active = not s.is_active
    s.save(update_fields=['is_active'])
    verbo = 'se muestra' if s.is_active else 'ya no se muestra'
    messages.success(request, f'El paso "{s.title}" {verbo} en la landing.')
    return render(request, 'panel/partials/steps_panel.html', {
        'steps': LandingStep.objects.all(), 'oob': True,
    })


@staff_required
@require_POST
def step_delete(request, pk):
    step = get_object_or_404(LandingStep, pk=pk)
    title = step.title
    # Borra también la foto del disco para no dejar huérfanos en MEDIA_ROOT.
    step.photo.delete(save=False)
    step.delete()
    if is_htmx(request):
        return HttpResponse('')
    messages.success(request, f'Paso "{title}" eliminado.')
    return redirect(reverse('panel:cfg_pasos'))


@staff_required
@require_POST
def step_restore_defaults(request):
    """Vuelve a los 3 pasos originales. Destructiva: el botón lleva hx-confirm.
    Las fotos NO se recuperan (son archivos subidos) y el modal lo avisa."""
    LandingStep.objects.restore_defaults()
    messages.success(
        request,
        'Pasos restaurados a los valores por defecto. Recuerda volver a subir las fotos.',
    )
    target = reverse('panel:cfg_pasos')
    if is_htmx(request):
        resp = HttpResponse()
        resp['HX-Redirect'] = target
        return resp
    return redirect(target)


# ---------- Contraseña del alumno (soporte manual) ----------

@staff_required
@require_POST
def membership_send_reset(request, pk):
    """Reenvía el correo con el link para definir/restablecer la contraseña.

    Es la vía normal cuando el alumno dice "no me llegó el correo" o "el link
    expiró": no expone ninguna clave y el link sigue siendo de un solo uso.
    """
    m = get_object_or_404(Membership.objects.select_related('user'), pk=pk)
    try:
        send_reset_email(m.user)
        messages.success(
            request,
            f'Le enviamos a {m.user.email} un correo con el link para definir su contraseña.',
        )
    except Exception:
        # fail_silently=False no aplica acá: preferimos avisar al staff que el
        # correo no salió, en vez de decirle que sí y que el alumno siga esperando.
        messages.error(
            request,
            f'No pudimos enviar el correo a {m.user.email}. Revisa la configuración '
            f'de correo (SMTP) o asígnale una contraseña manualmente.',
        )
    return redirect('panel:membership_detail', pk=pk)


@staff_required
@require_POST
def membership_set_password(request, pk):
    """Asigna una contraseña a mano.

    Salida de emergencia para cuando el correo no funciona (SMTP caído, casilla
    llena, el alumno no recibe nada). La clave se muestra UNA vez en pantalla
    para dictarla por teléfono/WhatsApp; no se guarda en texto plano en ninguna
    parte (Django guarda solo el hash) ni se manda por correo.
    """
    m = get_object_or_404(Membership.objects.select_related('user'), pk=pk)
    nueva = (request.POST.get('password') or '').strip()

    # Se valida con las MISMAS reglas que usa el alumno al definirla desde el
    # correo: si acá se pudiera poner "1234", quedaría una cuenta débil.
    try:
        validate_password(nueva, user=m.user)
    except DjangoValidationError as e:
        messages.error(request, ' '.join(e.messages))
        return redirect('panel:membership_detail', pk=pk)

    m.user.set_password(nueva)
    m.user.save()
    messages.success(
        request,
        f'Contraseña actualizada para {m.user.email}. Anótala o díctasela ahora: '
        f'por seguridad no volverá a mostrarse.',
    )
    return redirect('panel:membership_detail', pk=pk)


# ---------------------------------------------------------------------------
# Cuentas de gestión
#
# Solo superusuarios. La clienta y sus ayudantes son staff: entran al panel y
# manejan la tienda, pero no pueden crear ni borrar cuentas. Así una cuenta
# comprometida no puede fabricarse más accesos ni dejar fuera al dueño.
# ---------------------------------------------------------------------------

def superuser_required(view):
    """Como staff_required, pero además exige ser superusuario.

    A un staff normal se le manda al panel con un mensaje en vez de un 403: no
    es un intento de ataque, es alguien que llegó a una URL que no le toca.
    """

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_staff:
            return redirect(f"{reverse('panel:login')}?next={request.path}")
        if not request.user.is_superuser:
            messages.error(request, 'Solo la cuenta principal puede administrar las cuentas de gestión.')
            return redirect('panel:dashboard')
        return view(request, *args, **kwargs)

    return wrapper


def _puede_modificarse(request, user):
    """Reglas de a quién SÍ se puede tocar desde esta pantalla.

    - La propia cuenta no: desactivarse o borrarse a sí mismo deja al dueño
      fuera del panel sin forma de volver a entrar.
    - Otros superusuarios tampoco: evita que dos dueños se saquen entre ellos y
      que el sistema quede sin ninguna cuenta principal.
    """
    if user.pk == request.user.pk:
        return False, 'No puedes modificar tu propia cuenta desde acá.'
    if user.is_superuser:
        return False, 'Las cuentas principales no se administran desde acá.'
    return True, ''


@superuser_required
def staff_users(request):
    from django.contrib.auth.models import User

    form = StaffUserForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        email = form.cleaned_data['email']
        user = User.objects.create_user(
            username=email,
            email=email,
            password=form.cleaned_data['password'],
            first_name=form.cleaned_data['nombre'],
        )
        # staff sí, superusuario no: puede gestionar la tienda pero no crear
        # más cuentas ni entrar al admin de Django.
        user.is_staff = True
        user.save()
        messages.success(
            request,
            f'Cuenta creada para {email}. Dictale la contraseña que acabas de escribir: '
            f'no vuelve a mostrarse.',
        )
        return redirect('panel:staff_users')

    cuentas = User.objects.filter(is_staff=True).order_by('-is_superuser', 'email')
    return render(request, 'panel/staff_users.html', {
        'section': 'staff',
        'form': form,
        'cuentas': cuentas,
    })


@superuser_required
@require_POST
def staff_user_toggle(request, pk):
    from django.contrib.auth.models import User
    user = get_object_or_404(User, pk=pk, is_staff=True)
    ok, motivo = _puede_modificarse(request, user)
    if not ok:
        messages.error(request, motivo)
        return redirect('panel:staff_users')

    user.is_active = not user.is_active
    user.save(update_fields=['is_active'])
    messages.success(
        request,
        f'Cuenta de {user.email} {"activada" if user.is_active else "desactivada"}.',
    )
    return redirect('panel:staff_users')


@superuser_required
@require_POST
def staff_user_password(request, pk):
    from django.contrib.auth.models import User
    user = get_object_or_404(User, pk=pk, is_staff=True)
    ok, motivo = _puede_modificarse(request, user)
    if not ok:
        messages.error(request, motivo)
        return redirect('panel:staff_users')

    nueva = (request.POST.get('password') or '').strip()
    try:
        validate_password(nueva, user=user)
    except DjangoValidationError as e:
        messages.error(request, ' '.join(e.messages))
        return redirect('panel:staff_users')

    user.set_password(nueva)
    user.save(update_fields=['password'])
    messages.success(
        request,
        f'Contraseña de {user.email} actualizada. Dictasela: no vuelve a mostrarse.',
    )
    return redirect('panel:staff_users')


@superuser_required
@require_POST
def staff_user_delete(request, pk):
    from django.contrib.auth.models import User
    user = get_object_or_404(User, pk=pk, is_staff=True)
    ok, motivo = _puede_modificarse(request, user)
    if not ok:
        messages.error(request, motivo)
        return redirect('panel:staff_users')

    # Si la cuenta además es alumna (compró un kit para probar), borrarla se
    # llevaría por delante su membresía y su avance. En ese caso se desactiva:
    # deja de entrar al panel y al sitio, pero el historial queda intacto.
    if hasattr(user, 'membership'):
        user.is_active = False
        user.is_staff = False
        user.save(update_fields=['is_active', 'is_staff'])
        messages.success(
            request,
            f'{user.email} también es alumno, así que se desactivó en vez de borrarse '
            f'(su membresía y su avance se conservan).',
        )
        return redirect('panel:staff_users')

    email = user.email
    user.delete()
    messages.success(request, f'Cuenta de {email} eliminada.')
    return redirect('panel:staff_users')


# ---------------------------------------------------------------------------
# Visitas y registro de accesos
# ---------------------------------------------------------------------------

# Rango de tiempo que se puede elegir en pantalla. La clave es lo que viaja en
# la URL (?rango=mes) y el valor es (etiqueta, días hacia atrás).
RANGOS_VISITAS = {
    'semana': ('Últimos 7 días', 7),
    'mes': ('Últimos 30 días', 30),
    'anio': ('Último año', 365),
}


@staff_required
def visitas(request):
    """Cuánta gente entra al sitio, por día, mes o año."""
    from django.db.models.functions import TruncMonth
    from .models import OrigenDiario, VisitaDiaria, VisitanteDiario

    clave = request.GET.get('rango', 'mes')
    if clave not in RANGOS_VISITAS:
        clave = 'mes'
    etiqueta, dias = RANGOS_VISITAS[clave]

    hoy = timezone.localdate()
    desde = hoy - timedelta(days=dias - 1)

    vistas_qs = VisitaDiaria.objects.filter(fecha__gte=desde)
    unicos_qs = VisitanteDiario.objects.filter(fecha__gte=desde)

    total_vistas = vistas_qs.aggregate(t=Sum('vistas'))['t'] or 0
    total_personas = unicos_qs.count()

    # Serie para el gráfico. En el rango de un año se agrupa por mes: 365
    # barras no se leen, y la pregunta ahí es "cómo viene el año", no "qué pasó
    # el 14 de marzo".
    if clave == 'anio':
        serie_raw = (
            vistas_qs.annotate(periodo=TruncMonth('fecha'))
            .values('periodo').annotate(v=Sum('vistas')).order_by('periodo')
        )
        personas_raw = (
            unicos_qs.annotate(periodo=TruncMonth('fecha'))
            .values('periodo').annotate(p=Count('id')).order_by('periodo')
        )
        formato = '%b %Y'
    else:
        serie_raw = (
            vistas_qs.values('fecha').annotate(v=Sum('vistas')).order_by('fecha')
        )
        serie_raw = [{'periodo': r['fecha'], 'v': r['v']} for r in serie_raw]
        personas_raw = (
            unicos_qs.values('fecha').annotate(p=Count('id')).order_by('fecha')
        )
        personas_raw = [{'periodo': r['fecha'], 'p': r['p']} for r in personas_raw]
        formato = '%d/%m'

    personas_por_periodo = {r['periodo']: r['p'] for r in personas_raw}
    serie = [
        {
            'etiqueta': r['periodo'].strftime(formato),
            'vistas': r['v'],
            'personas': personas_por_periodo.get(r['periodo'], 0),
        }
        for r in serie_raw
    ]
    tope = max([p['vistas'] for p in serie], default=0) or 1
    for p in serie:
        p['alto'] = round(p['vistas'] * 100 / tope)

    paginas = (
        vistas_qs.values('ruta').annotate(v=Sum('vistas')).order_by('-v')[:10]
    )
    origenes = (
        OrigenDiario.objects.filter(fecha__gte=desde)
        .values('origen').annotate(v=Sum('visitas')).order_by('-v')[:10]
    )

    return render(request, 'panel/visitas.html', {
        'section': 'visitas',
        'rango': clave,
        'rango_etiqueta': etiqueta,
        'rangos': RANGOS_VISITAS,
        'total_vistas': total_vistas,
        'total_personas': total_personas,
        'serie': serie,
        'paginas': paginas,
        'origenes': origenes,
        'hay_datos': total_vistas > 0,
    })


@staff_required
def accesos(request):
    """Quién entró al panel y al Aula, y quién lo intentó sin lograrlo."""
    from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
    from .models import RegistroAcceso

    zona = request.GET.get('zona', '')
    tipo = request.GET.get('tipo', '')
    q = request.GET.get('q', '').strip()

    items = RegistroAcceso.objects.select_related('usuario')
    if zona in (RegistroAcceso.PANEL, RegistroAcceso.SITIO):
        items = items.filter(zona=zona)
    if tipo in (RegistroAcceso.ENTRADA, RegistroAcceso.FALLIDO, RegistroAcceso.SALIDA, RegistroAcceso.SOPORTE):
        items = items.filter(tipo=tipo)
    if q:
        items = items.filter(Q(email__icontains=q) | Q(ip__icontains=q))

    # Scroll infinito y no un tope fijo: este registro lo alimenta tráfico de
    # bots (30.000+ intentos de SSH vistos en la auditoría de seguridad), así
    # que crece rápido. Con un corte duro, los accesos más antiguos del día
    # quedaban invisibles sin ninguna forma de llegar a ellos. Tampoco es
    # "página 1, 2, 3…" con números: es un log para revisar de lo más
    # reciente hacia atrás, no para saltar a una página puntual.
    TAMANO_PAGINA = 50
    paginador = Paginator(items, TAMANO_PAGINA)
    try:
        pagina = paginador.page(int(request.GET.get('page', 1)))
    except (ValueError, EmptyPage, PageNotAnInteger):
        pagina = paginador.page(1)

    desde_24h = timezone.now() - timedelta(hours=24)
    counts = {
        'entradas_24h': RegistroAcceso.objects.filter(
            tipo=RegistroAcceso.ENTRADA, momento__gte=desde_24h,
        ).count(),
        'fallidos_24h': RegistroAcceso.objects.filter(
            tipo=RegistroAcceso.FALLIDO, momento__gte=desde_24h,
        ).count(),
    }

    ctx = {
        'section': 'accesos',
        'items': pagina.object_list,
        'pagina': pagina,
        'counts': counts,
        'zona': zona,
        'tipo': tipo,
        'q': q,
    }
    # El buscador (sin `page` en la URL) y el centinela del scroll infinito
    # (con `page=N`) son los dos casos que piden solo las filas: cubre ambos
    # porque los dos llegan como petición htmx sin boost.
    if is_search_request(request):
        return render(request, 'panel/partials/accesos_rows.html', ctx)
    return render(request, 'panel/accesos.html', ctx)


@staff_required
def mi_cuenta(request):
    """Los datos de la propia cuenta: foto, nombre y contraseña.

    Existe aparte de la pantalla de cuentas porque aquella es solo para
    superusuarios y, a propósito, no deja tocarse a uno mismo. Sin esto, un
    ayudante no tenía forma de cambiar la clave que le dictaron.

    Se llega desde el avatar de la barra lateral y no desde una entrada del
    menú: los datos propios no son una sección del sitio que se administra, son
    de quien lo administra. Es el mismo lugar donde todo el mundo los busca.
    """
    from lms.models import PerfilUsuario

    perfil = PerfilUsuario.de(request.user)
    formulario = request.POST.get('form')

    if request.method == 'POST' and formulario == 'datos':
        form = MiCuentaForm(request.POST, request.FILES, instance=perfil)
        if form.is_valid():
            form.save()
            request.user.first_name = (request.POST.get('first_name') or '').strip()
            request.user.save(update_fields=['first_name'])
            messages.success(request, 'Listo, guardamos tus datos.')
            return redirect('panel:mi_cuenta')
    else:
        form = MiCuentaForm(instance=perfil)

    if request.method == 'POST' and formulario == 'clave':
        actual = request.POST.get('actual') or ''
        nueva = (request.POST.get('nueva') or '').strip()
        repetir = (request.POST.get('repetir') or '').strip()

        if not request.user.check_password(actual):
            messages.error(request, 'Tu contraseña actual no es correcta.')
        elif nueva != repetir:
            messages.error(request, 'Las dos contraseñas nuevas no coinciden.')
        else:
            try:
                validate_password(nueva, user=request.user)
            except DjangoValidationError as e:
                messages.error(request, ' '.join(e.messages))
            else:
                request.user.set_password(nueva)
                request.user.save(update_fields=['password'])
                # Cambiar la clave invalida la sesión actual: sin esto, quien
                # acaba de cambiarla queda deslogueado sin entender por qué.
                update_session_auth_hash(request, request.user)
                messages.success(request, 'Tu contraseña quedó actualizada.')
                return redirect('panel:mi_cuenta')

    return render(request, 'panel/mi_cuenta.html', {
        'section': 'mi_cuenta',
        'form': form,
        'perfil': perfil,
    })


@staff_required
@require_POST
def mi_cuenta_quitar_foto(request):
    from lms.models import PerfilUsuario

    perfil = PerfilUsuario.de(request.user)
    if perfil.avatar:
        perfil.avatar.delete(save=True)
        messages.success(request, 'Se quitó tu foto de perfil.')
    return redirect('panel:mi_cuenta')


# ---------------------------------------------------------------------------
# Categorías de cursos
#
# Una categoría agrupa modelos y define su ritmo de entrega. Es lo que hace que
# agregar un modelo nuevo no obligue a ir producto por producto marcándolo:
# se etiqueta con la categoría y llega solo a todos los alumnos que la tienen.
# ---------------------------------------------------------------------------

@staff_required
def categories(request):
    """Pantalla interna a la que se entra desde Cursos y diplomas. No tiene
    entrada propia en el menú a propósito: se administran categorías cuando se
    está trabajando en el contenido, no como una tarea aparte. Por eso la sección
    marcada sigue siendo 'courses'."""
    from lms.models import CourseCategory

    return render(request, 'panel/categories.html', {
        'section': 'courses',
        'categorias': (
            CourseCategory.objects.prefetch_related('cursos_en_categoria__curso').all()
        ),
        # Un modelo sin categoría no lo puede ver NADIE. Es un error silencioso
        # -crearlo y olvidar etiquetarlo- que no se nota hasta que alguien
        # reclama, así que se avisa en la pantalla donde se arregla.
        'cursos_sin_categoria': Course.objects.filter(
            is_active=True, categorias_del_curso__isnull=True,
        ),
    })


@staff_required
def category_form(request, pk=None):
    from lms.models import CourseCategory

    categoria = get_object_or_404(CourseCategory, pk=pk) if pk else None
    form = CourseCategoryForm(request.POST or None, instance=categoria)
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(request, f'Categoría "{obj.nombre}" guardada.')
        return redirect('panel:category_edit', pk=obj.pk)

    return render(request, 'panel/category_form.html', {
        'section': 'courses',
        'form': form,
        'categoria': categoria,
        'cursos_en_categoria': (
            categoria.cursos_en_categoria.select_related('curso').all() if categoria else None
        ),
    })


@staff_required
@require_POST
def category_delete(request, pk):
    """Borra una categoría, salvo que haya alumnos que la tengan.

    Borrarla les quitaría el acceso a todo su contenido de golpe, y a productos
    que ya se vendieron. En ese caso se desactiva: deja de ofrecerse en
    productos nuevos, pero quien ya la compró conserva lo suyo.
    """
    from lms.models import CourseCategory

    categoria = get_object_or_404(CourseCategory, pk=pk)
    nombre = categoria.nombre
    alumnos = categoria.membresias_con_categoria.count()

    if alumnos:
        categoria.is_active = False
        categoria.save(update_fields=['is_active'])
        messages.success(
            request,
            f'"{nombre}" tiene {alumnos} alumno{"s" if alumnos != 1 else ""}, '
            f'así que se desactivó en vez de borrarse (conservan su acceso).',
        )
    else:
        categoria.delete()
        messages.success(request, f'Categoría "{nombre}" eliminada.')
    return redirect('panel:categories')


@staff_required
@require_POST
def category_courses_reorder(request, pk):
    """Reordena los cursos DENTRO de una categoría (arrastre)."""
    from lms.models import CategoryCourse, CourseCategory

    categoria = get_object_or_404(CourseCategory, pk=pk)
    ids = [int(i) for i in request.POST.getlist('order') if str(i).isdigit()]
    for posicion, cc_id in enumerate(ids, start=1):
        CategoryCourse.objects.filter(pk=cc_id, categoria=categoria).update(orden=posicion)

    return render(request, 'panel/partials/category_courses_rows.html', {
        'categoria': categoria,
        'cursos_en_categoria': categoria.cursos_en_categoria.select_related('curso').all(),
    })


@superuser_required
@require_POST
def order_delete(request, pk):
    """Borra una compra por completo. Pensado para las de PRUEBA.

    Solo la cuenta principal: borrar una venta destruye el respaldo contable de
    esa operación y no tiene deshacer. Un ayudante puede equivocarse de fila en
    una lista donde las compras reales y las de prueba se ven idénticas.

    Se lleva por delante, en cascada, los ítems de la orden, su envío y su
    boleta. Y además, si la compra creó una cuenta de alumno que NO tiene otras
    compras, borra también esa cuenta: si no, cada prueba deja un alumno
    fantasma en la lista con acceso a un Aula que nunca pagó.
    """
    order = get_object_or_404(Order, pk=pk)

    arrastrados = []
    for membership in list(order.memberships.all()):
        otras = membership.orders.exclude(pk=order.pk).count()
        if otras:
            # Compró más veces: se desvincula esta compra y se conserva la
            # cuenta con lo demás que sí pagó.
            membership.orders.remove(order)
            continue
        usuario = membership.user
        if usuario.is_staff:
            # Nunca borrar una cuenta de gestión desde acá: quedaría alguien
            # fuera del panel por haber comprado un kit para probar.
            membership.delete()
            arrastrados.append(f'la membresía de {usuario.email} (la cuenta se conserva, es de gestión)')
        else:
            correo = usuario.email
            usuario.delete()      # arrastra membresía, avance y diplomas
            arrastrados.append(f'la cuenta de alumno {correo}')

    identificador = order.numero_pedido
    correo = order.customer_email
    order.delete()

    detalle = f' Se borró también {" y ".join(arrastrados)}.' if arrastrados else ''
    messages.success(
        request,
        f'Compra {identificador} de {correo} eliminada, con su boleta y su envío.{detalle}',
    )
    return redirect('panel:orders')


# ---------------------------------------------------------------------------
# Cupones de descuento
# ---------------------------------------------------------------------------

def _coupons_queryset(q=''):
    """Los cupones con el conteo de usos ya resuelto.

    El `usos` del modelo cuenta órdenes pagadas, así que pintarlo en una lista
    de 20 filas eran 20 consultas. Se anota de una sola vez.
    """
    # Los del convenio (miles, de un uso) viven en Kits promoción → Cupones.
    qs = Coupon.objects.filter(lote__isnull=True).annotate(
        usos_pagados=Count('orders', filter=Q(orders__status='PAID')),
    )
    if q:
        qs = qs.filter(Q(code__icontains=q) | Q(description__icontains=q))
    return qs


@staff_required
def coupons(request):
    q = request.GET.get('q', '').strip()
    ctx = {'coupons': _coupons_queryset(q), 'section': 'coupons', 'q': q, 'ahora': timezone.now()}
    if is_search_request(request):
        return render(request, 'panel/partials/coupons_rows.html', ctx)
    return render(request, 'panel/coupons.html', ctx)


@staff_required
def coupon_form(request, pk=None):
    coupon = get_object_or_404(Coupon, pk=pk) if pk else None
    form = CouponForm(request.POST or None, instance=coupon)
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(request, f'Cupón "{obj.code}" guardado.')
        return redirect('panel:coupons')
    return render(request, 'panel/coupon_form.html', {
        'form': form, 'coupon': coupon, 'section': 'coupons',
    })


@staff_required
@require_POST
def coupon_toggle_active(request, pk):
    """Prende o apaga un cupón desde la lista.

    Es la forma de cortar una promoción a mitad de camino sin borrar nada: el
    cupón apagado deja de servir al instante y las compras que ya lo usaron
    conservan su descuento y su boleta.
    """
    coupon = get_object_or_404(Coupon, pk=pk)
    coupon.is_active = not coupon.is_active
    coupon.save(update_fields=['is_active'])
    messages.success(
        request,
        f'Cupón "{coupon.code}" {"activado" if coupon.is_active else "desactivado"}.',
    )
    ctx = {'coupons': _coupons_queryset(), 'section': 'coupons', 'q': '',
           'ahora': timezone.now(), 'oob': True}
    return render(request, 'panel/partials/coupons_panel.html', ctx)


@staff_required
@require_POST
def coupon_delete(request, pk):
    """Elimina un cupón, salvo que ya se haya usado en una compra.

    Mismo criterio que los productos vendidos: borrarlo dejaría pedidos con un
    descuento aplicado sin poder decir de dónde salió, y la boleta de esa venta
    sin respaldo. Un cupón usado se desactiva.
    """
    coupon = get_object_or_404(Coupon, pk=pk)
    code = coupon.code

    usado = coupon.orders.count()
    if usado:
        messages.error(
            request,
            f'No se puede eliminar "{code}": se usó en {usado} pedido'
            f'{"s" if usado != 1 else ""} y se perdería el registro de ese '
            f'descuento. Para que deje de funcionar, apágalo con el interruptor.'
        )
        return redirect('panel:coupons')

    coupon.delete()
    if is_htmx(request):
        return HttpResponse('')
    messages.success(request, f'Cupón "{code}" eliminado.')
    return redirect('panel:coupons')


# ---------------------------------------------------------------------------
# Retiro en tienda
# ---------------------------------------------------------------------------

@staff_required
def punto_retiro(request):
    """Dónde y cuándo se puede pasar a buscar un pedido."""
    punto = PuntoRetiro.cargar()
    form = PuntoRetiroForm(request.POST or None, instance=punto)
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(
            request,
            'Retiro en tienda activado: ya aparece en el checkout.' if obj.disponible
            else 'Datos guardados. El retiro está apagado, así que no aparece en el checkout.',
        )
        return redirect('panel:punto_retiro')
    return render(request, 'panel/punto_retiro.html', {
        'form': form, 'punto': punto, 'section': 'punto-retiro',
        # Pedidos de retiro que todavía nadie vino a buscar: es lo que la
        # clienta viene a ver acá cuando abre la pantalla.
        'por_entregar': Order.objects.filter(
            delivery_method=Order.RETIRO, status='PAID', picked_up_at__isnull=True,
        ).count(),
    })


@staff_required
@require_POST
def order_pickup_ready(request, pk):
    """Avisa al cliente que su pedido ya está listo para retirar."""
    order = get_object_or_404(Order, pk=pk)
    if not order.es_retiro:
        messages.error(request, 'Este pedido es con despacho, no con retiro en tienda.')
        return redirect('panel:order_detail', pk=pk)

    punto = PuntoRetiro.cargar()
    if not punto.completo:
        messages.error(
            request,
            'Falta cargar la dirección y el horario de la tienda antes de avisar. '
            'El correo llevaría el lugar en blanco.',
        )
        return redirect('panel:punto_retiro')

    order.pickup_ready_at = timezone.now()
    order.save(update_fields=['pickup_ready_at'])

    try:
        send_pickup_ready_email(order, punto)
        messages.success(request, 'Se le avisó al cliente que puede pasar a retirar.')
    except Exception:
        log.exception('Falló el correo de retiro del pedido %s', order.order_id)
        messages.warning(
            request,
            'Se marcó como listo, pero no se pudo enviar el correo de aviso. '
            'Avísale por otro medio.',
        )
    return redirect('panel:order_detail', pk=pk)


@staff_required
@require_POST
def order_picked_up(request, pk):
    """Cierra el retiro: la persona vino y se lo llevó.

    No manda correo: quien está marcando esto lo tiene al cliente enfrente, y un
    correo diciendo "retiraste tu pedido" no le aporta nada a nadie.
    """
    order = get_object_or_404(Order, pk=pk)
    if not order.es_retiro:
        messages.error(request, 'Este pedido es con despacho, no con retiro en tienda.')
        return redirect('panel:order_detail', pk=pk)

    order.picked_up_at = timezone.now()
    # Si se retiró sin haber avisado nunca (vino a preguntar y se lo llevó), se
    # deja igual la marca de aviso: sin ella el pedido quedaba en un estado raro
    # -retirado pero "preparando"- en los listados.
    if not order.pickup_ready_at:
        order.pickup_ready_at = order.picked_up_at
    order.save(update_fields=['picked_up_at', 'pickup_ready_at'])
    messages.success(request, 'Pedido marcado como retirado.')
    return redirect('panel:order_detail', pk=pk)


# ---------- Correos masivos ----------
#
# El recorrido es siempre el mismo y en ese orden: redactar, mandarse la prueba,
# revisarla, y recién ahí enviar a todos. El envío a todos no se habilita sin
# una prueba del MISMO contenido; cambiar una coma obliga a probar de nuevo.
# El despacho en sí lo hace `manage.py enviar_masivos`, de a poco.

@staff_required
def correos(request):
    envios = list(EnvioMasivo.objects.select_related('creado_por')[:50])
    for e in envios:
        e.cuenta = None if e.editable or e.estado == EnvioMasivo.PROGRAMADO else e.contadores()
    return render(request, 'panel/correos.html', {
        'envios': envios,
        'bajas': BajaDeCorreo.objects.all()[:300],
        'bajas_novedades': BajaDeCorreo.objects.filter(categoria=NOVEDADES).count(),
        'bajas_aula': BajaDeCorreo.objects.filter(categoria=AULA).count(),
        'section': 'correos',
    })


@staff_required
def correo_form(request, pk=None):
    envio = get_object_or_404(EnvioMasivo, pk=pk) if pk else None
    if envio and not envio.editable:
        return redirect('panel:correo_detalle', pk=envio.pk)

    form = EnvioMasivoForm(request.POST or None, instance=envio)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        if not obj.pk:
            obj.creado_por = request.user
        obj.save()
        # "Guardar y enviar": a quién sale lo dice el radio. Con Prueba sale al
        # tiro a los administradores; a los clientes pasa primero por la
        # confirmación de cuántas personas son.
        if request.POST.get('accion') == 'enviar':
            if obj.audiencia == EnvioMasivo.PRUEBA:
                return correo_prueba(request, obj.pk)
            return redirect('panel:correo_confirmar', pk=obj.pk)
        if request.POST.get('accion') == 'programar':
            return redirect(reverse('panel:correo_confirmar', args=[obj.pk]) + '?programar=1')
        if obj.prueba_enviada_en and not obj.prueba_al_dia:
            messages.info(request, 'Guardado. Como cambiaste el correo, mándate '
                                   'una prueba nueva antes de enviarlo a todos.')
        else:
            messages.success(request, 'Guardado. Ahora mándate la prueba para ver '
                                      'cómo se ve.')
        return redirect('panel:correo_edit', pk=obj.pk)

    return render(request, 'panel/correo_form.html', {
        'form': form,
        'envio': envio,
        'equipo': correos_de_gestion(),
        'opciones_audiencia': [dict(valor=a, etiqueta=l, **masivos.cuantos(a))
                               for a, l in EnvioMasivo.AUDIENCIAS],
        'motivo': masivos.motivo_para_no_enviar(envio) if envio else None,
        'plantillas': plantillas_de_correo(),
        'section': 'correos',
    })


@staff_required
@xframe_options_sameorigin
def correo_vista_previa(request, pk):
    """El correo tal como le llega a un cliente, para verlo dentro del panel.

    Las imágenes del correo real van adjuntas (`cid:`) y eso solo lo entiende un
    programa de correo; acá se incrustan para que el navegador las muestre.
    """
    from core.email_previews import _data_uri
    from core.emails import GRID_PATH, LOGO_PATH

    envio = get_object_or_404(EnvioMasivo, pk=pk)
    ctx = masivos.contexto_de(envio)
    ctx.update({
        'contacto_email': settings.CONTACT_EMAIL,
        'frontend_url': settings.FRONTEND_URL,
        'logo_src': _data_uri(LOGO_PATH),
        'grid_src': _data_uri(GRID_PATH),
        'baja_url': '#',
        'baja_de': 'novedades de Ingenio Blocks',
    })
    return HttpResponse(render_to_string('emails/novedades.html', ctx))


@staff_required
@require_POST
def correo_prueba(request, pk):
    envio = get_object_or_404(EnvioMasivo, pk=pk)
    if not envio.editable:
        return redirect('panel:correo_detalle', pk=envio.pk)
    try:
        llegaron = masivos.enviar_prueba(envio)
    except Exception as e:
        log.exception('No se pudo enviar la prueba del correo masivo %s', envio.pk)
        messages.error(request, 'No se pudo enviar la prueba: %s' % e)
    else:
        if llegaron:
            messages.success(request, 'Prueba enviada a ' + ', '.join(llegaron) +
                             '. Revísala con calma antes de enviarlo a todos.')
        else:
            messages.error(request, 'La prueba no le llegó a nadie. Revisa que las '
                                    'cuentas de gestión tengan un correo.')
    return redirect('panel:correo_edit', pk=envio.pk)


@staff_required
def correo_confirmar(request, pk):
    """Último paso antes de enviar a todos: hay que escribir cuántos son.

    Escribir el número, y no solo apretar "Aceptar", obliga a leerlo. Un clic
    se da sin mirar; un 296 escrito a mano, no.
    """
    envio = get_object_or_404(EnvioMasivo, pk=pk)
    if not envio.editable:
        return redirect('panel:correo_detalle', pk=envio.pk)

    # Una prueba no se "envía a todos" (eso es el botón de prueba), pero sí
    # se puede programar: sale a esa hora solo al equipo.
    es_prueba = envio.audiencia == EnvioMasivo.PRUEBA
    motivo = None if es_prueba else masivos.motivo_para_no_enviar(envio)
    numeros = masivos.cuantos(envio.audiencia)
    error = None

    if request.method == 'POST' and not motivo:
        escrito = request.POST.get('confirmacion', '').strip().replace('.', '')
        if not es_prueba and numeros['a_enviar'] == 0:
            error = 'No hay nadie a quien enviarle este correo.'
        elif not es_prueba and escrito != str(numeros['a_enviar']):
            error = 'Escribe el número exacto de personas: %d.' % numeros['a_enviar']
        elif es_prueba or request.POST.get('accion') == 'programar':
            cuando = _leer_fecha_hora(request.POST.get('cuando', ''))
            if cuando is None:
                error = 'Elige el día y la hora en que quieres que salga.'
            else:
                try:
                    masivos.programar(envio, cuando)
                except masivos.NoSePuedeEnviar as e:
                    error = str(e)
                else:
                    messages.success(request, 'Listo: el correo sale solo el %s. Hasta entonces '
                                              'puedes cancelarlo.' % timezone.localtime(cuando).strftime('%d-%m-%Y a las %H:%M'))
                    return redirect('panel:correo_detalle', pk=envio.pk)
        else:
            try:
                masivos.encolar(envio)
            except masivos.NoSePuedeEnviar as e:
                messages.error(request, str(e))
                return redirect('panel:correo_edit', pk=envio.pk)
            messages.success(request, 'Listo: el correo está saliendo a %d '
                                      'personas, de a poco.' % numeros['a_enviar'])
            return redirect('panel:correo_detalle', pk=envio.pk)

    return render(request, 'panel/correo_confirmar.html', {
        'envio': envio, 'numeros': numeros, 'motivo': motivo, 'error': error, 'es_prueba': es_prueba,
        'cuando': request.POST.get('cuando', ''),
        'accion': request.POST.get('accion') or ('programar' if request.GET.get('programar') else ''),
        'minimo': timezone.localtime(timezone.now() + masivos.PROGRAMAR_DESDE).strftime('%Y-%m-%dT%H:%M'),
        'section': 'correos',
    })


def _leer_fecha_hora(texto):
    """'2026-11-20T10:00' (lo que manda <input type=datetime-local>) en hora de Chile."""
    from datetime import datetime
    try:
        return timezone.make_aware(datetime.strptime(texto.strip(), '%Y-%m-%dT%H:%M'))
    except (ValueError, TypeError):
        return None


@staff_required
def correo_detalle(request, pk):
    envio = get_object_or_404(EnvioMasivo, pk=pk)
    if envio.editable:
        return redirect('panel:correo_edit', pk=envio.pk)
    ctx = {
        'envio': envio,
        'cuenta': envio.contadores(),
        'fallidos': envio.destinatarios.filter(estado=DestinatarioMasivo.FALLIDO)[:100],
        'section': 'correos',
    }
    # `?parcial=1` y no la cabecera de htmx: con hx-boost TODA navegación la
    # manda, y devolver solo el fragmento rompía la página completa.
    if request.GET.get('parcial') == '1':
        return render(request, 'panel/partials/correo_progreso.html', ctx)
    return render(request, 'panel/correo_detalle.html', ctx)


@staff_required
@require_POST
def correo_cancelar(request, pk):
    """Frena un envío a mitad de camino. Lo que ya salió, salió."""
    envio = get_object_or_404(EnvioMasivo, pk=pk)
    cambio = EnvioMasivo.objects.filter(pk=pk, estado=EnvioMasivo.EN_COLA).update(
        estado=EnvioMasivo.CANCELADO, terminado_en=timezone.now())
    if cambio:
        messages.success(request, 'Envío detenido. Los que ya habían salido no se '
                                  'pueden recoger; al resto no le llega.')
    return redirect('panel:correo_detalle', pk=envio.pk)


@staff_required
@require_POST
def correo_desprogramar(request, pk):
    """Un programado que todavía no sale vuelve a borrador, para editarlo o mandarlo después."""
    envio = get_object_or_404(EnvioMasivo, pk=pk)
    if masivos.desprogramar(envio):
        messages.success(request, 'Listo: ya no sale solo. Quedó como borrador.')
        return redirect('panel:correo_edit', pk=envio.pk)
    messages.error(request, 'Ya no se puede: el correo empezó a salir.')
    return redirect('panel:correo_detalle', pk=envio.pk)


@staff_required
@require_POST
def correo_eliminar(request, pk):
    """Solo borradores: lo que se envió queda en el historial para siempre."""
    envio = get_object_or_404(EnvioMasivo, pk=pk, estado=EnvioMasivo.BORRADOR)
    envio.delete()
    messages.success(request, 'Borrador eliminado.')
    return redirect('panel:correos')


# ---------- Suscripciones ----------

@staff_required
def suscripciones(request):
    """Las suscripciones de Oneclick: quién paga, cuánto y cuándo toca el próximo cobro."""
    estado = request.GET.get('estado', '').strip()
    base = Suscripcion.objects.select_related('producto', 'tarjeta')
    lista = base.filter(estado=estado) if estado else base
    estados = [(clave, nombre, base.filter(estado=clave).count())
               for clave, nombre in Suscripcion.ESTADOS]
    lista = list(lista)
    membresias = {
        _correo_de(m): m for m in Membership.objects.select_related('user').annotate(
            _correo=Lower('user__email')).filter(_correo__in={s.email for s in lista})
    }
    for s in lista:
        s.alumno = membresias.get(s.email)
    return render(request, 'panel/suscripciones.html', {
        'suscripciones': lista, 'estado': estado, 'estados': estados,
        'total': base.count(), 'section': 'suscripciones',
        'ajustes': AjustesCobros.obtener(), 'sitio_real': settings.COBROS_AUTOMATICOS,
        'de_wordpress': base.filter(origen=Suscripcion.WORDPRESS, estado=Suscripcion.ACTIVA).count(),
    })


@staff_required
@require_POST
def suscripcion_cancelar(request, pk):
    from payments.views import cancelar_suscripcion
    s = get_object_or_404(Suscripcion, pk=pk)
    try:
        cancelar_suscripcion(s, por=f'el panel ({request.user.email or request.user.username})')
    except Exception:
        _log_cobros.exception('No se pudo cancelar en Mercado Pago la suscripción %s', s.pk)
        messages.error(request, 'Mercado Pago no respondió: la suscripción sigue activa. Intenta de nuevo en unos minutos.')
        return _volver_a(request, s)
    messages.success(request, f'Suscripción de {s.email} cancelada: no se le vuelve a cobrar.')
    return _volver_a(request, s)


def _avisar_a_mercadopago(request, s, estado):
    """Pausa o reanuda también en Mercado Pago, que es quien cobra esas.

    Devuelve False (y deja el mensaje) si Mercado Pago no respondió: en ese
    caso no se cambia nada acá, para no mostrar pausada una que se sigue cobrando.
    """
    if not (s.es_mercadopago and s.mp_preapproval_id):
        return True
    from payments import mp_suscripciones
    try:
        mp_suscripciones.cambiar_estado(s.mp_preapproval_id, estado)
    except Exception:
        _log_cobros.exception('Mercado Pago no aceptó %s la suscripción %s', estado, s.pk)
        messages.error(request, 'Mercado Pago no respondió: no se cambió nada. Intenta de nuevo en unos minutos.')
        return False
    return True


_log_cobros = logging.getLogger('ingenioblocks.pagos')


def _membresia_de_correo(correo):
    return (Membership.objects.select_related('user')
            .filter(Q(user__email__iexact=correo) | Q(user__username__iexact=correo)).first())


def _volver_a(request, s):
    """De vuelta a donde se apretó el botón: la lista o el detalle."""
    if request.POST.get('volver') == 'detalle':
        return redirect('panel:suscripcion_detalle', pk=s.pk)
    return redirect('panel:suscripciones')


@staff_required
@require_POST
def cobros_ajustes(request):
    """Prende o apaga un interruptor de los cobros automáticos.

    Queda en pagos.log quién lo cambió y cuándo: es la decisión de cobrarle
    plata a las tarjetas de los clientes.
    """
    campo = request.POST.get('campo')
    if campo not in ('cobros_automaticos', 'cobrar_wordpress'):
        raise Http404
    valor = request.POST.get('valor') == '1'
    ajustes = AjustesCobros.obtener()
    setattr(ajustes, campo, valor)
    ajustes.cambiado_por = request.user.email or request.user.username
    ajustes.cambiado_en = timezone.now()
    ajustes.save()
    _log_cobros.warning('COBROS: %s puso %s = %s', ajustes.cambiado_por, campo, valor)
    nombres = {'cobros_automaticos': 'Los cobros automáticos',
               'cobrar_wordpress': 'El cobro de las suscripciones de WordPress'}
    messages.success(request, f'{nombres[campo]} quedaron {"PRENDIDOS" if valor else "apagados"}.')
    return _volver(request, 'panel:suscripciones')


@staff_required
def suscripcion_detalle(request, pk):
    """Una suscripción: sus datos, su historial de cobros y la fecha del próximo."""
    s = get_object_or_404(Suscripcion.objects.select_related('producto', 'tarjeta', 'orden_inicial'), pk=pk)
    error = ''
    if request.method == 'POST' and s.es_mercadopago:
        error = 'La fecha de las suscripciones de Mercado Pago la pone Mercado Pago.'
    elif request.method == 'POST':
        try:
            fecha = datetime.strptime(request.POST.get('proximo_cobro', ''), '%Y-%m-%d').date()
        except ValueError:
            error = 'Esa fecha no es válida.'
        else:
            if fecha < timezone.localdate():
                error = 'El próximo cobro no puede quedar en el pasado: se cobraría al tiro.'
            else:
                anterior = s.proximo_cobro
                s.proximo_cobro = fecha
                s.save(update_fields=['proximo_cobro'])
                _log_cobros.info('Suscripción %s: próximo cobro %s -> %s (por %s)', s.pk, anterior,
                                 fecha, request.user.email or request.user.username)
                messages.success(request, f'Próximo cobro cambiado al {fecha:%d-%m-%Y}.')
                return redirect('panel:suscripcion_detalle', pk=s.pk)
    cobros = Order.objects.filter(Q(suscripcion=s) | Q(suscripcion_iniciada=s)).order_by('-created_at')
    return render(request, 'panel/suscripcion_detalle.html', {
        's': s, 'cobros': cobros, 'error': error, 'section': 'suscripciones',
        'hoy': timezone.localdate(), 'alumno': _membresia_de_correo(s.email),
    })


@staff_required
@require_POST
def suscripcion_pausar(request, pk):
    s = get_object_or_404(Suscripcion, pk=pk)
    if s.estado == Suscripcion.ACTIVA and _avisar_a_mercadopago(request, s, 'paused'):
        s.estado = Suscripcion.PAUSADA
        s.save(update_fields=['estado'])
        _log_cobros.info('Suscripción %s pausada por %s', s.pk, request.user.email or request.user.username)
        messages.success(request, f'Suscripción de {s.email} pausada: no se le cobra hasta que la reanudes.')
    return _volver_a(request, s)


@staff_required
@require_POST
def suscripcion_reanudar(request, pk):
    """Vuelve a cobrarse. Si el próximo cobro quedó atrás mientras estaba
    pausada, se corre a mañana: reanudar no puede significar "cobrar ya"."""
    s = get_object_or_404(Suscripcion, pk=pk)
    if (s.estado in (Suscripcion.PAUSADA, Suscripcion.SUSPENDIDA)
            and _avisar_a_mercadopago(request, s, 'authorized')):
        s.estado = Suscripcion.ACTIVA
        s.intentos_fallidos = 0
        s.ultimo_error = ''
        manana = timezone.localdate() + timedelta(days=1)
        if s.proximo_cobro < manana:
            s.proximo_cobro = manana
        s.save(update_fields=['estado', 'intentos_fallidos', 'ultimo_error', 'proximo_cobro'])
        _log_cobros.info('Suscripción %s reanudada por %s', s.pk, request.user.email or request.user.username)
        messages.success(request, f'Suscripción de {s.email} reanudada. Próximo cobro: {s.proximo_cobro:%d-%m-%Y}.')
    return _volver_a(request, s)


#: Imágenes que se pueden poner en un correo masivo. Sin SVG: puede traer código.
_FORMATOS_IMAGEN_CORREO = {'JPEG': 'jpg', 'PNG': 'png', 'GIF': 'gif', 'WEBP': 'webp'}


@staff_required
@require_POST
def correo_imagen(request):
    """Sube una imagen para ponerla dentro de un correo masivo.

    Va a media/ (pública) y no a protected_media/: la tiene que poder bajar el
    programa de correo de cada cliente, sin sesión. Se revisa que de verdad sea
    una imagen abriéndola, no mirando el nombre del archivo.
    """
    import uuid
    from django.core.files.storage import default_storage
    from django.http import JsonResponse
    from PIL import Image

    archivo = request.FILES.get('imagen')
    if not archivo:
        return JsonResponse({'error': 'No llegó ninguna imagen.'}, status=400)
    if archivo.size > 5 * 1024 * 1024:
        return JsonResponse({'error': 'La imagen pesa más de 5 MB. Achícala antes de subirla.'}, status=400)
    try:
        img = Image.open(archivo)
        img.verify()
        formato = img.format
    except Exception:
        return JsonResponse({'error': 'Ese archivo no es una imagen.'}, status=400)
    ext = _FORMATOS_IMAGEN_CORREO.get(formato)
    if not ext:
        return JsonResponse({'error': 'Usa una imagen JPG, PNG, GIF o WEBP.'}, status=400)

    archivo.seek(0)
    ruta = default_storage.save(f'correos/{uuid.uuid4().hex}.{ext}', archivo)
    base = (settings.BACKEND_PUBLIC_URL or request.build_absolute_uri('/')).rstrip('/')
    return JsonResponse({'url': base + default_storage.url(ruta)})


@staff_required
@require_POST
def order_enviar_shipit(request, pk):
    """Manda a Shipit el envío de un pedido pagado (o lo reintenta si falló)."""
    from shipments.services import enviar_pedido_a_shipit
    order = get_object_or_404(Order, pk=pk)
    shipment = enviar_pedido_a_shipit(order)
    if shipment is None:
        messages.error(request, 'Este pedido no tiene un despacho pagado que mandar a Shipit.')
    elif shipment.status == 'ERROR':
        messages.error(request, 'Shipit no aceptó el envío. El detalle está en la tarjeta de Despacho.')
    else:
        messages.success(request, 'Pedido enviado a Ventas de Shipit. Crea el envío desde Shipit cuando quieras.')
    return redirect('panel:order_detail', pk=order.pk)


@staff_required
@require_POST
def envios_ajustes(request):
    """Prende o apaga el envío automático a Shipit al pagar."""
    from shipments.models import AjustesEnvios
    a = AjustesEnvios.obtener()
    a.enviar_a_shipit_al_pagar = request.POST.get('valor') == '1'
    a.cambiado_por = request.user.email or request.user.username
    a.cambiado_en = timezone.now()
    a.save()
    log.warning('ENVIOS: %s puso enviar_a_shipit_al_pagar = %s', a.cambiado_por, a.enviar_a_shipit_al_pagar)
    messages.success(request, 'Los pedidos pagados %s a Ventas de Shipit solos.' % (
        'se mandan' if a.enviar_a_shipit_al_pagar else 'ya NO se mandan'))
    return _volver(request, 'panel:orders')


def _volver(request, por_defecto):
    """Redirige a `volver` si es una dirección de este mismo sitio; si no, a la de siempre."""
    destino = request.POST.get('volver', '')
    if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}):
        return redirect(destino)
    return redirect(por_defecto)


@staff_required
def interruptores(request):
    """Todos los interruptores del sitio en una sola página, con su estado a la vista.

    Antes cada uno vivía en su pantalla (los cobros en Suscripciones, Shipit en
    Pedidos, el club en Portada) y para saber "¿está cobrando o no?" había que
    ir a buscarlo. Cambiar uno sigue pasando por la misma vista de siempre
    (queda en el log quién y cuándo); esto solo los junta.
    """
    from catalog.models import SeccionClub, SeccionConcurso
    from comunicaciones.models import AjustesCorreos
    from shipments.models import AjustesEnvios
    cobros = AjustesCobros.obtener()
    return render(request, 'panel/interruptores.html', {
        'cobros': cobros,
        'bloqueo_cobros': '' if settings.COBROS_AUTOMATICOS else (
            'En este computador no se cobra nunca, aunque esté prendido.' if getattr(settings, 'MODO_LOCAL', False)
            else 'En este sitio de pruebas no se cobra nunca, aunque esté prendido.'),
        'detalle_cobros': (f'Último cambio: {cobros.cambiado_por}, '
                           f'{timezone.localtime(cobros.cambiado_en):%d-%m-%Y %H:%M}') if cobros.cambiado_en else '',
        'envios': AjustesEnvios.obtener(),
        'club': SeccionClub.obtener(),
        'concurso': SeccionConcurso.obtener(),
        'concurso_estado': SeccionConcurso.obtener().get_estado_display().split(' — ')[0],
        'correos_permitidos': settings.ENVIAR_CORREOS,
        # El interruptor dice "salen correos": prendido = sin pausa.
        'correos_salen': not AjustesCorreos.obtener().pausar_correos_a_clientes,
        'modo_local': getattr(settings, 'MODO_LOCAL', False),
        'section': 'interruptores',
    })


@staff_required
@require_POST
def correos_interruptor(request):
    """Pausa o suelta los correos a clientes (ver comunicaciones.freno)."""
    from comunicaciones.models import AjustesCorreos
    a = AjustesCorreos.obtener()
    # El interruptor dice "salen correos": prendido = sin pausa.
    a.pausar_correos_a_clientes = request.POST.get('valor') != '1'
    a.cambiado_por = request.user.email or request.user.username
    a.cambiado_en = timezone.now()
    a.save()
    log.warning('CORREOS: %s puso pausar_correos_a_clientes = %s', a.cambiado_por, a.pausar_correos_a_clientes)
    messages.success(request, 'Los correos a clientes quedaron %s.' % (
        'EN PAUSA: solo le llegan al equipo' if a.pausar_correos_a_clientes else 'PRENDIDOS'))
    return _volver(request, 'panel:interruptores')


@staff_required
@require_POST
def club_interruptor(request):
    """Muestra u oculta la sección "Club Ingenio Blocks" de la portada."""
    from catalog.models import SeccionClub
    club = SeccionClub.obtener()
    club.visible = request.POST.get('valor') == '1'
    club.save(update_fields=['visible'])
    messages.success(request, 'La sección del club %s en la portada.' % ('se muestra' if club.visible else 'quedó oculta'))
    return _volver(request, 'panel:cfg_club')


@staff_required
def membership_aula(request, pk):
    """El Aula tal como la ve este alumno: las mismas tarjetas, con el mismo
    cálculo (lms.services.get_sequence_access), así que no puede mostrar algo
    distinto de lo que el alumno ve. Solo mirar: no marca avance."""
    from lms.services import get_course_access, get_sequence_access
    m = get_object_or_404(Membership.objects.select_related('user'), pk=pk)
    acceso = get_course_access(m)
    tarjetas = get_sequence_access(m)
    en_curso = next((a for a in acceso if a['unlocked'] and not a['completed']), None)
    proximo = next((a for a in acceso if not a['unlocked']), None)
    # Cuándo se le mandó DE VERDAD el correo de cada modelo, para no repetirlo.
    avisados = dict(m.unlock_notices.filter(correo_enviado_en__isnull=False)
                    .values_list('course_id', 'correo_enviado_en'))
    from lms.models import CourseProgress
    terminados_en = dict(CourseProgress.objects.filter(membership=m).values_list('course_id', 'completed_at'))
    for t in tarjetas:
        if t['type'] == 'course':
            t['avisado_en'] = avisados.get(t['course'].pk)
            t['terminado_en'] = terminados_en.get(t['course'].pk)
    # El día en que partió su calendario: lo que se abre ese día es «desde la compra».
    inicios = [mc.inicio_del_calendario for mc in m.categorias_obtenidas.all()]
    return render(request, 'panel/membership_aula.html', {
        'm': m,
        'tarjetas': tarjetas,
        'total': len(acceso),
        'abiertos': sum(1 for a in acceso if a['unlocked']),
        'terminados': sum(1 for a in acceso if a['completed']),
        'diplomas': sum(1 for t in tarjetas if t['type'] == 'diploma' and t.get('unlocked')),
        'en_curso': en_curso,
        'proximo': proximo,
        'ocultos': len(acceso) - sum(1 for t in tarjetas if t['type'] == 'course'),
        'cursos': [a['course'] for a in acceso],
        'a_mano': set(m.desbloqueados_a_mano.values_list('id', flat=True)),

        'hoy': timezone.localdate(),
        'inicio_cal': min(inicios) if inicios else None,
        'section': 'memberships',
    })


@staff_required
@require_POST
def membership_avance(request, pk):
    """Corrige a mano el avance de un alumno (p. ej. lo que se perdió al traspasar
    su cuenta desde WordPress). No le llega ningún correo: ver dar_por_avisado."""
    from lms.services import (
        avisar_desbloqueo_a_mano, desbloquear_a_mano, get_course_access, marcar_terminados_a_mano,
        quitar_avance, volver_a_bloquear,
    )
    m = get_object_or_404(Membership.objects.select_related('user'), pk=pk)
    acceso = get_course_access(m)
    cursos = [a['course'] for a in acceso]
    curso = next((c for c in cursos if str(c.pk) == request.POST.get('curso')), None)
    accion = request.POST.get('accion')
    if curso is None or accion not in ('terminar', 'hasta', 'quitar', 'desbloquear', 'desbloquear_hasta',
                                       'bloquear', 'avisar'):
        messages.error(request, 'Ese modelo no está en el Aula de este alumno.')
        return redirect('panel:membership_aula', pk=m.pk)

    if accion == 'avisar':
        # El ÚNICO correo que sale de esta pantalla, y solo con este botón.
        estado = next(a for a in acceso if a['course'].pk == curso.pk)
        if not estado['unlocked'] or estado['completed']:
            messages.error(request, f'«{curso.title}» no está abierto para avanzar: no tiene sentido avisarle.')
        elif avisar_desbloqueo_a_mano(m, curso):
            messages.success(request, f'Listo: a {m.user.email} le llegó el aviso de «{curso.title}».')
        else:
            messages.error(request, f'El correo no salió: los correos a clientes están en pausa, o '
                                    f'{m.user.email} se dio de baja de los avisos del Aula.')
    elif accion == 'quitar':
        quitar_avance(m, curso)
        messages.success(request, f'Se quitó el avance de «{curso.title}».')
    elif accion == 'bloquear':
        volver_a_bloquear(m, curso)
        messages.success(request, f'«{curso.title}» vuelve a abrirse según su calendario.')
    elif accion in ('desbloquear', 'desbloquear_hasta'):
        hasta = cursos.index(curso) + 1
        abrir = ([a['course'] for a in acceso[:hasta] if not a['unlocked']]
                 if accion == 'desbloquear_hasta' else [curso])
        desbloquear_a_mano(m, abrir)
        if accion == 'desbloquear':
            messages.success(request, f'«{curso.title}» quedó desbloqueado. No se le avisó al alumno.')
        else:
            messages.success(request, f'{len(abrir)} modelo{"s" if len(abrir) != 1 else ""} desbloqueado'
                                      f'{"s" if len(abrir) != 1 else ""}. No se le avisó al alumno.')
    else:
        marcar = cursos[:cursos.index(curso) + 1] if accion == 'hasta' else [curso]
        marcar_terminados_a_mano(m, marcar)
        if len(marcar) == 1:
            messages.success(request, f'«{curso.title}» quedó como terminado. No se le avisó al alumno.')
        else:
            messages.success(request, f'{len(marcar)} modelos quedaron como terminados. No se le avisó al alumno.')
    log.info('Avance a mano: %s %s «%s» de %s', request.user.email, accion, curso.title, m.user.email)
    return redirect('panel:membership_aula', pk=m.pk)


@staff_required
@require_POST
def membership_soporte(request, pk):
    """Abre el Aula como este alumno, sin su clave, para soporte técnico.

    Solo mirar y por 30 minutos (ver lms/soporte.py). Queda en el registro de
    accesos quién entró a qué cuenta y cuándo.

    El token va después del # y no como ?t=: lo que va tras el # nunca sale
    del navegador, así que no queda en los registros del servidor ni se le
    pasa a otro sitio en el Referer.
    """
    from lms.soporte import token_de_soporte
    from .models import RegistroAcceso
    from .registro import anotar_acceso

    m = get_object_or_404(Membership.objects.select_related('user'), pk=pk)
    alumno = m.user
    if alumno.is_staff or alumno.is_superuser:
        messages.error(request, 'Las cuentas de gestión no se abren en modo soporte.')
        return redirect('panel:membership_detail', pk=m.pk)
    if not alumno.is_active:
        messages.error(request, 'La cuenta de este alumno está desactivada: no puede entrar al Aula.')
        return redirect('panel:membership_detail', pk=m.pk)

    token = token_de_soporte(alumno, request.user)
    anotar_acceso(request, RegistroAcceso.SOPORTE, usuario=alumno,
                  soporte_por=request.user.email or request.user.get_username())
    log.info('Soporte: %s entró como %s', request.user.email, alumno.email)
    return redirect(f"{settings.FRONTEND_URL.rstrip('/')}/soporte#t={token}")


@staff_required
def membership_new(request):
    """Alta manual de un alumno, con su membresía (ver NuevoAlumnoForm)."""
    from dateutil.relativedelta import relativedelta
    from lms.models import MembershipCategory, UnlockNotice
    from lms.services import _send_welcome_email, get_course_access
    from .forms import NuevoAlumnoForm

    hoy = timezone.localdate()
    form = NuevoAlumnoForm(request.POST or None, initial={
        'inicio': hoy, 'hasta': hoy + relativedelta(months=6),
        'categorias': list(CourseCategory.objects.filter(is_active=True).values_list('pk', flat=True))[:1],
    })
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        User = get_user_model()
        with transaction.atomic():
            user = form.usuario_existente
            if user is None:
                user = User.objects.create_user(username=d['email'], email=d['email'])
                user.set_unusable_password()   # la crea con el enlace del correo
                user.save()
            inicio = timezone.make_aware(datetime.combine(d['inicio'], time(9, 0)))
            m = Membership.objects.create(
                user=user, parent_name=d['parent_name'], student_name=d['student_name'], phone=d['phone'],
                expires_at=timezone.make_aware(datetime.combine(d['hasta'], time(23, 59, 59))),
            )
            Membership.objects.filter(pk=m.pk).update(created_at=inicio)
            for categoria in d['categorias']:
                MembershipCategory.objects.create(membership=m, categoria=categoria, obtenida_en=inicio)
            m.refresh_from_db()
            # Lo que ya le queda abierto (si empezó antes) no se le avisa como
            # "modelo nuevo": el correo de bienvenida ya lo invita a entrar.
            UnlockNotice.objects.bulk_create(
                [UnlockNotice(membership=m, course=a['course']) for a in get_course_access(m) if a['unlocked']],
                ignore_conflicts=True)
        log.info('Alumno %s creado a mano por %s (hasta %s)', d['email'], request.user.username, d['hasta'])
        if d['enviar_bienvenida']:
            try:
                _send_welcome_email(user, m)
            except Exception:
                log.exception('No se pudo enviar la bienvenida a %s', d['email'])
        messages.success(request, f'Alumno {d["email"]} creado con acceso hasta el {d["hasta"]:%d-%m-%Y}.'
                         + (' Se le envió el correo para crear su clave.' if d['enviar_bienvenida'] else ''))
        return redirect('panel:membership_detail', pk=m.pk)
    return render(request, 'panel/membership_new.html', {
        'form': form, 'section': 'memberships', 'hoy': hoy,
        'existente': getattr(form, 'alumno_existente', None),
    })


@staff_required
def buscar(request):
    """Buscador general (Ctrl+K): alumnos, pedidos, productos, cursos y cupones
    desde cualquier pantalla. Devuelve solo la lista de resultados (htmx)."""
    from payments.models import Coupon
    q = request.GET.get('q', '').strip()
    grupos = []
    if len(q) >= 2:
        alumnos = busqueda.filtrar(
            Membership.objects.select_related('user'), q,
            campos=('user__email', 'user__first_name', 'user__last_name', 'student_name', 'parent_name'),
            telefonos=('phone',),
        )[:6]
        grupos.append(('Alumnos', 'bi-people', [
            (m.student_name or m.parent_name or m.user.email, m.user.email,
             reverse('panel:membership_detail', args=[m.pk])) for m in alumnos]))
        pedidos = Order.objects.filter(
            Q(customer_email__icontains=q) | Q(order_id__icontains=q.lstrip('#'))
            | (Q(numero=int(q.lstrip('#'))) if q.lstrip('#').isdigit() and len(q.lstrip('#')) <= 9 else Q(pk__in=[]))
        ).order_by('-created_at')[:5]
        grupos.append(('Pedidos', 'bi-bag-check', [
            (f'#{o.numero_pedido} · ${o.total_amount:,.0f}'.replace(',', '.'),
             f'{o.customer_email} · {timezone.localtime(o.created_at):%d-%m-%Y}',
             reverse('panel:order_detail', args=[o.pk])) for o in pedidos]))
        grupos.append(('Productos', 'bi-box-seam', [
            (p.name, f'${p.price:,.0f}'.replace(',', '.'), reverse('panel:product_edit', args=[p.pk]))
            for p in Product.objects.filter(name__icontains=q)[:4]]))
        grupos.append(('Cursos', 'bi-mortarboard', [
            (c.title, f'{c.lessons.count()} pasos', reverse('panel:course_edit', args=[c.pk]))
            for c in Course.objects.filter(title__icontains=q)[:4]]))
        grupos.append(('Cupones', 'bi-ticket-perforated', [
            (c.code, '', reverse('panel:coupon_edit', args=[c.pk]))
            for c in Coupon.objects.filter(code__icontains=q)[:3]]))
        grupos = [g for g in grupos if g[2]]
    return render(request, 'panel/partials/buscar_resultados.html', {'q': q, 'grupos': grupos})


@staff_required
def mensajes(request):
    """Lo que llegó por el formulario de contacto: los del sitio nuevo y los de
    la página anterior. Abrir uno lo marca como leído."""
    from catalog.models import MensajeContacto
    filtro = request.GET.get('ver', '')
    reales = MensajeContacto.objects.filter(es_spam=False)
    items = MensajeContacto.objects.filter(es_spam=True) if filtro == 'spam' else reales
    if filtro == 'sin_leer':
        items = items.filter(leido=False)
    q = request.GET.get('q', '').strip()
    if q:
        items = busqueda.filtrar(items, q, campos=('nombre', 'email', 'mensaje', 'motivo'), telefonos=('telefono',))
    return render(request, 'panel/mensajes.html', {
        'items': items[:300], 'filtro': filtro, 'q': q,
        'sin_leer': reales.filter(leido=False).count(),
        'total': reales.count(),
        'spam': MensajeContacto.objects.filter(es_spam=True).count(),
        'section': 'mensajes',
    })


@staff_required
@require_POST
def mensaje_leido(request, pk):
    from catalog.models import MensajeContacto
    MensajeContacto.objects.filter(pk=pk).update(leido=request.POST.get('valor', '1') == '1')
    return HttpResponse(status=204)


@staff_required
def pedidos_wordpress(request):
    """Los pedidos de la página anterior, todos juntos (en la ficha de cada
    familia se ven solo los suyos). Solo para consultar."""
    from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
    from lms.models import HistorialWordPress as H
    base = H.objects.filter(tipo__in=(H.COMPRA, H.RENOVACION, H.RESUSCRIPCION))
    q = request.GET.get('q', '').strip()
    ver = request.GET.get('ver', '')
    if q:
        base = base.filter(Q(email__icontains=q) | Q(detalle__icontains=q) | Q(wp_id__icontains=q.lstrip('#')))
    conteos = {
        'todos': base.count(),
        'pagados': base.filter(pagado=True).count(),
        'fallidos': base.filter(estado='Falló el pago').count(),
        'renovaciones': base.filter(tipo=H.RENOVACION).count(),
    }
    items = base
    if ver == 'pagados':
        items = items.filter(pagado=True)
    elif ver == 'fallidos':
        items = items.filter(estado='Falló el pago')
    elif ver == 'renovaciones':
        items = items.filter(tipo=H.RENOVACION)
    total = sum(base.filter(pagado=True).values_list('monto', flat=True))
    paginador = Paginator(items.order_by('-fecha'), 50)
    try:
        pagina = paginador.page(int(request.GET.get('page', 1)))
    except (ValueError, EmptyPage, PageNotAnInteger):
        pagina = paginador.page(1)
    fichas = dict(Membership.objects.annotate(_c=Lower('user__email'))
                  .filter(_c__in={r.email for r in pagina}).values_list('_c', 'pk'))
    for r in pagina:
        r.ficha = fichas.get(r.email)
        r.notas_legibles = [(_fecha_iso(f), t) for f, t in (r.notas or []) if t]
    return render(request, 'panel/pedidos_wordpress.html', {
        'pagina': pagina, 'conteos': conteos, 'total': total, 'q': q, 'ver': ver,
        'section': 'pedidos-wp',
    })
