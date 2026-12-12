import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import {
  ArchiveIcon,
  ArrowsDownUpIcon,
  StackIcon,
  BuildingsIcon,
  CheckIcon,
  CaretRightIcon,
  CurrencyCircleDollarIcon,
  ClipboardTextIcon,
  FingerprintIcon,
  StackSimpleIcon,
  ListChecksIcon,
  PackageIcon,
  PencilSimpleIcon,
  PlusIcon,
  PrinterIcon,
  ReceiptIcon,
  ScanIcon,
  MagnifyingGlassIcon,
  SlidersHorizontalIcon,
  ShieldCheckIcon,
  SparkleIcon,
  UserCircleIcon,
} from '@phosphor-icons/react'
import { Button } from './components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from './components/ui/dialog'
import { Input } from './components/ui/input'
import { api } from './api'
import type {
  Company,
  Dashboard,
  EventRecord,
  Page,
  Product,
  Sale,
  SelectedResult,
  User,
} from './types'
import { SalesReportCard } from './SalesReportCard'
import { PurchaseCard, PurchaseLots } from './Purchases'
import './modules.css'
import './inventory.css'

type ModuleProps = {
  page: Exclude<Page, 'Resumen'>
  data: Dashboard
  selection: SelectedResult | null
  company: Company
  user: User
  refresh: () => Promise<void>
  onCommand: (text: string) => void
}

const eventTypes = {
  sale: { label: 'Venta', icon: ReceiptIcon },
  inventory: { label: 'Inventario', icon: StackIcon },
  finance: { label: 'Finanzas', icon: CurrencyCircleDollarIcon },
  query: { label: 'Consulta', icon: SparkleIcon },
  product: { label: 'Producto', icon: PackageIcon },
  configuration: { label: 'Configuración', icon: SlidersHorizontalIcon },
} as const

const dateFormat = new Intl.DateTimeFormat('es-BO', {
  day: '2-digit',
  month: 'short',
  year: 'numeric',
  timeZone: 'America/La_Paz',
})
const timeFormat = new Intl.DateTimeFormat('es-BO', {
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
  timeZone: 'America/La_Paz',
})
const decimalFormat = new Intl.NumberFormat('es-BO', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})
const numberFormat = new Intl.NumberFormat('es-BO')

function money(value: number, currency: string) {
  return `${currency === 'BOB' ? 'Bs' : currency} ${decimalFormat.format(value)}`
}

function fold(text: string) {
  return text
    .toLocaleLowerCase('es')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
}

function recentFirst<T extends { createdAt: string }>(items: T[]) {
  return [...items].sort(
    (first, second) => Date.parse(second.createdAt) - Date.parse(first.createdAt),
  )
}

function dateParts(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? ['Fecha sin registrar', '']
    : [dateFormat.format(date), timeFormat.format(date)]
}

function SearchField({
  value,
  onChange,
  label,
  placeholder = label,
}: {
  value: string
  onChange: (v: string) => void
  label: string
  placeholder?: string
}) {
  return (
    <label className="mod-search">
      <MagnifyingGlassIcon size={16} aria-hidden="true" />
      <Input
        type="search"
        aria-label={label}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </label>
  )
}

function PanelHeading({
  icon,
  title,
  children,
}: {
  icon: ReactNode
  title: string
  children?: ReactNode
}) {
  return (
    <header className="mod-panel-heading">
      <div className="mod-heading-text">
        <span className="mod-heading-icon" aria-hidden="true">
          {icon}
        </span>
        <h2>{title}</h2>
      </div>
      {children}
    </header>
  )
}

function StatStrip({ stats }: { stats: { label: string; value: string }[] }) {
  return (
    <dl className="mod-stats">
      {stats.map((stat) => (
        <div key={stat.label}>
          <dt>{stat.label}</dt>
          <dd>{stat.value}</dd>
        </div>
      ))}
    </dl>
  )
}

function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="mod-empty">
      <ArchiveIcon size={25} aria-hidden="true" />
      <p>{children}</p>
    </div>
  )
}

type ReceiptData = { sale: Sale; currency: string; company: string }

