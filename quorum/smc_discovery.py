"""Quorum SMC/S-R discovery family (smc-sr-v1): the three owner-supplied strategy ideas as bounded, pre-registered Pine candidates.

Research only; no orders. The family is separate from step-discovery-v1: its own candidates, labels and ledger family, so nothing already
tested, rejected or spent is touched. It runs through the SAME gates as every other discovery (training screen, parameter-neighbour check,
one holdout look per round with the shared multiple-testing penalty, stress costs, timing nulls). Nothing here is tuned after a result.

Candidates (all pre-registered; the pool below is the entire search space):
  sr_zone      Candidate 2: S/R zones from confirmed pivots (touches, departure, polarity flip, proximity) + engulfing/star + EMA cross.
  sr_nomatch   Ablations of Candidate 2 (pattern only, or EMA cross only) so the research can learn which confluence carries the result.
  sweep_mtf    Candidate 1 (simplified): H1 and M15 structure agree, unmitigated M15 POI (fair value gap or order block), M5 liquidity sweep.
  hybrid       Candidate 3: Candidate 2 zones, only in the H1 trend direction, optionally with an RSI divergence confirmation.
Not implemented, because the data does not exist here: VWAP and volume filters (candles carry no volume). Nothing is approximated with a stand-in.
Known simplifications of Candidate 1: the order block is the candle before a displacement bar; the conservative entry is a market entry on the M5
CHoCH close, not a limit order on the pullback.
All higher-timeframe data come from closed bars only (request.security), pivots are used only after N bars confirm them, entries fill at the next open.
"""
from __future__ import annotations
import random
from dataclasses import dataclass

FAMILY = "smc-sr-v1"
MAX_TOTAL = 40
SYMBOLS = ("XAUUSD", "US30", "BTCUSD")        # the three owner-selected pairs this family researches


