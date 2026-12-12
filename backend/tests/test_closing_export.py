from backend.tests.test_core import COFFEE, MARKET, client, post_command


def test_closing_is_a_company_scoped_daily_snapshot(client):
    report = post_command(client, 'Qué ventas hubo hoy', 'corte').json()['salesReport']
    path = '/sales-reports/corte/cierre.json'
    response = client.get(MARKET + path)
    data = response.json()
    assert data['formato'] == 'orvia.cierre.v1'
    assert data['empresa'] == 'Mercado Andino' and data['moneda'] == 'BOB'
    assert (data['ventas'], data['corte'], data['fecha']) == (report['count'], report['asOf'], report['date'])
    assert data['centavos'] == round(report['revenue'] * 100)
    assert 'attachment;' in response.headers['Content-Disposition']
    assert client.get(COFFEE + path).status_code == 404
    post_command(client, 'Vende 1 Coca-Cola', 'nueva')
    assert client.get(MARKET + path).json() == data
    post_command(client, 'Muéstrame las ventas totales', 'hist')
    assert client.get(MARKET + '/sales-reports/hist/cierre.json').status_code == 422
