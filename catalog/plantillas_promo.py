"""Plantillas de la ventana promocional de la portada.

Cada una llena el formulario con textos, colores y stickers de su fecha; la
clienta después cambia lo que quiera. Escritas como las de las tiendas
grandes: la oferta en grande, un título corto, una línea de texto y la letra
chica. Sin fotos de niños: solo hay permiso para usarlas en la página, no en
material promocional.

El cupón va vacío: tiene que existir en Tienda → Cupones, y el formulario no
deja guardar uno que no existe (prometer un descuento que no funciona al pagar
es lo peor que puede pasar). Lo que está entre [corchetes] hay que cambiarlo.
"""

PLANTILLAS = [
    {
        'clave': 'navidad', 'nombre': 'Navidad',
        'etiqueta': 'Especial Navidad', 'oferta': '20% OFF',
        'titulo': 'El regalo que se arma en familia',
        'html': '<p>Kit con motor + un modelo nuevo cada semana. Llega antes de Navidad.</p>',
        'condiciones': 'Válido hasta el [fecha] o hasta agotar stock. No acumulable con otras promociones.',
        'stickers': [
            {'tipo': 'emoji', 'valor': '🎄', 'x': 15, 'y': 12, 'tam': 13, 'giro': -10},
            {'tipo': 'emoji', 'valor': '⭐', 'x': 84, 'y': 18, 'tam': 8, 'giro': 12},
            {'tipo': 'emoji', 'valor': '🎁', 'x': 16, 'y': 72, 'tam': 8, 'giro': -8},
            {'tipo': 'texto', 'valor': '20% OFF', 'x': 50, 'y': 88, 'tam': 5, 'giro': -3},
        ],
        'boton_texto': 'Comprar ahora', 'boton_url': '/#kits',
        'color_fondo': '#b91c1c', 'color_fondo2': '#14532d', 'color_acento': '#ffcb00',
    },
    {
        'clave': 'ano_nuevo', 'nombre': 'Año Nuevo',
        'etiqueta': 'Año Nuevo', 'oferta': '-$10.000',
        'titulo': 'Parte el año construyendo',
        'html': '<p>Un propósito que sí se cumple: un modelo nuevo cada semana, en familia.</p>',
        'condiciones': 'Válido hasta el [fecha]. No acumulable.',
        'stickers': [
            {'tipo': 'emoji', 'valor': '🎆', 'x': 15, 'y': 12, 'tam': 13, 'giro': -10},
            {'tipo': 'emoji', 'valor': '✨', 'x': 84, 'y': 18, 'tam': 8, 'giro': 12},
            {'tipo': 'emoji', 'valor': '🥂', 'x': 16, 'y': 72, 'tam': 8, 'giro': -8},
            {'tipo': 'texto', 'valor': '-$10.000', 'x': 50, 'y': 88, 'tam': 5, 'giro': -3},
        ],
        'boton_texto': 'Quiero el mío', 'boton_url': '/#kits',
        'color_fondo': '#312e81', 'color_fondo2': '#0b0a26', 'color_acento': '#ffcb00',
    },
    {
        'clave': 'vuelta_clases', 'nombre': 'Año escolar (vuelta a clases)',
        'etiqueta': 'Vuelta a clases', 'oferta': '15% OFF',
        'titulo': 'Aprender jugando también es estudiar',
        'html': '<p>Mecánica, tecnología y creatividad para acompañar todo el año escolar.</p>',
        'condiciones': 'Válido durante marzo o hasta agotar stock.',
        'stickers': [
            {'tipo': 'emoji', 'valor': '🎒', 'x': 15, 'y': 12, 'tam': 13, 'giro': -10},
            {'tipo': 'emoji', 'valor': '✏️', 'x': 84, 'y': 18, 'tam': 8, 'giro': 12},
            {'tipo': 'emoji', 'valor': '📚', 'x': 16, 'y': 72, 'tam': 8, 'giro': -8},
            {'tipo': 'texto', 'valor': '15% OFF', 'x': 50, 'y': 88, 'tam': 5, 'giro': -3},
        ],
        'boton_texto': 'Ver el kit', 'boton_url': '/#kits',
        'color_fondo': '#1d4ed8', 'color_fondo2': '#0c2461', 'color_acento': '#ffcb00',
    },
    {
        'clave': 'semana_santa', 'nombre': 'Semana Santa',
        'etiqueta': 'Fin de semana largo', 'oferta': '2x1',
        'titulo': 'Cambia la pantalla por un desafío',
        'html': '<p>Arma en familia modelos que se mueven de verdad.</p>',
        'condiciones': '[Qué incluye el 2x1]. Válido hasta el [fecha].',
        'stickers': [
            {'tipo': 'emoji', 'valor': '🐣', 'x': 15, 'y': 12, 'tam': 13, 'giro': -10},
            {'tipo': 'emoji', 'valor': '🥚', 'x': 84, 'y': 18, 'tam': 8, 'giro': 12},
            {'tipo': 'emoji', 'valor': '🌷', 'x': 16, 'y': 72, 'tam': 8, 'giro': -8},
            {'tipo': 'texto', 'valor': '2x1', 'x': 50, 'y': 88, 'tam': 5, 'giro': -3},
        ],
        'boton_texto': 'Aprovechar', 'boton_url': '/#kits',
        'color_fondo': '#7c3aed', 'color_fondo2': '#4c1d95', 'color_acento': '#fde047',
    },
    {
        'clave': 'invierno', 'nombre': 'Vacaciones de invierno',
        'etiqueta': 'Vacaciones de invierno', 'oferta': 'Envío gratis',
        'titulo': 'Dos semanas sin aburrirse',
        'html': '<p>El plan perfecto para los días fríos: bloques, motor y un modelo nuevo por semana.</p>',
        'condiciones': 'Envío gratis a todo Chile hasta el [fecha].',
        'stickers': [
            {'tipo': 'emoji', 'valor': '❄️', 'x': 15, 'y': 12, 'tam': 13, 'giro': -10},
            {'tipo': 'emoji', 'valor': '⛄', 'x': 84, 'y': 18, 'tam': 8, 'giro': 12},
            {'tipo': 'emoji', 'valor': '❄️', 'x': 16, 'y': 72, 'tam': 8, 'giro': -8},
            {'tipo': 'texto', 'valor': 'Envío gratis', 'x': 50, 'y': 88, 'tam': 5, 'giro': -3},
        ],
        'boton_texto': 'Comprar ahora', 'boton_url': '/#kits',
        'color_fondo': '#0369a1', 'color_fondo2': '#082f49', 'color_acento': '#ffffff',
    },
    {
        'clave': 'fiestas_patrias', 'nombre': 'Fiestas Patrias',
        'etiqueta': 'Fiestas Patrias', 'oferta': '18% OFF',
        'titulo': 'Este 18, a construir en familia',
        'html': '<p>Celebra armando modelos que se mueven, para chicos y grandes.</p>',
        'condiciones': 'Válido hasta el 20 de septiembre o hasta agotar stock.',
        'stickers': [
            {'tipo': 'emoji', 'valor': '🇨🇱', 'x': 15, 'y': 12, 'tam': 13, 'giro': -10},
            {'tipo': 'emoji', 'valor': '🪁', 'x': 84, 'y': 18, 'tam': 8, 'giro': 12},
            {'tipo': 'emoji', 'valor': '⭐', 'x': 16, 'y': 72, 'tam': 8, 'giro': -8},
            {'tipo': 'texto', 'valor': '18% OFF', 'x': 50, 'y': 88, 'tam': 5, 'giro': -3},
        ],
        'boton_texto': 'Ver la promoción', 'boton_url': '/#kits',
        'color_fondo': '#1d4ed8', 'color_fondo2': '#b91c1c', 'color_acento': '#ffffff',
    },
    {
        'clave': 'halloween', 'nombre': 'Halloween',
        'etiqueta': 'Halloween', 'oferta': '31% OFF',
        'titulo': 'Un truco que da miedo de bueno',
        'html': '<p>Nada de dulces: un kit con motor para inventar, armar y jugar.</p>',
        'condiciones': 'Válido hasta el 31 de octubre.',
        'stickers': [
            {'tipo': 'emoji', 'valor': '🎃', 'x': 15, 'y': 12, 'tam': 13, 'giro': -10},
            {'tipo': 'emoji', 'valor': '👻', 'x': 84, 'y': 18, 'tam': 8, 'giro': 12},
            {'tipo': 'emoji', 'valor': '🦇', 'x': 16, 'y': 72, 'tam': 8, 'giro': -8},
            {'tipo': 'texto', 'valor': '31% OFF', 'x': 50, 'y': 88, 'tam': 5, 'giro': -3},
        ],
        'boton_texto': 'Lo quiero', 'boton_url': '/#kits',
        'color_fondo': '#ea580c', 'color_fondo2': '#1c1917', 'color_acento': '#fbbf24',
    },
    {
        'clave': 'cyber', 'nombre': 'CyberDay / Black Friday',
        'etiqueta': 'Solo por días', 'oferta': '30% OFF',
        'titulo': 'El precio más bajo del año',
        'html': '<p>En el kit y en los planes del Aula Virtual.</p>',
        'condiciones': 'Válido hasta el [fecha] o hasta agotar stock. No acumulable.',
        'stickers': [
            {'tipo': 'emoji', 'valor': '⚡', 'x': 15, 'y': 12, 'tam': 13, 'giro': -10},
            {'tipo': 'emoji', 'valor': '💥', 'x': 84, 'y': 18, 'tam': 8, 'giro': 12},
            {'tipo': 'emoji', 'valor': '🛒', 'x': 16, 'y': 72, 'tam': 8, 'giro': -8},
            {'tipo': 'texto', 'valor': '30% OFF', 'x': 50, 'y': 88, 'tam': 5, 'giro': -3},
        ],
        'boton_texto': 'Comprar con descuento', 'boton_url': '/#kits',
        'color_fondo': '#111827', 'color_fondo2': '#590599', 'color_acento': '#ffcb00',
    },
    {
        'clave': 'general', 'nombre': 'En blanco (colores de la marca)',
        'etiqueta': 'Promoción', 'oferta': '',
        'titulo': 'Escribe aquí el título',
        'html': '<p>Una línea que cuente la promoción.</p>',
        'condiciones': '',
        'stickers': [
            {'tipo': 'emoji', 'valor': '✨', 'x': 84, 'y': 18, 'tam': 8, 'giro': 12},
            {'tipo': 'emoji', 'valor': '🧱', 'x': 16, 'y': 72, 'tam': 8, 'giro': -8},
        ],
        'boton_texto': 'Ver más', 'boton_url': '/#kits',
        'color_fondo': '#590599', 'color_fondo2': '#2f0053', 'color_acento': '#ffcb00',
    },
]


def plantilla(clave):
    return next((p for p in PLANTILLAS if p['clave'] == clave), None)
