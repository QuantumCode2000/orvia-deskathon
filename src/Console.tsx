import { useEffect, useId, useRef, useState, useSyncExternalStore } from 'react'
import {
  ArrowUpIcon,
  ArrowUpRightIcon,
  ArrowRightIcon,
  ArrowsClockwiseIcon,
  WarningCircleIcon,
  StackIcon,
  CircleNotchIcon,
  ChatCircleTextIcon,
  ClockIcon,
  ListBulletsIcon,
  ChecksIcon,
  MicrophoneIcon,
  PackageIcon,
  ReceiptIcon,
  ShoppingBagIcon,
  StopIcon,
  TrendUpIcon,
  SpeakerHighIcon,
} from '@phosphor-icons/react'
import { Button } from './components/ui/button'
import { Receipt } from './ModuleView'
import { SalesReportCard } from './SalesReportCard'
import { createdProducts, destinationLabel, resultView, workStatus } from './navigation'
import { formatChange } from './lib/changes'
import { useDictation } from './useDictation'
import { api, CommandError } from './api'
import { TaskQueue, taskCommand, taskMessage, type TaskAction } from './TaskQueue'
import { PurchaseCard } from './Purchases'
import { CatalogSummary } from './CatalogSummary'
import type { ChatCommand, CommandResult, Session, TaskCommand, TaskSummary, WorkState } from './types'
import './console.css'

type ConsoleProps = {
  demoId?: string
  onExecute: (command: ChatCommand) => Promise<CommandResult>
  work: WorkState | null
  ai: Session['ai']
  disabled: boolean
  readOnly: boolean
  modules: string[]
  productName: string
  focusToken: number
  initialText: string
  companyId: string
  userId: string
  userName: string
  companyName: string
  onShowSystem: (work?: WorkState) => void
  onOpenResult: (result: CommandResult, requestId: string) => void
  onShowModules: () => void
}

function examplesFor(
  readOnly: boolean,
  productName: string,
  modules: string[],
  aiEnabled: boolean,
) {
  const salesEnabled = modules.includes('sales') && modules.includes('finance')
  const stockEnabled = modules.includes('inventory')
  const canSell =
    !readOnly && salesEnabled && stockEnabled && modules.includes('receipts') && !!productName
  const items =
    productName === 'Coca-Cola' ? 'cinco Coca-Colas' : `cinco unidades de ${productName}`
  const saleText = aiEnabled
    ? `Me acaban de comprar ${items}, anótalo por favor`
    : `Registra una venta de ${items}`
  return [
    { enabled: canSell, label: 'Registrar venta', text: saleText, icon: ShoppingBagIcon },
    {
      enabled: stockEnabled,
      label: 'Consultar stock',
      text: productName ? `Consulta el stock de ${productName}` : 'Consulta el stock bajo',
      icon: PackageIcon,
    },
    {
      enabled: salesEnabled,
      label: 'Resumen de ventas',
      text: 'Resume las ventas de hoy',
      icon: TrendUpIcon,
    },
  ].filter((example) => example.enabled)
}

type Turn = Partial<TaskCommand> & {
  id: string
  previousReportId?: string
  recentIds?: string[]
  text: string
  sentAt: number
  answeredAt?: number
  status: 'sending' | 'done' | 'failed'
  context?: CommandResult['clarification']
  result?: CommandResult
  error?: string
}
type Conversation = { turns: Turn[]; questionId?: string; pendingTasks?: TaskSummary[] }
const conversations = new Map<string, Conversation>()
const subscribers = new Set<() => void>()
const turnLimit = 50

function newId() {
  return globalThis.crypto?.randomUUID?.() ??
    Date.now().toString(36) + '-' + Math.random().toString(36).slice(2)
}

function conversationFor(key: string): Conversation {
  const current = conversations.get(key)
  if (current) return current
  let initial: Conversation = { turns: [] }
  try {
    const stored: Conversation | null = JSON.parse(sessionStorage.getItem(key) || 'null')
    if (stored && Array.isArray(stored.turns)) {
      const turns = stored.turns
        .slice(-turnLimit)
        .filter(
          (turn) =>
            turn &&
            typeof turn.id === 'string' &&
            typeof turn.text === 'string' &&
            Number.isFinite(turn.sentAt) &&
            ['done', 'sending', 'failed'].includes(turn.status) &&
            (turn.status !== 'done' ||
              (typeof turn.result?.message === 'string' && Array.isArray(turn.result.steps))),
        )
        .map(
          (turn): Turn =>
            turn.status === 'sending'
              ? {
                  ...turn,
                  status: 'failed',
                  error:
                    'Se interrumpió la conexión antes de recibir la respuesta. Reintenta para recuperar el resultado.',
                }
              : turn,
        )
      // Only the server knows which version of a task can still be answered.
      const legacy = turns.find(turn => turn.id === stored.questionId &&
        turn.result?.clarification && !turn.result.task)
      initial = { turns, questionId: legacy?.id }
    }
  } catch {
    /* Storage can be unavailable or contain a previous format. */
  }
  conversations.set(key, initial)
  return initial
}

