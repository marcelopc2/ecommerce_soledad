"""Portada → Ventana promocional: la ventana que sale al abrir la página con
una promoción de temporada (ver catalog.models.VentanaPromo)."""
import re

from django import forms
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from catalog.models import VentanaPromo
from catalog.plantillas_promo import PLANTILLAS
from comunicaciones import html_correo

from .forms import BootstrapFormMixin
from .views import staff_required

COLOR = re.compile(r'^#[0-9a-fA-F]{6}$')
SAL_VISTA = 'ventana-promo-vista'

#: Los interruptores de «Qué se muestra» del editor (ver promo_form.html).
BLOQUES = [
    ('etiqueta', 'Etiqueta'), ('oferta', 'Oferta en grande'),
    ('texto', 'Texto'), ('contador', 'Cuenta regresiva'), ('cupon', 'Cupón para copiar'),
    ('boton', 'Botón de compra'), ('no', 'Botón «No, gracias»'), ('condiciones', 'Letra chica'),
]
#: Los stickers de emoji para elegir con un clic.
EMOJIS = ('🎄 🎅 🤶 🦌 ⛄ ❄️ 🎁 🔔 ⭐ ✨ 🌟 🎆 🎇 🥂 🍾 🎉 🎊 🎈 🎒 📚 ✏️ 🖍️ 📐 🧠 🐣 🐰 🥚 🌷 🌸 '
          '🇨🇱 🪁 🥟 🍷 🎃 👻 🦇 🕷️ 🍬 ⚡ 🔥 💥 💯 🏷️ 💸 🛒 ❤️ 💜 💛 🧱 🚀 🤖 ⚙️ 🔧 🏆 😍 🥳').split()
#: Cuántos stickers caben (sobre el panel de color).
MAX_STICKERS = 20
#: Combinaciones de colores para elegir con un clic (color 1, color 2, nombre).
PALETAS = [
    ('#590599', '#2f0053', 'Ingenio Blocks'), ('#b91c1c', '#14532d', 'Navidad'),
    ('#312e81', '#0b0a26', 'Año Nuevo'), ('#1d4ed8', '#0c2461', 'Vuelta a clases'),
    ('#7c3aed', '#4c1d95', 'Semana Santa'), ('#0369a1', '#082f49', 'Invierno'),
    ('#1d4ed8', '#b91c1c', 'Fiestas Patrias'), ('#ea580c', '#1c1917', 'Halloween'),
    ('#111827', '#590599', 'Cyber'), ('#db2777', '#831843', 'Rosado'),
    ('#059669', '#064e3b', 'Verde'), ('#f59e0b', '#b45309', 'Amarillo'),
]


class VentanaPromoForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = VentanaPromo
        fields = ['nombre', 'plantilla', 'etiqueta', 'oferta', 'titulo', 'contenido_html', 'imagen',
                  'cupon', 'mostrar_contador', 'condiciones', 'texto_no',
                  'imagen_x', 'imagen_y', 'imagen_escala', 'stickers',
                  'fondo_tipo', 'fondo_puntos', 'fondo_marco', 'fondo_imagen', 'mostrar_imagen',
                  'boton_texto', 'boton_url', 'color_fondo', 'color_fondo2',
                  'activa', 'desde', 'hasta', 'frecuencia']
        # Los textos se escriben sobre la ventana misma (editor visual en
        # promo_form.html); estos campos ocultos solo los llevan al servidor.
        widgets = {
            'plantilla': forms.HiddenInput(),
            'contenido_html': forms.HiddenInput(),
            'etiqueta': forms.HiddenInput(), 'oferta': forms.HiddenInput(), 'titulo': forms.HiddenInput(),
            'condiciones': forms.HiddenInput(), 'boton_texto': forms.HiddenInput(),
            'cupon': forms.HiddenInput(), 'texto_no': forms.HiddenInput(),
            # El acomodo se arrastra y el tipo de fondo se elige con botones.
            'imagen_x': forms.HiddenInput(), 'imagen_y': forms.HiddenInput(), 'imagen_escala': forms.HiddenInput(),
            'stickers': forms.HiddenInput(), 'fondo_tipo': forms.HiddenInput(),
            'color_fondo': forms.TextInput(attrs={'type': 'color'}),
            'color_fondo2': forms.TextInput(attrs={'type': 'color'}),
            'desde': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'hasta': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
        }
        labels = {'color_fondo': 'Color principal', 'color_fondo2': 'Segundo color (degradado)'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre in ('color_fondo', 'color_fondo2'):
            self.fields[nombre].widget.attrs['class'] = 'form-control form-control-color'
        self.fields['desde'].input_formats = ['%Y-%m-%dT%H:%M']
        for nombre in list(self.LIMITES) + ['fondo_tipo', 'stickers']:
            self.fields[nombre].required = False   # si no llegan, quedan como venían
        self.fields['hasta'].input_formats = ['%Y-%m-%dT%H:%M']

    # Que nada quede fuera de la ventana aunque llegue un número raro.
    LIMITES = {'imagen_x': (-60, 60, 0), 'imagen_y': (-60, 60, 0), 'imagen_escala': (0.3, 2.5, 1)}

    def _limitar(self, nombre):
        bajo, alto, defecto = self.LIMITES[nombre]
        v = self.cleaned_data.get(nombre)
        return defecto if v is None else max(bajo, min(alto, v))

    def clean_imagen_x(self): return self._limitar('imagen_x')
    def clean_imagen_y(self): return self._limitar('imagen_y')
    def clean_imagen_escala(self): return self._limitar('imagen_escala')

    def clean_stickers(self):
        """Solo lo que el sitio sabe dibujar, y dentro del panel. Los textos se
        muestran como texto (React los escapa): no pueden traer HTML."""
        crudo = self.cleaned_data.get('stickers')
        if not isinstance(crudo, list):
            return []
        limpios = []
        for s in crudo[:MAX_STICKERS]:
            if not isinstance(s, dict) or s.get('tipo') not in ('emoji', 'texto'):
                continue
            valor = str(s.get('valor') or '').strip()[:8 if s['tipo'] == 'emoji' else 30]
            if not valor:
                continue

            def numero(clave, bajo, alto, defecto):
                try:
                    return round(max(bajo, min(alto, float(s.get(clave, defecto)))), 1)
                except (TypeError, ValueError):
                    return defecto
            limpios.append({'tipo': s['tipo'], 'valor': valor,
                            'x': numero('x', 0, 100, 50), 'y': numero('y', 0, 100, 50),
                            'tam': numero('tam', 3, 40, 10), 'giro': numero('giro', -180, 180, 0)})
        return limpios

    def clean_fondo_tipo(self):
        tipo = self.cleaned_data.get('fondo_tipo')
        return tipo if tipo in dict(VentanaPromo.TIPOS_FONDO) else VentanaPromo.DIAGONAL

    def clean_contenido_html(self):
        # La misma limpieza que los correos masivos: solo formato.
        return html_correo.limpiar(self.cleaned_data.get('contenido_html', ''))

    def clean_cupon(self):
        # Prometer un cupón que no funciona al pagar es lo peor que puede pasar.
        from payments.models import Coupon
        codigo = (self.cleaned_data.get('cupon') or '').strip().upper()
        if codigo and not Coupon.objects.filter(code=codigo).exists():
            raise forms.ValidationError(
                f'El cupón «{codigo}» no existe. Créalo primero en Tienda → Cupones, o deja este campo vacío.')
        return codigo

    def clean_boton_url(self):
        url = (self.cleaned_data.get('boton_url') or '').strip()
        if url and not (url.startswith('/') or url.startswith('https://') or url.startswith('http://')):
            raise forms.ValidationError('Pon una dirección que empiece con / (dentro del sitio) o con https://')
        return url

    def clean(self):
        datos = super().clean()
        for nombre in ('color_fondo', 'color_fondo2'):
            if datos.get(nombre) and not COLOR.match(datos[nombre]):
                self.add_error(nombre, 'Color inválido.')
        if bool(datos.get('boton_texto')) != bool(datos.get('boton_url')):
            self.add_error('boton_url', 'Para el botón llena las dos cosas: el texto y el enlace.')
        if datos.get('desde') and datos.get('hasta') and datos['hasta'] <= datos['desde']:
            self.add_error('hasta', 'Tiene que ser después de «Desde».')
        if datos.get('fondo_tipo') == VentanaPromo.IMAGEN and not datos.get('fondo_imagen'):
            self.add_error('fondo_imagen', 'Elegiste «Imagen propia» de fondo: sube la imagen, o elige otro tipo de fondo.')
        if datos.get('mostrar_contador') and not datos.get('hasta'):
            self.add_error('hasta', 'Para la cuenta regresiva pon la fecha «Hasta»: es hasta cuándo cuenta.')
        return datos


@staff_required
def lista(request):
    return render(request, 'panel/promos.html', {
        'ventanas': VentanaPromo.objects.all(),
        'la_que_se_ve': VentanaPromo.la_que_se_ve(),
        'section': 'cfg-promos',
    })


@staff_required
def formulario(request, pk=None):
    ventana = get_object_or_404(VentanaPromo, pk=pk) if pk else None
    form = VentanaPromoForm(request.POST or None, request.FILES or None, instance=ventana)
    if request.method == 'POST' and form.is_valid():
        v = form.save()
        if v.estado == 'visible':
            messages.success(request, f'«{v.nombre}» quedó guardada y ya se ve en la portada.')
        elif v.estado == 'programada':
            messages.success(request, f'«{v.nombre}» quedó guardada: empieza a salir el '
                                      f'{timezone.localtime(v.desde):%d-%m-%Y a las %H:%M}.')
        else:
            messages.success(request, f'«{v.nombre}» quedó guardada. Está apagada: no se ve en la portada.')
        return redirect('panel:promo_edit', pk=v.pk)
    return render(request, 'panel/promo_form.html', {
        'form': form, 'ventana': ventana, 'plantillas': PLANTILLAS, 'section': 'cfg-promos',
        'url_vista': url_vista(ventana) if ventana else '',
        'bloques': BLOQUES, 'paletas': PALETAS, 'emojis': EMOJIS, 'tipos_fondo': VentanaPromo.TIPOS_FONDO,
        'max_stickers': MAX_STICKERS,
    })


def url_vista(ventana):
    """La portada de verdad mostrando ESTA ventana aunque esté apagada, para
    revisarla antes de prenderla. El permiso va firmado y dura 2 horas (ver
    catalog.views.VentanaPromoView): no se puede adivinar ni reusar después."""
    from django.conf import settings
    from django.core import signing
    token = signing.dumps(ventana.pk, salt=SAL_VISTA)
    return f"{settings.FRONTEND_URL.rstrip('/')}/?vista_promo={token}"


@staff_required
@require_POST
def prender_apagar(request, pk):
    v = get_object_or_404(VentanaPromo, pk=pk)
    v.activa = not v.activa
    v.save()
    if v.activa:
        messages.success(request, f'«{v.nombre}» prendida.' + (
            ' Ya se ve en la portada.' if v.estado == 'visible' else
            ' Todavía no sale: revisa sus fechas.') + ' Si había otra prendida, se apagó.')
    else:
        messages.success(request, f'«{v.nombre}» apagada: ya no sale en la portada.')
    return redirect('panel:promos')


@staff_required
@require_POST
def eliminar(request, pk):
    v = get_object_or_404(VentanaPromo, pk=pk)
    nombre = v.nombre
    v.delete()
    messages.success(request, f'Se borró «{nombre}».')
    return redirect('panel:promos')
