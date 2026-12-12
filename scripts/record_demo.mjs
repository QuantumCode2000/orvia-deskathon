import assert from 'node:assert/strict'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { chromium } from 'playwright-core'

const origin = process.argv[2]
const directory = '.runtime/video'
await mkdir(directory, {recursive: true})
const browser = await chromium.launch({executablePath: process.env.ORVIA_CHROMIUM || undefined})
async function replyTo(page, text) {
  const turn = await page.waitForFunction(text => {
    const key = 'orvia.chat.v1.' + JSON.stringify(['alex-rivera', 'mercado-andino'])
    const last = JSON.parse(sessionStorage.getItem(key) || '{"turns":[]}').turns.at(-1)
    return last?.text === text && last.status !== 'sending' ? last : false
  }, text, {timeout:60000})
  const value = await turn.jsonValue()
  assert.equal(value.status, 'done', value.error)
  return value.result
}
try {
  const size = {width: 1366, height: 850}
  const context = await browser.newContext({viewport: size, locale: 'es-BO', recordVideo: {dir: directory, size}})
  const page = await context.newPage()
  const start = Date.now()
  const marks = []
  const mark = (caption) => marks.push([(Date.now() - start) / 1000, caption])
  mark('ORVIA ayuda a quien atiende una tienda a registrar lo que acaba de vender.')
  await page.goto(origin)
  const chat = page.getByRole('region', {name: 'Conversación'})
  const system = page.getByRole('region', {name: 'Sistema de la empresa'})
  const input = chat.getByRole('textbox', {name: 'Instrucción para Core'})
  const hold = (ms) => page.waitForTimeout(ms)
  async function say(text, typing = 42) {
    await input.pressSequentially(text, {delay: typing})
    await hold(650)
    await input.press('Enter')
    const result = await replyTo(page, text)
    if (!result.salesReport) await chat.getByText(result.message, {exact: true}).first().waitFor()
    return result
  }
  await input.waitFor()
  const dashboard = async () => (await page.request.get(origin + '/api/companies/mercado-andino/dashboard')).json()
  const stock = (d) => d.products.find(p => p.sku === 'BEB-001').stock
  const before = await dashboard()
  await hold(1800)
  mark('La persona escribe lo que pasó en el mostrador, con sus propias palabras.')
  const sale = await say('Me acaban de comprar dos Coca-Colas, anota la venta porfa.')
  assert.equal(sale.interpreter.source, 'openrouter')
  assert.equal(sale.sale.total, 17)
  await system.getByRole('heading', {name: 'Comprobante de venta'}).waitFor()
  mark('La venta ya está registrada. ORVIA abre el comprobante de Bs 17.')
  await hold(5200)
  await chat.getByRole('button', {name:'Ver actividad',exact:true}).click()
  await system.getByRole('heading', {name:'Pasos confirmados'}).waitFor()
  mark('El coordinador reparte el trabajo. Comercial calcula, Inventario descuenta y Financiero registra el ingreso.')
  await hold(7400)
  const after = await dashboard()
  assert.equal(stock(after), stock(before) - 2)
  assert.equal(after.sales.length, before.sales.length + 1)
  const remaining = await say('¿Y cuántas quedan de esas?')
  assert.equal(remaining.view.productId, before.products.find(p => p.sku === 'BEB-001').id)
  mark('ORVIA recuerda el producto. El inventario muestra las dos unidades que salieron.')
  await hold(5000)
  mark('Al cerrar la tienda, la misma persona pide las ventas del día.')
  const report = await say('¿Cómo nos fue hoy con las ventas?')
  assert.ok(report.salesReport)
  await system.getByRole('heading', {name:'Ventas de hoy'}).waitFor()
  await hold(4000)
  const event = page.waitForEvent('download')
  await system.getByRole('button', {name:'Descargar CSV'}).click()
  const file = directory + '/ventas.csv'
  await (await event).saveAs(file)
  const csv = await readFile(file, 'utf8')
  assert.ok(csv.includes(sale.sale.number))
  mark('El informe se puede llevar. El CSV descargado incluye la venta que acabamos de registrar.')
  await hold(3000)
  const video = page.video()
  await context.close()
  await video.saveAs(directory + '/tienda.webm')
  await writeFile(directory + '/tomas.json', JSON.stringify(marks))
  console.log(JSON.stringify({receipt: sale.sale.number, stockBefore: stock(before), stockAfter: stock(after), total: report.salesReport.revenue}))

  // Exercise the reported conversation through its normal UI in a fresh chat.
  const check = await browser.newPage({viewport:{width:390,height:844}})
  await check.goto(origin)
  const mobile = check.getByRole('region',{name:'Conversación'})
  const textbox = mobile.getByRole('textbox',{name:'Instrucción para Core'})
  await mobile.getByText('¿Cómo nos fue hoy con las ventas?',{exact:true}).waitFor()
  async function send(text) {
    await textbox.fill(text)
    await textbox.press('Enter')
    return replyTo(check, text)
  }
  await send('agrega pepsis a mi invenatios')
  const partial = await send('pepsi es un nuevo producto')
  assert.equal(partial.clarification.productDraft.name.toLowerCase(),'pepsi')
  await send('Tengo doce botellas')
  await send('Las vendo a ocho bolivianos')
  const created = await send('Cada una me costó cinco')
  assert.equal(created.product.stock,12)
  assert.equal(created.product.price,8)
  assert.equal(created.product.cost,5)
  await check.getByRole('region',{name:'Sistema de la empresa'}).getByText('Pepsi',{exact:true}).first().waitFor()
  const old = await browser.newPage()
  await old.goto(origin)
  await old.getByRole('log').getByText('Cada una me costó cinco', {exact:true}).waitFor()
  await old.getByRole('log').getByText('agrega pepsis a mi invenatios', {exact:true}).waitFor()
  console.log('Alta desde el chat móvil y recuperación del historial en dos navegadores limpios verificadas.')
} finally {
  await browser.close()
}
