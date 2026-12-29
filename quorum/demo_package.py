"""Manual demo-evaluation package for a candidate that has genuinely reached demo eligibility.

Everything here is read from stored, append-only evidence (immutable strategy source, research ledger, prospective paper record, verified
instrument evidence). Nothing is invented or defaulted: a section with no evidence is reported as missing and the package is INCOMPLETE,
and an incomplete package is never queued as a demo-eligibility notification. The package is advisory; it contains no order instructions that
Quorum could execute, and Quorum never places orders.
"""
from __future__ import annotations
import json

REQUIRED = ("instrument", "provider", "timeframe_seconds", "strategy_name", "strategy_version", "rules_source", "original_vs_challenger",
            "research_evidence", "prospective_evidence", "execution_assumptions", "risks_and_limitations", "invalidation_conditions",
            "manual_demo_instructions")
INVALIDATION = ("The prospective paper record turns negative after costs or the watch is suspended or retired.",
                "Execution evidence (tick size, quantity step, spread, commission, swap) is replaced by newer values that change the result.",
                "The data feed identity or provider changes, or its qualification verdict is no longer QUALIFIED.",
                "The strategy source or its parameters change: a changed strategy is a new version and starts again from research.")
RISKS = ("Historical and paper results do not predict live results.", "Paper fills are hypothetical; real fills, spread and slippage differ.",
         "The prospective sample is small; wide uncertainty remains.", "Quorum places no orders; any demo trade is placed manually by the owner.")


def _q(b, sql, params=()):
    return b.query(sql, list(params))


def _execution_assumptions(b, s):
    """Only verified evidence recorded for THIS candidate's instrument, provider and account profile. None (a missing section, so the package is
    INCOMPLETE) when the scope cannot be established, any required item lacks such evidence, or the evidence cannot be read."""
    from .step_index_spec import scope_for, execution_status, required_for
    try:
        sc = scope_for(b, s["artifact_id"])
        if sc is None or not execution_status(b, sc[0], sc[1], sc[2])["verified"]:
            return None
        out = []
        for e in _q(b, "SELECT field,value,status,source,note FROM lab_instrument_evidence WHERE symbol=? AND status='VERIFIED'", (sc[0],)):
            try:
                scope = json.loads(e["note"])["scope"]
            except Exception:
                continue
            if scope["symbol"] == sc[0] and scope["provider"] == sc[1] and scope["profile"] == sc[2] and e["field"] in required_for(sc[0]):
                out.append({"field": e["field"], "value": e["value"], "status": e["status"], "source": e["source"], "provider": sc[1], "account_profile": sc[2]})
        return out or None
    except Exception:
        return None


def build_package(b, artifact_id):
    """Returns (package dict, list of missing required fields)."""
    s = _q(b, "SELECT artifact_id,root_id,parent_id,filename,language,source_sha256,source_text,symbol,provider,timeframe_seconds,uploaded_at "
              "FROM lab_strategies WHERE artifact_id=?", (artifact_id,))
    pkg = {k: None for k in REQUIRED}
    if s:
        s = s[0]
        pkg.update(instrument=s["symbol"], provider=s["provider"], timeframe_seconds=s["timeframe_seconds"], strategy_name=s["filename"],
                   strategy_version=f"{s['artifact_id']} (sha256 {s['source_sha256']})", rules_source=s["source_text"] or None,
                   language=s["language"], root_id=s["root_id"], parent_id=s["parent_id"])
        if s["parent_id"] or s["root_id"] != s["artifact_id"]:
            base_id = s["parent_id"] or s["root_id"]
            orig = _q(b, "SELECT artifact_id,source_sha256,filename FROM lab_strategies WHERE artifact_id=?", (base_id,))
            bh = _q(b, "SELECT detail FROM rl_experiments WHERE artifact_id=? AND kind='baseline_holdout' ORDER BY seq DESC LIMIT 1", (base_id,))
            ch = _q(b, "SELECT detail FROM rl_experiments WHERE artifact_id=? AND kind='holdout' ORDER BY seq DESC LIMIT 1", (artifact_id,))
            if orig and bh and ch:
                pkg["original_vs_challenger"] = {"original": dict(orig[0]), "original_holdout": json.loads(bh[0]["detail"]),
                                                 "challenger": artifact_id, "challenger_holdout": json.loads(ch[0]["detail"])}
        else:
            pkg["original_vs_challenger"] = "NOT_APPLICABLE: this is an original strategy, not a challenger"
        exp = _q(b, "SELECT kind,outcome,at,detail FROM rl_experiments WHERE artifact_id=? ORDER BY seq", (artifact_id,))
        if exp:
            pkg["research_evidence"] = [{"kind": e["kind"], "outcome": e["outcome"], "at": e["at"], "detail": json.loads(e["detail"])} for e in exp]
        w = _q(b, "SELECT state,frozen_at,spread,history_hash,calendar_version,last_ts FROM pp_watch WHERE artifact_id=?", (artifact_id,))
        t = _q(b, "SELECT COUNT(*) n, COALESCE(SUM(ret),0) net, COALESCE(SUM(stress_ret),0) stress FROM pp_trades WHERE artifact_id=?", (artifact_id,))
        if w and t and t[0]["n"]:
            pkg["prospective_evidence"] = {**dict(w[0]), "trades": t[0]["n"], "net_after_costs": t[0]["net"], "net_stress": t[0]["stress"]}
        pkg["execution_assumptions"] = _execution_assumptions(b, s)
        pkg["manual_demo_instructions"] = [
            f"Open a DEMO account only (never live) on the provider named above and select {s['symbol']} on the {s['timeframe_seconds'] // 60}-minute chart.",
            "Apply exactly the rules in rules_source; do not change any parameter.",
            "Use the minimum lot size and the stop-loss defined by the rules; record every trade, including fill price, spread and time.",
            "Compare your fills with the prospective paper record and stop if results diverge or any invalidation condition occurs.",
            "Quorum places no orders and does not observe your demo account."]
    pkg["risks_and_limitations"] = list(RISKS)
    pkg["invalidation_conditions"] = list(INVALIDATION)
    missing = [k for k in REQUIRED if pkg.get(k) in (None, "", [], {})]
    return pkg, missing


def render(pkg):
    """Plain-text rendering for the email body."""
    out = ["MANUAL DEMO EVALUATION PACKAGE (advisory; orders disabled)", ""]
    for k in REQUIRED:
        v = pkg.get(k)
        out.append(f"== {k.replace('_', ' ').upper()} ==")
        out.append(v if isinstance(v, str) else json.dumps(v, indent=1, sort_keys=True, default=str))
        out.append("")
    return "\n".join(out)
