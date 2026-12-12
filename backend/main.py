"""API de ORVIA para operar cada empresa con su sesión, permisos y módulos."""

import os
import re
import secrets
from typing import Annotated
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5
from dataclasses import replace
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool, StaticPool
from starlette.middleware.sessions import SessionMiddleware

from .agents import Intent, OPERATIONS, allowed_operations, asks_for_catalog, authorize, execute_intent, normalized, parse_command, requested_page, resolve_product
from .catalog_tools import active_product
from .chat_tools import DESCRIPTIONS, alternative_actions, clarification_actions, help_actions, product_actions, search_phrase
from . import sale_preview, work, purchases
from .chat_tools import movement_actions
from .quote_request import parse_quote
from .withdrawals import requested_withdrawal, selected_withdrawal
from . import warehouses  # Register the warehouse tables before creating the database.
from .inputs import Adjustment, Command, LegacyTurn, Modules, Price, ProductData
from .conversation import history, millis, remember
from .models import AuditEvent, Base, CommandResult, Company, Membership, Product, Sale, User, utc_now
from .progress import CommandStream, NDJSON, Report, continue_offline, error_frame, line, requested, silent
from .multitask import Plan, RESUME, execute_plan, prepare, split_clauses
from .seed import DEMO_USER, seed
from .sales_reports import report_csv, report_for, report_page
from .speech import transcribe
from .services import (
    Context, add_product, adjust_inventory, change_modules, change_price, event_json,
    idempotent, payload_digest, previous_result, product_json, sale_json,
)


def user_id(request: Request) -> str:
    if not request.session.get('user_id'):
        raise HTTPException(401, 'Primero abre una sesión de ORVIA.')
    return request.session['user_id']


