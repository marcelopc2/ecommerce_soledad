"""Sección «Kits» del panel de gestión: códigos (lotes, stickers, planilla) y
los manuales que ve el cliente."""
import csv

from django.contrib import messages
from django.db.models import Count, F, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from panel.views import staff_required

from . import importar
from . import servicios as s
from .forms import CorreoForm, LoteCuponesForm, LoteForm, ManualForm
from .models import CodigoKit, LoteKit, ManualKit

ETIQUETAS_POR_HOJA = 20


def _cifras(codigos):
    return codigos.aggregate(
        total=Count('id'),
        activados=Count('id', filter=Q(desactivado=False) & ~Q(email='')),
        sin_usar=Count('id', filter=Q(desactivado=False, email='')),
        desactivados=Count('id', filter=Q(desactivado=True)),
        con_lote=Count('id', filter=Q(desactivado=True, desactivado_con_lote=True)),
    )


# --------------------------------------------------------------------------
# Códigos
# --------------------------------------------------------------------------

@staff_required
def lotes(request):
    lista = LoteKit.objects.annotate(
        total=Count('codigos'),
        activados=Count('codigos', filter=Q(codigos__desactivado=False) & ~Q(codigos__email='')),
        encendidos=Count('codigos', filter=Q(codigos__desactivado=False)),
    )
    return render(request, 'kits/panel/lotes.html', {
        'lotes': lista, 'cifras': _cifras(CodigoKit.objects.all()),
        'manuales_visibles': ManualKit.objects.filter(activo=True).exclude(pdf='').count(),
        'url_kit': s.url_base(request), 'section': 'kits-codigos'})


@staff_required
def lote_nuevo(request):
    form = LoteForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        lote = s.generar_lote(form.cleaned_data['nombre'], form.cleaned_data['cantidad'], request.user)
        messages.success(request, f'Listo: se crearon {lote.codigos.count()} códigos. Ahora imprime los stickers.')
        return redirect('panel:kit_lote', pk=lote.pk)
    return render(request, 'kits/panel/lote_nuevo.html', {'form': form, 'section': 'kits-codigos'})


