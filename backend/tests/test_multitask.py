import json
from threading import Barrier

import anyio
from backend import ai, multitask
from backend.tests.test_ai import answer
from backend.tests.test_ai_commands import MARKET, COFFEE, panel
from backend.tests.test_progress import asgi_request


LOSS = 'del inventario por favor quiero que descuentes 20 botellas porque se han reventado'
PRICE = 'cambias el precio a a 9 bolivianos'
REQUEST = LOSS + ' y ' + PRICE


def test_two_shop_questions_keep_their_original_words():
    assert multitask.split_clauses('si, por favor, decime cuanto vendi hoy y fijate que productos andan bajos de stock') == [
        'decime cuanto vendi hoy', 'fijate que productos andan bajos de stock']
    assert multitask.split_clauses('Dale, fijáte qué falta y decime cuánto ganamos hoy') == [
        'fijáte qué falta', 'decime cuánto ganamos hoy']
    assert multitask.split_clauses('cuanto vendi hoy y que me toca reponer para mañana?') == [
        'cuanto vendi hoy', 'que me toca reponer para mañana?']
    assert multitask.split_clauses('¿Qué se agotó y qué debo pedir al proveedor?') == [
        '¿Qué se agotó', 'qué debo pedir al proveedor?']


def test_split_preserves_reasons_amounts_and_independent_requests():
    for text in (
        'Me pagaron al contado por seis paquetes de arroz. Registrá la venta, por favor.',
        'Traje 4 cajas de café, compré a Bs 8 la unidad. Ingresalo en Principal.',
        'En el club piden 18 jugos, ¿cuánto sale todo?',
        'Llegaron dos botellas rajadas, retira 2 unidades como pérdida.',
        'Separé cuatro bebidas para una promoción. Retiralas del stock sin registrar venta.',
    ):
        assert multitask.split_clauses(text) == [text]
    assert multitask.split_clauses('Antes de cerrar, vende 4 aguas y pasame las ventas de hoy') == [
        'vende 4 aguas', 'pasame las ventas de hoy']
    assert multitask.split_clauses('Compré 3 aguas a Bs 2 y compré 2 leches a Bs 4') == [
        'Compré 3 aguas a Bs 2', 'compré 2 leches a Bs 4']


def team(monkeypatch, parts, decisions, barrier=None):
    monkeypatch.setenv('OPENROUTER_SPECIALIST_MODEL', ai.DEFAULT_MODEL)
    def route(model, _key, message, _prompt, schema):
        assert schema is ai.Delegation
        return ai.Delegation(agent='Coordinador', tasks=[ai.Assignment(agent=role, text=text)
                             for role, text in parts]), {}, model
    def complete(model, _key, message, *, agent='Coordinador'):
        if barrier:
            barrier.wait(4)
        text = json.loads(message)['mensaje']
        return ai.Decision.model_validate(decisions[text]), {}, model
    monkeypatch.setattr(ai, 'structured_completion', route)
    monkeypatch.setattr(ai, 'completion', complete)


def send(panel, text, key, **args):
    return panel.post(MARKET + '/commands', json={'requestId':key, 'text':text, **args})


def product(panel):
    data = panel.get(MARKET + '/dashboard').json()
    return next(p for p in data['products'] if p['sku'] == 'BEB-001'), data['sales']


def test_joint_writes_from_previous_chat_are_atomic_and_replayable(panel, monkeypatch):
    send(panel, 'Coca-Cola', 'ref').raise_for_status()
    team(monkeypatch, [('Inventario', LOSS), ('Inventario', PRICE)], {
        LOSS:answer('out', sku='BEB-001', quantity=20), PRICE:answer('price', sku='BEB-001', price=9)}, Barrier(2))
    before, sales = product(panel)
    ctx = {'recentIds':['ref'], 'clarification':{'original':REQUEST, 'question':'¿Con cuál quieres empezar?'}}
    result = send(panel, 'ambas', 'joint', **ctx).json()
    assert [t['operation'] for t in result['tasks']] == ['out','price'], result
    assert send(panel, 'ambas', 'joint', **ctx).json() == result
    after, current_sales = product(panel)
    assert (after['stock'], after['price'], current_sales) == (before['stock']-20, 9, sales)
    assert panel.get(MARKET+'/conversation').json()['turns'][-1]['result']['tasks'] == result['tasks']


