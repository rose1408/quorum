"""Native cTrader (C#) export for Quorum discovery candidates.

Output is generated TEXT. It has NOT been compiled or run here (no .NET/cTrader toolchain in this environment) and its
signals are NOT parity-verified against Quorum's simulator. Order placement is OFF by default (ExecuteOrders=false) and
the bot refuses to trade a live account. Stops and targets keep the 8-pip minimum distance.
"""
import hashlib

from . import step_index_spec as spec

STATUS = "UNCOMPILED_UNVERIFIED"

_SIGNALS = {
    "ema_cross": lambda f, s: (f"var ef = Indicators.ExponentialMovingAverage(Bars.ClosePrices, {f});\n        var es = Indicators.ExponentialMovingAverage(Bars.ClosePrices, {s});",
                               "ef.Result.Last(1) > es.Result.Last(1) && ef.Result.Last(2) <= es.Result.Last(2)",
                               "ef.Result.Last(1) < es.Result.Last(1) && ef.Result.Last(2) >= es.Result.Last(2)"),
    "rsi_revert": lambda lo, hi: ("var r = Indicators.RelativeStrengthIndex(Bars.ClosePrices, 14);", f"r.Result.Last(1) < {lo}", f"r.Result.Last(1) > {hi}"),
    "donchian_break": lambda n: ("", f"Bars.ClosePrices.Last(1) > HighestHigh({n})", f"Bars.ClosePrices.Last(1) < LowestLow({n})"),
    "band_revert": lambda k: ("var bm = Indicators.SimpleMovingAverage(Bars.ClosePrices, 30);\n        var bs = Indicators.StandardDeviation(Bars.ClosePrices, 30, MovingAverageType.Simple);",
                              f"Bars.ClosePrices.Last(1) < bm.Result.Last(1) - {k} * bs.Result.Last(1)", f"Bars.ClosePrices.Last(1) > bm.Result.Last(1) + {k} * bs.Result.Last(1)"),
    "momentum": lambda n: ("", f"Bars.ClosePrices.Last(1) - Bars.ClosePrices.Last(1 + {n}) > Atr()", f"Bars.ClosePrices.Last(1) - Bars.ClosePrices.Last(1 + {n}) < -Atr()"),
}

_HEADER = ("// Quorum research export. Independent Quorum research; not investment advice; no profitability claim.\n"
           "// STATUS: {status}. Not compiled or run by Quorum. Signals not parity-verified against Quorum's simulator.\n"
           "// Candidate: {label}\n// Source hash: {h}\n"
           "// Instrument assumptions are PROVISIONAL (owner-supplied screenshot, 2026-12-09). Verify them on your own account before any demo use.\n")


def _h(candidate):
    return hashlib.sha256(candidate.source().encode()).hexdigest()[:16]


def _pre_long_short(c):
    return _SIGNALS[c.template](*c.params)


def _helpers():
    return """    double Atr() { return _atr.Result.Last(1); }
    double HighestHigh(int n) { double m = double.MinValue; for (int i = 2; i <= n + 1; i++) m = Math.Max(m, Bars.HighPrices.Last(i)); return m; }
    double LowestLow(int n) { double m = double.MaxValue; for (int i = 2; i <= n + 1; i++) m = Math.Min(m, Bars.LowPrices.Last(i)); return m; }
"""


def indicator(c):
    """Skeleton only: it marks nothing and documents the signal rules. Not exported."""
    pre, lo, sh = _pre_long_short(c)
    return (_HEADER.format(status=STATUS, label=c.label, h=_h(c)) + f"""using System;
using cAlgo.API;
using cAlgo.API.Indicators;

namespace Quorum
{{
    [Indicator(IsOverlay = true, AccessRights = AccessRights.None)]
    public class QuorumSignals : Indicator
    {{
        [Output("Long", PlotType = PlotType.Points, Thickness = 6)] public IndicatorDataSeries LongMark {{ get; set; }}
        [Output("Short", PlotType = PlotType.Points, Thickness = 6)] public IndicatorDataSeries ShortMark {{ get; set; }}
        private AverageTrueRange _atr;
        public override void Calculate(int index)
        {{
            // Signal marks only; this indicator cannot place orders.
        }}
    }}
}}
// Signal logic (evaluated by the cBot on each closed bar):
//   long : {lo}
//   short: {sh}
""")


