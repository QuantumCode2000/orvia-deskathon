"""Multiple product drafts, through the public commands API and a simulated model."""

import json

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend import ai
from backend.agents import inventario
from backend.models import AuditEvent, Product, StockMovement
from backend.tests.test_ai import answer
from backend.tests.test_ai_commands import COFFEE, MARKET, panel
from backend.tests.test_progress import HEADERS, frames
from backend.tests.test_work_engine import send


ORDER = ('Te cuento que necesito agregar nuevos productos.  Panetones San Gabriel  de 700 gramos, '
         'panetones del pan casero y panetones de la española, todos de 700 gramos.  '
         'Tengo de cada uno 12 unidades. Agrégalos por fin.')
NAMES = ['Panetones San Gabriel', 'Panetones del Pan Casero', 'Panetones de La Española']
PRICES = 'Para todos, costo 18,50 y precio de venta 26 bolivianos por unidad.'


def patch(index=None, **fields):
    from backend.catalog_intake import ItemPatch
    return ItemPatch(index=index, **{
        'name': None, 'presentation': None, 'stock': None, 'cost': None,
        'price': None, 'sku': None, 'category': None, **fields,
    })


def panetones():
    return [patch(name=name, presentation='700 gramos', stock='12') for name in NAMES]


def shared_prices():
    return [patch(i, cost='18,50', price='26') for i in range(1, 4)]


@pytest.fixture
def proposals(monkeypatch):
    """Only the provider is mocked. Validation and tools use the same data as the UI."""
    from backend.catalog_intake import CatalogProposal
    monkeypatch.setenv('OPENROUTER_SPECIALIST_MODEL', 'test-specialist')
    monkeypatch.setattr(httpx, 'post', lambda *_a, **_kw: pytest.fail('Unexpected network call'))
    scripted = []

    def complete(model, key, message, system, response_type):
        if response_type is ai.Delegation:
            action = None if json.loads(message)['mensaje'] == 'dce' else 'create_list'
            response = ai.Delegation(agent='Inventario', catalogAction=action)
        elif response_type is ai.Decision:
            assert json.loads(message)['mensaje'] == 'dce'
            response = ai.Decision.model_validate(answer('clarify', question='¿Qué necesitas hacer con el inventario?'))
        else:
            assert response_type is CatalogProposal
            assert scripted, 'Unexpected reinterpretation of an already prepared task'
            response = CatalogProposal(action='update', items=scripted.pop(0), question=None)
        return response, {}, model

    monkeypatch.setattr(ai, 'structured_completion', complete)
    return scripted


def counts(panel):
    with Session(panel.app.state.engine) as db:
        return (db.scalar(select(func.count(Product.id))),
                db.scalar(select(func.count(StockMovement.id))),
                db.scalar(select(func.count(AuditEvent.id)).where(AuditEvent.kind == 'product')))


def start(panel, proposals, previous=None):
    proposals.append(panetones())
    response = send(panel, ORDER, 'order', previous)
    response.raise_for_status()
    result = response.json()
    assert result['task']['status'] == 'waiting'
    assert result['task']['title'] != 'dce'
    rows = result['catalogDraft']['items']
    assert len(rows) == 3
    for item, name in zip(rows, NAMES):
        assert ai.words(name) in ai.words(item['name']) and '700' in item['name']
        assert item['stock'] == 12 and item.get('cost') is None and item.get('price') is None
    question = result['clarification']['question'].casefold()
    assert 'nombre' not in question and 'cuántas unidades' not in question
    return result


def test_three_products_share_stock_and_presentation_then_replay_exactly_once(panel, proposals):
    confused = send(panel, 'dce', 'first').json()['task']
    before = counts(panel)
    draft = start(panel, proposals, confused)
    assert counts(panel) == before
    history = panel.get(MARKET + '/conversation').json()
    assert history['turns'][-1]['result']['catalogDraft'] == draft['catalogDraft']
    current = draft['task']
    proposals.append(shared_prices())
    result = send(panel, PRICES, 'prices', current)
    result.raise_for_status()
    final = result.json()
    assert final['task']['status'] == 'completed'
    assert [part['operation'] for part in final['tasks']] == ['create'] * 3
    products = [part['result']['product'] for part in final['tasks']]
    assert len({p['sku'] for p in products}) == 3
    assert [p['name'] for p in products] == [p['name'] for p in draft['catalogDraft']['items']]
    assert all((p['stock'], p['cost'], p['price']) == (12, 18.50, 26) for p in products)
    assert send(panel, PRICES, 'prices', current).json() == final
    assert send(panel, PRICES, 'other-tab', current).json()['tasks'] == final['tasks']
    assert counts(panel) == tuple(n + 3 for n in before)
    with Session(panel.app.state.engine) as db:
        ids = [p['id'] for p in products]
        assert db.scalars(select(StockMovement.quantity).where(StockMovement.product_id.in_(ids))).all() == [12] * 3


