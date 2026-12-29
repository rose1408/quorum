"""Daily research report (private email, DAILY_RESEARCH_REPORT outbox kind).

Built only from facts already stored in D1. Every query is bounded and individually guarded: a missing table or a failed
query shows as "unavailable" in the report, never as a healthy-looking zero. The report is sent every day, including days
with no research and no qualified strategy, and it states that plainly. It is not a trading instruction and never contains
secrets, addresses, source code or strategy settings.

Schedule: 08:00 Philippine time (UTC+8) is 00:00 UTC, so the report for PHT date D is enqueued by the first ALERT_CHECK on
or after 00:00 UTC of D. The dedupe key is the date, so a restart, a second runner or a retry can never create a second one.
"""
from __future__ import annotations
import datetime, json, re

from . import lab_outbox, market_calendar

KIND = "DAILY_RESEARCH_REPORT"
PHT = datetime.timezone(datetime.timedelta(hours=8))
MIN_BARS = 1000
STALE_HEARTBEAT = 900            # same rule as the dashboard
OLD_RECORD_SECONDS = 48 * 3600  # a worker record silent for longer is history, not a current outage
STALE_CANDLE = 3 * 3600          # a 5-minute collector older than this is reported as stale


def report_day(now):
    """The PHT calendar date this report belongs to (the report is due at 08:00 PHT = 00:00 UTC of that date)."""
    return datetime.datetime.fromtimestamp(now, datetime.timezone.utc).strftime("%Y-%m-%d")


def _q(b, sql, args=()):
    try:
        return b.query(sql, list(args))
    except Exception:
        return None          # unavailable; never treated as zero


def _ts(t):
    return "n/a" if not t else datetime.datetime.fromtimestamp(int(t), datetime.timezone.utc).strftime("%Y-%m-%d %H:%MZ")


REGIME_TOTAL = 30      # size of the step-regime-v1 candidate pool


def _collector_status(rows):
    """The collector's own status string; "UNAVAILABLE" when it could not be read (never treated as healthy); "NONE" when no record exists."""
    if rows is None:
        return "UNAVAILABLE"
    return (rows[0].get("status") if rows else None) or "NONE"


def valid_aggregation_evidence(ev, source_tf, target_tf):
    """True only for explicit, well-formed evidence: the exact method string for THIS source and target timeframe (the one quorum.aggregate writes),
    an explicit integer zero for interpolated bars (absent, None, False, strings and floats do not count), and a target that is a whole multiple of the source."""
    if not isinstance(ev, dict) or not isinstance(source_tf, int) or not isinstance(target_tf, int):
        return False
    if isinstance(target_tf, bool) or target_tf <= source_tf or target_tf % source_tf:
        return False
    if ev.get("method") != f"M{source_tf // 60}_TO_M{target_tf // 60}_ALL_CONSTITUENTS_REQUIRED":
        return False
    interp = ev.get("interpolated")
    return type(interp) is int and interp == 0


def collector_failed(status):
    """A collector status that reports a genuine failure (provider error, HTTP error, failure). A stale or unverified status is judged by the staleness
    rules, a revision conflict is a data-source blocker, and "NONE"/"UNAVAILABLE" are about configuration or reading, not failure."""
    t = str(status or "").upper()
    return any(w in t for w in ("FAIL", "ERROR", "HTTP"))


def _kinds(rep):
    """Counts of UNRESOLVED defects by classification, from the quality report; falls back to the report's class counts."""
    if not rep:
        return {}
    ks = {}
    for d in rep.get("unresolved_defects") or []:
        ks[d.get("kind") or "UNKNOWN"] = ks.get(d.get("kind") or "UNKNOWN", 0) + 1
    return ks or {k: v for k, v in (rep.get("classes") or {}).items() if k not in RESOLVED_KINDS}


RESOLVED_KINDS = ("DAILY_BREAK", "WEEKEND", "HOLIDAY")


def _step_regime(rows, tested=None):
    """Newest status of the Step Index regime family from its own daily jobs, plus candidate progress.
    tested is the number of UNIQUE candidates with a training record in the research ledger (never a sum of job counts, which repeated or
    interrupted jobs could overstate). None means the ledger count was unavailable and progress is not stated. No job yet: None."""
    if not rows:
        return None
    latest = None
    for r in rows:
        try:
            latest = json.loads(r["result_json"]) or {}
        except Exception:
            continue
        break
    if latest is None:
        return None
    return {"status": latest.get("status") or "UNKNOWN", "tested": tested, "fresh": latest.get("fresh_bars"), "reason": latest.get("reason")}


def _strategy_status(b, need):
    """One entry per uploaded strategy: where it runs, whether its execution details (tick size, order-quantity step) are RECORDED for its bound account
    profile (read from the same records the runner reads, never inferred), and its LATEST research result (newest first, one per strategy)."""
    from .lab_runner import instrument_for
    rows = need("strategy_list", _q(b, "SELECT artifact_id,symbol,provider,timeframe_seconds,filename FROM lab_strategies ORDER BY uploaded_at LIMIT 20"))
    res = need("latest_rounds", _q(b, "SELECT params_json,result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND' AND status='DONE' ORDER BY updated_at DESC LIMIT 40"))
    latest = {}
    for r in res or []:
        try:
            aid = (json.loads(r["params_json"]) or {}).get("artifact_id")
            if aid and aid not in latest:
                latest[aid] = (json.loads(r["result_json"]) or {}).get("status") or "UNKNOWN"
        except Exception:
            continue
    out = []
    for r in rows or []:
        inst = instrument_for(b, r["symbol"], r["provider"], r["artifact_id"])
        out.append({"artifact_id": r["artifact_id"], "symbol": r["symbol"], "provider": r["provider"], "tf": r["timeframe_seconds"], "name": str(r["filename"])[:60],
                    "tick_size": bool(inst) and not inst.get("invalid"), "qty_step": bool(inst and inst.get("qty_step")) and not inst.get("invalid"), "latest": latest.get(r["artifact_id"])})
    return out


