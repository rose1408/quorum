"""Production side-effect check for merges: what does the research runner create in D1 on START, at BASE versus HEAD?
usage: python3 tools/runner_init_delta.py BASE_REF HEAD_REF [--json OUT]
Builds both revisions in temporary folders, starts the runner against an in-memory SQLite stand-in for D1, and lists objects (tables, indexes,
triggers) that HEAD creates, removes or defines differently, plus any non-DDL statement run at start. Exit 0 = no schema change at runner start;
exit 1 = a change a merge would put into production at the next runner restart (record it in the merge readiness check before merging).
Standard library only; reads git history, touches no network and no production system."""
import json, re, sqlite3, subprocess, sys, tempfile, os

PROBE = r'''
import sys, sqlite3, json, re
sys.path.insert(0, sys.argv[1])
import quorum.lab_runner as M
R = [v for k, v in vars(M).items() if isinstance(v, type) and k.endswith("Runner") and v.__module__ == M.__name__][0]
class B:
    def __init__(s): s.db = sqlite3.connect(":memory:", isolation_level=None); s.stmts = []
    def query(s, sql, params=()):
        s.stmts.append(sql.strip().split("\n")[0][:80])
        try: cur = s.db.execute(sql, tuple(params))
        except sqlite3.ProgrammingError: s.db.executescript(sql); return []
        cols = [d[0] for d in cur.description] if cur.description else []
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    execute = query
b = B(); R(b, "probe")
objs = {t + "|" + n: re.sub(r"\s+", " ", q or "") for t, n, q in b.db.execute("select type,name,sql from sqlite_master where name not like 'sqlite_%'")}
dml = [x for x in b.stmts if re.match(r"(INSERT|UPDATE|DELETE|REPLACE)", x, re.I)]
print(json.dumps({"objects": objs, "dml": dml}))
'''

def build(ref, tmp):
    d = os.path.join(tmp, re.sub(r"\W", "_", ref)); os.makedirs(d, exist_ok=True)
    tar = subprocess.run(["git", "archive", ref, "quorum", "cloud"], check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", d], input=tar, check=True)
    out = subprocess.run([sys.executable, "-I", "-c", PROBE, d], check=True, capture_output=True, text=True, cwd=d).stdout
    return json.loads(out)

def main(argv):
    if len(argv) < 2: print(__doc__); return 2
    with tempfile.TemporaryDirectory() as tmp:
        a, b = build(argv[0], tmp), build(argv[1], tmp)
    oa, ob = a["objects"], b["objects"]
    res = {"added": sorted(set(ob) - set(oa)), "removed": sorted(set(oa) - set(ob)),
           "changed": sorted(k for k in set(oa) & set(ob) if oa[k] != ob[k]), "dml_at_start_head": b["dml"]}
    if "--json" in argv: json.dump(res, open(argv[argv.index("--json") + 1], "w"), indent=1)
    for k in ("added", "removed", "changed"):
        print(k.upper(), len(res[k])); [print("  ", x) for x in res[k]]
    print("NON-DDL STATEMENTS AT START (head):", res["dml_at_start_head"])
    dirty = any(res[k] for k in ("added", "removed", "changed")) or bool(b["dml"])
    print("RESULT:", "SCHEMA/DATA CHANGE AT RUNNER START: assess before merging" if dirty else "no schema or data change at runner start")
    return 1 if dirty else 0

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
