"""El calendario semanal cuando el cobro llega tarde y cuando se corrige el avance a mano."""
from datetime import timedelta

from django.core import mail
from django.utils import timezone

from catalog.models import Product
from lms.services import get_course_access, grant_access_for_order, marcar_terminados_a_mano
from lms.tests_vencimiento import VencimientoYRenovacionTests as _Base
from payments.models import Order, Suscripcion


class CalendarioAlDiaTests(_Base):

    def _fila(self):
        self.membresia.refresh_from_db()
        return get_course_access(self.membresia)

    def _dias(self, i):
        return (self._fila()[i]['unlock_date'] - timezone.localdate()).days

    def _pagar(self, atraso, con_suscripcion=True):
        self.membresia.expires_at = timezone.now() - timedelta(days=atraso)
        self.membresia.save(update_fields=['expires_at'])
        producto = Product.objects.create(name='Plus', slug='plus', price=4990, access_months=1)
        producto.categories.add(self.categoria)
        orden = Order.objects.create(
            customer_email='alumna@test.cl', total_amount=4990, status='PAID')
        orden.products.add(producto)
        if con_suscripcion:
            orden.suscripcion = Suscripcion.objects.create(
                email='alumna@test.cl', producto=producto, monto=4990,
                cada_meses=1, proximo_cobro=timezone.localdate())
            orden.save()
        grant_access_for_order(orden)
        self.mc.refresh_from_db()

    def test_cobro_atrasado_no_reinicia_el_calendario(self):
        self._comprada_hace(60)
        self._terminar(2)
        self._pagar(atraso=3)
        self.assertIsNone(self.mc.reanudada_en)
        self._terminar(3)
        self.assertTrue(self._fila()[3]['unlocked'], 'el siguiente ya le tocaba por fecha')

    def test_volver_despues_de_mucho_si_lo_reinicia(self):
        self._comprada_hace(90)
        self._pagar(atraso=40)
        self.assertIsNotNone(self.mc.reanudada_en)

    def test_compra_a_mano_de_un_vencido_si_lo_reinicia(self):
        self._comprada_hace(60)
        self._pagar(atraso=3, con_suscripcion=False)
        self.assertIsNotNone(self.mc.reanudada_en)

    def test_marcar_mas_adelante_abre_el_siguiente_hoy_y_sigue_semanal(self):
        mail.outbox.clear()
        marcar_terminados_a_mano(self.membresia, self.cursos[:6])
        fila = self._fila()
        self.assertTrue(fila[6]['unlocked'])
        self.assertFalse(fila[7]['unlocked'])
        self.assertEqual([self._dias(i) for i in (6, 7, 8)], [0, 7, 14])
        self.assertTrue(self.membresia.unlock_notices.filter(course=self.cursos[6]).exists())
        self.assertEqual(mail.outbox, [])

    def test_marcar_lo_que_ya_estaba_abierto_no_adelanta_nada(self):
        marcar_terminados_a_mano(self.membresia, self.cursos[:3])
        self.mc.refresh_from_db()
        self.assertIsNone(self.mc.reanudada_en)
        self.assertEqual(self._dias(3), 7)

    def test_marcar_uno_suelto_con_huecos_no_mueve_el_calendario(self):
        marcar_terminados_a_mano(self.membresia, [self.cursos[7]])
        self.mc.refresh_from_db()
        self.assertIsNone(self.mc.reanudada_en)

    def test_marcar_estando_en_pausa_no_suma_la_pausa_anterior(self):
        self.membresia.paused_at = timezone.now() - timedelta(days=20)
        self.membresia.save()
        marcar_terminados_a_mano(self.membresia, self.cursos[:6])
        self.membresia.refresh_from_db()
        self.membresia.resume()
        self.assertEqual(self._dias(6), 0)


del _Base