def create_app(database_url: str | None = None) -> FastAPI:
    url = database_url or os.getenv('DATABASE_URL') or 'sqlite:///./orvia.db'
    if url.startswith('postgresql://'):
        url = url.replace('postgresql://', 'postgresql+psycopg://', 1)
    sqlite = url.startswith('sqlite')
    options = {'connect_args': {'check_same_thread': False, 'timeout': 30}} if sqlite else {'pool_pre_ping': True}
    if sqlite and (':memory:' in url or url == 'sqlite://'):
        options['poolclass'] = StaticPool
    engine = create_engine(url, **options)
    # A writer holding the company lock must not wait for a connection from
    # a pool exhausted by other writers waiting for that same lock.
    reader_engine = (None if isinstance(engine.pool, StaticPool)
                     else create_engine(url, poolclass=NullPool, **options))
    if sqlite:
        @event.listens_for(engine, 'connect')
        def sqlite_foreign_keys(connection, _record):
            connection.execute('PRAGMA foreign_keys=ON')

    @asynccontextmanager
    async def lifespan(_app):
        with engine.begin() as connection:
            if sqlite:
                connection.exec_driver_sql('BEGIN IMMEDIATE')
            else:
                connection.exec_driver_sql('SELECT pg_advisory_xact_lock(683728104)')
            Base.metadata.create_all(connection)
            with Session(bind=connection) as db:
                seed(db)
                db.flush()
        try:
            yield
        finally:
            if reader_engine is not None:
                reader_engine.dispose()
            engine.dispose()

    app = FastAPI(title='ORVIA', description='Operaciones por empresa y coordinación de agentes.', lifespan=lifespan)
    app.state.engine = engine
    app.add_middleware(SessionMiddleware, secret_key=os.getenv('ORVIA_SESSION_SECRET') or secrets.token_urlsafe(48),
                       session_cookie='orvia_session', same_site='lax', max_age=60 * 60 * 12,
                       https_only=os.getenv('ORVIA_SECURE_COOKIE') == '1')

    def early_error(request: Request, status: int, message: str) -> Response | None:
        route = request.scope.get('route')
        if getattr(route, 'name', None) == 'command' and requested(request):
            return Response(content=line(error_frame(status, message)), status_code=status, media_type=NDJSON,
                            headers={'Cache-Control': 'no-store', 'Vary': 'Accept'})
        return None

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return early_error(request, exc.status_code, str(exc.detail)) or await http_exception_handler(request, exc)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        fields = list(dict.fromkeys(str(error['loc'][-1]) for error in exc.errors()))
        message = 'Revisa los datos enviados. Campos inválidos: ' + ', '.join(fields) + '.'
        return early_error(request, 422, message) or JSONResponse({'detail': message}, status_code=422)

    @contextmanager
    def company_context(company_id: str, actor: str, write: bool = False, *, reader=False):
        with Session(reader_engine if reader else engine) as db, db.begin():
            if sqlite:
                # Acquire the SQLite writer slot before membership, stock, or replay checks.
                db.execute(text('BEGIN IMMEDIATE' if write else 'BEGIN'))
            elif not write:
                db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY'))
            statement = select(Company, Membership.role).join(Membership).where(
                Company.id == company_id, Membership.user_id == actor,
            )
            if write:
                statement = statement.with_for_update(of=Company)
            row = db.execute(statement).one_or_none()
            if not row:
                raise HTTPException(404, 'Empresa no encontrada.')
            yield Context(db, row[0], actor, row[1], utc_now())

    @app.get('/api/health')
    def health():
        with engine.connect() as connection:
            connection.execute(text('SELECT 1'))
        return {'status': 'ok'}

    @app.get('/api/session')
    def session(request: Request):
        # This prototype automatically opens the seeded local demo identity.
        request.session['user_id'] = DEMO_USER
        with Session(engine) as db:
            user = db.get(User, DEMO_USER)
            memberships = db.execute(select(Company, Membership.role).join(Membership).where(
                Membership.user_id == user.id,
            ).order_by(Membership.role, Company.name)).all()
            from .ai import DEFAULT_MODEL
            return {**({'demoId': app.state.demo_id} if hasattr(app.state, 'demo_id') else {}),
                    'user': {'id': user.id, 'name': user.name, 'role': memberships[0][1]},
                    'ai': {'enabled': bool(os.getenv('OPENROUTER_API_KEY', '').strip()),
                           'model': os.getenv('OPENROUTER_MODEL') or DEFAULT_MODEL,
                           'fallbackModel': os.getenv('OPENROUTER_FALLBACK_MODEL', DEFAULT_MODEL) or None,
                           'specialistModel': os.getenv('OPENROUTER_SPECIALIST_MODEL') or None},
                    'companies': [{'id': company.id, 'name': company.name, 'role': role}
                                  for company, role in memberships]}

    prefix = '/api/companies/{company_id}'

    @app.get(prefix + '/tasks/{task_id}')
    def task_detail(company_id: str, task_id: str, actor: str = Depends(user_id)):
        with company_context(company_id, actor) as ctx:
            return work.detail(ctx, task_id)

    @app.get(prefix + '/products/{product_id}/purchases')
    def purchase_history(company_id: str, product_id: str, actor: str = Depends(user_id)):
        with company_context(company_id, actor) as ctx:
            return purchases.list_purchases(ctx, product_id)

    @app.get(prefix + '/tools')
    def available_tools(company_id: str, actor: str = Depends(user_id)):
        with company_context(company_id, actor) as ctx:
            return {'tools': [work.tool_spec(k, DESCRIPTIONS[k], OPERATIONS[k]) for k in sorted(allowed_operations(ctx))],
                    'taskActions': ['answer', 'resume', 'pause', 'cancel']}

    @app.get(prefix + '/sales-reports/{request_id}')
    def sales_report_page(company_id: str, request_id: str, page: int = Query(1, ge=1, le=1_000_000_000),
                          actor: str = Depends(user_id)):
        with company_context(company_id, actor) as ctx:
            report = report_for(ctx, request_id)
            return {'rows': report_page(ctx, report, page)}

    @app.get(prefix + '/sales-reports/{request_id}/export.csv')
    def export_sales_report(company_id: str, request_id: str, actor: str = Depends(user_id)):
        with company_context(company_id, actor) as ctx:
            report = report_for(ctx, request_id)
            period = report['date'] if report['scope'] == 'today' else 'historico-' + report['date']
            return Response(report_csv(ctx, report), media_type='text/csv; charset=utf-8', headers={
                'Content-Disposition': f'attachment; filename="ventas-{ctx.company.id}-{period}.csv"',
                'Cache-Control': 'private, no-store',
            })

    @app.get(prefix + '/sales-reports/{request_id}/cierre.json')
    def closing_file(company_id: str, request_id: str, actor: str = Depends(user_id)):
        with company_context(company_id, actor) as ctx:
            report = report_for(ctx, request_id)
            if report['scope'] != 'today':
                raise HTTPException(422, 'Elige un informe de ventas del día para preparar el cierre.')
            # Follow-up exports of the same frozen report must identify the same count.
            identity = f"orvia/{company_id}/{report['asOf']}/{report['throughReceipt']}"
            return JSONResponse({
                'formato': 'orvia.cierre.v1', 'id': str(uuid5(NAMESPACE_URL, identity)),
                'empresa': ctx.company.name, 'fecha': report['date'], 'corte': report['asOf'],
                'moneda': 'BOB', 'ventas': report['count'],
                'centavos': int(Decimal(str(report['revenue'])) * 100),
            }, headers={
                'Content-Disposition': f'attachment; filename="cierre-{company_id}-{report["date"]}.json"',
                'Cache-Control': 'private, no-store',
            })

    @app.post(prefix + '/transcriptions')
    async def dictation(company_id: str, request: Request, actor: str = Depends(user_id)):
        with company_context(company_id, actor) as ctx:
            if not allowed_operations(ctx):
                raise HTTPException(403, 'No hay operaciones habilitadas en esta empresa.')
        return await transcribe(request)

    @app.get(prefix + '/dashboard')
    def dashboard(company_id: str, actor: str = Depends(user_id)):
        with company_context(company_id, actor) as ctx:
            modules = ctx.company.modules
            products = ctx.db.scalars(select(Product).where(Product.company_id == company_id, active_product())
                                      .order_by(Product.sku)).all() if 'inventory' in modules else []
            sales = ctx.db.scalars(select(Sale).where(Sale.company_id == company_id)
                                   .order_by(Sale.created_at.desc(), Sale.number.desc())).all() if 'sales' in modules else []
            activity = ctx.db.scalars(select(AuditEvent).where(AuditEvent.company_id == company_id)
                                      .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())).all() if 'audit' in modules else []
            receipts = {sale.id: sale for sale in sales}
            return {'products': [product_json(p) for p in products], 'sales': [sale_json(s) for s in sales],
                    'activity': [event_json(e, receipts.get(e.sale_id)) for e in activity],
                    'currency': 'BOB', 'modules': modules}

    @app.patch(prefix + '/modules')
    def update_modules(company_id: str, data: Modules, actor: str = Depends(user_id)):
        with company_context(company_id, actor, write=True) as ctx:
            return {'modules': change_modules(ctx, data.modules)}

    def run_command(company_id: str, data: Command, actor: str, progress: Report = silent):
        from .ai import DEFAULT_MODEL, interpret
        from .agents.coordinador import interpret_team
        from . import catalog_intake

        clarification = data.clarification.model_dump(mode='json', exclude_none=True) if data.clarification else None
        payload = {'command': data.text}
        if data.taskId:
            payload.update(taskId=data.taskId, taskVersion=data.taskVersion, taskAction=data.taskAction)
        interrupted_ref = None
        remembered = None
        control = None
        movement = None
        catalog_mode = False
        catalog_data = legacy_list = None
        if data.recentIds:
            payload['recentIds'] = data.recentIds
        if data.previousReportId:
            payload['previousReportId'] = data.previousReportId
        if clarification:
            payload['clarification'] = clarification
        enabled = bool(os.getenv('OPENROUTER_API_KEY', '').strip())
        specialist_model = os.getenv('OPENROUTER_SPECIALIST_MODEL', '').strip()
        instruction = data.text
        draft_batch = None
        review = None
        unresolved_quote = None
        intent = None
        selection_key = None
        parse_error = None
        question = ''
        metadata = {'source': 'local'}
        trace = []
        transmit = progress
        def track(agent, label, task=None):
            frame = {'agent':agent, 'label':label}
            if task:
                frame['task'] = task
            # Record first: the saved trace keeps every step even if the browser disconnects.
            trace.append(frame)
            if task:
                transmit(agent, label, task)
            else:
                transmit(agent, label)
        progress = track
        # Copy only the active company's product names and codes. Release the DB
        # connection before a provider call, then authorize again on execution.
        progress('Coordinador', 'Verificando el acceso a la empresa')
        with company_context(company_id, actor) as ctx:
            previous = ctx.db.get(CommandResult, (company_id, actor, data.requestId))
            if previous and previous.fingerprint == payload_digest(payload):
                cached = previous.response
                for required in cached.get('interpreter', {}).get('requirements', []):
                    authorize(ctx, required)
                for operation in cached.get('interpreter', {}).get('operations', []):
                    authorize(ctx, operation)
                if cached.get('interpreter', {}).get('operation'):
                    authorize(ctx, cached['interpreter']['operation'])
                progress('Coordinador', 'Recuperando la respuesta de esta solicitud')
                return {**cached, 'pendingTasks':work.pending(ctx)} if 'pendingTasks' in cached else cached
            ref, action = work.target(ctx, data, clarification)
            remembered, replay = work.check(ctx, ref, data)
            if replay:
                # Recheck in finish() and persist the second tab's request ID under the write lock.
                control = 'replay'
            elif remembered:
                if action == 'answer' and work.interruption(data.text, remembered):
                    interrupted_ref, ref, remembered, clarification = ref, None, None, None
                else:
                    clarification = remembered.data.get('clarification')
                    if action in {'pause', 'resume', 'cancel'}:
                        control = action
            page = requested_page(data.text)
            reply = normalized(data.text).strip('¡!¿?. ,')
            yes = re.fullmatch(r'(?:si(?:[, ]+(?:por favor|porfa|quiero|crear(?:lo)?|crea(?:lo)?|retir(?:ar|alo)|quitalo|hazlo|dale|el producto|ese producto|del catalogo))*|dale|de acuerdo|confirmo|adelante|crealo|retiralo)', reply)
            no = re.fullmatch(r'(?:no(?:[, ]+(?:gracias|por ahora|mejor no))?|cancela(?:r|lo)?|dejalo(?: por ahora)?|olvidalo)', reply)
            proposal_id = (clarification or {}).get('proposalId')
            record = ctx.db.get(CommandResult, (company_id, actor, proposal_id)) if proposal_id else None
            proposal = (remembered.data.get('pendingTool') if remembered else
                        record.response.get('pendingTool') if record else None)
            if enabled and not control:
                if proposal and proposal['kind'] == 'catalog_intake':
                    catalog_data = proposal['data']
                elif (remembered and 'create' in allowed_operations(ctx)
                      and (not catalog_intake.explicit_list(data.text) or '?' in data.text)):
                    legacy_list = catalog_intake.legacy_context(ctx, remembered, data.text)
                catalog_mode = bool(catalog_data or legacy_list or catalog_intake.explicit_list(data.text))
            if proposal and proposal['kind'] == 'sale_review':
                yes = yes or re.fullmatch(r'(?:si[, ]+)?(?:registrar?|anotar?|confirmar?) (?:la |esa )?venta', reply)
            if proposal and proposal['kind'] == 'movement':
                movement = proposal['data']
            if clarification and RESUME.fullmatch(reply):
                earlier = clarification['original'].split('\nAclaración del usuario: ')[0]
                if len(split_clauses(earlier)) > 1:
                    instruction = earlier
            compound = enabled and len(split_clauses(instruction)) > 1
            if (compound or (proposal and proposal['kind'] == 'batch')) and enabled and not specialist_model:
                specialist_model = os.getenv('OPENROUTER_MODEL') or DEFAULT_MODEL
            lookup_name = search_phrase(data.text)
            stop = re.fullmatch(r'(?:dejalo|dejemoslo|cancelalo|olvidalo|lo dejamos|mejor despues)(?:\s+(?:nomas|por ahora|para (?:luego|despues|otro dia)))?(?:,?\s+lo (?:vemos|hacemos) (?:otro dia|despues))?', reply)
            if control:
                question = {'replay':'Recuperando la operación.', 'pause':'Guardé la tarea para retomarla cuando quieras.',
                            'resume': (clarification or {}).get('question'),
                            'cancel':'Cancelé la tarea pendiente.'}[control]
                metadata['outcome'] = control
            elif proposal and proposal['kind'] == 'sale_review' and (yes or no or stop):
                review = sale_preview.SaleReview(proposal['lines'], 'confirm' if yes else 'cancel', proposal_id)
            elif clarification and (no or stop):
                metadata['outcome'] = 'cancel'
                question = 'De acuerdo. Cancelé la operación pendiente.'
            elif catalog_mode:
                pass  # Keep all shared attributes together before trying single-product tools.
            elif movement and not compound:
                pass
            elif (review := sale_preview.requested(ctx, instruction, clarification)) is not None:
                pass
            elif compound:
                pass  # Delegate the whole instruction before trying single-operation shortcuts.
            elif (enabled and specialist_model and proposal and proposal['kind'] == 'batch'
                  and len(reply.split()) <= 12 and not re.search(r'\b(?:hola|gracias|quiero|ahora|mejor|cambia|registra|vende|muestra|abre|olvida|consulta)\b', reply)):
                draft_batch = proposal
            elif re.fullmatch(r'(?:ayuda|que (?:puedo|puedes) hacer(?: (?:aqui|por mi|en esta tienda))?|que herramientas (?:tengo|tienes)|en que (?:me )?puedes ayudar(?:me)?)', reply):
                metadata['outcome'] = 'help'
                question = 'Puedes elegir una acción o contarme con tus palabras qué necesitas.'
            elif proposal and proposal['kind'] == 'withdraw_select' and (
                    selected := selected_withdrawal(ctx, proposal, data.text)):
                intent = Intent('out_all', args=selected)
                selection_key = uuid5(NAMESPACE_URL, 'orvia/withdrawal-choice/' + proposal_id).hex
            elif proposal_id and yes:
                if not proposal:
                    raise HTTPException(409, 'Vuelve a buscar el producto para ver sus acciones actuales.')
                if proposal['kind'] == 'create_offer':
                    authorize(ctx, 'create')
                    metadata['productDraft'] = {'name': proposal['name']}
                    question = f'Vamos a registrar {proposal["name"]}. ¿Con cuántas unidades empiezas?'
                elif proposal['kind'] == 'archive':
                    authorize(ctx, 'product_archive')
                    cached = previous_result(ctx, data.requestId, payload)
                    if cached is not None:
                        return cached
                    item = ctx.product(proposal['id'])
                    intent = Intent('product_archive', args={'sku': item.sku, 'confirmed': True})
            elif lookup_name and 'inventory' in ctx.company.modules and (
                    not (clarification or {}).get('productDraft') or reply.startswith('busca')):
                intent = Intent('lookup', args={'name': lookup_name})
            elif page:
                authorize(ctx, page)
                intent = Intent(page)
            elif (withdrawal := requested_withdrawal(data.text, clarification)) is not None:
                authorize(ctx, 'out_all')
                intent = Intent('out_all', args=withdrawal)
            elif asks_for_catalog(data.text, clarification):
                authorize(ctx, 'catalog')
                intent = Intent('catalog')
            else:
                try:
                    local = parse_command(data.text, data.previousReportId)
                except HTTPException as error:
                    parse_error = error
                else:
                    authorize(ctx, local.kind)
                    intent = local
                    if local.product and (enabled or local.kind == 'stock'):
                        try:
                            resolve_product(ctx, local.product)
                        except HTTPException as error:
                            if error.status_code != 422:
                                raise
                            intent = Intent('lookup', args={'name': local.product}) if local.kind == 'stock' else None
            if previous:
                raise HTTPException(409, 'La solicitud ya se utilizó con datos diferentes.')
            if review is None and intent is None and not question and not clarification and 'inventory' in ctx.company.modules:
                labels = ctx.db.execute(select(Product.name, Product.sku).where(Product.company_id == company_id,
                                       active_product())).all()
                if any(reply in (normalized(name), normalized(sku)) for name, sku in labels):
                    intent = Intent('lookup', args={'name': data.text.strip('¿?!. ')})
            if review is None and intent is None and not question:
                allowed = allowed_operations(ctx)
                if not data.previousReportId and not compound and not draft_batch and 'report_export' in allowed:
                    allowed.remove('report_export')
                if not allowed:
                    raise HTTPException(403, 'No hay operaciones habilitadas en esta empresa.')
                catalog = []
                recent = []
                if 'inventory' in ctx.company.modules:
                    catalog = [dict(row) for row in ctx.db.execute(
                        select(Product.name, Product.sku).where(Product.company_id == company_id, active_product())
                        .order_by(Product.sku)).mappings()]
                if data.recentIds:
                    records = dict(ctx.db.execute(select(CommandResult.request_id, CommandResult.response).where(
                        CommandResult.company_id == company_id, CommandResult.user_id == actor,
                        CommandResult.request_id.in_(data.recentIds))).all())
                    for turn_id in data.recentIds:
                        record = records.get(turn_id, {})
                        operation = record.get('interpreter', {}).get('operation')
                        if not record or not work.visible(record, allowed):
                            continue
                        turn = {'mensaje': record.get('userMessage', '')[:500],
                                'respuesta': record.get('message', '')[:500],
                                'sku': record.get('subjectSku') if 'inventory' in ctx.company.modules else None}
                        if operation:
                            turn['operation'] = operation
                        if record.get('quote') and 'quote' in allowed:
                            turn['quote'] = record['quote']
                        recent.append(turn)
                if not catalog_mode and not compound and not draft_batch and not movement and 'quote' in allowed:
                    last = recent[-1] if recent else {}
                    subject = last.get('sku')
                    if last.get('quote'):
                        quote = last['quote']
                        subject = {'sku': quote['sku'], 'quantity': quote['quantity'], 'basis': quote.get('basis', 'sale')}
                        if quote.get('budget') is not None:
                            subject['budget_cents'] = int(Decimal(str(quote['budget'])) * 100)
                    pending = proposal.get('data') if proposal and proposal['kind'] == 'quote_request' else None
                    intent, question, quote_draft = parse_quote(data.text, catalog, subject, pending)
                    if quote_draft is not None:
                        try_model = quote_draft.pop('resolve_with_model', False)
                        if enabled and try_model:
                            unresolved_quote = (question, quote_draft)
                            question = ''
                        else:
                            metadata.update(quoteDraft=quote_draft, operation='quote')

        if catalog_mode and not question and not review and not intent:
            planned = catalog_intake.plan_catalog(
                data.text, catalog, allowed, specialist_model or os.getenv('OPENROUTER_MODEL') or DEFAULT_MODEL,
                progress, draft=catalog_data, legacy=legacy_list)
            if planned is not None:
                intent, question, metadata = planned
            elif catalog_data or legacy_list:
                # A different job is never an answer authorizing the unfinished list.
                interrupted_ref, ref, clarification = ref, None, None
        if review is None and not intent and not question and not compound and not draft_batch and not unresolved_quote:
            from .purchase_intent import interpret_purchase
            parsed = interpret_purchase(data.text, catalog, allowed, movement,
                                        model=(specialist_model or DEFAULT_MODEL) if enabled else None, recent=recent)
            if parsed is not None:
                intent, question, metadata = parsed
                metadata.setdefault('source', 'local')
                metadata.setdefault('agent', 'Inventario')
                progress('Inventario', 'Revisando los datos de la recepción y las cantidades indicadas')
            elif movement:
                metadata.update(purchaseDraft=movement, subjectSku=movement.get('sku'))
                question = clarification['question']
        if review is None and not enabled and not intent and not question:
            if parse_error:
                raise parse_error
            raise HTTPException(503, 'Se necesita una conexión de IA para continuar la aclaración.')

        # A delegated order outlives its connection: only the delivery to the browser may stop.
        if compound or draft_batch:
            transmit = continue_offline(transmit)
        if review is None and intent is None and not question:
            progress('Coordinador', 'Interpretando la instrucción con OpenRouter')
            arguments = {'recent': recent} if recent else {}
            if unresolved_quote:
                fallback_question, draft = unresolved_quote
                progress('Comercial', 'Identificando qué quieres cotizar')
                try:
                    intent, _, provider = interpret(data.text, catalog, ['quote'], clarification,
                                                     recent=recent, agent='Comercial', model=specialist_model or None)
                except HTTPException as error:
                    if error.status_code not in {502, 503, 504}:
                        raise
                    intent, provider = None, {'source': 'local'}
                if not intent or intent.kind != 'quote':
                    intent, question = None, fallback_question
                    provider.update(quoteDraft=draft, operation='quote')
                    provider.pop('outcome', None)
            elif draft_batch:
                answers = [list(a) for a in draft_batch['answers']]
                answers[draft_batch['waiting']].append(data.text)
                intent, question, provider = prepare(draft_batch['parts'], catalog, allowed, recent,
                    specialist_model, progress, {}, answers=answers, subject=draft_batch.get('subject'),
                    protected=draft_batch.get('protected'), report=draft_batch.get('report', False),
                    reset_after=draft_batch.get('resetAfter'), prepared=draft_batch.get('prepared'),
                    drafts=draft_batch.get('drafts'), preserve_prices=draft_batch.get('preservePrices', False))
                if isinstance(intent, Plan):
                    selection_key = uuid5(NAMESPACE_URL, 'orvia/batch-answer/' + proposal_id).hex
            elif specialist_model:
                intent, question, provider = interpret_team(instruction, catalog, allowed,
                    None if instruction != data.text else clarification,
                    specialist_model=specialist_model, progress=progress, **arguments)
            else:
                intent, question, provider = interpret(data.text, catalog, allowed, clarification, **arguments)
            if isinstance(intent, Intent) and intent.kind == 'report_export':
                intent = replace(intent, report_ref=data.previousReportId or '')
            metadata = {'source': 'openrouter', **provider}

        if isinstance(intent, Plan) and not (compound or draft_batch):
            transmit = continue_offline(transmit)
        with company_context(company_id, actor, write=True) as ctx:
            ctx.progress = progress
            if review:
                authorize(ctx, 'sale')
                metadata['operation'] = 'sale'
                if review.decision == 'cancel':
                    metadata['outcome'] = 'cancel'
            elif isinstance(intent, Plan):
                metadata['operations'] = [task.intent.kind for task in intent.tasks]
                for op in metadata['operations']:
                    authorize(ctx, op)
            elif intent:
                authorize(ctx, intent.kind)
                metadata['operation'] = intent.kind

            def finish():
                current, replay = work.check(ctx, ref, data)
                if replay:
                    return replay
                interrupted, _ = work.check(ctx, interrupted_ref, data)
                draft = metadata.pop('productDraft', None)
                purchase_draft = metadata.pop('purchaseDraft', None)
                quote_draft = metadata.pop('quoteDraft', None)
                subject = metadata.pop('subjectSku', None)
                pending_batch = metadata.pop('batchDraft', None)
                intake = metadata.pop('catalogDraft', None)
                if intake:
                    authorize(ctx, 'create')
                if control:
                    result = {'message': question, 'steps': []}
                    if control == 'resume':
                        result.update(clarification=current.data['clarification'], actions=current.data.get('actions', []))
                        held = current.data.get('pendingTool', {})
                        if held.get('kind') == 'catalog_intake':
                            result['catalogDraft'] = catalog_intake.public_draft(held['data']['rows'])
                elif review:
                    result = sale_preview.respond(ctx, review, data.requestId, data.text)
                elif isinstance(intent, Plan):
                    open_reader = None if reader_engine is None else lambda: company_context(company_id, actor, reader=True)
                    def perform():
                        return execute_plan(ctx, intent, selection_key or data.requestId, open_reader, data.previousReportId)
                    result = idempotent(ctx, selection_key, {'answer':data.text}, perform) if selection_key else perform()
                elif intent:
                    if selection_key:
                        result = idempotent(ctx, selection_key, intent.args, lambda: execute_intent(ctx, intent))
                    else:
                        result = execute_intent(ctx, intent)
                    if result.get('clarification'):
                        result['clarification']['original'] = data.text
                        if result.get('pendingTool'):
                            result['clarification']['proposalId'] = data.requestId
                    sku = result.get('product', {}).get('sku')
                    if not sku and intent.product:
                        sku = resolve_product(ctx, intent.product).sku
                    if sku:
                        result['subjectSku'] = sku
                    if intent.kind == 'stock':
                        result['actions'] = product_actions(ctx, resolve_product(ctx, intent.product))
                elif metadata.get('outcome') == 'help':
                    result = {'steps': [], 'message': 'Puedes elegir una acción o contarme con tus palabras qué necesitas.',
                              'actions': help_actions(allowed_operations(ctx))}
                elif metadata.get('outcome') in {'chat', 'cancel'}:
                    result = {'steps': [], 'message': question}
                    if clarification and metadata['outcome'] == 'chat':
                        result['clarification'] = {**clarification, 'question': clarification['question']}
                elif metadata.get('outcome') == 'unsupported':
                    actions = []
                    if 'inventory' in ctx.company.modules:
                        actions.append('consultar existencias')
                    if {'sales', 'finance'}.issubset(ctx.company.modules):
                        actions.append('obtener informes de ventas')
                    if 'audit' in ctx.company.modules:
                        actions.append('revisar la auditoría')
                    actions.append('ver los módulos de la empresa')
                    fallback = (f'En {ctx.company.name} puedes ' + ', '.join(actions[:-1]) +
                                (' y ' if len(actions) > 1 else '') + actions[-1] + '.')
                    result = {'steps': [], 'message': (question.strip() or fallback) + ' No se ejecutó ninguna operación.',
                              'actions': alternative_actions(data.text, allowed_operations(ctx))}
                else:
                    original = data.text
                    if clarification:
                        original = clarification['original'] + '\nAclaración del usuario: ' + data.text
                    if len(original) > 2000:
                        original = original.split('\n', 1)[0][:500] + '\n' + original[-1499:]
                    result = {'message': question, 'steps': [], 'clarification': {
                        'original': original, 'question': question,
                    }}
                    if draft:
                        result['clarification']['productDraft'] = draft
                    if purchase_draft:
                        result['pendingTool'] = {'kind':'movement', 'data':purchase_draft}
                        result['actions'] = movement_actions(purchase_draft)
                        result['clarification']['proposalId'] = data.requestId
                    if intake:
                        result['pendingTool'] = {'kind':'catalog_intake', 'data':intake}
                        result['catalogDraft'] = catalog_intake.public_draft(intake['rows'])
                        result['actions'] = catalog_intake.choices(intake)
                        result['clarification']['proposalId'] = data.requestId
                    if pending_batch:
                        result['pendingTool'] = pending_batch
                        result['clarification']['proposalId'] = data.requestId
                    if quote_draft is not None:
                        result['pendingTool'] = {'kind': 'quote_request', 'data': quote_draft}
                        result['clarification']['proposalId'] = data.requestId
                    if subject:
                        result['subjectSku'] = subject
                if result.get('clarification') and not result.get('actions'):
                    result['actions'] = clarification_actions(result['clarification']['question'], allowed_operations(ctx))
                progress('Coordinador', 'Guardando la respuesta de la operación')
                result = {**result, 'activityTrace':list(trace), 'interpreter':metadata, 'userMessage':data.text}
                return work.save(ctx, data, current, result, metadata, list(trace), action, interrupted)

            return idempotent(ctx, data.requestId, payload, finish)

    @app.get(prefix + '/conversation')
    def conversation(company_id: str, actor: str = Depends(user_id), before: str | None = None):
        with company_context(company_id, actor) as ctx:
            return history(ctx, before)

    @app.post(prefix + '/conversation/recover')
    def recover_conversation(company_id: str, turns: Annotated[list[LegacyTurn], Body(max_length=50)],
                             actor: str = Depends(user_id)):
        with company_context(company_id, actor, write=True) as ctx:
            for turn in turns:
                remember(ctx, turn, legacy=True)
        return {'ok': True}

    def chat_command(company_id, data, actor, progress=silent):
        with company_context(company_id, actor, write=True) as ctx:
            remember(ctx, data)
        try:
            result = run_command(company_id, data, actor, progress)
        except Exception as exc:
            with company_context(company_id, actor, write=True) as ctx:
                turn = remember(ctx, data)
                if turn.text == data.text:
                    turn.error = str(exc.detail)[:600] if isinstance(exc, HTTPException) else 'Se interrumpió la respuesta. Puedes reintentarlo.'
                    turn.answered_ms = millis()
            raise
        with company_context(company_id, actor, write=True) as ctx:
            turn = remember(ctx, data)
            if not turn.answered_ms or turn.error:
                turn.answered_ms, turn.error = millis(), None
        return result

    @app.post(prefix + '/commands')
    def command(company_id: str, data: Command, request: Request, actor: str = Depends(user_id)):
        if requested(request):
            return CommandStream(lambda progress: chat_command(company_id, data, actor, progress))
        return chat_command(company_id, data, actor)

    @app.post(prefix + '/products', status_code=201)
    def create_product(company_id: str, data: ProductData, actor: str = Depends(user_id)):
        with company_context(company_id, actor, write=True) as ctx:
            return product_json(add_product(ctx, data, ['Catálogo']))

    @app.patch(prefix + '/products/{product_id}')
    def update_price(company_id: str, product_id: str, data: Price, actor: str = Depends(user_id)):
        with company_context(company_id, actor, write=True) as ctx:
            ctx.allow('inventory', write=True)
            item = ctx.product(product_id)
            change_price(ctx, item, int(data.price * 100), ['Catálogo'])
            return product_json(item)

    @app.post(prefix + '/inventory')
    def inventory(company_id: str, data: Adjustment, actor: str = Depends(user_id)):
        with company_context(company_id, actor, write=True) as ctx:
            ctx.allow('inventory', write=True)
            if not data.quantity:
                raise HTTPException(422, 'El movimiento debe tener una cantidad distinta de cero.')
            return idempotent(ctx, data.requestId, {'inventory': data.model_dump(exclude={'requestId'})},
                              lambda: adjust_inventory(ctx, ctx.product(data.productId), data.quantity,
                                                       data.reason, ['Agente de inventario']))

    @app.get(prefix + '/sales/{sale_id}/receipt')
    def receipt(company_id: str, sale_id: str, actor: str = Depends(user_id)):
        with company_context(company_id, actor) as ctx:
            ctx.allow('receipts')
            sale = ctx.db.scalar(select(Sale).where(Sale.company_id == company_id, Sale.id == sale_id))
            if not sale:
                raise HTTPException(404, 'Comprobante no encontrado.')
            return {'company': ctx.company.name, 'currency': 'BOB', 'sale': sale_json(sale)}

    dist = Path(__file__).resolve().parents[1] / 'dist'
    if dist.is_dir():
        app.mount('/', StaticFiles(directory=dist, html=True), name='panel')
    return app


app = create_app()
