"""Read-only cTrader verification cBots for the open Step Index verification items (spec, live spread, native feed candles).

They are TEXT generators. Nothing here was compiled or run by Quorum (no .NET/cTrader in this environment): status UNCOMPILED_UNVERIFIED until the owner reports a build.
None contains order placement, position modification or any trading call; AccessRights are None (no file, network or process access); output is Print() only.
They produce observations, not verifications: recording a result as VERIFIED is a separate owner decision and no qualification gate reads these files.
"""
from .ctrader_export import has_no_order_calls

STATUS = "UNCOMPILED_UNVERIFIED"

_HEAD = ("// Quorum read-only verification utility ({what}). Independent Quorum research; not investment advice.\n"
         "// STATUS: " + STATUS + ". Not compiled or run by Quorum. It places NO orders, modifies NO positions and has no trading functionality.\n"
         "// Output is Print() text only. Observations are evidence about this account, symbol and time window; they verify nothing by themselves.\n")

_SPEC = r'''using System;
using System.Globalization;
using System.Reflection;
using cAlgo.API;

namespace Quorum
{
    [Robot(TimeZone = TimeZones.UTC, AccessRights = AccessRights.None)]
    public class QuorumStepIndexSpec : Robot
    {
        [Parameter("Symbol (blank = chart symbol)", DefaultValue = "")]
        public string SymbolName { get; set; }

        [Parameter("Lots for the margin estimate", DefaultValue = 0.1, MinValue = 0.0001)]
        public double Lots { get; set; }

        private static string Get(object o, string name)
        {
            try
            {
                PropertyInfo p = o.GetType().GetProperty(name);
                if (p == null) return "unavailable (not in this cTrader version)";
                object v = p.GetValue(o, null);
                return v == null ? "null" : Convert.ToString(v, CultureInfo.InvariantCulture);
            }
            catch (Exception e) { return "unavailable (" + e.GetType().Name + ")"; }
        }

        private static bool TryD(object o, string name, out double d)
        {
            d = 0;
            try
            {
                PropertyInfo p = o.GetType().GetProperty(name);
                if (p == null) return false;
                object v = p.GetValue(o, null);
                if (v == null) return false;
                d = Convert.ToDouble(v, CultureInfo.InvariantCulture);
                return true;
            }
            catch (Exception) { return false; }
        }

        private void Line(string k, string v) { Print("SPEC " + k + "=" + v); }

        private string Margin(Symbol s, double units)
        {
            try
            {
                MethodInfo m = s.GetType().GetMethod("GetEstimatedMargin", new Type[] { typeof(TradeType), typeof(double) });
                if (m == null) return "unavailable (GetEstimatedMargin not in this cTrader version)";
                object v = m.Invoke(s, new object[] { TradeType.Buy, units });
                return Convert.ToString(v, CultureInfo.InvariantCulture);
            }
            catch (Exception e) { return "unavailable (" + e.GetType().Name + ")"; }
        }

        protected override void OnStart()
        {
            Symbol s = string.IsNullOrEmpty(SymbolName) ? Symbol : Symbols.GetSymbol(SymbolName);
            Line("kind", "LIVE_TERMINAL_OBSERVATION (read from the running terminal; not published documentation)");
            Line("observed_at_utc", Server.TimeInUtc.ToString("yyyy-MM-ddTHH:mm:ssZ"));
            Line("is_backtesting", IsBacktesting.ToString());
            Line("symbol_name", s.Name);
            string[] acct = { "BrokerName", "Currency", "IsLive", "Leverage", "PreciseLeverage", "MarginMode", "StopOutLevel" };
            foreach (string a in acct) Line("account." + a, Get(Account, a));
            string[] core = { "Digits", "PipSize", "PipValue", "TickSize", "TickValue", "LotSize", "VolumeInUnitsMin", "VolumeInUnitsMax", "VolumeInUnitsStep",
                              "Bid", "Ask", "Spread", "Commission", "CommissionType", "SwapLong", "SwapShort", "SwapCalculationType", "Swap3DaysRollover",
                              "MinStopLoss", "MinTakeProfit", "TradingMode", "DynamicLeverage" };
            foreach (string c in core) Line("symbol." + c, Get(s, c));

            double lot, vmin, vmax, vstep, ask;
            bool okLot = TryD(s, "LotSize", out lot);
            bool okMin = TryD(s, "VolumeInUnitsMin", out vmin);
            bool okMax = TryD(s, "VolumeInUnitsMax", out vmax);
            bool okStep = TryD(s, "VolumeInUnitsStep", out vstep);
            bool okAsk = TryD(s, "Ask", out ask);
            if (okLot && lot > 0)
            {
                if (okMin) Line("derived.min_volume_lots", (vmin / lot).ToString(CultureInfo.InvariantCulture));
                if (okMax) Line("derived.max_volume_lots", (vmax / lot).ToString(CultureInfo.InvariantCulture));
                if (okStep) Line("derived.volume_step_lots", (vstep / lot).ToString(CultureInfo.InvariantCulture));
            }
            Line("note.volume_step", "the step is what THIS terminal reports; Deriv support did not confirm it from published specifications");

            if (okLot && lot > 0)
            {
                double units = Lots * lot;
                Line("margin.requested_lots", Lots.ToString(CultureInfo.InvariantCulture));
                Line("margin.requested_units", units.ToString(CultureInfo.InvariantCulture));
                Line("margin.terminal_estimate_account_currency", Margin(s, units));
                double lev;
                if (okAsk && (TryD(Account, "PreciseLeverage", out lev) || TryD(Account, "Leverage", out lev)) && lev > 0)
                    Line("margin.formula_units_x_ask_div_leverage", (units * ask / lev).ToString(CultureInfo.InvariantCulture) + " (assumes quote currency = account currency; leverage is the account figure, not confirmed as instrument-specific)");
                else
                    Line("margin.formula_units_x_ask_div_leverage", "unavailable (ask or leverage not readable)");
                if (okMin) Line("margin.terminal_estimate_at_minimum_volume", Margin(s, vmin));
            }
            Line("done", "read-only; no order, position or setting was touched");
            Stop();
        }
    }
}
'''

