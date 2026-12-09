"""Reproducible cTrader compile + signal-parity package.  `python -m quorum.ctrader_package OUTDIR`

C# compatibility stays UNVERIFIED until this package has been compiled and run in a real cTrader environment and the comparison PASSES.
Nothing here was compiled or executed against cTrader by Quorum.
"""
import json
import os
import sys

from . import ctrader_export as ex, step_discovery as sd

REFERENCE_FILE = os.path.join(os.path.dirname(__file__), "step_signals.py")
ASSETS = os.path.join(os.path.dirname(__file__), "ctrader_assets")
WARMUP_BARS = 200
MAX_MISMATCH_FRACTION = 0.01

CSPROJ = """<!-- UNVERIFIED project file. Package id/version and target framework must match your cTrader install. Quorum did not build this. -->
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup><TargetFramework>net6.0</TargetFramework><Nullable>disable</Nullable><AssemblyName>QuorumParity</AssemblyName></PropertyGroup>
  <ItemGroup><PackageReference Include="cTrader.Automate" Version="REPLACE_WITH_YOUR_VERSION" /></ItemGroup>
</Project>
"""

README = """# Quorum cTrader signal-parity package

STATUS: the five cBots were compiled successfully by the owner in Deriv cTrader (owner-confirmed). SIGNAL PARITY IS PENDING.
Nothing here can place an order: every build has order placement compiled out (`ExecutionVerifiedBuild = false`), "Execute orders" defaults to false, and
the bar-dump cBot contains no order calls at all. Use a DEMO account. Independent Quorum research; no advice and no profitability claim.

Two different questions are kept apart:
- SIGNAL PARITY: given identical candles, does the C# produce the same signals as Quorum's reference? This package tests that.
- BROKER-FEED IDENTITY: are Quorum's Deriv public-API candles the same as your cTrader feed? This package does NOT test that. It stays UNVERIFIED.

## What is inside
- `QuorumParity_<template>.cs` x5: the strategy cBots (they only log `SIGNAL <bar open time UTC> <Buy|Sell> ...`).
- `QuorumBarDump.cs`: a no-strategy cBot that logs every bar cTrader builds (`BAR <time> <o> <h> <l> <c>`).
- `data/step_index_m5_quorum.csv`: genuine Quorum Step Index M5 candles (see `data/PROVENANCE.json`: provider, window, gaps (none were filled), checksum).
- `data/step_index_m1format_carrier.csv`: the same candles in cTrader's "M1 bars in CSV file" layout. CARRIER ENCODING, NOT GENUINE M1 DATA: one row per M5 candle at its open minute, nothing invented for the other four minutes.
- `data/expected_signals_<template>.csv`: reference signals computed from the same candles (rows marked `warmup` are not counted).
- `compare_bars.py`, `compare_signals.py`, `step_signals.py`, `candidates.json`: plain Python 3 tools.
- `QuorumParity.csproj` (optional, UNVERIFIED), `SHA256SUMS.txt`.

## Why the server-data backtest failed (and what is supported instead)
"Cached data not available or corrupted" and "Failed to get symbol ... quotes" mean cTrader could not get history for that symbol from the broker's server in the data mode you chose. That is a broker data limitation, not a problem with the cBots. cTrader's documented alternative is a backtest data source of "M1 bars in CSV file". cTrader documents no tick or M5 CSV import, so the carrier file above is the only way to feed it these exact candles.

## Step 1: carrier check (mandatory before any signal result)
1. In cTrader open Automate, add `QuorumBarDump.cs` as a new cBot and Build it.
2. Add an instance on Step Index, M5 chart. In Backtesting settings set Data = "M1 bars in CSV file" and choose `data/step_index_m1format_carrier.csv`. Set the period to the file's window (see PROVENANCE.json). Run.
3. Save the cBot log text (the `BAR` lines) as `bardump_log.txt`.
4. `python compare_bars.py --history data/step_index_m5_quorum.csv --log bardump_log.txt`
   - `IDENTICAL`: cTrader built exactly Quorum's candles. Go to Step 2.
   - `SHIFTED`: identical after a constant time offset (cTrader read the CSV times in another time zone). Use `--offset-minutes` with that value in Step 2.
   - `PARTIAL` / `MISMATCH`, or cTrader still reports missing symbol quotes: STOP. Send the printed JSON and the log. Signal parity cannot be tested this way, and nothing is marked verified.
If cTrader refuses the file or the symbol, record the exact message; that is a result.

## Step 2: signal parity
For each template (`ema_cross`, `rsi_revert`, `donchian_break`, `band_revert`, `momentum`):
1. Run `QuorumParity_<template>` the same way (Execute orders OFF), save the log as `log_<template>.txt`.
2. `python compare_signals.py --history data/step_index_m5_quorum.csv --log log_<template>.txt --template <template> [--offset-minutes N]`
3. Exit code 0 and `"verdict": "PASS"`: after a 200-bar warm-up, signal sets differ on at most 1% of signal bars. This is signal parity on identical candles only.

## Step 3: what to send back
The JSON from compare_bars.py, the JSON from each compare_signals.py, any cTrader messages, and your cTrader version.
Known honest differences: indicator seeding and smoothing in cTrader's built-in indicators versus Pine semantics in the first bars, and population vs sample standard deviation. The first 200 bars are ignored.

## Optional: compile from the command line
Install the .NET SDK your cTrader version documents, set the `cTrader.Automate` package version in `QuorumParity.csproj`, run `dotnet build`. The owner has already compiled the five strategy cBots in cTrader; `QuorumBarDump.cs` is new and not yet compiled.
"""


