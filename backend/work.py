"""Estado canónico por empresa, usuario y tarea. Las respuestas del navegador son referencias."""
import re
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import JSON, DateTime, ForeignKey, String, delete, select
from sqlalchemy.orm import Mapped, mapped_column

from .agents import allowed_operations, authorize, normalized
from .models import Base, CommandResult, new_id
from .services import payload_digest


class Work(Base):
    __tablename__ = 'work_tasks'
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    company_id: Mapped[str] = mapped_column(ForeignKey('companies.id'), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'), index=True)
    version: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(180))
    request_id: Mapped[str] = mapped_column(String(100))
    updated: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    data: Mapped[dict] = mapped_column(JSON)
    operations: Mapped[list] = mapped_column(JSON)


class WorkStep(Base):
    __tablename__ = 'work_steps'
    task_id: Mapped[str] = mapped_column(ForeignKey('work_tasks.id'), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    details: Mapped[dict] = mapped_column(JSON)


class WorkEvent(Base):
    __tablename__ = 'work_events'
    task_id: Mapped[str] = mapped_column(ForeignKey('work_tasks.id'), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[str] = mapped_column(String(100))
    fingerprint: Mapped[str] = mapped_column(String(64))
    trace: Mapped[list] = mapped_column(JSON)


PARAMETERS = {
    'sale': 'sku quantity', 'quote': 'sku quantity basis? budgetCents?', 'stock': 'sku',
    'in': 'sku quantity', 'out': 'sku quantity', 'out_all':'sku source?',
    'purchase': 'sku packCount packSize packName totalCents warehouse?',
    'price': 'sku price', 'create': 'name price stock cost sku? minStock? category?',
    'lookup':'name', 'price_analysis':'sku?', 'product_archive':'sku',
    'warehouse_create':'name', 'transfer':'sku quantity source destination',
    'stock_set':'sku quantity name?', 'product_edit':'sku name? category? cost? minStock?',
    'report_export':'previousReportId',
}


def tool_spec(name, description, operation):
    arguments = PARAMETERS.get(name, '').split()
    fields = {key.rstrip('?'): {'required':not key.endswith('?')} for key in arguments}
    if name == 'sale':
        output = 'sale'
    elif name in {'summary','report_export','sales_history'}:
        output = 'salesReport'
    elif name in {'purchase','quote'}:
        output = name
    elif name in {'in','out','price','create','stock','product_edit'}:
        output = 'product'
    else:
        output = 'view'
    return dict(name=name, description=description, parameters=fields, writes=operation[1],
                modules=list(operation[0]), result=output)


def scoped(ctx):
    return select(Work).where(Work.company_id == ctx.company.id, Work.user_id == ctx.user_id)


def find(ctx, task_id):
    task = ctx.db.scalar(scoped(ctx).where(Work.id == task_id))
    if not task:
        raise HTTPException(404, 'Tarea no encontrada en esta conversación.')
    for kind in task.operations:
        authorize(ctx, kind)
    return task


def describe(task):
    public = dict(id=task.id, version=task.version, status=task.status, title=task.title)
    public.update({k: task.data[k] for k in ('summary','missing') if task.data.get(k)})
    if task.data.get('clarification'):
        public['question'] = task.data['clarification']['question']
    return public


def unfinished(ctx):
    allowed = set(allowed_operations(ctx))
    rows = ctx.db.scalars(scoped(ctx).where(Work.status.in_(['waiting','paused'])).order_by(Work.updated.desc()))
    return [t for t in rows if set(t.operations) <= allowed]


def pending(ctx):
    return [describe(t) for t in unfinished(ctx)]


def detail(ctx, task_id):
    task = find(ctx, task_id)
    events = ctx.db.scalars(select(WorkEvent).where(WorkEvent.task_id == task_id).order_by(WorkEvent.version))
    steps = ctx.db.scalars(select(WorkStep).where(WorkStep.task_id == task_id).order_by(WorkStep.position))
    return {**describe(task), 'steps': [s.details for s in steps],
            'events': [dict(version=e.version, requestId=e.request_id, trace=e.trace) for e in events]}


def visible(result, allowed):
    info = result.get('interpreter') or {}
    return (not info.get('operation') or info['operation'] in allowed) and all(
        op in allowed for op in [*info.get('operations', []), *info.get('requirements', [])])


def answer_digest(data):
    return payload_digest({'action': data.taskAction or 'answer', 'text': data.text})


def check(ctx, ref, data):
    """Repeat the check under the company write lock after any remote calls."""
    if not ref:
        return None, None
    task = find(ctx, ref['id'])
    if task.version == ref['version'] and task.status in {'waiting','paused'}:
        return task, None
    if task.version == ref['version'] + 1 and task.status in {'completed','cancelled'}:
        last = ctx.db.get(WorkEvent, (task.id, task.version))
        if last and last.fingerprint == answer_digest(data):
            saved = ctx.db.get(CommandResult, (ctx.company.id, ctx.user_id, last.request_id))
            if saved:
                return task, saved.response
    raise HTTPException(409, 'La tarea ya se atendió o cambió en otra sesión. Revisa su estado antes de continuar.')


RETURN = re.compile(r'\b(?:retom\w*|volviendo|volvamos|sigamos|continuemos|continua|seguimos|prosigue|sigue con)\b')
NEW_TOPIC = re.compile(r'\b(?:cuanto (?:vendi\w*|gan\w*)|como (?:van|vamos)|ventas (?:de|del|totales)|'
                       r'(?:muestra\w*|revisa\w*|consulta\w*|fijate|abre|ver|dime|decime|dame|saca\w*)\b.{0,55}'
                       r'\b(?:catalogo|productos|ganancia\w*|ingresos|existencias|ventas|informe|resumen|stock|inventario|precio\w*|csv)|'
                       r'(?:vendi|vende|vendimos|me compraron|se llevaron|registra una venta|nueva instruccion)\b)')


def target(ctx, data, clarification):
    phrase = normalized(data.text).strip('¿?!. ')
    action = data.taskAction or 'answer'
    if data.taskId:
        return {'id':data.taskId,'version':data.taskVersion}, action
    if clarification:
        # Older clients echoed the prior question. Prefer the matching server snapshot.
        proposal = clarification.get('proposalId')
        if proposal:
            saved = ctx.db.get(CommandResult, (ctx.company.id, ctx.user_id, proposal))
            if saved and saved.response.get('task'):
                ref = saved.response['task']
                if ref['status'] == 'waiting':
                    task = find(ctx, ref['id'])
                    if task.version == ref['version']:
                        return ref, action
                    # Legacy confirmations use their own idempotent selection key.
                    if task.status == 'completed' and saved.response.get('pendingTool', {}).get('kind') in {
                            'batch','sale_review','withdraw_select','archive'}:
                        return None, action
                    return ref, action
        for task in unfinished(ctx):
            if task.data.get('clarification') == clarification:
                return describe(task), action
        if clarification.get('productDraft') or proposal:
            # A legacy form has no task ID. Only trust fields that were actually
            # sent in the last unanswered question for this user and company.
            from .models import ChatTurn
            record = ctx.db.scalar(select(CommandResult).join(ChatTurn, (
                (CommandResult.request_id == ChatTurn.request_id) &
                (CommandResult.user_id == ChatTurn.user_id) &
                (CommandResult.company_id == ChatTurn.company_id)
            )).where(CommandResult.company_id == ctx.company.id,
                     CommandResult.user_id == ctx.user_id).order_by(ChatTurn.sent_ms.desc()).limit(1))
            if (not record or record.response.get('task') or record.response.get('clarification') != clarification
                    or not visible(record.response, allowed_operations(ctx))):
                raise HTTPException(409, 'Ese borrador ya no está activo. Retoma la tarea guardada.')
    if RETURN.search(phrase):
        tasks = unfinished(ctx)
        words = set(re.findall(r'\w{4,}', phrase))
        matches = [t for t in tasks if words & set(re.findall(r'\w{4,}', normalized(t.title)))]
        choices = matches or tasks
        if len(choices) > 1:
            raise HTTPException(409, 'Tienes varias tareas pendientes. Elige la que quieras retomar en el chat.')
        if choices:
            # A return with new facts resolves the saved question directly.
            from .ai import amounts
            return describe(choices[0]), 'answer' if amounts(phrase, []) else 'resume'
    return None, action


def interruption(text, task):
    if not task or RETURN.search(normalized(text)):
        return False
    phrase = normalized(text)
    kind = task.data.get('pendingTool', {}).get('kind')
    # A new query must not fill a slot or authorize other ready writes in a batch,
    # even when it mentions the same item or contains a number in its SKU.
    if kind == 'catalog_intake':
        # «Los vendo a 25» provides the retail price. A request to see sales
        # or an independent sale must leave the list available for later.
        return bool(NEW_TOPIC.search(phrase) or re.search(
            r'\b(?:consulta|mostra\w*|muestra\w*|buscar?|ficha|cuanto vendi\w*|vendi|vendimos|'
            r'abri\w*|cotiza\w*|registra (?:una |la )?(?:venta|compra))\b', phrase))
    if kind in {'batch', 'movement'} and (
        re.search(r'\b(?:mostra\w*|muestra\w*|ficha|consulta\w*|busca\w*|revisa\w*|decime|dime|pasame|'
                  r'averigua\w*|cotiza\w*|cuant\w*|que (?:cantidad|precio|stock|productos)|(?:me )?queda\w*)\b', phrase)
        or kind == 'batch' and ('?' in text or '¿' in text)
    ):
        return True
    if kind == 'movement':
        if re.search(r'\b(?:cuant[oa]s?|que productos|que vendi\w*|que tengo|donde|me alcanza|hay|tenemos|cuales|necesito ver|inventario completo|lista\w*|busca\w*|que hay|cotiza\w*|resum\w*|consulta\w*|mostra\w*|muestra\w*|stock|existencias)\b', phrase):
            return True
        # Preserve this draft if another operation begins before it is finished.
        if re.search(r'\b(?:compre|compramos|adquiri|llegaron|recibi)\b', phrase) and not re.search(
                r'\b(?:en realidad|me equivoque|perdon|corrijo|rectifico|quise decir)\b', phrase):
            return True
    if task.data.get('pendingTool', {}).get('kind') == 'quote_request':
        return False
    if task.data.get('missing') == 'period':
        return False
    return bool(NEW_TOPIC.search(phrase))


def pause(ctx, task):
    if task.status == 'waiting':
        task.status = 'paused'
        task.version += 1
        task.updated = ctx.now


def describe_draft(ctx, draft):
    from .models import Product
    sku = draft.get('sku')
    product = ctx.db.scalar(select(Product.name).where(
        Product.company_id == ctx.company.id, Product.sku == sku)) if sku else None
    name = product or sku or 'producto por identificar'
    title = {'purchase':'Compra', 'sale':'Venta', 'in':'Entrada', 'out':'Salida'}.get(draft.get('kind'),'Movimiento')
    facts = []
    if draft.get('packCount'):
        facts.append(f"{draft['packCount']} × {draft.get('packName','unidad')}")
    if draft.get('packSize'):
        facts.append(f"{draft['packSize']} por presentación")
    if draft.get('costCents') is not None:
        basis = {'unit':'por unidad','pack':'por presentación','total':'en total'}.get(draft.get('costBasis'),'')
        facts.append(f"Bs {draft['costCents']/100:.2f} {basis}".strip())
    return f'{title} de {name}', ' · '.join([name, *facts])


def save(ctx, data, current, result, meta, trace, action, interrupted=None):
    waiting = result.get('clarification')
    if interrupted:
        pause(ctx, interrupted)
    if waiting:
        for other in unfinished(ctx):
            if other != current:
                pause(ctx, other)
    task = current or Work(id=new_id(), company_id=ctx.company.id, user_id=ctx.user_id,
                           version=0, title=data.text[:180], data={}, operations=[])
    held = action in {'pause','resume'} or (meta.get('outcome') == 'chat' and current)
    info = dict(task.data) if held else {}
    operations = list(meta.get('operations', []))
    if meta.get('operation'):
        operations.append(meta['operation'])
    if waiting:
        info['clarification'] = waiting
        info['actions'] = result.get('actions', [])
        proposal = result.get('pendingTool') or info.get('pendingTool') or {}
        if proposal:
            info['pendingTool'] = proposal
        if proposal.get('kind') == 'movement':
            draft = proposal['data']
            task.title, info['summary'] = describe_draft(ctx, draft)
            info['missing'] = draft.get('missing')
            operations.append(draft['kind'])
        elif proposal.get('kind') == 'catalog_intake':
            rows = proposal['data']['rows']
            task.title = f'Alta de {len(rows)} productos'
            info['summary'] = (f"{sum(r['stock'] for r in rows)} unidades en total"
                               if all('stock' in r for r in rows) else 'Cantidades por completar')
            operations.append('create')
        elif waiting.get('productDraft'):
            draft = waiting['productDraft']
            task.title = 'Alta de ' + draft.get('name', 'producto')
            info['missing'] = next((f for f in ('name','stock','price','cost') if f not in draft), 'details')
            operations.append('create')
        elif proposal.get('kind') == 'batch':
            info['missing'] = 'step'
            info['summary'] = f"Encargo {proposal['waiting']+1} de {len(proposal['parts'])}"
            operations += [ready['kind'] for ready in proposal.get('prepared', {}).values()]
            operations += [part['kind'] for part in proposal.get('drafts', {}).values()]
        elif 'hoy' in normalized(waiting['question']) and 'histori' in normalized(waiting['question']):
            info['missing'] = 'period'
        if current and current.data.get('clarification', {}).get('question') == waiting['question'] and not held:
            known = info.get('summary') or task.title
            result['message'] = f'Tengo anotado «{known}». {waiting["question"]}'
    task.operations = sorted(set(operations) | set(task.operations))
    if task.operations:
        meta['requirements'] = task.operations
    task.status = ('paused' if action == 'pause' else 'cancelled' if meta.get('outcome') == 'cancel'
                   else 'waiting' if waiting else 'failed' if meta.get('outcome') == 'unsupported' else 'completed')
    if not held and not waiting:
        info['summary'] = result['message'][:400]
        if result.get('tasks') and all(t['operation'] == 'create' for t in result['tasks']):
            task.title = f"Alta de {len(result['tasks'])} productos"
    task.data, task.updated, task.request_id = info, ctx.now, data.requestId
    task.version += 1
    ctx.db.add(task)
    ctx.db.flush()
    ctx.db.add(WorkEvent(task_id=task.id, version=task.version, request_id=data.requestId,
                         trace=trace, fingerprint=answer_digest(data)))
    parts = []
    batch = info.get('pendingTool', {})
    if batch.get('kind') == 'catalog_intake':
        from .catalog_intake import FIELDS, label_for
        for row in batch['data']['rows']:
            ready = all(field in row for field in FIELDS)
            parts.append(dict(agent='Inventario', text=label_for(row), operation='create',
                              status='prepared' if ready else 'waiting'))
    if batch.get('kind') == 'batch':
        for i, (agent, phrase) in enumerate(batch['parts']):
            ready = batch.get('prepared', {}).get(str(i))
            parts.append(dict(agent=agent, text=phrase, operation=ready and ready['kind'],
                              status='prepared' if ready else 'waiting'))
    for row in result.get('tasks', []):
        parts.append({**{k:v for k,v in row.items() if k != 'result'}, 'status':'completed',
                      'summary':row['result']['message']})
    if (result.get('catalogDraft') or result.get('tasks')) and current:
        ctx.db.execute(delete(WorkStep).where(WorkStep.task_id == task.id, WorkStep.position >= len(parts)))
    for index, details in enumerate(parts):
        ctx.db.merge(WorkStep(task_id=task.id, position=index, details=details))
    result['task'] = describe(task)
    result['pendingTasks'] = pending(ctx)
    return result