_SPREAD = r'''using System;
using System.Collections.Generic;
using System.Globalization;
using cAlgo.API;

namespace Quorum
{
    // Memory is bounded by the number of DISTINCT spread values (a histogram), not by the number of ticks, so a 24-hour or multi-day run never truncates or drops a sample.
    [Robot(TimeZone = TimeZones.UTC, AccessRights = AccessRights.None)]
    public class QuorumSpreadMonitor : Robot
    {
        [Parameter("Print every tick (false = print when the spread changes, and at least once a minute)", DefaultValue = false)]
        public bool LogEveryTick { get; set; }

        [Parameter("Interim summary every N minutes", DefaultValue = 10, MinValue = 1)]
        public int SummaryMinutes { get; set; }

        private readonly SortedDictionary<long, long> _hist = new SortedDictionary<long, long>();   // key = spread in pips x 10000, rounded
        private DateTime _first, _last, _nextSummary, _lastPrinted;
        private long _count, _lastKey, _seq;
        private double _sum, _maxGapSeconds;
        private bool _active;

        protected override void OnStart()
        {
            if (IsBacktesting)
            {
                Print("SPREADMONITOR REFUSED: this is a backtest. Backtest quotes are not live observations of the Step Index demo feed.");
                Stop();
                return;
            }
            _active = true;
            _lastKey = long.MinValue;
            _nextSummary = Server.TimeInUtc.AddMinutes(SummaryMinutes);
            Print("SPREADMONITOR START evidence_type=LIVE_OBSERVATION symbol=" + Symbol.Name + " utc=" + Server.TimeInUtc.ToString("yyyy-MM-ddTHH:mm:ssZ")
                  + " pip_size=" + Symbol.PipSize.ToString(CultureInfo.InvariantCulture) + " log_every_tick=" + LogEveryTick.ToString()
                  + " storage=histogram_no_truncation (live demo feed; not historical evidence)");
        }

        protected override void OnTick()
        {
            if (!_active) return;
            DateTime t = Server.TimeInUtc;
            double bid = Symbol.Bid, ask = Symbol.Ask;
            double price = Math.Round(ask - bid, Symbol.Digits);
            double pips = price / Symbol.PipSize;
            long key = (long)Math.Round(pips * 10000.0);
            if (_count == 0) _first = t;
            else
            {
                double gap = (t - _last).TotalSeconds;
                if (gap > _maxGapSeconds) _maxGapSeconds = gap;
            }
            _last = t;
            _count++;
            _sum += pips;
            long c;
            _hist.TryGetValue(key, out c);
            _hist[key] = c + 1;
            if (LogEveryTick || key != _lastKey || (t - _lastPrinted).TotalSeconds >= 60 || _count == 1)
            {
                Print("SPREADOBS " + t.ToString("yyyy-MM-ddTHH:mm:ss.fffZ") + " " + bid.ToString(CultureInfo.InvariantCulture) + " " + ask.ToString(CultureInfo.InvariantCulture)
                      + " " + price.ToString(CultureInfo.InvariantCulture) + " " + pips.ToString("0.####", CultureInfo.InvariantCulture));
                _lastKey = key;
                _lastPrinted = t;
            }
            if (t >= _nextSummary)
            {
                Summary("INTERIM");
                _nextSummary = t.AddMinutes(SummaryMinutes);
            }
        }

        protected override void OnStop()
        {
            if (_active) Summary("FINAL");
        }

        // Nearest-rank percentile on the exact distribution: the value at sorted index ceil(p/100*n)-1. The median averages the two middle values for even n.
        private double ValueAtRank(long rank)
        {
            long run = 0;
            foreach (KeyValuePair<long, long> kv in _hist)
            {
                run += kv.Value;
                if (rank < run) return kv.Key / 10000.0;
            }
            return 0;
        }

        private double Pct(double p)
        {
            long i = (long)Math.Ceiling(p / 100.0 * _count) - 1;
            if (i < 0) i = 0;
            if (i >= _count) i = _count - 1;
            return ValueAtRank(i);
        }

        private void Summary(string kind)
        {
            if (_count == 0) { Print("SPREADSUMMARY kind=" + kind + " samples=0 (no ticks observed)"); return; }
            _seq++;
            double median = (_count % 2 == 1) ? ValueAtRank(_count / 2) : (ValueAtRank(_count / 2 - 1) + ValueAtRank(_count / 2)) / 2.0;
            double min = 0, max = 0;
            bool first = true;
            foreach (KeyValuePair<long, long> kv in _hist) { if (first) { min = kv.Key / 10000.0; first = false; } max = kv.Key / 10000.0; }
            Func<double, string> f = d => d.ToString("0.####", CultureInfo.InvariantCulture);
            Print("SPREADSUMMARY kind=" + kind + " seq=" + _seq.ToString(CultureInfo.InvariantCulture) + " evidence_type=LIVE_OBSERVATION symbol=" + Symbol.Name
                  + " first_utc=" + _first.ToString("yyyy-MM-ddTHH:mm:ssZ") + " last_utc=" + _last.ToString("yyyy-MM-ddTHH:mm:ssZ")
                  + " duration_seconds=" + ((long)(_last - _first).TotalSeconds).ToString(CultureInfo.InvariantCulture)
                  + " samples=" + _count.ToString(CultureInfo.InvariantCulture) + " max_gap_seconds=" + ((long)_maxGapSeconds).ToString(CultureInfo.InvariantCulture)
                  + " distinct_values=" + _hist.Count.ToString(CultureInfo.InvariantCulture)
                  + " unit=pips min=" + f(min) + " median=" + f(median) + " mean=" + f(_sum / _count) + " p95=" + f(Pct(95)) + " p99=" + f(Pct(99)) + " max=" + f(max));
            foreach (KeyValuePair<long, long> kv in _hist)
                Print("SPREADHIST kind=" + kind + " seq=" + _seq.ToString(CultureInfo.InvariantCulture) + " pips=" + f(kv.Key / 10000.0) + " count=" + kv.Value.ToString(CultureInfo.InvariantCulture));
        }
    }
}
'''


