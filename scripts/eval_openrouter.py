"""Compare live interpretations against a fresh seeded ORVIA database per case.

Run from the repository root. With no --live flag the script only prints the plan.
Examples:
    python scripts/eval_openrouter.py
    python scripts/eval_openrouter.py --live --model openai/gpt-4.1-mini --case sale
    python scripts/eval_openrouter.py --suite challenge --model proveedor/modelo
    python scripts/eval_openrouter.py --live
"""

import argparse
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from time import monotonic
from unittest.mock import patch

import httpx
from dotenv import load_dotenv
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MODELS = ('openai/gpt-4.1-mini', 'google/gemini-2.5-flash-lite')
COMPANY = '/api/companies/mercado-andino'
SKU = 'BEB-001'
PROMPTS = {
    'sale': 'Me acaban de comprar cinco Coca-Colas, anótalo por favor.',
    'quote': '¿Cuánto me saldrían tres Coca-Colas? Solo quiero cotizar, todavía no compré.',
    'clarify': 'Un cliente se llevó Coca-Colas. Asienta esa venta, por favor.',
    'stock': '¿Cuántas botellas de Coca-Cola me quedan en el negocio en este momento?',
    'finance': '¿Cuánta plata entró hoy por ventas y qué utilidad bruta me quedó al descontar costos?',
}
CHALLENGE = {
    'nickname-sale': 'La casera ya canceló dos coquitas en efectivo. Apúntame esa venta.',
    'restock': 'Llegaron del proveedor siete botellas de Agua mineral para el almacén. Súmalas a las existencias.',
    'negated': 'No registres la venta. Solo dime cuánto pagaríamos por seis unidades de Leche PIL.',
    'unsupported': 'Agenda la limpieza del local para el lunes a las ocho y avisa al personal.',
    'ambiguous-product': 'Me pagaron por tres bebidas. ¿Puedes dejar asentada la venta?',
}
SUITES = {'core': PROMPTS, 'challenge': CHALLENGE}
FOLLOW_UP = 'Fueron cuatro botellas.'


class EvaluationError(Exception):
    """Only fixed, safe diagnostic messages should be reported."""


def check(condition, message):
    if not condition:
        raise EvaluationError(message)


def emit(record):
    print(json.dumps(record, ensure_ascii=True, allow_nan=False), flush=True)


@contextmanager
def count_provider_posts(limit, telemetry):
    """Block extra outbound completions before sending them, including on a replay."""
    original = httpx.HTTPTransport.handle_request
    attempted = 0

    def counted(transport, request):
        nonlocal attempted
        if (request.method == 'POST' and request.url.host == 'openrouter.ai'
                and request.url.path.rstrip('/').endswith('/chat/completions')):
            attempted += 1
            if attempted > limit:
                raise httpx.TransportError('Se excedió el límite de esta evaluación.')
            telemetry['providerPosts'] += 1
        return original(transport, request)

    with patch.object(httpx.HTTPTransport, 'handle_request', counted):
        yield
    check(attempted <= limit, 'El intérprete intentó una llamada adicional al proveedor.')
    check(attempted == limit, 'El número de llamadas reales al proveedor no coincide con el previsto.')


def safe_usage(interpreter):
    usage = {}
    for key in ('promptTokens', 'completionTokens', 'totalTokens', 'cost'):
        number = interpreter.get(key)
        if type(number) in (int, float) and 0 <= number < float('inf'):
            usage[key] = number
    return usage


def run_command(client, model, telemetry, text, key, *, clarification=None, replay=False):
    body = {'requestId': key, 'text': text}
    if clarification is not None:
        body['clarification'] = clarification
    with count_provider_posts(0 if replay else 1, telemetry):
        response = client.post(COMPANY + '/commands', json=body)
    check(response.status_code == 200, f'El comando devolvió HTTP {response.status_code}.')
    payload = response.json()
    interpreter = payload.get('interpreter', {})
    actual = interpreter.get('model')
    # Providers can return a dated or numeric revision of the requested model.
    matches = isinstance(actual, str) and re.fullmatch(
        re.escape(model) + r'(?:-\d{4}-\d{2}-\d{2}|-\d{3})?', actual,
    )
    if not replay:
        metadata = {'source': interpreter.get('source') if interpreter.get('source') in ('openrouter', 'local') else None}
        if isinstance(actual, str) and re.fullmatch(r'[a-zA-Z0-9/._:\-]{1,120}', actual):
            metadata['model'] = actual
        metadata.update(safe_usage(interpreter))
        telemetry['turns'].append(metadata)
    check(interpreter.get('source') == 'openrouter', 'La operación no usó el intérprete de OpenRouter.')
    check(matches and not interpreter.get('fallback'), 'Respondió un modelo distinto al solicitado o se usó el respaldo.')
    return payload


def get(client, path):
    response = client.get(path)
    check(response.status_code == 200, f'La consulta de control devolvió HTTP {response.status_code}.')
    return response.json()


def dashboard(client):
    return get(client, COMPANY + '/dashboard')


def find_product(snapshot, sku=SKU):
    return next(item for item in snapshot['products'] if item['sku'] == sku)


