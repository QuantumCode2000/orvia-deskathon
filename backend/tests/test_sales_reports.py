import csv
from datetime import datetime, timedelta
from decimal import Decimal
from io import StringIO
from sqlalchemy.orm import Session

from backend.models import Company
from backend.services import LA_PAZ
from backend.tests.test_core import COFFEE, MARKET, client, post_command


def test_screenshot_requests_in_read_only_company(client):
    before = client.get(COFFEE + '/dashboard').json()
    text = 'necesito que me digas que ventas existieron el dia de hoy ?'
    result = post_command(client, text, 'today', COFFEE).json()
    report = result['salesReport']
    assert report['scope'] == 'today'
    assert report['count'] == len(report['rows']) == 3
    assert report['revenue'] == sum(s['total'] for s in before['sales'][:3])
    direct = post_command(client, 'puedes sacrme un csv de las ventas de hoy /', 'csv', COFFEE).json()
    assert direct['salesReport']['rows'] == report['rows']
    response = client.get(COFFEE + '/sales-reports/csv/export.csv')
    rows = list(csv.DictReader(StringIO(response.content.decode('utf-8-sig'))))
    assert len(rows) == 3 and response.headers['content-type'].startswith('text/csv')
    assert sum(Decimal(row['Total (Bs)']) for row in rows) == Decimal(str(report['revenue']))
    assert [r['Comprobante'] for r in rows] == [s['number'] for s in report['rows']]
    assert client.get(MARKET + '/sales-reports/csv/export.csv').status_code == 404
    after = client.get(COFFEE + '/dashboard').json()
    assert before['sales'] == after['sales'] and before['products'] == after['products']


def test_history_pages_export_and_replay_share_one_snapshot(client):
    sales = client.get(MARKET + '/dashboard').json()['sales']
    body = post_command(client, 'Muéstrame las ventas totales', 'all').json()
    report = body['salesReport']
    assert report['scope'] == 'all' and report['count'] == len(sales)
    assert len(report['rows']) < report['count']
    assert report['revenue'] == sum(s['total'] for s in sales)
    assert post_command(client, 'Vende 1 Coca-Cola', 'another').status_code == 200
    response = client.post(MARKET + '/commands', json={
        'text': '¿Y en CSV?', 'requestId': 'followup', 'previousReportId': 'all'})
    assert response.json()['salesReport'] == report
    assert post_command(client, 'Muéstrame las ventas totales', 'all').json() == body
    second = client.get(MARKET + '/sales-reports/all', params={'page': 2}).json()['rows']
    assert second[0]['number'] == sales[len(report['rows'])]['number']
    content = client.get(MARKET + '/sales-reports/followup/export.csv').content
    exported = list(csv.DictReader(StringIO(content.decode('utf-8-sig'))))
    assert [r['Comprobante'] for r in exported] == [s['number'] for s in sales]
    with Session(client.app.state.engine) as db, db.begin():
        db.get(Company, 'mercado-andino').modules = ['audit', 'inventory']
    assert client.get(MARKET + '/sales-reports/all/export.csv').status_code == 403
    assert client.get(MARKET + '/sales-reports/all?page=2').status_code == 403


def test_today_changes_at_local_midnight_and_empty_csv_has_headers(client, monkeypatch):
    latest = client.get(COFFEE + '/dashboard').json()['sales'][0]
    local = datetime.fromisoformat(latest['createdAt']).astimezone(LA_PAZ)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    monkeypatch.setattr('backend.main.utc_now', lambda: midnight - timedelta(microseconds=1))
    previous = post_command(client, 'Qué ventas hubo hoy', 'before', COFFEE).json()['salesReport']
    monkeypatch.setattr('backend.main.utc_now', lambda: midnight)
    current = post_command(client, 'Qué ventas hubo hoy', 'after', COFFEE).json()['salesReport']
    assert previous['count'] == 3 and current['rows'] == [] and current['revenue'] == 0
    assert current['historicalRevenue'] == previous['historicalRevenue'] > 0
    raw = client.get(COFFEE + '/sales-reports/after/export.csv').content.decode('utf-8-sig')
    assert len(raw.splitlines()) == 1 and 'Comprobante' in raw
    assert len(client.get(COFFEE + '/sales-reports/before').json()['rows']) == 3
