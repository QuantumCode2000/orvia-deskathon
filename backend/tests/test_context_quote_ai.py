import json

import pytest

from backend import ai
from backend.tests.test_ai import CATALOG, answer, provider, reply


SKU = 'BEB-001'
PREVIOUS = {'mensaje': 'La cotización anterior', 'respuesta': 'Precio antiguo inventado: 7354.',
            'sku': SKU, 'operation': 'quote',
            'quote': {'sku': SKU, 'quantity': 4, 'budget': 60.50, 'unitPrice': 7354, 'total': 29416}}


def quote(sku=SKU, quantity=None, *, product=None, money=None, follow=False, compare=False):
    return answer('quote', sku=sku, quantity=quantity, quoteInput={
        'followUp': follow, 'checkBudget': compare, 'budgetText': money, 'productText': product})


def interpret(monkeypatch, text, decision, recent=None, allowed=('quote', 'sale')):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'mock')
    calls = provider(monkeypatch, reply(decision))
    intent, question, meta = ai.interpret(text, CATALOG, list(allowed), recent=recent)
    message = json.loads(calls[0][1]['json']['messages'][1]['content'])
    return intent, question, meta, message


@pytest.mark.parametrize('text,decision,sku,qty,cents', [
    ('Para media docena de coquitas, llevo en el bolsillo setenta bolivianos, ¿cubriría la cuenta?',
     quote(quantity=6, product='coquitas', money='setenta bolivianos', compare=True), SKU, 6, 7000),
    ('El tope que me dieron ahora es Bs 81,25. ¿Cómo quedaría la cuenta?',
     quote(money='Bs 81,25', follow=True, compare=True), SKU, 4, 8125),
    ('Hazme las cuentas esta vez para siete, porfa.',
     quote(quantity=7, follow=True, compare=True), SKU, 7, 6050),
    ('En vez de eso usaría Leche PIL para el pedido, manteniendo lo demás.',
     quote('LAC-005', product='Leche PIL', follow=True, compare=True), 'LAC-005', 4, 6050),
    ('Para los chicos llevaría un trío de cafés. ¿En cuánto quedaría?',
     quote('CAF-06', 3, product='cafés'), 'CAF-06', 3, None),
])
def test_quote_slots_and_ellipses(monkeypatch, text, decision, sku, qty, cents):
    intent, question, _, message = interpret(monkeypatch, text, decision, [PREVIOUS])
    assert intent and not question, question
    assert (intent.kind, intent.product, intent.quantity) == ('quote', sku.lower(), qty)
    assert (intent.args or {}).get('budget_cents') == cents
    assert message['historial'][-1]['quote'] == {'sku': SKU, 'quantity': 4, 'budget': 60.5}
    assert '7354' not in str(message)


@pytest.mark.parametrize('text,decision,recent', [
    ('Para tres coquitas con 20 bolivianos', quote(quantity=20, product='coquitas', money='tres', compare=True), None),
    ('Para tres coquitas con 20 bolivianos', quote(quantity=3, product='coquitas', money='80 bolivianos', compare=True), None),
    ('Para tres coquitas con 20 bolivianos', quote(quantity=1, product='coquitas', money='20 bolivianos', compare=True), None),
    ('Para tres coquitas con 20 bolivianos', quote(quantity=3, product='Leche PIL', money='20 bolivianos', compare=True), None),
    ('Para dos coquitas con Bs 12,345', quote(quantity=2, money='Bs 12,345', compare=True), None),
    ('Me quedan 30 bolivianos.', quote(quantity=9, money='30 bolivianos', follow=True, compare=True), [PREVIOUS]),
    ('Me quedan 30 bolivianos.', quote(money='30 bolivianos', follow=True, compare=True), []),
    ('Me quedan 30 bolivianos.', quote(money='30 bolivianos', follow=True, compare=True),
     [PREVIOUS, {'mensaje': 'Las ventas de hoy', 'operation': 'summary'}]),
    ('Para tres coquitas y tres leches, ¿cubriría la cuenta?', quote(quantity=3, product='coquitas'), None),
    ('¿Qué pagaría por dos botellas de leche de 3 litros?', quote('LAC-005', 2, product='leche'), None),
    ('Me daría para tres coquitas con 50 dólares?', quote(quantity=3, money='50 dólares', compare=True), None),
    ('¿Cubriría el gasto si llevo tres coquitas?', answer('sale', sku=SKU, quantity=3), [PREVIOUS]),
])
def test_unverified_or_changed_subject_requires_clarification(monkeypatch, text, decision, recent):
    intent, question, _, _ = interpret(monkeypatch, text, decision, recent)
    assert intent is None and question


def test_quote_permission_is_checked_before_carrying_context(monkeypatch):
    decision = quote(quantity=4, follow=True, compare=True)
    intent, question, meta, message = interpret(monkeypatch, '¿Y si llevo cuatro de esas?', decision, [PREVIOUS], ['stock'])
    assert intent is None and question and 'quoteDraft' not in meta
    assert '60.5' not in str(message)
