from backend.tests.test_core import MARKET, COFFEE, client

ORDER = 'okey hoy compre 10 cajas aceites fino entonces agregalos los compre a 7.5 por unidad'


def send(client, text, key, task=None, action='answer', company=MARKET):
    data = {'text': text, 'requestId': key}
    if task:
        data.update(taskId=task['id'], taskVersion=task['version'], taskAction=action)
    return client.post(company + '/commands', json=data)


def oil(client):
    return next(p for p in client.get(MARKET + '/dashboard').json()['products'] if p['sku'] == 'ABR-003')


def test_location_totals_are_not_a_product(client):
    reply = send(client, 'Mostrame el saldo de mis almacenes', 'locations').json()
    assert reply['warehouses'] and 'clarification' not in reply


def test_anchored_changes_need_unambiguous_amount_and_scope():
    from backend.agents.inventario import contextual_change
    catalog = [{'name': 'Aceite Fino', 'sku': 'ABR-003'}]
    def parse(text):
        return contextual_change(text, 'ABR-003', catalog, ['price', 'out'])
    assert parse('Descuenta 2 unidades por rotura')[0].quantity == 2
    assert parse('Cámbiale el precio a a 12,50 Bs')[0].price_cents == 1250
    assert parse('No descuentes 2 unidades') is None
    assert parse('Descuenta 2 o 3 unidades') is None
    assert parse('Cámbiale el precio a 12 si subió') is None
    assert contextual_change('Cambia el precio a 12', 'ABR-003', catalog, ['stock']) is None


def test_story_then_sale_request_needs_only_the_missing_count(client):
    task = send(client, 'Se llevaron arroz grano de oro, ya cobramos. Anotame esa venta.', 'story').json()['task']
    assert task['missing'] == 'packCount'
    assert send(client, 'Fueron cuatro bolsas', 'qty', task).json()['sale']['quantity'] == 4


def test_explicit_inventory_addition_and_budget_reference(client):
    response = send(client, 'Sumá al inventario las 12 unidades de agua mineral que dejó el proveedor.', 'add').json()
    assert response['interpreter']['operation'] == 'in'
    quote = send(client, 'Cotizame 3 unidades de arroz grano de oro al precio de venta.', 'quote').json()
    assert quote['quote']['quantity'] == 3
    answer = client.post(MARKET + '/commands', json={
        'requestId':'funds', 'text':'Si trae 60 bolivianos, ¿le alcanza para eso?', 'recentIds':['quote']
    }).json()
    assert answer['quote']['sku'] == 'ABR-002' and answer['quote']['budget'] == 60


def test_real_question_then_twelve(client):
    before = oil(client)
    pending = send(client, ORDER, 'order')
    pending.raise_for_status()
    draft = pending.json()['task']
    assert draft['missing'] == 'packSize' and oil(client) == before
    result = send(client, '12', 'twelve', draft)
    result.raise_for_status()
    receipt = result.json()['purchase']
    assert (receipt['quantity'], receipt['total'], receipt['warehouse']) == (120, 900, 'Principal')
    assert oil(client)['stock'] == before['stock'] + 120
    assert oil(client)['price'] == before['price']
    assert send(client, '12', 'twelve', draft).json() == result.json()
    assert len(client.get(MARKET + '/products/' + before['id'] + '/purchases').json()['purchases']) == 1
    assert client.get(MARKET + '/conversation').json()['pendingTasks'] == []
    assert send(client, ORDER, 'again').json()['task']['missing'] == 'packSize'


def test_pause_refresh_and_natural_return(client):
    pending = send(client, ORDER, 'p1').json()['task']
    assert send(client, 'Espera, primero decime cuánto vendí hoy', 'asked', pending).status_code == 200
    history = client.get(MARKET + '/conversation').json()
    pause, = history['pendingTasks']
    assert pause['id'] == pending['id'] and pause['status'] == 'paused'
    assert send(client, '12', 'stale', pending).status_code == 409
    assert client.get(COFFEE + '/tasks/' + pause['id']).status_code == 404
    resumed = send(client, 'Ahora sí, volviendo al aceite, eran doce por caja', 'retry')
    assert resumed.json()['purchase']['quantity'] == 120, resumed.text
    assert client.get(MARKET + '/tasks/' + pause['id']).json()['status'] == 'completed'


