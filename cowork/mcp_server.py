"""Servidor FastMCP (transporte HTTP): Resources de solo lectura + 4 tools.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

Solo este servidor (rol mcp_rw) escribe en la base, y solo dentro de confirmar_propuesta.
Las tools proponer_* calculan el diff y crean una propuesta; no escriben en negocio.

Correr (en la VM 201, con la base del compose arriba):
    MCP_ENABLED=true PGHOST=localhost python -m cowork.mcp_server
El puente de la fase 3 lo consume como cliente MCP por HTTP (http://mcp:8000/mcp/).
"""

from __future__ import annotations

import os
from contextlib import contextmanager

try:
    # SDK oficial mcp v1 (y el estilo del kit del profe)
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError:
    # paquete standalone fastmcp (o mcp 2.x con fastmcp instalado aparte)
    from fastmcp import FastMCP

from cowork import db
from cowork.contracts import (ConfirmarPropuestaInput, ProponerCambioCampanaInput,
                              ProponerFiltroPerfilInput, ProponerInterpretacionInput)
from cowork.repo import PgRepository
from cowork.service import CoWorkService, ToolError

mcp = FastMCP("analog-finder-cowork")


def _enabled() -> bool:
    return os.environ.get("MCP_ENABLED", "true").lower() not in ("false", "0", "no")


@contextmanager
def _service():
    conn = db.connect(db.dsn_mcp_rw(), autocommit=False)
    try:
        yield CoWorkService(PgRepository(conn), mcp_enabled=_enabled())
    finally:
        conn.close()


def _err(exc: Exception) -> dict:
    return {"error": str(exc), "type": type(exc).__name__}


# ---------------------------------------------------------------------------
# Resources (solo lectura)
# ---------------------------------------------------------------------------

@mcp.resource("analog://cells/{cell_id}")
def res_cell(cell_id: str) -> dict:
    with _service() as svc:
        return svc.resource_cell(cell_id)


@mcp.resource("analog://campaigns/{campaign_id}")
def res_campaign(campaign_id: str) -> dict:
    with _service() as svc:
        return svc.resource_campaign(campaign_id)


@mcp.resource("analog://profiles/{profile_id}")
def res_profile(profile_id: str) -> dict:
    with _service() as svc:
        return svc.resource_profile(profile_id)


@mcp.resource("analog://interpretations/{cell_id}")
def res_interpretations(cell_id: str) -> dict:
    with _service() as svc:
        return svc.resource_interpretations(cell_id)


@mcp.resource("analog://proposals/pending")
def res_pending() -> dict:
    with _service() as svc:
        return svc.resource_proposals_pending()


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@mcp.tool()
def proponer_cambio_campana(campaign_id: str, proposed_by: str,
                            add: list[str] | None = None,
                            remove: list[str] | None = None,
                            exclude: list[dict] | None = None) -> dict:
    """Propone sumar/quitar/excluir celdas de una campania (con diff; no escribe)."""
    try:
        inp = ProponerCambioCampanaInput(campaign_id=campaign_id, proposed_by=proposed_by,
                                         add=add or [], remove=remove or [], exclude=exclude or [])
        with _service() as svc:
            return svc.proponer_cambio_campana(inp).model_dump()
    except (ToolError, ValueError) as exc:
        return _err(exc)


@mcp.tool()
def proponer_filtro_perfil(profile_id: str, max_slope_deg: float, proposed_by: str) -> dict:
    """Propone una pendiente maxima excluyente para el perfil (diff; no escribe)."""
    try:
        inp = ProponerFiltroPerfilInput(profile_id=profile_id, max_slope_deg=max_slope_deg,
                                        proposed_by=proposed_by)
        with _service() as svc:
            return svc.proponer_filtro_perfil(inp).model_dump()
    except (ToolError, ValueError) as exc:
        return _err(exc)


@mcp.tool()
async def proponer_interpretacion(cell_id: str, target_id: str, proposed_by: str) -> dict:
    """Propone publicar/regenerar la interpretacion IA de un sitio (diff; no escribe)."""
    try:
        inp = ProponerInterpretacionInput(cell_id=cell_id, target_id=target_id, proposed_by=proposed_by)
        with _service() as svc:
            out = await svc.proponer_interpretacion(inp)
            return out.model_dump()
    except (ToolError, ValueError) as exc:
        return _err(exc)


@mcp.tool()
def confirmar_propuesta(proposal_id: str, approved: bool, reviewed_by: str, role: str) -> dict:
    """Unica escritura: el lider aprueba o rechaza. Revisor != proponente."""
    try:
        inp = ConfirmarPropuestaInput(proposal_id=proposal_id, approved=approved,
                                      reviewed_by=reviewed_by, role=role)
        with _service() as svc:
            return svc.confirmar_propuesta(inp).model_dump()
    except (ToolError, ValueError) as exc:
        return _err(exc)


if __name__ == "__main__":
    # transporte HTTP (streamable) para el puente de la fase 3.
    # host 0.0.0.0 para que el contenedor del puente lo alcance por la red del compose.
    transport = os.environ.get("MCP_TRANSPORT", "streamable-http")
    if transport in ("http", "streamable-http", "sse"):
        host = os.environ.get("MCP_HOST", "0.0.0.0")
        port = int(os.environ.get("MCP_PORT_INTERNAL", "8000"))
        path = os.environ.get("MCP_PATH", "/mcp/")
        mcp.run(transport=transport, host=host, port=port, path=path)
    else:
        mcp.run(transport=transport)
