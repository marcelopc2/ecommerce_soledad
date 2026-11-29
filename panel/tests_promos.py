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
