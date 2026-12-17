"""Prueba 1 — Cero botones ciegos, garantizada en la base (no solo en el codigo).

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

Parte a nivel PostgreSQL (lo de fase 2):
- bridge_ro no puede escribir (lo usa el puente): INSERT denegado, SELECT OK.
- mcp_rw no puede UPDATE/DELETE audit_trace (cadena inmutable) ni escribir cells.
- una propuesta no toca las tablas de negocio; un rechazo deja el conteo igual.

El 503 con el MCP apagado depende del puente FastAPI y se cubre en fase 3.
Se salta si no hay base (fixture pg).
"""

from __future__ import annotations

import pytest

from conftest import TEST_CAMPAIGN, TEST_PROFILE

from cowork.contracts import ConfirmarPropuestaInput, ProponerCambioCampanaInput
from cowork.providers import FakeProvider
from cowork.repo import PgRepository
from cowork.service import CoWorkService


@pytest.fixture
def owner(pg):
    conn = pg.connect(pg.dsn_owner(), autocommit=True)
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def setup(owner):
    with owner.cursor() as cur:
        cur.execute("TRUNCATE campaign_items, proposals, audit_trace RESTART IDENTITY")
        cur.execute("DELETE FROM campaigns WHERE campaign_id LIKE 'CMP-TEST%'")
        cur.execute("""INSERT INTO campaigns (campaign_id, name, profile_id, status, version, created_by)
                       VALUES (%s,'Prueba 1',%s,'draft',1,'analista1')
                       ON CONFLICT (campaign_id) DO UPDATE SET version=1""",
                    (TEST_CAMPAIGN, TEST_PROFILE))
    yield


def _one_cell(owner):
    with owner.cursor() as cur:
        cur.execute("SELECT cell_id FROM cells WHERE body='mars' AND mission_type='base' LIMIT 1")
        return cur.fetchone()[0]


# --- bridge_ro: solo lectura, no escribe -------------------------------------
def test_bridge_ro_no_escribe(pg):
    import psycopg
    conn = pg.connect(pg.dsn_bridge_ro(), autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM cells")        # lee OK
            assert cur.fetchone()[0] > 0
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.cursor() as cur:
                cur.execute("INSERT INTO campaigns (campaign_id,name,profile_id,status,version,created_by) "
                            "VALUES ('CMP-RO','x',%s,'draft',1,'x')", (TEST_PROFILE,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.cursor() as cur:
                cur.execute("INSERT INTO audit_trace (stage, hash) VALUES ('x','y')")
    finally:
        conn.close()


# --- mcp_rw: audit_trace es solo insercion (sin UPDATE ni DELETE) -------------
def test_mcp_rw_audit_append_only(pg):
    import psycopg
    conn = pg.connect(pg.dsn_mcp_rw(), autocommit=True)
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.cursor() as cur:
                cur.execute("UPDATE audit_trace SET stage='x' WHERE false")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.cursor() as cur:
                cur.execute("DELETE FROM audit_trace WHERE false")
    finally:
        conn.close()


# --- mcp_rw: cells es de solo lectura despues de la carga ---------------------
def test_mcp_rw_no_escribe_cells(pg):
    import psycopg
    conn = pg.connect(pg.dsn_mcp_rw(), autocommit=True)
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.cursor() as cur:
                cur.execute("UPDATE cells SET lat=lat WHERE false")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.cursor() as cur:
                cur.execute("INSERT INTO cells (cell_id,body,mission_type,lat,lon,scores,\"values\") "
                            "VALUES ('X','mars','base',0,0,'{}','{}')")
    finally:
        conn.close()


# --- una propuesta no toca negocio; un rechazo deja el conteo igual -----------
def test_propuesta_y_rechazo_no_mutan_negocio(pg, owner):
    cell = _one_cell(owner)
    cells_antes = _count(owner, "cells")
    items_antes = _count(owner, "campaign_items")

    conn = pg.connect(pg.dsn_mcp_rw(), autocommit=False)
    try:
        s = CoWorkService(PgRepository(conn), provider=FakeProvider())
        p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
            campaign_id=TEST_CAMPAIGN, add=[cell], proposed_by="analista1"))
        # la propuesta existe, pero negocio intacto
        assert _count(owner, "campaign_items") == items_antes
        s.confirmar_propuesta(ConfirmarPropuestaInput(
            proposal_id=p.proposal_id, approved=False, reviewed_by="lider1", role="lider"))
        assert _count(owner, "campaign_items") == items_antes
        assert _count(owner, "cells") == cells_antes          # cells nunca cambia
        assert _count(owner, "proposals") == 1                # la propuesta quedo registrada
    finally:
        conn.rollback(); conn.close()


def _count(owner, table):
    with owner.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM {table}")
        return cur.fetchone()[0]
