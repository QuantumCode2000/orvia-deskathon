"""Verifica almacenes y traspasos por chat en una empresa temporal con el intérprete real."""

import argparse
import os
import sys
import tempfile
from pathlib import Path

from dotenv import load_dotenv
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.main import create_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Permite consultas al modelo configurado en OpenRouter.')
    args = parser.parse_args()
    if not args.live:
        parser.print_help()
        return
    load_dotenv(ROOT / '.env')
    if not os.getenv('OPENROUTER_API_KEY', '').strip():
        raise SystemExit('Falta la credencial de OpenRouter en el entorno.')
    with tempfile.TemporaryDirectory() as folder, TestClient(
        create_app(f'sqlite:///{Path(folder).as_posix()}/almacenes.db'),
    ) as client:
        client.get('/api/session').raise_for_status()
        base = '/api/companies/mercado-andino'
        initial = client.get(base + '/dashboard').json()
        stock = next(p['stock'] for p in initial['products'] if p['sku'] == 'BEB-001')
        history = []

        def send(text, *, status=200, clarification=None, with_history=True, replay=False):
            body = {'text': text, 'requestId': str(len(history) + 1),
                    'recentIds': history[-6:] if with_history else [], 'clarification': clarification}
            response = client.post(base + '/commands', json=body)
            data = response.json()
            print(response.status_code, text, '->', data.get('message') or data.get('detail'), flush=True)
            assert response.status_code == status
            if status == 200:
                print('Intérprete:', data['interpreter']['source'], data['interpreter'].get('operation'), flush=True)
                assert data['interpreter']['source'] == 'openrouter'
                if replay:
                    repeated = client.post(base + '/commands', json=body)
                    assert repeated.status_code == 200 and repeated.json() == data
            history.append(body['requestId'])
            return data

        created = send('Habilitame un almacén nuevo que se llame Miraflores')
        assert created.get('warehouse', {}).get('name') == 'Miraflores'
        moved = send('Quiero mover 7 unidades de Coca-Cola desde Principal hasta Miraflores', replay=True)
        assert moved.get('transfer', {}).get('sourceStock') == stock - 7
        assert moved['transfer']['destinationStock'] == 7
        listing = send('Mostrame mis almacenes y cuántas unidades hay en cada uno')
        def units(listing):
            return {row['name']: next(b['quantity'] for b in row['balances'] if b['sku'] == 'BEB-001')
                    for row in listing['warehouses']}
        expected = {'Principal': stock - 7, 'Miraflores': 7}
        assert units(listing) == expected
        rejected = send('Traspasá 12 unidades de Coca-Cola desde Miraflores al almacén Principal', status=409)
        assert 'insuficiente' in rejected['detail'].lower()
        missing = send('Traslada 3 unidades de Coca-Cola desde Principal', with_history=False)
        assert missing.get('clarification') and not missing.get('transfer')
        print('Aclaración de destino:', missing['clarification']['question'], flush=True)
        completion = send('Llevalas a Miraflores', clarification=missing['clarification'])
        assert completion.get('transfer', {}).get('destinationStock') == 10
        missing_source = send('Envía 2 unidades de Coca-Cola al almacén Miraflores', with_history=False)
        assert missing_source.get('clarification') and not missing_source.get('transfer')
        final = send('¿Cómo están distribuidas las existencias entre mis almacenes?', with_history=False)
        assert units(final) == {'Principal': stock - 10, 'Miraflores': 10}
        after = client.get(base + '/dashboard').json()
        assert after['products'] == initial['products'] and after['sales'] == initial['sales']
        assert sum(a['title'] == 'Traspaso entre almacenes' for a in after['activity']) == 2
        print('Saldos, auditoría, reintento y total de inventario verificados.')


if __name__ == '__main__':
    main()
