"""Kits con código. Todo con el buzón de pruebas (mail.outbox): nada sale."""
import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import caches
from django.core.files.base import ContentFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import servicios as s
from .models import ALFABETO, CodigoKit, EnlaceKit, ManualKit, normalizar_codigo

User = get_user_model()
PDF = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF'

_TMP = tempfile.mkdtemp()


@override_settings(ENVIAR_CORREOS=True, PROTECTED_MEDIA_ROOT=_TMP, MEDIA_ROOT=_TMP, KIT_URL='')
class Base(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_TMP, ignore_errors=True)

    def setUp(self):
        # Los FileField con storage protegido fijan la carpeta al cargar el
        # modelo: override_settings no los mueve. Sin esto, los PDF de prueba
        # quedaban en el protected_media/ de verdad.
        from lms.models import Lesson
        for modelo, campo in ((ManualKit, 'pdf'), (Lesson, 'pdf_file')):
            st = modelo._meta.get_field(campo).storage
            antes = st._location
            st._location = _TMP
            st.__dict__.pop('base_location', None); st.__dict__.pop('location', None)
            def volver(st=st, antes=antes):
                st._location = antes
                st.__dict__.pop('base_location', None); st.__dict__.pop('location', None)
            self.addCleanup(volver)
        caches['alertas'].clear()
        mail.outbox.clear()
        self.lote = s.generar_lote('La Araucana', 5)
        self.c = self.lote.codigos.first()
        self.manual = ManualKit(numero='005', titulo='Caleidoscopio', orden=5)
        self.manual.pdf.save('cal.pdf', ContentFile(PDF), save=True)

    def url(self, c=None):
        return reverse('kits:codigo', args=[(c or self.c).codigo])

    def activar(self, cliente=None, correo='maria@correo.cl', c=None):
        return (cliente or self.client).post(self.url(c), {'email': correo, 'email2': correo})


class CodigosTests(Base):
    def test_lote_crea_codigos_unicos_y_legibles(self):
        lote = s.generar_lote('Otro', 200)
        codigos = list(lote.codigos.values_list('codigo', flat=True))
        self.assertEqual(len(set(codigos)), 200)
        for c in codigos:
            self.assertEqual(len(c), 8)
            self.assertTrue(set(c) <= set(ALFABETO))
        self.assertFalse(set('01OIL') & set(ALFABETO))

    def test_normalizar_acepta_guion_minusculas_y_espacios(self):
        self.assertEqual(normalizar_codigo(' k7p4-xm2q '), 'K7P4XM2Q')

    def test_link_con_guion_y_minusculas_redirige(self):
        r = self.client.get(f'/kit/{self.c.formateado.lower()}/')
        self.assertRedirects(r, self.url(), fetch_redirect_response=False)

    def test_codigo_que_no_existe(self):
        r = self.client.get('/kit/ZZZZZZZZ')
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, 'no existe', status_code=404)

    def test_probar_codigos_al_azar_se_corta(self):
        for _ in range(30):
            self.client.get('/kit/ZZZZZZZZ')
        self.assertEqual(self.client.get('/kit/ZZZZZZZY').status_code, 429)


