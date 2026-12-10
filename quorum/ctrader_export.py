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
    out = {"status": STATUS, "parity": spec.parity_for(candidate), "cbot_cs": cbot(candidate, execution_verified), "orders_compiled_in": bool(execution_verified), "note": "cBot in signal-log mode (ExecuteOrders=false) stands in for an indicator; a drawing indicator is not generated."}
    bad = structural_check(out["cbot_cs"])
    if bad:
        return {"status": "GENERATION_FAILED", "problems": bad}
    return out


def bar_dump_cbot(cls="QuorumBarDump"):
    """Logs every closed bar the cBot sees so the owner can check that cTrader built the same candles Quorum supplied. It contains no order calls at all.
    OnBar sees a bar only after the NEXT bar opens (Last(1)), so the last bar of a backtest is never logged by OnBar. OnStop additionally prints a FINAL line for the
    current (last) bar. FINAL is a snapshot, not a completeness guarantee: it counts only if it equals the supplied candle exactly."""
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

        protected override void OnStop()
        {{
            try
            {{
                if (Bars.Count > 0)
                {{
                    string t = Bars.OpenTimes.Last(0).ToString("yyyy-MM-ddTHH:mm:ssZ");
                    Print("FINAL " + t + " " + Bars.OpenPrices.Last(0).ToString(CultureInfo.InvariantCulture) + " " + Bars.HighPrices.Last(0).ToString(CultureInfo.InvariantCulture)
                          + " " + Bars.LowPrices.Last(0).ToString(CultureInfo.InvariantCulture) + " " + Bars.ClosePrices.Last(0).ToString(CultureInfo.InvariantCulture));
                }}
                else Print("FINAL unavailable: no bars");
            }}
            catch (Exception e)
            {{
                Print("FINAL unavailable: " + e.Message);
            }}
        }}
    }}
}}
""")


def has_no_order_calls(text):
    return not any(w in text for w in ("ExecuteMarketOrder", "PlaceLimitOrder", "PlaceStopOrder", "ModifyPosition", "ClosePosition", "ExecuteMarketRangeOrder"))


_HARNESS_BODY = r'''
        private static double[] Sma(double[] x, int n)
        {
            var o = new double[x.Length]; for (int i = 0; i < o.Length; i++) o[i] = double.NaN;
            double s = 0.0;
            for (int i = 0; i < x.Length; i++)
            {
                s += x[i];
                if (i >= n) s -= x[i - n];
                if (i >= n - 1) o[i] = s / n;
            }
            return o;
        }

        private static double[] Ema(double[] x, int n)
        {
            var o = new double[x.Length]; for (int i = 0; i < o.Length; i++) o[i] = double.NaN;
            double a = 2.0 / (n + 1);
            for (int i = 0; i < x.Length; i++)
            {
                if (i == n - 1) { double s = 0.0; for (int j = 0; j < n; j++) s += x[j]; o[i] = s / n; }
                else if (i >= n) o[i] = a * x[i] + (1 - a) * o[i - 1];
            }
            return o;
        }

        private static double[] Rma(double[] x, int n)
        {
            var o = new double[x.Length]; for (int i = 0; i < o.Length; i++) o[i] = double.NaN;
            for (int i = 0; i < x.Length; i++)
            {
                if (i == n - 1) { double s = 0.0; for (int j = 0; j < n; j++) s += x[j]; o[i] = s / n; }
                else if (i >= n) o[i] = (o[i - 1] * (n - 1) + x[i]) / n;
            }
            return o;
        }

        private static double[] Atr(double[] h, double[] l, double[] c, int n)
        {
            var tr = new double[h.Length];
            for (int i = 0; i < tr.Length; i++)
                tr[i] = i == 0 ? h[i] - l[i] : Math.Max(h[i] - l[i], Math.Max(Math.Abs(h[i] - c[i - 1]), Math.Abs(l[i] - c[i - 1])));
            return Rma(tr, n);
        }

        private static double[] Rsi(double[] c, int n)
        {
            var up = new double[c.Length]; var dn = new double[c.Length];
            for (int i = 1; i < c.Length; i++) { up[i] = Math.Max(c[i] - c[i - 1], 0.0); dn[i] = Math.Max(c[i - 1] - c[i], 0.0); }
            var ru = Rma(up, n); var rd = Rma(dn, n);
            var o = new double[c.Length]; for (int i = 0; i < o.Length; i++) o[i] = double.NaN;
            for (int i = 0; i < c.Length; i++)
                if (!double.IsNaN(ru[i]) && !double.IsNaN(rd[i])) o[i] = rd[i] == 0 ? 100.0 : 100 - 100 / (1 + ru[i] / rd[i]);
            return o;
        }

        private static double[] Stdev(double[] x, int n)
        {
            var o = new double[x.Length]; for (int i = 0; i < o.Length; i++) o[i] = double.NaN;
            var m = Sma(x, n);
            for (int i = n - 1; i < x.Length; i++)
            {
                double s = 0.0;
                for (int j = i - n + 1; j <= i; j++) s += (x[j] - m[i]) * (x[j] - m[i]);
                o[i] = Math.Sqrt(s / n);
            }
            return o;
        }

        private void Emit(string tag, string[] times, int[] side)
        {
            int count = 0;
            for (int i = 0; i < side.Length; i++)
            {
                if (side[i] == 0) continue;
                Print("[" + tag + "] SIGNAL " + times[i] + " " + (side[i] > 0 ? "Buy" : "Sell"));
                count++;
            }
            Print("[" + tag + "] DONE signals=" + count);
        }
'''

_HARNESS_SIG = {
    "ema_cross": lambda p: f"""            {{
                var ef = Ema(c, {int(p[0])}); var es = Ema(c, {int(p[1])}); var s = new int[n];
                for (int i = 1; i < n; i++)
                {{
                    if (double.IsNaN(atr[i]) || atr[i] <= 0) continue;
                    if (double.IsNaN(ef[i]) || double.IsNaN(es[i]) || double.IsNaN(ef[i - 1]) || double.IsNaN(es[i - 1])) continue;
                    bool lo = ef[i] > es[i] && ef[i - 1] <= es[i - 1]; bool sh = ef[i] < es[i] && ef[i - 1] >= es[i - 1];
                    s[i] = lo ? 1 : (sh ? -1 : 0);
                }}
                Emit("ema_cross", times, s);
            }}""",
    "rsi_revert": lambda p: f"""            {{
                var r = Rsi(c, 14); var s = new int[n];
                for (int i = 0; i < n; i++)
                {{
                    if (double.IsNaN(atr[i]) || atr[i] <= 0 || double.IsNaN(r[i])) continue;
                    bool lo = r[i] < {p[0]}; bool sh = r[i] > {p[1]};
                    s[i] = lo ? 1 : (sh ? -1 : 0);
                }}
                Emit("rsi_revert", times, s);
            }}""",
    "donchian_break": lambda p: f"""            {{
                int k = {int(p[0])}; var s = new int[n];
                for (int i = k; i < n; i++)
                {{
                    if (double.IsNaN(atr[i]) || atr[i] <= 0) continue;
                    double hh = double.MinValue; double ll = double.MaxValue;
                    for (int j = i - k; j < i; j++) {{ hh = Math.Max(hh, h[j]); ll = Math.Min(ll, l[j]); }}
                    bool lo = c[i] > hh; bool sh = c[i] < ll;
                    s[i] = lo ? 1 : (sh ? -1 : 0);
                }}
                Emit("donchian_break", times, s);
            }}""",
    "band_revert": lambda p: f"""            {{
                var bm = Sma(c, 30); var bs = Stdev(c, 30); var s = new int[n];
                for (int i = 0; i < n; i++)
                {{
                    if (double.IsNaN(atr[i]) || atr[i] <= 0 || double.IsNaN(bm[i])) continue;
                    bool lo = c[i] < bm[i] - {p[0]} * bs[i]; bool sh = c[i] > bm[i] + {p[0]} * bs[i];
                    s[i] = lo ? 1 : (sh ? -1 : 0);
                }}
                Emit("band_revert", times, s);
            }}""",
    "momentum": lambda p: f"""            {{
                int k = {int(p[0])}; var s = new int[n];
                for (int i = k; i < n; i++)
                {{
                    if (double.IsNaN(atr[i]) || atr[i] <= 0) continue;
                    double ch = c[i] - c[i - k];
                    bool lo = ch > atr[i]; bool sh = ch < -atr[i];
                    s[i] = lo ? 1 : (sh ? -1 : 0);
                }}
                Emit("momentum", times, s);
            }}""",
}


def harness_data_string(candles):
    """`epoch,open,high,low,close;...` exactly as supplied. Nothing is added, filled or reordered."""
    from . import ctrader_data as cd
    return ";".join(f"{int(c.ts)},{cd._num(c.open)},{cd._num(c.high)},{cd._num(c.low)},{cd._num(c.close)}" for c in candles)


def signal_harness_cbot(candles, cands, cls="QuorumSignalHarness"):
    """Signal-only harness. It embeds the genuine candles and computes the five templates in C# with the same Pine-semantics maths as
    step_signals.py. It does NOT use cTrader's indicators, price history or backtest data, so it tests the C# signal logic and
    nothing about cTrader's data handling, its built-in indicators, or the broker feed. No order calls exist in this file."""
    data = harness_data_string(candles)
    sigs = "\n".join(_HARNESS_SIG[c.template](c.params) for c in cands)
    return (_HEADER.format(status=STATUS, label="signal-only harness (embedded genuine M5 candles)", h=hashlib.sha256(data.encode()).hexdigest()[:16]) + f"""using System;
using System.Globalization;
using cAlgo.API;

namespace Quorum
{{
    // Start this cBot once on any chart of any symbol (a demo account is fine). It prints every signal, then stops itself.
    [Robot(TimeZone = TimeZones.UTC, AccessRights = AccessRights.None)]
    public class {cls} : Robot
    {{
        private const string Data = "{data}";
{_HARNESS_BODY}
        protected override void OnStart()
        {{
            var rows = Data.Split(';'); int n = rows.Length;
            var times = new string[n]; var o = new double[n]; var h = new double[n]; var l = new double[n]; var c = new double[n];
            for (int i = 0; i < n; i++)
            {{
                var f = rows[i].Split(',');
                times[i] = DateTimeOffset.FromUnixTimeSeconds(long.Parse(f[0], CultureInfo.InvariantCulture)).UtcDateTime.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture);
                o[i] = double.Parse(f[1], CultureInfo.InvariantCulture); h[i] = double.Parse(f[2], CultureInfo.InvariantCulture);
                l[i] = double.Parse(f[3], CultureInfo.InvariantCulture); c[i] = double.Parse(f[4], CultureInfo.InvariantCulture);
            }}
            Print("HARNESS bars=" + n + " first=" + times[0] + " last=" + times[n - 1]);
            var atr = Atr(h, l, c, 14);
{sigs}
            Print("HARNESS finished");
            Stop();
        }}
    }}
}}
""")
