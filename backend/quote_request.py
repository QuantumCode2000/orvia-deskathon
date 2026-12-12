"""Read-only quotes and short follow-ups grounded in the current catalog."""
import re
from decimal import Decimal

from .agents.commands import Intent, expand_unit_groups, normalized
from .ai import DIGITS, HUNDREDS, SMALL, TENS, amounts, mentions, near_word, numeral_value, words
from .multitask import split_clauses


_NONE = (None, '', None)
_ONES = '|'.join(sorted(SMALL, key=len, reverse=True))
_TENS = '(?:' + '|'.join(TENS) + rf')(?: y (?:{_ONES}))?'
_SHORT = rf'(?:{_TENS}|{_ONES})'
_SPOKEN = rf'(?:(?:{"|".join(HUNDREDS)})(?: {_SHORT})?|{_SHORT}|mil)'
_NUMBER = rf'(?:{DIGITS}|{_SPOKEN})'
_CURRENCY = r'(?:bolivianos?|bs\.?)'
_FUNDS = r'(?:(?:si )?(?:solo )?(?:con|tengo|tenemos|tiene|trae|traen|dispongo de|cuento con|mi presupuesto es(?: de)?))'
_MONEY = re.compile(rf'(?<![\w.,+\-])(?:{_FUNDS}\s+)?(?:{_CURRENCY}\s*(?P<prefix>{_NUMBER})(?!\w)|'
                    rf'(?P<suffix>{_NUMBER})\s*{_CURRENCY}(?!\w))')
_UNMARKED_MONEY = re.compile(rf'\b{_FUNDS}\s+(?P<amount>{_NUMBER})(?!\w)')
_BARE_AMOUNT = re.compile(rf'(?:son |serian )?({_NUMBER})')
_AFFORD = re.compile(r'\b(?:(?:(?:a mi|a nosotros) )?(?:(?:me|nos|le|les) )?alcan[sz](?:a(?:n|ra[n]?|ria[n]?)?|aria[n]?)|'
                     r'(?:(?:me|nos) )?da(?:n|ria[n]?)?(?=\s+(?:pa|para)\b)|'
                     r'(?:me )?(?:puedo|podria|podemos) (?:comprar|llevar(?:me)?))\b')
_PRICE = re.compile(r'\b(?:cuanto (?:(?:deben?|deberian?|tendrian? que|tienen? que|hay que) pagar|pagarian?)|'
                    r'(?:a como|(?:por |a |en )?cuanto|a que precio)(?: (?:me |nos )?'
                    r'(?:sal(?:e[n]?|dria[n]?)|cuesta[n]?|costaria[n]?|vale[n]?|queda[n]?|esta[n]?))?|'
                    r'(?:cotiza(?:me|r)?|cotizacion(?: de| para)?|precio (?:de|del|para)))\b')
_CHANGE_QTY = re.compile(r'^(?:y (?:si (?:me )?(?:llevo|llevara|compro|fueran?|son|serian?)|para|por)|'
                         r'(?:mejor|en vez de eso)(?: (?:para|por|que sean|serian?))?)\s+')
_CHANGE_PRODUCT = re.compile(r'^(?:(?:y )?mejor|en (?:vez|lugar) de (?:ese|esa))\s+'
                             r'(?:(?:del?|con|el|la|otro|otra|producto|articulo)\s+)*')
_QUANTITY = re.compile(rf'(?:otr[oa]s? )?(?P<number>{_NUMBER})(?![\w.,-])')
_COST = re.compile(r'\b(?:al? costo(?: de (?:la|mi|nuestra) tienda)?|costo (?:de compra|registrado|unitario)|(?:al? )?precio de compra|'
                   r'(?:al |del |mi )?proveedor|(?:(?:para|pa) )?(?:reponer|reabastecer|reposicion|surtir(?:me)?))\b')
_ORDER = re.compile(r'\b(?:si |quiero |necesito )?(?:le )?(?:pido|pedimos|pidiera|pedirle|pedir|compro|compramos|encargo)\b')
_RETAIL = re.compile(r'\b(?:(?:al? )?precio de venta|(?:al? )?precio (?:al |de )?publico|al publico|al cliente|cobrar(?:le)?)\b')
_MEASURE = r'(?:unidad(?:es)?|piezas?|botellas?|bolsas?|latas?|cajas?|paquetes?)'
_LEAD = re.compile(rf'^(?:(?:y|pa|para|por|de|del|comprar|comprarme|llevar|llevarme|{_MEASURE})\b\s*)+')
_AFTER_COUNT = re.compile(rf'^(?:(?:mas|adicionales?|de|del|{_MEASURE})\b\s*)+')
_REFERENCE = re.compile(r'(?:(?:de |del )?(?:es[aeo]s?|est[aeo]s?|aquel(?:la)?|lo mismo|el mismo|la misma)'
                        r'(?: (?:mism[oa]s?|producto|articulo))?|(?:el |la )?(?:producto|articulo)(?: anterior)?)')
