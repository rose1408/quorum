"""Independent pure-Python reference for the discovery templates' raw signals (Pine v5 semantics: RMA/Wilder smoothing,
SMA-seeded EMA, population stdev). It exists so the exported C# can be compared bar-by-bar in the real cTrader environment.
It is a reference for comparison, not proof that either side is right."""


def _sma(x, n):
    out = [None] * len(x)
    s = 0.0
    for i, v in enumerate(x):
        s += v
        if i >= n:
            s -= x[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def ema(x, n):
    out, a = [None] * len(x), 2.0 / (n + 1)
    for i in range(len(x)):
        if i == n - 1:
            out[i] = sum(x[:n]) / n
        elif i >= n:
            out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def rma(x, n):
    out = [None] * len(x)
    for i in range(len(x)):
        if i == n - 1:
            out[i] = sum(x[:n]) / n
        elif i >= n:
            out[i] = (out[i - 1] * (n - 1) + x[i]) / n
    return out


def atr(candles, n=14):
    tr = []
    for i, c in enumerate(candles):
        tr.append(c.high - c.low if i == 0 else max(c.high - c.low, abs(c.high - candles[i - 1].close), abs(c.low - candles[i - 1].close)))
    return rma(tr, n)


def rsi(close, n=14):
    up = [0.0] + [max(close[i] - close[i - 1], 0.0) for i in range(1, len(close))]
    dn = [0.0] + [max(close[i - 1] - close[i], 0.0) for i in range(1, len(close))]
    ru, rd = rma(up, n), rma(dn, n)
    out = [None] * len(close)
    for i in range(len(close)):
        if ru[i] is not None and rd[i] is not None:
            out[i] = 100.0 if rd[i] == 0 else 100 - 100 / (1 + ru[i] / rd[i])
    return out


def stdev(x, n):
    out, m = [None] * len(x), _sma(x, n)
    for i in range(n - 1, len(x)):
        out[i] = (sum((v - m[i]) ** 2 for v in x[i - n + 1:i + 1]) / n) ** 0.5
    return out


def signals(candles, cand):
    """[(bar_index, 'Buy'|'Sell')] for every bar where the raw long/short condition holds and ATR > 0 (no position gating)."""
    close, high, low = [c.close for c in candles], [c.high for c in candles], [c.low for c in candles]
    a = atr(candles)
    p, out = cand.params, []
    if cand.template == "ema_cross":
        ef, es = ema(close, p[0]), ema(close, p[1])
    elif cand.template == "rsi_revert":
        r = rsi(close)
    elif cand.template == "band_revert":
        bm, bs = _sma(close, 30), stdev(close, 30)
    for i in range(len(candles)):
        if a[i] is None or a[i] <= 0:
            continue
        lo = sh = False
        if cand.template == "ema_cross":
            if i >= 1 and None not in (ef[i], es[i], ef[i - 1], es[i - 1]):
                lo, sh = ef[i] > es[i] and ef[i - 1] <= es[i - 1], ef[i] < es[i] and ef[i - 1] >= es[i - 1]
        elif cand.template == "rsi_revert":
            if r[i] is not None:
                lo, sh = r[i] < p[0], r[i] > p[1]
        elif cand.template == "donchian_break":
            n = p[0]
            if i >= n:
                lo, sh = close[i] > max(high[i - n:i]), close[i] < min(low[i - n:i])
        elif cand.template == "band_revert":
            if bm[i] is not None:
                lo, sh = close[i] < bm[i] - p[0] * bs[i], close[i] > bm[i] + p[0] * bs[i]
        elif cand.template == "momentum":
            n = p[0]
            if i >= n:
                ch = close[i] - close[i - n]
                lo, sh = ch > a[i], ch < -a[i]
        if lo:
            out.append((i, "Buy"))
        elif sh:
            out.append((i, "Sell"))
    return out
