"""Kit del convenio comprado en la tienda con un cupón único.
Todo con el buzón de pruebas (mail.outbox): nada sale."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from catalog.models import Product
from lms.models import Membership
from lms.services import grant_access_for_order
from payments import coupons
from payments.models import Coupon, Order

from . import servicios as s
from .models import CodigoKit

User = get_user_model()


@override_settings(ENVIAR_CORREOS=True, KIT_URL='https://ingenioblocks.com/kit')
class ConvenioBase(TestCase):
    def setUp(self):
        mail.outbox.clear()
        self.kit = Product.objects.create(name='Kit La Araucana', slug='kit-la-araucana',
                                          description='x', price=29990, solo_convenio=True)
        self.normal = Product.objects.create(name='Kit normal', slug='kit-normal',
                                             description='x', price=39990)
        self.lote = s.generar_cupones('La Araucana · dic', 3, self.kit)
        self.cupon = self.lote.cupones.first()

    def orden(self, cupon=None, email='ana@correo.cl', status='PAID', producto=None, hace=0):
        o = Order.objects.create(customer_email=email, total_amount=29990, status=status, coupon=cupon)
        o.products.set([producto or self.kit])
        if hace:
            Order.objects.filter(pk=o.pk).update(created_at=timezone.now() - timedelta(minutes=hace))
        return o


class CuponesTests(ConvenioBase):
    def test_lote_crea_cupones_de_un_uso_sin_descuento(self):
        self.assertEqual(self.lote.cupones.count(), 3)
        codigos = set(self.lote.cupones.values_list('code', flat=True))
        self.assertEqual(len(codigos), 3)
        for c in self.lote.cupones.all():
            self.assertEqual((c.max_uses, c.value, c.producto_id, c.ends_at), (1, 0, self.kit.id, None))
            self.assertEqual(len(c.code), s.LARGO_CUPON)

    def test_sirve_para_el_kit(self):
        self.assertEqual(coupons.revisar(self.cupon, 29990, 'ana@correo.cl', productos=[self.kit]), (0, None))
        self.assertIsNone(coupons.exige_cupon_de_convenio([self.kit], self.cupon))

    def test_no_sirve_para_otro_producto(self):
        _, error = coupons.revisar(self.cupon, 39990, productos=[self.normal])
        self.assertIn('solo para el kit', error)

    def test_un_solo_uso(self):
        self.orden(self.cupon)
        _, error = coupons.revisar(self.cupon, 29990, 'otra@correo.cl', productos=[self.kit])
        self.assertEqual(error, 'Ese cupón ya se usó.')

    def test_compra_a_medio_pagar_de_otra_persona_lo_bloquea_un_rato(self):
        self.orden(self.cupon, email='ana@correo.cl', status='PENDING')
        _, error = coupons.revisar(self.cupon, 29990, 'otra@correo.cl', productos=[self.kit])
        self.assertIn('en otra compra', error)
        # La misma persona puede reintentar
        self.assertEqual(coupons.revisar(self.cupon, 29990, 'ANA@correo.cl', productos=[self.kit]), (0, None))

    def test_compra_abandonada_hace_rato_no_lo_quema(self):
        self.orden(self.cupon, email='ana@correo.cl', status='PENDING', hace=45)
        self.assertEqual(coupons.revisar(self.cupon, 29990, 'otra@correo.cl', productos=[self.kit]), (0, None))

    def test_lote_o_cupon_desactivado(self):
        self.lote.activo = False
        self.lote.save()
        self.cupon.refresh_from_db()
        self.assertEqual(coupons.revisar(self.cupon, 29990, productos=[self.kit])[1], 'Ese cupón ya no está disponible.')
        self.lote.activo = True
        self.lote.save()
        otro = self.lote.cupones.last()
        otro.is_active = False
        otro.save()
        self.assertEqual(coupons.revisar(otro, 29990, productos=[self.kit])[1], 'Ese cupón ya no está disponible.')

    def test_sin_cupon_no_se_compra(self):
        self.assertIn('exclusivo del convenio', coupons.exige_cupon_de_convenio([self.kit], None))

    def test_un_cupon_normal_no_sirve(self):
        cyber = Coupon.objects.create(code='CYBER20', value=20)
        self.assertEqual(coupons.exige_cupon_de_convenio([self.kit], cyber), 'Ese cupón no sirve para este producto.')

    def test_va_solo_en_la_compra(self):
        self.assertIn('se compra solo', coupons.exige_cupon_de_convenio([self.kit, self.normal], self.cupon))

    def test_los_demas_productos_no_cambian(self):
        self.assertIsNone(coupons.exige_cupon_de_convenio([self.normal], None))

    def test_api_del_cupon(self):
        r = self.client.post('/api/payments/cupon/', {'code': self.cupon.code.lower(), 'product_ids': [self.kit.id]},
                             content_type='application/json')
        self.assertTrue(r.json()['ok'])
        self.assertEqual(r.json()['discount'], 0)
        r = self.client.post('/api/payments/cupon/', {'code': 'CYBER20', 'product_ids': [self.kit.id]},
                             content_type='application/json')
        self.assertFalse(r.json()['ok'])

    def test_crear_orden_sin_cupon_falla(self):
        from payments.orders import build_order_from_request
        datos = {'product_ids': [self.kit.id], 'email': 'ana@correo.cl', 'customer_name': 'Ana Pérez',
                 'student_name': 'Tomás Pérez', 'phone': '+56912345678', 'delivery_method': 'PICKUP'}
        orden, error = build_order_from_request(datos)
        self.assertIsNone(orden)
        self.assertIn('exclusivo del convenio', error)


class CatalogoTests(ConvenioBase):
    def test_no_sale_en_la_lista_pero_si_por_su_link(self):
        lista = self.client.get('/api/catalog/products/').json()
        slugs = [p['slug'] for p in (lista['results'] if isinstance(lista, dict) else lista)]
        self.assertIn('kit-normal', slugs)
        self.assertNotIn('kit-la-araucana', slugs)
        r = self.client.get('/api/catalog/products/kit-la-araucana/')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['solo_convenio'])


class AccesoTests(ConvenioBase):
    def test_al_pagar_queda_con_acceso_a_los_manuales_y_no_al_aula(self):
        o = self.orden(self.cupon, email='Ana@Correo.cl')
        c = s.acceso_por_compra(o)
        self.assertEqual((c.email, c.orden_id, c.lote.nombre), ('ana@correo.cl', o.pk, s.LOTE_COMPRAS))
        self.assertIsNotNone(c.activado_en)
        self.assertEqual([m.to for m in mail.outbox], [['ana@correo.cl']])
        self.assertIn(c.formateado, mail.outbox[0].body)
        self.assertIn('https://ingenioblocks.com/kit/' + c.codigo, mail.outbox[0].body)
        # Sin Aula
        self.assertIsNone(grant_access_for_order(o))
        self.assertFalse(Membership.objects.exists())
        self.assertFalse(User.objects.filter(email='ana@correo.cl').exists())

    def test_no_se_duplica(self):
        o = self.orden(self.cupon)
        primero = s.acceso_por_compra(o)
        self.assertEqual(s.acceso_por_compra(o), primero)
        self.assertEqual(CodigoKit.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_una_compra_normal_no_crea_codigo(self):
        o = self.orden(producto=self.normal)
        self.assertIsNone(s.acceso_por_compra(o))
        self.assertFalse(CodigoKit.objects.exists())

    def test_entra_con_el_codigo_y_el_correo(self):
        c = s.acceso_por_compra(self.orden(self.cupon))
        r = self.client.post(reverse('kits:codigo', args=[c.codigo]), {'accion': 'entrar', 'email': 'ana@correo.cl'})
        self.assertIn(s.COOKIE, r.cookies)


class PanelTests(ConvenioBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(User.objects.create_user(username='jefa@ib.cl', email='jefa@ib.cl', is_staff=True))

    def test_pantallas(self):
        self.assertEqual(self.client.get(reverse('panel:kit_cupones')).status_code, 200)
        self.assertEqual(self.client.get(reverse('panel:kit_cupones_nuevo')).status_code, 200)
        self.orden(self.cupon)
        r = self.client.get(reverse('panel:kit_cupones_lote', args=[self.lote.pk]))
        self.assertContains(r, 'ana@correo.cl')
        self.assertContains(r, '/convenio/kit-la-araucana')

    def test_crear_lote(self):
        r = self.client.post(reverse('panel:kit_cupones_nuevo'),
                             {'nombre': 'Otro', 'cantidad': 7, 'producto': self.kit.pk})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Coupon.objects.filter(lote__nombre='Otro').count(), 7)

    def test_planilla_para_el_convenio_sin_datos_de_clientes(self):
        self.orden(self.cupon)
        r = self.client.get(reverse('panel:kit_cupones_planilla', args=[self.lote.pk]) + '?convenio=1')
        texto = r.content.decode('utf-8')
        self.assertIn('/convenio/kit-la-araucana', texto)
        self.assertNotIn('ana@correo.cl', texto)
        self.assertEqual(texto.count(self.lote.cupones.last().code), 1)
        completa = self.client.get(reverse('panel:kit_cupones_planilla', args=[self.lote.pk])).content.decode('utf-8')
        self.assertIn('ana@correo.cl', completa)

    def test_desactivar_lote_y_cupon(self):
        self.client.post(reverse('panel:kit_cupones_accion', args=[self.lote.pk]), {'accion': 'desactivar'})
        self.lote.refresh_from_db()
        self.assertFalse(self.lote.activo)
        otro = self.lote.cupones.last()
        self.client.post(reverse('panel:kit_cupon_accion', args=[otro.pk]), {'accion': 'desactivar'})
        otro.refresh_from_db()
        self.assertFalse(otro.is_active)
        self.client.post(reverse('panel:kit_cupones_accion', args=[self.lote.pk]), {'accion': 'reactivar'})
        otro.refresh_from_db()
        self.assertFalse(otro.is_active)   # el apagado a mano sigue apagado

    def test_no_ensucian_la_lista_general_de_cupones(self):
        Coupon.objects.create(code='CYBER20', value=20)
        r = self.client.get(reverse('panel:coupons'))
        self.assertContains(r, 'CYBER20')
        self.assertNotContains(r, self.cupon.code)

    def test_el_ojo_pausa_la_venta_sin_ponerlo_en_la_portada(self):
        self.client.post(reverse('panel:product_toggle_landing', args=[self.kit.pk]))
        self.kit.refresh_from_db()
        self.assertEqual((self.kit.is_active, self.kit.show_on_landing), (False, False))
        self.client.post(reverse('panel:product_toggle_landing', args=[self.kit.pk]))
        self.kit.refresh_from_db()
        self.assertEqual((self.kit.is_active, self.kit.show_on_landing), (True, False))


class FallasTests(PanelTests):
    def test_no_se_puede_borrar_el_producto_con_cupones(self):
        r = self.client.post(reverse('panel:product_delete', args=[self.kit.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Product.objects.filter(pk=self.kit.pk).exists())

    def test_cupon_pagado_dos_veces_se_marca(self):
        self.orden(self.cupon, email='ana@correo.cl')
        self.orden(self.cupon, email='ana@correo.cl')
        r = self.client.get(reverse('panel:kit_cupones_lote', args=[self.lote.pk]))
        self.assertContains(r, 'Usado 2 veces')
