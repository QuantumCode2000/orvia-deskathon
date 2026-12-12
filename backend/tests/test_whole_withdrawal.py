import pytest

from backend import ai
from backend.agents import Intent
from backend.tests.test_core import COFFEE, MARKET, client


def send(client, text, rid, **context):
    return client.post(MARKET + '/commands', json={'text': text, 'requestId': rid, **context})


def dashboard(client):
    return client.get(MARKET + '/dashboard').json()


@pytest.mark.parametrize('text', [
    'quita todas las coca colas del inventario',
    'todas las Coca-Colas el inventario debe quedar en 0 cocacolas',
    'Deja en cero el stock de Coca-Cola',
])
def test_withdraw_actual_stock_once(client, text):
    before = dashboard(client)
    product = next(p for p in before['products'] if p['sku'] == 'BEB-001')
    result = send(client, text, 'retirar').json()
    assert result.get('product', {}).get('stock') == 0, result
    assert str(product['stock']) in result['message'] and result['view']['productId'] == product['id']
    assert send(client, text, 'retirar').json() == result
    after = dashboard(client)
    assert after['sales'] == before['sales']
    assert [p for p in after['products'] if p['id'] != product['id']] == [p for p in before['products'] if p['id'] != product['id']]
    assert len(after['activity']) == len(before['activity']) + 1
    already = send(client, text, 'otra').json()
    assert 'ya' in already['message'].lower() and already['product']['stock'] == 0


@pytest.mark.parametrize('text', ['todas', 'tofas', 'todas maldita dea'])
def test_old_pending_withdrawal_is_not_a_catalog_request(client, text):
    pending = {'original': 'todas las Coca-Colas el inventario debe quedar en 0 cocacolas\nAclaración del usuario: tofas',
               'question': 'Por favor, especifica la cantidad de Coca-Cola que deseas retirar del inventario.'}
    result = send(client, text, 'responder', clarification=pending).json()
    assert result.get('product', {}).get('stock') == 0, result


def test_viewer_and_filtered_request_cannot_empty_inventory(client):
    denied = client.post(COFFEE + '/commands', json={'text':'Quita todos los cafés del inventario', 'requestId':'rol'})
    assert denied.status_code == 403
    before = dashboard(client)
    for i, (text, reason) in enumerate([('Quita todas las Coca-Colas menos dos', 'conservar'),
                              ('Quita todas las Coca-Colas vencidas', 'lote'),
                              ('Quita todo el inventario', 'un producto por vez'),
                              ('Quita todas las Coca-Colas y vende dos', 'por separado')]):
        result = send(client, text, str(i)).json()
        assert reason in result['message']
        assert dashboard(client)['products'] == before['products']


def test_specific_limitation_reaches_the_chat(client, monkeypatch):
    explanation = 'Puedo consultar las existencias. Para separar las vencidas necesito fechas por lote y el inventario no las registra.'
    monkeypatch.setenv('OPENROUTER_API_KEY', 'local-test')
    monkeypatch.setattr(ai, 'interpret', lambda *_: (None, explanation, {'outcome':'unsupported'}))
    result = send(client, 'Avísame cuáles de mis bebidas vencen mañana', 'filtro').json()
    assert explanation in result['message'] and result['actions']


def test_named_warehouse_and_requested_selection(client, monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'local-test')
    intents = {'Nuevo': Intent('warehouse_create', args={'name':'Norte'}),
               'Traslado': Intent('transfer', args={'sku':'BEB-001', 'source':'Principal', 'destination':'Norte', 'quantity':7})}
    monkeypatch.setattr(ai, 'interpret', lambda text, *_: (intents[text], '', {}))
    for label in intents:
        send(client, label, label).raise_for_status()
    choice = send(client, 'quita todos los productos del almacén Norte', 'elegir').json()
    assert choice.get('clarification') and choice['actions']
    result = send(client, 'Coca-Cola', 'elegido', clarification=choice['clarification']).json()
    assert result['product']['stock'] == 117 and 'Retiré 7 unidades' in result['message']
    assert 'Norte' in result['message']
    fresh = send(client, 'Quita todas las Coca-Colas', 'resto').json()
    assert fresh['product']['stock'] == 0 and 'Retiré 117 unidades' in fresh['message']


def test_reject_mismatched_restatement_and_preserve_read_query(client):
    before = dashboard(client)
    result = send(client, 'todas las Coca-Colas el inventario debe quedar en 0 aceites', 'duda').json()
    assert 'no identifican el mismo producto' in result['message']
    old = {'original':'quiero ver todos los productos del inventario', 'question':'¿Qué productos quieres ver?'}
    assert send(client, 'todos', 'lista', clarification=old).json()['interpreter']['operation'] == 'catalog'
    assert dashboard(client)['products'] == before['products']


def test_paraphrase_reads_balance_and_confirmation_rechecks_it(client, monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'local-test')
    fields = dict.fromkeys(ai.ToolFields.model_fields)
    decision = ai.Decision(kind='out_all', sku=None, quantity=None, price=None, newProduct=None,
                           question=None, toolInput={**fields, 'name':'Coca-Cola'})
    monkeypatch.setattr(ai, 'completion', lambda *_: (decision, {}, 'test'))
    first = send(client, 'Dale salida al saldo íntegro de Coca-Cola', 'propuesta').json()
    assert '124' in first['message'] and first['clarification']
    send(client, 'Ingresa 2 Coca-Colas', 'entrada').raise_for_status()
    newer = send(client, 'sí', 'confirmacion1', clarification=first['clarification']).json()
    assert 'saldo cambió' in newer['message'] and '126' in newer['message']
    result = send(client, 'todas', 'confirmacion2', clarification=newer['clarification']).json()
    assert result['product']['stock'] == 0 and 'Retiré 126' in result['message']
    send(client, 'Ingresa 2 Coca-Colas', 'entrada2').raise_for_status()
    send(client, 'sí', 'otra-confirmacion', clarification=newer['clarification']).raise_for_status()
    assert next(p['stock'] for p in dashboard(client)['products'] if p['sku'] == 'BEB-001') == 2
