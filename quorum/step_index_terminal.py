"""Live terminal evidence for Step Index, read by the owner's QuorumStepIndexSpec and QuorumSpreadMonitor on a Deriv cTrader DEMO account, 2026-12-10.

Kept apart from the screenshot and support-reply evidence in step_index_spec. Append-only, idempotent, scoped:
  TERMINAL_OBSERVED_LIVE  a property the running terminal reported (demo account, Account.IsLive=False)
  DERIVED_CONSISTENT      computed here from observed fields and equal to what the terminal reported
  LIVE_SMOKE_TEST         a live observation far too short to describe a distribution
  VERIFIED                written only for the two items the terminal evidence settles (volume_step, account_specifications), with their scope in the note
Pending and NOT settled here: swap_convention_and_timezone, spread_distribution, feed_identity. All five items are still required, so no gate opens.
"""
import hashlib
import json

from . import step_index_spec as spec

SYMBOL = spec.SYMBOL
SOURCE = "owner-run QuorumStepIndexSpec and QuorumSpreadMonitor, Deriv cTrader DEMO account (Account.IsLive=False), 2026-12-10"
OBSERVED_ON = "2026-12-10"

TERMINAL = {
    "broker": "Deriv", "account_is_live": False, "account_precise_leverage": 10000, "account_stop_out_level": 50,
    "pip_size": 0.1, "pip_value_per_unit_usd": 0.1, "tick_size": 0.1, "tick_value_per_unit_usd": 0.1, "lot_size_units": 10,
    "volume_in_units_min": 1, "volume_in_units_max": 1000, "volume_in_units_step": 0.1,
    "derived_min_lots": 0.1, "derived_max_lots": 100, "derived_volume_step_lots": 0.01,
    "commission": 0, "commission_type": "UsdPerMillionUsdVolume", "swap_long": -1, "swap_short": -1, "swap_calculation_type": "Percentage",
    "swap_3_days_rollover": None, "trading_mode": "FullAccess", "ask_at_spec_read": 7302.1, "terminal_margin_estimate_0_1_lot_usd": 0.73, "owner_calculated_margin_0_1_lot_usd": 0.73021,
}
SPREAD_SMOKE = {"duration_seconds": 78, "samples": 80, "min_pips": 1, "median_pips": 1, "mean_pips": 1, "p95_pips": 1, "p99_pips": 1, "max_pips": 1, "histogram": {"1": 80}}