def sr_zone_source(min_touches=2, ema=20, buf=0.5, n=3, use_pattern=True, use_ma=True, h1_gate=False, rsi_div=False):
    PS, PL = ('PATS_', 'PATL_') if use_pattern else ('true', 'true')
    MS, ML = ('maS', 'maL') if use_ma else ('true', 'true')
    GS, GL = ('h1Dn', 'h1Up') if h1_gate else ('true', 'true')
    DS, DL = ('bar_index - divS <= 10', 'bar_index - divL <= 10') if rsi_div else ('true', 'true')
    return f'''//@version=5
strategy("QS {'hybrid' if (h1_gate or rsi_div) else 'sr_zone'} touches={min_touches} ema={ema} buf={buf} pat={int(use_pattern)} ma={int(use_ma)} h1={int(h1_gate)} div={int(rsi_div)}", overlay=true)
// Candidate 2 (S/R zone + reversal candle + EMA cross). Pivots are used only after N bars confirm them; fills are at the next open.
atr = ta.atr(14)
ma = ta.ema(close, {ema})
var zlo = array.new_float(16, 0.0)
var zhi = array.new_float(16, 0.0)
var zk = array.new_int(16, 0)
var zt = array.new_int(16, 0)
var zd = array.new_int(16, 0)
var zb = array.new_int(16, 0)
var zx = array.new_int(16, 0)
var zl = array.new_int(16, -1000)
var float slP = na
var float tpP = na
ph = high[{n}] == ta.highest(high, {2*n+1}) and high[{n}] > ta.highest(high, {n})
pl = low[{n}] == ta.lowest(low, {2*n+1}) and low[{n}] < ta.lowest(low, {n})
rsi = ta.rsi(close, 14)
var float pLowP = na
var float pLowR = na
var float pHighP = na
var float pHighR = na
var int divL = -1000
var int divS = -1000
h1i = request.security(syminfo.tickerid, "60", bar_index)
h1ph = request.security(syminfo.tickerid, "60", high[2] == ta.highest(high, 5) and high[2] > ta.highest(high, 2) ? high[2] : na)
h1pl = request.security(syminfo.tickerid, "60", low[2] == ta.lowest(low, 5) and low[2] < ta.lowest(low, 2) ? low[2] : na)
var float h1H1 = na
var float h1H2 = na
var float h1L1 = na
var float h1L2 = na
if h1i != h1i[1] and not na(h1ph)
    h1H2 := h1H1
    h1H1 := h1ph
if h1i != h1i[1] and not na(h1pl)
    h1L2 := h1L1
    h1L1 := h1pl
h1Up = h1H1 > h1H2 and h1L1 > h1L2
h1Dn = h1H1 < h1H2 and h1L1 < h1L2
if pl
    if not na(pLowP) and low[{n}] < pLowP and rsi[{n}] > pLowR
        divL := bar_index
    pLowP := low[{n}]
    pLowR := rsi[{n}]
if ph
    if not na(pHighP) and high[{n}] > pHighP and rsi[{n}] < pHighR
        divS := bar_index
    pHighP := high[{n}]
    pHighR := rsi[{n}]
if bar_index > 40 and atr > 0
    for side = 0 to 1
        isp = side == 0 ? ph : pl
        if isp
            lvl = side == 0 ? high[{n}] : low[{n}]
            kind = side == 0 ? 1 : -1
            w = 0.25 * atr
            hit = -1
            free = -1
            old = 0
            for i = 0 to 15
                if array.get(zk, i) == kind and array.get(zx, i) == 0 and math.abs((array.get(zlo, i) + array.get(zhi, i)) / 2 - lvl) < 0.5 * atr
                    hit := i
                if array.get(zk, i) == 0 and free < 0
                    free := i
                if array.get(zb, i) < array.get(zb, old)
                    old := i
            if hit >= 0
                array.set(zt, hit, array.get(zt, hit) + 1)
                array.set(zlo, hit, math.min(array.get(zlo, hit), lvl - w))
                array.set(zhi, hit, math.max(array.get(zhi, hit), lvl + w))
            else
                slot = free >= 0 ? free : old
                array.set(zk, slot, kind)
                array.set(zlo, slot, lvl - w)
                array.set(zhi, slot, lvl + w)
                array.set(zt, slot, 1)
                array.set(zd, slot, 0)
                array.set(zb, slot, bar_index)
                array.set(zx, slot, 0)
                array.set(zl, slot, -1000)
    // rule 2: the pivot confirmed {n} bars before the pivot's own 10-bar departure window closed
    dph = ph[{10 - n}]
    dpl = pl[{10 - n}]
    if dph or dpl
        lvl2 = dph ? high[10] : low[10]
        away = dph ? high[10] - ta.lowest(low, 10) : ta.highest(high, 10) - low[10]
        if away >= 2.0 * atr
            for i = 0 to 15
                if array.get(zk, i) == (dph ? 1 : -1) and lvl2 >= array.get(zlo, i) and lvl2 <= array.get(zhi, i)
                    array.set(zd, i, 1)
    // rules 3 and 4: breaks, polarity flips, expiry
    for i = 0 to 15
        if array.get(zk, i) != 0
            if bar_index - array.get(zb, i) > 300
                array.set(zk, i, 0)
            else if array.get(zx, i) == 0
                if array.get(zk, i) == 1 and close > array.get(zhi, i) + 0.25 * atr
                    array.set(zx, i, bar_index)
                else if array.get(zk, i) == -1 and close < array.get(zlo, i) - 0.25 * atr
                    array.set(zx, i, bar_index)
            else if bar_index > array.get(zx, i)
                if bar_index - array.get(zx, i) > 50
                    array.set(zk, i, 0)
                else if array.get(zk, i) == 1 and low <= array.get(zhi, i) and close >= array.get(zlo, i)
                    array.set(zk, i, -1)
                    array.set(zx, i, 0)
                    array.set(zt, i, array.get(zt, i) + 1)
                else if array.get(zk, i) == -1 and high >= array.get(zlo, i) and close <= array.get(zhi, i)
                    array.set(zk, i, 1)
                    array.set(zx, i, 0)
                    array.set(zt, i, array.get(zt, i) + 1)
body1 = math.abs(close[1] - open[1])
rng1 = high[1] - low[1]
small = rng1 > 0 and body1 <= 0.3 * rng1
mid1 = (open[2] + close[2]) / 2
engS = close[1] > open[1] and close < open and open >= close[1] and close <= open[1]
engL = close[1] < open[1] and close > open and open <= close[1] and close >= open[1]
starS = close[2] > open[2] and close[2] - open[2] >= 0.6 * atr and small and math.min(open[1], close[1]) >= mid1 and close < open and close < mid1
starL = close[2] < open[2] and open[2] - close[2] >= 0.6 * atr and small and math.max(open[1], close[1]) <= mid1 and close > open and close > mid1
maS = (close < ma and close[1] >= ma[1]) or (close[1] < ma[1] and close[2] >= ma[2]) or (close[2] < ma[2] and close[3] >= ma[3])
maL = (close > ma and close[1] <= ma[1]) or (close[1] > ma[1] and close[2] <= ma[2]) or (close[2] > ma[2] and close[3] <= ma[3])
sel = -1
selSide = 0
PATS_ = engS or starS
PATL_ = engL or starL
if strategy.position_size == 0 and bar_index > 40 and atr > 0
    for i = 0 to 15
        ok = array.get(zk, i) != 0 and array.get(zx, i) == 0 and (array.get(zt, i) >= {min_touches} or array.get(zd, i) == 1) and math.abs((array.get(zlo, i) + array.get(zhi, i)) / 2 - close) <= 3.0 * atr and bar_index - array.get(zl, i) >= 20
        if ok and sel < 0
            if array.get(zk, i) == 1 and ta.highest(high, 3) >= array.get(zlo, i) and {PS} and {MS} and {GS} and {DS}
                sel := i
                selSide := -1
            else if array.get(zk, i) == -1 and ta.lowest(low, 3) <= array.get(zhi, i) and {PL} and {ML} and {GL} and {DL}
                sel := i
                selSide := 1
    if sel >= 0
        sl = selSide == -1 ? array.get(zhi, sel) + {buf} * atr : array.get(zlo, sel) - {buf} * atr
        tp = na
        for j = 0 to 15
            qj = array.get(zk, j) != 0 and array.get(zx, j) == 0 and (array.get(zt, j) >= {min_touches} or array.get(zd, j) == 1)
            if qj and selSide == -1 and array.get(zk, j) == -1 and array.get(zhi, j) < close
                tp := na(tp) ? array.get(zhi, j) : math.max(tp, array.get(zhi, j))
            if qj and selSide == 1 and array.get(zk, j) == 1 and array.get(zlo, j) > close
                tp := na(tp) ? array.get(zlo, j) : math.min(tp, array.get(zlo, j))
        if not na(tp) and math.abs(sl - close) <= 3.0 * atr and math.abs(tp - close) >= 1.5 * math.abs(sl - close)
            slP := sl
            tpP := tp
            array.set(zl, sel, bar_index)
            if selSide == -1
                strategy.entry("S", strategy.short, comment=str.tostring(math.abs(sl - close)) + "|" + str.tostring(math.abs(tp - close)))
            else
                strategy.entry("L", strategy.long, comment=str.tostring(math.abs(sl - close)) + "|" + str.tostring(math.abs(tp - close)))
if strategy.position_size > 0
    strategy.exit("XL", from_entry="L", stop=slP, limit=tpP)
if strategy.position_size < 0
    strategy.exit("XS", from_entry="S", stop=slP, limit=tpP)
'''


