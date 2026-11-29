import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { enVistaPrevia } from '../textos'
import bloques from '../assets/landing/club-3d.png'
import './VentanaPromo.css'

// La ventana con la promoción de temporada que se configura en el panel
// (Portada → Ventana promocional). Solo en la portada, un rato después de que
// carga: aparecer encima del preloader se ve como un error.
//
// Cuántas veces la ve cada persona lo decide el panel (`frecuencia`). Se anota
// en el navegador con el id Y la versión: si la clienta la cambia, quien ya la
// había cerrado la vuelve a ver.
//
// ?vista_promo=<firma> (botón «Ver en la portada» del panel) la muestra al
// tiro aunque esté apagada, y no anota nada.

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

function Contador({ termina }) {
  const [ahora, setAhora] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setAhora(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const resta = Math.max(0, new Date(termina).getTime() - ahora)
  if (!resta) return null
  const s = Math.floor(resta / 1000)
  const partes = [
    [Math.floor(s / 86400), 'días'], [Math.floor(s / 3600) % 24, 'horas'],
    [Math.floor(s / 60) % 60, 'min'], [s % 60, 'seg'],
  ]
  return (
    <div className="vp-contador" role="timer" aria-label="Tiempo que queda de la promoción">
      {partes.map(([n, etiqueta]) => (
        <div key={etiqueta}><b>{String(n).padStart(2, '0')}</b><span>{etiqueta}</span></div>
      ))}
    </div>
  )
}

function Cupon({ codigo }) {
  const [copiado, setCopiado] = useState(false)
  const copiar = () => {
    navigator.clipboard?.writeText(codigo).then(() => {
      setCopiado(true)
      setTimeout(() => setCopiado(false), 1800)
    }).catch(() => {})
  }
  return (
    <div className="vp-cupon">
      <div><small>Usa el cupón al pagar</small><strong>{codigo}</strong></div>
      <button type="button" className="vp-copiar" onClick={copiar}>{copiado ? '¡Copiado!' : 'Copiar'}</button>
    </div>
  )
}

export default function VentanaPromo() {
  const [v, setV] = useState(null)
  const [abierta, setAbierta] = useState(false)
  const cerrarRef = useRef(null)
  const navigate = useNavigate()

  useEffect(() => {
    if (enVistaPrevia) return undefined
    let timer
    const firma = new URLSearchParams(window.location.search).get('vista_promo')
    api.get('/catalog/ventana/', { params: firma ? { vista: firma } : {} })
      .then(({ data }) => {
        if (!data || !data.id) return
        if (!data.vista && yaLaVio(data)) return
        setV(data)
        timer = setTimeout(() => {
          setAbierta(true)
          if (!data.vista) anotarVista(data)
        }, data.vista ? 300 : ESPERA_MS)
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
  const cerrar = () => setAbierta(false)

  const irAlBoton = (e) => {
    const url = v.boton_url || ''
    if (!url.startsWith('/')) return          // dirección completa: el link normal
    e.preventDefault()
    cerrar()
    if (url.startsWith('/#')) {
      document.getElementById(url.slice(2))?.scrollIntoView({ behavior: 'smooth' })
    } else {
      navigate(url)
    }
  }

  // En el <body> y no dentro de la portada: la portada arma su propia capa y,
  // adentro, los botones flotantes (WhatsApp, subir) quedaban por encima.
  return createPortal(
    <div className="vp-fondo" onClick={cerrar} role="presentation">
      <div
        className={[
          'vp-caja', `vp-fondo-${v.fondo_tipo || 'diagonal'}`,
          v.fondo_puntos === false && 'vp-sin-puntos', v.fondo_marco === false && 'vp-sin-marco',
          v.mostrar_imagen === false && 'vp-sin-imagen',
        ].filter(Boolean).join(' ')}
        role="dialog" aria-modal="true" aria-labelledby="vp-titulo"
        onClick={(e) => e.stopPropagation()}
        style={{
          '--vp-fondo': v.color_fondo, '--vp-fondo2': v.color_fondo2, '--vp-acento': v.color_acento,
          // Cómo la acomodaron en el editor del panel (ver VentanaPromo.css).
          '--vp-img-x': v.imagen_x ?? 0, '--vp-img-y': v.imagen_y ?? 0, '--vp-img-s': v.imagen_escala ?? 1,
          ...(v.fondo_imagen ? { '--vp-fondo-img': `url("${v.fondo_imagen}")` } : {}),
        }}
      >
        <button ref={cerrarRef} type="button" className="vp-cerrar" aria-label="Cerrar" onClick={cerrar}>×</button>

        <div className="vp-visual" aria-hidden="true">
          <img className="vp-imagen" src={v.imagen || bloques} alt="" />
          {(v.stickers || []).map((s, i) => (
            <span key={i} className={`vp-sticker vp-sticker-${s.tipo}`}
                  style={{ '--x': s.x, '--y': s.y, '--tam': s.tam, '--giro': s.giro }}>
              {s.valor}
            </span>
          ))}
        </div>

        <div className="vp-contenido">
          {v.etiqueta && <span className="vp-etiqueta">{v.etiqueta}</span>}
          {v.oferta && <p className="vp-oferta">{v.oferta}</p>}
          <h2 className="vp-titulo" id="vp-titulo">{v.titulo}</h2>
          {/* HTML ya limpio en el servidor (solo formato: comunicaciones/html_correo.limpiar). */}
          {v.html && <div className="vp-texto" dangerouslySetInnerHTML={{ __html: v.html }} />}
          {v.termina && <Contador termina={v.termina} />}
          {v.cupon && <Cupon codigo={v.cupon} />}
          {v.boton_texto && v.boton_url && (
            <a className="vp-boton" href={v.boton_url} onClick={irAlBoton}
               {...(v.boton_url.startsWith('/') ? {} : { target: '_blank', rel: 'noopener noreferrer' })}>
              {v.boton_texto}
            </a>
          )}
          {v.texto_no && <button type="button" className="vp-no" onClick={cerrar}>{v.texto_no}</button>}
          {v.condiciones && <p className="vp-condiciones">{v.condiciones}</p>}
        </div>
      </div>
    </div>,
    document.body,
  )
}
