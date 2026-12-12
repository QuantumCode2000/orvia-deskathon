from datetime import timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Company, Membership, Product, User, utc_now
from .services import LA_PAZ, MODULE_NAMES, SALE_STEPS, Context, adjust_inventory, move_stock, new_sale, settle_sale


DEMO_USER = 'alex-rivera'
MODULES = list(MODULE_NAMES)
MARKET = [
    ('Coca-Cola', 'BEB-001', 'Bebidas', 850, 520, 124, 20),
    ('Arroz grano de oro', 'ABR-002', 'Abarrotes', 1450, 980, 47, 12),
    ('Aceite Fino', 'ABR-003', 'Abarrotes', 1850, 1390, 7, 12),
    ('Café de los Yungas', 'CAF-004', 'Café', 4800, 3100, 36, 8),
    ('Leche PIL', 'LAC-005', 'Lácteos', 750, 560, 6, 15),
    ('Quinua real', 'CER-006', 'Cereales', 2600, 1650, 53, 10),
    ('Agua mineral', 'BEB-007', 'Bebidas', 600, 350, 92, 20),
    ('Chocolate amargo', 'DUL-008', 'Dulces', 2400, 1520, 38, 12),
]
COFFEE = [
    ('Café americano', 'CAF-001', 'Cafetería', 1400, 480, 64, 10),
    ('Café con leche', 'CAF-002', 'Cafetería', 1800, 650, 33, 10),
    ('Cuñapé', 'PAN-001', 'Panadería', 750, 320, 4, 8),
    ('Torta de chocolate', 'PAS-001', 'Pastelería', 2200, 1050, 7, 5),
]


def seed_company(db: Session, company: Company, owner: str, catalog: list):
    now = utc_now()
    start_today = now.astimezone(LA_PAZ).replace(hour=0, minute=0, second=0, microsecond=0)
    history = []
    # Two weeks allow the dashboard to compare a full seven-day period with the preceding one.
    for day in range(13, -1, -1):
        order_count = 3 + (day * 3 + day // 2) % 6
        for index in range(order_count):
            fraction = (index + 1) / (order_count + 2)
            span = now - start_today if day == 0 else timedelta(hours=10)
            day_start = start_today - timedelta(days=day) + (timedelta(hours=8) if day else timedelta())
            moment = (day_start + span * fraction).astimezone(timezone.utc)
            which = (index * 3 + day) % len(catalog)
            quantity = 2 + (day * 7 + index * 5 + (7 if day < 7 else 0)) % 18
            history.append((moment, which, quantity))

    opening = (start_today - timedelta(days=14)).astimezone(timezone.utc)
    ctx = Context(db, company, owner, 'owner', opening)
    products = []
    for index, (name, sku, category, price, cost, closing, minimum) in enumerate(catalog):
        opening_units = closing + sum(qty for _, item, qty in history if item == index)
        if index == 0:
            opening_units -= 12
        item = Product(company_id=company.id, name=name, sku=sku, category=category,
                       unit_price=price, unit_cost=cost, stock=0, min_stock=minimum)
        db.add(item)
        db.flush()
        move_stock(ctx, item, opening_units, 'Saldo inicial')
        products.append(item)
    ctx.log('Catálogo inicial', f'{len(products)} productos con existencias de apertura.',
            'product', ['Catálogo'])
    for moment, which, quantity in history:
        ctx.now = moment
        item = products[which]
        sale = new_sale(ctx, item, quantity)
        move_stock(ctx, item, -quantity, sale.number, sale.id)
        settle_sale(ctx, sale, SALE_STEPS, item.stock)
    last = history[-1][0]
    ctx.now = last + (now - last) / 3
    adjust_inventory(ctx, products[0], 12, 'Reposición de proveedor', ['Agente de inventario'])
    ctx.now = last + (now - last) * 2 / 3
    item = products[2]
    ctx.log('Consulta de inventario', f'{item.name} · {item.stock} unidades disponibles.',
            'query', ['Coordinador', 'Agente de inventario'])


def seed(db: Session):
    if db.scalar(select(User.id).where(User.id == DEMO_USER)):
        return
    owner = 'sofia-flores'
    market = Company(id='mercado-andino', name='Mercado Andino', modules=list(MODULES))
    coffee = Company(id='cafe-altura', name='Café Altura', modules=list(MODULES))
    db.add_all([market, coffee, User(id=DEMO_USER, name='Alex Rivera'), User(id=owner, name='Sofía Flores')])
    db.flush()
    db.add_all([
        Membership(company_id=market.id, user_id=DEMO_USER, role='owner'),
        Membership(company_id=coffee.id, user_id=DEMO_USER, role='viewer'),
        Membership(company_id=coffee.id, user_id=owner, role='owner'),
    ])
    seed_company(db, market, DEMO_USER, MARKET)
    seed_company(db, coffee, owner, COFFEE)
