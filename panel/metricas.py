"""Los números del Inicio del panel: cómo va el mes.

Todo se cuenta por mes calendario en hora de Chile (no "últimos 30 días"): es
como la clienta piensa sus ventas, y así el número de noviembre no cambia el
1 de diciembre.
"""
from datetime import datetime, time, timedelta

from django.apps import apps
from django.db.models import Count, Sum
from django.utils import timezone

from lms.models import LessonProgress, Membership
from payments.models import Order, Suscripcion

from .models import VisitanteDiario

MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio',
         'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']


def _inicio_de_mes(fecha):
    return fecha.replace(day=1)


def _como_hora_local(fecha):
    return timezone.make_aware(datetime.combine(fecha, time.min))


def _variacion(ahora, antes):
    """+20 / -15 (en %), o None si el mes anterior no hay con qué comparar."""
    if not antes:
        return None
    return round((ahora - antes) * 100 / antes)


def resumen(hoy=None):
    hoy = hoy or timezone.localdate()
    desde = _inicio_de_mes(hoy)
    desde_anterior = _inicio_de_mes(desde - timedelta(days=1))
    # El mes anterior se compara HASTA EL MISMO DÍA: el 10 de noviembre contra
    # el 1-10 de octubre, no contra octubre entero (eso siempre daría "bajando").
    # (El 31 de marzo se compara con febrero entero: el tope es el día 1 de este mes.)
    mismo_dia_anterior = min(desde_anterior + timedelta(days=hoy.day), desde)

    t_desde = _como_hora_local(desde)
    t_ant_desde = _como_hora_local(desde_anterior)
    t_ant_hasta = _como_hora_local(mismo_dia_anterior)
    ahora = timezone.now()

    pagadas = Order.objects.filter(status='PAID')
    del_mes = pagadas.filter(created_at__gte=t_desde)
    ventas = del_mes.aggregate(total=Sum('total_amount'), n=Count('id'))
    ventas_total = int(ventas['total'] or 0)
    ventas_antes = int(pagadas.filter(created_at__gte=t_ant_desde, created_at__lt=t_ant_hasta)
                       .aggregate(t=Sum('total_amount'))['t'] or 0)

    # Ingreso fijo: lo que entra solo cada mes por las suscripciones vigentes.
    # Una de cada 3 meses aporta un tercio por mes.
    subs = list(Suscripcion.objects.filter(estado=Suscripcion.ACTIVA).values_list('monto', 'cada_meses'))
    ingreso_fijo = round(sum(m / max(c, 1) for m, c in subs))

    # Alumnos. Los traídos de WordPress no son "nuevos": se crearon todos el día
    # de la migración y harían saltar el número de ese mes.
    nuevos = Membership.objects.filter(created_at__gte=t_desde, es_legado=False).count()
    vencieron = (Membership.objects
                 .filter(paused_at__isnull=True, sin_vencimiento=False,
                         expires_at__gte=t_desde, expires_at__lt=ahora)
                 .count())
    activos = Membership.objects.filter(Membership.VIGENTE).count()

    # Usando el Aula: avanzaron algo (una lección) en los últimos 7 días.
    usando = (LessonProgress.objects.filter(completed_at__gte=ahora - timedelta(days=7))
              .values('membership').distinct().count())

    # De cada 100 personas que entran al sitio, cuántas compran. Personas
    # distintas por día (la huella anónima del contador de visitas).
    personas = VisitanteDiario.objects.filter(fecha__gte=desde).count()
    conversion = round(ventas['n'] * 100 / personas, 1) if personas else None

    kits = None
    if apps.is_installed('kits'):
        CodigoKit = apps.get_model('kits', 'CodigoKit')
        kits = {
            'mes': CodigoKit.objects.filter(activado_en__gte=t_desde).count(),
            'total': CodigoKit.objects.exclude(email='').count(),
            'sin_usar': CodigoKit.objects.filter(email='', desactivado=False).count(),
        }

    return {
        'mes': MESES[hoy.month - 1],
        'mes_anterior': MESES[desde_anterior.month - 1],
        'ventas': ventas_total,
        'ventas_n': ventas['n'],
        'ventas_variacion': _variacion(ventas_total, ventas_antes),
        'ticket': round(ventas_total / ventas['n']) if ventas['n'] else None,
        'ingreso_fijo': ingreso_fijo,
        'suscripciones': len(subs),
        'activos': activos,
        'nuevos': nuevos,
        'vencieron': vencieron,
        'usando': usando,
        'personas': personas,
        'conversion': conversion,
        'kits': kits,
    }
