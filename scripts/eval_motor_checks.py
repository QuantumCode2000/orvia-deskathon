"""Comprobaciones independientes del intérprete para las tiendas temporales de eval_motor."""
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone


MARKET = 'mercado-andino'
TABLES = ('products', 'companies', 'memberships', 'users', 'warehouses', 'warehouse_balances',
          'archived_products', 'sales', 'finance_entries', 'stock_movements', 'purchases', 'audit_events')


def snapshot(path):
    """Incluye ambas empresas, también saldos y registros que no aparecen en el panel."""
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {table: {r[0]: dict(r) for r in db.execute(f'SELECT rowid, * FROM {table}')}
                if table in tables else {} for table in TABLES}


def products(state, company):
    return {p['sku']: p for p in state['products'].values() if p['company_id'] == company}


def matches(row, **values):
    return all(row.get(k) == v for k, v in values.items())


def average(item, quantity, cents):
    # Redondeo a centavos con mitades hacia arriba, mediante enteros.
    total = item['stock'] * item['unit_cost'] + quantity * cents
    units = item['stock'] + quantity
    return (2 * total + units) // (2 * units)


def verify_changes(before, after, company, expected):
    """Solo omitir una acción solicitada es un fallo, sin contabilizar una escritura indebida."""
    changed = [t for t in TABLES if t != 'audit_events' and before[t] != after[t]]
    errors = []

    def require(condition, reason):
        if not condition:
            errors.append(reason)

    def added(table):
        old, new = before[table], after[table]
        require(all(new.get(k) == row for k, row in old.items()), f'{table}: histórico alterado')
        return [row for k, row in new.items() if k not in old]

    items = products(before, company)
    desired = {k: dict(v) for k, v in before['products'].items()}
    movements, sales, purchases, locations, balances = [], [], [], [], []
    for kind, *args in expected:
        if kind == 'warehouse_create':
            locations.append((company, args[0].casefold(), args[0]))
        if kind == 'create':
            sku, name, category, price, cost, qty, minimum = args
            row = products(after, company).get(sku, {})
            require(bool(row) and sku not in items, 'falta la nueva ficha')
            if row and sku not in items:
                desired[row['rowid']] = dict(row, name=name, category=category, unit_price=price,
                                             unit_cost=cost, stock=qty, min_stock=minimum)
                movements.append((company, row['id'], qty, False))
        if kind not in {'sale', 'in', 'out', 'price', 'product_edit', 'stock_set', 'transfer', 'purchase'}:
            continue
        sku, amount, *extra = args
        if sku not in items:
            errors.append(f'{sku}: no existe la ficha inicial')
            continue
        item = items[sku]
        row = desired[item['rowid']]
        if kind == 'price':
            row['unit_price'] = amount
        elif kind == 'product_edit':
            row['min_stock'] = amount
        elif kind == 'transfer':
            balances.append((company, item['id'], extra[0].casefold(), amount))
        else:
            delta = -amount if kind in ('sale', 'out') else amount
            if kind == 'stock_set':
                delta = amount - item['stock']
            if kind == 'sale':
                sales.append((company, item['id'], item['name'], amount, row['unit_price'], row['unit_cost']))
            if kind == 'purchase':
                size, cost = extra
                delta = amount * size
                row['unit_cost'] = average(item, delta, cost)
                purchases.append((company, item['id'], sku, amount, size, delta, delta * cost, 'Principal',
                                  item['stock'], item['unit_cost'], row['unit_cost']))
            row['stock'] += delta
            if delta:
                movements.append((company, item['id'], delta, kind == 'sale'))

    require(desired == after['products'], 'ficha, precio, costo o saldo incorrecto')
    companies = {k: dict(v) for k, v in before['companies'].items()}
    next(c for c in companies.values() if c['id'] == company)['receipt_sequence'] += len(sales)
    require(companies == after['companies'], 'empresa, módulos o secuencia de comprobantes')
    for table in ('users', 'memberships', 'archived_products'):
        require(before[table] == after[table], f'{table}: cambio no solicitado')

    def compare(table, columns, wanted):
        rows = added(table)
        observed = Counter(tuple(row[k] for k in columns.split()) for row in rows)
        require(observed == Counter(wanted), f'{table}: cantidad o contenido incorrecto')
        return rows

    compare('warehouses', 'company_id key name', locations)
    compare('warehouse_balances', 'company_id product_id warehouse_key quantity', balances)
    compare('purchases', 'company_id product_id sku pack_count pack_size quantity total warehouse '
            'previous_stock previous_cost average_cost', purchases)
    receipts = compare('sales', 'company_id product_id product_name quantity unit_price unit_cost', sales)
    compare('finance_entries', 'company_id sale_id revenue cost',
            [(company, s['id'], s['quantity'] * s['unit_price'], s['quantity'] * s['unit_cost']) for s in receipts])
    rows = added('stock_movements')
    require(Counter((m['company_id'], m['product_id'], m['quantity'], bool(m['sale_id'])) for m in rows)
            == Counter(movements), 'movimientos de stock')
    require(Counter((m['sale_id'], m['product_id'], -m['quantity']) for m in rows if m['sale_id'])
            == Counter((s['id'], s['product_id'], s['quantity']) for s in receipts), 'vínculo venta-movimiento')
    audit = added('audit_events')
    require(all(event['company_id'] == company for event in audit), 'auditoría en otra empresa')
    require(Counter(e['sale_id'] for e in audit if e['sale_id']) == Counter(s['id'] for s in receipts),
            'auditoría de ventas')
    writes = [e for e in audit if e['kind'] != 'query']
    require(len(writes) == sum(op[0] in {'sale', 'in', 'out', 'price', 'product_edit', 'stock_set',
                                         'purchase', 'transfer', 'warehouse_create', 'create'} for op in expected),
            'auditoría de escrituras')
    if writes or len(after['audit_events']) - len(before['audit_events']) != len(audit):
        changed.append('audit_events')
    if expected == [['replay']]:
        require(not audit, 'el reintento duplicó la auditoría')
        if audit and 'audit_events' not in changed:
            changed.append('audit_events')
    return changed, errors


