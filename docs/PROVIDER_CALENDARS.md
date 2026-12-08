# Provider session calendars

A session calendar describes **one provider's** schedule. `quorum/market_calendar.py` holds the immutable rule sets (`CALENDARS`) and the
exact provider/symbol assignments (`ASSIGNMENTS`). An assignment needs a graded evidence note and a validity start; the module refuses to import without them.

| Provider id | Calendar | Evidence | Limits |
|---|---|---|---|
| `BIQUOTE_AGGREGATE` (XAUUSD, US30) | `NY17-v1` | OBSERVED: CME schedule used as the model, daily breaks and the Sunday reopen matched collected bars 2026-12-01..07 | Friday close not yet verified; holidays and early closes not modelled; Nov 27 stays unexplained |
| Exness (any feed) | **none** | No primary schedule retrieved: the official page could not be fetched and the other pages found contradict each other (server time quoted as GMT+0 / +2 / +3, breaks of 4 min to 1 h) | Every gap needs evidence, so weekends and daily breaks keep a feed out of QUALIFIED until a calendar is assigned |
| Coinbase, Binance | none | 24/7 venues: no scheduled closure exists to model | Any gap needs evidence |
| Owner-uploaded feeds | none | provider unknown | The upload's provider label is `<LABEL>_<CONVENTION>` and never matches an assignment |

Rules:
- The Biquote calendar is never applied to Exness, Coinbase, Binance or an owner upload. Matching is exact, case-sensitive, per symbol (`tests/test_provider_calendars.py`).
- A gap a calendar does not explain is classified from evidence rows only (`lab_calendar_evidence`: PRIMARY or OWNER_CONFIRMED). Holidays, early closes and
  missing candles stay unresolved without that. Nothing is interpolated.
- Gaps seen in a feed's own data are not evidence of a closure (that would be circular).
- To add a provider calendar: obtain the provider's published schedule (or the owner's confirmation with the platform's symbol-specification screen), write a **new
  calendar version** if the rules differ, add the assignment with its evidence and validity window, add parity tests, ship through the normal release gates.
- Output of `assess()` now carries `calendar` and `calendar_evidence`, so each dataset report says which calendar and what evidence it used.
