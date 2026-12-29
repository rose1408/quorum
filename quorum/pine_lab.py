"""Strategy Evolution Lab (Stage 4): logic-level research on uploaded Pine strategies. Research only.

Flow for one round (see research_round): baseline is preserved byte-for-byte as an immutable artifact; mutants are built
by editing the parsed program (never by running it); every mutant is scored on TRAINING data only; ONE champion candidate
is chosen, checked for parameter-neighbour fragility, then opens the holdout exactly once for its strategy lineage;
stress costs and market regimes are reported; weak or overfitted candidates are rejected and recorded. Nothing here places
orders or promotes a strategy; the best possible outcome is "eligible for human review of paper testing".
"""
from __future__ import annotations

import math

from .evolution import register_strategy
from .pine import (PineError, PineUnsupported, Interpreter, parse, strip_lines, to_pine, run_pine)

MAX_MUTANTS = 40
MIN_TRADES = 30
TRAIN_FRACTION = 0.6
EMBARGO_BARS = 50
MIN_PROFIT_FACTOR = 1.1
HOLDOUT_REL_MARGIN = 0.10  # challenger must beat the parent's holdout result by this fraction (or 0.01 absolute if the parent is not positive)
STRESS_SPREAD_MULT = 2.0
MAX_INPUT_EVALS = 60


# ------------------------------------------------------------------ metrics
def positions(trades, *, complete_only=True):
    """Collapse exit fragments into whole positions. A partial exit is NOT an independent entry: fragments sharing one entry are
    one position whose return is the sum of the weighted fragment returns. A position still partly open (fragment weights below 1)
    is left out. Plain one-fragment trades pass through unchanged."""
    groups, order = {}, []
    for n, t in enumerate(trades):
        key = (t["entry_ts"], t.get("side")) if "entry_ts" in t else ("anon", n)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(t)
    out = []
    for key in order:
        fr = groups[key]
        w = sum(f.get("weight", 1.0) for f in fr)
        if complete_only and w < 1 - 1e-9:
            continue
        if "entry_ts" not in fr[0]:
            out.append(dict(fr[0], fragments=1, weight=1.0))      # a bare {"ret": r} row is already a whole position
            continue
        last = max(fr, key=lambda f: f["exit_ts"])
        ww = sum(f.get("weight", 1.0) for f in fr) or 1.0
        out.append({**last, "exit_ts": last["exit_ts"], "exit_price": sum(f["exit_price"] * f.get("weight", 1.0) for f in fr) / ww,
                    "ret": sum(f["ret"] for f in fr), "pnl": sum(f["pnl"] for f in fr), "fragments": len(fr), "weight": w})
    if all("entry_ts" in p for p in out):
        out.sort(key=lambda p: (p["exit_ts"], p["entry_ts"]))
    return out


def metrics(trades):
    """Statistics over whole positions (see positions): trade counts, win rate, profit factor and drawdown never count a partial
    exit as a separate trade. `fragments` reports how many exit fills produced them."""
    pos = positions(trades)
    rets = [t["ret"] for t in pos]
    gain, loss = sum(r for r in rets if r > 0), -sum(r for r in rets if r < 0)
    eq = peak = dd = 0.0
    for r in rets:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {"trades": len(rets), "fragments": sum(t["fragments"] for t in pos) if pos and "fragments" in pos[0] else len(rets), "net": sum(rets),
            "win_rate": (sum(r > 0 for r in rets) / len(rets)) if rets else 0.0,
            "profit_factor": (gain / loss) if loss > 0 else (math.inf if gain > 0 else 0.0), "max_drawdown": dd,
            "avg": (sum(rets) / len(rets)) if rets else 0.0}


def jsonable(m):
    return {k: (None if isinstance(v, float) and math.isinf(v) else v) for k, v in m.items()}


def evaluate(parsed, candles, tf, *, spread=0.0, inputs=None, instrument=None):
    program, info = parsed
    res = Interpreter(program, info, candles, tf, inputs=inputs, spread=spread, instrument=instrument).run()
    return res.trades, metrics(res.trades)


