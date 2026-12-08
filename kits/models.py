"""Kits con código: acceso a los manuales en PDF SIN la plataforma (LMS).

Es para los kits que se venden por convenios (La Araucana): cada caja trae un
folleto con un QR único. Quien lo escanea activa el acceso con su correo y
descarga los manuales cuando quiera. Es un sistema aparte a propósito: no crea
cuentas de alumno, no usa membresías ni el Aula, y sus manuales son propios
(se pueden traer una vez desde el Aula y después se manejan por separado).
"""
from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models

from lms.models import protected_storage

# Sin 0/O, 1/I/L ni U/V: que se pueda copiar a mano sin confundir letras.
ALFABETO = 'ABCDEFGHJKMNPQRSTWXYZ23456789'
LARGO_CODIGO = 8


def normalizar_codigo(texto):
    """'k7p4-xm2q ' -> 'K7P4XM2Q'. Lo que no puede ser parte de un código se
    descarta, así que un guion o un espacio de más no impiden entrar."""
    return ''.join(c for c in (texto or '').upper() if c in ALFABETO)


class ManualKit(models.Model):
    numero = models.CharField('N.º del modelo', max_length=10, blank=True,
                              help_text='Ej. 005. Se muestra antes del nombre.')
    titulo = models.CharField('Nombre', max_length=150)
    portada = models.FileField(
        'Portada', upload_to='kits/portadas/', blank=True,
        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])],
        help_text='JPG, PNG o WEBP, horizontal (16:9). Es pública: no pongas nada privado.')
    # Fuera de media/: solo sale por la vista que revisa el acceso del kit.
    pdf = models.FileField(
        'Manual en PDF', storage=protected_storage, upload_to='kits/manuales/', blank=True,
        validators=[FileExtensionValidator(['pdf'])])
    orden = models.PositiveIntegerField('Orden', default=0)
    activo = models.BooleanField('Visible', default=True,
                                 help_text='Apágalo para esconderlo sin borrarlo.')
    # De qué curso del Aula se copió, si se copió. Solo sirve para no traerlo dos veces.
    curso_origen = models.ForeignKey('lms.Course', null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name='+')
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['orden', 'numero', 'id']
        verbose_name = 'manual del kit'
        verbose_name_plural = 'manuales del kit'

    def __str__(self):
        return f'{self.numero} · {self.titulo}' if self.numero else self.titulo

    def nombre_archivo(self):
        base = f'Ingenio Blocks - {self.numero} {self.titulo}' if self.numero else f'Ingenio Blocks - {self.titulo}'
        return ''.join(c for c in base if c not in '\\/:*?"<>|') + '.pdf'


class LoteKit(models.Model):
    nombre = models.CharField('Nombre del lote', max_length=120,
                              help_text='Para reconocerlo. Ej. «La Araucana · noviembre 2026».')
    creado_en = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['-creado_en']
        verbose_name = 'lote de códigos'
        verbose_name_plural = 'lotes de códigos'

    def __str__(self):
        return self.nombre


class CodigoKit(models.Model):
    SIN_USAR, ACTIVADO, DESACTIVADO = 'SIN_USAR', 'ACTIVADO', 'DESACTIVADO'

    lote = models.ForeignKey(LoteKit, on_delete=models.CASCADE, related_name='codigos')
    codigo = models.CharField(max_length=LARGO_CODIGO, unique=True)
    email = models.EmailField(blank=True)
    activado_en = models.DateTimeField(null=True, blank=True)
    ultima_visita = models.DateTimeField(null=True, blank=True)
    descargas = models.PositiveIntegerField(default=0)
    # La casilla de la activación (viene marcada; la persona la puede
    # desmarcar). Queda la fecha en que aceptó. Todo correo de promociones
    # trae el enlace para darse de baja.
    acepta_novedades = models.BooleanField('Acepta novedades', default=False)
    novedades_aceptadas_en = models.DateTimeField(null=True, blank=True)
    desactivado = models.BooleanField(default=False)
    # Lo apagó el botón «Desactivar todo el lote» (no uno por uno): así
    # «Reactivar el lote» revive solo estos y no los que se apagaron aparte,
    # como el de una caja perdida.
    desactivado_con_lote = models.BooleanField(default=False)
    # Sube cada vez que el código cambia de dueño o se desactiva: los accesos
    # guardados en los celulares llevan la versión y dejan de servir solos.
    version = models.PositiveIntegerField(default=1)
    # La compra en la tienda que lo creó (kit del convenio con cupón). Vacío en
    # los códigos de sticker. Sirve de marca para no crearlo dos veces.
    orden = models.OneToOneField('payments.Order', null=True, blank=True,
                                 on_delete=models.SET_NULL, related_name='codigo_kit')
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        verbose_name = 'código de kit'
        verbose_name_plural = 'códigos de kit'

    def __str__(self):
        return self.formateado

    @property
    def formateado(self):
        return f'{self.codigo[:4]}-{self.codigo[4:]}'

    @property
    def estado(self):
        if self.desactivado:
            return self.DESACTIVADO
        return self.ACTIVADO if self.email else self.SIN_USAR

    @property
    def email_oculto(self):
        """m•••••@gmail.com: suficiente para que la dueña se reconozca."""
        if not self.email or '@' not in self.email:
            return ''
        usuario, dominio = self.email.split('@', 1)
        return f'{usuario[:1]}•••••@{dominio}'


class EnlaceKit(models.Model):
    """Link para entrar sin contraseña. Se guarda solo el hash: si alguien lee
    la base de datos no puede usar los links que estén vigentes."""
    codigo = models.ForeignKey(CodigoKit, on_delete=models.CASCADE, related_name='enlaces')
    token_hash = models.CharField(max_length=64, unique=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    expira_en = models.DateTimeField()
    usado_en = models.DateTimeField(null=True, blank=True)
