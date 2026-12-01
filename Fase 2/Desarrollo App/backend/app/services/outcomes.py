"""Resultado de cada conversación para los dashboards (una sola definición para todos).

Una conversación no derivada a una persona (`escalated_at` vacío) se considera:
- resuelta por el bot: el usuario o el sistema la cerró, o quedó inactiva después de que el bot respondió;
- abandonada: se marcó así, o quedó inactiva sin que el bot llegara a responder;
- en curso: el bot sigue en conversación y hubo actividad reciente.
Las derivadas se cuentan aparte (`escalated`). La inactividad se evalúa al consultar (no modifica la conversación).
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Conversation, Message


def outcome_clauses() -> dict:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=settings.CONVERSATION_INACTIVITY_MINUTES)
    last_msg = (select(func.max(Message.created_at))
                .where(Message.conversation_id == Conversation.id).correlate(Conversation).scalar_subquery())
    last_activity = func.coalesce(last_msg, Conversation.created_at)
    bot_replied = exists(select(Message.id).where(Message.conversation_id == Conversation.id,
                                                  Message.role == "bot")).correlate(Conversation)
    not_escalated = Conversation.escalated_at.is_(None)
    idle = and_(Conversation.status == "bot", not_escalated, last_activity < cutoff)
    return {
        "resolved": and_(not_escalated, or_(Conversation.status == "resolved", and_(idle, bot_replied))),
        "abandoned": and_(not_escalated, or_(Conversation.status == "abandoned", and_(idle, ~bot_replied))),
        "in_progress": and_(Conversation.status == "bot", not_escalated, ~idle),
        "escalated": Conversation.escalated_at.is_not(None),
    }


async def outcome_counts(db: AsyncSession, *where) -> dict:
    """Totales por resultado para las conversaciones que cumplen `where`."""
    c = outcome_clauses()
    row = (await db.execute(
        select(func.count(), *[func.sum(case((cl, 1), else_=0)) for cl in c.values()]).where(*where)
    )).one()
    total, *parts = row
    out = {"conversations": int(total or 0)}
    out.update({name: int(v or 0) for name, v in zip(c.keys(), parts)})
    out["resolved_pct"] = round(out["resolved"] * 100 / out["conversations"]) if out["conversations"] else 0
    return out
