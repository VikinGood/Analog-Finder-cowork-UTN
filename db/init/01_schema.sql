-- =====================================================================
-- Analog Finder Co-Work (Entrega 2, UTN FRBA) — Esquema PostgreSQL 16
-- Diseño lógico: documento "Entrega 2 — Diseño lógico y traspaso", sección 5.
--
-- Prueba 1 (Cero botones ciegos) se garantiza en la base, no solo en el
-- código: el puente FastAPI usa un rol de solo lectura (bridge_ro) y el
-- ÚNICO rol con permiso de escritura (mcp_rw) lo usa el servidor MCP.
-- Los roles y permisos se definen en 02_roles.sh (necesita las claves del
-- entorno). Este archivo crea solo estructura.
-- =====================================================================

BEGIN;

-- ---------------------------------------------------------------------
-- cells: celdas Tierra puntuadas por perfil. El mismo cell_id aparece en
-- varios perfiles con puntajes distintos, por eso la clave es compuesta.
-- Carga inicial desde frontend/public/data/<perfil>.json; luego solo lectura.
-- ---------------------------------------------------------------------
CREATE TABLE cells (
    cell_id          text              NOT NULL,              -- ej. 'E_+65.125_-114.875'
    body             text              NOT NULL CHECK (body IN ('mars', 'moon')),
    mission_type     text              NOT NULL CHECK (mission_type IN ('base', 'landing')),
    lat              double precision  NOT NULL,              -- lat_center
    lon              double precision  NOT NULL,              -- lon_center
    region_hint      text,
    land_fraction    double precision,
    is_known_analog  boolean           NOT NULL DEFAULT false,
    known_analog_name text,
    environment_tags text[]            NOT NULL DEFAULT '{}',
    scores           jsonb             NOT NULL,              -- {caracteristica: {target: score}}
    "values"         jsonb             NOT NULL,              -- {medida: {value, units, source}}
    confidence       jsonb             NOT NULL DEFAULT '{}'::jsonb,
    -- copiado de values.slope_mean_deg.value para filtrar por pendiente
    -- (pendiente media Copernicus DEM a 1 km dentro de la celda de 0,25°)
    slope_mean_deg   double precision,
    PRIMARY KEY (cell_id, body, mission_type)
);
CREATE INDEX idx_cells_profile ON cells (body, mission_type);
CREATE INDEX idx_cells_slope   ON cells (body, mission_type, slope_mean_deg);

-- ---------------------------------------------------------------------
-- mission_profiles: pesos y filtros duros por perfil (semilla desde config/missions).
-- ---------------------------------------------------------------------
CREATE TABLE mission_profiles (
    profile_id    text     PRIMARY KEY,                       -- ej. 'mars_base'
    body          text     NOT NULL CHECK (body IN ('mars', 'moon')),
    mission_type  text     NOT NULL CHECK (mission_type IN ('base', 'landing')),
    weights       jsonb    NOT NULL,
    hard_filters  jsonb    NOT NULL DEFAULT '{}'::jsonb,      -- {"max_slope_deg": 12}
    version       integer  NOT NULL DEFAULT 1,
    UNIQUE (body, mission_type)
);