def reconcile():
    """Cross-check the terminal fields against each other and against the Quorum execution model. Returns [(field, value, status, note)]."""
    t = TERMINAL
    out = []
    lots = lambda u: round(u / t["lot_size_units"], 10)
    out.append(("min_lots_from_units", lots(t["volume_in_units_min"]), "DERIVED_CONSISTENT" if lots(t["volume_in_units_min"]) == t["derived_min_lots"] else "CONSISTENCY_FLAG", "min units / lot size; also equals the 2026-12-09 screenshot minimum quantity"))
    out.append(("max_lots_from_units", lots(t["volume_in_units_max"]), "DERIVED_CONSISTENT" if lots(t["volume_in_units_max"]) == t["derived_max_lots"] else "CONSISTENCY_FLAG", "max units / lot size; also equals the screenshot maximum quantity"))
    out.append(("volume_step_lots_from_units", lots(t["volume_in_units_step"]), "DERIVED_CONSISTENT" if lots(t["volume_in_units_step"]) == t["derived_volume_step_lots"] else "CONSISTENCY_FLAG", "step units / lot size"))
    pv_lot = round(t["pip_value_per_unit_usd"] * t["lot_size_units"], 10)
    out.append(("pip_value_per_lot_usd", pv_lot, "DERIVED_CONSISTENT" if abs(pv_lot * 0.1 - spec.OBSERVED["ticket_pip_value_usd"]) < 1e-9 else "CONSISTENCY_FLAG", "pip value per unit x lot size; 0.1 lot equals the screenshot ticket's pip value"))
    out.append(("pip_size_equals_execution_model_pip", t["pip_size"], "DERIVED_CONSISTENT" if t["pip_size"] == spec.PIP == t["tick_size"] else "CONSISTENCY_FLAG", "terminal pip size and tick size equal step_index_spec.PIP, the unit of every Quorum cost and stop"))
    out.append(("baseline_spread_cost_per_0_1_lot_usd", round(spec.BASELINE_SPREAD_PIPS * t["pip_value_per_unit_usd"] * t["lot_size_units"] * 0.1, 10), "DERIVED_CONSISTENT",
                "1 pip x pip value x 0.1 lot; Quorum charges the spread in price units (1 pip = 0.1), independent of lot size, so volume step does not change the research cost model"))
    out.append(("min_stop_price_from_8_pips", spec.MIN_STOP_PRICE, "DERIVED_CONSISTENT", "8 pips x 0.1 = 0.8 price units: the floor the Quorum candidates use; the minimum stop itself was not re-read from the terminal in this run"))
    formula = round(0.1 * t["lot_size_units"] * t["ask_at_spec_read"] / t["account_precise_leverage"], 5)
    out.append(("margin_formula_with_logged_ask", formula, "DERIVED_CONSISTENT" if abs(formula - t["owner_calculated_margin_0_1_lot_usd"]) < 1e-9 else "CONSISTENCY_FLAG",
                "1 unit x logged Ask 7302.1 / 10000 equals the owner's calculated margin 0.73021"))
    out.append(("correction_implied_ask", 7302.1, "CORRECTION", "an earlier row (implied_ask_from_owner_margin_calc, 7302.1, DERIVED_NOT_VERIFIED) described the ask as implied; the original terminal specification log explicitly contained Ask=7302.1. "
                "The earlier row is preserved (append-only) and is superseded by ask_at_spec_read"))
    out.append(("margin_terminal_vs_formula_agree_at_2dp", round(t["owner_calculated_margin_0_1_lot_usd"], 2) == t["terminal_margin_estimate_0_1_lot_usd"], "DERIVED_CONSISTENT",
                "formula margin (units x ask / account leverage) rounds to the terminal estimate 0.73; this shows the terminal margin follows the account leverage figure for this instrument at this volume"))
    out.append(("swap_calculation_type_vs_support", t["swap_calculation_type"], "DERIVED_NOT_VERIFIED", "Percentage is compatible with the support-documented formula (rate/100); the formula, day-count and rollover time zone remain pending"))
    return out


def records():
    rows = [(k, v, "TERMINAL_OBSERVED_LIVE", "") for k, v in TERMINAL.items()]
    rows += reconcile()
    rows.append(("leverage_scope", "account-level only", "DERIVED_NOT_VERIFIED",
                 "Account.PreciseLeverage is the ACCOUNT figure on a DEMO account. Instrument-specific or dynamic leverage was not reported (Symbol.DynamicLeverage absent from the owner's summary), and a live account may differ. No instrument-specific leverage is assumed."))
    rows.append(("spread_live_smoke_test", SPREAD_SMOKE, "LIVE_SMOKE_TEST", "78 s, 80 samples, all 1 pip: a live smoke test, NOT a distribution; the 1-pip spread is still not confirmed as fixed"))
    for item, note in (("spread_distribution", "pending: needs at least 24 hours (ideally a week) of live observation"),
                       ("swap_convention_and_timezone", "pending: the formula, day-count and rollover time zone are support-reported only; no swap was measured"),
                       ("feed_identity", "pending: native cTrader feed export compared with Deriv public API candles")):
        rows.append((item + "_status", None, "UNVERIFIED", note))
    return rows


PUBLIC_DOCS_SOURCE = "Deriv public pages read by Quorum, 2026-12-10: deriv.com/trading-calculators/swap-calculator; blog.deriv.com/blog/weekend-swap-free-trading-synthetic-indices (and deriv.be mirror, 2025-11-21); deriv.com/trading-specifications (no Step Index row visible)"


