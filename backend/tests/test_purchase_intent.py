"""Purchase interpretation, distinct units of measure and cross-turn validation."""
import json

import httpx
import pytest

from backend import ai
from backend.purchase_intent import interpret_purchase
from backend.seed import MARKET
from backend.tests.test_ai import CATALOG as PRODUCTS, answer, provider, reply


CATALOG = [*PRODUCTS, {'name': 'Aceite Fino', 'sku': 'ABR-003'}]
ALLOWED = ['purchase', 'in', 'out', 'sale']
STORE = [{'name': name, 'sku': sku} for name, sku, *_ in MARKET]
ORDER = 'okey hoy compre 10 cajas aceites fino entonces agregalos los compre a 7.5 por unidad'


@pytest.fixture(autouse=True)
def isolated_network(monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'private-fixture')
    monkeypatch.setattr(httpx, 'post', lambda *_a, **_kw: pytest.fail('No se esperaba una petición de red.'))


def resolve(*turns, allowed=ALLOWED, model=None):
    draft = None
    for index, text in enumerate(turns):
        result = interpret_purchase(text, CATALOG, allowed, draft, model=model)
        assert result, text
        intent, question, meta = result
        if index < len(turns) - 1:
            assert not intent and question and 'purchaseDraft' in meta, result
            draft = json.loads(json.dumps(meta['purchaseDraft']))
    return result


@pytest.mark.parametrize('reply_text', [
    '12', 'Doce', 'trae 12 unidades', 'cada caja de aceite fino trae 12 unidades',
    'cada una trae doce', '12 por caja', 'de a 12', 'una docena', 'son 120 unidades en total',
])
def test_real_purchase_only_asks_for_the_missing_pack_size(reply_text):
    _, question, meta = resolve(ORDER, model='no-network')
    assert question == '¿Cuántas unidades trae cada caja de Aceite Fino?'
    assert meta['purchaseDraft'] == dict(kind='purchase', sku='ABR-003', warehouse='Principal',
        packCount=10, packName='caja', costCents=750, costBasis='unit', missing='packSize')
    intent, _, meta = resolve(ORDER, reply_text)
    assert (intent.kind, intent.product, intent.quantity) == ('purchase', 'abr-003', 120)
    assert intent.args == dict(packCount=10, packSize=12, packName='caja', totalCents=90000, warehouse='Principal')
    assert meta['decision']['quantity'] == 120
    assert interpret_purchase(ORDER, CATALOG, ALLOWED, recent=[{'sku':'ABR-003', 'quantity':120}])[2]['purchaseDraft']['missing'] == 'packSize'


@pytest.mark.parametrize('turns,units,cents', [
    (['Compré 10 cajas de 12 Aceite Fino a 90 Bs por caja'], 120, 90000),
    (['compré diez cajas de aceite fino, pagué 900 en total', '12'], 120, 90000),
    (['conpre 10 cjas de aciete fino a siete con cincuenta por unidad', 'doce'], 120, 90000),
    (['Compré tres paquetes de Leche PIL de seis unidades a Bs 30 el paquete'], 18, 9000),
    (['compré 2 cajas de Leche PIL', 'eran tres cajas, perdón', 'traen seis', '30 por caja'], 18, 9000),
    (['Compré 2 cajas de Aceite Fino a 30 Bs', 'son 5 por caja', 'por caja'], 10, 6000),
    (['Compré 2 cajas de Aceite Fino a 30 Bs', 'son 5 por caja', 'era por caja'], 10, 6000),
    (['Compré dos docenas de leches por 100 Bs'], 24, 10000),
    (['Compré una docena y media de leches por 100 Bs'], 18, 10000),
    (['Compré 2 cajas de Aceite Fino de 5 unidades', 'a 7,55 la unidad'], 10, 7550),
    (['Compré 2 cajas de Aceite Fino', 'son 5 por caja a 7,55 la unidad'], 10, 7550),
    (['Compré 20 botellas de aceite a 7 con 50'], 20, 15000),
    (['compré un par de leches por Bs 12'], 2, 1200),
    (['Compré una caja de ABR-003', 'tres', '90 en total'], 3, 9000),
    (['Compré 2 fardos de Coca-Cola, 10 Bs por fardo', 'traen 3 cada uno'], 6, 2000),
    (['Registrá la compra de 2 paquetes de 12 Coca-Colas a 90 el paquete'], 24, 18000),
])
def test_multiple_cost_bases_and_corrections(turns, units, cents):
    intent, question, meta = resolve(*turns)
    assert intent and intent.kind == 'purchase' and intent.quantity == units, (question, meta)
    assert intent.args['totalCents'] == cents


