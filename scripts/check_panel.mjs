import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
import path from 'node:path'
import { chromium } from 'playwright-core'

const origin = process.argv[2]
if (!origin) throw new Error('Ejecuta scripts/check_panel.py para usar una base de prueba aislada.')
const browser = await chromium.launch({ executablePath: process.env.ORVIA_CHROMIUM || undefined })
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'es-BO' })
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  const screenshot = async (name) => {
    const folder = process.env.ORVIA_SCREENSHOT_DIR
    if (!folder) return
    await mkdir(folder, { recursive: true })
    await page.screenshot({ path: path.join(folder, name + '.png') })
  }
  const chat = page.getByRole('region', { name: 'Conversación' })
  const system = page.getByRole('region', { name: 'Sistema de la empresa' })
  const log = chat.getByRole('log')
  const navigate = (name) =>
    system.getByRole('navigation').getByRole('button', { name, exact: true }).click()
  const input = chat.getByRole('textbox', { name: 'Instrucción para Core' })
  const send = () => chat.getByRole('button', { name: 'Ejecutar instrucción' }).click()
  const mobile = page.getByRole('navigation', { name: 'Vista del espacio de trabajo' })
  const dashboard = async (id = 'mercado-andino') =>
    (await page.request.get(origin + '/api/companies/' + id + '/dashboard')).json()
  const stock = (snapshot) => snapshot.products.find((p) => p.name === 'Coca-Cola').stock
  const checkWidth = async () =>
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await page.goto(origin)
  await input.waitFor()
  for (const width of [960, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    const [left, right] = await Promise.all([chat.boundingBox(), system.boundingBox()])
    assert.ok(Math.abs(left.width - right.width) <= 1 && left.x + left.width <= right.x + 1)
    assert.ok(Math.abs(left.y - right.y) <= 1)
    await checkWidth()
  }
  await page.evaluate(() => document.fonts.ready)
  await screenshot('escritorio-inicial')
  const before = await dashboard()
  // Pause delivery after the first genuine server event to inspect the intermediate UI.
  await page.evaluate(() => {
    const originalFetch = window.fetch.bind(window)
    window.fetch = async (...args) => {
      const response = await originalFetch(...args)
      if (!String(args[0]).endsWith('/commands')) return response
      window.fetch = originalFetch
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
      let first = true
      let pending = ''
      const encoder = new TextEncoder()
      const body = new ReadableStream({
        async start(controller) {
          try {
            while (true) {
              const { value, done } = await reader.read()
              if (done) break
              pending += value
              const lines = pending.split('\n')
              pending = lines.pop()
              for (const line of lines) {
                controller.enqueue(encoder.encode(line + '\n'))
                if (first && line) {
                  first = false
                  await new Promise((resolve) => {
                    window.resumeFirstCommand = resolve
                  })
                }
              }
            }
            if (pending) controller.enqueue(encoder.encode(pending))
            controller.close()
          } catch (err) {
            controller.error(err)
          }
        },
      })
      return new Response(body, { headers: response.headers, status: response.status })
    }
  })
  await chat.getByRole('button', { name: 'Registrar venta', exact: true }).click()
  const saleText = 'Registra una venta de cinco Coca-Colas'
  assert.equal(await input.inputValue(), saleText)
  await send()
  await system.getByText('Verificando el acceso a la empresa', { exact: true }).waitFor()
  assert.equal(await system.getByText('Agente en ejecución', { exact: true }).count(), 1)
  assert.equal(await system.getByRole('button', { name: 'Abrir comprobante' }).count(), 0)
  await page.evaluate(() => window.resumeFirstCommand())
  await system.getByRole('heading', { name: 'Comprobante de venta' }).waitFor()
  assert.equal(new URL(page.url()).hash, '#ventas')
  await chat.getByRole('button', { name: 'Ver comprobante', exact: true }).waitFor()
  await screenshot('escritorio-venta')
  await system.getByRole('button', { name: 'Abrir comprobante' }).click()
  const dialog = page.getByRole('dialog')
  await dialog
    .getByText(/42[,.]50/)
    .first()
    .waitFor()
  await page.keyboard.press('Escape')
  const after = await dashboard()
  assert.equal(stock(after), stock(before) - 5)
  assert.equal(after.sales.length, before.sales.length + 1)
  assert.equal(after.sales[0].total, 42.5)
  assert.ok(after.activity.some((e) => e.saleId === after.sales[0].id))
  await navigate('Ventas')
  await system.getByRole('button', { name: after.sales[0].number, exact: true }).click()
  await dialog.getByText(after.sales[0].number, { exact: true }).waitFor()
  await page.keyboard.press('Escape')
  assert.equal(await log.getByText(saleText, { exact: true }).count(), 1)
  await input.fill('Vende 99999 Coca-Colas')
  await send()
  await log.getByRole('alert').filter({ hasText: 'Stock insuficiente' }).waitFor()
  await system.getByRole('alert').filter({ hasText: 'Stock insuficiente' }).waitFor()
  assert.equal(stock(await dashboard()), stock(after))
  await navigate('Inventario')
  await system.getByRole('row').filter({ hasText: 'Coca-Cola' }).waitFor()
  await navigate('Auditoría')
  await system.getByRole('heading', { name: 'Auditoría', exact: true }).waitFor()
  await navigate('Empresa')
  await system.getByRole('heading', { name: 'Empresa', exact: true }).waitFor()
  await page.getByLabel('Cambiar empresa').selectOption('cafe-altura')
  await chat
    .getByText(/Café Altura/)
    .first()
    .waitFor()
  assert.equal(await log.getByText(saleText, { exact: true }).count(), 0)
  await navigate('En vivo')
  await chat.getByRole('button', { name: 'Consultar stock', exact: true }).click()
  assert.doesNotMatch(await input.inputValue(), /Coca-Cola/)
  await send()
  await system.getByRole('table', { name: 'Catálogo de productos' }).waitFor()
  assert.equal(await system.locator('tbody tr').count(), 1)
  assert.equal(new URL(page.url()).hash, '#inventario')
  const forbidden = await page.request.post(origin + '/api/companies/cafe-altura/commands', {
    data: { text: 'Vende 1 Café americano', requestId: 'forbidden-browser' },
  })
  assert.equal(forbidden.status(), 403)
  await page.reload()
  await input.waitFor()
  assert.equal(await page.getByLabel('Cambiar empresa').inputValue(), 'cafe-altura')
  // The API attempt above is also a conversation turn, including its permission error.
  await log.getByText('Vende 1 Café americano', { exact: true }).waitFor()
  assert.equal(await log.getByRole('article', { name: 'Tu mensaje' }).count(), 2)
  const cafe = await dashboard('cafe-altura')
  await input.fill('necesito que me digas que ventas existieron el dia de hoy ?')
  await send()
  const today = log.getByRole('region', { name: 'Ventas de hoy' }).last()
  await system.getByRole('region', { name: 'Ventas de hoy' }).waitFor()
  await today.getByRole('cell').filter({ hasText: cafe.sales[0].number }).waitFor()
  assert.equal(await today.getByRole('row').count(), 4)
  await input.fill('puedes sacrme un csv de las ventas de hoy /')
  await send()
  await log.getByRole('region', { name: 'Ventas de hoy' }).nth(1).waitFor()
  const fileEvent = page.waitForEvent('download')
  await today.getByRole('button', { name: 'Descargar CSV' }).click()
  const file = await fileEvent
  assert.match(file.suggestedFilename(), /^ventas-cafe-altura-.*\.csv$/)
  const stream = await file.createReadStream()
  const chunks = []
  for await (const chunk of stream) chunks.push(chunk)
  const csv = Buffer.concat(chunks).toString('utf8')
  assert.equal(csv.trim().split('\r\n').length, 4)
  assert.ok(csv.includes(cafe.sales[0].number) && csv.includes(cafe.sales[0].product))
  await screenshot('chat-informe-diario')
  await input.fill('¿Y las totales?')
  await send()
  const all = log.getByRole('region', { name: 'Ventas totales' }).last()
  await system.getByRole('region', { name: 'Ventas totales' }).waitFor()
  await all.getByRole('button', { name: 'Página siguiente de ventas' }).click()
  await all.getByRole('cell').filter({ hasText: cafe.sales[5].number }).waitFor()
  await input.fill('¿Y en CSV?')
  await send()
  await log.getByRole('region', { name: 'Ventas totales' }).nth(1).waitFor()
  await page.setViewportSize({ width: 390, height: 844 })
  await mobile.getByRole('button', { name: 'Chat', exact: true }).click()
  await all.getByRole('button', { name: 'Descargar CSV' }).waitFor()
  await checkWidth()
  assert.ok(await all.evaluate((el) => el.scrollWidth <= el.clientWidth + 1))
  await screenshot('movil-informe')
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.getByLabel('Cambiar empresa').selectOption('mercado-andino')
  await log.getByText(saleText, { exact: true }).waitFor()
  assert.equal(await log.getByRole('article', { name: 'Tu mensaje' }).count(), 2)
  await page.setViewportSize({ width: 390, height: 844 })
  await mobile.getByRole('button', { name: 'Chat', exact: true }).click()
  assert.ok((await chat.isVisible()) && !(await system.isVisible()))
  await checkWidth()
  await screenshot('movil-chat')
  await mobile.getByRole('button', { name: 'Sistema', exact: true }).click()
  assert.ok((await system.isVisible()) && !(await chat.isVisible()))
  await checkWidth()
  await screenshot('movil-sistema')
  await navigate('Inventario')
  await system.getByRole('row').filter({ hasText: 'Coca-Cola' }).waitFor()
  await checkWidth()
  await mobile.getByRole('button', { name: 'Chat', exact: true }).click()
  await log.getByRole('button', { name: /Ver actividad de Registra/ }).click()
  await system.getByRole('heading', { name: 'Pasos confirmados' }).waitFor()
  assert.ok(await system.isVisible())
  await page.setViewportSize({ width: 1328, height: 850 })
  await navigate('Inventario')
  const search = system.getByRole('searchbox', { name: 'Buscar por nombre, categoría o SKU' })
  const stockFilter = system.getByRole('combobox', { name: 'Filtrar por disponibilidad' })
  await search.fill('producto inexistente')
  await stockFilter.selectOption('low')
  await system.getByText('Ningún producto coincide con los filtros.').waitFor()
  const catalogRequest = 'osea todos los productos del inventario quiero ver cuales son'
  await input.fill(catalogRequest)
  await send()
  const table = system.getByRole('table', { name: 'Catálogo de productos' })
  const expectedProducts = (await dashboard()).products
  const checkCatalog = async () => {
    await table.waitFor()
    assert.equal(new URL(page.url()).hash, '#inventario')
    assert.equal(await stockFilter.inputValue(), 'all')
    assert.equal(await search.inputValue(), '')
    assert.equal(await table.locator('tbody tr').count(), expectedProducts.length)
    for (const product of expectedProducts)
      await table.getByText(product.name, { exact: true }).waitFor()
  }
  await checkCatalog()
  await search.fill('Coca')
  await log.getByRole('button', { name: 'Abrir inventario', exact: true }).last().click()
  await checkCatalog()
  for (const width of [1660, 1328, 960, 821, 820, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 850 })
    await checkWidth()
    assert.ok(await system.isVisible())
    assert.ok(
      await table.evaluate((el) => {
        const viewport = el.closest('.system-body').getBoundingClientRect()
        return (
          el.parentElement.scrollWidth <= el.parentElement.clientWidth + 1 &&
          [...el.querySelectorAll('tbody tr:first-child td, tbody tr:first-child button')].every(
            (cell) => {
              const rect = cell.getBoundingClientRect()
              return !rect.width || (rect.left >= viewport.left && rect.right <= viewport.right + 1)
            },
          )
        )
      }),
      'Catálogo desbordado con ' + width + ' px',
    )
    if ([1328, 960, 390, 320].includes(width)) await screenshot('inventario-' + width)
  }
  await table.getByRole('button', { name: 'Editar precio de Coca-Cola' }).click()
  await dialog.waitFor()
  await page.keyboard.press('Escape')
  // Restore the pending clarification saved by the earlier release, then answer it on mobile.
  const identity = await (await page.request.get(origin + '/api/session')).json()
  await page.evaluate(
    ({ userId, original }) => {
      const question = '¿Cuál es el nombre o SKU del producto?'
      const id = 'legacy-catalog-question'
      const entry = {
        id,
        text: original,
        sentAt: Date.now(),
        answeredAt: Date.now(),
        status: 'done',
        result: { message: question, steps: [], clarification: { original, question } },
      }
      sessionStorage.setItem(
        'orvia.chat.v1.' + JSON.stringify([userId, 'mercado-andino']),
        JSON.stringify({ turns: [entry], questionId: id }),
      )
    },
    { userId: identity.user.id, original: catalogRequest },
  )
  await page.reload()
  await mobile.getByRole('button', { name: 'Chat', exact: true }).click()
  await input.fill('todo carajo todos')
  await chat.getByRole('button', { name: 'Enviar respuesta' }).click()
  await checkCatalog()
  assert.ok(!(await chat.isVisible()) && (await system.isVisible()))
  await mobile.getByRole('button', { name: 'Chat', exact: true }).click()
  assert.ok(await chat.getByRole('button', { name: 'Ejecutar instrucción' }).isVisible())
  await page.setViewportSize({ width: 1328, height: 850 })
  const ask = async (text) => {
    await input.fill(text)
    await send()
  }
  for (const [command, heading, hash] of [
    ['Abre auditoría', 'Auditoría', 'auditoria'],
    ['Llévame a ventas', 'Registro de ventas', 'ventas'],
    ['Muéstrame la empresa', 'Empresa', 'empresa'],
    ['Abre en vivo', 'Red de agentes', 'resumen'],
  ]) {
    await ask(command)
    await system.getByRole('heading', { name: heading, exact: true }).waitFor()
    assert.equal(new URL(page.url()).hash, '#' + hash)
    await input.waitFor({ state: 'visible' })
    await page.waitForFunction(() => !document.querySelector('textarea').disabled)
  }
  await ask(
    'Crea el producto Té | SKU TE-PRUEBA | categoría Infusiones | precio 9 | costo 2 | stock 0 | mínimo 2',
  )
  await table.getByRole('row').filter({ hasText: 'TE-PRUEBA' }).waitFor()
  assert.equal(await table.locator('tbody tr').count(), 1)
  await ask('Consulta el stock bajo')
  await table.waitFor()
  assert.equal(await stockFilter.inputValue(), 'reorder')
  const expectedLow = (await dashboard()).products.filter((p) => p.stock <= p.minStock)
  assert.equal(await table.locator('tbody tr').count(), expectedLow.length)
  await table.getByText('TE-PRUEBA', { exact: false }).first().waitFor()
  for (const command of [
    'Ingresa 2 TE-PRUEBA',
    'Retira 1 TE-PRUEBA',
    'Cambia el precio de TE-PRUEBA a 11',
  ]) {
    await ask(command)
    await table.getByRole('row').filter({ hasText: 'TE-PRUEBA' }).waitFor()
    assert.equal(await table.locator('tbody tr').count(), 1)
    assert.equal(await search.inputValue(), 'TE-PRUEBA')
  }
  const finalProduct = (await dashboard()).products.find((p) => p.sku === 'TE-PRUEBA')
  assert.equal(finalProduct.stock, 1)
  assert.equal(finalProduct.price, 11)
  const priorWithdrawal = await dashboard()
  await ask('quita todas las coca colas del inventario')
  await chat.getByText('Retiré ' + stock(priorWithdrawal) + ' unidades de Coca-Cola. El saldo en toda la empresa quedó en 0.', { exact: true }).waitFor()
  await table.getByRole('row').filter({ hasText: 'BEB-001' }).waitFor()
  assert.equal(await table.locator('tbody tr').count(), 1)
  const afterWithdrawal = await dashboard()
  assert.equal(stock(afterWithdrawal), 0)
  assert.deepEqual(afterWithdrawal.sales, priorWithdrawal.sales)
  await ask('quita todas las Coca-Colas vencidas')
  await chat.getByText(/Para retirar solo un lote o las vencidas/).first().waitFor()
  assert.deepEqual(errors, [])
  console.log(
    'OK · Venta, informes, permisos, catálogo, navegación móvil, retiro total y explicación de límites. Inventario probado de 320 a 1660 px.',
  )
} finally {
  await browser.close()
}