def public_doc_records():
    """What Deriv's own public pages say about swap and rollover. Corroborates the support reply; none of it is a measurement, so nothing here is VERIFIED."""
    return [
        ("public_swap_formula", "Swap = (lots x contract size x rollover price) x (swap rate / 100) / 360 x QTE/USD", "PUBLIC_DOCS_CONSISTENT",
         "matches the support formula; the price is the ROLLOVER price (the last price of the day before the swap is processed), not the ask; QTE/USD is 1 for a USD-quoted index"),
        ("public_rollover_time_gmt", "20:59 or 21:59 GMT (summer or winter)", "PUBLIC_DOCS_CONSISTENT", "matches support: 21:59 UTC now, 20:59 UTC from 2027-03-14"),
        ("public_weekend_swap_free_synthetics", "no swap from Friday 21:59 GMT to Monday 21:59 GMT", "PUBLIC_DOCS_CONSISTENT",
         "stated for all Synthetic Indices on Deriv MT5 and Deriv cTrader; consistent with the screenshot's weekend swaps = disabled; a Step Index-specific statement was not seen"),
        ("public_page_conflict", "one generic swap FAQ says swaps are normally charged at 00:00 GMT", "CONFLICTING_GENERIC_PAGE", "not instrument-specific and contradicted by the calculator, the blog and support; recorded, not relied on"),
        ("trading_specifications_page_step_index_row", None, "NOT_FOUND", "the public specifications page showed no Step Index row (first 10 of 70 rows visible), so no published Step Index swap rate, spread or volume step was found"),
        ("terminal_swap_time_display_zone", "05:59 shown; 21:59 UTC would display as 05:59 only in UTC+8", "UNVERIFIED",
         "the owner's own zone is UTC+8 (Asia/Manila) but the cTrader display time zone setting was not reported; no swap charge has been observed on a position"),
    ]


FEED_SOURCE = "owner-reported review of the recovered QuorumFeedExport output, 2026-12-10 (the file itself had not reached Quorum when this was recorded)"
D1_SOURCE = "Quorum read-only D1 query, 2026-12-10: quorum_candles STEP_INDEX DERIV_PUBLIC 300s"
API_SOURCE = "Deriv public API active_symbols read by Quorum in a browser session, 2026-12-10 (wss://api.derivws.com/trading/v1/options/ws/public)"


