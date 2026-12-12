"""Herramientas del catálogo activo y análisis a precios vigentes, en bolivianos."""

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import TYPE_CHECKING

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, String, select
from sqlalchemy.orm import Mapped, mapped_column

from .inputs import ProductDraft
from .models import Base, Product

if TYPE_CHECKING:
    from .services import Context


class ArchivedProduct(Base):
    __tablename__ = 'archived_products'
    __table_args__ = (
        ForeignKeyConstraint(['company_id', 'product_id'], ['products.company_id', 'products.id']),
    )
    company_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    product_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    archived_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def active_product():
    """Filtro del catálogo operativo. Los comprobantes conservan la fila original."""
    return ~select(ArchivedProduct.product_id).where(
        ArchivedProduct.company_id == Product.company_id, ArchivedProduct.product_id == Product.id,
    ).correlate(Product).exists()


EDIT_FIELDS = {
    'name': ('name', 'Nombre'), 'category': ('category', 'Categoría'),
    'minStock': ('min_stock', 'Stock mínimo'), 'cost': ('unit_cost', 'Costo unitario'),
}


def _percentage(profit: int, revenue: int) -> Decimal | None:
    if revenue == 0:
        return None
    return Decimal(profit) * 100 / Decimal(revenue)


def _rounded(margin: Decimal | None) -> float | None:
    return float(margin.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)) if margin is not None else None


def _price_analysis(ctx: 'Context', items: list[Product], single: bool, steps: list[str]) -> dict:
    rows = []
    stock_revenue = stock_cost = 0
    for item in items:
        profit = item.unit_price - item.unit_cost
        stock_revenue += item.stock * item.unit_price
        stock_cost += item.stock * item.unit_cost
        rows.append({
            'id': item.id, 'name': item.name, 'sku': item.sku, 'stock': item.stock,
            'price': item.unit_price / 100, 'cost': item.unit_cost / 100, 'unitProfit': profit / 100,
            'marginPct': _percentage(profit, item.unit_price),
        })
    rows.sort(key=lambda row: (row['marginPct'] is None, row['marginPct'], row['sku']))
    for row in rows:
        row['marginPct'] = _rounded(row['marginPct'])
    stock_profit = stock_revenue - stock_cost
    stock_margin = _rounded(_percentage(stock_profit, stock_revenue))
    view = {'page': 'inventory', 'filter': 'all'}
    if single:
        row = rows[0]
        margin = row['marginPct']
        message = (f"{row['name']} ({row['sku']}) se vende a Bs {row['price']:.2f} y cuesta "
                   f"Bs {row['cost']:.2f}. La utilidad bruta por unidad es Bs {row['unitProfit']:.2f}. ")
        message += (f'El margen sobre el precio de venta es {margin:.2f} %.' if margin is not None
                    else 'Con precio de venta cero, el porcentaje de margen es indefinido.')
        view = {'page': 'inventory', 'filter': 'product', 'productId': row['id']}
    elif rows:
        count = '1 producto' if len(rows) == 1 else f'{len(rows)} productos'
        message = (f'Analicé {count}. Al vender las existencias al precio actual, '
                   f'la utilidad bruta sería Bs {stock_profit / 100:,.2f}.')
        if stock_margin is not None:
            message += f' El margen bruto sobre ese valor de venta es {stock_margin:.2f} %.'
        if rows[0]['marginPct'] is not None:
            message += f" El menor margen porcentual es el de {rows[0]['name']} ({rows[0]['marginPct']:.2f} %)."
        zero_price = sum(row['price'] == 0 for row in rows)
        if zero_price:
            count = 'Un producto tiene' if zero_price == 1 else f'{zero_price} productos tienen'
            message += f' {count} precio de venta cero y margen porcentual indefinido.'
    else:
        message = 'El catálogo activo está vacío.'
    ctx.log('Análisis de precios', message[:800], 'query', steps)
    result = {
        'message': message, 'steps': steps, 'view': view,
        'priceAnalysis': {
            'currency': 'BOB', 'rows': rows, 'stockRevenue': stock_revenue / 100,
            'stockCost': stock_cost / 100, 'stockProfit': stock_profit / 100, 'stockMarginPct': stock_margin,
        },
    }
    if single:
        result['subjectSku'] = rows[0]['sku']
    return result


def _edit(ctx: 'Context', item: Product, data: ProductDraft, steps: list[str]) -> dict:
    from .services import product_json

    changes = []
    for key, (attribute, label) in EDIT_FIELDS.items():
        value = getattr(data, key)
        if value is None:
            continue
        previous = getattr(item, attribute)
        if key == 'cost':
            value = int(value * 100)
            description = f'{label} de Bs {previous / 100:.2f} a Bs {value / 100:.2f}'
        else:
            description = f'{label} de «{previous}» a «{value}»'
        if previous != value:
            setattr(item, attribute, value)
            changes.append(description)
    message = (f"Actualicé {item.sku}. {'. '.join(changes)}." if changes
               else f'{item.name} ({item.sku}) ya tiene los valores indicados.')
    ctx.log('Producto actualizado' if changes else 'Consulta de producto',
            message, 'product' if changes else 'query', steps)
    return {'message': message, 'steps': steps, 'product': product_json(item),
            'view': {'page': 'inventory', 'filter': 'product', 'productId': item.id}}


def execute_catalog(ctx: 'Context', kind: str, args: dict, steps: list[str]) -> dict:
    """Ejecutar en la transacción de empresa del comando, tras confirmar el archivo."""
    if kind not in {'price_analysis', 'product_edit', 'product_archive'}:
        raise HTTPException(422, 'Operación de catálogo desconocida.')
    ctx.allow('inventory', write=kind != 'price_analysis')
    allowed = {'sku', *EDIT_FIELDS} if kind == 'product_edit' else {'sku'}
    if not isinstance(args, dict) or set(args) - allowed:
        raise HTTPException(422, 'Revisa los campos de la operación de catálogo.')
    try:
        data = ProductDraft.model_validate(args)
    except ValidationError:
        raise HTTPException(422, 'Revisa el SKU, los datos del producto y los importes.') from None
    if kind != 'price_analysis' and not data.sku:
        raise HTTPException(422, 'Indica el SKU del producto.')
    if kind == 'product_edit' and all(getattr(data, key) is None for key in EDIT_FIELDS):
        raise HTTPException(422, 'Indica el nuevo nombre, categoría, costo o stock mínimo.')

    query = select(Product).where(Product.company_id == ctx.company.id, active_product())
    if data.sku:
        query = query.where(Product.sku == data.sku.upper())
    items = list(ctx.db.scalars(query))
    if data.sku and not items:
        raise HTTPException(404, 'No encontré ese SKU en el catálogo activo de esta empresa.')
    if kind == 'price_analysis':
        return _price_analysis(ctx, items, bool(data.sku), steps)
    item = items[0]
    if kind == 'product_edit':
        return _edit(ctx, item, data, steps)
    if item.stock != 0:
        raise HTTPException(409, f'{item.name} tiene {item.stock} unidades. Para archivarlo, el stock debe ser cero.')
    ctx.db.add(ArchivedProduct(company_id=ctx.company.id, product_id=item.id,
                               user_id=ctx.user_id, archived_at=ctx.now))
    message = f'Archivé {item.name} ({item.sku}). Sus ventas y movimientos quedan en el historial.'
    ctx.log('Producto archivado', message, 'product', steps)
    return {'message': message, 'steps': steps, 'subjectSku': item.sku,
            'view': {'page': 'inventory', 'filter': 'all'}}