def gather(b, now, targets=None):
    if targets is None:
        from .lab_runner import TARGETS as targets
    since = now - 86400
    f = {"as_of": int(now), "streams": [], "unavailable": []}

    def need(name, rows):
        if rows is None:
            f["unavailable"].append(name)
        return rows

    for sym, prov, tf in targets:
        key = f"{sym}:{prov}:{tf}"
        last = need(f"candles:{sym}", _q(b, "SELECT MAX(epoch) AS m FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?", (sym, prov, tf)))
        qr = need(f"quality:{sym}", _q(b, "SELECT report_json FROM lab_quality_reports WHERE dataset_key=? ORDER BY bucket DESC LIMIT 1", (key,)))
        f.setdefault("stream_errors", {})[key] = last is None or qr is None      # True: a query for THIS chart failed. An empty answer is not a failure.
        rep = json.loads(qr[0]["report_json"]) if qr else None
        f["streams"].append({"symbol": sym, "provider": prov, "tf": tf, "last_candle": (last[0]["m"] if last else None),
                             "bars": rep and rep.get("bars"), "qualified": rep and rep.get("qualified_bars"), "verdict": rep and rep.get("verdict"),
                             "reason": rep and rep.get("reason"), "gaps": rep and rep.get("gap_total"), "unresolved": rep and rep.get("unresolved_total"),
                             "classes": (rep or {}).get("classes") or {},
                             "kinds": _kinds(rep), "agg_evidence": (rep or {}).get("derived_from"), "collector": _collector_status(_q(b, "SELECT status FROM quorum_collectors WHERE symbol=? AND provider=? AND timeframe_seconds=?", (sym, prov, tf)))})
    by_key = {(x["symbol"], x["provider"], x["tf"]): x for x in f["streams"]}
    for x in f["streams"]:
        # "Derived" is claimed only from verified aggregation evidence: the stored quality report of this very chart says it was assessed on bars
        # aggregated from the 5-minute chart (method recorded, nothing interpolated), and the chart has no collector row and no stored bars of its own.
        # Having a 5-minute collector is NOT evidence that a longer chart is configured or available. Staleness of a derived chart is judged from the
        # 5-minute chart it is built from, so a stalled base is never hidden.
        ev = x.get("agg_evidence") if isinstance(x.get("agg_evidence"), dict) else None
        ok = bool(valid_aggregation_evidence(ev, 300, x["tf"]) and x["collector"] == "NONE" and x["last_candle"] is None and x["tf"] > 300)
        base = by_key.get((x["symbol"], x["provider"], 300))
        x["derived_from"] = 300 if ok else None
        x["stale_ref"] = base["last_candle"] if ok and base is not None else None
    agg = need("aggregation", _q(b, "SELECT dataset_key,report_json FROM lab_quality_reports WHERE dataset_key LIKE '%:M5_AGG_CHECK' ORDER BY created_at DESC LIMIT 6"))
    f["aggregation"] = []
    for r in agg or []:
        try:
            j = json.loads(r["report_json"])
            f["aggregation"].append({"key": r["dataset_key"].replace(":M5_AGG_CHECK", ""), "compared": j.get("compared"), "identical": j.get("identical"), "mismatched": j.get("mismatched"), "incomplete": j.get("incomplete_buckets")})
        except Exception:
            pass
    ev = need("instrument_evidence", _q(b, "SELECT status,COUNT(*) AS n FROM lab_instrument_evidence WHERE symbol='STEP_INDEX' GROUP BY status"))
    f["step_index_evidence"] = {r["status"]: r["n"] for r in (ev or [])}
    disc = need("discovery", _q(b, "SELECT COUNT(*) AS n FROM rl_experiments WHERE kind='discovery_train'"))
    looks = need("discovery_looks", _q(b, "SELECT COUNT(*) AS n FROM rl_experiments WHERE kind='discovery_holdout'"))
    f["discovery"] = {"candidates_tested": disc[0]["n"] if disc else None, "holdout_looks": looks[0]["n"] if looks else None}
    sr = need("step_regime", _q(b, "SELECT result_json FROM lab_jobs WHERE idem_key LIKE 'sr:%' AND status='DONE' ORDER BY updated_at DESC LIMIT 60"))
    # Authoritative candidate progress: unique artifacts with a training record whose label starts with one of this family's own template names
    # (disjoint from the original family's templates, which a test enforces). Verified against the production ledger: 30 of 254 training artifacts.
    from .step_regime_discovery import PARAMS as _REGIME_TEMPLATES
    marks = [f"{t}[%" for t in sorted(_REGIME_TEMPLATES)]
    uniq = _q(b, "SELECT COUNT(DISTINCT artifact_id) AS n FROM rl_experiments WHERE kind='discovery_train' AND (" +
              " OR ".join("json_extract(detail,'$.label') LIKE ?" for _ in marks) + ")", marks)
    f["step_regime"] = _step_regime(sr, int(uniq[0]["n"]) if uniq else None)
    jobs = need("jobs", _q(b, "SELECT kind,status,COUNT(*) AS n FROM lab_jobs WHERE updated_at>=? GROUP BY kind,status", (since,)))
    f["jobs"] = {f"{r['kind']}:{r['status']}": r["n"] for r in (jobs or [])}
    rounds = need("rounds", _q(b, "SELECT result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND' AND updated_at>=? AND status='DONE' LIMIT 50", (since,)))
    outcome = {}
    for r in rounds or []:
        try:
            s = (json.loads(r["result_json"]) or {}).get("status") or "UNKNOWN"
        except Exception:
            s = "UNKNOWN"
        outcome[s] = outcome.get(s, 0) + 1
    f["round_outcomes"] = outcome
    f["strategy_status"] = _strategy_status(b, need)
    from .lab_runner import spread_for
    cost_ok = spread_for(b, "STEP_INDEX")[1]            # the verified round-trip cost the Step Index searches require
    for st_ in f["streams"]:
        if st_["symbol"] == "STEP_INDEX":
            st_["cost_verified"] = bool(cost_ok)
    states = need("stages", _q(b, "SELECT s.state AS state,COUNT(*) AS n FROM rl_states s JOIN (SELECT artifact_id,MAX(seq) AS m FROM rl_states GROUP BY artifact_id) x ON x.m=s.seq GROUP BY s.state"))
    f["stages"] = {r["state"]: r["n"] for r in (states or [])}
    exp = need("experiments", _q(b, "SELECT kind,outcome,COUNT(*) AS n FROM rl_experiments WHERE at>=? GROUP BY kind,outcome", (since,)))
    f["experiments"] = [{"kind": r["kind"], "outcome": r["outcome"], "n": r["n"]} for r in (exp or [])]
    rej = need("rejections", _q(b, "SELECT reason,COUNT(*) AS n FROM rl_rejections WHERE at>=? GROUP BY reason ORDER BY n DESC LIMIT 5", (since,)))
    f["rejections_24h"] = [{"reason": r["reason"], "n": r["n"]} for r in (rej or [])]
    rejt = need("rejections_total", _q(b, "SELECT COUNT(*) AS n FROM rl_rejections"))
    f["rejections_total"] = rejt[0]["n"] if rejt else None
    watch = need("paper", _q(b, "SELECT state,COUNT(*) AS n FROM pp_watch GROUP BY state"))
    f["paper_watches"] = {r["state"]: r["n"] for r in (watch or [])}
    trades = need("paper_trades", _q(b, "SELECT COUNT(*) AS n FROM pp_trades"))
    f["paper_trades"] = trades[0]["n"] if trades else None
    strat = need("strategies", _q(b, "SELECT COUNT(*) AS n FROM lab_strategies"))
    f["strategies"] = strat[0]["n"] if strat else None
    w = need("workers", _q(b, "SELECT worker_id,status,heartbeat_at FROM quorum_workers"))
    f["workers"] = [{"id": r["worker_id"], "status": r["status"], "age": int(now - r["heartbeat_at"])} for r in (w or [])]
    day = report_day(now)
    bud = need("d1_budget", _q(b, "SELECT source,rows_read,rows_written FROM quorum_read_budget WHERE day=?", (day,)))
    f["d1_today"] = {r["source"]: {"read": r["rows_read"], "written": r["rows_written"]} for r in (bud or [])}
    y = report_day(now - 86400)
    bud2 = need("d1_budget_yesterday", _q(b, "SELECT SUM(rows_read) AS r,SUM(rows_written) AS w FROM quorum_read_budget WHERE day=?", (y,)))
    f["d1_yesterday"] = {"read": bud2[0]["r"], "written": bud2[0]["w"]} if bud2 and bud2[0]["r"] is not None else None
    ob = need("outbox", _q(b, "SELECT kind,status,COUNT(*) AS n FROM lab_outbox WHERE created_at>=? GROUP BY kind,status", (since,)))
    f["outbox_24h"] = [{"kind": r["kind"], "status": r["status"], "n": r["n"]} for r in (ob or [])]
    # Exploratory MTF paper tests (Worker tables quorum_vta_*). Counts only; absent tables are reported as unavailable, never as zero.
    st = need("mtf_paper_state", _q(b, "SELECT key,json FROM quorum_vta_state WHERE key LIKE 'status:%' OR key LIKE 'error:%' OR key LIKE 'integrity:%'"))
    tr = need("mtf_paper_trades", _q(b, "SELECT rule,SUM(CASE WHEN status='OPEN' THEN 1 ELSE 0 END) AS open_n,SUM(CASE WHEN status<>'OPEN' THEN 1 ELSE 0 END) AS closed_n FROM quorum_vta_trades GROUP BY rule"))
    if st is not None and tr is not None:
        import json as _json
        def _j(x):
            try:
                return _json.loads(x)
            except Exception:
                return {}
        f["mtf_paper"] = {
            "status": {r["key"][7:]: _j(r["json"]).get("status") for r in st if r["key"].startswith("status:")},
            "errors": sorted(r["key"][6:] for r in st if r["key"].startswith("error:")),
            "integrity": {r["key"][10:]: _j(r["json"]).get("kind") for r in st if r["key"].startswith("integrity:")},
            "trades": {r["rule"]: {"open": r["open_n"], "closed": r["closed_n"]} for r in tr},
        }
    errs = need("collection_errors", _q(b, "SELECT COUNT(*) AS n FROM quorum_system_events WHERE event_type='COLLECTION_ERROR' AND created_at>=?", (since,)))
    f["collection_errors_24h"] = errs[0]["n"] if errs else None
    return f