_FEED = r'''using System;
using System.Globalization;
using System.Reflection;
using cAlgo.API;

namespace Quorum
{
    [Robot(TimeZone = TimeZones.UTC, AccessRights = AccessRights.None)]
    public class QuorumFeedExport : Robot
    {
        [Parameter("Closed M5 candles to export (most recent)", DefaultValue = 2000, MinValue = 10)]
        public int Want { get; set; }

        [Parameter("Keep running and print each newly closed candle", DefaultValue = false)]
        public bool KeepRunning { get; set; }

        private Bars _bars;
        private DateTime _lastPrinted = DateTime.MinValue;

        private static string P(double d) { return d.ToString(CultureInfo.InvariantCulture); }

        private void Emit(int i)
        {
            DateTime t = _bars.OpenTimes[i];
            Print("FEEDBAR " + t.ToString("yyyy-MM-ddTHH:mm:ssZ") + " " + P(_bars.OpenPrices[i]) + " " + P(_bars.HighPrices[i]) + " " + P(_bars.LowPrices[i]) + " " + P(_bars.ClosePrices[i]));
            _lastPrinted = t;
        }

        protected override void OnStart()
        {
            _bars = MarketData.GetBars(TimeFrame.Minute5, Symbol.Name);
            MethodInfo more = _bars.GetType().GetMethod("LoadMoreHistory", Type.EmptyTypes);
            int guard = 0;
            while (more != null && _bars.Count < Want + 1 && guard++ < 500)
            {
                int loaded = 0;
                try { loaded = Convert.ToInt32(more.Invoke(_bars, null), CultureInfo.InvariantCulture); } catch (Exception) { break; }
                if (loaded <= 0) break;
            }
            int end = _bars.Count - 1;                 // index of the still-forming bar: never exported
            int start = Math.Max(0, end - Want);
            Print("FEEDINFO kind=NATIVE_CTRADER_BARS symbol=" + Symbol.Name + " timeframe=M5 is_backtesting=" + IsBacktesting.ToString()
                  + " bars_available=" + _bars.Count.ToString(CultureInfo.InvariantCulture) + " requested=" + Want.ToString(CultureInfo.InvariantCulture)
                  + " exported=" + (end - start).ToString(CultureInfo.InvariantCulture) + " closed_candles_only=true forming_bar_excluded=true timestamps=bar_open_UTC"
                  + " source=cTrader native bars (not the Quorum carrier CSV)");
            for (int i = start; i < end; i++) Emit(i);
            Print("FEEDINFO done_history first=" + (end > start ? _bars.OpenTimes[start].ToString("yyyy-MM-ddTHH:mm:ssZ") : "none")
                  + " last=" + (end > start ? _bars.OpenTimes[end - 1].ToString("yyyy-MM-ddTHH:mm:ssZ") : "none"));
            if (KeepRunning) _bars.BarOpened += OnBarOpened;
            else Stop();
        }

        private void OnBarOpened(BarOpenedEventArgs e)
        {
            int closed = _bars.Count - 2;
            if (closed >= 0 && _bars.OpenTimes[closed] > _lastPrinted) Emit(closed);
        }
    }
}
'''


def spec_cbot():
    return _HEAD.format(what="symbol specification") + _SPEC


def spread_cbot():
    return _HEAD.format(what="live spread monitor") + _SPREAD


def feed_cbot():
    return _HEAD.format(what="native M5 candle export") + _FEED


def all_cbots():
    out = {"QuorumStepIndexSpec.cs": spec_cbot(), "QuorumSpreadMonitor.cs": spread_cbot(), "QuorumFeedExport.cs": feed_cbot()}
    for n, t in out.items():
        if not has_no_order_calls(t) or any(w in t for w in ("ExecuteOrders", "ExecuteMarket", "PlaceLimit", "PlaceStop", "ModifyPosition", "ClosePosition", "ModifyPendingOrder", "CancelPendingOrder", "AccessRights.FullAccess")):
            raise RuntimeError(f"{n} failed the no-trading lint")
    return out
