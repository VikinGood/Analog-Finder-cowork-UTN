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

## Fase 2 — MCP y freno humano ✅ código + validación local (17/12/2026)

**Hecho (paquete `cowork/`):**

- `cowork/mcp_server.py`: servidor FastMCP (transporte HTTP) con los 5 Resources de
  solo lectura (`analog://cells|campaigns|profiles|interpretations|proposals/pending`)
  y las 4 tools.
- Las 4 tools con contratos Pydantic de valores cerrados (`cowork/contracts.py`):
  `proponer_cambio_campana`, `proponer_filtro_perfil`, `proponer_interpretacion`
  (no escriben; calculan el diff) y `confirmar_propuesta` (única escritura).
- Freno humano: `AWAITING_HUMAN_APPROVAL → COMMITTED | CANCELLED_BY_HUMAN |
  EXPIRED (30 min) | STALE`; rol líder, revisor ≠ proponente; `base_version` para STALE.
- `audit_trace` con hash encadenado append-only (`cowork/audit.py`): `ts` fuera del
  hash y `selected_ids`/`payload` como texto canónico, para que la cadena se recalcule
  idéntica leída desde la base. Exportador `cowork/export_audit.py` → `audit_trace.jsonl`.
- `proponer_interpretacion` reutiliza `backend/analyst` (`interpret` + `checker.py`);
  provider por fábrica (sin claves → `NoLLMProvider`; Ollama/Groq en fase 3).
- `cowork/repo.py`: `PgRepository` (rol `mcp_rw`) y `FakeRepository` (en memoria).
- `docker-compose.yml`: servicios `mcp` y `tests` bajo perfil `cowork`; el
  `docker compose up` de fase 1 queda igual (solo `db` + `seed`).

**Verificado (26/26 tests; PostgreSQL 16 real con el `01_schema.sql` y `02_roles.sh` del repo):**

- Prueba 3 (freno humano): aprobado, rechazado, autoaprobación bloqueada, rol no
  autorizado, `EXPIRED`, `STALE`, valor inválido del LLM rechazado por Pydantic, filtro
  de pendiente (el diff lista las celdas que salen) y cadena de hash válida leída desde
  la base.
- Prueba 1 (a nivel base): `bridge_ro` no puede escribir; `mcp_rw` no puede
  UPDATE/DELETE `audit_trace` ni escribir `cells`; una propuesta y un rechazo no mutan
  las tablas de negocio (conteo antes = después).
- 13 tests de lógica (sin base) + 13 contra PostgreSQL.
- **Deploy en la VM 201 confirmado en la fase 3** (ver abajo): la clave ssh de la
  notebook quedó autorizada y los **26/26** corren en verde contra la base del compose.

---

## Fase 3 — Puente, skills y LLM ✅ (19/12/2026)

**Hecho (paquete `cowork/`):**

- `cowork/bridge.py` (FastAPI): **CLIENTE MCP por HTTP** (rol de red `bridge_ro`).
  **Nunca escribe en negocio.** No importa las funciones del MCP: habla por HTTP, así
  apagar el MCP sí bloquea. Rutas `POST /cowork/intent`, `POST /cowork/approve`,
  `GET /health`. Al LLM le pasa **solo las celdas seleccionadas** (las lee de los
  Resources del MCP). Responde **503** si `MCP_ENABLED=false` o el contenedor MCP está caído.
- `cowork/skill_router.py`: elige la skill con **reglas deterministas** por disparador +
  vista (sin tokens), leyendo el catálogo del frontmatter de las `SKILL.md`. Solo si hay
  empate o ninguna coincide consulta al **SLM qwen2.5:3b** (vía `llm_router`); sin SLM
  disponible cae al default de **solo lectura** (`auditar_candidatos`, nunca escribe).
  La skill elegida y el motivo viajan a `audit_trace`.
- `cowork/llm_router.py`: cadena **Ollama (VM 100) → Groq** (OpenAI-compatible, sincrónico).
  Sin ningún proveedor configurado responde en modo determinista (equivalente a
  `NoLLMProvider`). Claves solo del `.env` de la VM 201.
- `cowork/skills/` — 3 `SKILL.md` implementadas + 1 esqueleto, cada una con su
  frontmatter (disparadores, vistas, tools permitidas, read_only, implemented):
  `planificar_campana` (tools `proponer_cambio_campana`, `proponer_filtro_perfil`),
  `curar_interpretacion` (tool `proponer_interpretacion`), `auditar_candidatos`
  (solo lectura, sin tools) y `registrar_nota_campo` (**esqueleto**, `proponer_nota_campo`
  no implementada).
