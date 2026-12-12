from backend.tests.test_core import COFFEE, MARKET, client, post_command


def test_history_retains_text_reply_error_and_scope(client):
    first = post_command(client, 'Vende 2 Coca-Cola', 'uno').json()
    post_command(client, 'Vende 2 Coca-Cola', 'uno')
    failed = post_command(client, 'Vende 99999 Coca-Cola', 'dos')
    assert failed.status_code == 409
    rows = client.get(MARKET + '/conversation').json()['turns']
    assert [r['id'] for r in rows] == ['uno', 'dos']
    assert rows[0]['text'] == 'Vende 2 Coca-Cola' and rows[0]['result']['sale'] == first['sale']
    assert rows[1]['status'] == 'failed' and 'Stock insuficiente' in rows[1]['error']
    assert client.get(COFFEE + '/conversation').json()['turns'] == []


def test_recover_session_text_and_page_older_turns(client):
    body = [{'text': f'mensaje {i}', 'requestId': f'id{i:03}', 'sentAt': 1000,
             'error': 'No se recibió respuesta.'} for i in range(55)]
    for _ in range(2):
        client.post(MARKET + '/conversation/recover', json=body[:50]).raise_for_status()
        client.post(MARKET + '/conversation/recover', json=body[50:]).raise_for_status()
    recent = client.get(MARKET + '/conversation').json()
    earlier = client.get(MARKET + '/conversation', params={'before':recent['before']}).json()
    assert len(recent['turns']) == 50 and len(earlier['turns']) == 5 and earlier['before'] is None
    assert [r['id'] for r in earlier['turns'] + recent['turns']] == [r['requestId'] for r in body]
