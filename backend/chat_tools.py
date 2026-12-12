"""Catálogo de herramientas del chat y acciones que dependen de su resultado real."""
import os
import re
from fastapi import HTTPException
from sqlalchemy import select

from .models import Product
from .services import product_json


DESCRIPTIONS = {
    'purchase': 'Recibir compra y recalcular costo promedio. Distingue bultos, unidades por bulto y costo.',
    'lookup': 'Buscar un producto por nombre o SKU y ofrecer el alta si falta.',
    'stock': 'Consultar existencias de un producto.', 'catalog': 'Listar el catálogo activo.',
    'create': 'Dar de alta un producto.', 'in': 'Ingresar unidades.', 'out': 'Descontar unidades sin venta.',
    'price': 'Cambiar el precio de venta.', 'sale': 'Registrar una venta.',
    'quote': 'Cotizar a precio de venta o al costo registrado de reposición y comparar con el presupuesto.',
    'summary': 'Consultar las ventas de hoy.', 'sales_history': 'Consultar todas las ventas.',
    'report_export': 'Exportar el informe anterior.', 'low_stock': 'Ver qué productos necesitan reposición.',
    'price_analysis': 'Comparar precios de venta, costos y márgenes del catálogo o de un artículo.',
    'product_edit': 'Cambiar nombre, categoría, costo unitario o mínimo de un producto.',
    'product_archive': 'Retirar un producto del catálogo tras confirmación. Conserva su historia.',
    'warehouse_list': 'Ver almacenes y existencias por ubicación.',
    'warehouse_create': 'Crear un almacén de la empresa.',
    'transfer': 'Trasladar unidades de un producto de un almacén a otro.',
    'stock_set': 'Registrar el conteo físico final de un artículo en un almacén. Principal si se omite.',
    'out_all': 'Retirar todo el saldo de un producto sin venderlo ni archivar su ficha. Puede limitarse a un almacén.',
    'open_sales': 'Abrir Ventas.', 'open_company': 'Abrir Empresa.',
    'open_audit': 'Abrir la auditoría.', 'open_live': 'Ver actividad de los agentes.',
}
EXTENDED = {'lookup', 'price_analysis', 'product_edit', 'product_archive', 'warehouse_list', 'warehouse_create', 'transfer', 'stock_set', 'out_all'}


def action(label, text, capability=None):
    return {'label': label, 'text': text, **({'capability': capability} if capability else {})}


def confirmation_actions(label, answer, capability):
    return [action('Sí, ' + label, answer, capability), action('No, cancelar', 'Cancelar')]


def movement_actions(draft):
    choices = []
    if draft.get('missing') == 'costBasis':
        choices = ['Por unidad', 'Por ' + draft['packName'], 'En total']
    return [action(text, text) for text in choices] + [action('Cancelar', 'Cancelar')]


def clarification_actions(question, allowed):
    from .agents import normalized
    prompt = normalized(question)
    options = []
    if 'hoy' in prompt and ('histori' in prompt or 'todas las ventas' in prompt):
        if 'summary' in allowed:
            options.append(action('Ventas de hoy', 'Resume las ventas de hoy', 'summary'))
        if 'sales_history' in allowed:
            options.append(action('Todo el historial', 'Muéstrame las ventas totales', 'sales_history'))
    options.append(action('Cancelar', 'Cancelar'))
    return options


def product_actions(ctx, item):
    # The local interpreter quotes a stated quantity. Changing a price or adding units asks
    # for the missing figure, and only the AI can continue that clarification.
    buttons = [action('Consultar precio', f'¿Cuánto cuesta una unidad de {item.name}?', 'quote')]
    if ctx.role == 'owner' and os.getenv('OPENROUTER_API_KEY', '').strip():
        buttons += [action('Cambiar precio', f'Quiero cambiar el precio de {item.name}', 'price'),
                    action('Agregar unidades', f'Quiero ingresar unidades de {item.name}', 'in')]
    return buttons


def help_actions(allowed):
    options = [
        ('catalog', 'Ver inventario', 'Muéstrame todos los productos'),
        ('summary', 'Ventas de hoy', '¿Qué vendimos hoy?'),
        ('price_analysis', 'Analizar precios', 'Analiza mis precios y márgenes'),
        ('create', 'Crear producto', 'Quiero crear un producto'),
        ('warehouse_list', 'Ver almacenes', 'Muéstrame mis almacenes y sus saldos'),
        ('open_company', 'Ver módulos', 'Abre Empresa'),
    ]
    return [action(label, text, key) for key, label, text in options if key in allowed]


def alternative_actions(request, allowed):
    from .agents import normalized

    text = normalized(request)
    options = [
        (r'repo[ns]|proveedor|faltante', 'low_stock', 'Ver productos por reponer', 'Consulta el stock bajo'),
        (r'almacen|deposito|traspaso', 'warehouse_list', 'Ver saldos por almacén', 'Muéstrame los almacenes y sus saldos'),
        (r'venta|ingreso|cobro|comprobante', 'summary', 'Ver ventas de hoy', 'Resume las ventas de hoy'),
        (r'precio|margen|costo', 'price_analysis', 'Analizar precios', 'Analiza mis precios'),
        (r'inventario|unidades|stock|producto|lote|venc', 'catalog', 'Ver inventario', 'Muéstrame todos los productos'),
    ]
    matches = [action(label, command, kind) for pattern, kind, label, command in options
               if kind in allowed and re.search(pattern, text)]
    return matches[:2] or [action('Ver acciones disponibles', '¿Qué puedes hacer por mí?')]


