"""Owner-ready Step Index verification package. `python -m quorum.ctrader_verify_package OUT.zip`
Three read-only cBots plus the plain-Python comparison tools. Nothing here was compiled or run against cTrader by Quorum."""
import hashlib
import os
import sys
import tempfile
import zipfile

from . import ctrader_verify as v

ASSETS = os.path.join(os.path.dirname(__file__), "ctrader_assets")
TOOLS = ("compare_feed.py", "summarise_spread.py")

README = """# Quorum Step Index verification package (read-only)

STATUS: the three cBots below are UNCOMPILED_UNVERIFIED. Quorum has no cTrader or .NET here, so they have never been built. If one fails to compile, send the exact error text; nothing else is needed.
Safety: none of these places an order, changes a position or touches your account. They are built with "AccessRights = None" (no files, no internet). They only print text to the cBot log.
Use your DEMO account. Independent Quorum research; no advice; no profitability claim.

These utilities collect evidence for items that are still open. Collecting evidence does not verify anything by itself; you decide what to report back.

## What is inside
| File | What it does |
|---|---|
| `QuorumStepIndexSpec.cs` | Reads the symbol's specification from your running terminal: digits, pip size, tick size and value, lot size, volume min/max/step, swap settings, leverage, and estimated margin. Prints `SPEC ...` lines, then stops itself. |
| `QuorumSpreadMonitor.cs` | Records timestamped bid, ask and spread from the LIVE demo feed. Prints `SPREADOBS` lines and a `SPREADSUMMARY` (min, median, mean, P95, P99, max, duration, sample count). Refuses to run in a backtest. |
| `QuorumFeedExport.cs` | Exports cTrader's own M5 closed candles (UTC bar-open times) as `FEEDBAR` lines. It does NOT use the Quorum carrier CSV. |
| `compare_feed.py` | Compares the `FEEDBAR` log with Deriv public API candles: exact OHLC matches, missing candles, timestamp offset, price differences. |
| `summarise_spread.py` | Recomputes the spread statistics from the `SPREADOBS` lines, as a cross-check of the cBot's numbers. |
| `SHA256SUMS.txt` | A checksum for each file. |

## Part A. Compile the three cBots (about 10 minutes, once)
1. Open Deriv cTrader and go to the **Algo** tab (the robot icon).
2. Under **cBots**, click **New**. Name it `QuorumStepIndexSpec`, choose **Blank**, and click **Create**.
3. In the code editor press **Ctrl+A**, delete everything, and paste the full contents of `QuorumStepIndexSpec.cs` (open the file in Notepad). Press **Ctrl+B** (Build).
4. Look at the build message at the bottom. "Build succeeded" is what you want. If you see an error, copy the exact text and send it.
5. Repeat steps 2 to 4 for `QuorumSpreadMonitor` and `QuorumFeedExport`.

## Part B. Run QuorumStepIndexSpec (about 2 minutes)
1. Open a **Step Index** chart on your DEMO account (any timeframe).
2. In the Algo tab, find `QuorumStepIndexSpec` and add an instance to that chart. Leave the parameters at their defaults (symbol blank, lots 0.1). Press **Start**.
3. Open the instance's **Log** tab. Select all lines starting with `SPEC`, copy them, and paste them into a text file named `spec_log.txt`.
4. It stops by itself. Lines that say "unavailable" mean this cTrader version does not expose that value; that is useful information, not an error.
Notes: the volume step shown is what YOUR terminal reports; Deriv support did not confirm it from published documents. The margin lines are an estimate from the terminal and from the formula `units x ask / leverage`, so you can see whether they agree.

## Part C. Run QuorumSpreadMonitor (let it run as long as you can)
1. On the same demo Step Index chart add `QuorumSpreadMonitor` and press **Start**. Leave the defaults.
2. Keep cTrader open and the computer awake. Step Index trades around the clock, so a full 24 hours (and later a full week) is the useful target; a few minutes is only a smoke test.
3. It keeps an exact count of every spread value it sees (a small histogram), so nothing is dropped or truncated however long it runs, and memory use stays tiny. By default the log prints a `SPREADOBS` line when the spread changes and at least once a minute (about 1,500 lines a day). Turn "Print every tick" on only for short runs.
4. Every 10 minutes it prints a `SPREADSUMMARY kind=INTERIM` line and `SPREADHIST` lines for everything seen so far. If cTrader or the computer stops unexpectedly, the latest INTERIM block is still a complete record up to then. When you stop it, it prints `kind=FINAL`.
5. Copy the whole log into `spread_log.txt`. If the Log tab is too slow or cuts old lines, copy periodically; the most recent SPREADSUMMARY and its SPREADHIST lines are all that is needed for the distribution.
6. Cross-check: `python summarise_spread.py --log spread_log.txt` recomputes the statistics from the latest SPREADHIST block.
`max_gap_seconds` in the summary shows the longest pause between ticks, so a feed disconnection is visible instead of hidden.
What this is: a LIVE OBSERVATION of your demo feed over the time window it ran. It is not the historical spread distribution; Deriv support said no historical bid/ask distribution is published.

## Part D. Run QuorumFeedExport and compare with the Deriv public API
1. Add `QuorumFeedExport` to the demo Step Index chart. Leave "Closed M5 candles to export" at 2000 (about 7 days) or lower it if cTrader has less history. Press **Start**.
2. It prints `FEEDINFO` and `FEEDBAR` lines and then stops itself. Copy every line containing `FEEDBAR` or `FEEDINFO` into `feed_log.txt`. The first and last FEEDBAR times tell you the window.
3. Get the Deriv public API candles for the SAME window. In the Deriv API playground (developers.deriv.com) send a `ticks_history` request with `"style": "candles"`, `"granularity": 300`, `"end": "latest"` and a `"count"` of about 2500, using the symbol that the `active_symbols` call shows for Step Index. Quorum's research used the identifier `stpRNG`. If `active_symbols` shows a different identifier, write it down: that is itself evidence. Save the reply as `deriv_candles.json`.
4. Run: `python compare_feed.py --ctrader feed_log.txt --api deriv_candles.json --api-symbol stpRNG`
5. Send back the JSON it prints, plus the first lines of `FEEDINFO`. If you cannot run Python, send `feed_log.txt` and `deriv_candles.json` and Quorum will run the comparison.
How to read it: `IDENTICAL` means every candle in the overlap window matched exactly with none missing. `SHIFTED` means a constant timestamp offset (reported in minutes). `PARTIAL` or `DIFFERENT` lists the price differences. `INSUFFICIENT_OVERLAP` means too few candles were compared to conclude anything.
`MATCH_WITH_GAPS` means every candle present in both feeds is exact but some slots are missing in one or both feeds (reported separately: missing native, missing public, shared gaps). `INVALID_INPUT` means a data-quality or metadata problem (duplicates, invalid or off-grid prices, wrong timeframe or symbol) must be explained first. Prices are compared exactly on the 0.1 tick grid.
Even `IDENTICAL` only describes that window. It does not by itself prove the two feeds are the same product, that the symbol identifiers are the same, or that ticks are the same.

## What to send back
`spec_log.txt` (the SPEC lines), the SPREADSUMMARY/SPREADHIST lines (or the whole spread log), `feed_log.txt`, `deriv_candles.json` (or the comparison JSON), and your cTrader version number (Help > About).

## Honest limits
- Nothing here was compiled or run by Quorum. Report compile errors verbatim.
- C# `SPREADSUMMARY` and the Python recomputation use the same definitions (nearest-rank percentiles, mean of the two middle values for the median), so they should agree exactly.
- No qualification gate reads these results. Quorum records what you report as evidence with its true status; none of it becomes VERIFIED automatically.
"""


