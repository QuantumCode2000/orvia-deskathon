"""Existencias por almacén. El saldo de Principal es el inventario total menos lo distribuido."""

import unicodedata
from collections import defaultdict
from typing import TYPE_CHECKING

from fastapi import HTTPException
from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Integer, String, select
from sqlalchemy.orm import Mapped, mapped_column

from .catalog_tools import active_product
from .models import Base, Product

if TYPE_CHECKING:
    from .services import Context


PRIMARY_KEY = 'principal'
PRIMARY_NAME = 'Principal'


class Warehouse(Base):
    __tablename__ = 'warehouses'
    company_id: Mapped[str] = mapped_column(ForeignKey('companies.id'), primary_key=True)
    key: Mapped[str] = mapped_column(String(240), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))


class WarehouseBalance(Base):
    __tablename__ = 'warehouse_balances'
    __table_args__ = (
        ForeignKeyConstraint(['company_id', 'warehouse_key'], ['warehouses.company_id', 'warehouses.key']),
        ForeignKeyConstraint(['company_id', 'product_id'], ['products.company_id', 'products.id']),
        CheckConstraint('quantity >= 0'),
    )
    company_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    product_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    warehouse_key: Mapped[str] = mapped_column(String(240), primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer)


def _warehouse_name(value: object) -> tuple[str, str]:
    if not isinstance(value, str) or any(unicodedata.category(ch) == 'Cc' for ch in value):
        raise HTTPException(422, 'Indica el nombre del almacén.')
    name = unicodedata.normalize('NFC', ' '.join(value.split()))
    if not 1 <= len(name) <= 80 or not any(ch.isalnum() for ch in name):
        raise HTTPException(422, 'Indica un nombre de almacén de hasta 80 caracteres.')
    folded = unicodedata.normalize('NFD', name.casefold())
    return ''.join(ch for ch in folded if not unicodedata.combining(ch)), name


def _existing_warehouse(ctx: 'Context', value: object) -> tuple[str, str]:
    key, name = _warehouse_name(value)
    if key == PRIMARY_KEY:
        return key, PRIMARY_NAME
    warehouse = ctx.db.get(Warehouse, (ctx.company.id, key))
    if warehouse is None:
        raise HTTPException(404, f'No encontré el almacén «{name}» en esta empresa.')
    return key, warehouse.name


def _warehouse_list(ctx: 'Context') -> list[dict]:
    locations = ctx.db.scalars(select(Warehouse).where(Warehouse.company_id == ctx.company.id)
                               .order_by(Warehouse.key))
    rows = {PRIMARY_KEY: {'name': PRIMARY_NAME, 'total': 0, 'balances': []}}
    for location in locations:
        rows[location.key] = {'name': location.name, 'total': 0, 'balances': []}
    allocated = defaultdict(list)
    for balance in ctx.db.scalars(select(WarehouseBalance).where(
        WarehouseBalance.company_id == ctx.company.id, WarehouseBalance.quantity > 0,
    )):
        allocated[balance.product_id].append((balance.warehouse_key, balance.quantity))
    products = ctx.db.scalars(select(Product).where(
        Product.company_id == ctx.company.id, active_product(),
    ).order_by(Product.sku))
    for item in products:
        locations_for_item = allocated[item.id]
        principal = item.stock - sum(quantity for _, quantity in locations_for_item)
        for key, quantity in [(PRIMARY_KEY, principal), *locations_for_item]:
            rows[key]['total'] += quantity
            rows[key]['balances'].append({'sku': item.sku, 'product': item.name, 'quantity': quantity})
    return list(rows.values())


def allocate_withdrawal(ctx: 'Context', item: Product, remaining_stock: int):
    # Sales and adjustments without a location use Principal first, then warehouses by name.
    balances = ctx.db.scalars(select(WarehouseBalance).where(
        WarehouseBalance.company_id == ctx.company.id, WarehouseBalance.product_id == item.id,
        WarehouseBalance.quantity > 0,
    ).order_by(WarehouseBalance.warehouse_key)).all()
    pending = sum(balance.quantity for balance in balances) - remaining_stock
    for balance in balances:
        if pending <= 0:
            break
        consumed = min(pending, balance.quantity)
        balance.quantity -= consumed
        pending -= consumed


def _catalog_item(ctx: 'Context', sku: object) -> Product:
    if not isinstance(sku, str) or not 1 <= len(sku.strip()) <= 48:
        raise HTTPException(422, 'Indica el SKU del producto.')
    item = ctx.db.scalar(select(Product).where(
        Product.company_id == ctx.company.id, Product.sku == sku.strip().upper(), active_product(),
    ))
    if item is None:
        raise HTTPException(404, 'No encontré ese SKU en el catálogo activo de esta empresa.')
    return item


def _product_balances(ctx: 'Context', item: Product) -> tuple[dict[str, WarehouseBalance], dict[str, int]]:
    balances = {row.warehouse_key: row for row in ctx.db.scalars(select(WarehouseBalance).where(
        WarehouseBalance.company_id == ctx.company.id, WarehouseBalance.product_id == item.id,
    ))}
    amounts = {key: row.quantity for key, row in balances.items()}
    amounts[PRIMARY_KEY] = item.stock - sum(amounts.values())
    return balances, amounts


def _set_allocation(ctx: 'Context', item: Product, key: str, quantity: int, balances: dict[str, WarehouseBalance]):
    if key == PRIMARY_KEY:
        return
    if key in balances:
        balances[key].quantity = quantity
    elif quantity:
        ctx.db.add(WarehouseBalance(company_id=ctx.company.id, product_id=item.id,
                                    warehouse_key=key, quantity=quantity))


