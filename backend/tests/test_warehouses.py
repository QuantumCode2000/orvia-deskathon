from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session

from backend import ai
from backend.agents import Intent
from backend.catalog_tools import execute_catalog
from backend.main import create_app
from backend.models import AuditEvent, Base, Company, Product, StockMovement, User
from backend.services import Context, SALE_STEPS, adjust_inventory, idempotent, move_stock, new_sale, settle_sale
from backend.warehouses import execute_warehouse


STEPS = ['Coordinador', 'Agente de inventario']


@pytest.fixture
def engine():
    engine = create_engine('sqlite://')

    @event.listens_for(engine, 'connect')
    def enforce_references(connection, _record):
        connection.execute('PRAGMA foreign_keys=ON')

    Base.metadata.create_all(engine)
    with Session(engine) as db, db.begin():
        db.add(User(id='usuario', name='Alex'))
        for company_id, quantity in [('empresa', 12), ('otra', 100)]:
            db.add(Company(id=company_id, name=company_id, modules=['inventory', 'sales', 'finance', 'receipts', 'audit']))
            db.flush()
            db.add(Product(company_id=company_id, sku='TE-1', name='Té', stock=quantity,
                           category='Bebidas', min_stock=1, unit_cost=150, unit_price=300))
    yield engine
    engine.dispose()


def context(db, company_id='empresa', role='owner'):
    return Context(db, db.get(Company, company_id), 'usuario', role, datetime.now(timezone.utc))


def create(ctx, name):
    return execute_warehouse(ctx, 'warehouse_create', {'name': name}, STEPS)


def transfer(ctx, quantity=5, source='Principal', destination='Depósito', sku='TE-1'):
    args = dict(quantity=quantity, source=source, destination=destination, sku=sku)
    return execute_warehouse(ctx, 'transfer', args, STEPS)


def totals(ctx):
    result = execute_warehouse(ctx, 'warehouse_list', {}, STEPS)
    return {row['name']: row['total'] for row in result['warehouses']}


def test_legacy_stock_transfers_and_exact_replay(engine):
    with Session(engine) as db, db.begin():
        ctx = context(db)
        assert totals(ctx) == {'Principal': 12}
        create(ctx, 'Depósito')
        create(ctx, 'Norte')
        payload = {'text': 'Traspasa 5 de Principal a Depósito'}
        response = idempotent(ctx, 'traspaso', payload, lambda: transfer(ctx))
        assert response['view'] == {'page': 'inventory', 'filter': 'all'}
        assert response['steps'] == STEPS
    with Session(engine) as db, db.begin():
        ctx = context(db)
        assert idempotent(ctx, 'traspaso', payload, lambda: pytest.fail('traspaso repetido')) == response
        assert totals(ctx) == {'Principal': 7, 'Depósito': 5, 'Norte': 0}
        assert db.scalar(select(func.count(AuditEvent.id)).where(AuditEvent.title == 'Traspaso entre almacenes')) == 1
        transfer(ctx, 3, 'deposito', 'norte', sku='te-1')
        transfer(ctx, 1, 'Norte', 'PRINCIPAL')
        result = execute_warehouse(ctx, 'warehouse_list', {}, STEPS)
        assert result['warehouses'] == [
            {'name': name, 'total': units, 'balances': [{'sku': 'TE-1', 'product': 'Té', 'quantity': units}]}
            for name, units in [('Principal', 8), ('Depósito', 2), ('Norte', 2)]
        ]
        assert db.scalar(select(Product.stock).where(Product.company_id == 'empresa')) == 12
        assert totals(context(db, 'otra', role='viewer')) == {'Principal': 100}


