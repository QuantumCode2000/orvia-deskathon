'use strict'

const sdk = window.deska
const field = (id) => document.getElementById(id)
const format = new Intl.NumberFormat('es-BO', {minimumFractionDigits: 2, maximumFractionDigits: 2})
const currency = (cents) => 'Bs ' + format.format(cents / 100)
const validCents = (value) => Number.isSafeInteger(value) && value >= 0
const message = (text) => { field('status').textContent = text }
let visibleId
let pending = Promise.resolve()

function serialized(work) {
  const result = pending.then(work)
  pending = result.catch(() => {})
  return result
}

function parseReport(text) {
  const data = JSON.parse(text)
  if (data?.formato !== 'orvia.cierre.v1' || data.moneda !== 'BOB' ||
      !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(data.id) ||
      typeof data.empresa !== 'string' || !data.empresa.trim() || data.empresa.length > 160 ||
      !/^\d{4}-\d{2}-\d{2}$/.test(data.fecha) || typeof data.corte !== 'string' ||
      data.corte.length > 40 || !Number.isFinite(Date.parse(data.corte)) ||
      !validCents(data.ventas) || data.ventas > 1e9 || !validCents(data.centavos)) {
    throw Error('invalid')
  }
  const {id, empresa, fecha, corte, ventas, centavos} = data
  return {id, empresa, fecha, corte, ventas, centavos}
}

async function summary() {
  const report = await sdk.storage.get('informe')
  if (!report) return {estado: 'sin_informe'}
  const counted = await sdk.storage.get('cobro-' + report.id)
  if (counted == null) return {...report, estado: 'pendiente'}
  const diferencia = counted - report.centavos
  return {...report, cobrado: counted, diferencia,
    estado: diferencia === 0 ? 'cuadra' : diferencia < 0 ? 'faltante' : 'excedente'}
}

function render(data) {
  const loaded = !!data.id
  field('empty').hidden = loaded
  field('report').hidden = !loaded
  if (visibleId !== data.id) field('amount').value = ''
  visibleId = data.id
  if (!loaded) return
  field('company').textContent = data.empresa
  const time = new Intl.DateTimeFormat('es-BO', {timeZone: 'America/La_Paz', timeStyle: 'short'})
  field('cut').textContent = data.fecha + ' · Corte a las ' + time.format(new Date(data.corte)) + ' (La Paz)'
  field('expected').textContent = currency(data.centavos)
  field('receipts').textContent = data.ventas + (data.ventas === 1 ? ' venta' : ' ventas')
  const balance = field('balance')
  if (data.estado === 'pendiente') { balance.textContent = 'Conteo pendiente'; return }
  const detail = data.estado === 'cuadra' ? 'El cierre cuadra'
    : (data.estado === 'faltante' ? 'Faltan ' : 'Sobran ') + currency(Math.abs(data.diferencia))
  balance.textContent = detail + ' · Cobrado ' + currency(data.cobrado)
}

async function run(action, input) {
  if (action === 'consultar_cierre') {
    const data = await summary()
    render(data)
    return data
  }
  if (action === 'importar_cierre') {
    let report
    try { report = parseReport(input.informe) } catch { return {ok: false, error: 'invalid'} }
    const existing = await sdk.storage.get('informe')
    if (existing?.id === report.id && JSON.stringify(existing) !== JSON.stringify(report)) {
      return {ok: false, error: 'conflict'}
    }
    await sdk.storage.set('informe', report)
  } else if (action === 'conciliar_cobros') {
    if (!validCents(input.centavos)) return {ok: false, error: 'invalid'}
    const report = await sdk.storage.get('informe')
    if (!report) return {ok: false, error: 'not_found'}
    if (report.id !== input.id) return {ok: false, error: 'conflict'}
    await sdk.storage.set('cobro-' + report.id, input.centavos)
  } else return {ok: false, error: 'invalid'}
  message('')
  render(await summary())
  return {ok: true}
}

function reportFailure() { message('No se pudo guardar o leer el cierre. Vuelve a intentarlo.') }

field('file').addEventListener('change', async (event) => {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  try {
    if (file.size > 4000) throw Error('invalid')
    const text = await file.text()
    const result = await serialized(() => run('importar_cierre', {informe: text}))
    if (!result.ok) throw Error('invalid')
  } catch { message('Abre un archivo de cierre diario exportado desde ORVIA.') }
})

field('compare').addEventListener('submit', async (event) => {
  event.preventDefault()
  const value = field('amount').value.trim().replace(',', '.')
  if (!/^\d+(\.\d{1,2})?$/.test(value)) { message('Escribe el importe con hasta dos decimales.'); return }
  const [whole, fraction = ''] = value.split('.')
  const centavos = Number(whole + fraction.padEnd(2, '0'))
  const id = visibleId
  try {
    const result = await serialized(() => run('conciliar_cobros', {id, centavos}))
    if (!result.ok) message('Revisa el importe y el informe abierto.')
  } catch { reportFailure() }
})

if (sdk) {
  sdk.on('agent.action', async ({callId, action, input}) => {
    try {
      const result = await serialized(() => run(action, input))
      await sdk.agent.respond(callId, result)
    } catch {
      reportFailure()
      if (action !== 'consultar_cierre') await sdk.agent.respond(callId, {ok: false, error: 'failed'})
    }
  })
  const refresh = () => serialized(async () => render(await summary())).catch(reportFailure)
  sdk.on('visibility', ({visible}) => { if (visible) void refresh() })
  window.addEventListener('focus', refresh)
  sdk.ready().then(refresh).catch(reportFailure)
} else {
  message('Abre este panel desde Deska.')
}