function updateConversation(key: string, change: (value: Conversation) => Conversation) {
  const updated = change(conversationFor(key))
  conversations.set(key, updated)
  try {
    sessionStorage.setItem(key, JSON.stringify({ ...updated, turns: updated.turns.slice(-turnLimit) }))
  } catch {
    /* Keep the conversation in memory when storage is unavailable. */
  }
  subscribers.forEach((notify) => notify())
}
function subscribe(notify: () => void) {
  subscribers.add(notify)
  return () => {
    subscribers.delete(notify)
  }
}

type HistoryPage = { turns: Turn[]; before: string | null; pendingTasks?: TaskSummary[] }

function commandFor(turn: Turn): ChatCommand {
  const { id, text, taskId, taskVersion, taskAction, previousReportId, recentIds, context } = turn
  return {
    requestId: id, text, previousReportId, recentIds,
    ...(taskId ? { taskId, taskVersion, taskAction } : { clarification: context }),
  }
}

function questionFor(turns: Turn[], tasks: TaskSummary[]) {
  const active = tasks.find(task => task.status === 'waiting')
  if (active) {
    return [...turns].reverse().find(({ result }) =>
      result?.task?.id === active.id && result.task.version === active.version && result.clarification,
    )?.id
  }
  const latest = [...turns].reverse().find(turn => turn.status === 'done')
  return latest?.result?.clarification && !latest.result.task ? latest.id : undefined
}

function pendingAfter(state: Conversation, result: CommandResult) {
  if (result.pendingTasks) return result.pendingTasks
  const tasks = state.pendingTasks ?? []
  const task = result.task
  if (!task) return tasks
  const rest = tasks.filter(item => item.id !== task.id)
  return task.status === 'waiting' || task.status === 'paused' ? [task, ...rest] : rest
}

function mergeHistory(key: string, page: HistoryPage, restoreQuestion: boolean) {
  updateConversation(key, (state) => {
    const records = new Map(state.turns.map(turn => [turn.id, turn]))
    for (const turn of page.turns) {
      if (records.get(turn.id)?.status !== 'sending') records.set(turn.id, turn)
    }
    const turns = Array.from(records.values()).sort((a, b) => a.sentAt - b.sentAt || a.id.localeCompare(b.id))
    if (!restoreQuestion) return { ...state, turns }
    const pendingTasks = page.pendingTasks ?? []
    const active = pendingTasks.some(task => task.status === 'waiting')
    const latest = [...turns].reverse().find(turn => turn.status === 'done')
    // Pre-task releases kept local questions without a server-side turn.
    const legacyId = !active && latest?.id === state.questionId && !latest?.result?.task
      ? state.questionId : undefined
    return { turns, pendingTasks, questionId: legacyId ?? questionFor(page.turns, pendingTasks) }
  })
}

const clock = new Intl.DateTimeFormat('es-BO', {
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
  timeZone: 'America/La_Paz',
})
function MessageTime({ at }: { at: number }) {
  return (
    <time
      dateTime={new Date(at).toISOString()}
      title={new Date(at).toLocaleString('es-BO', { timeZone: 'America/La_Paz' })}
    >
      {clock.format(at)}
    </time>
  )
}
function Avatar({ small = false }: { small?: boolean }) {
  return (
    <img
      className={'console-avatar' + (small ? ' console-avatar-small' : '')}
      src="/orvia.svg"
      alt=""
    />
  )
}

