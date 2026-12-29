"""Bounded original indicator/strategy discovery for a synthetic instrument (Step Index). Research only; no orders.

Step Index is a synthetic Deriv index. Nothing here assumes conventional technical analysis works on it: the expected outcome of
most rounds is rejection, and rejections are kept as evidence. No result is forced.

Pipeline (one round, at most MAX_PER_ROUND new candidates, MAX_TOTAL candidates ever):
 1. A deterministic pool of template strategies (Pine v5 subset text; no parameter is tuned beyond a small fixed grid).
 2. Every new candidate is scored on TRAINING data only, after a one-pip baseline cost. Weak ones are rejected and recorded.
 3. Exactly ONE champion per round (best training net among those that pass) is carried forward; the other screened candidates are
    recorded as NOT_SELECTED. This bounds how often the holdout is looked at (one look per round).
 4. The champion must survive parameter-neighbour checks on training data (no fragile peak).
 5. The champion opens the holdout once. Required there: enough trades, positive net after the baseline cost, positive net at the
    two-pip HYPOTHETICAL spread and under half-pip adverse slippage per side, and a random-entry benchmark p-value below a
    Sidak-adjusted alpha that tightens with every holdout look this lineage of discovery has already taken (multiple-testing control).
    Three- and five-pip spreads and one-pip slippage are reported as hypothetical scenarios.
 6. A survivor is only ever "exploratory": execution assumptions stay PROVISIONAL until the owner's account-specific checks are VERIFIED,
    so no discovery or demo-eligibility alert is sent for it.

Stops and targets are never closer than the instrument's 8-pip minimum (0.8 price units), enforced in the generated source itself.
The random-entry benchmark keeps each position's side and holding time and moves it to a uniformly random start; it is a timing null
(it does not model stops or targets) and is reported as such.
"""
from __future__ import annotations
import hashlib, math, random
from dataclasses import dataclass

from .evolution import register_strategy
from .pine import parse, to_pine
from .pine_lab import (EMBARGO_BARS, MIN_TRADES, MIN_PROFIT_FACTOR, evaluate, positions, jsonable, split, export_source)
from . import step_index_spec as spec

FAMILY = "step-discovery-v1"
MAX_PER_ROUND = 20
MAX_TOTAL = 60
NULL_SIMS = 1000
ALPHA = 0.05
NEIGHBOUR_MIN_SHARE = 0.8
SL_RR = ((2.0, 1.0), (2.0, 2.0), (3.0, 1.0), (3.0, 2.0))   # ATR multiples for the stop, reward:risk for the target


@dataclass(frozen=True)
class Candidate:
    template: str
    params: tuple
    sl: float
    rr: float
    floor: float = spec.MIN_STOP_PRICE      # minimum stop/target distance in price units (Step Index: 8 pips). Other markets pass 0.0: no verified minimum is assumed.

    @property
    def label(self):
        return f"{self.template}{list(self.params)} stop={self.sl}ATR rr={self.rr}"

    def source(self):
        sig = {
            "ema_cross": lambda f, s: (f"ef = ta.ema(close, {f})\nes = ta.ema(close, {s})\n", "ef > es and ef[1] <= es[1]", "ef < es and ef[1] >= es[1]"),
            "rsi_revert": lambda lo, hi: ("r = ta.rsi(close, 14)\n", f"r < {lo}", f"r > {hi}"),
            "donchian_break": lambda n: (f"hh = ta.highest(high, {n})[1]\nll = ta.lowest(low, {n})[1]\n", "close > hh", "close < ll"),
            "band_revert": lambda k: ("bm = ta.sma(close, 30)\nbs = ta.stdev(close, 30)\n", f"close < bm - {k} * bs", f"close > bm + {k} * bs"),
            "momentum": lambda n: (f"ch = ta.change(close, {n})\n", "ch > atr", "ch < -atr"),
        }[self.template](*self.params)
        pre, long_sig, short_sig = sig
        floor = self.floor
        return (f"//@version=5\nstrategy(\"QD {self.label}\", overlay=true, process_orders_on_close=true)\n"
                f"// Quorum discovery candidate ({FAMILY}). Exploratory research only; Step Index is synthetic.\n"
                f"atr = ta.atr(14)\n{pre}longSig = {long_sig}\nshortSig = {short_sig}\nvar float sd = na\nvar float td = na\n"
                f"if strategy.position_size == 0 and atr > 0\n"
                f"    if longSig\n        sd := math.max(atr * {self.sl}, {floor})\n        td := math.max(sd * {self.rr}, {floor})\n        strategy.entry(\"L\", strategy.long)\n"
                f"    else if shortSig\n        sd := math.max(atr * {self.sl}, {floor})\n        td := math.max(sd * {self.rr}, {floor})\n        strategy.entry(\"S\", strategy.short)\n"
                f"if strategy.position_size > 0\n    strategy.exit(\"XL\", from_entry=\"L\", stop=strategy.position_avg_price - sd, limit=strategy.position_avg_price + td)\n"
                f"if strategy.position_size < 0\n    strategy.exit(\"XS\", from_entry=\"S\", stop=strategy.position_avg_price + sd, limit=strategy.position_avg_price - td)\n")


