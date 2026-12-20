-- Managed control plane (S01, S02, S06). Apply with the owner role. Additive and idempotent.
-- The service login is a NOINHERIT member of both runtime roles and owns nothing:
--   CREATE ROLE bisim_service LOGIN NOINHERIT PASSWORD '...' IN ROLE bisim_app, bisim_scheduler;
DO $roles$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'bisim_app') THEN
        CREATE ROLE bisim_app NOLOGIN NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'bisim_scheduler') THEN
        CREATE ROLE bisim_scheduler NOLOGIN NOBYPASSRLS;
    END IF;
END $roles$;

CREATE SCHEMA IF NOT EXISTS bisim_control;
REVOKE ALL ON SCHEMA bisim_control FROM PUBLIC;
GRANT USAGE ON SCHEMA bisim_control TO bisim_app, bisim_scheduler;
SET search_path TO bisim_control;

CREATE TABLE IF NOT EXISTS tenants (
    tenant text PRIMARY KEY CHECK (tenant ~ '^[a-z0-9-]{1,40}$'),
    weight real NOT NULL DEFAULT 1 CHECK (weight > 0),
    max_running int NOT NULL DEFAULT 10, max_queued int NOT NULL DEFAULT 100,
    max_daily_starts int NOT NULL DEFAULT 200,
    working_s int NOT NULL DEFAULT 86400, bundle_s int NOT NULL DEFAULT 604800,
    receipt_s int NOT NULL DEFAULT 2592000,
    vtime double precision NOT NULL DEFAULT 0, disabled boolean NOT NULL DEFAULT false
);
-- Start tag of the last claim, for start-time fair queuing across tenants.
CREATE TABLE IF NOT EXISTS fair_clock (one boolean PRIMARY KEY CHECK (one), v double precision);
INSERT INTO fair_clock VALUES (true, 0) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS access_grants (
    tenant text NOT NULL REFERENCES tenants, id text NOT NULL, subject text NOT NULL,
    verifier text NOT NULL, scopes text[] NOT NULL, expires double precision NOT NULL,
    revoked double precision, PRIMARY KEY (tenant, id)
);
CREATE TABLE IF NOT EXISTS repositories (
    tenant text NOT NULL REFERENCES tenants, project text NOT NULL, installation bigint NOT NULL,
    expires double precision NOT NULL, PRIMARY KEY (tenant, project)
);
CREATE TABLE IF NOT EXISTS workers (
    id text PRIMARY KEY, tenant text REFERENCES tenants, verifier text NOT NULL,
    runtimes text[] NOT NULL, capabilities text[] NOT NULL, providers text[] NOT NULL,
    engine text NOT NULL, expires double precision NOT NULL, revoked double precision,
    last_seen double precision NOT NULL DEFAULT 0, catalog jsonb
);
CREATE TABLE IF NOT EXISTS jobs (
    tenant text NOT NULL REFERENCES tenants, id text NOT NULL, grant_id text NOT NULL,
    request_digest text NOT NULL, request jsonb NOT NULL,
    runtime text NOT NULL, capability text NOT NULL, providers text[] NOT NULL,
    state text NOT NULL, finding text, eligibility text NOT NULL DEFAULT 'blocked',
    reason text, revision int NOT NULL, generation int NOT NULL DEFAULT 0,
    deliveries int NOT NULL DEFAULT 0, engine text, max_starts int NOT NULL,
    worker text, lease text, lease_until double precision,
    created double precision NOT NULL, queued double precision NOT NULL,
    first_run double precision, finished double precision, deadline double precision NOT NULL,
    command jsonb, report jsonb, checkpoint text, bundle text, trace text NOT NULL,
    PRIMARY KEY (tenant, id),
    FOREIGN KEY (tenant, grant_id) REFERENCES access_grants
);
CREATE INDEX IF NOT EXISTS jobs_queue ON jobs (state, runtime, capability, queued);
CREATE INDEX IF NOT EXISTS jobs_lease ON jobs (lease_until) WHERE state = 'running';
CREATE TABLE IF NOT EXISTS commands (
    tenant text NOT NULL, job text NOT NULL, key text NOT NULL, digest text NOT NULL,
    revision int NOT NULL, PRIMARY KEY (tenant, job, key),
    FOREIGN KEY (tenant, job) REFERENCES jobs ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS events (
    tenant text NOT NULL, job text NOT NULL, seq int NOT NULL, at double precision NOT NULL,
    kind text NOT NULL, state text NOT NULL, body jsonb NOT NULL, source text,
    PRIMARY KEY (tenant, job, seq), UNIQUE (tenant, job, source),
    FOREIGN KEY (tenant, job) REFERENCES jobs ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS observations (
    tenant text NOT NULL, job text NOT NULL, fact text NOT NULL, digest text NOT NULL,
    generation int NOT NULL, eligible boolean NOT NULL, PRIMARY KEY (tenant, job, fact),
    FOREIGN KEY (tenant, job) REFERENCES jobs ON DELETE CASCADE
);
-- Budget history outlives its job, so retention never hides spend.
CREATE TABLE IF NOT EXISTS charges (
    tenant text NOT NULL REFERENCES tenants, job text NOT NULL, attempt text NOT NULL,
    state text NOT NULL CHECK (state IN ('reserved','dispatched','settled','released','uncertain')),
    generation int NOT NULL, at double precision NOT NULL, body jsonb NOT NULL, cost numeric,
    acknowledged double precision,
    PRIMARY KEY (tenant, job, attempt)
);
CREATE INDEX IF NOT EXISTS charges_day ON charges (tenant, at);
CREATE TABLE IF NOT EXISTS outbox (
    id bigserial PRIMARY KEY, tenant text NOT NULL, job text NOT NULL, kind text NOT NULL,
    at double precision NOT NULL, delivered double precision
);
CREATE INDEX IF NOT EXISTS outbox_pending ON outbox (id) WHERE delivered IS NULL;
CREATE TABLE IF NOT EXISTS artifacts (
    tenant text NOT NULL REFERENCES tenants, job text NOT NULL, digest text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('checkpoint','bundle')), size bigint NOT NULL,
    chunks int NOT NULL, complete boolean NOT NULL DEFAULT false,
    expires double precision NOT NULL, PRIMARY KEY (tenant, job, digest)
);

-- Tenant rows are visible only while the transaction names that tenant.
DO $policies$
DECLARE name text;
BEGIN
    FOREACH name IN ARRAY ARRAY['tenants','access_grants','repositories','jobs','commands','events',
                                'observations','charges','outbox','artifacts'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', name);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', name);
        EXECUTE format('DROP POLICY IF EXISTS tenant_rows ON %I', name);
        EXECUTE format($p$CREATE POLICY tenant_rows ON %I TO bisim_app
            USING (tenant = current_setting('bisim.tenant', true))
            WITH CHECK (tenant = current_setting('bisim.tenant', true))$p$, name);
        -- Forced policies also bind the owner, who provisions every tenant.
        EXECUTE format('DROP POLICY IF EXISTS owner_rows ON %I', name);
        EXECUTE format('CREATE POLICY owner_rows ON %I TO CURRENT_USER USING (true)', name);
    END LOOP;
    -- The scheduler sees queue metadata across tenants and never request or report bodies.
    FOREACH name IN ARRAY ARRAY['tenants','jobs','outbox','artifacts','charges'] LOOP
        EXECUTE format('DROP POLICY IF EXISTS scheduler_rows ON %I', name);
        EXECUTE format('CREATE POLICY scheduler_rows ON %I TO bisim_scheduler USING (true)', name);
    END LOOP;
END $policies$;
GRANT SELECT ON tenants, access_grants, repositories TO bisim_app;
GRANT SELECT, INSERT, UPDATE ON jobs, charges, artifacts TO bisim_app;
GRANT SELECT, INSERT ON commands, events, observations, outbox TO bisim_app;
GRANT DELETE ON jobs, artifacts, outbox TO bisim_app;
GRANT USAGE ON SEQUENCE outbox_id_seq TO bisim_app;
GRANT SELECT (tenant, weight, max_running, vtime, disabled), UPDATE (vtime) ON tenants
    TO bisim_scheduler;
GRANT SELECT (tenant, id, runtime, capability, providers, state, engine, worker, lease_until,
    created, queued, first_run, finished, deadline, eligibility, finding) ON jobs TO bisim_scheduler;
GRANT SELECT (tenant, job, attempt, state, at, cost, acknowledged) ON charges TO bisim_scheduler;
GRANT SELECT (tenant, job, digest, expires) ON artifacts TO bisim_scheduler;
GRANT SELECT, UPDATE (delivered) ON outbox TO bisim_scheduler;
GRANT SELECT, UPDATE (last_seen, engine, catalog) ON workers TO bisim_scheduler;
GRANT SELECT, UPDATE ON fair_clock TO bisim_scheduler;
RESET search_path;
