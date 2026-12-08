# Premium Fusion v1.05: baseline upload and validation procedure

Goal: establish the **original** strategy's baseline before any research on it. Quorum does not write replacement logic, does not
optimise, and does not report profitability from anything but genuine data. Nothing here trades; real trading stays disabled.

## What you provide (three files, all from the same TradingView chart)
1. `premium_fusion_v1_05.pine`: the original Pine source, unedited. Quorum stores it unmodified with a SHA-256.
2. `pf_trades.csv`: TradingView, Strategy Tester, **List of trades**, export. It must cover the whole test window.
3. `pf_candles.csv`: the chart's own candles for exactly that window and timeframe (TradingView chart data export, columns time, open,
   high, low, close; volume optional).
Also write down: the instrument shown on the chart (for example `OANDA:XAUUSD`), the timeframe, the **chart timezone** (the exports
carry no offset) and the strategy's input values if you changed any from the defaults. Parity is valid only if the candles are the
same feed, timeframe and session as the chart that produced the trade list.

Limits: 8 MB and 400,000 rows per file, source up to 256 KB. Split longer candle ranges into months.

## Where each file goes
- Source: the lab dashboard at `/lab` (owner login), "Upload strategy", market XAUUSD, US30 or BTCUSD. The Worker validates the
  filename, size and content, stores the text, and the runner validates it in the cloud. The Worker upload records the market's
  default provider and M5; it does not take candles or the trade list.
- Candles and the trade list: the Python library (no Worker route exists for them yet; a route would be new production code and needs
  separate authorization). Run on your computer, offline from the Worker, with the repository checked out.

## Validation steps (local, read-only; writes nothing to production)
Replace the three paths and the two settings at the top. `CHART_UTC_OFFSET_HOURS` is the chart timezone relative to UTC (for
example 8 for Philippine time, 0 for UTC); a wrong value shows up as a mismatch, which is the point of the check.

```python
# python -I validate_baseline.py   (run from the repository root; stdlib only)
import sys, json, pathlib
sys.path.insert(0, ".")
from quorum.data_import import parse_candles_csv, parse_tv_trades, parity_report, dataset_id

SRC = pathlib.Path("premium_fusion_v1_05.pine").read_text(encoding="utf-8")
CANDLES = pathlib.Path("pf_candles.csv").read_text(encoding="utf-8")
TRADES = pathlib.Path("pf_trades.csv").read_text(encoding="utf-8")
CHART_UTC_OFFSET_HOURS = 8
TF_SECONDS = 300
SYMBOL, PROVIDER = "XAUUSD", "TRADINGVIEW_EXPORT"      # label what the chart actually used; never BIQUOTE_AGGREGATE
INPUTS = None                                          # dict of changed input values, else None for the defaults
off = int(CHART_UTC_OFFSET_HOURS * 3600)

candles, crep = parse_candles_csv(CANDLES, tf=TF_SECONDS, utc_offset_seconds=off)
trades, trep = parse_tv_trades(TRADES, utc_offset_seconds=off)
did = dataset_id(SYMBOL, PROVIDER, TF_SECONDS, candles)
print("candles:", json.dumps({k: crep[k] for k in crep if k != "examples"}, sort_keys=True, default=str))
print("trades:", trep)
rep = parity_report(source=SRC, candles=candles, tf=TF_SECONDS, tv_trades=trades, tv_report=trep, dataset=did, inputs=INPUTS)
print("PARITY:", rep["status"], "compared", rep["compared"], "differences", len(rep["differences"]))
for d in rep["differences"][:10]:
    print("  ", d)
```

The script was run on 2026-12-08 against synthetic fixtures built from the interpreter's own output (60 days, 541 trades, chart
offset +8). It printed `EXTERNALLY_VERIFIED`, which proves only that the plumbing works; those fixtures say nothing about
TradingView or Premium Fusion and are not evidence of anything else.

How to read the result:
- Candle verdict `CLEAN`: no gaps or rejects. `USABLE_WITH_WARNINGS`: gaps are listed; they stay recorded defects.
- `PARITY: EXTERNALLY_VERIFIED`: every compared trade matches the TradingView export (prices, times) on at least 30 trades.
  Only then can Quorum treat its interpreter as a faithful copy of the original on this data.
- `MATCH_BUT_TOO_FEW_TRADES`: matches but fewer than 30 trades; export a longer window.
- `MISMATCH`: the first differences are printed. Common causes, in order: wrong chart timezone, different feed or session than the
  chart, changed input values, a Pine feature the interpreter does not support (reported, not guessed). Do not edit the strategy to
  force a match; send the differences back.
- `NO_EXTERNAL_DATA`: the trade list was empty.

## After parity: baseline, then research
1. Baseline: the original strategy's own results on the verified dataset (trades, expectancy, drawdown, costs) are recorded as the
   baseline with the source hash, dataset id, provider label, timezone assumption and calendar. No synthetic data is ever used.
2. Dataset qualification: the candle dataset gets its own qualification record. A TradingView export can be short, so the 1,000-clean-bar
   rule is only the initial gate; sample size, holdout, regime coverage, stress tests and prospective paper testing still apply.
3. Only after the baseline is recorded may the lab run challengers (parameter or logic variants) against it. Every challenger is a
   separate artifact linked to the original; the original is never modified.
4. Results from imported history are research evidence. Demo readiness needs prospective paper evidence; neither the baseline nor a
   passing backtest alone is evidence of profitability.

## What is not ready (so you know what is missing)
- A Worker route or CLI that stores the candle dataset and trade list in the lab automatically. The library functions are tested
  (`tests/test_data_import.py`), but a one-command upload would be new production code. Until it is authorized, the steps above are
  the supported procedure; the dataset can be persisted with `DatasetStore.put(...)` by a maintainer when you approve that step.
- The original source and exports: I do not have them. Nothing has been run on Premium Fusion v1.05.
