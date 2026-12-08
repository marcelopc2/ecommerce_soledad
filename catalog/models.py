import re

from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils import timezone

class Category(models.Model):
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True, null=True)

    class Meta:
        verbose_name_plural = "Categories"

    def __str__(self):
        return self.name

class Product(models.Model):
    category = models.ForeignKey(Category, related_name='products', on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField(max_length=200)
    slug = models.SlugField(unique=True)
    description = models.TextField()
    price = models.DecimalField(max_digits=10, decimal_places=0, help_text="Precio en pesos chilenos (CLP)")
    stock = models.IntegerField(default=0, help_text="Inventario disponible (0 si es ilimitado/digital y no requiere tracking de stock)")
    is_digital = models.BooleanField(default=False, help_text="¿Es un pack de modelos digital? (No requiere envío)")
    is_active = models.BooleanField(default=True)

    #: La empresa es de servicios educativos y sus ventas van EXENTAS de IVA. Por
    #: eso el valor por omisión es True: hoy todo lo que se vende acá es exento.
    #: Queda como campo y no como constante porque la exención depende de QUÉ se
    #: vende, no de la empresa: si mañana aparece un producto afecto, se desmarca
    #: acá sin tocar código. El despacho es aparte y SIEMPRE va afecto: es un
    #: servicio del courier, no de la empresa (ver invoicing/services.py).
    exento_iva = models.BooleanField(
        default=True,
        verbose_name='Exento de IVA',
        help_text='La boleta lo muestra como "producto o servicio exento o no '
                  'afecto" y no le suma IVA. Desmárcalo solo si este producto '
                  'sí paga IVA.',
    )

    # --- Oferta ---
    is_on_sale = models.BooleanField(default=False, help_text="Mostrar el producto en oferta (ribbon rojo)")
    sale_price = models.DecimalField(
        max_digits=10, decimal_places=0, null=True, blank=True,
        help_text="Precio de oferta en CLP (se cobra este si el producto está en oferta)",
    )

    # --- Próximamente ---
    is_coming_soon = models.BooleanField(
        default=False, help_text="Marcar como 'Próximamente': se muestra pero no se puede comprar aún",
    )

    # --- Compra solo para alumnos ---
    # Las cuentas del LMS SOLO se crean al pagar una compra (ver
    # lms.services.grant_access_for_order), así que exigir sesión iniciada
    # equivale a exigir que la persona ya haya comprado antes -normalmente el
    # kit inicial con las piezas físicas-. Se valida en el servidor, en
    # payments.orders.build_order_from_request: el candado del frontend solo
    # es para la UX y se salta con un POST directo.
    requires_login = models.BooleanField(
        default=False,
        help_text="Solo se puede comprar con la sesión iniciada (para packs de modelos "
                  "o planes que requieren haber comprado antes el kit con las piezas)",
    )

    # --- Suscripción ---
    # Con esto prendido el producto se paga con Transbank Oneclick: el cliente
    # inscribe su tarjeta una vez y se le vuelve a cobrar solo cada
    # `access_months` meses, sumándole esos meses de acceso en cada cobro.
    es_suscripcion = models.BooleanField(
        default=False,
        help_text="Se cobra automáticamente cada 'Meses de acceso' meses con la tarjeta del cliente",
    )

    # --- Cupones ---
    # Apagado, el producto se cobra siempre a precio completo: un cupón en el
    # carrito rebaja solo los demás productos. Sirve para lo que ya va con
    # descuento o no deja margen para regalar un porcentaje encima.
    acepta_cupones = models.BooleanField(
        default=True,
        help_text="Si se apaga, los cupones no le descuentan nada a este producto",
    )

    # --- Convenios (La Araucana) ---
    # Escondido de la tienda: solo se llega por su link y solo se compra con
    # un cupón único del convenio (ver payments.coupons). En vez del Aula da
    # acceso a los manuales de «Kits promoción» (ver kits.servicios.acceso_por_compra).
    solo_convenio = models.BooleanField(
        'Solo convenio', default=False,
        help_text='No sale en la tienda; se compra por su link y solo con un cupón del convenio. '
                  'Da acceso a los manuales de Kits promoción, no al Aula.',
    )

    # --- Presentación en la landing (sección Nuestros Kits) ---
    show_on_landing = models.BooleanField(
        default=False, help_text="Mostrar este producto en la sección de kits de la portada (máximo 4)",
    )
    landing_order = models.PositiveIntegerField(
        default=0, help_text="Orden en la portada. Los 3 primeros van en tarjetas; el 4º va en la tarjeta ancha de abajo",
    )
    landing_badge = models.CharField(
        max_length=40, blank=True, default='', help_text="Etiqueta de la tarjeta, ej: 'pago único' o 'pago mensual'",
    )
    price_note = models.CharField(
        max_length=40, blank=True, default='', help_text="Nota junto al precio, ej: '/ pago único'",
    )
    #: Lo que dice el botón de compra de la tarjeta. Vacío = "comprar <nombre>".
    texto_boton = models.CharField(
        max_length=40, blank=True, default='',
        help_text="Texto del botón de compra. Vacío: 'comprar' + el nombre del producto.",
    )
    features = models.TextField(
        blank=True, default='', help_text="Beneficios de la tarjeta, uno por línea",
    )
    highlight = models.BooleanField(
        default=False, help_text="Destacar esta tarjeta con el estilo morado",
    )

    # --- LMS: qué acceso otorga comprar este producto ---
    courses = models.ManyToManyField(
        'lms.Course', related_name='products', blank=True,
        help_text="Cursos sueltos a los que da acceso (heredado). Lo normal es "
                  "usar las categorías: los cursos nuevos de esa categoría "
                  "llegan solos, sin tener que volver acá.",
    )
    # La vía normal para decir qué contenido incluye un producto. Se prefiere a
    # `courses` porque no hay que volver a tocar el producto cada vez que se
    # agrega un modelo nuevo: basta etiquetarlo con la categoría.
    categories = models.ManyToManyField(
        'lms.CourseCategory', related_name='products', blank=True,
        verbose_name='Categorías que incluye',
        help_text="Todo lo que esté en estas categorías queda incluido, ahora y "
                  "cuando se agreguen modelos nuevos.",
    )
    access_months = models.PositiveIntegerField(
        default=12, help_text="Meses de acceso al LMS incluidos al comprar este producto",
    )
    
    # Dimensiones para Shipit (Envíos)
    weight_kg = models.DecimalField(max_digits=5, decimal_places=2, default=1.00, help_text="Peso en KG")
    width_cm = models.DecimalField(max_digits=5, decimal_places=2, default=30.00, help_text="Ancho en CM")
    height_cm = models.DecimalField(max_digits=5, decimal_places=2, default=20.00, help_text="Alto en CM")
    length_cm = models.DecimalField(max_digits=5, decimal_places=2, default=30.00, help_text="Largo en CM")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def effective_price(self):
        """Precio que se cobra: el de oferta si está en oferta y definido, si no el normal."""
        if self.is_on_sale and self.sale_price is not None:
            return self.sale_price
        return self.price

    @property
    def features_list(self):
        """Beneficios como lista (una línea = un ítem)."""
        return [line.strip() for line in self.features.splitlines() if line.strip()]

    def __str__(self):
        return self.name

class ProductImage(models.Model):
    product = models.ForeignKey(Product, related_name='images', on_delete=models.CASCADE)
    image_url = models.URLField(max_length=500, blank=True, null=True, help_text="URL de la imagen (hasta que configuremos AWS S3)")
    is_main = models.BooleanField(default=False, help_text="¿Es la imagen principal?")

    def __str__(self):
        return f"Image for {self.product.name}"


# Set original de preguntas frecuentes (las que ya estaban fijas en la landing).
# Vive acá, no solo en la migración de datos, para que el botón "restaurar por
# defecto" del panel pueda recrearlas en cualquier momento sin tocar la BD a mano.
DEFAULT_FAQS = [
    {
        'question': '¿Qué es Ingenio Blocks?',
        'answer': 'Ingenio Blocks es una plataforma educativa que combina la entretención con el aprendizaje práctico. Con nuestro kit educativo STEM que contiene más de 400 piezas (bloques) + motor y batería y acceso a nuestra plataforma, los niños desde los 6 años pueden acceder a más de 100 modelos motorizados —uno nuevo cada semana— con instrucciones paso a paso.',
    },
    {
        'question': '¿Qué aprenden los niños con Ingenio Blocks?',
        'answer': 'A través de la construcción de modelos motorizados, los niños aprenden principios esenciales de matemáticas, física y mecánica, mientras cultivan su creatividad, pensamiento crítico y capacidad para resolver problemas.',
    },
    {
        'question': '¿Qué edad deben tener los participantes?',
        'answer': 'Nuestra plataforma está diseñada para niños y niñas desde los 6 años. El formato amigable les permite avanzar a su propio ritmo.',
    },
    {
        'question': '¿Cómo funcionan los programas?',
        'answer': 'Al adquirir tu kit, obtienes acceso a nuestra Aula Virtual, donde cada semana se libera un nuevo modelo motorizado con instrucciones paso a paso. Cada modelo plantea un nuevo desafío, aumentando gradualmente en dificultad.',
    },
    {
        'question': '¿Qué tipo de metodología de aprendizaje usa Ingenio Blocks?',
        'answer': 'Usamos metodologías de aprendizaje en espiral: cada proyecto está diseñado para explorar, crear, aprender y avanzar, fortaleciendo habilidades cognitivas, motoras y sociales.',
    },
    {
        'question': '¿Es necesario tener conocimientos previos en robótica o programación?',
        'answer': 'No, no se requiere ningún conocimiento previo. Las instrucciones paso a paso permiten que cualquier niño comience a construir desde el primer día.',
    },
]


class FAQManager(models.Manager):
    def restore_defaults(self):
        """Borra TODAS las preguntas actuales (incluidas las agregadas/editadas
        a mano) y recrea el set original de DEFAULT_FAQS. Acción destructiva a
        propósito: es el botón "restaurar por defecto" del panel."""
        self.all().delete()
        self.bulk_create([
            FAQ(question=f['question'], answer=f['answer'], order=i)
            for i, f in enumerate(DEFAULT_FAQS, start=1)
        ])


class FAQ(models.Model):
    """Pregunta frecuente de la landing (sección "Preguntas Frecuentes").
    Editable desde el panel; DEFAULT_FAQS es el set con el que arranca el
    sitio y al que se puede volver con FAQ.objects.restore_defaults()."""
    question = models.CharField(max_length=300)
    answer = models.TextField()
    order = models.PositiveIntegerField(default=0, help_text="Posición en la lista. Se asigna solo al crear.")
    is_active = models.BooleanField(default=True, help_text="Se muestra en la landing")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = FAQManager()

    class Meta:
        ordering = ['order', 'id']
        verbose_name = 'Pregunta frecuente'
        verbose_name_plural = 'Preguntas frecuentes'

    def __str__(self):
        return self.question


# Set original de testimonios (antes eran 4 tarjetas idénticas hardcodeadas
# en la landing). Vive acá, no solo en la migración de datos, para que el
# botón "restaurar por defecto" del panel pueda recrearlos en cualquier
# momento sin tocar la BD a mano.
DEFAULT_TESTIMONIALS = [
    {
        'name': 'Mario Gomez',
        'location': 'Santiago, Chile',
        'quote': 'Queríamos una actividad educativa y con diversión garantizada. Con este plan mensual encontramos la mezcla ideal de teoría y armado práctico.',
        'rating': 5,
    },
    {
        'name': 'Francisca Rojas',
        'location': 'Viña del Mar, Chile',
        'quote': 'Mi hija espera el modelo de cada semana con muchas ganas. Ha aprendido a seguir instrucciones y a resolver problemas sola, algo que antes le costaba.',
        'rating': 5,
    },
    {
        'name': 'Diego Herrera',
        'location': 'Concepción, Chile',
        'quote': 'Excelente forma de alejar a los niños de las pantallas sin perder la parte entretenida. El armado en equipo se volvió un momento familiar.',
        'rating': 5,
    },
    {
        'name': 'Camila Soto',
        'location': 'Antofagasta, Chile',
        'quote': 'Los materiales son de buena calidad y las instrucciones son muy claras. Mi hijo de 8 años arma los modelos casi sin ayuda.',
        'rating': 5,
    },
]


class TestimonialManager(models.Manager):
    def restore_defaults(self):
        """Borra TODOS los testimonios actuales (incluidos los agregados/editados
        a mano) y recrea el set original de DEFAULT_TESTIMONIALS. Acción
        destructiva a propósito: es el botón "restaurar por defecto" del panel."""
        self.all().delete()
        self.bulk_create([
            Testimonial(
                name=t['name'], location=t['location'], quote=t['quote'],
                rating=t['rating'], order=i,
            )
            for i, t in enumerate(DEFAULT_TESTIMONIALS, start=1)
        ])


class Testimonial(models.Model):
    """Testimonio de la landing (sección "Testimonios"). Editable desde el
    panel; DEFAULT_TESTIMONIALS es el set con el que arranca el sitio y al
    que se puede volver con Testimonial.objects.restore_defaults()."""
    name = models.CharField(max_length=120)
    location = models.CharField(max_length=120)
    quote = models.TextField()
    rating = models.PositiveSmallIntegerField(default=5, help_text="Estrellas, de 1 a 5")
    order = models.PositiveIntegerField(default=0, help_text="Posición en la lista. Se asigna solo al crear.")
    is_active = models.BooleanField(default=True, help_text="Se muestra en la landing")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TestimonialManager()

    class Meta:
        ordering = ['order', 'id']
        verbose_name = 'Testimonio'
        verbose_name_plural = 'Testimonios'

    def __str__(self):
        return f'{self.name} ({self.location})'


# YouTube entrega el link en varios formatos según de dónde se copie (barra de
# direcciones, botón "Compartir", "Insertar", Shorts...). Se acepta cualquiera
# y se extrae el ID de 11 caracteres, así la clienta pega lo que tenga a mano.
YOUTUBE_ID_PATTERNS = [
    r'(?:youtube\.com/watch\?(?:.*&)?v=)([\w-]{11})',   # youtube.com/watch?v=ID
    r'(?:youtu\.be/)([\w-]{11})',                        # youtu.be/ID
    r'(?:youtube\.com/embed/)([\w-]{11})',               # youtube.com/embed/ID
    r'(?:youtube\.com/shorts/)([\w-]{11})',              # youtube.com/shorts/ID
    r'^([\w-]{11})$',                                    # solo el ID pelado
]


def extract_youtube_id(value):
    """Devuelve el ID de 11 caracteres del video, o '' si no se reconoce."""
    value = (value or '').strip()
    for patron in YOUTUBE_ID_PATTERNS:
        match = re.search(patron, value)
        if match:
            return match.group(1)
    return ''


def youtube_thumbnail(value):
    """Miniatura que YouTube publica para un video, o '' si no se reconoce el link.

    Sirve de portada cuando no se subió una propia: es preferible mostrar el
    fotograma del video que un hueco gris, y ahorra tener que preparar una
    imagen por cada uno.

    Se usa `hqdefault` y no `maxresdefault` porque esta última no existe para
    todos los videos (solo si se subieron en alta resolución) y devuelve un 404
    que se vería como imagen rota. `hqdefault` la genera YouTube siempre.
    """
    vid = extract_youtube_id(value)
    return f'https://img.youtube.com/vi/{vid}/hqdefault.jpg' if vid else ''


class LandingVideoManager(models.Manager):
    def restore_defaults(self):
        """Vuelve a los 3 videos originales de la sección "Sobre el Mundo Ingenio
        Blocks". Ojo: NO recrea las portadas (son archivos subidos), solo los
        textos y links; hay que volver a subir las imágenes. Por eso el panel
        avisa de esto en el modal de confirmación."""
        self.all().delete()
        self.bulk_create([
            LandingVideo(
                title=v['title'], description=v['description'],
                youtube_url=v['youtube_url'], order=i,
            )
            for i, v in enumerate(DEFAULT_LANDING_VIDEOS, start=1)
        ])


class LandingVideo(models.Model):
    """Video de la sección "Sobre el Mundo Ingenio Blocks" de la portada.
    La clienta administra el link de YouTube, la portada y el texto desde
    /gestion/configuracion/ sin tocar código."""
    title = models.CharField(max_length=120, verbose_name='Título')
    description = models.TextField(verbose_name='Descripción')
    youtube_url = models.CharField(
        max_length=300,
        help_text="Pega el link de YouTube tal cual (youtube.com/watch?v=…, youtu.be/… o el ID)",
    )
    cover = models.FileField(
        upload_to='landing_videos/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])],
        # 16:9 y mínimo 800×450 no son un tope arbitrario: es 2 veces el tamaño
        # real en que se ve en la portada (medido: 183×105 px), para que se
        # vea nítida en pantallas de alta densidad. Se recorta al centro, así
        # que no hace falta que la foto original venga exactamente en esa
        # proporción — object-fit:cover absorbe la diferencia.
        help_text="JPG, PNG o WEBP. Horizontal 16:9, mínimo 800×450 px.",
    )
    order = models.PositiveIntegerField(default=0, help_text="Posición en la lista. Se asigna solo al crear.")
    is_active = models.BooleanField(default=True, help_text="Se muestra en la landing")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = LandingVideoManager()

    class Meta:
        ordering = ['order', 'id']
        verbose_name = 'Video de la portada'
        verbose_name_plural = 'Videos de la portada'

    @property
    def youtube_id(self):
        return extract_youtube_id(self.youtube_url)

    @property
    def portada_url(self):
        """Portada a mostrar: la subida si existe, si no la miniatura de YouTube.

        Así subir una imagen propia pasa a ser opcional: con pegar el link del
        video ya se ve algo, y quien quiera una portada distinta la sube y esa
        manda.
        """
        if self.cover:
            return self.cover.url
        return youtube_thumbnail(self.youtube_url)

    def __str__(self):
        return self.title


class LandingStepManager(models.Manager):
    def restore_defaults(self):
        """Vuelve a los 3 pasos originales de "Cómo funciona". Ojo: NO recrea
        las fotos (son archivos subidos), solo textos, color e ícono; hay que
        volver a subir las imágenes. El modal del panel lo avisa."""
        self.all().delete()
        self.bulk_create([
            LandingStep(
                title=p['title'], description=p['description'],
                color=p['color'], icon=p['icon'], order=i,
            )
            for i, p in enumerate(DEFAULT_LANDING_STEPS, start=1)
        ])


class LandingStep(models.Model):
    """Paso de la sección "Cómo funciona" de la portada. El número (01, 02, 03)
    NO se edita: sale del orden, así nunca queda una numeración saltada."""

    # El color pinta el marco de la foto y el círculo del ícono; se elige de la
    # paleta de la marca en vez de dejar un campo libre, para que no entre un
    # color que rompa el diseño.
    COLOR_CHOICES = [
        ('#6a3093', 'Morado'),
        ('#00a63e', 'Verde'),
        ('#ff6101', 'Naranjo'),
        ('#8200db', 'Morado brillante'),
        ('#ffcb00', 'Amarillo'),
    ]
    # Los íconos son SVG dibujados en el frontend (no imágenes), así que acá
    # solo se guarda cuál usar.
    ICON_CHOICES = [
        ('kit', 'Carrito de compras'),
        ('aula', 'Pantalla / Aula virtual'),
        ('juega', 'Mando de videojuego'),
    ]

    title = models.CharField(max_length=140, verbose_name='Título')
    description = models.TextField(verbose_name='Descripción')
    photo = models.FileField(
        upload_to='landing_steps/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])],
        # Igual que el video: 800×495 px es 2x el tamaño real en pantalla
        # (medido: 325×201 px), para que se vea nítida en retina. Se recorta
        # al centro (aspect-ratio 420/260 ≈ 1.6:1), así que no hace falta que
        # la foto original venga en esa proporción exacta.
        help_text="JPG, PNG o WEBP. Horizontal, proporción 1.6:1 aprox., mínimo 800×495 px.",
    )
    color = models.CharField(max_length=7, choices=COLOR_CHOICES, default='#6a3093')
    icon = models.CharField(max_length=10, choices=ICON_CHOICES, default='kit')
    order = models.PositiveIntegerField(default=0, help_text="Posición en la lista. Se asigna solo al crear.")
    is_active = models.BooleanField(default=True, help_text="Se muestra en la landing")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = LandingStepManager()

    class Meta:
        ordering = ['order', 'id']
        verbose_name = 'Paso de "Cómo funciona"'
        verbose_name_plural = 'Pasos de "Cómo funciona"'

    def __str__(self):
        return self.title


DEFAULT_LANDING_STEPS = [
    {
        'title': 'Adquiere tu Kit Ingenio Blocks',
        'description': 'Recibe en casa tu set de bloques físicos de alta calidad y prepárate para abrir la puerta a un mundo de creatividad tangible para tu hijo.',
        'color': '#6a3093', 'icon': 'kit', 'photo_asset': 'paso1.png',
    },
    {
        'title': 'Ingresa a nuestra Aula Virtual',
        'description': 'Desbloquea tu acceso exclusivo a la plataforma interactiva. Encuentra cientos de guías visuales paso a paso, retos divertidos y proyectos nuevos que se actualizan constantemente.',
        'color': '#00a63e', 'icon': 'aula', 'photo_asset': 'paso2.png',
    },
    {
        'title': 'Juega y disfruta',
        'description': 'Observa cómo tu pequeño da vida a sus propias ideas. Aprende jugando de forma autónoma, fomenta su concentración y desarrolla habilidades clave mientras se divierte.',
        'color': '#ff6101', 'icon': 'juega', 'photo_asset': 'paso3.png',
    },
]


# Set original de la sección (los que estaban fijos en Landing.jsx). Los IDs de
# YouTube son PLACEHOLDER hasta que la clienta cargue los videos reales.
DEFAULT_LANDING_VIDEOS = [
    {
        'title': 'Taladro y Herramientas',
        'description': 'Aprende cómo un motor convierte la energía eléctrica en movimiento que permite hacer girar una broca de taladro.',
        'youtube_url': 'dQw4w9WgXcQ',
        'cover_asset': 'video-taladro.png',
    },
    {
        'title': 'Caleidoscopio',
        'description': '¡Explora el maravilloso mundo de la óptica y la creatividad, donde cada giro revela una nueva y deslumbrante combinación de colores y formas!',
        'youtube_url': 'dQw4w9WgXcQ',
        'cover_asset': 'video-caleidoscopio.png',
    },
    {
        'title': 'Centrífuga de Ropa',
        'description': 'Descubre cómo este ingenioso mecanismo transforma la tarea de lavar en un proceso rápido y eficiente.',
        'youtube_url': 'dQw4w9WgXcQ',
        'cover_asset': 'video-centrifuga.png',
    },
]


class TextosPortada(models.Model):
    """Los textos fijos de la portada que la clienta cambió desde el panel.

    Solo guarda los cambiados (clave -> texto); lo que no está acá sale con el
    texto original. Ver catalog/textos_portada.py. Fila única.
    """
    textos = models.JSONField(default=dict, blank=True)

    # --- Imágenes y temporada (Halloween, Navidad...) ---
    # Vacías = las del diseño original, que vienen dentro del sitio.
    hero_imagen = models.FileField(
        upload_to='portada/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])],
        verbose_name='Foto de la portada principal',
        help_text='Ideal: PNG o WebP con fondo transparente, como la original, de unos 1200 px de ancho.')
    quienes_imagen = models.FileField(
        upload_to='portada/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])],
        verbose_name='Foto de Quiénes somos',
        help_text='Ideal: PNG o WebP con fondo transparente, como la original.')

    NORMAL = 'normal'
    #: Los adornos de cada tema se dibujan en el sitio (frontend/src/temas.js).
    TEMAS = [
        (NORMAL, 'Normal (sin temporada)'),
        ('ano_nuevo', 'Año Nuevo'),
        ('verano', 'Vacaciones de verano'),
        ('san_valentin', 'San Valentín'),
        ('vuelta_clases', 'Vuelta a clases'),
        ('pascua', 'Pascua de Resurrección'),
        ('dia_madre', 'Día de la Madre'),
        ('dia_padre', 'Día del Padre'),
        ('invierno', 'Vacaciones de invierno'),
        ('dia_nino', 'Día del Niño'),
        ('fiestas_patrias', 'Fiestas Patrias'),
        ('halloween', 'Halloween'),
        ('navidad', 'Navidad'),
    ]
    tema = models.CharField(max_length=20, choices=TEMAS, default=NORMAL, verbose_name='Temporada')
    tema_desde = models.DateField(null=True, blank=True, verbose_name='Desde')
    tema_hasta = models.DateField(null=True, blank=True, verbose_name='Hasta',
                                  help_text='Pasada esta fecha la portada vuelve sola a la normal.')

    actualizado = models.DateTimeField(auto_now=True)
    actualizado_por = models.CharField(max_length=254, blank=True)

    class Meta:
        verbose_name = 'Textos de la portada'
        verbose_name_plural = 'Textos de la portada'

    def tema_vigente(self, hoy=None):
        """El tema que se ve HOY: fuera de sus fechas, la portada es la normal."""
        from django.utils import timezone
        hoy = hoy or timezone.localdate()
        if self.tema == self.NORMAL:
            return self.NORMAL
        if (self.tema_desde and hoy < self.tema_desde) or (self.tema_hasta and hoy > self.tema_hasta):
            return self.NORMAL
        return self.tema

    def __str__(self):
        return f'Textos de la portada ({len(self.textos or {})} cambiados)'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def obtener(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class SeccionConcurso(models.Model):
    """Ajustes de la franja del concurso, la que va debajo del Club Ingenio
    Blocks. Es una fila única (como AjustesAula) porque la sección solo puede
    estar en un estado a la vez: apagada, invitando a participar, o mostrando
    a los ganadores."""

    OCULTA = 'oculta'
    CONVOCATORIA = 'convocatoria'
    GANADORES = 'ganadores'
    ESTADOS = [
        (OCULTA, 'Oculta — la sección no aparece en la portada'),
        (CONVOCATORIA, 'Convocatoria — invita a participar en el concurso'),
        (GANADORES, 'Ganadores — muestra quiénes ganaron'),
    ]

    estado = models.CharField(
        max_length=20, choices=ESTADOS, default=OCULTA,
        verbose_name='Qué se muestra',
    )

    # --- Textos del estado "convocatoria" ---
    etiqueta = models.CharField(
        max_length=80, default='Concurso Ingenio Blocks',
        verbose_name='Etiqueta',
        help_text='El rótulo lila chico que va sobre el título.',
    )
    titulo = models.CharField(
        max_length=140, default='Despierta tu ingenio creativo',
        verbose_name='Título',
    )
    intro = models.CharField(
        max_length=200, default='Para participar deberás:',
        verbose_name='Frase de entrada',
        help_text='La línea en negrita que encabeza la lista de requisitos.',
    )
    bases = models.TextField(
        verbose_name='Requisitos',
        help_text='Uno por línea. Cada línea se muestra como una viñeta. '
                  'Los correos y los links se vuelven clickeables solos.',
        default=(
            'Enviar 3 fotografías de tu modelo (en buena resolución) desde distintos ángulos.\n'
            'Un video con el modelo funcionando.\n'
            'Enviar las fotografías y video a nuestro correo: contacto@ingenioblocks.com '
            'indicando en el asunto: Concurso Ingenio Blocks\n'
            'El correo, además, deberá indicar el nombre o pseudónimo del niñ@ y el nombre '
            'del modelo. Nombre y teléfono de uno de los padres o apoderado.'
        ),
    )
    boton_texto = models.CharField(
        max_length=60, default='¡Envía tu modelo ahora!',
        verbose_name='Texto del botón',
    )
    boton_enlace = models.CharField(
        max_length=300, blank=True,
        default='mailto:contacto@ingenioblocks.com?subject=Concurso%20Ingenio%20Blocks',
        verbose_name='Enlace del botón',
        help_text='Puede ser una dirección web (https://…) o un correo '
                  '(mailto:alguien@ingenioblocks.com). Si se deja vacío, el botón no aparece.',
    )
    sello = models.CharField(
        max_length=40, blank=True, default='¡Participa y gana!',
        verbose_name='Sello',
        help_text='El texto del círculo morado de la esquina. Vacío = sin sello.',
    )
    imagen = models.FileField(
        upload_to='concurso/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])],
        verbose_name='Imagen',
        # Esta NO se recorta: se muestra completa (width:100%; height:auto),
        # así que cualquier proporción funciona. Medido en pantalla: ~363 px
        # de ancho, de ahí el mínimo recomendado (2x para retina).
        help_text='La foto del modelo que acompaña a la convocatoria (JPG, PNG o WEBP). No se recorta, se muestra completa. Mínimo 700 px de ancho.',
    )

    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Sección del concurso'
        verbose_name_plural = 'Sección del concurso'

    def __str__(self):
        return f'Concurso: {self.get_estado_display()}'

    def save(self, *args, **kwargs):
        # Fila única: siempre pk=1, aunque alguien intente crear otra.
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def obtener(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def bases_lista(self):
        """Los requisitos como lista, sin las líneas en blanco que quedan al
        editar en el panel."""
        return [linea.strip() for linea in self.bases.splitlines() if linea.strip()]


class SeccionClub(models.Model):
    """La sección "Club Ingenio Blocks" de la portada: si se muestra y sus
    textos. Fila única, como SeccionConcurso.

    Los valores por defecto son el texto del diseño de la clienta, el mismo
    que estaba escrito en el código, para que al prenderla salga igual que
    antes sin tener que volver a escribirlo.
    """
    visible = models.BooleanField(
        default=False, verbose_name='Mostrar en la portada',
        help_text='Apagado, la sección no aparece. Los textos se guardan igual.',
    )
    etiqueta = models.CharField(max_length=60, default='espacio virtual', verbose_name='Etiqueta',
                                help_text='El rótulo chico que va sobre el título.')
    titulo = models.CharField(max_length=120, default='club ingenio blocks', verbose_name='Título')
    intro = models.TextField(
        verbose_name='Introducción',
        default=('Queremos que Ingenio Blocks no sea sólo un set de bloques, sino que un espacio '
                 'virtual donde los niños construyen, creen, se sientan siempre desafiados y '
                 'desarrollen habilidades para la vida.'),
    )
    bloque1_titulo = models.CharField(max_length=160, blank=True, verbose_name='Pregunta 1',
                                      default='¿Quiénes pueden pertenecer al Club Ingenio Blocks?')
    bloque1_puntos = models.TextField(blank=True, verbose_name='Respuestas a la pregunta 1', default=(
        'Todos aquellos que ya tengan nuestro Kit y una suscripción vigente.\n'
        'Si ya venció tu suscripción y quieres ser parte del club, sólo tienes que suscribirte a '
        'Ingenio Plus o comprar un pack de 8 modelos (2 meses – 1 modelo cada semana).'))
    bloque2_titulo = models.CharField(max_length=160, blank=True, verbose_name='Pregunta 2',
                                      default='¿Qué haremos en el Club?')
    bloque2_puntos = models.TextField(blank=True, verbose_name='Respuestas a la pregunta 2', default=(
        'Tendremos concursos periódicos en 2 categorías: de 6 a 8 años y de 9 a 12 años.\n'
        'Podrás hacer volar tu imaginación para crear modelos originales utilizando sólo las '
        'piezas del kit más motor y batería.\n'
        'Los ganadores se darán a conocer a través de nuestra página web además de premios personales.'))
    bloque3_titulo = models.CharField(max_length=160, blank=True, verbose_name='Pregunta 3',
                                      default='¿Qué premios tendremos?')
    bloque3_puntos = models.TextField(blank=True, verbose_name='Respuestas a la pregunta 3', default=(
        'Tu nombre y modelo serán publicados en nuestra página en la categoría en que participaste.\n'
        'Podrás convertir tu modelo en un nuevo curso de la plataforma.\n'
        'Un set de piezas para incluir a tu kit y construir nuevos modelos (1 motor, 1 batería + 4 ruedas grandes).\n'
        'Y muchas sorpresas más.'))
    boton_texto = models.CharField(max_length=60, blank=True, default='comprar ingenio plus',
                                   verbose_name='Texto del botón')
    boton_enlace = models.CharField(
        max_length=300, blank=True, default='#kits', verbose_name='Enlace del botón',
        help_text='#kits lleva a los productos de la portada. También sirve una dirección web. '
                  'Vacío = sin botón.')
    imagen = models.FileField(
        upload_to='club/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])],
        verbose_name='Imagen',
        help_text='Opcional. Si no subes una, se usa el logo 3D de bloques.')

    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Sección del club'
        verbose_name_plural = 'Sección del club'

    def __str__(self):
        return 'Club: ' + ('visible' if self.visible else 'oculta')

    def save(self, *args, **kwargs):
        self.pk = 1   # fila única
        super().save(*args, **kwargs)

    @classmethod
    def obtener(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def bloques(self):
        """Las preguntas con sus respuestas; las que quedaron vacías no salen."""
        salida = []
        for n in (1, 2, 3):
            titulo = getattr(self, f'bloque{n}_titulo').strip()
            puntos = [p.strip() for p in getattr(self, f'bloque{n}_puntos').splitlines() if p.strip()]
            if titulo or puntos:
                salida.append({'titulo': titulo, 'puntos': puntos})
        return salida


class GanadorConcurso(models.Model):
    """Ganador de una categoría del concurso. Se muestran cuando la sección
    está en estado "ganadores"."""

    # El tono pinta la lámina de la foto: amarilla para la categoría chica y
    # morada para la grande, como en el diseño. Se elige de la paleta de la
    # marca en vez de dejar un campo libre de color.
    TONOS = [
        ('amarillo', 'Amarillo'),
        ('morado', 'Morado'),
    ]

    categoria = models.CharField(
        max_length=60, verbose_name='Categoría',
        help_text='Ej: 6 a 8 años. Aparece en el pie de la lámina.',
    )
    tono = models.CharField(max_length=10, choices=TONOS, default='amarillo', verbose_name='Color de la lámina')
    titulo = models.CharField(
        max_length=40, default='Ganador', verbose_name='Título',
        help_text='"Ganador" o "Ganadora", según corresponda.',
    )
    anio = models.CharField(max_length=10, blank=True, verbose_name='Año')
    nombre = models.CharField(max_length=120, verbose_name='Nombre')
    edad = models.CharField(max_length=40, blank=True, verbose_name='Edad')
    texto = models.TextField(blank=True, verbose_name='Reseña', help_text='Un par de líneas sobre el modelo ganador.')
    foto = models.FileField(
        upload_to='ganadores/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])],
        verbose_name='Foto',
        # Cuadrada, mínimo 500×500 (2x el tamaño real medido en pantalla:
        # 162×162 px), para que se vea nítida en retina.
        help_text='Foto del ganador o de su modelo (JPG, PNG o WEBP). Se recorta cuadrada, mínimo 500×500 px.',
    )
    order = models.PositiveIntegerField(default=0, help_text='Posición en la lista. Se asigna solo al crear.')
    is_active = models.BooleanField(default=True, help_text='Se muestra en la landing')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['order', 'id']
        verbose_name = 'Ganador del concurso'
        verbose_name_plural = 'Ganadores del concurso'

    def __str__(self):
        return f'{self.nombre} ({self.categoria})'


class MensajeContacto(models.Model):
    """Un mensaje del formulario de contacto de la portada.

    Antes solo se mandaba por correo: si el correo fallaba o se perdía en la
    bandeja, no quedaba rastro. Ahora queda guardado y se ve en el panel
    (Correos → Mensajes recibidos). También se traen los de la página anterior.
    """
    SITIO = 'SITIO'
    WORDPRESS = 'WORDPRESS'
    ORIGENES = [(SITIO, 'Sitio nuevo'), (WORDPRESS, 'Página anterior')]

    nombre = models.CharField(max_length=200, blank=True)
    email = models.EmailField()
    telefono = models.CharField(max_length=40, blank=True)
    motivo = models.CharField(max_length=120, blank=True)
    mensaje = models.TextField(blank=True)
    pagina = models.CharField(max_length=300, blank=True, help_text='Desde dónde escribió')
    origen = models.CharField(max_length=10, choices=ORIGENES, default=SITIO)
    wp_id = models.PositiveBigIntegerField(null=True, blank=True, unique=True)
    leido = models.BooleanField(default=False)
    creado = models.DateTimeField(default=timezone.now, db_index=True)
    #: Marcado por catalog/antispam.py. Se guarda igual (por si es un falso
    #: positivo), pero no avisa a nadie ni cuenta como "sin leer".
    es_spam = models.BooleanField(default=False, db_index=True)
    motivo_spam = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ['-creado']
        verbose_name = 'mensaje de contacto'
        verbose_name_plural = 'mensajes de contacto'

    def __str__(self):
        return f'{self.email} · {self.creado:%d-%m-%Y}'


class VentanaPromo(models.Model):
    """La ventana que aparece al abrir la portada con una promoción de
    temporada (Navidad, Fiestas Patrias, vuelta a clases...).

    Puede haber varias guardadas, pero se muestra UNA a la vez: al prender una,
    las demás se apagan solas (ver save). Con fechas, se prende y se apaga sola.
    El contenido viene del editor del panel y se guarda ya limpio
    (comunicaciones/html_correo.limpiar: solo formato, sin scripts).
    """
    UNA_VEZ_POR_VISITA = 'visita'
    UNA_VEZ_AL_DIA = 'dia'
    UNA_SOLA_VEZ = 'una_vez'
    FRECUENCIAS = [
        (UNA_VEZ_AL_DIA, 'Una vez al día'),
        (UNA_VEZ_POR_VISITA, 'Cada vez que vuelve a entrar al sitio'),
        (UNA_SOLA_VEZ, 'Una sola vez (si la cierra, no la vuelve a ver)'),
    ]

    nombre = models.CharField('Nombre interno', max_length=120,
                              help_text='Para reconocerla en el panel. El cliente no lo ve.')
    plantilla = models.CharField(max_length=30, blank=True)
    activa = models.BooleanField('Mostrarla en la portada', default=False)
    desde = models.DateTimeField('Desde', null=True, blank=True,
                                 help_text='Vacío = desde ya.')
    hasta = models.DateTimeField('Hasta', null=True, blank=True,
                                 help_text='Vacío = hasta que la apagues. Pasada la fecha deja de salir sola.')
    frecuencia = models.CharField('Cuántas veces la ve cada persona', max_length=10,
                                  choices=FRECUENCIAS, default=UNA_VEZ_AL_DIA)

    etiqueta = models.CharField('Etiqueta', max_length=40, blank=True,
                                help_text='El texto chico de arriba. Ej. «Especial Navidad».')
    oferta = models.CharField('La oferta, en grande', max_length=24, blank=True,
                              help_text='Lo que se lee primero. Corto: «20% OFF», «-$10.000», «2x1», «Envío gratis».')
    titulo = models.CharField('Título', max_length=120)
    contenido_html = models.TextField('Contenido', blank=True)
    imagen = models.FileField(
        'Imagen', upload_to='promos/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp', 'gif'])],
        help_text='Opcional. Va arriba, a lo ancho. Ideal 1200 × 600 px.')
    cupon = models.CharField('Cupón', max_length=30, blank=True,
                             help_text='Opcional. Sale en un recuadro con botón «Copiar». Tiene que existir en Tienda → Cupones.')
    mostrar_contador = models.BooleanField(
        'Mostrar cuenta regresiva', default=False,
        help_text='«Termina en 2 d 14 h 03 m». Cuenta hasta la fecha «Hasta»: sin esa fecha no se muestra.')
    condiciones = models.CharField('Letra chica', max_length=200, blank=True,
                                   help_text='Ej. «Válido hasta el 24-12 o hasta agotar stock. No acumulable.»')
    texto_no = models.CharField('Texto para cerrar', max_length=40, blank=True, default='No, gracias')
    boton_texto = models.CharField('Texto del botón', max_length=40, blank=True)
    boton_url = models.CharField('Enlace del botón', max_length=300, blank=True,
                                 help_text='Ej. /#kits para ir a los productos, o una dirección completa.')
    color_fondo = models.CharField(max_length=7, default='#590599')
    color_fondo2 = models.CharField(max_length=7, default='#2f0053')
    color_acento = models.CharField(max_length=7, default='#ffcb00')

    # --- Acomodo (se arrastra en el editor) ---
    # Medidas relativas al ancho del panel de color, así se ve igual en el
    # computador y en el celular (en el sitio: unidades cqw, ver VentanaPromo.css).
    imagen_x = models.FloatField(default=0)        # corrimiento, % del ancho
    imagen_y = models.FloatField(default=0)
    imagen_escala = models.FloatField(default=1)   # 1 = tamaño normal
    # Stickers sobre el panel de color: emojis y textos (como el sello «20% OFF»),
    # cada uno con su lugar, tamaño y giro. Lista de
    # {'tipo': 'emoji'|'texto', 'valor': '🎄', 'x': 12, 'y': 10, 'tam': 12, 'giro': -10}
    # x, y = centro, en % del panel; tam = % del ancho; giro en grados.
    # La limpia panel/promos.py (VentanaPromoForm.clean_stickers).
    stickers = models.JSONField(default=list, blank=True)

    DIAGONAL, VERTICAL, HORIZONTAL, CIRCULAR, SOLIDO, IMAGEN = (
        'diagonal', 'vertical', 'horizontal', 'circular', 'solido', 'imagen')
    TIPOS_FONDO = [(DIAGONAL, 'Degradado diagonal'), (VERTICAL, 'Degradado de arriba a abajo'),
                   (HORIZONTAL, 'Degradado de lado a lado'), (CIRCULAR, 'Degradado circular'),
                   (SOLIDO, 'Un solo color'), (IMAGEN, 'Imagen propia')]
    # Un diseño propio para el panel de color (lo hace la diseñadora). Se ve
    # recortado para llenar el panel: en el celular es una franja ancha.
    fondo_imagen = models.FileField(
        'Imagen de fondo', upload_to='promos/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])])
    mostrar_imagen = models.BooleanField('Mostrar la imagen principal', default=True)
    fondo_tipo = models.CharField(max_length=12, choices=TIPOS_FONDO, default=DIAGONAL)
    fondo_puntos = models.BooleanField('Puntitos de adorno', default=True)
    fondo_marco = models.BooleanField('Marco punteado', default=True)

    # Sube con cada cambio: quien ya la cerró la vuelve a ver si se cambió.
    version = models.PositiveIntegerField(default=1)
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-activa', '-actualizada']
        verbose_name = 'ventana promocional'
        verbose_name_plural = 'ventanas promocionales'

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        if self.pk:
            self.version = (self.version or 0) + 1
        super().save(*args, **kwargs)
        if self.activa:
            VentanaPromo.objects.exclude(pk=self.pk).filter(activa=True).update(activa=False)

    @property
    def estado(self):
        """'apagada', 'programada' (prendida pero aún no llega su fecha),
        'terminada' (pasó su fecha) o 'visible'."""
        ahora = timezone.now()
        if not self.activa:
            return 'apagada'
        if self.desde and self.desde > ahora:
            return 'programada'
        if self.hasta and self.hasta <= ahora:
            return 'terminada'
        return 'visible'

    @property
    def primer_emoji(self):
        """Para la miniatura de la lista del panel."""
        return next((s.get('valor') for s in self.stickers or [] if s.get('tipo') == 'emoji'), '')

    @classmethod
    def la_que_se_ve(cls):
        ahora = timezone.now()
        return (cls.objects.filter(activa=True)
                .filter(models.Q(desde__isnull=True) | models.Q(desde__lte=ahora))
                .filter(models.Q(hasta__isnull=True) | models.Q(hasta__gt=ahora))
                .first())
