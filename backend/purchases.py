"""Recepciones valoradas. El movimiento y el costo se guardan en la misma transacción."""
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException
from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, String, select
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base, new_id
from .services import iso_time, move_stock, product_json
from .warehouses import _existing_warehouse, _product_balances, _set_allocation, PRIMARY_NAME


class Purchase(Base):
    __tablename__ = 'purchases'
    __table_args__ = (
        ForeignKeyConstraint(['company_id', 'product_id'], ['products.company_id', 'products.id']),
        CheckConstraint('pack_count > 0 AND pack_size > 0 AND quantity = pack_count * pack_size'),
        CheckConstraint('total >= 0 AND previous_stock >= 0'),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(String(64), index=True)
    product_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    sku: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(120))
    warehouse: Mapped[str] = mapped_column(String(120))
    pack_name: Mapped[str] = mapped_column(String(60))
    pack_count: Mapped[int]
    pack_size: Mapped[int]
    quantity: Mapped[int]
    total: Mapped[int] = mapped_column(BigInteger)
    previous_cost: Mapped[int]
    previous_stock: Mapped[int]
    average_cost: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def rounded(cents, units):
    return int((Decimal(cents) / units).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def describe(row):
    return dict(id=row.id, productId=row.product_id, sku=row.sku, product=row.name,
                createdAt=iso_time(row.created_at), quantity=row.quantity, warehouse=row.warehouse,
                packName=row.pack_name, packSize=row.pack_size, packCount=row.pack_count,
                total=row.total / 100, unitCost=rounded(row.total, row.quantity) / 100,
                previousStock=row.previous_stock, stock=row.previous_stock + row.quantity,
                previousCost=row.previous_cost / 100, averageCost=row.average_cost / 100)


def list_purchases(ctx, product_id):
    ctx.allow('inventory', 'finance')
    ctx.product(product_id)
    rows = ctx.db.scalars(select(Purchase).where(
        Purchase.company_id == ctx.company.id, Purchase.product_id == product_id
    ).order_by(Purchase.created_at.desc(), Purchase.id.desc()))
    return {'purchases': [describe(row) for row in rows]}


def receive(ctx, item, intent):
    ctx.allow('inventory', 'finance', write=True)
    args = intent.args or {}
    count, size, quantity = args.get('packCount'), args.get('packSize'), intent.quantity
    total = args.get('totalCents')
    if (any(type(n) is not int or not 1 <= n <= 1_000_000 for n in (count, size, quantity))
            or count * size != quantity):
        raise HTTPException(422, 'El total de unidades no coincide con la presentación de la compra.')
    if type(total) is not int or not 0 <= total <= 999_999_999 * quantity:
        raise HTTPException(422, 'Revisa el costo de compra en bolivianos.')
    key, warehouse = _existing_warehouse(ctx, args.get('warehouse') or PRIMARY_NAME)
    balances, amounts = _product_balances(ctx, item)
    row = Purchase(id=new_id(), company_id=ctx.company.id, user_id=ctx.user_id,
                   product_id=item.id, name=item.name, sku=item.sku, warehouse=warehouse,
                   pack_count=count, pack_size=size, pack_name=args['packName'][:60],
                   quantity=quantity, total=total, previous_cost=item.unit_cost,
                   previous_stock=item.stock, created_at=ctx.now)
    ctx.progress('Inventario', f'{item.name} · {item.stock} disponibles. Recibo {count} × {size} = {quantity} unidades en {warehouse}.')
    move_stock(ctx, item, quantity, f'Compra · lote {row.id} · {warehouse}')
    _set_allocation(ctx, item, key, amounts.get(key, 0) + quantity, balances)
    handoff = f'Nuevo lote de {quantity} unidades por Bs {total / 100:.2f}. Calcular costo promedio.'
    ctx.progress('Inventario', handoff, {'worker':'Inventario', 'tool':'purchase', 'phase':'ready',
                 'fromAgent':'Inventario', 'toAgent':'Financiero', 'text':handoff})
    return row


def settle(ctx, item, row, steps):
    row.average_cost = rounded(row.previous_stock * row.previous_cost + row.total, item.stock)
    ctx.progress('Financiero', f'Costo promedio de {row.name} · Bs {row.previous_cost/100:.2f} → Bs {row.average_cost/100:.2f}. El precio de venta se conserva.')
    item.unit_cost = row.average_cost
    ctx.db.add(row)
    ctx.db.flush()
    _, amounts = _product_balances(ctx, item)
    if item.stock != row.previous_stock + row.quantity or min(amounts.values()) < 0:
        raise HTTPException(409, 'No coincidieron las existencias. Revertí la compra.')
    ctx.progress('Coordinador', f'Verifiqué el lote y el saldo de {item.stock} unidades en inventario.')
    receipt = describe(row)
    detail = (f'{row.name} · {row.pack_count} × {row.pack_size} = {row.quantity} unidades en {row.warehouse}. '
              f'Compra por Bs {row.total / 100:.2f}. Quedan {item.stock} unidades a un costo promedio de Bs {item.unit_cost / 100:.2f}.')
    ctx.log('Compra de mercadería', f'Lote {row.id} · {detail}', 'inventory', steps)
    return {'purchase': receipt, 'message': f'Compra registrada. {detail}', 'steps': steps, 'product': product_json(item)}
