import hashlib

from django.conf import settings
from django.db import models

from .preferencias import AULA, NOVEDADES, normalizar


class BajaDeCorreo(models.Model):
    """Alguien pidió no recibir más una categoría de correos.

    Va por dirección y SIN llave foránea al usuario, a propósito: la importación
    desde WordPress borra y recrea a los alumnos, y la baja tiene que
    sobrevivirle. Ver comunicaciones/preferencias.py.
    """
    CATEGORIAS = [
        (NOVEDADES, 'Novedades'),
        (AULA, 'Avisos del Aula'),
    ]
    ORIGENES = [
        ('enlace', 'Desde el enlace del correo'),
        ('un_clic', 'Con el botón de baja de su correo'),
        ('cuenta', 'Desde su cuenta'),
    ]
    email = models.EmailField()
    categoria = models.CharField(max_length=20, choices=CATEGORIAS)
    origen = models.CharField(max_length=20, choices=ORIGENES, blank=True)
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('email', 'categoria')]
        ordering = ['-creada_en']
        verbose_name = 'baja de correo'
        verbose_name_plural = 'bajas de correo'

    def save(self, *args, **kwargs):
        self.email = normalizar(self.email)
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.email} · {self.get_categoria_display()}'


class EnvioMasivo(models.Model):
    """Un correo masivo, desde que se redacta hasta que termina de salir.

    Se guarda todo lo que se mandó y a quién, para poder responder después
    "¿le llegó a tal persona?" sin adivinar.
    """
    BORRADOR = 'BORRADOR'
    PROGRAMADO = 'PROGRAMADO'
    EN_COLA = 'EN_COLA'
    TERMINADO = 'TERMINADO'
    CANCELADO = 'CANCELADO'
    ESTADOS = [
        (BORRADOR, 'Borrador'),
        (PROGRAMADO, 'Programado'),
        (EN_COLA, 'Enviándose'),
        (TERMINADO, 'Enviado'),
        (CANCELADO, 'Cancelado'),
    ]

    PRUEBA = 'PRUEBA'
    TODOS = 'TODOS'
    VIGENTES = 'VIGENTES'
    VENCIDOS = 'VENCIDOS'
    KITS = 'KITS'
    AUDIENCIAS = [
        # Va primera y es la que viene marcada: lo que se escribe se prueba
        # antes de mandarlo a los clientes.
        (PRUEBA, 'Prueba: solo a los administradores'),
        (TODOS, 'Todos los clientes'),
        (VIGENTES, 'Solo con membresía vigente'),
        # Los que ya no tienen acceso (vencida o en pausa): para invitarlos a
        # renovar, sin molestar a quien está al día.
        (VENCIDOS, 'Solo con membresía vencida'),
        # Quienes activaron un kit con código (kits/) y marcaron la casilla de
        # novedades. Son aparte: no están en "Todos los clientes".
        (KITS, 'Compradores de kits promoción (aceptaron novedades)'),
    ]

    asunto = models.CharField(max_length=150)
    #: Versión de texto plano. En los correos nuevos se saca sola del HTML (es
    #: la que viaja junto al HTML para los filtros de spam); en los antiguos,
    #: los de antes del editor, era lo único que había.
    cuerpo = models.TextField(blank=True)
    #: Lo que se escribe en el editor del panel, ya limpio (html_correo.limpiar).
    cuerpo_html = models.TextField(blank=True)
    boton_texto = models.CharField(
        'Texto del botón', max_length=40, blank=True,
        help_text='Opcional. Ej: "Conoce la nueva página".')
    boton_url = models.URLField(
        'Dirección del botón', blank=True,
        help_text='A dónde lleva el botón. Tiene que empezar con https://')
    audiencia = models.CharField(max_length=10, choices=AUDIENCIAS, default=PRUEBA)

    estado = models.CharField(max_length=10, choices=ESTADOS, default=BORRADOR)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='envios_masivos')
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    # La prueba vale para ESTE contenido: se guarda la huella de lo que se
    # probó, y si después se cambia una coma, hay que volver a probar.
    prueba_enviada_en = models.DateTimeField(null=True, blank=True)
    prueba_huella = models.CharField(max_length=64, blank=True)

    encolado_en = models.DateTimeField(null=True, blank=True)
    #: Si se programó: a qué hora sale. Se conserva después de salir, para
    #: saber que fue programado (y avisar por Telegram cuando termina).
    programado_para = models.DateTimeField(null=True, blank=True)
    terminado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-creado_en']
        verbose_name = 'correo masivo'
        verbose_name_plural = 'correos masivos'

    def __str__(self):
        return self.asunto

    def huella(self):
        """Resumen de lo que ve el destinatario. La audiencia no entra: cambiar
        a quién se manda no cambia lo que se probó."""
        contenido = '\x1f'.join([self.asunto, self.cuerpo, self.cuerpo_html,
                                 self.boton_texto, self.boton_url])
        return hashlib.sha256(contenido.encode('utf-8')).hexdigest()

    @property
    def prueba_al_dia(self):
        return bool(self.prueba_huella) and self.prueba_huella == self.huella()

    @property
    def editable(self):
        return self.estado == self.BORRADOR

    def parrafos(self):
        return [p.strip() for p in self.cuerpo.replace('\r\n', '\n').split('\n\n') if p.strip()]

    def contadores(self):
        cuenta = {e: 0 for e, _ in DestinatarioMasivo.ESTADOS}
        for fila in self.destinatarios.values('estado').annotate(n=models.Count('id')):
            cuenta[fila['estado']] = fila['n']
        cuenta['total'] = sum(v for k, v in cuenta.items() if k != 'total')
        cuenta['procesados'] = cuenta['total'] - cuenta[DestinatarioMasivo.PENDIENTE] \
            - cuenta[DestinatarioMasivo.ENVIANDO]
        cuenta['porcentaje'] = round(100 * cuenta['procesados'] / cuenta['total']) if cuenta['total'] else 0
        return cuenta


