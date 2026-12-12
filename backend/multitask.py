"""Plan grounded clauses concurrently; publish their results as one command."""
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
from pydantic import TypeAdapter

from .agents import Intent, OPERATIONS, authorize, execute_intent, normalized
from .agents.alcance import INFORME, exclusiones
from .agents.encargo import Encargo
from .agents.relator import fichas, informe
from .models import AuditEvent
from .services import idempotent


# Strong boundaries also protect local single-command shortcuts from consuming
# a second instruction. The model can propose other splits using verbatim spans.
VERB = (r'(?:cambi\w*|actualiz\w*|descuent\w*|descont\w*|vend[eaií]\w*|registr\w*|'
        r'(?:le )?(?:compr[eé]|compramos|vend[ií]|vendimos)|recib[ií](?:mos)?|llegaron|se (?:rompieron|llevaron)|'
        r'consult\w*|mu[eé]str\w*|dime|di[cm]eme|dec[ií]me|f[ií]j[aá]te|mir[aá](?:me)?|revis\w*|anali[sz]\w*|'
        r'cotiz\w*|resum\w*|ingres\w*|retir\w*|quit\w*|agreg\w*|crea\w*|saca\w*|'
        r'export\w*|traspa[sz]\w*|cu[aá]nt\w*|b[aá]ja\w*|sub[ei]\w*|pasame|anot\w*|'
        r'(?:qu[eé]|q|cu[aá]les?) (?:productos? )?(?:(?:me|nos|se) )?(?:vend\w*|toca|debo|hay|'
        r'necesit\w*|falta\w*|qued\w*|repon\w*|tengo|tenemos|gan\w*|est[aá]n?)|'
        r'dame|des|haz\w*|prepar\w*|gener\w*|entrega\w*|no|sin tocar|sin modificar|quiero (?:un|el) informe)')
BOUNDARY = re.compile(r'(?:\s+(?:pero|y(?: luego| tambi[eé]n| despu[eé]s)?|adem[aá]s(?: de)?|luego|despu[eé]s)\s+|'
                      r'\s*[;,.\n]\s*(?:(?:pero|y|luego|despu[eé]s|al final|finalmente)\s+)?)'
                      r'(?=[¿¡]?(?:(?:tambi[eé]n|que|me|quiero que|por favor)\s+)*' + VERB + r'\b)', re.I)
CONNECTOR = re.compile(r'[\s,;:.!?¿¡]*(?:(?:y|e|también|tambien|además|ademas|luego|después|despues|'
                       r'al mismo tiempo|a la vez|por otro lado|primero|finalmente|entonces)\b[\s,;:.!?¿¡]*)*', re.I)
RESUME = re.compile(r'(?:(?:si|haz|hace|ejecuta|quiero|realiza|por favor) )*(?:amb[ao]s|las dos|los dos|tod[ao]s)(?: (?:cosas|tareas|acciones|por favor|a la vez))?')
CONDITION = re.compile(r'\b(?:no|nunca|excepto|salvo|si|solo si|a menos que|en caso de|supong\w*|simul\w*|hipotetic\w*)\b')
FILLER = re.compile(r'(?:(?:si|ok|dale|por favor|porfa|oye|hola|entonces|ahora si)[\s,!.]*)+')
MAX_TASKS = 12
INTENT = TypeAdapter(Intent)
PRESERVE_PRICES = re.compile(r'(?:no (?:me )?(?:cambi\w*|toqu\w*|modifi\w*)|sin (?:cambiar|tocar|modificar)) (?:los )?precios(?: de venta)?')


