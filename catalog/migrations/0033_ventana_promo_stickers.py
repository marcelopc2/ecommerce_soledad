# El adorno (un emoji) y el sello con la oferta pasan a ser «stickers»: una
# lista que se puede mover, agrandar, girar y a la que se agregan más.
# Las ventanas que ya existían conservan su emoji y su sello como stickers.

from django.db import migrations, models


def a_stickers(apps, schema_editor):
    VentanaPromo = apps.get_model('catalog', 'VentanaPromo')
    for v in VentanaPromo.objects.all():
        stickers = []
        if v.adorno:
            # Antes se guardaba la esquina de arriba a la izquierda; ahora el centro.
            stickers.append({'tipo': 'emoji', 'valor': v.adorno,
                             'x': round(v.adorno_x + v.adorno_tam / 2, 1), 'y': round(v.adorno_y + v.adorno_tam / 2, 1),
                             'tam': v.adorno_tam, 'giro': -10})
        if v.mostrar_sello and v.oferta:
            stickers.append({'tipo': 'texto', 'valor': v.oferta, 'x': 50, 'y': 88, 'tam': 5, 'giro': -3})
        v.stickers = stickers
        v.save(update_fields=['stickers'])


class Migration(migrations.Migration):

    dependencies = [
        ('catalog', '0032_ventana_promo_acomodo'),
    ]

    operations = [
        migrations.AddField(
            model_name='ventanapromo',
            name='stickers',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.RunPython(a_stickers, migrations.RunPython.noop),
        migrations.RemoveField(model_name='ventanapromo', name='adorno'),
        migrations.RemoveField(model_name='ventanapromo', name='adorno_tam'),
        migrations.RemoveField(model_name='ventanapromo', name='adorno_x'),
        migrations.RemoveField(model_name='ventanapromo', name='adorno_y'),
        migrations.RemoveField(model_name='ventanapromo', name='mostrar_sello'),
    ]
