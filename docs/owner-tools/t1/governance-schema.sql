-- Governance migration: the COMPLETE additive object set the Python research ledger creates (quorum/research_ledger.py): 3 tables, 2 indexes, 6 append-only triggers.
-- Additive and idempotent (IF NOT EXISTS); no row is read, changed or deleted; no existing object is touched. Worker needs only rl_identity (mode probe);
-- the runner needs rl_reservations and rl_exp_claims. NOT applied to production without owner approval (a production migration).
CREATE TABLE IF NOT EXISTS rl_identity(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, artifact_id TEXT NOT NULL UNIQUE, engine TEXT NOT NULL, fp_version TEXT NOT NULL,
  semantic_fp TEXT, source_sha256 TEXT NOT NULL, lineage_root TEXT NOT NULL, relation TEXT NOT NULL, linked_to TEXT, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS rl_identity_fp ON rl_identity(fp_version, semantic_fp);
CREATE TABLE IF NOT EXISTS rl_reservations(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT NOT NULL UNIQUE, engine TEXT NOT NULL, artifact_id TEXT NOT NULL, lineage_root TEXT NOT NULL,
  symbol TEXT NOT NULL, provider TEXT NOT NULL, timeframe INTEGER NOT NULL, start_ts INTEGER NOT NULL, end_ts INTEGER NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rl_exp_claims(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, exp_key TEXT NOT NULL, token TEXT NOT NULL UNIQUE, phase TEXT NOT NULL, engine TEXT NOT NULL,
  artifact_id TEXT NOT NULL, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS rl_exp_claims_key ON rl_exp_claims(exp_key, seq);
CREATE TRIGGER IF NOT EXISTS rl_identity_no_update BEFORE UPDATE ON rl_identity BEGIN SELECT RAISE(ABORT,'research evidence is append-only'); END;
CREATE TRIGGER IF NOT EXISTS rl_identity_no_delete BEFORE DELETE ON rl_identity BEGIN SELECT RAISE(ABORT,'research evidence is append-only'); END;
CREATE TRIGGER IF NOT EXISTS rl_reservations_no_update BEFORE UPDATE ON rl_reservations BEGIN SELECT RAISE(ABORT,'research evidence is append-only'); END;
CREATE TRIGGER IF NOT EXISTS rl_reservations_no_delete BEFORE DELETE ON rl_reservations BEGIN SELECT RAISE(ABORT,'research evidence is append-only'); END;
CREATE TRIGGER IF NOT EXISTS rl_exp_claims_no_update BEFORE UPDATE ON rl_exp_claims BEGIN SELECT RAISE(ABORT,'research evidence is append-only'); END;
CREATE TRIGGER IF NOT EXISTS rl_exp_claims_no_delete BEFORE DELETE ON rl_exp_claims BEGIN SELECT RAISE(ABORT,'research evidence is append-only'); END;
