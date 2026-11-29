"""Portada → Ventana promocional (catalog.models.VentanaPromo y panel/promos.py)."""
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from catalog.models import VentanaPromo
from catalog.plantillas_promo import PLANTILLAS


def _ventana(**kw):
    datos = {'nombre': 'Navidad 2026', 'titulo': 'Regala ingenio', 'activa': True}
    datos.update(kw)
    return VentanaPromo.objects.create(**datos)


class VentanaPromoTests(TestCase):
    def test_se_ve_una_a_la_vez(self):
        a = _ventana(nombre='A')
        b = _ventana(nombre='B')
        a.refresh_from_db()
        self.assertFalse(a.activa)
        self.assertEqual(VentanaPromo.la_que_se_ve(), b)

    def test_fechas(self):
        v = _ventana(desde=timezone.now() + timedelta(days=2))
        self.assertEqual(v.estado, 'programada')
        self.assertIsNone(VentanaPromo.la_que_se_ve())
        v.desde, v.hasta = None, timezone.now() - timedelta(minutes=1)
        v.save()
        self.assertEqual(v.estado, 'terminada')
        self.assertIsNone(VentanaPromo.la_que_se_ve())

    def test_la_api_entrega_la_que_se_ve(self):
        self.assertEqual(self.client.get('/api/catalog/ventana/').json(), {})
        _ventana(contenido_html='<p>Hola</p>', boton_texto='Ver', boton_url='/#kits')
        r = self.client.get('/api/catalog/ventana/').json()
        self.assertEqual(r['titulo'], 'Regala ingenio')
        self.assertEqual(r['html'], '<p>Hola</p>')
        self.assertEqual(r['frecuencia'], VentanaPromo.UNA_VEZ_AL_DIA)

    def test_apagada_no_sale(self):
        _ventana(activa=False)
        self.assertEqual(self.client.get('/api/catalog/ventana/').json(), {})

    def test_editarla_sube_la_version(self):
        v = _ventana()
        v.titulo = 'Otro'
        v.save()
        self.assertEqual(v.version, 2)


class PanelVentanaPromoTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user(username='j@ib.cl', email='j@ib.cl', is_staff=True))

    def _datos(self, **kw):
        d = {'nombre': 'Navidad', 'titulo': 'Regala ingenio', 'contenido_html': '<p>Hola</p>',
             'boton_texto': 'Ver', 'boton_url': '/#kits', 'color_fondo': '#0f5132',
             'color_fondo2': '#7a1020', 'color_acento': '#ffcb00', 'frecuencia': 'dia', 'activa': 'on'}
        d.update(kw)
        return d

    def test_las_pantallas_cargan_con_las_plantillas(self):
        self.assertEqual(self.client.get(reverse('panel:promos')).status_code, 200)
        r = self.client.get(reverse('panel:promo_nueva'))
        for p in PLANTILLAS:
            self.assertContains(r, p['nombre'])

    def test_guardar_limpia_el_html(self):
        self.client.post(reverse('panel:promo_nueva'),
                         self._datos(contenido_html='<p onclick="x()">Hola</p><script>alert(1)</script>'))
        v = VentanaPromo.objects.get()
        self.assertEqual(v.contenido_html, '<p>Hola</p>')
        self.assertTrue(v.activa)

    def test_boton_a_medias_no(self):
        r = self.client.post(reverse('panel:promo_nueva'), self._datos(boton_url=''))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(VentanaPromo.objects.exists())

    def test_enlace_raro_no(self):
        self.client.post(reverse('panel:promo_nueva'), self._datos(boton_url='javascript:alert(1)'))
        self.assertFalse(VentanaPromo.objects.exists())

    def test_prender_y_apagar(self):
        v = _ventana(activa=False)
        self.client.post(reverse('panel:promo_prender', args=[v.pk]))
        v.refresh_from_db()
        self.assertTrue(v.activa)
        self.client.post(reverse('panel:promo_prender', args=[v.pk]))
        v.refresh_from_db()
        self.assertFalse(v.activa)

    def test_solo_el_equipo(self):
        self.client.logout()
        self.assertNotEqual(self.client.get(reverse('panel:promos')).status_code, 200)


class OfertaYVistaPreviaTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user(username='k@ib.cl', email='k@ib.cl', is_staff=True))

    def _datos(self, **kw):
        d = {'nombre': 'Navidad', 'titulo': 'Regala ingenio', 'oferta': '20% OFF', 'contenido_html': '<p>Hola</p>',
             'boton_texto': 'Ver', 'boton_url': '/#kits', 'color_fondo': '#b91c1c', 'color_fondo2': '#14532d',
             'frecuencia': 'dia'}
        d.update(kw)
        return d

    def test_no_deja_prometer_un_cupon_que_no_existe(self):
        r = self.client.post(reverse('panel:promo_nueva'), self._datos(cupon='NAVIDAD20'))
        self.assertContains(r, 'no existe')
        self.assertFalse(VentanaPromo.objects.exists())
        from payments.models import Coupon
        Coupon.objects.create(code='NAVIDAD20', value=20)
        self.client.post(reverse('panel:promo_nueva'), self._datos(cupon='navidad20'))
        self.assertEqual(VentanaPromo.objects.get().cupon, 'NAVIDAD20')

    def test_cuenta_regresiva_necesita_fecha(self):
        r = self.client.post(reverse('panel:promo_nueva'), self._datos(mostrar_contador='on'))
        self.assertContains(r, 'cuenta regresiva')
        self.assertFalse(VentanaPromo.objects.exists())

    def test_la_api_entrega_la_cuenta_solo_si_se_pidio(self):
        hasta = timezone.now() + timedelta(days=3)
        _ventana(hasta=hasta, mostrar_contador=True, oferta='20% OFF')
        r = self.client.get('/api/catalog/ventana/').json()
        self.assertEqual(r['oferta'], '20% OFF')
        self.assertIsNotNone(r['termina'])

    def test_ver_en_la_portada_aunque_este_apagada(self):
        from panel.promos import url_vista
        v = _ventana(activa=False)
        r = self.client.get(reverse('panel:promo_edit', args=[v.pk]))
        self.assertContains(r, 'Ver en la portada')
        firma = url_vista(v).split('vista_promo=')[1]
        self.client.logout()
        datos = self.client.get('/api/catalog/ventana/', {'vista': firma}).json()
        self.assertEqual(datos['id'], v.pk)
        self.assertTrue(datos['vista'])
        # una firma inventada no muestra nada
        self.assertEqual(self.client.get('/api/catalog/ventana/', {'vista': 'x'}).json(), {})

    def test_el_estilo_del_panel_es_el_mismo_de_la_portada(self):
        from pathlib import Path
        from django.conf import settings
        base = Path(settings.BASE_DIR)
        sitio = (base / 'frontend/src/components/VentanaPromo.css').read_text(encoding='utf-8')
        panel = (base / 'panel/static/panel/ventana-promo.css').read_text(encoding='utf-8')
        self.assertEqual(sitio, panel, 'Copia frontend/src/components/VentanaPromo.css a panel/static/panel/ventana-promo.css')


class AcomodoYFondoTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user(username='m@ib.cl', email='m@ib.cl', is_staff=True))

    def test_guarda_el_acomodo_y_el_fondo_dentro_de_limites(self):
        self.client.post(reverse('panel:promo_nueva'), {
            'nombre': 'X', 'titulo': 'T', 'color_fondo': '#b91c1c', 'color_fondo2': '#14532d', 'frecuencia': 'dia',
            'imagen_x': '12.5', 'imagen_y': '999', 'imagen_escala': '1.4',
            'fondo_tipo': 'solido', 'fondo_puntos': '', 'fondo_marco': 'on'})
        v = VentanaPromo.objects.get()
        self.assertEqual((v.imagen_x, v.imagen_y, v.imagen_escala), (12.5, 60, 1.4))
        self.assertEqual(v.fondo_tipo, 'solido')
        self.assertFalse(v.fondo_puntos)
        self.assertTrue(v.fondo_marco)
        v.activa = True
        v.save()
        r = self.client.get('/api/catalog/ventana/').json()
        self.assertEqual((r['fondo_tipo'], r['imagen_y']), ('solido', 60))

    def test_un_tipo_de_fondo_raro_no_se_guarda(self):
        r = self.client.post(reverse('panel:promo_nueva'), {
            'nombre': 'X', 'titulo': 'T', 'color_fondo': '#b91c1c', 'color_fondo2': '#14532d',
            'frecuencia': 'dia', 'fondo_tipo': '<script>'})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(VentanaPromo.objects.exists())

    def test_sin_tipo_de_fondo_queda_el_diagonal(self):
        self.client.post(reverse('panel:promo_nueva'), {
            'nombre': 'X', 'titulo': 'T', 'color_fondo': '#b91c1c', 'color_fondo2': '#14532d', 'frecuencia': 'dia'})
        self.assertEqual(VentanaPromo.objects.get().fondo_tipo, 'diagonal')


