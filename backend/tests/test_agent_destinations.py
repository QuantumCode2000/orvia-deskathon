from unittest.mock import Mock

from sqlalchemy.orm import Session

from backend import ai
from backend.agents import Intent, OPERATIONS
from backend.models import Company
from backend.tests.test_core import COFFEE, MARKET, client


def test_each_supported_operation_provides_its_business_destination(client, monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test')
    stock = client.get(MARKET + '/dashboard').json()['products']
    item = next(p for p in stock if p['sku'] == 'BEB-001')
    product = {'page': 'inventory', 'filter': 'product', 'productId': item['id']}
    report = {'page': 'sales', 'filter': 'report'}
    seen = set()

    def run(kind, text, expected=None, **extra):
        response = client.post(MARKET + '/commands', json={'text': text, 'requestId': kind, **extra})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result['interpreter']['operation'] == kind
        if expected:
            assert result['view'] == expected
        seen.add(kind)
        return result

    monkeypatch.setattr(ai, 'interpret', Mock(return_value=(Intent('quote', 'beb-001', 2), '', {})))
    run('quote', '¿Por cuánto me salen dos Coca-Colas?', product)
    run('catalog', 'Muéstrame el catálogo', {'page': 'inventory', 'filter': 'all'})
    run('stock', 'Consulta el stock de Coca-Cola', product)
    run('low_stock', 'Consulta el stock bajo', {'page': 'inventory', 'filter': 'reorder'})
    run('in', 'Ingresa 2 Coca-Colas', product)
    run('purchase', 'Compré 2 cajas de Coca-Cola de 6 unidades a 4 Bs por unidad', product)
    run('out', 'Retira 2 Coca-Colas', product)
    run('price', 'Cambia el precio de Coca-Cola a 8,50', product)
    created = run('create', 'Crea el producto Té | SKU TE-77 | categoría Infusiones | precio 9 | costo 2 | stock 0 | mínimo 4')
    assert created['view'] == {**product, 'productId': created['product']['id']}
    sale = run('sale', 'Vende 1 Coca-Cola')
    assert sale['view'] == {'page': 'sales', 'filter': 'receipt', 'saleId': sale['sale']['id']}
    run('summary', 'Resume las ventas de hoy', report)
    run('sales_history', 'Ventas totales', report)
    run('report_export', '¿Y en CSV?', report, previousReportId='summary')
    for name, section in [('sales', 'ventas'), ('audit', 'auditoría'), ('company', 'empresa'), ('live', 'en vivo')]:
        run('open_' + name, 'Abre ' + section, {'page': name})
    run('lookup', 'Busca el producto BEB-001', product)
    def tool(kind, text, args, expected=None):
        monkeypatch.setattr(ai, 'interpret', Mock(return_value=(Intent(kind, args=args), '', {})))
        return run(kind, text, expected)
    all_products = {'page': 'inventory', 'filter': 'all'}
    tool('warehouse_create', 'Abre un depósito llamado Anexo', {'name': 'Anexo'}, all_products)
    tool('transfer', 'Pasa dos Coca-Colas de Principal a Anexo',
         {'source': 'Principal', 'destination': 'Anexo', 'quantity': 2, 'sku': item['sku']}, all_products)
    assert tool('warehouse_list', 'Dime qué hay en cada almacén', {}, all_products)['warehouses']
    tool('stock_set', 'Conté cinco Coca-Colas en Principal', {'name': 'Principal', 'sku': item['sku'], 'quantity': 5}, product)
    run('out_all', 'Quita todas las Coca-Colas del inventario', product)
    assert tool('price_analysis', 'Revisa mis márgenes', {}, all_products)['priceAnalysis']['rows']
    tool('product_edit', 'Cambia la categoría del té', {'sku': 'TE-77', 'category': 'Despensa'})
    proposed = tool('product_archive', 'Retira el té del catálogo', {'sku': 'TE-77'})
    confirm = {'requestId': 'confirmar-archivo', 'text': 'Sí, retirar el producto',
               'clarification': proposed['clarification']}
    response = client.post(MARKET + '/commands', json=confirm)
    assert response.status_code == 200, response.text
    assert response.json()['view'] == all_products
    assert client.post(MARKET + '/commands', json=confirm).json() == response.json()
    assert seen == set(OPERATIONS)


def test_navigation_does_not_execute_a_pending_write(client):
    previous = client.get(COFFEE + '/dashboard').json()
    result = client.post(COFFEE + '/commands', json={
        'text': 'Llévame a auditoría', 'requestId': 'open-audit',
        'clarification': {'original': 'Quiero registrar una venta', 'question': '¿De qué producto?'},
    }).json()
    assert result['view'] == {'page': 'audit'}
    current = client.get(COFFEE + '/dashboard').json()
    assert current['sales'] == previous['sales'] and current['products'] == previous['products']


def test_unsupported_request_only_suggests_enabled_capabilities(client, monkeypatch):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test')
    monkeypatch.setattr(ai, 'interpret', Mock(return_value=(None, '', {'outcome': 'unsupported'})))
    with Session(client.app.state.engine) as db, db.begin():
        db.get(Company, 'cafe-altura').modules = ['audit']
    result = client.post(COFFEE + '/commands', json={'text': 'Reserva un vuelo', 'requestId': 'off'}).json()
    assert 'view' not in result and 'clarification' not in result
    assert 'auditoría' in result['message'] and 'empresa' in result['message']
    assert 'ventas' not in result['message'] and 'existencias' not in result['message']
    denied = client.post(COFFEE + '/commands', json={'text': 'Abre ventas', 'requestId': 'no-sales'})
    assert denied.status_code == 403 and 'view' not in denied.json()
