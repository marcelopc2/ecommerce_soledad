import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import Checkout from './Checkout'

/**
 * Compra del kit de un convenio (La Araucana): /convenio/<slug>.
 *
 * El producto no sale en la portada ni en la tienda; solo se llega por este
 * link, y el pago pide un cupón único del convenio (lo revisa el servidor en
 * payments/coupons.py). El resto es el checkout de siempre: despacho con
 * Shipit o retiro en tienda.
 */
export default function Convenio() {
  const { slug } = useParams()
  const [producto, setProducto] = useState(undefined)   // undefined = cargando, null = no existe

  useEffect(() => {
    let cancelado = false
    api.get(`/catalog/products/${encodeURIComponent(slug)}/`)
      .then(r => { if (!cancelado) setProducto(r.data?.solo_convenio ? r.data : null) })
      .catch(() => { if (!cancelado) setProducto(null) })
    return () => { cancelado = true }
  }, [slug])

  // Que los buscadores no indexen la página del convenio.
  useEffect(() => {
    const meta = document.querySelector('meta[name="robots"]')
    const previo = meta?.content
    if (meta) meta.content = 'noindex, nofollow'
    return () => { if (meta && previo) meta.content = previo }
  }, [])

  if (producto === undefined) return <div className="lp co-page" />

  if (producto === null) {
    return (
      <div className="lp co-page">
        <div className="co-aviso" style={{ marginTop: 80 }}>
          <h2>Este link no está disponible</h2>
          <p>Si te entregaron un cupón, revisa que el link esté bien escrito o escríbenos y te ayudamos.</p>
          <div className="co-aviso-acciones">
            <Link to="/soporte" className="lp-btn-yellow lp-btn-cta">Escríbenos</Link>
          </div>
        </div>
      </div>
    )
  }

  return <Checkout productoConvenio={producto} />
}
