"""Agent view of retail hotline phone calls, and Prometheus metrics for the hotline.

* ``GET /api/v1/agent/phone-calls``: recent calls for the agent dashboard (AGENT
  session). Callers appear only as masked numbers; transcripts are not stored.
* ``GET /api/v1/agent/phone-calls/{id}``: one call's timeline (intents, keypad
  steps by purpose and digit count only, actions with receipt digests, cost).
* ``GET /api/v1/metrics``: Prometheus text for addresses in METRICS_ALLOWED_IPS
  (default loopback). Aggregated from the database at scrape time, so every
  Resolve process reports the same numbers.
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest
from prometheus_client.core import GaugeMetricFamily
from sqlalchemy import text

from .auth import AGENT_COOKIE, ResolveError, authenticated_context

_CALL_COLUMNS = """
    SELECT c.id,c.call_id,c.caller_masked,c.dialed_number,c.language,c.identity_state,c.created_at,
           c.ended_at,c.disposition,c.duration_seconds,c.cost_lkr_cents,c.price_version,
           (SELECT count(*) FROM resolve.phone_events e WHERE e.phone_call_id=c.id AND e.kind='SPEECH') AS turns,
           (SELECT array_agg(DISTINCT e.intent) FROM resolve.phone_events e
             WHERE e.phone_call_id=c.id AND e.kind='SPEECH') AS intents,
           (SELECT a.status FROM resolve.retail_actions a WHERE a.phone_call_id=c.id
             ORDER BY a.created_at DESC LIMIT 1) AS action_status
    FROM resolve.phone_calls c
"""


def _engine(request: Request):
    engine = getattr(request.app.state.database, "engine", None)
    if engine is None:
        raise ResolveError(503, "DEPENDENCY_UNAVAILABLE", "Storage is unavailable", True)
    return engine


def _shape(row) -> dict[str, Any]:
    data = dict(row)
    return {**data, "id": str(data["id"]), "call_id": str(data["call_id"]),
            "intents": [i for i in (data["intents"] or []) if i], "active": data["ended_at"] is None,
            "created_at": data["created_at"].isoformat(),
            "ended_at": data["ended_at"].isoformat() if data["ended_at"] else None}


def list_calls(engine, limit: int) -> list[dict[str, Any]]:
    with engine.connect() as connection:
        rows = connection.execute(text(_CALL_COLUMNS + " ORDER BY c.created_at DESC LIMIT :limit"),
                                  {"limit": limit}).mappings().all()
    return [_shape(r) for r in rows]


def call_detail(engine, call_id: UUID) -> dict[str, Any] | None:
    with engine.connect() as connection:
        row = connection.execute(text(_CALL_COLUMNS + " WHERE c.id=:id"), {"id": call_id}).mappings().one_or_none()
        if row is None:
            return None
        events = connection.execute(text(
            "SELECT kind,intent,detail,created_at FROM resolve.phone_events WHERE phone_call_id=:id ORDER BY created_at"),
            {"id": call_id}).mappings().all()
        actions = connection.execute(text("""
            SELECT id,action_type,status,consequences,created_at,decided_at,completed_at,receipt_digest,error_code
            FROM resolve.retail_actions WHERE phone_call_id=:id ORDER BY created_at"""), {"id": call_id}).mappings().all()
    return {**_shape(row),
            "timeline": [{"kind": e["kind"], "intent": e["intent"], "detail": e["detail"],
                          "at": e["created_at"].isoformat()} for e in events],
            "actions": [{k: (str(v) if k == "id" else v.isoformat() if isinstance(v, datetime) else v)
                         for k, v in a.items()} for a in actions]}


class HotlineCollector:
    """Database-backed gauges over the last 24 hours."""

    def __init__(self, engine) -> None:
        self._engine = engine

    def collect(self):
        since = datetime.now(UTC) - timedelta(hours=24)
        queries = (
            ("hotline_calls_24h", "Phone calls in the last 24 h by disposition", "disposition",
             "SELECT COALESCE(split_part(disposition, ':', 1), 'active'), count(*) FROM resolve.phone_calls "
             "WHERE created_at > :since GROUP BY 1"),
            ("hotline_identity_24h", "Phone calls in the last 24 h by identity state", "state",
             "SELECT identity_state, count(*) FROM resolve.phone_calls WHERE created_at > :since GROUP BY 1"),
            ("hotline_actions_24h", "Retail actions in the last 24 h by status", "status",
             "SELECT status, count(*) FROM resolve.retail_actions WHERE created_at > :since GROUP BY 1"),
            ("hotline_identity_failures_24h", "Failed identity checks in the last 24 h", "reason",
             "SELECT reason, count(*) FROM resolve.retail_identity_failures WHERE created_at > :since GROUP BY 1"),
        )
        with self._engine.connect() as connection:
            for name, help_text, label, sql in queries:
                family = GaugeMetricFamily(name, help_text, labels=[label])
                for key, count in connection.execute(text(sql), {"since": since}).all():
                    family.add_metric([str(key)], float(count))
                yield family
            total, mean, seconds, active = connection.execute(text(
                "SELECT COALESCE(sum(cost_lkr_cents), 0), COALESCE(avg(cost_lkr_cents), 0), "
                "COALESCE(avg(duration_seconds), 0), count(*) FILTER (WHERE ended_at IS NULL) "
                "FROM resolve.phone_calls WHERE created_at > :since"), {"since": since}).one()
        yield GaugeMetricFamily("hotline_cost_lkr_24h", "Model cost of calls in the last 24 h, LKR", value=float(total) / 100)
        yield GaugeMetricFamily("hotline_cost_per_call_lkr_24h", "Mean model cost per call, LKR", value=float(mean) / 100)
        yield GaugeMetricFamily("hotline_call_seconds_mean_24h", "Mean call duration, seconds", value=float(seconds))
        yield GaugeMetricFamily("hotline_active_calls", "Calls not yet ended", value=float(active))


def build_phone_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/agent/phone-calls", tags=["Agent"])
    async def list_phone_calls(request: Request, limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
        authenticated_context(request, cookie_name=AGENT_COOKIE, allowed_roles={"AGENT"})
        return {"items": await asyncio.to_thread(list_calls, _engine(request), limit)}

    @router.get("/agent/phone-calls/{call_id}", tags=["Agent"])
    async def phone_call_detail(call_id: UUID, request: Request) -> dict[str, Any]:
        authenticated_context(request, cookie_name=AGENT_COOKIE, allowed_roles={"AGENT"})
        detail = await asyncio.to_thread(call_detail, _engine(request), call_id)
        if detail is None:
            raise ResolveError(404, "NOT_FOUND", "Phone call was not found")
        return detail

    @router.get("/metrics", include_in_schema=False)
    async def metrics(request: Request) -> Response:
        allowed = [ipaddress.ip_network(v.strip(), strict=False)
                   for v in os.getenv("METRICS_ALLOWED_IPS", "127.0.0.1/32,::1/128").split(",") if v.strip()]
        try:
            client = ipaddress.ip_address(request.client.host if request.client else "")
        except ValueError:
            raise ResolveError(403, "FORBIDDEN", "Metrics are restricted") from None
        if not any(client in network for network in allowed):
            raise ResolveError(403, "FORBIDDEN", "Metrics are restricted")
        registry = CollectorRegistry()
        registry.register(HotlineCollector(_engine(request)))
        return Response(await asyncio.to_thread(generate_latest, registry), media_type=CONTENT_TYPE_LATEST)

    return router
