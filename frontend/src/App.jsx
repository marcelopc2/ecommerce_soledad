import { useEffect } from 'react'
import { Routes, Route, useLocation, Navigate } from 'react-router-dom'
import './App.css'
import { api } from './api'
import { ocultarPreloader } from './preloader'
import Landing from './pages/Landing'
import Checkout from './pages/Checkout'
import Convenio from './pages/Convenio'
import CheckoutSuccess from './pages/CheckoutSuccess'
import CheckoutFailed from './pages/CheckoutFailed'
import Login from './pages/Login'
import SetPassword from './pages/SetPassword'
import MyCourses from './pages/MyCourses'
import Profile from './pages/Profile'
import CourseView from './pages/CourseView'
import Legal from './pages/Legal'
import NotFound from './pages/NotFound'
import RequireAuth from './components/RequireAuth'
import ScrollTopButton from './components/ScrollTopButton'
import WhatsAppButton from './components/WhatsAppButton'
import AvisoPreview from './components/AvisoPreview'
import BandaSoporte from './components/BandaSoporte'
import { enVistaPrevia } from './textos'
import Soporte from './pages/Soporte'
import { evento as eventoMeta } from './lib/metaPixel'

// Al cambiar de ruta la página nueva parte arriba (sin animar el salto,
// para no interferir con el scroll suave de las anclas de la landing).
function ScrollToTop() {
  const { pathname } = useLocation()
  useEffect(() => {
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' })
  }, [pathname])
  return null
}

// Rutas donde los botones flotantes estorban en vez de ayudar: en el checkout
// se paran justo encima del botón de pagar cuando el resumen cae al final en
// móvil, y en el login (diseñado para no tener scroll) se montan sobre la
// tarjeta en pantallas bajas.
const SIN_BOTONES_FLOTANTES = ['/checkout', '/login', '/definir-clave', '/curso']

function BotonesFlotantes() {
  const { pathname } = useLocation()
  const oculto = SIN_BOTONES_FLOTANTES.some(
    (ruta) => pathname === ruta || pathname.startsWith(`${ruta}/`)
  )
  if (oculto) return null
  return (
    <>
      <ScrollTopButton />
      <WhatsAppButton />
    </>
  )
}

// El overlay de carga (ver index.html) se oculta apenas monta cualquier
// página que NO sea la landing: esas no dependen de que llegue nada por API
// antes de poder mostrarse, así que no tiene sentido taparlas. La landing es
// la excepción: espera sus propios datos y su foto principal antes de
// destaparse (ver pages/Landing.jsx), porque ahí sí se notaba el contenido
// apareciendo a pedazos.
function OcultarPreloaderSiNoEsLanding() {
  const { pathname } = useLocation()
  useEffect(() => {
    if (pathname !== '/') ocultarPreloader()
  }, [pathname])
  return null
}

// Avisa al servidor cada cambio de página, para el contador de visitas del
// panel. Hace falta porque nginx sirve este React ya compilado: las visitas no
// pasan por Django y sin este aviso no habría nada que contar.
//
// No manda nada personal: el servidor cuenta la visita y calcula una huella
// anónima que se renueva cada día (ver panel/registro.py). Por eso el sitio no
// necesita aviso de cookies.
function ContarVisita() {
  const { pathname } = useLocation()
  useEffect(() => {
    if (enVistaPrevia) return   // la vista previa del panel no es una visita
    // Silencioso a propósito: si el contador falla, el visitante no tiene por
    // qué enterarse ni ver un error en la consola.
    api.post('/metricas/visita/', {
      ruta: pathname,
      referrer: document.referrer || '',
    }).catch(() => {})
  }, [pathname])
  return null
}

// Una vista de página para el píxel de Meta en cada cambio de ruta: es una
// página de una sola carga, así que el PageView del código base de Meta
// contaría solo la primera. Fuera del dominio real no hace nada (lib/metaPixel.js).
function PixelMeta() {
  const { pathname } = useLocation()
  useEffect(() => { eventoMeta('PageView') }, [pathname])
  return null
}

function App() {
  return (
    <>
      <ScrollToTop />
      <OcultarPreloaderSiNoEsLanding />
      <ContarVisita />
      <PixelMeta />
      {/* Solo se ve en las direcciones de prueba; se apaga solo el día que el
          dominio definitivo apunte acá. Ver AvisoPreview.jsx. */}
      <AvisoPreview />
      <BandaSoporte />
      <Routes>
      <Route path="/" element={<Landing />} />
      {/* /tienda era el catálogo del prototipo anterior: gris, sin el sistema
          visual de la marca y sin footer. Ya no se enlaza desde ninguna parte,
          pero la ruta se mantiene redirigiendo para que un marcador o un link
          antiguo no caiga en una página que parece de otro producto. */}
      <Route path="/tienda" element={<Navigate to="/#kits" replace />} />
      <Route path="/checkout" element={<Checkout />} />
      <Route path="/convenio/:slug" element={<Convenio />} />
      <Route path="/checkout/success" element={<CheckoutSuccess />} />
      <Route path="/checkout/failed" element={<CheckoutFailed />} />

      {/* Auth */}
      <Route path="/legal/:doc" element={<Legal />} />
      <Route path="/login" element={<Login />} />
      <Route path="/soporte" element={<Soporte />} />
      <Route path="/definir-clave/:uid/:token" element={<SetPassword />} />

      {/* LMS alumno */}
      <Route path="/mis-cursos" element={<RequireAuth><MyCourses /></RequireAuth>} />
      <Route path="/mi-cuenta" element={<RequireAuth><Profile /></RequireAuth>} />
      <Route path="/curso/:slug" element={<RequireAuth><CourseView /></RequireAuth>} />

      {/* Comodín: cualquier ruta desconocida. Va al final para no tapar las de
          arriba. En producción nginx entrega index.html en todas las rutas, así
          que este es el único 404 que ve el visitante del sitio público. */}
      <Route path="*" element={<NotFound />} />
      </Routes>
      <BotonesFlotantes />
    </>
  )
}

export default App
