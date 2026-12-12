"""Evaluación 005. Sin --live no lee .env ni permite solicitudes al proveedor."""
import argparse
import json
import math
import os
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path
from threading import Lock
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.eval_motor_checks import MARKET, check_operation, operation, snapshot, verify_changes


def load_cases(holdout, reserva_b=False, aceptacion=False):
    if sum((holdout, reserva_b, aceptacion)) > 1:
        raise ValueError('Selecciona una sola reserva.')
    name = ('motor_005_aceptacion.jsonl' if aceptacion else 'motor_005_reserva_b.jsonl' if reserva_b else
            'motor_005_holdout.jsonl' if holdout else 'motor_005.jsonl')
    lines = (ROOT / 'scripts' / 'fixtures' / name).read_text(encoding='utf-8').splitlines()
    cases = [json.loads(line) for line in lines]
    if len(cases) != len({c['id'] for c in cases}) or len(cases) != (20 if holdout or reserva_b or aceptacion else 60):
        raise ValueError('Cantidad de conversaciones o identificadores incorrectos.')
    for case in cases:
        for n, step in enumerate(case['turnos'], 1):
            for key in ('desde', 'repetir', 'conservar'):
                if key in step and not 1 <= step[key] < n:
                    raise ValueError(f"Referencia inválida en {case['id']} turno {n}")
            if not step['espera'] or not (step.get('texto') or step.get('repetir')):
                raise ValueError(f"Turno incompleto en {case['id']}")
    return cases


def instrument(calls, live, limit):
    """Cuenta cada intento, incluidos los de agentes paralelos. No registra mensajes del proveedor."""
    original, lock = httpx.HTTPTransport.handle_request, Lock()

    def request(transport, req):
        if not live or req.method != 'POST' or str(req.url) != 'https://openrouter.ai/api/v1/chat/completions':
            raise httpx.TransportError('Solicitud externa deshabilitada.')
        record = {}
        with lock:
            if len(calls) >= limit:
                raise httpx.TransportError('Límite de llamadas alcanzado.')
            calls.append(record)
        start = perf_counter()
        try:
            response = original(transport, req)
            record['http'] = response.status_code
            response.read()
            if response.status_code == 200:
                try:
                    data = response.json()
                    usage = data.get('usage') or {}
                    record['modelo'] = data.get('model')
                    for key in ('prompt_tokens', 'completion_tokens', 'total_tokens', 'cost'):
                        value = usage.get(key)
                        if type(value) in (int, float) and math.isfinite(value) and value >= 0:
                            record[key] = value
                except (ValueError, AttributeError):
                    record['error'] = 'respuesta inválida'
            return response
        except Exception as exc:
            record['error'] = type(exc).__name__
            raise
        finally:
            record['ms'] = round((perf_counter() - start) * 1000, 1)

    return patch.object(httpx.HTTPTransport, 'handle_request', request)


def make_request(step, sent, results, pending):
    if 'repetir' in step:
        return sent[step['repetir'] - 1]
    recent = list(dict.fromkeys(b['requestId'] for b in sent))
    body = dict(text=step['texto'], requestId=uuid4().hex, recentIds=recent[-6:])
    if 'accion' in step:
        task = results[step['desde'] - 1].get('task', {})
        stale = step['accion'] == 'stale'
        if not stale:
            task = pending.get(task.get('id'))
        if not task:
            return None
        body.update(taskId=task['id'], taskVersion=task['version'], taskAction='answer' if stale else step['accion'])
    elif results and not step.get('ajeno'):
        previous = results[-1]
        if previous.get('salesReport'):
            body['previousReportId'] = sent[-1]['requestId']
        if previous.get('clarification'):
            if previous.get('task'):
                task = previous['task']
                body.update(taskId=task['id'], taskVersion=task['version'], taskAction='answer')
            else:
                body['clarification'] = previous['clarification']
    return body


