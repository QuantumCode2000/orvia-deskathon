import { useState } from 'react'
import {
  ArrowRightIcon,
  ArrowUpRightIcon,
  CaretRightIcon,
  ChartLineUpIcon,
  CheckIcon,
  CheckCircleIcon,
  CirclesThreePlusIcon,
  CubeIcon,
  FileTextIcon,
  GitBranchIcon,
  HourglassMediumIcon,
  MagnifyingGlassIcon,
  PackageIcon,
  PauseCircleIcon,
  QuestionIcon,
  ReceiptIcon,
  ShieldWarningIcon,
  ShoppingBagIcon,
  SlidersHorizontalIcon,
  WarningCircleIcon,
  WaveformIcon,
  XCircleIcon,
} from '@phosphor-icons/react'
import type { Icon } from '@phosphor-icons/react'
import { Button } from './components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from './components/ui/dialog'
import { Receipt } from './ModuleView'
import { PurchaseCard } from './Purchases'
import { destinationLabel, resultView } from './navigation'
import { formatChange } from './lib/changes'
import type { CommandResult, Company, Dashboard, EventRecord, Page, WorkEvent, WorkState } from './types'
import './live-panel.css'

type LivePanelProps = {
  data: Dashboard
  work: WorkState | null
  navigate: (page: Page) => void
  company: Company
  onOpenResult: (result: CommandResult, id: string) => void
  onChat: () => void
}

const nodes = [
  { key: 'coordinator', name: 'Coordinador', icon: CirclesThreePlusIcon },
  { key: 'commercial', name: 'Comercial', icon: ShoppingBagIcon },
  { key: 'inventory', name: 'Inventario', icon: PackageIcon },
  { key: 'finance', name: 'Financiero', icon: ChartLineUpIcon },
] as const

const statuses = {
  running: { short: 'En ejecución', title: 'Instrucción en curso', icon: WaveformIcon },
  done: { short: 'Completado', title: 'Resultado de la operación', icon: CheckCircleIcon },
  question: { short: 'Falta un dato', title: 'Aclaración pendiente', icon: QuestionIcon },
  paused: { short: 'En pausa', title: 'Tarea en pausa', icon: PauseCircleIcon },
  cancelled: { short: 'Cancelada', title: 'Tarea cancelada', icon: XCircleIcon },
  error: { short: 'Error', title: 'Operación sin confirmar', icon: WarningCircleIcon },
  unsupported: {
    short: 'Fuera de alcance',
    title: 'Solicitud fuera de alcance',
    icon: ShieldWarningIcon,
  },
} as const

const eventIcons: Record<EventRecord['kind'], Icon> = {
  sale: ReceiptIcon,
  inventory: PackageIcon,
  finance: ChartLineUpIcon,
  query: MagnifyingGlassIcon,
  product: CubeIcon,
  configuration: SlidersHorizontalIcon,
}

const dateKey = new Intl.DateTimeFormat('en-CA', {
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  timeZone: 'America/La_Paz',
})
const hour = new Intl.DateTimeFormat('es-BO', {
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
  timeZone: 'America/La_Paz',
})
const calendar = new Intl.DateTimeFormat('es-BO', {
  month: 'short',
  day: 'numeric',
  timeZone: 'America/La_Paz',
})
const number = new Intl.NumberFormat('es-BO', { maximumFractionDigits: 2, minimumFractionDigits: 2 })

function money(value: number, currency: string) {
  return (currency === 'BOB' ? 'Bs' : currency) + ' ' + number.format(value)
}

function graphAgent(name: string) {
  const normalized = name.toLocaleLowerCase('es').trim()
  if (/coordinador|coordinator/.test(normalized)) return 'coordinator'
  if (/comercial|commercial/.test(normalized)) return 'commercial'
  if (/inventario|inventory/.test(normalized)) return 'inventory'
  if (/financiero|finance/.test(normalized)) return 'finance'
  return undefined
}

function splitStep(step: string) {
  const [agent, ...detail] = step.split(' · ')
  return { agent, label: detail.join(' · ') }
}

type Assignment = NonNullable<WorkEvent['task']> & { agent: string; outcome?: NonNullable<CommandResult['tasks']>[number] }
const phaseNames = {
  assigned: 'Asignado', planning: 'Preparando', ready: 'Preparado', waiting: 'Falta un dato',
  running: 'Ejecutando', delivered: 'Entregado',
}

