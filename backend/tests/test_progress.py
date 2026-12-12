"""Pruebas del progreso en vivo, entrega del resultado y reversión de operaciones."""

import json
from threading import Event
from unittest.mock import Mock

import anyio
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend import ai
from backend.agents import financiero
from backend.main import create_app
from backend.models import CommandResult


MARKET = '/api/companies/mercado-andino'
PATH = MARKET + '/commands'
HEADERS = {'Accept': 'application/x-ndjson'}
SALE = {'text': 'Vende cinco Coca-Colas', 'requestId': 'venta'}


@pytest.fixture
def panel(tmp_path):
    with TestClient(create_app(f'sqlite:///{tmp_path.as_posix()}/orvia.db')) as client:
        client.get('/api/session')
        yield client


def frames(response):
    assert response.headers['content-type'] == 'application/x-ndjson'
    result = [json.loads(row) for row in response.iter_lines()]
    assert all(row['type'] == 'progress' for row in result[:-1])
    assert result[-1]['type'] in {'result', 'error'}
    return result


def test_sale_replay_and_json_compatibility(panel):
    rows = frames(panel.post(PATH, headers=HEADERS, json=SALE))
    assert [r['agent'] for r in rows[:-1]] == [
        'Coordinador', 'Coordinador', 'Comercial', 'Inventario', 'Financiero', 'Coordinador',
    ]
    assert not any('OpenRouter' in r['label'] for r in rows[:-1])
    replay = frames(panel.post(PATH, headers=HEADERS, json=SALE))
    assert all(r['agent'] == 'Coordinador' for r in replay[:-1])
    assert len(replay) == 3 and 'Recuperando' in replay[1]['label']
    assert replay[-1] == rows[-1]
    default = panel.post(PATH, json=SALE)
    assert default.headers['content-type'] == 'application/json'
    assert rows[-1]['result'] == default.json()


def test_preflight_and_authorization_errors(panel):
    invalid = panel.post(PATH, headers=HEADERS, json={'text': 'sin identificador'})
    assert invalid.status_code == 422 and frames(invalid)[0]['status'] == 422
    viewer = frames(panel.post('/api/companies/cafe-altura/commands', headers=HEADERS, json=SALE))
    assert viewer[-1]['status'] == 403 and [r['agent'] for r in viewer[:-1]] == ['Coordinador']
    panel.cookies.clear()
    unauth = panel.post(PATH, headers=HEADERS, json=SALE)
    assert unauth.status_code == 401 and len(frames(unauth)) == 1 and frames(unauth)[0]['status'] == 401


def test_stock_failure_and_late_rollback(panel, monkeypatch):
    before = panel.get(MARKET + '/dashboard').json()
    stock = frames(panel.post(PATH, headers=HEADERS, json={**SALE, 'text': 'Vende 10000 Coca-Colas'}))
    assert stock[-1]['status'] == 409 and stock[-2]['agent'] == 'Comercial'
    monkeypatch.setattr(financiero, 'settle_sale', Mock(side_effect=RuntimeError('detalle interno')))
    late = frames(panel.post(PATH, headers=HEADERS, json=SALE))
    assert late[-2]['agent'] == 'Financiero'
    assert late[-1] == {'type': 'error', 'status': 500, 'message': 'No se pudo completar la operación.'}
    assert panel.get(MARKET + '/dashboard').json() == before
    with Session(panel.app.state.engine) as db:
        assert db.get(CommandResult, ('mercado-andino', 'alex-rivera', SALE['requestId'])) is None


def test_external_interpreter_error_does_not_enter_graph(panel, monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'solo-prueba')
    monkeypatch.setattr(ai, 'interpret', Mock(side_effect=HTTPException(503, 'Proveedor no disponible.')))
    before = panel.get(MARKET + '/dashboard').json()
    rows = frames(panel.post(PATH, headers=HEADERS, json={'text': 'Necesito ayuda con mi operación',
                                                         'requestId': 'proveedor'}))
    assert rows[-1] == {'type': 'error', 'status': 503, 'message': 'Proveedor no disponible.'}
    assert 'OpenRouter' in rows[-2]['label'] and all(r['agent'] == 'Coordinador' for r in rows[:-1])
    assert panel.get(MARKET + '/dashboard').json() == before