_OTHER = re.compile(r'\b(?:vend\w*|registra\w*|anota\w*|cambi(?:a|ar|ale|ame)|actualiza\w*|'
                    r'retira\w*|quita\w*|saca\w*|ingresa\w*|agrega\w*|crea\w*|ajusta\w*|'
                    r'traslada\w*|confirma\w*|guarda\w*|reserva\w*|archiva\w*|elimina\w*|'
                    r'cancela\w*|olvidalo|dejalo|stock|existencias|almacen|inventario|ventas?|ademas|luego|despues|'
                    r'cuant[ao]s|cuantas? unidades|cuantas? piezas)\b')


def price_basis(phrase):
    if _RETAIL.search(phrase):
        return 'sale'
    if _COST.search(phrase):
        return 'cost'
    return None


def _value(number):
    """None marks an ambiguous figure such as 1,500."""
    if number[0].isdigit():
        return numeral_value(number)
    return amounts(number, [])[0]


def _budget(phrase):
    matches = list(_MONEY.finditer(phrase)) or list(_UNMARKED_MONEY.finditer(phrase))
    if not matches:
        return phrase, None
    if len(matches) > 1:
        return None, None
    match = matches[0]
    amount = _value(next(v for v in match.groups() if v))
    if amount is None:
        return None, None
    value = amount * 100
    if value != value.to_integral_value() or value > 999_999_999:
        return None, None
    return phrase[:match.start()] + ' ' + phrase[match.end():], int(value)


def quote_products(label, catalog):
    """A known fragment cannot silently swallow an unknown brand or a second item."""
    choices = mentions(label, catalog)
    typed = words(label)
    if not choices and typed.isalpha() and len(typed) >= 4:
        choices = {p['sku'] for p in catalog if any(
            near_word(typed, part) for part in words(p['name']).split())}
    if len(choices) != 1:
        return choices
    sku = next(iter(choices))
    item = next(item for item in catalog if item['sku'] == sku)
    name = words(item['name']).split()
    if typed == words(sku):
        return choices
    for token in typed.split():
        if token in {'de', 'del', 'el', 'la', 'los', 'las'}:
            continue
        if token in {'cocacola', 'cocacolas', 'coquita', 'coquitas'} and name[:2] == ['coca', 'cola']:
            continue
        if not any(near_word(token, form) for word in name for form in (word, word + 's', word + 'es')):
            return set()
    return choices


def _relayed_question(phrase, catalog):
    """Keep the items when somebody asks for a price after describing an order."""
    relay = re.search(r'\b(?:me|nos) (?:piden?|pidieron|solicitan?|preguntan?|consultan?)[:, ]+¿?', phrase)
    if not relay:
        return phrase
    intro, body = phrase[:relay.start()], phrase[relay.end():]
    if (_OTHER.search(intro) or ';' in intro or mentions(intro, catalog)
            or amounts(expand_unit_groups(intro), catalog)):
        return phrase
    if _PRICE.match(body):
        return re.sub(r'[, ]+(?:me |nos )?(?:haces?|harias?) (?:la|una) cotizacion$', '', body)
    # Only move a complete price question. Leave other clauses for the router.
    order = re.fullmatch(r'(.+?)[, ]+¿?((?:a |en )?cuanto .+)', body)
    if order and _PRICE.fullmatch(_RETAIL.sub('', _COST.sub('', order[2])).strip()):
        return order[2] + ' ' + order[1]
    return phrase


