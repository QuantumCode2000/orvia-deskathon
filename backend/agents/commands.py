"""Tipos de comando, resolución de productos y estado compartido del grafo."""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from typing import TypedDict

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from ..inputs import ProductData
from ..catalog_tools import active_product
from ..models import Product, Sale
from ..services import Context
from ..purchases import Purchase


WORDS = {
    word: n for n, word in enumerate(
        'cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece '
        'catorce quince dieciseis diecisiete dieciocho diecinueve veinte'.split()
    )
}
WORDS.update({'un': 1, 'una': 1})
UNIT_GROUPS = {'par': 2, 'trio': 3, 'media docena': 6, 'docena': 12}
GROUP_PATTERN = re.compile(r'\b(?:(?:un|una|el|la|ese|este|1) )?(media docena|docena|par(?:cito)?|trio)\b')
MULTIPLE_GROUPS = re.compile(
    rf'\b(\d{{1,7}}|{"|".join(WORDS)}) (docenas|pares|trios)\b'
)

# Unlike a dozen, a package has no fixed conversion to inventory units.
# Use the same vocabulary for local shortcuts and the assisted interpreter.
PACKS = {
    'caja': r'ca?j(?:a|ita)?s?',
    'paquete': r'paquet(?:e|ito)?s?|pq(?:te|t)?s?\.?',
    'pack': r'packs?', 'fardo': r'fardos?', 'bulto': r'bultos?',
    'cartón': r'carton(?:es)?', 'bandeja': r'bandejas?', 'saco': r'sacos?',
    'lote': r'lotes?', 'canasta': r'canastas?', 'pallet': r'pal(?:l)?ets?',
}
PACK_PATTERN = re.compile(r'\b(?:' + '|'.join(PACKS.values()) + r')\b')


def expand_unit_groups(phrase: str) -> str:
    """Normalize counts for unit-based operations, independently of monetary amounts."""
    def multiple(match):
        count = int(match[1]) if match[1].isdigit() else WORDS[match[1]]
        return str(count * {'docenas': 12, 'pares': 2, 'trios': 3}[match[2]])

    phrase = MULTIPLE_GROUPS.sub(multiple, phrase)
    phrase = re.sub(r'\b(?:una |1 )?docena y media\b', '18', phrase)
    return GROUP_PATTERN.sub(lambda match: str(UNIT_GROUPS[match[1].removesuffix('cito')]), phrase)


def normalized(text: str) -> str:
    lower = unicodedata.normalize('NFD', text.casefold())
    return ' '.join(''.join(ch for ch in lower if not unicodedata.combining(ch)).split())


@dataclass(frozen=True)
class Intent:
    kind: str
    product: str = ''
    quantity: int = 0
    price_cents: int = 0
    new_product: ProductData | None = None
    report_ref: str = ''
    args: dict | None = None


AMOUNT = r'[0-9]{1,7}(?:[,.][0-9]{1,2})?'
NEW_PRODUCT = re.compile(
    rf'crea el producto (?P<name>[^|]+)\s*\|\s*sku (?P<sku>[^|]+)\s*\|\s*'
    rf'categor[ií]a (?P<category>[^|]+)\s*\|\s*precio (?P<price>{AMOUNT})\s*\|\s*'
    rf'costo (?P<cost>{AMOUNT})\s*\|\s*stock (?P<stock>[0-9]{{1,7}})\s*\|\s*'
    rf'm[ií]nimo (?P<minStock>[0-9]{{1,7}})', re.IGNORECASE,
)


REPORT_LEAD = (r'(?:(?:por favor|porfa|necesito que me digas|quiero ver|necesito ver|puedes|podrias|'
               r'muestrame|muestra|dime|dame|lista|resume|resumen de|consulta|exporta|exportame|'
               r'genera|generame|saca|sacame|sacarme|sacrme|prepara|pasame|descarga|descargame|ver) )*')
CSV_NOUN = r'(?:(?:un |el )?(?:archivo )?csv (?:de |con )?)?'
SALES_NOUN = r'(?:(?:el total de|las|mis|que|cuales fueron las) )?ventas'
TODAY = r'(?: (?:que )?(?:hubo|existieron|tuvimos|hicimos|se registraron))? (?:del dia de |el dia de |de |del dia |el dia )?hoy'
HISTORY = r'(?:(?:todas las ventas|el total de ventas|ventas totales|ventas historicas|historial de ventas)|ventas (?:de todo el historial|de siempre|acumuladas|en total))'
CSV_REFERENCE = re.compile(
    r'(?:y )?' + REPORT_LEAD + r'(?:(?:exporta(?:lo|las|melas)|descarga(?:lo|las)|pasamelo|damelo|sacalo) )?'
    r'(?:(?:eso|ese informe|ese reporte|esas ventas) )?(?:en |a |como |un |el )?(?:archivo )?csv'
)