def test_actions_cancel_stale_and_scope(client):
    initial = oil(client)
    task = send(client, ORDER, 'one').json()['task']
    paused = send(client, 'pausa', 'two', task, 'pause').json()['task']
    assert paused['status'] == 'paused'
    resumed = send(client, 'retomar', 'three', paused, 'resume').json()['task']
    assert resumed['missing'] == 'packSize'
    assert send(client, '12', 'wrong', resumed, company=COFFEE).status_code == 404
    result = send(client, 'no', 'four', resumed, 'cancel').json()
    assert result['task']['status'] == 'cancelled' and result['pendingTasks'] == []
    assert send(client, '12', 'five', resumed).status_code == 409
    assert oil(client) == initial


def test_correct_and_verify_average_and_later_sale(client):
    from sqlalchemy.orm import Session
    from backend.models import Product
    initial = oil(client)
    with Session(client.app.state.engine) as db, db.begin():
        product = db.get(Product, initial['id'])
        product.stock, product.unit_cost = 20, 1100
    first = send(client, ORDER.replace('10 cajas', '8 cajas'), 'p1').json()['task']
    change = send(client, 'me equivoqué, eran diez cajas', 'p2', first).json()['task']
    assert change['missing'] == 'packSize'
    buy = send(client, 'trae doce', 'p3', change).json()
    assert buy['purchase']['averageCost'] == 8 and buy['purchase']['stock'] == 140
    assert any(t.get('task', {}).get('toAgent') == 'Financiero' for t in buy['activityTrace'])
    assert send(client, 'Vende dos Aceite Fino', 'p4').json()['sale']['cost'] == 16
    assert oil(client)['stock'] == 138
    assert send(client, 'trae doce', 'other-tab', change).json()['purchase'] == buy['purchase']
    latest = client.get(MARKET + '/conversation').json()['turns'][-1]
    assert latest['id'] == 'other-tab' and latest['status'] == 'done'
    assert oil(client)['stock'] == 138


def test_rollback_purchase(client, monkeypatch):
    from backend import purchases
    from fastapi import HTTPException
    original = oil(client)
    task = send(client, ORDER, 'one').json()['task']
    def fail(*args):
        raise HTTPException(409, 'Fallo de prueba')
    monkeypatch.setattr(purchases, 'settle', fail)
    assert send(client, '12', 'attempt', task).status_code == 409
    assert oil(client) == original
    assert client.get(MARKET + '/products/' + original['id'] + '/purchases').json()['purchases'] == []
    assert client.get(MARKET + '/conversation').json()['pendingTasks'] == [task]


def test_warehouse_and_frozen_history(client):
    from backend.warehouses import Warehouse
    from sqlalchemy.orm import Session
    with Session(client.app.state.engine) as db, db.begin():
        db.add(Warehouse(company_id='mercado-andino', key='sur', name='Sur'))
    before = oil(client)
    bought = send(client, ORDER + ' en el almacén Sur', 'one').json()['task']
    result = send(client, '12', 'two', bought).json()
    assert result['purchase']['warehouse'] == 'Sur'
    assert result['purchase']['previousCost'] == before['cost']
    from backend.warehouses import WarehouseBalance
    with Session(client.app.state.engine) as db:
        assert db.query(WarehouseBalance).filter_by(warehouse_key='sur', product_id=before['id']).one().quantity == 120


def test_lookup_while_order_waits_cannot_release_prepared_writes(client, monkeypatch):
    from backend.tests.test_ai import answer
    from backend.tests.test_multitask import team
    monkeypatch.setenv('OPENROUTER_API_KEY', 'unit-test')
    sale = 'vendimos 2 Coca-Colas'
    team(monkeypatch, [('Inventario', ORDER), ('Comercial', sale)],
         {sale: answer('sale', sku='BEB-001', quantity=2)})
    before = client.get(MARKET + '/dashboard').json()
    pending = send(client, ORDER + '; ' + sale, 'order').json()['task']
    result = send(client, '¿Me mostrás la ficha del DUL-008?', 'card', pending).json()
    assert result['product']['sku'] == 'DUL-008'
    assert result['pendingTasks'][0]['status'] == 'paused'
    after = client.get(MARKET + '/dashboard').json()
    assert before['products'] == after['products'] and before['sales'] == after['sales']


