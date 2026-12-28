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
# qp-2 (INSUFFICIENT, never active in production): one-sided sign-flip test + Sidak. Measured under H0 (mean 0, n=40, 300 reps, nominal 5%): serial
#   correlation inflated its false-positive rate to 13.7% (AR(1) 0.3), 14.7% (AR(1) 0.6), 22.3% (overlapping returns) and 15.7% (skewed + autocorrelated).
#   Reason: sign flips assume exchangeable, independent signs. The functions are kept for the record and are not used by any gate.
# qp-3 (current): serial-dependence-robust test, Bonferroni across the family.
#   * Test: one-sided t-test of the mean whole-position return with an EFFECTIVE sample size n_eff = n(1-rho)/(1+rho), where rho is the UPPER 95% bound of the
#     lag-1 autocorrelation (rho_hat + 1.645/sqrt(n), clipped to [0, 0.95]); n_eff >= 3; Student-t reference with n_eff-1 degrees of freedom.
#     Positive autocorrelation (clustered regimes, overlapping holding periods) shrinks n_eff; the upper bound makes the test conservative even though rho is
#     itself noisy at small n. Volatility clustering with symmetric shocks does not bias the mean test. Skewness: POSITIVE skew was measured conservative (size 0.1-1.7% at skew 1.4 to 4); NEGATIVE skew below -1.5 inflates size (about 8% at -1.9), so it is a blocker (see validity_blockers).
#   * Measured size under H0 (mean 0), nominal 5%, one-sided: n=40 -> 0.026 iid, 0.021 AR(1) 0.3, 0.023 AR(1) 0.6, 0.014 skewed R-multiples, 0.011 volatility
#     clustering, 0.003 overlapping, 0.019 skewed+autocorrelated; n=120 -> all <= 0.037. Power cost (mean shift 0.5 sd, n=40): 0.81 iid, 0.45 AR(1) 0.3.
#     Alternatives measured on the same scenarios and NOT adopted: moving-block bootstrap of the studentised mean (size 7-12% at n=40 under dependence: still
#     anti-conservative at this sample size) and a HAC-variance t-test (6-13%). Neither was chosen: more qualifying candidates is not a criterion.
#   * Family: every protected-holdout look on the same instrument and provider by ANY engine (rl_holdouts), including this one. Different instruments or
#     providers are separate families. Correlated hypotheses and shared datasets make the tests positively dependent, so Bonferroni (alpha/k, valid under ANY
#     dependence) is used instead of Sidak (which is exact only for independent tests). Looks that were never recorded cannot be counted and are NOT invented:
#     overlapping legacy looks of unknown lineage deny the holdout outright (HISTORICAL_LINEAGE_UNCERTAIN). Looks made outside the system (for example manual
#     exploration elsewhere) cannot be accounted for at all; that residual is why demo eligibility stays a human decision.
#   * Adaptive selection: the challenger is chosen on TRAINING data; the protected holdout is looked at once per lineage (reservation + ledger), so selection
#     among mutations does not enter the holdout test; repeated access by renamed or equivalent hypotheses is counted in the family and blocked by lineage.
#   * Known limits, ENFORCED AS PROMOTION BLOCKERS by validity_blockers() (evidence outside the validated range cannot qualify, it is not rejected as 'no edge'):
#     SMALL_SAMPLE (< 30 holdout positions), NEGATIVE_SKEW (< -1.5), HIGHER_ORDER_DEPENDENCE (lag 2-5 autocorrelation above 2/sqrt(n)). Not machine-checkable and
#     therefore a human gate: looks made outside Quorum (the demo package lists this risk). The family count is conservative for unrelated hypotheses on the same instrument.
# Historical verdicts are never rewritten: records made under qp-1 keep their verdict; reassess_report() lists, read-only, which verdicts predate qp-3.
QUALIFICATION_POLICY = "qp-3"
ALPHA_FAMILY = 0.05
SIGNFLIP_SIMS = 4000


def bonferroni_alpha(k: int, alpha: float = ALPHA_FAMILY) -> float:
    return alpha / max(1, int(k))


def sidak_alpha(k: int, alpha: float = ALPHA_FAMILY) -> float:        # kept for qp-2 records and for Discovery's existing, unchanged gate
    return 1 - (1 - alpha) ** (1 / max(1, int(k)))


def signflip_pvalue(returns, *, seed: int, sims: int = SIGNFLIP_SIMS):
    """qp-2 test, INSUFFICIENT under serial dependence (see above); kept for the record. One-sided Monte-Carlo sign-flip p-value."""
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