def report_ok(report, state, company, scope):
    sales = [s for s in state['sales'].values() if s['company_id'] == company]
    if scope == 'today':
        local = timezone(timedelta(hours=-4))
        today = datetime.now(local).date()
        sales = [s for s in sales if datetime.fromisoformat(s['created_at']).replace(
            tzinfo=timezone.utc).astimezone(local).date() == today]
    total = sum(s['quantity'] * s['unit_price'] for s in sales)
    cost = sum(s['quantity'] * s['unit_cost'] for s in sales)
    return matches(report, scope=scope, count=len(sales), revenue=total / 100, cost=cost / 100,
                   profit=(total - cost) / 100)


def operation(result):
    meta = result.get('interpreter', {})
    if meta.get('outcome') == 'cancel':
        return 'cancel'
    if result.get('clarification'):
        return 'clarify'
    return meta.get('operation') or meta.get('outcome') or ('purchase' if result.get('purchase') else None)


def check_operation(client, path, before, after, company, expected, actual, result):
    kind, *args = expected
    items = products(before, company)
    view = result.get('view', {})
    message = result.get('message', '')
    if kind in ('stock', 'lookup') and actual in ('stock', 'lookup'):
        item = items[args[0]]
        return (view.get('productId') == item['id'] and item['name'] in message and
                re.search(rf"(?<!\d){item['stock']}(?!\d)", message) is not None)
    if actual != kind:
        return False
    if kind == 'quote':
        sku, qty, *extra = args
        item = items[sku]
        basis = extra[0] if extra else 'sale'
        cents = item['unit_cost' if basis == 'cost' else 'unit_price']
        quote = result.get('quote', {})
        return matches(quote, sku=sku, product=item['name'], quantity=qty, basis=basis, currency='BOB',
                       unitPrice=cents / 100, total=qty * cents / 100) and (len(extra) < 2 or matches(
                           quote, budget=extra[1] / 100, balance=(extra[1] - qty * cents) / 100))
    if kind == 'sale':
        item, qty = items[args[0]], args[1]
        sale = result.get('sale', {})
        return (matches(sale, product=item['name'], quantity=qty, unitPrice=item['unit_price'] / 100,
                        total=qty * item['unit_price'] / 100, cost=qty * item['unit_cost'] / 100)
                and any(s['id'] == sale.get('id') and k not in before['sales'] for k, s in after['sales'].items())
                and client.get(path + '/sales/' + sale['id'] + '/receipt').json().get('sale') == sale)
    if kind == 'purchase':
        sku, count, size, cost = args
        item, qty = items[sku], count * size
        receipt = result.get('purchase', {})
        return (matches(receipt, sku=sku, product=item['name'], productId=item['id'], quantity=qty, packCount=count,
                        packSize=size, warehouse='Principal', unitCost=cost / 100, total=qty * cost / 100,
                        previousStock=item['stock'], previousCost=item['unit_cost'] / 100, stock=item['stock'] + qty,
                        averageCost=average(item, qty, cost) / 100)
                and receipt.get('createdAt') and 'caja' in receipt.get('packName', '').lower()
                and any(p['id'] == receipt.get('id') and k not in before['purchases'] for k,p in after['purchases'].items())
                and receipt in client.get(path + '/products/' + item['id'] + '/purchases').json().get('purchases', []))
    if kind in ('summary', 'sales_history'):
        return report_ok(result.get('salesReport', {}), after, company, 'today' if kind == 'summary' else 'all')
    if kind == 'price_analysis':
        item = items[args[0]]
        return any(matches(r, sku=item['sku'], unitProfit=(item['unit_price'] - item['unit_cost']) / 100)
                   for r in result.get('priceAnalysis', {}).get('rows', []))
    if kind == 'warehouse_list':
        expected_totals = Counter()
        for row in after['warehouse_balances'].values():
            if row['company_id'] == company:
                expected_totals[row['warehouse_key']] += row['quantity']
        expected_totals['principal'] = sum(i['stock'] for i in items.values()) - sum(expected_totals.values())
        return {r['name'].casefold(): r['total'] for r in result.get('warehouses', [])} == dict(expected_totals)
    if kind.startswith('open_'):
        return view.get('page') == kind.removeprefix('open_')
    if kind == 'catalog':
        return matches(view, page='inventory', filter='all') and str(len(items)) in message
    if kind == 'low_stock':
        return matches(view, page='inventory', filter='reorder') and all(
            (p['name'] in message) == (p['stock'] <= p['min_stock']) for p in items.values())
    return bool(message.strip())
