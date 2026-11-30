"""Bounded deterministic research prioritization, never an execution policy."""
from __future__ import annotations

import json
from hashlib import sha256


def choose_grids(grids, observations, cutoff, cycle):
    """Use completed nonoverlapping forward observations known before the search holdout.

    Keep an exploration slot and a minimum of two families where available.
    Observations are (family, start, end, adjusted_r, status, observed_at).
    No result from the current or future holdout may influence this selection.
    """
    scores = {family: [] for family in grids}
    last = {}
    for family, start, end, value, status, observed_at in sorted(observations, key=lambda r: (r[2], r[1], r[0])):
        if family not in scores or not start <= end < cutoff or observed_at >= cutoff:
            continue
        if status not in ("candidate_for_review", "rejected_forward") or start <= last.get(family, -1):
            continue
        scores[family].append(max(-1.0, min(1.0, value)))
        last[family] = end
    if not any(scores.values()) or len(grids) <= 2:
        return dict(grids), {"mode": "full_search", "observations": {k: len(v) for k,v in scores.items()}}
    # Shrink small samples toward zero. Deterministic rotation explores even rejected families.
    rank = sorted(grids, key=lambda k: (-sum(scores[k]) / (3 + len(scores[k])), k))
    explore = rank[1:]
    picked = [rank[0], explore[cycle % len(explore)]]
    return {k: grids[k] for k in picked}, {"mode": "adaptive_family_budget",
        "observations": {k: len(v) for k,v in scores.items()}, "selected": picked,
        "scores": {k: sum(v)/(3+len(v)) for k,v in scores.items()}}


def prior_observations(db, symbol, policy):
    rows = db.execute("""SELECT r.evidence,f.evidence FROM research r
        JOIN forward_evidence f ON r.id=f.candidate_id WHERE r.symbol=? AND r.policy=?""",
        (symbol, policy)).fetchall()
    out = []
    for a,b in rows:
        candidate, forward = json.loads(a), json.loads(b)
        if forward.get("prospective") and "observed_at" in forward:
            out.append((candidate["family"], forward["start"], forward["end"], forward["adjusted_r"],
                        forward["status"], forward["observed_at"]))
    return out
