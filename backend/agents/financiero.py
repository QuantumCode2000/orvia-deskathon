"""Agente financiero. Registra importes y obtiene informes de la empresa."""
from ..chat_tools import execute_tool
from ..sales_reports import create_report, report_for
from ..services import settle_sale
from .commands import State
from .role import Specialist

agent = Specialist('Financiero', frozenset({'summary', 'sales_history', 'report_export', 'price_analysis'}),
                   'Identifica el período pedido. Obtén ingresos, costos y márgenes mediante las herramientas.')


def review_intake(rows, progress):
    """Check each price pair, then calculate the value of the opening stock in cents."""
    from decimal import Decimal
    pending = sum('price' not in row or 'cost' not in row for row in rows)
    if pending:
        progress('Financiero', f'Falta completar el costo o el precio de venta en {pending} de {len(rows)} fichas.')
        return False
    if all('stock' in row for row in rows):
        total = sum(int(Decimal(str(row['cost'])) * 100) * row['stock'] for row in rows)
        progress('Financiero', f'Costo total de las existencias iniciales de {len(rows)} productos · Bs {total / 100:.2f}.')
    return True


def finance(state: State) -> dict:
    ctx = state['ctx']
    intent = state['intent']
    labels = {'purchase': 'Valorando las existencias con el costo del nuevo lote',
              'sale': 'Registrando el ingreso y el costo de la venta',
              'report_export': 'Preparando la descarga del informe anterior',
              'price_analysis': 'Calculando los márgenes con los costos y precios actuales'}
    ctx.progress('Financiero', labels.get(intent.kind, 'Consultando las ventas y calculando sus totales'))
    steps = state['steps'] + ['Agente financiero']
    if intent.kind == 'purchase':
        from ..purchases import settle
        response = settle(ctx, state['item'], state['record'], steps)
    elif state['intent'].kind == 'sale':
        response = settle_sale(ctx, state['record'], steps, state['item'].stock)
    elif intent.kind == 'price_analysis':
        response = execute_tool(ctx, intent, steps)
    else:
        report = (report_for(ctx, intent.report_ref) if intent.kind == 'report_export' else
                  create_report(ctx, 'all' if intent.kind == 'sales_history' else 'today'))
        period = 'Hoy' if report['scope'] == 'today' else 'En todo el historial'
        count = report['count']
        sales = 'venta' if count == 1 else 'ventas'
        verb = 'se registró' if count == 1 else 'se registraron'
        message = (f"{period} {verb} {count} {sales} por Bs {report['revenue']:,.2f}. "
                   f"El costo fue Bs {report['cost']:,.2f} y la utilidad bruta Bs {report['profit']:,.2f}.")
        ctx.log('Resumen de ventas', message, 'query', steps)
        response = {'message': message, 'steps': steps, 'salesReport': report}
    return {'steps': steps, 'response': response}