const decimal = new Intl.NumberFormat('es-BO', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

function PriceTable({ report }: { report: NonNullable<CommandResult['priceAnalysis']> }) {
  return (
    <div className="console-table-scroll">
      <table className="console-detail-table" aria-label="Análisis de precios por producto">
        <thead>
          <tr>
            <th scope="col">Producto</th>
            <th scope="col">Precio (Bs)</th>
            <th scope="col">Costo (Bs)</th>
            <th scope="col">Utilidad/u. (Bs)</th>
            <th scope="col">Margen</th>
          </tr>
        </thead>
        <tbody>
          {report.rows.map((row) => (
            <tr key={row.id}>
              <th scope="row">{row.name}<small>{row.sku}</small></th>
              <td>{decimal.format(row.price)}</td>
              <td>{decimal.format(row.cost)}</td>
              <td>{decimal.format(row.unitProfit)}</td>
              <td>{row.marginPct === null ? 'Sin definir' : decimal.format(row.marginPct) + ' %'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function WarehouseTable({ warehouses }: { warehouses: NonNullable<CommandResult['warehouses']> }) {
  return (
    <div className="console-table-scroll">
      <table className="console-detail-table" aria-label="Existencias por almacén">
        <thead>
          <tr>
            <th scope="col">Almacén</th>
            <th scope="col">Producto</th>
            <th scope="col">Unidades</th>
          </tr>
        </thead>
        {warehouses.map(({ name, balances, total }) => {
          const rows = balances.length ? balances : [{ product: 'Sin existencias', sku: '', quantity: 0 }]
          return (
            <tbody key={name}>
              {rows.map(({ sku, product, quantity }, index) => (
                <tr key={sku}>
                  {index === 0 && (
                    <th scope="rowgroup" rowSpan={rows.length}>
                      {name}<small>{total} uds. en total</small>
                    </th>
                  )}
                  <th scope="row">{product}{sku && <small>{sku}</small>}</th>
                  <td>{quantity}</td>
                </tr>
              ))}
            </tbody>
          )
        })}
      </table>
    </div>
  )
}

function WorkspaceConsole({
  onExecute,
  work,
  disabled,
  readOnly,
  modules,
  productName,
  focusToken,
  initialText,
  companyId,
  demoId,
  ai,
  userId,
  userName,
  companyName,
  onShowSystem,
  onOpenResult,
  onShowModules,
}: ConsoleProps) {
  const key = 'orvia.chat.v1.' + JSON.stringify([demoId ?? userId, companyId])
  const conversation = useSyncExternalStore(subscribe, () => conversationFor(key))
  const { turns } = conversation
  const latestTurn = turns.at(-1)
  const pending = turns.find((turn) => turn.status === 'sending')
  const questionTurn = turns.find((turn) => turn.id === conversation.questionId)
  const clarification = questionTurn?.result?.clarification
  const activeTask = conversation.pendingTasks?.find(task => task.status === 'waiting')
  const replying = !!activeTask || !!clarification
  const [instruction, setInstruction] = useState(initialText)
  const [receiptId, setReceiptId] = useState('')
  const [showExamples, setShowExamples] = useState(false)
  const [historyReady, setHistoryReady] = useState(false)
  const [earlier, setEarlier] = useState<string | null>(null)
  const [historyError, setHistoryError] = useState('')
  const [loadingEarlier, setLoadingEarlier] = useState(false)
  const historyPath = '/api/companies/' + encodeURIComponent(companyId) + '/conversation'
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const logRef = useRef<HTMLDivElement>(null)
  const ownsSpeech = useRef(false)
  const mounted = useRef(true)
  const followLog = useRef(true)
  const version = useRef(0)
  const titleId = useId()
  const questionId = useId()
  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    const existing = conversationFor(key).turns.slice(-turnLimit)
    async function restore() {
      try {
        if (!demoId && existing.length && !sessionStorage.getItem(key + '.recovered')) {
          await api(historyPath + '/recover', {method: 'POST', signal, body: JSON.stringify(existing.map(t => ({
            ...commandFor(t), sentAt: t.sentAt, answeredAt: t.answeredAt, error: t.error,
          })))})
          sessionStorage.setItem(key + '.recovered', '1')
        }
      } catch {
        if (signal.aborted) return
        setHistoryError('No se pudo recuperar la copia anterior de esta pestaña.')
      }
      try {
        const page = await api<HistoryPage>(historyPath, {signal})
        if (signal.aborted) return
        mergeHistory(key, page, true)
        setEarlier(page.before)
      } catch {
        if (!signal.aborted) setHistoryError('No se pudo recuperar el historial de la empresa. Recarga para volver a intentarlo.')
      } finally {
        if (!signal.aborted) setHistoryReady(true)
      }
    }
    void restore()
    return () => controller.abort()
  }, [key, historyPath, demoId])

  async function loadEarlier() {
    if (!earlier || loadingEarlier) return
    setLoadingEarlier(true)
    const log = logRef.current
    const anchor = log && log.scrollHeight - log.scrollTop
    followLog.current = false
    try {
      const page = await api<HistoryPage>(historyPath + '?before=' + encodeURIComponent(earlier))
      mergeHistory(key, page, false)
      setEarlier(page.before)
      setHistoryError('')
      requestAnimationFrame(() => { if (log && anchor != null) log.scrollTop = log.scrollHeight - anchor })
    } catch {
      setHistoryError('No se pudieron cargar los mensajes anteriores. Inténtalo otra vez.')
    } finally {
      setLoadingEarlier(false)
    }
  }
  const examples = examplesFor(readOnly, productName, modules, ai.enabled)
  if (demoId && ai.enabled && !readOnly && companyId === 'mercado-andino' &&
      ['sales', 'inventory', 'receipts', 'finance'].every(m => modules.includes(m))) {
    examples.unshift({
      label: 'Probar cinco tareas en un mensaje',
      text: 'Ingresa 24 Coca-Colas, retira 2 botellas porque se rompieron, cambia su precio a 9 bolivianos, vende 6 Coca-Colas y dime cuánto vendí hoy. Dame un informe de los cambios.',
      icon: StackIcon,
      enabled: true,
    })
  }
  const canViewReceipts = !disabled && modules.includes('sales') && modules.includes('receipts')
  const canViewPurchases = modules.includes('inventory') && modules.includes('finance')
  const lastReceipt = [...turns].reverse().find((turn) => turn.result?.sale)?.id
  useEffect(() => {
    if (!canViewReceipts) setReceiptId('')
  }, [canViewReceipts])
  const voice = useDictation(companyId, ai.enabled, (text) => {
    setInstruction((current) => [current.trim(), text].filter(Boolean).join(' '))
    inputRef.current?.focus()
  })
  const voiceActive = voice.phase !== 'idle'
  const voiceStatus = {
    idle: voice.hint,
    starting: 'Esperando acceso al micrófono…',
    listening: 'Escuchando…',
    recording: 'Grabando audio. Pulsa detener para transcribirlo (máximo 30 s).',
    transcribing: 'Transcribiendo el audio con OpenRouter…',
  }[voice.phase]
  const micAction = {
    idle: 'Dictar instrucción',
    starting: 'Cancelar dictado',
    listening: 'Terminar dictado',
    recording: 'Detener grabación',
    transcribing: 'Cancelar transcripción',
  }[voice.phase]

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      if (ownsSpeech.current) window.speechSynthesis?.cancel()
    }
  }, [])
  useEffect(() => {
    const log = logRef.current
    if (log && followLog.current) log.scrollTop = log.scrollHeight
  }, [turns])
  useEffect(() => {
    if (!focusToken || !historyReady) return
    if (initialText) startInstruction(initialText)
    const frame = requestAnimationFrame(() => inputRef.current?.focus())
    return () => cancelAnimationFrame(frame)
  }, [focusToken, initialText, historyReady])

  function startInstruction(text: string) {
    version.current++
    voice.cancel()
    if (activeTask) {
      actOnTask(activeTask, 'pause')
    } else if (conversationFor(key).questionId) {
      updateConversation(key, (state) => ({ ...state, questionId: undefined }))
    }
    setInstruction(text)
    setShowExamples(false)
    inputRef.current?.focus()
  }

  async function deliver(turn: Turn, clearDraft = false) {
    if (
      disabled ||
      voiceActive ||
      conversationFor(key).turns.some((item) => item.status === 'sending')
    )
      return
    const activeVersion = version.current
    voice.cancel()
    if (clearDraft) setInstruction('')
    setShowExamples(false)
    const sending: Turn = { ...turn, status: 'sending', error: undefined, answeredAt: undefined }
    updateConversation(key, (state) => ({
      ...state,
      turns: state.turns.some((t) => t.id === turn.id)
        ? state.turns.map((t) => (t.id === turn.id ? sending : t))
        : [...state.turns, sending],
    }))
    try {
      const result = await onExecute(commandFor(turn))
      // A retry can return an older cached result. Its task list is a historical snapshot.
      const current = turn.status === 'failed' && result.task
        ? await api<HistoryPage>(historyPath).catch(() => undefined)
        : undefined
      updateConversation(key, (state) => {
        const turns = state.turns.map((t): Turn =>
          t.id === turn.id ? { ...t, status: 'done', result, answeredAt: Date.now() } : t,
        )
        const pendingTasks = current?.pendingTasks ?? pendingAfter(state, result)
        const questionId = pendingTasks.length || result.task
          ? questionFor(turns, pendingTasks)
          : result.clarification && activeVersion === version.current ? turn.id : undefined
        return { turns, pendingTasks, questionId }
      })
      if (current) mergeHistory(key, current, true)
      if (mounted.current && (result.clarification || turn.taskAction === 'pause'))
        requestAnimationFrame(() => inputRef.current?.focus())
    } catch (error) {
      const message =
        error instanceof Error
          ? error.message
          : 'No se pudo enviar la instrucción. Intenta de nuevo.'
      if (turn.taskId && error instanceof CommandError && [403, 404, 409].includes(error.status)) {
        // Another tab may have consumed this task. Never attach a reply to its old version.
        try {
          const page = await api<HistoryPage>(historyPath)
          mergeHistory(key, page, true)
        } catch {
          updateConversation(key, state => ({ ...state, questionId: undefined, pendingTasks: [] }))
          setHistoryError('Recarga la conversación para recuperar las tareas pendientes.')
        }
      }
      updateConversation(key, (state) => ({
        ...state,
        turns: state.turns.map((t) =>
          t.id === turn.id ? { ...t, status: 'failed', error: message, answeredAt: Date.now() } : t,
        ),
      }))
    }
  }

  function actOnTask(task: TaskSummary, action: TaskAction) {
    const state = conversationFor(key)
    if (!historyReady || pending || disabled || !state.pendingTasks?.some(item =>
      item.id === task.id && item.version === task.version && task.status === item.status)) return
    followLog.current = true
    void deliver({
      id: newId(), text: taskMessage(task, action), status: 'sending', sentAt: Date.now(),
      ...taskCommand(task, action),
    })
  }

  function sendMessage(message: string, actionTurn?: Turn) {
    const text = message.trim()
    if (!text || !mounted.current || disabled || !historyReady || pending || voiceActive) return
    const state = conversationFor(key)
    const latest = state.turns.at(-1)
    if (
      actionTurn &&
      (actionTurn.result?.clarification ? state.questionId !== actionTurn.id : latest !== actionTurn)
    ) return
    followLog.current = true
    const task = state.pendingTasks?.find(item => item.status === 'waiting')
    const taskAction = task && /^cancelar$/i.test(text) ? 'cancel' : 'answer'
    if (
      latest?.status === 'failed' &&
      latest.text === text &&
      latest.taskId === task?.id &&
      latest.taskVersion === task?.version &&
      latest.taskAction === (task && taskAction) &&
      (task || JSON.stringify(latest.context) === JSON.stringify(clarification))
    ) {
      void deliver(latest, true)
      return
    }
    void deliver(
      {
        id: newId(),
        text,
        status: 'sending',
        sentAt: Date.now(),
        ...(task ? taskCommand(task, taskAction) : { context: clarification }),
        previousReportId: latest?.result?.salesReport ? latest.id :
          latest?.result?.tasks?.filter(task => task.result.salesReport).at(-1)?.requestId,
        recentIds: state.turns.filter((turn) => turn.status === 'done').slice(-6).map((turn) => turn.id),
      },
      !actionTurn,
    )
  }

  function read(text: string) {
    if (!window.speechSynthesis) return
    window.speechSynthesis.cancel()
    const spoken = new SpeechSynthesisUtterance(text)
    spoken.lang = 'es-BO'
    ownsSpeech.current = true
    spoken.onend = () => {
      ownsSpeech.current = false
    }
    window.speechSynthesis.speak(spoken)
  }

  function openWork(turn: Turn) {
    const result =
      turn.result && !canViewReceipts ? { ...turn.result, sale: undefined } : turn.result
    const status = result ? workStatus(result) : 'error'
    const events = result?.activityTrace ?? (work?.id === turn.id ? work.events : [])
    onShowSystem({ id: turn.id, text: turn.text, status, events, result, error: turn.error })
  }

  function suggestions() {
    return (
      <div className="console-examples" aria-label="Ejemplos de instrucciones">
        {examples.map(({ label, text, icon: Icon }, i) => (
          <button
            type="button"
            aria-label={label}
            key={label}
            disabled={disabled || !!pending || voiceActive}
            onClick={() => startInstruction(text)}
          >
            <span className={'console-example-icon console-example-icon-' + i}>
              <Icon size={18} />
            </span>
            <span className="console-example-copy">
              <strong>{label}</strong>
              <small>{text}</small>
            </span>
            <ArrowUpRightIcon className="console-example-arrow" size={15} />
          </button>
        ))}
      </div>
    )
  }

  return (
    <section className="console-shell" aria-labelledby={titleId}>
      <header className="console-header">
        <div className="console-header-avatar" data-active={!disabled}>
          <Avatar />
          <i aria-hidden="true" />
        </div>
        <div className="console-header-title">
          <h2 id={titleId}>Conversación</h2>
          <p>Orvia Core</p>
        </div>
        <div
          className="console-mode"
          title={ai.enabled ? 'OpenRouter · ' + ai.model : 'Intérprete local'}
        >
          <i aria-hidden="true" />
          {disabled
            ? 'Inactiva'
            : readOnly
              ? 'Solo lectura'
              : ai.enabled
                ? 'IA habilitada'
                : 'Modo local'}
        </div>
      </header>
      <div
        ref={logRef}
        className="console-scroll"
        role="log"
        aria-label="Mensajes de la conversación"
        aria-live="polite"
        aria-relevant="additions text"
        onScroll={(e) => {
          const log = e.currentTarget
          followLog.current = log.scrollHeight - log.clientHeight - log.scrollTop < 65
        }}
      >
        {historyError && <p role="status" className="console-feedback">{historyError}</p>}
        {earlier && <button type="button" className="console-history-more" disabled={loadingEarlier}
          onClick={() => void loadEarlier()}>{loadingEarlier ? 'Cargando…' : 'Ver mensajes anteriores'}</button>}
        {!turns.length && historyReady ? (
          <div className="console-empty">
            <div className="console-empty-content">
              <div className="console-emblem" aria-hidden="true">
                <i />
                <span>
                  <StackIcon size={36} weight="duotone" />
                </span>
              </div>
              <h3>
                ¿Qué hacemos hoy{userName.trim() ? ', ' + userName.trim().split(/\s+/)[0] : ''}?
              </h3>
              <p>
                {disabled ? (
                  'Los módulos de esta empresa están desactivados.'
                ) : readOnly ? (
                  <>
                    Consulta las ventas y el inventario de <strong>{companyName}</strong>.
                  </>
                ) : demoId ? (
                  'Elige un ejemplo, revisa el mensaje y pulsa Enviar.'
                ) : (
                  <>
                    Cuéntame qué necesitas en <strong>{companyName}</strong>.
                  </>
                )}
              </p>
              {!!examples.length && !disabled && suggestions()}
            </div>
          </div>
        ) : (
          <div className="console-transcript">
            {turns.map((turn) => {
              const response = turn.result
              const progress = work?.id === turn.id ? work.events.at(-1) : undefined
              const canRetry = !turn.taskId || !!conversation.pendingTasks?.some(task =>
                task.id === turn.taskId && task.version === turn.taskVersion)
              const destination = response && resultView(response, modules)
              const created = response && createdProducts(response)
              const reportHidden =
                response?.salesReport && !(modules.includes('sales') && modules.includes('finance'))
              const answer = response?.message ?? response?.clarification?.question
              const question = !!response?.clarification
              const unsupported = response?.interpreter?.outcome === 'unsupported'
              const singleProduct = response?.view?.page === 'inventory' && response.view.filter === 'product'
              const actions =
                !pending &&
                (question ? turn.id === conversation.questionId : turn === latestTurn) &&
                Array.isArray(response?.actions)
                  ? response.actions.filter(
                      (action) => typeof action?.label === 'string' && action.label.trim() &&
                        typeof action.text === 'string' && action.text.trim(),
                    )
                  : []
              return (
                <div key={turn.id} className="console-turn">
                  <article className="console-outgoing" aria-label="Tu mensaje">
                    <div className="console-message-meta">
                      <strong>Tú</strong>
                      <MessageTime at={turn.sentAt} />
                    </div>
                    <p className="console-user-bubble">{turn.text}</p>
                    <span className="console-delivery">
                      {turn.status === 'sending' ? (
                        <>
                          <ClockIcon size={12} />
                          Enviando
                        </>
                      ) : turn.status === 'done' ? (
                        <>
                          <ChecksIcon size={14} />
                          Entregado
                        </>
                      ) : (
                        <>
                          <WarningCircleIcon size={12} />
                          Sin confirmar
                        </>
                      )}
                    </span>
                  </article>
                  <article className="console-incoming" aria-label="Respuesta de Orvia">
                    <Avatar small />
                    <div className="console-answer">
                      <div className="console-message-meta">
                        <strong>Orvia</strong>
                        {turn.answeredAt && <MessageTime at={turn.answeredAt} />}
                      </div>
                      {turn.status === 'sending' ? (
                        <div>
                          <p className="console-pending">
                            <CircleNotchIcon className="console-spinner" size={14} />
                            {progress ? progress.agent + ' · ' + progress.label : 'Procesando tu instrucción…'}
                          </p>
                          <div><button type="button" className="console-inline-action" onClick={() => onShowSystem()}>
                            <ListBulletsIcon size={14} /> Ver en vivo
                          </button></div>
                        </div>
                      ) : turn.status === 'failed' ? (
                        <div className="console-bubble console-failure">
                          <p role="alert">{turn.error}</p>
                          <div className="console-response-tools">
                            {canRetry && <button
                              type="button"
                              disabled={disabled || !historyReady || !!pending || voiceActive}
                              onClick={() => void deliver(turn)}
                            >
                              <ArrowsClockwiseIcon size={14} />
                              Reintentar
                            </button>}
                            <button type="button" onClick={() => openWork(turn)}>
                              <ListBulletsIcon size={14} /> Ver actividad
                            </button>
                          </div>
                        </div>
                      ) : (created || response?.catalogDraft) && !modules.includes('inventory') ? (
                        <p className="console-bubble">Activa Inventario para consultar estos productos.</p>
                      ) : response?.purchase && !canViewPurchases ? (
                        <p className="console-bubble">Activa Inventario y Finanzas para consultar esta compra.</p>
                      ) : reportHidden ? (
                        <p className="console-bubble">
                          Activa Ventas y Finanzas para consultar este informe.
                        </p>
                      ) : (
                        response && (
                          <div
                            className={
                              'console-bubble console-result' +
                              (question ? ' console-bubble-question' : '')
                            }
                          >
                            {!!response.catalogDraft?.items.length ? (
                              <CatalogSummary items={response.catalogDraft.items} />
                            ) : (question || unsupported) && (
                              <span className="console-answer-type">
                                <ChatCircleTextIcon size={14} />
                                {question ? 'Aclaración' : 'Fuera de alcance'}
                              </span>
                            )}
                            {created ? (
                              <CatalogSummary items={created.map(row => row.item)} onOpenItem={index => {
                                const { task } = created[index]
                                onOpenResult(task.result, task.requestId)
                              }} />
                            ) : response.tasks?.length ? (
                              <ol className="console-task-results" aria-label="Resultados de las tareas">
                                {response.tasks.map(task => {
                                  const target = resultView(task.result, modules)
                                  return <li key={task.requestId}>
                                    <strong>{task.worker && task.worker !== task.agent ? 'Subagente de ' + task.worker : task.agent}</strong>
                                    {task.result.purchase
                                      ? canViewPurchases ? <PurchaseCard purchase={task.result.purchase} />
                                        : <p>Activa Inventario y Finanzas para consultar esta compra.</p>
                                      : <p>{task.result.message}</p>}
                                    {target && <button type="button" className="console-inline-action"
                                      onClick={() => onOpenResult(task.result, task.requestId)}>
                                      {destinationLabel(target)} <ArrowUpRightIcon size={14} />
                                    </button>}
                                  </li>
                                })}
                              </ol>
                            ) : response.purchase ? (
                              <PurchaseCard purchase={response.purchase} />
                            ) : response.salesReport ? (
                              <SalesReportCard
                                report={response.salesReport}
                                companyId={companyId}
                                companyName={companyName}
                                requestId={turn.id}
                              />
                            ) : (
                              <p id={!activeTask && turn.id === conversation.questionId ? questionId : undefined}>
                                {answer}
                              </p>
                            )}
                            {response.workReport && (!!response.tasks?.length || !!response.workReport.changes.length) && !response.purchase && <section className="console-work-report"
                              aria-label={response.tasks?.length ? 'Informe del pedido' : 'Cambios registrados'}>
                              <strong>{response.tasks?.length ? 'Informe del pedido' : 'Cambios registrados'}</strong>
                              {!!response.tasks?.length && <p>{response.workReport.count} {response.workReport.count === 1 ? 'tarea completada' : 'tareas completadas'}.</p>}
                              <ul>{response.workReport.changes.map(change =>
                                <li key={change.sku + change.field}>
                                  <span>{change.product} · {change.field}</span>
                                  <span><span className="sr-only">Antes </span>{formatChange(change.field, change.before)}
                                    {' → '}<strong><span className="sr-only">Después </span>{formatChange(change.field, change.after)}</strong>
                                  </span>
                                </li>
                              )}</ul>
                            </section>}
                            {!!response.protectedProducts?.length && <p>Productos protegidos: {response.protectedProducts.join(', ')}.</p>}
                            {!!response.priceAnalysis?.rows.length && !singleProduct && (
                              <PriceTable report={response.priceAnalysis} />
                            )}
                            {!!response.warehouses?.length && <WarehouseTable warehouses={response.warehouses} />}
                            {actions.length > 0 && (
                              <div className="console-reply-actions" role="group" aria-label="Respuestas sugeridas">
                                {actions.map((action, index) => (
                                  <button
                                    key={index}
                                    type="button"
                                    disabled={disabled || !historyReady || !!pending || voiceActive}
                                    onClick={() => sendMessage(action.text, turn)}
                                  >
                                    {action.label}
                                  </button>
                                ))}
                              </div>
                            )}
                            <div className="console-response-tools">
                              {unsupported && (
                                <button type="button" onClick={onShowModules}>
                                  <ArrowUpRightIcon size={14} />
                                  Ver módulos disponibles
                                </button>
                              )}
                              {destination &&
                                !(
                                  destination.page === 'sales' && destination.filter === 'receipt'
                                ) && (
                                  <button
                                    type="button"
                                    onClick={() => onOpenResult(response, turn.id)}
                                  >
                                    <ArrowUpRightIcon size={14} />
                                    {destinationLabel(destination)}
                                  </button>
                                )}
                              {canViewReceipts && response.sale && (
                                <button
                                  type="button"
                                  aria-label={
                                    turn.id === lastReceipt
                                      ? 'Ver comprobante'
                                      : 'Ver comprobante ' + response.sale.number
                                  }
                                  onClick={() => setReceiptId(response.sale!.id)}
                                >
                                  <ReceiptIcon size={14} />
                                  Ver comprobante
                                </button>
                              )}
                              {(!question && !unsupported || !!response.activityTrace?.length) && (
                                <button
                                  type="button"
                                  onClick={() => openWork(turn)}
                                  aria-label={
                                    turn === turns.at(-1)
                                      ? 'Ver actividad'
                                      : 'Ver actividad de ' + turn.text
                                  }
                                >
                                  <ListBulletsIcon size={14} />
                                  Ver actividad
                                </button>
                              )}
                              {'speechSynthesis' in window && (
                                <button
                                  type="button"
                                  className="console-listen"
                                  title="Escuchar"
                                  aria-label={question ? 'Escuchar pregunta' : 'Escuchar respuesta'}
                                  onClick={() => read(answer || '')}
                                >
                                  <SpeakerHighIcon size={14} />
                                </button>
                              )}
                            </div>
                          </div>
                        )
                      )}
                    </div>
                  </article>
                </div>
              )
            })}
          </div>
        )}
      </div>
      <footer className="console-dock">
        {historyReady && conversation.pendingTasks && (
          <TaskQueue tasks={conversation.pendingTasks} questionId={questionId}
            latestQuestion={!!questionTurn && latestTurn === questionTurn}
            hasCancelAction={!!questionTurn?.result?.actions?.some(action => /^cancelar$/i.test(action.text))}
            disabled={disabled || !!pending || voiceActive} onAction={actOnTask} />
        )}
        {!!turns.length && !disabled && (!!examples.length || replying) && (
          <div className="console-options">
            {!!examples.length && <button
              type="button"
              aria-expanded={showExamples}
              disabled={!!pending || voiceActive}
              onClick={() => setShowExamples((v) => !v)}
            >
              <ChatCircleTextIcon size={14} />
              Ejemplos
            </button>}
            {replying && (
              <button type="button" disabled={!!pending || voiceActive || !historyReady}
                title={activeTask ? 'Pausar la tarea y escribir otra instrucción' : undefined}
                onClick={() => startInstruction('')}>
                Nueva instrucción <ArrowRightIcon size={12} />
              </button>
            )}
          </div>
        )}
        {showExamples && suggestions()}
        {(voiceStatus || voice.error) && (
          <p
            className={'console-feedback' + (voice.error ? ' console-feedback-error' : '')}
            role={voice.error ? 'alert' : 'status'}
          >
            {voice.error || voiceStatus}
          </p>
        )}
        <form className="console-form" onSubmit={(event) => {
          event.preventDefault()
          sendMessage(instruction)
        }}>
          <textarea
            ref={inputRef}
            rows={2}
            aria-label="Instrucción para Core"
            aria-describedby={replying ? questionId : undefined}
            maxLength={500}
            value={instruction}
            disabled={disabled || !historyReady || !!pending}
            placeholder={
              disabled
                ? 'Consola inactiva'
                : voiceActive
                  ? 'Dictado en curso…'
                  : replying ? 'Escribe tu respuesta…' : 'Escribe un mensaje a Orvia…'
            }
            onChange={(e) => setInstruction(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                e.currentTarget.form?.requestSubmit()
              }
            }}
          />
          <div className="console-composer-tools">
            {demoId ? <small className="console-demo-note">Demo temporal · Usa solo datos ficticios</small> : <button
              type="button"
              className={'console-mic' + (voiceActive ? ' console-mic-on' : '')}
              disabled={disabled || !!pending}
              aria-pressed={voiceActive}
              title={micAction}
              aria-label={micAction}
              onClick={() => void voice.toggle()}
            >
              {voiceActive ? <StopIcon size={15} weight="fill" /> : <MicrophoneIcon size={17} />}
              <span>{voiceActive ? micAction : 'Dictar'}</span>
            </button>}
            <Button
              className="console-send"
              type="submit"
              title={replying ? 'Enviar respuesta' : 'Ejecutar instrucción'}
              aria-label={replying ? 'Enviar respuesta' : 'Ejecutar instrucción'}
              disabled={disabled || !historyReady || !!pending || voiceActive || !instruction.trim()}
            >
              {pending ? (
                <CircleNotchIcon size={16} className="console-spinner" />
              ) : (
                <ArrowUpIcon size={17} weight="bold" />
              )}
            </Button>
          </div>
        </form>
        <div className="console-dock-note">
          {demoId ? (ai.enabled ? 'Las consultas con IA se procesan en OpenRouter.' : 'Presiona Enter para enviar.')
            : ai.enabled ? 'El dictado con IA usa OpenRouter.' : 'Presiona Enter para enviar.'}
        </div>
      </footer>
      {receiptId && canViewReceipts && (
        <Receipt saleId={receiptId} companyId={companyId} onClose={() => setReceiptId('')} />
      )}
    </section>
  )
}

export function Console(props: ConsoleProps) {
  return <WorkspaceConsole key={JSON.stringify([props.userId, props.companyId])} {...props} />
}
