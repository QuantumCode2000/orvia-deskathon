import json

import httpx
import pytest
from fastapi import HTTPException

from backend import ai


CATALOG = [{'name': 'Coca-Cola', 'sku': 'BEB-001', 'privateField': 'oculto'},
           {'name': 'Leche PIL', 'sku': 'LAC-005'}, {'name': 'Café molido', 'sku': 'CAF-06'}]


def answer(kind, **fields):
    return {'kind': kind, 'sku': None, 'quantity': None, 'price': None,
            'newProduct': None, 'question': None, **fields}


def reply(decision):
    return httpx.Response(200, json={
        'choices': [{'message': {'content': json.dumps(decision)}, 'finish_reason': 'stop'}],
        'usage': {'prompt_tokens': 50, 'completion_tokens': 30, 'total_tokens': 80, 'cost': 0.00018},
    })


@pytest.fixture(autouse=True)
def isolated_network(monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test-local-only')
    monkeypatch.setenv('OPENROUTER_MODEL', 'primary')
    monkeypatch.setenv('OPENROUTER_FALLBACK_MODEL', 'fallback')
    def unexpected(*_args, **_kwargs):
        pytest.fail('El cliente debe utilizar el transporte simulado.')
    monkeypatch.setattr(httpx, 'post', unexpected)


def provider(monkeypatch, *responses):
    calls = []
    def fake(url, **kwargs):
        response = responses[len(calls)]
        calls.append((url, kwargs))
        if isinstance(response, BaseException):
            raise response
        return response
    monkeypatch.setattr(httpx, 'post', fake)
    return calls


@pytest.mark.parametrize(('text', 'kind', 'fields', 'qty'), [
    ('me compraron cinco cocas, anótalo', 'sale', {'sku': 'BEB-001', 'quantity': 5}, 5),
    ('Me acaban de comprar cinco Coca-Colas, anótalo por favor.', 'sale', {'sku': 'BEB-001', 'quantity': 5}, 5),
    ('Una clienta se llevó cinco Coca-Colas. Asienta esa venta, por favor.', 'sale', {'sku': 'BEB-001', 'quantity': 5}, 5),
    ('Le despaché tres Coca-Colas a un cliente', 'sale', {'sku': 'BEB-001', 'quantity': 3}, 3),
    ('me llegaron treinta y dos Coca-Colas', 'in', {'sku': 'BEB-001', 'quantity': 32}, 32),
    ('descuéntame dos leches de inventario', 'out', {'sku': 'LAC-005', 'quantity': 2}, 2),
    ('¿Cuánto costarían siete coquitas?', 'quote', {'sku': 'BEB-001', 'quantity': 7}, 7),
    ('¿A cómo está el café?', 'quote', {'sku': 'CAF-06', 'quantity': 1}, 1),
    ('¿Qué nos queda de café?', 'stock', {'sku': 'CAF-06'}, 0),
    ('¿Cómo anduvieron las ventas hoy?', 'summary', {}, 0),
    ('¿Qué andamos cortos de inventario?', 'low_stock', {}, 0),
    ('Déjame el café a 35,50 porfa', 'price', {'sku': 'CAF-06', 'price': 35.50}, 0),
])
def test_natural_language(monkeypatch, text, kind, fields, qty):
    calls = provider(monkeypatch, reply(answer(kind, **fields)))
    intent, question, metadata = ai.interpret(text, CATALOG, list(ai.KINDS))
    assert intent.kind == kind and intent.quantity == qty and not question
    if fields.get('sku'):
        assert intent.product == fields['sku'].lower()
    if kind == 'price':
        assert intent.price_cents == 3550
    assert metadata == {'provider': 'openrouter', 'model': 'primary', 'fallback': False,
                        'promptTokens': 50, 'completionTokens': 30, 'totalTokens': 80, 'cost': 0.00018}
    url, request = calls[0]
    assert url == 'https://openrouter.ai/api/v1/chat/completions' and request['follow_redirects'] is False
    assert request['json']['response_format']['json_schema']['strict'] is True
    assert request['json']['max_tokens'] <= 500
    assert 'oculto' not in str(request['json'])
    assert 'test-local-only' not in str(request['json']) and 'test-local-only' not in str(metadata)


@pytest.mark.parametrize(('text', 'decision', 'allowed'), [
    ('Vendí Coca-Colas', answer('sale', sku='BEB-001', quantity=2), ['sale']),
    ('Registra una venta de Coca-Cola', answer('sale', sku='BEB-001', quantity=1), ['sale']),
    ('Vendí Coca-Cola a un niño', answer('sale', sku='BEB-001', quantity=1), ['sale']),
    ('Cinco cocas por favor', answer('sale', sku='BEB-001', quantity=5), ['sale']),
    ('5 BEB-001', answer('sale', sku='BEB-001', quantity=5), ['sale']),
    ('Vendí Coca-Cola por Bs 12', answer('sale', sku='BEB-001', quantity=12), ['sale']),
    ('Vendí Coca-Cola de dos litros', answer('sale', sku='BEB-001', quantity=2), ['sale']),
    ('Vendí 3 Coca-Colas', answer('sale', sku='BEB-001', quantity=2), ['sale']),
    ('Vendí 3 Coca-Colas', answer('sale', sku='LAC-005', quantity=3), ['sale']),
    ('Vendí 3 Coca-Colas', answer('sale', sku='MISSING', quantity=3), ['sale']),
    ('Si vendo 3 Coca-Colas, ¿qué pasaría?', answer('sale', sku='BEB-001', quantity=3), ['sale']),
    ('No vendas 3 Coca-Colas', answer('sale', sku='BEB-001', quantity=3), ['sale']),
    ('¿Cuánto valen 3 Coca-Colas?', answer('sale', sku='BEB-001', quantity=3), ['sale']),
    ('Vendí 3 Coca-Colas y 3 leches', answer('sale', sku='BEB-001', quantity=3), ['sale']),
    ('Vendí 3 Coca-Colas y cambia el precio', answer('sale', sku='BEB-001', quantity=3), ['sale']),
    ('Registro venta de 3 Coca-Colas y una salida de 3 Coca-Colas', answer('sale', sku='BEB-001', quantity=3), ['sale']),
    ('Vendí 3 Coca-Colas', answer('sale', sku='BEB-001', quantity=3), ['stock']),
    ('cambia el precio de Coca-Cola a 12', answer('price', sku='BEB-001', price=10), ['price']),
])
def test_unsafe_or_unavailable_action_asks(monkeypatch, text, decision, allowed):
    provider(monkeypatch, reply(decision))
    result, question, _ = ai.interpret(text, CATALOG, allowed)
    assert result is None and question


def test_ambiguous_alias_and_full_longer_name(monkeypatch):
    catalog = [*CATALOG, {'name': 'Coca-Cola Zero', 'sku': 'BEB-004'}]
    provider(monkeypatch, reply(answer('sale', sku='BEB-001', quantity=3)),
             reply(answer('sale', sku='BEB-004', quantity=3)))
    assert ai.interpret('Vendí 3 cocas', catalog, ['sale'])[0] is None
    assert ai.interpret('Vendí 3 Coca-Cola Zero', catalog, ['sale'])[0].product == 'beb-004'


def test_clarification_and_grounding(monkeypatch):
    calls = provider(monkeypatch, reply(answer('clarify', sku='BEB-001', question='¿Cuántas unidades vendiste?')),
                     reply(answer('sale', sku='BEB-001', quantity=3)))
    original = 'Un cliente se llevó Coca-Colas. Asienta esa venta, por favor.'
    intent, question, _ = ai.interpret(original, CATALOG, ['sale'])
    assert intent is None
    intent, _, _ = ai.interpret('tres', CATALOG, ['sale'], {'original': original, 'question': question,
                                                           'extra': 'privado'})
    assert intent.quantity == 3
    message = json.loads(calls[1][1]['json']['messages'][1]['content'])
    assert message['aclaracion'] == {'original': original, 'question': question}
    assert 'privado' not in str(message)


def test_creation_requires_all_fields_grounded_and_bound(monkeypatch):
    item = {'name': 'Té verde', 'sku': 'TE-22', 'category': 'Infusiones', 'price': 12.50,
            'cost': 5, 'stock': 20, 'minStock': 3}
    correct = reply(answer('create', newProduct=item))
    swapped = reply(answer('create', newProduct={**item, 'stock': 3, 'minStock': 20}))
    provider(monkeypatch, correct, swapped)
    message = ('Da de alta Té verde SKU TE-22, categoría Infusiones, precio 12,50, '
               'costo 5, stock inicial 20 y mínimo 3')
    intent, _, _ = ai.interpret(message, CATALOG, ['create'])
    assert intent.new_product.sku == 'TE-22' and float(intent.new_product.price) == 12.50
    assert ai.interpret(message, CATALOG, ['create'])[0] is None


@pytest.mark.parametrize(('original', 'allowed_sale'), [
    ('Me compraron Coca-Cola. Anota la venta, falta que te diga cuántas unidades.', True),
    ('¿Cuántas unidades de Coca-Cola quedan?', False),
    ('No anotes la venta de Coca-Cola, falta que te diga cuántas unidades.', False),
])
def test_followup_quantity_for_a_reported_sale(monkeypatch, original, allowed_sale):
    provider(monkeypatch, reply(answer('sale', sku='BEB-001', quantity=3)))
    history = {'original': original, 'question': '¿Cuántas unidades?'}
    intent, _, _ = ai.interpret('Fueron tres unidades.', CATALOG, ['sale'], history)
    assert (intent is not None) == allowed_sale


def test_provider_fallback_and_config(monkeypatch):
    calls = provider(monkeypatch, httpx.Response(429), reply(answer('summary')))
    result, _, metadata = ai.interpret('¿Qué vendimos hoy?', CATALOG, ['summary'], model='elegido')
    assert result.kind == 'summary' and metadata['model'] == 'fallback' and metadata['fallback']
    assert [kwargs['json']['model'] for _, kwargs in calls] == ['elegido', 'fallback']


def test_luna_provider_failover_keeps_same_model_and_schema(monkeypatch):
    calls = provider(monkeypatch, reply(answer('summary')))
    ai.interpret('¿Qué vendimos hoy?', CATALOG, ['summary'], model='openai/gpt-6-luna')
    payload = calls[0][1]['json']
    assert payload['model'] == 'openai/gpt-6-luna'
    assert payload['provider'] == {'order':['openai', 'azure'], 'allow_fallbacks':True, 'require_parameters':True}
    assert payload['response_format']['json_schema']['strict'] and payload['reasoning'] == {'effort':'none'}


@pytest.mark.parametrize(('failure', 'status', 'error'), [
    (httpx.Response(401, text='sensible'), 503, 'credenciales'),
    (httpx.Response(402, text='sensible'), 503, 'crédito'),
    (httpx.ConnectError('sensible'), 503, 'conexión'),
    (httpx.ReadTimeout('sensible'), 503, 'tiempo'),
    (httpx.Response(400, text='sensible'), 502, 'modelo'),
    (reply(answer('sale', sku='BEB-001', quantity='3')), 502, 'inválida'),
    (reply(answer('summary', foo='sensible')), 502, 'inválida'),
    (reply(answer('sale', sku='BEB-001', quantity=2, price=3)), 502, 'inválida'),
])
def test_errors_are_sanitized_and_not_retried(monkeypatch, failure, status, error):
    calls = provider(monkeypatch, failure)
    with pytest.raises(HTTPException) as caught:
        ai.interpret('Vendí 3 Coca-Colas', CATALOG, ['sale'])
    assert caught.value.status_code == status and error in caught.value.detail
    assert 'sensible' not in caught.value.detail and len(calls) == 1


def test_missing_key_never_posts(monkeypatch):
    monkeypatch.delenv('OPENROUTER_API_KEY')
    with pytest.raises(HTTPException, match='Configura'):
        ai.interpret('Consulta el stock', CATALOG, ['stock'])


def test_reports_actual_model_version(monkeypatch):
    data = reply(answer('summary')).json()
    data['model'] = 'openai/gpt-4.1-mini-2025-04-14'
    provider(monkeypatch, httpx.Response(200, json=data))
    _, _, meta = ai.interpret('¿Cómo van las ventas?', CATALOG, ['summary'])
    assert meta['model'] == data['model'] and meta['selectedModel'] == 'primary'


@pytest.mark.parametrize(('model', 'sampling', 'reasoning', 'budget'), [
    ('google/gemini-2.5-flash-lite', True, False, 400),
    ('openai/gpt-4.1-mini', True, False, 400),
    ('openai/gpt-5.4-mini', False, True, 1200),
    ('anthropic/claude-haiku-5.5', False, True, 1200),
    ('meta/muse-ember-1.1:free', False, True, 1600),
    ('qwen/qwen4-32b', False, True, 1200),
    ('another/custom-model', False, False, 400),
])
def test_model_specific_parameters(monkeypatch, model, sampling, reasoning, budget):
    calls = provider(monkeypatch, reply(answer('summary')))
    ai.interpret('¿Cómo van las ventas?', CATALOG, ['summary'], model=model)
    params = calls[0][1]['json']
    assert params['max_tokens'] == budget
    assert ('temperature' in params) == sampling
    assert ('reasoning' in params) == reasoning
    if sampling:
        assert params['temperature'] == 0
    if reasoning:
        assert params['reasoning'] == {'effort': 'low' if '/muse-ember-' in model else 'none'}


@pytest.mark.parametrize('question', [None, '¿Cuántas botellas vendiste?'])
def test_incomplete_sale_requests_quantity_even_if_provider_labels_it_sale(monkeypatch, question):
    provider(monkeypatch, reply(answer('sale', sku='BEB-001', question=question)))
    intent, follow_up, _ = ai.interpret('Una clienta se llevó Coca-Colas y ya pagó.', CATALOG, ['sale'])
    assert intent is None
    assert 'cuántas' in follow_up.lower()


@pytest.mark.parametrize('explanation', [None, '', 'Puedo ayudarte con las existencias de esta empresa.'])
def test_unsupported_is_informative_and_terminal(monkeypatch, explanation):
    provider(monkeypatch, reply(answer('unsupported', question=explanation)))
    intent, message, meta = ai.interpret('¿A qué hora cierra el cine?', CATALOG, ['stock', 'quote'])
    assert intent is None and meta['outcome'] == 'unsupported'
    if explanation:
        assert message == explanation
    else:
        assert 'consultar existencias' in message and 'cotizar' in message
        assert 'registrar ventas' not in message
