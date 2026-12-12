import json
from unittest.mock import Mock

from backend import ai
from backend.tests.test_ai import answer
from backend.tests.test_ai_commands import COFFEE, MARKET, panel


def test_owner_restock_sale_and_balance_in_context(panel, monkeypatch):
    decisions = iter([answer('in', sku='ABR-003', quantity=6),
                      answer('sale', sku='ABR-003', quantity=2),
                      answer('stock', sku='ABR-003')])
    monkeypatch.setattr(ai, 'completion', lambda *_: (ai.Decision.model_validate(next(decisions)), {}, 'test'))
    recent = []

    def send(text):
        request_id = f'owner-{len(recent)}'
        result = panel.post(MARKET + '/commands', json={
            'requestId': request_id, 'text': text, 'recentIds': recent}).json()
        recent.append(request_id)
        assert 'clarification' not in result, result
        return result

    opening = send('Aceite Fino')['product']['stock']
    received = send('me acaba de dejar el proveedor media docena mas de esas botellas, sumalas al inventario')
    assert received['product']['stock'] == opening + 6
    sold = send('acabo de vender un par de esas, anotamelo')
    assert sold['sale']['quantity'] == 2 and sold['sale']['total'] == 37
    assert f'Hay {opening + 4} unidades de Aceite Fino' in send('y cuantas me qdan ahora?')['message']


def test_product_turns_remember_facts_and_allow_followup(panel, monkeypatch):
    def product(**facts):
        partial = dict.fromkeys(ai.NewProduct.model_fields)
        return answer('create', newProduct={**partial, **facts})

    decisions = iter([product(name='Pepsi'), product(name='Pepsi'), product(stock=12),
                      product(price=8), product(cost=5), answer('stock'), answer('chat', question='De nada.')])
    def complete(_model, _key, context):
        turn = next(decisions)
        if turn['kind'] == 'stock':
            turn['sku'] = json.loads(context)['historial'][-1]['sku']
        return ai.Decision.model_validate(turn), {}, 'local-test'
    monkeypatch.setattr(ai, 'completion', complete)
    recent, pending = [], None
    def send(text):
        nonlocal pending
        key = f'test-{len(recent)}'
        result = panel.post(MARKET + '/commands', json={
            'text': text, 'recentIds': recent[-6:], 'clarification': pending, 'requestId': key}).json()
        recent.append(key)
        pending = result.get('clarification')
        return result
    for text in ['agrega pepsis a mi invenatios', 'pepsi es un nuevo producto']:
        assert 'unidades' in send(text)['message'] and pending['productDraft']['name'] == 'Pepsi'
    assert 'cuánto vendes' in send('doce')['message']
    assert 'costó' in send('ocho')['message']
    result = send('cinco')
    assert (result['product']['stock'], result['product']['price'], result['product']['cost']) == (12, 8, 5)
    assert send('¿Y cuántas quedan?')['view'] == result['view']
    assert send('Gracias')['interpreter']['outcome'] == 'chat' and not pending


def test_other_company_cannot_supply_conversation_memory(panel, monkeypatch):
    command = panel.post(MARKET + '/commands', json={'requestId': 'anterior', 'text': 'Consulta el stock de Coca-Cola'})
    assert command.status_code == 200
    provider = Mock(return_value=(None, 'Hola.', {'outcome': 'chat'}))
    monkeypatch.setattr(ai, 'interpret', provider)
    panel.post(COFFEE + '/commands', json={'requestId': 'otro', 'text': 'Hola', 'recentIds': ['anterior']}).raise_for_status()
    assert not provider.call_args.kwargs.get('recent')


