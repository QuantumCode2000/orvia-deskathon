"""Servicios transaccionales de ventas, catálogo, inventario, finanzas y auditoría."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import dumps
from typing import Callable

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .inputs import ProductData
from .models import AuditEvent, CommandResult, Company, FinanceEntry, Product, Sale, StockMovement
from .progress import Report, silent
from .warehouses import allocate_withdrawal


LA_PAZ = timezone(timedelta(hours=-4))
SALE_MODULES = ('sales', 'inventory', 'finance', 'receipts')
SALE_STEPS = ['Coordinador', 'Agente comercial', 'Agente de inventario', 'Agente financiero']
MODULE_NAMES = {'sales': 'Ventas', 'inventory': 'Inventario', 'finance': 'Finanzas',
                'receipts': 'Comprobantes', 'audit': 'Auditoría'}


def iso_time(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def product_json(item: Product) -> dict:
    return {
        'id': item.id, 'name': item.name, 'sku': item.sku, 'category': item.category,
        'stock': item.stock, 'price': item.unit_price / 100, 'cost': item.unit_cost / 100,
        'minStock': item.min_stock,
    }


def sale_json(sale: Sale) -> dict:
    return {
        'id': sale.id, 'number': sale.number, 'product': sale.product_name,
        'quantity': sale.quantity, 'unitPrice': sale.unit_price / 100,
        'total': sale.quantity * sale.unit_price / 100, 'cost': sale.quantity * sale.unit_cost / 100,
        'createdAt': iso_time(sale.created_at),
    }


def event_json(event: AuditEvent, sale: Sale | None = None) -> dict:
    steps = event.steps
    if sale is not None and steps == SALE_STEPS:
        steps = describe_sale_steps(sale, steps)
    result = {
        'id': event.id, 'title': event.title, 'detail': event.detail, 'kind': event.kind,
        'agent': event.agent, 'createdAt': iso_time(event.created_at), 'steps': steps,
    }
    if event.sale_id:
        result['saleId'] = event.sale_id
    return result


@dataclass
class Context:
    db: Session
    company: Company
    user_id: str
    role: str
    now: datetime
    progress: Report = silent
    query_events: list | None = None

    def allow(self, *modules: str, write: bool = False) -> None:
        if write and self.role != 'owner':
            raise HTTPException(403, 'Tu rol en esta empresa es de solo lectura.')
        if any(module not in self.company.modules for module in modules):
            raise HTTPException(403, 'Esta empresa no tiene habilitados los módulos necesarios.')

    def product(self, product_id: str) -> Product:
        from .catalog_tools import active_product
        item = self.db.scalar(select(Product).where(
            Product.company_id == self.company.id, Product.id == product_id, active_product(),
        ))
        if item is None:
            raise HTTPException(404, 'Producto no encontrado en esta empresa.')
        return item

    def log(self, title: str, detail: str, kind: str, steps: list[str], sale_id: str | None = None,
            agent: str | None = None):
        event = dict(
            company_id=self.company.id, user_id=self.user_id, title=title, detail=detail,
            kind=kind, agent=agent or steps[-1], steps=steps, created_at=self.now, sale_id=sale_id,
        )
        if self.query_events is None:
            self.db.add(AuditEvent(**event))
        else:
            self.query_events.append(event)


def payload_digest(payload: dict) -> str:
    return sha256(dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def previous_result(ctx: Context, key: str, payload: dict) -> dict | None:
    result = ctx.db.get(CommandResult, (ctx.company.id, ctx.user_id, key))
    if result:
        if result.fingerprint != payload_digest(payload):
            raise HTTPException(409, 'La solicitud ya se utilizó con datos diferentes.')
        return result.response
    return None


def idempotent(ctx: Context, key: str, payload: dict, action: Callable[[], dict]) -> dict:
    # Recheck under the company lock after any remote interpretation.
    existing = previous_result(ctx, key, payload)
    if existing is not None:
        return existing
    response = action()
    ctx.db.add(CommandResult(
        company_id=ctx.company.id, user_id=ctx.user_id, request_id=key,
        fingerprint=payload_digest(payload), response=response,
    ))
    return response


def new_sale(ctx: Context, item: Product, quantity: int) -> Sale:
    ctx.allow(*SALE_MODULES, write=True)
    if quantity > item.stock:
        raise HTTPException(409, f'Stock insuficiente. Quedan {item.stock} unidades de {item.name}.')
    ctx.company.receipt_sequence += 1
    sale = Sale(
        company_id=ctx.company.id, product_id=item.id, product_name=item.name,
        number=f'V-{ctx.company.receipt_sequence:05d}', quantity=quantity,
        unit_price=item.unit_price, unit_cost=item.unit_cost, created_at=ctx.now,
    )
    ctx.db.add(sale)
    ctx.db.flush()
    return sale


def move_stock(ctx: Context, item: Product, quantity: int, reason: str, sale_id: str | None = None):
    ctx.allow('inventory', write=True)
    if item.stock + quantity < 0:
        raise HTTPException(409, f'Stock insuficiente. Quedan {item.stock} unidades de {item.name}.')
    if item.stock + quantity > 2_000_000_000:
        raise HTTPException(422, 'Las existencias superan el máximo permitido.')
    if quantity < 0:
        allocate_withdrawal(ctx, item, item.stock + quantity)
    item.stock += quantity
    ctx.db.add(StockMovement(
        company_id=ctx.company.id, product_id=item.id, sale_id=sale_id, quantity=quantity,
        reason=reason, created_at=ctx.now,
    ))


def describe_sale_steps(sale: Sale, agents: list[str], remaining: int | None = None) -> list[str]:
    stock = 'existencias suficientes' if remaining is None else f'{remaining + sale.quantity} unidades disponibles'
    inventory = f'Verificó {stock} y descontó {sale.quantity}.'
    if remaining is not None:
        inventory += f' Saldo final: {remaining}.'
    return [
        f'{agents[0]} · Validó los permisos y derivó la venta de {sale.product_name}.',
        f'{agents[1]} · Verificó el precio unitario de Bs {sale.unit_price / 100:.2f} '
        f'y generó el comprobante {sale.number}.',
        f'{agents[2]} · {inventory}',
        f'{agents[3]} · Registró Bs {sale.unit_price * sale.quantity / 100:.2f} de ingreso '
        f'y Bs {sale.unit_cost * sale.quantity / 100:.2f} de costo.',
    ]


def settle_sale(ctx: Context, sale: Sale, agents: list[str], remaining: int) -> dict:
    total = sale.quantity * sale.unit_price
    ctx.db.add(FinanceEntry(
        company_id=ctx.company.id, sale_id=sale.id, revenue=total,
        cost=sale.quantity * sale.unit_cost, created_at=ctx.now,
    ))
    detail = f'{sale.quantity} × {sale.product_name} · Bs {total / 100:,.2f}'
    steps = describe_sale_steps(sale, agents, remaining)
    ctx.log('Venta registrada', detail, 'sale', steps, sale.id, agent=agents[-1])
    return {'message': f'Venta registrada. {detail}. Comprobante {sale.number}.',
            'steps': steps, 'sale': sale_json(sale)}


def adjust_inventory(ctx: Context, item: Product, quantity: int, reason: str, steps: list[str]) -> dict:
    move_stock(ctx, item, quantity, reason)
    title = 'Entrada de inventario' if quantity > 0 else 'Salida de inventario'
    detail = f'{item.name} · {quantity:+d} unidades · {reason}'
    ctx.log(title, detail, 'inventory', steps)
    return {'message': f'{title} registrada. Quedan {item.stock} unidades de {item.name}.',
            'steps': steps, 'product': product_json(item)}


def add_product(ctx: Context, data: ProductData, steps: list[str]) -> Product:
    ctx.allow('inventory', write=True)
    sku = data.sku.upper()
    if ctx.db.scalar(select(Product.id).where(Product.company_id == ctx.company.id, Product.sku == sku)):
        raise HTTPException(409, 'Ya existe un producto con ese SKU en esta empresa.')
    item = Product(company_id=ctx.company.id, name=data.name, sku=sku, category=data.category,
                   stock=0, min_stock=data.minStock, unit_price=int(data.price * 100),
                   unit_cost=int(data.cost * 100))
    ctx.db.add(item)
    ctx.db.flush()
    if data.stock:
        move_stock(ctx, item, data.stock, 'Saldo inicial')
    ctx.log('Producto creado', f'{item.name} · {sku} · {item.stock} unidades.', 'product', steps)
    return item


def change_price(ctx: Context, item: Product, cents: int, steps: list[str]):
    ctx.allow('inventory', write=True)
    previous = item.unit_price
    item.unit_price = cents
    ctx.log('Precio actualizado', f'{item.name} · Bs {previous / 100:.2f} → Bs {cents / 100:.2f}.',
            'product', steps)


def change_modules(ctx: Context, requested: list[str]) -> list[str]:
    ctx.allow(write=True)
    enabled = set(requested)
    if len(enabled) != len(requested) or not enabled.issubset(MODULE_NAMES):
        raise HTTPException(422, 'Selecciona módulos válidos sin duplicados.')
    if 'audit' not in enabled:
        raise HTTPException(422, 'Auditoría debe permanecer activa en la empresa.')
    if 'sales' in enabled and not set(SALE_MODULES).issubset(enabled):
        raise HTTPException(422, 'Ventas requiere Inventario, Finanzas y Comprobantes.')
    ordered = [module for module in MODULE_NAMES if module in enabled]
    if set(ctx.company.modules) != enabled:
        previous = ', '.join(MODULE_NAMES[m] for m in ctx.company.modules)
        current = ', '.join(MODULE_NAMES[m] for m in ordered)
        ctx.company.modules = ordered
        ctx.log('Módulos actualizados', f'Antes: {previous}. Ahora: {current}.', 'configuration',
                ['Configuración de empresa'])
    return ordered