const toolNames: Record<string, string> = {
  purchase: 'Registro de compra', sale: 'Registro de venta', quote: 'Cotización',
  in: 'Entrada de mercadería', out: 'Salida de mercadería', out_all: 'Retiro de existencias',
  lookup: 'Búsqueda de producto', stock: 'Consulta de existencias', low_stock: 'Lista de reposición',
  summary: 'Informe del día', sales_history: 'Historial de ventas', report_export: 'Exportación a CSV',
  price: 'Cambio de precio', price_analysis: 'Análisis de precios', catalog: 'Catálogo de productos',
  create: 'Alta de producto', product_edit: 'Edición de producto', product_archive: 'Archivo de producto',
  warehouse_list: 'Saldos por almacén', warehouse_create: 'Alta de almacén', transfer: 'Traspaso',
  stock_set: 'Ajuste de existencias', open_sales: 'Ventas', open_audit: 'Auditoría',
  open_company: 'Empresa', open_live: 'Actividad en vivo',
}

function assignments(work: WorkState | null) {
  const jobs = new Map<string, Assignment>()
  for (const event of work?.events ?? []) {
    if (event.task?.worker && !event.task.toAgent)
      jobs.set(event.task.worker, { ...event.task, agent: event.agent })
  }
  for (const result of work?.result?.tasks ?? []) {
    const worker = result.worker ?? result.requestId
    jobs.set(worker, { worker, agent: result.agent, text: result.text, phase: 'delivered',
      tool: result.operation, outcome: result })
  }
  return [...jobs.values()]
}

function TeamActivity({ jobs, work, data, onOpenResult }: Pick<LivePanelProps, 'data' | 'onOpenResult'> & {
  jobs: Assignment[]; work: WorkState
}) {
  const done = work.status === 'done'
  return <section className="team-activity" aria-label="Trabajo del equipo">
    <header><h2>Trabajo del equipo</h2><span>{jobs.length} {jobs.length === 1 ? 'encargo' : 'encargos'}</span></header>
    <ol>{jobs.map(job => {
      const Icon = nodes.find(n => n.key === graphAgent(job.agent))?.icon ?? GitBranchIcon
      const active = work.status === 'running' && ['planning', 'running'].includes(job.phase)
      const status = done ? 'Confirmado' : work.status === 'error' ? 'Sin confirmar'
        : work.status === 'cancelled' ? 'Cancelado' : phaseNames[job.phase]
      const outcome = job.outcome
      const target = outcome && resultView(outcome.result, data.modules)
      return <li key={job.worker} className={active ? 'team-working' : undefined}>
        <span className="live-track-mark"><Icon size={17} weight="duotone" /></span>
        <div><div className="team-job-meta"><strong>{job.worker}</strong><span>{status}</span></div>
          <p>{job.text}</p>
          {job.tool && <small data-tool={job.tool}>Herramienta · {toolNames[job.tool] ?? job.tool}</small>}
          {outcome && <details>
            <summary>Ver resultado</summary>
            {outcome.result.purchase
              ? data.modules.includes('finance') && data.modules.includes('inventory') &&
                <PurchaseCard purchase={outcome.result.purchase} />
              : <p>{outcome.result.message}</p>}
            {target && <button className="live-action" type="button"
              onClick={() => onOpenResult(outcome.result, outcome.requestId)}>
              {destinationLabel(target)} <ArrowUpRightIcon size={14} />
            </button>}
          </details>}
        </div>
      </li>
    })}</ol>
  </section>
}

