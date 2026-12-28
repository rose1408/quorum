# Why Gold M5/M15 moved from QUALIFIED_TAIL_ONLY to NOT_QUALIFIED (investigation, 2026-12-28)

Method: bounded read-only SELECTs on `lab_quality_reports` (6 rows), `lab_calendar_evidence`, `quorum_workers`. No repair, no threshold change, no provider mixing.

Findings (XAUUSD BIQUOTE_AGGREGATE M5, latest report):
- Two gaps are classed UNEXPLAINED_MISSING: Fri 2026-11-27 19:45Z to Sun 11-29 23:00Z (615 bars) and Thu 2026-12-24 18:45Z to Sun 12-27 23:00Z (915 bars). Both coincide with US market holidays (day after Thanksgiving; Christmas Eve/Christmas Day), CME lists Christmas as 24-26 December 2026 on its holiday schedule.
- `lab_calendar_evidence` holds zero rows, and `docs/PROVIDER_CALENDARS.md` states holidays and early closes are not modelled: by design a gap without PRIMARY or OWNER_CONFIRMED evidence stays unexplained.
- The Dec 24-27 gap is the latest unexplained defect, so the qualified tail restarted after it: 121 qualified bars at the last bucket (about 10 h), growing 12 bars per 5-minute bucket; the minimum is 1000 bars. This explains "UNRESOLVED_DEFECTS_AND_TAIL_TOO_SHORT" and the move from TAIL_ONLY.
- Other gaps are correctly classified: daily breaks (15), weekends (2), provider-has-no-data with repair attempts (3).
- Collectors were fresh (cloud-market-collector ONLINE 5 s, no collection backlog); the cause is classification, not stale data.

Conclusion: a calendar-evidence gap, not a code defect and not a data loss. Thresholds were NOT weakened. The tail reaches 1000 bars about 3.5 days of continuous data after 2026-12-27 23:00Z if no new unexplained gap occurs, with no action at all; the next holiday window (New Year) will repeat the problem unless evidence exists.
Proposed fix: owner-confirmed additive evidence rows (`docs/proposals/calendar-evidence-gold-2026-12.sql`, not applied). US30 shares the provider and needs its own check. The cTrader demo Step Index feed is a separate limitation (its own unresolved defects), not examined here.
