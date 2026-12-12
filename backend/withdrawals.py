"""Resolve an entire product balance in the inventory transaction."""
import re

from sqlalchemy import select

from .catalog_tools import active_product
from .models import Product


REMOVE = r'(?:quita(?:r|me)?|retira(?:r|me)?|saca(?:r|me)?|descuenta(?:me)?|descontar)'
TOTAL = r'(?:tod[oa]s?\b\s*(?:(?:las?|los?|el|mi)\s+)?(?:unidades de |existencias de |stock de |inventario de |lo que (?:queda|quede) de )?|(?:el )?total de )'
SHORT_ALL = re.compile(r'(?:si )?(?:tod[oa]s?|tof[oa]s?)(?: (?:porfa|por favor|carajo|maldita sea|maldita dea|las que quedan))?')
PREFIX = re.compile(r'^(?:(?:por favor|porfa|necesito que|quiero que|quiero|puedes|podrias)\s+)*')


def _request(phrase, *, all_answer=False):
    phrase = PREFIX.sub('', phrase).removesuffix(' por favor').removesuffix(' porfa').strip()
    source = None
    location = re.search(r' (?:del?|en el|en mi|de mi) (?:almacen|deposito|bodega) (.+)$', phrase)
    if location:
        source, phrase = location[1], phrase[:location.start()]
    phrase = re.sub(r' (?:del?|de mi|en el) (?:stock|inventario)$', '', phrase)
    removed = re.fullmatch(REMOVE + r' ' + TOTAL + r'(.*)', phrase)
    repeated = None
    if removed:
        name = removed[1]
    elif match := re.fullmatch(r'(?:deja(?:r|me)?|pon(?:er)?|ajusta(?:r)?) (?:en |a )?(?:cero|0) (?:el )?(?:stock |inventario |saldo )?(?:de )?(.+)', phrase):
        name = match[1]
    elif match := re.fullmatch(r'(?:deja(?:r|me)?|pon(?:er)?|ajusta(?:r)?) (?:el )?(?:stock |inventario |saldo )?(?:de )?(.+?) (?:en|a) (?:cero|0)', phrase):
        name = match[1]
    elif match := re.fullmatch(TOTAL + r'(.+?) (?:el )?(?:inventario|stock|saldo) debe quedar en (?:cero|0)(?: (.+))?', phrase):
        name, repeated = match.groups()
    elif all_answer and (match := re.fullmatch(REMOVE + r' (.+)', phrase)):
        name = match[1]
    else:
        return None
    return {'name': name.strip(), 'source': source, 'repeated': repeated}


def requested_withdrawal(text, clarification):
    from .agents import normalized

    phrase = normalized(text).strip('¿¡?!., ')
    current = _request(phrase)
    if current or not clarification or not SHORT_ALL.fullmatch(phrase):
        return current
    # Old stored conversations can contain several unsuccessful replies to
    # the same quantity question. A bare "todas" inherits only that operation.
    question = normalized(clarification['question'])
    if not re.search(r'\b(?:cantidad|cuantas?|unidades)\b', question):
        return None
    for line in reversed(clarification['original'].split('\nAclaración del usuario: ')):
        previous = normalized(line).strip('¿¡?!., ')
        if not SHORT_ALL.fullmatch(previous):
            return _request(previous, all_answer=True)
    return None


def selected_withdrawal(ctx, proposal, text):
    """Resolve a chat reply only against the choices that the server offered."""
    from .ai import words
    choices = proposal['choices']
    key = words(text)
    ordinals = {'la primera': 0, 'el primero': 0, 'la segunda': 1, 'el segundo': 1}
    if key in ordinals and ordinals[key] < min(len(choices), 6):
        sku = choices[ordinals[key]]['sku']
    elif (key in {'si', 'si retira todas', 'si por favor', 'confirmo', 'dale', 'ese', 'esa', 'adelante'}
          or SHORT_ALL.fullmatch(key)) and len(choices) == 1:
        sku = choices[0]['sku']
    else:
        named = [p['sku'] for p in choices if key in {words(p['name']), words(p['sku'])}]
        if not named and proposal.get('anyProduct'):
            rows = ctx.db.execute(select(Product.sku, Product.name).where(Product.company_id == ctx.company.id,
                                                                        active_product()))
            named = [sku for sku, name in rows if key in {words(sku), words(name)}]
        if len(named) != 1:
            return None
        sku = named[0]
    ctx.allow('inventory', write=True)
    return {'name': sku, 'source': proposal.get('source'), 'expected': proposal.get('expected')}


