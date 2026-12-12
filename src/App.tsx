import { useCallback, useEffect, useRef, useState } from 'react'
import {
  PulseIcon,
  ArrowRightIcon,
  BellIcon,
  StackIcon,
  BuildingsIcon,
  CheckIcon,
  CaretDownIcon,
  QuestionIcon,
  CommandIcon,
  BroadcastIcon,
  ChatCircleDotsIcon,
  MonitorIcon,
  ReceiptIcon,
  StorefrontIcon,
  TerminalWindowIcon,
} from '@phosphor-icons/react'
import type { Icon } from '@phosphor-icons/react'
import { Console } from './Console'
import { LivePanel } from './Dashboard'
import { ModuleView } from './ModuleView'
import { Button } from './components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from './components/ui/dialog'
import { api, streamCommand } from './api'
import type {
  ChatCommand,
  CommandResult,
  Company,
  Dashboard,
  Page,
  SelectedResult,
  Session,
  WorkState,
} from './types'
import { destinationPages, resultView, workStatus } from './navigation'

const routes: Record<Page, string> = {
  Resumen: 'resumen',
  Ventas: 'ventas',
  Inventario: 'inventario',
  Auditoría: 'auditoria',
  Empresa: 'empresa',
}
const menu: { page: Page; label: string; icon: Icon }[] = [
  { page: 'Resumen', label: 'En vivo', icon: BroadcastIcon },
  { page: 'Ventas', label: 'Ventas', icon: ReceiptIcon },
  { page: 'Inventario', label: 'Inventario', icon: StackIcon },
  { page: 'Auditoría', label: 'Auditoría', icon: PulseIcon },
  { page: 'Empresa', label: 'Empresa', icon: BuildingsIcon },
]
const pageFromHash = (): Page =>
  (Object.keys(routes) as Page[]).find((k) => routes[k] === location.hash.slice(1)) ?? 'Resumen'
const roleName = (role: string) => (role === 'owner' ? 'Propietario' : 'Solo lectura')

function Brand() {
  return (
    <div className="brand">
      <img src="/orvia.svg" alt="" width="36" height="36" />
      <span>orvia</span>
      <em>Core</em>
    </div>
  )
}

