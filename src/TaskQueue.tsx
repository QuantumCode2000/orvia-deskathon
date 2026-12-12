import { PauseCircleIcon, PlayIcon, QuestionIcon, XIcon } from '@phosphor-icons/react'
import type { TaskCommand, TaskSummary } from './types'

export type TaskAction = Exclude<TaskCommand['taskAction'], 'answer'>

export function taskCommand(task: TaskSummary, taskAction: TaskCommand['taskAction']): TaskCommand {
  return { taskId: task.id, taskVersion: task.version, taskAction }
}

export function taskMessage(task: TaskSummary, action: TaskAction) {
  const labels = { pause: 'Pausar', cancel: 'Cancelar', resume: 'Retomar' }
  return (labels[action] + ' ' + task.title).slice(0, 500)
}

type QueueProps = {
  tasks: TaskSummary[]
  disabled: boolean
  questionId: string
  latestQuestion: boolean
  hasCancelAction: boolean
  onAction: (task: TaskSummary, action: TaskAction) => void
}

const missingFields: Record<string, string> = {
  name: 'Nombre', sku: 'Producto', stock: 'Unidades iniciales', price: 'Precio de venta',
  cost: 'Costo unitario', packCount: 'Cantidad', packSize: 'Unidades por envase',
  costCents: 'Costo de compra', costBasis: 'Tipo de costo', period: 'Período',
}

export function TaskQueue({ tasks, disabled, questionId, latestQuestion, hasCancelAction, onAction }: QueueProps) {
  const active = tasks.find(task => task.status === 'waiting')
  const paused = tasks.filter(task => task.status === 'paused')
  if (!active && !paused.length) return null
  function row(task: TaskSummary) {
    const waiting = task.status === 'waiting'
    const Icon = waiting ? QuestionIcon : PauseCircleIcon
    const missing = task.missing && missingFields[task.missing]
    const detail = task.summary || (!waiting || !latestQuestion ? task.question : undefined)
    return (
      <div key={task.id} className={'task-row' + (waiting ? ' task-waiting' : '')}>
        <Icon size={18} weight="duotone" />
        <div id={waiting ? questionId : undefined}>
          <strong>{task.title}</strong>
          {missing && <span className="task-field"> · {missing} {['stock', 'packSize'].includes(task.missing || '') ? 'pendientes' : 'pendiente'}</span>}
          {detail && detail !== task.title && <p>{detail}</p>}
          {waiting && task.question !== detail && task.question && (
            <p className={latestQuestion ? 'sr-only' : undefined}>{task.question}</p>
          )}
        </div>
        <div className="task-controls">
          {!waiting && (
            <button type="button" disabled={disabled} onClick={() => onAction(task, 'resume')}
              aria-label={'Retomar ' + task.title}>
              <PlayIcon size={12} weight="fill" /> Retomar
            </button>
          )}
          {(!waiting || !hasCancelAction || !latestQuestion) && <button type="button" disabled={disabled} onClick={() => onAction(task, 'cancel')}
            aria-label={'Cancelar ' + task.title} title={'Cancelar ' + task.title}>
            <XIcon size={14} /> {waiting && 'Cancelar'}
          </button>}
        </div>
      </div>
    )
  }
  return (
    <section className="task-queue" aria-label="Tareas pendientes">
      {active && row(active)}
      {paused.length > 0 && (
        <details key={active?.id ?? 'paused'} open={!active}>
          <summary>{paused.length === 1 ? '1 tarea en pausa' : paused.length + ' tareas en pausa'}</summary>
          {paused.map(row)}
        </details>
      )}
    </section>
  )
}
