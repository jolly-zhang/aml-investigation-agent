from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.agent import run_investigation
from app.config import ConfigError, load_settings
from app.db import connect, disconnect, pool
from app.events import format_sse, to_jsonable
from app.pdf_report import MissingFont, render_investigation_pdf


class InvestigateIn(BaseModel):
    alert_id: str


_guard = asyncio.Lock()
_active = False


def _load_payload(value):
    if isinstance(value, str):
        return json.loads(value)
    return value


def _stamp(value: datetime | None) -> str:
    moment = value or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S")


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


async def probe_llm(settings) -> bool:
    url = settings.llm_base_url.rstrip("/") + "/models"
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(
                url,
                headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            )
        return response.status_code == 200
    except Exception:
        return False


def create_app(settings):
    app = FastAPI()

    if settings.debug_direct_api:
        # DEBUG_DIRECT_API：仅便于 curl 直连调试。页面走 BFF，默认保持关闭。
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_body(_request: Request, _exc: RequestValidationError):
        return JSONResponse(status_code=400, content={"detail": "入参非法"})

    @app.on_event("startup")
    async def startup():
        await connect(settings.database_url)

    @app.on_event("shutdown")
    async def shutdown():
        await disconnect()

    @app.get("/health")
    async def health():
        db_status = "error"
        try:
            async with pool().acquire() as conn:
                await conn.fetchval("SELECT 1")
            db_status = "ok"
        except Exception:
            db_status = "error"
        return {
            "db": db_status,
            "llm": {
                "base_url": settings.llm_base_url,
                "model": settings.llm_model,
                "tools_supported": await probe_llm(settings),
            },
        }

    @app.get("/alerts")
    async def list_alerts():
        async with pool().acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT alert_id, customer_id, customer_name, amount, currency, rule, status
                FROM alerts
                ORDER BY alert_id
                """
            )
        return [to_jsonable(dict(row)) for row in rows]

    @app.post("/investigate")
    async def investigate(body: InvestigateIn, request: Request):
        global _active
        async with pool().acquire() as conn:
            exists = await conn.fetchval("SELECT 1 FROM alerts WHERE alert_id = $1", body.alert_id)
        if not exists:
            raise HTTPException(status_code=404, detail="预警不存在")
        async with _guard:
            if _active:
                raise HTTPException(status_code=409, detail="已有调查进行中，请先取消或等待完成")
            _active = True

        async def stream():
            global _active
            try:
                async with pool().acquire() as conn:

                    async def disconnected() -> bool:
                        return await request.is_disconnected()

                    async for event in run_investigation(conn, settings, body.alert_id, disconnected):
                        yield format_sse(event)
            finally:
                async with _guard:
                    _active = False

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/investigations/{investigation_id}/export")
    async def export_investigation(investigation_id: str, export_format: str = Query("json", alias="format")):
        async with pool().acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT investigation_id, alert_id, status, decision, reason, started_at, finished_at
                FROM investigations
                WHERE investigation_id = $1
                """,
                investigation_id,
            )
            if row is None:
                raise HTTPException(status_code=404, detail="记录不存在")
            stored = await conn.fetch(
                """
                SELECT seq, event_type, payload, prev_hash, event_hash, created_at
                FROM step_events
                WHERE investigation_id = $1
                ORDER BY seq
                """,
                investigation_id,
            )
        events = []
        conclusion = None
        evidence_index = []
        steps_used = 0
        for item in stored:
            payload = _load_payload(item["payload"])
            if payload.get("type") == "conclusion":
                conclusion = payload
            if payload.get("type") == "tool_result":
                steps_used += 1
                for evidence in (payload.get("evidence") or {}).get("items") or []:
                    evidence_id = evidence.get("evidence_id")
                    if evidence_id:
                        evidence_index.append(evidence_id)
            events.append(
                {
                    "seq": item["seq"],
                    "event_type": item["event_type"],
                    "payload": payload,
                    "prev_hash": item["prev_hash"],
                    "event_hash": item["event_hash"],
                    "created_at": _iso(item["created_at"]),
                }
            )
        body = {
            "investigation_id": row["investigation_id"],
            "alert_id": row["alert_id"],
            "status": row["status"],
            "started_at": _iso(row["started_at"]),
            "finished_at": _iso(row["finished_at"]),
            "decision": conclusion["decision"] if conclusion else row["decision"],
            "reason": conclusion["reason"] if conclusion else row["reason"],
            "claims": conclusion["claims"] if conclusion else None,
            "evidence_refs": conclusion["evidence_refs"] if conclusion else None,
            "steps_used": conclusion["steps_used"] if conclusion else steps_used,
            "evidence_index": evidence_index,
            "events": events,
        }
        stamp = _stamp(row["finished_at"])
        if export_format == "pdf":
            try:
                content = render_investigation_pdf(body)
            except MissingFont as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            filename = f"aml-investigation_{row['alert_id']}_{stamp}.pdf"
            return Response(
                content=content,
                media_type="application/pdf",
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )
        if export_format != "json":
            raise HTTPException(status_code=400, detail="format 只能是 json 或 pdf")
        filename = f"aml-investigation_{row['alert_id']}_{stamp}.json"
        return Response(
            content=json.dumps(body, ensure_ascii=False, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    return app


def _bootstrap():
    try:
        return load_settings()
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)


app = create_app(_bootstrap())
