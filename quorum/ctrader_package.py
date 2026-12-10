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
- `QuorumSignalHarness.cs`: signal-only harness. It embeds the genuine candles and computes the five rules in C# itself. It needs NO backtest data, so it works even when every server-data option fails.
- `data/scope.json`: declares the 993 original candles under test and the 159 genuine run-out bars after them.
- `data/step_index_m5_quorum.csv`: genuine Quorum Step Index M5 candles (993 in scope + 159 run-out) (see `data/PROVENANCE.json`: provider, window, gaps (none were filled), checksum).
- `data/step_index_m1format_carrier.csv`: the same candles in cTrader's "M1 bars in CSV file" layout. CARRIER ENCODING, NOT GENUINE M1 DATA: one row per M5 candle at its open minute, nothing invented for the other four minutes.
- `data/expected_signals_<template>.csv`: reference signals computed from the same candles (rows marked `warmup` are not counted).
- `compare_bars.py`, `compare_signals.py`, `step_signals.py`, `candidates.json`: plain Python 3 tools.
- `QuorumParity.csproj` (optional, UNVERIFIED), `SHA256SUMS.txt`.

## What your cTrader reported (owner-observed, preserved as evidence)
Your installed cTrader lists these backtest data sources: M1 bars from server (opening prices), M1 bars from CSV file (opening prices), Tick data from server (accurate), M5 bars from server (opening prices), Tick data from CSV file. Generic public documentation lists fewer options, so your own list is treated as authoritative.
Tick data from server, M1 bars from server and M5 bars from server all failed with the same cached-data / missing-symbol-quotes errors. That is a broker-history limitation, not a problem with the cBots.
The CSV layout is publicly documented ONLY for "M1 bars in CSV file" (`Date,Time,Open,High,Low,Close,Volume`, comma separated, no quotation marks, no space after commas). The layout of "Tick data from CSV file" is NOT documented in any source Quorum could find, so Quorum does not guess it. Genuine Step Index ticks or M1 candles are not held by Quorum (only M5), so nothing tick-level can be produced without inventing data. When you pick "Tick data from CSV file" cTrader may show the format it expects; if it does, send that text and Quorum will only convert real tick data you obtain from an authorised source.

## Seven separate verifications (passing one never marks another verified)
| Verification | Status |
|---|---|
| 1. C# compilation (five strategy cBots, harness, QuorumBarDump) | OWNER-CONFIRMED (the OnStop `FINAL` line of the updated BarDump has not been reported; the run-out bars made it unnecessary) |
| 2. Candle reconstruction | VERIFIED for this dataset (owner-reported, Dec 10): 993/993 original + 159/159 run-out = 1,152/1,152 exact, offset 0 minutes. First run was 992/993 (terminal bar not logged); preserved as evidence |
| 3a. C# signal-only logic parity (harness) | VERIFIED (owner-reported): 859/859 signals after the 200-bar warm-up, mismatch 0.0 |
| 3b. Native cTrader signal parity (five cBots, built-in indicators, cTrader-built bars) | VERIFIED for this dataset and these five parameter sets (owner-reported): EMA 49/49, RSI 16/16, Donchian 103/103, Band 220/220, Momentum 471/471 = 859/859, mismatch 0% |
| 4. Native runtime compatibility | Demonstrated only as above (compile + run + signal logging, ExecuteOrders=False); order placement was never exercised |
| 5. Broker-feed identity (Deriv public candles vs your cTrader feed) | UNVERIFIED. Parity on identical candles says nothing about the feeds |
| 6. SL/TP numerical parity, execution accuracy (volume step, swap, spread, margin) | UNVERIFIED / PROVISIONAL; owner items open |
| 7. Profitability and supervised-demo eligibility | NOT ESTABLISHED / NOT ELIGIBLE: no strategy has passed the research gates |
Scope: only the 993 original candles plus 159 run-out candles in this package, the five parameter sets in `candidates.json`, and a 200-bar warm-up exclusion. Any other dataset or parameter set needs its own comparison.

## Step 1: carrier check (mandatory before any native signal result)
Result so far (owner, first dataset of 993 bars): 992 of 993 candles matched exactly at offset 0 minutes; the last bar (2026-12-09T10:40Z) was not logged. Reason: `OnBar` logs the bar that just closed, so the last bar of a backtest has no successor and is never logged. This is preserved as evidence. It is NOT treated as a pass: the missing bar stays unverified until it is shown.
This package fixes that WITHOUT inventing a candle:
- `data/step_index_m1format_carrier.csv` now holds the original 993 candles (the scope, declared in `data/scope.json`) followed by 159 more GENUINE Quorum candles (2026-12-09T10:45Z to 23:55Z). Those run-out bars exist only so cTrader opens a successor bar after 10:40. They are reported separately and are not required.
- `QuorumBarDump.cs` is updated: it still logs `BAR` lines and now also prints a `FINAL` line from `OnStop`. A `FINAL` line counts only if it equals the supplied candle exactly; it is a snapshot, not proof of completeness, and whether `OnStop` can read the bar in your build is itself untested.
Steps:
1. Automate: open `QuorumBarDump`, paste the new `QuorumBarDump.cs` over it, Build.
2. New instance on Step Index, M5 chart. Backtesting: Data = "M1 bars in CSV file", choose `data/step_index_m1format_carrier.csv`. Start 2026-12-06, end 2026-12-09 (the file ends 2026-12-09 23:55). Run.
3. Copy the whole cBot log text into `bardump_log.txt`.
4. `python compare_bars.py --history data/step_index_m5_quorum.csv --log bardump_log.txt` (it finds `data/scope.json` by itself).
   - `IDENTICAL`: all 993 original candles reconstructed exactly (run-out bars are listed separately). Go to Step 2.
   - `SHIFTED`: identical after a constant offset (use `--offset-minutes` in Step 2). Any other verdict: STOP and send the JSON and the log.