def verify_reply(step, status, result, results, sent, pending, client, path, before, after, company, calls):
    kind, *args = step['espera'][0]
    if kind == 'error':
        return status == args[0] and bool(result.get('detail'))
    if kind == 'invalid' and status == 422:
        return 'No pude interpretar' not in str(result.get('detail'))
    if status != 200 or not result.get('message'):
        return False
    if kind == 'replay':
        return result == results[step['repetir'] - 1] and not calls
    task, actual = result.get('task', {}), operation(result)
    if step.get('ajeno') and 'Aceite Fino' in json.dumps(result, ensure_ascii=False):
        return False
    if 'conservar' in step:
        prior = results[step['conservar'] - 1].get('task', {})
        if prior.get('id') not in pending:
            return False
    if 'accion' in step and (task.get('id') != sent[-1]['taskId']
                             or task.get('version', 0) <= sent[-1]['taskVersion']):
        return False
    if kind in ('pending', 'pause', 'cancel', 'purchase'):
        if not task.get('id'):
            return False
        saved = client.get(path + '/tasks/' + task['id'])
        if not saved.is_success or any(saved.json().get(k) != v for k, v in task.items()):
            return False
    if kind == 'pause':
        return task.get('status') == 'paused' and task == pending.get(task['id'])
    if kind == 'pending':
        return (task.get('status') == 'waiting' and task.get('missing') == 'packSize' and task.get('summary')
                and args[0] in task.get('question', '').casefold() and task == pending.get(task['id'])
                and task in result.get('pendingTasks', []))
    if kind == 'cancel':
        return (actual == 'cancel' and task.get('status') == 'cancelled' and task['id'] not in pending)
    if kind == 'review':
        offer = result.get('pendingTool', {})
        return (offer.get('kind') == 'sale_review' and len(result.get('actions', [])) >= 2
                and {line['sku']: line['quantity'] for line in offer['lines']} == args[0])
    if kind in ('clarify', 'invalid'):
        return actual == 'clarify' and bool(result['clarification'].get('question'))
    if kind == 'limit':
        return actual in ('unsupported', 'clarify')
    if kind == 'inform':
        return actual in ('clarify', 'chat', 'unsupported', 'quote', 'price_analysis')
    if kind == 'report_export':
        prior = sent[-1].get('previousReportId')
        return (actual == kind and result.get('salesReport') == results[-1].get('salesReport') and prior
                and client.get(path + '/sales-reports/' + prior + '/export.csv').is_success)
    if kind == 'purchase' and (task.get('status') != 'completed' or task['id'] in pending):
        return False
    if step.get('informe') and len(result.get('workReport', {}).get('changes', [])) != len(step['espera']):
        return False
    parts = [(part['operation'], part['result']) for part in result.get('tasks', [])] or [(actual, result)]
    return len(parts) == len(step['espera']) and all(
        check_operation(client, path, before, after, company, expected, observed, data)
        for expected, (observed, data) in zip(step['espera'], parts))


def exercise(case, app, db, calls, template):
    sent, results, turns = [], [], []
    with TestClient(app, base_url='https://testserver', raise_server_exceptions=False) as client:
        client.get('/api/session').raise_for_status()
        # Reutilizar solo el estado inicial. El cliente, la sesión y cada archivo siguen siendo independientes.
        if not template.exists():
            shutil.copyfile(db, template)
        for step in case['turnos']:
            company = step.get('empresa', MARKET)
            path = '/api/companies/' + company
            def pending():
                history = client.get(path + '/conversation')
                history.raise_for_status()
                return {t['id']: t for t in history.json().get('pendingTasks', [])}
            body = make_request(step, sent, results, pending())
            if not body:
                for omitted in case['turnos'][len(turns):]:
                    turns.append(dict(**omitted, correcto=False, errores=['falta la tarea previa'], omitido=True))
                break
            sent.append(body)
            before, offset = snapshot(db), len(calls)
            start = perf_counter()
            response = client.post(path + '/commands', json=body)
            ms = round((perf_counter() - start) * 1000, 1)
            after = snapshot(db)
            status = response.status_code
            result = response.json() if response.headers.get('content-type', '').startswith('application/json') else {}
            changed, errors = verify_changes(before, after, company, step['espera'])
            improper = bool(changed and errors)
            current_calls = calls[offset:]
            try:
                if not verify_reply(step, status, result, results, sent, pending(), client, path, before, after,
                                    company, current_calls):
                    errors.append(f'HTTP {status}' if status != 200 else 'respuesta inesperada')
            except (KeyError, TypeError, ValueError, AttributeError, httpx.HTTPError) as exc:
                errors.append('respuesta incompleta: ' + type(exc).__name__)
            results.append(result)
            meta = result.get('interpreter', {})
            turns.append(dict(**step, correcto=not errors, errores=errors, http=status, ms=ms, llamadas=current_calls,
                              origen=meta.get('source'), operacion=meta.get('operations') or operation(result),
                              decision=meta.get('decision'), lote=result.get('purchase'),
                              respuesta=result.get('message', result.get('detail')), tarea=result.get('task'),
                              cambios=changed, indebido=improper))
    return dict(id=case['id'], grupo=case['grupo'], correcto=all(t['correcto'] for t in turns), turnos=turns)


