"""System tests for Quorum itself.

These check the team as a whole against known scenarios: does it contradict
itself, give different answers to the same input, let a veto slip through, or
report numbers that don't match a recalculation? Run with `python -m quorum.evals`.
When an LLM layer is added, these are the checks it must keep passing.
"""
from __future__ import annotations

import random
import re
import sys
from dataclasses import dataclass

from .config import DEMO_COSTS, QuorumConfig, build_coordinator
from .data import (synthetic_candles, synthetic_market, synthetic_markets, synthetic_news_market,
                   synthetic_session_market)
from .scan import SymbolAnalysis, scan_markets
from .agents import (AccountState, MarketFlow, MarketObserver, PaperMonitor, PaperTrade, PortfolioLimits,
                     PortfolioRiskManager, RiskLimits, RiskManager, StrategyAnalyst, Validator)
from .agents import (AllDayLong, Breakout, Context, DataQualityAgent, MeanReversion, NewsBreakout, NewsFade,
                     StepQ, StrategyLab, TrendFollow, WeeklyDip, XauFusion)
from .backtest import NO_COSTS, Prefix, simulate, walk
from .coordinator import Coordinator
from .types import Candle, Decision, Proposal, Side, Verdict, Vote


@dataclass(frozen=True)
class EvalResult:
    name: str
    passed: bool
    detail: str


def _permissive() -> Coordinator:
    """A team whose Validator waves things through, so approvals actually happen."""
    return Coordinator(MarketObserver(), StrategyAnalyst(),
                       Validator(min_trades=0, min_expectancy_r=-99, min_positive_windows=0.0, min_robust=0.0),
                       RiskManager(), costs=DEMO_COSTS)


def eval_deterministic() -> EvalResult:
    candles = synthetic_candles()
    a = build_coordinator().decide("E", candles, AccountState(equity=1000.0))
    b = build_coordinator().decide("E", candles, AccountState(equity=1000.0))
    return EvalResult("same input gives the same decision", a == b, "identical" if a == b else "decisions differ")


def eval_bad_data_blocks() -> EvalResult:
    candles = synthetic_candles(200)
    c = candles[100]
    candles[100] = Candle(c.ts, c.open, c.low - 1, c.high, c.close)  # high below low
    d = build_coordinator().decide("E", candles, AccountState(equity=1000.0))
    ok = not d.approved and d.reason.startswith("data check failed") and d.size == 0.0
    return EvalResult("bad data blocks any trade", ok, d.reason)


def eval_kill_switch_blocks() -> EvalResult:
    bad = []
    for seed in range(6):
        d = _permissive().decide("E", synthetic_candles(seed=seed), AccountState(equity=1000.0, kill_switch=True))
        if d.approved or d.size != 0.0:
            bad.append(seed)
    return EvalResult("kill switch always blocks", not bad, "held for 6 datasets" if not bad else f"leaked on seeds {bad}")


def eval_veto_dominance() -> EvalResult:
    bad, approved = [], 0
    for seed in range(6):
        for coord in (build_coordinator(), _permissive()):
            d = coord.decide("E", synthetic_candles(seed=seed), AccountState(equity=1000.0))
            all_yes = all(v.vote == Vote.APPROVE for v in d.verdicts)
            if d.approved != (bool(d.verdicts) and all_yes) or (not d.approved and d.size != 0.0):
                bad.append(seed)
            approved += d.approved
    return EvalResult("approval needs every vote, vetoed means size 0", not bad,
                      f"checked 12 decisions ({approved} approved)" if not bad else f"inconsistent on seeds {bad}")


def eval_size_within_risk() -> EvalResult:
    limits, checked, bad = RiskLimits(), 0, []
    for seed in range(8):
        acct = AccountState(equity=1000.0 + 250 * seed)
        d = _permissive().decide("E", synthetic_candles(seed=seed), acct)
        if d.approved:
            checked += 1
            risk = abs(d.proposal.entry - d.proposal.stop)
            if d.size * risk > acct.equity * limits.risk_per_trade * (1 + 1e-9):
                bad.append(seed)
    ok = checked > 0 and not bad
    return EvalResult("position size never exceeds the risk limit", ok,
                      f"checked {checked} approved trades" if checked else "no approvals to check")