- `cowork/demo/`: `seed_demo_campaign.py` (crea la campaña demo `CMP-001` Atacama-rover
  sobre mars_base; la carga de fase 1 no crea campañas) y `demo_api.py` (demo por API
  end-to-end).
- `cowork/mcp_server.py`: el `__main__` ahora enlaza `0.0.0.0:8000` con path `/mcp/`
  (host/puerto/path por entorno) para que el contenedor del puente lo alcance por la red
  del compose.
- `docker-compose.yml`: nuevo servicio `bridge` bajo perfil `cowork` (uvicorn,
  `MCP_URL=http://mcp:8000/mcp/`, repo montado en `/repo`); el `mcp` expone 0.0.0.0.
- `cowork/requirements.txt`: se suman `fastapi` y `uvicorn`.

**Verificado en la VM 201 (base real del compose):**

- **42/42 tests en verde** (`docker compose --profile cowork run --rm tests`):
  los 26 de la fase 2 + **11 de la Prueba 2** (`test_prueba2.py`) + **5 del puente**
  (`test_prueba1_puente.py`).
- **Prueba 2 (selección + skill)**: el router acierta la skill para 6 intenciones;
  el mismo `selected_ids` con 3 intenciones distintas carga 3 skills distintas; el
  contexto que el puente arma para el LLM contiene **solo** los IDs seleccionados
  (ninguna celda no seleccionada se filtra).
- **Prueba 1 — 503 (parte diferida de la fase 2), cerrada**: unit con `MCP_ENABLED=false`
  y con el MCP caído (el puente responde 503 y no intenta ninguna tool). **Evidencia en
  vivo**: con `docker compose stop mcp`, `POST /cowork/intent` → **HTTP 503** y la base
  de negocio queda igual.
- **Demo por API** (`cowork/demo/demo_api.py` contra el puente por HTTP):
  `GET /health` → `mcp_reachable: true`; intent "compará…" → `auditar_candidatos`
  (tabla, solo lectura); intent "sumá…" → `planificar_campana` → propuesta
  `AWAITING_HUMAN_APPROVAL` con diff; autoaprobación → rechazada; líder aprueba →
  `COMMITTED` con `json_patch`. Resultado en base: `campaign_items` CMP-001 = 2
  `shortlisted`; `audit_trace` = proposal/decision×2/commit (cadena completa).

---

## Fase 4 — Panel Co-Work ✅ (20/12/2026)

**Hecho (Antigravity con prompts de Claude; revisión de diffs por Claude):**

- Panel Co-Work en React sobre el frontend existente (Vite + maplibre-gl), en
  `frontend/src/components/cowork/` (`CoWorkPanel`, `HitlDiffCard`, `AuditTable`,
  `SkeletonNotice`), cliente HTTP del puente en `frontend/src/lib/coworkApi.mjs`,
  selección múltiple en `MapView.jsx`, estado en `App.jsx`, estilos en `styles.css`.
- Zero Blind Buttons: el panel NO escribe; solo consume el puente por HTTP
  (`/health`, `/cowork/campaign/{id}`, `/cowork/intent`, `/cowork/approve`). Las
  mutaciones nacen como propuesta con diff y se aplican solo tras la aprobación del
  líder (aplica el `json_patch` del COMMITTED en el estado del cliente).
- Barra de rol (analista1 / lider1), selección múltiple con chips, 6 quick-actions,
  intención libre + vista, tarjeta de diff con cuenta regresiva, tabla de auditoría
  (solo lectura), aviso de skeleton, y bloqueo total en 503.
- Proxy de Vite (`vite.config.js`) para `/cowork` y `/health` → `VITE_BRIDGE_URL`
  (por defecto `http://10.0.0.25:8080`), sin CORS.
- `GET /cowork/campaign/{id}` (solo lectura) agregado al puente para que el panel
  pinte la lista corta.

**Verificado:**

- 19/19 tests del frontend (`node --test src/lib/*.test.mjs`: 11 scoring + 8 coworkApi)
  y `npm run build` sin errores.
- Prueba en el navegador (Claude in Chrome) contra el puente vivo: `/health` OK,
  carga de CMP-001, selección múltiple de celdas mars_base, propuesta
  `planificar_campana`, cambio a líder y **aprobación → COMMITTED**. En la base:
  `campaign_items` de CMP-001 con las celdas en `shortlisted` y `audit_trace` con la
  cadena `proposal → decision → commit` (analista1 propone, lider1 aprueba).