function ReceiptDetails({ sale, currency }: Pick<ReceiptData, 'sale' | 'currency'>) {
  const [date, time] = dateParts(sale.createdAt)
  return (
    <>
      <div className="mod-receipt-meta">
        <div>
          <small>Número</small>
          <strong>{sale.number}</strong>
        </div>
        <div>
          <small>Fecha de emisión</small>
          <strong>
            {date} · {time}
          </strong>
        </div>
      </div>
      <div className="mod-receipt-line">
        <div>
          <strong>{sale.product}</strong>
          <small>
            {sale.quantity} × {money(sale.unitPrice, currency)}
          </small>
        </div>
        <strong>{money(sale.total, currency)}</strong>
      </div>
      <div className="mod-receipt-total">
        <span>Total</span>
        <strong>{money(sale.total, currency)}</strong>
      </div>
    </>
  )
}

export function Receipt({
  saleId,
  companyId,
  onClose,
}: {
  saleId: string
  companyId: string
  onClose: () => void
}) {
  const [receipt, setReceipt] = useState<ReceiptData | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    api<ReceiptData>(
      `/api/companies/${encodeURIComponent(companyId)}/sales/${encodeURIComponent(saleId)}/receipt`,
      { signal: controller.signal },
    )
      .then(setReceipt)
      .catch((cause) => {
        if (!controller.signal.aborted)
          setError(cause instanceof Error ? cause.message : 'No se pudo cargar el comprobante.')
      })
    return () => controller.abort()
  }, [saleId, companyId, attempt])
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <DialogContent className="mod-dialog mod-receipt-dialog">
        <div className="mod-receipt">
          <span className="mod-dialog-symbol">
            <ReceiptIcon size={22} />
          </span>
          <DialogTitle>Comprobante de venta</DialogTitle>
          <DialogDescription>
            {receipt?.company || 'Detalle de la venta registrada.'}
          </DialogDescription>
          {receipt ? (
            <ReceiptDetails sale={receipt.sale} currency={receipt.currency} />
          ) : error ? (
            <p className="mod-error" role="alert">
              {error}
            </p>
          ) : (
            <p role="status">Cargando comprobante…</p>
          )}
        </div>
        <footer className="mod-dialog-actions">
          <Button className="mod-btn mod-btn-secondary" onClick={onClose}>
            Cerrar
          </Button>
          {error ? (
            <Button className="mod-btn" onClick={() => setAttempt((value) => value + 1)}>
              Reintentar
            </Button>
          ) : (
            <Button disabled={!receipt} className="mod-btn" onClick={() => window.print()}>
              <PrinterIcon size={16} /> Imprimir
            </Button>
          )}
        </footer>
      </DialogContent>
    </Dialog>
  )
}

