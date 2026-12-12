import pytest

from backend.quote_request import parse_quote
from backend.seed import MARKET as MARKET_PRODUCTS
from backend.tests.test_core import COFFEE, MARKET, client, post_command


PAIR = 'a como me sale el par de aseite fino?'
CATALOG = [{'name': row[0], 'sku': row[1]} for row in MARKET_PRODUCTS]


def followup(client, text, company=MARKET, *, recent=('par',), key='presupuesto'):
    return client.post(company + '/commands', json={
        'text': text, 'requestId': key, 'recentIds': recent,
    })


def business_state(client, company):
    dashboard = client.get(company + '/dashboard').json()
    return dashboard['products'], dashboard['sales']


def test_quoted_order_then_budget_does_not_register_sale(client):
    before = business_state(client, MARKET)
    quote = post_command(client,
        'Para una kermés me piden 14 aguas minerales, ¿cuánto tendrían que pagar al precio de venta?',
        'par').json()['quote']
    assert (quote['sku'], quote['quantity'], quote['total']) == ('BEB-007', 14, 84)
    checked = followup(client, '¿Y alcanzaría con 80 bolivianos para las mismas 14?').json()['quote']
    assert (checked['sku'], checked['quantity'], checked['basis'], checked['budget'], checked['balance']) == (
        'BEB-007', 14, 'sale', 80, -4)
    assert business_state(client, MARKET) == before


def test_restock_quote_then_retail_with_demonstrative_quantity(client):
    before = business_state(client, MARKET)
    quote = post_command(client,
        '¿A cuánto me sale reponer 6 unidades de arroz grano de oro al costo de la tienda?',
        'par').json()['quote']
    assert (quote['sku'], quote['quantity'], quote['basis'], quote['total']) == ('ABR-002', 6, 'cost', 58.8)
    retail = followup(client, '¿Y esas seis a precio de venta cuánto salen?').json()['quote']
    assert (retail['sku'], retail['quantity'], retail['basis'], retail['total']) == ('ABR-002', 6, 'sale', 87)
    assert business_state(client, MARKET) == before


@pytest.mark.parametrize('question,sku,quantity', [
    ('Una vecina me pregunta a cuanto salen 5 unidaddes de lece pil, me hacés la cotización?', 'lac-005', 5),
    ('Un cliente nos consulta cuánto cuestan doce unidades de Aceite Fino', 'abr-003', 12),
    ('Para el evento nos solicitan tres chocolates amargos, ¿cuánto deben pagar?', 'dul-008', 3),
    ('Me piden una docena de aguas minerales, ¿cuánto cuestan?', 'beb-007', 12),
])
def test_relayed_price_question_keeps_only_the_item_count(question, sku, quantity):
    intent, _, _ = parse_quote(question, CATALOG)
    assert intent and (intent.kind, intent.product, intent.quantity) == ('quote', sku, quantity)


@pytest.mark.parametrize('question', [
    'Me piden tres aguas minerales y dos chocolates, ¿cuánto deben pagar?',
    'Registra la venta de cinco aguas minerales, ¿cuánto deben pagar?',
    'Una vecina me pregunta cuánto salen 5 unidades de leche marca desconocida',
    'Me piden una docena de aguas minerales',
    '¿Y esas seis a precio de venta cuánto salen?',
])
def test_relayed_question_never_guesses_a_sale_or_product(question):
    intent, _, _ = parse_quote(question, CATALOG)
    assert intent is None


@pytest.mark.parametrize('question,quantity,total,budget,balance', [
    ('y me alcansa pa 3 con 50 bs?', 3, 55.50, 50, -5.50),
    ('¿y me alcanza para dos con 40 bolivianos?', 2, 37, 40, 3),
    ('¿me alcanza para dos con Bs 37?', 2, 37, 37, 0),
    ('¿me alcanza para 2 con 37,25 bs?', 2, 37, 37.25, 0.25),
    ('¿y me alcanza con 40 bs?', 2, 37, 40, 3),
])
def test_pair_then_affordability_uses_recent_quote(client, question, quantity, total, budget, balance):
    before = business_state(client, MARKET)
    pair = post_command(client, PAIR, 'par')
    assert pair.status_code == 200, pair.text
    quote = pair.json()['quote']
    assert (quote['sku'], quote['quantity'], quote['unitPrice'], quote['total']) == ('ABR-003', 2, 18.50, 37)

    reply = followup(client, question)
    assert reply.status_code == 200, reply.text
    quote = reply.json()['quote']
    assert (quote['sku'], quote['quantity'], quote['unitPrice'], quote['total']) == (
        'ABR-003', quantity, 18.50, total)
    assert (quote['budget'], quote['balance']) == (budget, balance)
    assert business_state(client, MARKET) == before