def files():
    out = dict(v.all_cbots())
    for n in TOOLS:
        with open(os.path.join(ASSETS, n), encoding="utf-8") as f:
            out[n] = f.read()
    out["README.md"] = README
    return out


def build(outdir):
    os.makedirs(outdir, exist_ok=True)
    fs = files()
    for n, t in fs.items():
        with open(os.path.join(outdir, n), "w", encoding="utf-8", newline="\n") as f:
            f.write(t)
    sums = "".join(f"{hashlib.sha256(fs[n].encode('utf-8')).hexdigest()}  {n}\n" for n in sorted(fs))
    with open(os.path.join(outdir, "SHA256SUMS.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(sums)
    return sorted(fs) + ["SHA256SUMS.txt"]


def build_zip(zip_path):
    """Deterministic: fixed timestamps and sorted names, so the same code always yields the same bytes."""
    with tempfile.TemporaryDirectory() as d:
        names = sorted(build(d))
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for n in names:
                zi = zipfile.ZipInfo("quorum_step_index_verification/" + n, date_time=(2026, 12, 10, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                with open(os.path.join(d, n), "rb") as f:
                    z.writestr(zi, f.read())
    return zip_path


if __name__ == "__main__":
    print(build_zip(sys.argv[1] if len(sys.argv) > 1 else "quorum_step_index_verification.zip"))
