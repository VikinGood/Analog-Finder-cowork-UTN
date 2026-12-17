#!/bin/bash
# =====================================================================
# Roles de PostgreSQL para "Cero botones ciegos" (Prueba 1).
#
#   bridge_ro : SELECT en todo. Lo usa el puente FastAPI. No puede escribir.
#   mcp_rw    : SELECT/INSERT/UPDATE en las tablas de negocio; SOLO INSERT en
#               audit_trace; sin DELETE en ningún lado. Lo usa el servidor MCP.
#
# Las claves vienen del entorno (nunca del repo):
#   BRIDGE_RO_PASSWORD, MCP_RW_PASSWORD
# Este script corre una sola vez, al inicializar el volumen de datos.
# =====================================================================
set -euo pipefail

: "${BRIDGE_RO_PASSWORD:?Falta BRIDGE_RO_PASSWORD en el entorno}"
: "${MCP_RW_PASSWORD:?Falta MCP_RW_PASSWORD en el entorno}"

psql -v ON_ERROR_STOP=1 \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v db_name="$POSTGRES_DB" \
     -v bridge_ro_pwd="$BRIDGE_RO_PASSWORD" \
     -v mcp_rw_pwd="$MCP_RW_PASSWORD" <<'SQL'

-- Nadie escribe por defecto (defensa en profundidad).
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;

-- ---- bridge_ro: solo lectura ----------------------------------------
CREATE ROLE bridge_ro LOGIN PASSWORD :'bridge_ro_pwd';
GRANT CONNECT ON DATABASE :"db_name" TO bridge_ro;
GRANT USAGE  ON SCHEMA public TO bridge_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO bridge_ro;
-- tablas futuras: también solo lectura
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO bridge_ro;

-- ---- mcp_rw: única escritura ----------------------------------------
CREATE ROLE mcp_rw LOGIN PASSWORD :'mcp_rw_pwd';
GRANT CONNECT ON DATABASE :"db_name" TO mcp_rw;
GRANT USAGE  ON SCHEMA public TO mcp_rw;

-- lectura de todo (cells, perfiles, etc.)
GRANT SELECT ON ALL TABLES IN SCHEMA public TO mcp_rw;

-- escritura solo en las tablas de negocio mutables
GRANT INSERT, UPDATE ON
    mission_profiles, campaigns, campaign_items, interpretations,
    proposals, field_notes
TO mcp_rw;

-- secuencias de identidad para los INSERT
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO mcp_rw;

-- audit_trace: SOLO INSERT (sin UPDATE ni DELETE: cadena de hash inmutable)
GRANT INSERT ON audit_trace TO mcp_rw;

-- cells es de solo lectura después de la carga: mcp_rw NO la escribe.
-- (No se otorga INSERT/UPDATE sobre cells ni a bridge_ro ni a mcp_rw.)

SQL

echo "[02_roles] Roles bridge_ro y mcp_rw creados con permisos mínimos."
