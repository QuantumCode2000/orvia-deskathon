"""Informes de ventas reproducibles a partir de los comprobantes de una empresa."""

import csv
from datetime import datetime, timezone
from io import StringIO

from fastapi import HTTPException
from sqlalchemy import BigInteger, cast, func, select

from .models import CommandResult, Sale
from .services import LA_PAZ, Context, iso_time, sale_json


PAGE_SIZE = 5


def report_for(ctx: Context, request_id: str) -> dict:
    ctx.allow('sales', 'finance')
    command = ctx.db.get(CommandResult, (ctx.company.id, ctx.user_id, request_id))
    report = command.response.get('salesReport') if command else None
    if not report:
        raise HTTPException(404, 'No se encontró ese informe de ventas en esta empresa.')
    return report


def filters(ctx: Context, report: dict, *, history=False) -> list:
    # The company lock assigns sequential receipts. A later sale cannot enter
    # this report, even with the same timestamp or after the next local midnight.
    clauses = [Sale.company_id == ctx.company.id,
               cast(func.substr(Sale.number, 3), BigInteger) <= report['throughReceipt']]
    if report['scope'] == 'today' and not history:
        end = datetime.fromisoformat(report['asOf'])
        start = end.astimezone(LA_PAZ).replace(hour=0, minute=0, second=0, microsecond=0)
        clauses.extend([Sale.created_at >= start.astimezone(timezone.utc), Sale.created_at <= end])
    return clauses


def ordered_sales(ctx: Context, report: dict):
    return select(Sale).where(*filters(ctx, report)).order_by(Sale.created_at.desc(), Sale.number.desc())


def report_page(ctx: Context, report: dict, page: int) -> list:
    sales = ctx.db.scalars(ordered_sales(ctx, report).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE))
    return [sale_json(sale) for sale in sales]


def create_report(ctx: Context, scope: str) -> dict:
    ctx.allow('sales', 'finance')
    report = {'scope': scope, 'asOf': iso_time(ctx.now), 'throughReceipt': ctx.company.receipt_sequence,
              'date': ctx.now.astimezone(LA_PAZ).date().isoformat(), 'pageSize': PAGE_SIZE}
    units = cast(Sale.quantity, BigInteger)
    revenue = func.coalesce(func.sum(units * Sale.unit_price), 0)
    count, total, cost = ctx.db.execute(select(
        func.count(Sale.id), revenue, func.coalesce(func.sum(units * Sale.unit_cost), 0)
    ).where(*filters(ctx, report))).one()
    history = ctx.db.scalar(select(revenue).where(*filters(ctx, report, history=True))) if scope == 'today' else total
    report.update(count=count, revenue=int(total) / 100, cost=int(cost) / 100,
                  profit=int(total - cost) / 100, historicalRevenue=int(history) / 100,
                  rows=report_page(ctx, report, 1))
    return report


def csv_cell(value: str) -> str:
    if value.startswith(('\t', '\r', '\n')) or value.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


def csv_money(cents: int) -> str:
    return f'{cents // 100}.{cents % 100:02d}'


def report_csv(ctx: Context, report: dict) -> bytes:
    output = StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow(['Comprobante', 'Fecha y hora (La Paz)', 'Producto', 'Unidades', 'Precio unitario (Bs)', 'Total (Bs)'])
    for sale in ctx.db.scalars(ordered_sales(ctx, report).execution_options(yield_per=500)):
        local = datetime.fromisoformat(iso_time(sale.created_at)).astimezone(LA_PAZ)
        writer.writerow([csv_cell(sale.number), local.strftime('%Y-%m-%d %H:%M:%S'), csv_cell(sale.product_name),
                         sale.quantity, csv_money(sale.unit_price), csv_money(sale.quantity * sale.unit_price)])
    return output.getvalue().encode('utf-8-sig')
