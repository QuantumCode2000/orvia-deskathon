"""Grafo de ejecución, permisos y navegación de los resultados."""
from fastapi import HTTPException
from langgraph.graph import END, START, StateGraph

from ..chat_tools import EXTENDED
from ..services import Context, SALE_MODULES
from .commands import MODULE_VIEWS, Intent, State
from .coordinador import coordinator, route
from .comercial import commercial
from .inventario import inventory
from .financiero import finance


builder = StateGraph(State)
for node in (coordinator, commercial, inventory, finance):
    builder.add_node(node.__name__, node)
builder.add_edge(START, 'coordinator')
builder.add_conditional_edges('coordinator', route, ['commercial', 'inventory', 'finance', END])
builder.add_conditional_edges('commercial', lambda s: 'inventory' if s['intent'].kind == 'sale' else END,
                              ['inventory', END])
builder.add_conditional_edges('inventory', lambda s: 'finance' if s['intent'].kind in {'sale','purchase'} else END,
                              ['finance', END])
builder.add_edge('finance', END)
graph = builder.compile()


OPERATIONS = {
    **{kind: (('inventory',), kind in {'warehouse_create', 'transfer', 'stock_set', 'product_edit', 'product_archive', 'out_all'})
       for kind in EXTENDED},
    **{kind: (modules, False) for kind, (_, _, modules) in MODULE_VIEWS.items()},
    'sale': (SALE_MODULES, True),
    'purchase': (('inventory', 'finance'), True),
    'quote': (('inventory',), False),
    'summary': (('sales', 'finance'), False),
    'sales_history': (('sales', 'finance'), False),
    'report_export': (('sales', 'finance'), False),
    'stock': (('inventory',), False),
    'catalog': (('inventory',), False),
    'low_stock': (('inventory',), False),
    'in': (('inventory',), True),
    'out': (('inventory',), True),
    'create': (('inventory',), True),
    'price': (('inventory',), True),
}


def allowed_operations(ctx: Context) -> list[str]:
    return [name for name, (modules, write) in OPERATIONS.items()
            if (not write or ctx.role == 'owner') and all(m in ctx.company.modules for m in modules)]


def authorize(ctx: Context, kind: str):
    if kind not in OPERATIONS:
        raise HTTPException(422, 'La operación indicada no está disponible.')
    modules, write = OPERATIONS[kind]
    ctx.allow(*modules, write=write)


def execute_intent(ctx: Context, intent: Intent) -> dict:
    authorize(ctx, intent.kind)
    from ..services import product_json
    from .commands import resolve_product
    from .relator import informe
    before = None
    if intent.kind in {'sale','in','out','price','purchase'}:
        before = product_json(resolve_product(ctx, intent.product))
    state = graph.invoke({'ctx': ctx, 'intent': intent})
    result = state['response']
    if before:
        after = product_json(state['item'])
        sku = before['sku']
        # Fail inside the transaction before publishing a successful delivery.
        delta = -intent.quantity if intent.kind in {'out','sale'} else intent.quantity
        if intent.kind == 'price':
            valid = state['item'].unit_price == intent.price_cents and after['stock'] == before['stock']
        else:
            valid = after['stock'] == before['stock'] + delta and after['price'] == before['price']
        if not valid:
            raise HTTPException(409, 'El cambio no coincide con el pedido. Revertí la operación.')
        changes = informe([], {sku:before}, {sku:after}, {})['changes']
        result = {**result, 'workReport': {'changes':changes, 'count':1}}
    if intent.kind in MODULE_VIEWS or intent.kind in EXTENDED:
        return result
    if intent.kind == 'sale':
        view = {'page': 'sales', 'filter': 'receipt', 'saleId': result['sale']['id']}
    elif intent.kind in {'summary', 'sales_history', 'report_export'}:
        view = {'page': 'sales', 'filter': 'report'}
    elif intent.kind in {'catalog', 'low_stock'}:
        view = {'page': 'inventory', 'filter': 'all' if intent.kind == 'catalog' else 'reorder'}
    elif intent.kind in {'stock', 'in', 'out', 'quote', 'create', 'price', 'purchase'}:
        product_id = result['product']['id'] if intent.kind == 'create' else state['item'].id
        view = {'page': 'inventory', 'filter': 'product', 'productId': product_id}
    else:
        raise ValueError(f'Destino pendiente para {intent.kind}')
    return {**result, 'view': view}
