# Analog Finder Co-Work (UTN FRBA) — Entrega 2

> **Aviso.** Derivado académico para el curso **Agentes de IA (UTN FRBA)**.
> La versión evaluada por **NASA Space Apps 2026** es
> [`VikinGood/planetary-twin-ai`](https://github.com/VikinGood/planetary-twin-ai)
> y **no fue modificada**. Este repositorio parte del commit `974f58c` de aquel
> y le agrega la capa **Co-Work (Zero Blind Buttons)** para la Entrega 2.

*Discover Earth. Prepare for other worlds.*
Space Logistics team, NASA Space Apps Challenge 2026. Autoría de la Entrega 2:
Guillermo Pablo Sardón.

Repositorio: https://github.com/VikinGood/Analog-Finder-cowork-UTN

---

## Qué es esto

El Analog Finder busca análogos terrestres para bases y sitios de aterrizaje en
la Luna y Marte. La Entrega 2 lo evoluciona para que la IA esté en el centro del
razonamiento del software: la interfaz no escribe en la base; toda mutación nace
de una propuesta del agente con *diff* y pasa por aprobación humana (HITL), y el
único componente con permiso de escritura es el servidor MCP.

El principio rector es **Zero Blind Buttons**: ningún botón de la UI ni ninguna
ruta del puente escribe. Si se apaga el servidor MCP, el sistema se queda sin
ningún camino de escritura (el puente responde `503`).

El diseño lógico completo está en el documento *Entrega 2 — Diseño lógico y
traspaso*. El estado de avance por fases está en `docs/ESTADO_UTN.md`.

## Arquitectura

```
Interfaz (Mapa React + panel Co-Work)   analista / líder — NO escribe
        │  POST /cowork/intent · /cowork/approve
        ▼
Puente FastAPI (cliente MCP)            rol DB bridge_ro — solo lectura; 503 si el MCP está caído
        │  cliente MCP por HTTP          ├─ skill_router (determinista + SLM qwen2.5:3b)
        ▼                                └─ llm_router (Ollama VM100 → Groq)
Servidor MCP (FastMCP)                  rol DB mcp_rw — ÚNICO que escribe (solo en confirmar_propuesta)
        │  proponer_* (diff) · confirmar_propuesta (escribe)
        ▼
PostgreSQL 16                           negocio (mcp_rw) · cells solo lectura · audit_trace append-only (hash encadenado)
```

El puente es **cliente MCP por HTTP** (no importa las funciones del MCP), así que
apagar el servidor MCP sí bloquea toda escritura. El código va en inglés; la UI,
las skills, la documentación y el informe van en castellano.

## Cómo levantar todo

Requisitos: Docker y Docker Compose.

### Base de datos

```bash
cp .env.example .env      # completá las contraseñas (el .env NUNCA se versiona)
docker compose up         # levanta PostgreSQL 16, aplica esquema + roles y carga datos
```

Al terminar el servicio `seed`, la base queda con:

- **4361 celdas** (`cells`): mars_base 1182, mars_landing 1087, moon_base 1334,
  moon_landing 758. Clave compuesta `(cell_id, body, mission_type)`.
- **4 perfiles de misión** (`mission_profiles`) con `hard_filters` (`max_slope_deg = 12`) y pesos.
- **2 usuarios demo** (`users`): `analista1` (analista) y `lider1` (líder).

### Stack Co-Work (puente + servidor MCP)

```bash
docker compose --profile cowork up -d mcp bridge   # puente en :8080, MCP en :8765
```

### Panel (frontend)

```bash
cd frontend
npm install
npm run dev        # Vite; proxy de /cowork y /health a http://10.0.0.25:8080 (VITE_BRIDGE_URL)
```

En la demo en vivo, `llm_router` opera con Groq (`openai/gpt-oss-20b`); sin claves
de IA, el sistema funciona igual en modo determinista.

## Cómo correr las pruebas

Suite del backend contra la base real del compose (**50/50, exit 0**):

```bash
docker compose --profile cowork run --rm tests
```

Pruebas del frontend (19/19) y build:

```bash
cd frontend
node --test src/lib/*.test.mjs
npm run build
```

## El Filtro Gandalf: qué cubre cada prueba

Las 4 Pruebas están en `cowork/tests/test_filtro_gandalf.py` (4/4) y su evidencia
en `cowork/evidencia/`.

| Prueba | Pts | Qué demuestra |
| --- | --- | --- |
| **1. Cero botones ciegos** | 30 | Ninguna ruta del puente ni botón de UI escribe. Con `MCP_ENABLED=false` o el MCP caído, el puente responde `503` sin intentar ninguna tool; `bridge_ro` no puede escribir aunque se intente; una propuesta no muta el negocio. |
| **2. Selección + skill** | 25 | La selección carga la skill correcta (6 intenciones; misma selección → 3 skills distintas) y el LLM recibe **solo** las celdas seleccionadas. |
| **3. Freno humano con diff** | 25 | Toda mutación pasa por propuesta, diff y aprobación del líder: aprobado → `COMMITTED`, rechazo, autoaprobación bloqueada, `EXPIRED`, `STALE`, valor inválido rechazado por Pydantic. |
| **4. Trazabilidad + multi-proveedor** | 20 | Cadena selección → skill → tool → decisión → estado en `audit_trace` con hash encadenado (alteración detectada); fallback Ollama → Groq; `.env` fuera del repo (escaneo LIMPIO, 0/154). |

> La Prueba 4 se evidenció con fallback **SIMULADO** (sin `GROQ_API_KEY` al correr
> los tests). Con la clave real en el `.env` de la VM se re-evidencia el fallback
> Ollama → Groq real, sin cambios de código.

## Seguridad

- `.env` fuera del repo (en `.gitignore`); solo se versiona `.env.example`.
- Hook anticlaves (`git config core.hooksPath .githooks`): bloquea `gsk_`,
  `sk-or-`, `hf_`, `sk-ant-` y contraseñas de PostgreSQL.
- `bridge_ro` solo `SELECT`; `mcp_rw` escribe negocio e `INSERT` en `audit_trace`,
  sin `UPDATE`/`DELETE` en auditoría ni escritura en `cells`.
- Usuarios de demo sin datos personales.

## Estructura

```
backend/        Analista + Critic del hackathon (checker.py), reutilizados
cowork/         Capa Co-Work: bridge.py, mcp_server.py, llm_router.py, skill_router.py,
                contracts.py, audit.py, repo.py, service.py, skills/, tests/, evidencia/
db/
  init/01_schema.sql   Esquema PostgreSQL 16 (9 tablas)
  init/02_roles.sh     Roles bridge_ro / mcp_rw con permisos mínimos
  seed/load_all.py     Carga celdas + perfiles + usuarios demo (idempotente)
frontend/       Mapa React + panel Co-Work (CoWorkPanel, HitlDiffCard, AuditTable)
docker-compose.yml     PostgreSQL 16 + carga (base) y servicios mcp/bridge/tests (perfil cowork)
.githooks/pre-commit   Hook anticlaves
AGENT_BOOTSTRAP.md     Reglas para la IA en cada fase
docs/ESTADO_UTN.md     Estado verificado por fases
```