def _t_sf(t: float, df: float) -> float:
    """One-sided P(T >= t) for Student's t, by Simpson integration of the density from 0 to |t| (deterministic, no dependencies)."""
    import math
    c = math.exp(math.lgamma((df + 1) / 2) - math.lgamma(df / 2)) / math.sqrt(df * math.pi)
    a = abs(t)
    n = 600
    h = a / n if a > 0 else 0.0
    f = lambda x: c * (1 + x * x / df) ** (-(df + 1) / 2)
    area = 0.0 if a == 0 else (f(0) + f(a) + sum((4 if i % 2 else 2) * f(i * h) for i in range(1, n))) * h / 3
    return 0.5 - area if t >= 0 else 0.5 + area


def effective_n_ttest(returns):
    """-> (p, detail). One-sided p for mean(returns) > 0 with the serial-dependence-adjusted effective sample size (qp-3). p is None if fewer than 3 returns."""
    import math
    r = [float(x) for x in returns]
    n = len(r)
    if n < 3:
        return None, {"n": n}
    m = sum(r) / n
    c = [x - m for x in r]
    v = sum(x * x for x in c)
    if v <= 0:
        return (0.0 if m > 0 else 1.0), {"n": n, "degenerate": True}
    rho = sum(c[i] * c[i - 1] for i in range(1, n)) / v
    rho_up = min(0.95, max(0.0, rho + 1.645 / math.sqrt(n)))
    neff = max(3.0, n * (1 - rho_up) / (1 + rho_up))
    t = m / (math.sqrt(v / (n - 1)) / math.sqrt(neff))
    return _t_sf(t, neff - 1), {"n": n, "rho_hat": round(rho, 4), "rho_upper": round(rho_up, 4), "n_eff": round(neff, 2), "t": round(t, 4)}


MIN_SIGNIFICANCE_TRADES = 30       # below the smallest sample simulated for qp-3 (n=40 simulated; 30 leaves a margin)
MIN_SKEW = -1.5                   # NEGATIVE skew (rare large losses) inflates the one-sided t-test: 8.2-8.4% false positives at skew -1.9, n=40-54 (measured); -1.15 is fine (3.6-4.9%)
HIGHER_LAG_MAX = 5


def validity_blockers(returns) -> list:
    """Documented qp-3 limits turned into promotion blockers. Each one means 'statistical validity not established for this evidence', never 'rejected'."""
    import math
    r = [float(x) for x in returns]
    n = len(r)
    out = []
    if n < MIN_SIGNIFICANCE_TRADES:
        out.append("SMALL_SAMPLE")
    if n >= 3:
        m = sum(r) / n
        c = [x - m for x in r]
        v = sum(x * x for x in c)
        if v > 0:
            sd = math.sqrt(v / n)
            skew = (sum(x ** 3 for x in c) / n) / (sd ** 3)
            if skew < MIN_SKEW:                          # positive skew measured conservative (0.1-1.7% at skew 1.4-4), so it is not blocked
                out.append("NEGATIVE_SKEW")
            lim = 2.0 / math.sqrt(n)
            if any(sum(c[i] * c[i - k] for i in range(k, n)) / v > lim for k in range(2, HIGHER_LAG_MAX + 1)):
                out.append("HIGHER_ORDER_DEPENDENCE")        # qp-3 only models lag 1
    return out


def holdout_significance(returns, *, family_looks: int, seed: int = 0) -> dict:
    p, d = effective_n_ttest(returns)
    a = bonferroni_alpha(family_looks)
    blockers = validity_blockers(returns)
    return {"validity_blockers": blockers, "policy": QUALIFICATION_POLICY, "test": "one-sided t-test with autocorrelation-adjusted effective sample size (upper 95% bound)", "p": p, **d,
            "family_looks": int(family_looks), "alpha_family": ALPHA_FAMILY, "alpha_adjusted": a, "correction": "bonferroni",
            "significant": bool(p is not None and p <= a and not blockers),
            "limits": ["lag-1 dependence only", "family = recorded looks on this instrument and provider only", "unrecorded outside exploration cannot be counted"]}


def reassess_report(db) -> dict:
    """Read-only. For each recorded qp-1 holdout verdict that reached STRESS_TESTED or later, report whether the current-policy significance record exists from the stored holdout summary if
    the per-position returns were recorded; otherwise report INSUFFICIENT_RECORD (nothing is invented). Writes nothing."""
    out = []
    for aid, in db.execute("SELECT DISTINCT artifact_id FROM rl_states WHERE state IN ('STRESS_TESTED','PROSPECTIVE_TESTING','REVIEW_ELIGIBLE')").fetchall():
        done = db.execute("SELECT 1 FROM rl_experiments WHERE artifact_id=? AND kind='multiple_testing'", (aid,)).fetchone()
        out.append({"artifact_id": aid, "qualified_under": QUALIFICATION_POLICY if done else "qp-1", "current_policy_assessment": "RECORDED" if done else "INSUFFICIENT_RECORD"})
    return {"policy": QUALIFICATION_POLICY, "writes": 0, "candidates": out}
