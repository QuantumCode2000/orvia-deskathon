import json
from backend.tests.test_core import MARKET, client, snapshot


ORDER = 'Me compraron dos Coca-Colas y un agua mineral. Muéstrame el detalle y espera mi confirmación antes de registrar la venta.'


def send(client, text, request_id, **fields):
    return client.post(MARKET + '/commands', json={'text':text, 'requestId':request_id, **fields})


def test_review_has_real_choices_and_confirmation_runs_once(client):
    before = snapshot(client)
    draft = send(client, ORDER, 'draft').json()
    assert 'Bs 23.00' in draft['message']
    assert [a['label'] for a in draft['actions']] == ['Sí, registrar la venta', 'No, cancelar']
    assert snapshot(client) == before
    context = {'clarification':draft['clarification']}
    result = send(client, 'sí', 'approve', **context).json()
    assert [t['result']['sale']['quantity'] for t in result['tasks']] == [2, 1]
    assert len(snapshot(client)['sales']) == len(before['sales']) + 2
    assert send(client, 'Confirmo', 'other-tab', **context).json()['tasks'] == result['tasks']
    assert len(snapshot(client)['sales']) == len(before['sales']) + 2


def test_cancel_blocks_stale_yes_and_price_change_requires_new_review(client):
    before = snapshot(client)
    draft = send(client, ORDER, 'draft').json()['clarification']
    assert send(client, 'no', 'dismiss', clarification=draft).json()['interpreter']['outcome'] == 'cancel'
    assert send(client, 'sí', 'stale', clarification=draft).status_code == 409
    assert snapshot(client) == before
    second = send(client, ORDER, 'draft-2').json()['clarification']
    send(client, 'Cambia el precio de Coca-Cola a 11', 'price').raise_for_status()
    assert send(client, 'sí', 'approve-2', clarification=second).status_code == 409
    assert snapshot(client)['sales'] == before['sales']


def test_multiple_products_are_offered_for_review_before_writing(client):
    before = snapshot(client)
    draft = send(client, 'Registra una venta de cinco Coca-Colas y dos aguas', 'list').json()
    assert [line['quantity'] for line in draft['pendingTool']['lines']] == [5, 2]
    assert snapshot(client) == before


def test_live_subagents_and_history_have_verifiable_tool_events(client):
    draft = send(client, ORDER, 'start').json()['clarification']
    with client.stream('POST', MARKET+'/commands', headers={'Accept':'application/x-ndjson'},
                       json={'text':'Confirmo','requestId':'submit','clarification':draft}) as response:
        frames = [json.loads(line) for line in response.iter_lines()]
    events = [f for f in frames if f['type'] == 'progress' and 'task' in f]
    assert {f['task']['worker'] for f in events} == {'Comercial 1','Comercial 2'}
    assert {f['task']['phase'] for f in events} == {'running','delivered'}
    assert all(f['task']['tool'] == 'sale' for f in events)
    result = frames[-1]['result']
    assert client.get(MARKET+'/conversation').json()['turns'][-1]['result']['activityTrace'] == result['activityTrace']
