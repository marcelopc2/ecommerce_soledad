"""Plantillas de la ventana promocional de la portada.

Cada una llena el formulario con textos, colores y un adorno de su fecha; la
clienta después cambia lo que quiera. Sin fotos de niños: solo hay permiso para
usarlas en la página, no en material promocional (ver memoria del proyecto).

El precio o el descuento se dejan entre corchetes para que se note que hay que
cambiarlos antes de prenderla.
"""

PLANTILLAS = [
    {
        'clave': 'navidad', 'nombre': 'Navidad', 'adorno': '🎄',
        'etiqueta': 'Especial Navidad',
        'titulo': 'El regalo que se arma en familia',
        'html': ('<p>Este año regala ingenio: un kit de bloques con motor y un modelo nuevo '
                 'cada semana en el Aula Virtual.</p>'
                 '<p><strong>[Descuento o regalo de la promoción]</strong> comprando antes del '
                 '<strong>[fecha]</strong>, para que llegue antes de Navidad.</p>'),
        'boton_texto': 'Ver el kit', 'boton_url': '/#kits',
        'color_fondo': '#0f5132', 'color_fondo2': '#7a1020', 'color_acento': '#ffcb00',
    },
    {
        'clave': 'ano_nuevo', 'nombre': 'Año Nuevo', 'adorno': '🎆',
        'etiqueta': 'Año Nuevo',
        'titulo': 'Parte el año construyendo',
        'html': ('<p>Un propósito que sí se cumple: armar juntos un modelo nuevo cada semana.</p>'
                 '<p><strong>[Promoción de Año Nuevo]</strong> hasta el <strong>[fecha]</strong>.</p>'),
        'boton_texto': 'Quiero empezar', 'boton_url': '/#kits',
        'color_fondo': '#1e1b4b', 'color_fondo2': '#0b0a26', 'color_acento': '#ffcb00',
    },
    {
        'clave': 'vuelta_clases', 'nombre': 'Año escolar (vuelta a clases)', 'adorno': '🎒',
        'etiqueta': 'Vuelta a clases',
        'titulo': 'Aprender jugando también es estudiar',
        'html': ('<p>Mecánica, tecnología y creatividad para acompañar el año escolar, '
                 'con un modelo nuevo cada semana.</p>'
                 '<p><strong>[Descuento de vuelta a clases]</strong> todo marzo.</p>'),
        'boton_texto': 'Ver planes', 'boton_url': '/#kits',
        'color_fondo': '#0b4f8a', 'color_fondo2': '#062c4d', 'color_acento': '#ffcb00',
    },
    {
        'clave': 'semana_santa', 'nombre': 'Semana Santa', 'adorno': '🐣',
        'etiqueta': 'Semana Santa',
        'titulo': 'Un fin de semana largo para crear',
        'html': ('<p>Cambia la pantalla por un desafío en familia: arma un modelo que se mueve de verdad.</p>'
                 '<p><strong>[Promoción de Semana Santa]</strong> hasta el <strong>[fecha]</strong>.</p>'),
        'boton_texto': 'Ver el kit', 'boton_url': '/#kits',
        'color_fondo': '#7c3aed', 'color_fondo2': '#4c1d95', 'color_acento': '#fde047',
    },
    {
        'clave': 'invierno', 'nombre': 'Vacaciones de invierno', 'adorno': '❄️',
        'etiqueta': 'Vacaciones de invierno',
        'titulo': 'Dos semanas de vacaciones, cero aburrimiento',
        'html': ('<p>Un plan bajo techo para los días fríos: bloques, motor y un modelo nuevo para armar.</p>'
                 '<p><strong>[Promoción de vacaciones]</strong> durante las vacaciones de invierno.</p>'),
        'boton_texto': 'Ver el kit', 'boton_url': '/#kits',
        'color_fondo': '#0e7490', 'color_fondo2': '#083344', 'color_acento': '#ffffff',
    },
    {
        'clave': 'fiestas_patrias', 'nombre': 'Fiestas Patrias', 'adorno': '🇨🇱',
        'etiqueta': 'Fiestas Patrias',
        'titulo': 'Este 18, a construir en familia',
        'html': ('<p>Celebra las Fiestas Patrias armando modelos que se mueven, '
                 'para chicos y grandes.</p>'
                 '<p><strong>[Promoción dieciochera]</strong> hasta el <strong>[fecha]</strong>.</p>'),
        'boton_texto': 'Ver la promoción', 'boton_url': '/#kits',
        'color_fondo': '#0039a6', 'color_fondo2': '#d52b1e', 'color_acento': '#ffffff',
    },
    {
        'clave': 'halloween', 'nombre': 'Halloween', 'adorno': '🎃',
        'etiqueta': 'Halloween',
        'titulo': 'Un truco que da miedo de bueno',
        'html': ('<p>Nada de dulces: un kit con motor para inventar, armar y jugar.</p>'
                 '<p><strong>[Promoción de Halloween]</strong> hasta el <strong>31 de octubre</strong>.</p>'),
        'boton_texto': 'Ver el kit', 'boton_url': '/#kits',
        'color_fondo': '#c2410c', 'color_fondo2': '#1c1917', 'color_acento': '#fbbf24',
    },
    {
        'clave': 'cyber', 'nombre': 'CyberDay / Black Friday', 'adorno': '⚡',
        'etiqueta': 'Solo por días',
        'titulo': 'Precio especial por tiempo limitado',
        'html': ('<p><strong>[Descuento]</strong> en el kit y los planes del Aula Virtual.</p>'
                 '<p>Válido hasta el <strong>[fecha]</strong> o hasta agotar stock.</p>'),
        'boton_texto': 'Aprovechar', 'boton_url': '/#kits',
        'color_fondo': '#111827', 'color_fondo2': '#590599', 'color_acento': '#ffcb00',
    },
    {
        'clave': 'general', 'nombre': 'En blanco (colores de la marca)', 'adorno': '',
        'etiqueta': '',
        'titulo': 'Escribe aquí el título',
        'html': '<p>Escribe aquí el mensaje de la promoción.</p>',
        'boton_texto': 'Ver más', 'boton_url': '/#kits',
        'color_fondo': '#590599', 'color_fondo2': '#2f0053', 'color_acento': '#ffcb00',
    },
]


def plantilla(clave):
    return next((p for p in PLANTILLAS if p['clave'] == clave), None)