function Workspace({
  session,
  company,
  onSwitch,
}: {
  session: Session
  company: Company
  onSwitch: (id: string) => void
}) {
  const [page, setPage] = useState<Page>(pageFromHash)
  const [data, setData] = useState<Dashboard | null>(null)
  const [error, setError] = useState('')
  const [side, setSide] = useState<'chat' | 'system'>(() =>
    pageFromHash() === 'Resumen' ? 'chat' : 'system',
  )
  const [work, setWork] = useState<WorkState | null>(null)
  const [selection, setSelection] = useState<SelectedResult | null>(null)
  const navigationVersion = useRef(0)
  const activeRequest = useRef<AbortController | null>(null)
  const systemBody = useRef<HTMLDivElement>(null)
  const [panel, setPanel] = useState<'help' | 'alerts' | null>(null)
  const [focus, setFocus] = useState({ token: 0, text: '' })
  const serial = useRef(0)
  const refresh = useCallback(async () => {
    const ticket = ++serial.current
    try {
      const next = await api<Dashboard>('/api/companies/' + company.id + '/dashboard')
      if (ticket === serial.current) {
        setData(next)
        setError('')
      }
    } catch (err) {
      if (ticket === serial.current)
        setError(err instanceof Error ? err.message : 'Error de conexión.')
    }
  }, [company.id])
  useEffect(() => {
    void refresh()
    return () => {
      serial.current++
      activeRequest.current?.abort()
    }
  }, [refresh])
  useEffect(() => {
    const change = () => {
      navigationVersion.current++
      setSelection(null)
      setPage(pageFromHash())
      setSide('system')
    }
    window.addEventListener('hashchange', change)
    window.addEventListener('popstate', change)
    return () => {
      window.removeEventListener('hashchange', change)
      window.removeEventListener('popstate', change)
    }
  }, [])
  useEffect(() => {
    systemBody.current?.scrollTo(0, 0)
  }, [page, selection])
  const selectPage = useCallback((next: Page) => {
    setPage(next)
    const hash = '#' + routes[next]
    if (location.hash !== hash) history.pushState(null, '', hash)
  }, [])
  const navigate = useCallback(
    (next: Page) => {
      navigationVersion.current++
      setSelection(null)
      selectPage(next)
      setSide('system')
    },
    [selectPage],
  )
  function openResult(result: CommandResult, requestId: string) {
    const view = resultView(result, data?.modules ?? [])
    if (!view) return
    navigationVersion.current++
    setSelection((previous) => ({
      result,
      requestId,
      view,
      revision: (previous?.revision ?? 0) + 1,
    }))
    selectPage(destinationPages[view.page])
    setSide('system')
  }
  const openCommand = useCallback((text: string) => {
    setSide('chat')
    setPanel(null)
    setFocus((f) => ({ text, token: f.token + 1 }))
  }, [])
  const showWork = (turn?: WorkState) => {
    if (turn && work?.status !== 'running') setWork(turn)
    navigate('Resumen')
  }
  useEffect(() => {
    const keyboard = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        openCommand('')
      }
    }
    window.addEventListener('keydown', keyboard)
    return () => window.removeEventListener('keydown', keyboard)
  }, [openCommand])
  async function execute(command: ChatCommand) {
    const { text, requestId } = command
    const controller = new AbortController()
    const startingNavigation = navigationVersion.current
    activeRequest.current = controller
    selectPage('Resumen')
    setWork({ id: requestId, text, status: 'running', events: [] })
    let teamVisible = false
    try {
      const result = await streamCommand(
        company.id,
        command,
        (event) => {
          if (event.task && !teamVisible) {
            teamVisible = true
            if (!controller.signal.aborted && startingNavigation === navigationVersion.current) setSide('system')
          }
          setWork((previous) =>
            previous?.id === requestId
              ? { ...previous, events: [...previous.events, event] }
              : previous,
          )
        },
        controller.signal,
      )
      const status = workStatus(result)
      setWork((previous) =>
        previous?.id === requestId
          ? { ...previous, status, result, events: result.activityTrace ?? previous.events }
          : previous,
      )
      if (status !== 'done' || result.interpreter?.outcome === 'chat') {
        if (!controller.signal.aborted && startingNavigation === navigationVersion.current) {
          setSide('chat')
          if (status === 'paused' || status === 'cancelled' || result.interpreter?.outcome === 'chat')
            selectPage(page)
        }
      } else if (status === 'done') {
        await refresh()
        if (!controller.signal.aborted && startingNavigation === navigationVersion.current) {
          if (result.tasks?.length) {
            setSide('system')
          } else {
            openResult(result, requestId)
          }
        }
      }
      return result
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Se perdió la conexión con ORVIA.'
      if (!controller.signal.aborted && startingNavigation === navigationVersion.current) setSide('chat')
      setWork((previous) =>
        previous?.id === requestId ? { ...previous, status: 'error', error: message } : previous,
      )
      throw cause
    } finally {
      if (activeRequest.current === controller) activeRequest.current = null
    }
  }
  const alerts = data?.products.filter((p) => p.stock <= p.minStock) ?? []
  const sampleProduct =
    data?.products.find((p) => p.name === 'Coca-Cola')?.name ?? data?.products[0]?.name ?? ''
  const enabled = data?.modules ?? []
  const canSell =
    company.role === 'owner' &&
    !!sampleProduct &&
    ['sales', 'inventory', 'finance', 'receipts'].every((module) => enabled.includes(module))
  const examples = [
    'Abre Empresa',
    ...(enabled.includes('audit') ? ['Llévame a Auditoría'] : []),
    ...(enabled.includes('inventory') ? ['Muéstrame todos los productos del inventario'] : []),
    ...(canSell
      ? [
          sampleProduct === 'Coca-Cola'
            ? 'Registra una venta de cinco Coca-Colas'
            : 'Vende 1 ' + sampleProduct,
        ]
      : []),
    ...(enabled.includes('inventory') && sampleProduct
      ? ['Consulta el stock de ' + sampleProduct]
      : []),
    ...(enabled.includes('sales') && enabled.includes('finance')
      ? ['Resume las ventas de hoy']
      : []),
    ...(enabled.includes('inventory') && company.role === 'owner' && sampleProduct
      ? [
          ...(enabled.includes('finance') ? ['Compré 10 cajas de ' + sampleProduct + ' a 7,50 por unidad'] : []),
          'Registra una entrada de 10 unidades de ' + sampleProduct,
          'Cambia el precio de ' + sampleProduct + ' a Bs 9,50',
        ]
      : []),
    ...(enabled.includes('inventory') && company.role === 'owner'
      ? [
          'Crea el producto Té verde | SKU TE-001 | categoría Infusiones | precio 12,50 | costo 5 | stock 20 | mínimo 3',
        ]
      : []),
  ]
  return (
    <div className="studio" data-mobile-pane={side}>
      <header className="studio-bar">
        <div className="studio-identity">
          <Brand />
          <span className="studio-divider" />
          <label className="studio-company">
            <StorefrontIcon size={18} weight="duotone" />
            <strong>{company.name}</strong>
            <CaretDownIcon size={12} />
            <select
              aria-label="Cambiar empresa"
              value={company.id}
              onChange={(e) => onSwitch(e.target.value)}
            >
              {session.companies.map((c) => (
                <option value={c.id} key={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="studio-tools">
          <span className={'studio-status ' + (error ? 'offline' : '')}>
            <i />
            {error ? 'Conexión interrumpida' : data ? 'Sistema en línea' : 'Conectando'}
          </span>
          <button
            className="studio-icon"
            title="Guía de instrucciones"
            aria-label="Guía de instrucciones"
            onClick={() => setPanel('help')}
          >
            <QuestionIcon size={19} />
          </button>
          <button
            className="studio-icon"
            title="Alertas de inventario"
            aria-label={'Alertas de inventario, ' + alerts.length}
            onClick={() => setPanel('alerts')}
          >
            <BellIcon size={19} />
            {alerts.length > 0 && <i />}
          </button>
          <span className="studio-divider" />
          <button
            className="studio-profile"
            onClick={() => navigate('Empresa')}
            aria-label={'Acceso de ' + session.user.name + ' en ' + company.name}
          >
            <span className="profile-avatar">
              {session.user.name
                .split(' ')
                .map((s) => s[0])
                .slice(0, 2)
                .join('')}
            </span>
            <span className="profile-text">
              <strong>{session.user.name}</strong>
              <small>{roleName(company.role)}</small>
            </span>
          </button>
        </div>
      </header>
      <nav className="mobile-panes" aria-label="Vista del espacio de trabajo">
        <button aria-pressed={side === 'chat'} onClick={() => { navigationVersion.current++; setSide('chat') }}>
          <ChatCircleDotsIcon size={17} /> Chat
        </button>
        <button aria-pressed={side === 'system'} onClick={() => { navigationVersion.current++; setSide('system') }}>
          <MonitorIcon size={17} /> Sistema {work?.status === 'running' && <i />}
        </button>
      </nav>
      <h1 className="sr-only">Centro de operaciones</h1>
      {error && (
        <div className="load-error" role="alert">
          {error}
          <Button size="sm" variant="outline" onClick={refresh}>
            Reintentar
          </Button>
        </div>
      )}
      {!data && !error && (
        <div className="loading" role="status">
          Cargando el espacio de trabajo…
        </div>
      )}
      {data && (
        <main className="split-space">
          <div className="split-chat">
            <Console
              demoId={session.demoId}
              ai={session.ai}
              work={work}
              onExecute={execute}
              disabled={!data}
              readOnly={company.role !== 'owner'}
              modules={enabled}
              productName={sampleProduct}
              initialText={focus.text}
              focusToken={focus.token}
              companyId={company.id}
              userId={session.user.id}
              userName={session.user.name}
              companyName={company.name}
              onShowSystem={showWork}
              onOpenResult={openResult}
              onShowModules={() => navigate('Empresa')}
            />
          </div>
          <section className="split-system" aria-label="Sistema de la empresa">
            <header className="system-header">
              <span className="system-mark">
                <MonitorIcon size={23} weight="duotone" />
              </span>
              <div>
                <h2>Espacio de trabajo</h2>
                <p>{company.name}</p>
              </div>
            </header>
            <nav className="system-nav" aria-label="Módulos del sistema">
              {menu.map((n) => (
                <button
                  key={n.page}
                  aria-current={page === n.page ? 'page' : undefined}
                  onClick={() => navigate(n.page)}
                >
                  <n.icon size={16} weight={page === n.page ? 'fill' : 'regular'} />
                  {n.label}
                </button>
              ))}
            </nav>
            <div className="system-body" ref={systemBody}>
              {page === 'Resumen' ? (
                <LivePanel data={data} work={work} navigate={navigate} company={company}
                  onOpenResult={openResult} onChat={() => openCommand('')} />
              ) : (
                <div className="system-module">
                  <div className="system-module-title">
                    <h3>{page}</h3>
                    {selection &&
                      'filter' in selection.view &&
                      selection.view.filter &&
                      selection.view.filter !== 'all' && (
                        <button onClick={() => navigate(page)}>
                          {page === 'Ventas' ? 'Ver todas las ventas' : 'Ver todo el inventario'}
                        </button>
                      )}
                  </div>
                  <ModuleView
                    key={page + '-' + (selection?.revision ?? 0)}
                    selection={selection}
                    page={page}
                    data={data}
                    company={company}
                    user={session.user}
                    refresh={refresh}
                    onCommand={openCommand}
                  />
                </div>
              )}
            </div>
          </section>
        </main>
      )}
      <Dialog
        open={panel !== null}
        onOpenChange={(open) => {
          if (!open) setPanel(null)
        }}
      >
        <DialogContent>
          {panel === 'alerts' ? (
            <>
              <DialogHeader>
                <DialogTitle>Alertas de inventario</DialogTitle>
                <DialogDescription>
                  Productos que alcanzaron su mínimo de existencias.
                </DialogDescription>
              </DialogHeader>
              {alerts.length === 0 ? (
                <div className="dialog-line">
                  <CheckIcon size={16} /> Todos los productos superan su mínimo.
                </div>
              ) : (
                <ul className="alert-items">
                  {alerts.map((p) => (
                    <li key={p.id}>
                      <span>{p.name}</span>
                      <strong>{p.stock} uds.</strong>
                    </li>
                  ))}
                </ul>
              )}
              <Button
                onClick={() => {
                  setPanel(null)
                  navigate('Inventario')
                }}
              >
                Abrir inventario <ArrowRightIcon size={15} />
              </Button>
            </>
          ) : (
            <>
              <DialogHeader>
                <DialogTitle>Guía de instrucciones</DialogTitle>
                <DialogDescription>
                  Elige una instrucción para editarla y enviarla en el chat.
                </DialogDescription>
              </DialogHeader>
              {examples.map((example) => (
                <button
                  className="guide-example"
                  onClick={() => openCommand(example)}
                  key={example}
                >
                  <TerminalWindowIcon size={16} />
                  {example}
                  <ArrowRightIcon size={14} />
                </button>
              ))}
              {!examples.length && (
                <p>Activa Inventario en Empresa para consultar productos desde el chat.</p>
              )}
              <div className="help-key">
                <CommandIcon size={14} /> Ctrl / ⌘ + K para escribir en el chat
              </div>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}

export default function App() {
  const [session, setSession] = useState<Session | null>(null)
  const [selected, setSelected] = useState('')
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    api<Session>('/api/session', { signal: controller.signal })
      .then((s) => {
        if (controller.signal.aborted) return
        let last = ''
        try {
          last = localStorage.getItem('orvia-company') ?? ''
        } catch {
          /* Storage can be disabled. */
        }
        setSelected(s.companies.find((c) => c.id === last)?.id ?? s.companies[0]?.id ?? '')
        setSession(s)
        setError('')
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message)
      })
    return () => controller.abort()
  }, [attempt])
  const company = session?.companies.find((c) => c.id === selected)
  if (!session || !company)
    return (
      <main className="boot">
        <Brand />
        <p role="status">
          {error || (session ? 'No hay empresas disponibles.' : 'Abriendo el espacio de trabajo…')}
        </p>
        {error && (
          <Button
            onClick={() => {
              setError('')
              setAttempt((a) => a + 1)
            }}
          >
            Reintentar conexión
          </Button>
        )}
      </main>
    )
  return (
    <Workspace
      key={company.id}
      session={session}
      company={company}
      onSwitch={(id) => {
        try {
          localStorage.setItem('orvia-company', id)
        } catch {
          /* Optional preference. */
        }
        setSelected(id)
      }}
    />
  )
}
