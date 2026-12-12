from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.agents import financiero
from backend.main import create_app
from backend.models import CommandResult, Company, FinanceEntry, Sale, StockMovement


MARKET = '/api/companies/mercado-andino'
COFFEE = '/api/companies/cafe-altura'
SELL = 'Registra una venta de cinco Coca-Colas'


@pytest.fixture
def client(tmp_path):
    app = create_app(f'sqlite:///{tmp_path.as_posix()}/demo.db')
    with TestClient(app) as client:
        assert client.get('/api/session').status_code == 200
        yield client


def post_command(client, text, key='test', company=MARKET):
    return client.post(company + '/commands', json={'text': text, 'requestId': key})


def snapshot(client):
    return client.get(MARKET + '/dashboard').json()


def product(data, name='Coca-Cola'):
    return next(item for item in data['products'] if item['name'] == name)


def test_complete_sale_and_exact_replay(client):
    before = snapshot(client)
    sale_before = product(before)
    response = post_command(client, SELL)
    assert response.status_code == 200
    outcome = response.json()
    assert [step.split(' · ')[0] for step in outcome['steps']] == [
        'Coordinador', 'Agente comercial', 'Agente de inventario', 'Agente financiero',
    ]
    sale = outcome['sale']
    assert sale['quantity'] == 5
    assert sale['total'] == sale_before['price'] * 5
    assert sale['cost'] == sale_before['cost'] * 5
    assert sale['number'] in outcome['steps'][1] and '8.50' in outcome['steps'][1]
    assert '124' in outcome['steps'][2] and '119' in outcome['steps'][2]
    assert '42.50' in outcome['steps'][3] and '26.00' in outcome['steps'][3]
    assert post_command(client, SELL).json() == outcome
    assert post_command(client, 'Resume las ventas de hoy').status_code == 409
    after = snapshot(client)
    assert product(after)['stock'] == sale_before['stock'] - 5
    assert len(after['sales']) == len(before['sales']) + 1
    assert len(after['activity']) == len(before['activity']) + 1
    assert after['activity'][0]['saleId'] == sale['id']
    assert after['activity'][0]['steps'] == outcome['steps']
    assert after['activity'][0]['agent'] == 'Agente financiero'
    assert client.get(MARKET + f"/sales/{sale['id']}/receipt").json()['sale'] == sale
    assert client.get(COFFEE + f"/sales/{sale['id']}/receipt").status_code == 404
    with Session(client.app.state.engine) as db:
        assert db.scalar(select(StockMovement.quantity).where(StockMovement.sale_id == sale['id'])) == -5
        ledger = db.scalar(select(FinanceEntry).where(FinanceEntry.sale_id == sale['id']))
        assert ledger.revenue == 4250 and ledger.cost == 2600


def test_catalog_price_snapshot_inventory_and_audit(client):
    payload = {'name': 'Té verde', 'sku': 'te-01', 'category': 'Infusiones', 'price': 12.5,
               'cost': 4, 'stock': 6, 'minStock': 2}
    result = client.post(MARKET + '/products', json=payload)
    assert result.status_code == 201
    item = result.json()
    assert item['sku'] == 'TE-01'
    assert client.post(MARKET + '/products', json=payload).status_code == 409
    sale = post_command(client, 'Vende 2 TE-01').json()['sale']
    assert client.patch(MARKET + '/products/' + item['id'], json={'price': 15}).json()['price'] == 15
    assert client.get(MARKET + f"/sales/{sale['id']}/receipt").json()['sale']['total'] == 25
    adjustment = {'productId': item['id'], 'quantity': 4, 'reason': 'Reposición', 'requestId': 'adjust'}
    for _ in range(2):
        assert client.post(MARKET + '/inventory', json=adjustment).json()['product']['stock'] == 8
    assert client.post(MARKET + '/inventory', json=dict(adjustment, quantity=5)).status_code == 409
    assert client.post(MARKET + '/inventory', json=dict(adjustment, quantity=0)).status_code == 422
    assert product(snapshot(client), 'Té verde')['stock'] == 8