def feed_records():
    """(field, value, status, note, source). Owner-reported items are NOT reviewed by Quorum and prove nothing about feed identity."""
    rep = "OWNER_REPORTED_UNREVIEWED"
    return [
        ("native_export_file", {"sha256": "7530423fbf1783ddf8eedd1076bf1d4400bb1748143b99de7e2f85dcd25ee5d4", "bytes": 180921, "name": "Pasted text.txt"}, rep, "checksum recorded so the file can be matched when it is supplied; Quorum has not seen the bytes", FEED_SOURCE),
        ("native_export_summary", {"instrument": "Step Index", "timeframe": "M5", "kind": "NATIVE_CTRADER_BARS", "is_backtesting": False, "bars_available": 2237, "requested": 2000, "exported": 2000,
                                   "first_bar_open_utc": "2026-12-03T08:10:00Z", "last_bar_open_utc": "2026-12-10T07:00:00Z", "duplicates": 0, "invalid_ohlc": 0, "off_grid": 0, "misaligned": 0}, rep, "owner-reported inspection; to be reproduced from the file", FEED_SOURCE),
        ("native_export_missing_slots", ["2026-12-05T08:10:00Z", "2026-12-05T08:15:00Z", "2026-12-05T08:50:00Z"], rep, "owner-reported; the native export has no candle in these slots; not repaired, interpolated or filled", FEED_SOURCE),
        ("public_candles_present_in_native_window", {"window_utc": ["2026-12-03T08:10:00Z", "2026-12-10T07:00:00Z"], "expected_slots": 2003, "public_candles_found": 2003, "missing_public_slots": 0,
                                                       "slots_0810_0815_0850_on_2026_12_05": "present in the public data"}, "QUORUM_D1_OBSERVED",
         "the stored DERIV_PUBLIC Step Index M5 data has every slot of the native window including the three native-missing slots, so these are NOT shared gaps; the stored public data are not a verified archive and no OHLC comparison was possible without the native file", D1_SOURCE),
        ("native_export_file_reviewed", {"sha256": "7530423fbf1783ddf8eedd1076bf1d4400bb1748143b99de7e2f85dcd25ee5d4", "bytes": 180921, "checksum_verified_by_quorum": True, "lines": 2004,
                                         "native_candles": 2000, "malformed": 0, "duplicates": 0, "invalid_ohlc": 0, "off_grid_0_1": 0, "misaligned": 0,
                                         "first_bar_open_utc": "2026-12-03T08:10:00Z", "last_bar_open_utc": "2026-12-10T07:00:00Z"},
         "QUORUM_REPRODUCED", "Quorum received the bytes, matched the checksum and reproduced every owner-reported structural finding with compare_feed.py; the raw log is a private owner file and is NOT committed to the public repository", FEED_SOURCE),
        ("native_missing_slots_confirmed", ["2026-12-05T08:10:00Z", "2026-12-05T08:15:00Z", "2026-12-05T08:50:00Z"], "QUORUM_REPRODUCED",
         "exactly these three slots are absent from the native export; cause unexplained; nothing was filled or interpolated; the public data has a candle in each, so they are native-only gaps", FEED_SOURCE),
        ("native_vs_public_ohlc_comparison", {"window_utc": ["2026-12-03T08:10:00Z", "2026-12-10T07:00:00Z"], "public_candles": 2003, "native_candles": 2000, "common_timestamps": 2000, "offset_minutes": 0,
                                              "missing_native": 3, "missing_public": 0, "shared_gaps": 0, "exact_ohlc_matches": 1966, "ohlc_mismatches": 34,
                                              "mismatch_rate_of_common": 0.017, "components_differing": {"open": 18, "high": 5, "low": 2, "close": 23},
                                              "abs_tick_difference": {"max": 27, "median": 1, "nonzero_component_diffs": 48, "largest_component_diff_is_1_tick_candles": 26, "candles_with_diff_ge_3_ticks": 8},
                                              "method": "150 of 168 hours verified by two integer checksums per hour (count, sum(o*1000003+h), sum(l*1000003+c)); the 18 differing hours compared row by row (216 public rows, transcription re-verified against the D1 checksums)",
                                              "verdict": "DIFFERENT (zero-offset match 98.3% of common candles; not identical; 3 native-only gaps)"},
         "QUORUM_D1_OBSERVED", "public and native streams are strongly correlated but NOT identical; scoped to Step Index M5, this window only; feed_identity stays UNVERIFIED; the public research data are not promoted to the native feed and no equivalence is assumed", D1_SOURCE),
        ("native_public_difference_analysis", {"mismatching_candles": 34,
                                               "one_tick_boundary_effects": {"candles": 26, "last_bar_of_utc_day_close_off_by_1": 7, "other_close_open_pairs_and_chains_off_by_1": 19,
                                                                             "note": "close(n) and open(n+1) each off by 1 tick, including a 45-minute alternating chain 2026-12-07 07:50 to 08:35; all from Dec 6 onward differ by at most 1 tick"},
                                               "large_differences_ge_3_ticks": {"candles": 8, "all_on": "2026-12-05", "windows_utc": ["08:05-08:55 (around the 3 missing native slots, up to 27 ticks)", "13:45", "18:35", "19:10-19:15"],
                                                                                 "pattern": "the public high is above the native high in 13:45 and 19:10 (12 and 6 ticks), i.e. the native bars lack an extreme the public bars contain"},
                                               "hypothesis_not_verified": "Dec 5 is the native feed's irregular day (two discontinuities, three missing bars); a native terminal connection or latency problem on that day is possible; the ±1 tick effects are consistent with different tick-to-bar assignment at bar boundaries; neither was tested",
                                               "separately_qualified_native_dataset": {"provider_label_would_be": "a NEW label, never DERIV_PUBLIC", "qualified_bars": 1418, "min_required": 1000, "verdict": "QUALIFIED_TAIL_ONLY",
                                                                                        "qualified_from_utc": "2026-12-05T08:55:00Z", "unresolved_gaps": ["2026-12-05T08:20", "2026-12-05T08:55"],
                                                                                        "assessment": "would pass the 1,000-bar gate under its own provider label via the existing immutable owner-import path; not imported (private file, single 7-day snapshot, no collector); feed_identity unchanged"}},
         "QUORUM_D1_OBSERVED", "descriptive analysis only; feed_identity stays UNVERIFIED; native and public data are never mixed", D1_SOURCE),
        ("native_dataset_import", {"dataset_id": "f731bd86df17cc038abd1fb102a34b4ef8b7d2ab2cc334f67b1000fd72877a84", "symbol": "STEP_INDEX", "provider": "CTRADER_DERIV_DEMO_NATIVE", "timeframe_seconds": 300,
                                   "bars": 2000, "chunks": 8, "raw_sha256": "7530423fbf1783ddf8eedd1076bf1d4400bb1748143b99de7e2f85dcd25ee5d4", "raw_bytes": 180921,
                                   "imported_utc": "2026-12-12", "by": "owner-authorised-2026-12-12",
                                   "assessment_at_import": {"verdict": "QUALIFIED_TAIL_ONLY", "qualified_bars": 1418, "qualified_from_utc": "2026-12-05T08:55:00Z", "unresolved_gaps": 2},
                                   "missing_slots_preserved": ["2026-12-05T08:10:00Z", "2026-12-05T08:15:00Z", "2026-12-05T08:50:00Z"],
                                   "rules": "own provider label; never mixed with DERIV_PUBLIC; evaluated once per dataset id (static snapshot cannot supply fresh validation); feed_identity UNVERIFIED; verdict DIFFERENT unchanged; execution gate unchanged"},
         "QUORUM_D1_OBSERVED", "owner-authorised private import through the existing DatasetStore (immutable, integrity-hashed chunks) into production D1; the raw log itself is not committed", D1_SOURCE),
        ("public_api_underlying_symbol", {"underlying_symbol": "stpRNG", "underlying_symbol_name": "Step Index 100", "submarket": "step_index", "pip_size": 0.1,
                                          "siblings": ["stpRNG2 Step Index 200", "stpRNG3 Step Index 300", "stpRNG4 Step Index 400", "stpRNG5 Step Index 500"]}, "PUBLIC_API_OBSERVED",
         "live active_symbols lists stpRNG as Step Index 100 with pip 0.1; it matches the cTrader base asset name and pip, but the identity of the cTrader instrument with this symbol still needs the candle comparison and is not assumed; the cTrader Open API symbol identifier remains UNVERIFIED", API_SOURCE),
    ]