async def asgi_request(panel, data, send, after_body):
    request_body = json.dumps(data).encode('utf-8')
    scope = {
        'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.4'}, 'http_version': '1.1',
        'method': 'POST', 'scheme': 'http', 'path': PATH, 'raw_path': PATH.encode(), 'query_string': b'',
        'server': ('testserver', 80), 'client': ('local', 80), 'root_path': '',
        'headers': [(b'content-type', b'application/json'), (b'accept', b'application/x-ndjson'),
                    (b'cookie', ('orvia_session=' + panel.cookies['orvia_session']).encode())],
    }
    received = False
    async def receive():
        nonlocal received
        if not received:
            received = True
            return {'type': 'http.request', 'body': request_body}
        return await after_body()
    await panel.app(scope, receive, send)


def test_live_interpretation_wait_and_committed_final_response(panel, monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'solo-prueba')
    allow_provider, entered = Event(), Event()
    def interpret(*_):
        entered.set()
        if not allow_provider.wait(4):
            raise RuntimeError('El proveedor no recibió la señal de prueba')
        return None, '¿Cuántas unidades?', {'provider': 'openrouter', 'model': 'de-prueba'}
    monkeypatch.setattr(ai, 'interpret', interpret)
    data = {'text': 'El cliente llevó unas bebidas', 'requestId': 'aclarar'}
    rows = []
    async def run():
        emitted = anyio.Event()
        async def send(message):
            if message['type'] != 'http.response.body':
                return
            row = json.loads(message['body'])
            rows.append(row)
            if 'OpenRouter' in row.get('label', ''):
                emitted.set()
            if row['type'] == 'result':
                # Comprobación con una conexión independiente en el instante del envío.
                with Session(panel.app.state.engine) as db:
                    saved = db.get(CommandResult, ('mercado-andino', 'alex-rivera', data['requestId']))
                    assert saved is not None and saved.response == row['result']
                assert message['more_body'] is False
        with anyio.fail_after(8):
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(asgi_request, panel, data, send, anyio.sleep_forever)
                try:
                    await emitted.wait()
                    assert await anyio.to_thread.run_sync(entered.wait, 3)
                    assert not any(r['type'] == 'result' for r in rows)
                finally:
                    allow_provider.set()
    anyio.run(run)
    assert rows[-1]['result']['clarification']['question'] == '¿Cuántas unidades?'
    assert all(r['agent'] == 'Coordinador' for r in rows[:-1])
    retry = frames(panel.post(PATH, headers=HEADERS, json=data))
    assert retry[-1] == rows[-1] and not any('OpenRouter' in r['label'] for r in retry[:-1])


def test_disconnect_joins_worker_and_rolls_back(panel):
    before = panel.get(MARKET + '/dashboard').json()
    rows = []
    async def run():
        interrupt, delivered = anyio.Event(), anyio.Event()
        async def send(message):
            if message['type'] != 'http.response.body':
                return
            row = json.loads(message['body'])
            rows.append(row)
            if row.get('agent') == 'Comercial':
                interrupt.set()
                await delivered.wait()
        async def after_body():
            await interrupt.wait()
            delivered.set()
            return {'type': 'http.disconnect'}
        with anyio.fail_after(8):
            await asgi_request(panel, SALE, send, after_body)
    anyio.run(run)
    assert rows[-1]['agent'] == 'Comercial' and all(r['type'] == 'progress' for r in rows)
    assert panel.get(MARKET + '/dashboard').json() == before
    assert frames(panel.post(PATH, headers=HEADERS, json=SALE))[-1]['type'] == 'result'