class StickersTests(TestCase):
    """Emojis y textos sobre el panel de color: se mueven, agrandan, giran y se agregan."""

    def setUp(self):
        self.client.force_login(User.objects.create_user(username='s@ib.cl', email='s@ib.cl', is_staff=True))

    def _guardar(self, stickers):
        import json
        self.client.post(reverse('panel:promo_nueva'), {
            'nombre': 'X', 'titulo': 'T', 'color_fondo': '#b91c1c', 'color_fondo2': '#14532d',
            'frecuencia': 'dia', 'stickers': json.dumps(stickers)})
        return VentanaPromo.objects.get()

    def test_guarda_varios_y_los_deja_dentro_del_panel(self):
        v = self._guardar([
            {'tipo': 'emoji', 'valor': '🎄', 'x': 15, 'y': 12, 'tam': 13, 'giro': -10},
            {'tipo': 'texto', 'valor': '20% OFF', 'x': 150, 'y': -4, 'tam': 99, 'giro': 400},
        ])
        self.assertEqual(len(v.stickers), 2)
        self.assertEqual(v.stickers[1], {'tipo': 'texto', 'valor': '20% OFF', 'x': 100, 'y': 0, 'tam': 40, 'giro': 180})

    def test_descarta_lo_que_no_es_un_sticker(self):
        v = self._guardar([{'tipo': 'script', 'valor': 'x'}, {'tipo': 'emoji', 'valor': ''}, 'hola',
                           {'tipo': 'texto', 'valor': 'Un texto demasiado largo para un sello de oferta'}])
        self.assertEqual(len(v.stickers), 1)
        self.assertEqual(len(v.stickers[0]['valor']), 30)

    def test_tope_de_stickers(self):
        from panel.promos import MAX_STICKERS
        v = self._guardar([{'tipo': 'emoji', 'valor': '⭐', 'x': 1, 'y': 1, 'tam': 5}] * (MAX_STICKERS + 5))
        self.assertEqual(len(v.stickers), MAX_STICKERS)

    def test_la_api_los_entrega(self):
        v = self._guardar([{'tipo': 'emoji', 'valor': '🎃', 'x': 50, 'y': 50, 'tam': 10, 'giro': 0}])
        v.activa = True
        v.save()
        self.assertEqual(self.client.get('/api/catalog/ventana/').json()['stickers'][0]['valor'], '🎃')

    def test_cada_plantilla_trae_sus_stickers(self):
        from catalog.plantillas_promo import PLANTILLAS
        for p in PLANTILLAS:
            self.assertTrue(p['stickers'], p['clave'])
            self.assertNotIn('adorno', p)


class FondoPropioTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user(username='f@ib.cl', email='f@ib.cl', is_staff=True))
        self.datos = {'nombre': 'X', 'titulo': 'T', 'color_fondo': '#b91c1c', 'color_fondo2': '#14532d', 'frecuencia': 'dia'}

    def _imagen(self):
        import io as _io
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image
        b = _io.BytesIO()
        Image.new('RGB', (20, 20), '#590599').save(b, 'PNG')
        return SimpleUploadedFile('diseno.png', b.getvalue(), content_type='image/png')

    def test_imagen_propia_sin_subirla_no_se_guarda(self):
        r = self.client.post(reverse('panel:promo_nueva'), {**self.datos, 'fondo_tipo': 'imagen'})
        self.assertContains(r, 'sube la imagen')
        self.assertFalse(VentanaPromo.objects.exists())

    def test_imagen_propia_y_sin_imagen_principal(self):
        import tempfile
        from django.test import override_settings
        with tempfile.TemporaryDirectory() as carpeta, override_settings(MEDIA_ROOT=carpeta):
            self.client.post(reverse('panel:promo_nueva'), {
                **self.datos, 'fondo_tipo': 'imagen', 'fondo_imagen': self._imagen()})
            v = VentanaPromo.objects.get()
            self.assertTrue(v.fondo_imagen)
            self.assertFalse(v.mostrar_imagen)       # el interruptor no llegó marcado
            v.activa = True
            v.save()
            r = self.client.get('/api/catalog/ventana/').json()
            self.assertEqual(r['fondo_tipo'], 'imagen')
            self.assertIn('/promos/', r['fondo_imagen'])
            self.assertFalse(r['mostrar_imagen'])
