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


def _step_regime(rows):
    """Newest status and cumulative candidates tested for the Step Index regime family, from its own daily jobs. None when it has not run."""
    if not rows:
        return None
    latest, tested = None, 0
    for r in rows:
        try:
            j = json.loads(r["result_json"]) or {}
        except Exception:
            continue
        if latest is None:
            latest = j
        tested += int(j.get("candidates_tested") or 0)
    if latest is None:
        return None
    status = latest.get("status") or "UNKNOWN"
    if status == "FAMILY_EXHAUSTED":
        tested = REGIME_TOTAL              # exhausted means every candidate has a ledger state, whatever the retained job history shows
    return {"status": status, "tested": min(tested, REGIME_TOTAL), "fresh": latest.get("fresh_bars"), "reason": latest.get("reason")}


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
        rep = json.loads(qr[0]["report_json"]) if qr else None
        f["streams"].append({"symbol": sym, "provider": prov, "tf": tf, "last_candle": (last[0]["m"] if last else None),
                             "bars": rep and rep.get("bars"), "qualified": rep and rep.get("qualified_bars"), "verdict": rep and rep.get("verdict"),
                             "reason": rep and rep.get("reason"), "gaps": rep and rep.get("gap_total"), "unresolved": rep and rep.get("unresolved_total"),
                             "classes": (rep or {}).get("classes") or {}})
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
    f["step_regime"] = _step_regime(sr)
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
    last = s["last_candle"]
    if last is None:
        return False
    if as_of - last <= STALE_CANDLE:
        return False
    if market_calendar.assignment_for(s["symbol"], s["provider"]) is None:
        return True
    expected = market_calendar.open_at_or_after(last + s["tf"])
    return as_of - expected > STALE_CANDLE


def blockers(f):
    """Outstanding blockers derived strictly from the gathered facts. Nothing is assumed when a fact is unavailable."""
    out = []
    for s in f["streams"]:
        name = s["symbol"]
        if s["qualified"] is None:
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


def _stream_lines(f):
    out, ready, waiting = [], 0, 0
    for s in f["streams"]:
        name = MARKET_NAMES.get(s["symbol"], s["symbol"]) + f" - {s['tf'] // 60}-minute chart, {FEEDS.get(s['provider'], s['provider'])}"
        if s["qualified"] is None:
            out.append(f"- {name}: status unavailable right now.")
            continue
        fresh = _ago(f["as_of"], s["last_candle"])
        mn = market_note(s, f["as_of"])
        if s["qualified"] >= MIN_BARS:
            ready += 1
            state = f"Enough clean price history ({s['qualified']:,} bars)."
        else:
            waiting += 1
            state = f"Still building clean history: {s['qualified']:,} of {MIN_BARS:,} bars needed ({min(100, s['qualified'] * 100 // MIN_BARS)}%)."
        note = f" Latest price {fresh}." + {"stalled": " This looks stalled.", "closed": " The market is closed, so no new bars are expected yet.",
                                                                      "reopened": " The market has reopened; the first new bar is not overdue yet."}.get(mn, "")
        cl = s.get("classes") or {}
        nodata, unexpl = cl.get("PROVIDER_HAS_NO_DATA", 0), cl.get("UNEXPLAINED_MISSING", 0)
        extra = ""
        if nodata:
            extra += f" {nodata} gap{'s' if nodata != 1 else ''} where the feed itself had no prices (cannot be recovered from that feed)."
        if unexpl:
            extra += f" {unexpl} gap{'s' if unexpl != 1 else ''} we cannot explain."
        if not cl and s["unresolved"]:
            extra = f" {s['unresolved']} gap{'s' if s['unresolved'] != 1 else ''} still unresolved."
        out.append(f"- {name}: {state}{note}{extra}")
    return out, ready, waiting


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
    L.append(f"- Price data: {ready} of {ready + waiting} feeds have enough clean history to research; the rest are still collecting." if lines else "- Price data: status unavailable.")
    L.append("- The research system is running." if runner_ok else "- The research system needs a look: no recent sign of life from the research runner.")
    L.append("- Problems with data collection: " + ("none reported in the last 24 hours." if f["collection_errors_24h"] == 0 else f"{f['collection_errors_24h']} reported in the last 24 hours." if f["collection_errors_24h"] else "could not be checked."))
    L += ["", "YOUR MARKETS"] + (lines or ["- Market status unavailable."])
    L.append(f"  (Research needs at least {MIN_BARS:,} clean 5-minute bars per market. That is a minimum, not proof that a market is reliable.)")
    agg = [a for a in f["aggregation"] if a.get("compared")]
    if agg:
        ok = sum(1 for a in agg if a["mismatched"] == 0)
        L.append(f"- Cross-check of our chart building against the broker's own bars: {ok} of {len(agg)} recent checks matched exactly.")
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
        L.append(f"- Step Index new-logic family (trend, range, breakout, exhaustion, regime switch): {sr['tested']} of {REGIME_TOTAL} candidate ideas tested; latest run: {what}.")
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
    notes = {}                                   # market -> [short notes], so each market appears once
    for st_ in f["streams"]:
        name = MARKET_NAMES.get(st_["symbol"], st_["symbol"])
        tfn = f"{st_['tf'] // 60}-minute"
        if st_["qualified"] is not None and st_["qualified"] < MIN_BARS:
            notes.setdefault(name, []).append(f"{tfn} chart needs more clean history ({st_['qualified']:,} of {MIN_BARS:,})")
        if is_stale(st_, now):
            notes.setdefault(name, []).append(f"{tfn} price updates look stalled")
    for name, ns in notes.items():
        L.append(f"- {name}: " + "; ".join(ns) + ".")
    if notes:
        L.append("  History usually grows as data keeps arriving, but a new gap can set it back. Gaps where the feed had no prices cannot be filled in.")
    for x in bl:
        if x.startswith("report data unavailable"):
            L.append("- Some report figures could not be read this time: " + x.split(": ", 1)[1] + ".")
        elif not re.match(r"\w+: \d+ qualified bars", x) and "newest collector candle" not in x:
            L.append(f"- {x}")
    if not bl and not bad:
        L.append("- Nothing. No action needed from you.")
    if old_records:
        L.append("- For the record: " + ", ".join(w["id"].replace("-", " ") for w in old_records) + " has not reported for more than 2 days (an old record, kept as history; not a current outage).")
    if bad:
        L.append("- Data collection: " + ", ".join(w["id"].replace("-", " ") for w in bad) + " is not reporting normally.")
    needs_you = bool(bad) or not runner_ok or any(x.startswith("report data unavailable") or x.startswith("research runner") for x in bl)
    L += ["", "WHAT YOU NEED TO DO", "- " + ("Please look at the items marked as needing a look above." if needs_you else "Nothing today. The waiting items above are the system building history; they do not need you.")]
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