def test_failure_of_second_task_rolls_back_first_and_its_audit(panel, monkeypatch):
    parts = [('Inventario','Cambia el precio de Coca-Cola a 9'), ('Inventario','retira 900 Coca-Colas')]
    team(monkeypatch, parts, {parts[0][1]:answer('price', sku='BEB-001', price=9),
                              parts[1][1]:answer('out', sku='BEB-001', quantity=900)})
    before = panel.get(MARKET+'/dashboard').json()
    r = send(panel, ' y '.join(text for _,text in parts), 'rollback')
    assert r.status_code == 409 and 'Stock insuficiente' in r.text
    assert panel.get(MARKET+'/dashboard').json() == before


def test_read_tools_overlap_and_report_can_be_downloaded(panel, monkeypatch):
    parts = [('Inventario','Consulta el stock de Coca-Cola'), ('Financiero','dime las ventas de hoy')]
    team(monkeypatch, parts, {parts[0][1]:answer('stock', sku='BEB-001'), parts[1][1]:answer('summary')})
    real = multitask.execute_intent
    parallel = Barrier(2)
    sessions = []
    def read(ctx, intent):
        sessions.append(id(ctx.db))
        parallel.wait(4)
        return real(ctx, intent)
    monkeypatch.setattr(multitask, 'execute_intent', read)
    result = send(panel, ' y '.join(text for _,text in parts), 'read').json()
    assert len(set(sessions)) == 2
    assert [r['agent'] for r in result['tasks']] == ['Inventario','Financiero']
    rid = result['tasks'][1]['requestId']
    assert panel.get(MARKET+'/sales-reports/'+rid+'/export.csv').status_code == 200
    assert panel.get(COFFEE+'/sales-reports/'+rid+'/export.csv').status_code == 404


def test_missing_amount_has_no_side_effects_and_can_be_answered(panel, monkeypatch):
    first, second = 'Ingresa cuatro Coca-Colas', 'cámbiales el precio'
    choices = {first:answer('in', sku='BEB-001', quantity=4), second:answer('price', sku='BEB-001'),
               'a 10':answer('price', sku='BEB-001', price=10)}
    team(monkeypatch, [('Inventario',first),('Inventario',second)], choices)
    before, _ = product(panel)
    pending = send(panel, first+' y '+second,'missing').json()
    assert pending['clarification'] and product(panel)[0] == before
    result = send(panel,'a 10','answered',clarification=pending['clarification']).json()
    assert len(result['tasks']) == 2 and product(panel)[0]['price'] == 10


def test_router_cannot_add_or_omit_text():
    def suggest(*phrases):
        return [ai.Assignment(agent='Inventario', text=p) for p in phrases]
    assert not multitask.original_clauses('No vendas 2 Coca-Colas y dime su precio', suggest('vendas 2 Coca-Colas','dime su precio'))
    assert not multitask.original_clauses('Retira dos Coca-Colas y dime su precio', suggest('Retira diez Coca-Colas','dime su precio'))
    assert not multitask.original_clauses('No vendas Coca-Cola', suggest('No','vendas Coca-Cola'))