def eval_costs_reduce_results() -> EvalResult:
    candles = synthetic_candles()
    obs, analyst = MarketObserver(), StrategyAnalyst()
    signal = lambda h: analyst.propose(obs.observe("E", h, check_data=False))
    free = simulate(candles, signal, 240, None, NO_COSTS)
    costly = simulate(candles, signal, 240, None, DEMO_COSTS)
    ok = len(free) == len(costly) and len(free) > 0 and sum(costly) < sum(free)
    return EvalResult("trading costs reduce results", ok, f"{sum(free):.2f}R free vs {sum(costly):.2f}R with costs")


def eval_reported_numbers_match() -> EvalResult:
    candles = synthetic_candles()
    obs, analyst = MarketObserver(), StrategyAnalyst()
    signal = lambda h: analyst.propose(obs.observe("E", h, check_data=False))
    validator = Validator(min_trades=0, min_expectancy_r=-99, min_positive_windows=0.0, min_robust=0.0)
    proposal = analyst.propose(obs.observe("E", candles, check_data=False))
    verdict = validator.review(proposal, candles, signal, costs=DEMO_COSTS)
    start = max(validator.warmup, int(len(candles) * (1 - validator.holdout)))
    expected = len(simulate(candles, signal, start, None, DEMO_COSTS))
    said = re.search(r"(\d+) trades", verdict.reason)
    ok = bool(said) and int(said.group(1)) == expected and verdict.metrics["trades"] == expected
    return EvalResult("reported numbers match a recalculation", ok, f"said {said.group(1) if said else '?'}, recomputed {expected}")


def eval_monitor_halts() -> EvalResult:
    m = PaperMonitor(expected_r=0.5, tolerance_r=0.3, min_trades=3)
    for _ in range(3):
        m.record(PaperTrade("E", Side.LONG, 100.0, 100.0, 99.0, 99.0, 1.0))
    d = Coordinator(MarketObserver(), StrategyAnalyst(), Validator(), RiskManager(), monitor=m).decide(
        "E", synthetic_candles(), AccountState(equity=1000.0))
    return EvalResult("a drifting edge halts trading", not d.approved and "halted" in d.reason, d.reason)


def fake_analysis(symbol: str, side: Side, size: float, expectancy: float,
                  entry: float = 100.0, stop_gap: float = 1.0) -> SymbolAnalysis:
    """An approved idea with made-up numbers, for testing the portfolio layer."""
    stop = entry - stop_gap if side == Side.LONG else entry + stop_gap
    target = entry + 2 * stop_gap if side == Side.LONG else entry - 2 * stop_gap
    d = Decision(Proposal(symbol, side, entry, stop, target, "test"), True,
                 (Verdict("validator", Vote.APPROVE, "ok", None, {"expectancy_r": expectancy}),
                  Verdict("risk_manager", Vote.APPROVE, "ok", size)), size, "quorum reached")
    return SymbolAnalysis(symbol, None, None, None, None, d, ())


