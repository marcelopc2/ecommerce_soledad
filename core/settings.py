import os
from datetime import timedelta
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

# --- Modo local: NADA de lo que pase en este computador toca algo real -------
#
# El .env de desarrollo arrastra claves de verdad (Mercado Pago de producción,
# Shipit, Openfactura, el Gmail de la clienta) y a veces se trabaja con una
# copia de la base real, con correos y tarjetas de clientes de verdad. Ya pasó
# una vez que salieron correos a clientes desde un entorno de prueba. Por eso,
# corriendo en localhost, las claves de servicios externos se descartan antes
# de que nadie las lea (cada servicio cae en su modo de prueba o falla sin
# efecto) y los correos se guardan como archivos (ver EMAIL_BACKEND).
# Para probar a propósito un servicio real desde acá:
# PERMITIR_SERVICIOS_REALES_EN_LOCAL=1.
def _es_local():
    from urllib.parse import urlparse
    host = (urlparse(os.environ.get('FRONTEND_URL', 'http://localhost:5173')).hostname or '').lower()
    return host in ('localhost', '127.0.0.1')

MODO_LOCAL = _es_local()
CLAVES_DE_SERVICIOS_REALES = (
    'TBK_API_KEY_ID', 'TBK_API_KEY_SECRET', 'TBK_ENVIRONMENT', 'TBK_ONECLICK_TIENDA',
    'TBK_WEBPAY_CODIGO', 'TBK_WEBPAY_LLAVE', 'TBK_WEBPAY_AMBIENTE',
    'MP_ACCESS_TOKEN', 'SHIPIT_EMAIL', 'SHIPIT_TOKEN', 'OPENFACTURA_API_KEY',
    'EMAIL_HOST_PASSWORD', 'TELEGRAM_BOT_TOKEN',
)
if MODO_LOCAL and os.environ.get('PERMITIR_SERVICIOS_REALES_EN_LOCAL') != '1':
    for _clave in CLAVES_DE_SERVICIOS_REALES:
        os.environ.pop(_clave, None)

# El default es False a propósito: si el .env no se carga en el servidor (ruta
# equivocada, permisos, contenedor sin el archivo), el sitio debe arrancar
# SEGURO, no en modo depuración exponiendo la SECRET_KEY y los tokens de pago
# en cualquier traceback. En desarrollo el .env trae DEBUG=True explícito.
DEBUG = os.environ.get('DEBUG', 'False') == 'True'

# SECRET_KEY: obligatoria vía .env. Solo en desarrollo (DEBUG=True) se permite un
# fallback local; en producción, si falta, el servidor NO arranca (mejor que arrancar inseguro).
SECRET_KEY = os.environ.get('SECRET_KEY', '')
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = 'django-insecure-solo-para-desarrollo-local'
    else:
        raise RuntimeError("SECRET_KEY no está definida en el entorno (.env). Requerida en producción.")

# URL pública del backend (túnel cloudflared/ngrok) para callbacks de MercadoPago.
# Vacío en local puro; se completa vía .env cuando levantamos el túnel.
BACKEND_PUBLIC_URL = os.environ.get('BACKEND_PUBLIC_URL', '').rstrip('/')

# URL del frontend React (para redirigir tras el pago).
FRONTEND_URL = os.environ.get('FRONTEND_URL', 'http://localhost:5173').rstrip('/')

# Dirección pública del sitio de los kits con código (la que va en los QR).
# Vacía = se arma con la dirección por la que se entró (sirve en local).
# En producción: KIT_URL=https://ingenioblocks.com/kit
KIT_URL = os.environ.get('KIT_URL', '').rstrip('/')

ALLOWED_HOSTS = ['localhost', '127.0.0.1']
_extra_hosts = os.environ.get('ALLOWED_HOSTS', '')
ALLOWED_HOSTS += [h.strip() for h in _extra_hosts.split(',') if h.strip()]

# El default de Django ('same-origin') hace que el navegador no mande ningún
# referrer a sitios externos, lo que rompe el reproductor embebido de YouTube
# (Error 153) en las páginas servidas por Django (panel de gestión).
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

