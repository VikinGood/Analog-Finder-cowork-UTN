"""Prueba 1 (parte diferida de la fase 2) — 503 del puente.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

- MCP_ENABLED=false  -> el puente responde 503 y NO intenta ninguna tool (no escribe).
- MCP caído (el gateway no conecta) -> el puente responde 503 y NO escribe.
- Lo mismo para /cowork/approve (la única ruta que dispararía la escritura del MCP).

El conteo de filas antes = después se prueba a nivel base en la fase 2
(test_prueba1.py). Aquí se prueba que el puente nunca llega a llamar una escritura.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from cowork import bridge
from cowork.bridge import MCPUnavailable


class RecordingGateway:
    """Gateway que registra llamadas; opcionalmente simula el MCP caído."""
    def __init__(self, down: bool = False):
        self.down = down
        self.read_cells: list[str] = []
        self.tool_calls: list[tuple[str, dict]] = []
        self.url = "fake://mcp"

    async def read_cell(self, cell_id: str) -> dict:
        if self.down:
            raise MCPUnavailable("contenedor MCP caído (simulado)")
        self.read_cells.append(cell_id)
        return {"cell_id": cell_id, "profiles": [{"slope_mean_deg": 5.0}]}

    async def read_campaign(self, campaign_id: str) -> dict:
        if self.down:
            raise MCPUnavailable("contenedor MCP caído (simulado)")
        return {"campaign": {"campaign_id": campaign_id, "profile_id": "mars_base"}}

    async def read_resource(self, uri: str) -> dict:
        if self.down:
            raise MCPUnavailable("contenedor MCP caído (simulado)")
        return {}

    async def call_tool(self, name: str, args: dict) -> dict:
        if self.down:
            raise MCPUnavailable("contenedor MCP caído (simulado)")
        self.tool_calls.append((name, args))
        return {"proposal_id": "HITL-X", "status": "AWAITING_HUMAN_APPROVAL"}


class _StubRouter:
    def reason(self, ctx):
        from cowork.llm_router import LLMResult
        return LLMResult(text="ok", provider="stub", model="stub")

    def status(self):
        return {"providers": [], "primary": "none"}

    def choose_skill(self, *a, **k):
        return None


def _mk_client(gw):
    bridge.app.dependency_overrides[bridge.get_gateway] = lambda: gw
    bridge.app.dependency_overrides[bridge.get_router] = lambda: _StubRouter()
    return TestClient(bridge.app)


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    bridge.app.dependency_overrides.clear()


INTENT_BODY = {
    "selected_ids": ["E_A", "E_B"],
    "current_view": "mapa_candidatos",
    "human_intent": "sumá estas a la campaña",
    "constraints": {"campaign_id": "CMP-1"},
    "actor": {"user": "analista1", "role": "analista"},
}
APPROVE_BODY = {"proposal_id": "HITL-X", "approved": True, "reviewed_by": "lider1", "role": "lider"}


def test_503_con_flag_apagado(monkeypatch):
    monkeypatch.setenv("MCP_ENABLED", "false")
    gw = RecordingGateway(down=False)   # el MCP está vivo, pero el flag lo apaga
    client = _mk_client(gw)
    resp = client.post("/cowork/intent", json=INTENT_BODY)
    assert resp.status_code == 503
    assert "MCP_ENABLED" in resp.json()["detail"] or "deshabilitado" in resp.json()["detail"].lower()
    # el puente ni siquiera leyó celdas ni intentó una tool
    assert gw.read_cells == []
    assert gw.tool_calls == []


def test_503_con_mcp_caido(monkeypatch):
    monkeypatch.setenv("MCP_ENABLED", "true")
    gw = RecordingGateway(down=True)
    client = _mk_client(gw)
    resp = client.post("/cowork/intent", json=INTENT_BODY)
    assert resp.status_code == 503
    # nunca se llegó a una escritura
    assert gw.tool_calls == []


def test_approve_503_con_flag_apagado(monkeypatch):
    monkeypatch.setenv("MCP_ENABLED", "false")
    gw = RecordingGateway(down=False)
    client = _mk_client(gw)
    resp = client.post("/cowork/approve", json=APPROVE_BODY)
    assert resp.status_code == 503
    assert gw.tool_calls == []   # la única escritura (confirmar_propuesta) no se intentó


def test_approve_503_con_mcp_caido(monkeypatch):
    monkeypatch.setenv("MCP_ENABLED", "true")
    gw = RecordingGateway(down=True)
    client = _mk_client(gw)
    resp = client.post("/cowork/approve", json=APPROVE_BODY)
    assert resp.status_code == 503
    assert gw.tool_calls == []


def test_get_campaign_503_con_flag_apagado(monkeypatch):
    monkeypatch.setenv("MCP_ENABLED", "false")
    gw = RecordingGateway(down=False)
    client = _mk_client(gw)
    resp = client.get("/cowork/campaign/CMP-1")
    assert resp.status_code == 503


def test_get_campaign_503_con_mcp_caido(monkeypatch):
    monkeypatch.setenv("MCP_ENABLED", "true")
    gw = RecordingGateway(down=True)
    client = _mk_client(gw)
    resp = client.get("/cowork/campaign/CMP-1")
    assert resp.status_code == 503


def test_health_reporta_estado(monkeypatch):
    monkeypatch.setenv("MCP_ENABLED", "true")
    gw = RecordingGateway(down=False)
    client = _mk_client(gw)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["mcp_enabled"] is True
    assert body["mcp_reachable"] is True
