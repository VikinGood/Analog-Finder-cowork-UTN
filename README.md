# Analog Finder Co-Work (UTN FRBA) — Entrega 2

> **Aviso.** Derivado académico para el curso **Agentes de IA (UTN FRBA)**.
> La versión evaluada por **NASA Space Apps 2026** es
> [`VikinGood/planetary-twin-ai`](https://github.com/VikinGood/planetary-twin-ai)
> y **no fue modificada**. Este repositorio parte del commit `974f58c` de aquel
> y le agrega la capa **Co-Work (Zero Blind Buttons)** para la Entrega 2.

*Discover Earth. Prepare for other worlds.*
Space Logistics team, NASA Space Apps Challenge 2026. Autoría de la Entrega 2:
Guillermo Pablo Sardón.

---

## Qué es esto

El Analog Finder busca análogos terrestres para bases y sitios de aterrizaje en
la Luna y Marte. La Entrega 2 lo evoluciona para que la IA esté en el centro del
razonamiento del software: la interfaz no escribe en la base; toda mutación nace
de una propuesta del agente con *diff* y pasa por aprobación humana (HITL), y el
único componente con permiso de escritura es el servidor MCP.

El diseño lógico completo está en el documento *Entrega 2 — Diseño lógico y
traspaso*. El estado de avance por fases está en `docs/ESTADO_UTN.md`.

## Fase 1 — Base de datos (lista)

PostgreSQL 16 con el esquema del diseño, los roles mínimos que garantizan
"Cero botones ciegos" desde la base, y la carga de celdas, perfiles y usuarios
demo del hackathon.

### Arranque

```bash
cp .env.example .env          # completá las contraseñas (nunca se versiona)
docker compose up             # levanta la base y la carga con datos
```

Al terminar el servicio `seed`, la base queda con:

- **4361 celdas** Tierra (`cells`), puntuadas por perfil
  (mars_base 1182, mars_landing 1087, moon_base 1334, moon_landing 758).
- **4 perfiles de misión** (`mission_profiles`) con pesos y filtro de pendiente.
- **2 usuarios demo** (`users`): `analista1` (analista) y `lider1` (líder).

### Roles de PostgreSQL (clave de la Prueba 1)

| Rol | Permisos | Lo usa |
| --- | --- | --- |
| `bridge_ro` | solo `SELECT` | el puente FastAPI (fase 3) |
| `mcp_rw` | `SELECT`/`INSERT`/`UPDATE` en tablas de negocio; **solo `INSERT`** en `audit_trace`; sin acceso de escritura a `cells` | el servidor MCP (fase 2) |

El puente nunca podrá escribir aunque se lo pida: la base se lo niega.

## Seguridad

- `.env` fuera del repo (en `.gitignore`); solo se versiona `.env.example`.
- Hook anticlaves. Activalo una vez:
  ```bash
  git config core.hooksPath .githooks
  ```
  Bloquea `gsk_`, `sk-or-`, `hf_`, `sk-ant-` y contraseñas de PostgreSQL.
- Las contraseñas de la base solo por variables de entorno; valores demo marcados.

## Estructura nueva sobre el original

```
db/
  init/01_schema.sql     Esquema PostgreSQL 16 (sección 5 del diseño)
  init/02_roles.sh       Roles bridge_ro / mcp_rw con permisos mínimos
  seed/load_all.py       Carga celdas + perfiles + usuarios demo
  seed/Dockerfile        Imagen del cargador de un solo uso
docker-compose.yml       PostgreSQL 16 + carga automática
.githooks/pre-commit     Hook anticlaves
AGENT_BOOTSTRAP.md       Reglas para la IA en cada fase
docs/ESTADO_UTN.md       Estado por fases (traspaso entre chats)
```

Las fases 2 a 6 (servidor MCP, puente, skills, panel Co-Work, Filtro Gandalf e
informe) están en el plan del documento de diseño.