def _write_data(outdir, data, cands):
    """Optional genuine-candle data set for the CSV backtest route. Never generated or filled in here: it is only written from candles the caller supplies."""
    if not data:
        return []
    from . import ctrader_data as cd
    os.makedirs(os.path.join(outdir, "data"), exist_ok=True)
    candles = data["candles"]
    prov = cd.provenance(candles, symbol=data["symbol"], provider=data["provider"], tf=data.get("tf", 300), source=data["source"], queried_at=data["queried_at"])
    files = {"data/step_index_m5_quorum.csv": cd.quorum_csv(candles), "data/step_index_m1format_carrier.csv": cd.carrier_csv(candles),
             "data/PROVENANCE.json": json.dumps(prov, indent=2) + "\n"}
    for c in cands:
        files[f"data/expected_signals_{c.template}.csv"] = cd.expected_signals_csv(candles, c, WARMUP_BARS)
    for n, text in files.items():
        with open(os.path.join(outdir, n), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    dump = ex.bar_dump_cbot()
    if not ex.has_no_order_calls(dump):
        raise RuntimeError("bar dump contains order calls")
    with open(os.path.join(outdir, "QuorumBarDump.cs"), "w", encoding="utf-8") as f:
        f.write(dump)
    return list(files) + ["QuorumBarDump.cs"]


def build(outdir, execution_verified=False, data=None):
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
    for name in ("compare_signals.py", "compare_bars.py"):
        with open(os.path.join(ASSETS, name), encoding="utf-8") as src, open(os.path.join(outdir, name), "w", encoding="utf-8") as dst:
            dst.write(src.read())
    open(os.path.join(outdir, "QuorumParity.csproj"), "w").write(CSPROJ)
    open(os.path.join(outdir, "README.md"), "w").write(README)
    names = files + ["candidates.json", "step_signals.py", "compare_signals.py", "compare_bars.py", "QuorumParity.csproj", "README.md"]
    names += _write_data(outdir, data, cands)
    import hashlib
    sums = "".join(f"{hashlib.sha256(open(os.path.join(outdir, n), 'rb').read()).hexdigest()}  {n}\n" for n in sorted(names))
    open(os.path.join(outdir, "SHA256SUMS.txt"), "w").write(sums)
    return names + ["SHA256SUMS.txt"]


def build_zip(zip_path, execution_verified=False, data=None):
    """Deterministic ZIP of the package (fixed timestamps, sorted names) so the same code always yields the same bytes."""
    import tempfile, zipfile
    with tempfile.TemporaryDirectory() as d:
        names = sorted(build(d, execution_verified, data))
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for n in names:
                zi = zipfile.ZipInfo("quorum_ctrader_parity/" + n.replace(os.sep, "/"), date_time=(2026, 12, 9, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(zi, open(os.path.join(d, n), "rb").read())
    return zip_path


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "quorum_ctrader_parity.zip"
    print(build_zip(out) if out.endswith(".zip") else "\n".join(build(out)))