CSRF_TRUSTED_ORIGINS = []
if BACKEND_PUBLIC_URL:
    from urllib.parse import urlparse
    _public_host = urlparse(BACKEND_PUBLIC_URL).hostname
    if _public_host and _public_host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_public_host)
    CSRF_TRUSTED_ORIGINS.append(BACKEND_PUBLIC_URL)

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',

    # Third party apps
    'rest_framework',
    'rest_framework_simplejwt.token_blacklist',
    'corsheaders',
    'axes',
    
    # Local apps
    'catalog',
    'payments',
    'shipments',
    'invoicing',
    'lms',
    'panel',
    'comunicaciones',
    'kits',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # Axes va al FINAL: necesita que request.user ya esté resuelto.
    'axes.middleware.AxesMiddleware',
]

# --- Bloqueo por intentos fallidos de login (django-axes) ---
# Cubre el panel /gestion/ (django.contrib.auth.authenticate) y el login de la
# API JWT (simplejwt también pasa por authenticate()), así que un solo ajuste
# protege las dos puertas de entrada.
# AxesStandaloneBackend va PRIMERO: corta antes de que ModelBackend gaste tiempo
# verificando el hash de la contraseña.
AUTHENTICATION_BACKENDS = [
    'axes.backends.AxesStandaloneBackend',
    'django.contrib.auth.backends.ModelBackend',
]

AXES_FAILURE_LIMIT = int(os.environ.get('AXES_FAILURE_LIMIT', '5'))
AXES_COOLOFF_TIME = timedelta(minutes=int(os.environ.get('AXES_COOLOFF_MINUTES', '30')))
# Se bloquea la COMBINACIÓN usuario+IP, no cada uno por separado: bloquear solo
# por IP dejaría fuera a toda una oficina o colegio tras el error de una persona,
# y bloquear solo por usuario permite que un tercero deje fuera a la clienta
# a propósito fallando adrede contra su correo.
AXES_LOCKOUT_PARAMETERS = [['username', 'ip_address']]
AXES_RESET_ON_SUCCESS = True          # un login bueno limpia el contador
AXES_ENABLE_ADMIN = True
AXES_VERBOSE = True
# Página propia de bloqueo: sin esto axes devuelve un 429 pelado sin explicar
# nada. Ojo: el bloqueo NO se maneja en la vista de login — Django atrapa el
# PermissionDenied dentro de authenticate(), y es AxesMiddleware el que
# reemplaza la respuesta por esta plantilla.
AXES_LOCKOUT_TEMPLATE = 'panel/lockout.html'
# --- Identificación de la IP real del visitante ---
#
# Cuántos proxies de confianza hay delante de Django. 0 = ninguno (local).
# Detrás de nginx va en 1. Es la pieza que decide si se puede creer o no en el
# encabezado X-Forwarded-For.
NUM_PROXIES = int(os.environ.get('PROXY_COUNT', '0'))

# X-Forwarded-For lo puede escribir CUALQUIERA que mande una petición. Si se le
# cree sin proxy delante, un atacante manda una IP distinta en cada intento y
# anula de una vez el bloqueo de axes Y el rate limiting de DRF: fuerza bruta
# ilimitada. Por eso solo se consulta cuando hay un proxy declarado, y en el
# servidor nginx debe SOBRESCRIBIR el encabezado (proxy_set_header
# X-Forwarded-For $remote_addr) en vez de agregarle valores — ver deploy/nginx.conf.
if NUM_PROXIES > 0:
    # AXES_IPWARE_PROXY_COUNT va en None a propósito, NO en NUM_PROXIES.
    #
    # django-ipware entiende proxy_count como "cuántas IP de proxy vienen
    # DESPUÉS de la del cliente en la cadena", así que con proxy_count=1 exige
    # que X-Forwarded-For traiga 2 entradas (cliente + proxy). Nuestro nginx
    # SOBRESCRIBE el encabezado con una sola IP -la real del visitante-, por lo
    # que ipware no encontraba la cadena esperada, se rendía y caía a
    # REMOTE_ADDR: la IP de nginx hablando con gunicorn, o sea 127.0.0.1 para
    # TODO el mundo. Verificado en el servidor: un login fallido desde una IP
    # pública quedaba registrado como 127.0.0.1.
    #
    # Consecuencia: el registro de accesos no servía para auditar (todos con la
    # misma IP) y el bloqueo de axes por (usuario, IP) agrupaba a visitantes
    # distintos bajo una sola dirección.
    #
    # Con None, ipware toma la primera IP del encabezado. Es seguro justamente
    # porque nginx lo sobrescribe: el valor que llega nunca lo escribió el
    # cliente. Si algún día nginx pasara a usar $proxy_add_x_forwarded_for,
    # habría que revisar esto de nuevo.
    AXES_IPWARE_PROXY_COUNT = None
    AXES_IPWARE_META_PRECEDENCE_ORDER = ('HTTP_X_FORWARDED_FOR', 'REMOTE_ADDR')
