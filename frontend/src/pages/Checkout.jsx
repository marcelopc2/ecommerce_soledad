import { useState, useEffect } from 'react'
import { useLocation, Link } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import Combobox from '../components/Combobox'
import logo from '../assets/landing/logo-ingenioblocks.svg'
import './landing.css'
import './checkout.css'
import Cargando from '../components/Cargando'
import { evento as eventoMeta, anotarCompra } from '../lib/metaPixel'

const clp = (n) => '$' + parseInt(n, 10).toLocaleString('es-CL')

/* ---------- Validaciones ----------
   Mismas reglas que el servidor (payments/serializers.py). Acá son solo para
   avisar al instante; la validación que decide es la del backend, porque estas
   se saltan con un POST directo. */

function errorNombre(v, que) {
  const t = (v || '').trim()
  if (!t) return `Falta el ${que}.`
  if (t.length < 2) return `Escribe el ${que} completo.`
  if (/\d/.test(t)) return `El ${que} no puede tener números.`
  return ''
}

function errorEmail(v) {
  const t = (v || '').trim()
  if (!t) return 'Falta el correo.'
  // Chequeo simple a propósito: el estándar real es enorme y validar de más
  // rechaza correos válidos. El servidor hace la validación estricta.
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(t)) return 'Escribe un correo válido (nombre@correo.cl).'
  return ''
}

function errorTelefono(v) {
  let d = (v || '').replace(/\D/g, '')
  if (!d) return 'Falta el teléfono.'
  if (d.startsWith('56')) d = d.slice(2)
  if (d.length !== 9) return 'Debe tener 9 dígitos, por ejemplo +56 9 1234 5678.'
  if (d[0] === '0') return 'El número no puede empezar en 0.'
  return ''
}

function errorTexto(v, msg) {
  return (v || '').trim() ? '' : msg
}

function Cabecera({ titulo }) {
  return (
    <div className="co-top">
      <div className="co-top-inner">
        <Link to="/" className="co-logo" aria-label="Ir al inicio">
          <img src={logo} alt="Ingenio Blocks" />
        </Link>
        <Link to="/" className="co-volver">← Seguir comprando</Link>
      </div>
      <div className="co-titulo">
        <h1>{titulo}</h1>
        <span className="lp-underline" />
      </div>
    </div>
  )
}

