"""CoWorkService: logica de las 4 tools, los Resources y el freno humano.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

Reglas no negociables (AGENT_BOOTSTRAP):
- Toda mutacion nace como propuesta con diff (proponer_*), sin escribir en negocio.
- confirmar_propuesta es la UNICA que escribe: rol lider, revisor != proponente,
  no vencida (EXPIRED a los 30 min), base_version igual (si cambio -> STALE).
- Cada paso queda en audit_trace con hash encadenado.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from cowork import result_builder
from cowork.contracts import (ConfirmarPropuestaInput, ConfirmResult, Diff,
                              ProponerCambioCampanaInput, ProponerFiltroPerfilInput,
                              ProponerInterpretacionInput, ProposalOut, ProposalStatus)

MAX_ITEMS_POR_CAMPANA = 10
EXPIRY_MINUTES = 30


class ToolError(Exception):
    """Entrada invalida o estado que impide proponer/confirmar (no es una propuesta)."""


class CoWorkService:
    def __init__(self, repo, provider=None, expiry_minutes: int = EXPIRY_MINUTES,
                 mcp_enabled: bool = True, clock=None):
        self.repo = repo
        self._provider = provider
        self.expiry_minutes = expiry_minutes
        self.mcp_enabled = mcp_enabled
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # --- utilidades ---------------------------------------------------------
    def _now(self) -> datetime:
        return self._clock()

    def _check_enabled(self):
        if not self.mcp_enabled:
            raise ToolError("MCP deshabilitado (MCP_ENABLED=false): ninguna escritura posible")

    def _new_proposal_id(self) -> str:
        return "HITL-" + uuid.uuid4().hex[:8].upper()

    def _provider_or_default(self):
        if self._provider is not None:
            return self._provider
        from cowork.providers import get_provider
        return get_provider()

    def _persist_proposal(self, *, tool: str, skill: str, proposed_by: str, base_version: int,
                          selected_ids: list[str], diffs: list[Diff], justificacion: str,
                          provider: Optional[str] = None, model: Optional[str] = None) -> ProposalOut:
        pid = self._new_proposal_id()
        expires_at = self._now() + timedelta(minutes=self.expiry_minutes)
        row = {
            "proposal_id": pid, "skill": skill, "tool": tool,
            "selected_ids": selected_ids, "diffs": [d.model_dump() for d in diffs],
            "status": ProposalStatus.AWAITING_HUMAN_APPROVAL.value,
            "base_version": base_version, "proposed_by": proposed_by,
            "reviewed_by": None, "expires_at": expires_at,
        }
        with self.repo.transaction():
            self.repo.insert_proposal(row)
            self.repo.append_audit({
                "stage": "proposal", "actor": proposed_by, "role": "analista",
                "proposal_id": pid, "selected_ids": selected_ids, "skill": skill,
                "mcp_tool": tool, "provider": provider, "model": model,
                "payload": {"diffs": [d.model_dump() for d in diffs], "justificacion": justificacion},
            })
        return ProposalOut(
            proposal_id=pid, status=ProposalStatus.AWAITING_HUMAN_APPROVAL, skill=skill, tool=tool,
            proposed_by=proposed_by, base_version=base_version, selected_ids=selected_ids,
            expires_at=expires_at.isoformat(), justificacion=justificacion, diffs=diffs,
        )

    # =======================================================================
    # Tool 1 — proponer_cambio_campana
    # =======================================================================
    def proponer_cambio_campana(self, inp: ProponerCambioCampanaInput) -> ProposalOut:
        self._check_enabled()
        camp = self.repo.get_campaign(inp.campaign_id)
        if not camp:
            raise ToolError(f"campania inexistente: {inp.campaign_id}")
        profile = self.repo.get_profile(camp["profile_id"])
        if not profile:
            raise ToolError(f"perfil inexistente para la campania: {camp['profile_id']}")
        body, mission_type = profile["body"], profile["mission_type"]

        items = {it["cell_id"]: it for it in self.repo.list_campaign_items(inp.campaign_id)}

        # validar existencia de celdas (add/exclude contra el perfil; remove contra la campania)
        for cid in inp.add:
            if not self.repo.cell_exists(cid, body, mission_type):
                raise ToolError(f"celda inexistente en el perfil {camp['profile_id']}: {cid}")
        for ex in inp.exclude:
            if not self.repo.cell_exists(ex.cell_id, body, mission_type):
                raise ToolError(f"celda inexistente en el perfil {camp['profile_id']}: {ex.cell_id}")
        for cid in inp.remove:
            if cid not in items:
                raise ToolError(f"la celda no esta en la campania: {cid}")

        # proyeccion de shortlisted tras aplicar add/remove/exclude -> tope 10
        shortlisted = {c for c, it in items.items() if it["status"] == "shortlisted"}
        shortlisted -= set(inp.remove)
        shortlisted -= {ex.cell_id for ex in inp.exclude}
        shortlisted |= set(inp.add)
        if len(shortlisted) > MAX_ITEMS_POR_CAMPANA:
            raise ToolError(f"maximo {MAX_ITEMS_POR_CAMPANA} items por campania (quedarian {len(shortlisted)})")

        diffs: list[Diff] = []
        for cid in inp.add:
            before = items.get(cid, {}).get("status")
            diffs.append(Diff(entity="campaign_items", id=f"{inp.campaign_id}/{cid}",
                              field="status", before=before, after="shortlisted"))
        for ex in inp.exclude:
            before = items.get(ex.cell_id, {}).get("status")
            diffs.append(Diff(entity="campaign_items", id=f"{inp.campaign_id}/{ex.cell_id}",
                              field="status", before=before, after="excluded"))
            diffs.append(Diff(entity="campaign_items", id=f"{inp.campaign_id}/{ex.cell_id}",
                              field="reason", before=items.get(ex.cell_id, {}).get("reason"),
                              after=ex.motivo))
        for cid in inp.remove:
            diffs.append(Diff(entity="campaign_items", id=f"{inp.campaign_id}/{cid}",
                              field="status", before=items[cid]["status"], after=None))

        if not diffs:
            raise ToolError("la propuesta no cambia nada (add/remove/exclude vacios)")

        selected = inp.add + [ex.cell_id for ex in inp.exclude] + inp.remove
        return self._persist_proposal(
            tool="proponer_cambio_campana", skill="planificar_campana", proposed_by=inp.proposed_by,
            base_version=camp["version"], selected_ids=selected, diffs=diffs,
            justificacion=f"Cambios en {inp.campaign_id}: +{len(inp.add)} / -{len(inp.remove)} / excl {len(inp.exclude)}",
        )

    # =======================================================================
    # Tool 2 — proponer_filtro_perfil
    # =======================================================================
    def proponer_filtro_perfil(self, inp: ProponerFiltroPerfilInput) -> ProposalOut:
        self._check_enabled()
        profile = self.repo.get_profile(inp.profile_id)
        if not profile:
            raise ToolError(f"perfil inexistente: {inp.profile_id}")

        # celdas de las campanias del perfil que quedarian afuera (pendiente > umbral)
        afuera = []
        for campaign_id in self.repo.list_campaigns_by_profile(inp.profile_id):
            for it in self.repo.list_campaign_items(campaign_id):
                if it["status"] != "shortlisted":
                    continue
                cell = self.repo.get_cell(it["cell_id"], profile["body"], profile["mission_type"])
                slope = cell.get("slope_mean_deg") if cell else None
                if isinstance(slope, (int, float)) and slope > inp.max_slope_deg:
                    afuera.append({"campaign_id": campaign_id, "cell_id": it["cell_id"],
                                   "slope_mean_deg": round(float(slope), 3),
                                   "excede_por": round(float(slope) - inp.max_slope_deg, 3)})

        before = (profile.get("hard_filters") or {}).get("max_slope_deg")
        diffs = [Diff(entity="mission_profiles", id=inp.profile_id, field="max_slope_deg",
                      before=before, after=inp.max_slope_deg)]
        # evidencia: celdas que saldrian (no modifica nada, solo informa en el diff)
        for a in afuera:
            diffs.append(Diff(entity="campaign_items", id=f"{a['campaign_id']}/{a['cell_id']}",
                              field="filtro_pendiente",
                              before=f"slope {a['slope_mean_deg']} deg",
                              after=f"excluida (+{a['excede_por']} deg sobre {inp.max_slope_deg})"))

        return self._persist_proposal(
            tool="proponer_filtro_perfil", skill="planificar_campana", proposed_by=inp.proposed_by,
            base_version=profile["version"], selected_ids=[a["cell_id"] for a in afuera], diffs=diffs,
            justificacion=f"Pendiente maxima {inp.max_slope_deg} deg en {inp.profile_id}; {len(afuera)} celda(s) saldrian.",
        )

    # =======================================================================
    # Tool 3 — proponer_interpretacion
    # =======================================================================
    async def proponer_interpretacion(self, inp: ProponerInterpretacionInput) -> ProposalOut:
        self._check_enabled()
        tp = result_builder.target_profile(inp.target_id)
        if not tp or not tp[0]:
            raise ToolError(f"target desconocido: {inp.target_id}")
        body, mission_type = tp
        cell = self.repo.get_cell(inp.cell_id, body, mission_type)
        if not cell:
            raise ToolError(f"celda inexistente en el perfil {body}_{mission_type}: {inp.cell_id}")

        result = result_builder.build_result(cell, inp.target_id)
        provider = self._provider_or_default()

        from backend.analyst.analyst import interpret as analyst_interpret
        interp, problems = await analyst_interpret(result, provider)
        if interp is None:
            # un reintento ya ocurrio dentro de interpret(); se informa la falla
            raise ToolError(f"interpretacion rechazada (esquema/checker): {problems}")

        published = self.repo.get_published_interpretation(inp.cell_id, inp.target_id)
        base_version = self.repo.get_interpretation_version(inp.cell_id, inp.target_id)
        diffs = [Diff(entity="interpretations", id=f"{inp.cell_id}/{inp.target_id}",
                      field="content",
                      before=(published or {}).get("content"), after=interp)]
        model = interp.get("model")
        return self._persist_proposal(
            tool="proponer_interpretacion", skill="curar_interpretacion", proposed_by=inp.proposed_by,
            base_version=base_version, selected_ids=[inp.cell_id], diffs=diffs,
            justificacion=f"Borrador de interpretacion para {inp.cell_id} / {inp.target_id} (paso esquema + checker).",
            provider=type(provider).__name__, model=model,
        )

    # =======================================================================
    # Tool 4 — confirmar_propuesta (UNICA que escribe en negocio)
    # =======================================================================
    def confirmar_propuesta(self, inp: ConfirmarPropuestaInput) -> ConfirmResult:
        self._check_enabled()
        with self.repo.transaction():
            p = self.repo.get_proposal(inp.proposal_id)
            if not p:
                raise ToolError(f"propuesta inexistente: {inp.proposal_id}")
            if p["status"] != ProposalStatus.AWAITING_HUMAN_APPROVAL.value:
                raise ToolError(f"la propuesta ya esta {p['status']}")

            # --- autorizacion: no cambia negocio, NO mata la propuesta (sigue
            #     AWAITING para un lider valido) y el intento queda en auditoria.
            if inp.role.value != "lider":
                self.repo.append_audit(self._decision_audit(p, inp, "rechazo: rol no autorizado"))
                return ConfirmResult(status=ProposalStatus.AWAITING_HUMAN_APPROVAL,
                                     proposal_id=inp.proposal_id,
                                     reason="solo el lider aprueba una propuesta")
            if inp.reviewed_by == p["proposed_by"]:
                self.repo.append_audit(self._decision_audit(p, inp, "rechazo: autoaprobacion"))
                return ConfirmResult(status=ProposalStatus.AWAITING_HUMAN_APPROVAL,
                                     proposal_id=inp.proposal_id,
                                     reason="el proponente no puede aprobar su propia propuesta")

            # --- vencimiento ---
            if self._now() > _as_dt(p["expires_at"]):
                self.repo.set_proposal_status(inp.proposal_id, ProposalStatus.EXPIRED.value, inp.reviewed_by)
                self.repo.append_audit(self._decision_audit(p, inp, "EXPIRED (vencida)"))
                return ConfirmResult(status=ProposalStatus.EXPIRED, proposal_id=inp.proposal_id,
                                     reason="propuesta vencida")

            # --- rechazo explicito ---
            if not inp.approved:
                self.repo.set_proposal_status(inp.proposal_id, ProposalStatus.CANCELLED_BY_HUMAN.value, inp.reviewed_by)
                self.repo.append_audit(self._decision_audit(p, inp, "CANCELLED_BY_HUMAN"))
                return ConfirmResult(status=ProposalStatus.CANCELLED_BY_HUMAN, proposal_id=inp.proposal_id,
                                     reason="rechazada por el lider")

            # --- aprobado: chequeo STALE y aplicacion (unica escritura) ---
            applied = self._apply(p)
            if applied is None:
                self.repo.set_proposal_status(inp.proposal_id, ProposalStatus.STALE.value, inp.reviewed_by)
                self.repo.append_audit(self._decision_audit(p, inp, "STALE (version base cambio)"))
                return ConfirmResult(status=ProposalStatus.STALE, proposal_id=inp.proposal_id,
                                     reason="la version base cambio antes de aprobar")

            self.repo.set_proposal_status(inp.proposal_id, ProposalStatus.COMMITTED.value, inp.reviewed_by)
            self.repo.append_audit(self._decision_audit(p, inp, "COMMITTED"))
            self.repo.append_audit({
                "stage": "commit", "actor": inp.reviewed_by, "role": inp.role.value,
                "proposal_id": p["proposal_id"], "selected_ids": p.get("selected_ids"),
                "skill": p["skill"], "mcp_tool": p["tool"],
                "payload": {"json_patch": applied},
            })
            return ConfirmResult(status=ProposalStatus.COMMITTED, proposal_id=inp.proposal_id,
                                 json_patch=applied)

    # --- aplicacion del diff segun la tool; None si la version base cambio (STALE) ---
    def _apply(self, p: dict) -> Optional[list[dict]]:
        tool = p["tool"]
        diffs = p["diffs"]
        base_version = p["base_version"]

        if tool == "proponer_cambio_campana":
            campaign_id = diffs[0]["id"].split("/", 1)[0]
            camp = self.repo.get_campaign(campaign_id)
            if not camp or camp["version"] != base_version:
                return None
            add, remove, exclude = [], [], []
            reasons = {d["id"]: d["after"] for d in diffs if d["field"] == "reason"}
            for d in diffs:
                if d["field"] != "status":
                    continue
                cid = d["id"].split("/", 1)[1]
                if d["after"] == "shortlisted":
                    add.append(cid)
                elif d["after"] == "excluded":
                    exclude.append({"cell_id": cid, "motivo": reasons.get(d["id"], "")})
                elif d["after"] is None:
                    remove.append(cid)
            new_v = self.repo.apply_campaign_change(campaign_id, add, remove, exclude,
                                                    added_by=p["proposed_by"], expected_version=base_version)
            if new_v is None:
                return None
            return [_patch(d) for d in diffs]

        if tool == "proponer_filtro_perfil":
            d0 = diffs[0]
            profile = self.repo.get_profile(d0["id"])
            if not profile or profile["version"] != base_version:
                return None
            new_v = self.repo.set_profile_filter(d0["id"], d0["after"], expected_version=base_version)
            if new_v is None:
                return None
            return [_patch(diffs[0])]

        if tool == "proponer_interpretacion":
            d0 = diffs[0]
            cell_id, target_id = d0["id"].split("/", 1)
            if self.repo.get_interpretation_version(cell_id, target_id) != base_version:
                return None
            content = d0["after"]
            new_v = self.repo.publish_interpretation(
                cell_id, target_id, content.get("body"), content.get("mission_type"),
                content, provider=None, model=content.get("model"),
                checker_ok=True, approved_by=p.get("reviewed_by") or "lider",
                expected_version=base_version)
            if new_v is None:
                return None
            return [_patch(d0)]

        raise ToolError(f"tool desconocida en la propuesta: {tool}")

    def _decision_audit(self, p: dict, inp: ConfirmarPropuestaInput, outcome: str) -> dict:
        return {
            "stage": "decision", "actor": inp.reviewed_by, "role": inp.role.value,
            "proposal_id": p["proposal_id"], "selected_ids": p.get("selected_ids"),
            "skill": p["skill"], "mcp_tool": p["tool"],
            "payload": {"approved": inp.approved, "outcome": outcome},
        }

    # =======================================================================
    # Resources (solo lectura)
    # =======================================================================
    def resource_cell(self, cell_id: str) -> dict:
        rows = self.repo.get_cells(cell_id)
        return {"cell_id": cell_id, "profiles": [
            {"body": r["body"], "mission_type": r["mission_type"], "scores": r.get("scores"),
             "values": r.get("values"), "environment_tags": r.get("environment_tags"),
             "is_known_analog": r.get("is_known_analog"), "slope_mean_deg": r.get("slope_mean_deg")}
            for r in rows]}

    def resource_campaign(self, campaign_id: str) -> dict:
        camp = self.repo.get_campaign(campaign_id)
        if not camp:
            return {"error": f"campania inexistente: {campaign_id}"}
        profile = self.repo.get_profile(camp["profile_id"])
        return {"campaign": camp, "profile": profile,
                "items": self.repo.list_campaign_items(campaign_id)}

    def resource_profile(self, profile_id: str) -> dict:
        p = self.repo.get_profile(profile_id)
        return p or {"error": f"perfil inexistente: {profile_id}"}

    def resource_interpretations(self, cell_id: str) -> dict:
        return {"cell_id": cell_id,
                "published": self.repo.get_cells(cell_id) and self._published_for_cell(cell_id)}

    def _published_for_cell(self, cell_id: str) -> list[dict]:
        # busca publicadas para cualquiera de los targets conocidos de la celda
        out = []
        for r in self.repo.get_cells(cell_id):
            for target_id in (r.get("scores") or {}).get("topography", {}).keys() if r.get("scores") else []:
                pub = self.repo.get_published_interpretation(cell_id, target_id)
                if pub:
                    out.append(pub)
        return out

    def resource_proposals_pending(self) -> dict:
        # Serializa cualquier datetime (expires_at/created_at) a texto: el recurso
        # se expone por FastMCP (JSON) y un datetime crudo rompia /health -> 503.
        pend = [{k: (v.isoformat() if hasattr(v, "isoformat") else v)
                 for k, v in dict(p).items()}
                for p in self.repo.list_pending_proposals()]
        return {"pending": pend}


def _as_dt(v):
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(str(v))


def _patch(d: dict) -> dict:
    return {"op": "replace" if d.get("after") is not None else "remove",
            "path": f"/{d['entity']}/{d['id']}/{d['field']}", "value": d.get("after")}
