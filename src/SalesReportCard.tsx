import { useEffect, useRef, useState } from 'react'
import {
  CaretLeftIcon,
  CaretRightIcon,
  DownloadSimpleIcon,
  ReceiptIcon,
} from '@phosphor-icons/react'
import { api } from './api'
import type { Sale, SalesReport } from './types'
import './sales-report.css'

const currency = new Intl.NumberFormat('es-BO', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})
const localDate = new Intl.DateTimeFormat('es-BO', {
  timeZone: 'America/La_Paz',
  dateStyle: 'medium',
})
const localTime = new Intl.DateTimeFormat('es-BO', {
  timeZone: 'America/La_Paz',
  timeStyle: 'short',
})
const money = (value: number) => 'Bs ' + currency.format(value)

export function SalesReportCard({
  report,
  companyId,
  companyName,
  requestId,
}: {
  report: SalesReport
  companyId: string
  companyName: string
  requestId: string
}) {
  const [rows, setRows] = useState(report.rows)
  const [page, setPage] = useState(1)
  const [busy, setBusy] = useState<'page' | 'csv' | 'closing' | null>(null)
  const [error, setError] = useState('')
  const request = useRef<AbortController | null>(null)
  useEffect(() => () => request.current?.abort(), [])
  const path =
    '/api/companies/' +
    encodeURIComponent(companyId) +
    '/sales-reports/' +
    encodeURIComponent(requestId)
  const daily = report.scope === 'today'
  const title = daily ? 'Ventas de hoy' : 'Ventas totales'
  const first = (page - 1) * report.pageSize + 1
  const stamp = new Date(report.asOf)

  async function load(action: 'csv' | 'page' | 'closing', next = page) {
    if (request.current) return
    const controller = new AbortController()
    request.current = controller
    setBusy(action)
    setError('')
    try {
      if (action === 'page') {
        const data =
          next === 1
            ? report
            : await api<{ rows: Sale[] }>(path + '?page=' + next, { signal: controller.signal })
        setRows(data.rows)
        setPage(next)
      } else {
        const closing = action === 'closing'
        const response = await fetch(path + (closing ? '/cierre.json' : '/export.csv'), {
          signal: controller.signal,
          credentials: 'same-origin',
        })
        if (!response.ok) {
          const data = await response.json().catch(() => null)
          throw new Error(data?.detail || 'No se pudo descargar el archivo.')
        }
        const url = URL.createObjectURL(await response.blob())
        const link = document.createElement('a')
        link.href = url
        link.download =
          response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] ||
          (closing ? 'cierre.json' : 'ventas.csv')
        document.body.append(link)
        link.click()
        link.remove()
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
    } catch (cause) {
      if (!controller.signal.aborted)
        setError(cause instanceof Error ? cause.message : 'Vuelve a intentarlo.')
    } finally {
      request.current = null
      if (!controller.signal.aborted) setBusy(null)
    }
  }

  return (
    <section className="sales-report" aria-label={title}>
      <header className="sales-report-head">
        <span className="sales-report-mark">
          <ReceiptIcon size={20} weight="duotone" />
        </span>
        <div>
          <h3>{title}</h3>
          <p>
            {companyName} ·{' '}
            {daily ? localDate.format(stamp) : 'Hasta el ' + localDate.format(stamp)}
          </p>
        </div>
      </header>
      <dl className="sales-report-totals">
        <div>
          <dt>{daily ? 'Total del día' : 'Total histórico'}</dt>
          <dd>{money(report.revenue)}</dd>
        </div>
        <div>
          <dt>{daily ? 'Total histórico' : 'Ventas registradas'}</dt>
          <dd>{daily ? money(report.historicalRevenue) : report.count}</dd>
        </div>
      </dl>
      {report.count > 0 ? (
        <>
          <table className="sales-report-table" aria-label={'Detalle de ' + title.toLowerCase()}>
            <thead>
              <tr>
                <th scope="col">Venta</th>
                <th scope="col">Uds.</th>
                <th scope="col">Importe</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((sale) => {
                const date = new Date(sale.createdAt)
                return (
                  <tr key={sale.id}>
                    <td>
                      <strong>{sale.product}</strong>
                      <small>
                        {sale.number} · {daily ? localTime.format(date) : localDate.format(date)}
                      </small>
                    </td>
                    <td>{sale.quantity}</td>
                    <td>{money(sale.total)}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <div className="sales-report-index">
            <span>
              {report.count > report.pageSize
                ? first + '–' + (first + rows.length - 1) + ' de '
                : ''}
              {report.count} {report.count === 1 ? 'venta' : 'ventas'}
            </span>
            {report.count > report.pageSize && (
              <div>
                <button
                  aria-label="Página anterior de ventas"
                  disabled={!!busy || page === 1}
                  onClick={() => void load('page', page - 1)}
                >
                  <CaretLeftIcon size={15} />
                </button>
                <button
                  aria-label="Página siguiente de ventas"
                  disabled={!!busy || first + rows.length > report.count}
                  onClick={() => void load('page', page + 1)}
                >
                  <CaretRightIcon size={15} />
                </button>
              </div>
            )}
          </div>
        </>
      ) : (
        <p className="sales-report-empty">No hay ventas registradas en este período.</p>
      )}
      <footer>
        <details>
          <summary>Detalle financiero</summary>
          <p>Costo · {money(report.cost)}</p>
          <p>Utilidad bruta · {money(report.profit)}</p>
        </details>
        {daily && (
          <button type="button" className="sales-report-download" disabled={!!busy}
            onClick={() => void load('closing')}>
            <DownloadSimpleIcon size={15} weight="bold" />
            {busy === 'closing' ? 'Descargando…' : 'Guardar cierre para Deska'}
          </button>
        )}
        <button
          type="button"
          className="sales-report-download"
          disabled={!!busy}
          onClick={() => void load('csv')}
        >
          <DownloadSimpleIcon size={15} weight="bold" />
          {busy === 'csv' ? 'Descargando…' : 'Descargar CSV'}
        </button>
      </footer>
      {error && (
        <p className="sales-report-error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
