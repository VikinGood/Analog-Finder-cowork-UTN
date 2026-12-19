#!/usr/bin/env python3
"""Demo por API de la fase 3: intención -> skill -> propuesta -> aprobación.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

Ejercita el puente FastAPI por HTTP (cliente MCP), que es la parada de la fase 3:
  1. /health                         -> estado del MCP y del motor LLM.
  2. /cowork/intent  (auditar)       -> skill de solo lectura, tabla de riesgos.
  3. /cowork/intent  (sumar)         -> planificar_campana -> propuesta con diff.
  4. /cowork/approve (líder)         -> confirmar_propuesta -> COMMITTED.
  5. /cowork/approve (autoaprobación)-> rechazada (revisor = proponente).

Necesita: mcp y bridge arriba y la campaña demo sembrada (seed_demo_campaign.py).
Elige dos celdas reales mars_base leyendo un Resource del MCP vía el puente no es
posible (no expone celdas sueltas), así que toma los IDs de las variables de entorno
DEMO_CELL_A / DEMO_CELL_B si están, o usa dos pasados por argumento.

Correr dentro del contenedor del puente:
    docker compose --profile cowork exec -e BRIDGE_URL=http://localhost:8000 \
        bridge python /repo/cowork/demo/demo_api.py E_<idA> E_<idB>
"""
from __future__ import annotations

import json
import os
import sys

import httpx

BRIDGE = os.environ.get("BRIDGE_URL", "http://localhost:8000")
CAMPAIGN = os.environ.get("DEMO_CAMPAIGN", "CMP-001")


def _show(title: str, resp: httpx.Response) -> dict:
    print(f"\n=== {title}  [HTTP {resp.status_code}] ===")
    try:
        body = resp.json()
        print(json.dumps(body, ensure_ascii=False, indent=2)[:1600])
        return body
    except Exception:
        print(resp.text[:1600])
        return {}


def main(argv: list[str]) -> int:
    cell_a = argv[0] if len(argv) > 0 else os.environ.get("DEMO_CELL_A")
    cell_b = argv[1] if len(argv) > 1 else os.environ.get("DEMO_CELL_B")
    if not cell_a or not cell_b:
        print("uso: demo_api.py <cell_id_A> <cell_id_B>  (celdas reales mars_base)", file=sys.stderr)
        return 2

    with httpx.Client(base_url=BRIDGE, timeout=60.0) as c:
        _show("1. /health", c.get("/health"))

        _show("2. intent: auditar (solo lectura)", c.post("/cowork/intent", json={
            "selected_ids": [cell_a, cell_b], "current_view": "mapa_candidatos",
            "human_intent": "compará estos candidatos, ¿qué riesgos hay?",
            "constraints": {"campaign_id": CAMPAIGN},
            "actor": {"user": "analista1", "role": "analista"}}))

        prop = _show("3. intent: sumar a la campaña (planificar_campana)", c.post("/cowork/intent", json={
            "selected_ids": [cell_a, cell_b], "current_view": "mapa_candidatos",
            "human_intent": "sumá estas celdas a la campaña",
            "constraints": {"campaign_id": CAMPAIGN},
            "actor": {"user": "analista1", "role": "analista"}}))
        proposal_id = (prop.get("proposal") or {}).get("proposal_id")
        if not proposal_id:
            print("no se obtuvo proposal_id; ¿sembraste la campaña demo?", file=sys.stderr)
            return 1

        _show("4a. approve: autoaprobación (debe rechazarse)", c.post("/cowork/approve", json={
            "proposal_id": proposal_id, "approved": True,
            "reviewed_by": "analista1", "role": "analista"}))

        _show("4b. approve: líder aprueba (COMMITTED)", c.post("/cowork/approve", json={
            "proposal_id": proposal_id, "approved": True,
            "reviewed_by": "lider1", "role": "lider"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
