import logging
from django.conf import settings
from core.emails import enviar_email
from rest_framework import viewsets, status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from .models import (
    Category, Product, FAQ, Testimonial, LandingVideo, LandingStep,
    SeccionClub, SeccionConcurso, GanadorConcurso, youtube_thumbnail,
)
from .serializers import (
    CategorySerializer, ProductSerializer, FAQSerializer, TestimonialSerializer,
    ContactSerializer, LandingVideoSerializer, LandingStepSerializer,
    SeccionClubSerializer, SeccionConcursoSerializer, GanadorConcursoSerializer,
)

log = logging.getLogger(__name__)

class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    lookup_field = 'slug'

class ProductViewSet(viewsets.ReadOnlyModelViewSet):
    """
    API endpoint that allows products to be viewed.
    Solo listamos los productos activos (is_active=True).
    """
    serializer_class = ProductSerializer
    lookup_field = 'slug'

    def get_queryset(self):
        # Filtramos para que el frontend solo reciba productos habilitados.
        # category es ForeignKey → select_related (un JOIN); images es reversa
        # → prefetch_related. Tenerlos juntos en prefetch gastaba una consulta
        # extra por cada listado.
        qs = (Product.objects.filter(is_active=True)
              .select_related('category')
              .prefetch_related('images'))
        # Los del convenio no salen en la lista (portada, tienda): solo se
        # abren por su link directo, /convenio/<slug>.
        if self.action == 'list':
            qs = qs.filter(solo_convenio=False)
        return qs

class FAQViewSet(viewsets.ReadOnlyModelViewSet):
    """Preguntas frecuentes activas, en el orden que fijó el panel."""
    serializer_class = FAQSerializer

    def get_queryset(self):
        return FAQ.objects.filter(is_active=True)

class TestimonialViewSet(viewsets.ReadOnlyModelViewSet):
    """Testimonios activos, en el orden que fijó el panel."""
    serializer_class = TestimonialSerializer

    def get_queryset(self):
        return Testimonial.objects.filter(is_active=True)

class LandingVideoViewSet(viewsets.ReadOnlyModelViewSet):
    """Videos activos de "Sobre el Mundo Ingenio Blocks", en el orden del panel."""
    serializer_class = LandingVideoSerializer

    def get_queryset(self):
        return LandingVideo.objects.filter(is_active=True)


class LandingStepViewSet(viewsets.ReadOnlyModelViewSet):
    """Pasos activos de "Cómo funciona", en el orden del panel."""
    serializer_class = LandingStepSerializer

    def get_queryset(self):
        return LandingStep.objects.filter(is_active=True)


class ConcursoView(APIView):
    """Estado y contenido de la franja del concurso. Va en un solo endpoint
    (y no en dos) porque la landing necesita saber el estado ANTES de decidir
    qué pedir: así se resuelve con una sola llamada."""
    permission_classes = [AllowAny]

    def get(self, request):
        seccion = SeccionConcurso.obtener()
        datos = SeccionConcursoSerializer(seccion, context={'request': request}).data
        # Los ganadores solo se envían si de verdad se van a mostrar: no tiene
        # sentido publicar nombres de menores mientras la sección está oculta
        # o en convocatoria.
        if seccion.estado == SeccionConcurso.GANADORES:
            ganadores = GanadorConcurso.objects.filter(is_active=True)
            datos['ganadores'] = GanadorConcursoSerializer(
                ganadores, many=True, context={'request': request},
            ).data
        else:
            datos['ganadores'] = []
        return Response(datos)


class TextosPortadaView(APIView):
    """Los textos fijos de la portada, con lo que se cambió en el panel."""
    permission_classes = [AllowAny]

    def get(self, request):
        from .textos_portada import portada_para_el_sitio
        return Response(portada_para_el_sitio(request))


class ClubView(APIView):
    """La sección "Club Ingenio Blocks". Oculta, solo dice eso: la portada no
    la dibuja y no hace falta mandar los textos."""
    permission_classes = [AllowAny]

    def get(self, request):
        club = SeccionClub.obtener()
        if not club.visible:
            return Response({'visible': False})
        return Response(SeccionClubSerializer(club, context={'request': request}).data)


class ContactView(APIView):
    """Formulario de contacto de la landing: envía el mensaje por correo a
    settings.CONTACT_EMAIL en vez de depender de mailto: (que requiere un
    cliente de correo configurado en el navegador del visitante)."""
    permission_classes = [AllowAny]
    throttle_scope = 'contact'  # anti spam de correos

    def post(self, request):
        from .antispam import motivo_de_spam
        spam = motivo_de_spam(request.data)
        serializer = ContactSerializer(data=request.data)
        if not serializer.is_valid():
            # Al robot se le responde como si hubiera funcionado: un error le
            # enseña qué cambiar para pasar el filtro.
            if spam:
                return Response({'ok': True})
            serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        nombre_completo = f"{data['nombre']} {data.get('apellido', '')}".strip()

        # Primero se guarda: así el mensaje queda en el panel (Correos →
        # Mensajes recibidos) aunque el correo de aviso no salga.
        from .models import MensajeContacto
        MensajeContacto.objects.create(
            nombre=nombre_completo[:200], email=data['email'], telefono=(data.get('telefono') or '')[:40],
            mensaje=data.get('comentarios') or '', pagina=(request.META.get('HTTP_REFERER') or '')[:300],
            es_spam=bool(spam), motivo_spam=spam[:80],
        )
        if spam:
            log.info('Mensaje de contacto marcado como spam (%s): %s', spam, data['email'])
            return Response({'ok': True})
        from core.alertas import avisar
        avisar(
            f"💬 Mensaje nuevo de {nombre_completo}\n{data['email']}"
            f"{' · ' + data['telefono'] if data.get('telefono') else ''}\n\n"
            f"{(data.get('comentarios') or '(sin texto)')[:1500]}\n\n"
            f"Responder desde el panel: {settings.FRONTEND_URL}/gestion/mensajes/"
        )

        try:
            # fail_silently=False acá a propósito: a diferencia de los correos
            # post-compra, si este no sale el mensaje se pierde sin que nadie
            # se entere, así que el visitante tiene que saberlo para reintentar.
            enviar_email(
                'contacto_interno',
                asunto=f'Contacto desde la web · {nombre_completo}',
                destinatarios=[settings.CONTACT_EMAIL],
                contexto={
                    'nombre': nombre_completo,
                    'email': data['email'],
                    'telefono': data.get('telefono'),
                    'comentarios': data.get('comentarios'),
                },
                reply_to=[data['email']],   # responder le llega a quien escribió
                fail_silently=False,
            )
        except Exception:
            # Un mensaje de contacto perdido es un cliente perdido: queda en el
            # log con el correo de quien escribió para poder responderle igual.
            # Ya quedó guardado en el panel: para quien escribió, llegó.
            log.exception('No salió el aviso por correo del mensaje de contacto de %s '
                          '(quedó guardado en el panel)', data['email'])
        return Response({'ok': True})


