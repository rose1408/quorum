"""Research-only immutable strategy artifacts. Never executes uploaded code."""
from dataclasses import dataclass
import hashlib
import json

LANGUAGES = {"pine", "mql5", "rules-json"}
MARKETS = {"STEP_INDEX", "XAUUSD", "US30", "BTCUSD"}  # BTCUSD/US30 are accepted by the format; baselines stay XAUUSD-only until enabled in the store

@dataclass(frozen=True)
class StrategyArtifact:
    artifact_id: str
    manifest_json: str

def register_strategy(*, source: str, language: str, symbol: str,
                      provider: str, timeframe: int, settings: dict,
                      parent_id: str | None = None) -> StrategyArtifact:
    if language not in LANGUAGES or not (symbol in MARKETS or (str(symbol).startswith("FIXTURE_") and str(provider).startswith("FIXTURE_"))):
        raise ValueError("Unsupported language or market")
    if not isinstance(source, str) or not source.strip() or len(source.encode()) > 262144:
        raise ValueError("Invalid source size")
    if not isinstance(provider, str) or not provider.strip() or type(timeframe) is not int or timeframe <= 0:
        raise ValueError("Provider and timeframe required")
    if not isinstance(settings, dict):
        raise ValueError("Settings must be an object")
    if parent_id is not None and (not isinstance(parent_id, str) or len(parent_id) != 64 or any(c not in "0123456789abcdef" for c in parent_id)):
        raise ValueError("Invalid parent identity")
    if language == "rules-json":
        if not isinstance(json.loads(source), dict):
            raise ValueError("Rules must be an object")
    manifest = json.dumps(dict(schema=1, source=source, language=language,
        symbol=symbol, provider=provider, timeframe=timeframe, settings=settings,
        parent_id=parent_id), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return StrategyArtifact(hashlib.sha256(manifest.encode()).hexdigest(), manifest)

def create_challenger(parent: StrategyArtifact, *, source: str, settings: dict) -> StrategyArtifact:
    if hashlib.sha256(parent.manifest_json.encode()).hexdigest() != parent.artifact_id:
        raise ValueError("Parent integrity failure")
    m = json.loads(parent.manifest_json)
    if source == m["source"] and settings == m["settings"]:
        raise ValueError("Challenger must differ from parent")
    return register_strategy(source=source, settings=settings, language=m["language"],
        symbol=m["symbol"], provider=m["provider"], timeframe=m["timeframe"],
        parent_id=parent.artifact_id)
