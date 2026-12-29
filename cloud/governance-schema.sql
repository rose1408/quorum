-- Shared research governance tables. IDENTICAL to the ones the Python research ledger creates (quorum/research_ledger.py); additive, IF NOT EXISTS.
-- NOT applied to production without owner approval (a production migration).
CREATE TABLE IF NOT EXISTS rl_identity(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, artifact_id TEXT NOT NULL UNIQUE, engine TEXT NOT NULL, fp_version TEXT NOT NULL,
  semantic_fp TEXT, source_sha256 TEXT NOT NULL, lineage_root TEXT NOT NULL, relation TEXT NOT NULL, linked_to TEXT, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS rl_identity_fp ON rl_identity(fp_version, semantic_fp);