else:
    AXES_IPWARE_PROXY_COUNT = None
    AXES_IPWARE_META_PRECEDENCE_ORDER = ('REMOTE_ADDR',)

# --- CORS: solo orígenes explícitos (nunca abierto a todos) ---
# El frontend (FRONTEND_URL) siempre está permitido; en desarrollo se suman los localhost típicos.
CORS_ALLOWED_ORIGINS = [FRONTEND_URL]
if DEBUG:
    CORS_ALLOWED_ORIGINS += [
        'http://localhost:5173',
        'http://127.0.0.1:5173',
    ]
CORS_ALLOWED_ORIGINS = list(dict.fromkeys(CORS_ALLOWED_ORIGINS))  # sin duplicados

# La cookie de sesión tiene que viajar con las llamadas del frontend: es la que
# abre el panel de gestión sin volver a pedir la clave (ver _abrir_sesion_de_gestion).
# Solo es necesario en desarrollo, donde el front (5173) y la API (8000) son
# orígenes distintos; en producción van en el mismo dominio y no hay CORS.
# Es seguro porque la lista de orígenes es explícita (nunca comodín) y porque la
# API autentica ÚNICAMENTE por token: esa cookie no sirve para llamar endpoints.
CORS_ALLOW_CREDENTIALS = True

# --- Endurecimiento de producción (activo SOLO con DEBUG=False) ---
# En local con DEBUG=True nada de esto aplica: se sigue trabajando igual que siempre.
# Un servidor recién levantado todavía no tiene dominio, y sin dominio no hay
# certificado. Con estas medidas fijas en True, Django redirigía a un https://
# que nadie atiende y marcaba las cookies como Secure, así que el panel y la API
# quedaban inalcanzables: la landing cargaba pero nada más respondía.
#
# El valor por defecto es True a propósito: un despliegue con dominio no tiene
# que acordarse de nada. Solo el caso excepcional -entrar por IP mientras se
# espera el DNS- pone HTTPS_ENABLED=False, y es transitorio.
HTTPS_ENABLED = os.environ.get('HTTPS_ENABLED', 'True') == 'True'

if not DEBUG:
    SECURE_SSL_REDIRECT = HTTPS_ENABLED              # todo por HTTPS
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')  # detrás de un proxy (nginx/hosting)
    SESSION_COOKIE_SECURE = HTTPS_ENABLED            # cookies solo por HTTPS
    CSRF_COOKIE_SECURE = HTTPS_ENABLED
    # HSTS obliga al navegador a usar HTTPS y lo RECUERDA por su cuenta: si se
    # enviara sin tener certificado, quien entre una vez no podría volver a
    # entrar aunque se desactive después.
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30 if HTTPS_ENABLED else 0
    SECURE_HSTS_INCLUDE_SUBDOMAINS = HTTPS_ENABLED
    SECURE_HSTS_PRELOAD = False
    SESSION_COOKIE_HTTPONLY = True
    # El frontend en producción debe venir por HTTPS
    if FRONTEND_URL.startswith('http://'):
        import warnings
        warnings.warn(
            'FRONTEND_URL usa http:// en producción; debería ser https://. '
            'Mientras no haya dominio esto es esperable, pero no se puede cobrar así.'
        )

