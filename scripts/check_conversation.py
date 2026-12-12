"""Prueba en una empresa temporal el diálogo de alta, la referencia y el cambio de tema."""
import tempfile
from pathlib import Path
import sys

from dotenv import load_dotenv
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.main import create_app


def main():
    load_dotenv(ROOT / '.env')
    with tempfile.TemporaryDirectory() as folder, TestClient(
            create_app(f'sqlite:///{Path(folder).as_posix()}/chat.db')) as client:
        client.get('/api/session')
        path = '/api/companies/mercado-andino'
        recent, pending = [], None

        def send(text):
            nonlocal pending
            key = f'mensaje-{len(recent)}'
            data = client.post(path + '/commands', json={
                'text': text, 'requestId': key, 'recentIds': recent[-6:], 'clarification': pending})
            data.raise_for_status()
            result = data.json()
            print(text, '->', result['message'], flush=True)
            recent.append(key)
            pending = result.get('clarification')
            return result

        result = send('agrega pepsis a mi invenatios')
        assert pending and not result.get('product')
        send('pepsi es un nuevo producto')
        assert pending and pending.get('productDraft', {}).get('name', '').lower() == 'pepsi'
        send('se supone que debes entender lenguaje natural')
        assert pending
        send('Tengo doce botellas.')
        send('Las vendo a ocho bolivianos cada una.')
        created = send('Cada una me costó cinco.')
        product = created['product']
        assert (product['name'].lower(), product['stock'], product['price'], product['cost']) == ('pepsi', 12, 8, 5)
        assert created['view']['productId'] == product['id'] and pending is None
        stock = send('¿Y cuántas quedan de esas?')
        assert stock['view']['productId'] == product['id'] and '12' in stock['message']
        thanks = send('muchas gracias')
        assert thanks['interpreter']['outcome'] == 'chat' and not pending
        dashboard = client.get(path + '/dashboard').json()
        assert sum(p['name'].lower() == 'pepsi' for p in dashboard['products']) == 1


if __name__ == '__main__':
    main()