def offer(steps, question, pending, buttons):
    return {'steps': steps, 'message': question, 'pendingTool': pending,
            'clarification': {'original': '', 'question': question}, 'actions': buttons}


def lookup_matches(query, items):
    from .ai import near_word, words

    key = words(query)
    exact = [p for p in items if key in (words(p.name), words(p.sku))]
    if exact:
        return exact
    ignored = {'de', 'del', 'el', 'la', 'las', 'los', 'un', 'una', 'algun', 'alguna'}
    terms = [part for part in key.split() if part not in ignored]
    matches = []
    for item in items:
        name = words(item.name)
        tokens = [part for part in name.split() if part not in ignored]
        if name.startswith('coca cola'):
            tokens.extend(['coquita', 'cocacola'])
        forms = {v for token in tokens for v in (token, token + 's', token + 'es')}
        # All the requested descriptors must refer to the same item. A shared
        # word like "aceite" doesn't make aceite de coco the same as Aceite Fino.
        if terms and all(any(near_word(term, form) for form in forms) for term in terms):
            matches.append(item)
    return matches


def execute_tool(ctx, intent, steps):
    from .catalog_tools import active_product, execute_catalog
    from .warehouses import execute_warehouse

    kind, args = intent.kind, intent.args or {}
    if kind == 'out_all':
        from .withdrawals import withdraw_all
        return withdraw_all(ctx, args, steps)
    if kind in {'warehouse_list', 'warehouse_create', 'transfer', 'stock_set'}:
        return execute_warehouse(ctx, kind, args, steps)
    if kind == 'product_archive' and args.get('confirmed'):
        return execute_catalog(ctx, kind, {'sku': args['sku']}, steps)
    if kind == 'product_archive':
        item = ctx.db.scalar(select(Product).where(Product.company_id == ctx.company.id, active_product(),
                                                    Product.sku == args['sku'].upper()))
        if not item:
            raise HTTPException(404, 'Ese producto ya no está en el catálogo activo.')
        question = f'¿Quieres retirar {item.name} ({item.sku}) del catálogo? Sus comprobantes seguirán disponibles.'
        return offer(steps, question, {'kind': 'archive', 'sku': item.sku, 'id': item.id},
                     confirmation_actions('retirar el producto', 'Sí, retirar el producto', 'product_archive'))
    if kind != 'lookup':
        return execute_catalog(ctx, kind, args, steps)
    query = args['name'].strip()[:120]
    items = ctx.db.scalars(select(Product).where(Product.company_id == ctx.company.id, active_product())
                           .order_by(Product.sku)).all()
    matches = lookup_matches(query, items)
    ctx.log('Búsqueda de producto', query, 'query', steps)
    if len(matches) == 1:
        item = matches[0]
        return {'steps': steps, 'product': product_json(item),
                'message': f'{item.name} está en tu catálogo. Hay {item.stock} unidades y cada una cuesta Bs {item.unit_price / 100:.2f}.',
                'actions': product_actions(ctx, item),
                'view': {'page': 'inventory', 'filter': 'product', 'productId': item.id}}
    if matches:
        question = 'Encontré varias coincidencias. ¿Cuál quieres ver?'
        return {'steps': steps, 'message': question, 'clarification': {'original': '', 'question': question},
                'actions': [action(p.name + ' · ' + p.sku, 'Busca el producto ' + p.sku) for p in matches[:6]]}
    if ctx.role == 'owner':
        question = f'No encontré «{query}» en el catálogo de {ctx.company.name}. ¿Quieres crear ese producto?'
        return offer(steps, question, {'kind': 'create_offer', 'name': query},
                     confirmation_actions('crear el producto', 'Sí, crear el producto', 'create'))
    return {'steps': steps, 'message': f'No encontré «{query}» en {ctx.company.name}. Puedes pedir al propietario que lo agregue.',
            'view': {'page': 'inventory', 'filter': 'all'}}


def search_phrase(text):
    # This is also used by UI suggestions and by the local interpreter.
    match = re.fullmatch(r'(?:busca(?:me)? (?:el producto )?|tienes? |hay |'
                         r'(?:me )?(?:mostr[aá]s?|mu[eé]strame|mostrame|abre|dame) la ficha (?:del? |de la ))'
                         r'(.{1,120}?)\s*[?!.]*',
                         text.strip().lstrip('¿'), re.I)
    if not match:
        return None
    name = re.sub(r'\s+(?:en (?:mi|la|tu|el) (?:tienda|inventario|cat[aá]logo)|por favor|porfa)$', '',
                  match[1].strip(), flags=re.I)
    # «¿Hay stock de Coca-Cola?» asks about Coca-Cola. Its card shows the stock and the price.
    name = re.sub(r'^(?:(?:el|la|los|las)\s+)?(?:stock|existencias|saldo|unidades|precio|costo)\s+de(?:l)?\s+'
                  r'(?:(?:el|la|los|las)\s+)?', '', name, flags=re.I)
    if not any(c.isalpha() for c in name) or len(name.split()) > 8 or re.search(
            r'\b(?:ventas|inventario|almac[eé]n|almacenes|algo|stock bajo|productos|suficiente|cu[aá]nt[oa]s?|y si|para vender)\b',
            name, re.I):
        return None
    from .agents import normalized
    from .ai import HUNDREDS, SMALL, TENS
    # «¿Tienes 5 Coca-Colas?» counts units. The interpreter handles it, not a product search.
    first = normalized(name.split()[0])
    if first[0].isdigit() or first in ({*SMALL, *TENS, *HUNDREDS, 'mil', 'media', 'docena'} - {'un', 'una', 'uno'}):
        return None
    return name