PARAMS = {"ema_cross": ((8, 21), (13, 34), (21, 55)), "rsi_revert": ((25, 75), (30, 70), (20, 80)), "donchian_break": ((20,), (40,), (80,)),
          "band_revert": ((1.5,), (2.0,), (2.5,)), "momentum": ((6,), (12,), (24,))}


def pool(floor=spec.MIN_STOP_PRICE):
    """Deterministic, bounded candidate pool (60). Order is fixed so every run proposes the same next candidates."""
    return [Candidate(t, p, sl, rr, floor) for t in sorted(PARAMS) for p in PARAMS[t] for sl, rr in SL_RR][:MAX_TOTAL]


def neighbours(c):
    """Same template with one thing changed: another parameter set, or another stop/target pairing."""
    out = [Candidate(c.template, p, c.sl, c.rr, c.floor) for p in PARAMS[c.template] if p != c.params]
    out += [Candidate(c.template, c.params, sl, rr, c.floor) for sl, rr in SL_RR if (sl, rr) != (c.sl, c.rr)]
    return out


def random_entry_pvalue(h_trades, hold, cost, observed_net, *, seed, sims=NULL_SIMS):
    """P(random-entry net >= observed net). Each whole position keeps its side and holding time (bars) and gets a uniformly random start."""
    idx = {c.ts: i for i, c in enumerate(hold)}
    pos = []
    for p in positions(h_trades):
        a, b = idx.get(p.get("entry_ts")), idx.get(p.get("exit_ts"))
        if a is None or b is None or b <= a:
            continue
        pos.append((1 if p.get("side", "long") in ("long", 1, "L") else -1, b - a))
    if not pos:
        return None
    rng = random.Random(seed)
    closes = [c.close for c in hold]
    n = len(closes)
    ge = 0
    for _ in range(sims):
        net = 0.0
        for side, hb in pos:
            if hb >= n - 1:
                continue
            i = rng.randrange(0, n - hb)
            net += (side * (closes[i + hb] - closes[i]) - cost) / closes[i]
        ge += net >= observed_net
    return (1 + ge) / (1 + sims)


def random_entry_stop_pvalue(champ, h_trades, hold, cost, observed_net, *, seed, sims=NULL_SIMS):
    """Stop-aware timing null. Same number of trades and sides as observed, random start bars, and the candidate's OWN stop/target
    (ATR multiple with the minimum-distance floor) applied to each random entry. Conservative on ties: if a bar touches both, the stop fills.
    Still a timing null only: it keeps the candidate's exits and sides, so it says nothing about whether the exit rule itself has an edge."""
    from .step_signals import atr as _atr
    sides = [1 if t.get("side", "long") in ("long", 1, "L") else -1 for t in h_trades]
    if not sides:
        return None
    a = _atr(hold)
    ok = [i for i in range(len(hold) - 1) if a[i] is not None and a[i] > 0]
    if not ok:
        return None
    rng = random.Random(seed + 1)
    ge = 0
    for _ in range(sims):
        net = 0.0
        for side in sides:
            i = ok[rng.randrange(len(ok))]
            e = hold[i].close
            sd_ = max(a[i] * champ.sl, champ.floor)
            td_ = max(sd_ * champ.rr, champ.floor)
            stop, tgt = e - side * sd_, e + side * td_
            exit_px = hold[-1].close
            for j in range(i + 1, len(hold)):
                b = hold[j]
                if (side == 1 and b.low <= stop) or (side == -1 and b.high >= stop):
                    exit_px = stop
                    break
                if (side == 1 and b.high >= tgt) or (side == -1 and b.low <= tgt):
                    exit_px = tgt
                    break
            net += (side * (exit_px - e) - cost) / e
        ge += net >= observed_net
    return (1 + ge) / (1 + sims)


