"""Los números de «Cómo va el mes» en el Inicio del panel (panel/metricas.py)."""
from datetime import date, datetime, time, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from catalog.models import Product
from lms.models import Membership
from payments.models import Order, Suscripcion

from .metricas import resumen
from .models import VisitanteDiario


def _en(dia, hora=12):
    return timezone.make_aware(datetime.combine(dia, time(hora)))


class ComoVaElMesTests(TestCase):
    HOY = date(2026, 11, 10)

    def setUp(self):
        self.p = Product.objects.create(name='Kit', slug='kit', price=50000, description='x')

    def _venta(self, dia, monto, estado='PAID'):
        o = Order.objects.create(total_amount=monto, status=estado, customer_email='a@b.cl')
        Order.objects.filter(pk=o.pk).update(created_at=_en(dia))   # auto_now_add
        return o

    def test_ventas_del_mes_y_comparacion_al_mismo_dia(self):
        self._venta(date(2026, 11, 2), 60000)
        self._venta(date(2026, 11, 9), 40000)
        self._venta(date(2026, 11, 9), 99000, estado='FAILED')     # no cuenta
        self._venta(date(2026, 10, 5), 80000)                       # octubre hasta el 10
        self._venta(date(2026, 10, 25), 500000)                     # después del 10: no se compara
        r = resumen(self.HOY)
        self.assertEqual(r['mes'], 'noviembre')
        self.assertEqual(r['ventas'], 100000)
        self.assertEqual(r['ventas_n'], 2)
        self.assertEqual(r['ticket'], 50000)
        self.assertEqual(r['ventas_variacion'], 25)                 # 100.000 vs 80.000

    def test_sin_ventas_no_inventa_ticket_ni_comparacion(self):
        r = resumen(self.HOY)
        self.assertIsNone(r['ticket'])
        self.assertIsNone(r['ventas_variacion'])
        self.assertIsNone(r['conversion'])

    def test_ingreso_fijo_mensual(self):
        for monto, meses, estado in [(15000, 1, Suscripcion.ACTIVA), (30000, 3, Suscripcion.ACTIVA),
                                     (15000, 1, Suscripcion.CANCELADA)]:
            Suscripcion.objects.create(email='s@b.cl', producto=self.p, monto=monto, cada_meses=meses,
                                       estado=estado, proximo_cobro=self.HOY)
        r = resumen(self.HOY)
        self.assertEqual(r['ingreso_fijo'], 25000)                  # 15.000 + 30.000/3
        self.assertEqual(r['suscripciones'], 2)

    def test_los_traidos_de_wordpress_no_son_nuevos(self):
        hoy = timezone.localdate()
        for i, legado in enumerate([False, True]):
            u = User.objects.create_user(username=f'u{i}@b.cl', email=f'u{i}@b.cl')
            Membership.objects.create(user=u, expires_at=timezone.now() + timedelta(days=90), es_legado=legado)
        self.assertEqual(resumen(hoy)['nuevos'], 1)

    def test_conversion(self):
        for i in range(200):
            VisitanteDiario.objects.create(fecha=self.HOY, huella=f'h{i}')
        self._venta(date(2026, 11, 3), 10000)
        self._venta(date(2026, 11, 4), 10000)
        self.assertEqual(resumen(self.HOY)['conversion'], 1.0)

    def test_el_inicio_se_ve(self):
        admin = User.objects.create_user(username='j@ib.cl', email='j@ib.cl', is_staff=True)
        self.client.force_login(admin)
        r = self.client.get(reverse('panel:dashboard'))
        self.assertContains(r, 'Cómo va')
        self.assertContains(r, 'Ingreso fijo al mes')