# Narrative context and a restatement of the same action do not constitute jobs.
INTRO = re.compile(r'(?:me olvidaba|se me olvidaba|para (?:mi |el )?(?:cierre|turno|negocio)|'
                   r'antes de (?:irme|salir|cerrar|terminar|abrir)|(?:ya )?(?:me )?confirmaron el pago|'
                   r'(?:estoy|ando) (?:haciendo numeros|revisando las cuentas)(?: para (?:el |mi )?cierre)?|'
                   r'(?:haceme|hazme|necesito|quiero) una (?:sola )?(?:operacion|tarea|cosa)|'
                   r'(?:haceme|hazme|necesito|quiero) (?:los |estos |las |estas )?(?:dos |tres |siguientes )?'
                   r'(?:ajustes|cambios|tareas|cosas|operaciones)(?: de una vez| a la vez)?|'
                   r'(?:ya )?(?:me )?llego (?:el |un )?(?:pedido|envio|camion)(?: del (?:proveedor|distribuidor))?)')
SUFFIX = re.compile(r'(?:(?:me )?cotiza[s]?|(?:registr|anot|descont|descuent|agreg|sum|ingres|apunt|sac|retir)a(?:me)?'
                    r'(?:l[oa]s?(?: (?:del inventario|del stock|como (?:venta|merma|perdida|salida)(?: de hoy)?))?'
                    r'| (?:(?:la|esa|esta) (?:compra|venta|salida|entrada)|(?:el|ese|este) ingreso))(?: sin (?:hacer |registrar )?venta)?'
                    r'|(?:actualiza|cambia)(?:me|le)? el precio(?: de venta)?(?: en la tienda)?)'
                    r'(?:,? por(?:fa| favor))?')


def dependent_fragment(before, after):
    """A reason, a price basis or the target of an instruction can span punctuation."""
    left = normalized(before).strip(' .,;!?¿')
    right = normalized(after).strip(' .,;!?¿')
    if SUFFIX.fullmatch(right):
        return True
    if re.match(r'(?:descont|descuent|retir|quit|baja)', right) and re.search(
            r'\b(?:merma|rot[ao]s?|averiad[ao]s?|golpead[ao]s?|danad[ao]s?|rajad[ao]s?|'
            r'reventad[ao]s?|rompieron|quebraron)\b', left):
        return not re.search(r'\b(?:vende|vendimos|ingresa|desconta|retira|quita|descuenta|agrega|compra)\w*', left)
    if re.search(r'\b(?:traje|trajeron|compramos|compre|recibimos|recibi|llegaron|llego)\b', left):
        if re.match(r'(?:compre|compramos)(?: (?:a|por) | al (?:precio|costo) de )', right):
            return True
        if re.fullmatch(r'(?:ingresa|registra|agrega|anota)(?:me)?l[ao]s? en .{1,60}', right):
            return True
    if re.match(r'cuanto\b', right) and re.search(r'\b(?:piden|pidieron|preguntan|necesitan|quieren|encargan)\b', left):
        return True
    return False


def split_clauses(text):
    parts = []
    start = 0
    if re.search(r'\b(?:simulacro|simulacion|solo consulta|solo una cotizacion)\b', normalized(text)):
        return [text]
    # A hypothetical followed by its question is a single read, never a sale.
    if re.match(r'^(?:y )?(?:si |supong|imagina)', normalized(text).strip('¿ ')) and re.search(
            r'[,;.]\s*¿?(?:cu[aá]nto|a qu[eé] precio|me alcan[zs]a)', text, re.I):
        return [text]
    # Match accent variations while slicing the original text for grounding.
    search = text.translate(str.maketrans('áéíóúÁÉÍÓÚ', 'aeiouAEIOU'))
    for boundary in BOUNDARY.finditer(search):
        # «... , regístralas porfa» finalizes the preceding movement.
        following = normalized(text[boundary.end():]).strip(' .!¿?')
        part = text[start:boundary.start()].strip()
        if dependent_fragment(part, following):
            continue
        if not part or FILLER.fullmatch(normalized(part)) or INTRO.fullmatch(normalized(part)):
            # «Sí, por favor» is not part of the next instruction. Left in it, the
            # «si» would read as a condition and block the whole order.
            start = boundary.end()
            continue
        parts.append(part)
        start = boundary.end()
    last = text[start:].strip()
    return parts + ([last] if last else [])


