# Semantic change register (Master Directive V2, section 3A)

Evidence first. Research second. Approval third. Activation last. Nothing in this register has been activated.
Result of this execution: **no active strategy's trading semantics were changed.** Behaviour of the six observed paper tests was preserved and is
pinned by `cloud/paper-integrity.test.mjs` and the existing `vta*.test.mjs`, `fvg-choch.test.mjs`, `us30-stretch.test.mjs`, `mtf-tab.test.mjs` suites.

## A. Non-semantic software corrections made (strategy outputs unchanged on valid data)
| # | Risk (directive no.) | Change | Evidence |
|---|---|---|---|
| 3 | `isLive` had no lower age bound | A candle that has not closed (negative age) is never a live signal candle | `isLive rejects ...` test; valid-age behaviour identical |
| 10 | Summary read the latest 600 trades | Lifetime totals from SQL aggregates; every OPEN position listed | `vtaSummary lifetime ...` test failed before the fix (700 trades reported as 600) |
| 11 | Evaluation failures only logged | `error:<part>` state (class only), shown as `evaluationError`, cleared on next success | `an evaluation failure is stored durably ...` test failed before the fix |
| 14b | Stale concurrent evaluation could overwrite a closed trade | A trade upsert only updates a row that is still OPEN and not older than the stored check | `a stale concurrent evaluation cannot reopen...` interleaved test failed before the fix (closed trade came back OPEN) |
| L1 | Duplicate hypotheses under new names obtained new lineage (fresh holdout and rejection history) | Normalized fingerprint `sfp-1` links duplicates to the earliest lineage (research ledger only; no strategy rule changed) | `tests/test_duplicate_hypotheses.py` |

## B. Confirmed behaviours of FROZEN strategies (characterised, NOT changed)
| # | Strategy | Suspected issue | Confirmed evidence | Proposed correction (not activated) | Status |
|---|---|---|---|---|---|
| 1,4 | vta_fvg_choch | An hour is finalised when a later hour appears, without counting the 12 M5 candles | `CHARACTERISATION fvgStep` test: an hour with 2 of 12 candles builds an H1 bar | Opt-in `fvgStep(..., {requireFullHours:true})` exists, default OFF; equal output on complete data (test) | Needs a new strategy version `vta_fvg_choch@2`, comparison on identical authorised data (not run: no authorised comparison dataset in this execution), owner approval |
| 2 | Asia breakout H1 trend | `closedHours` accepts hours with missing quarters when a later hour exists | `CHARACTERISATION closedHours` test | Opt-in `closedHours(..., {requireComplete:true})`, default OFF | Same: versioned challenger + approval |
| 7 | us30_stretch_fade | A day qualifies on first-to-last span >= 8 h, not on candle count | `CHARACTERISATION stretch ... two stored candles` test | Require a minimum candle count (the study used 100+) | Versioned challenger + approval |
| 8 | us30_stretch_fade | Checkpoint advances although a day close was missing; a late-arriving day is never added | `CHARACTERISATION ... arrive late` test | Re-read missing days within a bounded window and record them as `missing` | Versioned challenger + approval (it changes the 20-day window) |
| 9 | us30_overnight | The first stored candle at or after 09:30 NY books `EXIT_0930` even when it is hours late | `CHARACTERISATION overnight` test | Distinguish `EXIT_0930_EXACT` from `EXIT_LATE_SUBSTITUTE` and report lateness | Reporting-only part can be added without a version; owner decides |
| 5 | all gold tests | Entry at signal-candle close is a theoretical fill; execution realism is not separate | `CHARACTERISATION theoretical fill` test (entry = `c.close`, stamped with the signal candle) | Record first observable price separately; keep theoretical and realistic series apart | Needs a schema addition and a new evidence column; not done here |
| 6 | all | Open-trade replay across a gap reads at most 3000 candles (now flagged REPLAY_TRUNCATED, reproduced by test) | Test: `replayed across a gap longer than 3000 candles` (flag `REPLAY_TRUNCATED`) | Mark the trade `REPLAY_TRUNCATED` instead of silently continuing | Not reproduced with a test yet (needs a 3000+ candle gap fixture) |
| 12,13 | no-stop US30 tests, FVG (daily loss stop off) | Risk disclosure | By definition | A manual-demo package for these must carry the no-stop/no-loss-stop disclosure and needs separate risk acceptance (already enforced: `demo_package` requires risk statement, execution gate fails closed for non-verified instruments) | Documented |
| 14,15 | all | Duplicate open positions, pre-activation trades | Existing tests: live-only first run, outage, idempotent `ON CONFLICT(rule,entry_epoch)`, `already` checks | None needed | Covered by existing tests; not extended |

