import type { ChatCommand, CommandResult, WorkEvent } from './types'

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, {
      credentials: 'same-origin',
      ...init,
      headers: { ...(init?.body ? { 'Content-Type': 'application/json' } : {}), ...init?.headers },
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new Error('Se perdió la conexión con ORVIA. Vuelve a intentarlo.')
  }
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(
      typeof payload?.detail === 'string'
        ? payload.detail
        : 'No se pudo completar la operación. Revisa los datos e inténtalo otra vez.',
    )
  }
  if (payload === null) throw new Error('El servidor devolvió una respuesta incompleta.')
  return payload as T
}

type CommandFrame =
  | ({ type: 'progress' } & WorkEvent)
  | { type: 'result'; result: CommandResult }
  | { type: 'error'; message: string; status: number }

export class CommandError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

export async function streamCommand(
  companyId: string,
  command: ChatCommand,
  onProgress: (event: WorkEvent) => void,
  signal: AbortSignal,
): Promise<CommandResult> {
  const interrupted =
    'Se interrumpió la conexión. Reintenta la misma instrucción para recuperar su resultado.'
  let response: Response
  try {
    response = await fetch('/api/companies/' + encodeURIComponent(companyId) + '/commands', {
      method: 'POST',
      credentials: 'same-origin',
      signal,
      headers: { 'Content-Type': 'application/json', Accept: 'application/x-ndjson' },
      body: JSON.stringify(command),
    })
  } catch {
    throw new Error(interrupted)
  }
  if (!response.headers.get('content-type')?.includes('application/x-ndjson')) {
    const result = await response.json().catch(() => null)
    if (!response.ok) throw new CommandError(result?.detail || 'La operación no se pudo completar.', response.status)
    if (typeof result?.message === 'string' && Array.isArray(result.steps)) return result
    throw new Error(interrupted)
  }
  const reader = response.body?.getReader()
  if (!reader) throw new Error(interrupted)
  const decoder = new TextDecoder()
  let pending = ''
  try {
    while (true) {
      const { value, done } = await reader.read().catch(() => {
        throw new Error(interrupted)
      })
      pending += decoder.decode(value, { stream: !done })
      const lines = pending.split('\n')
      pending = done ? '' : lines.pop()!
      for (const line of lines) {
        if (!line.trim()) continue
        let frame: CommandFrame
        try {
          frame = JSON.parse(line)
        } catch {
          throw new Error(interrupted)
        }
        if (frame.type === 'error') throw new CommandError(frame.message, frame.status)
        if (frame.type === 'result') return frame.result
        if (frame.type === 'progress') onProgress({ agent: frame.agent, label: frame.label, task: frame.task })
      }
      if (done) throw new Error(interrupted)
    }
  } finally {
    reader.releaseLock()
  }
}
