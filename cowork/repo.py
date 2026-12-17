"""Capa de persistencia: la logica de negocio no toca SQL directamente.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

- Repo            : interfaz abstracta.
- PgRepository    : PostgreSQL 16 real, rol mcp_rw (la VM). Unica escritura del sistema.
- FakeRepository  : en memoria, para validar el ciclo de propuesta sin base.

El hash encadenado de audit_trace se calcula en append_audit (cowork/audit.py).
En PostgreSQL un lock de transaccion serializa los append para que prev_hash no
se pise entre llamadas concurrentes.
"""

from __future__ import annotations

import copy
from abc import ABC, abstractmethod
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator, Optional

from cowork import audit

# Clave arbitraria del advisory lock que serializa los INSERT en audit_trace.
_AUDIT_LOCK_KEY = 710_201  # "fase 2 / VM 201"


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Repo(ABC):
    # --- transaccion --------------------------------------------------------
    @abstractmethod
    def transaction(self) -> Iterator[None]: ...

    # --- cells (solo lectura) ----------------------------------------------
    @abstractmethod
    def get_cells(self, cell_id: str) -> list[dict]: ...
    @abstractmethod
    def cell_exists(self, cell_id: str, body: str, mission_type: str) -> bool: ...
    @abstractmethod
    def get_cell(self, cell_id: str, body: str, mission_type: str) -> Optional[dict]: ...

    # --- profiles -----------------------------------------------------------
    @abstractmethod
    def get_profile(self, profile_id: str) -> Optional[dict]: ...
    @abstractmethod
    def set_profile_filter(self, profile_id: str, max_slope_deg: float, expected_version: int) -> Optional[int]: ...

    # --- campaigns ----------------------------------------------------------
    @abstractmethod
    def get_campaign(self, campaign_id: str) -> Optional[dict]: ...
    @abstractmethod
    def list_campaign_items(self, campaign_id: str) -> list[dict]: ...
    @abstractmethod
    def list_campaigns_by_profile(self, profile_id: str) -> list[str]: ...
    @abstractmethod
    def apply_campaign_change(self, campaign_id: str, add: list[str], remove: list[str],
                              exclude: list[dict], added_by: str, expected_version: int) -> Optional[int]: ...

    # --- interpretations ----------------------------------------------------
    @abstractmethod
    def get_published_interpretation(self, cell_id: str, target_id: str) -> Optional[dict]: ...
    @abstractmethod
    def get_interpretation_version(self, cell_id: str, target_id: str) -> int: ...
    @abstractmethod
    def publish_interpretation(self, cell_id: str, target_id: str, body: Optional[str], mission_type: Optional[str],
                               content: dict, provider: Optional[str], model: Optional[str],
                               checker_ok: bool, approved_by: str, expected_version: int) -> Optional[int]: ...

    # --- proposals ----------------------------------------------------------
    @abstractmethod
    def insert_proposal(self, p: dict) -> None: ...
    @abstractmethod
    def get_proposal(self, proposal_id: str) -> Optional[dict]: ...
    @abstractmethod
    def set_proposal_status(self, proposal_id: str, status: str, reviewed_by: Optional[str] = None) -> None: ...
    @abstractmethod
    def list_pending_proposals(self) -> list[dict]: ...

    # --- audit --------------------------------------------------------------
    @abstractmethod
    def append_audit(self, row: dict) -> dict: ...
    @abstractmethod
    def list_audit(self) -> list[dict]: ...


# ===========================================================================
# PostgreSQL (la VM) — rol mcp_rw
# ===========================================================================