export default function Checkout({ productoConvenio = null }) {
  const location = useLocation()
  const { user } = useAuth()
  // Kit del convenio: llega por /convenio/<slug> (ver Convenio.jsx), no
  // desde la portada. Se compra solo con un cupón único del convenio.
  const product = productoConvenio || location.state?.product
  const esConvenio = !!product?.solo_convenio

  // Solo el kit es físico y se despacha. El resto (packs de modelos, planes)
  // son digitales: el acceso llega al Aula Virtual, sin envío.
  const requiereEnvio = product ? !product.is_digital : false

  // Packs/planes solo para alumnos. El servidor lo revalida igual en
  // build_order_from_request; esto es para no mostrar un formulario que
  // terminaría rebotando al pagar.
  const bloqueadoPorLogin = product?.requires_login && !user

  // `student` (nombre del niño/a) es obligatorio: el diploma se emite a su nombre.
  const [contact, setContact] = useState({ name: '', student: '', email: '', phone: '' })
  const [tocado, setTocado] = useState({})   // campos que la persona ya visitó
  const [regions, setRegions] = useState([])
  const [region, setRegion] = useState('')
  const [commune, setCommune] = useState('')       // nombre (se muestra y se guarda)
  const [communeId, setCommuneId] = useState(null) // id de comuna de Shipit (para cotizar)
  const [address, setAddress] = useState({ street: '', number: '', detail: '' })
  const [quotes, setQuotes] = useState([])
  const [quoting, setQuoting] = useState(false)
  const [quoteMsg, setQuoteMsg] = useState('')
  const [courier, setCourier] = useState(null) // {courier, service, price, days}
  const [paying, setPaying] = useState(false)
  const [errorPago, setErrorPago] = useState('')   // error al iniciar el pago, junto al botón
  const [cupon, setCupon] = useState('')           // lo que la persona escribe
  const [cuponAplicado, setCuponAplicado] = useState(null) // {code, label, discount}
  const [cuponMsg, setCuponMsg] = useState('')
  const [revisandoCupon, setRevisandoCupon] = useState(false)
  // Una suscripción se cobra sola todos los meses: hay que aceptarlo marcando
  // la casilla, no basta con que el precio diga "mensual".
  const [aceptaCobro, setAceptaCobro] = useState(false)
  // Mercado Pago exige que la suscripción quede a nombre de una cuenta suya:
  // si el correo de la tienda no tiene cuenta, se pide el de Mercado Pago.
  const [pedirCorreoMp, setPedirCorreoMp] = useState(false)
  const [correoMp, setCorreoMp] = useState('')
  // Tarjetas ya inscritas en Transbank (de una compra anterior, o traídas del
  // sitio viejo): con sesión iniciada se paga con un clic, sin volver a
  // pasar por la página de Transbank.
  const [tarjetas, setTarjetas] = useState([])
  const [retiro, setRetiro] = useState(null)        // el punto de retiro, o null si no hay
  const [entrega, setEntrega] = useState('SHIPPING') // 'SHIPPING' | 'PICKUP'

  // Con sesión iniciada, el correo de la cuenta viene puesto. En los productos
  // "solo para alumnos" además queda fijo: el servidor ancla la compra a esa
  useEffect(() => {
    if (!user) return
    api.get('/payments/oneclick/tarjetas/').then(r => setTarjetas(r.data)).catch(() => {})
  }, [user])

  // cuenta, así que dejarlo editable solo confundiría.
  useEffect(() => {
    if (user?.email) setContact(c => (c.email ? c : { ...c, email: user.email }))
  }, [user])

  // Píxel de Meta: alguien abrió el pago de un producto.
  useEffect(() => {
    if (!product) return
    eventoMeta('InitiateCheckout', {
      value: parseInt(product.effective_price ?? product.price, 10), currency: 'CLP',
      content_ids: [String(product.id)], content_name: product.name,
      content_type: 'product', num_items: 1,
    })
  }, [product?.id])   // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (product && requiereEnvio) {
      api.get('/shipping/communes/')
        .then(res => setRegions(res.data.regions || []))
        .catch(() => {}) // sin comunas el formulario igual permite reintentar
    }
  }, [product, requiereEnvio])

  // El punto de retiro. Si la tienda lo tiene apagado o sin dirección cargada,
  // el servidor responde {disponible:false} y acá no se ofrece la opción: es
  // preferible no ofrecerla a ofrecerla sin poder decir dónde hay que ir.
  useEffect(() => {
    if (!product || !requiereEnvio) return
    api.get('/shipping/retiro/')
      .then(res => { if (res.data?.disponible) setRetiro(res.data) })
      .catch(() => {})   // sin retiro, queda solo el despacho: el flujo de siempre
  }, [product, requiereEnvio])

  if (!product) {
    return (
      <div className="lp co-page">
        <Cabecera titulo="Finalizar compra" />
        <div className="co-aviso">
          <h2>No hay ningún producto seleccionado</h2>
          <p>Elige un kit o un plan para continuar con tu compra.</p>
          <div className="co-aviso-acciones">
            <Link to="/#kits" className="lp-btn-yellow lp-btn-cta">Ver los kits</Link>
          </div>
        </div>
      </div>
    )
  }

  if (bloqueadoPorLogin) {
    return (
      <div className="lp co-page">
        <Cabecera titulo="Solo para alumnos" />
        <div className="co-aviso">
          <h2>{product.name}</h2>
          <p>
            Este plan está disponible solo para quienes ya tienen cuenta de Ingenio
            Blocks. La cuenta se crea al comprar un kit con piezas, y te llega por
            correo apenas se aprueba el pago.
          </p>
          <p>Si ya compraste tu kit, inicia sesión con ese correo para continuar.</p>
          <div className="co-aviso-acciones">
            <Link
              to="/login"
              state={{ from: '/checkout', checkoutProduct: product }}
              className="lp-btn-yellow lp-btn-cta"
            >
              Iniciar sesión
            </Link>
            <Link to="/#kits" className="co-btn-cotizar">Ver los kits</Link>
          </div>
        </div>
      </div>
    )
  }

  const communesForRegion = regions.find(r => r.region === region)?.communes || []

  // El Combobox trabaja con {label, ...extra}: la región solo necesita el
  // nombre; la comuna arrastra su id de Shipit para poder cotizar.
  const opcionesRegion = regions.map(r => ({ label: r.region }))
  const opcionesComuna = communesForRegion.map(c => ({ label: c.name, id: c.id }))

  const handleQuote = () => {
    if (!commune) return
    setQuoting(true); setQuoteMsg(''); setQuotes([]); setCourier(null)
    api.post('/shipping/quote/', {
      product_ids: [product.id], commune_name: commune, commune_id: communeId,
    })
      .then(res => {
        if (res.data.quotes && res.data.quotes.length) {
          setQuotes(res.data.quotes)
        } else {
          setQuoteMsg('No hay tarifas disponibles para esa comuna.')
        }
      })
      .catch(() => setQuoteMsg('Error al cotizar el envío. Intenta de nuevo.'))
      .finally(() => setQuoting(false))
  }

  // effective_price, NO price: es lo que realmente cobra el servidor
  // (payments/orders.py usa p.effective_price). Con `price` un producto en
  // oferta mostraba un total distinto al cobrado.
  const enOferta = product.is_on_sale && product.sale_price != null
  const precio = parseInt(product.effective_price ?? product.price, 10)
  // Retirar es gratis y no se cotiza: no hay courier que pagar.
  const esRetiro = requiereEnvio && entrega === 'PICKUP'
  const envio = esRetiro ? 0 : (courier ? courier.price : 0)
  // El descuento se resta SOLO de los productos: el envío se cobra entero.
  // Es la misma regla del servidor (payments/orders.py); si acá se calculara
  // distinto, el resumen mostraría un total que no es el que se cobra.
  const descuento = cuponAplicado ? cuponAplicado.discount : 0
  const total = Math.max(0, precio - descuento) + envio

  // Errores por campo. Se calculan siempre, pero solo se MUESTRAN cuando la
  // persona ya pasó por el campo (`tocado`) o cuando intentó pagar: mostrar
  // "falta el nombre" apenas abre el formulario es hostil.
  const errores = {
    name: errorNombre(contact.name, 'nombre del apoderado'),
    student: errorNombre(contact.student, 'nombre del niño o niña'),
    email: errorEmail(contact.email),
    phone: errorTelefono(contact.phone),
    // Con retiro en tienda no hay dirección que pedir: exigirla igual dejaba el
    // botón de pagar apagado para siempre.
    ...(requiereEnvio && !esRetiro ? {
      region: errorTexto(region, 'Elige tu región.'),
      commune: errorTexto(commune, 'Elige tu comuna.'),
      street: errorTexto(address.street, 'Falta la calle.'),
      number: errorTexto(address.number, 'Falta el número.'),
    } : {}),
  }
  const ver = (campo) => (tocado[campo] ? errores[campo] : '')

  const datosListos = !errores.name && !errores.student && !errores.email && !errores.phone
  const direccionLista = !requiereEnvio || esRetiro ||
    (!errores.region && !errores.commune && !errores.street && !errores.number)
  // Con retiro no hay cotización que elegir: basta con haber elegido retirar.
  const entregaLista = direccionLista && (!requiereEnvio || esRetiro || courier)
  const esSuscripcion = !!product?.es_suscripcion
  const cadaMeses = product?.access_months || 1
  const puedePagar = datosListos && entregaLista && !paying && (!esSuscripcion || aceptaCobro)
    && (!esConvenio || !!cuponAplicado)

  const marcarTodo = () => setTocado(Object.fromEntries(Object.keys(errores).map(k => [k, true])))

  const aplicarCupon = async () => {
    const code = cupon.trim()
    if (!code || revisandoCupon) return
    setRevisandoCupon(true); setCuponMsg('')
    try {
      // El correo va si ya está escrito: es lo que permite avisar acá mismo
      // que el cupón es de un solo uso y esta persona ya lo gastó. Si todavía
      // no lo escribió, el servidor igual lo revisa al crear la orden.
      const { data } = await api.post('/payments/cupon/', {
        code, product_ids: [product.id], email: contact.email.trim(),
      })
      if (data.ok) {
        setCuponAplicado({ code: data.code, label: data.label, discount: data.discount })
        setCuponMsg('')
      } else {
        setCuponAplicado(null)
        setCuponMsg(data.error || 'Ese cupón no se puede usar.')
      }
    } catch (err) {
      setCuponAplicado(null)
      setCuponMsg(
        err?.response?.status === 429
          ? 'Demasiados intentos. Espera un minuto.'
          : 'No se pudo revisar el cupón. Intenta de nuevo.'
      )
    } finally {
      setRevisandoCupon(false)
    }
  }

  const quitarCupon = () => {
    setCuponAplicado(null); setCupon(''); setCuponMsg('')
  }

  const handleCheckout = async (gateway, tarjetaId) => {
    // Último resguardo: si igual se llama con datos malos, se marcan los
    // campos para que se vean los errores en vez de rebotar en el servidor.
    if (!puedePagar) { marcarTodo(); return }
    // La página de «pago recibido» cuenta otra historia para el kit del
    // convenio (manuales, no Aula). Va en sessionStorage: sobrevive al viaje
    // a Transbank y vuelta en la misma pestaña.
    try {
      if (esConvenio) sessionStorage.setItem('ib_compra_convenio', product.slug)
      else sessionStorage.removeItem('ib_compra_convenio')
    } catch { /* sin storage: se muestra la página de siempre */ }
    setPaying(true)
    // Para el píxel de Meta: la página de "¡Listo!" avisa la compra con este monto.
    anotarCompra({
      value: total, currency: 'CLP',
      content_ids: [String(product.id)], content_name: product.name,
      content_type: 'product', num_items: 1,
    })
    const payload = {
      product_ids: [product.id],
      email: contact.email,
      customer_name: contact.name,
      student_name: contact.student,   // va al diploma
      phone: contact.phone,
    }
    if (cuponAplicado) payload.coupon_code = cuponAplicado.code
    if (esSuscripcion) payload.acepta_cobro_automatico = aceptaCobro
    if (gateway === 'mp-suscripcion' && correoMp.trim()) payload.mp_email = correoMp.trim()
    if (esRetiro) payload.delivery_method = 'PICKUP'
    if (requiereEnvio && !esRetiro) {
      payload.shipping = {
        recipient_name: contact.name,
        recipient_phone: contact.phone,
        recipient_email: contact.email,
        region, commune, commune_id: communeId,
        address_street: address.street,
        address_number: address.number,
        address_detail: address.detail,
        courier: courier.courier,
        service_name: courier.service,
        shipping_cost: courier.price,
      }
    }
    try {
      // Con tarjeta hay dos caminos de Transbank:
      //  - Webpay Plus para una compra de una vez (el kit, un pack): se paga y listo.
      //  - Oneclick para una suscripción: la tarjeta queda registrada para
      //    volver a cobrar cada mes. Y para quien ya tiene una tarjeta guardada.
      if (gateway === 'guardada') {
        // Se cobra en el servidor y vuelve la página de resultado.
        const { data } = await api.post('/payments/oneclick/pagar-guardada/', { ...payload, tarjeta_id: tarjetaId })
        window.location.assign(data.url)
        return
      }
      const url = {
        webpay: '/payments/create/',
        oneclick: '/payments/oneclick/create/',
        'mp-suscripcion': '/payments/mp-suscribir/',
      }[gateway] || '/payments/mp-create/'
      const { data } = await api.post(url, payload)
      if (gateway === 'webpay' || gateway === 'oneclick') {
        // Transbank exige llegar con un form POST que lleve el token, y cada
        // producto lo llama distinto.
        const form = document.createElement('form')
        form.method = 'POST'
        form.action = data.url
        const input = document.createElement('input')
        input.type = 'hidden'; input.name = gateway === 'webpay' ? 'token_ws' : 'TBK_TOKEN'; input.value = data.token
        form.appendChild(input)
        document.body.appendChild(form)
        form.submit()
      } else {
        window.location.assign(data.url)
      }
    } catch (err) {
      setQuoteMsg('')
      if (err.response?.data?.pedir_correo_mp) setPedirCorreoMp(true)
      setErrorPago(
        err.response?.data?.error ||
        'No pudimos iniciar el pago. Revisa tu conexión e intenta nuevamente.'
      )
      setPaying(false)
    }
  }

  return (
    <div className="lp co-page">
      <Cabecera titulo="Finalizar compra" />

      <div className="co-body">
        {/* ---------- Formulario ---------- */}
        <div>
          <section className="co-card">
            <div className="co-paso-cabecera">
              <span className="co-paso-num">1</span>
              <h2>Tus datos</h2>
            </div>

            <div className="co-campo">
              <label htmlFor="co-nombre">Nombre del apoderado</label>
              <input id="co-nombre" placeholder="Nombre y apellido"
                className={ver('name') ? 'co-input-error' : undefined}
                value={contact.name}
                onBlur={() => setTocado(t => ({ ...t, name: true }))}
                onChange={e => setContact({ ...contact, name: e.target.value })} />
              {ver('name') && <p className="co-error">{ver('name')}</p>}
            </div>

            <div className="co-campo">
              <label htmlFor="co-alumno">Nombre del niño o niña</label>
              <input id="co-alumno" placeholder="Nombre y apellido del alumno"
                className={ver('student') ? 'co-input-error' : undefined}
                value={contact.student}
                onBlur={() => setTocado(t => ({ ...t, student: true }))}
                onChange={e => setContact({ ...contact, student: e.target.value })} />
              {ver('student')
                ? <p className="co-error">{ver('student')}</p>
                : <p className="co-ayuda">{esConvenio ? 'Para saber para quién es el kit.' : 'Así saldrá impreso en sus diplomas.'}</p>}
            </div>

            <div className="co-fila">
              <div className="co-campo">
                <label htmlFor="co-email">Email</label>
                <input id="co-email" type="email" placeholder="tu@correo.cl"
                  className={ver('email') ? 'co-input-error' : undefined}
                  readOnly={product.requires_login}
                  value={contact.email}
                  onBlur={() => setTocado(t => ({ ...t, email: true }))}
                  onChange={e => setContact({ ...contact, email: e.target.value })} />
                {ver('email')
                  ? <p className="co-error">{ver('email')}</p>
                  : <p className="co-ayuda">{esConvenio ? 'Acá te llega el código para entrar a los manuales.' : 'Acá llegará el acceso al Aula Virtual.'}</p>}
              </div>
              <div className="co-campo">
                <label htmlFor="co-fono">Teléfono</label>
                <input id="co-fono" placeholder="+56 9 1234 5678" inputMode="tel"
                  className={ver('phone') ? 'co-input-error' : undefined}
                  value={contact.phone}
                  onBlur={() => setTocado(t => ({ ...t, phone: true }))}
                  onChange={e => setContact({ ...contact, phone: e.target.value })} />
                {ver('phone') && <p className="co-error">{ver('phone')}</p>}
              </div>
            </div>

            {product.requires_login && (
              <p className="co-nota co-nota-ok">
                <span aria-hidden="true">🔒</span>
                Esta compra queda asociada a tu cuenta ({contact.email}).
              </p>
            )}
          </section>

          {/* Paso 2 solo si hay algo físico que despachar */}
          {requiereEnvio ? (
            <section className="co-card">
              <div className="co-paso-cabecera">
                <span className="co-paso-num">2</span>
                <h2>{retiro ? 'Entrega' : 'Dirección de envío'}</h2>
              </div>

              {/* El selector solo aparece si de verdad hay dos opciones. Con la
                  tienda cerrada o sin dirección cargada, el formulario queda
                  exactamente como estaba antes: una sola forma de recibir. */}
              {retiro && (
                <div className="co-entrega">
                  <label className={'co-entrega-op' + (entrega === 'SHIPPING' ? ' activa' : '')}>
                    <input type="radio" name="entrega" checked={entrega === 'SHIPPING'}
                           onChange={() => setEntrega('SHIPPING')} />
                    <span>
                      <span className="co-entrega-nombre">Despacho a domicilio</span>
                      <span className="co-entrega-sub">Llega a tu casa. El costo se cotiza abajo.</span>
                    </span>
                  </label>
                  <label className={'co-entrega-op' + (entrega === 'PICKUP' ? ' activa' : '')}>
                    <input type="radio" name="entrega" checked={entrega === 'PICKUP'}
                           onChange={() => setEntrega('PICKUP')} />
                    <span>
                      <span className="co-entrega-nombre">Retiro en tienda</span>
                      <span className="co-entrega-sub">{retiro.comuna} · sin costo</span>
                    </span>
                    <span className="co-entrega-precio">Gratis</span>
                  </label>
                </div>
              )}

              {esRetiro ? (
                <div className="co-retiro">
                  <p className="co-retiro-nombre">{retiro.nombre}</p>
                  <p className="co-retiro-dir">
                    {retiro.direccion}, {retiro.comuna}
                    {retiro.ciudad ? `, ${retiro.ciudad}` : ''}
                  </p>
                  {retiro.referencia && <p className="co-retiro-ref">{retiro.referencia}</p>}

                  <div className="co-retiro-dato">
                    <span className="co-retiro-et">Horario</span>
                    <span>{retiro.horario}</span>
                  </div>
                  {retiro.instrucciones && (
                    <div className="co-retiro-dato">
                      <span className="co-retiro-et">Al llegar</span>
                      <span>{retiro.instrucciones}</span>
                    </div>
                  )}

                  {retiro.mapa_url && (
                    <a className="co-retiro-mapa" href={retiro.mapa_url}
                       target="_blank" rel="noreferrer">Ver en el mapa</a>
                  )}

                  <p className="co-nota co-nota-info" style={{ marginTop: 16 }}>
                    <span aria-hidden="true">📦</span>
                    Te avisamos por correo cuando tu pedido esté listo para retirar.
                    No vayas antes de recibir ese aviso.
                  </p>
                </div>
              ) : (
              <>
              <div className="co-fila">
                <div className="co-campo">
                  <label htmlFor="co-region">Región</label>
                  <Combobox
                    id="co-region"
                    placeholder="Escribe o elige tu región"
                    options={opcionesRegion}
                    value={region}
                    onSelect={op => {
                      setRegion(op.label); setCommune(''); setCommuneId(null)
                      setQuotes([]); setCourier(null)
                      setTocado(t => ({ ...t, region: true }))
                    }}
                  />
                  {ver('region') && <p className="co-error">{ver('region')}</p>}
                </div>
                <div className="co-campo">
                  <label htmlFor="co-comuna">Comuna</label>
                  <Combobox
                    id="co-comuna"
                    placeholder={region ? 'Escribe tu comuna' : 'Elige primero la región'}
                    disabled={!region}
                    options={opcionesComuna}
                    value={commune}
                    onSelect={op => {
                      // la opción trae el id de Shipit además del nombre
                      setCommune(op.label); setCommuneId(op.id ?? null)
                      setQuotes([]); setCourier(null)
                      setTocado(t => ({ ...t, commune: true }))
                    }}
                  />
                  {ver('commune') && <p className="co-error">{ver('commune')}</p>}
                </div>
              </div>

              <div className="co-fila co-fila-dir">
                <div className="co-campo">
                  <label htmlFor="co-calle">Calle</label>
                  <input id="co-calle" placeholder="Av. Siempre Viva"
                    className={ver('street') ? 'co-input-error' : undefined}
                    value={address.street}
                    onBlur={() => setTocado(t => ({ ...t, street: true }))}
                    onChange={e => setAddress({ ...address, street: e.target.value })} />
                  {ver('street') && <p className="co-error">{ver('street')}</p>}
                </div>
                <div className="co-campo">
                  <label htmlFor="co-numero">Número</label>
                  <input id="co-numero" placeholder="742"
                    className={ver('number') ? 'co-input-error' : undefined}
                    value={address.number}
                    onBlur={() => setTocado(t => ({ ...t, number: true }))}
                    onChange={e => setAddress({ ...address, number: e.target.value })} />
                  {ver('number') && <p className="co-error">{ver('number')}</p>}
                </div>
              </div>

              <div className="co-campo">
                <label htmlFor="co-detalle">Depto / oficina / referencia <span style={{ fontWeight: 400, color: '#94a3b8' }}>(opcional)</span></label>
                <input id="co-detalle" placeholder="Depto 301, torre B"
                  value={address.detail}
                  onChange={e => setAddress({ ...address, detail: e.target.value })} />
              </div>

              <button className="co-btn-cotizar" onClick={handleQuote} disabled={!commune || quoting}>
                {quoting ? <><Cargando />Cotizando…</> : 'Cotizar envío'}
              </button>

              {quoteMsg && <p className="co-msg co-msg-error">{quoteMsg}</p>}

              {quotes.length > 0 && (
                <div className="co-cotizaciones">
                  {quotes.map(q => (
                    <label key={q.courier + q.service}
                      className={'co-cotizacion' + (courier === q ? ' activa' : '')}>
                      <input type="radio" name="courier"
                        checked={courier === q} onChange={() => setCourier(q)} />
                      <span>
                        <span className="co-cot-nombre">{q.courier} · {q.service}</span>
                        <span className="co-cot-dias">{q.days}</span>
                      </span>
                      <span className="co-cot-precio">{clp(q.price)}</span>
                    </label>
                  ))}
                </div>
              )}
              </>
              )}
            </section>
          ) : (
            <section className="co-card">
              <div className="co-paso-cabecera">
                <span className="co-paso-num">2</span>
                <h2>Entrega</h2>
              </div>
              <p className="co-nota co-nota-info">
                <span aria-hidden="true">💻</span>
                Este plan es digital: no requiere envío. El acceso se activa en tu
                Aula Virtual apenas se aprueba el pago y te avisamos por correo.
              </p>
            </section>
          )}
        </div>

        {/* ---------- Resumen ---------- */}
        <aside className="co-resumen">
          {product.landing_badge && <span className="co-badge">{product.landing_badge}</span>}
          <h2>Resumen</h2>
          <p className="co-resumen-sub">Revisa antes de pagar</p>

          <div className="co-item">
            <span className="co-item-nombre">{product.name}</span>
            <span>
              {enOferta && <span className="co-item-antes">{clp(product.price)}</span>}
              <span className={enOferta ? 'co-item-oferta' : undefined}>{clp(precio)}</span>
            </span>
          </div>

          {requiereEnvio && (
            esRetiro ? (
              <div className="co-item">
                <span>Retiro en tienda ({retiro.comuna})</span>
                <span className="co-item-gratis">Gratis</span>
              </div>
            ) : (
              <div className="co-item">
                <span>Envío {courier ? `(${courier.courier})` : ''}</span>
                <span>{courier ? clp(envio) : '—'}</span>
              </div>
            )
          )}

          {/* Cupón. Va DESPUÉS del envío y antes del total, que es el orden en
              que se leen las cifras: precio, despacho, descuento, total.
              No aparece si el producto no acepta cupones (se elige en el panel). */}
          {esConvenio && !cuponAplicado && (
            <p className="co-convenio-pide">
              Este kit es exclusivo del convenio. Escribe el cupón que te entregaron para poder pagar.
            </p>
          )}
          {esConvenio && cuponAplicado ? (
            <div className="co-item co-cupon-ok">
              <span>
                Cupón del convenio <strong>{cuponAplicado.code}</strong>
                <button type="button" className="co-cupon-quitar" onClick={quitarCupon}>
                  quitar
                </button>
              </span>
              <span aria-label="aplicado">✓</span>
            </div>
          ) : product.acepta_cupones === false && !esConvenio ? null : cuponAplicado ? (
            <div className="co-item co-cupon-ok">
              <span>
                Cupón <strong>{cuponAplicado.code}</strong> ({cuponAplicado.label})
                <button type="button" className="co-cupon-quitar" onClick={quitarCupon}>
                  quitar
                </button>
              </span>
              <span>&minus;{clp(descuento)}</span>
            </div>
          ) : (
            <div className="co-cupon">
              <input
                type="text"
                value={cupon}
                placeholder={esConvenio ? 'Tu cupón del convenio' : '¿Tienes un cupón?'}
                aria-label="Código de cupón"
                autoComplete="off"
                autoCapitalize="characters"
                onChange={e => { setCupon(e.target.value.toUpperCase()); setCuponMsg('') }}
                /* Enter aplica el cupón en vez de enviar nada: este campo no
                   vive dentro de un <form>, pero la gente igual aprieta Enter. */
                onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); aplicarCupon() } }}
              />
              <button type="button" onClick={aplicarCupon}
                      disabled={!cupon.trim() || revisandoCupon}>
                {revisandoCupon ? <Cargando /> : 'Aplicar'}
              </button>
            </div>
          )}
          {cuponMsg && <p className="co-msg co-msg-error">{cuponMsg}</p>}

          <div className="co-total">
            <span>Total</span>
            <span>{clp(total)}</span>
          </div>
          {product.price_note && (
            <p className="co-resumen-sub" style={{ margin: '2px 0 0', textAlign: 'right' }}>
              {product.price_note}
            </p>
          )}

          {/* El error de pago se muestra acá, junto al botón que lo produjo,
              en vez de con un alert() del navegador: ese cuadro gris del
              sistema aparecía justo cuando la persona ya decidió pagar. */}
          {errorPago && <p className="co-msg co-msg-error">{errorPago}</p>}

          {esSuscripcion && (
            <label className="co-acepta">
              <input type="checkbox" checked={aceptaCobro}
                     onChange={e => setAceptaCobro(e.target.checked)} />
              <span>
                Acepto que se cobre {clp(product.effective_price)} {cadaMeses === 1 ? 'cada mes' : `cada ${cadaMeses} meses`} de
                forma automática (con mi tarjeta o mi cuenta de Mercado Pago), hasta que cancele la suscripción desde mi perfil.
                {cuponAplicado && ' El cupón aplica solo a este primer pago.'}
              </span>
            </label>
          )}

          <div className="co-pagos">
            {tarjetas.map(t => (
              <button key={t.id} className="co-btn-pagar co-btn-webpay"
                disabled={!puedePagar} onClick={() => handleCheckout('guardada', t.id)}>
                {paying ? <><Cargando />Procesando…</> : `Pagar con ${t.texto}`}
              </button>
            ))}
            <button className="co-btn-pagar co-btn-webpay"
              disabled={!puedePagar} onClick={() => handleCheckout(esSuscripcion ? 'oneclick' : 'webpay')}>
              {paying ? <><Cargando />Procesando…</> : (tarjetas.length ? 'Pagar con otra tarjeta' : 'Pagar con tarjeta')}
            </button>
            {!esSuscripcion && (
              <button className="co-btn-pagar co-btn-mp"
                disabled={!puedePagar} onClick={() => handleCheckout('mercadopago')}>
                {paying ? <><Cargando />Procesando…</> : 'Pagar con MercadoPago'}
              </button>
            )}
            {/* La suscripción con Mercado Pago la cobra Mercado Pago cada mes.
                Cobra siempre el mismo monto, así que no admite el cupón del
                primer pago: con cupón se paga con tarjeta. */}
            {esSuscripcion && !cuponAplicado && (
              <>
                {pedirCorreoMp && (
                  <div className="co-campo co-correo-mp">
                    <label htmlFor="co-correo-mp">Correo de tu cuenta de Mercado Pago</label>
                    <input id="co-correo-mp" type="email" placeholder="el correo con que entras a Mercado Pago"
                      value={correoMp} onChange={e => setCorreoMp(e.target.value)} />
                  </div>
                )}
                <button className="co-btn-pagar co-btn-mp"
                  disabled={!puedePagar || (pedirCorreoMp && !correoMp.trim())}
                  onClick={() => handleCheckout('mp-suscripcion')}>
                  {paying ? <><Cargando />Procesando…</> : 'Suscribirme con Mercado Pago'}
                </button>
                <p className="co-ayuda co-ayuda-mp">Necesitas una cuenta de Mercado Pago.</p>
              </>
            )}
            {esSuscripcion && cuponAplicado && (
              <p className="co-ayuda co-ayuda-mp">Con cupón, la suscripción se paga con tarjeta.</p>
            )}
          </div>

          {!puedePagar && !paying && (
            <p className="co-hint">
              {esConvenio && !cuponAplicado
                ? 'Aplica tu cupón del convenio para continuar'
                : !datosListos
                ? 'Completa tus datos para continuar'
                : !direccionLista
                  ? 'Completa la dirección de envío'
                  : !entregaLista
                    ? 'Cotiza el envío y elige un courier'
                    : 'Marca la casilla para aceptar el cobro automático'}
            </p>
          )}
          {paying && <p className="co-hint">Redirigiendo al pago…</p>}

          <p className="co-seguro">
            <span aria-hidden="true">🔒</span> Pago seguro · Transbank y MercadoPago
          </p>
        </aside>
      </div>
    </div>
  )
}
