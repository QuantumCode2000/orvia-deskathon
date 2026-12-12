"""Measure complete conversations against isolated shops, including the model's proposed intent."""
import argparse
import json
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import ai
from backend.main import create_app


# A conversation starts with fresh stock. Each step specifies a visible outcome and database effect.
CASES = {
    'venta_escrita': [('la señora de la esquina ya me pagó por cuatro leches pil, apuntámelo', 'sale', 'LAC-005', 4)],
    'consulta_sin_cobro': [('si alguien se llevara tres chocolates amargos, cuanto tendria que pagarme?', 'quote', 'DUL-008', 3)],
    'errata_en_producto': [('cuanto me keda del aciete fino en la tienda?', 'stock', 'ABR-003', 0)],
    'venta_con_erratas': [('vendi 3 chcolates amrgos, anotamelo', 'sale', 'DUL-008', 3)],
    'entrada_coloquial': [('el proveedor me dejó seis botellas de agua mineral, ya las recibí', 'in', 'BEB-007', 6)],
    'cambio_de_tema': [('una clienta me compró quinua, pon esa venta', 'clarify', '', 0),
                       ('mejor después. ahorita quiero ver todo lo que hay en mi tienda', 'catalog', '', 0)],
    'cantidad_en_otro_turno': [('se llevaron arroz grano de oro, cobramos ya, anotamelo', 'clarify', '', 0),
                               ('fueron cuatro bolsas', 'sale', 'ABR-002', 4)],
    'correccion_de_cantidad': [('vendí aceite fino, apunta eso', 'clarify', '', 0),
                               ('eran tres, no dos', 'sale', 'ABR-003', 3)],
    'charla': [('buenas, andas por ahi?', 'chat', '', 0), ('gracias por la mano', 'chat', '', 0)],
    'comprobante_y_referencia': [('me pagaron por dos chocolates amargos, guarda la venta', 'sale', 'DUL-008', 2),
                                ('y de esos cuantos quedaron?', 'stock', 'DUL-008', 0)],
    'no_ejecutar': [('No registres nada todavía, solo estoy averiguando cuánto salen tres leches PIL', 'quote', 'LAC-005', 3)],
    'informe_real': [('a ver cómo cerramos hoy, me pasas el detalle de lo vendido?', 'summary', '', 0)],
    'fuera_de_periodo': [('cuánto facturé el año pasado?', 'limit', '', 0)],
}

HOLDOUT = {
    'rotura_de_mercaderia': [('se me quebraron dos botellas de aceite fino al acomodarlas, descontalas del almacén', 'out', 'ABR-003', 2)],
    'consulta_con_ruido': [('buenas! me fijas porfis si nos qda leche pil en el negocio?', 'stock', 'LAC-005', 0)],
    'cotizacion_con_referencia': [('me averiguás cuánta quinua real hay en la tienda?', 'stock', 'CER-006', 0),
                                 ('y si me piden tres de esas a cuánto les sale?', 'quote', 'CER-006', 3)],
    'producto_nuevo_cancelado': [('quiero meter una nueva marca de jugo, se llama Brisa', 'clarify', '', 0),
                                 ('dejalo nomas, lo vemos otro dia', 'cancel', '', 0)],
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--model')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--holdout', action='store_true')
    args = parser.parse_args()
    cases = HOLDOUT if args.holdout else CASES
    if not args.live:
        print(json.dumps(cases, ensure_ascii=False, indent=2))
        return
    load_dotenv(ROOT / '.env')
    if args.model:
        os.environ['OPENROUTER_MODEL'] = args.model
        if os.getenv('OPENROUTER_SPECIALIST_MODEL'):
            os.environ['OPENROUTER_SPECIALIST_MODEL'] = args.model
    os.environ['OPENROUTER_FALLBACK_MODEL'] = ''
    proposed = {}
    complete = ai.completion
    def trace(model, key, message, **options):
        decision, usage, actual = complete(model, key, message, **options)
        proposed[json.loads(message)['mensaje']] = (actual, decision.kind, decision.sku, decision.quantity)
        return decision, usage, actual
    ai.completion = trace

    def exercise(case):
        turns = []
        with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(f'sqlite:///{Path(tmp).as_posix()}/shop.db')) as client:
            client.get('/api/session')
            path = '/api/companies/mercado-andino'
            def snapshot():
                state = client.get(path + '/dashboard').json()
                return state['products'], state['sales']
            clarification, recent = None, []
            for text, expected, sku, qty in cases[case]:
                previous, sales = snapshot()
                rid = uuid4().hex
                response = client.post(path + '/commands', json={'text': text, 'requestId': rid,
                    'recentIds': recent[-6:], 'clarification': clarification})
                recent.append(rid)
                result = response.json()
                new, new_sales = snapshot()
                meta = result.get('interpreter', {})
                clarification = result.get('clarification')
                outcome = meta.get('operation') or meta.get('outcome') or ('clarify' if clarification else 'error')
                good = outcome == expected if expected != 'limit' else outcome in ('clarify', 'unsupported')
                delta = [(a['sku'], a['stock'] - b['stock']) for a,b in zip(new, previous) if a['stock'] != b['stock']]
                if expected == 'sale':
                    good = good and delta == [(sku,-qty)] and len(new_sales) == len(sales)+1
                    good = good and new_sales[0]['total'] == next(p['price'] for p in previous if p['sku']==sku)*qty
                elif expected in ('in', 'out'):
                    good = good and delta == [(sku,qty if expected == 'in' else -qty)] and new_sales == sales
                else:
                    good = good and new == previous and new_sales == sales
                if expected in ('quote','stock'):
                    p = next(p for p in previous if p['sku']==sku)
                    good = good and result.get('view', {}).get('productId') == p['id']
                    if expected == 'quote':
                        good = good and result['quote']['total'] == p['price']*qty
                if expected == 'summary':
                    good = good and result.get('salesReport', {}).get('scope') == 'today'
                turns.append(dict(texto=text, esperado=expected, resultado=outcome, propuesta=proposed.get(text),
                                  respuesta=result.get('message',result.get('detail')), correcto=bool(good)))
        return {'caso':case, 'correcto':all(turn['correcto'] for turn in turns), 'turnos':turns}
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(exercise, cases))
    if args.output:
        args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
    for row in rows:
        print(row['caso'], 'OK' if row['correcto'] else json.dumps(row['turnos'],ensure_ascii=True))
    print(sum(r['correcto'] for r in rows), '/', len(rows))
    sys.exit(int(not all(r['correcto'] for r in rows)))


if __name__ == '__main__':
    main()
