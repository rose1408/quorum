"""Daily research report (private email, DAILY_RESEARCH_REPORT outbox kind).

Built only from facts already stored in D1. Every query is bounded and individually guarded: a missing table or a failed
query shows as "unavailable" in the report, never as a healthy-looking zero. The report is sent every day, including days
with no research and no qualified strategy, and it states that plainly. It is not a trading instruction and never contains
secrets, addresses, source code or strategy settings.

Schedule: 08:00 Philippine time (UTC+8) is 00:00 UTC, so the report for PHT date D is enqueued by the first ALERT_CHECK on
or after 00:00 UTC of D. The dedupe key is the date, so a restart, a second runner or a retry can never create a second one.
"""
from __future__ import annotations
import datetime, json

from . import lab_outbox

KIND = "DAILY_RESEARCH_REPORT"
PHT = datetime.timezone(datetime.timedelta(hours=8))
MIN_BARS = 1000
STALE_HEARTBEAT = 900            # same rule as the dashboard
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
                             "reason": rep and rep.get("reason"), "gaps": rep and rep.get("gap_total"), "unresolved": rep and rep.get("unresolved_total")})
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


def blockers(f):
    """Outstanding blockers derived strictly from the gathered facts. Nothing is assumed when a fact is unavailable."""
    out = []
    for s in f["streams"]:
        name = s["symbol"]
        if s["qualified"] is None:
            out.append(f"{name}: qualification status unavailable")
        elif s["qualified"] < MIN_BARS:
            out.append(f"{name}: {s['qualified']} qualified bars, research needs at least {MIN_BARS} (a minimum, not proof of reliability)")
        if s["last_candle"] is not None and f["as_of"] - s["last_candle"] > STALE_CANDLE:
            out.append(f"{name}: newest collector candle is {_ts(s['last_candle'])}, which is stale")
    runner = [w for w in f["workers"] if w["id"] == "lab-runner"]
    if not runner:
        out.append("research runner: no heartbeat recorded")
    elif runner[0]["status"] == "STOPPED" or runner[0]["age"] > STALE_HEARTBEAT:
        out.append(f"research runner: last heartbeat {runner[0]['age']} s ago ({runner[0]['status']})")
    if f["unavailable"]:
        out.append("report data unavailable for: " + ", ".join(sorted(set(f["unavailable"]))))
    return out


def render(f):
    L = [f"Quorum daily research report - {report_day(f['as_of'])} (due 08:00 Philippine time; generated {_ts(f['as_of'])})",
         "Independent Quorum research. Advisory and paper only; orders are disabled.", "", "1. MARKET DATA"]
    for s in f["streams"]:
        if s["qualified"] is None:
            L.append(f"- {s['symbol']}: quality status unavailable; newest candle {_ts(s['last_candle'])}")
            continue
        L.append(f"- {s['symbol']} (M{s['tf'] // 60}): newest candle {_ts(s['last_candle'])}; {s['bars']} bars stored, {s['qualified']} qualified; "
                 f"verdict {s['verdict']}; gaps {s['gaps']}, unresolved {s['unresolved']}" + (f"; reason {s['reason']}" if s["reason"] else ""))
    for a in f["aggregation"]:
        L.append(f"- M5-to-native cross-check {a['key']}: {a['identical']} of {a['compared']} comparable bars identical, {a['mismatched']} mismatched, {a['incomplete']} buckets not buildable (not filled)")
    L += ["", "2. RESEARCH (last 24 h)"]
    if f["round_outcomes"]:
        L.append("- research rounds by outcome: " + ", ".join(f"{k} {v}" for k, v in sorted(f["round_outcomes"].items())))
    else:
        L.append("- no research round completed (nothing met the data and strategy requirements)")
    exp = f["experiments"]
    L.append("- experiments recorded: " + (", ".join(f"{e['kind']}/{e['outcome']} {e['n']}" for e in exp) if exp else "none"))
    L.append(f"- strategies registered: {f['strategies']}; by latest stage: " + (", ".join(f"{k} {v}" for k, v in sorted(f["stages"].items())) or "none"))
    L.append("- rejected in the last 24 h: " + (", ".join(f"{r['reason']} {r['n']}" for r in f["rejections_24h"]) or "none") + f" (all-time rejections: {f['rejections_total']})")
    d, e = f["discovery"], f["step_index_evidence"]
    L.append(f"- Step Index original discovery: {d['candidates_tested']} candidates tested so far, {d['holdout_looks']} holdout looks; execution assumptions "
             + ("PROVISIONAL (owner-screenshot specification recorded; account-specific verification outstanding, so no discovery or demo alert can be sent)" if e.get("UNVERIFIED") and not e.get("VERIFIED")
                else "see evidence table" if e else "NOT RECORDED"))
    L += ["", "3. PROSPECTIVE PAPER TESTING",
          "- watches: " + (", ".join(f"{k} {v}" for k, v in sorted(f["paper_watches"].items())) or "none") + f"; paper trades recorded: {f['paper_trades']}"]
    L += ["", "4. INFRASTRUCTURE"]
    for w in f["workers"]:
        L.append(f"- {w['id']}: {w['status']}, heartbeat {w['age']} s ago")
    if not f["workers"]:
        L.append("- no worker heartbeats available")
    L.append(f"- collector errors in the last 24 h: {f['collection_errors_24h']}")
    d = f["d1_today"]
    L.append("- D1 rows counted by Quorum today (UTC, so far): " + (", ".join(f"{k} read {v['read']} / written {v['written']}" for k, v in sorted(d.items())) or "none recorded")
             + ("; yesterday read " + str(f["d1_yesterday"]["read"]) + " / written " + str(f["d1_yesterday"]["written"]) if f["d1_yesterday"] else ""))
    L.append("- This counts only Quorum's own usage. The D1 free allowance is shared by the whole account and other applications also consume it; Quorum cannot reserve capacity.")
    L.append("- notifications in the last 24 h: " + (", ".join(f"{o['kind']}/{o['status']} {o['n']}" for o in f["outbox_24h"]) or "none"))
    bl = blockers(f)
    L += ["", "5. OUTSTANDING BLOCKERS"] + ([f"- {x}" for x in bl] if bl else ["- none recorded by the checks above"])
    L += ["", "Discovery alerts are sent separately and only when every supervised demo-eligibility gate is met. Most days nothing qualifies; that is the filters working."]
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
