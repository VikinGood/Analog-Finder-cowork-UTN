# cowork — Servidor MCP y freno humano (Entrega 2, Fase 2)

Servidor **FastMCP** (transporte HTTP) con Resources de solo lectura, las **4 tools**
de propuesta/confirmación, el ciclo de freno humano (vencimiento, `STALE`) y la
auditoría con **hash encadenado**. Diseño: documento *Entrega 2 — Diseño lógico y
traspaso* (secciones 3–7).

> **Zero Blind Buttons.** Solo este servidor (rol de base `mcp_rw`) escribe, y solo
> dentro de `confirmar_propuesta`. El puente lee con `bridge_ro`. Toda mutación nace
> como propuesta con diff; la aplica el líder, nunca el proponente.

## Piezas

| Archivo | Qué hace |
|---|---|
| `contracts.py` | Modelos Pydantic con valores cerrados (lo que devuelve el LLM se valida acá). |
| `service.py` | Lógica de las 4 tools, Resources y freno humano (EXPIRED/STALE). |
| `repo.py` | Persistencia: `PgRepository` (PostgreSQL, `mcp_rw`) y `FakeRepository` (en memoria). |
| `audit.py` | Hash encadenado de `audit_trace` (solo inserción). |
| `result_builder.py` | Arma el `result` del analista desde la fila de `cells` + `targets.json`. |
| `providers.py` | Fábrica del analista (Groq/`NoLLMProvider`) + `FakeProvider` para tests. |
| `mcp_server.py` | Servidor FastMCP: 5 Resources + 4 tools. |
| `export_audit.py` | Exporta `audit_trace.jsonl` y verifica la cadena. |

## Las 4 tools

| Tool | Escribe negocio | Valida |
|---|---|---|
| `proponer_cambio_campana` | No | celdas existen, tope 10/campaña, motivo al excluir |
| `proponer_filtro_perfil` | No | 0–45°; el diff lista las celdas que saldrían |
| `proponer_interpretacion` | No | esquema + `checker.py`; diff publicada vs. borrador |
| `confirmar_propuesta` | **Sí, única** | rol líder, revisor ≠ proponente, no vencida, base igual |

Estados: `AWAITING_HUMAN_APPROVAL → COMMITTED | CANCELLED_BY_HUMAN | EXPIRED (30 min) | STALE`.

## Correr (VM 201, con la base del compose)

```bash
docker compose up -d db                     # base fase 1
docker compose --profile cowork run --rm tests   # pruebas 1 y 3
docker compose --profile cowork up -d mcp        # servidor MCP (para la fase 3)
```

Sin Docker, con PostgreSQL 16 a mano y el entorno cargado:

```bash
pip install -r cowork/requirements.txt
PGHOST=localhost python -m pytest cowork/tests -v
```

`test_logic.py` corre sin base; `test_prueba1.py` y `test_prueba3.py` necesitan la base
del compose (se saltan si no hay).