def sweep_source(poi="fvg", entry="aggr"):
    """Candidate 1 (simplified, pre-registered): H1 and M15 structure must agree, an unmitigated M15 POI (fair value gap or order block)
    must exist, then a liquidity sweep of the last confirmed M5 swing at the POI triggers the entry. Higher-timeframe data come only from
    CLOSED bars (request.security), pivots are used only after confirmation."""
    fvgUp = ('request.security(syminfo.tickerid, "15", low > high[2] and low - high[2] >= 0.3 * ta.atr(14) ? high[2] : na)',
             'request.security(syminfo.tickerid, "15", low > high[2] and low - high[2] >= 0.3 * ta.atr(14) ? low : na)')
    obUp = ('request.security(syminfo.tickerid, "15", close[1] < open[1] and close - open >= 1.5 * ta.atr(14) and close > high[1] ? low[1] : na)',
            'request.security(syminfo.tickerid, "15", close[1] < open[1] and close - open >= 1.5 * ta.atr(14) and close > high[1] ? high[1] : na)')
    obDn = ('request.security(syminfo.tickerid, "15", close[1] > open[1] and open - close >= 1.5 * ta.atr(14) and close < low[1] ? low[1] : na)',
            'request.security(syminfo.tickerid, "15", close[1] > open[1] and open - close >= 1.5 * ta.atr(14) and close < low[1] ? high[1] : na)')
    dLoE, dHiE = fvgUp if poi == "fvg" else obUp
    sLoE, sHiE = obDn
    if poi == "fvg":     # a bearish gap: the bar's high is below the low two bars earlier; the zone is [high, low[2]]
        sLoE = 'request.security(syminfo.tickerid, "15", high < low[2] and low[2] - high >= 0.3 * ta.atr(14) ? high : na)'
        sHiE = 'request.security(syminfo.tickerid, "15", high < low[2] and low[2] - high >= 0.3 * ta.atr(14) ? low[2] : na)'
    cons = entry == "cons"
    return f'''//@version=5
strategy("QS sweep_mtf poi={poi} entry={entry}", overlay=true)
// Candidate 1 (simplified). M5 base; H1 and M15 structure from confirmed pivots on CLOSED bars; unmitigated M15 POI; sweep of the last confirmed M5 swing.
atr = ta.atr(14)
atr15 = request.security(syminfo.tickerid, "15", ta.atr(14))
h1i = request.security(syminfo.tickerid, "60", bar_index)
m15i = request.security(syminfo.tickerid, "15", bar_index)
h1ph = request.security(syminfo.tickerid, "60", high[2] == ta.highest(high, 5) and high[2] > ta.highest(high, 2) ? high[2] : na)
h1pl = request.security(syminfo.tickerid, "60", low[2] == ta.lowest(low, 5) and low[2] < ta.lowest(low, 2) ? low[2] : na)
m15ph = request.security(syminfo.tickerid, "15", high[2] == ta.highest(high, 5) and high[2] > ta.highest(high, 2) ? high[2] : na)
m15pl = request.security(syminfo.tickerid, "15", low[2] == ta.lowest(low, 5) and low[2] < ta.lowest(low, 2) ? low[2] : na)
dLoN = {dLoE}
dHiN = {dHiE}
sLoN = {sLoE}
sHiN = {sHiE}
var float h1H1 = na
var float h1H2 = na
var float h1L1 = na
var float h1L2 = na
var float mH1 = na
var float mH2 = na
var float mL1 = na
var float mL2 = na
var float dLo = na
var float dHi = na
var int dBorn = 0
var float sLo = na
var float sHi = na
var int sBorn = 0
var float lqL = na
var float lqH = na
var float lhH = na
var float llL = na
var int sweepL = -1000
var int sweepS = -1000
var float swLow = na
var float swHigh = na
var float slP = na
var float tpP = na
var int entBar = 0
if h1i != h1i[1] and not na(h1ph)
    h1H2 := h1H1
    h1H1 := h1ph
if h1i != h1i[1] and not na(h1pl)
    h1L2 := h1L1
    h1L1 := h1pl
if m15i != m15i[1]
    if not na(m15ph)
        mH2 := mH1
        mH1 := m15ph
    if not na(m15pl)
        mL2 := mL1
        mL1 := m15pl
    if not na(dLoN)
        dLo := dLoN
        dHi := dHiN
        dBorn := bar_index
    if not na(sLoN)
        sLo := sLoN
        sHi := sHiN
        sBorn := bar_index
// M5 confirmed swings: liquidity (last swing low/high) and the last lower-high / higher-low for the CHoCH
p5h = high[2] == ta.highest(high, 5) and high[2] > ta.highest(high, 2)
p5l = low[2] == ta.lowest(low, 5) and low[2] < ta.lowest(low, 2)
if p5h
    lqH := high[2]
    lhH := high[2]
if p5l
    lqL := low[2]
    llL := low[2]
h1Up = h1H1 > h1H2 and h1L1 > h1L2
h1Dn = h1H1 < h1H2 and h1L1 < h1L2
mUp = mH1 > mH2 and mL1 > mL2
mDn = mH1 < mH2 and mL1 < mL2
if bar_index - dBorn > 600
    dLo := na
    dHi := na
if bar_index - sBorn > 600
    sLo := na
    sHi := na
// a POI is mitigated once price trades through it
if not na(dLo) and close < dLo
    dLo := na
    dHi := na
if not na(sHi) and close > sHi
    sLo := na
    sHi := na
// sweeps: a wick beyond the confirmed M5 swing, close back inside, at the POI
if bar_index > 60 and atr > 0 and not na(lqL) and low < lqL - 0.1 * atr and close > lqL and not na(dHi) and low <= dHi and low >= dLo - 0.5 * atr
    sweepL := bar_index
    swLow := low
if bar_index > 60 and atr > 0 and not na(lqH) and high > lqH + 0.1 * atr and close < lqH and not na(sLo) and high >= sLo and high <= sHi + 0.5 * atr
    sweepS := bar_index
    swHigh := high
if strategy.position_size == 0 and bar_index > 60 and atr > 0 and not na(atr15)
    longGo = h1Up and mUp and bar_index - sweepL <= {12 if cons else 3} and {"close > lhH and not na(lhH) and bar_index - sweepL >= 1" if cons else "bar_index == sweepL or bar_index - sweepL <= 3"}
    shortGo = h1Dn and mDn and bar_index - sweepS <= {12 if cons else 3} and {"close < llL and not na(llL) and bar_index - sweepS >= 1" if cons else "bar_index == sweepS or bar_index - sweepS <= 3"}
    if longGo
        sl = swLow - 0.2 * atr15
        tp = mH1
        if not na(tp) and tp > close and close - sl > 0 and tp - close >= 1.5 * (close - sl)
            slP := sl
            tpP := tp
            entBar := bar_index
            sweepL := -1000
            strategy.entry("L", strategy.long, comment=str.tostring(close - sl) + "|" + str.tostring(tp - close))
    else if shortGo
        sl = swHigh + 0.2 * atr15
        tp = mL1
        if not na(tp) and tp < close and sl - close > 0 and close - tp >= 1.5 * (sl - close)
            slP := sl
            tpP := tp
            entBar := bar_index
            sweepS := -1000
            strategy.entry("S", strategy.short, comment=str.tostring(sl - close) + "|" + str.tostring(close - tp))
if strategy.position_size > 0
    strategy.exit("XL", from_entry="L", stop=slP, limit=tpP)
    if bar_index - entBar >= 48
        strategy.close("L")
if strategy.position_size < 0
    strategy.exit("XS", from_entry="S", stop=slP, limit=tpP)
    if bar_index - entBar >= 48
        strategy.close("S")
'''


