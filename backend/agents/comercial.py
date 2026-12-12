"""Agente comercial. Selecciona herramientas de venta y cotización."""
from ..services import new_sale
from .commands import State
from .role import Specialist

agent = Specialist('Comercial', frozenset({'sale', 'quote', 'open_sales'}),
                   'Distingue las ventas de las consultas sobre precios y presupuestos. Usa el contexto para saber qué quiere cotizar.')


def bolivianos(cents: int) -> str:
    whole, fraction = divmod(cents, 100)
    return f'Bs {whole},{fraction:02d}'


def commercial(state: State) -> dict:
    label = ('Calculando la cotización' if state['intent'].kind == 'quote'
             else 'Verificando el precio y la disponibilidad para la venta')
    state['ctx'].progress('Comercial', label)
    if state['intent'].kind == 'quote':
        ctx, item, quantity = state['ctx'], state['item'], state['intent'].quantity
        args = state['intent'].args or {}
        basis = args.get('basis', 'sale')
        price = item.unit_cost if basis == 'cost' else item.unit_price
        total = price * quantity
        if basis == 'cost':
            message = (f'Reponer {quantity} unidades de {item.name} costaría {bolivianos(total)} '
                       f'al costo registrado de {bolivianos(price)} por unidad.')
        else:
            message = f'{quantity} × {item.name} a precio de venta de {bolivianos(price)} por unidad. Total {bolivianos(total)}.'
        quote = {'sku': item.sku, 'product': item.name, 'quantity': quantity,
                 'basis': basis, 'unitPrice': price / 100, 'total': total / 100, 'currency': 'BOB'}
        budget = args.get('budget_cents')
        if budget is not None:
            balance = budget - total
            if balance < 0:
                comparison = f'te faltan {bolivianos(-balance)}'
            elif balance > 0:
                comparison = f'te sobran {bolivianos(balance)}'
            else:
                comparison = 'te alcanza justo'
            message += f' Con {bolivianos(budget)} {comparison}.'
            quote.update(budget=budget / 100, balance=balance / 100)
        steps = state['steps'] + ['Agente comercial']
        ctx.log('Cotización consultada', message, 'query', steps)
        return {'steps': steps, 'response': {'message': message, 'steps': steps, 'quote': quote}}
    sale = new_sale(state['ctx'], state['item'], state['intent'].quantity)
    return {'record': sale, 'steps': state['steps'] + ['Agente comercial']}
