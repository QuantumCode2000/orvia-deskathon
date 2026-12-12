"""Restricciones de producto y reparto de cambios con destinatarios explícitos."""
import re
from .commands import normalized


PROTEGER = re.compile(
    r'(?:(?:por favor )?no (?:quiero que |quiero que me |me )?(?:toqu\w*|toc\w*|modifi\w*|cambi\w*)'
    r'|sin (?:tocar|modificar|cambiar))\s+(?:(?:el |los )?(?:precios? de |productos? ))?(?P<lista>.+)'
)
INFORME = re.compile(r'(?:(?:y |tambien |quiero que |que |me |por favor )*)'
                     r'(?:dame|des|da|hazme|haz|prepara\w*|genera\w*|entrega\w*|quiero) '
                     r'(?:(?:un|el) )?(?:informe|reporte|resumen)(?: (?:final|de (?:los |estos |esos )?cambios|del (?:pedido|trabajo)|de lo (?:realizado|que hiciste)))?')
PRECIO_GRUPO = re.compile(r'(?:(?:por favor |quiero que |me )*)'
                          r'(?:cambi\w*|actualiz\w*|pon\w*|fij\w*) (?:el |los )?precios? (?:de |del |a )?(.+)')


def producto(text, catalog):
    from ..ai import near_word, words
    raw = words(text)
    key = re.sub(r'^(?:(?:al?|el|la|los|las|producto|productos) )+', '', raw)
    for query in dict.fromkeys((raw, key)):
        choices = [p for p in catalog if query in (words(p['name']), words(p['sku']))]
        if choices:
            return choices[0] if len(choices) == 1 else None
    tokens = key.split()
    choices = []
    for p in catalog:
        name = words(p['name']).split()
        if len(name) == len(tokens) and sum(a != b for a,b in zip(tokens, name)) == 1 and all(
                near_word(a,b) for a,b in zip(tokens, name)):
            choices.append(p)
    return choices[0] if len(choices) == 1 else None


def lista(text, catalog):
    single = producto(text, catalog)
    if single:
        return [single]
    items = [producto(part, catalog) for part in re.split(r'\s*,\s*|\s+(?:y|e|ni|o)\s+', text)]
    return items if all(items) else []


def exclusiones(text, catalog, subject=None):
    phrase = normalized(text).strip(' .,;¡!¿?')
    keep = re.fullmatch(r'deja(?:me)? (.+?) (?:como esta[n]?|sin cambios|igual)', phrase)
    match = PROTEGER.fullmatch(f'no toques {keep[1]}' if keep else phrase)
    if not match:
        return None
    if re.fullmatch(r'(?:ese|este|aquel|el mismo)(?: producto| articulo)?', match['lista']):
        previous = next((p for p in catalog if p['sku'] == subject), None)
        if previous:
            return {previous['sku']: previous['name']}
    items = lista(match['lista'], catalog)
    if not items:
        raise ValueError(f'¿Qué productos debo proteger en «{text}»? Usa sus nombres completos o SKU.')
    return {item['sku']: item['name'] for item in items}


def repartir_precios(text, catalog):
    """Distribuye un importe compartido o varios pares producto/importe sin inferir cifras."""
    match = PRECIO_GRUPO.fullmatch(normalized(text).strip(' .,;¡!¿?'))
    if not match:
        return []
    target = match[1]
    pair = re.compile(r'(.+?)\s+(?:a|en)\s+(?:bs\.?\s*)?(\d+(?:[,.]\d{1,2})?)(?:\s*(?:bs|bolivianos))?(?:\s+cada un[oa])?')
    shared = pair.fullmatch(target)
    if shared:
        items = lista(shared[1], catalog) if not re.search(r'\s+o\s+', shared[1]) else []
        if len(items) > 1:
            return [(item, shared[2]) for item in items]
    pieces = re.split(r'\s+(?:y|e)\s+|,\s+(?!\d)', target)
    values = []
    for part in pieces:
        detail = pair.fullmatch(re.sub(r'^(?:el|los|la|las) de ', '', part))
        item = producto(detail[1], catalog) if detail else None
        if not item:
            return []
        values.append((item, detail[2]))
    return values if len(values) > 1 else []