def test_ambiguous_number_is_remembered_across_clarification(panel, proposals):
    task = start(panel, proposals)['task']
    first = send(panel, '35', 'amount', task).json()
    assert [a['label'] for a in first['actions']] == ['Costo', 'Precio de venta', 'Cancelar']
    assert first['catalogDraft']['missing'] == ['cost', 'price']
    second = send(panel, 'precio de venta de todos', 'basis', first['task']).json()
    assert second['catalogDraft']['missing'] == ['cost']
    assert all(p['price'] == 35 for p in second['catalogDraft']['items'])
    final = send(panel, '20', 'cost', second['task']).json()
    assert [(t['result']['product']['stock'], t['result']['product']['cost'],
             t['result']['product']['price']) for t in final['tasks']] == [(12, 20, 35)] * 3


def test_catalog_question_survives_interleaved_report_and_reload(panel, proposals):
    draft = start(panel, proposals)
    request = draft['task']
    report = send(panel, 'Espera, primero decime cuánto vendí hoy', 'report', request)
    assert report.json()['salesReport']
    paused, = panel.get(MARKET + '/conversation').json()['pendingTasks']
    assert paused['status'] == 'paused' and paused['id'] == request['id']
    assert send(panel, PRICES, 'stale', request).status_code == 409
    resumed = send(panel, 'Volvamos a mis productos', 'resume', paused, 'resume').json()
    assert resumed['catalogDraft'] == draft['catalogDraft']
    proposals.append(shared_prices())
    final = send(panel, PRICES, 'complete', resumed['task']).json()
    assert len(final['tasks']) == 3 and final['pendingTasks'] == []


def test_cancel_discards_every_row_and_rejects_a_late_reply(panel, proposals):
    before = counts(panel)
    draft = start(panel, proposals)
    result = send(panel, 'Cancelar', 'cancel', draft['task'], 'cancel').json()
    assert result['task']['status'] == 'cancelled' and result['pendingTasks'] == []
    assert send(panel, PRICES, 'late', draft['task']).status_code == 409
    assert counts(panel) == before


def test_partial_answers_preserve_cost_and_apply_a_different_price_to_each_item(panel, proposals):
    before = counts(panel)
    draft = start(panel, proposals)
    proposals.append([patch(i, cost='18,50') for i in (1, 2, 3)])
    partial = send(panel, 'Todos me cuestan 18,50 Bs por unidad', 'cost', draft['task']).json()
    assert partial['task']['status'] == 'waiting' and counts(panel) == before
    assert all(row['cost'] == 18.5 and row['stock'] == 12 and row.get('price') is None
               for row in partial['catalogDraft']['items'])
    proposals.append([patch(3, price='28'), patch(1, price='26'), patch(2, price='27')])
    text = 'A la venta, La Española a 28, San Gabriel a 26 y Pan Casero a 27.'
    result = send(panel, text, 'prices', partial['task']).json()
    actual = {t['result']['product']['name']: t['result']['product']['price'] for t in result['tasks']}
    assert actual == {p['name']: n for n, p in enumerate(draft['catalogDraft']['items'], 26)}


def test_complete_order_streams_real_subtasks_without_a_confirmation(panel, proposals):
    text = ('Necesito dar de alta dos productos nuevos. Jabón Lima, 4 unidades, costo 2, precio 6. '
            'Jabón Almendra, 8 unidades, costo 3, precio 7.')
    proposals.append([
        patch(name='Jabón Lima', stock='4', cost='2', price='6'),
        patch(name='Jabón Almendra', stock='8', cost='3', price='7'),
    ])
    events = frames(panel.post(MARKET + '/commands', json={'text': text, 'requestId': 'now'}, headers=HEADERS))
    assert events[-1]['type'] == 'result', events[-1]
    result = events[-1]['result']
    assert not result['pendingTasks'] and not result.get('clarification')
    products = [r['result']['product'] for r in result['tasks']]
    assert {(p['name'], p['stock'], p['cost'], p['price']) for p in products} == {
        ('Jabón Lima', 4, 2, 6), ('Jabón Almendra', 8, 3, 7),
    }
    workers = {e['task']['worker'] for e in events[:-1]
               if e.get('task', {}).get('tool') == 'create' and e['task']['phase'] == 'delivered'}
    assert len(workers) == 2 and workers == {t['worker'] for t in result['tasks']}


