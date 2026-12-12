import assert from 'node:assert/strict'
import path from 'node:path'
import { chromium } from 'playwright-core'

const origin = process.argv[2]
if (!origin) throw new Error('Ejecuta scripts/check_panel.py --live-voice.')
const file = path.resolve('scripts/fixtures/venta-es.wav')
const browser = await chromium.launch({
  executablePath: process.env.ORVIA_CHROMIUM || undefined,
  args: [
    '--use-fake-device-for-media-stream',
    '--use-fake-ui-for-media-stream',
    '--use-file-for-fake-audio-capture=' + file + '%noloop',
  ],
})
try {
  const context = await browser.newContext({ permissions: ['microphone'], locale: 'es-BO' })
  const page = await context.newPage()
  await page.goto(origin)
  const chat = page.getByRole('region', { name: 'Conversación' })
  const system = page.getByRole('region', { name: 'Sistema de la empresa' })
  await chat.waitFor()
  await page.evaluate(() => {
    const fetch = window.fetch.bind(window)
    window.fetch = async (...args) => {
      const response = await fetch(...args)
      if (String(args[0]).endsWith('/commands')) {
        window.lastCommand = response.clone().text()
      }
      return response
    }
  })
  const sendCommand = async (name) => {
    await page.evaluate(() => {
      window.lastCommand = null
    })
    await chat.getByRole('button', { name }).click()
    await page.waitForFunction(() => Boolean(window.lastCommand), null, { timeout: 60000 })
    const frames = (await page.evaluate(() => window.lastCommand))
      .trim()
      .split('\n')
      .map((line) => JSON.parse(line))
    assert.ok(frames.some((f) => f.type === 'progress' && f.agent === 'Coordinador'))
    const terminal = frames.at(-1)
    assert.equal(terminal.type, 'result', terminal.message)
    return terminal.result
  }
  const snapshot = async () =>
    (await page.request.get(origin + '/api/companies/mercado-andino/dashboard')).json()
  const before = await snapshot()
  const getProduct = (data) => data.products.find((p) => p.sku === 'BEB-001')
  const response = page.waitForResponse((r) => r.url().endsWith('/transcriptions'), {
    timeout: 45000,
  })
  await page.getByRole('button', { name: 'Dictar instrucción' }).click()
  await page.getByRole('button', { name: 'Detener grabación' }).waitFor()
  // The synthetic fixture contains 4.7 seconds of speech and silence at each end.
  await new Promise((resolve) => setTimeout(resolve, 5700))
  await page.getByRole('button', { name: 'Detener grabación' }).click()
  const transcription = await response
  const { text, detail } = await transcription.json()
  assert.ok(transcription.ok(), detail)
  assert.match(text, /dos|2/i)
  assert.match(text, /coca/i)
  assert.equal((await snapshot()).sales.length, before.sales.length)
  const result = await sendCommand('Ejecutar instrucción')
  assert.equal(result.interpreter?.source, 'openrouter')
  assert.equal(result.sale?.quantity, 2, result.message)
  await chat.getByRole('button', { name: 'Ver comprobante' }).click()
  await page.getByRole('dialog').getByText(result.sale.number, { exact: true }).waitFor()
  const after = await snapshot()
  assert.equal(getProduct(before).stock - getProduct(after).stock, 2)
  assert.equal(result.sale.total, 2 * getProduct(before).price)
  assert.equal(after.sales.length, before.sales.length + 1)
  assert.ok(after.activity.some((e) => e.saleId === result.sale.id))
  await page.keyboard.press('Escape')
  const input = chat.getByRole('textbox', { name: 'Instrucción para Core' })
  await input.fill('Me compraron Coca-Cola. Anota la venta, falta que te diga cuántas unidades.')
  const question = await sendCommand('Ejecutar instrucción')
  assert.ok(question.clarification, question.message)
  await system.getByRole('heading', { name: 'Aclaración pendiente' }).waitFor()
  await chat.getByRole('log').getByText(question.clarification.question, { exact: true }).waitFor()
  assert.equal((await snapshot()).sales.length, after.sales.length)
  await input.fill('Fueron tres unidades.')
  const answer = await sendCommand('Enviar respuesta')
  assert.equal(answer.sale?.quantity, 3, answer.message)
  await system.getByRole('heading', { name: 'Comprobante de venta' }).waitFor()
  await system.getByRole('button', { name: 'Abrir comprobante' }).waitFor()
  const last = await snapshot()
  assert.equal(getProduct(after).stock - getProduct(last).stock, 3)
  assert.equal(last.sales.length, after.sales.length + 1)
  assert.ok(last.activity.some((e) => e.saleId === answer.sale.id))
  console.log(
    JSON.stringify({
      transcript: text,
      model: result.interpreter.model,
      receipt: result.sale.number,
      total: result.sale.total,
      stockBefore: getProduct(before).stock,
      stockAfter: getProduct(after).stock,
      clarification: question.clarification.question,
      followUpReceipt: answer.sale.number,
      finalStock: getProduct(last).stock,
    }),
  )
} finally {
  await browser.close()
}