def cbot(c, execution_verified=False, cls="QuorumCandidate"):
    pre, lo, sh = _pre_long_short(c)
    return (_HEADER.format(status=STATUS, label=c.label, h=_h(c)) + f"""using System;
using cAlgo.API;
using cAlgo.API.Indicators;

namespace Quorum
{{
    [Robot(TimeZone = TimeZones.UTC, AccessRights = AccessRights.None)]
    public class {cls} : Robot
    {{
        [Parameter("Execute orders (demo only)", DefaultValue = false)] public bool ExecuteOrders {{ get; set; }}
        [Parameter("Volume (lots)", DefaultValue = 0.1, MinValue = 0.1)] public double Lots {{ get; set; }}
        private AverageTrueRange _atr;
        private const double Sl = {c.sl};
        private const double Rr = {c.rr};
        private const double MinStopPips = {spec.MIN_STOP_PIPS};
        // Compile-time gate. False until the owner's instrument/execution verifications are recorded; the ExecuteOrders parameter cannot override it.
        private const bool ExecutionVerifiedBuild = {'true' if execution_verified else 'false'};

        protected override void OnStart()
        {{
            _atr = Indicators.AverageTrueRange(14, MovingAverageType.WilderSmoothing);
            Print("Quorum candidate started. ExecuteOrders=" + ExecuteOrders + " (default false: signals are only logged).");
        }}

        protected override void OnBar()
        {{
            {pre}
            if (Atr() <= 0) return;
            bool longSig = {lo};
            bool shortSig = {sh};
            if (!longSig && !shortSig) return;
            if (Positions.FindAll("QUORUM", SymbolName).Length > 0) return;
            double slPips = Math.Max(Atr() * Sl / Symbol.PipSize, MinStopPips);
            double tpPips = Math.Max(slPips * Rr, MinStopPips);
            var side = longSig ? TradeType.Buy : TradeType.Sell;
            Print("SIGNAL " + Bars.OpenTimes.Last(1).ToString("yyyy-MM-ddTHH:mm:ssZ") + " " + side + " slPips=" + slPips + " tpPips=" + tpPips);
            if (!ExecutionVerifiedBuild) return;
            if (!ExecuteOrders) return;
            if (Account.IsLive) {{ Print("Refusing to trade a live account."); return; }}
            double volume = Symbol.NormalizeVolumeInUnits(Symbol.QuantityToVolumeInUnits(Lots), RoundingMode.Down);
            if (volume < Symbol.VolumeInUnitsMin) {{ Print("Volume below broker minimum; no order."); return; }}
            ExecuteMarketOrder(side, SymbolName, volume, "QUORUM", slPips, tpPips);
        }}

{_helpers()}    }}
}}
""")


def structural_check(text):
    """Cheap structural lint. It proves nothing about compilation; it only catches generator mistakes."""
    problems = []
    if text.count("{") != text.count("}"):
        problems.append("unbalanced braces")
    if text.count("(") != text.count(")"):
        problems.append("unbalanced parentheses")
    if "ExecuteOrders" in text and "DefaultValue = false" not in text:
        problems.append("order execution must default to false")
    if "ExecuteMarketOrder" in text and "Account.IsLive" not in text:
        problems.append("no live-account refusal")
    if "ExecuteMarketOrder" in text and "ExecutionVerifiedBuild" not in text:
        problems.append("no compile-time verification gate")
    if "ExecuteMarketOrder" in text and "if (!ExecutionVerifiedBuild) return;" not in text:
        problems.append("verification gate is not enforced before orders")
    if "ExecuteMarketOrder" in text and "MinStopPips" not in text:
        problems.append("no minimum stop floor")
    return problems


def export_for_survivor(candidate, report, execution_verified=False):
    """Only a candidate that passed the research gates is exported. Returns None otherwise."""
    if report.get("status") != "PASSED_RESEARCH_GATES":
        return None
    out = {"status": STATUS, "cbot_cs": cbot(candidate, execution_verified), "orders_compiled_in": bool(execution_verified), "note": "cBot in signal-log mode (ExecuteOrders=false) stands in for an indicator; a drawing indicator is not generated."}
    bad = structural_check(out["cbot_cs"])
    if bad:
        return {"status": "GENERATION_FAILED", "problems": bad}
    return out


def bar_dump_cbot(cls="QuorumBarDump"):
    """Logs every closed bar the cBot sees so the owner can check that cTrader built the same candles Quorum supplied. It contains no order calls at all."""
    return (_HEADER.format(status=STATUS, label="bar dump (no strategy)", h="n/a") + f"""using System;
using System.Globalization;
using cAlgo.API;

namespace Quorum
{{
    [Robot(TimeZone = TimeZones.UTC, AccessRights = AccessRights.None)]
    public class {cls} : Robot
    {{
        protected override void OnBar()
        {{
            string t = Bars.OpenTimes.Last(1).ToString("yyyy-MM-ddTHH:mm:ssZ");
            Print("BAR " + t + " " + Bars.OpenPrices.Last(1).ToString(CultureInfo.InvariantCulture) + " " + Bars.HighPrices.Last(1).ToString(CultureInfo.InvariantCulture)
                  + " " + Bars.LowPrices.Last(1).ToString(CultureInfo.InvariantCulture) + " " + Bars.ClosePrices.Last(1).ToString(CultureInfo.InvariantCulture));
        }}
    }}
}}
""")


def has_no_order_calls(text):
    return not any(w in text for w in ("ExecuteMarketOrder", "PlaceLimitOrder", "PlaceStopOrder", "ModifyPosition", "ClosePosition", "ExecuteMarketRangeOrder"))