@dataclass(frozen=True)
class Candidate:
    template: str
    params: tuple          # ((name, value), ...) in a fixed order
    floor: float = 0.0     # not used by this family; kept so the shared round code can treat all candidates alike

    @property
    def label(self):
        return f"{self.template}[" + ",".join(f"{k}={v}" for k, v in self.params) + "]"

    def source(self):
        p = dict(self.params)
        if self.template == "sr_zone":
            return sr_zone_source(p["touches"], p["ema"], p["buf"])
        if self.template == "sr_ablation":
            return sr_zone_source(p["touches"], 20, p["buf"], use_pattern=p["pattern"], use_ma=p["ma"])
        if self.template == "sweep_mtf":
            return sweep_source(p["poi"], p["entry"])
        if self.template == "hybrid":
            return sr_zone_source(p["touches"], 20, 0.5, h1_gate=True, rsi_div=p["div"])
        raise ValueError(self.template)


def pool(floor=0.0):
    """Deterministic pool, fixed order: 8 + 8 + 4 + 4 = 24 candidates."""
    out = [Candidate("sr_zone", (("touches", t), ("ema", e), ("buf", b))) for t in (2, 3) for e in (20, 50) for b in (0.5, 1.0)]
    out += [Candidate("sr_ablation", (("touches", t), ("buf", b), ("pattern", pat), ("ma", ma))) for t in (2, 3) for b in (0.5, 1.0) for pat, ma in ((True, False), (False, True))]
    out += [Candidate("sweep_mtf", (("poi", poi), ("entry", en))) for poi in ("fvg", "ob") for en in ("aggr", "cons")]
    out += [Candidate("hybrid", (("touches", t), ("div", d))) for t in (2, 3) for d in (False, True)]
    return out[:MAX_TOTAL]


