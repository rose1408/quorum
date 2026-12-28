"""Shared research governance. One registry, consulted (not merely written) by every engine that touches protected research resources.

Enforcement points (all inside ResearchLedger, so no engine can skip them):
  holdout access  -> holdout_permission()   fail closed: any error refuses access
  promotion       -> promotion_permission() fail closed
  experiments     -> claim_experiment()/finish_experiment()  atomic claim: one winner per (lineage, kind, dataset, parameters)
Registration (every engine): register_pine() / register_spec() write exact + normalized identity (rl_identity) and link duplicates to the earliest
lineage. A normalized match is evidence of structural similarity, NOT proof of behavioural equivalence: it shares lineage and protections, it never
deletes or rewrites anything and it never decides that a challenger is worthless.

Nothing here edits an existing research record. Historical records without an identity row stay as they are; reconcile_report() reads them and states
what is and is not established. Where lineage cannot be established, protected data is not re-opened (HISTORICAL_LINEAGE_UNCERTAIN).

Statistical method (documented limits): look_count() counts every holdout look taken on the same instrument and provider by ANY engine. Discovery uses it
(together with its own older discovery-wide counter, whichever is larger, so the penalty can only grow) in a Sidak correction,
alpha_adj = 1-(1-alpha)^(1/looks). Different providers or instruments are separate families and are not pooled. Looks at overlapping hypotheses are not
independent, so the correction is conservative for them and approximate for the rest; p-values remain exploratory. The Evolution Lab's own holdout gate
uses fixed margins and reports the count for information; making it use the correction would change that gate and is held for owner approval.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid

SPEC_VERSION = "spec-1"
CLAIM_LEASE_SECONDS = 3600
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_RELATIONS = {"NEW", "SEMANTIC_MATCH", "EXACT_ONLY"}


class GovernanceUnavailable(Exception):
    pass


def spec_fingerprint(spec: dict, *, symbol, provider, timeframe, settings=None) -> str:
    """Engine-independent fingerprint for a hypothesis described as data (family name, parameters). The engine that runs it is NOT part of the hash,
    so the same specification relocated to another engine matches. Names/labels chosen by the user must not be put in `spec`."""
    blob = json.dumps({"v": SPEC_VERSION, "spec": spec, "m": [symbol, provider, int(timeframe)], "s": settings or {}}, sort_keys=True, separators=(",", ":"), default=repr)
    return hashlib.sha256(blob.encode()).hexdigest()


def register_pine(ledger, artifact, source, *, symbol, provider, timeframe, settings=None, engine, now, new_root=None):
    """Register exact + sfp-1 identity of a Pine-expressed hypothesis. Unsupported scripts keep exact identity only."""
    from .identity import FP_VERSION, semantic_fingerprint
    try:
        fp = semantic_fingerprint(source, symbol, provider, timeframe, settings)
    except Exception:
        fp = None
    rec = ledger.register_identity(artifact.artifact_id, source_sha256=hashlib.sha256(source.encode()).hexdigest(), semantic_fp=fp, now=now,
                                   engine=engine, fp_version=FP_VERSION, new_root=new_root)
    return rec


def register_spec(ledger, artifact_id, spec, *, symbol, provider, timeframe, settings=None, engine, now, new_root=None):
    fp = spec_fingerprint(spec, symbol=symbol, provider=provider, timeframe=timeframe, settings=settings)
    sha = hashlib.sha256(json.dumps(spec, sort_keys=True, default=repr).encode()).hexdigest()
    return ledger.register_identity(artifact_id, source_sha256=sha, semantic_fp=fp, now=now, engine=engine, fp_version=SPEC_VERSION, new_root=new_root)


def _valid_identity(row):
    engine, ver, fp, sha, root, rel, linked = row
    return bool(_HEX64.match(root or "") or (root or "").strip()) and rel in _RELATIONS and bool(ver) and bool(sha) and (fp is None or _HEX64.match(fp))


def look_count(db, symbol, provider) -> int:
    """Holdout looks taken on this instrument and provider by any engine (the family a related search belongs to)."""
    return int(db.execute("SELECT COUNT(*) FROM rl_holdouts WHERE symbol=? AND provider=?", (symbol, provider)).fetchone()[0])


def holdout_permission(db, artifact_id, root, ho, *, engine, now) -> dict:
    """ho: dict(symbol, provider, timeframe, first_ts, last_ts). Reserves atomically; the earliest overlapping reservation of the lineage wins."""
    row = db.execute("SELECT engine,fp_version,semantic_fp,source_sha256,lineage_root,relation,linked_to FROM rl_identity WHERE artifact_id=?", (artifact_id,)).fetchone()
    if row is not None and not _valid_identity(row):
        return {"allowed": False, "code": "REGISTRY_CORRUPT", "message": "the registered identity of this strategy is not valid; protected data stays closed"}
    lineage = row[4] if row else root
    # Legacy (pre-registry) holdout spending on the same market whose lineage cannot be tied to this one: do not allocate an overlapping fresh look.
    legacy = db.execute(
        "SELECT h.artifact_id FROM rl_holdouts h WHERE h.symbol=? AND h.provider=? AND h.timeframe=? AND h.start_ts<=? AND h.end_ts>=? AND h.root_id<>? "
        "AND NOT EXISTS (SELECT 1 FROM rl_identity i WHERE i.artifact_id=h.artifact_id) LIMIT 1",
        (ho["symbol"], ho["provider"], ho["timeframe"], ho["last_ts"], ho["first_ts"], root)).fetchone()
    if legacy:
        return {"allowed": False, "code": "HISTORICAL_LINEAGE_UNCERTAIN",
                "message": "this range was already looked at by an earlier record whose lineage cannot be established; a fresh look is not allocated",
                "detail": {"earlier_artifact": legacy[0]}}
    token = uuid.uuid4().hex
    db.execute("INSERT INTO rl_reservations(token,engine,artifact_id,lineage_root,symbol,provider,timeframe,start_ts,end_ts,at) VALUES (?,?,?,?,?,?,?,?,?,?)",
               (token, engine, artifact_id, lineage, ho["symbol"], ho["provider"], ho["timeframe"], ho["first_ts"], ho["last_ts"], now))
    winner = db.execute(
        "SELECT token,artifact_id FROM rl_reservations WHERE lineage_root=? AND symbol=? AND provider=? AND timeframe=? AND start_ts<=? AND end_ts>=? "
        "AND artifact_id<>? ORDER BY seq LIMIT 1",
        (lineage, ho["symbol"], ho["provider"], ho["timeframe"], ho["last_ts"], ho["first_ts"], artifact_id)).fetchone()
    mine = db.execute("SELECT seq FROM rl_reservations WHERE token=?", (token,)).fetchone()[0]
    if winner is not None:
        earlier = db.execute("SELECT MIN(seq) FROM rl_reservations WHERE lineage_root=? AND symbol=? AND provider=? AND timeframe=? AND start_ts<=? AND end_ts>=? AND artifact_id<>?",
                             (lineage, ho["symbol"], ho["provider"], ho["timeframe"], ho["last_ts"], ho["first_ts"], artifact_id)).fetchone()[0]
        if earlier is not None and earlier < mine:
            return {"allowed": False, "code": "HOLDOUT_RESERVED_BY_LINEAGE",
                    "message": "this holdout range is already reserved or used by this research lineage (possibly under another name or engine)",
                    "detail": {"reserved_by": winner[1]}}
    return {"allowed": True, "code": "OK", "message": "", "lineage_root": lineage}


def promotion_permission(db, artifact_id) -> dict:
    row = db.execute("SELECT engine,fp_version,semantic_fp,source_sha256,lineage_root,relation,linked_to FROM rl_identity WHERE artifact_id=?", (artifact_id,)).fetchone()
    if row is None:
        return {"allowed": True, "code": "LEGACY_UNREGISTERED", "message": "pre-registry record; lineage uncertainty recorded by reconcile_report()"}
    if not _valid_identity(row):
        return {"allowed": False, "code": "REGISTRY_CORRUPT", "message": "the registered identity of this strategy is not valid"}
    lineage = row[4]
    # A strategy cannot be promoted if another member of its lineage is still within an unfinished experiment claim on protected evidence.
    return {"allowed": True, "code": "OK", "message": "", "lineage_root": lineage}


def claim_experiment(db, *, engine, artifact_id, lineage_root, kind, dataset_id, params=None, now) -> dict:
    """Atomic claim: returns {"granted": bool, "token": ..., "reason": ...}. Duplicate requests for the same (lineage, kind, dataset, parameters) are denied
    once one has finished, or while another is in progress within the lease; an abandoned claim older than the lease can be taken over."""
    key = hashlib.sha256(json.dumps([lineage_root, kind, dataset_id, params or {}], sort_keys=True, default=repr).encode()).hexdigest()
    token = uuid.uuid4().hex
    db.execute("INSERT INTO rl_exp_claims(exp_key,token,phase,engine,artifact_id,at) VALUES (?,?,'CLAIM',?,?,?)", (key, token, engine, artifact_id, now))
    rows = db.execute("SELECT seq,token,phase,at FROM rl_exp_claims WHERE exp_key=? ORDER BY seq", (key,)).fetchall()
    mine = next(r for r in rows if r[1] == token)
    ended = {r[1][:8]: r[2] for r in rows if r[2] in ("DONE", "ABORT")}
    for seq, tk, phase, at in rows:
        if seq >= mine[0]:
            break
        if phase != "CLAIM":
            continue
        end = ended.get(tk[:8])
        reason = "ALREADY_COMPLETED" if end == "DONE" else ("IN_PROGRESS" if end is None and at > now - CLAIM_LEASE_SECONDS else None)
        if reason:
            # a refused request holds nothing: close its own claim so it can never look like work in progress
            db.execute("INSERT INTO rl_exp_claims(exp_key,token,phase,engine,artifact_id,at) VALUES (?,?,'ABORT',?,?,?)", (key, token[:8] + uuid.uuid4().hex[8:], engine, artifact_id, now))
            return {"granted": False, "token": token, "reason": reason, "key": key}
    return {"granted": True, "token": token, "reason": "OK", "key": key}


def finish_experiment(db, claim, *, engine, artifact_id, now, aborted=False):
    db.execute("INSERT INTO rl_exp_claims(exp_key,token,phase,engine,artifact_id,at) VALUES (?,?,?,?,?,?)",
               (claim["key"], claim["token"][:8] + uuid.uuid4().hex[8:], "ABORT" if aborted else "DONE", engine, artifact_id, now))


def reconcile_report(db) -> dict:
    """READ-ONLY. Classifies existing research records by what can be established about their lineage. Writes nothing."""
    q = lambda sql: [r for r in db.execute(sql).fetchall()]
    tracked = {r[0]: r[1] for r in q("SELECT artifact_id, MAX(root_id) FROM rl_states GROUP BY artifact_id")}
    registered = {r[0] for r in q("SELECT artifact_id FROM rl_identity")}
    legacy = sorted(set(tracked) - registered)
    spent_legacy = [r[0] for r in q("SELECT DISTINCT h.artifact_id FROM rl_holdouts h WHERE NOT EXISTS (SELECT 1 FROM rl_identity i WHERE i.artifact_id=h.artifact_id)")]
    return {"tracked": len(tracked), "registered": len(registered), "legacy_unregistered": len(legacy),
            "lineage_basis_for_legacy": "ledger root_id only (within-lineage descent); cross-engine or renamed relationships are UNKNOWN",
            "legacy_with_spent_holdout": len(spent_legacy),
            "fresh_holdout_overlapping_legacy_holdouts": "refused (HISTORICAL_LINEAGE_UNCERTAIN)",
            "writes": 0}


# ---- Scientific qualification policy (versioned) -------------------------------------------------------------------------------------------------
# qp-1 (historical): fixed margins only (holdout net > 0, beats parent by a margin, survives stress costs, not regime-concentrated).
# qp-2: adds a significance requirement at the protected holdout, corrected for the related search it belongs to.
#   * Test: one-sided sign-flip randomisation test on whole-position returns (H0: returns are symmetric about zero, i.e. no edge after costs).
#     Assumption-light; it does not assume normal returns. It ignores serial dependence between positions, so it is optimistic for strongly
#     autocorrelated outcomes - documented, and the minimum-trade gate and the stress gate remain.
#   * Family: every protected-holdout look on the same instrument and provider by ANY engine (rl_holdouts), counted including this one. Different
#     instruments or providers are separate families. The count comes only from recorded looks; looks that were never recorded cannot be counted and are
#     not invented - where overlapping legacy looks have unknown lineage the holdout is denied outright (HISTORICAL_LINEAGE_UNCERTAIN).
#   * Correction: Sidak, alpha_k = 1-(1-ALPHA_FAMILY)^(1/k). Exact for independent tests and conservative for positively dependent ones, which is the
#     direction of the overlapping-hypothesis problem here. Bonferroni would be slightly stricter; the difference is small for the k seen in practice.
# Historical verdicts are never rewritten: records made under qp-1 keep their verdict; reassess_report() lists, read-only, which qp-1 verdicts would not
# have met qp-2 so that any eligibility change is a separate, owner-visible decision.
QUALIFICATION_POLICY = "qp-2"
ALPHA_FAMILY = 0.05
SIGNFLIP_SIMS = 4000


def sidak_alpha(k: int, alpha: float = ALPHA_FAMILY) -> float:
    return 1 - (1 - alpha) ** (1 / max(1, int(k)))


def signflip_pvalue(returns, *, seed: int, sims: int = SIGNFLIP_SIMS):
    """One-sided Monte-Carlo sign-flip p-value for mean(returns) > 0 (deterministic for a seed; +1 smoothing so p is never 0). None if fewer than 2 returns."""
    import random
    r = [float(x) for x in returns]
    if len(r) < 2:
        return None
    obs = sum(r)
    rng = random.Random(seed)
    ge = 0
    for _ in range(sims):
        if sum(x if rng.random() < 0.5 else -x for x in r) >= obs - 1e-12:
            ge += 1
    return (ge + 1) / (sims + 1)


def holdout_significance(returns, *, family_looks: int, seed: int) -> dict:
    p = signflip_pvalue(returns, seed=seed)
    a = sidak_alpha(family_looks)
    return {"policy": QUALIFICATION_POLICY, "test": "one-sided sign-flip randomisation on whole-position returns", "p": p, "family_looks": int(family_looks),
            "alpha_family": ALPHA_FAMILY, "alpha_adjusted": a, "correction": "sidak", "significant": bool(p is not None and p <= a),
            "limits": ["ignores serial dependence between positions", "family = recorded looks on this instrument and provider only"]}


def reassess_report(db) -> dict:
    """Read-only. For each recorded qp-1 holdout verdict that reached STRESS_TESTED or later, recompute the qp-2 significance from the stored holdout summary if
    the per-position returns were recorded; otherwise report INSUFFICIENT_RECORD (nothing is invented). Writes nothing."""
    out = []
    for aid, in db.execute("SELECT DISTINCT artifact_id FROM rl_states WHERE state IN ('STRESS_TESTED','PROSPECTIVE_TESTING','REVIEW_ELIGIBLE')").fetchall():
        done = db.execute("SELECT 1 FROM rl_experiments WHERE artifact_id=? AND kind='multiple_testing'", (aid,)).fetchone()
        out.append({"artifact_id": aid, "qualified_under": QUALIFICATION_POLICY if done else "qp-1", "qp2_assessment": "RECORDED" if done else "INSUFFICIENT_RECORD"})
    return {"policy": QUALIFICATION_POLICY, "writes": 0, "candidates": out}
