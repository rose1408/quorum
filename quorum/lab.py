"""Local command line for the Strategy Evolution Lab. Research only; nothing here trades.

  python -m quorum.lab submit  my_strategy.pine --db quorum.sqlite3 --symbol XAUUSD --provider P --timeframe 300
  python -m quorum.lab research my_strategy.pine --candles xau_m5.csv --db quorum.sqlite3 --spread 0.35
  python -m quorum.lab watch   <artifact-id> --candles xau_m5.csv --db quorum.sqlite3
  python -m quorum.lab report  --db quorum.sqlite3
Uploads are text. They are parsed into data and interpreted by quorum.pine; they are never executed or imported.
"""
from __future__ import annotations

import argparse
import contextlib
import re
import sqlite3
import sys
import time
from pathlib import Path

from .data import load_candles
from .evolution import register_strategy
from .evolution_store import EvolutionStore
from .pine import PineError, parse
from .pine_lab import research_round
from .pine_paper import PaperWatch
from .research_alerts import daily_report, from_round, from_watch
from .research_ledger import ResearchLedger

MAX_UPLOAD = 262144
ALLOWED = {".pine": "pine", ".mq5": "mql5", ".mqh": "mql5", ".json": "rules-json"}


class UploadRejected(ValueError):
    pass


def safe_name(name: str) -> str:
    """Only the final path component, restricted characters. Used for display; files are never written by name."""
    base = re.sub(r"[^A-Za-z0-9._-]", "_", Path(str(name).replace("\\", "/")).name)[:80]
    if not base or base.startswith("."):
        raise UploadRejected("unusable file name")
    return base


def read_upload(name: str, data: bytes):
    """Validate an uploaded strategy file. Returns (safe_name, language, text). Raises UploadRejected."""
    base = safe_name(name)
    ext = Path(base).suffix.lower()
    if ext not in ALLOWED:
        raise UploadRejected(f"unsupported file type {ext or '(none)'}; use .pine (interpreted) or .mq5/.mqh (stored only)")
    if not data or len(data) > MAX_UPLOAD:
        raise UploadRejected("empty or too large (limit 256 KB)")
    if b"\x00" in data:
        raise UploadRejected("binary content")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise UploadRejected("not valid UTF-8 text") from None
    return base, ALLOWED[ext], text.replace("\r\n", "\n")


def submit(store: EvolutionStore, name, data, *, symbol, provider, timeframe):
    base, language, text = read_upload(name, data)
    art = register_strategy(source=text, language=language, symbol=symbol, provider=provider, timeframe=timeframe, settings={"file": base})
    store.save(art)
    verdict = {"artifact": art.artifact_id, "file": base, "language": language}
    if language == "pine":
        try:
            parse(text)
            verdict["status"] = "READY_FOR_RESEARCH"
        except PineError as exc:
            verdict.update(status="UNSUPPORTED", reason=str(exc))
    else:
        verdict.update(status="STORED_ONLY", reason="this language is preserved but never interpreted or executed")
    return verdict


def main(argv=None):
    p = argparse.ArgumentParser(prog="quorum.lab", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("submit", "research", "watch", "report"):
        s = sub.add_parser(name)
        s.add_argument("target", nargs="?")
        s.add_argument("--db", default="quorum.sqlite3")
        s.add_argument("--symbol", default="XAUUSD")
        s.add_argument("--provider", default="LOCAL_CSV")
        s.add_argument("--timeframe", type=int, default=300)
        s.add_argument("--candles")
        s.add_argument("--spread", type=float, default=0.0)
        s.add_argument("--calendar-version")
        s.add_argument("--markets", default="XAUUSD", help="comma list of markets enabled for new baselines")
    a = p.parse_args(argv)
    with contextlib.closing(sqlite3.connect(a.db)) as db:
        now = int(time.time())
        store = EvolutionStore(db, baseline_markets=tuple(m for m in a.markets.split(",") if m))
        ledger = ResearchLedger(db)
        if a.cmd == "report":
            print(daily_report(db, now=now))
            db.commit()
            return 0
        if a.cmd == "submit":
            print(submit(store, a.target, Path(a.target).read_bytes(), symbol=a.symbol, provider=a.provider, timeframe=a.timeframe))
            db.commit()
            return 0
        candles = load_candles(a.candles)
        if a.cmd == "research":
            src = Path(a.target).read_text(encoding="utf-8")
            rep = research_round(ledger, store, source=src, candles=candles, tf=a.timeframe, symbol=a.symbol, provider=a.provider,
                                 now=now, spread=a.spread, calendar_version=a.calendar_version)
            from_round(db, rep, now=now)
            rep.pop("exportable_source", None) if rep.get("status") != "PASSED_RESEARCH_GATES" else None
            db.commit()
            print(rep)
            return 0
        watch = PaperWatch(db, ledger, store)
        result = watch.step(a.target, candles, now=now)
        from_watch(db, a.target, result, watch.status(a.target), now=now)
        db.commit()
        print(result, watch.status(a.target))
        return 0


if __name__ == "__main__":
    sys.exit(main())
