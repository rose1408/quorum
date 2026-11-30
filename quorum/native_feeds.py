"""Optional native Deriv public / already-open MT5 demo terminal data readers."""
from __future__ import annotations

import json
import math
import re
import time
from dataclasses import asdict
from pathlib import Path

from .instruments import Instrument
from .feed_bridge import ingest, bind_source

DERIV_URL = "wss://api.derivws.com/trading/v1/options/ws/public"
DERIV_TF = (60,120,180,300,600,900,1800,3600,7200,14400,28800,86400)
MT5_TF = {60:"TIMEFRAME_M1",300:"TIMEFRAME_M5",900:"TIMEFRAME_M15",1800:"TIMEFRAME_M30",
          3600:"TIMEFRAME_H1",14400:"TIMEFRAME_H4",86400:"TIMEFRAME_D1"}


def deriv_request(payload):
    # No token, login, subscriptions, or order methods; caller builds a fixed history request.
    try:
        import websocket
    except ImportError:
        raise ValueError("install optional websocket-client dependency") from None
    if set(payload) - {"ticks_history","style","end","granularity","count","req_id"} or payload.get("style")!="candles":
        raise ValueError("only candle history permitted")
    ws = websocket.create_connection(DERIV_URL, timeout=20, redirect_limit=0)
    try:
        ws.send(json.dumps(payload))
        raw = ws.recv()
        if len(raw)>4_000_000:
            raise ValueError("oversize Deriv response")
        return json.loads(raw)
    finally:
        ws.close()


def deriv_snapshot(symbol, provider_symbol, timeframe, count=1000, request=deriv_request):
    if not re.fullmatch(r"\w{2,30}",provider_symbol) or timeframe not in DERIV_TF or not 1<=count<=5000:
        raise ValueError("invalid Deriv history request")
    reply = request({"ticks_history":provider_symbol,"style":"candles","end":"latest",
                     "granularity":timeframe,"count":count,"req_id":1})
    if reply.get("error") or reply.get("msg_type")!="candles" or reply.get("req_id")!=1:
        raise ValueError("Deriv history request failed")
    echo = reply.get("echo_req",{})
    if echo.get("ticks_history")!=provider_symbol or echo.get("granularity")!=timeframe:
        raise ValueError("Deriv source identity not confirmed")
    if not reply.get("candles"):
        raise ValueError("Deriv returned no candles")
    return {"symbol":symbol,"source":"deriv_public","timeframe_seconds":timeframe,"candles":reply["candles"]}


def mt5_snapshot(spec, mt5=None, now=None):
    """Read the already logged-in demo terminal only. No credentials or trade requests."""
    if mt5 is None:
        try:
            import MetaTrader5 as mt5
        except ImportError:
            raise ValueError("install MetaTrader5 on Windows") from None
    now = int(time.time()) if now is None else now
    tf, symbol = spec["timeframe_s"], spec["provider_symbol"]
    if tf not in MT5_TF or not isinstance(symbol,str) or not symbol or len(symbol)>64:
        raise ValueError("invalid MT5 symbol/timeframe")
    terminal = spec.get("terminal_path")
    if not terminal or not Path(terminal).is_absolute():
        raise ValueError("explicit local MT5 terminal path required")
    if not mt5.initialize(terminal, timeout=10000):
        raise ValueError("MT5 initialization failed")
    try:
        account, info = mt5.account_info(), mt5.symbol_info(symbol)
        if account is None or info is None or account.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
            raise ValueError("MT5 demo account and symbol required")
        if account.company != spec["expected_company"] or account.server != spec["expected_server"] or info.name != symbol:
            raise ValueError("MT5 broker or symbol mismatch")
        tick = mt5.symbol_info_tick(symbol)
        if tick is None or not 0 <= now-int(tick.time)<=300 or tick.bid<=0 or tick.ask<tick.bid:
            raise ValueError("MT5 quote stale or invalid")
        step = float(info.trade_tick_size)
        lot = float(info.volume_min)
        if not all(math.isfinite(v) and v>0 for v in (step,lot,float(info.trade_tick_value_loss))):
            raise ValueError("MT5 loss metadata invalid")
        # order_calc_profit is a calculation, not an order. Cross-check both loss directions.
        delta = step * 100
        if tick.bid<=delta:
            raise ValueError("MT5 price too small for cross-check")
        long_loss = mt5.order_calc_profit(mt5.ORDER_TYPE_BUY,symbol,lot,tick.ask,tick.ask-delta)
        short_loss = mt5.order_calc_profit(mt5.ORDER_TYPE_SELL,symbol,lot,tick.bid,tick.bid+delta)
        if long_loss is None or short_loss is None or not all(math.isfinite(v) and v<0 for v in (long_loss,short_loss)):
            raise ValueError("MT5 monetary loss cross-check failed")
        measured = max(-long_loss,-short_loss)/(100*lot)
        reported = float(info.trade_tick_value_loss)
        if abs(measured-reported)/max(measured,reported)>.05:
            raise ValueError("MT5 reported/calculated tick loss mismatch")
        instrument = Instrument(spec["symbol"],"mt5_demo",account.currency,now,step,max(measured,reported),
                                float(info.trade_contract_size),lot,float(info.volume_max),float(info.volume_step),True)
        instrument.validate(now)
        count = spec.get("count",5000)
        if not isinstance(count,int) or not 1<=count<=50000:
            raise ValueError("invalid MT5 history size")
        rows = mt5.copy_rates_from_pos(symbol,getattr(mt5,MT5_TF[tf]),1,count)
        if rows is None or len(rows)==0:
            raise ValueError("MT5 returned no completed candles")
        candles = [{"epoch":int(row["time"]),**{k:float(row[k]) for k in ("open","high","low","close")}} for row in rows]
        return {"symbol":spec["symbol"],"source":spec["provider"],"timeframe_seconds":tf,"candles":candles},instrument
    finally:
        mt5.shutdown()


def collect_native(spec, root, now=None):
    provider,symbol,tf=spec["provider"],spec["symbol"],spec["timeframe_s"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}",symbol) or spec["source"]!=provider or spec.get("utc_offset",0)!=0:
        raise ValueError("invalid native feed identity")
    expected="research-data/"+provider+"/"+symbol+"-"+str(tf)+".csv"
    if spec["csv"]!=expected:
        raise ValueError("native feed must use isolated dataset path")
    if provider=="deriv_public":
        snap=deriv_snapshot(symbol,spec["provider_symbol"],tf,spec.get("count",1000))
        instrument=None
    elif provider in ("deriv_mt5","exness_mt5"):
        snap,instrument=mt5_snapshot(spec,now=now)
    else:
        raise ValueError("unsupported native provider")
    identity={k:spec.get(k) for k in ("provider","symbol","provider_symbol","timeframe_s","expected_company","expected_server")}
    bind_source(root/expected,identity)
    added=ingest(snap,root/expected,tf,now=now)
    return added,instrument