def test_existing_sales_and_adjustments_preserve_allocation(engine):
    with Session(engine) as db, db.begin():
        ctx = context(db)
        item = db.scalar(select(Product).where(Product.company_id == 'empresa'))
        for location in ['Oeste', 'Este']:
            create(ctx, location)
            transfer(ctx, 5, destination=location)
        sale = new_sale(ctx, item, 4)
        move_stock(ctx, item, -4, sale.number, sale.id)
        settle_sale(ctx, sale, SALE_STEPS, item.stock)
        assert totals(ctx) == {'Principal': 0, 'Este': 3, 'Oeste': 5}
        adjust_inventory(ctx, item, 4, 'Reposición', STEPS)
        assert totals(ctx) == {'Principal': 4, 'Este': 3, 'Oeste': 5}
        adjust_inventory(ctx, item, -11, 'Salida', STEPS)
        assert totals(ctx) == {'Principal': 0, 'Este': 0, 'Oeste': 1}
        assert item.stock == 1


def test_physical_count_sets_one_location_and_records_exact_difference(engine):
    with Session(engine) as db, db.begin():
        ctx = context(db)
        create(ctx, 'Norte')
        create(ctx, 'Sur')
        transfer(ctx, 4, destination='Sur')
        transfer(ctx, 5, destination='Norte')

        def count(quantity, **location):
            return execute_warehouse(ctx, 'stock_set', {'sku': 'TE-1', 'quantity': quantity, **location}, STEPS)

        result = count(0)
        assert result['stockCount'] == {
            'sku': 'TE-1', 'product': 'Té', 'warehouse': 'Principal',
            'previous': 3, 'quantity': 0, 'delta': -3, 'totalStock': 9,
        }
        assert result['view'] == {'page': 'inventory', 'filter': 'product', 'productId': result['product']['id']}
        assert totals(ctx) == {'Principal': 0, 'Norte': 5, 'Sur': 4}
        payload = {'text': 'Registrá que ahora hay 2 en Sur'}
        corrected = idempotent(ctx, 'conteo-sur', payload, lambda: count(2, name='SUR'))
        assert idempotent(ctx, 'conteo-sur', payload, lambda: pytest.fail('conteo repetido')) == corrected
        assert corrected['stockCount']['delta'] == -2 and corrected['product']['stock'] == 7
        assert totals(ctx) == {'Principal': 0, 'Norte': 5, 'Sur': 2}
        count(6, name='Sur')
        assert totals(ctx) == {'Principal': 0, 'Norte': 5, 'Sur': 6}
        assert count(6, name='Sur')['stockCount']['delta'] == 0
        moves = db.execute(select(StockMovement.reason, StockMovement.quantity)).all()
        assert sorted(q for _, q in moves) == [-3, -2, 4]
        assert all('Principal' in reason or 'Sur' in reason for reason, _ in moves)
        assert db.scalar(select(func.count(AuditEvent.id)).where(AuditEvent.title == 'Conteo físico registrado')) == 4
        create(ctx, 'Oeste')
        assert count(8, name='Oeste')['stockCount']['previous'] == 0
        assert totals(ctx) == {'Principal': 0, 'Norte': 5, 'Oeste': 8, 'Sur': 6}
        for invalid in (-1, 1.5, True, None, 1_000_001):
            with pytest.raises(HTTPException) as error:
                count(invalid)
            assert error.value.status_code == 422
        with pytest.raises(HTTPException) as error:
            execute_warehouse(context(db, role='viewer'), 'stock_set', {'sku': 'TE-1', 'quantity': 7}, STEPS)
        assert error.value.status_code == 403