def original_clauses(text, suggested):
    """Reject invented, omitted or reordered words, especially amounts and negations."""
    pos = 0
    parts = []
    for task in suggested:
        piece = task.text.strip()
        start = text.casefold().find(piece.casefold(), pos)
        gap = text[pos:start]
        if not piece or start < 0 or not CONNECTOR.fullmatch(gap):
            return []
        if parts and not gap.strip() and not re.search(r'[;,.!?]$', text[:pos]) and not re.match(
                r'(?:y|e|luego|además|después)\s', piece, re.I):
            return []
        parts.append((task.agent, text[start:start + len(piece)]))
        pos = start + len(piece)
    if len(parts) > 1 and any(INTRO.fullmatch(normalized(part).strip(' .,!?')) or
                              SUFFIX.fullmatch(normalized(part).strip(' .,!?¿')) for _, part in parts):
        return []
    if not CONNECTOR.fullmatch(text[pos:]):
        return []
    return parts


@dataclass
class Task:
    agent: str
    text: str
    intent: Intent
    worker: Encargo | None


@dataclass
class Plan:
    tasks: list[Task]
    protected: dict
    report: bool


def prepare(parts, catalog, allowed, recent, model, progress, router, *, answers=None, subject=None,
            protected=None, report=False, reset_after=None, prepared=None, drafts=None, preserve_prices=False):
    from .purchase_intent import interpret_purchase
    prepared, drafts = dict(prepared or {}), dict(drafts or {})
    from .agents.coordinador import SPECIALISTS
    from .ai import interpret, mentions

    protected = dict(protected or {})
    if not subject:
        subject = next((turn['sku'] for turn in reversed(recent or []) if turn.get('sku')), None)
    if subject not in {p['sku'] for p in catalog}:
        subject = None
    reset_after = set(reset_after or [])
    work = []
    guard_reference = subject
    for agent, phrase in parts:
        if PRESERVE_PRICES.fullmatch(normalized(phrase).strip(' .,!')):
            preserve_prices = True
            continue
        try:
            excluded = exclusiones(phrase, catalog, guard_reference)
        except ValueError as error:
            return None, str(error), {'outcome':'unsupported'}
        if excluded:
            protected.update(excluded)
        elif INFORME.fullmatch(normalized(phrase).strip(' .,;¡!¿?')):
            report = True
        else:
            mentioned = mentions(phrase, catalog)
            if mentioned:
                guard_reference = next(iter(mentioned)) if len(mentioned) == 1 else None
            supervisor = SPECIALISTS.get(agent)
            steps = supervisor.subtareas(phrase, catalog) if supervisor else [phrase]
            work.extend((agent, step) for step in steps)
            if len(steps) > 1:
                reset_after.add(len(work) - 1)
    parts = work
    if not parts:
        return None, '¿Qué operación quieres que realice sobre los demás productos?', {'outcome':'unsupported'}
    if len(parts) > MAX_TASKS:
        return None, f'Este pedido supera el límite de {MAX_TASKS} tareas. Divide el pedido en dos mensajes.', {'outcome':'unsupported'}
    answers = answers or [[] for _ in parts]
    # Share an earlier reference, never a later product mentioned in a
    # different task, and never quantities or prices between clauses.
    anchors = []
    preceding = subject
    for index, (_, phrase) in enumerate(parts):
        named = mentions(' '.join([phrase, *answers[index]]), catalog)
        anchors.append(preceding if not named else None)
        if named:
            preceding = next(iter(named)) if len(named) == 1 else None
        if index in reset_after:
            preceding = None
    progress('Coordinador', f'Delegando {len(parts)} tareas a los responsables de área')
    if protected:
        progress('Coordinador', 'Productos protegidos para todo el pedido: ' + ', '.join(protected.values()))
    workers = {}
    for role in dict.fromkeys(role for role, _ in parts):
        supervisor = SPECIALISTS.get(role)
        if supervisor:
            indices = [index for index, (area, _) in enumerate(parts) if area == role]
            assignments = supervisor.delegar([parts[i][1] for i in indices])
            workers.update(zip(indices, assignments))
            progress(role, f'Asignando {len(assignments)} subtareas dentro de {role}')
            for assignment in assignments:
                assignment.avance(progress, 'assigned', f'{assignment.nombre} recibió su encargo')

    def interpret_part(index):
        agent, phrase = parts[index]
        specialist = SPECIALISTS.get(agent)
        scope = sorted(set(allowed) & specialist.tools) if specialist else allowed
        if not scope:
            return None, f'Tu rol no tiene herramientas habilitadas para {agent}.', {'outcome':'unsupported'}
        if str(index) in prepared:
            ready = INTENT.validate_python(prepared[str(index)])
            if specialist:
                workers[index].avance(progress, 'ready', 'Conservo los datos verificados de este encargo.', ready.kind)
            return ready, '', {'source':'memory'}
        text = phrase
        context = anchors[index] or ''
        if answers[index]:
            context = ' '.join([context, phrase, *answers[index][:-1]]).strip()
            text = answers[index][-1]
        history = {'original':context, 'question':''} if context else None
        if agent == 'Inventario' and anchors[index] and not answers[index]:
            from .agents.inventario import contextual_change
            change = contextual_change(text, anchors[index], catalog, scope)
            if change is not None:
                intent, question = change
                workers[index].avance(progress, 'ready' if intent else 'waiting',
                                       question or f'Ajuste verificado para {anchors[index]}.', intent.kind if intent else None)
                return intent, question, {'source': 'local'}
        # A separate price task may refer to an earlier item, never to its count.
        if (agent == 'Inventario' and anchors[index] and 'price' in scope
                and re.fullmatch(r'(?:cambia(?:le|les)?|actualiza(?:le|les)?) (?:el |su )?precio(?: de venta)?[.!]?', normalized(phrase))):
            from .ai import money_cents, numeral_value, DIGITS
            match = re.fullmatch(rf'(?:a |en |ponlo a )?(?:bs\.? )?({DIGITS})(?: bs| bolivianos)?', normalized(text))
            if match:
                cents = money_cents(numeral_value(match[1]))
                if cents is not None and 0 <= cents <= 999_999_999:
                    return Intent('price', anchors[index].lower(), price_cents=cents), '', {'source':'local'}
            return None, f'¿A cuánto vendo el producto {anchors[index]} por unidad?', {'source':'local'}
        task_history = [{'mensaje':'Producto de referencia', 'respuesta':'', 'sku':anchors[index]}] if anchors[index] else []
        if agent in {'Inventario','Comercial'}:
            received = interpret_purchase(text, catalog, scope, drafts.get(str(index)), model=model, recent=task_history)
            if received is not None:
                workers[index].avance(progress, 'ready' if received[0] else 'waiting',
                                       received[1] or 'Presentación y cantidad verificadas.')
                return received
        if specialist:
            return workers[index].preparar(text, catalog, allowed, history, model, task_history, progress)
        return interpret(text, catalog, scope, history, model=model, recent=task_history)

    with ThreadPoolExecutor(max_workers=min(len(parts), 4)) as pool:
        decisions = list(pool.map(interpret_part, range(len(parts))))
    tasks = []
    metadata = {'agent':'Coordinador', 'source':'openrouter', 'routing':router,
                'model':router.get('model', model), 'agents':[decision[2] for decision in decisions]}
    for field in ('cost', 'promptTokens', 'completionTokens', 'totalTokens'):
        values = [entry.get(field) for entry in [router, *metadata['agents']]]
        if all(value is not None for value in values):
            metadata[field] = sum(values)
    for index, (intent, question, info) in enumerate(decisions):
        if info.get('outcome') in {'unsupported', 'cancel', 'chat', 'help'}:
            return None, f'Para «{parts[index][1]}» · {question or "No puedo ejecutar esa parte."}', {**metadata, 'outcome':'unsupported'}
        if intent:
            if preserve_prices and intent.kind == 'price':
                return None, 'Hay un cambio de precio que contradice tu indicación de conservarlos. No apliqué cambios.', {**metadata, 'outcome':'unsupported'}
            prepared[str(index)] = INTENT.dump_python(intent, mode='json')
        if info.get('purchaseDraft'):
            drafts[str(index)] = info['purchaseDraft']
    for index, (intent, question, info) in enumerate(decisions):
        agent, phrase = parts[index]
        if not intent or intent.kind not in allowed:
            explanation = f'Para «{phrase}»: {question or "necesito más información"}.'.replace('?.', '?').replace('..', '.')
            draft = {'kind':'batch', 'parts':parts, 'answers':answers, 'waiting':index, 'subject':subject,
                     'prepared':prepared, 'drafts':drafts, 'preservePrices':preserve_prices,
                     'protected':protected, 'report':report, 'resetAfter':sorted(reset_after)}
            return None, explanation + ' El pedido completo está pendiente.', {**metadata, 'batchDraft':draft}
        tasks.append(Task(agent, phrase, intent, workers.get(index)))
    # Conditions spanning clauses must never be lost by splitting a command.
    if any(OPERATIONS[t.intent.kind][1] for t in tasks) and CONDITION.search(normalized(' '.join(t.text for t in tasks))):
        return None, 'El pedido incluye una condición o una negación. Indica qué cambios autorizas sin esa condición. No se aplicaron cambios.', {**metadata, 'outcome':'unsupported'}
    unique = set()
    for task in tasks:
        item = task.intent
        key = (item.kind, item.product, item.quantity)
        if item.kind in {'purchase','sale','in','out'} and key in unique:
            return None, ('Veo dos movimientos iguales para el mismo producto. ¿Cuántas unidades '
                          'debo registrar en total? El inventario sigue igual.'), metadata
        unique.add(key)
    return Plan(tasks, protected, report), '', metadata