ROOT_URLCONF = 'core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        # Plantillas propias del proyecto (páginas de error 404/403/500/…).
        # Van antes que las de las apps para que Django las use en vez de las suyas.
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'panel.context_processors.sitio',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'

# En producción se define DB_NAME (Postgres). En localhost, sin esa variable,
# se usa SQLite automáticamente (no rompe el desarrollo local).
if os.environ.get('DB_NAME'):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ['DB_NAME'],
            'USER': os.environ.get('DB_USER', ''),
            'PASSWORD': os.environ.get('DB_PASSWORD', ''),
            'HOST': os.environ.get('DB_HOST', '127.0.0.1'),
            'PORT': os.environ.get('DB_PORT', '5432'),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

# El de Django va PRIMERO: es el que cifra toda clave nueva o cambiada. El de
# WordPress va detrás y es solo de lectura, para que los clientes que vienen de
# la tienda vieja entren con la clave que ya tenían. En cuanto uno entra bien,
# Django reescribe su clave con PBKDF2 y esa cuenta deja de usar el formato
# viejo: la lista se limpia sola a medida que la gente vuelve.
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.BCryptSHA256PasswordHasher',
    'django.contrib.auth.hashers.ScryptPasswordHasher',
    'core.hashers.WordPressPasswordHasher',
]

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

LANGUAGE_CODE = 'es-cl'
TIME_ZONE = 'America/Santiago'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
# Destino de collectstatic en producción (nginx sirve esta carpeta).
STATIC_ROOT = BASE_DIR / 'staticfiles'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# --- Envíos / Shipit ---
SHIPIT_API_BASE = os.environ.get('SHIPIT_API_BASE', 'https://api.shipit.cl')
# Paquete por defecto cuando el producto no trae dimensiones/peso (igual que el plugin WooCommerce).
DEFAULT_PACKAGE = {'width_cm': 10, 'height_cm': 10, 'length_cm': 10, 'weight_kg': 1}

# --- LMS: archivos protegidos (PDFs de cursos) ---
# Carpeta FUERA de static/media públicos: los archivos solo se sirven vía endpoint
# autenticado que verifica la membresía.
PROTECTED_MEDIA_ROOT = BASE_DIR / 'protected_media'
PROTECTED_MEDIA_ROOT.mkdir(exist_ok=True)

# --- Media pública (portadas de los videos de la landing) ---
# A diferencia de PROTECTED_MEDIA_ROOT, esto SÍ es público: son imágenes que
# ve cualquier visitante de la portada.
# En producción nginx tiene que servir /media/ desde esta carpeta; en desarrollo
# lo sirve Django (ver core/urls.py).
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
MEDIA_ROOT.mkdir(exist_ok=True)

# --- Autenticación (JWT para el frontend React) + Rate limiting ---
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        # El JWT de siempre, más el modo soporte de solo lectura (lms/soporte.py).
        'lms.soporte.JWTConModoSoporte',
    ),
    # Rate limiting: protege contra fuerza bruta y abuso de la API (por IP para anónimos).
    'DEFAULT_THROTTLE_CLASSES': (
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
        'rest_framework.throttling.ScopedRateThrottle',
    ),
    'DEFAULT_THROTTLE_RATES': {
        'anon': '120/min',          # navegación general sin sesión
        'user': '240/min',          # usuarios logueados
        'login': '10/min',          # anti fuerza bruta de contraseñas
        'password': '10/min',       # set/change password
        'reset': '5/min',           # solicitudes de recuperación (anti spam de correos)
        'payment': '10/min',        # creación de pagos
        'quote': '30/min',          # cotizaciones de envío
        'cupon': '20/min',          # probar códigos de cupón (anti fuerza bruta)
        'contact': '5/min',         # formulario de contacto (anti spam de correos)
        # Contador de visitas: una por cambio de página. Alto a propósito -es
        # solo un INSERT y quien navega rápido no debe perder sus visitas-,
        # pero con techo para que nadie infle las métricas a voluntad.
        'visita': '60/min',
    },
    # Sin esto DRF usa el X-Forwarded-For COMPLETO como identidad del cliente,
    # que el atacante controla: cambiándolo en cada petición el throttling deja
    # de existir. Con el valor explícito, en 0 usa REMOTE_ADDR y con proxy toma
    # la IP en la posición correcta. Ver el bloque NUM_PROXIES más arriba.
    'NUM_PROXIES': NUM_PROXIES,
}

