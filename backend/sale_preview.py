"""Revisión de una venta por chat. La confirmación recupera las líneas guardadas por el servidor."""
from dataclasses import dataclass
import re
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
from sqlalchemy import select

from .agents import Intent, authorize, normalized
from .agents.commands import expand_unit_groups
from .agents.comercial import agent as commercial
from .ai import SMALL, TENS, HUNDREDS, amounts
from .catalog_tools import active_product
from .chat_tools import confirmation_actions, lookup_matches, offer
from .models import Product
from .multitask import MAX_TASKS, Plan, Task, execute_plan
from .services import idempotent


SALE = re.compile(r'^(?:(?:por favor|porfa|hoy) )*(?:me (?:acaban de comprar|compraron)|'
                  r'(?:(?:la |el |una? )?(?:senora?|cliente|caserit[ao])(?: de [a-z ]{1,36}?)? )?(?:ya )?me (?:ha |han )?pagado por |'
                  r'(?:un cliente |el cliente )?(?:compro|se llevo)|vendi(?:mos)?|vende|'
                  r'(?:registra|anota)(?:me)? (?:una |la )?venta (?:de )?)\s*')
REVIEW = re.compile(r'(?:[.,;]\s*|\s+y\s+|\s+)(?:(?:pero|primero)\s+)?'
                    r'(?:(?:muestrame|mostrame|ensename|quiero (?:ver|revisar)) (?:el (?:detalle|total)|la venta) '
                    r'(?:antes de confirmar|y espera mi confirmacion(?: antes de registrar(?:la| la venta)?)?)'
                    r'|(?:espera|pide\w*|pregunta\w*) (?:mi )?confirmacion(?: antes de registrar(?:la| la venta)?)?'
                    r'|(?:confirmame|preguntame) (?:primero|antes))\s*[.!?]*$')
NUMBER = r'(?:\d{1,7}|' + '|'.join(sorted(SMALL, key=len, reverse=True)) + r'|(?:' + '|'.join(TENS) + r')(?: y (?:' + '|'.join(SMALL) + r'))?|' + '|'.join(HUNDREDS) + r')'
LINE = re.compile(rf'({NUMBER})\s+(?:(?:unidad(?:es)?|botellas?|bolsas?|piezas?)\s+(?:de\s+)?)?(?:de\s+)?(.+)')


@dataclass
class SaleReview:
    lines: list
    decision: str = 'preview'
    proposal_id: str = ''


def requested(ctx, text, clarification):
    phrase = normalized(text).strip(' ¡¿!.?')
    start = SALE.match(phrase)
    review = REVIEW.search(phrase)
    continuing = clarification and SALE.match(normalized(clarification['original']))
    if not start and not continuing:
        return None
    body = phrase[start.end() if start else 0:review.start() if review else None].strip(' .,;')
    body = expand_unit_groups(body)
    # Match complete lines. Keeping every word prevents dropping an unknown
    # item, a condition, an action or a quantity from the customer's list.
    pieces = re.split(r'\s*[,;.]\s*|\s+y\s+(?=(?:' + NUMBER + r')\s)', body)
    # Join the units in compound numerals such as "treinta y dos".
    merged = []
    for part in pieces:
        if merged and merged[-1] in TENS:
            merged[-1] += ' y ' + part
        else:
            merged.append(part)
    if (len(merged) < 2 and not review) or len(merged) > MAX_TASKS:
        return None
    matches = [LINE.fullmatch(part) for part in merged]
    if not all(matches):
        return None
    authorize(ctx, 'sale')
    items = ctx.db.scalars(select(Product).where(Product.company_id == ctx.company.id, active_product())).all()
    quantities = {}
    needs_review = bool(review)
    for match in matches:
        number = int(amounts(match[1], [])[0])
        choices = lookup_matches(match[2], items)
        if len(choices) != 1 or not 0 < number <= 1_000_000:
            return None
        item = choices[0]
        # An abbreviated match such as «aguas» should be reviewed if it is
        # the only hint. Full names and SKUs are ready for a direct sale.
        name = normalized(item.name).replace('-', ' ')
        target = normalized(match[2]).replace('-', ' ')
        if target not in {name, name + 's', name + 'es', normalized(item.sku).replace('-', ' ')}:
            needs_review = True
        quantities[item.id] = quantities.get(item.id, 0) + number
    return SaleReview([{'id':key, 'quantity':qty} for key, qty in quantities.items()],
                      'preview' if needs_review else 'direct')


def respond(ctx, review, request_id, text):
    authorize(ctx, 'sale')
    def run():
        if review.decision == 'cancel':
            return {'steps':[], 'message':'Cancelé la venta. El inventario conserva sus existencias.'}
        lines, descriptions = [], []
        total = 0
        for line in review.lines:
            item = ctx.product(line['id'])
            quantity = line['quantity']
            if review.decision == 'confirm' and (line['price'] != item.unit_price or line['name'] != item.name):
                raise HTTPException(409, f'La ficha de {item.name} cambió desde la revisión. Vuelve a pedir el detalle de la venta.')
            if quantity > item.stock:
                raise HTTPException(409, f'Pediste {quantity} de {item.name} y quedan {item.stock}. Revisa la cantidad.')
            lines.append({'id':item.id, 'sku':item.sku, 'quantity':quantity, 'price':item.unit_price, 'name':item.name})
            subtotal = quantity * item.unit_price
            total += subtotal
            descriptions.append(f'{quantity} × {item.name} a Bs {item.unit_price / 100:.2f} = Bs {subtotal / 100:.2f}')
        if review.decision == 'preview':
            question = '\n'.join([*descriptions, f'Total: Bs {total / 100:.2f}. ¿Confirmas la venta?'])
            result_offer = offer(['Agente comercial'], question, {'kind':'sale_review', 'lines':lines},
                                 confirmation_actions('registrar la venta', 'Confirmo', 'sale'))
            result_offer['clarification'].update(original=text, question=f'¿Confirmas la venta por Bs {total / 100:.2f}?', proposalId=request_id)
            return result_offer
        workers = commercial.delegar(descriptions)
        tasks = [Task('Comercial', description, Intent('sale', line['sku'].lower(), line['quantity']), worker)
                 for line, description, worker in zip(lines, descriptions, workers)]
        return execute_plan(ctx, Plan(tasks, {}, False), key, None)

    if review.decision in {'preview', 'direct'}:
        key = request_id
        return run()
    key = uuid5(NAMESPACE_URL, 'orvia/sale-review/' + review.proposal_id).hex
    return idempotent(ctx, key, {'decision':review.decision}, run)
