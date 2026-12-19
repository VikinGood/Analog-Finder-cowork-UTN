"""Enrutador de skills: elige la SKILL.md segun disparador + vista (determinista).

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

Prueba 2 del Filtro Gandalf: la misma seleccion con intenciones distintas carga
skills distintas. La eleccion es determinista (reglas por palabra clave + vista,
sin tokens); solo si hay empate o ninguna coincide se consulta al SLM qwen2.5:3b
(via llm_router). La skill elegida y el motivo quedan en audit_trace (los escribe
el MCP cuando se persiste la propuesta).

El catalogo de skills es la fuente de verdad: se lee del frontmatter de cada
cowork/skills/<name>/SKILL.md, no se duplica aca.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

SKILLS_DIR = Path(__file__).resolve().parent / "skills"


# ---------------------------------------------------------------------------
# Catalogo (desde el frontmatter de las SKILL.md)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SkillDef:
    name: str
    triggers: tuple[str, ...]
    views: tuple[str, ...]          # vacio = cualquier vista
    tools: tuple[str, ...]          # tools de escritura permitidas (vacio = solo lectura)
    read_only: bool
    implemented: bool
    description: str

    def view_ok(self, view: Optional[str]) -> bool:
        return (not self.views) or (view in self.views)


@dataclass
class RouteResult:
    skill: str
    reason: str
    used_slm: bool
    tools: tuple[str, ...] = field(default_factory=tuple)
    read_only: bool = False
    implemented: bool = True


def _norm(s: str) -> str:
    """minusculas sin acentos, para comparar disparadores de forma robusta."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.lower().strip()


def _parse_frontmatter(text: str) -> dict:
    """Lee el bloque YAML simple entre los dos '---' del inicio.

    Soporta escalares, booleanos y listas en linea con sintaxis JSON ([..]).
    No se usa PyYAML para no sumar dependencia de runtime.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    meta: dict = {}
    for raw in lines[1:]:
        if raw.strip() == "---":
            break
        if ":" not in raw:
            continue
        key, _, val = raw.partition(":")
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        if val.startswith("["):
            try:
                meta[key] = json.loads(val)
            except json.JSONDecodeError:
                meta[key] = []
        elif val.lower() in ("true", "false"):
            meta[key] = val.lower() == "true"
        else:
            meta[key] = val.strip().strip('"').strip("'")
    return meta


@lru_cache(maxsize=1)
def load_catalog() -> tuple[SkillDef, ...]:
    """Lee todas las cowork/skills/*/SKILL.md y arma el catalogo ordenado."""
    out: list[SkillDef] = []
    if SKILLS_DIR.is_dir():
        for sub in sorted(SKILLS_DIR.iterdir()):
            md = sub / "SKILL.md"
            if not md.is_file():
                continue
            meta = _parse_frontmatter(md.read_text(encoding="utf-8"))
            if not meta.get("name"):
                continue
            out.append(SkillDef(
                name=str(meta["name"]),
                triggers=tuple(meta.get("triggers", [])),
                views=tuple(meta.get("views", [])),
                tools=tuple(meta.get("tools", [])),
                read_only=bool(meta.get("read_only", False)),
                implemented=bool(meta.get("implemented", True)),
                description=str(meta.get("description", "")),
            ))
    return tuple(out)


# ---------------------------------------------------------------------------
# Enrutado
# ---------------------------------------------------------------------------

def _matched_trigger(skill: SkillDef, norm_intent: str) -> Optional[str]:
    for t in skill.triggers:
        if _norm(t) and _norm(t) in norm_intent:
            return t
    return None


def route(human_intent: str, current_view: Optional[str] = None,
          llm_router=None, catalog: Optional[tuple[SkillDef, ...]] = None) -> RouteResult:
    """Devuelve la skill elegida y el motivo (auditable).

    1) Reglas deterministas: disparador presente en la intencion + vista compatible.
       Un unico candidato -> se elige sin tokens.
    2) Empate o ninguna coincidencia -> SLM qwen2.5:3b (si hay llm_router disponible).
    3) Sin SLM disponible -> default solo-lectura (auditar_candidatos), que nunca escribe.
    """
    cat = catalog if catalog is not None else load_catalog()
    if not cat:
        raise RuntimeError("catalogo de skills vacio: faltan las cowork/skills/*/SKILL.md")

    norm = _norm(human_intent)

    trig_hits = [(s, _matched_trigger(s, norm)) for s in cat]
    trig_hits = [(s, kw) for s, kw in trig_hits if kw is not None]
    view_hits = [(s, kw) for s, kw in trig_hits if s.view_ok(current_view)]

    def _result(s: SkillDef, reason: str, used_slm: bool) -> RouteResult:
        return RouteResult(skill=s.name, reason=reason, used_slm=used_slm,
                           tools=s.tools, read_only=s.read_only, implemented=s.implemented)

    # (1) un solo candidato compatible con la vista -> determinista
    if len(view_hits) == 1:
        s, kw = view_hits[0]
        return _result(s, f"regla determinista: disparador '{kw}' + vista '{current_view}'", False)

    # disparador unico aunque la vista no case: sigue siendo determinista
    if len(view_hits) == 0 and len(trig_hits) == 1:
        s, kw = trig_hits[0]
        return _result(s, f"regla determinista: disparador '{kw}' (vista '{current_view}' no declarada en {list(s.views)})", False)

    # (2) empate (varios) o nada -> SLM
    candidates = [s for s, _ in view_hits] or [s for s, _ in trig_hits] or list(cat)
    if llm_router is not None:
        try:
            choice = llm_router.choose_skill(
                human_intent, current_view,
                [(s.name, s.description) for s in candidates])
        except Exception:
            choice = None
        if choice:
            name = choice[0] if isinstance(choice, (tuple, list)) else choice
            match = next((s for s in cat if s.name == name), None)
            if match:
                names = [s.name for s in candidates]
                return _result(match, f"SLM qwen2.5:3b eligio '{name}' entre {names}", True)

    # (3) sin desempate posible -> default solo-lectura (nunca escribe)
    default = next((s for s in cat if s.read_only), candidates[0])
    return _result(default, "sin coincidencia determinista ni SLM; default solo-lectura", False)