# A standby collector (the Worker's own fallback) failing, for example the news feed answering HTTP 429, is not an outage while its primary is
# fresh and healthy. If the primary is also failing, stopped or silent, nothing is covered and the alert stays.
STANDBY_OF = {"worker-news-collector": "github-news-collector"}


PRIMARY_HEALTHY = ("ONLINE", "PARTIAL_")      # the same states the Worker itself treats as a working news collector (newsCycle)


def standby_covered(w, collectors):
    """A failing standby is covered only when its primary EXPLICITLY reports a working state and a fresh heartbeat. An unknown, missing,
    stale, failed, stopped or any other status is not healthy, so the alert stays."""
    primary_id = STANDBY_OF.get(w["id"])
    if not primary_id:
        return False
    p = [c for c in collectors if c["id"] == primary_id]
    if not p or p[0]["age"] > STALE_HEARTBEAT:
        return False
    st = str(p[0]["status"])
    return st == "ONLINE" or st.startswith("PARTIAL_")


def market_note(s, as_of):
    """What to tell the reader about a feed that has been quiet for a while. Returns "stalled", "closed", "reopened" or None.
    closed: a calendar feed whose market is shut right now. reopened: the market is open again but the first expected bar is inside the grace
    period, so it is not yet a stall. Feeds without an evidence-backed calendar are never described as closed."""
    last = s["last_candle"]
    if last is None or as_of - last <= STALE_CANDLE:
        return None
    if is_stale(s, as_of):
        return "stalled"
    if market_calendar.assignment_for(s["symbol"], s["provider"]) is None:
        return "stalled"
    return "reopened" if market_calendar.is_open(as_of) else "closed"


