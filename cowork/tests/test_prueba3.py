"""Prueba 3 — Freno humano con diff, contra la base real del compose.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

Aprobado, rechazado, autoaprobacion bloqueada, EXPIRED, STALE y valor invalido del
LLM rechazado por Pydantic; todo via mcp_rw contra PostgreSQL, con la cadena de hash
verificada desde la base. Se salta si no hay base (fixture pg).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from conftest import TEST_CAMPAIGN, TEST_PROFILE, TEST_TARGET

from cowork import audit
from cowork.contracts import (ConfirmarPropuestaInput, ProponerCambioCampanaInput,
                              ProponerFiltroPerfilInput, ProposalStatus)
from cowork.providers import FakeProvider
from cowork.repo import PgRepository
from cowork.service import CoWorkService


@pytest.fixture
def owner(pg):
    conn = pg.connect(pg.dsn_owner(), autocommit=True)
    yield conn
    conn.close()


def _reset(owner):
    with owner.cursor() as cur:
        cur.execute("TRUNCATE campaign_items, proposals, audit_trace, interpretations RESTART IDENTITY")
        cur.execute("DELETE FROM campaigns WHERE campaign_id LIKE 'CMP-TEST%'")
        cur.execute("UPDATE mission_profiles SET hard_filters='{\"max_slope_deg\": 12}'::jsonb, version=1 "
                    "WHERE profile_id=%s", (TEST_PROFILE,))
        cur.execute("""INSERT INTO campaigns (campaign_id, name, profile_id, status, version, created_by)
                       VALUES (%s,'Prueba 3',%s,'draft',1,'analista1')
                       ON CONFLICT (campaign_id) DO UPDATE SET version=1, profile_id=EXCLUDED.profile_id""",
                    (TEST_CAMPAIGN, TEST_PROFILE))


@pytest.fixture(autouse=True)
def reset(owner):
    _reset(owner)
    yield
    _reset(owner)


@pytest.fixture
def cells(owner):
    """Celdas reales del perfil mars_base: una lista y un par bajo/alto por pendiente."""
    with owner.cursor() as cur:
        cur.execute("""SELECT cell_id, slope_mean_deg FROM cells
                       WHERE body='mars' AND mission_type='base' AND slope_mean_deg IS NOT NULL
                       ORDER BY slope_mean_deg ASC LIMIT 5""")
        low = cur.fetchall()
        cur.execute("""SELECT cell_id, slope_mean_deg FROM cells
                       WHERE body='mars' AND mission_type='base' AND slope_mean_deg IS NOT NULL
                       ORDER BY slope_mean_deg DESC LIMIT 1""")
        high = cur.fetchone()
    assert low and high, "la base debe tener celdas mars_base con slope_mean_deg"
    return {"ids": [r[0] for r in low], "low": low[0], "high": high}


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


def _audit_rows(owner):
    with owner.cursor() as cur:
        cur.execute("""SELECT stage, actor, role, proposal_id, selected_ids, skill, mcp_tool,
                              provider, model, payload, prev_hash, hash
                       FROM audit_trace ORDER BY id""")
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


# --- Pydantic (no necesita base, pero es parte de la Prueba 3) ----------------
def test_pydantic_valor_invalido():
    with pytest.raises(ValidationError):
        ProponerFiltroPerfilInput(profile_id=TEST_PROFILE, max_slope_deg=999, proposed_by="analista1")


# --- aprobacion del lider -> commit, base cambia ------------------------------
def test_aprueba_commit(owner, make_service, cells):
    s = make_service()
    a, b = cells["ids"][0], cells["ids"][1]
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[a, b], proposed_by="analista1"))
    assert _count(owner, "campaign_items") == 0          # propuesta no escribio
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.COMMITTED
    assert _count(owner, "campaign_items", f"WHERE campaign_id='{TEST_CAMPAIGN}'") == 2
    with owner.cursor() as cur:
        cur.execute("SELECT version FROM campaigns WHERE campaign_id=%s", (TEST_CAMPAIGN,))
        assert cur.fetchone()[0] == 2


# --- rechazo deja todo igual --------------------------------------------------
def test_rechazo(owner, make_service, cells):
    s = make_service()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[cells["ids"][0]], proposed_by="analista1"))
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=False, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.CANCELLED_BY_HUMAN
    assert _count(owner, "campaign_items") == 0


# --- autoaprobacion bloqueada -------------------------------------------------
def test_autoaprobacion(owner, make_service, cells):
    s = make_service()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[cells["ids"][0]], proposed_by="lider1"))
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.AWAITING_HUMAN_APPROVAL
    assert _count(owner, "campaign_items") == 0
    with owner.cursor() as cur:
        cur.execute("SELECT status FROM proposals WHERE proposal_id=%s", (p.proposal_id,))
        assert cur.fetchone()[0] == "AWAITING_HUMAN_APPROVAL"


# --- rol no autorizado --------------------------------------------------------
def test_rol(owner, make_service, cells):
    s = make_service()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[cells["ids"][0]], proposed_by="analista1"))
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="analista2", role="analista"))
    assert r.status == ProposalStatus.AWAITING_HUMAN_APPROVAL
    assert _count(owner, "campaign_items") == 0


# --- EXPIRED ------------------------------------------------------------------
def test_expired(owner, make_service, cells):
    s = make_service()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[cells["ids"][0]], proposed_by="analista1"))
    with owner.cursor() as cur:
        cur.execute("UPDATE proposals SET expires_at = now() - interval '1 minute' WHERE proposal_id=%s",
                    (p.proposal_id,))
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.EXPIRED
    assert _count(owner, "campaign_items") == 0


# --- STALE --------------------------------------------------------------------
def test_stale(owner, make_service, cells):
    s = make_service()
    a, b = cells["ids"][0], cells["ids"][1]
    p1 = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[a], proposed_by="analista1"))
    p2 = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[b], proposed_by="analista1"))
    s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p2.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p1.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.STALE
    with owner.cursor() as cur:
        cur.execute("SELECT cell_id FROM campaign_items WHERE campaign_id=%s", (TEST_CAMPAIGN,))
        got = {row[0] for row in cur.fetchall()}
    assert got == {b}


# --- filtro de pendiente: diff lista las que salen; al aprobar sube version ----
def test_filtro_perfil(owner, make_service, cells):
    s = make_service()
    low_cell = cells["low"][0]
    high_cell = cells["high"][0]
    high_slope = float(cells["high"][1])
    # umbral entre la baja y la alta
    threshold = max(0.1, high_slope - 0.5)
    s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[low_cell, high_cell], proposed_by="analista1"))
    # aplico la propuesta anterior para tener items reales
    with owner.cursor() as cur:
        cur.execute("SELECT proposal_id FROM proposals ORDER BY created_at DESC LIMIT 1")
        pid = cur.fetchone()[0]
    s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=pid, approved=True, reviewed_by="lider1", role="lider"))
    p = s.proponer_filtro_perfil(ProponerFiltroPerfilInput(
        profile_id=TEST_PROFILE, max_slope_deg=threshold, proposed_by="analista1"))
    salen = [d for d in p.diffs if d.field == "filtro_pendiente"]
    assert any(high_cell in d.id for d in salen)
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.COMMITTED
    with owner.cursor() as cur:
        cur.execute("SELECT (hard_filters->>'max_slope_deg')::float, version FROM mission_profiles WHERE profile_id=%s",
                    (TEST_PROFILE,))
        slope, version = cur.fetchone()
    assert abs(slope - threshold) < 1e-6 and version == 2


# --- cadena de hash valida leida desde la base --------------------------------
def test_cadena_hash_desde_base(owner, make_service, cells):
    s = make_service()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=[cells["ids"][0]], proposed_by="analista1"))
    s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    rows = _audit_rows(owner)
    assert len(rows) >= 3                       # proposal + decision + commit
    assert audit.verify_chain(rows) == []       # cadena valida desde PostgreSQL