NULL_LIMITATIONS = (
    "Both nulls are TIMING nulls with a fixed side mix. They do not test the exit rule or the choice of template.",
    "The first null ignores stops entirely; the second applies the candidate's own stops and targets with stop-first tie-breaking.",
    "Bars within a holdout are serially dependent and random entries may overlap, so p-values are approximate, not exact.",
    "A small p-value is exploratory evidence on one holdout window, not proof of an edge or of future profit.",
)


def _seed(art_id):
    return int(hashlib.sha256(art_id.encode()).hexdigest()[:12], 16)


MIN_FRESH_HOLDOUT_BARS = 200


def _burned_end(ledger, symbol, provider, tf):
    try:
        row = ledger.db.execute("SELECT MAX(end_ts) FROM rl_holdouts WHERE symbol=? AND provider=? AND timeframe=?", (symbol, provider, tf)).fetchone()
    except Exception as exc:                  # fail closed: if spent holdouts cannot be read, no fresh look may be assumed
        raise ValueError("GOVERNANCE_UNAVAILABLE: spent holdouts could not be read") from exc
    return row[0] if row and row[0] is not None else None


def _sweep_interrupted(ledger, symbol, provider, tf, now):
    """Close candidates a crashed round left half-way. Evidence is kept; nothing is retried against a holdout.
    VALIDATED/BACKTESTED means a champion was chosen but the round never finished, so it is rejected as interrupted (its holdout, if it
    was opened, stays spent). DRAFT candidates simply get re-evaluated by the resume rule."""
    try:
        ids = [r[0] for r in ledger.db.execute(
            "SELECT DISTINCT e.artifact_id FROM rl_experiments e JOIN rl_datasets d ON d.id=e.dataset_id "
            "WHERE e.kind='discovery_train' AND d.symbol=? AND d.provider=? AND d.timeframe=?", (symbol, provider, tf)).fetchall()]
    except Exception:
        return 0
    n = 0
    for aid in ids:
        if ledger.state(aid) in ("VALIDATED", "BACKTESTED"):
            spent = ledger.db.execute("SELECT 1 FROM rl_holdouts WHERE artifact_id=?", (aid,)).fetchone() is not None
            ledger.reject(aid, "INTERRUPTED_AFTER_HOLDOUT" if spent else "INTERRUPTED_BEFORE_HOLDOUT", {"note": "round did not finish; not retried"}, now=now)
            n += 1
    return n


def _holdout_looks(ledger, symbol=None, provider=None):
    """Looks already taken. Never smaller than before: the older discovery-wide count is kept as a floor and the shared count (any engine, this
    instrument and provider) can only raise it. If neither can be read the round stops (fail closed) instead of assuming zero looks."""
    from . import governance
    try:
        n = ledger.db.execute("SELECT COUNT(*) FROM rl_experiments WHERE kind='discovery_holdout'").fetchone()[0]
        shared = governance.look_count(ledger.db, symbol, provider) if symbol is not None else 0
    except Exception as exc:
        raise ValueError("GOVERNANCE_UNAVAILABLE: holdout looks could not be counted") from exc
    return max(n, shared - 1)       # shared already includes the look just taken; the caller adds 1


def candidate_artifact(c, *, symbol, provider, tf, family_name, floor):
    """The single place a candidate's immutable identity is built. discovery_round and exhaustion_status both call it, so the early check can never
    drift from the identities the ledger actually holds."""
    return register_strategy(source=c.source(), language="pine", symbol=symbol, provider=provider, timeframe=tf,
                             settings={"discovery": c.label, "family": family_name, "min_stop_price": floor})