def _transfer_stock(ctx: 'Context', args: dict) -> dict:
    quantity = args.get('quantity')
    if type(quantity) is not int or not 1 <= quantity <= 1_000_000:
        raise HTTPException(422, 'Indica una cantidad entera positiva de hasta 1.000.000 de unidades.')
    source, source_name = _existing_warehouse(ctx, args.get('source'))
    destination, destination_name = _existing_warehouse(ctx, args.get('destination'))
    if source == destination:
        raise HTTPException(422, 'Elige dos almacenes distintos para el traspaso.')
    item = _catalog_item(ctx, args.get('sku'))
    balances, amounts = _product_balances(ctx, item)
    available = amounts.get(source, 0)
    if quantity > available:
        raise HTTPException(409, f'Stock insuficiente en {source_name}. Quedan {available} unidades de {item.name}.')
    arrival = amounts.get(destination, 0) + quantity
    _set_allocation(ctx, item, source, available - quantity, balances)
    _set_allocation(ctx, item, destination, arrival, balances)
    return {'sku': item.sku, 'product': item.name, 'quantity': quantity,
            'source': source_name, 'sourceStock': available - quantity,
            'destination': destination_name, 'destinationStock': arrival}


def _stock_count(ctx: 'Context', args: dict, steps: list[str]) -> dict:
    from .services import move_stock, product_json

    quantity = args.get('quantity')
    if type(quantity) is not int or not 0 <= quantity <= 1_000_000:
        raise HTTPException(422, 'Indica un conteo entero de 0 a 1.000.000 de unidades.')
    key, name = _existing_warehouse(ctx, args.get('name', PRIMARY_NAME))
    item = _catalog_item(ctx, args.get('sku'))
    balances, amounts = _product_balances(ctx, item)
    previous = amounts.get(key, 0)
    delta = quantity - previous
    if delta:
        # Adjust the counted location first so a shortage never draws units from another warehouse.
        _set_allocation(ctx, item, key, quantity, balances)
        move_stock(ctx, item, delta, f'Conteo físico en {name}')
    detail = (f'Registré el conteo físico de {item.name} ({item.sku}) en {name}. '
              f'El conteo fue de {quantity} y el saldo anterior era {previous} (ajuste {delta:+d}). '
              f'El saldo total de la empresa es {item.stock}.')
    ctx.log('Conteo físico registrado', detail, 'inventory', steps)
    return {'message': detail, 'steps': steps, 'product': product_json(item), 'subjectSku': item.sku,
            'view': {'page': 'inventory', 'filter': 'product', 'productId': item.id},
            'stockCount': {'sku': item.sku, 'product': item.name, 'warehouse': name, 'previous': previous,
                           'quantity': quantity, 'delta': delta, 'totalStock': item.stock}}


def execute_warehouse(ctx: 'Context', kind: str, args: dict, steps: list[str]) -> dict:
    """Called inside the same company transaction and replay check as other inventory commands."""
    fields = {'warehouse_list': set(), 'warehouse_create': {'name'}, 'stock_set': {'name', 'quantity', 'sku'},
              'transfer': {'quantity', 'source', 'destination', 'sku'}}
    if kind not in fields:
        raise HTTPException(422, 'La operación de almacenes indicada no está disponible.')
    ctx.allow('inventory', write=kind != 'warehouse_list')
    if not isinstance(args, dict) or set(args) - fields[kind]:
        raise HTTPException(422, 'Revisa los campos de la operación de almacenes.')
    if kind == 'stock_set':
        return _stock_count(ctx, args, steps)
    result = {'steps': steps, 'view': {'page': 'inventory', 'filter': 'all'}}
    if kind == 'warehouse_list':
        warehouses = _warehouse_list(ctx)
        count = len(warehouses)
        locations = '1 almacén' if count == 1 else f'{count} almacenes'
        total = sum(row['total'] for row in warehouses)
        units = '1 unidad' if total == 1 else f'{total} unidades'
        message = f'{ctx.company.name} tiene {locations} y {units} en total.'
        ctx.log('Consulta de almacenes', message, 'query', steps)
        result['warehouses'] = warehouses
    elif kind == 'warehouse_create':
        key, name = _warehouse_name(args.get('name'))
        if key == PRIMARY_KEY or ctx.db.get(Warehouse, (ctx.company.id, key)) is not None:
            raise HTTPException(409, 'Ya existe un almacén con ese nombre en esta empresa.')
        ctx.db.add(Warehouse(company_id=ctx.company.id, key=key, name=name))
        message = f'Almacén «{name}» creado en {ctx.company.name}.'
        ctx.log('Almacén creado', message, 'inventory', steps)
        result['warehouse'] = {'name': name, 'total': 0, 'balances': []}
    else:
        transfer = _transfer_stock(ctx, args)
        units = '1 unidad' if transfer['quantity'] == 1 else f"{transfer['quantity']} unidades"
        message = (f"Traspaso registrado. {units} de {transfer['product']} ({transfer['sku']}) "
                   f"de {transfer['source']} a {transfer['destination']}. "
                   f"Quedan {transfer['sourceStock']} en {transfer['source']} y "
                   f"{transfer['destinationStock']} en {transfer['destination']}.")
        ctx.log('Traspaso entre almacenes', message, 'inventory', steps)
        result['transfer'] = transfer
        result['subjectSku'] = transfer['sku']
    return {**result, 'message': message}