def test_price_followup_retains_product_through_a_question(panel, monkeypatch):
    turns = iter([answer('clarify', question='¿A cuánto quieres vender el Aceite Fino?'),
                  answer('price', sku='ABR-003', price=21.5)])
    monkeypatch.setattr(ai, 'completion', lambda *_: (ai.Decision.model_validate(next(turns)), {}, 'test'))
    found = panel.post(MARKET + '/commands', json={'text': 'aceite fino', 'requestId': 'ficha'}).json()
    assert found['product']['sku'] == 'ABR-003'
    asked = panel.post(MARKET + '/commands', json={
        'text': 'quiero cambiar su precio', 'requestId': 'precio', 'recentIds': ['ficha']}).json()
    assert 'clarification' in asked
    updated = panel.post(MARKET + '/commands', json={
        'text': 'a 21,50 porfa', 'requestId': 'valor', 'recentIds': ['ficha', 'precio'],
        'clarification': asked['clarification']}).json()
    assert updated.get('product', {}).get('price') == 21.5, updated
    assert updated['product']['sku'] == found['product']['sku']


def test_product_can_give_three_values_in_one_reply():
    partial = dict.fromkeys(ai.NewProduct.model_fields)
    decision = ai.Decision.model_validate(answer('create', newProduct={
        **partial, 'name': 'Néctar de tumbo', 'stock': 12, 'price': 8, 'cost': 5}))
    intent, question, _ = ai.product_conversation(decision,
        'Tengo doce unidades, vendo cada una a ocho y me costó cinco.',
        {'original': 'Néctar de tumbo', 'productDraft': {'name': 'Néctar de tumbo'},
         'question': '¿Con cuántas unidades empiezas?'}, [])
    assert intent is not None, question
    assert (intent.new_product.price, intent.new_product.cost, intent.new_product.stock) == (8, 5, 12)


def test_lookup_distinguishes_another_oil_from_an_existing_brand(panel):
    def find(text, key):
        return panel.post(MARKET + '/commands', json={'text': text, 'requestId': key}).json()

    missing = find('¿Hay aceite de coco?', 'coco')
    assert missing.get('pendingTool') == {'kind': 'create_offer', 'name': 'aceite de coco'}, missing
    assert 'product' not in missing
    match = find('¿Hay aceitte fino en la tienda?', 'fino')
    assert match['product']['sku'] == 'ABR-003'


def test_stock_count_from_chat_checks_real_saldo_and_ignores_hypothetical(panel, monkeypatch):
    decision = ai.Decision.model_validate(answer('stock_set', sku='ABR-003', quantity=0))
    monkeypatch.setattr(ai, 'completion', lambda *_: (decision, {}, 'test'))
    def send(text, rid):
        return panel.post(MARKET + '/commands', json={'text': text, 'requestId': rid}).json()

    pending = send('¿Cómo hago para ajustar el Aceite Fino a cero?', 'solo-consulta')
    assert 'stockCount' not in pending and 'clarification' in pending
    assert send('Aceite Fino', 'consulta')['product']['stock'] == 7
    counted = send('Al contar el Aceite Fino me salieron cero, corrige el inventario', 'conteo')
    assert counted['stockCount']['delta'] == -7 and counted['stockCount']['quantity'] == 0


def test_cancel_with_everyday_phrasing_ends_a_pending_draft(panel):
    offer = panel.post(MARKET + '/commands', json={
        'text':'¿Hay limonada de anís?', 'requestId':'limonada'}).json()
    cancelled = panel.post(MARKET + '/commands', json={'requestId':'cancelar',
        'text':'dejalo nomas, lo vemos otro dia', 'clarification':offer['clarification']}).json()
    assert cancelled['interpreter']['outcome'] == 'cancel' and 'clarification' not in cancelled


def test_chat_displays_tools_the_current_person_can_use(panel, monkeypatch):
    monkeypatch.setattr(ai, 'interpret', lambda *_: (None, '¿En qué te ayudo?', {'outcome':'chat'}))
    for company, can_create in [(MARKET, True), (COFFEE, False)]:
        response = panel.post(company + '/commands', json={'text':'¿Qué puedes hacer por mí?', 'requestId':'ayuda'}).json()
        buttons = {a['capability'] for a in response['actions']}
        assert 'catalog' in buttons and ('create' in buttons) == can_create
        supported = {t['name'] for t in panel.get(company + '/tools').json()['tools']}
        assert buttons <= supported