def exhaustion_status(ledger, *, symbol, provider, tf, floor, fam=None):
    """Read-only, data-independent check of a family's candidate ledger, run BEFORE any candle is loaded or qualified.

    A candidate's artifact identity is a hash of its own definition (never of market data), so the family's identities can be derived without
    touching candles and their latest states read in ONE query. The result mirrors the candidate loop in discovery_round exactly:
      EXHAUSTED   every candidate is tracked and every latest state is REJECTED (the only state from which nothing more is owed)
      INCOMPLETE  at least one candidate is untracked or still DRAFT: it is owed an evaluation, so the full gated path must run
      INTERRUPTED a candidate sits in VALIDATED/BACKTESTED: a crashed round; the full path must run so it is swept and recorded
      UNAVAILABLE the ledger could not be read or identities could not be derived: exhaustion is not established, so the full path runs
    Only EXHAUSTED allows a short-circuit; every other answer, including any error, falls through to the unchanged gated path (fail closed)."""
    try:
        family_name = fam.FAMILY if fam else FAMILY
        pool_fn = fam.pool if fam else pool
        ids = [candidate_artifact(c, symbol=symbol, provider=provider, tf=tf, family_name=family_name, floor=floor).artifact_id for c in pool_fn(floor)]
        if not ids:
            return {"status": "UNAVAILABLE", "reason": "EMPTY_POOL", "total": 0}
        latest = {}
        rows = ledger.db.execute("SELECT artifact_id,state FROM rl_states WHERE artifact_id IN (%s) ORDER BY seq" % ",".join("?" * len(ids)), tuple(ids)).fetchall()
        for aid, st in rows:
            latest[aid] = st
    except Exception as e:
        # Quota exhaustion and a lost fence are control signals for the runner, never "ledger unavailable": they propagate unchanged so quota
        # enforcement and fencing behave exactly as they do everywhere else. Any other error means exhaustion is not established (fail closed).
        from .d1 import D1QuotaError
        from .lab_jobs import StaleFence
        if isinstance(e, (D1QuotaError, StaleFence)):
            raise
        return {"status": "UNAVAILABLE", "reason": "LEDGER_OR_IDENTITY_ERROR", "total": 0}
    states = [latest.get(i) for i in ids]
    if any(st in ("VALIDATED", "BACKTESTED") for st in states):
        return {"status": "INTERRUPTED", "total": len(ids)}
    if any(st is None or st == "DRAFT" for st in states):
        return {"status": "INCOMPLETE", "total": len(ids), "untested": sum(1 for st in states if st is None or st == "DRAFT")}
    if all(st == "REJECTED" for st in states):
        return {"status": "EXHAUSTED", "total": len(ids)}
    return {"status": "INCOMPLETE", "total": len(ids), "untested": 0, "unrecognised_state": True}      # an unknown state is never treated as done