def parse_quote(text, catalog, subject_sku=None, pending=None):
    """Return (intent, question, draft). A missing intent and question pass the turn on."""
    phrase = normalized(text).strip(' ¡¿?!.')
    phrase = re.sub(r'^(?:(?:hola|oye|porfa|por favor)[, ]+)+|[, ]+(?:porfa|por favor|gracias)$', '', phrase)
    # Isolate a read-only price question from introductory chatter. Restrict
    # the product span as usual so an invented brand cannot match on one word.
    phrase = _relayed_question(phrase, catalog)
    if '¿' in phrase:
        intro, query = phrase.rsplit('¿', 1)
        if (not re.search(r'\b(?:vend[ií]|compra|stock|ingresa|registra|cambia|quita|retira)\b|\d', intro)
                and not mentions(intro, catalog) and not amounts(expand_unit_groups(intro), catalog)
                and _PRICE.search(query)):
            phrase = query.strip(' ?!.')
    phrase = re.sub(r'^(?:en |a )?cuanto (?:(?:le |les |te |se lo )?(?:dejo|cobro|pido|cobraria|pago|pagaria)) ', 'cuanto ', phrase)
    phrase = re.sub(r'^que (?:pagaria|cobraria|cobro|pago) por ', 'cuanto ', phrase)
    phrase = re.sub(r'[?.,! ]+(?:es (?:un )?simulacro[, ]+)?(?:no |sin )(?:me )?(?:descont\w*|registr\w*|anot\w*|cobr\w*)(?: nada)?$', '', phrase)
    # Disclaimers about not registering a sale keep the request strictly read-only.
    if re.match(r'^(?:no (?:registres|anotes|vendas|cobres)(?: nada)?(?: todavia)?[, ]+|solo (?:averiguo|consulto|estoy averiguando))', phrase):
        question = re.search(r'\bcuanto (?:salen?|cuestan?|valen?|costarian?)\b', phrase)
        if question and not _OTHER.search(phrase[question.start():]):
            phrase = phrase[question.start():]
    # A projected sale is a read even when the sentence includes a sales verb.
    if (re.match(r'^(?:y )?si (?:manana |hoy |despues )?(?:le |les )?(?:vendo|vendiera|vendemos) ', phrase)
            and re.search(r'\bcuanto (?:le |les )?(?:cobro|cobraria|seria|saldria|costaria)\b', phrase)
            and not re.search(r'\b(?:registra\w*|anota\w*|cambia\w*|apunta\w*|descuenta\w*|ingresa\w*)\b', phrase)):
        values = amounts(expand_unit_groups(phrase), catalog)
        candidates = mentions(phrase, catalog)
        if (len(values) == len(candidates) == 1 and values[0] == values[0].to_integral_value()
                and 0 < values[0] <= 1_000_000 and not re.search(r'\b(?:bs|litros?|kilos?|cajas?|paquetes?)\b', phrase)):
            return Intent('quote', next(iter(candidates)).lower(), int(values[0])), '', None
    if re.search(r'\b(?:precio de venta|al publico|precio al cliente|me cotizas)\b', phrase):
        phrase = re.sub(r'^.*?\b(?:el )?total (?:de|por|para) ', 'cuanto cuesta ', phrase) if not _OTHER.search(
            re.sub(r'a precio de venta', '', phrase)) else phrase
        phrase = re.sub(r',? (?:me )?cotizas$', '', phrase)
    basis = price_basis(phrase)
    if basis and re.fullmatch(r'(?:y )?(?:al? costo|(?:al? )?precio de (?:venta|compra)|al publico)', phrase):
        if isinstance(subject_sku, dict) and subject_sku.get('quantity'):
            args = {'basis': basis}
            if 'budget_cents' in subject_sku:
                args['budget_cents'] = subject_sku['budget_cents']
            return Intent('quote', subject_sku['sku'].lower(), subject_sku['quantity'], args=args), '', None
    # A change of subject or a second instruction belongs to the normal router.
    if _OTHER.search(_RETAIL.sub(' ', phrase)) or ';' in phrase or len(split_clauses(phrase)) > 1:
        return _NONE
    phrase, budget = _budget(phrase)
    if phrase is None:
        return _NONE
    phrase = expand_unit_groups(phrase)
    if basis:
        phrase = _RETAIL.sub(' ', _COST.sub(' ', phrase))
        phrase = re.sub(r'\b(?:pero|ahora|esta vez)\s*$', '', phrase)
        if basis == 'cost':
            phrase = _ORDER.sub(' ', phrase)
    phrase = ' '.join(phrase.replace('¿', ' ').replace('?', ' ').split()).strip(' ,')
    subject = subject_sku if isinstance(subject_sku, dict) else {'sku': subject_sku}
    afford = _AFFORD.search(phrase)
    price = _PRICE.search(phrase)
    change = _CHANGE_QTY.match(phrase) if subject.get('sku') else None
    switch = _CHANGE_PRODUCT.match(phrase) if subject.get('quantity') else None
    budget_reply = not pending and budget is not None and phrase in {'', 'y'} and subject.get('quantity')
    follow_up = change or switch or budget_reply
    if not (afford or price or follow_up or pending):
        return _NONE

    draft = dict(pending or {}) if not (afford or price or follow_up) else {}
    draft.pop('resolve_with_model', None)
    if follow_up and not (afford or price):
        draft = {key: subject[key] for key in ('sku', 'quantity', 'budget_cents') if subject.get(key) is not None}
        # "Mejor tres" changes the quantity. "Mejor del otro producto X" changes the product.
        lead = switch if switch and not _QUANTITY.match(phrase[switch.end():]) else change
        if lead:
            phrase = phrase[lead.end():]
    if afford:
        draft['check_budget'] = True
    if basis:
        draft['basis'] = basis
    elif (follow_up or afford) and subject.get('basis'):
        draft['basis'] = subject['basis']
    if budget is not None:
        draft['budget_cents'] = budget
    if afford or price:
        phrase = _PRICE.sub(' ', _AFFORD.sub(' ', phrase))
    label = _LEAD.sub('', ' '.join(phrase.strip(' ,').split())).strip(' ,')
    label = re.sub(rf'^(?:es[oa]s?|est[oa]s?) (?={_NUMBER}\b)', '', label)
    if subject.get('sku'):
        label = re.sub(r'^(?:(?:l[oa]s?|es[oa]s?) )?mism[oa]s? (?=\S)', '', label)
    if pending:
        label = re.sub(rf'^(?:son|serian|necesito|quiero) (?={_NUMBER}\b)', '', label)
    # "50,50" answers a pending budget question just as "con 50,50 Bs" does.
    if pending and draft.get('check_budget') and draft.get('quantity') and 'budget_cents' not in draft:
        if amount := _BARE_AMOUNT.fullmatch(label):
            value = _value(amount[1])
            if value is None:
                return _NONE
            cents = value * 100
            if cents > 999_999_999 or cents != cents.to_integral_value():
                return _NONE
            draft['budget_cents'] = int(cents)
            label = ''
    quantity = _QUANTITY.match(label)
    if quantity:
        value = _value(quantity['number'])
        if value is None or not 1 <= value <= 1_000_000 or value != value.to_integral_value():
            return _NONE
        draft['quantity'] = int(value)
        label = _AFTER_COUNT.sub('', label[quantity.end():].strip(' ,'))
        # Accept a one-key typo in the unit marker only before a product label.
        unit, _, product = label.partition(' ')
        if product and near_word(unit, 'unidades') and not mentions(unit, catalog):
            label = _AFTER_COUNT.sub('', product)
    if not (draft.get('quantity') or afford or pending):
        return _NONE

    skus = {item['sku'].casefold(): item['sku'] for item in catalog}
    if label and not _REFERENCE.fullmatch(label):
        choices = quote_products(label, catalog)
        if len(choices) == 1:
            draft['sku'] = next(iter(choices))
        else:
            if pending and not (afford or price or follow_up or choices) and len(words(label).split()) > 2:
                return _NONE
            draft.pop('sku', None)
            if choices:
                options = ', '.join(f"{p['name']} ({p['sku']})" for p in catalog if p['sku'] in choices)
                return None, f'¿Cuál quieres cotizar? {options[:400]}.', draft
            draft['resolve_with_model'] = True
            return None, '¿Qué producto quieres cotizar? Dime su nombre o SKU.', draft
    elif not pending:
        draft.setdefault('sku', subject.get('sku'))
        if afford:
            for field in ('quantity', 'budget_cents'):
                if subject.get(field) is not None:
                    draft.setdefault(field, subject[field])
    sku = skus.get((draft.get('sku') or '').casefold())
    if not sku:
        draft.pop('sku', None)
        return None, '¿De qué producto quieres la cotización?', draft
    if not draft.get('quantity'):
        return None, '¿Cuántas unidades quieres cotizar?', draft
    if draft.get('check_budget') and 'budget_cents' not in draft:
        return None, '¿Con cuántos bolivianos cuentas?', draft
    args = {key: draft[key] for key in ('budget_cents', 'basis') if key in draft}
    return Intent('quote', sku.lower(), draft['quantity'], args=args or None), '', None