def test_department_spawns_per_product_and_report_uses_committed_values(panel, monkeypatch):
    guard = 'No toques Aceite Fino, Leche PIL ni Quinua real'
    update = 'cambia el precio de Coca-Cola y Agua mineral a 9'
    report = 'dame un informe de los cambios'
    parts = [('Coordinador', guard), ('Inventario', update), ('Coordinador', report)]
    team(monkeypatch, parts, {f'Cambia el precio de {sku} a 9':answer('price', sku=sku, price=9)
                              for sku in ['BEB-001', 'BEB-007']}, Barrier(2))
    before = panel.get(MARKET+'/dashboard').json()['products']
    received = send(panel, guard+'; '+update+' y '+report, 'supervisors')
    received.raise_for_status()
    result = received.json()
    assert [t['worker'] for t in result['tasks']] == ['Inventario 1', 'Inventario 2']
    assert {c['product']:(c['before'],c['after']) for c in result['workReport']['changes']} == {
        'Coca-Cola':(8.5,9), 'Agua mineral':(6,9)}
    assert len(result['workReport']['deliveries']) == 2
    assert set(result['protectedProducts']) == {'Aceite Fino','Leche PIL','Quinua real'}
    after = panel.get(MARKET+'/dashboard').json()['products']
    assert {p['id']:p for p in before if p['name'] in result['protectedProducts']} == {
        p['id']:p for p in after if p['name'] in result['protectedProducts']}
    assert panel.get(MARKET+'/conversation').json()['turns'][-1]['result']['workReport'] == result['workReport']


def test_conflict_with_protected_item_blocks_whole_plan(panel, monkeypatch):
    guard = 'No modifiques Coca-Cola'
    one, two = 'cambia el precio de Agua mineral a 12', 'cambia el precio de Coca-Cola a 18'
    team(monkeypatch, [('Coordinador',guard),('Inventario',one),('Inventario',two)], {
        one:answer('price', sku='BEB-007', price=12), two:answer('price', sku='BEB-001', price=18)})
    before = panel.get(MARKET+'/dashboard').json()
    response = send(panel, '; '.join((guard,one,two)), 'conflict')
    assert response.status_code == 409 and 'Coca-Cola' in response.text
    assert panel.get(MARKET+'/dashboard').json() == before


def test_clarified_plan_keeps_guard_and_report(panel, monkeypatch):
    guard, change, report = 'No toques Agua mineral', 'cambia el precio de Coca-Cola', 'dame un informe'
    team(monkeypatch, [('Coordinador',guard),('Inventario',change),('Coordinador',report)], {
        change:answer('price', sku='BEB-001'), 'a 11':answer('price', sku='BEB-001', price=11)})
    pending = send(panel, '; '.join((guard, change, report)), 'unpriced').json()
    result = send(panel, 'a 11', 'first-answer', clarification=pending['clarification']).json()
    assert result['protectedProducts'] == ['Agua mineral']
    assert result['workReport']['changes'][0]['after'] == 11
    replay = send(panel, 'a 11', 'second-answer', clarification=pending['clarification']).json()
    assert result['workReport'] == replay['workReport']


def test_team_finishes_after_chat_disconnect_and_report_sees_sale(panel, monkeypatch):
    sale, report = 'Vende dos Coca-Colas', 'dime las ventas de hoy'
    team(monkeypatch, [('Comercial',sale),('Financiero',report)], {
        sale:answer('sale', sku='BEB-001', quantity=2), report:answer('summary')})
    before, _ = product(panel)
    data = {'text':sale + ' y ' + report, 'requestId':'offline'}
    async def run():
        disconnect, observed = anyio.Event(), anyio.Event()
        async def on_send(message):
            if message['type'] != 'http.response.body':
                return
            frame = json.loads(message['body'])
            if frame.get('agent') == 'Comercial':
                disconnect.set()
                await observed.wait()
        async def receive():
            await disconnect.wait()
            observed.set()
            return {'type':'http.disconnect'}
        with anyio.fail_after(12):
            await asgi_request(panel, data, on_send, receive)
    anyio.run(run)
    result = panel.get(MARKET+'/conversation').json()['turns'][-1]['result']
    sale_result, report_result = [task['result'] for task in result['tasks']]
    assert sale_result['sale']['id'] in {r['id'] for r in report_result['salesReport']['rows']}
    assert panel.post(MARKET+'/commands', json=data).json() == result
    assert product(panel)[0]['stock'] == before['stock'] - 2