function AgentMap({ work }: Pick<LivePanelProps, 'work'>) {
  const events = work?.events ?? []
  const latest = events.length ? events[events.length - 1] : undefined
  const seen = new Set(events.map((event) => graphAgent(event.agent)))
  const transfers = events.filter(event => event.task?.fromAgent && event.task.toAgent)
  for (const { task } of transfers) {
    seen.add(graphAgent(task!.fromAgent!))
    seen.add(graphAgent(task!.toAgent!))
  }
  if (work?.status === 'done') {
    work.result?.steps.forEach((step) => seen.add(graphAgent(splitStep(step).agent)))
  }
  const active = new Set(work?.status === 'running' ? [
    graphAgent(latest?.task?.toAgent ?? latest?.agent ?? ''), ...assignments(work).filter(job =>
      job.phase === 'planning' || job.phase === 'running').map(job => graphAgent(job.agent)),
  ] : [])
  return (
    <section className={'live-map live-map-' + (work?.status ?? 'idle')} aria-label="Red de agentes">
      <header className="live-map-head">
        <h2>
          <GitBranchIcon size={17} weight="bold" /> Red de agentes
        </h2>
        <span className="live-map-status">
          <i />
          {work ? statuses[work.status].short : 'En espera'}
        </span>
      </header>
      <div className="live-graph" aria-label="Agentes de ORVIA">
        <div className="live-map-wires" aria-hidden="true">
          <i className={'live-wire-stem' + (seen.has('coordinator') ? ' traversed' : '')} />
          {nodes.slice(1).map((node) => (
            <i
              key={node.key}
              className={'live-wire-' + node.key + (seen.has(node.key) ? ' traversed' : '')}
            />
          ))}
        </div>
        {nodes.map((node) => {
          const state = active.has(node.key) ? 'active' : seen.has(node.key) ? 'visited' : 'idle'
          return (
            <div className={`live-node live-node-${node.key} live-node-${state}`} key={node.key}>
              <span className="live-node-icon">
                <node.icon size={node.key === 'coordinator' ? 27 : 22} weight="duotone" />
                {state === 'active' && <i className="live-node-pulse" />}
              </span>
              <span className="live-node-name">{node.name}</span>
              {state !== 'idle' && (
                <span className="live-sr">
                  {state === 'active' ? 'Agente en ejecución' : 'Participó en esta operación'}
                </span>
              )}
            </div>
          )
        })}
      </div>
      {!!transfers.length && (
        <ol className="live-handoffs" aria-label="Traspasos entre agentes">
          {transfers.map(({ task, label }, index) => (
            <li key={index} title={label}>
              {task?.fromAgent} <ArrowRightIcon size={14} /> {task?.toAgent}
            </li>
          ))}
        </ol>
      )}
      {work?.status === 'running' && latest && (
        <p className="live-latest" role="status"><strong>{latest.agent}</strong> · {latest.label}</p>
      )}
    </section>
  )
}