class PgRepository(Repo):
    def __init__(self, conn):
        # psycopg.Connection con autocommit=False
        self.conn = conn

    @contextmanager
    def transaction(self) -> Iterator[None]:
        try:
            yield
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    # --- cells --------------------------------------------------------------
    def get_cells(self, cell_id: str) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute(
                """SELECT cell_id, body, mission_type, lat, lon, region_hint, land_fraction,
                          is_known_analog, known_analog_name, environment_tags, scores,
                          "values", confidence, slope_mean_deg
                   FROM cells WHERE cell_id = %s
                   ORDER BY body, mission_type""", (cell_id,))
            cols = [d.name for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def cell_exists(self, cell_id: str, body: str, mission_type: str) -> bool:
        with self.conn.cursor() as cur:
            cur.execute("SELECT 1 FROM cells WHERE cell_id=%s AND body=%s AND mission_type=%s",
                        (cell_id, body, mission_type))
            return cur.fetchone() is not None

    def get_cell(self, cell_id: str, body: str, mission_type: str) -> Optional[dict]:
        with self.conn.cursor() as cur:
            cur.execute(
                """SELECT cell_id, body, mission_type, lat, lon, region_hint, land_fraction,
                          is_known_analog, known_analog_name, environment_tags, scores,
                          "values", confidence, slope_mean_deg
                   FROM cells WHERE cell_id=%s AND body=%s AND mission_type=%s""",
                (cell_id, body, mission_type))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d.name for d in cur.description]
            return dict(zip(cols, row))

    # --- profiles -----------------------------------------------------------
    def get_profile(self, profile_id: str) -> Optional[dict]:
        with self.conn.cursor() as cur:
            cur.execute("""SELECT profile_id, body, mission_type, weights, hard_filters, version
                           FROM mission_profiles WHERE profile_id=%s""", (profile_id,))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d.name for d in cur.description]
            return dict(zip(cols, row))

    def set_profile_filter(self, profile_id: str, max_slope_deg: float, expected_version: int) -> Optional[int]:
        from psycopg.types.json import Jsonb
        with self.conn.cursor() as cur:
            cur.execute("SELECT hard_filters, version FROM mission_profiles WHERE profile_id=%s FOR UPDATE",
                        (profile_id,))
            row = cur.fetchone()
            if not row or row[1] != expected_version:
                return None
            hard = dict(row[0] or {})
            hard["max_slope_deg"] = max_slope_deg
            cur.execute("""UPDATE mission_profiles SET hard_filters=%s, version=version+1
                           WHERE profile_id=%s AND version=%s RETURNING version""",
                        (Jsonb(hard), profile_id, expected_version))
            out = cur.fetchone()
            return out[0] if out else None

    # --- campaigns ----------------------------------------------------------
    def get_campaign(self, campaign_id: str) -> Optional[dict]:
        with self.conn.cursor() as cur:
            cur.execute("""SELECT campaign_id, name, profile_id, status, version, created_by
                           FROM campaigns WHERE campaign_id=%s""", (campaign_id,))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d.name for d in cur.description]
            return dict(zip(cols, row))

    def list_campaign_items(self, campaign_id: str) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute("""SELECT cell_id, status, reason, added_by FROM campaign_items
                           WHERE campaign_id=%s ORDER BY cell_id""", (campaign_id,))
            cols = [d.name for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    def list_campaigns_by_profile(self, profile_id: str) -> list[str]:
        with self.conn.cursor() as cur:
            cur.execute("SELECT campaign_id FROM campaigns WHERE profile_id=%s", (profile_id,))
            return [r[0] for r in cur.fetchall()]

    def apply_campaign_change(self, campaign_id, add, remove, exclude, added_by, expected_version) -> Optional[int]:
        with self.conn.cursor() as cur:
            cur.execute("SELECT version FROM campaigns WHERE campaign_id=%s FOR UPDATE", (campaign_id,))
            row = cur.fetchone()
            if not row or row[0] != expected_version:
                return None
            for cid in add:
                cur.execute("""INSERT INTO campaign_items (campaign_id, cell_id, status, reason, added_by)
                               VALUES (%s,%s,'shortlisted',NULL,%s)
                               ON CONFLICT (campaign_id, cell_id)
                               DO UPDATE SET status='shortlisted', reason=NULL,
                                             added_by=EXCLUDED.added_by, added_at=now()""",
                            (campaign_id, cid, added_by))
            for ex in exclude:
                cur.execute("""INSERT INTO campaign_items (campaign_id, cell_id, status, reason, added_by)
                               VALUES (%s,%s,'excluded',%s,%s)
                               ON CONFLICT (campaign_id, cell_id)
                               DO UPDATE SET status='excluded', reason=EXCLUDED.reason,
                                             added_by=EXCLUDED.added_by, added_at=now()""",
                            (campaign_id, ex["cell_id"], ex["motivo"], added_by))
            for cid in remove:
                cur.execute("DELETE FROM campaign_items WHERE campaign_id=%s AND cell_id=%s",
                            (campaign_id, cid))
            cur.execute("""UPDATE campaigns SET version=version+1
                           WHERE campaign_id=%s AND version=%s RETURNING version""",
                        (campaign_id, expected_version))
            out = cur.fetchone()
            return out[0] if out else None

    # --- interpretations ----------------------------------------------------
    def get_published_interpretation(self, cell_id, target_id) -> Optional[dict]:
        with self.conn.cursor() as cur:
            cur.execute("""SELECT id, cell_id, target_id, body, mission_type, status, content,
                                  provider, model, checker_ok, version, approved_by
                           FROM interpretations
                           WHERE cell_id=%s AND target_id=%s AND status='published'
                           ORDER BY version DESC LIMIT 1""", (cell_id, target_id))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d.name for d in cur.description]
            return dict(zip(cols, row))

    def get_interpretation_version(self, cell_id, target_id) -> int:
        with self.conn.cursor() as cur:
            cur.execute("""SELECT COALESCE(MAX(version),0) FROM interpretations
                           WHERE cell_id=%s AND target_id=%s""", (cell_id, target_id))
            return int(cur.fetchone()[0])

    def publish_interpretation(self, cell_id, target_id, body, mission_type, content, provider,
                               model, checker_ok, approved_by, expected_version) -> Optional[int]:
        from psycopg.types.json import Jsonb
        with self.conn.cursor() as cur:
            cur.execute("""SELECT COALESCE(MAX(version),0) FROM interpretations
                           WHERE cell_id=%s AND target_id=%s FOR UPDATE""", (cell_id, target_id))
            current = int(cur.fetchone()[0])
            if current != expected_version:
                return None
            new_version = current + 1
            cur.execute("""INSERT INTO interpretations
                             (cell_id, target_id, body, mission_type, status, content,
                              provider, model, checker_ok, version, approved_by)
                           VALUES (%s,%s,%s,%s,'published',%s,%s,%s,%s,%s,%s)""",
                        (cell_id, target_id, body, mission_type, Jsonb(content),
                         provider, model, checker_ok, new_version, approved_by))
            return new_version

    # --- proposals ----------------------------------------------------------
    def insert_proposal(self, p: dict) -> None:
        from psycopg.types.json import Jsonb
        with self.conn.cursor() as cur:
            cur.execute("""INSERT INTO proposals
                             (proposal_id, skill, tool, selected_ids, diffs, status,
                              base_version, proposed_by, reviewed_by, expires_at)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (p["proposal_id"], p["skill"], p["tool"], Jsonb(p.get("selected_ids", [])),
                         Jsonb(p["diffs"]), p["status"], p["base_version"], p["proposed_by"],
                         p.get("reviewed_by"), p["expires_at"]))

    def get_proposal(self, proposal_id: str) -> Optional[dict]:
        with self.conn.cursor() as cur:
            cur.execute("""SELECT proposal_id, skill, tool, selected_ids, diffs, status,
                                  base_version, proposed_by, reviewed_by, created_at, expires_at
                           FROM proposals WHERE proposal_id=%s FOR UPDATE""", (proposal_id,))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d.name for d in cur.description]
            return dict(zip(cols, row))

    def set_proposal_status(self, proposal_id, status, reviewed_by=None) -> None:
        with self.conn.cursor() as cur:
            cur.execute("""UPDATE proposals SET status=%s,
                                  reviewed_by=COALESCE(%s, reviewed_by)
                           WHERE proposal_id=%s""", (status, reviewed_by, proposal_id))

    def list_pending_proposals(self) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute("""SELECT proposal_id, skill, tool, selected_ids, diffs, status,
                                  base_version, proposed_by, reviewed_by, created_at, expires_at
                           FROM proposals WHERE status='AWAITING_HUMAN_APPROVAL'
                           ORDER BY created_at""")
            cols = [d.name for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    # --- audit --------------------------------------------------------------
    def append_audit(self, row: dict) -> dict:
        from psycopg.types.json import Jsonb
        with self.conn.cursor() as cur:
            # serializa los append dentro de la transaccion: prev_hash nunca se pisa
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (_AUDIT_LOCK_KEY,))
            cur.execute("SELECT hash FROM audit_trace ORDER BY id DESC LIMIT 1")
            last = cur.fetchone()
            prev_hash = last[0] if last else audit.GENESIS
            full = audit.prepare(row, prev_hash)  # selected_ids/payload como texto canonico
            ts = row.get("ts") or _now()
            ts_iso = ts.isoformat() if hasattr(ts, "isoformat") else ts
            # selected_ids y payload se guardan como escalar JSON string (round-trip exacto)
            cur.execute("""INSERT INTO audit_trace
                             (ts, stage, actor, role, proposal_id, selected_ids, skill,
                              mcp_tool, provider, model, payload, prev_hash, hash)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (ts_iso, full["stage"], full["actor"], full["role"],
                         full["proposal_id"], Jsonb(full["selected_ids"]), full["skill"],
                         full["mcp_tool"], full["provider"], full["model"],
                         Jsonb(full["payload"]), full["prev_hash"], full["hash"]))
            full["ts"] = ts_iso
            return full

    def list_audit(self) -> list[dict]:
        with self.conn.cursor() as cur:
            cur.execute("""SELECT id, ts, stage, actor, role, proposal_id, selected_ids, skill,
                                  mcp_tool, provider, model, payload, prev_hash, hash
                           FROM audit_trace ORDER BY id""")
            cols = [d.name for d in cur.description]
            out = []
            for r in cur.fetchall():
                d = dict(zip(cols, r))
                d["ts"] = d["ts"].isoformat() if hasattr(d["ts"], "isoformat") else d["ts"]
                out.append(d)
            return out