# En producción la API responde solo JSON (sin la interfaz navegable de DRF, que expone
# formularios y estructura interna). En desarrollo la interfaz navegable sigue disponible.
if not DEBUG:
    REST_FRAMEWORK['DEFAULT_RENDERER_CLASSES'] = (
        'rest_framework.renderers.JSONRenderer',
    )

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(hours=8),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=30),
    # Cada refresh entrega un token nuevo y el anterior queda en lista negra:
    # un refresh token robado deja de servir apenas se usa.
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
}

# --- Emails ---
# Desarrollo: los correos se imprimen en la consola del runserver (no se envía nada real).
# Producción: definir EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend y las
# credenciales SMTP de la clienta en el .env.
EMAIL_BACKEND = os.environ.get('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
# En local, aunque el .env diga SMTP, los correos van a archivos .log en
# correos_locales/ (se pueden abrir para ver cómo quedaron) y nunca a la red.
if MODO_LOCAL and os.environ.get('FORZAR_ENVIO_DE_CORREOS') != '1':
    EMAIL_BACKEND = 'django.core.mail.backends.filebased.EmailBackend'
    EMAIL_FILE_PATH = BASE_DIR / 'correos_locales'
EMAIL_HOST = os.environ.get('EMAIL_HOST', '')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True') == 'True'
# Sin esto el socket SMTP usa el timeout por defecto del sistema (puede colgarse
# minutos). Los correos se envían dentro del retorno del pago, así que un SMTP
# lento bloquea al cliente que acaba de pagar.
EMAIL_TIMEOUT = int(os.environ.get('EMAIL_TIMEOUT', '10'))
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'IngenioBlocks <no-reply@ingenioblocks.cl>')

# --- Freno de mano de los correos ---------------------------------------
#
# Los correos SOLO salen desde el sitio de verdad. Esto existe porque ya pasó
# lo contrario: el servidor de pruebas tenía las credenciales SMTP reales y la
# base con los 296 clientes migrados, así que la tarea diaria de avisos les
# mandó correos a clientes REALES con un enlace al sitio en construcción.
#
# Se deduce de FRONTEND_URL y no de una variable aparte a propósito: esa URL se
# cambia igual el día del lanzamiento, así que el freno se suelta solo y nadie
# tiene que acordarse. Una variable dedicada se olvida en los dos sentidos:
# encendida en pruebas manda correos que no debía, y apagada en producción deja
# a un cliente que pagó sin su confirmación.
DOMINIOS_DE_PRODUCCION = ('ingenioblocks.com', 'www.ingenioblocks.com')

def _correos_habilitados():
    # Escotilla para probar el envío a mano desde un servidor de pruebas.
    if os.environ.get('FORZAR_ENVIO_DE_CORREOS') == '1':
        return True
    from urllib.parse import urlparse
    host = (urlparse(FRONTEND_URL).hostname or '').lower()
    # En desarrollo el backend es el de consola: no sale nada a la red, así que
    # se dejan pasar para poder ver el correo en la terminal.
    if host in ('localhost', '127.0.0.1'):
        return True
    return host in DOMINIOS_DE_PRODUCCION

ENVIAR_CORREOS = _correos_habilitados()

