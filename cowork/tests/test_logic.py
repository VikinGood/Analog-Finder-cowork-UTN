"""Prueba 3 a nivel logica, sin base (repo en memoria).

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

Cubre: propuesta sin escribir, aprobacion, rechazo, autoaprobacion, rol invalido,
EXPIRED, STALE, tope de items, Pydantic rechaza valores invalidos, interpretacion
con provider determinista y cadena de hash. Corre en cualquier lado (sin PostgreSQL).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from conftest import TEST_CAMPAIGN, TEST_PROFILE, TEST_TARGET, seed_fake

from cowork import audit
from cowork.contracts import (ConfirmarPropuestaInput, ExcludeItem, ProponerCambioCampanaInput,
                              ProponerFiltroPerfilInput, ProponerInterpretacionInput, ProposalStatus)
from cowork.providers import FakeProvider
from cowork.service import CoWorkService, ToolError


def svc(repo=None):
    return CoWorkService(repo or seed_fake(), provider=FakeProvider())


# --- Pydantic: valor invalido del LLM muere antes de llegar a la tool ---------
def test_pydantic_rechaza_valores_invalidos():
    with pytest.raises(ValidationError):
        ProponerFiltroPerfilInput(profile_id=TEST_PROFILE, max_slope_deg=999, proposed_by="analista1")
    with pytest.raises(ValidationError):
        ProponerFiltroPerfilInput(profile_id=TEST_PROFILE, max_slope_deg=-1, proposed_by="analista1")
    with pytest.raises(ValidationError):
        ConfirmarPropuestaInput(proposal_id="x", approved=True, reviewed_by="lider1", role="jefe")
    with pytest.raises(ValidationError):
        ExcludeItem(cell_id="E_TEST_A", motivo="")  # motivo obligatorio


# --- propuesta no escribe en negocio -----------------------------------------
def test_proponer_no_escribe():
    s = svc()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=["E_TEST_A", "E_TEST_B"], proposed_by="analista1"))
    assert p.status == ProposalStatus.AWAITING_HUMAN_APPROVAL
    assert s.repo.campaigns[TEST_CAMPAIGN]["version"] == 1          # sin cambios
    assert s.repo.list_campaign_items(TEST_CAMPAIGN) == []          # nada aplicado
    assert any(d.after == "shortlisted" for d in p.diffs)


# --- aprobacion del lider -> commit ------------------------------------------
def test_aprueba_lider_commit():
    s = svc()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=["E_TEST_A", "E_TEST_B"], proposed_by="analista1"))
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.COMMITTED
    assert r.json_patch
    items = {it["cell_id"]: it for it in s.repo.list_campaign_items(TEST_CAMPAIGN)}
    assert items["E_TEST_A"]["status"] == "shortlisted"
    assert s.repo.campaigns[TEST_CAMPAIGN]["version"] == 2
    stages = [a["stage"] for a in s.repo.list_audit()]
    assert "proposal" in stages and "decision" in stages and "commit" in stages


# --- rechazo deja todo igual --------------------------------------------------
def test_rechazo_no_cambia_nada():
    s = svc()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=["E_TEST_A"], proposed_by="analista1"))
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=False, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.CANCELLED_BY_HUMAN
    assert s.repo.list_campaign_items(TEST_CAMPAIGN) == []
    assert s.repo.campaigns[TEST_CAMPAIGN]["version"] == 1


# --- el proponente no puede aprobar su propia propuesta -----------------------
def test_autoaprobacion_rechazada():
    s = svc()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=["E_TEST_A"], proposed_by="lider1"))
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.AWAITING_HUMAN_APPROVAL   # sigue pendiente
    assert "proponente" in (r.reason or "")
    assert s.repo.list_campaign_items(TEST_CAMPAIGN) == []       # no se aplico
    assert s.repo.proposals[p.proposal_id]["status"] == "AWAITING_HUMAN_APPROVAL"


# --- solo el lider aprueba ----------------------------------------------------
def test_rol_no_autorizado():
    s = svc()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=["E_TEST_A"], proposed_by="analista1"))
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="analista2", role="analista"))
    assert r.status == ProposalStatus.AWAITING_HUMAN_APPROVAL
    assert "lider" in (r.reason or "")
    assert s.repo.list_campaign_items(TEST_CAMPAIGN) == []


# --- vencimiento (EXPIRED a los 30 min) --------------------------------------
def test_expired():
    s = svc()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=["E_TEST_A"], proposed_by="analista1"))
    s.repo.proposals[p.proposal_id]["expires_at"] = datetime.now(timezone.utc) - timedelta(minutes=1)
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.EXPIRED
    assert s.repo.list_campaign_items(TEST_CAMPAIGN) == []


# --- la version base cambio antes de aprobar (STALE) --------------------------
def test_stale():
    s = svc()
    p1 = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=["E_TEST_A"], proposed_by="analista1"))
    p2 = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=["E_TEST_B"], proposed_by="analista1"))
    # commit de p2 sube la version base
    s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p2.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    # p1 quedo con base_version vieja -> STALE
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p1.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.STALE
    items = {it["cell_id"] for it in s.repo.list_campaign_items(TEST_CAMPAIGN)}
    assert items == {"E_TEST_B"}   # solo lo de p2


# --- tope de 10 items por campania -------------------------------------------
def test_tope_items():
    repo = seed_fake()
    for i in range(10):
        repo.items[f"{TEST_CAMPAIGN}/X{i}"] = {"cell_id": f"X{i}", "status": "shortlisted",
                                               "reason": None, "added_by": "analista1"}
    s = svc(repo)
    with pytest.raises(ToolError):
        s.proponer_cambio_campana(ProponerCambioCampanaInput(
            campaign_id=TEST_CAMPAIGN, add=["E_TEST_A"], proposed_by="analista1"))


# --- celda inexistente / motivo obligatorio ----------------------------------
def test_validaciones_cambio_campana():
    s = svc()
    with pytest.raises(ToolError):
        s.proponer_cambio_campana(ProponerCambioCampanaInput(
            campaign_id=TEST_CAMPAIGN, add=["NO_EXISTE"], proposed_by="analista1"))
    with pytest.raises(ToolError):
        s.proponer_cambio_campana(ProponerCambioCampanaInput(
            campaign_id="NO_HAY", add=["E_TEST_A"], proposed_by="analista1"))


# --- filtro de pendiente: diff lista las celdas que saldrian ------------------
def test_filtro_perfil_diff():
    s = svc()
    # dos celdas en la campania: una con slope 20 (sale con 15) y una con 5 (queda)
    s.repo.apply_campaign_change(TEST_CAMPAIGN, ["E_TEST_C", "E_TEST_A"], [], [],
                                 added_by="analista1", expected_version=1)
    p = s.proponer_filtro_perfil(ProponerFiltroPerfilInput(
        profile_id=TEST_PROFILE, max_slope_deg=15, proposed_by="analista1"))
    salen = [d for d in p.diffs if d.field == "filtro_pendiente"]
    assert any("E_TEST_C" in d.id for d in salen)
    assert not any("E_TEST_A" in d.id for d in salen)
    # al aprobar, el perfil sube de version y guarda el filtro
    base = s.repo.get_profile(TEST_PROFILE)["version"]
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.COMMITTED
    prof = s.repo.get_profile(TEST_PROFILE)
    assert prof["hard_filters"]["max_slope_deg"] == 15
    assert prof["version"] == base + 1


# --- interpretacion con provider determinista --------------------------------
def test_interpretacion_flow():
    s = svc()
    p = asyncio.run(s.proponer_interpretacion(ProponerInterpretacionInput(
        cell_id="E_TEST_A", target_id=TEST_TARGET, proposed_by="analista1")))
    assert p.status == ProposalStatus.AWAITING_HUMAN_APPROVAL
    content = p.diffs[0].after
    assert content["ai_disclosure"].startswith("This interpretation was generated")
    r = s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    assert r.status == ProposalStatus.COMMITTED
    pub = s.repo.get_published_interpretation("E_TEST_A", TEST_TARGET)
    assert pub and pub["checker_ok"] is True and pub["version"] == 1


# --- cadena de hash: valida, y detecta manipulacion --------------------------
def test_cadena_hash():
    s = svc()
    p = s.proponer_cambio_campana(ProponerCambioCampanaInput(
        campaign_id=TEST_CAMPAIGN, add=["E_TEST_A"], proposed_by="analista1"))
    s.confirmar_propuesta(ConfirmarPropuestaInput(
        proposal_id=p.proposal_id, approved=True, reviewed_by="lider1", role="lider"))
    rows = s.repo.list_audit()
    assert audit.verify_chain(rows) == []            # cadena valida
    rows[0]["stage"] = "ALTERADO"                     # manipulo una fila
    assert audit.verify_chain(rows) != []             # se detecta
