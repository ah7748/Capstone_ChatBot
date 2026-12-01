"""Resultado de las conversaciones en los dashboards: resuelta / abandonada / en curso / derivada."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.config import settings
from app.db.session import SessionLocal
from app.models import Conversation, Message, Tenant
from app.services.outcomes import outcome_counts

MIN = settings.CONVERSATION_INACTIVITY_MINUTES


async def _crear(db, tenant_id, *, status="bot", escalated=False, mensajes=(), hace_min=0, chat_type="technical"):
    t0 = datetime.now(timezone.utc) - timedelta(minutes=hace_min)
    c = Conversation(tenant_id=tenant_id, status=status, chat_type=chat_type, created_at=t0,
                     escalated_at=t0 if escalated else None)
    db.add(c)
    await db.flush()
    for i, rol in enumerate(mensajes):
        db.add(Message(conversation_id=c.id, role=rol, content="x", created_at=t0 + timedelta(seconds=i)))
    return c


async def test_clasifica_cada_conversacion_segun_su_resultado(seed):
    async with SessionLocal() as db:
        tid = (await db.execute(select(Tenant.id).where(Tenant.slug == "wellq"))).scalar_one()
        ct = "outcome"                         # tipo propio: aísla estos datos del resto de la suite
        viejo = MIN + 5
        await _crear(db, tid, status="resolved", mensajes=["user", "bot"], chat_type=ct)             # cerrada
        await _crear(db, tid, status="bot", mensajes=["user", "bot"], hace_min=viejo, chat_type=ct)  # inactiva tras respuesta
        await _crear(db, tid, status="bot", mensajes=["user"], hace_min=viejo, chat_type=ct)         # inactiva sin respuesta
        await _crear(db, tid, status="abandoned", chat_type=ct)                                      # marcada abandonada
        await _crear(db, tid, status="bot", mensajes=["user", "bot"], chat_type=ct)                  # reciente
        await _crear(db, tid, status="live", escalated=True, mensajes=["user", "agent"], chat_type=ct)
        await _crear(db, tid, status="resolved", escalated=True, mensajes=["user", "agent"], chat_type=ct)
        await db.commit()
        oc = await outcome_counts(db, Conversation.tenant_id == tid, Conversation.chat_type == ct)

    assert oc["conversations"] == 7
    assert oc["resolved"] == 2          # cerrada + inactiva tras respuesta (la derivada resuelta NO cuenta)
    assert oc["abandoned"] == 2         # inactiva sin respuesta + marcada
    assert oc["in_progress"] == 1
    assert oc["escalated"] == 2
    assert oc["resolved_pct"] == round(2 * 100 / 7)


async def test_los_dashboards_exponen_el_desglose(client, seed):
    from tests.conftest import login
    h, _ = await login(client, "max@wellq.co.uk")
    d = (await client.get("/api/v1/company/dashboard?period=30d", headers=h)).json()["kpis"]
    assert set(d["outcomes"]) == {"resolved", "abandoned", "in_progress", "escalated"}
    r, _ = await login(client, "root@alloxentric.com")
    p = (await client.get("/api/v1/platform/dashboard?period=30d", headers=r)).json()
    assert set(p["kpis"]["outcomes"]) == {"resolved", "abandoned", "in_progress", "escalated"}
    det = await client.get("/api/v1/company/dashboard/detail?metric=resolved", headers=h)
    assert det.status_code == 200