def neighbours(c):
    """Pool members of the same template that differ from c in exactly one parameter."""
    out = []
    for o in pool():
        if o.template == c.template and o != c and sum(a != b for a, b in zip(o.params, c.params)) == 1:
            out.append(o)
    return out


def stop_null(champ, h_trades, hold, cost, observed_net, *, seed, sims):
    """Stop-aware timing null for structural exits. Each observed trade keeps its side and the stop/target DISTANCES it recorded at entry
    (written into the entry comment as 'stop|target'); its start bar is drawn uniformly. Stop-first on ties. Returns P(random net >= observed)."""
    legs = []
    for t in h_trades:
        raw = str(t.get("entry_comment") or "")
        if "|" in raw:
            try:
                sd_, td_ = (float(x) for x in raw.split("|"))
            except ValueError:
                continue
            if sd_ > 0 and td_ > 0:
                legs.append((1 if t.get("side") in ("long", 1, "L") else -1, sd_, td_))
    if not legs or len(hold) < 3:
        return None
    rng, ge = random.Random(seed + 2), 0
    for _ in range(sims):
        net = 0.0
        for side, sd_, td_ in legs:
            i = rng.randrange(0, len(hold) - 1)
            e = hold[i].close
            stop, tgt = e - side * sd_, e + side * td_
            px = hold[-1].close
            for j in range(i + 1, len(hold)):
                b = hold[j]
                if (side == 1 and b.low <= stop) or (side == -1 and b.high >= stop):
                    px = stop
                    break
                if (side == 1 and b.high >= tgt) or (side == -1 and b.low <= tgt):
                    px = tgt
                    break
            net += (side * (px - e) - cost) / e
        ge += net >= observed_net
    return (1 + ge) / (1 + sims)


NULL_LIMITATIONS = (
    "Both nulls are TIMING nulls with a fixed side mix; they do not test the zone, pattern or sweep definitions themselves.",
    "The stop-aware null reuses each observed trade's own stop and target distances at random start bars (stop-first on ties).",
    "Bars within a holdout are serially dependent and random entries may overlap, so p-values are approximate, not exact.",
    "A small p-value is exploratory evidence on one holdout window, not proof of an edge or of future profit.",
)