def is_stale(s, as_of):
    """Stale means a bar SHOULD have arrived and did not. On a feed with an evidence-backed session calendar (see market_calendar.ASSIGNMENTS)
    a closed session is not staleness: the next bar is expected at the first open instant after the last bar, and staleness is measured from
    there. Feeds without such an assignment keep the strict rule (any silence longer than STALE_CANDLE is reported). Holidays and early closes
    are not in the calendar, so those still surface as stale, which is the intended fail-closed behaviour."""
    last = s["last_candle"] if s["last_candle"] is not None else s.get("stale_ref")
    if last is None:
        return False
    if as_of - last <= STALE_CANDLE:
        return False
    if market_calendar.assignment_for(s["symbol"], s["provider"]) is None:
        return True
    expected = market_calendar.open_at_or_after(last + s["tf"])
    return as_of - expected > STALE_CANDLE


def _unassessed(f, s):
    """True only when the queries for THIS chart worked and found neither an assessment nor stored bars. A failed query is never 'unassessed'."""
    if s.get("qualified") is not None or s.get("last_candle") is not None:
        return False
    errs = f.get("stream_errors")
    key = f"{s['symbol']}:{s['provider']}:{s['tf']}"
    if errs is not None and key in errs:
        return not errs[key]
    return f"quality:{s['symbol']}" not in f["unavailable"] and f"candles:{s['symbol']}" not in f["unavailable"]


def blockers(f):
    """Outstanding blockers derived strictly from the gathered facts. Nothing is assumed when a fact is unavailable."""
    out = []
    for s in f["streams"]:
        name = s["symbol"]
        if s["qualified"] is None:
            if _unassessed(f, s):
                continue        # queries worked, no assessment and no stored bars yet: a newly added chart, not an outage
            out.append(f"{name}: qualification status unavailable")
        elif s["qualified"] < MIN_BARS:
            out.append(f"{name}: {s['qualified']} qualified bars, research needs at least {MIN_BARS} (a minimum, not proof of reliability)")
        if is_stale(s, f["as_of"]):
            out.append(f"{name}: newest collector candle is {_ts(s['last_candle'])}, which is stale")
    runner = [w for w in f["workers"] if w["id"] == "lab-runner"]
    if not runner:
        out.append("research runner: no heartbeat recorded")
    elif runner[0]["status"] == "STOPPED" or runner[0]["age"] > STALE_HEARTBEAT:
        out.append(f"research runner: last heartbeat {runner[0]['age']} s ago ({runner[0]['status']})")
    if f["unavailable"]:
        out.append("report data unavailable for: " + ", ".join(sorted(set(f["unavailable"]))))
    return out


FEEDS = {"BIQUOTE_AGGREGATE": "broker price feed", "DERIV_PUBLIC": "Deriv public feed", "DERIV_CTRADER_DEMO": "cTrader demo feed", "CTRADER_DERIV_DEMO_NATIVE": "cTrader imported file"}
MARKET_NAMES = {"XAUUSD": "Gold (XAUUSD)", "US30": "US30 (Dow Jones)", "BTCUSD": "Bitcoin (BTCUSD)", "STEP_INDEX": "Step Index"}
VERDICTS = {"QUALIFIED": "clean", "QUALIFIED_TAIL_ONLY": "usable, but only the most recent stretch is clean", "NOT_QUALIFIED": "not ready yet"}
OUTCOMES = {"DATA_NOT_QUALIFIED": "skipped because the price history was not clean enough", "INSTRUMENT_METADATA_REQUIRED": "waiting for account details only you can confirm",
            "NO_CANDIDATE": "ran, nothing passed the first screen"}


REASONS = {"TOO_FEW_TRAIN_TRADES": "they made too few trades in the practice data to judge", "NEIGHBOUR_FRAGILE": "small setting changes broke them",
           "NOT_BETTER_THAN_RANDOM_ENTRY": "they did no better than random entries"}


def _ago(now, t):
    if not t:
        return "no data"
    d = max(0, int(now - t))
    if d < 90:
        return "just now"
    if d < 5400:
        return f"{d // 60} minutes ago"
    if d < 172800:
        return f"{round(d / 3600)} hours ago"
    return f"{d // 86400} days ago"


def _manila(now):
    return datetime.datetime.fromtimestamp(now, PHT).strftime("%a %d %b %Y, %H:%M") + " Manila time"


GAP_TEXT = {"PROVIDER_HAS_NO_DATA": "where the feed itself had no prices (cannot be recovered from that feed)", "UNEXPLAINED_MISSING": "we cannot explain"}
REVISION_TEXT = " The collector found two different versions of the same bars (a revision conflict); both are kept for review and neither is overwritten."


def _blocked(s):
    """True when the stream has a defect that waiting cannot fix: a feed gap with no prices, any other unresolved class except the ones we
    cannot explain, or a collector revision conflict."""
    ks = s.get("kinds")
    if ks is None:
        ks = {k: v for k, v in (s.get("classes") or {}).items() if k not in RESOLVED_KINDS}
    return any(k != "UNEXPLAINED_MISSING" for k in ks) or s.get("collector") == "DATA_REVISION_CONFLICT"


def _defect_text(s):
    """Every unresolved defect classification is shown, known ones in plain words and any other one by its own name, plus a revision conflict
    reported by the collector."""
    kinds = s.get("kinds")
    if kinds is None:
        kinds = {k: v for k, v in (s.get("classes") or {}).items() if k not in RESOLVED_KINDS}
    out = ""
    for k in sorted(kinds, key=lambda k: (k not in GAP_TEXT, k)):
        n = kinds[k]
        out += f" {n} gap{'s' if n != 1 else ''} " + GAP_TEXT.get(k, f"classified {k.lower().replace('_', ' ')}") + "."
    if not kinds and s.get("unresolved"):
        out += f" {s['unresolved']} gap{'s' if s['unresolved'] != 1 else ''} still unresolved."
    c = s.get("collector")
    if c == "DATA_REVISION_CONFLICT":
        out += REVISION_TEXT
    elif s.get("derived_from"):
        out += f" This chart has no collector or stored bars of its own; the quality check built it from the {s['derived_from'] // 60}-minute chart of the same feed (verified, nothing interpolated)."
    elif c == "UNAVAILABLE":
        out += " The collector's own status could not be read, so its health is unknown."
    elif c == "NONE":
        out += (" No independent collector and no stored candles exist for this chart, and no verified aggregation from another chart is on record." if s.get("last_candle") is None
                else " No collector status is recorded for this feed, although prices are stored.")
    elif collector_failed(c):
        out += f" The collector is failing: {c.lower().replace('_', ' ')}."
    elif c and c != "ONLINE":
        out += f" The collector reports: {c.lower().replace('_', ' ')}."
    return out


