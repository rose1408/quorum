# Exness documentation findings (2026-12-08)

Status: DOCUMENTED FACTS only. No Exness calendar is registered from this page.
Nothing here is owner-account configuration; owner MT5 settings are listed separately.

## Tick history archive (exness.com/tick-history)
- Page describes zip downloads of past bid/ask ticks for a selected instrument.
- Previous months are downloadable only as a full month; specific days only for the current month.
- The page states NOTHING about licence, terms of use, permitted use or download restrictions.
- Consequence: bulk download stays gated. `tick-import.yml` remains owner-dispatched with typed
  confirmation and the MAX_MONTHS=6 cap. Owner must review Exness terms and confirm permitted use.

## Trading hours / server time (exness.com blog "Exness trading hours" and product pages)
- Exness states trading hours are pinned to UTC+0 / server time GMT+0.
- Most instruments follow US DST: Summer 09 Mar - 02 Nov, Winter 02 Nov - 09 Mar (the page's own dates,
  which are year-specific and must not be generalised without the official schedule).
- Forex: Sunday 21:05 GMT to Friday 20:59 GMT, some instruments with their own hours.
- Crypto (BTCUSD): 24/7 except maintenance windows (short close-only windows).
- Indices (US30): per-instrument hours; one blog post cites 14:30-21:00 GMT, which is
  an informal summary and NOT a session schedule suitable for calendar registration.
- XAUUSD: a product page says 24/5; another page mentions XAUUSD247 trading every day.
  The two statements concern different symbols/pages and are not reconciled here.

## Not established
- Exact per-symbol daily break times and DST transition dates for XAUUSD, US30, BTCUSD in the
  owner's account type/server.
- Whether the owner's MT5 export timestamps are server time (GMT+0 per Exness) or shifted; owner must confirm.
- Hence: no calendar assignment is added to `quorum/market_calendar.py` for Exness; every gap in
  Exness-provider data still requires per-gap evidence.