class ActivarTests(Base):
    def test_primera_vez_pide_el_correo(self):
        r = self.client.get(self.url())
        self.assertContains(r, self.c.formateado)
        self.assertContains(r, 'Activar mis manuales')

    def test_activar_liga_el_correo_entra_y_manda_bienvenida(self):
        r = self.activar()
        self.assertRedirects(r, reverse('kits:biblioteca') + '?nuevo=1', fetch_redirect_response=False)
        self.c.refresh_from_db()
        self.assertEqual(self.c.email, 'maria@correo.cl')
        self.assertIsNotNone(self.c.activado_en)
        self.assertEqual([m.to for m in mail.outbox], [['maria@correo.cl']])
        r = self.client.get(reverse('kits:biblioteca'))
        self.assertContains(r, 'Caleidoscopio')

    def test_la_casilla_de_novedades_viene_marcada_y_se_respeta_si_la_desmarcan(self):
        r = self.client.get(self.url())
        self.assertContains(r, 'name="novedades" value="1" checked')
        self.activar()                      # sin mandar la casilla = la desmarcó
        self.c.refresh_from_db()
        self.assertFalse(self.c.acepta_novedades)
        otro = self.lote.codigos.exclude(pk=self.c.pk).first()
        Client().post(self.url(otro), {'email': 'pia@correo.cl', 'email2': 'pia@correo.cl', 'novedades': '1'})
        otro.refresh_from_db()
        self.assertTrue(otro.acepta_novedades)
        self.assertIsNotNone(otro.novedades_aceptadas_en)

    def test_los_dos_correos_tienen_que_coincidir(self):
        r = self.client.post(self.url(), {'email': 'maria@correo.cl', 'email2': 'marai@correo.cl'})
        self.assertContains(r, 'no son iguales')
        self.c.refresh_from_db()
        self.assertEqual(self.c.email, '')

    def test_correo_invalido(self):
        r = self.client.post(self.url(), {'email': 'maria', 'email2': 'maria'})
        self.assertContains(r, 'Revisa el correo')

    def test_volver_a_escanear_en_el_mismo_celular_entra_directo(self):
        self.activar()
        r = self.client.get(self.url())
        self.assertRedirects(r, reverse('kits:biblioteca'), fetch_redirect_response=False)

    def test_otro_celular_con_el_mismo_qr_no_entra(self):
        self.activar()
        otro = Client()
        r = otro.get(self.url())
        self.assertContains(r, 'ya está activado')
        self.assertContains(r, 'm•••••@correo.cl')
        self.assertNotContains(r, 'maria@correo.cl')
        self.assertRedirects(otro.get(reverse('kits:biblioteca')), reverse('kits:inicio'), fetch_redirect_response=False)
        # tampoco lo puede activar con su correo
        self.activar(otro, 'intruso@correo.cl')
        self.c.refresh_from_db()
        self.assertEqual(self.c.email, 'maria@correo.cl')

    def test_el_otro_celular_puede_pedir_el_link_pero_le_llega_a_la_duena(self):
        self.activar()
        mail.outbox.clear()
        otro = Client()
        r = otro.post(self.url(), {'accion': 'enlace'})
        self.assertContains(r, 'revisa tu correo')
        self.assertEqual([m.to for m in mail.outbox], [['maria@correo.cl']])
        self.assertRedirects(otro.get(reverse('kits:biblioteca')), reverse('kits:inicio'), fetch_redirect_response=False)


