"""Páginas públicas del kit (lo que ve el cliente al escanear el QR)."""
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models import F
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import servicios as s
from .models import CodigoKit, ManualKit, normalizar_codigo

# Cuántas veces por hora y por IP. Un código tiene 29^8 combinaciones: con 30
# intentos por hora, adivinar uno al azar tomaría millones de años.
INTENTOS_CODIGO = 30
PEDIDOS_DE_LINK_POR_CORREO = 4
PEDIDOS_DE_LINK_POR_IP = 15
# Entrar con el folleto + el correo (sin link). Por código: alguien con un QR
# ajeno no puede ponerse a probar correos; por IP: ni recorrer códigos.
ENTRADAS_POR_CODIGO = 6
ENTRADAS_POR_IP = 20
NO_COINCIDE = 'Ese correo no es el que se usó para activar este kit. Revísalo.'


def _entrar_con_correo(request, c, correo):
    """El folleto es la llave: quien tiene el código y sabe el correo con que
    se activó, entra al tiro en cualquier aparato, sin esperar un link.

    Devuelve la respuesta que lo deja entrar, o el texto del error."""
    ip = s.ip_de(request)
    if (s.demasiados(f'entrar-ip:{ip}', ENTRADAS_POR_IP)
            or s.demasiados(f'entrar-codigo:{c.pk}', ENTRADAS_POR_CODIGO)):
        return None, 'Hubo demasiados intentos con este código. Espera una hora o pide el link a tu correo.'
    if c.desactivado:
        return None, 'Este código está desactivado. Escríbenos a contacto@ingenioblocks.com y lo revisamos.'
    if not c.email:
        return None, 'Este código todavía no está activado. Elige «Es mi primera vez» para activarlo.'
    if correo != c.email:
        return None, NO_COINCIDE
    return s.dar_acceso(redirect('kits:biblioteca'), c), ''


def _pagina(request, plantilla, ctx=None, status=200):
    respuesta = render(request, f'kits/{plantilla}.html', ctx or {}, status=status)
    # Nadie debería guardar ni indexar estas páginas.
    respuesta['Cache-Control'] = 'private, no-store'
    respuesta['X-Robots-Tag'] = 'noindex, nofollow'
    return respuesta


def inicio(request):
    """kit.../ sin código: si este celular ya entró, directo a los manuales.
    Si no, UN solo camino para todos: escribir el código del folleto, y la
    página del código decide si es primera vez (activar) o ya es suyo (entrar
    con el correo). Antes había dos pestañas que pedían lo mismo y la persona
    tenía que adivinar en cuál estaba. El link al correo queda para quien
    perdió el folleto."""
    if s.acceso_de(request):
        return redirect('kits:biblioteca')

    ctx = {'codigo': '', 'error': '', 'correo_link': '', 'error_link': '', 'enviado': False}
    if request.method == 'POST' and request.POST.get('codigo') is not None:
        codigo = normalizar_codigo(request.POST.get('codigo'))
        if len(codigo) == 8:
            return redirect('kits:codigo', codigo=codigo)
        ctx['codigo'] = request.POST.get('codigo', '').strip()[:12]
        ctx['error'] = 'El código tiene 8 letras y números, como K7P4-XM2Q.'
    elif request.method == 'POST':                             # perdió el folleto: link al correo
        correo = (request.POST.get('email') or '').strip().lower()
        ctx['correo_link'] = correo
        try:
            validate_email(correo)
        except ValidationError:
            ctx['error_link'] = 'Revisa el correo: parece que le falta algo.'
        else:
            ip = s.ip_de(request)
            if (s.demasiados(f'link-ip:{ip}', PEDIDOS_DE_LINK_POR_IP)
                    or s.demasiados(f'link-correo:{correo}', PEDIDOS_DE_LINK_POR_CORREO)):
                ctx['error_link'] = 'Ya pediste varios links. Espera un rato y revisa tu correo (también en Spam).'
            else:
                codigo = (CodigoKit.objects.filter(email=correo, desactivado=False)
                          .order_by('-activado_en').first())
                if codigo:
                    s.mandar_enlace(codigo, request)
                # Se responde lo mismo exista o no: así nadie puede averiguar
                # qué correos tienen un kit.
                ctx['enviado'] = True
    return _pagina(request, 'inicio', ctx)


