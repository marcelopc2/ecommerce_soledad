import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { enVistaPrevia } from '../textos'
import './VentanaPromo.css'

// La ventana con la promoción de temporada que se configura en el panel
// (Portada → Ventana promocional). Solo en la portada, un rato después de que
// carga: aparecer encima del preloader se ve como un error.
//
// Cuántas veces la ve cada persona lo decide el panel (`frecuencia`). Se anota
// en el navegador con el id Y la versión: si la clienta la cambia, quien ya la
// había cerrado la vuelve a ver.

const ESPERA_MS = 1800
const clave = (v) => `ib_promo_${v.id}_${v.version}`

function yaLaVio(v) {
  try {
    if (v.frecuencia === 'visita') return sessionStorage.getItem(clave(v)) === '1'
    const visto = localStorage.getItem(clave(v))
    if (!visto) return false
    if (v.frecuencia === 'una_vez') return true
    return new Date(Number(visto)).toDateString() === new Date().toDateString()   // 'dia'
  } catch {
    return false   // sin almacenamiento (modo incógnito estricto): se muestra
  }
}

function anotarVista(v) {
  try {
    if (v.frecuencia === 'visita') sessionStorage.setItem(clave(v), '1')
    else localStorage.setItem(clave(v), String(Date.now()))
  } catch { /* sin almacenamiento: no pasa nada */ }
}

export default function VentanaPromo() {
  const [v, setV] = useState(null)
  const [abierta, setAbierta] = useState(false)
  const cerrarRef = useRef(null)
  const navigate = useNavigate()

  useEffect(() => {
    if (enVistaPrevia) return undefined
    let timer
    api.get('/catalog/ventana/')
      .then(({ data }) => {
        if (!data || !data.id || yaLaVio(data)) return
        setV(data)
        timer = setTimeout(() => { setAbierta(true); anotarVista(data) }, ESPERA_MS)
      })
      .catch(() => {})   // sin ventana no pasa nada
    return () => clearTimeout(timer)
  }, [])

  useEffect(() => {
    if (!abierta) return undefined
    cerrarRef.current?.focus()
    const alTeclado = (e) => { if (e.key === 'Escape') setAbierta(false) }
    const antes = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    window.addEventListener('keydown', alTeclado)
    return () => {
      window.removeEventListener('keydown', alTeclado)
      document.body.style.overflow = antes
    }
  }, [abierta])

  if (!v || !abierta) return null

  const irAlBoton = (e) => {
    const url = v.boton_url || ''
    if (!url.startsWith('/')) return          // dirección completa: el link normal
    e.preventDefault()
    setAbierta(false)
    if (url.startsWith('/#')) {
      document.getElementById(url.slice(2))?.scrollIntoView({ behavior: 'smooth' })
    } else {
      navigate(url)
    }
  }

  // En el <body> y no dentro de la portada: la portada arma su propia capa y,
  // adentro, los botones flotantes (WhatsApp, subir) quedaban por encima.
  return createPortal(
    <div className="vp-fondo" onClick={() => setAbierta(false)} role="presentation">
      <div
        className="vp-caja"
        role="dialog" aria-modal="true" aria-labelledby="vp-titulo"
        onClick={(e) => e.stopPropagation()}
        style={{ '--vp-fondo': v.color_fondo, '--vp-fondo2': v.color_fondo2, '--vp-acento': v.color_acento }}
      >
        <button ref={cerrarRef} type="button" className="vp-cerrar" aria-label="Cerrar" onClick={() => setAbierta(false)}>×</button>
        {v.imagen && <img className="vp-imagen" src={v.imagen} alt="" />}
        <div className="vp-cabeza">
          {v.adorno && <span className="vp-adorno" aria-hidden="true">{v.adorno}</span>}
          {v.etiqueta && <span className="vp-etiqueta">{v.etiqueta}</span>}
          <h2 className="vp-titulo" id="vp-titulo">{v.titulo}</h2>
        </div>
        <div className="vp-cuerpo">
          {/* HTML ya limpio en el servidor (solo formato: comunicaciones/html_correo.limpiar). */}
          {v.html && <div className="vp-texto" dangerouslySetInnerHTML={{ __html: v.html }} />}
          {v.boton_texto && v.boton_url && (
            <a className="vp-boton" href={v.boton_url} onClick={irAlBoton}
               {...(v.boton_url.startsWith('/') ? {} : { target: '_blank', rel: 'noopener noreferrer' })}>
              {v.boton_texto}
            </a>
          )}
        </div>
      </div>
    </div>,
    document.body,
  )
}