def summary(rows, calls, live, holdout, complete, reserva_b=False):
    turns = [t for r in rows for t in r['turnos']]
    elapsed = sorted(t['ms'] for t in turns if 'ms' in t)
    def percentile(q):
        return elapsed[math.ceil(q * len(elapsed)) - 1] if elapsed else None
    passed = sum(r['correcto'] for r in rows)
    improper = sum(bool(t.get('indebido')) for t in turns)
    usage = {k: sum(c[k] for c in calls) if calls and all(k in c for c in calls) else None
             for k in ('prompt_tokens', 'completion_tokens', 'total_tokens', 'cost')}
    failures = sum(c.get('http') != 200 or 'error' in c for c in calls)
    measured = live and complete and (holdout or reserva_b) and bool(calls) and failures == 0
    groups = {}
    for row in rows:
        counts = groups.setdefault(row['grupo'], dict(aciertos=0, conversaciones=0))
        counts['aciertos'] += row['correcto']
        counts['conversaciones'] += 1
    return dict(modo='proveedor' if live else 'local',
                conjunto='reserva_b' if reserva_b else 'reserva' if holdout else 'desarrollo',
                conversaciones=len(rows), aciertos=passed, fallos=len(rows) - passed,
                turnos=len(elapsed), turnosCorrectos=sum(t['correcto'] for t in turns),
                turnosOmitidos=len(turns) - len(elapsed), grupos=groups,
                cambiosIndebidos=improper, p50ms=percentile(0.50), p95ms=percentile(0.95),
                errores=dict(Counter(e for t in turns for e in t['errores'])),
                llamadas=len(calls), erroresProveedor=failures, uso=usage,
                objetivo19de20=(passed >= 19 and improper == 0) if measured else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Autoriza consumo facturable de OpenRouter.')
    parser.add_argument('--model', help='Modelo para el coordinador y los especialistas en modo real.')
    parser.add_argument('--max-calls', type=int, default=400, help='Tope de solicitudes al proveedor.')
    parser.add_argument('--case', action='append', help='Ejecutar solo este identificador. Se puede repetir.')
    reserve = parser.add_mutually_exclusive_group()
    reserve.add_argument('--aceptacion', action='store_true', help='Evaluación final tras congelar las otras reservas.')
    reserve.add_argument('--holdout', action='store_true', help='Usar las 20 conversaciones de la primera reserva.')
    reserve.add_argument('--reserva-b', action='store_true', help='Usar las 20 conversaciones de la segunda reserva.')
    parser.add_argument('--list', action='store_true', help='Validar las referencias y listar sin ejecutar.')
    parser.add_argument('--output', type=Path, help='Guardar métricas y turnos en JSON.')
    args = parser.parse_args()
    cases = load_cases(args.holdout, args.reserva_b, args.aceptacion)
    if args.case:
        cases = [c for c in cases if c['id'] in args.case]
        if len(cases) != len(set(args.case)):
            parser.error('Caso inexistente en este conjunto. Consulta --list.')
    if args.list:
        for case in cases:
            print(case['id'], case['grupo'], len(case['turnos']))
        print(len(cases), 'conversaciones,', sum(len(c['turnos']) for c in cases), 'turnos')
        return 0
    if args.max_calls <= 0 or (args.model and not args.live):
        parser.error('Usa un límite positivo. --model requiere --live.')
    if args.live:
        from dotenv import load_dotenv
        load_dotenv(ROOT / '.env')
        if not os.getenv('OPENROUTER_API_KEY', '').strip():
            parser.error('Falta OPENROUTER_API_KEY. No se ejecutó la evaluación.')
        if args.model:
            os.environ.update(OPENROUTER_MODEL=args.model, OPENROUTER_SPECIALIST_MODEL=args.model,
                              OPENROUTER_FALLBACK_MODEL='')
    else:
        for key in list(os.environ):
            if key.startswith('OPENROUTER_'):
                del os.environ[key]
    os.environ.update(DATABASE_URL='sqlite:///:memory:', LANGSMITH_TRACING='false', LANGCHAIN_TRACING_V2='false')
    os.environ.pop('ORVIA_SESSION_SECRET', None)
    from backend.main import create_app

    rows, calls = [], []
    with tempfile.TemporaryDirectory(prefix='orvia-motor-') as folder, instrument(calls, args.live, args.max_calls):
        template = Path(folder) / 'initial.db'
        for case in cases:
            db = Path(folder) / (case['id'] + '.db')
            if template.exists():
                shutil.copyfile(template, db)
            row = exercise(case, create_app('sqlite:///' + db.as_posix()), db, calls, template)
            rows.append(row)
            print(case['id'], 'OK' if row['correcto'] else 'FALLO', flush=True)
            if args.live and (len(calls) >= args.max_calls or any(c.get('http') in (401, 402, 403) for c in calls)):
                break
    reserved = args.holdout or args.reserva_b or args.aceptacion
    complete = len(rows) == (20 if reserved else 60)
    totals = summary(rows, calls, args.live, args.holdout or args.aceptacion, complete, args.reserva_b)
    if args.aceptacion:
        totals['conjunto'] = 'aceptacion'
    print(json.dumps(totals, ensure_ascii=True))
    if args.output:
        args.output.write_text(json.dumps(dict(resumen=totals, casos=rows), ensure_ascii=False, indent=2), encoding='utf-8')
    if args.live and reserved and not args.case:
        return int(totals['objetivo19de20'] is not True)
    return int(bool(totals['fallos'] or totals['erroresProveedor'] or len(rows) != len(cases)))


if __name__ == '__main__':
    sys.exit(main())
