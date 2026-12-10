"""Owner-supplied Exness MT5 contract evidence for ONE account and ONE symbol, kept append-only with explicit provenance.

Profile key: XAUUSDm@Exness-MT5Real28/Standard. This is NOT the original XAUUSD "Pro" research profile and NOT the BIQUOTE_AGGREGATE feed the stored
XAUUSD research candles come from. Nothing here is transferred to any other symbol, account type or feed; trading costs, swap rates, spreads and
historical feed identity are not assumed equal across them.

Statuses:
  OWNER_OBSERVED_VERIFIED  read directly from the owner's MT5 terminal by the read-only QuorumSymbolSpec script on 2026-12-10 (account and symbol specific)
  BROKER_SUPPORT_CONFIRMED stated by Exness support to the owner; not read from the terminal
  DERIVED_CONSISTENT       computed here from the verified fields and equal to a stated value
  DERIVED_NOT_VERIFIED     computed here and not independently stated by the broker
  UNVERIFIED               not established; still a gate for anything that needs it
Rows are written to lab_instrument_evidence (append-only). No row uses status VERIFIED, so nothing here touches step_index_spec.REQUIRED_VERIFICATIONS or any gate.
"""
from __future__ import annotations
import hashlib, json

PROFILE = "XAUUSDm@Exness-MT5Real28/Standard"
SOURCE_SCRIPT = "owner-run read-only MQL5 script QuorumSymbolSpec (0 errors, 0 warnings), Exness-MT5Real28, 2026-12-10"
SOURCE_SUPPORT = "Exness support reply relayed by the owner, 2026-12-10"
OBSERVED_ON = "2026-12-10"

OBSERVED = {
    "broker": "Exness", "account_type": "Standard", "server": "Exness-MT5Real28", "account_currency": "USD", "broker_symbol": "XAUUSDm",
    "digits": 3, "point_size": 0.001, "tick_size": 0.001, "tick_value_usd": 0.10, "tick_value_profit_usd": 0.10, "tick_value_loss_usd": 0.10,
    "contract_size": 100, "volume_min": 0.01, "volume_max": 200, "volume_step": 0.01,
    "swap_long_points": -627.4, "swap_short_points": 0, "swap_mode": "SYMBOL_SWAP_MODE_POINTS",
    "server_time_sample": "2026-12-10 06:20:49", "gmt_time_sample": "2026-12-10 06:20:49",
}
SUPPORT = {
    "pip_size": 0.01, "pip_value_usd_per_standard_lot": 1.00, "point_value_usd_per_standard_lot": 0.10, "server_timezone": "UTC+0 year-round",
    "rollover_summer_utc": "21:00", "rollover_winter_utc": "22:00", "triple_swap_day": "Wednesday",
    "native_mt5_history": "Bid OHLC; bar-opening timestamps in server time",
}
NOT_ESTABLISHED = (
    ("spread_distribution", "no spread distribution observed for this account and symbol"),
    ("commission", "commission not supplied; Standard accounts usually have none but this is not assumed"),
    ("margin_and_leverage", "not supplied"),
    ("trade_and_quote_sessions", "session schedule not supplied"),
    ("swap_rate_equivalence_with_xauusd_pro", "NOT assumed: swap, spread and costs of XAUUSDm Standard are not taken to equal the original XAUUSD Pro research profile"),
    ("historical_feed_identity", "NOT assumed: the stored XAUUSD research candles are BIQUOTE_AGGREGATE; their identity with this account's MT5 bars is unestablished"),
    ("uploaded_file_provenance", "NOT assumed: previously uploaded historical files are not taken to originate from this account without owner provenance confirmation"),
)


def derived():
    o = OBSERVED
    out = []
    tv = round(o["tick_size"] * o["contract_size"], 10)
    out.append(("tick_value_consistency", {"tick_size_x_contract_size": tv, "observed_tick_value": o["tick_value_usd"], "equal": abs(tv - o["tick_value_usd"]) < 1e-9},
                "DERIVED_CONSISTENT", "tick size x contract size equals the observed tick value"))
    pv = round(SUPPORT["pip_size"] * o["contract_size"], 10)
    out.append(("pip_value_consistency", {"pip_size_x_contract_size": pv, "support_pip_value": SUPPORT["pip_value_usd_per_standard_lot"], "equal": abs(pv - SUPPORT["pip_value_usd_per_standard_lot"]) < 1e-9},
                "DERIVED_CONSISTENT", "pip size x contract size equals the stated pip value"))
    out.append(("server_equals_gmt_sample", {"server": o["server_time_sample"], "gmt": o["gmt_time_sample"], "equal": o["server_time_sample"] == o["gmt_time_sample"]},
                "DERIVED_CONSISTENT", "one sample at 2026-12-10 (winter); consistent with the stated UTC+0 server time, not a test of summer time"))
    out.append(("swap_long_usd_per_lot_per_night_if_points_x_tick_value", round(o["swap_long_points"] * o["tick_value_usd"] / o["tick_size"] * o["point_size"], 4),
                "DERIVED_NOT_VERIFIED", "swap points x point value per lot; assumes the points convention applies as read; the broker did not state a USD figure; Wednesday triple swap not applied"))
    return out


def records():
    rows = [(k, v, "OWNER_OBSERVED_VERIFIED", SOURCE_SCRIPT) for k, v in OBSERVED.items()]
    rows += [(k, v, "BROKER_SUPPORT_CONFIRMED", SOURCE_SUPPORT) for k, v in SUPPORT.items()]
    rows += [(k, v, s, SOURCE_SCRIPT + " / " + SOURCE_SUPPORT) for k, v, s, n in [(a, b, c, d) for a, b, c, d in derived()]]
    rows += [(k, None, "UNVERIFIED", n) for k, n in NOT_ESTABLISHED]
    return rows


def _id(field, value, status):
    return hashlib.sha256(f"{PROFILE}|{field}|{json.dumps(value, sort_keys=True)}|{status}".encode()).hexdigest()[:24]


def seed(backend, now):
    """Idempotent and append-only. Returns the number of rows newly appended. Never modifies or deletes any evidence."""
    from .step_index_spec import SCHEMA
    for sql in SCHEMA:
        backend.query(sql)
    added = 0
    for field, value, status, note in records():
        eid = _id(field, value, status)
        if backend.query("SELECT 1 FROM lab_instrument_evidence WHERE evidence_id=?", [eid]):
            continue
        source = SOURCE_SUPPORT if status == "BROKER_SUPPORT_CONFIRMED" else SOURCE_SCRIPT
        backend.query("INSERT INTO lab_instrument_evidence VALUES (?,?,?,?,?,?,?,?,?,?)",
                      [eid, PROFILE, field, json.dumps(value, sort_keys=True), status, source, OBSERVED_ON, note if status in ("UNVERIFIED", "DERIVED_NOT_VERIFIED", "DERIVED_CONSISTENT") else "", int(now), "runner-seed"])
        added += 1
    return added