class DestinatarioMasivo(models.Model):
    """Una persona dentro de un envío masivo, y qué pasó con su correo."""
    PENDIENTE = 'PENDIENTE'
    ENVIANDO = 'ENVIANDO'
    ENVIADO = 'ENVIADO'
    FALLIDO = 'FALLIDO'
    OMITIDO = 'OMITIDO'
    ESTADOS = [
        (PENDIENTE, 'Pendiente'),
        (ENVIANDO, 'Enviándose'),
        (ENVIADO, 'Enviado'),
        (FALLIDO, 'Falló'),
        (OMITIDO, 'Omitido (se dio de baja)'),
    ]

    envio = models.ForeignKey(EnvioMasivo, on_delete=models.CASCADE, related_name='destinatarios')
    email = models.EmailField()
    estado = models.CharField(max_length=10, choices=ESTADOS, default=PENDIENTE)
    error = models.CharField(max_length=300, blank=True)
    enviado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [('envio', 'email')]
        ordering = ['id']

    def __str__(self):
        return f'{self.email} · {self.estado}'


class AjustesCorreos(models.Model):
    """Pausa manual de los correos a clientes (Ajustes → Interruptores).

    El freno de siempre (settings.ENVIAR_CORREOS) se suelta solo cuando el sitio
    pasa a ingenioblocks.com. Esto permite mantenerlos en pausa después de eso:
    la tienda quiere que lo primero que reciban las familias sea su propio
    anuncio de la página nueva, no un aviso automático. Mientras esté en pausa
    solo le llegan correos al equipo. Ver comunicaciones.freno.
    """
    pausar_correos_a_clientes = models.BooleanField(default=False)
    cambiado_por = models.CharField(max_length=200, blank=True)
    cambiado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'ajustes de correos'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def obtener(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class CorreoPendiente(models.Model):
    """Un correo a un cliente que no salió (Gmail no respondió a tiempo).

    Antes se perdía: el 11-11-2026 los dos correos de la renovación de una
    familia fallaron por una demora momentánea de Gmail y nunca le llegaron.
    Ahora queda guardado tal cual (asunto, cuerpo, destinatario) y
    `reintentar_correos` lo vuelve a mandar cada 10 minutos, hasta 6 veces.
    """
    destinatarios = models.JSONField()
    asunto = models.CharField(max_length=300)
    texto = models.TextField()
    html = models.TextField()
    remitente = models.CharField(max_length=300, blank=True)
    responder_a = models.JSONField(default=list, blank=True)
    cabeceras = models.JSONField(default=dict, blank=True)
    plantilla = models.CharField(max_length=80, blank=True)
    intentos = models.PositiveSmallIntegerField(default=1)
    ultimo_error = models.CharField(max_length=300, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    enviado_en = models.DateTimeField(null=True, blank=True)

    INTENTOS_MAXIMOS = 6

    class Meta:
        ordering = ['creado']

    def __str__(self):
        return f'{self.plantilla} → {", ".join(self.destinatarios)}'