@staff_required
def lote(request, pk):
    lote = get_object_or_404(LoteKit, pk=pk)
    codigos = lote.codigos.all()
    cifras = _cifras(codigos)
    estado = request.GET.get('estado', '')
    q = (request.GET.get('q') or '').strip()
    if estado == 'activados':
        codigos = codigos.filter(desactivado=False).exclude(email='')
    elif estado == 'sin_usar':
        codigos = codigos.filter(desactivado=False, email='')
    elif estado == 'desactivados':
        codigos = codigos.filter(desactivado=True)
    if q:
        limpio = ''.join(ch for ch in q.upper() if ch.isalnum())
        codigos = codigos.filter(Q(email__icontains=q) | Q(codigo__icontains=limpio or q))
    return render(request, 'kits/panel/lote.html', {
        'lote': lote, 'codigos': codigos, 'cifras': cifras, 'estado': estado, 'q': q,
        'url_kit': s.url_base(request),
        'hojas': -(-cifras['total'] // ETIQUETAS_POR_HOJA), 'section': 'kits-codigos'})


@staff_required
def lote_stickers(request, pk):
    """Hoja para imprimir: carta, 20 etiquetas de 5 x 5 cm. Se imprime desde el
    navegador (o «Guardar como PDF»). ?todos=1 incluye los ya usados."""
    lote = get_object_or_404(LoteKit, pk=pk)
    codigos = lote.codigos.all()
    if request.GET.get('todos') != '1':
        codigos = codigos.filter(desactivado=False, email='')
    base = s.url_base(request)
    etiquetas = [{'c': c, 'qr': s.qr_svg(f'{base}/{c.codigo}')} for c in codigos]
    hojas = [etiquetas[i:i + ETIQUETAS_POR_HOJA] for i in range(0, len(etiquetas), ETIQUETAS_POR_HOJA)]
    return render(request, 'kits/panel/stickers.html', {
        'lote': lote, 'hojas': hojas, 'total': len(etiquetas), 'web': base.split('://', 1)[-1]})


@staff_required
def lote_planilla(request, pk):
    lote = get_object_or_404(LoteKit, pk=pk)
    respuesta = HttpResponse(content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = f'attachment; filename="codigos-kit-{lote.pk}.csv"'
    respuesta.write('﻿')   # para que Excel lea bien los tildes
    w = csv.writer(respuesta, delimiter=';')
    w.writerow(['Código', 'Link', 'Estado', 'Correo', 'Activado', 'Última visita', 'Manuales abiertos'])
    base = s.url_base(request)
    nombres = {CodigoKit.SIN_USAR: 'Sin usar', CodigoKit.ACTIVADO: 'Activado', CodigoKit.DESACTIVADO: 'Desactivado'}
    fecha = lambda d: timezone.localtime(d).strftime('%d-%m-%Y %H:%M') if d else ''
    for c in lote.codigos.all():
        w.writerow([c.formateado, f'{base}/{c.codigo}', nombres[c.estado], c.email,
                    fecha(c.activado_en), fecha(c.ultima_visita), c.descargas])
    return respuesta


@staff_required
@require_POST
def lote_accion(request, pk):
    """Apagar o volver a prender todos los códigos de un lote de una vez."""
    lote = get_object_or_404(LoteKit, pk=pk)
    accion = request.POST.get('accion')
    if accion == 'desactivar':
        n = lote.codigos.filter(desactivado=False).update(
            desactivado=True, desactivado_con_lote=True, version=F('version') + 1)
        messages.success(request, f'Se desactivaron {n} código{"s" if n != 1 else ""} del lote. '
                                  'Nadie puede entrar con ellos hasta que lo reactives.')
    elif accion == 'reactivar':
        n = lote.codigos.filter(desactivado=True, desactivado_con_lote=True).update(
            desactivado=False, desactivado_con_lote=False)
        messages.success(request, f'Volvieron a funcionar {n} código{"s" if n != 1 else ""}. '
                                  'Los que desactivaste uno por uno siguen desactivados.')
    return redirect('panel:kit_lote', pk=lote.pk)


@staff_required
def codigo_qr(request, pk):
    """El QR de un código, como imagen. ?descargar=1 lo baja como archivo."""
    c = get_object_or_404(CodigoKit, pk=pk)
    respuesta = HttpResponse(s.qr_archivo_svg(s.url_del_codigo(c, request)), content_type='image/svg+xml')
    if request.GET.get('descargar') == '1':
        respuesta['Content-Disposition'] = f'attachment; filename="QR-{c.formateado}.svg"'
    respuesta['Cache-Control'] = 'private, max-age=3600'
    return respuesta


@staff_required
@require_POST
def codigo_accion(request, pk):
    c = get_object_or_404(CodigoKit, pk=pk)
    accion = request.POST.get('accion')
    if accion == 'desactivar':
        c.desactivado, c.desactivado_con_lote, c.version = True, False, c.version + 1
        c.save(update_fields=['desactivado', 'desactivado_con_lote', 'version'])
        messages.success(request, f'{c.formateado} quedó desactivado: ya no sirve para entrar.')
    elif accion == 'reactivar':
        c.desactivado = c.desactivado_con_lote = False
        c.save(update_fields=['desactivado', 'desactivado_con_lote'])
        messages.success(request, f'{c.formateado} volvió a funcionar.')
    elif accion == 'correo':
        form = CorreoForm(request.POST)
        if form.is_valid():
            c.email, c.version = form.cleaned_data['email'].strip().lower(), c.version + 1
            c.activado_en = c.activado_en or timezone.now()
            c.save(update_fields=['email', 'version', 'activado_en'])
            messages.success(request, f'{c.formateado} ahora es de {c.email}. Puede entrar pidiendo el link con ese correo.')
        else:
            messages.error(request, 'Ese correo no es válido.')
    elif accion == 'liberar':
        c.email, c.activado_en, c.version = '', None, c.version + 1
        c.save(update_fields=['email', 'activado_en', 'version'])
        messages.success(request, f'{c.formateado} quedó sin usar: el próximo que lo escanee lo activa.')
    volver = reverse('panel:kit_lote', args=[c.lote_id])
    if request.POST.get('q') or request.POST.get('estado'):
        volver += f"?q={request.POST.get('q', '')}&estado={request.POST.get('estado', '')}"
    return redirect(volver)


# --------------------------------------------------------------------------
# Clientes (quienes activaron un kit)
# --------------------------------------------------------------------------

def _clientes(request):
    lista = (CodigoKit.objects.exclude(email='').select_related('lote')
             .order_by('-activado_en'))
    q = (request.GET.get('q') or '').strip()
    if q:
        limpio = ''.join(ch for ch in q.upper() if ch.isalnum())
        lista = lista.filter(Q(email__icontains=q) | Q(codigo__icontains=limpio or q))
    if request.GET.get('novedades') == '1':
        lista = lista.filter(acepta_novedades=True)
    return lista, q


@staff_required
def clientes(request):
    lista, q = _clientes(request)
    todos = CodigoKit.objects.exclude(email='')
    return render(request, 'kits/panel/clientes.html', {
        'clientes': lista, 'q': q, 'solo_novedades': request.GET.get('novedades') == '1',
        'total': todos.count(), 'con_novedades': todos.filter(acepta_novedades=True, desactivado=False).count(),
        'section': 'kits-clientes'})


@staff_required
def clientes_planilla(request):
    lista, _ = _clientes(request)
    respuesta = HttpResponse(content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = 'attachment; filename="clientes-kit.csv"'
    respuesta.write('\ufeff')
    w = csv.writer(respuesta, delimiter=';')
    w.writerow(['Correo', 'Código', 'Lote', 'Activado', 'Acepta novedades', 'Aceptó el', 'Última visita', 'Manuales abiertos', 'Desactivado'])
    fecha = lambda d: timezone.localtime(d).strftime('%d-%m-%Y %H:%M') if d else ''
    for c in lista:
        w.writerow([c.email, c.formateado, c.lote.nombre, fecha(c.activado_en), 'Sí' if c.acepta_novedades else 'No',
                    fecha(c.novedades_aceptadas_en), fecha(c.ultima_visita), c.descargas, 'Sí' if c.desactivado else ''])
    return respuesta


# --------------------------------------------------------------------------
# Manuales
# --------------------------------------------------------------------------

@staff_required
def manuales(request):
    return render(request, 'kits/panel/manuales.html', {
        'manuales': ManualKit.objects.all(),
        'pendientes': len(importar.pendientes_del_aula()),
        'section': 'kits-manuales'})


@staff_required
@require_POST
def manuales_traer(request):
    traidos, problemas = importar.traer_del_aula()
    if traidos:
        messages.success(request, f'Se copiaron {traidos} manuales del Aula. Revisa que estén bien.')
    if problemas:
        messages.error(request, f'No se encontró el PDF de: {", ".join(problemas)}.')
    if not traidos and not problemas:
        messages.info(request, 'No había manuales nuevos para traer.')
    return redirect('panel:kit_manuales')


@staff_required
def manual_form(request, pk=None):
    manual = get_object_or_404(ManualKit, pk=pk) if pk else None
    form = ManualForm(request.POST or None, request.FILES or None, instance=manual)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Manual guardado.')
        return redirect('panel:kit_manuales')
    return render(request, 'kits/panel/manual_form.html', {
        'form': form, 'manual': manual, 'section': 'kits-manuales'})


@staff_required
@require_POST
def manual_eliminar(request, pk):
    manual = get_object_or_404(ManualKit, pk=pk)
    nombre = str(manual)
    manual.delete()
    messages.success(request, f'Se borró «{nombre}».')
    return redirect('panel:kit_manuales')


@staff_required
@xframe_options_sameorigin
def manual_pdf(request, pk):
    manual = get_object_or_404(ManualKit, pk=pk)
    if not manual.pdf:
        raise Http404
    return FileResponse(manual.pdf.open('rb'), content_type='application/pdf')


# --------------------------------------------------------------------------
# Cupones del convenio
# --------------------------------------------------------------------------

def _web():
    """La dirección de la tienda (React), no la del panel: en local son
    servidores distintos; en producción es el mismo dominio."""
    from django.conf import settings
    return settings.FRONTEND_URL.rstrip('/')


def _cupones_con_uso(qs):
    """Cada cupón con su compra pagada (si la hay), en pocas consultas."""
    from payments.models import Order
    cupones = list(qs)
    pagadas = {}
    veces = {}
    for o in (Order.objects.filter(coupon__in=cupones, status='PAID')
              .order_by('created_at')):
        pagadas.setdefault(o.coupon_id, o)
        veces[o.coupon_id] = veces.get(o.coupon_id, 0) + 1
    for c in cupones:
        c.compra = pagadas.get(c.pk)
        # Dos pagos con el mismo cupón (dos pestañas a la vez): ya se cobró,
        # no se puede deshacer solo; se avisa para revisarlo a mano.
        c.veces = veces.get(c.pk, 0)
    return cupones


def _cifras_cupones(qs):
    return qs.aggregate(
        total=Count('id', distinct=True),
        usados=Count('id', filter=Q(orders__status='PAID'), distinct=True),
        apagados=Count('id', filter=Q(is_active=False), distinct=True),
    )


@staff_required
def cupones(request):
    from catalog.models import Product
    from payments.models import Coupon, LoteCupones
    lista = LoteCupones.objects.select_related('producto', 'creado_por').annotate(
        total=Count('cupones', distinct=True),
        usados=Count('cupones', filter=Q(cupones__orders__status='PAID'), distinct=True),
    )
    productos = Product.objects.filter(solo_convenio=True).order_by('name')
    return render(request, 'kits/panel/cupones.html', {
        'lotes': lista, 'cifras': _cifras_cupones(Coupon.objects.filter(lote__isnull=False)),
        'productos': productos, 'web': _web(),
        'section': 'kits-cupones'})


@staff_required
def cupones_nuevo(request):
    form = LoteCuponesForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        lote = s.generar_cupones(d['nombre'], d['cantidad'], d['producto'], request.user)
        messages.success(request, f'Listo: se crearon {lote.cupones.count()} cupones. '
                                  'Descarga la planilla para enviársela al convenio.')
        return redirect('panel:kit_cupones_lote', pk=lote.pk)
    return render(request, 'kits/panel/cupones_nuevo.html', {
        'form': form, 'sin_producto': not form.fields['producto'].queryset.exists(),
        'section': 'kits-cupones'})


@staff_required
def cupones_lote(request, pk):
    from payments.models import LoteCupones
    lote = get_object_or_404(LoteCupones.objects.select_related('producto'), pk=pk)
    qs = lote.cupones.order_by('id')
    cifras = _cifras_cupones(lote.cupones.all())
    estado = request.GET.get('estado', '')
    q = (request.GET.get('q') or '').strip()
    if estado == 'usados':
        qs = qs.filter(orders__status='PAID').distinct()
    elif estado == 'sin_usar':
        qs = qs.filter(is_active=True).exclude(orders__status='PAID')
    elif estado == 'apagados':
        qs = qs.filter(is_active=False)
    if q:
        qs = qs.filter(Q(code__icontains=q.replace(' ', '')) |
                       Q(orders__customer_email__icontains=q, orders__status='PAID')).distinct()
    return render(request, 'kits/panel/cupones_lote.html', {
        'lote': lote, 'cupones': _cupones_con_uso(qs), 'cifras': cifras, 'estado': estado, 'q': q,
        'link': f'{_web()}/convenio/{lote.producto.slug}',
        'section': 'kits-cupones'})


@staff_required
def cupones_planilla(request, pk):
    from payments.models import LoteCupones
    lote = get_object_or_404(LoteCupones.objects.select_related('producto'), pk=pk)
    respuesta = HttpResponse(content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = f'attachment; filename="cupones-convenio-{lote.pk}.csv"'
    respuesta.write('﻿')   # para que Excel lea bien los tildes
    w = csv.writer(respuesta, delimiter=';')
    # ?convenio=1: solo código y link, para mandársela al convenio sin datos
    # de los clientes.
    solo_codigos = request.GET.get('convenio') == '1'
    link = f'{_web()}/convenio/{lote.producto.slug}'
    fecha = lambda d: timezone.localtime(d).strftime('%d-%m-%Y %H:%M') if d else ''
    if solo_codigos:
        w.writerow(['Cupón', 'Dónde se usa'])
        for c in lote.cupones.filter(is_active=True).order_by('id'):
            w.writerow([c.code, link])
        return respuesta
    w.writerow(['Cupón', 'Estado', 'Correo de la compra', 'N.º de pedido', 'Pagado el'])
    for c in _cupones_con_uso(lote.cupones.order_by('id')):
        estado = 'Usado' if c.compra else ('Desactivado' if not c.is_active or not lote.activo else 'Sin usar')
        w.writerow([c.code, estado, c.compra.customer_email if c.compra else '',
                    (c.compra.numero or '') if c.compra else '', fecha(c.compra.created_at) if c.compra else ''])
    return respuesta


@staff_required
@require_POST
def cupones_accion(request, pk):
    from payments.models import LoteCupones
    lote = get_object_or_404(LoteCupones, pk=pk)
    accion = request.POST.get('accion')
    if accion in ('desactivar', 'reactivar'):
        lote.activo = accion == 'reactivar'
        lote.save(update_fields=['activo'])
        if lote.activo:
            messages.success(request, 'El lote volvió a funcionar. Los cupones que desactivaste uno por uno siguen apagados.')
        else:
            messages.success(request, 'Lote desactivado: ninguno de sus cupones sirve para comprar hasta que lo reactives. '
                                      'Quienes ya compraron no pierden nada.')
    return redirect('panel:kit_cupones_lote', pk=lote.pk)


@staff_required
@require_POST
def cupon_accion(request, pk):
    from payments.models import Coupon
    c = get_object_or_404(Coupon, pk=pk, lote__isnull=False)
    if request.POST.get('accion') == 'desactivar':
        c.is_active = False
        messages.success(request, f'{c.code} quedó desactivado: ya no sirve para comprar.')
    elif request.POST.get('accion') == 'reactivar':
        c.is_active = True
        messages.success(request, f'{c.code} volvió a funcionar.')
    c.save(update_fields=['is_active'])
    volver = reverse('panel:kit_cupones_lote', args=[c.lote_id])
    if request.POST.get('q') or request.POST.get('estado'):
        volver += f"?q={request.POST.get('q', '')}&estado={request.POST.get('estado', '')}"
    return redirect(volver)