# ------------------------------------------------------------------ regimes
def regime_report(trades, candles, tf, window=20):
    """Net result by trend/range (efficiency ratio of the 20 bars before entry) and by volatility tercile."""
    index = {c.ts: i for i, c in enumerate(candles)}
    ers, ranges = {}, {}
    for i in range(window, len(candles)):
        path = sum(abs(candles[k].close - candles[k - 1].close) for k in range(i - window + 1, i + 1))
        ers[i] = abs(candles[i].close - candles[i - window].close) / path if path else 0.0
        ranges[i] = sum(candles[k].high - candles[k].low for k in range(i - window + 1, i + 1)) / window / candles[i].close
    vals = sorted(ranges.values())
    if not vals:
        return {"available": False}
    lo, hi = vals[len(vals) // 3], vals[2 * len(vals) // 3]
    buckets = {}
    trades = positions(trades)
    for t in trades:
        i = index.get(t["entry_ts"])
        if i is None or i not in ers:
            continue
        for name in (("trend" if ers[i] >= 0.3 else "range"), ("vol_low" if ranges[i] <= lo else "vol_high" if ranges[i] >= hi else "vol_mid")):
            b = buckets.setdefault(name, {"trades": 0, "net": 0.0})
            b["trades"] += 1
            b["net"] += t["ret"]
    total = sum(t["ret"] for t in trades)
    shares = [buckets[k]["net"] for k in ("trend", "range") if k in buckets and buckets[k]["net"] > 0]
    concentrated = bool(total > 0 and shares and max(shares) > 0.8 * total)
    return {"available": True, "buckets": buckets, "profit_concentrated_in_one_regime": concentrated}


# ------------------------------------------------------------------ logic-level mutations
class Mutation:
    def __init__(self, name, params, explanation, program):
        self.name, self.params, self.explanation, self.program = name, params, explanation, program

    def label(self):
        return self.name + "(" + ",".join(f"{k}={v}" for k, v in sorted(self.params.items())) + ")"


def _snippet(text):
    prog, _ = parse('//@version=5\nstrategy("s")\n' + text)
    return prog[1:]


def _expr(text):
    return _snippet("x = " + text)[0][2]


def _entries(stmts, found=None, path=()):
    """All `if` statements (path-addressed) whose body places an entry, with the entry direction."""
    found = [] if found is None else found
    for n, st in enumerate(stmts):
        if st[0] == "if":
            for body_i in (2, 3):
                for sub in st[body_i]:
                    if sub[0] == "expr" and sub[1][0] == "call" and sub[1][1] == "strategy.entry":
                        args = sub[1][2]
                        side = "short" if len(args) > 1 and args[1] == ("name", "strategy.short") else "long"
                        found.append((path + (n,), side, args[0][1] if args and args[0][0] == "str" else None))
            _entries(st[2], found, path + (n, 2))
            _entries(st[3], found, path + (n, 3))
    return found


def _get(stmts, path):
    cur = stmts
    for p in path[:-1]:
        cur = cur[p] if isinstance(cur, list) else cur[p]
    return cur


def _rewrite(stmts, path, fn):
    """Return a copy of stmts with the `if` at path replaced by fn(if_stmt)."""
    stmts = list(stmts)
    n = path[0]
    if len(path) == 1:
        stmts[n] = fn(stmts[n])
    else:
        st = list(stmts[n])
        body_i = path[1]
        st[body_i] = _rewrite(st[body_i], path[2:], fn)
        stmts[n] = tuple(st)
    return stmts


def _and_condition(program, extra_for_side, hoists):
    """AND a side-specific extra condition into every entry `if`. Indicators are hoisted to run every bar."""
    entries = _entries(program)
    if not entries:
        return None
    out = list(program)
    for path, side, _ in entries:
        extra = extra_for_side(side)
        out = _rewrite(out, path, lambda st, e=extra: ("if", ("bin", "and", st[1], e), st[2], st[3], st[4]))
    return out[:1] + hoists + out[1:]  # keep strategy(...) first


def _check(program):
    if not program:
        return None
    try:
        text = to_pine(program)
        again, info = parse(text)
    except PineError:
        return None
    return again if strip_lines(again) == strip_lines(program) else None


def _entry_ids(program):
    return sorted({(i, s) for _, s, i in _entries(program) if i})


def _b_trend(program, n):
    n = int(n)
    return _and_condition(program, lambda s: _expr("close > qTrend" if s == "long" else "close < qTrend"), _snippet(f"qTrend = ta.sma(close, {n})\n"))


def _b_vol(program, n):
    n = int(n)
    return _and_condition(program, lambda s: _expr("qAtr > qAtrAvg"), _snippet(f"qAtr = ta.atr(14)\nqAtrAvg = ta.sma(qAtr, {n})\n"))


def _b_atr_stop(program, k):
    ids = _entry_ids(program)
    if not ids:
        return None
    stmts = [program[0]] + _snippet("qAtr = ta.atr(14)\n") + list(program[1:])
    for ident, side in ids:
        sign, cond = ("-", "> 0") if side == "long" else ("+", "< 0")
        stmts += _snippet(f'if strategy.position_size {cond}\n    strategy.exit("Qstop", "{ident}", stop = strategy.position_avg_price {sign} {k} * qAtr)\n')
    return stmts


def _b_target(program, rr):
    ids = _entry_ids(program)
    if not ids:
        return None
    stmts = [program[0]] + _snippet("qAtr = ta.atr(14)\n") + list(program[1:])
    for ident, side in ids:
        sg, cond = (("-", "+"), "> 0") if side == "long" else (("+", "-"), "< 0")
        stmts += _snippet(f'if strategy.position_size {cond}\n    strategy.exit("Qtp", "{ident}", stop = strategy.position_avg_price {sg[0]} 2 * qAtr, limit = strategy.position_avg_price {sg[1]} {rr} * 2 * qAtr)\n')
    return stmts


def _b_time(program, k):
    if not _entry_ids(program):
        return None
    return list(program) + _snippet(
        "var int qEntryBar = na\nif strategy.position_size != 0 and na(qEntryBar)\n    qEntryBar := bar_index\n"
        "if strategy.position_size == 0\n    qEntryBar := na\n"
        f'if strategy.position_size != 0 and bar_index - qEntryBar >= {int(k)}\n    strategy.close_all()\n')


def _b_session(program, window):
    a, b = window
    return _and_condition(program, lambda s: _expr(f'hour(time_close, "UTC") >= {a} and hour(time_close, "UTC") < {b}'), [])


def _b_regime(program, mode):
    op = ">" if mode == "trending" else "<"
    return _and_condition(program, lambda s: _expr(f"qEr {op} 0.3"),
                          _snippet("qEr = math.abs(close - close[20]) / (ta.sma(math.abs(ta.change(close)), 20) * 20)\n"))


# name -> (builder, parameter name, grid, explanation template, neighbour factors or None)
BUILDERS = {
    "trend_filter": (_b_trend, "length", (50, 100, 200), "Only take longs above (shorts below) the {v}-bar average, to stop trading against the prevailing direction.", (0.5, 2.0)),
    "volatility_filter": (_b_vol, "length", (50, 100), "Only enter when 14-bar volatility is above its {v}-bar average, avoiding quiet, low-movement conditions.", (0.5, 2.0)),
    "session_filter": (_b_session, "window", ((7, 16), (13, 21)), "Only enter inside the UTC hours {v}, when this market is most liquid.", None),
    "regime_filter": (_b_regime, "mode", ("trending", "ranging"), "Only enter while the market is {v} (20-bar efficiency ratio against 0.3).", None),
    "atr_stop": (_b_atr_stop, "multiple", (1.5, 2.5), "Protective stop {v} x ATR(14) from the entry price, so risk scales with volatility.", (0.8, 1.25)),
    "stop_and_target": (_b_target, "reward_to_risk", (2.0, 3.0), "Stop at 2 x ATR(14) with a profit target {v} times that distance, banking winners at a defined reward-to-risk.", (0.75, 1.5)),
    "time_stop": (_b_time, "bars", (24, 72), "Close any trade still open after {v} bars, capping how long capital is exposed.", (0.5, 2.0)),
}


def build_mutation(program, name, value):
    builder, key, _, why, _ = BUILDERS[name]
    fixed = _check(builder(program, value))
    if fixed is None or strip_lines(fixed) == strip_lines(program):
        return None
    return Mutation(name, {key: value}, why.format(v=value), fixed)


def generate_mutants(program):
    """Logic-level candidates. Each is re-parsed from its own printed text, so a mutant that is not valid Pine is dropped."""
    out = []
    for name, (_, _, grid, _, _) in BUILDERS.items():
        for value in grid:
            m = build_mutation(program, name, value)
            if m is not None:
                out.append(m)
    return out[:MAX_MUTANTS]


def neighbour_variants(program, mutation):
    spec = BUILDERS[mutation.name]
    if spec[4] is None:
        return []
    key = spec[1]
    base = mutation.params[key]
    out = []
    for f in spec[4]:
        v = int(round(base * f)) if isinstance(base, int) else round(base * f, 2)
        m = build_mutation(program, mutation.name, v)
        if m is not None:
            out.append(m)
    return out


# ------------------------------------------------------------------ bounded input search (training data only)
def optimize_inputs(parsed, candles, tf, *, spread=0.0, instrument=None, factors=(0.5, 0.75, 1.0, 1.25, 1.5), max_evals=MAX_INPUT_EVALS):
    """One-input-at-a-time search over declared numeric inputs, hard-capped. Returns (best_inputs, evaluations, log)."""
    program, info = parsed
    probe = Interpreter(program, info, candles[:50], tf, instrument=instrument)
    probe.run()
    defaults = {k: v for k, v in probe.input_names.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    best_in, (_, bm) = {}, evaluate(parsed, candles, tf, spread=spread, instrument=instrument)
    evals, log = 1, [{"inputs": {}, **jsonable(bm)}]
    for name, default in sorted(defaults.items()):
        for f in factors:
            if f == 1.0:
                continue
            value = type(default)(round(default * f)) if isinstance(default, int) else default * f
            if value == default or value <= 0:
                continue
            if evals >= max_evals:
                return best_in, evals, log
            trial = {**best_in, name: value}
            _, tm = evaluate(parsed, candles, tf, spread=spread, inputs=trial, instrument=instrument)
            evals += 1
            log.append({"inputs": trial, **jsonable(tm)})
            if tm["trades"] >= MIN_TRADES and tm["net"] > bm["net"]:
                best_in, bm = trial, tm
    return best_in, evals, log


# ------------------------------------------------------------------ one research round
def split(candles):
    cut = int(len(candles) * TRAIN_FRACTION)
    return candles[:cut], candles[cut + EMBARGO_BARS:]


def _score(m):
    return m["net"] if m["trades"] >= MIN_TRADES and m["profit_factor"] >= MIN_PROFIT_FACTOR else -math.inf


def _register_lineage(ledger, base, source, symbol, provider, tf, ident, now, new_root=None, engine="lab"):
    """Exact identity always; normalized identity when the script is within the supported subset. Never raises for an unsupported construct."""
    from . import governance
    rec = governance.register_pine(ledger, base, source, symbol=symbol, provider=provider, timeframe=tf, settings=ident, engine=engine, now=now, new_root=new_root)
    out = {"lineage_root": rec["lineage_root"], "relation": rec["relation"], "linked_to": rec["linked_to"], "fp_version": rec["fp_version"], "engine": rec["engine"]}
    if rec["relation"] == "SEMANTIC_MATCH" and rec["linked_to"] != base.artifact_id:
        out["note"] = "normalized structural match with an existing hypothesis; not proof of behavioural equivalence. Lineage, rejection history and holdout use are shared."
        ledger.record_experiment(base.artifact_id, "duplicate_hypothesis", "FLAGGED", {"linked_to": rec["linked_to"], "exact_source": rec["same_source_sha"]}, now=now)
    out["accounting"] = ledger.lineage_accounting(rec["lineage_root"])
    out["related_holdout_looks"] = governance.look_count(ledger.db, symbol, provider)
    return out


def _research_round(ledger, store, *, source, candles, tf, symbol, provider, now, spread, calendar_version=None, source_label="uploaded", instrument=None, engine="lab"):
    """Run one bounded, auditable research round. Returns a report dict; never raises for ordinary rejections."""
    try:
        parsed = parse(source)
    except PineError as exc:
        return {"status": "UNSUPPORTED", "reason": str(exc), "next": "simplify the script to the supported Pine subset"}
    ps = (instrument or {}).get("parity_status")
    if ps is not None and ps != "REVIEWED":
        # Enforced where a holdout is consumed, so no caller (cloud runner, lab CLI, local research) can open it for an owner-bound profile whose execution parity is not
        # reviewed. Nothing is registered, recorded or read.
        return {"status": "EXECUTION_PARITY_PENDING", "parity_status": str(ps)[:40], "holdout_read": False, "orders_enabled": False}
    train, hold = split(candles)
    if len(train) < 400 or len(hold) < 200:
        return {"status": "INSUFFICIENT_DATA", "bars": len(candles)}
    ident = {k: v for k, v in (instrument or {}).items() if k != "parity_status"}      # the review state is not part of the strategy's identity
    base = register_strategy(source=source, language="pine", symbol=symbol, provider=provider, timeframe=tf, settings=({"instrument": ident} if ident else {}))
    store.save(base)
    lineage = _register_lineage(ledger, base, source, symbol, provider, tf, ident, now, engine=engine)
    if ledger.state(base.artifact_id) is None:
        ledger.open(base.artifact_id, root_id=lineage["lineage_root"], now=now)
    d_train = ledger.register_dataset(symbol=symbol, provider=provider, timeframe=tf, candles=train, source=source_label, now=now, calendar_version=calendar_version)
    d_hold = ledger.register_dataset(symbol=symbol, provider=provider, timeframe=tf, candles=hold, source=source_label, now=now, calendar_version=calendar_version)
    base_trades, base_m = evaluate(parsed, train, tf, spread=spread, instrument=instrument)
    ledger.record_experiment(base.artifact_id, "baseline_training", "RECORDED", jsonable(base_m), now=now, dataset_id=d_train)
    scored = []
    for mut in generate_mutants(parsed[0]):
        _, m = evaluate((mut.program, parsed[1]), train, tf, spread=spread, instrument=instrument)
        s = _score(m)
        ledger.record_experiment(base.artifact_id, "mutation", "CANDIDATE" if s > base_m["net"] else "NOT_BETTER_THAN_PARENT",
                                 {"mutation": mut.label(), **jsonable(m)}, now=now, dataset_id=d_train)
        if s > -math.inf and m["net"] > base_m["net"]:
            scored.append((s, mut, m))
    report = {"status": "NO_CANDIDATE", "baseline": {"artifact": base.artifact_id, "training": jsonable(base_m)}, "lineage": lineage,
              "mutants_tested": len(generate_mutants(parsed[0])), "orders_enabled": False}
    if not scored:
        report["explanation"] = "No logic change beat the original on training data after costs with enough trades. Original kept; nothing promoted."
        return report
    scored.sort(key=lambda x: (-x[0], x[1].label()))
    _, mut, m_train = scored[0]
    text = to_pine(mut.program)
    child = register_strategy(source=text, language="pine", symbol=symbol, provider=provider, timeframe=tf,
                              settings={"mutation": mut.label(), **({"instrument": ident} if ident else {})}, parent_id=base.artifact_id)
    store.save(child)
    cid = child.artifact_id
    if ledger.state(cid) is not None:
        report.update({"candidate": cid, "change": mut.label()})
        report.update(status="ALREADY_RESEARCHED", state=ledger.state(cid),
                      reason="this exact candidate already went through the pipeline; its holdout is spent and its verdict stands")
        return report
    ledger.open(cid, root_id=ledger._root(base.artifact_id), now=now)
    child_lineage = _register_lineage(ledger, child, text, symbol, provider, tf, ident, now, new_root=ledger._root(base.artifact_id), engine=engine)
    if child_lineage["relation"] == "SEMANTIC_MATCH":
        report["candidate_lineage"] = child_lineage
    reparsed = parse(text)
    same, _ = evaluate(reparsed, train, tf, spread=spread, instrument=instrument)
    parity_ok = strip_lines(reparsed[0]) == strip_lines(mut.program) and same == evaluate((mut.program, parsed[1]), train, tf, spread=spread, instrument=instrument)[0]
    report.update({"candidate": cid, "change": mut.label(), "why": mut.explanation, "training": jsonable(m_train)})
    if parity_ok:
        ledger.advance(cid, "VALIDATED", {"parser_ok": True, "parity_ok": True}, now=now)
    else:
        ledger.reject(cid, "NO_PARITY", {"change": mut.label()}, now=now)
        report["status"] = "REJECTED"
        report["reason"] = "printed strategy does not reproduce the same trades as the edited program"
        return report
    ledger.advance(cid, "BACKTESTED", {"training_dataset": d_train, "net_r": m_train["net"], "trades": m_train["trades"]}, now=now)
    # parameter-neighbour fragility, still training data only
    variants = neighbour_variants(parsed[0], mut)
    if variants:
        good = 0
        for variant in variants:
            _, vm = evaluate((variant.program, parsed[1]), train, tf, spread=spread, instrument=instrument)
            ledger.record_experiment(cid, "neighbour", "POSITIVE" if vm["net"] > 0 else "NEGATIVE", {"mutation": variant.label(), **jsonable(vm)}, now=now, dataset_id=d_train)
            good += vm["net"] > 0
        report["neighbours_positive"] = f"{good}/{len(variants)}"
        if good < len(variants):
            ledger.reject(cid, "NEIGHBOUR_FRAGILE", {"positive": good, "of": len(variants)}, now=now)
            report.update(status="REJECTED", reason="result disappears when the parameter is nudged: likely overfitted")
            return report
    # the one look at the holdout for this strategy lineage
    try:
        ledger.consume_holdout(cid, training_dataset=d_train, holdout_dataset=d_hold, now=now)
    except ValueError as exc:
        report.update(status="REFUSED", reason=str(exc))
        return report
    h_trades, h_m = evaluate((mut.program, parsed[1]), hold, tf, spread=spread, instrument=instrument)
    bh_trades, bh_m = evaluate(parsed, hold, tf, spread=spread, instrument=instrument)
    s_trades, s_m = evaluate((mut.program, parsed[1]), hold, tf, spread=spread * STRESS_SPREAD_MULT, instrument=instrument)
    regimes = regime_report(h_trades, hold, tf)
    ledger.record_experiment(base.artifact_id, "baseline_holdout", "RECORDED", jsonable(bh_m), now=now, dataset_id=d_hold)
    ledger.record_experiment(cid, "holdout", "RECORDED", jsonable(h_m), now=now, dataset_id=d_hold)
    ledger.record_experiment(cid, "stress", "RECORDED", {"spread_multiple": STRESS_SPREAD_MULT, **jsonable(s_m)}, now=now, dataset_id=d_hold)
    report.update({"holdout": jsonable(h_m), "baseline_holdout": jsonable(bh_m), "stress": jsonable(s_m), "regimes": regimes})
    from . import governance
    import hashlib
    sig = governance.holdout_significance([t["ret"] for t in positions(h_trades)], family_looks=governance.look_count(ledger.db, symbol, provider),
                                          seed=int(hashlib.sha256(cid.encode()).hexdigest()[:8], 16))
    ledger.record_experiment(cid, "multiple_testing", "SIGNIFICANT" if sig["significant"] else "NOT_SIGNIFICANT", sig, now=now, dataset_id=d_hold)
    report["multiple_testing"] = sig
    reasons = []
    if h_m["trades"] < MIN_TRADES // 2:
        reasons.append("TOO_FEW_HOLDOUT_TRADES")
    if h_m["net"] <= 0:
        reasons.append("HOLDOUT_NOT_POSITIVE")
    if sig["validity_blockers"]:
        reasons.append("STATISTICAL_VALIDITY_NOT_ESTABLISHED")      # the specific blockers are in report["multiple_testing"]["validity_blockers"]
    elif not sig["significant"]:
        reasons.append("NOT_SIGNIFICANT_AFTER_MULTIPLE_TESTING")
    if h_m["net"] <= bh_m["net"] + (HOLDOUT_REL_MARGIN * bh_m["net"] if bh_m["net"] > 0 else 0.01):
        reasons.append("NOT_BETTER_THAN_PARENT")
    if s_m["net"] <= 0:
        reasons.append("FAILS_STRESS_COSTS")
    if regimes.get("profit_concentrated_in_one_regime"):
        reasons.append("REGIME_CONCENTRATED")
    if reasons:
        ledger.reject(cid, ",".join(reasons), {"holdout_net": h_m["net"], "parent_holdout_net": bh_m["net"], "stress_net": s_m["net"]}, now=now)
        report.update(status="REJECTED", reason=", ".join(reasons))
        return report
    ledger.advance(cid, "STRESS_TESTED", {"stress_net_r": s_m["net"]}, now=now)
    report.update(status="PASSED_RESEARCH_GATES", next="start persistent prospective paper testing; a human decides about demo",
                  exportable_source=export_source(text, parent=base.artifact_id, change=mut.label(), why=mut.explanation))
    return report


def export_source(text, *, parent, change, why):
    header = ("// Quorum research export. NOT investment advice and not a promise of profit.\n"
              f"// Parent strategy artifact: {parent}\n// Logic change: {change}\n// Why: {why}\n"
              "// Parity: this text re-parses to the identical program and reproduces the identical simulated trades.\n"
              "// Paste into TradingView yourself, compare its trade list with Quorum's, and only then consider demo testing.\n")
    first, _, rest = text.partition("\n")
    return first + "\n" + header + rest


def research_round(ledger, store, *, source, candles, tf, symbol, provider, now, spread, calendar_version=None, source_label="uploaded", instrument=None, engine="lab"):
    """Governed entry point. The round itself is unchanged; shared governance decides first whether this hypothesis, on this data, may be investigated again."""
    from . import governance
    kw = dict(source=source, candles=candles, tf=tf, symbol=symbol, provider=provider, now=now, spread=spread, calendar_version=calendar_version,
              source_label=source_label, instrument=instrument)
    claim = None
    _ps = (instrument or {}).get("parity_status")
    try:
        parse(source)
        fp = None
        try:
            from .identity import semantic_fingerprint
            fp = semantic_fingerprint(source, symbol, provider, tf, {k: v for k, v in (instrument or {}).items() if k != "parity_status"})
        except Exception:
            pass
        if fp and (_ps is None or _ps == "REVIEWED"):      # an unreviewed profile stops before anything is recorded, exactly as before
            train, _ = split(candles)
            ds = ledger.register_dataset(symbol=symbol, provider=provider, timeframe=tf, candles=train, source=source_label, now=now, calendar_version=calendar_version)
            claim = governance.claim_experiment(ledger.db, engine=engine, artifact_id="", lineage_root=fp, kind="research_round", dataset_id=ds,
                                                params={"spread": spread}, now=now)
            if not claim["granted"]:
                return {"status": "HYPOTHESIS_ALREADY_INVESTIGATED" if claim["reason"] == "ALREADY_COMPLETED" else "INVESTIGATION_IN_PROGRESS",
                        "orders_enabled": False,
                        "explanation": "shared governance: this hypothesis (or a structural match under another name) was already investigated on this exact training data"}
    except Exception:
        claim = None                      # parse errors and unsupported constructs are reported by the round itself; no claim is held
    try:
        report = _research_round(ledger, store, engine=engine, **kw)
    except BaseException:
        if claim is not None:
            governance.finish_experiment(ledger.db, claim, engine=engine, artifact_id="", now=now, aborted=True)
        raise
    if claim is not None:
        governance.finish_experiment(ledger.db, claim, engine=engine, artifact_id=report.get("candidate") or "", now=now)
    return report