def test_warehouse_and_ambiguity():
    i, _, _ = resolve('Compré 2 cajas x12 de Leche PIL a Bs 90 por caja en el almacén Norte')
    assert (i.args['warehouse'], i.quantity, i.args['totalCents']) == ('Norte', 24, 18000)
    assert resolve('Compré 2 cajas de 12 leches a 20 Bs')[2]['purchaseDraft']['missing'] == 'costBasis'
    assert resolve('Compré 2 cajas de Aceite Fino', '12')[2]['purchaseDraft']['missing'] == 'costCents'


@pytest.mark.parametrize('turns,kind,units', [
    (['Me llegaron dos cajas de Coca-Cola', 'de a 12'], 'in', 24),
    (['Ingresa tres paquetes de seis Coca-Colas'], 'in', 18),
    (['Recibí una caja de Leche PIL', 'una docena'], 'in', 12),
    (['Se rompieron un par de leches'], 'out', 2),
    (['Me compraron dos cajas de Leche PIL', '6'], 'sale', 12),
    (['Vendí 3 packs de 6 Leche PIL'], 'sale', 18),
    (['retira dos cajas de 6 leches'], 'out', 12),
])
def test_movements_use_conversion_without_purchase(turns, kind, units):
    intent, question, _ = resolve(*turns)
    assert (intent.kind, intent.quantity, intent.args) == (kind, units, None), question


@pytest.mark.parametrize('phrase', [
    '¿Cuánto costaría comprar diez cajas de aceite?', 'me compraron cinco cocas', 'recibí 3 Coca-Colas',
    'Si compro una caja de aceite a 7.50', 'me llegaron treinta y dos Coca-Colas',
    'No registres la compra de 40 leches a 5', '¿A cuánto compré el aceite?',
    'Necesito que me compre 10 cajas de 12 leches a 9 bs la unidad',
    'Compra 2 cajas de leche por 50 si hay fondos',
    'quiero que compre 2 cajas de aceite a Bs 10 la unidad', 'se rompieron dos leches o tres',
])
def test_unrelated_and_unclear_requests_are_not_writes(phrase):
    result = interpret_purchase(phrase, CATALOG, ALLOWED)
    assert result is None or result[0] is None


@pytest.mark.parametrize('reply_text', ['-4', '0', '1.2', '1000001', 'son 121 unidades en total', '12 o 14'])
def test_invalid_answers_never_replace_a_known_field(reply_text):
    _, _, meta = resolve(ORDER)
    result = interpret_purchase(reply_text, CATALOG, ALLOWED, meta['purchaseDraft'])
    assert not result or not result[0]
    if result:
        assert result[2]['purchaseDraft'] == meta['purchaseDraft']


def test_unknown_and_ambiguous_identifiers_and_insufficient_permissions():
    assert resolve('Compré dos cajas de Limonada, Bs 35 por caja')[2]['purchaseDraft']['missing'] == 'sku'
    assert resolve('Compré una caja de Aceite Fino y otra de Leche PIL')[0] is None
    assert resolve('Compré 4 leches a 9', allowed=['in'])[2]['decision']['reason'] == 'permission'


def test_provider_has_to_ground_its_slots(monkeypatch):
    slots = dict(countText='dos', sizeText='6', costText='90', costBasis='pack')
    responses = [answer('purchase', sku='LAC-005', purchaseInput=fields)
                 for fields in (slots, dict(slots, sizeText='11'), dict(slots, costBasis='unit'))]
    calls = provider(monkeypatch, *(reply(response) for response in responses))
    text = 'Compré dos cajas de 6 leches a 90 Bs por caja'
    intent, _, meta = ai.interpret(text, CATALOG, ALLOWED)
    assert intent.quantity == 12 and intent.args['totalCents'] == 18000
    assert meta['source'] == 'openrouter' and meta['decision']['quantity'] == 12
    assert 'private-fixture' not in str(meta)
    schema = calls[0][1]['json']['response_format']['json_schema']['schema']
    assert 'purchaseInput' in schema['required']
    for _ in range(2):
        refused, question, meta = ai.interpret(text, CATALOG, ALLOWED)
        assert not refused and question and meta['decision']['reason']


