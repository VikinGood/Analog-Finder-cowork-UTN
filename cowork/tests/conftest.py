"""Fixtures de los tests de fase 2.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

- seed_fake(): repo en memoria con una campania, un perfil y celdas de prueba.
- db_env / pg_conn: base real del compose; si no hay base, los tests de prueba se saltan.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cowork.repo import FakeRepository  # noqa: E402

# Celdas de prueba (perfil mars_base). slope elegido para el filtro de pendiente.
TEST_PROFILE = "mars_base"
TEST_BODY, TEST_MISSION = "mars", "base"
TEST_TARGET = "arcadia_planitia"
TEST_CAMPAIGN = "CMP-TEST"
TEST_CELLS = [
    ("E_TEST_A", 5.0),
    ("E_TEST_B", 8.0),
    ("E_TEST_C", 20.0),   # supera un filtro de 15 grados
    ("E_TEST_D", 3.0),
]


def seed_fake() -> FakeRepository:
    repo = FakeRepository()
    repo.profiles[TEST_PROFILE] = {
        "profile_id": TEST_PROFILE, "body": TEST_BODY, "mission_type": TEST_MISSION,
        "weights": {"topography": 1.0}, "hard_filters": {"max_slope_deg": 12}, "version": 1,
    }
    repo.campaigns[TEST_CAMPAIGN] = {
        "campaign_id": TEST_CAMPAIGN, "name": "Campania de prueba", "profile_id": TEST_PROFILE,
        "status": "draft", "version": 1, "created_by": "analista1",
    }
    for cid, slope in TEST_CELLS:
        repo.cells[(cid, TEST_BODY, TEST_MISSION)] = {
            "cell_id": cid, "body": TEST_BODY, "mission_type": TEST_MISSION,
            "lat": 0.0, "lon": 0.0, "region_hint": None, "land_fraction": 1.0,
            "is_known_analog": False, "known_analog_name": None, "environment_tags": [],
            "scores": {"topography": {TEST_TARGET: 0.9}}, "values": {}, "confidence": {},
            "slope_mean_deg": slope,
        }
    return repo


@pytest.fixture
def fake_repo() -> FakeRepository:
    return seed_fake()


# ---------------------------------------------------------------------------
# Base real (compose). Se salta si no hay conexion.
# ---------------------------------------------------------------------------

def _load_env():
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except Exception:
        pass


@pytest.fixture(scope="session")
def pg():
    """Conexiones por rol contra la base del compose. Skip si no hay base."""
    _load_env()
    try:
        import psycopg  # noqa: F401
        from cowork import db
        conn = db.connect(db.dsn_owner(), autocommit=True)
    except Exception as exc:  # psycopg ausente o base inaccesible
        pytest.skip(f"sin base PostgreSQL del compose: {exc}")
    conn.close()
    from cowork import db
    return db
