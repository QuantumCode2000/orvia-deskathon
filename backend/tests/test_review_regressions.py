"""Regresiones de la revisión de los agentes. Cada prueba reproduce un fallo confirmado."""
import json
from decimal import Decimal

import anyio
import httpx
import pytest

from backend import ai
from backend.multitask import split_clauses
from backend.sale_preview import LINE
from backend.tests.test_ai import answer
from backend.tests.test_ai_commands import MARKET, panel  # noqa: F401  (IA habilitada con clave falsa)
from backend.tests.test_core import client  # noqa: F401  (sin IA)
from backend.tests.test_progress import asgi_request


TOOL = {'name': None, 'category': None, 'cost': None, 'minStock': None, 'source': None, 'destination': None}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*_args, **_kwargs):
        raise AssertionError('Las pruebas no deben llamar a OpenRouter')
    monkeypatch.setattr(httpx, 'post', blocked)


def send(api, text, key, **fields):
    return api.post(MARKET + '/commands', json={'text': text, 'requestId': key, **fields})


def model(monkeypatch, decisions, routes=None):
    """El modelo responde según el mensaje recibido. routes define la delegación del coordinador."""
    def complete(selected, _key, message, *, agent='Coordinador'):
        return ai.Decision.model_validate(decisions[json.loads(message)['mensaje']]), {}, selected
    monkeypatch.setattr(ai, 'completion', complete)
    if routes is None:
        monkeypatch.delenv('OPENROUTER_SPECIALIST_MODEL', raising=False)
        return
    monkeypatch.setenv('OPENROUTER_SPECIALIST_MODEL', ai.DEFAULT_MODEL)
    def delegate(selected, _key, message, _prompt, schema):
        assert schema is ai.Delegation
        return routes[json.loads(message)['mensaje']], {}, selected
    monkeypatch.setattr(ai, 'structured_completion', delegate)


def prices(api):
    return {p['sku']: p['price'] for p in api.get(MARKET + '/dashboard').json()['products']}


# Bs 1.500 son mil quinientos bolivianos. Una coma con tres cifras (1,500) es ambigua.
@pytest.mark.parametrize('text, values', [
    ('1.000 cocas', [Decimal(1000)]),
    ('con 1.500 bs', [Decimal(1500)]),
    ('1.000.000 unidades', [Decimal(1000000)]),
    ('Bs 1.234,50', [Decimal('1234.50')]),
    ('8.50', [Decimal('8.50')]),
    ('8,50', [Decimal('8.50')]),
    ('con 1,500 bs', []),
])
def test_amounts_read_points_as_thousands_and_skip_ambiguous_commas(text, values):
    assert ai.amounts(text, []) == values


def test_local_quote_reads_points_as_thousands(client):  # noqa: F811
    units = send(client, '¿Cuánto cuestan 1.000 Coca-Colas?', 'miles').json()
    assert (units['quote']['quantity'], units['quote']['total']) == (1000, 8500.0), units
    budget = send(client, 'con 1.500 bs me alcanza para 100 coca-colas?', 'presupuesto').json()
    assert (budget['quote']['budget'], budget['quote']['balance']) == (1500.0, 650.0), budget


def test_local_quote_does_not_guess_an_ambiguous_comma_amount(client):  # noqa: F811
    response = send(client, 'con 1,500 bs me alcanza para 100 coca-colas?', 'ambiguo').json()
    assert 'quote' not in response, response


def test_stock_question_with_hay_opens_the_product(client):  # noqa: F811
    result = send(client, '¿Hay stock de Coca-Cola?', 'stock').json()
    assert result.get('product', {}).get('sku') == 'BEB-001', result
    assert 'pendingTool' not in result


def test_quantity_question_with_tienes_reaches_the_interpreter(panel, monkeypatch):  # noqa: F811
    model(monkeypatch, {'¿Tienes 5 Coca-Colas?': answer('stock', sku='BEB-001')})
    result = send(panel, '¿Tienes 5 Coca-Colas?', 'cinco').json()
    assert result['message'].startswith('Hay 124 unidades de Coca-Cola'), result


