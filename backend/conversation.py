from time import time_ns
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import and_, or_, select

from .agents import allowed_operations
from .models import ChatTurn, CommandResult


def millis():
    return time_ns() // 1_000_000


def remember(ctx, data, *, legacy=False):
    key = ctx.company.id, ctx.user_id, data.requestId
    turn = ctx.db.get(ChatTurn, key)
    arguments = data.model_dump(mode='json', include={'clarification', 'recentIds', 'previousReportId',
                                                     'taskId', 'taskVersion', 'taskAction'},
                                exclude_none=True, exclude_defaults=True)
    if turn:
        if legacy or (turn.text == data.text and turn.arguments == arguments):
            return turn
        if ctx.db.get(CommandResult, key):
            # The operation checks permissions before its idempotency conflict.
            return turn
        if not turn.error:
            raise HTTPException(409, 'Este mensaje ya está en curso con otro contenido.')
        # Previous clients can reuse the ID after a failed command. Keep the
        # original error in history and let the corrected attempt use that ID.
        turn.request_id = uuid4().hex
        ctx.db.flush()
    if legacy and not data.error and not ctx.db.get(CommandResult, key):
        return None
    turn = ChatTurn(company_id=key[0], user_id=key[1], request_id=key[2], text=data.text,
                    arguments=arguments, sent_ms=data.sentAt if legacy else millis(),
                    answered_ms=data.answeredAt if legacy else None, error=data.error if legacy else None)
    ctx.db.add(turn)
    return turn


def history(ctx, before=None, size=50):
    criteria = [ChatTurn.company_id == ctx.company.id, ChatTurn.user_id == ctx.user_id]
    if before:
        pivot = ctx.db.get(ChatTurn, (ctx.company.id, ctx.user_id, before))
        if not pivot:
            raise HTTPException(404, 'No se encontró el mensaje anterior en esta conversación.')
        criteria.append(or_(ChatTurn.sent_ms < pivot.sent_ms,
                            and_(ChatTurn.sent_ms == pivot.sent_ms, ChatTurn.request_id < before)))
    pairs = ctx.db.execute(select(ChatTurn, CommandResult.response).outerjoin(CommandResult, and_(
        ChatTurn.company_id == CommandResult.company_id, ChatTurn.user_id == CommandResult.user_id,
        ChatTurn.request_id == CommandResult.request_id)).where(*criteria)
        .order_by(ChatTurn.sent_ms.desc(), ChatTurn.request_id.desc()).limit(size + 1)).all()
    from .work import pending, visible
    allowed = allowed_operations(ctx)
    turns = []
    for turn, result in reversed(pairs[:size]):
        item = {'id': turn.request_id, 'text': turn.text, 'sentAt': turn.sent_ms,
                'answeredAt': turn.answered_ms, 'status': 'done' if result else 'failed'}
        item.update(turn.arguments)
        if 'clarification' in item:
            item['context'] = item.pop('clarification')
        if result:
            # Present outstanding tasks only from the authoritative list, never a past snapshot.
            if visible(result, allowed):
                item['result'] = {**result, 'pendingTasks':[]} if 'pendingTasks' in result else result
            else:
                item.pop('context', None)
                item['result'] = {'message':'El detalle requiere acceso al módulo de esta operación.', 'steps':[]}
            if item['result'].get('actions'):
                item['result'] = {**item['result'], 'actions': [a for a in item['result']['actions']
                                  if not a.get('capability') or a['capability'] in allowed]}
        else:
            item['error'] = turn.error or 'La respuesta está pendiente. Puedes reintentar este mismo mensaje.'
        turns.append(item)
    return {'turns': turns, 'before': turns[0]['id'] if len(pairs) > size else None,
            'pendingTasks': pending(ctx)}
