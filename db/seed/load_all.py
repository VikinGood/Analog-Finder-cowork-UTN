#!/usr/bin/env python3
"""
load_all.py — Carga inicial de la base (fase 1, Entrega 2 UTN).

Lee los datos del repo congelado del hackathon y llena la base:
  - mission_profiles  <- config/missions/<body>-<mission>.json
  - cells             <- frontend/public/data/<body>_<mission>.json (GeoJSON)
  - users (demo)      <- analista1 / lider1

Idempotente: se puede volver a correr (UPSERT). Conecta como el dueño de las
tablas (superusuario del contenedor), no como mcp_rw: cells queda de solo
lectura para la aplicación.

Conexión: variable DATABASE_URL, o las PG* estándar (PGHOST, PGPORT, PGUSER,
PGPASSWORD, PGDATABASE).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
MISSIONS_DIR = ROOT / "config" / "missions"
DATA_DIR = ROOT / "frontend" / "public" / "data"

# perfil -> (archivo de datos, archivo de misión)
PROFILES = {
    "mars_base":    ("mars_base.json",    "mars-base.json"),
    "mars_landing": ("mars_landing.json", "mars-landing.json"),
    "moon_base":    ("moon_base.json",    "moon-base.json"),
    "moon_landing": ("moon_landing.json", "moon-landing.json"),
}

DEMO_USERS = [("analista1", "analista"), ("lider1", "lider")]

BATCH = 500


def connect() -> psycopg.Connection:
    dsn = os.environ.get("DATABASE_URL")
    if dsn:
        return psycopg.connect(dsn)
    # libpq lee PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE del entorno
    return psycopg.connect()


def num_or_none(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def load_profiles(conn) -> int:
    n = 0
    for profile_id, (_data_file, mission_file) in PROFILES.items():
        mpath = MISSIONS_DIR / mission_file
        m = json.loads(mpath.read_text(encoding="utf-8"))
        body = m["body"]
        mission_type = m["mission_type"]
        weights = m.get("default_weights", {})
        hard_filters = {}
        if "topography_hard_cap_slope_deg" in m:
            hard_filters["max_slope_deg"] = m["topography_hard_cap_slope_deg"]
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO mission_profiles
                    (profile_id, body, mission_type, weights, hard_filters, version)
                VALUES (%s, %s, %s, %s, %s, 1)
                ON CONFLICT (profile_id) DO UPDATE SET
                    body = EXCLUDED.body,
                    mission_type = EXCLUDED.mission_type,
                    weights = EXCLUDED.weights,
                    hard_filters = EXCLUDED.hard_filters
                """,
                (profile_id, body, mission_type,
                 json.dumps(weights), json.dumps(hard_filters)),
            )
        n += 1
    conn.commit()
    return n


def load_cells(conn) -> int:
    total = 0
    insert = """
        INSERT INTO cells
            (cell_id, body, mission_type, lat, lon, region_hint, land_fraction,
             is_known_analog, known_analog_name, environment_tags, scores,
             "values", confidence, slope_mean_deg)
        VALUES
            (%(cell_id)s, %(body)s, %(mission_type)s, %(lat)s, %(lon)s,
             %(region_hint)s, %(land_fraction)s, %(is_known_analog)s,
             %(known_analog_name)s, %(environment_tags)s, %(scores)s,
             %(values)s, %(confidence)s, %(slope_mean_deg)s)
        ON CONFLICT (cell_id, body, mission_type) DO UPDATE SET
            lat = EXCLUDED.lat, lon = EXCLUDED.lon,
            region_hint = EXCLUDED.region_hint,
            land_fraction = EXCLUDED.land_fraction,
            is_known_analog = EXCLUDED.is_known_analog,
            known_analog_name = EXCLUDED.known_analog_name,
            environment_tags = EXCLUDED.environment_tags,
            scores = EXCLUDED.scores, "values" = EXCLUDED."values",
            confidence = EXCLUDED.confidence,
            slope_mean_deg = EXCLUDED.slope_mean_deg
    """
    for profile_id, (data_file, _mission_file) in PROFILES.items():
        body, mission_type = profile_id.split("_", 1)
        dpath = DATA_DIR / data_file
        fc = json.loads(dpath.read_text(encoding="utf-8"))
        feats = fc.get("features", [])
        batch, count = [], 0
        with conn.cursor() as cur:
            for ft in feats:
                p = ft.get("properties", {})
                values = p.get("values", {}) or {}
                slope = None
                sm = values.get("slope_mean_deg")
                if isinstance(sm, dict):
                    slope = num_or_none(sm.get("value"))
                batch.append({
                    "cell_id": p["cell_id"],
                    "body": body,
                    "mission_type": mission_type,
                    "lat": p.get("lat_center"),
                    "lon": p.get("lon_center"),
                    "region_hint": p.get("region_hint"),
                    "land_fraction": p.get("land_fraction"),
                    "is_known_analog": bool(p.get("is_known_analog", False)),
                    "known_analog_name": p.get("known_analog_name"),
                    "environment_tags": p.get("environment_tags", []) or [],
                    "scores": json.dumps(p.get("scores", {})),
                    "values": json.dumps(values),
                    "confidence": json.dumps(p.get("confidence", {})),
                    "slope_mean_deg": slope,
                })
                count += 1
                if len(batch) >= BATCH:
                    cur.executemany(insert, batch)
                    batch.clear()
            if batch:
                cur.executemany(insert, batch)
        conn.commit()
        print(f"  {profile_id}: {count} celdas")
        total += count
    return total


def load_users(conn) -> int:
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO users (username, role) VALUES (%s, %s)
               ON CONFLICT (username) DO UPDATE SET role = EXCLUDED.role""",
            DEMO_USERS,
        )
    conn.commit()
    return len(DEMO_USERS)


def main() -> int:
    missing = [p for _, (p, _m) in PROFILES.items()
               if not (DATA_DIR / p).exists()]
    if missing:
        print(f"ERROR: faltan archivos de datos en {DATA_DIR}: {missing}",
              file=sys.stderr)
        return 2

    with connect() as conn:
        np = load_profiles(conn)
        print(f"mission_profiles: {np} perfiles")
        nc = load_cells(conn)
        print(f"cells: {nc} celdas en total")
        nu = load_users(conn)
        print(f"users (demo): {nu}")
    print("Carga completa.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
