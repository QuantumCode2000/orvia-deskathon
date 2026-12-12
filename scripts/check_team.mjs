import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'

const origin = process.argv[2]
const browser = await chromium.launch({ executablePath: process.env.ORVIA_CHROMIUM || undefined })
try {
  const page = await browser.newPage({ viewport: { width: 1360, height: 900 } })
  await page.goto(origin)
  const chat = page.getByRole('region', { name: 'Conversación' })
  const input = chat.getByRole('textbox', { name: 'Instrucción para Core' })
  const base = origin + '/api/companies/mercado-andino'
  const products = async () => (await (await page.request.get(base + '/dashboard')).json()).products
  async function send(message) {
    await input.fill(message)
    const delivered = page.waitForResponse(r => r.url() === base + '/commands' && r.request().method() === 'POST')
    await chat.getByRole('button', { name: 'Ejecutar instrucción' }).click()
    const response = await delivered
    const requestId = response.request().postDataJSON().requestId
    let turn
    for (let attempt = 0; attempt < 180; attempt++) {
      const history = await (await page.request.get(base + '/conversation')).json()
      turn = history.turns.find(t => t.id === requestId)
      if (turn?.result || turn?.answeredAt) break
      await new Promise(resolve => setTimeout(resolve, 500))
    }
    assert.ok(turn?.result?.tasks, turn?.error || turn?.result?.message || 'Falta la entrega del equipo')
    const tasks = turn.result.tasks
    console.log(tasks.map(t => t.worker + ' → ' + t.operation).join(', '))
    await chat.getByRole('list', { name: 'Resultados de las tareas' }).last().waitFor()
    return turn.result
  }
  await input.waitFor()
  const before = await products()
  const result = await send('No toques Aceite Fino, Leche PIL ni Quinua real. Cambia el precio de Coca-Cola y Agua mineral a 9 y dame un informe de los cambios.')
  const report = chat.getByRole('region', { name: 'Informe del pedido' })
  assert.deepEqual(result.tasks.map(t => t.agent), ['Inventario', 'Inventario'])
  assert.deepEqual(result.workReport.changes.map(c => [c.product, c.before, c.after]).sort(), [
    ['Agua mineral', 6, 9], ['Coca-Cola', 8.5, 9]])
  assert.equal(await report.getByRole('listitem').count(), 2)
  const after = await products()
  for (const original of before) {
    const current = after.find(p => p.sku === original.sku)
    assert.deepEqual(current, ['BEB-001','BEB-007'].includes(original.sku) ? { ...original, price:9 } : original)
  }
  const joint = await send('Se reventaron 20 botellas de Coca-Cola, descuéntalas del inventario y cambia su precio a 10 bolivianos.')
  assert.deepEqual(joint.tasks.map(t => t.operation), ['out', 'price'])
  const item = (await products()).find(p => p.sku === 'BEB-001')
  assert.equal(item.stock, before.find(p => p.sku === item.sku).stock - 20)
  assert.equal(item.price, 10)
  const reads = await send('Cuántas Coca-Colas me quedan y dime cuánto vendí hoy')
  assert.deepEqual(reads.tasks.map(t => t.agent), ['Inventario','Financiero'])
  const sales = reads.tasks.find(t => t.result.salesReport)
  assert.ok(sales?.result.salesReport)
  assert.equal((await page.request.get(base + '/sales-reports/' + sales.requestId + '/export.csv')).status(), 200)
  await page.reload()
  await report.waitFor()
  assert.equal(await chat.getByRole('list', { name: 'Resultados de las tareas' }).count(), 3)
  console.log('Verificados tres productos protegidos, dos precios con antes y después, salida de 20 unidades, informe de ventas descargable e historial tras recargar.')
} finally {
  await browser.close()
}
