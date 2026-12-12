from dataclasses import replace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from backend.models import AuditEvent, Base, Company, Product, Sale, User, utc_now
from backend.services import Context
from backend.catalog_tools import active_product, execute_catalog


STEPS = ['Coordinador', 'Agente de inventario']


@pytest.fixture
def ctx():
    engine = create_engine('sqlite://')
    with engine.begin() as connection:
        connection.exec_driver_sql('PRAGMA foreign_keys=ON')
        Base.metadata.create_all(connection)
    with Session(engine) as db:
        home = Company(id='home', name='Tienda', modules=['inventory', 'audit'])
        other = Company(id='other', name='Otra', modules=['inventory', 'audit'])
        db.add_all([home, other, User(id='owner', name='Dueña')])
        db.flush()
        for company, sku, name, price, cost, stock in [
            (home, 'A', 'Aceite', 1000, 250, 2),
            (home, 'B', 'Café', 400, 450, 1),
            (home, 'C', 'Muestra', 0, 100, 3),
            (other, 'A', 'Extranjero', 20000, 10, 20),
            (other, 'F', 'Solo otra empresa', 500, 250, 1),
        ]:
            db.add(Product(company_id=company.id, name=name, sku=sku, category='General',
                           unit_price=price, unit_cost=cost, stock=stock, min_stock=0))
        db.commit()
        yield Context(db, home, 'owner', 'owner', utc_now())
    engine.dispose()


def test_analysis_uses_stock_weighted_gross_margin_and_current_company(ctx):
    outcome = execute_catalog(replace(ctx, role='viewer'), 'price_analysis', {}, STEPS)
    report = outcome['priceAnalysis']
    assert outcome['view'] == {'page': 'inventory', 'filter': 'all'}
    assert report['currency'] == 'BOB'
    assert [(p['sku'], p['unitProfit'], p['marginPct']) for p in report['rows']] == [
        ('B', -0.50, -12.5), ('A', 7.50, 75.0), ('C', -1.0, None),
    ]
    assert (report['stockRevenue'], report['stockCost'], report['stockProfit']) == (24, 12.5, 11.5)
    assert report['stockMarginPct'] == 47.92
    assert '47.92' in outcome['message'] and 'Café' in outcome['message']
    assert ctx.db.scalar(select(AuditEvent.kind)) == 'query'


def test_free_product_has_no_percentage(ctx):
    result = execute_catalog(ctx, 'price_analysis', {'sku': 'c'}, STEPS)
    report = result['priceAnalysis']
    row, = report['rows']
    assert row['unitProfit'] == -1.0 and row['marginPct'] is None
    assert report['stockProfit'] == -3.0 and report['stockMarginPct'] is None
    assert result['view'] == {'page': 'inventory', 'filter': 'product', 'productId': row['id']}


def test_minimum_uses_unrounded_percentages(ctx):
    a, b, _ = ctx.db.scalars(select(Product).where(Product.company_id == ctx.company.id)
                             .order_by(Product.sku)).all()
    a.unit_price, b.unit_price = 100001, 100000
    a.unit_cost = b.unit_cost = 50000
    result = execute_catalog(ctx, 'price_analysis', {}, STEPS)
    first, second, _ = result['priceAnalysis']['rows']
    assert first['marginPct'] == second['marginPct'] == 50.0
    assert first['sku'] == 'B' and 'Café' in result['message']


def test_edit_and_archive_preserve_sale_snapshot_and_product_identity(ctx):
    item = ctx.db.scalar(select(Product).where(Product.company_id == ctx.company.id, Product.sku == 'A'))
    sale = Sale(company_id=ctx.company.id, product_id=item.id, number='V-00001', quantity=2,
                product_name='Aceite', unit_price=1000, unit_cost=250, created_at=ctx.now)
    ctx.db.add(sale)
    item.stock = 0
    edit = execute_catalog(ctx, 'product_edit', {
        'sku': 'A', 'name': 'Aceite Fino', 'category': 'Almacén', 'minStock': 7, 'cost': '3.72',
    }, STEPS)
    assert edit['product'] == {'id': item.id, 'name': 'Aceite Fino', 'sku': 'A', 'category': 'Almacén',
                               'stock': 0, 'price': 10.0, 'cost': 3.72, 'minStock': 7}
    archive = execute_catalog(ctx, 'product_archive', {'sku': 'A'}, STEPS)
    assert archive['subjectSku'] == 'A' and archive['view'] == {'page': 'inventory', 'filter': 'all'}
    ctx.db.commit()
    assert ctx.db.get(Product, item.id) is not None
    assert (sale.product_id, sale.product_name, sale.unit_price, sale.unit_cost) == (item.id, 'Aceite', 1000, 250)
    assert ctx.db.scalars(select(Product.company_id).where(Product.sku == 'A', active_product())).all() == ['other']
    for kind in ('product_edit', 'product_archive', 'price_analysis'):
        args = {'sku': 'A', 'name': 'Otro'} if kind == 'product_edit' else {'sku': 'A'}
        with pytest.raises(HTTPException) as exc:
            execute_catalog(ctx, kind, args, STEPS)
        assert exc.value.status_code == 404
    events = ctx.db.scalars(select(AuditEvent)).all()
    assert len(events) == 2 and all(e.user_id == ctx.user_id and e.company_id == ctx.company.id for e in events)
    assert '3.72' in events[0].detail and 'Aceite Fino' in events[0].detail


@pytest.mark.parametrize('kind,args,role,modules,status', [
    ('product_archive', {'sku': 'A'}, 'owner', ['inventory'], 409),
    ('product_archive', {'sku': 'F'}, 'owner', ['inventory'], 404),
    ('product_archive', {'sku': 'F'}, 'viewer', ['inventory'], 403),
    ('product_edit', {'sku': 'A', 'name': 'Prueba'}, 'viewer', ['inventory'], 403),
    ('price_analysis', {'sku': 'F'}, 'owner', ['inventory'], 404),
    ('price_analysis', {}, 'owner', ['finance'], 403),
    ('product_edit', {'sku': 'A', 'stock': 0}, 'owner', ['inventory'], 422),
    ('product_edit', {'sku': 'A', 'cost': -1, 'name': 'Parcial'}, 'owner', ['inventory'], 422),
    ('product_edit', {'sku': 'A', 'name': '   '}, 'owner', ['inventory'], 422),
    ('product_edit', {'sku': 'A', 'cost': '1.001'}, 'owner', ['inventory'], 422),
    ('product_edit', {'sku': 'A', 'minStock': True}, 'owner', ['inventory'], 422),
    ('product_edit', {'sku': 'A'}, 'owner', ['inventory'], 422),
])
def test_rejected_operations_are_atomic(ctx, kind, args, role, modules, status):
    ctx.company.modules = modules
    with pytest.raises(HTTPException) as exc:
        execute_catalog(replace(ctx, role=role), kind, args, STEPS)
    assert exc.value.status_code == status
    item = ctx.db.scalar(select(Product).where(Product.company_id == ctx.company.id, Product.sku == 'A',
                                               active_product()))
    assert item.name == 'Aceite' and item.stock == 2 and item.unit_cost == 250
    assert ctx.db.scalar(select(func.count(AuditEvent.id))) == 0
