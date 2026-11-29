"""Copia los manuales del Aula al sitio del kit, una sola vez.

Se COPIAN los archivos (no se enlazan): así el kit queda separado de la
plataforma. Si después alguien cambia un PDF del Aula, el kit no cambia, y al
revés. Los que ya se trajeron no se repiten.
"""
import os

from django.core.files.base import ContentFile
from django.db.models import Max

from lms.models import Course

from .models import ManualKit


def pendientes_del_aula():
    ya = ManualKit.objects.exclude(curso_origen=None).values_list('curso_origen', flat=True)
    return [c for c in (Course.objects.filter(is_active=True, cuenta_como_desafio=True)
                        .exclude(pk__in=list(ya)).prefetch_related('lessons').order_by('title'))
            if _pdf_de(c)]


def _pdf_de(curso):
    for l in curso.lessons.all():
        if l.lesson_type == 'PDF' and l.pdf_file:
            return l.pdf_file
    return None


def _numero_y_titulo(titulo):
    """'005 - Caleidoscopio' -> ('005', 'Caleidoscopio')."""
    numero, _, resto = titulo.partition(' - ')
    if resto and numero.strip().isdigit():
        return numero.strip(), resto.strip()
    return '', titulo.strip()


def traer_del_aula():
    """Devuelve (traidos, con_problema)."""
    traidos, problemas = 0, []
    orden = (ManualKit.objects.aggregate(m=Max('orden'))['m'] or 0)
    for curso in pendientes_del_aula():
        pdf = _pdf_de(curso)
        numero, titulo = _numero_y_titulo(curso.title)
        try:
            with pdf.open('rb') as f:
                contenido = f.read()
        except (FileNotFoundError, OSError):
            problemas.append(curso.title)
            continue
        orden += 1
        m = ManualKit(numero=numero, titulo=titulo, curso_origen=curso,
                      orden=int(numero) if numero else orden)
        m.pdf.save(f'{numero or "manual"}-{os.path.basename(pdf.name)}', ContentFile(contenido), save=False)
        if curso.image_file:
            try:
                with curso.image_file.open('rb') as f:
                    m.portada.save(os.path.basename(curso.image_file.name), ContentFile(f.read()), save=False)
            except (FileNotFoundError, OSError):
                pass
        m.save()
        traidos += 1
    return traidos, problemas
