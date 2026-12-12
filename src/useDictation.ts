import { useEffect, useRef, useState } from 'react'
import { api } from './api'

type RecognitionSession = {
  lang: string
  interimResults: boolean
  continuous: boolean
  start: () => void
  stop: () => void
  abort: () => void
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
}

type DictationRun = { cleanup?: () => void; stop?: () => void }
type Phase = 'idle' | 'starting' | 'listening' | 'recording' | 'transcribing'
const maxBytes = 2_000_000
const mimeTypes = [
  'audio/webm;codecs=opus',
  'audio/mp4',
  'audio/ogg;codecs=opus',
  'audio/webm',
  'audio/ogg',
]
const permissionHint = 'Habilita el permiso del micrófono para usar el dictado.'

function stopTracks(stream: MediaStream) {
  stream.getTracks().forEach((track) => track.stop())
}

function recordingError(error: unknown) {
  if (error instanceof DOMException) {
    if (error.name === 'NotAllowedError' || error.name === 'SecurityError') return permissionHint
    if (error.name === 'NotFoundError' || error.name === 'NotReadableError') {
      return 'El micrófono no está disponible. Revisa la entrada de audio.'
    }
    return 'No se pudo grabar la voz. Revisa el micrófono o escribe tu instrucción.'
  }
  return error instanceof Error
    ? error.message
    : 'No se pudo transcribir el audio. Intenta de nuevo.'
}

export function useDictation(
  companyId: string,
  aiEnabled: boolean,
  onText: (text: string) => void,
) {
  const active = useRef<DictationRun | null>(null)
  const [phase, setPhase] = useState<Phase>('idle')
  const [hint, setHint] = useState('')
  const [error, setError] = useState('')

  useEffect(
    () => () => {
      const run = active.current
      active.current = null
      run?.cleanup?.()
    },
    [companyId],
  )

  function cancel() {
    const run = active.current
    active.current = null
    run?.cleanup?.()
    setPhase('idle')
    setHint('')
    setError('')
  }

  function finish(run: DictationRun, text: string, problem = '') {
    if (active.current !== run) return
    cancel()
    if (problem) {
      setError(problem)
      return
    }
    if (!text.trim()) {
      setError('El dictado terminó sin texto. Intenta de nuevo o escribe tu instrucción.')
      return
    }
    onText(text.trim())
    setHint('Dictado listo. Revisa el texto antes de enviarlo.')
  }

  function recognize(run: DictationRun) {
    const browser = window as Window & {
      SpeechRecognition?: new () => RecognitionSession
      webkitSpeechRecognition?: new () => RecognitionSession
    }
    const Recognizer = browser.SpeechRecognition ?? browser.webkitSpeechRecognition
    if (!Recognizer) {
      finish(
        run,
        '',
        'El dictado no está disponible en este navegador. Puedes escribir tu instrucción.',
      )
      return
    }
    const recognition = new Recognizer()
    recognition.lang = 'es-BO'
    recognition.continuous = false
    recognition.interimResults = false
    let transcript = ''
    recognition.onresult = (event) => {
      transcript = Array.from(event.results, (row) => row[0]?.transcript ?? '').join(' ')
    }
    recognition.onerror = ({ error: cause }) => {
      const messages: Record<string, string> = {
        'not-allowed': permissionHint,
        'service-not-allowed': 'El navegador bloqueó el servicio de dictado. Revisa sus permisos.',
        'no-speech': 'No se detectó voz. Activa el micrófono e inténtalo de nuevo.',
        'audio-capture': 'El micrófono no está disponible. Revisa la entrada de audio.',
        network:
          'Se perdió la conexión con el servicio de dictado. Puedes escribir la instrucción.',
      }
      finish(
        run,
        '',
        messages[cause] ??
          'No se pudo completar el dictado. Intenta otra vez o escribe tu instrucción.',
      )
    }
    recognition.onend = () => finish(run, transcript)
    run.cleanup = () => {
      recognition.onend = recognition.onerror = recognition.onresult = null
      recognition.abort()
    }
    run.stop = () => recognition.stop()
    setPhase('listening')
    recognition.start()
  }

  async function record(run: DictationRun, mimeType: string) {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    if (active.current !== run) {
      stopTracks(stream)
      return
    }
    run.cleanup = () => stopTracks(stream)
    const recorder = new MediaRecorder(stream, { mimeType, audioBitsPerSecond: 64_000 })
    const controller = new AbortController()
    const chunks: Blob[] = []
    let size = 0
    let timer: number | undefined
    function stop() {
      if (recorder.state !== 'inactive') recorder.stop()
    }
    run.cleanup = () => {
      window.clearTimeout(timer)
      recorder.onstop = recorder.onerror = recorder.ondataavailable = null
      stop()
      stopTracks(stream)
      controller.abort()
    }
    recorder.ondataavailable = ({ data }) => {
      if (active.current !== run) return
      size += data.size
      if (size > maxBytes) {
        finish(run, '', 'El audio supera 2 MB. Graba un mensaje más breve.')
        return
      }
      if (data.size) chunks.push(data)
    }
    recorder.onerror = () =>
      finish(run, '', 'No se pudo grabar el audio. Revisa el micrófono e inténtalo de nuevo.')
    recorder.onstop = async () => {
      if (active.current !== run) return
      window.clearTimeout(timer)
      stopTracks(stream)
      run.stop = undefined
      if (!size) {
        finish(run, '', 'La grabación está vacía. Intenta otra vez o escribe tu instrucción.')
        return
      }
      setPhase('transcribing')
      try {
        const contentType = mimeType.split(';')[0]
        const response = await api<{ text: string }>(
          `/api/companies/${encodeURIComponent(companyId)}/transcriptions`,
          {
            method: 'POST',
            headers: { 'Content-Type': contentType },
            body: new Blob(chunks, { type: contentType }),
            signal: controller.signal,
          },
        )
        finish(run, typeof response.text === 'string' ? response.text : '')
      } catch (error) {
        finish(run, '', recordingError(error))
      }
    }
    run.stop = stop
    recorder.start(250)
    timer = window.setTimeout(stop, 30_000)
    setPhase('recording')
  }

  async function toggle() {
    const current = active.current
    if (current) {
      if (current.stop) {
        try {
          current.stop()
        } catch (error) {
          finish(current, '', recordingError(error))
        }
      } else cancel()
      return
    }
    const run: DictationRun = {}
    active.current = run
    setError('')
    setHint('')
    setPhase('starting')
    try {
      const canRecord =
        aiEnabled && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== 'undefined'
      const mimeType =
        canRecord && mimeTypes.find((format) => MediaRecorder.isTypeSupported(format))
      if (mimeType) await record(run, mimeType)
      else recognize(run)
    } catch (error) {
      finish(run, '', recordingError(error))
    }
  }

  return { phase, hint, error, cancel, toggle }
}