function SalesView({
  data,
  company,
  onCommand,
  selection,
}: Pick<ModuleProps, 'data' | 'company' | 'onCommand' | 'selection'>) {
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<Sale | null>(null)
  const total = data.sales.reduce((sum, sale) => sum + sale.total, 0)
  const count = data.sales.length
  const canSell =
    company.role === 'owner' &&
    ['sales', 'inventory', 'finance', 'receipts'].every((module) => data.modules.includes(module))
  const hasReceipts = data.modules.includes('receipts')
  const view = selection?.view
  if (
    view?.page === 'sales' &&
    view.filter === 'report' &&
    selection?.result.salesReport &&
    data.modules.includes('finance')
  ) {
    return (
      <div className="mod-panel">
        <SalesReportCard
          report={selection.result.salesReport}
          companyId={company.id}
          companyName={company.name}
          requestId={selection.requestId}
        />
      </div>
    )
  }
  if (view?.page === 'sales' && view.filter === 'receipt' && hasReceipts) {
    const sale =
      data.sales.find((item) => item.id === view.saleId) ??
      (selection?.result.sale?.id === view.saleId ? selection.result.sale : undefined)
    if (!sale) return <Empty>El comprobante no está disponible en esta empresa.</Empty>
    return (
      <section className="mod-panel">
        <PanelHeading title="Comprobante de venta" icon={<ReceiptIcon size={19} />} />
        <div className="mod-receipt mod-receipt-inline">
          <p>{company.name}</p>
          <ReceiptDetails sale={sale} currency={data.currency} />
          <footer className="mod-dialog-actions">
            <Button className="mod-btn" onClick={() => setSelected(sale)}>
              <ReceiptIcon size={16} /> Abrir comprobante
            </Button>
          </footer>
        </div>
        {selected && (
          <Receipt saleId={selected.id} companyId={company.id} onClose={() => setSelected(null)} />
        )}
      </section>
    )
  }
  const sales = recentFirst(data.sales).filter((sale) =>
    fold(sale.number + ' ' + sale.product).includes(fold(query.trim())),
  )
  return (
    <div className="mod-content">
      <StatStrip
        stats={[
          { label: 'Importe vendido', value: money(total, data.currency) },
          { label: 'Ventas registradas', value: numberFormat.format(count) },
          { label: 'Venta promedio', value: money(count ? total / count : 0, data.currency) },
        ]}
      />
      <section className="mod-panel">
        <PanelHeading title="Registro de ventas" icon={<ReceiptIcon size={19} />}>
          {canSell && (
            <Button
              className="mod-btn"
              onClick={() =>
                onCommand(
                  `Vende 1 ${data.products.find((product) => product.stock > 0)?.name || ''}`,
                )
              }
            >
              <PlusIcon size={16} /> Registrar venta
            </Button>
          )}
        </PanelHeading>
        <div className="mod-filters">
          <SearchField
            value={query}
            onChange={setQuery}
            label="Buscar por producto o comprobante"
          />
        </div>
        {sales.length > 0 ? (
          <div className="mod-scroll">
            <table className="mod-table">
              <caption className="mod-sr">Ventas registradas</caption>
              <thead>
                <tr>
                  <th>Comprobante</th>
                  <th>Producto</th>
                  <th>Fecha</th>
                  <th className="mod-num">Unidades</th>
                  <th className="mod-num">Total</th>
                  <th>
                    <span className="mod-sr">Acciones</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {sales.map((sale) => {
                  const [date, time] = dateParts(sale.createdAt)
                  return (
                    <tr key={sale.id}>
                      <td>
                        {hasReceipts ? (
                          <button
                            type="button"
                            className="mod-link"
                            onClick={() => setSelected(sale)}
                          >
                            {sale.number}
                          </button>
                        ) : (
                          sale.number
                        )}
                      </td>
                      <td className="mod-strong">{sale.product}</td>
                      <td>
                        {date}
                        <small>{time}</small>
                      </td>
                      <td className="mod-num">{sale.quantity}</td>
                      <td className="mod-num mod-strong">{money(sale.total, data.currency)}</td>
                      <td className="mod-num">
                        {hasReceipts && (
                          <button
                            type="button"
                            className="mod-icon-button"
                            aria-label={`Ver comprobante ${sale.number}`}
                            title="Ver comprobante"
                            onClick={() => setSelected(sale)}
                          >
                            <CaretRightIcon size={16} />
                          </button>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>
            {query
              ? 'Ninguna venta coincide con la búsqueda.'
              : 'Las ventas que registres aparecerán aquí.'}
          </Empty>
        )}
      </section>
      {selected && (
        <Receipt saleId={selected.id} companyId={company.id} onClose={() => setSelected(null)} />
      )}
    </div>
  )
}

type ProductAction = { mode: 'create' } | { mode: 'stock' | 'price'; product: Product }

function ProductDialog({
  action,
  company,
  refresh,
  onSaved,
  onClose,
  currency,
}: {
  action: ProductAction
  company: Company
  refresh: ModuleProps['refresh']
  onSaved: (message: string) => void
  onClose: () => void
  currency: string
}) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submitting = useRef(false)
  const lastAdjustment = useRef({ body: '', id: '' })
  const product = action.mode === 'create' ? undefined : action.product
  const title = {
    create: 'Agregar producto',
    price: 'Editar precio',
    stock: 'Ajustar existencias',
  }[action.mode]

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return
    const fields = new FormData(event.currentTarget)
    const field = (name: string) => String(fields.get(name) ?? '').trim()
    const numeric = (name: string) => Number(field(name))
    let path = '/products'
    let method = 'POST'
    let payload: Record<string, string | number>
    if (action.mode === 'create') {
      if (!field('name') || !field('sku') || !field('category')) {
        setError('Completa el nombre, el SKU y la categoría.')
        return
      }
      payload = {
        name: field('name'),
        sku: field('sku'),
        category: field('category'),
        price: numeric('price'),
        cost: numeric('cost'),
        stock: numeric('stock'),
        minStock: numeric('minStock'),
      }
    } else if (action.mode === 'price') {
      path += '/' + encodeURIComponent(action.product.id)
      method = 'PATCH'
      payload = { price: numeric('price') }
    } else {
      const quantity = numeric('quantity') * (field('movement') === 'out' ? -1 : 1)
      if (action.product.stock + quantity < 0) {
        setError('La salida supera las existencias disponibles.')
        return
      }
      if (!field('reason')) {
        setError('Escribe el motivo del ajuste.')
        return
      }
      path = '/inventory'
      payload = { productId: action.product.id, quantity, reason: field('reason') }
      const body = JSON.stringify(payload)
      if (lastAdjustment.current.body !== body) {
        const id =
          globalThis.crypto?.randomUUID?.() ??
          `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
        lastAdjustment.current = { body, id }
      }
      payload.requestId = lastAdjustment.current.id
    }
    submitting.current = true
    setBusy(true)
    setError('')
    try {
      await api(`/api/companies/${encodeURIComponent(company.id)}${path}`, {
        method,
        body: JSON.stringify(payload),
      })
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : 'No pudimos guardar los cambios. Intenta de nuevo.',
      )
      submitting.current = false
      setBusy(false)
      return
    }
    const message = {
      create: 'Producto agregado.',
      price: 'Precio actualizado.',
      stock: 'Existencias actualizadas.',
    }[action.mode]
    try {
      await refresh()
      onSaved(message)
    } catch {
      onSaved(message + ' Recarga la vista para ver los datos actualizados.')
    }
  }

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !submitting.current) onClose()
      }}
    >
      <DialogContent className="mod-dialog">
        <div>
          <span className="mod-dialog-symbol">
            <PackageIcon size={21} />
          </span>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>
            {product
              ? product.name + ' · ' + product.sku
              : 'Ingresa los datos del producto y su inventario inicial.'}
          </DialogDescription>
        </div>
        <form onSubmit={submit}>
          <fieldset disabled={busy} className="mod-form-grid">
            {action.mode === 'create' && (
              <>
                <label className="mod-wide">
                  Nombre del producto
                  <Input name="name" required maxLength={120} placeholder="Nombre del producto" />
                </label>
                <label>
                  SKU
                  <Input
                    name="sku"
                    required
                    maxLength={48}
                    pattern="[A-Za-z0-9._\-]+"
                    title="Usa letras, números, puntos, guiones o guiones bajos."
                    placeholder="Código único"
                  />
                </label>
                <label>
                  Categoría
                  <Input name="category" required maxLength={80} placeholder="Ej. Bebidas" />
                </label>
              </>
            )}
            {action.mode !== 'stock' && (
              <label className={action.mode === 'price' ? 'mod-wide' : undefined}>
                Precio de venta ({currency})
                <Input
                  type="number"
                  inputMode="decimal"
                  name="price"
                  step="0.01"
                  min="0"
                  max="9999999.99"
                  required
                  defaultValue={product?.price}
                  placeholder="0,00"
                />
              </label>
            )}
            {action.mode === 'create' && (
              <>
                <label>
                  Costo ({currency})
                  <Input
                    type="number"
                    inputMode="decimal"
                    name="cost"
                    step="0.01"
                    min="0"
                    max="9999999.99"
                    required
                    placeholder="0,00"
                  />
                </label>
                <label>
                  Existencias iniciales
                  <Input
                    type="number"
                    inputMode="numeric"
                    name="stock"
                    min="0"
                    max="1000000"
                    step="1"
                    required
                    defaultValue="0"
                  />
                </label>
                <label>
                  Stock mínimo
                  <Input
                    type="number"
                    inputMode="numeric"
                    name="minStock"
                    min="0"
                    max="1000000"
                    step="1"
                    required
                    defaultValue="0"
                  />
                </label>
              </>
            )}
            {action.mode === 'stock' && (
              <>
                <p className="mod-stock-info mod-wide">
                  <StackIcon size={16} /> Disponible{' '}
                  <strong>{action.product.stock} unidades</strong>
                </p>
                <label>
                  Movimiento
                  <select name="movement">
                    <option value="in">Entrada</option>
                    <option value="out">Salida</option>
                  </select>
                </label>
                <label>
                  Unidades
                  <Input
                    name="quantity"
                    type="number"
                    inputMode="numeric"
                    min="1"
                    max="1000000"
                    step="1"
                    required
                    placeholder="0"
                  />
                </label>
                <label className="mod-wide">
                  Motivo
                  <Input
                    name="reason"
                    required
                    maxLength={240}
                    placeholder="Ej. Reposición de mercadería"
                  />
                </label>
              </>
            )}
          </fieldset>
          {error && (
            <p className="mod-error" role="alert">
              {error}
            </p>
          )}
          <footer className="mod-dialog-actions">
            <Button
              type="button"
              disabled={busy}
              className="mod-btn mod-btn-secondary"
              onClick={onClose}
            >
              Cancelar
            </Button>
            <Button type="submit" disabled={busy} className="mod-btn">
              {busy
                ? 'Guardando…'
                : action.mode === 'create'
                  ? 'Agregar producto'
                  : 'Guardar cambios'}
            </Button>
          </footer>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function stockStatus(product: Product) {
  if (product.stock === 0) return { key: 'none', label: 'Agotado' }
  if (product.stock <= product.minStock) return { key: 'low', label: 'Stock bajo' }
  return { key: 'ok', label: 'Disponible' }
}

function InventoryView({
  data,
  company,
  refresh,
  selection,
}: Pick<ModuleProps, 'data' | 'company' | 'refresh' | 'selection'>) {
  const view = selection?.view
  const productId = view?.page === 'inventory' && view.filter === 'product' ? view.productId : ''
  const [exactId, setExactId] = useState(productId)
  const [query, setQuery] = useState(() => data.products.find((p) => p.id === productId)?.sku ?? '')
  const [status, setStatus] = useState(
    view?.page === 'inventory' && view.filter === 'reorder' ? 'reorder' : 'all',
  )
  const [action, setAction] = useState<ProductAction | null>(null)
  const [lots, setLots] = useState<Product | null>(null)
  const [message, setMessage] = useState('')
  const owner = company.role === 'owner'
  const products = data.products.filter((product) => {
    const match = fold([product.name, product.sku, product.category].join(' ')).includes(
      fold(query.trim()),
    )
    const available =
      status === 'all' ||
      (status === 'reorder'
        ? product.stock <= product.minStock
        : stockStatus(product).key === status)
    return match && available && (!exactId || product.id === exactId)
  })
  function edit(action: ProductAction) {
    setMessage('')
    setAction(action)
  }
  return (
    <div className="mod-content">
      {data.modules.includes('finance') && selection?.result.purchase && exactId === selection.result.purchase.productId && (
        <PurchaseCard purchase={selection.result.purchase} />
      )}
      <StatStrip
        stats={[
          { label: 'Productos en catálogo', value: numberFormat.format(data.products.length) },
          {
            label: 'Unidades en stock',
            value: numberFormat.format(
              data.products.reduce((sum, product) => sum + product.stock, 0),
            ),
          },
          {
            label: 'Productos por reponer',
            value: numberFormat.format(
              data.products.filter((product) => product.stock <= product.minStock).length,
            ),
          },
        ]}
      />
      <section className="mod-panel inventory-catalog">
        <PanelHeading title="Catálogo de productos" icon={<StackIcon size={20} />}>
          {owner && (
            <Button className="mod-btn" onClick={() => edit({ mode: 'create' })}>
              <PlusIcon size={16} /> Agregar producto
            </Button>
          )}
        </PanelHeading>
        <div className="mod-filters">
          <SearchField
            value={query}
            onChange={(value) => {
              setExactId('')
              setQuery(value)
            }}
            label="Buscar por nombre, categoría o SKU"
            placeholder="Nombre, SKU o categoría"
          />
          <select
            className="mod-select"
            aria-label="Filtrar por disponibilidad"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            <option value="all">Todos los estados</option>
            <option value="reorder">Por reponer</option>
            <option value="ok">Disponible</option>
            <option value="low">Stock bajo</option>
            <option value="none">Agotado</option>
          </select>
        </div>
        {message && (
          <p role="status" className="mod-saved">
            <CheckIcon size={15} />
            {message}
          </p>
        )}
        {products.length > 0 ? (
          <div className="mod-scroll">
            <table className="mod-table inventory-table" role="table">
              <caption className="mod-sr">Catálogo de productos</caption>
              <thead role="rowgroup">
                <tr role="row">
                  <th>Producto</th>
                  <th className="inv-category">Categoría</th>
                  <th className="mod-num">Precio</th>
                  <th className="mod-num">Stock</th>
                  <th className="inv-state">Estado</th>
                  {owner && <th className="mod-num">Acciones</th>}
                </tr>
              </thead>
              <tbody role="rowgroup">
                {products.map((product) => {
                  const state = stockStatus(product)
                  const badge = (
                    <span className={`mod-badge mod-badge-${state.key}`}>
                      <i />
                      {state.label}
                    </span>
                  )
                  return (
                    <tr key={product.id} role="row">
                      <td className="inv-product" role="cell">
                        <span className="mod-strong">{product.name}</span>
                        <small>
                          {product.sku}
                          <span className="inv-inline-category"> · {product.category}</span>
                        </small>
                        {data.modules.includes('finance') && (
                          <button type="button" className="mod-link inv-lots"
                            aria-label={'Ver lotes de ' + product.name} onClick={() => setLots(product)}>
                            <PackageIcon size={14} /> Ver lotes
                          </button>
                        )}
                      </td>
                      <td className="inv-category" role="cell">
                        {product.category}
                      </td>
                      <td className="mod-num inv-price" role="cell">
                        <span className="inv-field-label" aria-hidden="true">
                          Precio
                        </span>
                        {money(product.price, data.currency)}
                      </td>
                      <td className="mod-num mod-strong inv-stock" role="cell">
                        <span className="inv-field-label" aria-hidden="true">
                          Stock
                        </span>
                        {numberFormat.format(product.stock)}
                        <span className="inv-inline-state">{badge}</span>
                      </td>
                      <td className="inv-state" role="cell">
                        {badge}
                      </td>
                      {owner && (
                        <td className="inv-actions" role="cell">
                          <div className="mod-row-actions">
                            <button
                              type="button"
                              className="mod-icon-button"
                              aria-label={`Editar precio de ${product.name}`}
                              title="Editar precio"
                              onClick={() => edit({ mode: 'price', product })}
                            >
                              <PencilSimpleIcon size={15} />
                            </button>
                            <button
                              type="button"
                              className="mod-icon-button"
                              aria-label={`Ajustar existencias de ${product.name}`}
                              title="Ajustar existencias"
                              onClick={() => edit({ mode: 'stock', product })}
                            >
                              <ArrowsDownUpIcon size={16} />
                            </button>
                          </div>
                        </td>
                      )}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>
            {query || status !== 'all'
              ? 'Ningún producto coincide con los filtros.'
              : 'El catálogo todavía no tiene productos.'}
          </Empty>
        )}
      </section>
      {lots && data.modules.includes('finance') && (
        <PurchaseLots product={lots} companyId={company.id} onClose={() => setLots(null)} />
      )}
      {action && owner && (
        <ProductDialog
          action={action}
          company={company}
          currency={data.currency}
          refresh={refresh}
          onClose={() => setAction(null)}
          onSaved={(text) => {
            setAction(null)
            setMessage(text)
          }}
        />
      )}
    </div>
  )
}

function AuditView({ data, company }: Pick<ModuleProps, 'data' | 'company'>) {
  const [kind, setKind] = useState('all')
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<EventRecord | null>(null)
  const [sale, setSale] = useState<Sale | null>(null)
  const events = recentFirst(data.activity).filter(
    (event) =>
      (kind === 'all' || event.kind === kind) &&
      fold([event.title, event.detail, event.agent].join(' ')).includes(fold(query.trim())),
  )
  const linkedSale =
    selected?.saleId && data.modules.includes('receipts')
      ? data.sales.find((item) => item.id === selected.saleId)
      : null
  return (
    <section className="mod-panel">
      <PanelHeading title="Historial de operaciones" icon={<FingerprintIcon size={20} />}>
        <span className="mod-count">
          {data.activity.length} {data.activity.length === 1 ? 'evento' : 'eventos'}
        </span>
      </PanelHeading>
      <div className="mod-filters">
        <SearchField label="Buscar por operación o agente" value={query} onChange={setQuery} />
        <select
          aria-label="Filtrar por tipo de operación"
          className="mod-select"
          value={kind}
          onChange={(e) => setKind(e.target.value)}
        >
          <option value="all">Todas las operaciones</option>
          {Object.entries(eventTypes).map(([key, info]) => (
            <option key={key} value={key}>
              {info.label}
            </option>
          ))}
        </select>
      </div>
      {events.length ? (
        <ul className="mod-events">
          {events.map((event) => {
            const type = eventTypes[event.kind]
            const [date, time] = dateParts(event.createdAt)
            return (
              <li key={event.id}>
                <button className="mod-event" type="button" onClick={() => setSelected(event)}>
                  <span className={`mod-event-symbol mod-kind-${event.kind}`}>
                    <type.icon size={18} />
                  </span>
                  <span className="mod-event-text">
                    <strong>{event.title}</strong>
                    <small>{event.detail || type.label}</small>
                  </span>
                  <span className="mod-event-date">
                    {date}
                    <small>{time}</small>
                  </span>
                  <CaretRightIcon className="mod-event-arrow" size={15} />
                </button>
              </li>
            )
          })}
        </ul>
      ) : (
        <Empty>
          {query || kind !== 'all'
            ? 'Ningún evento coincide con los filtros.'
            : 'La primera operación aparecerá aquí con su trazabilidad.'}
        </Empty>
      )}
      {selected && (
        <Dialog
          open
          onOpenChange={(open) => {
            if (!open) setSelected(null)
          }}
        >
          <DialogContent className="mod-dialog">
            <div>
              <span className="mod-dialog-symbol">
                <ClipboardTextIcon size={21} />
              </span>
              <DialogTitle>{selected.title}</DialogTitle>
              <DialogDescription>
                {selected.detail || eventTypes[selected.kind].label}
              </DialogDescription>
            </div>
            <dl className="mod-facts">
              <div>
                <dt>Tipo de operación</dt>
                <dd>{eventTypes[selected.kind].label}</dd>
              </div>
              <div>
                <dt>Agente</dt>
                <dd>{selected.agent}</dd>
              </div>
              <div>
                <dt>Fecha y hora</dt>
                <dd>{dateParts(selected.createdAt).join(' · ')}</dd>
              </div>
              <div>
                <dt>ID de evento</dt>
                <dd className="mod-code">{selected.id}</dd>
              </div>
            </dl>
            {selected.steps.length > 0 && (
              <div className="mod-trace">
                <h3>Pasos de la operación</h3>
                <ol>
                  {selected.steps.map((step, index) => (
                    <li key={index}>
                      <span>
                        <CheckIcon size={12} />
                      </span>
                      {step}
                    </li>
                  ))}
                </ol>
              </div>
            )}
            <footer className="mod-dialog-actions">
              {linkedSale && (
                <Button
                  className="mod-btn mod-btn-secondary"
                  onClick={() => {
                    setSelected(null)
                    setSale(linkedSale)
                  }}
                >
                  <ReceiptIcon size={15} /> Ver comprobante
                </Button>
              )}
              <Button className="mod-btn" onClick={() => setSelected(null)}>
                Cerrar
              </Button>
            </footer>
          </DialogContent>
        </Dialog>
      )}
      {sale && <Receipt saleId={sale.id} companyId={company.id} onClose={() => setSale(null)} />}
    </section>
  )
}

const moduleNames: Record<string, string> = {
  sales: 'Ventas',
  inventory: 'Inventario',
  finance: 'Finanzas',
  receipts: 'Comprobantes',
  audit: 'Auditoría',
}
const moduleIcons = {
  ventas: ReceiptIcon,
  inventario: StackIcon,
  finanzas: CurrencyCircleDollarIcon,
  auditoria: ListChecksIcon,
  comprobantes: ScanIcon,
}
const roleNames: Record<string, string> = { owner: 'Propietario', viewer: 'Solo lectura' }
const saleDependencies = ['inventory', 'finance', 'receipts']

function ModuleSettings({
  modules,
  company,
  refresh,
  onClose,
  onSaved,
}: {
  modules: string[]
  company: Company
  refresh: ModuleProps['refresh']
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [selected, setSelected] = useState(() => new Set([...modules, 'audit']))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const submitting = useRef(false)
  function change(key: string, checked: boolean) {
    setSelected((previous) => {
      const next = new Set(previous)
      if (checked) {
        next.add(key)
        if (key === 'sales') saleDependencies.forEach((dependency) => next.add(dependency))
      } else next.delete(key)
      return next
    })
  }
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return
    submitting.current = true
    setBusy(true)
    setError('')
    try {
      await api(`/api/companies/${encodeURIComponent(company.id)}/modules`, {
        method: 'PATCH',
        body: JSON.stringify({ modules: Array.from(selected) }),
      })
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : 'No pudimos guardar los módulos. Intenta de nuevo.',
      )
      submitting.current = false
      setBusy(false)
      return
    }
    try {
      await refresh()
      onSaved('Configuración guardada.')
    } catch {
      onSaved('Configuración guardada. Recarga la vista para ver los módulos actualizados.')
    }
  }
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !submitting.current) onClose()
      }}
    >
      <DialogContent className="mod-dialog">
        <div>
          <span className="mod-dialog-symbol">
            <SlidersHorizontalIcon size={20} />
          </span>
          <DialogTitle>Configurar módulos</DialogTitle>
          <DialogDescription>
            Elige las funciones que estarán disponibles en {company.name}.
          </DialogDescription>
        </div>
        <form onSubmit={save}>
          <fieldset className="mod-check-list" disabled={busy}>
            <legend className="mod-sr">Módulos activos</legend>
            {Object.entries(moduleNames).map(([key, label]) => (
              <label key={key}>
                <input
                  type="checkbox"
                  checked={selected.has(key)}
                  disabled={
                    key === 'audit' || (selected.has('sales') && saleDependencies.includes(key))
                  }
                  onChange={(event) => change(key, event.target.checked)}
                />
                <span>{label}</span>
                {key === 'audit' && <small>Siempre activo</small>}
              </label>
            ))}
          </fieldset>
          <p className="mod-module-hint">
            Ventas requiere Inventario, Finanzas y Comprobantes. Desactiva Ventas para poder
            desactivar esos módulos. Auditoría permanece activa para registrar los cambios.
          </p>
          {error && (
            <p className="mod-error" role="alert">
              {error}
            </p>
          )}
          <footer className="mod-dialog-actions">
            <Button
              type="button"
              className="mod-btn mod-btn-secondary"
              disabled={busy}
              onClick={onClose}
            >
              Cancelar
            </Button>
            <Button type="submit" className="mod-btn" disabled={busy}>
              {busy ? 'Guardando…' : 'Guardar módulos'}
            </Button>
          </footer>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function CompanyView({
  data,
  company,
  user,
  refresh,
}: Pick<ModuleProps, 'data' | 'company' | 'user' | 'refresh'>) {
  const [editing, setEditing] = useState(false)
  const [message, setMessage] = useState('')
  const allModules = [...new Set([...Object.keys(moduleNames), ...data.modules])]
  return (
    <div className="mod-company-layout">
      <section className="mod-panel">
        <PanelHeading title="Perfil de la empresa" icon={<BuildingsIcon size={19} />} />
        <div className="mod-company-name">
          <span>
            <BuildingsIcon size={25} />
          </span>
          <h3>{company.name}</h3>
        </div>
        <dl className="mod-facts mod-company-facts">
          <div>
            <dt>Moneda de operación</dt>
            <dd>{data.currency === 'BOB' ? 'Boliviano (BOB)' : data.currency}</dd>
          </div>
          <div>
            <dt>Identificador</dt>
            <dd className="mod-code">{company.id}</dd>
          </div>
        </dl>
        <div className="mod-membership">
          <h3>
            <UserCircleIcon size={16} /> Mi membresía
          </h3>
          <div>
            <strong>{user.name}</strong>
            <span className="mod-role">
              <ShieldCheckIcon size={14} />
              {roleNames[company.role] || company.role}
            </span>
          </div>
        </div>
      </section>
      <section className="mod-panel">
        <PanelHeading title="Módulos de la empresa" icon={<StackSimpleIcon size={19} />}>
          {company.role === 'owner' && (
            <Button
              className="mod-btn mod-btn-secondary"
              onClick={() => {
                setMessage('')
                setEditing(true)
              }}
            >
              <SlidersHorizontalIcon size={15} />
              Configurar
            </Button>
          )}
        </PanelHeading>
        {message && (
          <p className="mod-saved" role="status">
            <CheckIcon size={14} />
            {message}
          </p>
        )}
        <ul className="mod-module-list">
          {allModules.map((module) => {
            const label = moduleNames[fold(module)] || module
            const Icon = moduleIcons[fold(label) as keyof typeof moduleIcons] || StackSimpleIcon
            const enabled = data.modules.includes(module)
            return (
              <li key={module}>
                <span className="mod-module-icon">
                  <Icon size={18} />
                </span>
                <strong>{label}</strong>
                <span className={`mod-badge ${enabled ? 'mod-badge-ok' : 'mod-badge-off'}`}>
                  <i />
                  {enabled ? 'Activo' : 'Inactivo'}
                </span>
              </li>
            )
          })}
        </ul>
      </section>
      {editing && company.role === 'owner' && (
        <ModuleSettings
          modules={data.modules}
          company={company}
          refresh={refresh}
          onClose={() => setEditing(false)}
          onSaved={(text) => {
            setMessage(text)
            setEditing(false)
          }}
        />
      )}
    </div>
  )
}

export function ModuleView(props: ModuleProps) {
  const required = { Ventas: 'sales', Inventario: 'inventory', Auditoría: 'audit', Empresa: '' }[
    props.page
  ]
  if (required && !props.data.modules.includes(required))
    return (
      <section className="mod-panel">
        <Empty>Este módulo no está habilitado para {props.company.name}.</Empty>
      </section>
    )
  switch (props.page) {
    case 'Ventas':
      return <SalesView key={props.company.id} {...props} />
    case 'Inventario':
      return <InventoryView key={props.company.id} {...props} />
    case 'Auditoría':
      return <AuditView key={props.company.id} {...props} />
    case 'Empresa':
      return <CompanyView key={props.company.id} {...props} />
  }
}

export default ModuleView