def test_permissions_modules_and_company_scope(client):
    data = client.get('/api/session').json()
    assert [c['role'] for c in data['companies']] == ['owner', 'viewer']
    assert post_command(client, 'Consulta el stock de Cuñapé', company=COFFEE).status_code == 200
    assert post_command(client, 'Vende 1 Cuñapé', company=COFFEE).status_code == 403
    assert post_command(client, 'Vende 1 Cuñapé').status_code == 422
    foreign = client.get(COFFEE + '/dashboard').json()['products'][0]['id']
    assert client.patch(MARKET + '/products/' + foreign, json={'price': 9}).status_code == 404
    assert client.get('/api/companies/unknown/dashboard').status_code == 404
    with Session(client.app.state.engine) as db, db.begin():
        company = db.get(Company, 'mercado-andino')
        company.modules = ['inventory', 'audit']
    assert post_command(client, SELL).status_code == 403
    assert post_command(client, 'Resume las ventas de hoy').status_code == 403
    assert snapshot(client)['sales'] == []
    client.cookies.clear()
    assert client.get(MARKET + '/dashboard').status_code == 401


@pytest.mark.parametrize(('phrase', 'status'), [
    ('No registres una venta de 5 Coca-Colas', 422),
    ('Registra una venta de cinco Coca-Colas y dos productos inexistentes', 422),
    ('Registra una venta de -5 Coca-Colas', 422),
    ('Registra una venta de 2.5 Coca-Colas', 422),
    ('Vende 100000 Coca-Colas', 409),
])
def test_rejected_commands_leave_no_changes(client, phrase, status):
    before = snapshot(client)
    assert post_command(client, phrase).status_code == status
    assert snapshot(client) == before


def test_inventory_commands_and_daily_summary(client):
    before = product(snapshot(client))['stock']
    assert post_command(client, 'Registra una entrada de 3 Coca-Colas', 'in').json()['product']['stock'] == before + 3
    assert post_command(client, 'Registra una salida de 2 Coca-Colas', 'out').json()['product']['stock'] == before + 1
    assert str(before + 1) in post_command(client, 'Consulta el stock de Coca-Cola', 'query').json()['message']
    assert 'Leche PIL' in post_command(client, '¿Qué productos tienen stock bajo?', 'low').json()['message']
    summary = post_command(client, 'Resume las ventas de hoy', 'summary').json()
    assert summary['steps'] == ['Coordinador', 'Agente financiero']
    assert 'utilidad bruta' in summary['message']


def test_entire_inventory_opens_company_catalog_and_recovers_old_question(client, monkeypatch):
    monkeypatch.delenv('OPENROUTER_API_KEY', raising=False)
    original = 'osea todos los productos del inventario quiero ver cuales son'
    for company in [MARKET, COFFEE]:
        before = client.get(company + '/dashboard').json()
        result = post_command(client, original, 'catalog', company).json()
        assert result['view'] == {'page': 'inventory', 'filter': 'all'}
        assert result['interpreter']['operation'] == 'catalog'
        assert str(len(before['products'])) in result['message']
        body = {'requestId': 'all', 'text': 'todo carajo todos',
                'clarification': {'original': original, 'question': '¿Cuál es el nombre o SKU del producto?'}}
        reply = client.post(company + '/commands', json=body).json()
        assert reply['view'] == result['view'] and 'clarification' not in reply
        assert client.post(company + '/commands', json=body).json() == reply
        after = client.get(company + '/dashboard').json()
        assert before['products'] == after['products'] and before['sales'] == after['sales']
        assert len(after['activity']) == len(before['activity']) + 2
    with Session(client.app.state.engine) as db, db.begin():
        db.get(Company, 'mercado-andino').modules = ['audit']
    assert post_command(client, original, 'catalog').status_code == 403