def test_model_cannot_invent_prices_to_skip_a_question(panel, proposals):
    before = counts(panel)
    proposals.append([p.model_copy(update={'price': '29', 'cost': '21'}) for p in panetones()])
    response = send(panel, ORDER, 'invented')
    assert counts(panel) == before
    assert response.status_code in {200, 422}
    assert not response.json().get('tasks')
    for item in response.json().get('catalogDraft', {}).get('items', []):
        assert item.get('price') is None and item.get('cost') is None


@pytest.mark.parametrize(('request_text', 'stock_guess'), [
    ('Agrega 2 nuevos productos, Jabón Lima y Jabón Menta.', '2'),
    ('Agrega dos tipos de productos, Jabón Lima y Jabón Menta.', 'dos'),
    ('Agrega los productos nuevos Jabón Lima y Jabón Menta. Tengo 24 unidades en total.', '24'),
    ('Agrega los productos nuevos Jabón Lima y Jabón Menta. En total tengo 24 unidades.', '24'),
])
def test_product_count_or_combined_stock_is_not_a_per_item_quantity(panel, proposals, request_text, stock_guess):
    before = counts(panel)
    proposals.append([patch(name=name, stock=stock_guess, price='20', cost='12')
                      for name in ('Jabón Lima', 'Jabón Menta')])
    result = send(panel, request_text + ' Ambos con costo 12 y precio de venta 20.', 'ambiguous')
    assert counts(panel) == before
    result.raise_for_status()
    draft = result.json()['catalogDraft']
    assert 'stock' in draft['missing']
    assert len(draft['items']) == 2 and all(item.get('stock') is None for item in draft['items'])


def test_duplicate_created_in_another_tab_blocks_the_whole_order(panel, proposals):
    draft = start(panel, proposals)
    existing = draft['catalogDraft']['items'][1]['name']
    panel.post(MARKET + '/products', json={
        'name': existing, 'sku': 'OTRO-2', 'stock': 4, 'price': 12, 'cost': 5,
        'category': 'Panadería', 'minStock': 0,
    }).raise_for_status()
    before = counts(panel)
    proposals.append(shared_prices())
    assert send(panel, PRICES, 'conflict', draft['task']).status_code == 409
    assert counts(panel) == before
    assert panel.get(MARKET + '/conversation').json()['pendingTasks'] == [draft['task']]


def test_second_insert_failure_reverts_rows_stock_and_audit(panel, proposals, monkeypatch):
    draft = start(panel, proposals)
    before = counts(panel)
    real = inventario.add_product
    attempts = []

    def fail_second(ctx, data, steps):
        attempts.append(data.name)
        if len(attempts) == 2:
            raise HTTPException(409, 'Fallo simulado')
        return real(ctx, data, steps)

    monkeypatch.setattr(inventario, 'add_product', fail_second)
    proposals.append(shared_prices())
    assert send(panel, PRICES, 'failed', draft['task']).status_code == 409
    assert len(attempts) == 2 and counts(panel) == before
    assert panel.get(MARKET + '/conversation').json()['pendingTasks'] == [draft['task']]


def test_permissions_checked_before_and_after_collecting_prices(panel, proposals):
    before = counts(panel)
    proposals.append(panetones())
    assert send(panel, ORDER, 'readonly', company=COFFEE).status_code == 403
    assert counts(panel) == before
    proposals.clear()
    task = start(panel, proposals)['task']
    assert send(panel, PRICES, 'foreign', task, company=COFFEE).status_code == 404
    panel.patch(MARKET + '/modules', json={'modules': ['audit']}).raise_for_status()
    assert send(panel, PRICES, 'revoked', task).status_code == 403
    assert send(panel, ORDER, 'order').status_code == 403
    history = panel.get(MARKET + '/conversation').json()
    assert not history['pendingTasks']
    assert all('catalogDraft' not in t.get('result', {}) for t in history['turns'])
