from __future__ import annotations

import argparse
import sys
from dataclasses import replace

from .agents import AccountState, RiskLimits
from .backtest import CostModel
from .config import DEMO_COSTS, QuorumConfig
from .data import (load_candles, load_markets, load_news, synthetic_market, synthetic_news_market,
                   synthetic_session_market)
from .profiles import PROFILES
from .report import render_report
from .scan import scan_markets


def _demo_target_markets():
    """Synthetic stand-ins shaped like the three target markets. Real candles replace these."""
    xau, news = synthetic_news_market(days=45, follow_through=0.5)
    markets = {
        "STEP-M5": synthetic_market("random", 9000, 11, tf_s=300, start_ts=1704063600),
        "XAU-M1": xau,
        "US30-M5": synthetic_session_market(years=2.0),
    }
    # the fake index closes at 22:00 UTC, so its profile expects that break (a real US30 feed breaks near 20:15 UTC)
    us30 = replace(PROFILES["us30"], expected_break_minutes=(360, 300))
    return markets, {"STEP-M5": PROFILES["step"], "XAU-M1": PROFILES["xau"], "US30-M5": us30}, news


def _day(text, end_of_day: bool, parser) -> int:
    import calendar
    import time as _time
    try:
        t = _time.strptime(text, "%Y-%m-%d")
    except ValueError:
        parser.error(f"cannot read the date {text!r}, use YYYY-MM-DD")
    return calendar.timegm(t) + (86399 if end_of_day else 0)


def _signals(args, parser) -> int:
    import json
    from .agents.families import FAMILIES, make_strategy
    from .agents.strategy_analyst import Context
    from .audit import render_log, trade_log
    from .clock import infer_timeframe
    if args.family not in FAMILIES:
        parser.error(f"unknown family {args.family!r}; choose from {', '.join(FAMILIES)}")
    try:
        params = json.loads(args.params)
    except ValueError:
        parser.error("--params must be JSON, for example '{\"adx_min\": 22}'")
    candles = load_candles(args.file, args.data_utc_offset)
    reason = make_strategy(args.family, params, Context()).compatible(infer_timeframe(candles))
    if reason:
        parser.error(f"{args.family} {reason}")
    rows = trade_log(candles, args.family, params, CostModel(args.spread, args.slippage),
                     _day(args.since, False, parser) if args.since else None,
                     _day(args.until, True, parser) if args.until else None, args.show_utc_offset)
    text = render_log(rows, as_csv=bool(args.csv))
    if args.csv:
        with open(args.csv, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        print(f"{len(rows)} trades written to {args.csv}")
    else:
        print(text, end="")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="quorum", description="Quorum: advisory multi-market research. No orders are placed.")
    sub = parser.add_subparsers(dest="cmd")
    demo = sub.add_parser("demo", help="scan synthetic stand-ins for Step Index, XAUUSD and US30")
    scan = sub.add_parser("scan", help="scan your own candle files (CSV with time, open, high, low, close)")
    scan.add_argument("files", nargs="+",
                      help="one CSV per market, optionally FILE=PROFILE where PROFILE is " + ", ".join(PROFILES))
    scan.add_argument("--news", help="news calendar CSV (time, event, impact), used by the xau profile")
    scan.add_argument("--data-utc-offset", type=float, default=0.0,
                      help="timezone of the times in your candle files in hours from UTC (2 means UTC+2, common for broker servers)")
    scan.add_argument("--news-currencies", default="",
                      help="keep only news for these currencies, comma separated (USD for gold and US30)")
    scan.add_argument("--news-utc-offset", type=float, default=0.0,
                      help="timezone of the times in the news calendar in hours from UTC")
    ng = sub.add_parser("newsgen", help="write a rough news calendar (NFP and FOMC) for backtests when you have no real one")
    ng.add_argument("--from", dest="start", default="2023-12-01")
    ng.add_argument("--to", dest="end", default="2026-12-31")
    ng.add_argument("--out", default="news_rough.csv")
    sig = sub.add_parser("signals", help="list every trade one strategy would take on a file, to compare with your TradingView chart")
    sig.add_argument("file")
    sig.add_argument("--family", required=True, help="strategy family, for example step_q or xau_fusion")
    sig.add_argument("--params", default="{}", help='settings as JSON, for example \'{"adx_min": 22}\'')
    sig.add_argument("--data-utc-offset", type=float, default=0.0, help="timezone of the times in the file, in hours from UTC")
    sig.add_argument("--show-utc-offset", type=float, default=8.0, help="timezone for the local time column (8 is Philippine time)")
    sig.add_argument("--since", help="first day new trades may start, YYYY-MM-DD (like the date filter in the Pine script)")
    sig.add_argument("--until", help="last day new trades may start, YYYY-MM-DD")
    sig.add_argument("--spread", type=float, default=0.0)
    sig.add_argument("--slippage", type=float, default=0.0)
    sig.add_argument("--csv", help="write the list to this CSV file instead of printing it")
    for p in (scan, demo):
        p.add_argument("--equity", type=float, default=1000.0)
        p.add_argument("--workers", type=int, default=3, help="markets analyzed at the same time")
        p.add_argument("--out", help="write the report to this file as Markdown")
    scan.add_argument("--spread", type=float, default=0.0, help="spread in price units; only for markets with no profile")
    scan.add_argument("--slippage", type=float, default=0.0, help="slippage per side; only for markets with no profile")
    scan.add_argument("--fee", type=float, default=0.0, help="fee per round trip; only for markets with no profile")
    scan.add_argument("--risk", type=float, default=0.01, help="share of equity risked per trade")
    args = parser.parse_args(argv)
    if args.cmd == "signals":
        return _signals(args, parser)
    if args.cmd == "newsgen":
        from datetime import date
        from .newsgen import generate, write_csv
        rows = generate(date.fromisoformat(args.start), date.fromisoformat(args.end))
        write_csv(args.out, rows)
        print(f"wrote {len(rows)} events to {args.out} (NFP and FOMC only; see quorum/newsgen.py for what is missing)")
        return 0

    profiles, news = {}, ()
    if args.cmd == "scan":
        paths = []
        chosen = {}
        for entry in args.files:
            path, _, prof = entry.rpartition("=") if "=" in entry else (entry, "", "")
            if prof and prof not in PROFILES:
                parser.error(f"unknown profile {prof!r}; choose from {', '.join(PROFILES)}")
            paths.append(path)
            chosen[path] = prof
        markets = load_markets(paths, args.data_utc_offset)
        for name, c in markets.items():
            if len(c) < 500:
                print(f"warning: {name} has only {len(c)} candles, too few for a trustworthy result", file=sys.stderr)
        for path, name in zip(paths, markets):
            if chosen[path]:
                profiles[name] = PROFILES[chosen[path]]
        if args.news:
            news = load_news(args.news, utc_offset_hours=args.news_utc_offset,
                         currencies=tuple(x for x in args.news_currencies.split(",") if x.strip()))
        config = QuorumConfig(costs=CostModel(args.spread, args.slippage, args.fee),
                              risk=RiskLimits(risk_per_trade=args.risk))
    else:
        markets, profiles, news = _demo_target_markets()
        config = QuorumConfig(costs=DEMO_COSTS)

    result = scan_markets(markets, AccountState(equity=args.equity), config, workers=args.workers,
                          profiles=profiles, news=news,
                          progress=lambda message: print(message, file=sys.stderr, flush=True))
    text = render_report(result, args.equity)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"report written to {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
