"""Agente de inventario. Opera productos, existencias y almacenes."""
import re

from sqlalchemy import func, select

from ..catalog_tools import active_product
from ..chat_tools import EXTENDED, execute_tool
from ..models import Product
from ..services import add_product, adjust_inventory, change_price, move_stock, product_json
from .commands import AMOUNT, State, normalized
from .role import Specialist
from .alcance import repartir_precios


def contextual_change(text, sku, catalog, scope):
    """Resolve a complete adjustment to one verified item within a compound request."""
    from ..ai import Decision, validated

    phrase = normalized(text).rstrip('.!')
    removal = re.fullmatch(
        r'(?:del inventario )?(?:por favor )?(?:quiero que )?(?:descuent[ae]s?|retir[ae]s?|quit[ae]s?) '
        r'(\d{1,7}) (?:unidades|botellas|piezas|latas)'
        r'(?: (?:por (?:rotura|merma)|porque se (?:han )?(?:roto|rompieron|reventado|reventaron)))?', phrase)
    price = re.fullmatch(
        rf'(?:cambia|actualiza)(?:s|le|les)? (?:el |su )?precio(?: de venta)? (?:a (?:a )?|en )'
        rf'(?:bs\.? )?({AMOUNT})(?: bs| bolivianos)?', phrase)
    if not (removal or price):
        return None
    kind = 'out' if removal else 'price'
    if kind not in scope:
        return None
    proposal = Decision(kind=kind, sku=sku, quantity=int(removal[1]) if removal else None,
                        price=float(price[1].replace(',', '.')) if price else None, newProduct=None, question=None)
    return validated(proposal, text, sku, catalog, set(scope))


class ResponsableInventario(Specialist):
    def subtareas(self, texto, catalog):
        precios = repartir_precios(texto, catalog)
        if precios:
            return [f"Cambia el precio de {p['sku']} a {importe}" for p, importe in precios]
        return [texto]


agent = ResponsableInventario('Inventario', frozenset({
    'lookup', 'stock', 'catalog', 'low_stock', 'in', 'out', 'out_all', 'create', 'price', 'purchase',
    'product_edit', 'product_archive', 'warehouse_list', 'warehouse_create', 'transfer', 'stock_set',
}), 'Distingue una salida por pérdida, una venta y un conteo final. Usa el artículo ya identificado '
    'en la conversación cuando la persona continúa hablando de él.')


def free_sku(ctx, sku):
    """An archived product keeps its code, so a generated code takes the next free suffix."""
    taken = set(ctx.db.scalars(select(Product.sku).where(
        Product.company_id == ctx.company.id, Product.sku.startswith(sku, autoescape=True))))
    candidate, number = sku, 1
    while candidate in taken:
        number += 1
        candidate = f'{sku}-{number}'
    return candidate


def inventory(state: State) -> dict:
    ctx, intent = state['ctx'], state['intent']
    labels = {'purchase': 'Verificando el producto y la presentación del nuevo lote',
              'sale': 'Aplicando la salida de unidades', 'in': 'Procesando la entrada de unidades',
              'out': 'Procesando la salida de unidades', 'out_all': 'Verificando el saldo disponible para la salida total',
              'create': 'Dando de alta el producto',
              'price': 'Actualizando el precio del catálogo', 'catalog': 'Consultando el catálogo completo',
              'lookup': 'Buscando el producto en el catálogo', 'low_stock': 'Revisando los mínimos de reposición',
              'product_edit': 'Actualizando la ficha del producto', 'product_archive': 'Verificando la retirada del catálogo',
              'warehouse_list': 'Consultando saldos por almacén', 'warehouse_create': 'Registrando el almacén',
              'transfer': 'Comprobando el saldo y trasladando las unidades', 'stock_set': 'Conciliando el conteo físico'}
    ctx.progress('Inventario', labels.get(intent.kind, 'Consultando las existencias'))
    steps = state['steps'] + ['Agente de inventario']
    if intent.kind == 'purchase':
        from ..purchases import receive
        return {'record': receive(ctx, state['item'], intent), 'steps': steps}
    if intent.kind in EXTENDED:
        return {'steps': steps, 'response': execute_tool(ctx, intent, steps)}
    if intent.kind == 'sale':
        sale = state['record']
        move_stock(ctx, state['item'], -sale.quantity, sale.number, sale.id)
        return {'steps': steps}
    if intent.kind == 'catalog':
        count = ctx.db.scalar(select(func.count(Product.id)).where(Product.company_id == ctx.company.id, active_product()))
        if count:
            items = '1 producto registrado' if count == 1 else f'{count} productos registrados'
            message = f'En Inventario puedes ver el catálogo completo de {ctx.company.name}: {items}.'
        else:
            message = f'El inventario de {ctx.company.name} aún no tiene productos registrados.'
        ctx.log('Consulta de catálogo', message, 'query', steps)
        response = {'message': message, 'steps': steps}
    elif intent.kind == 'create':
        data = intent.new_product
        if (intent.args or {}).get('generated_sku'):
            data = data.model_copy(update={'sku': free_sku(ctx, data.sku)})
        item = add_product(ctx, data, steps)
        response = {'message': f'Producto creado. {item.name} ({item.sku}) con {item.stock} unidades.',
                    'steps': steps, 'product': product_json(item)}
    elif intent.kind == 'price':
        item = state['item']
        change_price(ctx, item, intent.price_cents, steps)
        response = {'message': f'Precio actualizado. {item.name} cuesta Bs {item.unit_price / 100:.2f}.',
                    'steps': steps, 'product': product_json(item)}
    elif intent.kind in ('in', 'out'):
        quantity = intent.quantity if intent.kind == 'in' else -intent.quantity
        response = adjust_inventory(ctx, state['item'], quantity, 'Comando de inventario', steps)
    else:
        if intent.kind == 'low_stock':
            items = ctx.db.scalars(select(Product).where(
                Product.company_id == ctx.company.id, active_product(), Product.stock <= Product.min_stock,
            ).order_by(Product.stock, Product.name)).all()
            details = ', '.join(f'{p.name} ({p.stock})' for p in items)
            message = f'Productos con stock bajo: {details}.' if items else 'Todos los productos tienen stock suficiente.'
        else:
            item = state['item']
            message = f'Hay {item.stock} unidades de {item.name}. El mínimo es {item.min_stock}.'
        ctx.log('Consulta de inventario', message[:800], 'query', steps)
        response = {'message': message, 'steps': steps}
    return {'steps': steps, 'response': response}
