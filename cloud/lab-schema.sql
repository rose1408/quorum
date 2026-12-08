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

-- Chunked data uploads (candle exports, TradingView trade lists). Additive. Rollback: DROP TABLE lab_file_chunks; DROP TABLE lab_files;
-- The file row describes the upload and is immutable except for its processing status; chunks are transport only and may be
-- deleted once the file is no longer UPLOADING/PENDING_VALIDATION (the runner records the whole-file SHA-256 as provenance).
CREATE TABLE IF NOT EXISTS lab_files(
  file_id TEXT PRIMARY KEY, kind TEXT NOT NULL, filename TEXT NOT NULL, size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL,
  chunk_count INTEGER NOT NULL, symbol TEXT NOT NULL, provider TEXT NOT NULL, timeframe_seconds INTEGER, utc_offset_seconds INTEGER NOT NULL,
  price_convention TEXT, meta_json TEXT NOT NULL, fixture INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL, uploaded_by TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'UPLOADING', reason TEXT, dataset_id TEXT, finished_at INTEGER);
CREATE TRIGGER IF NOT EXISTS lab_files_description_immutable BEFORE UPDATE OF file_id, kind, filename, size_bytes, sha256, chunk_count, symbol, provider, timeframe_seconds, utc_offset_seconds, price_convention, meta_json, fixture, created_at, uploaded_by ON lab_files BEGIN SELECT RAISE(ABORT,'uploaded file descriptions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS lab_files_delete_only_aborted BEFORE DELETE ON lab_files WHEN OLD.status<>'ABORTED' BEGIN SELECT RAISE(ABORT,'only aborted uploads can be removed'); END;
CREATE TABLE IF NOT EXISTS lab_file_chunks(
  file_id TEXT NOT NULL, chunk_no INTEGER NOT NULL, bytes INTEGER NOT NULL, sha256 TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(file_id, chunk_no));
CREATE TRIGGER IF NOT EXISTS lab_file_chunks_no_update BEFORE UPDATE ON lab_file_chunks BEGIN SELECT RAISE(ABORT,'chunks are write-once'); END;
CREATE TRIGGER IF NOT EXISTS lab_file_chunks_delete_guard BEFORE DELETE ON lab_file_chunks WHEN (SELECT status FROM lab_files WHERE file_id=OLD.file_id) IN ('UPLOADING','PENDING_VALIDATION') BEGIN SELECT RAISE(ABORT,'chunks of an unprocessed upload cannot be deleted'); END;

-- Parsed TradingView trade lists (from lab_files kind TRADES). Immutable provenance; the raw file hash is recorded.
CREATE TABLE IF NOT EXISTS lab_trade_lists(
  file_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, provider TEXT NOT NULL, trade_count INTEGER NOT NULL, open_at_export INTEGER NOT NULL,
  sha256 TEXT NOT NULL, utc_offset_seconds INTEGER NOT NULL, fixture INTEGER NOT NULL DEFAULT 0, trades_json TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS lab_trade_lists_no_update BEFORE UPDATE ON lab_trade_lists BEGIN SELECT RAISE(ABORT,'trade lists are immutable'); END;
CREATE TRIGGER IF NOT EXISTS lab_trade_lists_no_delete BEFORE DELETE ON lab_trade_lists BEGIN SELECT RAISE(ABORT,'trade lists are immutable'); END;