5. If the log still ends before 2026-12-09T23:50Z, tell me the last `BAR` and any `FINAL` line; do not shorten the end date.
If cTrader refuses the file or symbol, record the exact message; that is a result.

## Step 2: native cTrader signal parity (the five strategy cBots, built-in indicators)
This is a different question from the harness result. The cBots use cTrader's own indicators on bars cTrader built, so Step 1 must be IDENTICAL first.
For each template (`ema_cross`, `rsi_revert`, `donchian_break`, `band_revert`, `momentum`), using the SAME data source and dates as Step 1:
1. Run `QuorumParity_<template>` (Execute orders OFF), copy the log to `log_<template>.txt`.
2. `python compare_signals.py --history data/step_index_m5_quorum.csv --log log_<template>.txt --template <template>`
3. `"verdict": "PASS"` means the signal sets differ on at most 1% after a 200-bar warm-up, inside the declared scope. Differences are expected only from indicator seeding in the first bars; send any FAIL with its `only_in_reference` / `only_in_cbot` lists, unedited.
Do all five. One PASS never marks another strategy verified.

## Alternative B: signal-only harness (works without any backtest data)
This tests the C# strategy logic on the exact genuine candles. It does NOT test cTrader's data handling, cTrader's built-in indicators, or the broker feed, so it proves less than Steps 1 and 2 and never replaces them.
1. Automate > New cBot > paste `QuorumSignalHarness.cs` > Build. Start ONE instance on any chart of a DEMO account (the symbol does not matter; it uses only its embedded candles). It prints `HARNESS ...` and tagged `[template] SIGNAL ...` lines, then stops itself.
2. Save the log text as `harness_log.txt`, then for each template:
   `python compare_signals.py --history data/step_index_m5_quorum.csv --log harness_log.txt --template ema_cross --tag ema_cross`
3. PASS means the C# maths reproduces the Python reference on identical candles (verification 3, logic only).

## Troubleshooting
- Build errors: send the first error line exactly. The five strategy cBots already compiled for you; only the two new files are untested.
- "Invalid date at line": the CSV must have no header, no quotation marks and no space after commas. Do not open and re-save it in Excel.
- Dates look shifted in the log: run `compare_bars.py`; a constant `SHIFTED` offset means cTrader read the CSV in another time zone (cTrader logs a "CSV time zone" line at the start of a CSV backtest).
- Errors mentioning cached data or symbol quotes: that is the broker server history. Use the CSV data source, or Alternative B.
- The log is empty: confirm the instance is running (Automate shows it), then copy the whole log, not a screenshot.
- Python not installed: install Python 3 from python.org and run the commands from the folder that contains `compare_bars.py`.
- Checksums: `SHA256SUMS.txt` lists every file; a changed file means the package was edited after it was made.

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
    scope_bars = data.get("scope_bars") or len(candles)
    prov = cd.provenance(candles, symbol=data["symbol"], provider=data["provider"], tf=data.get("tf", 300), source=data["source"], queried_at=data["queried_at"])
    files = {"data/step_index_m5_quorum.csv": cd.quorum_csv(candles), "data/step_index_m1format_carrier.csv": cd.carrier_csv(candles),
             "data/PROVENANCE.json": json.dumps(prov, indent=2) + "\n",
             "data/scope.json": json.dumps(cd.scope_json(candles, scope_bars), indent=2) + "\n"}
    for c in cands:
        files[f"data/expected_signals_{c.template}.csv"] = cd.expected_signals_csv(candles, c, WARMUP_BARS, scope_bars)
    for n, text in files.items():
        with open(os.path.join(outdir, n), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    dump = ex.bar_dump_cbot()
    if not ex.has_no_order_calls(dump):
        raise RuntimeError("bar dump contains order calls")
    with open(os.path.join(outdir, "QuorumBarDump.cs"), "w", encoding="utf-8") as f:
        f.write(dump)
    harness = ex.signal_harness_cbot(candles[:scope_bars], cands)  # the harness embeds ONLY the original scope, so its verified result is unchanged
    if not ex.has_no_order_calls(harness) or ex.structural_check(harness):
        raise RuntimeError("signal harness failed its safety lint")
    with open(os.path.join(outdir, "QuorumSignalHarness.cs"), "w", encoding="utf-8") as f:
        f.write(harness)
    return list(files) + ["QuorumBarDump.cs", "QuorumSignalHarness.cs"]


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