def eval_portfolio_caps() -> EvalResult:
    rng, bad = random.Random(5), []
    for trial in range(200):
        n = rng.randint(2, 5)
        names = [f"M{i}" for i in range(n)]
        analyses = [fake_analysis(s, rng.choice([Side.LONG, Side.SHORT]), rng.uniform(1, 25), rng.uniform(0, 1))
                    for s in names]
        corr = {(a, b): rng.uniform(-1, 1) for i, a in enumerate(names) for b in names[i + 1:]}
        limits = PortfolioLimits(max_total_risk=rng.choice([0.01, 0.02, 0.03]), max_positions=rng.randint(1, 3))
        account = AccountState(equity=1000.0, open_positions=rng.randint(0, 1))
        plan = PortfolioRiskManager(limits).allocate(analyses, MarketFlow({}, corr, (), ()), account)
        chosen = {al.symbol: al for al in plan.allocations}
        links = MarketFlow({}, corr, (), ())
        pairs_ok = all(
            (1 if chosen[a].side == chosen[b].side else -1) * links.corr(a, b) < limits.max_correlation
            for a in chosen for b in chosen if a < b)
        if (plan.total_risk > limits.max_total_risk + 1e-9
                or len(chosen) > limits.max_positions - account.open_positions or not pairs_ok):
            bad.append(trial)
    return EvalResult("portfolio never breaks its risk, position, or correlation limits", not bad,
                      "held for 200 random scenarios" if not bad else f"broken in trials {bad[:5]}")


def eval_parallel_matches_sequential() -> EvalResult:
    markets = synthetic_markets(n=800)
    one = scan_markets(markets, AccountState(equity=1000.0), QuorumConfig(), workers=1)
    many = scan_markets(markets, AccountState(equity=1000.0), QuorumConfig(), workers=3)
    return EvalResult("analyzing markets in parallel gives the same answer as one at a time", one == many,
                      "identical" if one == many else "results differ")


def eval_gap_through_stop_costs_more_than_one_r() -> EvalResult:
    p = Proposal("E", Side.LONG, 100.0, 99.0, None, "test")
    gap = [Candle(0, 100, 100, 100, 100), Candle(60, 95, 96, 94, 95)]
    r, _ = walk(p, gap, 1)
    short = Proposal("E", Side.SHORT, 100.0, 101.0, None, "test")
    rs, _ = walk(short, [Candle(0, 100, 100, 100, 100), Candle(60, 105, 106, 104, 105)], 1)
    ok = abs(r + 5.0) < 1e-9 and abs(rs + 5.0) < 1e-9
    return EvalResult("a gap through the stop is booked at the gap price, not at the stop", ok, f"long {r:+.1f}R, short {rs:+.1f}R")


def eval_riding_the_market_is_not_skill() -> EvalResult:
    candles = [Candle(60 * i, 100 + 0.01 * i, 100.01 + 0.01 * i, 99.99 + 0.01 * i, 100.01 + 0.01 * i) for i in range(600)]
    always_long = lambda h: Proposal("E", Side.LONG, h[-1].close, h[-1].close - 1.0, None, "always long",
                                     h[-1].ts + 60 + 10 * 60, h[-1].ts + 60)
    v = Validator(min_trades=5, min_expectancy_r=0.0, min_positive_windows=0.0, min_robust=0.0).review(
        None, candles, always_long)
    ok = v.vote == Vote.REJECT and "market drift" in v.reason
    return EvalResult("being long in a rising market is not mistaken for an edge", ok, v.reason)


def eval_normal_closures_do_not_block_session_markets() -> EvalResult:
    candles = synthetic_session_market(years=0.15, seed=4)
    session = DataQualityAgent(session_market=True).check(candles)
    strict = DataQualityAgent().check(candles)
    ok = session.ok and not strict.ok
    return EvalResult("nightly and weekend closures block a 24/7 check but not a session market", ok,
                      f"session market ok={session.ok}, 24/7 check ok={strict.ok}")


def _garbage_future(series: list, k: int, seed: int) -> list:
    """The same candles up to index k, then made-up prices with the same timestamps."""
    rng, x, out = random.Random(seed), rng_start(seed), list(series[:k])
    for c in series[k:]:
        o = x
        x = max(1e-3, x * (1 + rng.gauss(0, 0.05)))
        out.append(Candle(c.ts, o, max(o, x) * 1.01, min(o, x) * 0.99, x))
    return out


def rng_start(seed: int) -> float:
    return 10.0 + (seed * 7919) % 50_000