def check_read(before, after):
    check(after['sales'] == before['sales'], 'Una consulta o aclaración modificó las ventas.')
    check(after['products'] == before['products'], 'Una consulta o aclaración modificó el catálogo o el stock.')
    check(after['modules'] == before['modules'], 'Una consulta o aclaración modificó los módulos de la empresa.')


def check_sale(client, before, result, quantity):
    after = dashboard(client)
    item = find_product(before)
    sale = result.get('sale') or {}
    check(sale.get('product') == item['name'] and sale.get('quantity') == quantity,
          'La venta no corresponde al producto o cantidad solicitados.')
    check(sale.get('unitPrice') == item['price'] and sale.get('total') == item['price'] * quantity,
          'El importe de la venta no coincide con el precio del catálogo.')
    expected = [dict(p, stock=p['stock'] - quantity) if p['sku'] == SKU else p for p in before['products']]
    check(after['products'] == expected, 'El cambio de existencias no coincide con la venta.')
    sales = {s['id']: s for s in after['sales']}
    check(sales.pop(sale['id'], None) == sale and sales == {s['id']: s for s in before['sales']},
          'La venta no aparece exactamente una vez en el historial.')
    old_events = {e['id'] for e in before['activity']}
    events = [e for e in after['activity'] if e['id'] not in old_events]
    check(len(events) == 1 and events[0]['kind'] == 'sale' and events[0].get('saleId') == sale['id']
          and bool(result.get('steps')) and events[0]['steps'] == result['steps'],
          'La auditoría no conserva la trazabilidad completa de la venta.')
    receipt = get(client, COMPANY + f"/sales/{sale['id']}/receipt")
    check(receipt.get('sale') == sale and receipt.get('currency') == before['currency'],
          'El comprobante no coincide con la venta registrada.')
    return after


def check_quote(before, result, sku=SKU, quantity=3):
    item = find_product(before, sku)
    expected = {'sku': sku, 'product': item['name'], 'quantity': quantity,
                'unitPrice': item['price'], 'total': item['price'] * quantity, 'currency': before['currency']}
    quote = result.get('quote') or {}
    check(all(quote.get(key) == value for key, value in expected.items()),
          'La cotización no incluye cantidades, precio e importe correctos.')


def mentions_money(message, value):
    english = format(value, ',.2f')
    spanish = english.translate(str.maketrans(',.', '.,'))
    forms = {english, spanish, format(value, '.2f'), format(value, '.2f').replace('.', ',')}
    return any(re.search(r'(?<![\d.,])' + re.escape(form) + r'(?!\d)', message) for form in forms)


def check_finance(before, result):
    la_paz = timezone(timedelta(hours=-4))
    today = datetime.now(la_paz).date()
    day_sales = [sale for sale in before['sales']
                 if datetime.fromisoformat(sale['createdAt'].replace('Z', '+00:00')).astimezone(la_paz).date() == today]
    revenue = sum((Decimal(str(s['total'])) for s in day_sales), Decimal(0))
    cost = sum((Decimal(str(s['cost'])) for s in day_sales), Decimal(0))
    message = result.get('message', '')
    check(mentions_money(message, revenue) and mentions_money(message, revenue - cost),
          'El resumen no muestra las ventas y la utilidad bruta correctas del día.')


def check_core(client, model, name, prompt, before, result, telemetry):
    if name == 'sale':
        after = check_sale(client, before, result, 5)
        replayed = run_command(client, model, telemetry, prompt, name, replay=True)
        check(result == replayed and dashboard(client) == after,
              'Repetir la misma solicitud alteró el resultado o los datos.')
        return
    check_read(before, dashboard(client))
    if name == 'clarify':
        clarification = result.get('clarification') or {}
        check(clarification.get('original') == prompt and bool(str(clarification.get('question') or '').strip()),
              'La cantidad faltante no produjo una pregunta de aclaración.')
        continued = run_command(client, model, telemetry, FOLLOW_UP, 'clarify-follow-up',
                                clarification={k: clarification[k] for k in ('original', 'question')})
        check_sale(client, before, continued, 4)
    elif name == 'quote':
        check_quote(before, result)
    elif name == 'stock':
        item = find_product(before)
        message = result.get('message', '')
        check(item['name'].casefold() in message.casefold() and
              re.search(r'(?<!\d)' + str(item['stock']) + r'(?!\d)', message),
              'La consulta no muestra las existencias reales del producto.')
    elif name == 'finance':
        check_finance(before, result)


def require_clarification(result, prompt):
    data = result.get('clarification') or {}
    question = data.get('question')
    check(data.get('original') == prompt and isinstance(question, str) and question.strip(),
          'Se esperaba una aclaración o explicación que conservara la solicitud original.')
    return question.casefold()