CATALOG_REQUEST = re.compile(
    r'(?:(?:o sea|osea|por favor|porfa|ahora|quiero|necesito|puedes|podrias|ver|revisar|consultar|'
    r'abre|abrir|ir a|llevame a|dame|lista|muestra|muestrame|mostrarme|ensename|dime|cuales son|'
    r'cuales|que|la lista de|el listado de|el stock de) )*'
    r'(?:(?:todo |todo mi |todo el |el |mi )?(?:inventario|catalogo)(?: completo)?(?: de productos)?|'
    r'(?:todos? )?(?:(?:los|mis) )?(?:productos|articulos)(?: (?:del inventario|del catalogo|en inventario|'
    r'en el inventario|que hay|que tengo|que tenemos|hay|tenemos))?)'
    r'(?: (?:quiero ver cuales son|por favor|porfa))?'
)

MODULE_VIEWS = {
    'open_sales': ('sales', 'Ventas', ('sales',)),
    'open_audit': ('audit', 'Auditoría', ('audit',)),
    'open_company': ('company', 'Empresa', ()),
    'open_live': ('live', 'En vivo', ()),
}


def requested_page(text: str) -> str | None:
    phrase = normalized(text).strip('¿¡?!., ')
    match = re.fullmatch(r'(?:por favor[, ]+)?(?:abre|abrir|llevame a|ir a|quiero (?:ir a|ver)|'
                         r'muestrame|muestra|entra a) (?:la |el )?(?:(?:seccion|modulo|panel) de )?'
                         r'(ventas|auditoria|empresa|en vivo)(?:[, ]+por favor)?', phrase)
    if match:
        return next(kind for kind, (_, title, _) in MODULE_VIEWS.items() if normalized(title) == match[1])
    return None


def asks_for_catalog(text: str, clarification: dict | None) -> bool:
    phrase = ' '.join(re.findall(r'[a-z0-9]+', normalized(text)))
    if CATALOG_REQUEST.fullmatch(phrase):
        return True
    if not clarification or not re.fullmatch(
        r'(?:(?:si|absolutamente|todo|todos|todas|ellos|ellas|carajo|por favor|porfa) )*'
        r'(?:todos?|todas)(?: (?:ellos|ellas|por favor|porfa))?', phrase
    ):
        return False
    # Old chats can contain several failed attempts in clarification.original.
    # Only resolve a bare "todos" when the preceding subject was an inventory query.
    for turn in reversed(clarification['original'].split('\nAclaración del usuario: ')):
        prior = normalized(turn)
        if CATALOG_REQUEST.fullmatch(' '.join(re.findall(r'[a-z0-9]+', prior))):
            return True
        if re.search(r'\b(?:venta|vend\w*|registra\w*|crea\w*|cambia\w*|cotiza\w*|precio|salida|entrada|quita\w*|retir\w*|saca\w*|descont\w*|descuent\w*|cero)\b', prior):
            return False
        if re.search(r'\b(?:inventario|catalogo|stock|existencias|productos|articulos)\b', prior):
            return True
    return False