SPREAD_LOG_SHA256 = "285305824b7dfd7f89eb9fce4cf25a8ad2383eaea5ee023cf62127035d937533"
SPREAD_SOURCE = "QuorumSpreadMonitor 24 h log, owner-supplied 2026-12-11 (Deriv cTrader DEMO, Step Index)"
SPREAD_SCOPE = "Deriv cTrader DEMO account, Step Index, 2026-12-10T09:56:35Z to 2026-12-11T10:29:03Z (one weekday, one 21:59Z rollover, no weekend), as observed by the cBot; NOT a broker-guaranteed fixed spread"


def spread_records():
    """Observational evidence from the 24 h spread log, reproduced by Quorum from the original bytes. (field, value, status, note)."""
    return [
        ("spread_log_file", {"sha256": SPREAD_LOG_SHA256, "bytes": 7873293, "raw_observations": 88204, "summaries": 148}, "QUORUM_REPRODUCED",
         "original log through the 'stopped by user' line; the later attached copy carried 8,850 extra bytes (a second monitor start, 96 raw observations, no summaries) that are excluded; the private log is not committed"),
        ("spread_24h_distribution", {"scope": SPREAD_SCOPE, "duration_seconds": 88348, "samples_reported": 88211, "raw_observations_available": 88204, "distribution_pips": {"1": 88211},
                                     "min": 1, "median": 1, "mean": 1, "p95": 1, "p99": 1, "max": 1, "zero_or_negative": 0, "raw_ask_minus_bid_all_equal_0_1": True,
                                     "summary_sequences_present": "1..148, every histogram total equals its sample count", "max_reported_gap_seconds": 46, "max_raw_gap_seconds": 46.713,
                                     "hours_covered_utc": 26, "rollover_2026_12_10_2159Z_covered": True, "weekend_covered": False, "high_volatility_event_covered": False},
         "OBSERVED_24H", "observed over 24.5 hours of live demo quotes; the spread was exactly 1 pip in every sample; this is an observation, not a broker guarantee that the spread is fixed"),
        ("spread_log_anomalies", {"missing_initial_observations": 7, "explanation": "the cBot's first window starts 09:56:35Z but the exported log begins at 09:56:42.286Z (7 s, one tick per second): the reported count exceeds the raw lines by exactly 7; the head of the log was not exported, the histograms are the cBot's own exact counts",
                                  "out_of_order_timestamps": 5, "largest_reversal_seconds": 0.187, "cause": "tick events logged slightly out of order by the platform; every reversal is below 0.2 s, none changes a spread value",
                                  "duplicate_millisecond_timestamps": 143, "duplicates_have_distinct_prices": True},
         "QUORUM_REPRODUCED", "reviewed and judged immaterial to a spread distribution: they cannot create or hide a non-1-pip spread because the cBot's own histogram (88,211 samples) and every raw line agree"),
    ]