def withdrawal_limit(text):
    if re.search(r'\b(?:menos|excepto|salvo)\b', text):
        return 'Pediste conservar una parte. La salida total dejaría el saldo en cero. Puedes indicarme cuántas unidades retirar o pedirme un ajuste al saldo que quieres conservar. El inventario sigue igual.'
    if re.search(r'\b(?:vencid[oa]s?|caducad[oa]s?|lotes?)\b', text):
        return 'El inventario guarda unidades por producto y almacén. Para retirar solo un lote o las vencidas necesito que me indiques cuántas unidades identificaste. El saldo sigue igual.'
    if re.search(r'\b(?:y luego|ademas|y (?:vende|saca|retira|quita|agrega|ingresa|registra|cambia|crea))\b', text):
        return 'Pediste varias operaciones. Cada movimiento se registra por separado. Indícame cuál quieres ejecutar primero. El inventario sigue igual.'
    return None


def withdraw_all(ctx, args, steps):
    from .ai import words
    from .chat_tools import action, confirmation_actions, lookup_matches, offer
    from .services import adjust_inventory, product_json
    from .warehouses import _existing_warehouse, _product_balances, _set_allocation

    ctx.allow('inventory', write=True)
    name, source = args['name'], args.get('source')
    def explain(message):
        return {'message': message, 'steps': steps}

    if limit := withdrawal_limit(name):
        return explain(limit) | {'actions': [action('Consultar inventario', 'Muéstrame todos los productos', 'catalog')]}
    items = ctx.db.scalars(select(Product).where(Product.company_id == ctx.company.id, active_product())
                           .order_by(Product.sku)).all()
    needs_product = not name or words(name) in {'inventario', 'stock', 'catalogo', 'productos', 'articulos', 'unidades'}
    matches = items if needs_product else lookup_matches(name, items)
    if not matches:
        if not items:
            return explain(f'El catálogo de {ctx.company.name} está vacío. No hay unidades para retirar.')
        return explain(f'No encontré «{name}» en {ctx.company.name}. El inventario sigue igual. Puedes buscar su nombre o código en el catálogo.') | {
            'actions': [action('Ver catálogo', 'Muéstrame todos los productos', 'catalog')]}
    if args.get('repeated') and lookup_matches(args['repeated'], items) != matches:
        return explain('Las dos referencias del mensaje no identifican el mismo producto. Dime cuál quieres dejar en cero.')
    suffix = f' del almacén {source}' if source else ''
    def instruction(item):
        return f'Retira todas las unidades de {item.sku}{suffix}'
    item = matches[0]
    # A partial brand or a spelling correction is useful for finding a card.
    # Use an exact selection before emptying that card's stock.
    target = words(name)
    canonical = words(item.name)
    exact = target in {words(item.sku), canonical, canonical + 's', canonical + 'es'}
    if needs_product or len(matches) != 1:
        names = ', '.join(f'{p.name} ({p.sku})' for p in matches[:6])[:230]
        message = ('La salida total se aplica a un producto por vez. ' if needs_product else f'Encontré {names}. ')
        message += f'¿De qué producto quieres retirar todas las unidades{suffix}? Puedes escribir su nombre o elegir su ficha.'
        buttons = [action(f'Retirar {p.name}', instruction(p), 'out_all') for p in matches[:6]]
        return offer(steps, message, {'kind': 'withdraw_select', 'source': source, 'anyProduct': needs_product,
                     'choices': [{'name': p.name, 'sku': p.sku} for p in matches[:6]]}, [*buttons, action('Cancelar', 'Cancelar')])
    quantity = item.stock
    scope = 'en toda la empresa'
    if source:
        key, warehouse = _existing_warehouse(ctx, source)
        balances, amounts = _product_balances(ctx, item)
        quantity = amounts.get(key, 0)
        scope = f'en el almacén {warehouse}'
    changed = args.get('expected') is not None and quantity != args['expected']
    if quantity and (not exact or args.get('preview') or changed):
        prefix = 'El saldo cambió. ' if changed else ''
        message = f'{prefix}Hay {quantity} unidades de {item.name} {scope}. ¿Retiro las {quantity} y dejo ese saldo en cero?'
        return offer(steps, message, {'kind': 'withdraw_select', 'source': source, 'expected': quantity,
                     'choices': [{'name': item.name, 'sku': item.sku}]},
                     confirmation_actions(f'retirar {quantity} unidades', 'Sí, retira todas', 'out_all'))
    if quantity:
        if source:
            _set_allocation(ctx, item, key, 0, balances)
        result = adjust_inventory(ctx, item, -quantity, f'Retiro de todas las unidades {scope}', steps)
        result['message'] = f'Retiré {quantity} unidades de {item.name}. El saldo {scope} quedó en 0.'
    else:
        result = explain(f'{item.name} ya tenía 0 unidades {scope}.') | {'product': product_json(item)}
    if source:
        result['message'] += f' En la empresa quedan {item.stock} unidades en total.'
    return {**result, 'view': {'page': 'inventory', 'filter': 'product', 'productId': item.id}}