def parse_command(text: str, previous_report: str | None = None) -> Intent:
    creation = NEW_PRODUCT.fullmatch(text.strip().rstrip('.').strip())
    if creation:
        data = creation.groupdict()
        for key in ('price', 'cost'):
            data[key] = Decimal(data[key].replace(',', '.'))
        for key in ('stock', 'minStock'):
            data[key] = int(data[key])
        try:
            return Intent('create', new_product=ProductData.model_validate(data))
        except ValidationError:
            raise HTTPException(422, 'Revisa el SKU, los importes y las cantidades del producto.')
    phrase = normalized(text).strip('¿¡').rstrip('.!?').strip()
    price = re.fullmatch(rf'(?:cambia|actualiza) el precio de (.+) a (?:bs\.? )?({AMOUNT})', phrase)
    if price:
        return Intent('price', price[1], price_cents=int(Decimal(price[2].replace(',', '.')) * 100))
    report_text = phrase.strip('¿¡?!.,/ ').removesuffix(' por favor').strip(', ')
    report_text = re.sub(r' (?:en (?:un )?csv|como csv)$', '', report_text) if 'ventas' in report_text else report_text
    report_text = re.sub(r'^(?:(?:espera|primero|antes|porfa|un momento|ahorita|ahora(?: si)?)[, ]+)+', '', report_text)
    if re.fullmatch(r'(?:(?:decime|dime|dame|fijate|mostrame|quiero saber) )?(?:cuanto|que) '
                    r'(?:vendi|vendimos|gane|ganamos|facturamos|facture|cobramos|cobre) hoy', report_text):
        return Intent('summary')
    if re.fullmatch(REPORT_LEAD + CSV_NOUN + SALES_NOUN + TODAY + r'(?: y (?:las )?ventas totales)?', report_text):
        return Intent('summary')
    if re.fullmatch(REPORT_LEAD + CSV_NOUN + r'(?:las )?' + HISTORY, report_text):
        return Intent('sales_history')
    if previous_report:
        if CSV_REFERENCE.fullmatch(report_text) or report_text in {'exportalo', 'exportalas'}:
            return Intent('report_export', report_ref=previous_report)
        if re.fullmatch(r'(?:y )?(?:las )?(?:totales|historicas|de todo el historial)', report_text):
            return Intent('sales_history')
        if re.fullmatch(r'(?:y )?(?:las )?de hoy', report_text):
            return Intent('summary')
    if phrase in {'que productos tienen stock bajo', 'consulta el stock bajo',
                  'productos con stock bajo', 'muestra los productos con stock bajo'}:
        return Intent('low_stock')
    stock = re.fullmatch(r'(?:(?:espera|aguarda)(?: un (?:ratito|momento|segundo))?[, ]+)?'
                         r'(?:(?:consulta|muestra|muestrame|mostrame|mirame|fijate|dime|decime)(?: el)? )?'
                         r'(?:stock|saldo|existencias) de (.+)', phrase)
    if stock:
        if re.fullmatch(r'(?:(?:todos )?(?:mis |los )?|cada )(?:almacenes|depositos|almacen|deposito)', stock[1]):
            return Intent('warehouse_list', args={})
        product = re.sub(r' que (?:me |nos )?(?:quedo|quedan?|quedaron)(?: disponibles?)?$', '', stock[1])
        return Intent('stock', product)
    expression = re.fullmatch(
        r'(?:(?:registra(?:r)?|anota|crea) (?:una )?(venta|entrada|salida) de'
        r'|(vende)|(ingresa)|(retira)) (\d{1,7}|[a-z]+) (?:unidad(?:es)? de |de )?(.+)', expand_unit_groups(phrase),
    )
    if expression:
        if PACK_PATTERN.search(phrase):
            raise HTTPException(422, 'Indica cuántas unidades contiene cada envase.')
        unit = expression[5]
        quantity = int(unit) if unit.isascii() and unit.isdigit() else WORDS.get(unit, 0)
        if not 1 <= quantity <= 1_000_000:
            raise HTTPException(422, 'Indica una cantidad entera positiva de hasta 1.000.000 de unidades.')
        action = expression[1] or ('venta' if expression[2] else 'entrada' if expression[3] else 'salida')
        return Intent({'venta': 'sale', 'entrada': 'in', 'salida': 'out'}[action],
                      expression[6], quantity)
    raise HTTPException(422, 'No pude interpretar el comando. Prueba «Registra una venta de 5 Coca-Colas», '
                        '«Consulta el stock de Coca-Cola» o «Resume las ventas de hoy».')


def resolve_product(ctx: Context, name: str) -> Product:
    items = ctx.db.scalars(select(Product).where(Product.company_id == ctx.company.id, active_product()))
    # Use whole names or SKUs, including simple Spanish plurals. Never guess on a prefix.
    key = name.replace('-', ' ')
    matches = []
    for item in items:
        canonical = normalized(item.name).replace('-', ' ')
        plural = canonical + ('s' if canonical.endswith(tuple('aeiou')) else 'es')
        if name == normalized(item.sku) or key in {canonical, plural}:
            matches.append(item)
    if not matches:
        raise HTTPException(422, 'No encontré ese producto. Usa el nombre exacto o su SKU del catálogo.')
    if len(matches) != 1:
        raise HTTPException(422, 'Hay varios productos con ese nombre. Indica el SKU para elegir uno.')
    return matches[0]


class State(TypedDict, total=False):
    ctx: Context
    intent: Intent
    item: Product
    record: Sale | Purchase
    steps: list[str]
    response: dict
