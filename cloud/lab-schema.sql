-- Strategy Evolution Lab: tables shared by the Worker (uploads, controls, outbox endpoints) and the Python runner.
-- Additive only (CREATE ... IF NOT EXISTS). No DROP, no ALTER of existing tables. Apply once to the D1 database; the runner
-- also applies it at start-up, so applying it twice is harmless.
CREATE TABLE IF NOT EXISTS lab_uploads(
  upload_id TEXT PRIMARY KEY, filename TEXT NOT NULL, language TEXT NOT NULL, source_text TEXT NOT NULL, symbol TEXT NOT NULL,
  provider TEXT NOT NULL, timeframe_seconds INTEGER NOT NULL, uploaded_at INTEGER NOT NULL, uploaded_by TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'PENDING_VALIDATION', reason TEXT, artifact_id TEXT);
CREATE TRIGGER IF NOT EXISTS lab_uploads_source_immutable BEFORE UPDATE OF upload_id, filename, language, source_text, symbol, provider, timeframe_seconds, uploaded_at, uploaded_by ON lab_uploads BEGIN SELECT RAISE(ABORT,'original uploads are immutable'); END;
CREATE TRIGGER IF NOT EXISTS lab_uploads_no_delete BEFORE DELETE ON lab_uploads BEGIN SELECT RAISE(ABORT,'original uploads are immutable'); END;
CREATE TABLE IF NOT EXISTS lab_nonces(nonce TEXT PRIMARY KEY, seen_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS lab_control(k TEXT PRIMARY KEY, v TEXT NOT NULL, updated_at INTEGER NOT NULL, updated_by TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lab_outbox(
  outbox_id TEXT PRIMARY KEY, kind TEXT NOT NULL, dedupe_key TEXT NOT NULL UNIQUE, cooldown_key TEXT NOT NULL,
  evidence_ref TEXT NOT NULL, payload_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING', attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt_at INTEGER NOT NULL, created_at INTEGER NOT NULL, delivered_at INTEGER, last_error TEXT);
CREATE INDEX IF NOT EXISTS lab_outbox_due ON lab_outbox(status, next_attempt_at);
CREATE TABLE IF NOT EXISTS lab_outbox_attempts(outbox_id TEXT NOT NULL, attempt_no INTEGER NOT NULL, at INTEGER NOT NULL, outcome TEXT NOT NULL, note TEXT, PRIMARY KEY(outbox_id, attempt_no));
CREATE TRIGGER IF NOT EXISTS lab_outbox_attempts_no_update BEFORE UPDATE ON lab_outbox_attempts BEGIN SELECT RAISE(ABORT,'delivery attempts are append-only'); END;
CREATE TRIGGER IF NOT EXISTS lab_outbox_attempts_no_delete BEFORE DELETE ON lab_outbox_attempts BEGIN SELECT RAISE(ABORT,'delivery attempts are append-only'); END;

-- Per-statement read profile (heaviest statements by rows read, flushed every ten minutes by the scheduled Worker).
-- Rollback: DROP TABLE quorum_query_profile;
CREATE TABLE IF NOT EXISTS quorum_query_profile(
  day TEXT NOT NULL,
  sig TEXT NOT NULL,
  calls INTEGER NOT NULL DEFAULT 0,
  rows_read INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY(day,sig)
);