def execute_plan(ctx, plan, request_id, open_reader, previous_report=None):
    skus = set(plan.protected)
    creations = [task.intent.new_product for task in plan.tasks if task.intent.kind == 'create']
    if creations:
        from .catalog_intake import check_names
        from .catalog_tools import active_product
        from .models import Product
        from sqlalchemy import select
        authorize(ctx, 'create')
        # Recheck after all remote calls, under the company's write lock.
        catalog = ctx.db.execute(select(Product.name, Product.sku).where(
            Product.company_id == ctx.company.id, active_product())).mappings()
        check_names([{'name':item.name, 'sku':item.sku} for item in creations], list(catalog))
    for task in plan.tasks:
        authorize(ctx, task.intent.kind)
        target = (task.intent.product or (task.intent.args or {}).get('sku') or
                  (task.intent.new_product.sku if task.intent.new_product else '')).upper()
        if target:
            skus.add(target)
        if plan.protected and OPERATIONS[task.intent.kind][1]:
            if target in plan.protected:
                raise HTTPException(409, f'{plan.protected[target]} está en la lista de productos protegidos y también en los cambios. ¿Qué indicación debo seguir? Ningún cambio fue aplicado.')
            if not target and task.intent.kind != 'warehouse_create':
                raise HTTPException(409, f'Antes de aplicar «{task.text}» necesito identificar el producto para respetar tus exclusiones.')
    before = fichas(ctx, skus) if plan.report or plan.protected else {}
    if plan.protected.keys() - before.keys():
        raise HTTPException(409, 'Cambió el catálogo desde que preparé el pedido. Revisa los productos protegidos.')
    kinds = [task.intent.kind for task in plan.tasks]
    read_parallel = open_reader and all(not OPERATIONS[k][1] for k in kinds) and 'report_export' not in kinds

    def execute(task, context, report_id):
        intent = task.intent
        if intent.kind == 'report_export':
            intent = replace(intent, report_ref=report_id or '')
        try:
            result = (task.worker.ejecutar(context, intent, execute_intent) if task.worker
                      else execute_intent(context, intent))
        except HTTPException as error:
            raise HTTPException(error.status_code, f'En «{task.text}»: {error.detail} No se aplicó ningún cambio del pedido.') from None
        if result.get('clarification') or result.get('pendingTool') or (
                intent.kind == 'out_all' and 'product' not in result):
            raise HTTPException(409, f'«{task.text}» requiere atención individual. {result["message"]} No se aplicó ningún cambio del pedido.')
        return result

    def read(task):
        with open_reader() as reader:
            reader.progress, reader.now, reader.query_events = ctx.progress, ctx.now, []
            return execute(task, reader, None), reader.query_events

    pairs = []
    if read_parallel:
        ctx.progress('Coordinador', 'Consultando los datos en paralelo')
        with ThreadPoolExecutor(max_workers=min(len(plan.tasks), 4)) as workers:
            pairs = list(workers.map(read, plan.tasks))
    else:
        ctx.progress('Coordinador', 'Aplicando las tareas en el orden solicitado')
    rows = []
    subjects = set()
    for index, task in enumerate(plan.tasks):
        child_id = uuid5(NAMESPACE_URL, f'orvia/batch/{request_id}/{index}').hex
        if read_parallel:
            result, events = pairs[index]
            ctx.db.add_all(AuditEvent(**event) for event in events)
        else:
            result = execute(task, ctx, previous_report)
        if result.get('salesReport'):
            previous_report = child_id
            idempotent(ctx, child_id, {'parent':request_id, 'index':index}, lambda: result)
        sku = result.get('product', {}).get('sku') or result.get('subjectSku') or task.intent.product
        if sku:
            subjects.add(sku.upper())
        worker_name = task.worker.nombre if task.worker else task.agent
        rows.append({'requestId':child_id, 'agent':task.agent, 'worker':worker_name,
                     'operation':task.intent.kind, 'text':task.text, 'result':result})
        if task.worker:
            task.worker.avance(ctx.progress, 'delivered', f'{worker_name} entregó el resultado de «{task.text}»', task.intent.kind)
    extra = {}
    if creations and len(creations) == len(rows):
        created = [row['result']['product'] for row in rows]
        persisted = fichas(ctx, {product['sku'] for product in created})
        if any(persisted.get(product['sku']) != product for product in created):
            raise HTTPException(409, 'No pude verificar todos los productos. Revertí el alta completa.')
        ctx.progress('Coordinador', f"Verifiqué {len(created)} registros y {sum(p['stock'] for p in created)} unidades.")
        extra['view'] = {'page':'inventory', 'filter':'all'}
    if plan.report or plan.protected:
        after = fichas(ctx, skus)
        if any(before[sku] != after.get(sku) for sku in plan.protected):
            raise HTTPException(409, 'Una operación afectaría un producto protegido. Se revirtió el pedido.')
        if plan.report:
            ctx.progress('Coordinador', 'El relator está reuniendo las entregas y verificando los cambios')
            extra['workReport'] = informe(rows, before, after, plan.protected)
        extra['protectedProducts'] = list(plan.protected.values())
    return {**extra, 'tasks':rows, 'message':'\n'.join(row['result']['message'] for row in rows),
            'subjectSku':next(iter(subjects)) if len(subjects) == 1 else None,
            'steps':list(dict.fromkeys(step for row in rows for step in row['result']['steps']))}