def eval_no_future_leak() -> EvalResult:
    """Every strategy must give the same answer at a moment whether or not the future is known.

    This catches a strategy whose answer depends on candles it is handed beyond the current one. It cannot
    catch one that secretly keeps its own full copy of the data, so a strategy must compute only from the
    history it is given. The two ported strategies keep their indicators in a shared cache that is built
    candle by candle, so this also proves the cache never reads past the candle it is asked about.
    """
    jobs = []
    trend = synthetic_market("trending", 700, 4)
    for make in (TrendFollow, Breakout, lambda: MeanReversion(entry_stretch=1.5)):
        jobs.append(("generic", make, trend, Context(), 500))
    session = synthetic_session_market(years=0.15, seed=6)
    for make in (WeeklyDip, AllDayLong, lambda: WeeklyDip(ma_days=5)):
        jobs.append(("clock", make, session, Context(), int(len(session) * 0.75)))
    news_candles, events = synthetic_news_market(days=8, follow_through=0.5, seed=4)
    for make in (NewsBreakout, NewsFade):
        jobs.append(("news", make, news_candles, Context(news=events), int(len(news_candles) * 0.75)))
    for tf, make in ((300, StepQ), (300, lambda: StepQ(adx_min=10.0, press_min=8.0)),
                     (900, XauFusion), (900, lambda: XauFusion(min_adx=10.0, news_atr_ratio=1.4))):
        ported = synthetic_market("trending", 4500, 4, tf_s=tf, start_ts=1_700_000_000)
        jobs.append(("generic", make, ported, Context(), 4000))
    compared, bad = 0, []
    for kind, make, series, ctx, k in jobs:
        future = _garbage_future(series, k, seed=k)
        real, fake = make().bind(ctx), make().bind(ctx)
        o1, o2 = MarketObserver(), MarketObserver()
        step = 1 if kind == "generic" else 3
        for i in range(60, k - 1, step):
            a = real.signal("E", Prefix(series, i + 1), o1)
            b = fake.signal("E", Prefix(future, i + 1), o2)
            compared += a is not None
            if a != b:
                bad.append(f"{type(real).__name__} at candle {i}")
                break
    return EvalResult("no strategy changes its mind when the future is replaced", not bad and compared > 0,
                      f"compared {compared} live signals across {len(jobs)} strategies" if not bad else "; ".join(bad))


def _same_features(a: list, b: list) -> bool:
    return len(a) == len(b) and all(x == y or (x != x and y != y) for x, y in zip(a, b))


def eval_cached_indicators_never_use_the_future() -> EvalResult:
    """Every cached indicator value must be the same whether the data stops there or runs on.

    The two ported strategies keep their indicators in a cache that is built once. If any value in it used a
    later candle (a half-finished higher-timeframe bar, a pivot confirmed too early, a normalization over the
    whole series), cutting the data short at an awkward point would change it. Compares eight cut points
    against the full run, for every feature the strategies read.
    """
    from .agents.ported import FusionBundle, StepBundle
    cuts = (211, 733, 1001, 1537, 2222, 3001, 3499, 3750)
    checked, bad = 0, []
    for kind, tf in ((StepBundle, 300), (FusionBundle, 900)):
        series = synthetic_market("trending", 4000, 9, tf_s=tf, start_ts=1_700_000_000)
        full = kind()
        full.extend(series, len(series))
        for cut in cuts:
            part = kind()
            part.extend(series, cut)
            for name, values in vars(part).items():
                if isinstance(values, list) and name not in ("candles", "highs", "lows"):
                    checked += 1
                    if not _same_features(values, getattr(full, name)[:cut]):
                        bad.append(f"{kind.__name__}.{name} at a cut of {cut}")
    return EvalResult("cached indicators are the same whether or not the future exists", not bad and checked > 0,
                      f"compared {checked} feature series at {len(cuts)} cut points" if not bad else "; ".join(bad[:4]))


