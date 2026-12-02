-- Additive migration; no execution permissions or existing table changes.
CREATE TABLE IF NOT EXISTS quorum_evolution_artifacts (
 id TEXT PRIMARY KEY CHECK(length(id)=64),
 symbol TEXT NOT NULL CHECK(symbol='XAUUSD'),
 provider TEXT NOT NULL,
 timeframe_seconds INTEGER NOT NULL CHECK(timeframe_seconds>0),
 manifest_json TEXT NOT NULL CHECK(json_valid(manifest_json)),
 parent_id TEXT REFERENCES quorum_evolution_artifacts(id),
 created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS quorum_evolution_evidence (
 id TEXT PRIMARY KEY CHECK(length(id)=64),
 artifact_id TEXT NOT NULL REFERENCES quorum_evolution_artifacts(id),
 stage TEXT NOT NULL CHECK(stage IN ('training','holdout','stress','prospective','rejected')),
 dataset_id TEXT NOT NULL CHECK(length(dataset_id)>0),
 evidence_json TEXT NOT NULL CHECK(json_valid(evidence_json)),
 created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS quorum_evolution_evidence_lookup ON quorum_evolution_evidence(artifact_id,stage,dataset_id);
CREATE TRIGGER IF NOT EXISTS quorum_evolution_artifact_no_update BEFORE UPDATE ON quorum_evolution_artifacts BEGIN SELECT RAISE(ABORT,'immutable artifact'); END;
CREATE TRIGGER IF NOT EXISTS quorum_evolution_artifact_no_delete BEFORE DELETE ON quorum_evolution_artifacts BEGIN SELECT RAISE(ABORT,'immutable artifact'); END;
CREATE TRIGGER IF NOT EXISTS quorum_evolution_evidence_no_update BEFORE UPDATE ON quorum_evolution_evidence BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;
CREATE TRIGGER IF NOT EXISTS quorum_evolution_evidence_no_delete BEFORE DELETE ON quorum_evolution_evidence BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;