def test_permissions_validation_and_rollback(engine):
    with Session(engine) as db, db.begin():
        ctx = context(db)
        create(ctx, 'Depósito')
    cases = [
        (lambda ctx: create(ctx, 'DEPÓSITO'), 409),
        (lambda ctx: create(ctx, ' Principal '), 409),
        (lambda ctx: create(ctx, '  '), 422),
        (lambda ctx: transfer(ctx, True), 422),
        (lambda ctx: transfer(ctx, 2.5), 422),
        (lambda ctx: transfer(ctx, 0), 422),
        (lambda ctx: transfer(ctx, 1_000_001), 422),
        (lambda ctx: transfer(ctx, 13), 409),
        (lambda ctx: transfer(ctx, 1, 'Depósito', 'Principal'), 409),
        (lambda ctx: transfer(ctx, 1, 'Depósito', 'deposito'), 422),
        (lambda ctx: transfer(ctx, 1, destination='Desconocido'), 404),
        (lambda ctx: transfer(ctx, 1, sku='AJENO'), 404),
        (lambda ctx: transfer(context(ctx.db, 'otra'), 1), 404),
        (lambda ctx: create(context(ctx.db, role='viewer'), 'Sur'), 403),
        (lambda ctx: transfer(context(ctx.db, role='viewer')), 403),
    ]
    for action, status in cases:
        with pytest.raises(HTTPException) as caught, Session(engine) as db, db.begin():
            action(context(db))
        assert caught.value.status_code == status
    with pytest.raises(RuntimeError), Session(engine) as db, db.begin():
        ctx = context(db)
        transfer(ctx, 4)
        db.flush()
        raise RuntimeError('interrupción posterior al traspaso')
    with Session(engine) as db, db.begin():
        assert db.scalar(select(func.count(AuditEvent.id))) == 1
        ctx = context(db)
        assert totals(ctx) == {'Principal': 12, 'Depósito': 0}
        ctx.company.modules = ['audit']
        for kind in ('warehouse_list', 'warehouse_create', 'transfer'):
            with pytest.raises(HTTPException) as caught:
                execute_warehouse(ctx, kind, {}, STEPS)
            assert caught.value.status_code == 403


def test_archived_products_are_excluded_from_balances_and_transfers(engine):
    with Session(engine) as db, db.begin():
        ctx = context(db)
        create(ctx, 'Depósito')
        item = db.scalar(select(Product).where(Product.company_id == ctx.company.id))
        transfer(ctx, 3)
        adjust_inventory(ctx, item, -12, 'Salida total', STEPS)
        execute_catalog(ctx, 'product_archive', {'sku': item.sku}, STEPS)
        result = execute_warehouse(ctx, 'warehouse_list', {}, STEPS)
        assert all(not row['balances'] and row['total'] == 0 for row in result['warehouses'])
        with pytest.raises(HTTPException) as caught:
            transfer(ctx, 1)
        assert caught.value.status_code == 404


def test_competing_chat_transfers_cannot_spend_the_same_stock(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'unit-test')
    path = '/api/companies/mercado-andino/commands'
    intents = {
        'Alta': Intent('warehouse_create', args={'name': 'Norte'}),
        'Traspaso': Intent('transfer', args={'source': 'Principal', 'destination': 'Norte',
                                             'sku': 'BEB-001', 'quantity': 100}),
        'Lista': Intent('warehouse_list', args={}),
    }
    monkeypatch.setattr(ai, 'interpret', lambda text, *_args, **_kwargs: (intents[text], '', {}))
    with TestClient(create_app(f'sqlite:///{tmp_path.as_posix()}/competencia.db')) as client:
        client.get('/api/session').raise_for_status()
        client.post(path, json={'text': 'Alta', 'requestId': 'crear'}).raise_for_status()

        def send(key):
            return client.post(path, json={'text': 'Traspaso', 'requestId': key})

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(send, ['a', 'b']))
        assert sorted(r.status_code for r in responses) == [200, 409]
        winner = next(r for r in responses if r.status_code == 200).json()
        assert winner['transfer']['sourceStock'] == 24 and winner['subjectSku'] == 'BEB-001'
        result = client.post(path, json={'text': 'Lista', 'requestId': 'listar'}).json()
        amounts = {row['name']: next(b['quantity'] for b in row['balances'] if b['sku'] == 'BEB-001')
                   for row in result['warehouses']}
        assert amounts == {'Principal': 24, 'Norte': 100}