class EntrarConCorreoTests(Base):
    def setUp(self):
        super().setUp()
        s.activar(self.c, 'maria@correo.cl')
        mail.outbox.clear()

    def _link(self):
        texto = mail.outbox[-1].body
        return texto[texto.index('/kit/entrar/'):].split()[0]

    def test_pedir_link_y_entrar(self):
        r = self.client.post(reverse('kits:inicio'), {'email': 'MARIA@correo.cl '})
        self.assertContains(r, 'revisa tu correo')
        self.assertEqual(mail.outbox[0].to, ['maria@correo.cl'])
        link = self._link()
        self.assertContains(self.client.get(link), 'Entrar a mis manuales')   # abrirlo no lo gasta
        r = self.client.post(link)
        self.assertRedirects(r, reverse('kits:biblioteca'), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse('kits:biblioteca')), 'Caleidoscopio')

    def test_el_link_sirve_una_sola_vez(self):
        self.client.post(reverse('kits:inicio'), {'email': 'maria@correo.cl'})
        link = self._link()
        self.client.post(link)
        otro = Client()
        r = otro.post(link)
        self.assertContains(r, 'ya no sirve')

    def test_el_link_vence(self):
        self.client.post(reverse('kits:inicio'), {'email': 'maria@correo.cl'})
        EnlaceKit.objects.update(expira_en=timezone.now() - timedelta(minutes=1))
        self.assertContains(self.client.post(self._link()), 'ya no sirve')

    def test_correo_sin_kit_responde_igual_y_no_manda_nada(self):
        r = self.client.post(reverse('kits:inicio'), {'email': 'nadie@correo.cl'})
        self.assertContains(r, 'revisa tu correo')
        self.assertEqual(len(mail.outbox), 0)

    def test_no_se_puede_llenar_a_alguien_de_correos(self):
        for _ in range(8):
            self.client.post(reverse('kits:inicio'), {'email': 'maria@correo.cl'})
        self.assertEqual(len(mail.outbox), 4)

    # --- El folleto es la llave: código + correo entra al tiro, sin link ---

    def test_otro_celular_escanea_su_qr_y_entra_con_el_correo(self):
        r = self.client.post(self.url(), {'accion': 'entrar', 'email': ' Maria@Correo.cl'})
        self.assertRedirects(r, reverse('kits:biblioteca'), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse('kits:biblioteca')), 'Caleidoscopio')
        self.assertEqual(len(mail.outbox), 0)

    def test_con_otro_correo_no_entra(self):
        r = self.client.post(self.url(), {'accion': 'entrar', 'email': 'otra@correo.cl'})
        self.assertContains(r, 'no es el que se usó')
        self.assertRedirects(self.client.get(reverse('kits:biblioteca')), reverse('kits:inicio'), fetch_redirect_response=False)

    def test_no_se_pueden_probar_correos_con_un_qr_ajeno(self):
        for i in range(6):
            self.client.post(self.url(), {'accion': 'entrar', 'email': f'prueba{i}@correo.cl'})
        # ni siquiera con el correo correcto, hasta que pase la hora
        r = self.client.post(self.url(), {'accion': 'entrar', 'email': 'maria@correo.cl'})
        self.assertContains(r, 'demasiados intentos')

    def test_desde_el_inicio_un_solo_camino_para_un_kit_ya_activado(self):
        """Escribir el código lleva a la misma página que el QR: ahí pide el correo."""
        r = self.client.post(reverse('kits:inicio'), {'codigo': self.c.formateado.lower()}, follow=True)
        self.assertContains(r, '¿Es tu kit?')
        r = self.client.post(self.url(), {'accion': 'entrar', 'email': 'maria@correo.cl'})
        self.assertRedirects(r, reverse('kits:biblioteca'), fetch_redirect_response=False)

    def test_desde_el_inicio_un_codigo_nuevo_va_a_activarse(self):
        otro = self.lote.codigos.exclude(pk=self.c.pk).first()
        r = self.client.post(reverse('kits:inicio'), {'codigo': otro.codigo}, follow=True)
        self.assertContains(r, 'email2')

    def test_el_inicio_ya_no_tiene_pestanas(self):
        r = self.client.get(reverse('kits:inicio'))
        self.assertNotContains(r, 'Es mi primera vez')
        self.assertContains(r, 'Escribe el código de tu folleto')

    def test_escribir_el_codigo_a_mano(self):
        r = self.client.post(reverse('kits:inicio'), {'codigo': self.c.formateado.lower()})
        self.assertRedirects(r, self.url(), fetch_redirect_response=False)


