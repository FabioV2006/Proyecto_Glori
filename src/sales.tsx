import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, formValues, MAX_CREDIT_PERIODS } from './api'
import type { ShopCredit } from './api'
import type { Client, Product } from './catalog'
import { ScheduleData } from './schedule-data'
import { CreditTermOptions } from './credit-term'

type Line = { product_id: number; quantity: number }
type SaleInput = { client_id: number; period_count: number; lines: Line[]; sold_at?: string }
type Installment = { sequence: number; due: string; opening: string; interest: string; capital: string; amount: string; closing: string; paid?: boolean }
type Quote = ShopCredit & {
  id?: number; capital: string; reference_due: string; currency: string
  tea: string; period_rate: string; period_days: number; credit_available: string; expected?: unknown; installments: Installment[]
}

function ScheduleTable({ installments, rates, showPayment = false }: { installments: Installment[]; rates: {tea: string; period_rate: string; period_days: number}; showPayment?: boolean }) {
  return <div className="table-wrap"><table>
    <thead><tr><th>Periodo</th><th>Vencimiento</th><th>TEA</th><th>{rates.period_days === 15 ? 'TEP (15 días)' : 'TEM (30 días)'}</th><th>Plazo de gracia</th><th>Saldo inicial</th><th>Interés</th><th>Amortización</th><th>Cuota</th><th>Saldo final</th>{showPayment && <th>Estado</th>}</tr></thead>
    <tbody>{installments.map(row => <tr key={row.sequence}><td>{row.sequence}</td><td>{row.due}</td>
      <td>{rates.tea} %</td><td>{rates.period_rate} %</td><td>Sin gracia</td>
      <td>{row.opening}</td><td>{row.interest}</td><td>{row.capital}</td><td>{row.amount}</td><td>{row.closing}</td>
      {showPayment && <td>{row.amount === '0.00' ? 'Sin obligación' : row.paid ? 'Pagada' : 'Pendiente'}</td>}
    </tr>)}</tbody>
  </table></div>
}

export function NewSale({ demo }: { demo: boolean }) {
  const [clients, setClients] = useState<Client[]>([])
  const [products, setProducts] = useState<Product[]>([])
  const [clientId, setClientId] = useState(0)
  const [count, setCount] = useState(2)
  const [lines, setLines] = useState<Line[]>([{ product_id: 0, quantity: 1 }])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [preview, setPreview] = useState<Quote>()
  const [input, setInput] = useState<SaleInput>()
  const [capacity, setCapacity] = useState<ShopCredit>()
  useEffect(() => {
    void Promise.all([api<Client[]>('/clients'), api<Product[]>('/products'), api<ShopCredit>('/shop')]).then(([c, p, shop]) => {
      setClients(c.filter(row => row.active && row.currency === 'PEN'))
      setProducts(p.filter(row => row.active && row.currency === 'PEN'))
      setCapacity(shop)
    }).catch(failure => setError(failure.message))
  }, [])
  const allowed = products.filter(product => product.monthly_allowed)
  const maximum = clients.find(client => client.id === clientId)?.max_periods ?? MAX_CREDIT_PERIODS
  const changeLine = (index: number, changes: Partial<Line>) => setLines(rows =>
    rows.map((row, i) => i === index ? { ...row, ...changes } : row))

  async function requestPreview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = formValues(event.currentTarget)
    const payload = { client_id: clientId, period_count: Math.min(count, maximum), lines,
      ...(values.sold_at ? { sold_at: String(values.sold_at) } : {}) }
    setBusy(true)
    setError('')
    setPreview(undefined)
    try {
      const quote = await api<Quote>('/sales/preview', 'POST', payload)
      setPreview(quote)
      setCapacity(quote)
      setInput(payload)
    } catch (failure) { setError((failure as Error).message) }
    finally { setBusy(false) }
  }
  async function confirm() {
    if (!input || !preview) return
    setBusy(true)
    setError('')
    try {
      const sale = await api<Quote>('/sales', 'POST', { ...input, expected: preview.expected })
      setPreview(sale)
      setCapacity(sale)
    } catch (failure) { setError((failure as Error).message) }
    finally { setBusy(false) }
  }
  return <>
    <h1>Nueva venta</h1>
    {capacity && <p>La tienda dispone de <strong>S/ {capacity.loan_available}</strong> para prestar.
      Tope total de capital pendiente: <strong>S/ {capacity.loan_limit}</strong>.</p>}
    {error && <p className="error" role="alert">{error}</p>}
    <form className="stack panel" onChange={() => setPreview(undefined)} onSubmit={requestPreview}>
      <div className="fields">
        <label>Cliente<select name="client_id" required value={clientId || ''} onChange={event => setClientId(Number(event.target.value))}><option value="">Selecciona un cliente</option>
          {clients.map(client => <option key={client.id} value={client.id}>{client.name}</option>)}</select></label>
        <label>Cantidad de cuotas<select name="period_count" value={Math.min(count, maximum)} onChange={event => setCount(Number(event.target.value))} aria-describedby="sale-period">
          <CreditTermOptions maximum={maximum} />
        </select><small id="sale-period">La primera vence 15 días después de la venta.</small></label>
        {demo && <label>Fecha y hora de compra para demo<input name="sold_at" placeholder="2026-09-15T12:00:00-05:00" />
          <small>Formato ISO con desplazamiento horario. En blanco se toma la hora actual.</small></label>}
      </div>
      {lines.map((line, index) => <div className="fields" key={index}>
        <label>Ítem {index + 1}<select name={'product_' + index} required value={line.product_id || ''} onChange={event => changeLine(index, { product_id: Number(event.target.value) })}>
          <option value="">Selecciona un ítem</option>
          {allowed.map(product => <option key={product.id} value={product.id}>{product.name} · {product.currency} {product.credit_price}</option>)}
        </select></label>
        <label>Cantidad {index + 1}<input type="number" min={1} required value={line.quantity || ''} onChange={e => changeLine(index, { quantity: Number(e.target.value) })} /></label>
        {lines.length > 1 && <div className="actions"><button type="button" className="secondary" onClick={() => {
          setLines(rows => rows.filter((_, i) => i !== index))
          setPreview(undefined)
        }}>Quitar ítem {index + 1}</button></div>}
      </div>)}
      <div className="actions"><button disabled={busy}>Previsualizar</button>
        <button type="button" className="secondary" onClick={() => {
          setLines(rows => [...rows, { product_id: 0, quantity: 1 }])
          setPreview(undefined)
        }}>Agregar ítem</button></div>
    </form>
    {preview && <section className="stack panel">
      <h2>{preview.id ? 'Venta registrada #' + preview.id : 'Detalle del financiamiento'}</h2>
      <div className="fields"><p>Capital · {preview.currency} {preview.capital}</p>
        <p>Crédito disponible · {preview.currency} {preview.credit_available}</p>
        <p>Primer vencimiento · {preview.reference_due}</p>
        <p>Frecuencia · Cada 15 días · {preview.installments.length} cuotas</p>
      </div>
      <ScheduleTable installments={preview.installments} rates={preview} />
      {!preview.id && <div><button onClick={() => void confirm()} disabled={busy}>Confirmar venta</button></div>}
    </section>}
  </>
}