- Revisión de diffs (Filtro Gandalf aplicado al panel): PASA. El commit `eed5635`
  toca solo `frontend/` (no `backend/`, `cowork/`, `contracts/` ni `db/`).

**Menor (no bloquea; copy/UX para pulir):**

- Etiquetas: "Sumar una campaña" → "Sumar a la campaña"; "Pendiente máximo" →
  "Pendiente máxima".
- El preset del mapa debe coincidir con el perfil de la campaña antes de seleccionar
  celdas (si no, el puente devuelve "celda inexistente"); el panel ya avisa y ofrece
  "Ir a <perfil>". Se podría auto-cambiar o bloquear la selección de otro perfil.
- La intención bloquea hasta ~30 s cuando Ollama arranca en frío (latencia de la VM
  100, no del panel); dejar Ollama caliente o ajustar `max_tokens`/timeout del
  `llm_router` en la fase 5.
- `vite.config.js` usa `base: './'` con un comentario que menciona GitHub Pages
  (fuera de alcance); no se agregó ningún workflow de Pages. Conviene quitar esa
  referencia del comentario.

---

## Fase 5 — Filtro Gandalf ✅ (20/12/2026)

**Hecho (Claude; evidencia reproducible, sin ampliar funcionalidad):**

- `cowork/tests/test_filtro_gandalf.py`: las **4 Pruebas del Filtro Gandalf** como
  asserts con evidencia, reutilizando lo ya verde (puente, `skill_router`,
  `service`/`repo` contra la base del compose, `audit`) y agregando la Prueba 4.
  Suite total: **50/50 en verde, exit 0** (45 previos + 4 Pruebas Gandalf + 1 de regresión).
  - P1 Cero botones ciegos: 503 con `MCP_ENABLED=false` y con el MCP caído (sin tool
    calls), `bridge_ro` no puede escribir, y tabla antes/después (propuesta + rechazo
    no mutan negocio; la propuesta/rechazo sí quedan como control).
  - P2 Selección + skill: router determinista acierta 6 intenciones; misma selección
    carga skills distintas; el prompt al LLM lleva solo las celdas seleccionadas.
  - P3 Freno humano con diff: aprobado→COMMITTED, rechazo, autoaprobación, EXPIRED,
    STALE, y valor inválido rechazado por Pydantic.
  - P4 Trazabilidad + multi-proveedor: cadena selección→skill→tool→decisión→estado
    con hash encadenado válido y **detección de alteración**; fallback Ollama caído→
    respaldo (**SIMULADO**: no hay `GROQ_API_KEY` en la VM 201) + degradación a modo
    determinista sin proveedor; escaneo del repo sin patrones de clave.
- Ajuste de resiliencia en `cowork/llm_router.py` (acotado, retrocompatible): `timeout`
  configurable por `LLM_TIMEOUT` y `keep_alive` para Ollama (solo ese proveedor), para
  dejar el modelo caliente en la demo con LLM real. No cambia el camino determinista.
- Evidencia en `cowork/evidencia/`:
  - `pytest_filtro_gandalf.txt` — salida `-v -s` de las 4 Pruebas (4/4) con su evidencia.
  - `audit_trace.jsonl` — cadena real de CMP-001 (proposal→decisión×2→commit, 4 filas);
    `audit_export.txt` confirma **cadena de hash VÁLIDA** desde el génesis.
  - `escaneo_claves.txt` — escaneo LIMPIO (0 coincidencias, 154 archivos; allowlist
    `.env`, `.env.example`, `.githooks/pre-commit`).
  - `capturas/` — flujo selección→propuesta→
    aprobación→COMMITTED, estado 503 y tabla de auditoría.

**Fix (bug pre-existente, detectado al capturar):** `analog://proposals/pending` del MCP no
serializaba los `datetime` (`expires_at`/`created_at`); como `/health` del puente lee ese
recurso, **cualquier propuesta pendiente dejaba el panel en 503** (justo el estado normal del
freno humano). Corregido en `cowork/service.py` (serializa datetime) + **test de regresión**
(`cowork/tests/test_regresion_pending.py`). Verificado en vivo: con una propuesta pendiente,
`/health` → `mcp_reachable: true`. `.gitignore` ahora ignora `.env.bak*`.