def test_old_model_cannot_turn_twelve_per_box_into_twelve_total(monkeypatch):
    provider(monkeypatch, reply(answer('in', sku='ABR-003', quantity=12)),
             reply(answer('purchase', sku='ABR-003', quantity=120)))
    original = {'original':ORDER, 'question':'¿Cuántas unidades trae cada caja?'}
    refused, question, meta = ai.interpret('12', CATALOG, ALLOWED, original)
    assert not refused and question and meta['decision']['reason'] == 'unverified_movement'
    checked, _, _ = ai.interpret('12', CATALOG, ALLOWED, original)
    assert checked.quantity == 120


def test_assistant_may_classify_only_literal_numbers(monkeypatch):
    slots = {'countText':'dos', 'sizeText':'6', 'costText':'90', 'costBasis':'pack'}
    calls = provider(monkeypatch, reply(slots), reply(dict(slots, sizeText='60')))
    text = 'Compré dos cajas de Leche PIL, adentro iban 6 leches y pagué 90 Bs por caja'
    intent, _, meta = resolve(text, model='local-stub')
    assert intent.quantity == 12 and intent.args['totalCents'] == 18000
    assert meta['source'] == 'openrouter' and meta['model'] == 'local-stub'
    assert 'private-fixture' not in str(calls[0][1]['json'])
    assert resolve(text, model='local-stub')[0] is None


@pytest.mark.parametrize('request_text,clarification,sku,quantity,total', [
    ('Anotá que compré 6 cajas de agua mineral por Bs 3,35 cada unidad.',
     '12', 'beb-007', 72, 24120),
    ('Antes de cerrar anotame la compra de 8 cajas de aceite Fino. En la factura figura Bs 13,75 por unidad.',
     'Perdón, son 7 cajas en realidad, de 12 unidades cada una.', 'abr-003', 84, 115500),
    ('Ya me llegó el pedido del distribuidor. Compré 3 cajas de leche PIL, cada unidad me costó Bs 5,40. Anotalo en Principal.',
     'Revisé la etiqueta, vienen 24 en cada caja.', 'lac-005', 72, 38880),
    ('Acabo de comprar 7 cajas de chocolate amargo de 10 unidades cada una, pagué 14,75 Bs por unidad. Registrá la compra porfa.',
     None, 'dul-008', 70, 103250),
    ('Acabo de comprar 7 cajas de chocolate amargo de 10 unidades cada una, pagué 14,75 Bs por unidad.',
     None, 'dul-008', 70, 103250),
    ('Me olvidaba, compré 6 cajas de café de los Yungas a Bs 31,25 por unidad. Sumalas a la tienda.',
     '8 unidades trae cada una', 'caf-004', 48, 150000),
])
def test_receiving_orders_in_natural_language(request_text, clarification, sku, quantity, total):
    intent, question, meta = interpret_purchase(request_text, STORE, ALLOWED)
    if clarification:
        assert not intent and meta['purchaseDraft']['missing'] == 'packSize', (question, meta)
        intent, question, meta = interpret_purchase(clarification, STORE, ALLOWED, meta['purchaseDraft'])
    assert intent and (intent.kind, intent.product, intent.quantity) == ('purchase', sku, quantity), (question, meta)
    assert intent.args['totalCents'] == total


@pytest.mark.parametrize('text', [
    'Decime qué compré ayer', 'Quiero que compre 3 cajas de leche de 12 a 6 Bs cada unidad',
    'Olvida la compra de 2 cajas de 6 leches a 10 por caja',
    'Antes de registrar la compra de 6 cajas de leche, consulta el costo',
])
def test_purchase_queries_are_not_executed(text):
    assert interpret_purchase(text, STORE, ALLOWED) is None