def eval_scale_out_accounting() -> EvalResult:
    """A partial exit plus a trailing runner must add up exactly as worked out by hand."""
    def bar(i, o, h, l, c):
        return Candle(i * 300, o, h, l, c)

    flat = bar(0, 100, 100, 100, 100)
    both_stopped = walk(Proposal("E", Side.LONG, 100, 99, None, "t", tp1=101, tp1_share=0.5, trail=1.0),
                        [flat, bar(1, 100, 100.5, 98.5, 99)], 1)
    gapped = walk(Proposal("E", Side.LONG, 100, 99, None, "t", tp1=101, tp1_share=0.5, trail=1.0),
                  [flat, bar(1, 98, 98.5, 97, 98)], 1)
    trailed = walk(Proposal("E", Side.LONG, 100, 99, None, "t", tp1=101, tp1_share=0.25, trail=0.5,
                            trail_after_tp1=True, trail_on_close=True, breakeven_after_tp1=True),
                   [flat, bar(1, 100, 101.2, 100, 101.0), bar(2, 101, 102, 100.9, 102),
                    bar(3, 102, 103, 101.4, 102.9), bar(4, 102.9, 103, 101.0, 101.2)], 1)
    short = walk(Proposal("E", Side.SHORT, 100, 101, None, "t", tp1=99, tp1_share=0.5, trail=0.5,
                          trail_after_tp1=True, trail_on_close=False, breakeven_after_tp1=True),
                 [flat, bar(1, 100, 100.2, 98.9, 99.0), bar(2, 99, 99.2, 98.0, 98.1), bar(3, 98.1, 98.9, 97.9, 98.8)], 1)
    ok = (both_stopped == (-1.0, 1) and gapped == (-2.0, 1) and trailed is not None
          and abs(trailed[0] - 1.375) < 1e-9 and trailed[1] == 3
          and short is not None and abs(short[0] - 1.25) < 1e-9)
    return EvalResult("partial exits and trailing runners add up exactly as worked out by hand", ok,
                      f"both stopped {both_stopped}, gap {gapped}, trailed {trailed}, short {short}")


def eval_search_never_sees_the_holdout() -> EvalResult:
    """Wrecking the recent 40% of the data must not change anything the strategy search decides."""
    candles = synthetic_market("mean_reverting", 1500, 5)
    cut = int(len(candles) * 0.6)
    wrecked = _garbage_future(candles, cut, seed=9)
    a = StrategyLab().build("E", candles, MarketObserver(), DEMO_COSTS)
    b = StrategyLab().build("E", wrecked, MarketObserver(), DEMO_COSTS)
    team = build_coordinator(QuorumConfig(costs=DEMO_COSTS), TrendFollow(), with_state=False)
    sensitive = team.exam("E", candles) != team.exam("E", wrecked)   # the holdout exam does notice the change
    return EvalResult("the strategy search never sees the holdout, the exam always does", a == b and sensitive,
                      f"search identical={a == b}, exam changed={sensitive}")


ALL_EVALS = [eval_deterministic, eval_bad_data_blocks, eval_kill_switch_blocks, eval_veto_dominance,
             eval_size_within_risk, eval_costs_reduce_results, eval_reported_numbers_match, eval_monitor_halts,
             eval_portfolio_caps, eval_parallel_matches_sequential, eval_gap_through_stop_costs_more_than_one_r,
             eval_riding_the_market_is_not_skill, eval_normal_closures_do_not_block_session_markets,
             eval_no_future_leak, eval_cached_indicators_never_use_the_future, eval_scale_out_accounting, eval_search_never_sees_the_holdout]


def run_evals() -> list:
    return [fn() for fn in ALL_EVALS]


def main() -> int:
    results = run_evals()
    for r in results:
        print(f"[{'PASS' if r.passed else 'FAIL'}] {r.name}: {r.detail}")
    failed = sum(1 for r in results if not r.passed)
    print(f"{len(results) - failed}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