class DescargarTests(Base):
    def test_sin_acceso_no_descarga(self):
        r = self.client.get(reverse('kits:ver', args=[self.manual.pk]))
        self.assertRedirects(r, reverse('kits:inicio'), fetch_redirect_response=False)

    def test_abre_el_pdf_en_el_navegador_y_cuenta(self):
        self.activar()
        r = self.client.get(reverse('kits:ver', args=[self.manual.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b''.join(r.streaming_content), PDF)
        self.assertTrue(r['Content-Disposition'].startswith('inline'))
        self.assertIn('005 Caleidoscopio', r['Content-Disposition'])
        self.c.refresh_from_db()
        self.assertEqual(self.c.descargas, 1)

    def test_manual_escondido_no_aparece_ni_se_descarga(self):
        self.activar()
        ManualKit.objects.filter(pk=self.manual.pk).update(activo=False)
        self.assertNotContains(self.client.get(reverse('kits:biblioteca')), 'Caleidoscopio')
        self.assertEqual(self.client.get(reverse('kits:ver', args=[self.manual.pk])).status_code, 404)

    def test_el_pdf_no_queda_en_una_carpeta_publica(self):
        from django.core.files.storage import default_storage
        from lms.models import protected_storage
        self.assertIsNot(ManualKit._meta.get_field('pdf').storage, default_storage)
        self.assertIs(ManualKit._meta.get_field('pdf')._storage_callable, protected_storage)

    def test_salir(self):
        self.activar()
        self.client.post(reverse('kits:salir'))
        self.assertRedirects(self.client.get(reverse('kits:biblioteca')), reverse('kits:inicio'), fetch_redirect_response=False)


class PanelTests(Base):
    def setUp(self):
        super().setUp()
        self.jefa = User.objects.create_user(username='jefa@ib.cl', email='jefa@ib.cl', is_staff=True)
        self.client.force_login(self.jefa)

    def test_solo_el_equipo(self):
        cliente = Client()
        for nombre, args in [('kits', []), ('kit_lote', [self.lote.pk]), ('kit_lote_stickers', [self.lote.pk]),
                             ('kit_lote_planilla', [self.lote.pk]), ('kit_manuales', [])]:
            r = cliente.get(reverse(f'panel:{nombre}', args=args))
            self.assertEqual(r.status_code, 302, nombre)

    def test_crear_lote_desde_el_panel(self):
        r = self.client.post(reverse('panel:kit_lote_nuevo'), {'nombre': 'Araucana dic', 'cantidad': 100})
        lote = self.lote.__class__.objects.get(nombre='Araucana dic')
        self.assertRedirects(r, reverse('panel:kit_lote', args=[lote.pk]), fetch_redirect_response=False)
        self.assertEqual(lote.codigos.count(), 100)

    def test_no_mas_de_500_por_lote(self):
        r = self.client.post(reverse('panel:kit_lote_nuevo'), {'nombre': 'x', 'cantidad': 5000})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(self.lote.__class__.objects.filter(nombre='x').exists())

    def test_stickers_con_qr_que_apunta_al_codigo(self):
        r = self.client.get(reverse('panel:kit_lote_stickers', args=[self.lote.pk]))
        self.assertContains(r, '<svg', count=5)
        self.assertContains(r, self.c.formateado)

    def test_stickers_solo_los_sin_usar(self):
        s.activar(self.c, 'maria@correo.cl')
        r = self.client.get(reverse('panel:kit_lote_stickers', args=[self.lote.pk]))
        self.assertContains(r, '<svg', count=4)
        self.assertNotContains(r, self.c.formateado)

    def test_planilla(self):
        s.activar(self.c, 'maria@correo.cl')
        r = self.client.get(reverse('panel:kit_lote_planilla', args=[self.lote.pk]))
        texto = r.content.decode('utf-8-sig')
        self.assertIn(self.c.formateado, texto)
        self.assertIn('maria@correo.cl', texto)
        self.assertIn(f'/kit/{self.c.codigo}', texto)

    def test_desactivar_corta_el_acceso_del_celular(self):
        cliente = Client()
        self.activar(cliente)
        self.client.post(reverse('panel:kit_codigo_accion', args=[self.c.pk]), {'accion': 'desactivar'})
        self.assertRedirects(cliente.get(reverse('kits:biblioteca')), reverse('kits:inicio'), fetch_redirect_response=False)
        self.assertContains(cliente.get(self.url()), 'desactivado')

    def test_desactivar_todo_el_lote_y_reactivarlo(self):
        cliente = Client()
        self.activar(cliente)
        perdido = self.lote.codigos.exclude(pk=self.c.pk).first()
        self.client.post(reverse('panel:kit_codigo_accion', args=[perdido.pk]), {'accion': 'desactivar'})

        self.client.post(reverse('panel:kit_lote_accion', args=[self.lote.pk]), {'accion': 'desactivar'})
        self.assertFalse(self.lote.codigos.filter(desactivado=False).exists())
        self.assertRedirects(cliente.get(reverse('kits:biblioteca')), reverse('kits:inicio'), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse('panel:kit_lote', args=[self.lote.pk])), 'Este lote está desactivado')

        self.client.post(reverse('panel:kit_lote_accion', args=[self.lote.pk]), {'accion': 'reactivar'})
        self.c.refresh_from_db(); perdido.refresh_from_db()
        self.assertFalse(self.c.desactivado)
        # el que se apagó aparte (caja perdida) no revive con el lote
        self.assertTrue(perdido.desactivado)
        self.assertEqual(self.lote.codigos.filter(desactivado=True).count(), 1)
        # la dueña vuelve a entrar, pero con link nuevo: el acceso viejo del celular no revive
        self.assertRedirects(cliente.get(reverse('kits:biblioteca')), reverse('kits:inicio'), fetch_redirect_response=False)

    def test_desactivar_lote_solo_por_post(self):
        r = self.client.get(reverse('panel:kit_lote_accion', args=[self.lote.pk]) + '?accion=desactivar')
        self.assertEqual(r.status_code, 405)
        self.assertFalse(self.lote.codigos.filter(desactivado=True).exists())

    def test_cambiar_correo(self):
        cliente = Client()
        self.activar(cliente, 'mraia@correo.cl')
        self.client.post(reverse('panel:kit_codigo_accion', args=[self.c.pk]), {'accion': 'correo', 'email': 'maria@correo.cl'})
        self.c.refresh_from_db()
        self.assertEqual(self.c.email, 'maria@correo.cl')
        # el celular que entró con el correo mal escrito tiene que volver a entrar
        self.assertRedirects(cliente.get(reverse('kits:biblioteca')), reverse('kits:inicio'), fetch_redirect_response=False)

    def test_dejar_sin_usar(self):
        s.activar(self.c, 'maria@correo.cl')
        self.client.post(reverse('panel:kit_codigo_accion', args=[self.c.pk]), {'accion': 'liberar'})
        self.c.refresh_from_db()
        self.assertEqual(self.c.estado, CodigoKit.SIN_USAR)

    def test_manuales_crear_y_validar_pdf(self):
        r = self.client.post(reverse('panel:kit_manual_nuevo'), {'numero': '010', 'titulo': 'Pozo', 'orden': 10, 'activo': 'on'})
        self.assertContains(r, 'Sube el PDF')
        from django.core.files.uploadedfile import SimpleUploadedFile
        r = self.client.post(reverse('panel:kit_manual_nuevo'), {
            'numero': '010', 'titulo': 'Pozo', 'orden': 10, 'activo': 'on',
            'pdf': SimpleUploadedFile('pozo.pdf', PDF, content_type='application/pdf')})
        self.assertRedirects(r, reverse('panel:kit_manuales'), fetch_redirect_response=False)
        self.assertTrue(ManualKit.objects.filter(titulo='Pozo').exclude(pdf='').exists())

    def test_traer_manuales_del_aula(self):
        from lms.models import Course, Lesson
        curso = Course.objects.create(title='007 - Perforador Minero', slug='perforador')
        l = Lesson(course=curso, title='Material', lesson_type='PDF')
        l.pdf_file.save('perf.pdf', ContentFile(PDF), save=True)
        Course.objects.create(title='Bienvenida', slug='bienvenida', cuenta_como_desafio=False)
        self.client.post(reverse('panel:kit_manuales_traer'))
        m = ManualKit.objects.get(curso_origen=curso)
        self.assertEqual((m.numero, m.titulo, m.orden), ('007', 'Perforador Minero', 7))
        with m.pdf.open('rb') as f:
            self.assertEqual(f.read(), PDF)
        self.assertNotEqual(m.pdf.name, l.pdf_file.name)          # copia, no el mismo archivo
        self.client.post(reverse('panel:kit_manuales_traer'))     # no se repite
        self.assertEqual(ManualKit.objects.filter(curso_origen=curso).count(), 1)
        self.assertFalse(ManualKit.objects.filter(titulo='Bienvenida').exists())

    def test_ver_el_qr_de_un_codigo(self):
        r = self.client.get(reverse('panel:kit_codigo_qr', args=[self.c.pk]))
        self.assertEqual(r['Content-Type'], 'image/svg+xml')
        self.assertIn(b'<svg', r.content)
        self.assertNotIn('attachment', r.get('Content-Disposition', ''))
        r = self.client.get(reverse('panel:kit_codigo_qr', args=[self.c.pk]) + '?descargar=1')
        self.assertIn(f'QR-{self.c.formateado}.svg', r['Content-Disposition'])
        self.assertEqual(Client().get(reverse('panel:kit_codigo_qr', args=[self.c.pk])).status_code, 302)

    def test_el_lote_muestra_el_qr_de_cada_codigo(self):
        r = self.client.get(reverse('panel:kit_lote', args=[self.lote.pk]))
        for c in self.lote.codigos.all():
            self.assertContains(r, reverse('panel:kit_codigo_qr', args=[c.pk]))
        s.activar(self.c, 'maria@correo.cl')                 # también los ya usados
        self.assertContains(self.client.get(reverse('panel:kit_lote', args=[self.lote.pk])),
                            reverse('panel:kit_codigo_qr', args=[self.c.pk]))

    def test_clientes_del_kit(self):
        s.activar(self.c, 'maria@correo.cl', acepta_novedades=True)
        otro = self.lote.codigos.exclude(pk=self.c.pk).first()
        s.activar(otro, 'pia@correo.cl')
        r = self.client.get(reverse('panel:kit_clientes'))
        self.assertContains(r, 'maria@correo.cl')
        self.assertContains(r, 'pia@correo.cl')
        r = self.client.get(reverse('panel:kit_clientes') + '?novedades=1')
        self.assertContains(r, 'maria@correo.cl')
        self.assertNotContains(r, 'pia@correo.cl')
        texto = self.client.get(reverse('panel:kit_clientes_planilla')).content.decode('utf-8-sig')
        self.assertIn('maria@correo.cl', texto)
        self.assertEqual(Client().get(reverse('panel:kit_clientes')).status_code, 302)

    def test_correo_masivo_a_compradores_del_kit_solo_los_que_aceptaron(self):
        from comunicaciones import envio as masivos
        from comunicaciones.models import EnvioMasivo
        s.activar(self.c, 'maria@correo.cl', acepta_novedades=True)
        otros = list(self.lote.codigos.exclude(pk=self.c.pk)[:2])
        s.activar(otros[0], 'pia@correo.cl')                                 # no aceptó
        s.activar(otros[1], 'jose@correo.cl', acepta_novedades=True)
        otros[1].refresh_from_db(); otros[1].desactivado = True; otros[1].save()   # desactivado
        self.assertEqual(masivos.correos_de_la_audiencia(EnvioMasivo.KITS), ['maria@correo.cl'])
        self.assertNotIn('maria@correo.cl', masivos.correos_de_la_audiencia(EnvioMasivo.TODOS))
        self.assertEqual(len(mail.outbox), 0)

    def test_el_menu_tiene_kits(self):
        self.assertContains(self.client.get(reverse('panel:kits')), 'Kits promoción')


@override_settings(ENVIAR_CORREOS=False)
class FrenoTests(Base):
    def test_con_el_freno_no_sale_ningun_correo_a_clientes(self):
        self.activar()
        self.client.post(reverse('kits:inicio'), {'email': 'maria@correo.cl'})
        self.assertEqual(len(mail.outbox), 0)
