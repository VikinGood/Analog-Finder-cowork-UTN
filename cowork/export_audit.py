"""Exporta audit_trace a audit_trace.jsonl y verifica la cadena de hash.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

Uso (con la base del compose arriba y el entorno cargado):
    PGHOST=localhost python -m cowork.export_audit --out audit_trace.jsonl
Sale con codigo != 0 si la cadena no verifica (sirve de evidencia en el informe).
"""

from __future__ import annotations

import argparse
import json
import sys

from cowork import audit, db
from cowork.repo import PgRepository


def _decode(rows: list[dict]) -> list[dict]:
    """selected_ids y payload se guardan como texto canonico; los vuelve a objeto."""
    out = []
    for r in rows:
        d = dict(r)
        for k in ("selected_ids", "payload"):
            v = d.get(k)
            if isinstance(v, str):
                try:
                    d[k] = json.loads(v)
                except Exception:
                    pass
        out.append(d)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="audit_trace.jsonl")
    args = ap.parse_args()

    conn = db.connect(db.dsn_mcp_rw(), autocommit=True)
    try:
        rows = PgRepository(conn).list_audit()
    finally:
        conn.close()

    problems = audit.verify_chain(rows)   # verifica sobre el texto canonico tal cual se guardo
    with open(args.out, "w", encoding="utf-8") as f:
        for r in _decode(rows):
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")

    print(f"Exportadas {len(rows)} filas a {args.out}")
    if problems:
        print("CADENA INVALIDA:", *problems, sep="\n  ")
        return 1
    print("Cadena de hash VALIDA (encadenada desde el genesis).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
