from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import demo, limits

market = '/api/companies/mercado-andino'


def stock(client):
    return next(p['stock'] for p in client.get(market + '/dashboard').json()['products'] if p['sku'] == 'BEB-001')


def test_public_visitors_are_isolated_and_expire(monkeypatch):
    with TestClient(demo.public_app()) as client:
        assert client.get('/api/health').json() == {'status': 'ok'}
        assert client.get(market + '/dashboard').status_code == 401
        first = client.get('/api/session').json()['demoId']
        assert stock(client) == 124
        order = client.post(market + '/commands', json={'requestId':'uno', 'text':'Registra una venta de dos Coca-Colas'})
        assert order.status_code == 200 and order.json()['sale']['total'] == 17
        assert stock(client) == 122
        assert client.get('/api/session').json()['demoId'] == first
        a = dict(client.cookies)
        client.cookies.clear()
        assert client.get('/api/session').json()['demoId'] != first
        assert stock(client) == 124
        assert client.get(market + '/conversation').json()['turns'] == []
        client.cookies.clear()
        client.cookies.update(a)
        assert stock(client) == 122
        monkeypatch.setattr(demo, 'IDLE', 0)
        assert client.get(market + '/dashboard').status_code == 401
        assert client.get('/api/session').json()['demoId'] != first


def test_demo_restricts_writes_and_uploads():
    with TestClient(demo.public_app()) as client:
        client.get('/api/session')
        post = market + '/commands'
        assert client.post(post, headers={'origin':'https://externo.example'}, json={}).status_code == 403
        assert client.post(post, json={'text':'x'*34000}).status_code == 413
        assert client.post(market + '/transcriptions', content=b'').status_code == 403
        assert client.post(market + '/transcriptions/', json={}).status_code == 403
        for _ in range(20):
            assert client.post(post, json={}).status_code == 422
        assert client.post(post, json={}).status_code == 429


def test_all_workers_share_the_public_budget(monkeypatch):
    monkeypatch.setattr(limits, 'calls', limits.Window(15, 3600))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: limits.reserve_call(), range(15)))
    with pytest.raises(HTTPException) as exc:
        limits.reserve_call()
    assert exc.value.status_code == 429