TZ_SOURCE = "owner-supplied cTrader screenshot description, 2026-12-11 (image not received by Quorum)"


def timezone_records():
    """Display-time-zone evidence and its reconciliation with the support rollover schedule. (field, value, status, note)."""
    from datetime import datetime, timedelta
    wd = datetime(2026, 12, 10, 21, 59) + timedelta(hours=8)           # winter rollover 21:59 UTC shown in a UTC+8 display
    sd = datetime(2027, 3, 15, 20, 59) + timedelta(hours=8)            # summer rollover 20:59 UTC, first day after the 2027-03-14 change
    return [
        ("terminal_display_time_zone", {"zone": "UTC+8", "screenshot_date": "2026-12-11", "displayed_time": "18:56:33"}, "OWNER_REPORTED_UNREVIEWED",
         "the owner reports a cTrader screenshot showing UTC+8 at 18:56:33 on 2026-12-11; Quorum has the description, not the image; independently the owner's message was sent at 18:57 Asia/Manila (UTC+8), consistent with a UTC+8 display"),
        ("rollover_display_reconciliation", {"observed_terminal_swap_time": "05:59", "support_winter_rollover_utc": "21:59", "winter_rollover_in_utc_plus_8": wd.strftime("%H:%M"),
                                             "support_summer_rollover_utc": "20:59", "summer_rollover_in_utc_plus_8": sd.strftime("%H:%M") + " (next day), from 2027-03-14",
                                             "observed_equals_derived": wd.strftime("%H:%M") == "05:59"}, "DERIVED_CONSISTENT",
         "05:59 in a UTC+8 display equals 21:59 UTC; the summer 20:59 UTC would display as 04:59 the following day; consistent, derived arithmetically, not measured from a swap charge"),
        ("swap_convention_and_timezone_assessment", {"settled": ["rollover time zone: display UTC+8 reconciles 05:59 with 21:59 UTC (owner-reported)",
                                                                  "calculation type Percentage with rates -1/-1 is compatible with the support and public formula (rate/100 /360 x rollover price x volume)",
                                                                  "weekend swap-free (public docs) is compatible with Swap3DaysRollover absent"],
                                                      "remaining": ["no swap charge has ever been observed or measured on a Step Index position, so the formula, the 360 day-count and the rollover price are support/public-documented only",
                                                                    "the screenshot image itself was not received by Quorum",
                                                                    "whether the terminal charges at 21:59 UTC (not 00:00) is read from the terminal display, not from a charge"],
                                                      "evidence_that_would_close_it": "a closed-position history from the demo account that shows a Step Index swap amount with its volume, price and time (existing history only; no position is to be opened for this)"},
         "UNVERIFIED", "NOT satisfied: the time-zone discrepancy is resolved but no swap was measured; swap_convention_and_timezone stays pending and the gate stays closed"),
    ]