# ===========================================================================
# En memoria — valida la logica sin base (no cubre permisos de rol)
# ===========================================================================

class FakeRepository(Repo):
    def __init__(self):
        self.cells: dict[tuple, dict] = {}        # (cell_id, body, mission_type) -> row
        self.profiles: dict[str, dict] = {}
        self.campaigns: dict[str, dict] = {}
        self.items: dict[str, dict] = {}          # f"{cid}/{cell}" -> item
        self.interpretations: list[dict] = []
        self.proposals: dict[str, dict] = {}
        self.audit: list[dict] = []

    @contextmanager
    def transaction(self) -> Iterator[None]:
        snap = (copy.deepcopy(self.profiles), copy.deepcopy(self.campaigns),
                copy.deepcopy(self.items), copy.deepcopy(self.interpretations),
                copy.deepcopy(self.proposals), copy.deepcopy(self.audit))
        try:
            yield
        except Exception:
            (self.profiles, self.campaigns, self.items,
             self.interpretations, self.proposals, self.audit) = snap
            raise

    # cells
    def get_cells(self, cell_id):
        return [copy.deepcopy(v) for k, v in self.cells.items() if k[0] == cell_id]

    def cell_exists(self, cell_id, body, mission_type):
        return (cell_id, body, mission_type) in self.cells

    def get_cell(self, cell_id, body, mission_type):
        return copy.deepcopy(self.cells.get((cell_id, body, mission_type)))

    # profiles
    def get_profile(self, profile_id):
        return copy.deepcopy(self.profiles.get(profile_id))

    def set_profile_filter(self, profile_id, max_slope_deg, expected_version):
        p = self.profiles.get(profile_id)
        if not p or p["version"] != expected_version:
            return None
        p["hard_filters"] = dict(p.get("hard_filters") or {})
        p["hard_filters"]["max_slope_deg"] = max_slope_deg
        p["version"] += 1
        return p["version"]

    # campaigns
    def get_campaign(self, campaign_id):
        return copy.deepcopy(self.campaigns.get(campaign_id))

    def list_campaign_items(self, campaign_id):
        return [copy.deepcopy(v) for k, v in self.items.items() if k.startswith(campaign_id + "/")]

    def list_campaigns_by_profile(self, profile_id):
        return [c for c, v in self.campaigns.items() if v["profile_id"] == profile_id]

    def apply_campaign_change(self, campaign_id, add, remove, exclude, added_by, expected_version):
        c = self.campaigns.get(campaign_id)
        if not c or c["version"] != expected_version:
            return None
        for cid in add:
            self.items[f"{campaign_id}/{cid}"] = {"cell_id": cid, "status": "shortlisted",
                                                  "reason": None, "added_by": added_by}
        for ex in exclude:
            self.items[f"{campaign_id}/{ex['cell_id']}"] = {"cell_id": ex["cell_id"], "status": "excluded",
                                                            "reason": ex["motivo"], "added_by": added_by}
        for cid in remove:
            self.items.pop(f"{campaign_id}/{cid}", None)
        c["version"] += 1
        return c["version"]

    # interpretations
    def get_published_interpretation(self, cell_id, target_id):
        pub = [i for i in self.interpretations
               if i["cell_id"] == cell_id and i["target_id"] == target_id and i["status"] == "published"]
        return copy.deepcopy(max(pub, key=lambda i: i["version"])) if pub else None

    def get_interpretation_version(self, cell_id, target_id):
        vs = [i["version"] for i in self.interpretations
              if i["cell_id"] == cell_id and i["target_id"] == target_id]
        return max(vs) if vs else 0

    def publish_interpretation(self, cell_id, target_id, body, mission_type, content, provider,
                               model, checker_ok, approved_by, expected_version):
        current = self.get_interpretation_version(cell_id, target_id)
        if current != expected_version:
            return None
        new_version = current + 1
        self.interpretations.append({
            "cell_id": cell_id, "target_id": target_id, "body": body, "mission_type": mission_type,
            "status": "published", "content": content, "provider": provider, "model": model,
            "checker_ok": checker_ok, "version": new_version, "approved_by": approved_by,
        })
        return new_version

    # proposals
    def insert_proposal(self, p):
        self.proposals[p["proposal_id"]] = copy.deepcopy(p)

    def get_proposal(self, proposal_id):
        return copy.deepcopy(self.proposals.get(proposal_id))

    def set_proposal_status(self, proposal_id, status, reviewed_by=None):
        p = self.proposals.get(proposal_id)
        if p:
            p["status"] = status
            if reviewed_by is not None:
                p["reviewed_by"] = reviewed_by

    def list_pending_proposals(self):
        return [copy.deepcopy(p) for p in self.proposals.values()
                if p["status"] == "AWAITING_HUMAN_APPROVAL"]

    # audit
    def append_audit(self, row):
        prev_hash = self.audit[-1]["hash"] if self.audit else audit.GENESIS
        full = audit.prepare(row, prev_hash)  # mismo camino que PgRepository
        ts = row.get("ts") or _now()
        full["ts"] = ts.isoformat() if hasattr(ts, "isoformat") else ts
        full["id"] = len(self.audit) + 1
        self.audit.append(full)
        return full

    def list_audit(self):
        return [copy.deepcopy(r) for r in self.audit]
