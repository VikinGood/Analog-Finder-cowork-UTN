"""Arma el `result` que espera backend/analyst a partir de una fila de la base.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

El target (body, mission_type, cannot_reproduce) sale de data/processed/targets.json;
pesos y caracteristicas por defecto de config/missions; nombres de caracteristica de
config/characteristics.json. Nunca se inventan valores: lo que no esta, queda vacio.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def _targets() -> dict:
    p = ROOT / "data" / "processed" / "targets.json"
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("targets", {})


@lru_cache(maxsize=1)
def _char_names() -> dict:
    p = ROOT / "config" / "characteristics.json"
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    chars = data.get("characteristics", data) if isinstance(data, dict) else data
    out = {}
    if isinstance(chars, list):
        for c in chars:
            if isinstance(c, dict) and c.get("id"):
                out[c["id"]] = c.get("name", c["id"])
    return out


@lru_cache(maxsize=8)
def _profile_config(profile_id: str) -> dict:
    # profile_id "mars_base" -> config/missions/mars-base.json
    fname = profile_id.replace("_", "-") + ".json"
    p = ROOT / "config" / "missions" / fname
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def target_profile(target_id: str) -> Optional[tuple[str, str]]:
    """(body, mission_type) del target, o None si no esta en el catalogo."""
    t = _targets().get(target_id)
    if not t:
        return None
    return t.get("body"), t.get("mission_type")


def build_result(cell_row: dict, target_id: str) -> dict:
    """result con la forma de backend.analyst.build_result, desde la fila de cells."""
    t = _targets().get(target_id, {"id": target_id})
    body = cell_row["body"]
    mission_type = cell_row["mission_type"]
    profile_id = f"{body}_{mission_type}"
    cfg = _profile_config(profile_id)
    selected = cfg.get("default_characteristics", [])
    weights = cfg.get("default_weights", {})
    names = _char_names()
    scores = cell_row.get("scores") or {}
    summary = {}
    for c in selected:
        v = (scores.get(c) or {}).get(target_id)
        if isinstance(v, (int, float)):
            summary[names.get(c, c)] = round(float(v), 3)
    return {
        "cell_id": cell_row["cell_id"],
        "lat_center": cell_row.get("lat"),
        "lon_center": cell_row.get("lon"),
        "region_hint": cell_row.get("region_hint"),
        "body": body,
        "mission_type": mission_type,
        "target": {
            "id": target_id,
            "name": t.get("name", target_id),
            "lat": t.get("lat"),
            "lon": t.get("lon"),
            "description": t.get("description"),
            "coordinate_status": t.get("coordinate_status"),
            "value_origin": t.get("coordinate_source"),
        },
        "selected_characteristics": selected,
        "weights": weights,
        "characteristic_summary_scores": summary,
        "missing_characteristics": [names.get(c, c) for c in selected
                                    if not isinstance((scores.get(c) or {}).get(target_id), (int, float))],
        "total_score": None,
        "coverage": None,
        "measured_values": cell_row.get("values") or {},
        "environment_tags": cell_row.get("environment_tags") or [],
        "confidence": "low" if "low" in (cell_row.get("confidence") or {}).values() else "medium",
        "cannot_reproduce": t.get("cannot_reproduce", []),
    }