class VitrinaModelosView(APIView):
    """Los modelos que se muestran en la portada, sacados del Aula.

    Salen directo de `lms.Course` y no de una lista aparte para marketing: así
    la clienta carga el modelo una sola vez -cuando lo sube al Aula, que es
    trabajo que igual tiene que hacer- y la portada se actualiza sola. Antes
    existía una vitrina con su propia lista y nunca se llegó a cargar: quedó
    vacía porque era trabajo duplicado.

    Se mandan TODOS de una vez y no una página: son ~44 registros de dos campos
    cada uno, y el carrusel los baraja en el navegador. Barajarlos acá haría que
    cualquier caché intermedia congelara un orden y dejaran de salir distintos
    en cada recarga, que es justamente la gracia.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        from lms.models import Course

        # Sin trailer no entra: la galería existe para VER los modelos, y una
        # tarjeta que no reproduce nada es un botón que no lleva a ninguna
        # parte. Cuando se suba el video y se le asigne, aparece sola.
        cursos = (
            Course.objects.filter(is_active=True, mostrar_en_portada=True)
            .exclude(trailer_url='')
            .order_by('order', 'id')
            .prefetch_related('lessons')
        )
        datos = []
        for c in cursos:
            # Se prefiere la miniatura del trailer sobre la portada del curso:
            # la portada suele ser la lámina de marca (el nombre sobre fondo de
            # colores), y en una galería de 40 todas se ven casi iguales. El
            # fotograma del video muestra el modelo armado, que es lo que el
            # visitante quiere ver. La portada queda de respaldo para un link
            # que no sea de YouTube, donde no hay miniatura que sacar.
            portada = youtube_thumbnail(c.trailer_url) or c.portada_url
            # Sin foto la tarjeta sería un rectángulo gris con un nombre: en una
            # sección que existe para mostrar cómo se ven los modelos, eso resta
            # en vez de sumar.
            if not portada:
                continue
            datos.append({
                'id': c.id,
                'titulo': c.title,
                'imagen': request.build_absolute_uri(portada),
                # El trailer es material de marketing, grabado para mostrarse.
                # NO se envían los videos de las lecciones: esos son el paso a
                # paso que recibe quien paga.
                'trailer': c.trailer_url,
            })
        return Response(datos)


class VentanaPromoView(APIView):
    """La ventana promocional que sale al abrir la portada, o {} si no hay.

    `version` cambia con cada edición: el sitio la usa para volver a mostrarla a
    quien ya la había cerrado, si se cambió algo."""
    permission_classes = [AllowAny]

    def get(self, request):
        from django.core import signing
        from .models import VentanaPromo
        v, vista = None, False
        # ?vista=<firma>: el botón «Ver en la portada» del panel, para revisar una
        # ventana apagada. La firma la da el panel y vence a las 2 horas.
        if request.GET.get('vista'):
            try:
                pk = signing.loads(request.GET['vista'], salt='ventana-promo-vista', max_age=2 * 3600)
                v, vista = VentanaPromo.objects.filter(pk=pk).first(), True
            except signing.BadSignature:
                pass
        if v is None and not vista:
            v = VentanaPromo.la_que_se_ve()
        if not v:
            return Response({})
        return Response({
            'id': v.pk, 'version': v.version, 'frecuencia': v.frecuencia, 'vista': vista,
            'etiqueta': v.etiqueta, 'oferta': v.oferta, 'titulo': v.titulo, 'stickers': v.stickers,
            'html': v.contenido_html, 'cupon': v.cupon, 'condiciones': v.condiciones,
            'termina': v.hasta.isoformat() if (v.mostrar_contador and v.hasta) else None,
            'imagen': request.build_absolute_uri(v.imagen.url) if v.imagen else '',
            'boton_texto': v.boton_texto, 'boton_url': v.boton_url,
            'texto_no': v.texto_no,
            'imagen_x': v.imagen_x, 'imagen_y': v.imagen_y, 'imagen_escala': v.imagen_escala,
            'fondo_tipo': v.fondo_tipo, 'fondo_puntos': v.fondo_puntos, 'fondo_marco': v.fondo_marco,
            'fondo_imagen': request.build_absolute_uri(v.fondo_imagen.url) if v.fondo_imagen else '',
            'mostrar_imagen': v.mostrar_imagen,
            'color_fondo': v.color_fondo, 'color_fondo2': v.color_fondo2, 'color_acento': v.color_acento,
        })