def discovery_round(ledger, store, *, candles, tf, symbol, provider, now, spread, calendar_version=None, source_label="quorum-discovery", sims=NULL_SIMS, floor=spec.MIN_STOP_PRICE, unit=spec.PIP, execution_verified=False, fam=None):
    """fam: an optional alternative candidate family module (smc_discovery). None keeps this module's own pool, nulls and export exactly as before.
    floor/unit: Step Index uses its 0.8 stop floor and 0.1 pip. Other markets pass floor=0.0 and unit=their baseline spread, so a '2 pip' scenario means 2x the baseline cost and nothing more."""
    family_name = fam.FAMILY if fam else FAMILY
    pool_fn = fam.pool if fam else pool
    nb_fn = fam.neighbours if fam else neighbours
    max_total = fam.MAX_TOTAL if fam else MAX_TOTAL
    limits = fam.NULL_LIMITATIONS if fam else NULL_LIMITATIONS
    train, hold = split(candles)
    try:
        burned = _burned_end(ledger, symbol, provider, tf)
    except ValueError as exc:
        return {"status": "GOVERNANCE_UNAVAILABLE", "reason": str(exc), "holdout_read": False, "orders_enabled": False}
    if burned is not None:
        # A holdout that has been looked at is spent. Its bars may become training data, but the next look needs bars strictly after it.
        k = max((i for i, c in enumerate(candles) if c.ts <= burned), default=-1) + 1
        train, hold = candles[:k], candles[k + EMBARGO_BARS:]
        if len(hold) < MIN_FRESH_HOLDOUT_BARS:
            return {"status": "AWAITING_FRESH_HOLDOUT", "fresh_bars": len(hold), "needed": MIN_FRESH_HOLDOUT_BARS, "last_spent_holdout_end": burned,
                    "orders_enabled": False, "explanation": "The previous holdout is spent. No candidate is tested until enough bars after it exist."}
    if len(train) < 400 or len(hold) < MIN_FRESH_HOLDOUT_BARS:
        return {"status": "INSUFFICIENT_DATA", "bars": len(candles)}
    _sweep_interrupted(ledger, symbol, provider, tf, now)
    batch, resumed = [], []
    for c in pool_fn(floor):
        art = candidate_artifact(c, symbol=symbol, provider=provider, tf=tf, family_name=family_name, floor=floor)
        st = ledger.state(art.artifact_id)
        # Resume rule: a candidate registered by a round that crashed before evaluating it is still owed its evaluation, not skipped.
        if st == "DRAFT":
            resumed.append((c, art))
        elif st is None:
            batch.append((c, art))
        if len(batch) + len(resumed) >= MAX_PER_ROUND:
            break
    batch = resumed or batch            # finish an interrupted round first; never top it up with new candidates
    if not batch:
        return {"status": "FAMILY_EXHAUSTED", "total_candidates": max_total, "orders_enabled": False}
    d_train = ledger.register_dataset(symbol=symbol, provider=provider, timeframe=tf, candles=train, source=source_label, now=now, calendar_version=calendar_version)
    d_hold = ledger.register_dataset(symbol=symbol, provider=provider, timeframe=tf, candles=hold, source=source_label, now=now, calendar_version=calendar_version)
    screened, rejected = [], {}
    for c, art in batch:
        store.save(art)
        if ledger.state(art.artifact_id) is None:
            from . import governance
            rec = governance.register_pine(ledger, art, c.source(), symbol=symbol, provider=provider, timeframe=tf, settings={"min_stop_price": floor},
                                           engine="discovery", now=now)
            ledger.open(art.artifact_id, root_id=rec["lineage_root"], now=now)
        parsed = parse(c.source())
        _, m = evaluate(parsed, train, tf, spread=spread)
        ledger.record_experiment(art.artifact_id, "discovery_train", "RECORDED", {"label": c.label, **jsonable(m)}, now=now, dataset_id=d_train)
        why = ("TOO_FEW_TRAIN_TRADES" if m["trades"] < MIN_TRADES else "TRAIN_NOT_PROFITABLE" if m["net"] <= 0
               else "TRAIN_PROFIT_FACTOR_LOW" if m["profit_factor"] < MIN_PROFIT_FACTOR else None)
        if why:
            ledger.reject(art.artifact_id, why, {"net": m["net"], "trades": m["trades"]}, now=now)
            rejected[why] = rejected.get(why, 0) + 1
        else:
            screened.append((m["net"], c, art, parsed, m))
    report = {"status": "NO_CANDIDATE", "candidates_tested": len(batch), "rejected_on_training": rejected, "screened": len(screened),
              "orders_enabled": False, "execution": "PROVISIONAL", "family": family_name, "scenario_unit": unit, "stop_floor": floor}
    if not screened:
        report["explanation"] = "No candidate was profitable on training data after the baseline cost with enough trades. Nothing promoted."
        return report
    screened.sort(key=lambda x: (-x[0], x[1].label))
    _, champ, art, parsed, m_train = screened[0]
    for _, c, a, _, _ in screened[1:]:
        ledger.reject(a.artifact_id, "NOT_SELECTED_IN_ROUND", {"champion": champ.label}, now=now)
    cid = art.artifact_id
    report.update(candidate=cid, change=champ.label, training=jsonable(m_train))
    t1, _ = evaluate(parsed, train, tf, spread=spread)
    t2, _ = evaluate(parse(champ.source()), train, tf, spread=spread)
    if t1 != t2:
        ledger.reject(cid, "NO_PARITY", {}, now=now)
        return {**report, "status": "REJECTED", "reason": "NO_PARITY"}
    ledger.advance(cid, "VALIDATED", {"parser_ok": True, "parity_ok": True}, now=now)
    ledger.advance(cid, "BACKTESTED", {"training_dataset": d_train, "net_r": m_train["net"], "trades": m_train["trades"]}, now=now)
    nb = nb_fn(champ)
    good = 0
    for n in nb:
        _, nm = evaluate(parse(n.source()), train, tf, spread=spread)
        good += nm["net"] > 0
        ledger.record_experiment(cid, "neighbour", "POSITIVE" if nm["net"] > 0 else "NEGATIVE", {"label": n.label, **jsonable(nm)}, now=now, dataset_id=d_train)
    report["neighbours_positive"] = f"{good}/{len(nb)}"
    if nb and good / len(nb) < NEIGHBOUR_MIN_SHARE:
        ledger.reject(cid, "NEIGHBOUR_FRAGILE", {"positive": good, "of": len(nb)}, now=now)
        return {**report, "status": "REJECTED", "reason": "NEIGHBOUR_FRAGILE"}
    try:
        ledger.consume_holdout(cid, training_dataset=d_train, holdout_dataset=d_hold, now=now)
    except ValueError as exc:
        return {**report, "status": "REFUSED", "reason": str(exc)}
    looks = _holdout_looks(ledger, symbol, provider) + 1
    alpha_adj = 1 - (1 - ALPHA) ** (1 / looks)
    h_trades, h_m = evaluate(parsed, hold, tf, spread=spread)
    scenarios = {}
    for pips in spec.STRESS_SPREAD_PIPS:
        scenarios[f"spread_{pips}_pips_hypothetical"] = jsonable(evaluate(parsed, hold, tf, spread=pips * unit)[1])
    for slip in spec.SLIPPAGE_PIPS_PER_SIDE:
        scenarios[f"adverse_slippage_{slip}_pips_per_side_hypothetical"] = jsonable(evaluate(parsed, hold, tf, spread=spread + 2 * slip * unit)[1])
    p = random_entry_pvalue(h_trades, hold, spread, h_m["net"], seed=_seed(cid), sims=sims)
    p_stop = (fam.stop_null if fam else random_entry_stop_pvalue)(champ, h_trades, hold, spread, h_m["net"], seed=_seed(cid), sims=sims)
    ledger.record_experiment(cid, "discovery_holdout", "RECORDED", {**jsonable(h_m), "random_entry_p": p, "random_entry_stop_aware_p": p_stop, "alpha_adjusted": alpha_adj, "holdout_looks": looks,
                              "holdout_first_ts": hold[0].ts, "holdout_last_ts": hold[-1].ts},
                             now=now, dataset_id=d_hold)
    ledger.record_experiment(cid, "stress", "RECORDED", scenarios, now=now, dataset_id=d_hold)
    report.update(holdout=jsonable(h_m), scenarios=scenarios, random_entry_p=p, random_entry_stop_aware_p=p_stop, alpha_adjusted=alpha_adj, holdout_looks=looks, null_limitations=list(limits))
    reasons = []
    if h_m["trades"] < MIN_TRADES // 2:
        reasons.append("TOO_FEW_HOLDOUT_TRADES")
    if h_m["net"] <= 0:
        reasons.append("HOLDOUT_NOT_POSITIVE")
    if scenarios["spread_2_pips_hypothetical"]["net"] <= 0:
        reasons.append("FAILS_TWO_PIP_SPREAD")
    if scenarios["adverse_slippage_0.5_pips_per_side_hypothetical"]["net"] <= 0:
        reasons.append("FAILS_ADVERSE_SLIPPAGE")
    if p is None or p > alpha_adj:
        reasons.append("NOT_BETTER_THAN_RANDOM_ENTRY")
    if p_stop is None or p_stop > alpha_adj:
        reasons.append("NOT_BETTER_THAN_STOP_AWARE_RANDOM_ENTRY")
    if reasons:
        ledger.reject(cid, ",".join(reasons), {"holdout_net": h_m["net"], "random_entry_p": p, "alpha_adjusted": alpha_adj}, now=now)
        return {**report, "status": "REJECTED", "reason": ", ".join(reasons)}
    ledger.advance(cid, "STRESS_TESTED", {"stress_net_r": scenarios["spread_2_pips_hypothetical"]["net"]}, now=now)
    text = champ.source()
    cs = None
    if not fam:             # the cTrader package generator is specific to the original Step Index templates
        from .ctrader_export import export_for_survivor
        cs = export_for_survivor(champ, {"status": "PASSED_RESEARCH_GATES"}, execution_verified=execution_verified)
    return {**report, "ctrader_export": cs, "status": "PASSED_RESEARCH_GATES", "classification": "EXPLORATORY",
            "next": "prospective paper testing only; execution assumptions are PROVISIONAL, so no alert and no demo eligibility until the owner's account-specific checks are VERIFIED",
            "exportable_source": export_source(text, parent="none (original Quorum discovery candidate)", change=champ.label,
                                               why=("Exploratory candidate from the owner-supplied SMC / S-R ideas; confirm on the broker feed before any use." if fam else "Exploratory candidate on a synthetic index. Step Index data may not exist on TradingView; compare against the cTrader/Deriv feed before any use."))}
