from datetime import timedelta
from django.db import models
from django.db.models import Q
from django.db.models.functions import Now
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.core.validators import FileExtensionValidator
from django.utils import timezone
from payments.models import Order

# Los PDFs se guardan FUERA de las carpetas públicas (static/media):
# solo se sirven vía endpoint autenticado que verifica la membresía.
#
# Es una función, no una instancia, a propósito: si se le pasa la instancia a
# storage=, Django serializa en la migración la ruta YA RESUELTA de la máquina
# donde se generó (venía quedando 'C:/Users/.../protected_media', que en el
# servidor Linux no existe). Con un callable la migración guarda una referencia
# a esta función y la ruta se resuelve en cada entorno.
def protected_storage():
    return FileSystemStorage(location=settings.PROTECTED_MEDIA_ROOT)


class CourseCategory(models.Model):
    """Un grupo de cursos con su propio ritmo de entrega.

    Existe para que agregar un curso nuevo no obligue a ir producto por producto
    marcándolo: se etiqueta el curso con la categoría y llega solo a todos los
    alumnos que la tienen. Y para poder tener líneas distintas -normal, premium,
    institucional- sin que se pisen entre sí.

    Un curso puede estar en varias categorías a la vez (ver CategoryCourse) y un
    producto puede incluir varias (ver Product.categories).
    """
    GOTEO = 'GOTEO'
    TODO = 'TODO'
    MODO_CHOICES = [
        (GOTEO, 'Goteo semanal'),
        (TODO, 'Todo desbloqueado de una'),
    ]

    nombre = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(unique=True)
    modo = models.CharField(
        max_length=10, choices=MODO_CHOICES, default=GOTEO,
        help_text='Goteo: se libera un modelo por semana. Todo: quedan todos '
                  'disponibles apenas se compra.',
    )
    cursos_iniciales = models.PositiveIntegerField(
        default=3,
        help_text='Solo en modo goteo: cuántos modelos quedan disponibles apenas '
                  'se compra. Del siguiente en adelante se libera uno por semana. '
                  'Al renovar después de vencerse se abre uno solo.',
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'categoría de cursos'
        verbose_name_plural = 'categorías de cursos'

    def __str__(self):
        return self.nombre

    @property
    def abre_todo(self):
        return self.modo == self.TODO


class Course(models.Model):
    title = models.CharField(max_length=200)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)
    # Dos vías para la portada porque pedir una URL obliga a hospedar la imagen
    # en otra parte, y quien administra el sitio no tiene por qué saber hacerlo.
    # Se prioriza el archivo subido; image_url queda para los cursos que ya la
    # tenían y para pegar una imagen que vive en otro lado.
    # FileField y no ImageField: ImageField exige Pillow, que no es dependencia
    # del proyecto. Es el mismo criterio que ya usa LandingVideo.cover.
    image_file = models.FileField(
        upload_to='cursos/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])],
        verbose_name='Imagen de portada',
        help_text='JPG, PNG o WEBP. Ideal horizontal (16:9). Si la subes acá, manda sobre la URL.',
    )
    image_url = models.URLField(max_length=500, blank=True,
                               help_text='Alternativa: dirección de una imagen ya publicada en internet.')
    trailer_url = models.CharField(
        max_length=300, blank=True,
        verbose_name='Trailer de YouTube',
        help_text='Video corto de MARKETING que se ve en la portada, no el paso '
                  'a paso. Pega el link tal cual. Sin trailer el modelo NO '
                  'aparece en la portada: esa galería es para ver los videos.',
    )
    is_active = models.BooleanField(default=True)
    mostrar_en_portada = models.BooleanField(
        default=True,
        verbose_name='Mostrar en la portada',
        help_text='Aparece entre los modelos de la portada, si además tiene '
                  'trailer. Apágalo para lo que no sea un modelo armable (la '
                  'bienvenida, una introducción): el alumno lo sigue recibiendo '
                  'igual en el Aula.',
    )
    cuenta_como_desafio = models.BooleanField(
        default=True,
        verbose_name='Cuenta como desafío',
        help_text='Apágalo para lo que no sea un modelo armable (la bienvenida, '
                  'una introducción). Esos no se suman a la cantidad de desafíos '
                  'que dice el certificado.',
    )
    order = models.PositiveIntegerField(
        default=0,
        help_text="Posición en la secuencia semanal (1 = primero). Se arrastra en el panel.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'id']

    @property
    def portada_url(self):
        """Portada del curso, en orden de preferencia.

        1. La imagen subida.
        2. Una URL pegada a mano.
        3. La miniatura del primer video del curso.

        El paso 3 es el que evita el ladrillo gris genérico: casi todos los
        modelos abren con un video, así que sin hacer nada la tarjeta ya muestra
        un fotograma del contenido real.
        """
        from catalog.models import youtube_thumbnail

        if self.image_file:
            return self.image_file.url
        if self.image_url:
            return self.image_url
        primer_video = self.lessons.filter(
            lesson_type='VIDEO', video_embed_url__gt='',
        ).order_by('order', 'id').first()
        return youtube_thumbnail(primer_video.video_embed_url) if primer_video else ''

    def __str__(self):
        return self.title


class CategoryCourse(models.Model):
    """Un curso dentro de una categoría, con su posición EN ESA categoría.

    No es un ManyToMany pelado porque el orden depende de desde qué categoría se
    mire: el mismo curso puede ser el 5º de "Normal" y el 2º de "Institucional",
    ya que cada categoría contiene un subconjunto distinto. Guardar el orden en
    el curso (Course.order) no alcanzaba para eso.
    """
    categoria = models.ForeignKey(
        CourseCategory, related_name='cursos_en_categoria', on_delete=models.CASCADE,
    )
    curso = models.ForeignKey(
        Course, related_name='categorias_del_curso', on_delete=models.CASCADE,
    )
    orden = models.PositiveIntegerField(
        default=0, help_text='Posición dentro de esta categoría (1 = primero).',
    )

    class Meta:
        ordering = ['orden', 'id']
        unique_together = [('categoria', 'curso')]
        verbose_name = 'curso de la categoría'
        verbose_name_plural = 'cursos de la categoría'

    def __str__(self):
        return f'{self.categoria.nombre} · {self.orden}. {self.curso.title}'


class Lesson(models.Model):
    """Un recurso dentro de un curso: video de YouTube, documento PDF o imagen
    (paso a paso). Cada uno lleva una descripción que se muestra junto al recurso."""
    TYPE_CHOICES = (
        ('VIDEO', 'Video'),
        ('PDF', 'Documento PDF'),
        ('IMAGE', 'Imagen'),
    )

    course = models.ForeignKey(Course, related_name='lessons', on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, help_text="Texto que acompaña al recurso (paso a paso, instrucciones)")
    order = models.PositiveIntegerField(default=1, help_text="Orden del recurso dentro del curso")
    lesson_type = models.CharField(max_length=5, choices=TYPE_CHOICES)
    video_embed_url = models.URLField(
        max_length=500, blank=True,
        help_text="URL de embed del video (YouTube/Vimeo). Solo para recursos de tipo VIDEO.",
    )
    pdf_file = models.FileField(
        storage=protected_storage, upload_to='lessons/', blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['pdf'])],
        help_text="PDF protegido. Solo para recursos de tipo PDF.",
    )
    image_file = models.FileField(
        storage=protected_storage, upload_to='lesson_images/', blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'webp', 'gif'])],
        help_text="Imagen protegida (paso a paso). Solo para recursos de tipo IMAGE.",
    )
    video_file = models.FileField(
        storage=protected_storage, upload_to='lesson_videos/', blank=True, null=True,
        validators=[FileExtensionValidator(allowed_extensions=['mp4', 'webm', 'mov', 'm4v'])],
        help_text="Video protegido, para clips propios. Los videos largos van a "
                  "YouTube como 'no listado' y se pegan en el campo de arriba.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return f"{self.course.title} · {self.order}. {self.title}"

    @property
    def video_propio(self):
        """True si el video es un archivo nuestro y no un embed de YouTube.

        Los dos conviven a propósito: YouTube aguanta un video largo sin costo
        de ancho de banda, y el archivo propio sirve para un clip corto que no
        se quiere publicar en ningún lado. La diferencia importa porque el
        archivo propio sale por un endpoint con permisos y el embed no.
        """
        return bool(self.video_file)


class Membership(models.Model):
    """
    Membresía del alumno: acceso a los cursos de los productos que compró,
    hasta expires_at. Cada compra/renovación EXTIENDE el vencimiento y suma cursos.
    """
    user = models.OneToOneField(settings.AUTH_USER_MODEL, related_name='membership', on_delete=models.CASCADE)
    # `courses` queda como respaldo histórico y para casos manuales, pero el
    # acceso real se deriva de las categorías (ver MembershipCategory y
    # lms.services.cursos_de). Se conserva para no perder el registro de qué se
    # otorgó antes de que existieran las categorías.
    courses = models.ManyToManyField(Course, related_name='memberships', blank=True)
    # Abiertos desde el panel aunque no les toque por fecha ni por terminar el
    # anterior (p. ej. para arreglar un traspaso de cuenta). Solo abren: si la
    # membresía vence, se cierran igual que el resto (ver _aplicar_cierre).
    desbloqueados_a_mano = models.ManyToManyField(
        Course, related_name='+', blank=True,
        help_text='Modelos abiertos a mano desde el panel, sin esperar su fecha.',
    )
    categorias = models.ManyToManyField(
        CourseCategory, through='MembershipCategory',
        related_name='membresias', blank=True,
    )
    orders = models.ManyToManyField(Order, related_name='memberships', blank=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # --- Datos de contacto (no se piden en el checkout hoy; se completan a mano
    # desde el panel, ej. tras hablar con la clienta) ---
    parent_name = models.CharField(max_length=200, blank=True, help_text="Nombre del padre/apoderado")
    student_name = models.CharField(max_length=200, blank=True, help_text="Nombre del alumno (niño/a)")
    #: Teléfono de contacto de la familia. Vive acá y no solo en la orden porque
    #: la orden es el registro histórico de UNA compra y esto es "cómo ubicar a
    #: esta familia hoy": si cambian de número, se corrige acá sin tocar ninguna
    #: boleta ya emitida. Mismo criterio que los dos nombres de arriba.
    phone = models.CharField(max_length=30, blank=True, help_text="Teléfono de contacto")

    # Marca las cuentas traídas por `importar_wordpress`, activas o no. Sirve
    # para distinguirlas en el listado (badge y filtro) mientras convive la
    # base vieja con las suscripciones nuevas del sitio.
    es_legado = models.BooleanField(
        default=False, help_text="Cuenta migrada del WordPress viejo",
    )

    # --- Pausa de suscripción: congela el acceso y el calendario semanal de
    # cursos sin cerrar la cuenta. Al reanudar, se le devuelven los días
    # pausados (tanto al vencimiento como al desbloqueo de cursos). ---
    #: Acceso abierto, sin fecha de término.
    #:
    #: Existe porque en el sistema viejo las suscripciones mensuales NO vencían:
    #: PMPro las deja activas con `0000-00-00` y el cobro va por Transbank
    #: Oneclick por fuera, hasta que alguien se da de baja. Al migrarlas había
    #: que inventarles una fecha, y cualquier fecha inventada o dejaba gente
    #: afuera o regalaba meses.
    #:
    #: `expires_at` sigue teniendo un valor (es obligatorio y lo leen muchas
    #: partes); lo que cambia es que con esto encendido no se mira. Al llegar el
    #: primer pago desde el sitio nuevo se apaga solo y la membresía vuelve a
    #: funcionar por fecha, como cualquier otra.
    sin_vencimiento = models.BooleanField(
        default=False,
        verbose_name='Sin fecha de vencimiento',
        help_text='La membresía no caduca: se mantiene activa hasta que se dé '
                  'de baja. Se apaga sola con el próximo pago.',
    )

    paused_at = models.DateTimeField(null=True, blank=True, help_text="Si está pausada, desde cuándo")
    total_paused_days = models.PositiveIntegerField(
        default=0, help_text="Días acumulados en pausa (se usan para correr las fechas al reanudar)",
    )

    @property
    def is_paused(self):
        return self.paused_at is not None

    #: Condición de "vigente" para usar en consultas, para que la base y la
    #: propiedad de abajo no puedan contradecirse. Sin esto había que repetir
    #: `expires_at__gt=now` en seis lugares y acordarse de sumarle el caso nuevo
    #: en todos.
    VIGENTE = Q(paused_at__isnull=True) & (
        Q(sin_vencimiento=True) | Q(expires_at__gt=Now())
    )

    @property
    def is_active(self):
        if self.is_paused:
            return False
        if self.sin_vencimiento:
            return True
        return self.expires_at > timezone.now()

    @property
    def nombre_para_diploma(self):
        """El nombre que va impreso en el certificado.

        Primero el del alumno, que es de quien es el logro. Si la apoderada no
        lo llenó al comprar, se usa el suyo: un certificado a nombre de la
        familia se entiende, uno que diga un correo no se enmarca. El correo es
        el último recurso y va sin el dominio, que además no cabe en la línea.
        """
        candidatos = (
            self.student_name,
            self.parent_name,
            ('%s %s' % (self.user.first_name, self.user.last_name)).strip(),
        )
        for c in candidatos:
            if c and c.strip():
                return c.strip()
        return (self.user.email or self.user.username).split('@')[0]

    def pause(self):
        if not self.paused_at:
            self.paused_at = timezone.now()
            self.save(update_fields=['paused_at'])

    def resume(self):
        if self.paused_at:
            days_paused = (timezone.now() - self.paused_at).days
            self.expires_at = self.expires_at + timedelta(days=days_paused)
            self.total_paused_days += days_paused
            self.paused_at = None
            self.save(update_fields=['expires_at', 'total_paused_days', 'paused_at'])

    def __str__(self):
        state = 'pausada' if self.is_paused else ('activa' if self.is_active else 'vencida')
        return f"Membresía de {self.user.email} ({state} hasta {self.expires_at:%d-%m-%Y})"


class CourseProgress(models.Model):
    """
    Marca que un alumno terminó un curso. Se usa junto con el desbloqueo semanal
    (ver lms/services.py::get_course_access): el curso siguiente en la secuencia
    no se libera hasta que el anterior tiene un registro aquí, aunque ya haya
    pasado el lunes que le correspondía.
    """
    membership = models.ForeignKey(Membership, related_name='course_progress', on_delete=models.CASCADE)
    course = models.ForeignKey(Course, related_name='progress_entries', on_delete=models.CASCADE)
    completed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ('membership', 'course')

    def __str__(self):
        return f"{self.membership.user.email} completó {self.course.title}"


class LessonProgress(models.Model):
    """Marca que un alumno vio/completó un recurso concreto. El % de avance del
    curso = recursos completados / total, y al llegar a 100% el curso se da por
    terminado (se crea el CourseProgress) y se libera el siguiente."""
    membership = models.ForeignKey(Membership, related_name='lesson_progress', on_delete=models.CASCADE)
    lesson = models.ForeignKey(Lesson, related_name='progress_entries', on_delete=models.CASCADE)
    completed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ('membership', 'lesson')

    def __str__(self):
        return f"{self.membership.user.email} vio {self.lesson.title}"


class Diploma(models.Model):
    """Reconocimiento que el alumno gana al completar una categoría de cursos.

    `categoria` es opcional a propósito: un diploma sin categoría es el
    comportamiento heredado (se gana al completar todos los cursos que lo
    preceden en la secuencia global). La migración le asigna "General" a los que
    ya existían, así que en la práctica todos quedan con categoría.
    """
    categoria = models.ForeignKey(
        'lms.CourseCategory', related_name='diplomas', on_delete=models.SET_NULL,
        null=True, blank=True, verbose_name='Categoría',
        help_text='Se gana al completar todos los cursos de esta categoría.',
    )
    title = models.CharField(max_length=200, help_text="Ej: 'Diploma Nivel Básico'")
    description = models.TextField(blank=True, help_text="Mensaje que aparece en el diploma")
    image_file = models.FileField(
        upload_to='diplomas/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])],
        verbose_name='Imagen del diploma',
        help_text='Opcional (JPG, PNG o WEBP). Si no subes nada se usa el diseño por defecto.',
    )
    image_url = models.URLField(
        max_length=500, blank=True,
        help_text='Alternativa: dirección de una imagen ya publicada en internet.',
    )
    order = models.PositiveIntegerField(default=0, help_text="Posición en la secuencia (compartida con los cursos)")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'id']

    @property
    def desafios(self):
        """Cuántos modelos hay que completar para ganarlo.

        Es el número que se imprime en el certificado ("10 desafíos"). Se cuenta
        en vivo y no se guarda a mano: si mañana se agrega un modelo a la
        categoría, el certificado del que la termine dirá 11 sin que nadie
        tenga que acordarse de actualizar un campo.
        """
        if self.categoria_id:
            return self.categoria.cursos_en_categoria.filter(
                curso__is_active=True, curso__cuenta_como_desafio=True).count()
        # Sin categoría: los modelos que lo preceden en la fila. Es lo que sirve
        # para un diploma intermedio, puesto a mitad de la secuencia.
        return Course.objects.filter(
            is_active=True, cuenta_como_desafio=True, order__lt=self.order).count()

    @property
    def portada_url(self):
        """Imagen del diploma: la subida manda sobre la pegada por URL."""
        if self.image_file:
            return self.image_file.url
        return self.image_url or ''

    def __str__(self):
        return f"🎓 {self.title}"


class UnlockNotice(models.Model):
    """Marca que ya se avisó por correo del desbloqueo de un curso.

    Existe solo para que el comando `enviar_avisos_desbloqueo` sea idempotente:
    corre todos los días, y sin este registro le reenviaría el mismo aviso al
    mismo alumno cada día hasta que complete el curso.

    La unicidad (membresía, curso) es la que garantiza el "una sola vez": si dos
    ejecuciones se pisan, la segunda choca con IntegrityError en vez de mandar
    un correo repetido.
    """
    membership = models.ForeignKey(Membership, related_name='unlock_notices', on_delete=models.CASCADE)
    course = models.ForeignKey(Course, related_name='unlock_notices', on_delete=models.CASCADE)
    sent_at = models.DateTimeField(default=timezone.now)
    # Cuándo salió DE VERDAD el correo. `sent_at` no basta: dar_por_avisado
    # también crea estos registros (para que no se avise algo que ya tenía) sin
    # mandar nada. Con esto el panel puede decir «ya se le avisó el 29-11» y no
    # se le manda dos veces por error. Los anteriores a este campo quedan vacíos.
    correo_enviado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('membership', 'course')

    def __str__(self):
        return f"aviso de {self.course.title} a {self.membership.user.email}"


class DiplomaAward(models.Model):
    """Registro de que un alumno desbloqueó un diploma (congela la fecha de logro)."""
    membership = models.ForeignKey(Membership, related_name='diploma_awards', on_delete=models.CASCADE)
    diploma = models.ForeignKey(Diploma, related_name='awards', on_delete=models.CASCADE)
    awarded_at = models.DateTimeField(default=timezone.now)
    # Cuándo se avisó por correo. Nulo = todavía no se avisó, y es lo que busca
    # el comando `enviar_avisos_desbloqueo` para no repetir el correo cada día.
    # El diploma se otorga al abrir la página, así que el aviso no puede salir
    # en ese mismo momento sin acoplar el envío de correo a un GET.
    email_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('membership', 'diploma')

    def __str__(self):
        return f"{self.membership.user.email} ganó {self.diploma.title}"


class AjustesAula(models.Model):
    """Ajustes del goteo, editables desde el panel. Es una fila única.

    Antes estaban implícitos en el código: se abría un modelo al comprar y se
    mostraban todos los bloqueados. Los dos son decisiones comerciales —cuánto
    contenido regalar de entrada y cuánta expectativa dejar a la vista—, así que
    tienen que poder cambiarse sin tocar código.
    """

    cursos_iniciales = models.PositiveIntegerField(
        default=3,
        help_text='Cuántos modelos quedan disponibles apenas se compra. Del siguiente '
                  'en adelante se libera uno por semana. Al renovar después de vencerse '
                  'se abre uno solo.',
    )
    bloqueados_visibles = models.PositiveIntegerField(
        default=1,
        help_text='Cuántos modelos bloqueados se muestran después de los disponibles, '
                  'para dar a entender que viene más. 0 = mostrarlos todos.',
    )

    # --- Qué pasa cuando se le vence la suscripción ---
    #
    # Las tres son decisiones comerciales, no técnicas: cuánto se le deja ver a
    # quien dejó de pagar, y qué tan generosa es la renovación. Por eso viven acá
    # y no en el código.

    CARATULAS = 'CARATULAS'
    TODO = 'TODO'
    NADA = 'NADA'
    ACCESO_VENCIDO_CHOICES = [
        (CARATULAS, 'Puede repasar los modelos que terminó, el resto queda cerrado'),
        (TODO, 'Sigue viendo todo, como si no se hubiera vencido'),
        (NADA, 'No ve nada hasta que renueve'),
    ]
    acceso_vencido = models.CharField(
        max_length=10, choices=ACCESO_VENCIDO_CHOICES, default=CARATULAS,
        verbose_name='Cuando se le vence la suscripción',
        help_text='Lo que ya terminó lo pagó y volver a armarlo es lo que más se '
                  'hace en ese estado; lo que le falta es justamente lo que compra '
                  'al renovar. Esconderlo todo hace que el Aula se vea vacía.',
    )
    reanudar_goteo = models.BooleanField(
        default=True,
        verbose_name='Al renovar, el goteo empieza de nuevo desde donde quedó',
        help_text='Al renovar se le abre de inmediato un solo modelo, el que sigue '
                  'al último que terminó, y de ahí uno por semana. Si lo apagas, al '
                  'renovar se le abre de golpe todo lo que el calendario había '
                  'liberado mientras estuvo vencido.',
    )
    diplomas_tras_vencer = models.BooleanField(
        default=True,
        verbose_name='Los diplomas ya ganados se siguen pudiendo descargar',
        help_text='Un diploma ganado es del alumno. Bloquearlo genera reclamos de '
                  'quien ya lo tenía y no cambia si renueva o no.',
    )

    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Ajustes del Aula Virtual'
        verbose_name_plural = 'Ajustes del Aula Virtual'

    def __str__(self):
        return 'Ajustes del Aula Virtual'

    def save(self, *args, **kwargs):
        # Fila única: da igual desde dónde se guarde, siempre es la misma.
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def obtener(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class MembershipCategory(models.Model):
    """Una categoría que un alumno obtuvo, y CUÁNDO la obtuvo.

    Es lo que permite que cada categoría corra su propio calendario. Antes el
    goteo se anclaba a `Membership.created_at`, así que todo lo comprado después
    heredaba el ritmo que ya venía corriendo: un pack premium comprado en la
    semana 3 no abría sus modelos de inmediato, entraba a la fila existente.

    Si el alumno vuelve a comprar algo que incluye una categoría que ya tenía,
    la fecha NO se pisa: su calendario ya venía corriendo y reiniciarlo le
    quitaría los modelos que ya tenía disponibles.
    """
    membership = models.ForeignKey(
        Membership, related_name='categorias_obtenidas', on_delete=models.CASCADE,
    )
    categoria = models.ForeignKey(
        CourseCategory, related_name='membresias_con_categoria', on_delete=models.CASCADE,
    )
    obtenida_en = models.DateTimeField(default=timezone.now)

    # --- Reanudación del goteo tras una renovación ---
    #
    # Si la suscripción se vence y el alumno vuelve a comprar tiempo, el goteo no
    # sigue desde la fecha original: eso le abriría de golpe todos los modelos
    # cuya fecha ya pasó mientras estuvo vencido, y el ritmo semanal —que es el
    # producto— desaparecería. En vez de eso el calendario se vuelve a anclar acá,
    # a partir del último modelo que alcanzó a terminar.
    reanudada_en = models.DateTimeField(
        null=True, blank=True,
        help_text='Si renovó después de vencerse, desde cuándo corre su calendario ahora.',
    )
    entregados_al_reanudar = models.PositiveIntegerField(
        default=0,
        help_text='Cuántos modelos de esta categoría ya tenía terminados al reanudar. '
                  'Esos siguen abiertos; el goteo continúa desde el siguiente.',
    )
    # Los días de pausa son un acumulado histórico de la membresía. Al reanudar se
    # guarda cuántos llevaba, para que solo cuenten las pausas POSTERIORES: si no,
    # una pausa vieja volvería a correr hacia adelante un calendario que ya se
    # reancló a hoy, y el alumno vería su próximo modelo semanas después.
    pausa_al_reanudar = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = [('membership', 'categoria')]
        verbose_name = 'categoría del alumno'
        verbose_name_plural = 'categorías del alumno'

    @property
    def inicio_del_calendario(self):
        """Fecha desde la que se cuenta el goteo, ya corrida por las pausas."""
        if self.reanudada_en:
            base, pausa_previa = self.reanudada_en, self.pausa_al_reanudar
        else:
            base, pausa_previa = self.obtenida_en, 0
        dias = max(0, self.membership.total_paused_days - pausa_previa)
        # localtime() antes de .date(): con USE_TZ las fechas se guardan en UTC y
        # Chile va 3-4 horas atrás, así que sin convertir el "día" del goteo
        # cambiaba a las 20:00 hora local y el contenido se liberaba una tarde
        # antes de lo prometido.
        return timezone.localtime(base).date() + timedelta(days=dias)

    def __str__(self):
        return f'{self.membership.user.email} · {self.categoria.nombre}'


class PerfilUsuario(models.Model):
    """Datos de la cuenta que no dependen de haber comprado nada.

    Vive aparte de `Membership` a propósito: la membresía es de quien compró un
    kit, y las cuentas de gestión no tienen ninguna. Si el avatar viviera ahí, la
    clienta y su ayudante no podrían tener foto. Acá los dos mundos —el panel y
    el Aula— comparten una sola cuenta y un solo perfil.
    """
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, related_name='perfil', on_delete=models.CASCADE,
    )
    # FileField y no ImageField: ImageField exige Pillow, que no es dependencia
    # del proyecto. Es el mismo criterio del resto de las imágenes.
    avatar = models.FileField(
        upload_to='avatares/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])],
        verbose_name='Foto de perfil',
        help_text='JPG, PNG o WEBP. Cuadrada, mínimo 200×200 px. Se muestra recortada en círculo.',
    )
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'perfil de usuario'
        verbose_name_plural = 'perfiles de usuario'

    @property
    def avatar_url(self):
        """La dirección de la foto, o '' si no subió ninguna.

        Devuelve '' y no None para que las plantillas puedan hacer
        `{% if %}` sin preocuparse, y el JSON de la API sea siempre del mismo
        tipo.
        """
        return self.avatar.url if self.avatar else ''

    @classmethod
    def de(cls, user):
        """El perfil de este usuario, creándolo si es la primera vez.

        Los usuarios existen desde antes que este modelo, y los crea el flujo de
        compra sin pasar por acá; por eso se crea al vuelo en vez de depender de
        una señal que solo cubriría a los nuevos.
        """
        perfil, _ = cls.objects.get_or_create(user=user)
        return perfil

    def __str__(self):
        return f'Perfil de {self.user.email or self.user.username}'


class HistorialWordPress(models.Model):
    """Lo que pasó con una familia en la página anterior (WooCommerce + PMPro).

    Es solo para consultar: no da ni quita acceso, no se cobra ni se factura
    nada a partir de esto. Existe porque la migración trajo el estado de HOY
    (quién tiene acceso, hasta cuándo) pero no la historia, y sin ella no hay
    cómo contestar "¿cuántas veces compró?" o "¿por qué está vencido si pagó?".

    Va ligado por CORREO y no por usuario: la reimportación borra y vuelve a
    crear las cuentas de alumnos, y el historial tiene que sobrevivir a eso.
    """
    COMPRA = 'COMPRA'
    RENOVACION = 'RENOVACION'
    RESUSCRIPCION = 'RESUSCRIPCION'
    SUSCRIPCION = 'SUSCRIPCION'
    PERIODO = 'PERIODO'
    CORREO = 'CORREO'
    TIPO_CHOICES = [
        (COMPRA, 'Compra'),
        (RENOVACION, 'Renovación automática'),
        (RESUSCRIPCION, 'Volvió a suscribirse'),
        (SUSCRIPCION, 'Suscripción'),
        (PERIODO, 'Periodo de acceso'),
        (CORREO, 'Correo enviado'),
    ]

    tipo = models.CharField(max_length=15, choices=TIPO_CHOICES)
    wp_id = models.PositiveBigIntegerField(help_text='Id en WordPress (pedido, suscripción o fila de PMPro)')
    email = models.EmailField(db_index=True)
    fecha = models.DateTimeField()
    fecha_fin = models.DateTimeField(null=True, blank=True)
    estado = models.CharField(max_length=40, blank=True)
    pagado = models.BooleanField(default=False, help_text='Si fue una compra que se pagó de verdad')
    monto = models.PositiveIntegerField(default=0)
    detalle = models.CharField(max_length=300, blank=True)
    medio_pago = models.CharField(max_length=60, blank=True)
    # Pedidos: las notas que WooCommerce le fue dejando (estados de Shipit,
    # respuesta de Transbank, errores de cobro), como [[fecha iso, texto], ...].
    notas = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['-fecha']
        unique_together = ('tipo', 'wp_id')
        verbose_name = 'historial de WordPress'
        verbose_name_plural = 'historial de WordPress'

    def __str__(self):
        return f'{self.email} · {self.get_tipo_display()} {self.fecha:%d-%m-%Y}'


class PerfilWordPress(models.Model):
    """Lo que la página anterior sabía de una familia y no tiene un lugar propio
    acá: direcciones de facturación y despacho, cuándo se registró, cuándo fue
    su última actividad y cuántas veces entró. Solo para consultar en la ficha.

    Por correo y no por usuario, igual que HistorialWordPress: sobrevive a la
    reimportación, que borra y vuelve a crear las cuentas de alumnos.
    """
    email = models.EmailField(unique=True)
    datos = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = 'perfil de WordPress'
        verbose_name_plural = 'perfiles de WordPress'

    def __str__(self):
        return self.email
