"""Prueba 2 — Selección + skill (entregable principal de la fase 3).

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

- El router acierta la skill para 6 intenciones (determinista, sin tokens).
- La misma selección con intenciones distintas carga skills distintas.
- El prompt que arma el puente para el LLM contiene SOLO los IDs seleccionados.
- Desempate: si ninguna regla coincide, se consulta al SLM (aquí, stub) y, sin SLM,
  cae a la skill de solo lectura (auditar_candidatos), que nunca escribe.

No necesita base ni LLM reales: gateway MCP y llm_router se inyectan como stubs.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from cowork import bridge, skill_router
from cowork.llm_router import LLMResult


# ---------------------------------------------------------------------------
# Router determinista (pura, sin red)
# ---------------------------------------------------------------------------

CASES_6 = [
    ("sumá estas celdas a la campaña", "mapa_candidatos", "planificar_campana"),
    ("aplicá pendiente máxima de 15 grados", "campana", "planificar_campana"),
    ("regenerá la interpretación del sitio", "ficha_sitio", "curar_interpretacion"),
    ("publicá la ficha", "catalogo", "curar_interpretacion"),
    ("compará estos candidatos, ¿qué riesgos hay?", "mapa_candidatos", "auditar_candidatos"),
    ("cargué una muestra de campo", "ficha_sitio", "registrar_nota_campo"),
]


@pytest.mark.parametrize("intent,view,expected", CASES_6)
def test_router_acierta_6_intenciones(intent, view, expected):
    r = skill_router.route(intent, view, llm_router=None)
    assert r.skill == expected
    assert r.used_slm is False  # las 6 se resuelven por regla determinista


def test_misma_seleccion_distintas_skills():
    # mismo selected_ids, 3 intenciones distintas -> 3 skills distintas
    casos = [
        ("sumá estas a la campaña", "mapa_candidatos"),
        ("auditá estos candidatos", "mapa_candidatos"),
        ("regenerá la interpretación", "ficha_sitio"),
    ]
    skills = {skill_router.route(i, v).skill for i, v in casos}
    assert skills == {"planificar_campana", "auditar_candidatos", "curar_interpretacion"}


class _StubSLM:
    """llm_router mínimo para el desempate."""
    def __init__(self, pick=None):
        self.pick = pick
        self.asked = False

    def choose_skill(self, intent, view, options):
        self.asked = True
        return (self.pick, "ollama-stub") if self.pick else None


def test_desempate_sin_slm_cae_a_solo_lectura():
    # intención sin disparador conocido -> sin SLM -> default solo-lectura (nunca escribe)
    r = skill_router.route("hacé algo con esto", "mapa_candidatos", llm_router=None)
    assert r.read_only is True
    assert r.skill == "auditar_candidatos"


def test_desempate_consulta_al_slm():
    stub = _StubSLM(pick="curar_interpretacion")
    r = skill_router.route("hacé algo con esto", "ficha_sitio", llm_router=stub)
    assert stub.asked is True
    assert r.used_slm is True
    assert r.skill == "curar_interpretacion"


# ---------------------------------------------------------------------------
# El prompt del LLM lleva SOLO las celdas seleccionadas (vía el puente)
# ---------------------------------------------------------------------------

class FakeGateway:
    """Gateway MCP de prueba: devuelve celdas y registra lo que se le pide."""
    def __init__(self):
        self.read_cells: list[str] = []
        self.tool_calls: list[tuple[str, dict]] = []
        self.campaign = {"campaign": {"campaign_id": "CMP-1", "profile_id": "mars_base", "version": 1},
                         "profile": {"profile_id": "mars_base", "hard_filters": {"max_slope_deg": 12}},
                         "items": []}
        self.url = "fake://mcp"

    async def read_cell(self, cell_id: str) -> dict:
        self.read_cells.append(cell_id)
        return {"cell_id": cell_id, "profiles": [
            {"body": "mars", "mission_type": "base", "slope_mean_deg": 6.0,
             "is_known_analog": False, "values": {"x": 1}, "confidence": {}}]}

    async def read_campaign(self, campaign_id: str) -> dict:
        return self.campaign

    async def read_resource(self, uri: str) -> dict:
        return {}

    async def call_tool(self, name: str, args: dict) -> dict:
        self.tool_calls.append((name, args))
        return {"proposal_id": "HITL-FAKE123", "status": "AWAITING_HUMAN_APPROVAL",
                "skill": "planificar_campana", "tool": name, "diffs": []}


class FakeRouter:
    """llm_router de prueba: captura el contexto que recibe (solo celdas seleccionadas)."""
    def __init__(self):
        self.last_context = None

    def reason(self, llm_context: dict) -> LLMResult:
        self.last_context = llm_context
        return LLMResult(text="razonamiento de prueba", provider="fake", model="fake-1")

    def status(self) -> dict:
        return {"providers": ["fake"], "primary": "fake"}

    def choose_skill(self, *a, **k):
        return None


@pytest.fixture
def client_fakes(monkeypatch):
    monkeypatch.setenv("MCP_ENABLED", "true")
    gw, router = FakeGateway(), FakeRouter()
    bridge.app.dependency_overrides[bridge.get_gateway] = lambda: gw
    bridge.app.dependency_overrides[bridge.get_router] = lambda: router
    yield TestClient(bridge.app), gw, router
    bridge.app.dependency_overrides.clear()


def test_prompt_solo_celdas_seleccionadas(client_fakes):
    client, gw, router = client_fakes
    seleccionadas = ["E_-23.875_-69.125", "E_-24.125_-69.375"]
    no_seleccionada = "E_+10.000_+20.000"
    body = {
        "selected_ids": seleccionadas,
        "current_view": "mapa_candidatos",
        "human_intent": "sumá estas a la campaña",
        "constraints": {"campaign_id": "CMP-1"},
        "actor": {"user": "analista1", "role": "analista"},
    }
    resp = client.post("/cowork/intent", json=body)
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert data["skill_loaded"] == "planificar_campana"
    # el puente solo leyó las celdas seleccionadas
    assert gw.read_cells == seleccionadas
    # el contexto del LLM contiene SOLO las celdas seleccionadas
    assert router.last_context is not None
    ctx_ids = [c["cell_id"] for c in router.last_context["cells"]]
    assert ctx_ids == seleccionadas
    assert data["llm_cells"] == seleccionadas
    # ninguna celda no seleccionada se filtró al prompt
    blob = json.dumps(router.last_context, ensure_ascii=False)
    assert no_seleccionada not in blob
    for cid in seleccionadas:
        assert cid in blob
    # la tool recibió exactamente las celdas seleccionadas como 'add'
    assert gw.tool_calls == [("proponer_cambio_campana",
                              {"campaign_id": "CMP-1", "add": seleccionadas, "proposed_by": "analista1"})]


def test_get_campaign_solo_lectura(client_fakes):
    client, gw, router = client_fakes
    resp = client.get("/cowork/campaign/CMP-1")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["campaign"]["campaign_id"] == "CMP-1"
    assert data["campaign"]["profile_id"] == "mars_base"
    assert gw.tool_calls == []


def test_intent_carga_skill_y_propone(client_fakes):
    client, gw, router = client_fakes
    body = {
        "selected_ids": ["E_A"],
        "current_view": "mapa_candidatos",
        "human_intent": "quitá esta de la campaña",
        "constraints": {"campaign_id": "CMP-1"},
        "actor": {"user": "analista1", "role": "analista"},
    }
    resp = client.post("/cowork/intent", json=body)
    assert resp.status_code == 200, resp.text
    name, args = gw.tool_calls[-1]
    assert name == "proponer_cambio_campana"
    assert args["remove"] == ["E_A"]