def test_everyone_is_not_a_catalog_request_in_sale_clarification(client, monkeypatch):
    monkeypatch.delenv('OPENROUTER_API_KEY', raising=False)
    body = {'text': 'todos', 'requestId': 'wrong-context',
            'clarification': {'original': 'Vende un producto', 'question': '¿Cuál es su SKU?'}}
    assert 'view' not in client.post(MARKET + '/commands', json=body).json()


def test_rollback_after_inventory_failure(client, monkeypatch):
    before = snapshot(client)
    def fail_settlement(*_args):
        raise RuntimeError('fallo de prueba en finanzas')
    with monkeypatch.context() as patch:
        patch.setattr(financiero, 'settle_sale', fail_settlement)
        with pytest.raises(RuntimeError, match='fallo de prueba'):
            post_command(client, SELL)
    assert snapshot(client) == before
    with Session(client.app.state.engine) as db:
        assert db.get(CommandResult, ('mercado-andino', 'alex-rivera', 'test')) is None
        assert db.scalar(select(func.count(StockMovement.id)).where(StockMovement.sale_id.is_not(None))) == db.scalar(select(func.count(Sale.id)))
    result = post_command(client, SELL)
    assert result.status_code == 200
    assert int(result.json()['sale']['number'][2:]) == int(before['sales'][0]['number'][2:]) + 1


def test_concurrent_replay_and_last_units(client):
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: post_command(client, SELL, 'retry'), range(2)))
    assert [r.status_code for r in responses] == [200, 200]
    assert responses[0].json() == responses[1].json()
    available = product(snapshot(client))['stock']
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda key: post_command(client, f'Vende {available} Coca-Colas', key),
                                 ['last-a', 'last-b']))
    assert sorted(r.status_code for r in outcomes) == [200, 409]
    assert product(snapshot(client))['stock'] == 0


def test_configure_modules_enforces_dependencies_audits_and_isolates(client):
    original = snapshot(client)
    reduced = {'modules': ['audit', 'inventory']}
    assert client.patch(COFFEE + '/modules', json=reduced).status_code == 403
    for invalid in (['inventory'], ['sales', 'audit'], ['wrong', 'audit'], ['audit', 'audit']):
        assert client.patch(MARKET + '/modules', json={'modules': invalid}).status_code == 422
    assert snapshot(client) == original
    assert client.patch(MARKET + '/modules', json=reduced).json() == {'modules': ['inventory', 'audit']}
    changed = snapshot(client)
    assert changed['activity'][0]['kind'] == 'configuration'
    assert 'Ventas' in changed['activity'][0]['detail']
    assert changed['sales'] == []
    assert 'sales' in client.get(COFFEE + '/dashboard').json()['modules']
    assert post_command(client, SELL).status_code == 403
    assert client.patch(MARKET + '/modules', json=reduced).status_code == 200
    assert snapshot(client)['activity'] == changed['activity']
    assert client.patch(MARKET + '/modules', json={'modules': original['modules']}).status_code == 200
    assert post_command(client, SELL).status_code == 200


def test_command_product_creation_and_price(client):
    create = 'Crea el producto Té verde | SKU TE-001 | categoría Infusiones | precio 12,50 | costo 5 | stock 20 | mínimo 3'
    result = post_command(client, create, 'create')
    assert result.status_code == 200
    assert result.json()['product']['price'] == 12.5
    assert result.json()['product']['name'] == 'Té verde'
    assert result.json()['product']['category'] == 'Infusiones'
    assert post_command(client, create, 'create').json() == result.json()
    assert post_command(client, create, 'dup').status_code == 409
    price = 'Cambia el precio de Té verde a Bs 9,50'
    assert post_command(client, price, 'price').json()['product']['price'] == 9.5
    assert post_command(client, price + ' y vende dos', 'compound').status_code == 422
    assert post_command(client, 'Cambia el precio de Té verde a Bs 2,505', 'frac').status_code == 422
    assert post_command(client, create, 'viewer', COFFEE).status_code == 403
    assert post_command(client, 'Vende 2 TE-001', 'sell').json()['sale']['total'] == 19
