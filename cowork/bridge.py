"""Puente FastAPI — CLIENTE MCP por HTTP (rol de red bridge_ro). NUNCA escribe.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

Corrección al kit del profe: el puente NO importa las funciones del MCP; habla por
HTTP con el servidor MCP. Así, apagar el MCP (o MCP_ENABLED=false) bloquea de verdad:
el puente responde 503 y la base de negocio queda igual (Prueba 1, parte diferida de
la fase 2).

Flujo de /cowork/intent:
  1. MCP_ENABLED=false o MCP caído -> 503 (ninguna escritura posible).
  2. skill_router elige la SKILL.md (determinista; SLM solo si empata).
  3. El puente lee el estado de las celdas SELECCIONADAS desde los Resources del MCP
     y arma el contexto del LLM con SOLO esas celdas (Prueba 2).
  4. Según la skill, llama a una tool proponer_* del MCP (que calcula el diff y crea
     la propuesta AWAITING_HUMAN_APPROVAL). El puente no escribe nunca.
  5. Devuelve la tarjeta de diff para la UI.

/cowork/approve reenvía al MCP confirmar_propuesta (única escritura, rol líder).
"""

from __future__ import annotations

import json
import os
import re
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from cowork import skill_router
from cowork.contracts import IntentPayload
from cowork.llm_router import LLMRouter

MCP_URL_DEFAULT = os.environ.get("MCP_URL", "http://mcp:8000/mcp/")


# ---------------------------------------------------------------------------
# Gateway hacia el MCP (cliente HTTP). Abstracto para poder testear sin red.
# ---------------------------------------------------------------------------

class MCPUnavailable(Exception):
    """El MCP no está accesible (caído, red, o endpoint equivocado) -> 503."""


def _as_dict(value) -> dict:
    """Normaliza la salida de fastmcp (data estructurada o texto JSON) a dict."""
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    # CallToolResult (fastmcp): .data / .structured_content / .content[].text
    data = getattr(value, "data", None)
    if isinstance(data, dict):
        return data
    sc = getattr(value, "structured_content", None)
    if isinstance(sc, dict):
        return sc
    content = getattr(value, "content", None) or value
    if isinstance(content, list):
        for block in content:
            text = getattr(block, "text", None)
            if text:
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    return {"text": text}
    text = getattr(value, "text", None)
    if text:
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"text": text}
    return {}


class MCPGateway:
    """Cliente MCP real por HTTP (fastmcp). Una conexión por operación."""

    def __init__(self, url: str = MCP_URL_DEFAULT):
        self.url = url

    def _client(self):
        from fastmcp import Client
        return Client(self.url)

    async def read_resource(self, uri: str) -> dict:
        try:
            async with self._client() as client:
                res = await client.read_resource(uri)
        except Exception as exc:  # conexión, transporte, timeout
            raise MCPUnavailable(f"MCP inaccesible leyendo {uri}: {exc}") from exc
        if isinstance(res, list) and res:
            text = getattr(res[0], "text", None)
            if text:
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    return {"text": text}
        return _as_dict(res)

    async def read_cell(self, cell_id: str) -> dict:
        return await self.read_resource(f"analog://cells/{cell_id}")

    async def read_campaign(self, campaign_id: str) -> dict:
        return await self.read_resource(f"analog://campaigns/{campaign_id}")

    async def call_tool(self, name: str, args: dict) -> dict:
        try:
            async with self._client() as client:
                res = await client.call_tool(name, args)
        except Exception as exc:
            raise MCPUnavailable(f"MCP inaccesible llamando {name}: {exc}") from exc
        return _as_dict(res)


# ---------------------------------------------------------------------------
# App + dependencias (override en tests)
# ---------------------------------------------------------------------------

app = FastAPI(title="Analog Finder Co-Work — Puente", version="fase3")

_gateway_singleton: Optional[MCPGateway] = None
_router_singleton: Optional[LLMRouter] = None


def get_gateway() -> MCPGateway:
    global _gateway_singleton
    if _gateway_singleton is None:
        _gateway_singleton = MCPGateway()
    return _gateway_singleton


def get_router() -> LLMRouter:
    global _router_singleton
    if _router_singleton is None:
        _router_singleton = LLMRouter()
    return _router_singleton


def mcp_enabled() -> bool:
    return os.environ.get("MCP_ENABLED", "true").lower() not in ("false", "0", "no")


def _require_enabled():
    if not mcp_enabled():
        raise HTTPException(status_code=503,
                            detail="MCP deshabilitado (MCP_ENABLED=false): el puente no escribe ni opera")


class ApproveIn(BaseModel):
    proposal_id: str = Field(min_length=1)
    approved: bool
    reviewed_by: str = Field(min_length=1)
    role: str = Field(min_length=1)


