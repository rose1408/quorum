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

STATUS: C# compatibility is UNVERIFIED. Quorum did not compile or run any of this. Nothing in this package can place an order:
every build has order placement compiled out (`ExecutionVerifiedBuild = false`) and the "Execute orders" parameter defaults to false.
Use a DEMO account only. This is independent Quorum research, not advice, and makes no profitability claim.

## What is inside
- `QuorumParity_<template>.cs` x5: one cBot per strategy template. They only log lines such as `SIGNAL 2026-12-09T08:00:00Z Buy slPips=.. tpPips=..`.
- `candidates.json`, `step_signals.py`, `compare_signals.py`: the comparison tool (plain Python 3, no installs).
- `QuorumParity.csproj`: optional command-line build file (UNVERIFIED; package id and version depend on your cTrader install).
- `SHA256SUMS.txt`: checksums of every file, to detect accidental edits.

## A. Compile in cTrader (recommended)
1. Open cTrader (desktop) and sign in to a DEMO account. Open the Automate tab.
2. Click New cBot, name it exactly like the file (for example `QuorumParity_ema_cross`), and replace the generated code with the file's contents.
3. Click Build. Copy any compiler messages exactly. A compile error is a valid result: record it and send it back. Do not hand-patch the file.
4. Repeat for all five files. Unreachable-code warnings after the verification gate are expected.

## B. Compile from the command line (optional)
1. Install the .NET SDK that your cTrader version documents.
2. Edit `QuorumParity.csproj`: set the `cTrader.Automate` package version to the one matching your cTrader.
3. `dotnet build` in this folder. Record the result either way.

## C. Collect signals
1. In Automate, add an instance of each cBot on the Step Index symbol, M5 chart. Leave "Execute orders" OFF (false).
2. Run it in backtesting over a period of a few days to a few weeks, then open the cBot's Log tab and save the text.
3. Export the same period's M5 history from cTrader as CSV with columns `time,open,high,low,close`. Times must be bar OPEN times in UTC like `2026-12-09T08:00:00Z`. If cTrader's export differs, reformat it; do not edit prices.

## D. Compare
`python compare_signals.py --history history.csv --log log.txt --template ema_cross`
Repeat for `rsi_revert`, `donchian_break`, `band_revert` and `momentum`. Exit code 0 and `"verdict": "PASS"` means the signal sets differ on at most 1% of signal bars after a 200-bar warm-up. A PASS still does not make a strategy tradable.

## E. What to send back
For each template: the compiler output (or "clean"), the JSON printed by the comparison, and your cTrader version. Until all five compile and PASS, nothing is marked verified.

Known honest differences: cTrader's built-in indicators seed and smooth differently from Pine in the first bars of every series, and standard deviation may be population or sample. Bars before the warm-up are ignored.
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
    names = files + ["candidates.json", "step_signals.py", "compare_signals.py", "QuorumParity.csproj", "README.md"]
    import hashlib
    sums = "".join(f"{hashlib.sha256(open(os.path.join(outdir, n), 'rb').read()).hexdigest()}  {n}\n" for n in sorted(names))
    open(os.path.join(outdir, "SHA256SUMS.txt"), "w").write(sums)
    return names + ["SHA256SUMS.txt"]


def build_zip(zip_path, execution_verified=False):
    """Deterministic ZIP of the package (fixed timestamps, sorted names) so the same code always yields the same bytes."""
    import tempfile, zipfile
    with tempfile.TemporaryDirectory() as d:
        names = sorted(build(d, execution_verified))
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for n in names:
                zi = zipfile.ZipInfo("quorum_ctrader_parity/" + n, date_time=(2026, 12, 9, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(zi, open(os.path.join(d, n), "rb").read())
    return zip_path


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "quorum_ctrader_parity.zip"
    print(build_zip(out) if out.endswith(".zip") else "\n".join(build(out)))