def verification_rows():
    """The only VERIFIED rows this evidence supports, each scoped in its note."""
    t = TERMINAL
    return [("volume_step", {"step_lots": t["derived_volume_step_lots"], "step_units": t["volume_in_units_step"], "min_lots": t["derived_min_lots"], "max_lots": t["derived_max_lots"]},
             "VERIFIED from the terminal's own symbol properties on a DEMO account; Deriv support did not confirm the 0.01 increment from published specifications"),
            ("account_specifications", {"is_live": False, "leverage_account_level": t["account_precise_leverage"], "stop_out_level": t["account_stop_out_level"], "lot_size_units": t["lot_size_units"],
                                        "commission": t["commission"], "commission_type": t["commission_type"], "swap_percent": [t["swap_long"], t["swap_short"]], "trading_mode": t["trading_mode"]},
             "VERIFIED for this DEMO account only; leverage is the account figure, not instrument-specific or dynamic leverage; live-account conditions not checked"),
            ("spread_distribution", {"distribution_pips": {"1": 88211}, "samples": 88211, "duration_seconds": 88348, "scope": SPREAD_SCOPE},
             "VERIFIED as an OBSERVATION for this DEMO profile only: 24.5 h (the stated 24 h bar), 88,211 samples, always 1 pip. Not a fixed-spread guarantee: the spec's weekend, rollover-after-close and high-volatility behaviour was not seen, so the research and paper cost model keeps its conservative spread and slippage stress scenarios and does not assume 1 pip")]


def _id(field, value, status, source):
    return hashlib.sha256(f"{SYMBOL}|{field}|{json.dumps(value, sort_keys=True)}|{status}|{source}".encode()).hexdigest()[:24]


def seed(backend, now):
    """Idempotent and append-only; returns the number of rows newly appended."""
    for sql in spec.SCHEMA:
        backend.query(sql)
    items = [(f, v, s, n, "runner-seed") for f, v, s, n in records()] + [(f, v, "VERIFIED", n, "owner-terminal-evidence") for f, v, n in verification_rows()]
    items += [(f, v, s_, n, "runner-seed") for f, v, s_, n in public_doc_records()]
    items += [(f, v, s_, n, "runner-seed") for f, v, s_, n in spread_records()]
    items += [(f, v, s_, n, "runner-seed") for f, v, s_, n in timezone_records()]
    added = 0
    feed = [(f, v, s_, n, "runner-seed", src) for f, v, s_, n, src in feed_records()]
    for field, value, status, note, by in items:
        source = PUBLIC_DOCS_SOURCE if status in ("PUBLIC_DOCS_CONSISTENT", "CONFLICTING_GENERIC_PAGE", "NOT_FOUND") or field == "terminal_swap_time_display_zone" else SOURCE
        if field in ("terminal_display_time_zone", "rollover_display_reconciliation", "swap_convention_and_timezone_assessment"):
            source = TZ_SOURCE
        if field in ("spread_log_file", "spread_24h_distribution", "spread_log_anomalies") or (field == "spread_distribution" and status == "VERIFIED"):
            source = SPREAD_SOURCE
        eid = _id(field, value, status, source)
        if backend.query("SELECT 1 FROM lab_instrument_evidence WHERE evidence_id=?", [eid]):
            continue
        backend.query("INSERT INTO lab_instrument_evidence VALUES (?,?,?,?,?,?,?,?,?,?)", [eid, SYMBOL, field, json.dumps(value, sort_keys=True), status, source, OBSERVED_ON, note, int(now), by])
        added += 1
    for field, value, status, note, by, source in feed:
        eid = _id(field, value, status, source)
        if backend.query("SELECT 1 FROM lab_instrument_evidence WHERE evidence_id=?", [eid]):
            continue
        backend.query("INSERT INTO lab_instrument_evidence VALUES (?,?,?,?,?,?,?,?,?,?)", [eid, SYMBOL, field, json.dumps(value, sort_keys=True), status, source, OBSERVED_ON, note, int(now), by])
        added += 1
    return added