def test_a_single_delegated_task_keeps_the_single_request_flow(panel, monkeypatch):  # noqa: F811
    find = 'me fijas si tenemos harina de amaranto'
    sell = 'la señora ya me pagó por cinco coca colas, apúntalo'
    def single(agent, text):
        return ai.Delegation(agent=agent, tasks=[ai.Assignment(agent=agent, text=text)])
    model(monkeypatch, {find: answer('lookup', toolInput={**TOOL, 'name': 'harina de amaranto'}),
                        sell: answer('sale', sku='BEB-001', quantity=5)},
          routes={find: single('Inventario', find), sell: single('Comercial', sell)})
    offer = send(panel, find, 'buscar')
    assert offer.status_code == 200, offer.text
    assert offer.json()['pendingTool'] == {'kind': 'create_offer', 'name': 'harina de amaranto'}
    sale = send(panel, sell, 'vender').json()
    assert 'tasks' not in sale, sale
    assert sale['view'] == {'page': 'sales', 'filter': 'receipt', 'saleId': sale['sale']['id']}


@pytest.mark.parametrize('lead', ['Sí, ', 'Sí, por favor, ', 'Ok, dale, '])
def test_split_clauses_drops_a_leading_affirmation(lead):
    assert split_clauses(lead + 'cambia el precio de la Coca-Cola a 9 y sube el agua mineral a 7') == [
        'cambia el precio de la Coca-Cola a 9', 'sube el agua mineral a 7']


def test_compound_order_after_a_leading_si_is_applied(panel, monkeypatch):  # noqa: F811
    first, second = 'cambia el precio de la Coca-Cola a 9', 'sube el agua mineral a 7'
    text = 'Sí, ' + first + ' y ' + second
    route = ai.Delegation(agent='Inventario', tasks=[ai.Assignment(agent='Inventario', text=first),
                                                     ai.Assignment(agent='Inventario', text=second)])
    model(monkeypatch, {first: answer('price', sku='BEB-001', price=9),
                        'Sí, ' + first: answer('price', sku='BEB-001', price=9),
                        second: answer('price', sku='BEB-007', price=7)}, routes={text: route})
    result = send(panel, text, 'si-compuesto').json()
    assert [task['operation'] for task in result.get('tasks', [])] == ['price', 'price'], result
    assert (prices(panel)['BEB-001'], prices(panel)['BEB-007']) == (9.0, 7.0)


def test_an_archived_product_created_from_chat_can_be_created_again(panel, monkeypatch):  # noqa: F811
    create = 'Pepsi es un nuevo producto, tengo 0, las vendo a 8 y me costaron 5'
    retire = 'retira la Pepsi del catálogo'
    pepsi = {'name': 'Pepsi', 'sku': None, 'category': None, 'price': 8.0, 'cost': 5.0, 'stock': 0, 'minStock': None}
    decisions = {create: answer('create', newProduct=pepsi)}
    model(monkeypatch, decisions)
    first = send(panel, create, 'alta').json()['product']
    decisions[retire] = answer('product_archive', sku=first['sku'])
    offer = send(panel, retire, 'retirar').json()
    send(panel, 'Sí, retirar el producto', 'confirmar', clarification=offer['clarification']).raise_for_status()
    assert first['sku'] not in prices(panel)
    again = send(panel, create, 'alta-otra-vez')
    assert again.status_code == 200, again.text
    product = again.json()['product']
    assert product['name'] == 'Pepsi' and product['id'] != first['id']


def test_a_code_typed_in_chat_is_never_replaced(panel, monkeypatch):  # noqa: F811
    create = 'Pepsi es un nuevo producto, código BEB-001, tengo 0, las vendo a 8 y me costaron 5'
    pepsi = {'name': 'Pepsi', 'sku': 'BEB-001', 'category': None, 'price': 8.0, 'cost': 5.0, 'stock': 0, 'minStock': None}
    model(monkeypatch, {create: answer('create', newProduct=pepsi)})
    response = send(panel, create, 'codigo-tomado')
    assert response.status_code == 409, response.text