# --- Cobros automáticos de suscripciones ------------------------------------
#
# Mismo criterio que el freno de correos: solo el sitio de verdad le cobra solo
# a una tarjeta. En el sitio de revisión las credenciales de Transbank son las
# de producción, así que un cron olvidado ahí cobraría plata real.
def _sitio_real():
    from urllib.parse import urlparse
    host = (urlparse(FRONTEND_URL).hostname or '').lower()
    # localhost NO: en local puede haber una copia de la base real con las
    # tarjetas inscritas de los clientes.
    return host in DOMINIOS_DE_PRODUCCION

COBROS_AUTOMATICOS = _sitio_real()
# Lo demás (prender los cobros, incluir las de WordPress, pausar una) se
# decide en el panel: ver payments.models.AjustesCobros.
# Bandeja que recibe los mensajes del formulario de contacto de la landing.
# Fotos y temporadas de la portada (Navidad, Halloween…): está hecho y probado
# pero OCULTO por decisión de la clienta (oct-2026). En True aparece la pestaña
# «Fotos y temporada» en Panel → Portada y la portada respeta lo que se elija ahí.
PORTADA_FOTOS_Y_TEMPORADA = False

CONTACT_EMAIL = os.environ.get('CONTACT_EMAIL', 'contacto@ingenioblocks.com')


# --- Registro de eventos (logging) ---
# Sin esto, cuando un cliente reclama "pagué y no me llegó nada" no hay forma de
# saber qué pasó: los fallos de Transbank, Shipit y OpenFactura desaparecían sin
# dejar rastro. Los errores del camino del dinero van a un archivo aparte
# (pagos.log) para poder auditarlos sin ruido.
LOG_DIR = Path(os.environ.get('LOG_DIR', BASE_DIR / 'logs'))
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_LEVEL = os.environ.get('LOG_LEVEL', 'INFO').upper()

# Alertas por Telegram (core/alertas.py). Sin las dos, no se manda nada.
TELEGRAM_BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN', '')
TELEGRAM_CHAT_ID = os.environ.get('TELEGRAM_CHAT_ID', '')
# Healthchecks.io: `vigilar_sitio` le avisa cada 10 minutos que el sitio está
# bien. Si deja de avisar (servidor caído entero), Healthchecks manda la alerta
# por Telegram: es lo único que el servidor no puede avisar de sí mismo.
HEALTHCHECKS_PING_URL = os.environ.get('HEALTHCHECKS_PING_URL', '')

# El caché por defecto sigue en memoria. El de las alertas va en disco porque
# lo comparten los procesos del sitio y los cron: es lo que evita avisar el
# mismo problema cada vez que corre `vigilar_sitio`.
CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
    'alertas': {
        'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
        'LOCATION': str(LOG_DIR / 'cache_alertas'),
    },
}

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'detallado': {
            'format': '{asctime} {levelname} {name} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'consola': {
            'class': 'logging.StreamHandler',
            'formatter': 'detallado',
        },
        'archivo': {
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': LOG_DIR / 'ingenioblocks.log',
            'maxBytes': 5 * 1024 * 1024,
            'backupCount': 5,
            'formatter': 'detallado',
            'encoding': 'utf-8',
        },
        # Los errores llegan por Telegram a quien mantiene el sitio (core/alertas.py).
        'telegram': {
            'class': 'core.alertas.ManejadorTelegram',
            'level': 'ERROR',
        },
        'archivo_pagos': {
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': LOG_DIR / 'pagos.log',
            'maxBytes': 5 * 1024 * 1024,
            'backupCount': 10,
            'formatter': 'detallado',
            'encoding': 'utf-8',
        },
    },
    'root': {
        'handlers': ['consola', 'archivo', 'telegram'],
        'level': LOG_LEVEL,
    },
    'loggers': {
        # Todo lo que toca plata o entrega de producto: se guarda aparte y
        # nunca se propaga al log general para que no se pierda entre el ruido.
        'ingenioblocks.pagos': {
            'handlers': ['consola', 'archivo_pagos', 'telegram'],
            'level': 'INFO',
            'propagate': False,
        },
        'django.request': {
            'handlers': ['consola', 'archivo', 'telegram'],
            'level': 'ERROR',
            'propagate': False,
        },
    },
}
