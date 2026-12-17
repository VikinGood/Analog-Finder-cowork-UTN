# ESTADO_UTN.md — Entrega 2 (Analog Finder Co-Work)

Estado de avance por fases. Cada fase arranca en un chat nuevo que lee **solo**
el documento *Entrega 2 — Diseño lógico y traspaso* y este archivo.

Cierre de la entrega: **domingo 20/12/2026 23:59**.

---

## Fase 1 — Repo y base ✅ (11/12/2026)

**Hecho:**

- Repo paralelo partido del original `VikinGood/planetary-twin-ai` en el commit
  `974f58c` (congelado). El original no se tocó.
- `db/init/01_schema.sql`: esquema PostgreSQL 16 completo (9 tablas de la
  sección 5 del diseño: `cells`, `mission_profiles`, `campaigns`,
  `campaign_items`, `interpretations`, `proposals`, `audit_trace`,
  `field_notes`, `users`).
- `db/init/02_roles.sh`: roles `bridge_ro` (solo SELECT) y `mcp_rw` (SELECT +
  INSERT/UPDATE en negocio; **solo INSERT** en `audit_trace`; **sin** escritura
  en `cells`). Garantiza la Prueba 1 desde la base.
- `db/seed/load_all.py` + `db/seed/Dockerfile`: carga celdas, perfiles y
  usuarios demo. Idempotente (UPSERT).
- `docker-compose.yml`: `docker compose up` levanta PostgreSQL 16, aplica
  esquema + roles y deja la base con datos.
- `.gitignore` (hereda el del original, ya ignora `.env`), `.env.example`,
  `.githooks/pre-commit` (anticlaves), `README.md` con el aviso de no-NASA,
  `AGENT_BOOTSTRAP.md`.

**Verificado (base real cargada):**

- `cells`: **4361** filas — mars_base 1182, mars_landing 1087, moon_base 1334,
  moon_landing 758. Clave compuesta `(cell_id, body, mission_type)` porque el
  mismo `cell_id` aparece en varios perfiles con puntajes distintos.
- `mission_profiles`: 4, con `hard_filters = {"max_slope_deg": 12}` (tomado del
  `topography_hard_cap_slope_deg` de cada misión) y `weights` del config.
- `users`: `analista1` (analista), `lider1` (líder).
- `slope_mean_deg` copiado de `values.slope_mean_deg.value` en las 4361 celdas.
- Permisos probados a mano: `bridge_ro` INSERT → *permission denied*; lee OK.
  `mcp_rw` UPDATE `cells` → denegado; INSERT `campaigns` → OK; INSERT
  `audit_trace` → OK; UPDATE/DELETE `audit_trace` → denegado.

> Nota: la prueba se hizo con un PostgreSQL 16 local porque el sandbox no tenía
> daemon de Docker. El `docker-compose.yml` pasó `docker compose config`; en la
> VM 201 (con Docker) el arranque es el mismo flujo ya validado.

**Formato real de los datos (para fases siguientes):**

- Cada perfil es un GeoJSON `FeatureCollection` en
  `frontend/public/data/<perfil>.json`.
- `properties`: `cell_id` (ej. `E_+65.125_-114.875`), `lat_center`,
  `lon_center`, `region_hint`, `land_fraction`, `is_known_analog`,
  `known_analog_name`, `environment_tags[]`, `scores` (caracteristica→target→n),
  `confidence` (caracteristica→nivel), `values` (medida→{value,units,source}).
- Targets por perfil: mars_base {arcadia_planitia, arsia_mons_cave_candidate};
  moon_base {marius_hills_pit, shackleton_de_gerlache_ridge}; mars_landing y
  moon_landing con varios (ver `frontend/public/data/interpretations/`).
- El Critic a reutilizar es `backend/analyst/checker.py`; el esquema de
  interpretación es `contracts/interpretation.schema.json`; el script ciego que
  reemplaza `curar_interpretacion` es `scripts/cache_interpretations.py`.

---

## Decisiones y respuestas (del documento de diseño)

- Nombre del repo nuevo: `analog-finder-cowork-utn` (propuesta a confirmar).
- GitHub desde la VM 201: **token de acceso fino** solo para el repo nuevo.
- Límite de pendiente de ejemplo para rovers: **15°** (se aplica en campaña vía
  `proponer_filtro_perfil`; el `hard_filters` del perfil sigue en 12° por
  config — el 15° es el ejemplo del informe).

## Abiertos (no frenan la fase 2)

- [ ] Confirmar el nombre `analog-finder-cowork-utn`.
- [ ] IP real de la VM 100 (Ollama) en la LAN; se verifica al arrancar la fase 3.
- [ ] Clave de Groq (hackathon o nueva para el curso). Va solo en el `.env` de
      la VM 201. Hace falta recién en la fase 3.

---

## Próxima fase — Fase 2: MCP y freno humano (13–14/12)

Servidor FastMCP con Resources de solo lectura, las 4 tools
(`proponer_cambio_campana`, `proponer_filtro_perfil`, `proponer_interpretacion`,
`confirmar_propuesta`), dos roles, vencimiento, `STALE` y auditoría con hash
encadenado. **Parada:** tests de las pruebas 1 y 3 en verde.
