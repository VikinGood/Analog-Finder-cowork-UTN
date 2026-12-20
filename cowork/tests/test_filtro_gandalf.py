"""Filtro Gandalf — las 4 Pruebas de la Entrega 2 como asserts con evidencia.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

Este archivo es la capa de evidencia reproducible de la fase 5. No agrega
funcionalidad: reutiliza los componentes ya verdes (puente, skill_router,
service/repo contra la base del compose, audit) y los ejercita como las 4
Pruebas del Filtro Gandalf, cada una con su evidencia.

  P1  Cero botones ciegos   -> 503 (flag/MCP caido), bridge_ro no escribe,
                               conteo de negocio antes == despues.
  P2  Seleccion + skill      -> el router acierta 6 intenciones; el prompt al
                               LLM lleva SOLO las celdas seleccionadas.
  P3  Freno humano con diff  -> propuesta no escribe; lider aprueba -> commit;
                               rechazo no-op; autoaprobacion/ EXPIRED/ STALE
                               bloqueados; valor invalido rechazado por Pydantic.
  P4  Trazabilidad + multi   -> cadena seleccion->skill->tool->decision->estado
                               con hash encadenado valido y deteccion de
                               alteracion; fallback Ollama caido -> respaldo
                               (SIMULADO: sin GROQ_API_KEY en la VM 201);
                               escaneo del repo sin patrones de clave.

La evidencia de cada prueba se imprime (pytest -s) y se vuelca a un .jsonl en
un directorio temporal (el repo se monta read-only en el contenedor de tests).
Los artefactos durables (audit_trace.jsonl, escaneo de claves, capturas) se
generan aparte, desde el host, en cowork/evidencia/.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest

from conftest import TEST_CAMPAIGN, TEST_PROFILE

from cowork import audit, bridge
from cowork.contracts import (ConfirmarPropuestaInput, ProponerCambioCampanaInput,
                              ProponerFiltroPerfilInput, ProposalStatus)
from cowork.llm_router import LLMRouter
from cowork.providers import FakeProvider
from cowork.repo import PgRepository
from cowork.service import CoWorkService

ROOT = Path(__file__).resolve().parents[2]
EVID_PATH = Path(tempfile.gettempdir()) / "gandalf_evidencia.jsonl"


def _evid(prueba: str, titulo: str, detalle: dict) -> None:
    """Imprime y persiste (en tmp) la evidencia de una prueba."""
    registro = {"prueba": prueba, "titulo": titulo, "detalle": detalle}
    print(f"\n[EVIDENCIA {prueba}] {titulo}\n" + json.dumps(detalle, ensure_ascii=False, indent=2))
    try:
        with open(EVID_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False) + "\n")
    except Exception:
        pass  # el repo puede estar read-only; la evidencia impresa igual se captura


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _clear_bridge_overrides():
    yield
    bridge.app.dependency_overrides.clear()


@pytest.fixture
def owner(pg):
    conn = pg.connect(pg.dsn_owner(), autocommit=True)
    yield conn
    conn.close()


@pytest.fixture
def clean_db(owner):
    """Base limpia y campania de prueba sobre mars_base (perfil en 12 grados, v1)."""
    with owner.cursor() as cur:
        cur.execute("TRUNCATE campaign_items, proposals, audit_trace, interpretations RESTART IDENTITY")
        cur.execute("DELETE FROM campaigns WHERE campaign_id LIKE 'CMP-TEST%'")
        cur.execute("UPDATE mission_profiles SET hard_filters='{\"max_slope_deg\": 12}'::jsonb, version=1 "
                    "WHERE profile_id=%s", (TEST_PROFILE,))
        cur.execute("""INSERT INTO campaigns (campaign_id, name, profile_id, status, version, created_by)
                       VALUES (%s,'Gandalf',%s,'draft',1,'analista1')
                       ON CONFLICT (campaign_id) DO UPDATE SET version=1, profile_id=EXCLUDED.profile_id""",
                    (TEST_CAMPAIGN, TEST_PROFILE))
    yield


@pytest.fixture
def make_service(pg):
    conns = []

    def _make():
        conn = pg.connect(pg.dsn_mcp_rw(), autocommit=False)
        conns.append(conn)
        return CoWorkService(PgRepository(conn), provider=FakeProvider())

    yield _make
    for c in conns:
        try:
            c.rollback(); c.close()
        except Exception:
            pass


def _count(owner, table, where=""):
    with owner.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM {table} {where}")
        return cur.fetchone()[0]


def _real_cells(owner, n=2):
    with owner.cursor() as cur:
        cur.execute("SELECT cell_id FROM cells WHERE body='mars' AND mission_type='base' "
                    "ORDER BY cell_id LIMIT %s", (n,))
        return [r[0] for r in cur.fetchall()]


def _audit_rows(owner):
    with owner.cursor() as cur:
        cur.execute("""SELECT stage, actor, role, proposal_id, selected_ids, skill, mcp_tool,
                              provider, model, payload, prev_hash, hash
                       FROM audit_trace ORDER BY id""")
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


# ===========================================================================
# PRUEBA 1 — Cero botones ciegos
# ===========================================================================
def test_prueba1_cero_botones_ciegos(pg, owner, clean_db, monkeypatch):
    from test_prueba1_puente import RecordingGateway, _StubRouter, INTENT_BODY, APPROVE_BODY
    import psycopg

    def _client(gw):
        bridge.app.dependency_overrides[bridge.get_gateway] = lambda: gw
        bridge.app.dependency_overrides[bridge.get_router] = lambda: _StubRouter()
        from fastapi.testclient import TestClient
        return TestClient(bridge.app)

    # (a) MCP_ENABLED=false -> 503 y ninguna tool intentada (no hay escritura posible)
    monkeypatch.setenv("MCP_ENABLED", "false")
    gw = RecordingGateway(down=False)
    r_flag = _client(gw).post("/cowork/intent", json=INTENT_BODY)
    assert r_flag.status_code == 503 and gw.tool_calls == []

    # (b) MCP caido -> 503 y ninguna tool intentada (ni en la ruta de aprobacion)
    monkeypatch.setenv("MCP_ENABLED", "true")
    gw_down = RecordingGateway(down=True)
    cli = _client(gw_down)
    r_down = cli.post("/cowork/intent", json=INTENT_BODY)
    r_appr = cli.post("/cowork/approve", json=APPROVE_BODY)
    assert r_down.status_code == 503 and r_appr.status_code == 503
    assert gw_down.tool_calls == []
    bridge.app.dependency_overrides.clear()

    # (c) el rol del puente (bridge_ro) no puede escribir aunque se intente
    ro = pg.connect(pg.dsn_bridge_ro(), autocommit=True)
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with ro.cursor() as cur:
                cur.execute("INSERT INTO campaigns (campaign_id,name,profile_id,status,version,created_by) "
                            "VALUES ('CMP-RO','x',%s,'draft',1,'x')", (TEST_PROFILE,))
    finally:
        ro.close()

    # (d) tabla antes/despues: una propuesta + un rechazo no mutan el negocio
    antes = {t: _count(owner, t) for t in ("campaign_items", "cells", "proposals")}
    cell = _real_cells(owner, 1)[0]
    conn = pg.connect(pg.dsn_mcp_rw(), autocommit=False)
    try:
        s = CoWorkService(PgRepository(conn), provider=FakeProvider())
        p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
            campaign_id=TEST_CAMPAIGN, add=[cell], proposed_by="analista1"))
        items_tras_propuesta = _count(owner, "campaign_items")
        s.confirmar_propuesta(ConfirmarPropuestaInput(
            proposal_id=p.proposal_id, approved=False, reviewed_by="lider1", role="lider"))
    finally:
        conn.close()
    despues = {t: _count(owner, t) for t in ("campaign_items", "cells", "proposals")}

    assert items_tras_propuesta == antes["campaign_items"]       # la propuesta no escribio negocio
    assert despues["campaign_items"] == antes["campaign_items"]  # el rechazo dejo el negocio igual
    assert despues["cells"] == antes["cells"]                    # cells nunca cambia
    # la propuesta y su rechazo SI quedan registrados (control, no negocio)
    assert despues["proposals"] == antes["proposals"] + 1

    _evid("P1", "Cero botones ciegos: sin camino de escritura fuera del MCP", {
        "http_503_flag_apagado": r_flag.status_code,
        "http_503_mcp_caido_intent": r_down.status_code,
        "http_503_mcp_caido_approve": r_appr.status_code,
        "tool_calls_con_mcp_caido": gw_down.tool_calls,
        "bridge_ro_insert": "InsufficientPrivilege (denegado)",
        "tabla_antes_despues": {"antes": antes,
                                "campaign_items_tras_propuesta": items_tras_propuesta,
                                "despues": despues},
    })


# ===========================================================================
# PRUEBA 2 — Seleccion + skill
# ===========================================================================
def test_prueba2_seleccion_y_skill(monkeypatch):
    from cowork import skill_router
    from test_prueba2 import CASES_6, FakeGateway, FakeRouter
    from fastapi.testclient import TestClient

    # el router determinista acierta las 6 intenciones (sin tokens)
    aciertos = []
    for intent, view, expected in CASES_6:
        r = skill_router.route(intent, view, llm_router=None)
        assert r.skill == expected and r.used_slm is False
        aciertos.append({"intent": intent, "view": view, "skill": r.skill})

    # la misma seleccion con 3 intenciones distintas carga 3 skills distintas
    casos = [("suma esta a la campana", "mapa_candidatos"),
             ("audita estos candidatos", "mapa_candidatos"),
             ("regenera la interpretacion", "ficha_sitio")]
    distintas = {skill_router.route(i, v).skill for i, v in casos}
    assert distintas == {"planificar_campana", "auditar_candidatos", "curar_interpretacion"}

    # el prompt que arma el puente para el LLM lleva SOLO las celdas seleccionadas
    monkeypatch.setenv("MCP_ENABLED", "true")
    gw, router = FakeGateway(), FakeRouter()
    bridge.app.dependency_overrides[bridge.get_gateway] = lambda: gw
    bridge.app.dependency_overrides[bridge.get_router] = lambda: router
    client = TestClient(bridge.app)
    seleccionadas = ["E_-23.875_-69.125", "E_-24.125_-69.375"]
    no_sel = "E_+10.000_+20.000"
    resp = client.post("/cowork/intent", json={
        "selected_ids": seleccionadas, "current_view": "mapa_candidatos",
        "human_intent": "suma estas a la campana", "constraints": {"campaign_id": "CMP-1"},
        "actor": {"user": "analista1", "role": "analista"}})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    ctx_ids = [c["cell_id"] for c in router.last_context["cells"]]
    blob = json.dumps(router.last_context, ensure_ascii=False)
    assert data["skill_loaded"] == "planificar_campana"
    assert gw.read_cells == seleccionadas and ctx_ids == seleccionadas
    assert no_sel not in blob and all(cid in blob for cid in seleccionadas)

    _evid("P2", "La seleccion elige la skill y el LLM solo ve lo seleccionado", {
        "router_6_intenciones": aciertos,
        "misma_seleccion_distintas_skills": sorted(distintas),
        "skill_cargada": data["skill_loaded"],
        "celdas_al_llm": ctx_ids,
        "celda_no_seleccionada_en_prompt": no_sel in blob,
    })


# ===========================================================================
# PRUEBA 3 — Freno humano con diff
# ===========================================================================
def test_prueba3_freno_humano_con_diff(pg, owner, clean_db, make_service):
    from pydantic import ValidationError

    estados = {}
    a, b = _real_cells(owner, 2)

    # valor invalido del LLM rechazado por Pydantic (antes de tocar una tool)
    with pytest.raises(ValidationError):
        ProponerFiltroPerfilInput(profile_id=TEST_PROFILE, max_slope_deg=999, proposed_by="analista1")
    estados["pydantic_valor_invalido"] = "ValidationError"

    # aprobacion del lider -> COMMITTED, el negocio cambia
    s = make_service()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[a, b], proposed_by="analista1"))
    assert _count(owner, "campaign_items") == 0            # la propuesta no escribio
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.COMMITTED
    assert _count(owner, "campaign_items", f"WHERE campaign_id='{TEST_CAMPAIGN}'") == 2
    estados["aprobado"] = r.status.value

    # autoaprobacion bloqueada (revisor == proponente)
    s2 = make_service()
    p2 = s2.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[a], proposed_by="lider1"))
    r2 = s2.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p2.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r2.status == ProposalStatus.AWAITING_HUMAN_APPROVAL
    estados["autoaprobacion"] = r2.status.value

    # rechazo deja todo igual
    s3 = make_service()
    p3 = s3.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[a], proposed_by="analista1"))
    r3 = s3.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p3.proposal_id, approved=False, reviewed_by="lider1", role="lider"))
    assert r3.status == ProposalStatus.CANCELLED_BY_HUMAN
    estados["rechazo"] = r3.status.value

    # EXPIRED (propuesta vencida)
    s4 = make_service()
    p4 = s4.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[a], proposed_by="analista1"))
    with owner.cursor() as cur:
        cur.execute("UPDATE proposals SET expires_at = now() - interval '1 minute' WHERE proposal_id=%s",
                    (p4.proposal_id,))
    r4 = s4.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p4.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r4.status == ProposalStatus.EXPIRED
    estados["expired"] = r4.status.value

    # STALE (la version base cambio antes de aprobar)
    s5 = make_service()
    pa = s5.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[a], proposed_by="analista1"))
    pb = s5.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[b], proposed_by="analista1"))
    s5.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=pb.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    r5 = s5.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=pa.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r5.status == ProposalStatus.STALE
    estados["stale"] = r5.status.value

    _evid("P3", "Toda mutacion pasa por propuesta (diff) y aprobacion del lider", estados)


# ===========================================================================
# PRUEBA 4 — Trazabilidad + multi-proveedor (cadena de hash + fallback + escaneo)
# ===========================================================================
def test_prueba4_trazabilidad_multiproveedor(pg, owner, clean_db, make_service, monkeypatch):
    _p4_cadena_hash(owner, make_service)
    _p4_fallback_simulado(monkeypatch)
    _p4_escaneo_claves()


def _p4_cadena_hash(owner, make_service):
    a, b = _real_cells(owner, 2)
    s = make_service()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[a, b], proposed_by="analista1"))
    s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))

    rows = _audit_rows(owner)
    etapas = [r["stage"] for r in rows]
    assert len(rows) >= 3                          # proposal + decision + commit
    assert audit.verify_chain(rows) == []          # cadena valida leida desde PostgreSQL

    # deteccion de alteracion: si se altera un campo, el hash deja de coincidir
    adulterada = [dict(r) for r in rows]
    adulterada[0]["actor"] = "intruso"
    assert audit.verify_chain(adulterada) != []

    _evid("P4", "Cadena seleccion->skill->tool->decision->estado con hash encadenado", {
        "filas_auditoria": len(rows),
        "etapas": etapas,
        "cadena_valida": audit.verify_chain(rows) == [],
        "alteracion_detectada": audit.verify_chain(adulterada) != [],
    })


def _p4_fallback_simulado(monkeypatch):
    # Ollama primario + respaldo configurados (valores de prueba, sin claves reales).
    env = {
        "OLLAMA_BASE_URL": "http://10.0.0.11:11434/v1",
        "OLLAMA_MODEL": "qwen2.5:7b",
        "GROQ_API_KEY": "respaldo-sin-clave-real",   # SIMULADO: no hay GROQ real en la VM 201
        "GROQ_MODEL": "llama-3.3-70b-versatile",
    }
    router = LLMRouter(env=env, timeout=1.0)
    assert [pr.name for pr in router.chain()] == ["ollama", "groq"]  # Ollama primario, Groq respaldo

    intentos = []

    def fake_post(self, p, model, messages, json_mode):
        intentos.append(p.name)
        if p.name == "ollama":
            raise RuntimeError("ollama inaccesible (SIMULADO: VM 100 caida)")
        return "propuesta del proveedor de respaldo (SIMULADO)"

    monkeypatch.setattr(LLMRouter, "_post", fake_post)
    res = router.complete([{"role": "user", "content": "x"}])
    assert res.provider == "groq" and res.text is not None       # cae al respaldo sin romper
    assert intentos == ["ollama", "groq"]                        # intento Ollama, luego respaldo

    # sin ningun proveedor: el sistema no rompe (modo determinista, texto None)
    degradado = LLMRouter(env={}).complete([{"role": "user", "content": "x"}])
    assert degradado.provider == "none" and degradado.text is None

    _evid("P4", "Fallback Ollama caido -> respaldo (SIMULADO, sin GROQ real)", {
        "cadena_proveedores": ["ollama", "groq"],
        "orden_de_intentos": intentos,
        "proveedor_que_respondio": res.provider,
        "ui_no_se_rompe": res.text is not None,
        "sin_proveedor_degrada_a_determinista": degradado.provider == "none",
        "nota": "SIMULADO: GROQ_API_KEY ausente en la VM 201; se evidencia la logica de fallback.",
    })


def _p4_escaneo_claves():
    import re
    import subprocess

    # Patrones armados por fragmentos para no dispararse a si mismos ni al hook.
    pw = "PASSWORD="
    patrones = [
        "gsk" + "_[A-Za-z0-9]",
        "sk-" + "or-[A-Za-z0-9]",
        "hf" + "_[A-Za-z0-9]",
        "sk-" + "ant-[A-Za-z0-9]",
        "POSTGRES_" + pw + ".+",
        "BRIDGE_RO_" + pw + ".+",
        "MCP_RW_" + pw + ".+",
        pw + "[A-Za-z0-9]",
    ]
    rx = re.compile("|".join(patrones))

    # Alcance = archivos trackeados (el repo publico; .env esta en .gitignore).
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "-c", "safe.directory=*",
                              "ls-files"], capture_output=True, text=True, timeout=30)
        archivos = [ROOT / f for f in out.stdout.splitlines() if f.strip()]
        fuente = "git ls-files"
    except Exception:
        archivos, fuente = [], "walk"
    if not archivos:  # fallback: recorrer el arbol excluyendo lo no publicable
        excluir = {".git", "node_modules", "dist", "build", ".env"}
        archivos = [p for p in ROOT.rglob("*")
                    if p.is_file() and not (set(p.relative_to(ROOT).parts) & excluir)
                    and "frontend/public/data" not in str(p.relative_to(ROOT))]
        fuente = "walk"

    # Allowlist: el archivo de ejemplo (placeholders 'cambiame_*', que el propio
    # hook anticlaves ya saltea) y el hook que DEFINE los patrones. No son fugas.
    permitidos = {".env", ".env.example", ".githooks/pre-commit"}

    hallazgos = []
    for p in archivos:
        rel = str(p.relative_to(ROOT)).replace("\\", "/")
        if rel in permitidos or not p.is_file():
            continue
        try:
            if p.stat().st_size > 2_000_000:
                continue
            texto = p.read_text(encoding="utf-8", errors="strict")
        except (UnicodeDecodeError, OSError):
            continue  # binario o ilegible
        for n, linea in enumerate(texto.splitlines(), 1):
            if rx.search(linea):
                hallazgos.append(f"{p.relative_to(ROOT)}:{n}")

    assert hallazgos == [], f"patrones de clave en el repo: {hallazgos}"

    _evid("P4", "Escaneo del repo sin patrones de clave", {
        "fuente_de_archivos": fuente,
        "archivos_escaneados": len(archivos),
        "coincidencias": len(hallazgos),
        "patrones": ["(prefijos de proveedores + contrasenas PG)"],
        "exclusiones": sorted(permitidos),
    })