-- ---------------------------------------------------------------------
-- campaigns + campaign_items: espacio de campañas (lo nuevo de la UTN).
-- ---------------------------------------------------------------------
CREATE TABLE campaigns (
    campaign_id  text     PRIMARY KEY,                        -- ej. 'CMP-001'
    name         text     NOT NULL,
    profile_id   text     NOT NULL REFERENCES mission_profiles (profile_id),
    status       text     NOT NULL DEFAULT 'draft'
                          CHECK (status IN ('draft', 'active', 'published', 'archived')),
    version      integer  NOT NULL DEFAULT 1,                 -- base_version para el freno humano
    created_by   text     NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE campaign_items (
    id           bigint   GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    campaign_id  text     NOT NULL REFERENCES campaigns (campaign_id) ON DELETE CASCADE,
    cell_id      text     NOT NULL,                           -- validado contra el perfil por el MCP
    status       text     NOT NULL CHECK (status IN ('shortlisted', 'excluded')),
    reason       text,                                        -- obligatorio al excluir (lo exige el MCP)
    added_by     text     NOT NULL,
    added_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (campaign_id, cell_id)
);
CREATE INDEX idx_campaign_items_campaign ON campaign_items (campaign_id);

-- ---------------------------------------------------------------------
-- interpretations: catálogo IA curado (borrador -> publicada / rechazada).
-- Reemplaza al script ciego scripts/cache_interpretations.py.
-- ---------------------------------------------------------------------
CREATE TABLE interpretations (
    id            bigint   GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    cell_id       text     NOT NULL,
    target_id     text     NOT NULL,
    body          text     CHECK (body IN ('mars', 'moon')),
    mission_type  text     CHECK (mission_type IN ('base', 'landing')),
    status        text     NOT NULL DEFAULT 'draft'
                           CHECK (status IN ('draft', 'published', 'rejected')),
    content       jsonb    NOT NULL,                          -- valida contra contracts/interpretation.schema.json
    provider      text,
    model         text,
    checker_ok    boolean  NOT NULL DEFAULT false,            -- backend/analyst/checker.py: cero números inventados
    version       integer  NOT NULL DEFAULT 1,
    approved_by   text,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_interpretations_cell_target ON interpretations (cell_id, target_id, status);

-- ---------------------------------------------------------------------
-- proposals: toda mutación nace como propuesta con diff (freno humano).
-- ---------------------------------------------------------------------
CREATE TABLE proposals (
    proposal_id   text     PRIMARY KEY,                       -- ej. 'HITL-8F3A19C2'
    skill         text     NOT NULL,
    tool          text     NOT NULL,
    selected_ids  jsonb    NOT NULL DEFAULT '[]'::jsonb,
    diffs         jsonb    NOT NULL,
    status        text     NOT NULL DEFAULT 'AWAITING_HUMAN_APPROVAL'
                           CHECK (status IN ('AWAITING_HUMAN_APPROVAL', 'COMMITTED',
                                             'CANCELLED_BY_HUMAN', 'EXPIRED', 'STALE')),
    base_version  integer  NOT NULL,
    proposed_by   text     NOT NULL,
    reviewed_by   text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    expires_at    timestamptz NOT NULL                        -- 30 minutos (EXPIRED)
);
CREATE INDEX idx_proposals_status ON proposals (status);

-- ---------------------------------------------------------------------
-- audit_trace: solo inserción, encadenada con hash (sin UPDATE ni DELETE).
-- Se exporta a audit_trace.jsonl para el informe y el repo.
-- ---------------------------------------------------------------------
CREATE TABLE audit_trace (
    id            bigint   GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ts            timestamptz NOT NULL DEFAULT now(),
    stage         text     NOT NULL,                          -- intent | proposal | decision | commit ...
    actor         text,
    role          text,
    proposal_id   text,
    selected_ids  jsonb,
    skill         text,
    mcp_tool      text,
    provider      text,
    model         text,
    payload       jsonb,
    prev_hash     text,                                       -- hash de la fila anterior
    hash          text     NOT NULL                           -- hash de esta fila (cadena)
);

-- ---------------------------------------------------------------------
-- field_notes: diseñada, no implementada (trabajo futuro). Ajusta confianza,
-- nunca el puntaje; requiere evidencia y aprobación del líder.
-- ---------------------------------------------------------------------
CREATE TABLE field_notes (
    note_id       text     PRIMARY KEY,
    cell_id       text     NOT NULL,
    observed_at   timestamptz,
    observer      text,
    kind          text,
    value         jsonb,
    evidence_url  text
);

-- ---------------------------------------------------------------------
-- users: dos roles de aplicación (analista propone, líder aprueba).
-- No confundir con los roles de PostgreSQL (bridge_ro / mcp_rw).
-- ---------------------------------------------------------------------
CREATE TABLE users (
    username  text  PRIMARY KEY,
    role      text  NOT NULL CHECK (role IN ('analista', 'lider'))
);

COMMIT;
