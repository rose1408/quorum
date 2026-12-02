"""Explicit, read-only intraday market data adapters. No trading endpoints."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

from .feed_bridge import ingest, bind_source


class ProviderError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


KRAKEN = {"BTCUSD": "BTC/USD", "ETHUSD": "ETH/USD", "LTCUSD": "LTC/USD", "XRPUSD": "XRP/USD"}
FOREX = {s: s[:3] + "/" + s[3:] for s in
         ("EURUSD","GBPUSD","USDJPY","AUDUSD","USDCAD","USDCHF","NZDUSD")}
INTERVALS = {60:"1min",300:"5min",900:"15min",1800:"30min",3600:"1h",14400:"4h"}


def get_json(url, params):
    """Bounded retry for transient errors; never log credential-bearing URLs."""
    request = Request(url + "?" + urlencode(params), headers={"User-Agent":"QuorumResearch/0.1","Accept":"application/json"})
    opener = build_opener(NoRedirect())
    for attempt in range(3):
        try:
            with opener.open(request, timeout=20) as response:
                body = response.read(4_000_001)
                if len(body) > 4_000_000:
                    raise ProviderError("response too large")
                return json.loads(body)
        except HTTPError as exc:
            if exc.code not in (429,500,502,503,504):
                raise ProviderError("provider HTTP " + str(exc.code)) from None
            retry = exc.headers.get("Retry-After", "")
            delay = int(retry) if retry.isdigit() else 2 ** attempt
            if delay > 60:
                raise ProviderError("provider cooldown exceeds retry budget") from None
        except (URLError, TimeoutError):
            delay = 2 ** attempt
        except (ValueError, UnicodeError):
            raise ProviderError("invalid provider JSON") from None
        if attempt < 2:
            time.sleep(max(delay, 1))
    raise ProviderError("provider temporarily unavailable")


def kraken_snapshot(payload, symbol, timeframe):
    pair = KRAKEN[symbol]
    if payload.get("error"):
        raise ProviderError("Kraken rejected request")
    result = payload.get("result", {})
    rows = result.get(pair)
    if not isinstance(rows, list) or not rows:
        raise ProviderError("unexpected Kraken pair or empty data")
    # Kraken always includes the current uncommitted interval as the last row.
    if any(len(r) != 8 for r in rows) or any(a[0] >= b[0] for a,b in zip(rows,rows[1:])):
        raise ProviderError("invalid Kraken candles")
    return {"symbol":symbol,"source":"kraken_spot","timeframe_seconds":timeframe,
            "candles":[dict(zip(("epoch","open","high","low","close"),r[:5])) for r in rows[:-1]]}


def twelve_snapshot(payload, symbol, timeframe):
    if payload.get("status") == "error":
        raise ProviderError("Twelve Data rejected request")
    meta = payload.get("meta", {})
    if meta.get("symbol") != FOREX[symbol] or meta.get("interval") != INTERVALS[timeframe]:
        raise ProviderError("unexpected Twelve Data instrument or interval")
    rows = payload.get("values")
    if not isinstance(rows, list) or not rows:
        raise ProviderError("empty Twelve Data candles")
    def convert(row):
        ts = int(datetime.strptime(row["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())
        return {"epoch":ts, **{k:row[k] for k in ("open","high","low","close")}}
    return {"symbol":symbol,"source":"twelve_data_forex","timeframe_seconds":timeframe,
            "candles":[convert(row) for row in rows]}


def collect(spec, root, request=get_json, now=None):
    """Opt-in collection. Provider identity, symbol and timeframe are explicit."""
    provider, symbol, tf = spec["provider"], spec["symbol"], spec["timeframe_s"]
    if provider in ("deriv_public","deriv_mt5","exness_mt5"):
        from .native_feeds import collect_native
        return collect_native(spec,root,now=now)[0]
    if spec["source"] != provider or spec.get("utc_offset", 0) != 0 or tf not in INTERVALS:
        raise ProviderError("provider, UTC or timeframe mismatch")
    # Keep automatic provider files under a dedicated namespace, preventing accidental feed mixing.
    expected = "research-data/" + provider + "/" + symbol + "-" + str(tf) + ".csv"
    if spec["csv"] != expected:
        raise ProviderError("use the provider-specific dataset path: " + expected)
    if provider == "kraken_spot" and symbol in KRAKEN:
        data = request("https://api.kraken.com/0/public/OHLC", {"pair":KRAKEN[symbol],"interval":tf//60,"assetVersion":1})
        snapshot = kraken_snapshot(data,symbol,tf)
    elif provider == "twelve_data_forex" and symbol in FOREX:
        key = os.environ.get("QUORUM_TWELVEDATA_API_KEY")
        if not key:
            raise ProviderError("Twelve Data API key not configured")
        data = request("https://api.twelvedata.com/time_series",
                       {"symbol":FOREX[symbol],"interval":INTERVALS[tf],"timezone":"UTC","outputsize":5000,"apikey":key})
        snapshot = twelve_snapshot(data,symbol,tf)
    else:
        raise ProviderError("unsupported provider or instrument")
    if not snapshot["candles"]:
        raise ProviderError("no committed candles")
    bind_source(root/expected,{"provider":provider,"symbol":symbol,"timeframe_s":tf})
    return ingest(snapshot,root / expected,tf,now=now)
