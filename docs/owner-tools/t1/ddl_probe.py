"""T1B step 6b: DDL metadata experiment on the THROWAWAY database only, using the production runner's own request code.
Run from the root of a checkout of github.com/rose1408/quorum (public). Needs Python 3.10+, standard library only, and CF_API_TOKEN (D1 edit on the throwaway account scope) in the environment.
  python ddl_probe.py <accountId> <throwawayDatabaseUuid> <stage>
stages (run in this order, checking out the stated revision before the two ledger stages):
  baseline   read-only: database info and sqlite_master counts
  table      CREATE TABLE IF NOT EXISTS probe_pre ... (first time), then the same statement again (no-op)
  ledger     the production mechanism: ResearchLedger(D1Connection(RestD1(...))) , then the same again (no-op). Run once at revision 8f7f6c1 (before #113: the pre-governance set), then once at 3d425b5 (adds the 11 governance objects)
  row        one dummy INSERT into rl_identity
Each REST call prints UTC time, statement count, and the meta fields changed_db, changes, rows_written, size_after. It refuses any database whose name is not exactly quorum-deploy-test-db or whose UUID is the production one, and never prints the token."""
import json, os, sys, time, subprocess, urllib.request, datetime
PROD = {"f1aabc02-5767-4b88-be14-25677092e369"}
NAME = "quorum-deploy-test-db"
if len(sys.argv) != 4 or sys.argv[3] not in ("baseline", "table", "ledger", "row"):
    sys.exit(__doc__)
acct, dbid, stage = sys.argv[1:]
tok = os.environ.get("CF_API_TOKEN") or sys.exit("set CF_API_TOKEN first")
if dbid.lower() in PROD: sys.exit("STOP: that is the production database")
base = f"https://api.cloudflare.com/client/v4/accounts/{acct}/d1/database/{dbid}"
def get_info():
    r = urllib.request.Request(base, headers={"Authorization": "Bearer " + tok})
    return json.loads(urllib.request.urlopen(r, timeout=30).read())["result"]
info = get_info()
if info.get("name") != NAME:
    sys.exit(f"STOP: database name is {info.get('name')!r}, expected exactly {NAME!r}")
if not info.get("uuid") or info.get("uuid") != dbid:   # the response MUST carry the uuid and it MUST equal the one you supplied; no fallback
    sys.exit(f"STOP: the API returned uuid {info.get('uuid')!r}, which is missing or differs from the supplied {dbid!r}")
if stage != "baseline":   # a write stage needs the owner to type the exact name and the first 8 characters of the UUID noted in the notes
    typed = input(f"Type exactly  USE {NAME} {dbid[:8]}  to continue (anything else aborts): ").strip()
    if typed != f"USE {NAME} {dbid[:8]}": sys.exit("STOP: not confirmed; nothing was changed")
print("database verified:", info["name"], info["uuid"], "file_size", info.get("file_size"), "num_tables", info.get("num_tables"))
log = []
def git(*a):
    try: return subprocess.run(["git", *a], capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception: return None
rev = {"head": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--untracked-files=no")), "describe": git("describe", "--always", "--dirty")}
print("git revision:", json.dumps(rev))
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
def opener(req, timeout=30):
    resp = urllib.request.urlopen(req, timeout=timeout)
    body = resp.read()
    j = json.loads(body); res = j.get("result", [{}])[0]; m = res.get("meta", {})
    sql = json.loads(req.data)["sql"]
    try:
        from quorum.d1 import split_script   # the repository's own splitter: respects quotes and CREATE TRIGGER ... BEGIN ... END bodies
        nstmt = len(split_script(sql))
    except Exception:
        nstmt = None                          # unavailable, never guessed
    row = {"utc": now(), "statements": nstmt, "statement_count_method": "quorum.d1.split_script" if nstmt is not None else "unavailable",
           **{k: m.get(k) for k in ("changed_db", "changes", "rows_written", "rows_read", "size_after")}, "sql_head": " ".join(sql.split())[:70], "returned": res.get("results", [])[:5]}
    log.append(row); print(json.dumps(row))
    class R:  # the same interface RestD1 reads from urlopen
        def __enter__(s): return s
        def __exit__(s, *a): return False
        def read(s): return body
    return R()
sys.path.insert(0, os.getcwd())
from quorum.d1 import RestD1, D1Connection
backend = RestD1(acct, dbid, tok, opener=opener)
baseline = {}
if stage == "baseline":
    baseline["catalogue_count"] = backend.query("SELECT count(*) AS n FROM sqlite_master", ())
    for p in ("PRAGMA page_size", "PRAGMA page_count"):
        try: baseline[p] = {"status": "returned", "rows": backend.query(p, ())}
        except Exception as e:
            baseline[p] = {"status": "REFUSED", "error": f"{type(e).__name__}: {e}"[:200]}; print(p, "REFUSED:", baseline[p]["error"])
elif stage == "table":
    s = "CREATE TABLE IF NOT EXISTS probe_pre(seq INTEGER PRIMARY KEY AUTOINCREMENT, a TEXT UNIQUE)"
    backend.query(s, ()); backend.query(s, ())
elif stage == "ledger":
    from quorum.research_ledger import ResearchLedger
    for _ in (1, 2):
        c = D1Connection(backend); ResearchLedger(c); c.commit()
elif stage == "row":
    backend.query("INSERT INTO rl_identity(artifact_id,engine,fp_version,semantic_fp,source_sha256,lineage_root,relation,linked_to,at) VALUES('t1b-dummy','probe','v',NULL,'s','t1b-dummy','NEW',NULL,1)", ())
print("database after:", {k: get_info().get(k) for k in ("file_size", "num_tables")})
json.dump({"stage": stage, "recorded_utc": now(), "git": rev, "database": {"name": info["name"], "uuid": info["uuid"]}, "baseline": baseline or None, "database_info_after": get_info(), "calls": log}, open(f"ddl_probe_{stage}_{int(time.time())}.json", "w"), indent=1)
