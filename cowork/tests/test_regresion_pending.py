"""Regresion: analog://proposals/pending debe ser JSON-serializable aunque haya una
propuesta pendiente (con expires_at/created_at datetime).

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

El puente expone este recurso por FastMCP (JSON) y lo lee en /health. Antes del fix,
un datetime crudo en una propuesta pendiente rompia la serializacion -> /health 503 ->
el panel quedaba bloqueado justo durante el estado normal del freno humano. Este test
reproduce la condicion en memoria (sin base) e inyecta el datetime a proposito.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from cowork.providers import FakeProvider
from cowork.service import CoWorkService


def test_proposals_pending_serializa_datetime(fake_repo):
    # propuesta pendiente con expires_at/created_at como datetime (igual que la base real)
    fake_repo.proposals["HITL-REGRES"] = {
        "proposal_id": "HITL-REGRES", "skill": "planificar_campana",
        "tool": "proponer_cambio_campana", "selected_ids": ["E_TEST_A"], "diffs": [],
        "status": "AWAITING_HUMAN_APPROVAL", "base_version": 1,
        "proposed_by": "analista1", "reviewed_by": None,
        "created_at": datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc),
        "expires_at": datetime(2026, 12, 20, 6, 30, tzinfo=timezone.utc),
    }
    svc = CoWorkService(fake_repo, provider=FakeProvider())

    res = svc.resource_proposals_pending()
    json.dumps(res)  # regresion: antes lanzaba TypeError (datetime no serializable)

    pend = res["pending"]
    assert any(p["proposal_id"] == "HITL-REGRES" for p in pend)
    p0 = next(p for p in pend if p["proposal_id"] == "HITL-REGRES")
    assert p0["status"] == "AWAITING_HUMAN_APPROVAL"
    assert isinstance(p0["expires_at"], str) and isinstance(p0["created_at"], str)