**Prerequisito P4 — `GROQ_API_KEY`:** **ausente/vacía** en el `.env` de la VM 201. P4 se
evidenció con fallback **SIMULADO** (marcado como tal). Con la key real en el `.env` se
puede re-evidenciar el fallback Ollama→Groq real, sin cambios de código.

**Nota (fuera de alcance):** hay un `.github/workflows/pages.yml` **sin trackear** en la
copia de la VM. GitHub Pages está fuera de alcance (regla 9); **no se commiteó**.

## Decisiones y respuestas (del documento de diseño)

- Nombre del repo nuevo: `analog-finder-cowork-utn` (propuesta a confirmar).
- GitHub desde la VM 201: **token de acceso fino** solo para el repo nuevo.
- Límite de pendiente de ejemplo para rovers: **15°** (se aplica en campaña vía
  `proponer_filtro_perfil`; el `hard_filters` del perfil sigue en 12° por
  config — el 15° es el ejemplo del informe).

## Abiertos

- [ ] **Datos del `.env` de la VM 201 para la demo con LLM real** (no bloquean la fase 3,
      que corre en modo determinista): **IP real de la VM 100** (Ollama en la LAN,
      `OLLAMA_BASE_URL`, puerto 11434) y **`GROQ_API_KEY`**. En fase 5 el fallback
      multi-proveedor (Prueba 4) se evidenció en modo **SIMULADO**; la `GROQ_API_KEY` sigue
      ausente en la VM 201 (con la key real se re-evidencia Ollama→Groq, sin tocar código).
- [x] Deploy de la fase 2 en la VM 201 (clave ssh autorizada; 26/26 en verde en la VM).
- [x] 503 del puente (`MCP_ENABLED=false` / MCP caído) — cerrado en la fase 3.

---

## (cerrada en la Fase 6) Nota de traspaso previa — Informe y entrega

Fase 5 cerrada: `test_filtro_gandalf.py` (4 Pruebas), suite **50/50 exit 0**, evidencia en
`cowork/evidencia/` (capturas incluidas). Falta: informe 15–20 páginas +
README + subida al campus.

Para reproducir en la VM 201:
`docker compose --profile cowork up -d mcp bridge` (puente en `:8080`, MCP en `:8765`).
Tests del backend: `docker compose --profile cowork run --rm tests` (50/50).
Panel (en la notebook): `cd frontend; npm run dev` (proxy a `http://10.0.0.25:8080`).

---

## Fase 6 — Informe y entrega ✅ (20/12/2026)

**Hecho (Claude; no se amplió funcionalidad):**

- **Informe final** (Claude Doc, exportable a PDF, castellano, con AI disclosure):
  https://claude.ai/artifact/9oK2fJYGaGNYKcGzxDrLRG
  14 secciones: resumen, contexto/consigna, alcance, arquitectura (con diagrama),
  modelo de datos/roles/contratos, skills y enrutamiento, las 4 Pruebas del Filtro
  Gandalf con su evidencia y las 3 capturas del panel, seguridad, el bug de
  `proposals/pending` como hallazgo del propio Filtro Gandalf, decisiones y límites,
  reproducibilidad, método de trabajo con IA + AI disclosure, conclusiones y anexo
  de evidencia. Cada número sale de la evidencia del repo.
- **README.md** reescrito: aviso no-NASA arriba, arquitectura, cómo levantar todo
  (`docker compose up` / perfil cowork), cómo correr la suite (50/50) y qué cubre
  cada prueba del Filtro Gandalf.

**Pendientes menores resueltos al arrancar la fase:**

- `.github/workflows/pages.yml` (sin trackear; GitHub Pages fuera de alcance, regla 9):
  **eliminado** de la VM (`.github/` ya no existe).
- Default obsoleto `GROQ_MODEL=llama-3.3-70b-versatile` (dado de baja en Groq):
  actualizado a `openai/gpt-oss-20b` en la capa cowork (`.env.example` y
  `cowork/llm_router.py`). No se tocó el código original reutilizado (`backend/`) ni
  el fixture del test (deliberado).

**Verificado:**

- Suite **50/50 exit 0** re-confirmada tras los cambios de default
  (`docker compose --profile cowork run --rm tests`).

**Pendiente (lo hace Guillermo):**

- Subida al campus UTN: exportar el informe a PDF desde el Claude Doc y subir el PDF
  + el link del repo (`VikinGood/Analog-Finder-cowork-UTN`).
- (Opcional) Citar la fuente del ejemplo de pendiente de 15° para rovers, hoy marcada
  UNVERIFIED en el informe.

Fase 6 cierra la Entrega 2.