def codigo(request, codigo):
    """Lo que abre el QR del folleto."""
    texto = normalizar_codigo(codigo)
    if texto != codigo:                                        # minúsculas, guion: a la forma limpia
        if len(texto) == 8:
            return redirect('kits:codigo', codigo=texto)
        raise Http404

    ip = s.ip_de(request)
    c = CodigoKit.objects.filter(codigo=texto).first()
    if not c:
        if s.demasiados(f'codigo-malo:{ip}', INTENTOS_CODIGO):
            return _pagina(request, 'aviso', {'titulo': 'Demasiados intentos',
                           'texto': 'Probaste muchos códigos que no existen. Espera una hora y vuelve a intentarlo.'}, 429)
        return _pagina(request, 'aviso', {
            'titulo': 'Este código no existe',
            'texto': 'Revisa que esté bien escrito: son 8 letras y números, como K7P4-XM2Q.',
            'volver': True}, 404)

    if c.desactivado:
        return _pagina(request, 'aviso', {
            'titulo': 'Este código está desactivado',
            'texto': 'Si compraste un kit y te aparece esto, escríbenos y lo revisamos.',
            'contacto': True})

    acceso = s.acceso_de(request)
    if c.email and acceso and acceso.pk == c.pk:
        return redirect('kits:biblioteca')

    if c.email:                                                # ya es de alguien
        ctx = {'c': c, 'enviado': False, 'correo': '', 'error': ''}
        if request.method == 'POST' and request.POST.get('accion') == 'entrar':
            ctx['correo'] = (request.POST.get('email') or '').strip().lower()
            respuesta, ctx['error'] = _entrar_con_correo(request, c, ctx['correo'])
            if respuesta:
                return respuesta
        elif request.method == 'POST' and request.POST.get('accion') == 'enlace':
            if not (s.demasiados(f'link-ip:{ip}', PEDIDOS_DE_LINK_POR_IP)
                    or s.demasiados(f'link-correo:{c.email}', PEDIDOS_DE_LINK_POR_CORREO)):
                s.mandar_enlace(c, request)
            ctx['enviado'] = True
        return _pagina(request, 'ya_activado', ctx)

    # Sin usar: se activa con el correo.
    # La casilla de novedades viene marcada; si la persona la desmarca, se respeta.
    ctx = {'c': c, 'correo': '', 'error': '', 'novedades': True}
    if request.method == 'POST':
        correo = (request.POST.get('email') or '').strip().lower()
        ctx['correo'] = correo
        ctx['novedades'] = request.POST.get('novedades') == '1'
        try:
            validate_email(correo)
        except ValidationError:
            ctx['error'] = 'Revisa el correo: parece que le falta algo.'
        else:
            if request.POST.get('email2', '').strip().lower() != correo:
                ctx['error'] = 'Los dos correos no son iguales. Revísalos: con este correo vuelves a entrar.'
            else:
                try:
                    c = s.activar(c, correo, request.POST.get('novedades') == '1')
                except s.YaActivado:
                    return redirect('kits:codigo', codigo=c.codigo)
                s.mandar_bienvenida(c, request)
                return s.dar_acceso(redirect(reverse('kits:biblioteca') + '?nuevo=1'), c)
    return _pagina(request, 'activar', ctx)


def biblioteca(request):
    acceso = s.acceso_de(request)
    if not acceso:
        return redirect('kits:inicio')
    s.anotar_visita(acceso)
    manuales = ManualKit.objects.filter(activo=True).exclude(pdf='')
    return _pagina(request, 'biblioteca', {
        'acceso': acceso, 'manuales': manuales, 'nuevo': request.GET.get('nuevo') == '1'})


def ver(request, pk):
    """Abre el PDF en el navegador. Desde ahí la persona lo puede guardar o
    imprimir con los botones del visor."""
    acceso = s.acceso_de(request)
    if not acceso:
        return redirect('kits:inicio')
    manual = ManualKit.objects.filter(pk=pk, activo=True).exclude(pdf='').first()
    if not manual:
        raise Http404
    try:
        archivo = manual.pdf.open('rb')
    except FileNotFoundError:
        raise Http404
    CodigoKit.objects.filter(pk=acceso.pk).update(descargas=F('descargas') + 1)
    respuesta = FileResponse(archivo, as_attachment=False, filename=manual.nombre_archivo(),
                             content_type='application/pdf')
    respuesta['Cache-Control'] = 'private, no-store'
    respuesta['X-Robots-Tag'] = 'noindex'
    return respuesta


def entrar(request, token):
    """El link del correo. Al abrirlo NO se usa todavía: algunos correos
    (Outlook, antivirus) abren los links solos para revisarlos y lo gastarían.
    Se usa al apretar el botón, o solo por JavaScript, que esos revisores no corren."""
    if request.method == 'POST':
        c = s.usar_enlace(token)
        if c:
            s.anotar_visita(c)
            return s.dar_acceso(redirect('kits:biblioteca'), c)
    elif s.enlace_vigente(token):
        return _pagina(request, 'entrar', {})
    return _pagina(request, 'aviso', {
        'titulo': 'Este link ya no sirve',
        'texto': f'Los links duran {int(s.VIGENCIA_ENLACE.total_seconds() // 60)} minutos y se usan una sola vez. Pide uno nuevo con tu correo.',
        'volver': True})


@require_POST
def salir(request):
    return s.quitar_acceso(redirect('kits:inicio'))
