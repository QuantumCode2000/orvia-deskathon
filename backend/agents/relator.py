"""El relator del coordinador reúne las entregas verificadas dentro de la transacción."""
from sqlalchemy import select

from ..catalog_tools import active_product
from ..models import Product
from ..services import product_json


def fichas(ctx, skus):
    if not skus:
        return {}
    rows = ctx.db.scalars(select(Product).where(Product.company_id == ctx.company.id,
                                                Product.sku.in_(skus), active_product()))
    return {p.sku: product_json(p) for p in rows}


def informe(rows, antes, despues, protegidos):
    etiquetas = {'price':'Precio', 'stock':'Stock', 'cost':'Costo', 'minStock':'Mínimo',
                 'category':'Categoría', 'name':'Nombre'}
    cambios = []
    for sku in sorted(antes.keys() | despues.keys()):
        previo, final = antes.get(sku, {}), despues.get(sku, {})
        for field, label in etiquetas.items():
            if previo.get(field) != final.get(field):
                cambios.append({'sku':sku, 'product':(final or previo)['name'], 'field':label,
                                'before':previo.get(field), 'after':final.get(field)})
    return {'changes':cambios, 'protected':list(protegidos.values()),
            'deliveries':[r['requestId'] for r in rows], 'count':len(rows)}
