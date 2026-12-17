"""Conexiones PostgreSQL por rol (fase 2).

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

El servidor MCP usa SIEMPRE el rol mcp_rw (unica escritura). bridge_ro y owner
estan aca solo para los tests (Prueba 1: bridge_ro no puede escribir).
Las claves salen del entorno (.env), nunca del repo.
"""

from __future__ import annotations

import os


def _dsn(user: str, password: str) -> str:
    host = os.environ.get("PGHOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5432")
    db = os.environ.get("POSTGRES_DB", "analog_utn")
    return f"host={host} port={port} dbname={db} user={user} password={password}"


def dsn_mcp_rw() -> str:
    return _dsn("mcp_rw", os.environ.get("MCP_RW_PASSWORD", ""))


def dsn_bridge_ro() -> str:
    return _dsn("bridge_ro", os.environ.get("BRIDGE_RO_PASSWORD", ""))


def dsn_owner() -> str:
    return _dsn(os.environ.get("POSTGRES_USER", "analog_owner"),
                os.environ.get("POSTGRES_PASSWORD", ""))


def connect(dsn: str, autocommit: bool = False):
    import psycopg
    return psycopg.connect(dsn, autocommit=autocommit)
