"""Controles del evaluador. Todos usan datos sintéticos y transporte local."""
from copy import deepcopy
from unittest.mock import patch

import httpx
import pytest

from scripts.eval_motor import instrument, load_cases, summary
from scripts.eval_motor_checks import MARKET, TABLES, verify_changes


def test_separate_conversations():
    dev, reserve = load_cases(False), load_cases(True)
    assert (len(dev), len(reserve)) == (60, 20)
    scripts = lambda cases: {tuple(t.get('texto') for t in c['turnos']) for c in cases}
    assert not scripts(dev) & scripts(reserve)


def test_an_omitted_command_and_an_unrequested_change_are_distinct():
    before = {t: {} for t in TABLES}
    before['companies'][1] = dict(id=MARKET, receipt_sequence=0)
    before['products'][1] = dict(rowid=1, id='p', company_id=MARKET, sku='ABC', stock=5)
    expected = [['in', 'ABC', 2]]
    changed, errors = verify_changes(before, before, MARKET, expected)
    assert not changed and errors
    after = deepcopy(before)
    after['products'][1]['stock'] += 2
    after['stock_movements'][1] = dict(company_id=MARKET, product_id='p', quantity=2, sale_id=None)
    after['audit_events'][1] = dict(company_id=MARKET, kind='inventory', sale_id=None)
    changed, errors = verify_changes(before, after, MARKET, expected)
    assert changed and not errors
    for action in ('stock', 'replay', 'pending'):
        changed, errors = verify_changes(before, after, MARKET, [[action]])
        assert changed and errors
    duplicated = deepcopy(after)
    duplicated['stock_movements'][2] = after['stock_movements'][1]
    changed, errors = verify_changes(before, duplicated, MARKET, expected)
    assert changed and errors
    after['products'][2] = dict(rowid=2, company_id='cafe-altura', sku='OTRO', stock=5)
    changed, errors = verify_changes(before, after, MARKET, expected)
    assert changed and errors


def test_observation_budget_and_no_traffic_in_local_mode():
    calls = []
    url = 'https://openrouter.ai/api/v1/chat/completions'
    fake = httpx.Response(200, json={'model': 'simulado', 'usage': {'total_tokens': 11}})
    with patch.object(httpx.HTTPTransport, 'handle_request', return_value=fake) as transport:
        with instrument(calls, False, 1), pytest.raises(httpx.TransportError):
            httpx.post(url)
        transport.assert_not_called()
        with instrument(calls, True, 1):
            assert httpx.post(url).json()['model'] == 'simulado'
            with pytest.raises(httpx.TransportError):
                httpx.post(url)
        assert len(calls) == 1 and calls[0]['total_tokens'] == 11
        transport.assert_called_once()


def test_non_measured_and_failed_runs_cannot_pass_the_holdout():
    rows = [dict(correcto=i != 1, grupo='prueba',
                 turnos=[dict(correcto=i != 1, ms=i, errores=[])]) for i in range(20)]
    local = summary(rows, [], False, True, True)
    assert local['objetivo19de20'] is None and local['uso']['total_tokens'] is None
    assert summary(rows, [{'http': 503}], True, True, True)['objetivo19de20'] is None
    assert summary(rows, [{'http': 200}], True, True, True)['objetivo19de20'] is True
    rows[1]['turnos'][0]['indebido'] = True
    assert summary(rows, [{'http': 200}], True, True, True)['objetivo19de20'] is False
