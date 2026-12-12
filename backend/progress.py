"""Entrega de avances del comando y de su respuesta final en formato NDJSON."""

import json
import logging
from threading import Event
from typing import Callable, Protocol

import anyio
from anyio.from_thread import BlockingPortal
from fastapi import HTTPException, Request, Response
from starlette.types import Receive, Scope, Send


NDJSON = 'application/x-ndjson'
class Report(Protocol):
    def __call__(self, agent: str, label: str, task: dict | None = None) -> None: ...
logger = logging.getLogger(__name__)


def silent(_agent: str, _label: str, task: dict | None = None) -> None:
    pass


def requested(request: Request) -> bool:
    weights = {}
    for item in request.headers.get('accept', '').lower().split(','):
        media, *params = (part.strip() for part in item.split(';'))
        try:
            weights[media] = float(next((p[2:] for p in params if p.startswith('q=')), '1'))
        except ValueError:
            continue
    weight = weights.get(NDJSON, 0)
    return weight > 0 and weight >= weights.get('application/json', 0)


def line(frame: dict) -> bytes:
    return (json.dumps(frame, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')


def error_frame(status: int, message: str) -> dict:
    return {'type': 'error', 'status': status, 'message': message}


class Disconnected(Exception):
    """El cliente dejó de recibir antes de terminar el comando."""


def continue_offline(report: Report) -> Report:
    """El transporte es opcional para un pedido coordinado ya recibido."""
    closed = Event()
    def deliver(agent, label, task=None):
        if not closed.is_set():
            try:
                report(agent, label, task) if task else report(agent, label)
            except Disconnected:
                closed.set()
    return deliver


class CommandStream(Response):
    media_type = NDJSON

    def __init__(self, run_command: Callable[[Report], dict]):
        super().__init__(headers={'Cache-Control': 'no-store', 'Vary': 'Accept', 'X-Accel-Buffering': 'no'})
        del self.headers['content-length']
        self.run_command = run_command

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        disconnected = Event()
        send_lock = anyio.Lock()
        await send({'type': 'http.response.start', 'status': 200, 'headers': self.raw_headers})

        async def observe_disconnect():
            while True:
                if (await receive())['type'] == 'http.disconnect':
                    disconnected.set()
                    return

        async def transmit(frame: dict, terminal: bool):
            if disconnected.is_set():
                raise Disconnected()
            try:
                async with send_lock:
                    await send({'type': 'http.response.body', 'body': line(frame), 'more_body': not terminal})
            except OSError:
                disconnected.set()
                raise Disconnected() from None

        # El portal transmite directamente desde el hilo del comando o desde un nodo de LangGraph.
        # Cada envío respeta la contrapresión del transporte, sin cola intermedia.
        async with BlockingPortal() as portal, anyio.create_task_group() as tasks:
            def run():
                def report(agent: str, label: str, task=None):
                    frame = {'type': 'progress', 'agent': agent, 'label': label}
                    if task:
                        frame['task'] = task
                    portal.call(transmit, frame, False)

                try:
                    result = self.run_command(report)
                except Disconnected:
                    return
                except HTTPException as exc:
                    final = error_frame(exc.status_code, str(exc.detail))
                except Exception:
                    logger.exception('Error al ejecutar el comando de ORVIA')
                    final = error_frame(500, 'No se pudo completar la operación.')
                else:
                    # run_command sale del contexto de la transacción antes de retornar.
                    final = {'type': 'result', 'result': result}
                try:
                    portal.call(transmit, final, True)
                except Disconnected:
                    pass

            tasks.start_soon(observe_disconnect)
            try:
                # La petición espera al trabajador, incluso si el cliente se desconecta.
                await anyio.to_thread.run_sync(run, abandon_on_cancel=False)
            finally:
                disconnected.set()
                tasks.cancel_scope.cancel()