## C. Items not investigated to a conclusion
Per section 3A.7: items marked "Code review" above are recorded, not corrected. Missing evidence: authorised identical comparison datasets,
the owner's Pine v6 FVG script (not available to me), TradingView parity artifacts.

## D. Governance additions (not trading-semantic changes)
The shared registry (`rl_identity`, `rl_reservations`, `rl_exp_claims`) changes research access control only: no strategy rule, parameter, signal or
trade changes. Behavioural differences that are intended: a hypothesis already investigated on the same dataset returns `HYPOTHESIS_ALREADY_INVESTIGATED`
instead of re-running; Discovery's holdout-look count can only grow; promotion and holdout access fail closed when the registry cannot be read. VTA
exploratory tests always report `qualifiesForPromotion:false` (display flag only; they were never promotable).

## E. Scientific qualification policy qp-3 (replaces the never-deployed qp-2; owner-approved scientific governance, not a trading-rule change)
The Strategy Evolution Lab's protected-holdout gate also requires that `NOT_SIGNIFICANT_AFTER_MULTIPLE_TESTING` is absent: a one-sided t-test of the mean
whole-position return with an autocorrelation-adjusted effective sample size, compared with a Bonferroni threshold over the recorded holdout looks on the
same instrument and provider (any engine). qp-2 (sign-flip + Sidak) was measured first and found anti-conservative under serial dependence (13.7% to 22.3%
false positives at a nominal 5%), so it was replaced before any use; qp-3 measured at or below 3.7% in every simulated scenario (iid, AR(1), skewed, volatility
clustering, overlapping, skewed autocorrelated; n=40 and 120). Evidence, assumptions, rejected alternatives (block bootstrap, HAC) and limits:
`quorum/governance.py` header and `tests/test_multiple_testing.py`. Unresolved scientific validity remains a promotion blocker where the limits apply: lag-1
dependence only, outside exploration cannot be counted, small samples. Entry, exit, indicator, risk and execution semantics are unchanged. Historical
verdicts are untouched; `governance.reassess_report` lists them read-only. Discovery keeps its existing Sidak-adjusted random-entry gate (unchanged); its
look count now includes other engines' looks. Aligning Discovery to Bonferroni would make it stricter and is left for an explicit decision.

## F. Defect found by the end-to-end Lab acceptance test (not a trading-rule change)
A challenger that passed the research gates was never stored in `lab_strategies`, so its demo package could not carry its rules, and the strategy
history/export could not show it (the fixtures in earlier tests inserted it by hand and hid this). The runner now stores the passed challenger as an
immutable versioned artifact (parent and root recorded) and the scheduler only researches originals (`parent_id IS NULL`). Verified by
`tests/test_lab_acceptance.py`: upload -> validation -> governed research round -> qp-2 multiple-testing record -> prospective watch -> eligibility ->
COMPLETE package (all required fields) -> retirement, with only the separate daily report queued.

## G. Independent review corrections (2026-12-29): gates tightened, no strategy semantics changed
Governance, notification and display behaviour only; no rule, indicator, risk or execution semantics of any frozen strategy changed.
1. Execution evidence is scoped to instrument + provider + account profile (finding 1). Stricter: owner terminal evidence recorded before scoping carries no scope, so it no longer opens any gate until it is re-recorded with one. No gate was open before, so no behaviour that was permitted is now refused.
2. A DEMO_REVIEW_ELIGIBLE notice is re-checked against current eligibility at hand-out; withdrawn notices are marked WITHDRAWN, never deleted (finding 2).
3. The owner-facing withdrawal notice depends on actual delivery history, with a reconciliation for delivery acknowledged after withdrawal (finding 3).
4. Alert insertion reports success only for the caller whose INSERT happened (ON CONFLICT DO NOTHING RETURNING) (finding 4).
5. A failed database read is shown as unavailable and never cached or counted as zero; runner health and eligibility are never derived from failed reads (finding 5).
6. Route diagnostics select by total cost, costliest single request and frequency, same bounded size (finding 6).
