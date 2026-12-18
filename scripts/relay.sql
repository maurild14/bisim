-- Reversible, additive control plane. Durable evidence stays on the assigned runner.
CREATE TABLE IF NOT EXISTS bisim_devices_v1 (
    owner_id text PRIMARY KEY, device text NOT NULL UNIQUE, verifier text NOT NULL,
    challenge text UNIQUE, paired boolean NOT NULL, expires bigint NOT NULL,
    last_seen bigint NOT NULL, kind text NOT NULL
);
CREATE TABLE IF NOT EXISTS bisim_mail_v1 (
    id text PRIMARY KEY, device text NOT NULL REFERENCES bisim_devices_v1(device) ON DELETE CASCADE,
    expires bigint NOT NULL, body text NOT NULL, fence text, until_at bigint, response text
);
CREATE INDEX IF NOT EXISTS bisim_pending_v1 ON bisim_mail_v1 (device, expires);
CREATE TABLE IF NOT EXISTS bisim_inspections_v1 (
    owner_id text NOT NULL, id text NOT NULL, intent text NOT NULL, expires bigint NOT NULL,
    report text NOT NULL, PRIMARY KEY(owner_id,id)
);
