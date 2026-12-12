import { ArrowUpRightIcon, CheckCircleIcon, PackageIcon } from '@phosphor-icons/react'
import type { CatalogItem } from './types'

const units = new Intl.NumberFormat('es-BO')
const money = new Intl.NumberFormat('es-BO', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

function amount(value?: number) {
  return value == null
    ? <span className="catalog-missing">Pendiente</span>
    : <strong>Bs {money.format(value)}</strong>
}

type CatalogSummaryProps = {
  items: CatalogItem[]
  onOpenItem?: (index: number) => void
}

export function CatalogSummary({ items, onOpenItem }: CatalogSummaryProps) {
  const Icon = onOpenItem ? CheckCircleIcon : PackageIcon
  const count = items.length
  const title = count === 1
    ? onOpenItem ? '1 producto registrado' : '1 producto por registrar'
    : count + (onOpenItem ? ' productos registrados' : ' productos por registrar')
  const total = items.every(item => item.stock != null)
    ? items.reduce((sum, item) => sum + (item.stock ?? 0), 0) : undefined
  // Ask once for common missing data. Show individual gaps alongside partial prices.
  const hasAmounts = items.some(item => item.cost != null || item.price != null)
  return (
    <section className="console-catalog" aria-label={title}>
      <header>
        <strong><Icon size={17} weight="duotone" />{title}</strong>
        {total != null && <span>{units.format(total)} {total === 1 ? 'unidad' : 'unidades'}</span>}
      </header>
      <ol>
        {items.map((item, index) => (
          <li key={index}>
            <div>
              {onOpenItem ? (
                <button type="button" className="console-inline-action" onClick={() => onOpenItem(index)}
                  aria-label={'Ver producto ' + item.name}>
                  {item.name} <ArrowUpRightIcon size={14} />
                </button>
              ) : <strong>{item.name}</strong>}
              {(item.sku || item.category) && <small>{[item.sku, item.category].filter(Boolean).join(' · ')}</small>}
            </div>
            {item.stock == null
              ? <span className="catalog-missing">Falta cantidad</span>
              : <span>{units.format(item.stock)} {item.stock === 1 ? 'ud.' : 'uds.'}</span>}
            {hasAmounts && <div className="catalog-amounts">
              <span>Costo {amount(item.cost)}</span>
              <span>Precio {amount(item.price)}</span>
            </div>}
          </li>
        ))}
      </ol>
    </section>
  )
}