# ---------------------------------------------------------------------------
# Helpers de planificación (intención -> tool del MCP)
# ---------------------------------------------------------------------------

_NUM = re.compile(r"(\d+(?:[.,]\d+)?)")


def _first_number(text: str) -> Optional[float]:
    m = _NUM.search(text or "")
    if not m:
        return None
    return float(m.group(1).replace(",", "."))


def build_llm_context(skill: str, payload: IntentPayload, cells: list[dict]) -> dict:
    """Contexto que se le pasa al LLM: SOLO las celdas seleccionadas (Prueba 2)."""
    return {
        "skill": skill,
        "human_intent": payload.human_intent,
        "current_view": payload.current_view,
        "constraints": payload.constraints,
        "cells": cells,
    }


def _plan_campaign_action(payload: IntentPayload, campaign_id: str) -> dict:
    intent = skill_router._norm(payload.human_intent)
    selected = payload.selected_ids
    proposed_by = payload.actor.user
    cons = payload.constraints or {}
    if any(k in intent for k in ("pendiente", "slope", "filtro")):
        return {"_kind": "filtro", "max_slope_deg": cons.get("max_slope_deg")
                or _first_number(payload.human_intent), "proposed_by": proposed_by}
    if any(k in intent for k in ("quita", "saca", "remov", "elimin")):
        return {"_kind": "tool", "tool": "proponer_cambio_campana",
                "args": {"campaign_id": campaign_id, "remove": selected, "proposed_by": proposed_by}}
    if any(k in intent for k in ("exclui", "descart")):
        motivo = cons.get("motivo")
        if not motivo:
            raise HTTPException(status_code=422,
                                detail="excluir requiere 'motivo' (en constraints.motivo)")
        return {"_kind": "tool", "tool": "proponer_cambio_campana",
                "args": {"campaign_id": campaign_id,
                         "exclude": [{"cell_id": c, "motivo": motivo} for c in selected],
                         "proposed_by": proposed_by}}
    # por defecto: sumar
    return {"_kind": "tool", "tool": "proponer_cambio_campana",
            "args": {"campaign_id": campaign_id, "add": selected, "proposed_by": proposed_by}}


def _audit_table(cells: list[dict], profile_slope: Optional[float]) -> list[dict]:
    """Tabla de auditoría (solo lectura) a partir de las celdas seleccionadas."""
    rows = []
    for c in cells:
        cid = c.get("cell_id")
        profiles = c.get("profiles") or []
        prof = profiles[0] if profiles else {}
        slope = prof.get("slope_mean_deg")
        flags = []
        if profile_slope is not None and isinstance(slope, (int, float)) and slope > profile_slope:
            flags.append(f"pendiente {round(float(slope),2)}° > límite {profile_slope}°")
        if prof.get("is_known_analog"):
            flags.append("análogo conocido (no sumar como candidato nuevo)")
        conf = prof.get("confidence")
        if isinstance(conf, dict) and any(v == "low" for v in conf.values()):
            flags.append("confianza baja en alguna característica")
        if not (prof.get("values")):
            flags.append("sin datos in situ")
        rows.append({"cell_id": cid, "slope_mean_deg": slope,
                     "is_known_analog": bool(prof.get("is_known_analog")),
                     "riesgos": flags or ["sin marcas"]})
    return rows


# ---------------------------------------------------------------------------
# Rutas
# ---------------------------------------------------------------------------

@app.get("/health")
async def health(gw: MCPGateway = Depends(get_gateway), router: LLMRouter = Depends(get_router)):
    reachable = False
    try:
        await gw.read_resource("analog://proposals/pending")
        reachable = True
    except MCPUnavailable:
        reachable = False
    return {"status": "ok", "mcp_enabled": mcp_enabled(), "mcp_url": gw.url,
            "mcp_reachable": reachable, "llm": router.status()}


@app.get("/cowork/campaign/{campaign_id}")
async def cowork_campaign(campaign_id: str, gw: MCPGateway = Depends(get_gateway)):
    """Solo lectura: estado actual de la campaña (campaña, perfil e ítems) desde el
    Resource del MCP, para que el panel pinte la lista corta. No escribe."""
    _require_enabled()
    try:
        data = await gw.read_campaign(campaign_id)
    except MCPUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    if isinstance(data, dict) and data.get("error"):
        raise HTTPException(status_code=404, detail=data["error"])
    return data