@pytest.mark.parametrize('text', ['Vende 1 unidad de Coca-Cola', 'Vende una unidad de Coca-Cola'])
def test_local_sale_reads_a_singular_unit(client, text):  # noqa: F811
    response = send(client, text, 'venta-unidad')
    assert response.status_code == 200, response.text
    assert response.json()['sale']['total'] == 8.5


def test_sale_review_reads_a_singular_unit(client):  # noqa: F811
    response = send(client, 'Vendí una unidad de coca y 2 aguas, espera mi confirmación', 'revision-unidad')
    assert response.status_code == 200, response.text
    lines = response.json()['pendingTool']['lines']
    assert {line['sku']: line['quantity'] for line in lines} == {'BEB-001': 1, 'BEB-007': 2}


def test_sale_review_line_reads_compound_spoken_numbers():
    assert LINE.fullmatch('treinta y dos cocas').groups() == ('treinta y dos', 'cocas')


def test_sale_review_with_compound_spoken_number(client):  # noqa: F811
    preview = send(client, 'Vendí treinta y dos cocas y 3 aguas, espera mi confirmación', 'revision').json()
    lines = {line['sku']: line['quantity'] for line in preview.get('pendingTool', {}).get('lines', [])}
    assert lines == {'BEB-001': 32, 'BEB-007': 3}, preview


def test_activity_trace_is_complete_after_a_chat_disconnect(panel, monkeypatch):  # noqa: F811
    sale, report = 'Vende dos Coca-Colas', 'dime las ventas de hoy'
    text = sale + ' y ' + report
    model(monkeypatch, {sale: answer('sale', sku='BEB-001', quantity=2), report: answer('summary')},
          routes={text: ai.Delegation(agent='Coordinador', tasks=[
              ai.Assignment(agent='Comercial', text=sale), ai.Assignment(agent='Financiero', text=report)])})

    async def run():
        disconnect, observed = anyio.Event(), anyio.Event()
        async def on_send(message):
            if message['type'] == 'http.response.body' and json.loads(message['body']).get('agent') == 'Comercial':
                disconnect.set()
                await observed.wait()
        async def receive():
            await disconnect.wait()
            observed.set()
            return {'type': 'http.disconnect'}
        with anyio.fail_after(12):
            await asgi_request(panel, {'text': text, 'requestId': 'sin-conexion'}, on_send, receive)
    anyio.run(run)
    trace = panel.get(MARKET + '/conversation').json()['turns'][-1]['result']['activityTrace']
    assert trace[-1]['label'] == 'Guardando la respuesta de la operación', trace[-1]
    delivered = {e['task']['worker'] for e in trace if e.get('task', {}).get('phase') == 'delivered'}
    assert delivered == {'Comercial 1', 'Financiero 1'}


def test_lookup_actions_work_without_ai(client):  # noqa: F811
    found = send(client, 'Busca Coca-Cola', 'buscar').json()
    assert found['actions'], found
    for index, action in enumerate(found['actions']):
        response = send(client, action['text'], f'accion-{index}')
        assert response.status_code == 200, (action, response.text)
        assert 'pendingTool' not in response.json(), (action, response.text)


def test_quote_button_quotes_the_product_it_names(client):  # noqa: F811
    found = send(client, 'Busca Coca-Cola', 'buscar').json()
    button = next(action for action in found['actions'] if action['capability'] == 'quote')
    quote = send(client, button['text'], 'cotizar').json()['quote']
    assert (quote['sku'], quote['quantity'], quote['total']) == ('BEB-001', 1, 8.5)


def test_lookup_keeps_conversational_edits_when_ai_is_enabled(panel):  # noqa: F811
    found = send(panel, 'Busca Coca-Cola', 'buscar').json()
    assert {action['capability'] for action in found['actions']} == {'quote', 'price', 'in'}