def _stream_lines(f):
    out, ready, waiting = [], 0, 0
    for s in f["streams"]:
        name = MARKET_NAMES.get(s["symbol"], s["symbol"]) + f" - {s['tf'] // 60}-minute chart, {FEEDS.get(s['provider'], s['provider'])}"
        if s["qualified"] is None:
            if _unassessed(f, s):
                out.append(f"- {name}: not assessed yet; no price history is stored for this chart.")
                waiting += 1
                continue
            out.append(f"- {name}: status unavailable right now.")
            continue
        fresh = _ago(f["as_of"], s["last_candle"])
        mn = None if s.get("derived_from") else market_note(s, f["as_of"])
        if s["qualified"] >= MIN_BARS:
            ready += 1
            state = f"Enough clean price history ({s['qualified']:,} bars)."
        else:
            waiting += 1
            pct = min(100, s['qualified'] * 100 // MIN_BARS)
            if _blocked(s):
                state = (f"Held back by the data source: {s['qualified']:,} of {MIN_BARS:,} clean bars needed ({pct}%). "
                         "The clean stretch grows only while the feed has no new gaps; the existing gaps cannot be filled.")
            else:
                state = f"Still building clean history: {s['qualified']:,} of {MIN_BARS:,} bars needed ({pct}%)."
        note = (" Its 5-minute source chart looks stalled." if s.get("derived_from") and is_stale(s, f["as_of"]) else "") if s.get("derived_from") else f" Latest price {fresh}."
        note += {"stalled": " This looks stalled.", "closed": " The market is closed, so no new bars are expected yet.",
                                                                      "reopened": " The market has reopened; the first new bar is not overdue yet."}.get(mn, "")
        extra = _defect_text(s)
        out.append(f"- {name}: {state}{note}{extra}")
    return out, ready, waiting


# Research timeframe priorities (owner order of preference per market). A RECOMMENDATION computed from the facts below; it does not start, stop, reorder or
# schedule any research job and it changes no gate. Each chart is judged on its own data, its own strategies and its own held-back data.
# Separate questions, never merged into one number:
#   1. enough bars       the existing minimum (MIN_BARS clean bars)
#   2. data qualification the actual data-quality verdict (QUALIFIED, or QUALIFIED_TAIL_ONLY = the clean stretch after the last unresolved gap, exactly as
#                         qualified_candles() allows), and no unresolved collector revision conflict
#   3. strategy fit       something that really runs on this chart: an uploaded strategy for this symbol, feed and timeframe, or the 5-minute idea searches
#   4. execution details  recorded for the strategy's bound account profile (tick size, order-quantity step) or, for idea searches, the verified cost
#   5. full eligibility   all four. The recommended primary is the first preferred chart that is fully eligible; otherwise the preferred chart stays primary and
#                         is described as not ready yet.
PRIORITY = {"XAUUSD": (900, 300), "US30": (300, 900), "BTCUSD": (300, 900), "STEP_INDEX": (300, 900)}
PRIORITY_PROVIDERS = {"XAUUSD": "BIQUOTE_AGGREGATE", "US30": "BIQUOTE_AGGREGATE", "BTCUSD": "BIQUOTE_AGGREGATE", "STEP_INDEX": "DERIV_PUBLIC"}
DATA_OK_VERDICTS = ("QUALIFIED", "QUALIFIED_TAIL_ONLY")


def _tfn(tf):
    return f"{tf // 60}-minute" if tf % 3600 else f"{tf // 3600}-hour"


def _is_discovery_chart(sym, prov, tf):
    from .lab_runner import DISCOVERY_MARKETS
    return tf == 300 and (sym, prov) in DISCOVERY_MARKETS      # the idea searches run on 5-minute charts only


def _paths(f, s):
    """Research paths that actually run on this chart: [(name, execution_details_ready, note)]."""
    out = []
    for st in f.get("strategy_status") or []:
        if (st["symbol"], st["provider"], st["tf"]) == (s["symbol"], s["provider"], s["tf"]):
            if st["tick_size"] and st["qty_step"]:
                note, ready = "execution details recorded", True
            elif st["tick_size"]:
                note, ready = "tick size recorded; order-quantity step not recorded", False
            else:
                note, ready = "account tick size not recorded", False
            if st.get("latest"):
                note += f"; latest result: {st['latest'].replace('_', ' ').lower()}"
            out.append(("uploaded strategy", ready, note))
    if _is_discovery_chart(s["symbol"], s["provider"], s["tf"]):
        if s["symbol"] == "STEP_INDEX":
            out.append(("idea searches", s.get("cost_verified") is True, "verified round-trip cost recorded" if s.get("cost_verified") is True else "verified round-trip cost not recorded"))
        else:
            out.append(("idea searches", True, "documented cost assumption"))
    return out


def research_readiness(f):
    errors = f.get("stream_errors") or {}
    out = []
    for sym, prefs in PRIORITY.items():
        prov = PRIORITY_PROVIDERS[sym]
        by = {s["tf"]: s for s in f["streams"] if s["symbol"] == sym and s["provider"] == prov}
        rows = []
        for tf in prefs:
            s = by.get(tf)
            if s is None:
                continue
            key = f"{sym}:{prov}:{tf}"
            q = s["qualified"]
            failed = errors.get(key) if key in errors else (f"quality:{sym}" in f["unavailable"] or f"candles:{sym}" in f["unavailable"])
            not_assessed = q is None and not failed and s["last_candle"] is None
            status_unknown = q is None and not not_assessed
            revision = s.get("collector") == "DATA_REVISION_CONFLICT" or any("REVISION" in str(k) for k in (s.get("kinds") or {}))
            enough = q is not None and q >= MIN_BARS
            verdict_ok = s.get("verdict") in DATA_OK_VERDICTS
            held = revision and (s.get("collector") == "DATA_REVISION_CONFLICT" or s.get("verdict") != "QUALIFIED_TAIL_ONLY")
            data_ok = enough and verdict_ok and not held
            paths = _paths(f, s)
            # A recommendation of "fully eligible" needs every input actually read: this chart's candle and quality queries, its collector status, and the strategy list.
            # An input that could not be read is unknown, never assumed fine.
            inputs_unavailable = bool(failed) or s.get("collector") == "UNAVAILABLE" or "strategy_list" in f["unavailable"]
            full = data_ok and not inputs_unavailable and any(ready for _n, ready, _t in paths)
            out_row = {"tf": tf, "stored": s["bars"], "qualified": q, "verdict": s.get("verdict"), "unresolved": s["unresolved"], "revision": revision, "held": held,
                       "enough": enough, "data_ok": data_ok, "tail_only": s.get("verdict") == "QUALIFIED_TAIL_ONLY", "paths": paths, "full": full,
                       "not_assessed": not_assessed, "unknown": status_unknown, "inputs_unavailable": inputs_unavailable, "own_collector": s.get("collector") not in (None, "NONE"),
                       "derived_verified": s.get("derived_from") == 300, "collector": s.get("collector")}
            rows.append(out_row)
        ready = [r for r in rows if r["full"]]
        primary = (ready or rows)[0]["tf"] if rows else None
        secondary = next((r["tf"] for r in rows if r["tf"] != primary), None)
        out.append({"symbol": sym, "rows": rows, "primary": primary, "secondary": secondary, "primary_ready": bool(ready) and primary == ready[0]["tf"]})
    return out


def _readiness_lines(f):
    lines = []
    for m in research_readiness(f):
        if not m["rows"] or m["primary"] is None:
            continue
        name = MARKET_NAMES.get(m["symbol"], m["symbol"])
        pick = (f"recommended main chart {_tfn(m['primary'])}" if m["primary_ready"] else f"{_tfn(m['primary'])} chart preferred, but not ready for research yet")
        lines.append(f"- {name}: {pick}" + (f"; secondary {_tfn(m['secondary'])}." if m["secondary"] else "."))
        for r in m["rows"]:
            t = _tfn(r["tf"])
            if r["not_assessed"]:
                lines.append(f"    {t}: not assessed yet; nothing stored." + (" No independent collector and no verified aggregation from another chart is on record." if r["tf"] > 300 and not r["own_collector"] else ""))
                continue
            if r["unknown"]:
                lines.append(f"    {t}: status unavailable right now.")
                continue
            gaps = "no unresolved gaps" if not r["unresolved"] else f"{r['unresolved']} unresolved gap{'s' if r['unresolved'] != 1 else ''}"
            parts = [f"{r['stored'] or 0:,} stored, {r['qualified']:,} clean, {gaps}"]
            if r["revision"]:
                parts.append("a revision conflict is unresolved" + (" (data held back)" if r["held"] else " (only the clean stretch after it is used)"))
            if not r["enough"]:
                parts.append(f"minimum not met ({MIN_BARS - r['qualified']:,} clean bars short)")
            elif r["data_ok"]:
                parts.append("data check passed" + (" on the clean stretch since the last unresolved gap" if r["tail_only"] else ""))
            else:
                parts.append("data check not passed")
            if not r["paths"]:
                parts.append("no strategy or idea search runs on this chart")
            else:
                parts.append("; ".join(f"{n}: {note}" for n, _ready, note in r["paths"]))
            if r["inputs_unavailable"]:
                parts.append("some inputs are unavailable right now, so this chart is not treated as ready")
            parts.append("fully eligible for research" if r["full"] else "not fully eligible yet")
            tail = ""
            if r["tf"] > 300 and not r["own_collector"]:
                tail = (" Built from complete 5-minute bars (verified, nothing interpolated)." if r["derived_verified"]
                        else " No independent collector, no stored candles and no verified aggregation from another chart is on record.")
                if (m["symbol"], r["tf"]) in (("US30", 900), ("BTCUSD", 900)):
                    tail += " Assessed again once the 5-minute chart has 3,000 clean bars, and at least weekly."
            lines.append(f"    {t}: " + "; ".join(parts) + "." + tail)
    return lines


HEALTH_TEXT = {
    "OWNER_ATTENTION": "needs your attention (see \"Needs a look\")",
    "EXTERNALLY_BLOCKED": "externally blocked (waiting will not fix it; a data provider or a decision is needed)",
    "TEMPORARILY_DEGRADED": "temporarily degraded (a provider cooldown or high database use; it recovers by itself)",
    "WAITING_FOR_DATA": "waiting for data (history is building; nothing is wrong)",
    "HEALTHY": "healthy",
}


def health_class(*, needs_you, blocked, waiting, degraded):
    """One of five states, worst first, so a report never mixes 'needs you' with 'just waiting'."""
    if needs_you:
        return "OWNER_ATTENTION"
    if blocked:
        return "EXTERNALLY_BLOCKED"
    if degraded:
        return "TEMPORARILY_DEGRADED"
    if waiting:
        return "WAITING_FOR_DATA"
    return "HEALTHY"


def _degraded(f, collectors):
    cool = any("COOLDOWN" in str(w["status"]).upper() for w in collectors)
    reads = sum((v.get("read") or 0) for v in (f.get("d1_today") or {}).values())
    return cool or reads > 4_000_000      # free allowance is 5,000,000 reads a day


def render(f):
    now = f["as_of"]
    bl = blockers(f)
    lines, ready, waiting = _stream_lines(f)
    collectors = [w for w in f["workers"] if "collector" in w["id"]]
    # A collector is a current problem only if it reported recently (within 48 h) and is stale, failed or stopped. A record that has not
    # reported for longer than that is old history (for example a replaced collector): it stays in the database as failure evidence and is
    # listed once as "old record", never as an active outage. A varying working status (cooldown, variant phase) is not a failure.
    recent = [w for w in collectors if w["age"] <= OLD_RECORD_SECONDS]
    old_records = [w for w in collectors if w["age"] > OLD_RECORD_SECONDS and str(w["status"]).startswith(("FAILED", "STOPPED"))]
    bad = [w for w in recent if str(w["status"]).startswith(("FAILED", "STOPPED")) or w["age"] > STALE_HEARTBEAT]
    bad = [w for w in bad if not standby_covered(w, collectors)]
    collectors = recent
    runner = [w for w in f["workers"] if w["id"] == "lab-runner"]
    runner_ok = bool(runner) and runner[0]["status"] != "STOPPED" and runner[0]["age"] <= STALE_HEARTBEAT
    passed = [e for e in f["experiments"] if str(e["outcome"]).upper() in ("PASSED", "SURVIVED", "PASSED_RESEARCH_GATES")]
    L = [f"Quorum daily report - {_manila(now)}", "Independent Quorum research. Advisory and paper only. Orders are disabled; nothing here is a trading instruction.", ""]
    L.append("THE SHORT VERSION")
    if passed:
        L.append(f"- {len(passed)} idea(s) cleared the research checks in the last 24 hours. That is still exploratory, not a recommendation to trade.")
    else:
        L.append("- No strategy is ready to use today. That is normal: most days nothing passes, and that means the safety filters are doing their job.")
    L.append(f"- Price data: {ready} of {ready + waiting} feeds have enough clean history to research; the rest are still building history or are held back by gaps in the data source." if lines else "- Price data: status unavailable.")
    L.append("- The research system is running." if runner_ok else "- The research system needs a look: no recent sign of life from the research runner.")
    L.append("- Problems with data collection: " + ("none reported in the last 24 hours." if f["collection_errors_24h"] == 0 else f"{f['collection_errors_24h']} reported in the last 24 hours." if f["collection_errors_24h"] else "could not be checked."))
    L += ["", "YOUR MARKETS"] + (lines or ["- Market status unavailable."])
    L.append(f"  (Research needs at least {MIN_BARS:,} clean 5-minute bars per market. That is a minimum, not proof that a market is reliable.)")
    agg = [a for a in f["aggregation"] if a.get("compared")]
    if agg:
        ok = sum(1 for a in agg if a["mismatched"] == 0)
        L.append(f"- Cross-check of our chart building against the broker's own bars: {ok} of {len(agg)} recent checks matched exactly.")
    rl = _readiness_lines(f)
    if rl:
        L += ["", "RESEARCH PRIORITIES (which chart each market is researched on)"] + rl
        L.append("  (This is a recommendation only; it does not start, stop or reorder any research. What actually runs is unchanged: each uploaded strategy runs once a day on "
                 "its own chart, and the idea searches run on the 5-minute charts. Each chart is checked on its own history and its own held-back data; a strategy tested on one chart says nothing about another.)")
    L += ["", "WHAT THE RESEARCH DID (last 24 hours)"]
    if f["round_outcomes"]:
        for k, v in sorted(f["round_outcomes"].items()):
            L.append(f"- {v} research run{'s' if v != 1 else ''}: {OUTCOMES.get(k, k.replace('_', ' ').lower())}.")
    else:
        L.append("- No full research run completed (nothing met the data and strategy requirements).")
    tests = sum(e["n"] for e in f["experiments"])
    L.append(f"- Ideas tested: {tests}." if tests else "- Ideas tested: none.")
    rej = f["rejections_24h"]
    if rej:
        L.append(f"- Ideas rejected: {sum(r['n'] for r in rej)}, mostly because {REASONS.get(rej[0]['reason'], rej[0]['reason'].replace('_', ' ').lower())}.")
    sr = f.get("step_regime")
    if sr:
        st = sr["status"]
        what = ("waiting for enough new price data after the last final test (" + (f"{sr['fresh']} of 200 new bars so far" if sr.get("fresh") is not None else "not enough yet") + ")") if st == "AWAITING_FRESH_HOLDOUT" \
            else "all candidates tested" if st == "FAMILY_EXHAUSTED" else "no candidate passed the checks" if st in ("REJECTED", "NO_CANDIDATE") \
            else "needs clean data first" if st in ("DATA_NOT_QUALIFIED", "INSUFFICIENT_DATA") else st.replace("_", " ").lower()
        prog = f"{sr['tested']} of {REGIME_TOTAL} candidate ideas tested" if sr.get("tested") is not None else "candidate progress unavailable right now"
        L.append(f"- Step Index new-logic family (trend, range, breakout, exhaustion, regime switch): {prog}; latest run: {what}.")
    elif f.get("step_regime") is None and "step_regime" not in f["unavailable"]:
        L.append("- Step Index new-logic family: has not run yet (it runs once a day, as soon as the research runner has picked up the update).")
    d = f["discovery"]
    L.append(f"- All time: {f['rejections_total']} ideas rejected, {f['strategies']} strategies on file, {d['holdout_looks']} final tests on held-back data used.")
    L += ["", "PAPER TESTING", "- " + ("No paper trades yet; nothing has qualified to be watched." if not f["paper_trades"] and not f["paper_watches"] else
                                          f"{f['paper_trades']} paper trades recorded; watches: " + (", ".join(f"{k} {v}" for k, v in sorted(f['paper_watches'].items())) or "none") + ".")]
    L += ["", "SYSTEM HEALTH"]
    L.append(f"- Research runner: {'running' if runner_ok else 'check needed'}" + (f" (last check {_ago(now, now - runner[0]['age'])})." if runner else "."))
    L.append(f"- Data collectors: {len(collectors) - len(bad)} of {len(collectors)} working." + (" Needs a look: " + ", ".join(w["id"].replace("-", " ") for w in bad) + "." if bad else "") if collectors else "- Data collectors: status unavailable.")
    n = f["outbox_24h"]
    L.append("- Alerts sent in the last 24 hours: " + (", ".join(f"{o['kind'].replace('_', ' ').lower()} ({o['n']})" for o in n) if n else "none."))
    L += ["", "WHAT NEEDS ATTENTION"]
    grow, blocked, broken = {}, {}, []           # market -> [notes]; the three kinds of item are kept apart on purpose
    for st_ in f["streams"]:
        name = MARKET_NAMES.get(st_["symbol"], st_["symbol"])
        tfn = f"{st_['tf'] // 60}-minute"
        ks = st_.get("kinds")
        ks = {k: v for k, v in (st_.get("classes") or {}).items() if k not in RESOLVED_KINDS} if ks is None else ks
        if st_["qualified"] is None:
            if _unassessed(f, st_):
                grow.setdefault(name, []).append(f"{tfn} chart: not assessed yet, no price history stored")      # newly added chart
                continue
            broken.append(f"{name} {tfn} chart: qualification status unavailable")
        elif st_["qualified"] < MIN_BARS and not _blocked(st_):
            grow.setdefault(name, []).append(f"{tfn} chart: {st_['qualified']:,} of {MIN_BARS:,} clean bars")
        elif st_["qualified"] < MIN_BARS:
            blocked.setdefault(name, []).append(f"{tfn} chart: {st_['qualified']:,} of {MIN_BARS:,} clean bars (grows only while the feed has no new gaps)")
        c_ = st_.get("collector")
        if c_ == "UNAVAILABLE":
            broken.append(f"{name} {tfn} chart: the collector's status could not be read")
        elif collector_failed(c_):
            broken.append(f"{name} {tfn} chart: the collector is failing ({c_.lower().replace('_', ' ')})")
        elif c_ == "NONE" and not st_.get("derived_from") and st_.get("last_candle") is None:
            broken.append(f"{name} {tfn} chart: no independent collector, no stored candles and no verified aggregation")
        if ks.get("PROVIDER_HAS_NO_DATA"):
            blocked.setdefault(name, []).append(f"{tfn} chart: {ks['PROVIDER_HAS_NO_DATA']} gap{'s' if ks['PROVIDER_HAS_NO_DATA'] != 1 else ''} where the feed had no prices")
        if st_.get("collector") == "DATA_REVISION_CONFLICT":
            blocked.setdefault(name, []).append(f"{tfn} chart: revision conflict (two versions of the same bars are kept)")
        other = {k: v for k, v in ks.items() if k not in ("PROVIDER_HAS_NO_DATA", "UNEXPLAINED_MISSING")}
        for k, v in sorted(other.items()):
            blocked.setdefault(name, []).append(f"{tfn} chart: {v} gap{'s' if v != 1 else ''} classified {k.lower().replace('_', ' ')}")
        if ks.get("UNEXPLAINED_MISSING"):
            broken.append(f"{name} {tfn} chart: {ks['UNEXPLAINED_MISSING']} gap{'s' if ks['UNEXPLAINED_MISSING'] != 1 else ''} we cannot explain")
        if is_stale(st_, now):
            broken.append(f"{name} {tfn} chart: price updates look stalled")
    if grow:
        L.append("Building up on its own (no action needed; a new gap can set it back; these feeds have no unfixable gaps):")
        L += [f"- {n}: " + "; ".join(v) + "." for n, v in grow.items()]
    if blocked:
        L.append("Blocked by the data source (waiting will not fix this; it needs an authorized second data source or a decision):")
        L += [f"- {n}: " + "; ".join(v) + "." for n, v in blocked.items()]
    ops = list(broken)
    for x in bl:
        if x.startswith("report data unavailable"):
            ops.append("some report figures could not be read this time: " + x.split(": ", 1)[1])
        elif x.startswith("research runner"):
            ops.append(x)
    if bad:
        ops.append("data collection: " + ", ".join(w["id"].replace("-", " ") for w in bad) + " is not reporting normally")
    if ops:
        L.append("Needs a look (something is not working as it should):")
        L += [f"- {x[0].upper() + x[1:]}." if not x.endswith(".") else f"- {x[0].upper() + x[1:]}" for x in ops]
    if old_records:
        L.append("For the record: " + ", ".join(w["id"].replace("-", " ") for w in old_records) + " has not reported for more than 2 days (an old record, kept as history; not a current outage).")
    if not (grow or blocked or ops or old_records):
        L.append("- Nothing. No action needed from you.")
    needs_you = bool(ops)
    overall = health_class(needs_you=needs_you, blocked=bool(blocked), waiting=bool(grow), degraded=_degraded(f, collectors))
    L.insert(L.index("SYSTEM HEALTH") + 1, f"- Overall: {HEALTH_TEXT[overall]}")
    if needs_you:
        act = "Please look at the items under \"Needs a look\" above."
    elif blocked:
        act = "Nothing urgent. Some history cannot grow past the data provider's missing data; only a new authorized data source or your decision changes that."
    else:
        act = "Nothing today. The waiting items above are the system building history; they do not need you."
    mp = f.get("mtf_paper")
    if mp is not None:
        names = {"vta_asia_breakout": "Gold Asia breakout", "vta_momentum_stall": "Gold momentum stall", "vta_hypershot": "Gold HYP3RSHOT",
                 "vta_fvg_choch": "Gold H1 FVG + M5 CHoCH", "us30_overnight": "US30 overnight hold", "us30_stretch_fade": "US30 stretch fade"}
        L += ["", "MTF PAPER RESEARCH (exploratory tests; they are not strategy candidates and never mean demo eligibility)"]
        for rule, label in names.items():
            t = mp["trades"].get(rule, {"open": 0, "closed": 0})
            note = f"; integrity flag {mp['integrity'][rule]}: not usable as evidence" if rule in mp["integrity"] else ""
            L.append(f"- {label}: {mp['status'].get(rule) or 'no status yet'}, {t['closed']} closed paper trade(s), {t['open']} open{note}.")
        if mp["errors"]:
            L.append("- Some evaluations failed recently (" + ", ".join(mp["errors"]) + "); see the dashboard.")
    L += ["", "WHAT YOU NEED TO DO", "- " + act]
    L += ["", "Technical figures (database usage, gap counts, worker details) are on the dashboard if you want them."]
    return "\n".join(L)


def enqueue_if_due(b, now):
    """Queue today's report once. Returns QUEUED, DUPLICATE, or NOT_DUE. Safe to call every hour."""
    day = report_day(now)
    if b.query("SELECT 1 FROM lab_outbox WHERE kind=? AND dedupe_key=?", [KIND, _dedupe(day)]):
        return "DUPLICATE"
    facts = gather(b, now)
    return lab_outbox.enqueue(b, KIND, artifact_id="daily-report", key=day, message=render(facts), evidence_ref=f"daily_report:{day}", now=now)


def _dedupe(day):
    import hashlib
    return hashlib.sha256(f"{KIND}|daily-report|{day}".encode()).hexdigest()