def test_unknown_product_variety_is_not_a_match():
    text = 'Compré dos botellas de aceite de coco a 8 bs por unidad'
    intent, _, meta = interpret_purchase(text, STORE, ALLOWED, recent=[{'sku':'ABR-003'}])
    assert not intent and 'subjectSku' not in meta and meta['purchaseDraft']['missing'] == 'sku'
    updated = [*STORE, {'name':'Aceite de coco', 'sku':'OIL-9'}]
    assert interpret_purchase(text, updated, ALLOWED)[0].product == 'oil-9'


def test_repeated_damage_count_is_a_single_loss():
    intent, _, _ = interpret_purchase(
        'Dos vinieron bien golpeadas. Descontá 2 unidades de agua mineral por merma.', STORE, ALLOWED)
    assert intent.kind == 'out' and intent.quantity == 2
    assert not interpret_purchase('Dos vinieron golpeadas. Descontá 3 unidades de agua mineral por merma.', STORE, ALLOWED)[0]


@pytest.mark.parametrize('text', [
    'De la feria traje 5 cajas de arroz grano de oro, compré a Bs 9,35 la unidad. Ingresalo en Principal.',
    'Trajimos 5 cajas de arroz grano de oro a Bs 9,35 por unidad.',
])
def test_costed_delivery_and_destination(text):
    _, _, meta = interpret_purchase(text, STORE, ALLOWED)
    assert meta['purchaseDraft']['missing'] == 'packSize'
    intent, _, _ = interpret_purchase('Acá dice 10 unidades por caja.', STORE, ALLOWED, meta['purchaseDraft'])
    assert (intent.kind, intent.product, intent.quantity) == ('purchase', 'abr-002', 50)
    assert intent.args['totalCents'] == 46750 and intent.args['warehouse'] == 'Principal'


@pytest.mark.parametrize('answer_text', ['Son 8 paquetes en cada caja.', 'Cada caja trae ocho paquetes.',
                                         '8 paquetes por caja', '8 paquetes cada una'])
def test_counting_saleable_packages(answer_text):
    _, _, meta = interpret_purchase(
        'Compré 4 cajas de café de los Yungas para la tienda, el costo fue de Bs 29,80 por unidad.', STORE, ALLOWED)
    intent, _, _ = interpret_purchase(answer_text, STORE, ALLOWED, meta['purchaseDraft'])
    assert (intent.kind, intent.product, intent.quantity) == ('purchase', 'caf-004', 32)
    assert intent.args == dict(packName='caja', packCount=4, packSize=8, warehouse='Principal', totalCents=95360)


@pytest.mark.parametrize('answer_text', [
    '8 paquetes de 12 por caja', 'Cada caja trae 8 paquetes de 10 unidades', '8 bultos por caja',
    '8 paquetes', 'Cada caja trae 8 paquetes, cada paquete tiene 2 unidades',
])
def test_ambiguous_nested_packages_stay_pending(answer_text):
    _, _, meta = interpret_purchase(ORDER, STORE, ALLOWED)
    intent, _, new = interpret_purchase(answer_text, STORE, ALLOWED, meta['purchaseDraft'])
    assert not intent and new['purchaseDraft'] == meta['purchaseDraft']


@pytest.mark.parametrize('text,units', [
    ('Acá en caja vendimos 11 Coca-Colas a la junta de vecinos. Anotalo como venta de hoy.', 11),
    ('En la caja registradora vendí 4 Coca-Colas', 4),
    ('Vendimos en caja 2 cajas de 6 Coca-Colas', 12),
])
def test_cash_register_is_not_a_pack(text, units):
    intent, _, _ = interpret_purchase(text, STORE, ALLOWED)
    assert (intent.kind, intent.product, intent.quantity) == ('sale', 'beb-001', units)


def test_same_damaged_items_reported_before_withdrawal():
    text = 'Cuatro de esas botellas han llegado rajadas, descontá 4 de Aceite Fino como pérdida.'
    intent, _, _ = interpret_purchase(text, STORE, ALLOWED)
    assert (intent.kind, intent.product, intent.quantity) == ('out', 'abr-003', 4)
    assert interpret_purchase(text.replace('4 de', '3 de'), STORE, ALLOWED)[0] is None

