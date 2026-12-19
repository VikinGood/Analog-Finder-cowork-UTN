#!/usr/bin/env python3
"""Siembra una campaña demo para la demo por API de la fase 3 (idempotente).

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

La carga de fase 1 (db/seed/load_all.py) no crea campañas (ninguna de las 4 tools
crea una). La demo por API y el panel necesitan una campaña de arranque; acá se crea
CMP-001 "Atacama-rover" sobre el perfil mars_base. Datos de demo, sin información
personal. No toca cells/perfiles. Conecta como dueño (igual que la carga de fase 1).

Correr (en la VM 201, dentro del compose):
    docker compose --profile cowork run --rm -e PGHOST=db tests \
        python /repo/cowork/demo/seed_demo_campaign.py
"""
from __future__ import annotations

import sys

from cowork import db

DEMO_CAMPAIGN = ("CMP-001", "Atacama-rover (demo)", "mars_base", "draft", "analista1")


def main() -> int:
    conn = db.connect(db.dsn_owner(), autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM mission_profiles WHERE profile_id=%s", (DEMO_CAMPAIGN[2],))
            if not cur.fetchone():
                print(f"ERROR: falta el perfil {DEMO_CAMPAIGN[2]} (corré la carga de fase 1 primero)",
                      file=sys.stderr)
                return 2
            cur.execute(
                """INSERT INTO campaigns (campaign_id, name, profile_id, status, version, created_by)
                   VALUES (%s, %s, %s, %s, 1, %s)
                   ON CONFLICT (campaign_id) DO UPDATE SET
                       name = EXCLUDED.name, profile_id = EXCLUDED.profile_id""",
                DEMO_CAMPAIGN,
            )
        print(f"campaña demo lista: {DEMO_CAMPAIGN[0]} ({DEMO_CAMPAIGN[1]}) sobre {DEMO_CAMPAIGN[2]}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