function EventTrail({ entries, running }: { entries: WorkState['events']; running?: boolean }) {
  return (
    <ol className="live-trail">
      {entries.map((entry, index) => {
        const node = nodes.find((n) => n.key === graphAgent(entry.agent))
        const Icon = node?.icon ?? GitBranchIcon
        const last = index === entries.length - 1
        return (
          <li key={index} className={running && last ? 'live-trail-now' : undefined}>
            <span className="live-track-mark">
              <Icon size={15} weight="duotone" />
            </span>
            <div>
              {entry.task?.fromAgent && entry.task.toAgent ? (
                <strong className="live-transfer">{entry.task.fromAgent} <ArrowRightIcon size={14} /> {entry.task.toAgent}</strong>
              ) : <strong>{entry.task?.worker ?? entry.agent}</strong>}
              {entry.label && entry.label !== entry.agent && <p>{entry.label}</p>}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

function CurrentOperation({
  work,
  data,
  onReceipt,
  navigate,
  onChat,
  onOpenResult,
}: {
  work: WorkState
  data: Dashboard
  onReceipt: (id: string) => void
  navigate: LivePanelProps['navigate']
  onChat: LivePanelProps['onChat']
  onOpenResult: LivePanelProps['onOpenResult']
}) {
  const style = statuses[work.status]
  const result = work.result
  const rollback =
    work.status === 'error' &&
    /revert|revirt|rollback|deshech|anul[oó]/i.test(
      [work.error, ...work.events.map((event) => event.label)].join(' '),
    )
  const sale = work.status === 'done' && data.modules.includes('sales') ? result?.sale : undefined
  const purchase = result?.purchase && data.modules.includes('finance') && data.modules.includes('inventory')
    ? result.purchase : undefined
  const destination = result && resultView(result, data.modules)
  const message =
    work.status === 'error'
      ? work.error || result?.message || 'No se recibió la confirmación de la operación.'
      : work.status === 'question'
        ? result?.clarification?.question || result?.message
        : result?.message
  const confirmed = work.status === 'done' && !!result?.steps.length
  const entries = work.events.length ? work.events : result?.steps.map(splitStep) ?? []
  return (
    <section className={'live-current live-current-' + work.status} aria-label="Instrucción actual">
      <div className="live-current-title">
        <style.icon size={19} weight="duotone" />
        <h2>{rollback ? 'Cambios revertidos' : style.title}</h2>
      </div>
      <blockquote>
        {result?.task?.title && !work.text.startsWith(result.task.title) && <strong>{result.task.title}</strong>}
        {work.text}
      </blockquote>
      {message && !result?.tasks?.length && !result?.purchase && (
        <p className="live-outcome" role={work.status === 'error' ? 'alert' : 'status'}>
          {message}
        </p>
      )}
      {purchase && <PurchaseCard purchase={purchase} />}
      {!!result?.workReport?.changes.length && !purchase && (
        <div className="live-changes">
          <table>
            <caption>Informe de cambios</caption>
            <thead><tr><th scope="col">Producto</th><th scope="col">Antes</th><th scope="col">Después</th></tr></thead>
            <tbody>
              {result.workReport.changes.map(change => (
                <tr key={change.sku + change.field}>
                  <th scope="row">{change.product} · {change.field}</th>
                  <td>{formatChange(change.field, change.before)}</td><td>{formatChange(change.field, change.after)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {sale && (
        <div className="live-sale-summary">
          <div>
            <small>Comprobante</small>
            <strong>{sale.number}</strong>
          </div>
          <div>
            <small>Total de la venta</small>
            <strong>{money(sale.total, data.currency)}</strong>
          </div>
          {data.modules.includes('inventory') && (
            <div>
              <small>Salida de inventario</small>
              <strong>
                −{sale.quantity} {sale.quantity === 1 ? 'ud.' : 'uds.'} · {sale.product}
              </strong>
            </div>
          )}
          {data.modules.includes('receipts') && (
            <button type="button" className="live-action" onClick={() => onReceipt(sale.id)}>
              <ReceiptIcon size={15} /> Abrir comprobante
            </button>
          )}
        </div>
      )}
      <div className="live-next">
        {destination && result && !sale && destination.page !== 'live' && (
          <button type="button" className="live-action" onClick={() => onOpenResult(result, work.id)}>
            {destinationLabel(destination)} <ArrowUpRightIcon size={14} />
          </button>
        )}
        <button type="button" className="live-action" onClick={onChat}>
          Volver al chat <ArrowRightIcon size={14} />
        </button>
      </div>
      <div className="live-trail-section">
        {entries.length > 0 ? (
          <>
            <h3>{confirmed ? 'Pasos confirmados' : 'Eventos de ejecución'}</h3>
            {result?.activityTrace ? <details className="team-trace" key={work.id} open={!result.tasks?.length}><summary>Ver secuencia de ejecución</summary>
              <EventTrail entries={entries} />
            </details> : <EventTrail entries={entries} running={work.status === 'running'} />}
          </>
        ) : (
          work.status === 'running' && (
            <p className="live-awaiting">
              <HourglassMediumIcon size={15} /> Esperando el primer evento.
            </p>
          )
        )}
      </div>
      {data.modules.includes('audit') && (
        <button
          type="button"
          className="live-text-link live-audit-action"
          onClick={() => navigate('Auditoría')}
        >
          Ver auditoría <ArrowRightIcon size={13} />
        </button>
      )}
    </section>
  )
}

function BusinessFacts({ data, navigate }: Pick<LivePanelProps, 'data' | 'navigate'>) {
  const today = dateKey.format(new Date())
  const sales = data.sales.filter((sale) => dateKey.format(new Date(sale.createdAt)) === today)
  const total = sales.reduce((sum, sale) => sum + sale.total, 0)
  const low = data.products.filter((product) => product.stock <= product.minStock).length
  const salesEnabled = data.modules.includes('sales')
  const stockEnabled = data.modules.includes('inventory')
  if (!salesEnabled && !stockEnabled) return null
  return (
    <section className="live-facts" aria-label="Indicadores de la empresa">
      {salesEnabled && (
        <button type="button" className="live-fact" onClick={() => navigate('Ventas')}>
          <span className="live-fact-label">
            <ReceiptIcon size={16} />
            Ventas de hoy
            <ArrowUpRightIcon size={12} />
          </span>
          <strong>{money(total, data.currency)}</strong>
          <small>
            {sales.length} {sales.length === 1 ? 'venta registrada' : 'ventas registradas'}
          </small>
        </button>
      )}
      {stockEnabled && (
        <button type="button" className="live-fact" onClick={() => navigate('Inventario')}>
          <span className="live-fact-label">
            <PackageIcon size={16} />
            Por reponer
            <ArrowUpRightIcon size={12} />
          </span>
          <strong>
            {low} <span>{low === 1 ? 'producto' : 'productos'}</span>
          </strong>
          <small>En el mínimo o por debajo</small>
        </button>
      )}
    </section>
  )
}

function History({
  data,
  navigate,
  onSelect,
}: Pick<LivePanelProps, 'data' | 'navigate'> & { onSelect: (id: string) => void }) {
  if (!data.modules.includes('audit')) return null
  const today = dateKey.format(new Date())
  const recent = [...data.activity]
    .sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt))
    .slice(0, 3)
  return (
    <section className="live-history">
      <header>
        <h2>Actividad reciente</h2>
        <button type="button" className="live-text-link" onClick={() => navigate('Auditoría')}>
          Ver auditoría <ArrowRightIcon size={13} />
        </button>
      </header>
      {recent.length > 0 ? (
        <ul>
          {recent.map((event) => {
            const Icon = eventIcons[event.kind] ?? FileTextIcon
            const date = new Date(event.createdAt)
            return (
              <li key={event.id}>
                <button type="button" onClick={() => onSelect(event.id)}>
                  <span className={'live-history-icon live-history-' + event.kind}>
                    <Icon size={17} weight="duotone" />
                  </span>
                  <span className="live-history-copy">
                    <strong>{event.title}</strong>
                    <small>{event.detail || event.agent}</small>
                  </span>
                  <time dateTime={event.createdAt}>
                    {dateKey.format(date) === today ? hour.format(date) : calendar.format(date)}
                  </time>
                  <CaretRightIcon size={12} className="live-history-arrow" />
                </button>
              </li>
            )
          })}
        </ul>
      ) : (
        <p className="live-empty">Las operaciones registradas aparecerán aquí.</p>
      )}
    </section>
  )
}

export function LivePanel({ data, work, navigate, company, onOpenResult, onChat }: LivePanelProps) {
  const [selected, setSelected] = useState('')
  const [receipt, setReceipt] = useState<{ id: string; companyId: string } | null>(null)
  const event = data.modules.includes('audit') && data.activity.find((item) => item.id === selected)
  const canReadReceipt = data.modules.includes('receipts') && data.modules.includes('sales')
  const showReceipt = (id: string) => setReceipt({ id, companyId: company.id })
  const jobs = assignments(work)
  return (
    <div className="live-panel">
      <AgentMap work={work} />
      {work && jobs.length > 0 && <TeamActivity work={work} jobs={jobs} data={data} onOpenResult={onOpenResult} />}
      {work ? (
        <CurrentOperation work={work} data={data} onReceipt={showReceipt} navigate={navigate}
          onOpenResult={onOpenResult} onChat={onChat} />
      ) : (
        <>
          <BusinessFacts data={data} navigate={navigate} />
          <History data={data} navigate={navigate} onSelect={setSelected} />
        </>
      )}
      {event && (
        <Dialog
          open
          onOpenChange={(open) => {
            if (!open) setSelected('')
          }}
        >
          <DialogContent className="live-history-dialog">
            <DialogHeader>
              <DialogTitle>{event.title}</DialogTitle>
              <DialogDescription>{event.detail || event.agent}</DialogDescription>
            </DialogHeader>
            <p className="live-dialog-meta">
              {calendar.format(new Date(event.createdAt))} · {hour.format(new Date(event.createdAt))} ·{' '}
              {event.agent}
            </p>
            {event.steps.length > 0 && <EventTrail entries={event.steps.map(splitStep)} />}
            <footer>
              {canReadReceipt && event.saleId && (
                <Button
                  variant="outline"
                  onClick={() => {
                    if (event.saleId) showReceipt(event.saleId)
                    setSelected('')
                  }}
                >
                  <ReceiptIcon size={15} />
                  Abrir comprobante
                </Button>
              )}
              <Button onClick={() => setSelected('')}>
                <CheckIcon size={15} />
                Cerrar
              </Button>
            </footer>
          </DialogContent>
        </Dialog>
      )}
      {receipt?.companyId === company.id && canReadReceipt && (
        <Receipt saleId={receipt.id} companyId={company.id} onClose={() => setReceipt(null)} />
      )}
    </div>
  )
}