def test_viewer_can_request_quote_and_ambiguous_product_needs_clarification(client):
    before = business_state(client, COFFEE)
    response = post_command(client, '¿A cómo me sale el par de cuñapés?', 'visor', COFFEE)
    assert response.status_code == 200, response.text
    quote = response.json()['quote']
    assert (quote['sku'], quote['quantity'], quote['total']) == ('PAN-001', 2, 15)

    ambiguous = post_command(client, '¿A cómo me sale el par de cafés?', 'ambiguo', COFFEE)
    assert ambiguous.status_code == 200, ambiguous.text
    assert 'clarification' in ambiguous.json() and 'quote' not in ambiguous.json()
    assert business_state(client, COFFEE) == before


def test_switching_product_keeps_quote_but_changing_topic_clears_it(client):
    before = business_state(client, MARKET)
    post_command(client, PAIR, 'par').raise_for_status()
    followup(client, 'y me alcansa pa 3 con 50 bs?').raise_for_status()
    recent = ['par', 'presupuesto']
    switched = followup(client, 'mejor de Coca-Cola', recent=recent, key='cambio').json()['quote']
    assert (switched['sku'], switched['quantity'], switched['budget'], switched['balance']) == (
        'BEB-001', 3, 50, 24.50)

    report = followup(client, 'Resume las ventas de hoy', recent=[*recent, 'cambio'], key='resumen')
    assert report.json()['interpreter']['operation'] == 'summary'
    later = followup(client, 'y me alcanza para 3 con 50 bs?', recent=[*recent, 'cambio', 'resumen'], key='luego')
    assert later.status_code == 200, later.text
    assert 'clarification' in later.json() and 'quote' not in later.json()
    assert business_state(client, MARKET) == before


def test_foreign_quote_cannot_supply_product_for_followup(client):
    pair = post_command(client, PAIR, 'par')
    assert pair.status_code == 200, pair.text
    before = business_state(client, COFFEE)
    reply = followup(client, 'y me alcansa pa 3 con 50 bs?', COFFEE)
    assert reply.status_code == 200, reply.text
    assert 'clarification' in reply.json() and 'quote' not in reply.json()
    assert 'Aceite Fino' not in reply.text
    assert business_state(client, COFFEE) == before


@pytest.mark.parametrize('request_text, sku, total', [
    ('y si pido otras diez al proveedor me alcanza con 50 bs?', 'LAC-005', 56),
    ('me alcansa con 50 bs para reponer otras 10 unidades mas?', 'LAC-005', 56),
    ('me alcanza con 50 bs para reponer otros dos de Aceite Fino?', 'ABR-003', 27.8),
])
def test_additional_units_after_a_delivery(client, request_text, sku, total):
    post_command(client, 'Ingresa una docena de Leche PIL', 'par').raise_for_status()
    before = business_state(client, MARKET)
    result = followup(client, request_text).json()
    assert 'quote' in result, result
    assert result['quote']['sku'] == sku
    assert result['quote']['total'] == total
    assert result['quote']['basis'] == 'cost'
    changed = followup(client, 'y con 60?', recent=['presupuesto'], key='sube').json()['quote']
    assert changed['balance'] == round(60 - total, 2)
    assert business_state(client, MARKET) == before


@pytest.mark.parametrize('message', [
    '¿Me alcanza para reponer tres con 50 bs?',
    'si le pido al proveedor 3 de esas para reponer, me alcansa con 50 bs al costo?',
])
def test_owner_replenishment_uses_current_cost_until_switching_to_retail(client, message):
    before = business_state(client, MARKET)
    post_command(client, 'Aceite Fino', 'par').raise_for_status()
    order = followup(client, message).json()['quote']
    assert (order['basis'], order['unitPrice'], order['total'], order['balance']) == ('cost', 13.9, 41.7, 8.3)
    changed = followup(client, 'y si tengo 40 bs?', recent=['presupuesto'], key='menos').json()['quote']
    assert (changed['quantity'], changed['balance']) == (3, -1.7)
    retail = followup(client, '¿y a precio de venta?', recent=['menos'], key='publico').json()['quote']
    assert (retail['basis'], retail['quantity'], retail['total'], retail['balance']) == ('sale', 3, 55.5, -15.5)
    again = followup(client, 'y si fueran los mismos tres pero al costo?', recent=['publico'], key='pedido').json()['quote']
    assert (again['sku'], again['basis'], again['quantity'], again['balance']) == ('ABR-003', 'cost', 3, -1.7)
    assert business_state(client, MARKET) == before