def test_reuse_prepared_independent_subtasks(client, monkeypatch):
    from backend import ai
    from backend.tests.test_ai import answer
    from backend.tests.test_multitask import team
    monkeypatch.setenv('OPENROUTER_API_KEY', 'unit-test')
    sale = 'vendimos 2 Coca-Colas'
    report = 'dime las ventas de hoy'
    parts = [('Inventario', ORDER), ('Comercial', sale), ('Financiero', report)]
    team(monkeypatch, parts, {sale: answer('sale', sku='BEB-001', quantity=2), report:answer('summary')})
    initial = oil(client)
    draft = send(client, '; '.join(text for _,text in parts), 'batch').json()
    assert draft.get('clarification') and oil(client) == initial, draft
    assert len(draft['pendingTool']['prepared']) == 2
    def forbidden(*args, **kwargs):
        raise AssertionError('Se interpretó otra vez un encargo ya resuelto')
    monkeypatch.setattr(ai, 'completion', forbidden)
    response = send(client, '12', 'answer', draft['task'])
    assert response.status_code == 200, response.text
    final = response.json()
    assert [r['operation'] for r in final['tasks']] == ['purchase','sale','summary']
    assert oil(client)['stock'] == initial['stock'] + 120
    assert final['tasks'][1]['result']['sale']['quantity'] == 2
    assert final['tasks'][2]['result']['salesReport']
    assert len(client.get(MARKET + '/tasks/' + draft['task']['id']).json()['steps']) == 3


def test_revoke_finance_hides_purchase_and_cached_answer(client):
    pending = send(client, ORDER, 'test-role').json()['task']
    client.patch(MARKET + '/modules', json={'modules':['inventory','audit']}).raise_for_status()
    assert send(client, '12', 'answer', pending).status_code == 403
    assert send(client, ORDER, 'test-role').status_code == 403
    response = client.get(MARKET + '/conversation').json()
    assert response['pendingTasks'] == []
    assert 'pendingTool' not in response['turns'][0]['result']


def test_explanation_is_not_a_second_movement(client, monkeypatch):
    from backend.multitask import split_clauses
    phrase = 'Dos vinieron bien golpeadas. Descontá 2 unidades de agua mineral por merma.'
    assert len(split_clauses(phrase)) == 1
    def stock():
        return next(p['stock'] for p in client.get(MARKET+'/dashboard').json()['products'] if p['sku']=='BEB-007')
    initial = stock()
    response = send(client, phrase, 'broken').json()
    assert stock() == initial - 2, response
    assert send(client, phrase, 'broken').json() == response
    assert stock() == initial - 2


def test_duplicate_tasks_are_not_executed(client, monkeypatch):
    from backend.tests.test_ai import answer
    from backend.tests.test_multitask import team
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test')
    remove = 'Retira dos Aceite Fino'
    team(monkeypatch, [('Inventario',remove)] * 2, {remove:answer('out',sku='ABR-003',quantity=2)})
    before = oil(client)
    result = send(client, remove + ' y ' + remove, 'duplicate')
    assert 'clarification' in result.json() and before == oil(client)


def test_sales_with_complete_names_execute_directly(client):
    result = send(client, 'Vendí dos unidades de Agua mineral y tres unidades de Leche PIL', 'both').json()
    assert [t['result']['sale']['quantity'] for t in result['tasks']] == [2, 3]


def test_when_cost_basis_is_unclear_offer_controls(client):
    result = send(client, 'Compré 2 cajas de 12 leches a 20 Bs', 'unclear').json()
    assert result['task']['missing'] == 'costBasis'
    assert 'Por caja' in [a['label'] for a in result['actions']]
    assert send(client,'Por caja','per-box',result['task']).json()['purchase']['total'] == 40