@app.post("/cowork/intent")
async def cowork_intent(payload: IntentPayload,
                        gw: MCPGateway = Depends(get_gateway),
                        router: LLMRouter = Depends(get_router)):
    _require_enabled()

    # (2) elegir skill (determinista; SLM solo si empata). Nunca bloquea el event loop.
    route = await run_in_threadpool(skill_router.route, payload.human_intent,
                                    payload.current_view, router)

    # (3) leer SOLO las celdas seleccionadas desde los Resources del MCP.
    try:
        cells = [await gw.read_cell(cid) for cid in payload.selected_ids]
    except MCPUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    llm_context = build_llm_context(route.skill, payload, cells)

    # razonamiento del LLM sobre SOLO esas celdas (no bloquea el event loop).
    reasoning = await run_in_threadpool(router.reason, llm_context)

    base = {
        "skill_loaded": route.skill,
        "route_reason": route.reason,
        "used_slm": route.used_slm,
        "provider_used": reasoning.provider,
        "model_used": reasoning.model,
        "llm_cells": [c.get("cell_id") for c in cells],
        "reasoning": reasoning.text,
    }

    # skill no implementada (esqueleto): no ejecuta nada.
    if not route.implemented:
        return {"ui_component": "SKELETON", "implemented": False,
                "message": "skill en diseño; la tool no está implementada (fuera de alcance de la Entrega 2)",
                **base}

    # skill de solo lectura (auditar_candidatos): tabla, sin tool de escritura.
    if route.read_only or not route.tools:
        profile_slope = None
        cons = payload.constraints or {}
        if cons.get("campaign_id"):
            try:
                camp = await gw.read_campaign(cons["campaign_id"])
                profile_slope = ((camp.get("profile") or {}).get("hard_filters") or {}).get("max_slope_deg")
            except MCPUnavailable as exc:
                raise HTTPException(status_code=503, detail=str(exc))
        return {"ui_component": "AUDIT_TABLE",
                "tabla": _audit_table(cells, profile_slope),
                "sugerencia": "para cambiar la campaña, usá planificar_campana (requiere aprobación del líder)",
                **base}

    # skills de escritura: arman la tool proponer_* y la llaman por HTTP.
    cons = payload.constraints or {}
    if route.skill == "curar_interpretacion":
        target_id = cons.get("target_id")
        if not target_id:
            raise HTTPException(status_code=422, detail="curar_interpretacion requiere constraints.target_id")
        if not payload.selected_ids:
            raise HTTPException(status_code=422, detail="curar_interpretacion requiere una celda seleccionada")
        tool, args = "proponer_interpretacion", {
            "cell_id": payload.selected_ids[0], "target_id": target_id, "proposed_by": payload.actor.user}
    else:  # planificar_campana
        campaign_id = cons.get("campaign_id")
        if not campaign_id:
            raise HTTPException(status_code=422, detail="planificar_campana requiere constraints.campaign_id")
        plan = _plan_campaign_action(payload, campaign_id)
        if plan["_kind"] == "filtro":
            if plan["max_slope_deg"] is None:
                raise HTTPException(status_code=422, detail="aplicar pendiente requiere un valor (grados)")
            try:
                camp = await gw.read_campaign(campaign_id)
            except MCPUnavailable as exc:
                raise HTTPException(status_code=503, detail=str(exc))
            profile_id = (camp.get("campaign") or {}).get("profile_id")
            if not profile_id:
                raise HTTPException(status_code=422, detail=f"campaña sin perfil: {campaign_id}")
            tool, args = "proponer_filtro_perfil", {
                "profile_id": profile_id, "max_slope_deg": plan["max_slope_deg"],
                "proposed_by": payload.actor.user}
        else:
            tool, args = plan["tool"], plan["args"]

    try:
        result = await gw.call_tool(tool, args)
    except MCPUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    # el MCP devolvió un error de negocio/validación (no es una propuesta)
    if isinstance(result, dict) and result.get("error"):
        detail = result["error"]
        if "deshabilitado" in detail.lower():
            raise HTTPException(status_code=503, detail=detail)
        raise HTTPException(status_code=422, detail=detail)

    return {"ui_component": "HITL_DIFF_CARD", "tool_called": tool,
            "proposal": result, **base}


@app.post("/cowork/approve")
async def cowork_approve(body: ApproveIn, gw: MCPGateway = Depends(get_gateway)):
    _require_enabled()
    try:
        result = await gw.call_tool("confirmar_propuesta", {
            "proposal_id": body.proposal_id, "approved": body.approved,
            "reviewed_by": body.reviewed_by, "role": body.role})
    except MCPUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    if isinstance(result, dict) and result.get("error"):
        detail = result["error"]
        if "deshabilitado" in detail.lower():
            raise HTTPException(status_code=503, detail=detail)
        raise HTTPException(status_code=422, detail=detail)
    return result
