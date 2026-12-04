"""Local research memory; no broker operations."""
import hashlib
import json
import sqlite3
from .evolution import StrategyArtifact

class EvolutionStore:
    def __init__(self, connection: sqlite3.Connection, baseline_markets=("XAUUSD",)):
        self.baseline_markets = frozenset(baseline_markets)
        self.db = connection
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS evolution_artifacts(
          id TEXT PRIMARY KEY, manifest TEXT NOT NULL,
          parent_id TEXT REFERENCES evolution_artifacts(id));
        CREATE TABLE IF NOT EXISTS evolution_evidence(
          id TEXT PRIMARY KEY, artifact_id TEXT NOT NULL REFERENCES evolution_artifacts(id),
          stage TEXT NOT NULL, dataset_id TEXT NOT NULL, evidence TEXT NOT NULL);
        """)

    def save(self, artifact: StrategyArtifact):
        if hashlib.sha256(artifact.manifest_json.encode()).hexdigest() != artifact.artifact_id:
            raise ValueError("Artifact integrity failure")
        manifest = json.loads(artifact.manifest_json)
        parent = manifest.get("parent_id")
        if parent is None and manifest.get("symbol") not in self.baseline_markets:
            raise ValueError("Only " + ", ".join(sorted(self.baseline_markets)) + " imported baselines are enabled")
        with self.db:
            self.db.execute("INSERT INTO evolution_artifacts VALUES (?,?,?) ON CONFLICT(id) DO NOTHING",
                            (artifact.artifact_id, artifact.manifest_json, parent))
            if self.load(artifact.artifact_id) != artifact:
                raise ValueError("Stored artifact conflict")

    def load(self, artifact_id):
        row = self.db.execute("SELECT manifest FROM evolution_artifacts WHERE id=?", (artifact_id,)).fetchone()
        if row is None:
            raise KeyError(artifact_id)
        if hashlib.sha256(row[0].encode()).hexdigest() != artifact_id:
            raise ValueError("Stored artifact integrity failure")
        return StrategyArtifact(artifact_id, row[0])

    def record(self, artifact_id, stage, dataset_id, evidence):
        self.load(artifact_id)
        if stage not in {"training","holdout","stress","prospective","rejected"} or not dataset_id:
            raise ValueError("Explicit research stage and dataset required")
        payload = json.dumps(evidence, sort_keys=True, separators=(",",":"), allow_nan=False)
        identity = hashlib.sha256(json.dumps([artifact_id,stage,dataset_id,payload]).encode()).hexdigest()
        with self.db:
            self.db.execute("INSERT INTO evolution_evidence VALUES (?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
                            (identity,artifact_id,stage,dataset_id,payload))
        return identity
