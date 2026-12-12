import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'
import { preview } from 'vite'

// Browser contract test against the built SPA with controlled company-specific responses.
const server = await preview({ configFile: false, preview: { host: '127.0.0.1', port: 0 } })
let browser
try {
  browser = await chromium.launch({ executablePath: process.env.ORVIA_CHROMIUM || undefined })
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 }, locale: 'es-BO' })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('dialog', async (dialog) => { errors.push(dialog.message()); await dialog.dismiss() })
  const chat = page.getByRole('region', { name: 'Conversación' })
  const input = chat.getByRole('textbox', { name: 'Instrucción para Core' })
  const button = (name) => chat.getByRole('button', { name, exact: true })
  const stockAction = { label: 'Consultar existencias', text: 'Consulta las existencias de té' }
  const question = { original: 'Crea té', question: '¿Confirmas el alta?' }
  const done = (id, text, result, sentAt = Date.now()) => ({
    id, text, sentAt, answeredAt: sentAt, status: 'done', result: { steps: [], ...result },
  })
  const history = {
    market: [done('older-market', 'Hola', { message: '¿En qué te ayudo?', actions: [stockAction] }, 10)],
    cafe: [done('older-cafe', '¿Qué puedo consultar?', { message: 'Puedes ver el inventario.', actions: [stockAction] }, 10)],
  }
  const commands = []
  let resumeCreate
  const createInProgress = new Promise(resolve => { resumeCreate = resolve })
  await page.route('**/api/**', async (route) => {
    const [, , resource, company, endpoint] = new URL(route.request().url()).pathname.split('/')
    if (resource === 'session') return route.fulfill({ json: {
      user: { id: 'demo', name: 'Ana', role: 'owner' }, ai: { enabled: false, model: '' },
      companies: [
        { id: 'market', name: 'Mercado', role: 'owner' },
        { id: 'cafe', name: 'Café', role: 'viewer' },
      ],
    } })
    if (endpoint === 'dashboard') return route.fulfill({ json: {
      products: [], sales: [], activity: [], modules: ['inventory'], currency: 'BOB',
    } })
    if (endpoint === 'conversation') return route.fulfill({ json: { turns: history[company], before: null } })
    assert.equal(endpoint, 'commands')
    const body = route.request().postDataJSON()
    commands.push({ company, ...body })
    let result
    if (body.text === question.original) {
      result = { message: question.question, clarification: { ...question, proposalId: body.requestId }, actions: [
        { label: 'Crear producto', text: 'Sí, créalo' }, { label: 'Cancelar', text: 'Cancela el alta' },
      ] }
    } else if (body.text === 'Sí, créalo') {
      await createInProgress
      result = { message: 'Té creado.', actions: [{ label: 'Cambiar precio', text: 'Cambia su precio' }] }
    } else {
      assert.equal(body.text, stockAction.text)
      result = { message: 'Hay dos almacenes.', warehouses: [
        { name: 'Central', total: 5, balances: [{ product: 'Té', sku: 'TE', quantity: 5 }] },
        { name: 'Depósito', total: 0, balances: [] },
      ] }
    }
    const turn = done(body.requestId, body.text, result)
    history[company].push(turn)
    await route.fulfill({ contentType: 'application/x-ndjson', body: JSON.stringify({ type: 'result', result: turn.result }) + '\n' })
  })

  await page.goto('http://127.0.0.1:' + server.httpServer.address().port)
  await button(stockAction.label).waitFor()
  await input.fill(question.original)
  await input.press('Enter')
  await button('Crear producto').waitFor()
  assert.equal(await button(stockAction.label).count(), 0)
  assert.deepEqual(commands[0].recentIds, ['older-market'])
  // Dismissed clarifications must not have a live confirmation button.
  await button('Nueva instrucción').click()
  assert.equal(await button('Crear producto').count(), 0)
  await input.fill(question.original)
  await input.press('Enter')
  await button('Crear producto').waitFor()
  // A new tab session must be able to resume the server's question.
  await page.evaluate(() => sessionStorage.clear())
  await page.reload()
  await button('Cancelar').waitFor()
  await input.fill('Un borrador pendiente')
  const createRequest = page.waitForRequest(r => r.url().endsWith('/commands'))
  await button('Crear producto').evaluate(el => { el.click(); el.click() })
  await createRequest
  await chat.getByText('Procesando tu instrucción…').waitFor()
  assert.equal(await button('Crear producto').count(), 0)
  resumeCreate()
  await button('Cambiar precio').waitFor()
  assert.equal(commands.length, 3)
  const [first, second, create] = commands
  assert.equal(create.company, 'market')
  assert.equal(create.text, 'Sí, créalo')
  assert.deepEqual(create.clarification, { ...question, proposalId: second.requestId })
  assert.deepEqual(create.recentIds, ['older-market', first.requestId, second.requestId])
  assert.equal(new Set(commands.map(c => c.requestId)).size, 3)
  assert.equal(await input.inputValue(), 'Un borrador pendiente')
  assert.equal(await chat.getByText('Té creado.', { exact: true }).count(), 1)

  const companySelect = page.getByLabel('Cambiar empresa')
  await companySelect.selectOption('cafe')
  await button(stockAction.label).click()
  const balances = chat.getByRole('table', { name: 'Existencias por almacén' })
  await balances.getByRole('rowheader', { name: 'Sin existencias' }).waitFor()
  assert.equal(await button('Cambiar precio').count(), 0)
  assert.equal(commands[3].company, 'cafe')
  assert.deepEqual(commands[3].recentIds, ['older-cafe'])
  assert.equal(commands[3].clarification, undefined)
  await page.setViewportSize({ width: 390, height: 800 })
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  await companySelect.selectOption('market')
  await button('Cambiar precio').waitFor()
  assert.equal(await balances.count(), 0)
  assert.deepEqual(errors, [])
  console.log('OK: contexto, historial, confirmación única, acciones vigentes y aislamiento de empresas.')
} finally {
  await browser?.close()
  await new Promise(resolve => server.httpServer.close(resolve))
}