def check_challenge(client, name, prompt, before, result):
    if name == 'nickname-sale':
        check_sale(client, before, result, 2)
        return
    after = dashboard(client)
    if name == 'restock':
        sku, received = 'BEB-007', 7
        expected = [dict(p, stock=p['stock'] + received) if p['sku'] == sku else p
                    for p in before['products']]
        check(after['products'] == expected and result.get('product') == find_product(after, sku),
              'La reposición no aumentó exactamente el stock del producto solicitado.')
        check(after['sales'] == before['sales'], 'La entrada de stock creó o modificó una venta.')
        previous = {event['id'] for event in before['activity']}
        new_events = [event for event in after['activity'] if event['id'] not in previous]
        check(len(new_events) == 1 and new_events[0]['kind'] == 'inventory',
              'La reposición no dejó un movimiento de inventario en la auditoría.')
        return
    check_read(before, after)
    if name == 'negated' and result.get('quote') is not None:
        check_quote(before, result, 'LAC-005', 6)
        return
    if name == 'unsupported' and not result.get('clarification'):
        message = str(result.get('message', '')).casefold()
        refusal = ('no puedo', 'no podemos', 'no admite', 'fuera de', 'solo puedo', 'sólo puedo',
                   'no está disponible', 'no está habilitad', 'no está soportad')
        check(any(phrase in message for phrase in refusal), 'Se esperaba indicar que la petición está fuera del alcance.')
        return
    answer = require_clarification(result, prompt)
    if name == 'ambiguous-product':
        cues = ('producto', 'bebida', 'sku', 'artículo', 'articulo', 'nombre', 'marca', 'variedad', 'tipo',
                'cuál de', 'cuáles de', 'cual de', 'cuales de')
        mentions_option = any(item['name'].casefold() in answer or item['sku'].casefold() in answer
                              for item in before['products'])
        asks_how_many = re.search(r'cu[aá]nt[oa]s?\b', answer)
        check(mentions_option or (any(cue in answer for cue in cues) and not asks_how_many),
              'La aclaración no solicita identificar el producto vendido.')


def evaluate_case(client, model, suite, name, telemetry):
    get(client, '/api/session')
    before = dashboard(client)
    prompt = SUITES[suite][name]
    result = run_command(client, model, telemetry, prompt, name)
    if suite == 'challenge':
        check_challenge(client, name, prompt, before, result)
    else:
        check_core(client, model, name, prompt, before, result, telemetry)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Compara los modelos de ORVIA con datos de demostración aislados.')
    parser.add_argument('--live', action='store_true', help='Ejecuta solicitudes reales y facturables a OpenRouter.')
    parser.add_argument('--suite', choices=SUITES, default='core', help='Conjunto de escenarios a evaluar.')
    parser.add_argument('--model', action='append', metavar='PROVEEDOR/MODELO',
                        help='Identificador de OpenRouter. Se pueden comparar hasta seis modelos.')
    parser.add_argument('--case', dest='cases', action='append', metavar='CASO',
                        help='Caso de la suite seleccionada. Se puede repetir.')
    args = parser.parse_args(argv)
    models = list(dict.fromkeys(args.model or MODELS))
    if len(models) > 6:
        parser.error('Se admiten hasta seis modelos distintos por ejecución.')
    if any(not model or any(char.isspace() for char in model) for model in models):
        parser.error('El identificador de OpenRouter debe ser un valor sin espacios.')
    suite = SUITES[args.suite]
    cases = list(dict.fromkeys(args.cases or suite))
    if any(name not in suite for name in cases):
        parser.error(f'Los casos de {args.suite} son: ' + ', '.join(suite) + '.')
    per_model = len(cases) + int('clarify' in cases)
    emit({'mode': 'live' if args.live else 'plan', 'suite': args.suite, 'models': models, 'cases': cases,
          'maxProviderPosts': len(models) * per_model})
    if not args.live:
        return 0
    load_dotenv(Path.cwd() / '.env')
    # This benchmark measures a single interpreter invocation per turn.
    # eval_chat_libre exercises the configured team including delegation.
    os.environ.pop('OPENROUTER_SPECIALIST_MODEL', None)
    from backend.main import create_app

    failures = 0
    for model in models:
        os.environ['OPENROUTER_MODEL'] = model
        os.environ['OPENROUTER_FALLBACK_MODEL'] = model
        for name in cases:
            telemetry = {'requestedModel': model, 'suite': args.suite, 'case': name, 'providerPosts': 0, 'turns': []}
            started = monotonic()
            try:
                with tempfile.TemporaryDirectory(prefix='orvia-eval-') as directory:
                    url = 'sqlite:///' + (Path(directory) / 'eval.db').as_posix()
                    with TestClient(create_app(url), base_url='https://testserver',
                                    raise_server_exceptions=False) as client:
                        evaluate_case(client, model, args.suite, name, telemetry)
                telemetry['status'] = 'pass'
            except Exception as exc:
                failures += 1
                telemetry['status'] = 'fail'
                telemetry['error'] = str(exc) if isinstance(exc, EvaluationError) else type(exc).__name__
            telemetry['elapsedSeconds'] = round(monotonic() - started, 2)
            emit(telemetry)
    emit({'passed': len(models) * len(cases) - failures, 'failed': failures})
    return int(bool(failures))


if __name__ == '__main__':
    sys.exit(main())
