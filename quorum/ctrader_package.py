"""Reproducible cTrader compile + signal-parity package.  `python -m quorum.ctrader_package OUTDIR`

C# compatibility stays UNVERIFIED until this package has been compiled and run in a real cTrader environment and the comparison PASSES.
Nothing here was compiled or executed against cTrader by Quorum.
"""
import json
import os
import sys

from . import ctrader_export as ex, step_discovery as sd

REFERENCE_FILE = os.path.join(os.path.dirname(__file__), "step_signals.py")
WARMUP_BARS = 200
MAX_MISMATCH_FRACTION = 0.01

CSPROJ = """<!-- UNVERIFIED project file. Package id/version and target framework must match your cTrader install. Quorum did not build this. -->
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><TargetFramework>net6.0</TargetFramework><Nullable>disable</Nullable><AssemblyName>QuorumParity</AssemblyName></PropertyGroup>
  <ItemGroup><PackageReference Include="cTrader.Automate" Version="REPLACE_WITH_YOUR_VERSION" /></ItemGroup>
</Project>
"""

COMPARE = '''"""Compare cBot SIGNAL log lines with the Quorum reference on cTrader's OWN exported history.
usage: python compare_signals.py --history history.csv --log cbot_log.txt --template ema_cross
history.csv columns: time,open,high,low,close   (time = bar OPEN time, UTC, ISO like 2026-12-09T08:00:00Z; adapt the export if yours differs)
Pass criterion: after a %(warm)d-bar warm-up, the signal sets differ on at most %(frac)s of signal bars. PASS here still proves nothing about live behaviour."""
import argparse, csv, json, os, sys
from types import SimpleNamespace as C
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import step_signals as ss

WARM, FRAC = %(warm)d, %(frac)s


def load_history(path):
    out = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            out.append(C(t=r["time"], open=float(r["open"]), high=float(r["high"]), low=float(r["low"]), close=float(r["close"])))
    return out


def reference(history, cand):
    return {(history[i].t, side) for i, side in ss.signals(history, cand) if i >= WARM}


def from_log(path):
    out = set()
    for line in open(path, encoding="utf-8", errors="replace"):
        if "SIGNAL " in line:
            p = line.split("SIGNAL ", 1)[1].split()
            out.add((p[0], p[1]))
    return out


def compare(ref, got, history):
    warm_t = history[WARM].t
    got = {x for x in got if x[0] >= warm_t}
    only_ref, only_got = sorted(ref - got), sorted(got - ref)
    union = len(ref | got) or 1
    frac = (len(only_ref) + len(only_got)) / union
    return {"reference_signals": len(ref), "cbot_signals": len(got), "only_in_reference": only_ref[:20], "only_in_cbot": only_got[:20],
            "mismatch_fraction": round(frac, 6), "verdict": "PASS" if frac <= FRAC and (ref or got) else "FAIL"}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", required=True); ap.add_argument("--log", required=True); ap.add_argument("--template", required=True)
    a = ap.parse_args()
    cand = [c for c in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "candidates.json"))) if c["template"] == a.template][0]
    cand = C(template=cand["template"], params=tuple(cand["params"]), sl=cand["sl"], rr=cand["rr"])
    hist = load_history(a.history)
    # reference expects numeric bar index; bar identity is the open-time string
    res = compare(reference(hist, cand), from_log(a.log), hist)
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["verdict"] == "PASS" else 1)
''' % {"warm": WARMUP_BARS, "frac": MAX_MISMATCH_FRACTION}

README = """# Quorum cTrader compile and signal-parity package

STATUS: C# compatibility is UNVERIFIED. Quorum did not compile or run any of this.

1. Open a cTrader Automate project (or use `dotnet build` with `QuorumParity.csproj` after setting the cTrader.Automate version).
2. Add the generated `QuorumParity_<template>.cs` files. Compile errors are results: record them, do not patch silently.
3. On a DEMO account, run each cBot in a cTrader backtest over the same period with `Execute orders` left false. The bots only log `SIGNAL <bar open time> <Buy|Sell> ...` lines.
4. Export the same period's bar history from cTrader (time,open,high,low,close, UTC) and save the cBot log lines.
5. `python compare_signals.py --history history.csv --log log.txt --template ema_cross` (repeat per template). Exit code 0 means PASS by the criterion in the script.
6. Only when every template compiles and PASSes may the owner record the result. Until then nothing is marked verified.

Known reasons for honest differences: indicator seeding and smoothing in cTrader's built-in indicators versus Pine semantics (the first bars of every series), and population vs sample standard deviation. Bars before the warm-up are ignored.
Builds are generated with order placement compiled OUT (`ExecutionVerifiedBuild = false`); the Execute-orders parameter cannot enable it.
"""


def build(outdir, execution_verified=False):
    os.makedirs(outdir, exist_ok=True)
    cands, seen = [], set()
    for c in sd.pool():
        if c.template not in seen:
            seen.add(c.template)
            cands.append(c)
    files = []
    for c in cands:
        code = ex.cbot(c, execution_verified, cls=f"QuorumParity_{c.template}")
        bad = ex.structural_check(code)
        if bad:
            raise RuntimeError(f"generator produced unsafe code for {c.template}: {bad}")
        name = f"QuorumParity_{c.template}.cs"
        open(os.path.join(outdir, name), "w", encoding="utf-8").write(code)
        files.append(name)
    meta = [{"template": c.template, "params": list(c.params), "sl": c.sl, "rr": c.rr, "floor": c.floor} for c in cands]
    open(os.path.join(outdir, "candidates.json"), "w").write(json.dumps(meta, indent=2))
    open(os.path.join(outdir, "step_signals.py"), "w").write(open(REFERENCE_FILE, encoding="utf-8").read())
    open(os.path.join(outdir, "compare_signals.py"), "w").write(COMPARE)
    open(os.path.join(outdir, "QuorumParity.csproj"), "w").write(CSPROJ)
    open(os.path.join(outdir, "README.md"), "w").write(README)
    return files + ["candidates.json", "step_signals.py", "compare_signals.py", "QuorumParity.csproj", "README.md"]


if __name__ == "__main__":
    print("\n".join(build(sys.argv[1] if len(sys.argv) > 1 else "ctrader_parity_package")))