type SavedSchedule = {
  id: number; currency: string; capital: string; principal_pending: string
  financed_principal: string; tea: string; period_rate: string; period_days: number
  months: number | null; period_count: number | null
  grace_days: number; grace_interest: string; installments: Installment[]
}

export function Schedules({ openSimulator }: { openSimulator: () => void }) {
  const [clients, setClients] = useState<Client[]>([])
  const [results, setResults] = useState<SavedSchedule[]>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    void api<Client[]>('/clients').then(setClients).catch(failure => setError(failure.message))
  }, [])
  async function consult(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const client = formValues(event.currentTarget).client
    setError('')
    setResults(undefined)
    setBusy(true)
    try {
      setResults(await api<SavedSchedule[]>('/clients/' + client + '/schedules'))
    } catch (failure) { setError((failure as Error).message) }
    finally { setBusy(false) }
  }
  return <>
    <div className="page-head"><h1>Cronogramas</h1>
      <button className="secondary" onClick={openSimulator}>Ver ejemplos quincenales</button></div>
    {error && <p className="error" role="alert">{error}</p>}
    <form className="panel stack" onSubmit={consult} onChange={() => setResults(undefined)}>
      <label>Cliente<select name="client" required><option value="">Selecciona un cliente</option>
        {clients.map(client => <option key={client.id} value={client.id}>{client.name}</option>)}
      </select></label>
      <div><button disabled={busy}>Consultar cronogramas</button></div>
    </form>
    {results?.length === 0 && <p>El cliente aún no tiene ventas financiadas en cuotas.</p>}
    {results?.map(row => <section className="panel stack" key={row.id}>
      <h2>Venta #{row.id}</h2>
      <ScheduleData entries={[
        ['Precio de venta', row.currency + ' ' + row.capital],
        ['Préstamo', row.currency + ' ' + row.capital],
        ['Frecuencia', row.period_days === 15 ? 'Cada 15 días' : 'Mensual (mes comercial de 30 días)'],
        ['Plazo total', row.period_count !== null ? row.period_count * row.period_days + ' días'
          : row.months + (row.months === 1 ? ' mes' : ' meses')],
        ['N.º de periodos', String(row.installments.length)],
        ['Gracia inicial', row.grace_days ? row.grace_days + ' días antes de las cuotas' : 'Sin gracia'],
        ['Saldo tras la gracia', row.currency + ' ' + row.financed_principal],
        ['Capital pendiente', row.currency + ' ' + row.principal_pending],
      ]} />
      <ScheduleTable installments={row.installments} rates={row} showPayment />
    </section>)}
  </>
}
