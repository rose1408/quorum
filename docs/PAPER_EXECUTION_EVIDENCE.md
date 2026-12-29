# Paper execution integrity: evidence register (Priority 2)

Rule: evidence first. No active rule was changed. Every row is reproduced by a test in `cloud/paper-integrity.test.mjs` (or the named file). A correction, where one is justified, exists only as an opt-in, default-off option or as a proposed separately versioned challenger; none is active, and none can be without owner approval.

| # | Question | Evidence (test) | Finding | Status |
|---|---|---|---|---|
| 1 | Theoretical close vs observable price | `CHARACTERISATION theoretical fill` | Entry is the signal candle's close and is stamped with that candle's open time. No slippage against the first observable price is modelled | Confirmed, frozen. Proposed challenger: record the next candle's open beside the theoretical entry (reporting first). Not activated |
| 2 | Activation timestamps, pre-activation signals | `vta-runner.test.mjs` "live only" (first run books nothing; post-outage candles open nothing) and `isLive` bounds | Enforced and tested | No defect |
| 3 | Delayed overnight exit | `CHARACTERISATION overnight` | A late substitute candle is booked as `EXIT_0930` | Confirmed, frozen. Proposed: label exact vs late (reporting only) |
| 4 | Late-arriving daily closes | `CHARACTERISATION stretch ... arrive late` | A day arriving late is skipped permanently | Confirmed, frozen. Proposed challenger: bounded re-read |
| 5 | Incomplete higher-timeframe candles | `closedHours` and `fvgStep` characterisations plus opt-in strict options | Incomplete hours are used by default | Confirmed, frozen; strict mode opt-in, off |
| 6 | Missing price paths | `missing-candle stretch` test | Flagged `MISSING_CANDLES_WHILE_OPEN`; the trade's numbers are not rewritten | Fixed as a flag (non-semantic); flagged evidence cannot qualify |
| 7 | Replay truncation | `replayed across a gap longer than 3000 candles` | Flagged `REPLAY_TRUNCATED` | Fixed as a flag (non-semantic) |
| 8 | Interleaved concurrent execution | `a stale concurrent evaluation cannot reopen...` | Real defect: a stale write reopened a closed trade. Fixed (upsert only while OPEN and not older) | Fixed |
| 9 | Frozen version continuity | fingerprint test and rule-key test | Six rule definitions pinned by hash; names are stable keys | Enforced |

Unreliable observations and promotion: the six tests are exploratory and have no path to promotion (`tests/test_vta_isolation.py`); every summary row also carries `qualifiesForPromotion:false`, and integrity flags and evaluation errors are displayed beside the statistics. Historical paper records are never rewritten (upserts touch only OPEN rows).


## Classification (2026-12-28): confirmed defect, limitation or unverified suspicion
| # | Class | Reproduced by a test | Challenger |
|---|---|---|---|
| 1 | LIMITATION (model assumption: fills are theoretical, never observable) | yes | reporting-only proposal; no semantic change needed |
| 2 | NO DEFECT | yes | none |
| 3 | CONFIRMED DEFECT (a late substitute candle is booked under the exact exit label) | yes | label-only correction proposed (changes no result) |
| 4 | CONFIRMED DEFECT (a late daily close is skipped permanently) | yes | semantic: bounded re-read; NOT prepared, because the required comparison needs authorized identical datasets that are not available (register C); activation would need approval |
| 5 | CONFIRMED DEFECT (incomplete hours used by default) | yes | strict mode exists as an opt-in, default off; comparison on authorized data is missing |
| 6 | CONFIRMED DEFECT, FIXED AS A FLAG (evidence marked unreliable) | yes | none needed |
| 7 | CONFIRMED DEFECT, FIXED AS A FLAG | yes | none needed |
| 8 | CONFIRMED DEFECT, FIXED (stale concurrent write) | yes | none needed |
| 9 | ENFORCED | yes | none needed |
Unverified suspicions remaining: none. Every row has a reproducing test; none is a code-review-only observation any more. Evidence flagged unreliable (rows 5-7) has `qualifiesForPromotion:false` on the summary and cannot qualify.
