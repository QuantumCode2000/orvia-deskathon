import { useEffect, useState } from 'react'
import { ArrowRightIcon, PackageIcon, WarehouseIcon } from '@phosphor-icons/react'
import { api } from './api'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from './components/ui/dialog'
import type { Product, Purchase } from './types'
import './purchases.css'

const amount = new Intl.NumberFormat('es-BO', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const units = new Intl.NumberFormat('es-BO')
const stamp = new Intl.DateTimeFormat('es-BO', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'America/La_Paz',
})
const bs = (value: number) => 'Bs ' + amount.format(value)

function presentation({ packSize, packCount, packName, quantity }: Purchase) {
  if (packName === 'unidad') return units.format(quantity) + (quantity === 1 ? ' unidad' : ' unidades')
  const name = packCount === 1 ? packName : packName === 'cartón' ? 'cartones' : packName + 's'
  return units.format(packCount) + ' ' + name + ' × ' + units.format(packSize) + ' uds.'
}

export function PurchaseCard({ purchase: item }: { purchase: Purchase }) {
  return (
    <section className="purchase-card" aria-label={'Compra de ' + item.product}>
      <header>
        <PackageIcon size={19} weight="duotone" />
        <strong>Compra registrada</strong>
        <time dateTime={item.createdAt}>{stamp.format(new Date(item.createdAt))}</time>
      </header>
      <div className="purchase-title">
        <strong>{item.product}</strong>
        <span>{item.sku}</span>
      </div>
      <div className="purchase-subtitle">
        <span>{presentation(item)}</span>
        <span><WarehouseIcon size={14} /> {item.warehouse}</span>
      </div>
      <div className="purchase-total">
        <span>{units.format(item.quantity)} uds. · {bs(item.unitCost)} por unidad</span>
        <strong>Total {bs(item.total)}</strong>
      </div>
      <table>
        <caption className="sr-only">Cambios producidos por la compra</caption>
        <thead><tr><th scope="col">Inventario</th><th scope="col">Antes</th><th scope="col">Después</th></tr></thead>
        <tbody>
          <tr><th scope="row">Unidades</th><td>{units.format(item.previousStock)}</td><td>{units.format(item.stock)}</td></tr>
          <tr><th scope="row">Costo promedio</th><td>{bs(item.previousCost)}</td><td>{bs(item.averageCost)}</td></tr>
        </tbody>
      </table>
    </section>
  )
}

type LotsProps = {
  companyId: string
  product: Product
  onClose: () => void
}

export function PurchaseLots({ companyId, product, onClose }: LotsProps) {
  const [lots, setLots] = useState<Purchase[] | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    const path = '/api/companies/' + encodeURIComponent(companyId) + '/products/' +
      encodeURIComponent(product.id) + '/purchases'
    api<{ purchases: Purchase[] }>(path, { signal: controller.signal })
      .then(({ purchases }) => {
        if (!controller.signal.aborted)
          setLots(purchases)
      })
      .catch(cause => {
        if (!controller.signal.aborted)
          setError(cause instanceof Error ? cause.message : 'No se pudieron recuperar los lotes.')
      })
    return () => controller.abort()
  }, [companyId, product.id, attempt])

  return (
    <Dialog open onOpenChange={open => { if (!open) onClose() }}>
      <DialogContent className="mod-dialog purchase-dialog">
        <header>
          <DialogTitle>Lotes de compra</DialogTitle>
          <DialogDescription>{product.name} · {product.sku}</DialogDescription>
        </header>
        {error ? (
          <div role="alert" className="mod-error">
            {error}
            <button type="button" className="mod-link" onClick={() => { setError(''); setAttempt(n => n + 1) }}>
              Reintentar
            </button>
          </div>
        ) : !lots ? <p role="status">Buscando lotes…</p> : lots.length === 0 ? (
          <p>Este producto todavía no tiene compras registradas.</p>
        ) : (
          <ol>
            {lots.map((item, index) => (
              <li key={item.id}>
                <details open={index === 0}>
                  <summary>
                    <ArrowRightIcon size={14} />
                    <time dateTime={item.createdAt}>{stamp.format(new Date(item.createdAt))}</time>
                    <strong>+{units.format(item.quantity)} uds.</strong>
                  </summary>
                  <PurchaseCard purchase={item} />
                  <p className="purchase-id">Lote <code>{item.id}</code></p>
                </details>
              </li>
            ))}
          </ol>
        )}
      </DialogContent>
    </Dialog>
  )
}
