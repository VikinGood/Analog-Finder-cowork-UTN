"""audit_trace con hash encadenado (solo insercion).

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

Cada fila guarda el hash de la anterior (prev_hash) y su propio hash sobre una
serializacion canonica de los campos estables + prev_hash. Sin UPDATE ni DELETE:
la cadena es inmutable. Se exporta a audit_trace.jsonl para el informe.
"""

from __future__ import annotations

import hashlib
import json

# Campos que entran al hash, en orden fijo. 'ts' queda fuera a proposito: la columna
# es timestamptz y se re-normaliza al leer, lo que rompe el recalculo del hash desde la
# base. selected_ids y payload se guardan como TEXTO canonico (ver prepare) para que el
# round-trip por jsonb sea exacto (jsonb re-normaliza numeros). 'id' (serial) no entra.
HASH_FIELDS = (
    "stage", "actor", "role", "proposal_id", "selected_ids",
    "skill", "mcp_tool", "provider", "model", "payload", "prev_hash",
)

GENESIS = "0" * 64  # prev_hash de la primera fila


def canonical(obj) -> str:
    """JSON canonico: claves ordenadas, sin espacios, UTF-8, estable."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def row_hash(row: dict) -> str:
    """Hash de una fila de auditoria a partir de HASH_FIELDS (incluye prev_hash)."""
    material = canonical({k: row.get(k) for k in HASH_FIELDS})
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def prepare(row: dict, prev_hash: str) -> dict:
    """Normaliza una fila para hashear y guardar de forma reproducible desde la base.

    selected_ids y payload se convierten a texto canonico: asi el valor que se guarda
    en jsonb y el que se lee de vuelta son byte a byte iguales (jsonb no re-normaliza
    cadenas), y el hash recalculado al verificar coincide.
    """
    full = {
        "stage": row.get("stage"),
        "actor": row.get("actor"),
        "role": row.get("role"),
        "proposal_id": row.get("proposal_id"),
        "selected_ids": canonical(row.get("selected_ids")),
        "skill": row.get("skill"),
        "mcp_tool": row.get("mcp_tool"),
        "provider": row.get("provider"),
        "model": row.get("model"),
        "payload": canonical(row.get("payload")),
        "prev_hash": prev_hash,
    }
    full["hash"] = row_hash(full)
    return full


def verify_chain(rows: list[dict]) -> list[str]:
    """Devuelve la lista de problemas; vacia si la cadena es valida.

    rows: filas ordenadas por id ascendente, cada una con los HASH_FIELDS y 'hash'.
    """
    problems: list[str] = []
    prev = GENESIS
    for i, r in enumerate(rows):
        if r.get("prev_hash") != prev:
            problems.append(f"fila {i}: prev_hash no encadena (esperado {prev[:8]}, vino {str(r.get('prev_hash'))[:8]})")
        expected = row_hash(r)
        if r.get("hash") != expected:
            problems.append(f"fila {i}: hash recalculado no coincide (fila alterada)")
        prev = r.get("hash")
    return problems
