from unittest.mock import Mock
import json

import pytest
from fastapi.testclient import TestClient

from backend import ai
from backend.agents import Intent
from backend.main import create_app


MARKET = '/api/companies/mercado-andino'
COFFEE = '/api/companies/cafe-altura'
META = {'model': 'test-model', 'provider': 'openrouter'}


@pytest.fixture
def panel(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'unit-test')
    with TestClient(create_app(f'sqlite:///{tmp_path.as_posix()}/demo.db')) as client:
        assert client.get('/api/session').json()['ai']['enabled']
        yield client


def test_free_sale_retries_without_another_interpretation(panel, monkeypatch):
    interpret = Mock(return_value=(Intent('sale', 'beb-001', 5), '', META))
    monkeypatch.setattr(ai, 'interpret', interpret)
    form = {'text': 'Por favor anota lo que pagó el cliente.', 'requestId': 'one'}
    first = panel.post(MARKET + '/commands', json=form).json()
    assert first['sale']['total'] == 42.5
    assert first['interpreter']['source'] == 'openrouter'
    assert panel.post(MARKET + '/commands', json=form).json() == first
    assert panel.post(MARKET + '/commands', json={**form, 'text': 'Otro mensaje'}).status_code == 409
    assert interpret.call_count == 1
    catalog = interpret.call_args.args[1]
    assert all(set(p) == {'sku', 'name'} for p in catalog)
    assert 'Café americano' not in {p['name'] for p in catalog}


def test_no_write_until_clarification_and_viewer_authorization(panel, monkeypatch):
    interpret = Mock(side_effect=[(None, '¿Cuántas unidades?', META),
                                (Intent('sale', 'beb-001', 4), '', META),
                                (Intent('sale', 'caf-001', 1), '', META)])
    monkeypatch.setattr(ai, 'interpret', interpret)
    before = panel.get(MARKET + '/dashboard').json()
    first = panel.post(MARKET + '/commands', json={'text': 'Una venta de Coca-Cola', 'requestId': 'ask'}).json()
    assert panel.get(MARKET + '/dashboard').json() == before
    reply = {'text': 'Fueron cuatro.', 'clarification': first['clarification'], 'requestId': 'reply'}
    assert panel.post(MARKET + '/commands', json=reply).json()['sale']['quantity'] == 4
    assert interpret.call_args.args[-1] == first['clarification']
    assert panel.post(COFFEE + '/commands', json={'text': 'Me pagaron un café', 'requestId': 'viewer'}).status_code == 403
    assert 'sale' not in interpret.call_args.args[2]


def test_quote_uses_database_price_and_leaves_stock_untouched(panel, monkeypatch):
    monkeypatch.setattr(ai, 'interpret', Mock(return_value=(Intent('quote', 'beb-001', 3), '', META)))
    before = panel.get(MARKET + '/dashboard').json()
    result = panel.post(MARKET + '/commands', json={'text': '¿A cuánto me salen tres cocas?', 'requestId': 'quote'}).json()
    assert result['quote']['total'] == 25.5
    assert 'sale' not in result
    after = panel.get(MARKET + '/dashboard').json()
    assert after['sales'] == before['sales'] and after['products'] == before['products']


def test_transcription_rejects_invalid_input_before_provider(panel):
    path = MARKET + '/transcriptions'
    assert panel.post(path, content=b'html', headers={'Content-Type': 'text/html'}).status_code == 415
    assert panel.post(path, content=b'', headers={'Content-Type': 'audio/webm'}).status_code == 422
    assert panel.post(path, content=b'x' * (2*1024*1024+1), headers={'Content-Type':'audio/ogg'}).status_code == 413
    assert panel.post('/api/companies/otra/transcriptions', content=b'audio').status_code == 404


def test_luna_delegates_before_committing_and_reuses_the_receipt(panel, monkeypatch):
    from backend.tests.test_ai import answer
    monkeypatch.setenv('OPENROUTER_MODEL', ai.DEFAULT_MODEL)
    monkeypatch.setenv('OPENROUTER_SPECIALIST_MODEL', ai.DEFAULT_MODEL)
    calls = []
    def complete(model, key, message, system, response_type):
        data = json.loads(message)
        calls.append(response_type)
        assert model == ai.DEFAULT_MODEL
        if response_type is ai.Delegation:
            assert 'catalogo' not in data and 'sale' in data['equipos']['Comercial']
            reply = ai.Delegation(agent='Comercial')
        else:
            assert 'Eres el agente Comercial' in system
            assert 'in' not in data['permitidas'] and 'sale' in data['permitidas']
            reply = ai.Decision.model_validate(answer('sale', sku='BEB-001', quantity=2))
        return reply, {'servedBy':'Azure', 'cost':0.0001}, model
    monkeypatch.setattr(ai, 'structured_completion', complete)
    command = {'text':'La clienta me pagó por dos Coca-Colas, anótamelo', 'requestId':'luna-1'}
    first = panel.post(MARKET + '/commands', json=command).json()
    assert first['sale']['total'] == 17 and first['interpreter']['agent'] == 'Comercial'
    assert first['interpreter']['servedBy'] == 'Azure' and first['interpreter']['fallback']
    assert first['interpreter']['cost'] == 0.0002
    assert panel.post(MARKET + '/commands', json=command).json() == first
    assert calls == [ai.Delegation, ai.Decision]


def test_coordinator_recovers_a_read_request_sent_to_the_wrong_team(panel, monkeypatch):
    from backend.tests.test_ai import answer
    monkeypatch.setenv('OPENROUTER_SPECIALIST_MODEL', ai.DEFAULT_MODEL)
    def complete(model, key, message, system, response_type):
        if response_type is ai.Delegation:
            return ai.Delegation(agent='Comercial'), {}, model
        tools = json.loads(message)['permitidas']
        if 'low_stock' in tools:
            reply = answer('low_stock')
        else:
            reply = answer('unsupported', question='No tengo acceso a tus existencias.')
        return ai.Decision.model_validate(reply), {}, model
    monkeypatch.setattr(ai, 'structured_completion', complete)
    result = panel.post(MARKET + '/commands', json={
        'text': 'ando haciendo pedido, en que andamos cortos?', 'requestId': 'pedido'}).json()
    assert result.get('view') == {'page': 'inventory', 'filter': 'reorder'}, result
    assert 'Aceite Fino' in result['message']
