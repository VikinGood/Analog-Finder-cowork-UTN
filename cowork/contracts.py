"""Contratos Pydantic: todo lo que entra a una tool se valida con valores cerrados.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

Lo que el LLM devuelve pasa por estos modelos antes de llegar a una tool; un valor
fuera de rango (p. ej. max_slope_deg=999) lo rechaza Pydantic (Prueba 3).
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ---------------------------------------------------------------------------
# Enumeraciones (valores cerrados)
# ---------------------------------------------------------------------------

class Role(str, Enum):
    analista = "analista"
    lider = "lider"


class ProposalStatus(str, Enum):
    AWAITING_HUMAN_APPROVAL = "AWAITING_HUMAN_APPROVAL"
    COMMITTED = "COMMITTED"
    CANCELLED_BY_HUMAN = "CANCELLED_BY_HUMAN"
    EXPIRED = "EXPIRED"
    STALE = "STALE"


class CampaignItemStatus(str, Enum):
    shortlisted = "shortlisted"
    excluded = "excluded"


# ---------------------------------------------------------------------------
# Actor e intencion (UI -> puente -> MCP)
# ---------------------------------------------------------------------------

class Actor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user: str = Field(min_length=1)
    role: Role


class IntentPayload(BaseModel):
    """Payload de intencion que arma el puente desde la UI."""
    model_config = ConfigDict(extra="forbid")
    selected_ids: list[str] = Field(default_factory=list)
    current_view: str
    human_intent: str
    constraints: dict = Field(default_factory=dict)
    actor: Actor


# ---------------------------------------------------------------------------
# Entradas de las tools de propuesta (proponer_*)
# ---------------------------------------------------------------------------

class ExcludeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cell_id: str = Field(min_length=1)
    # motivo obligatorio al excluir (lo exige el contrato, no solo la base)
    motivo: str = Field(min_length=1)


class ProponerCambioCampanaInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    campaign_id: str = Field(min_length=1)
    add: list[str] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)
    exclude: list[ExcludeItem] = Field(default_factory=list)
    proposed_by: str = Field(min_length=1)

    @field_validator("add", "remove")
    @classmethod
    def _no_blanks(cls, v: list[str]) -> list[str]:
        if any((not isinstance(x, str)) or (not x.strip()) for x in v):
            raise ValueError("cell_id vacio en add/remove")
        return v


class ProponerFiltroPerfilInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_id: str = Field(min_length=1)
    # rango duro 0-45 grados: el valor invalido del LLM muere aca
    max_slope_deg: float = Field(ge=0.0, le=45.0)
    proposed_by: str = Field(min_length=1)


class ProponerInterpretacionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cell_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    proposed_by: str = Field(min_length=1)


class ConfirmarPropuestaInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposal_id: str = Field(min_length=1)
    approved: bool
    reviewed_by: str = Field(min_length=1)
    role: Role


# ---------------------------------------------------------------------------
# Salidas (MCP -> UI)
# ---------------------------------------------------------------------------

class Diff(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity: str
    id: str
    field: str
    before: object = None
    after: object = None


class ProposalOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposal_id: str
    status: ProposalStatus
    skill: str
    tool: str
    proposed_by: str
    reviewed_by: Optional[str] = None
    base_version: int
    selected_ids: list[str] = Field(default_factory=list)
    expires_at: str
    justificacion: Optional[str] = None
    diffs: list[Diff] = Field(default_factory=list)


class ConfirmResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: ProposalStatus
    proposal_id: str
    reason: Optional[str] = None
    json_patch: list[dict] = Field(default_factory=list)
