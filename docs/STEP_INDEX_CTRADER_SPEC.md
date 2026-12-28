# Step Index: Deriv cTrader specification and autonomous discovery

Independent Quorum research. Advisory and paper-only. No profitability, TradingView-parity or demo-readiness claim is made here.

## Provenance

Owner-supplied Deriv cTrader screenshots dated 2026-12-09. They are evidence of one account's display at one moment. They are not a broker contract.

| Field | Value | Status |
|---|---|---|
| Broker / platform / symbol | Deriv / cTrader / "Step Index" (base stpRNG, quote USD) | OWNER_SUPPLIED |
| FIX symbol ID | 270 | OWNER_SUPPLIED. Not assumed to be the cTrader Open API symbol ID |
| Min price change / pip | 0.1 / 0.1 | OWNER_SUPPLIED |
| Lot size, min / max volume | 10 index units, 0.1 / 100 lots | OWNER_SUPPLIED |
| Min SL/TP distance | 8 pips = 0.8 price units | OWNER_SUPPLIED, enforced in every generated candidate |
| Commission | 0.00 per million USD | OWNER_SUPPLIED |
| Swap | long/short -1%, weekend swaps off, 05:59, 24 h, grace 0 | OWNER_SUPPLIED, basis and timezone UNVERIFIED |
| Ticket | bid 7310.0, ask 7310.1, spread 1 pip, 0.1 lot, pip value 0.10 USD, margin ~0.73 USD | OWNER_SUPPLIED |

Derived values are re-computed and checked in `quorum/step_index_spec.py::consistency()`: pip value per lot 1.00 USD, tick value per 0.1 lot 0.10 USD, spread cost per 0.1 lot 0.10 USD. All are consistent with the ticket.

**Flagged:** the indicative margin of 0.73 USD against a notional of about 7,310 USD implies leverage near 1:10,000. That is recorded as CONSISTENCY_FLAG, not trusted, and needs owner verification.

## Evidence storage

`lab_instrument_evidence` is append-only (UPDATE and DELETE abort). Rows are seeded idempotently by the runner. The existing `cost:STEP_INDEX` control is set to 0.1 price units (1 pip) only if absent, and is labelled provisional. An existing value is never overwritten.

## What is still UNVERIFIED

Execution is PROVISIONAL until each of these has a VERIFIED row:

1. Account-specific specifications.
2. Volume step (only min and max are known, so executable sizing is not claimed).
3. Swap convention and timezone (so overnight positions are not modelled).
4. Spread distribution (a single observation of 1 pip is a baseline, not a distribution).
5. Feed identity. The Deriv public feed uses the 0.1 grid and its Dec 9 price level matches the ticket, but identity with the cTrader stream is not proven.

While provisional, supervised-demo eligibility is withheld and discovery or review alerts are suppressed (`alerts_allowed`).

## Hypothetical scenarios

Spread 2, 3 and 5 pips and adverse slippage of 0.5 and 1.0 pip per side are scenario assumptions, labelled `hypothetical`. They are not observed. The 2-pip spread and 0.5-pip slippage are gates. The rest are reported only.

## Autonomous discovery (`quorum/step_discovery.py`)

No uploaded strategy is required.

- Bounded family `step-discovery-v1`: 5 templates x 3 parameter sets x 4 stop/target ratios = 60 candidates, at most 20 new per round, at most 60 in total.
- Every generated stop and target is at least 0.8 price units.
- Screening uses training data only. One champion per round proceeds.
- A neighbour check requires at least 80% of neighbours to be positive.
- The holdout is opened once per round and recorded in the ledger.
- Gates: at least 15 holdout trades, net positive, positive at the 2-pip spread and with 0.5-pip slippage, and random-entry timing null p at or below a Sidak-adjusted alpha. Alpha tightens with each prior holdout look.
- A survivor reaches STRESS_TESTED labelled EXPLORATORY with an exportable Pine source. It is not review-eligible.
- The runner enqueues one DISCOVERY_ROUND per UTC day. It runs only on qualified bars (at least 1,000, which is not proof of reliability) and only when cost is configured.

Known limit of the null: it re-times entries and keeps each position's side and holding bars. It does not model stops.

## Not done

- Native cTrader C# indicator or cBot export: not generated. No candidate has survived, and no compiler or cTrader runtime is available here to check one.
- Pine export exists for survivors but is unchecked against TradingView, and Step Index data is not assumed to exist there.
- Original Step Index strategies and their hashes are untouched.

## Update: execution model, export and four-market discovery

- `quorum/step_execution.py`: size check against the owner-supplied 0.1-100 lot range (volume STEP unverified, so sizes are PROVISIONAL_STEP and never "executable"); 8-pip stop check; spread/slippage cost in USD (1 pip at 0.1 lot = 0.10 USD); hypothetical scenarios; swap is modelled only after `swap_convention_and_timezone` is VERIFIED.
- `step_index_spec.record_verification(..., provider=, profile=)` appends a VERIFIED row for one required item, scoped to the provider and the account profile it was checked on. It needs a named source, recorder, provider and profile. Nothing is auto-verified, and evidence for one provider or account never satisfies another (`execution_status_for(artifact_id)` resolves the candidate's exact instrument, provider and bound account profile, and fails closed when any is unknown). VERIFIED rows written before scoping existed carry no scope and are ignored (reported as `unscoped_verified_rows_ignored`) until re-recorded with one.
- `quorum/ctrader_export.py`: generates a C# cBot for survivors only. It is UNCOMPILED_UNVERIFIED (no .NET or cTrader toolchain here, and signals are not parity-checked). `ExecuteOrders` defaults to false, so it only logs signals. It refuses live accounts, normalises volume, and keeps the 8-pip floor. A drawing indicator is not generated.
- Discovery now runs daily on all four active markets (XAUUSD, US30, BTCUSD, Step Index). Non-Step markets assume no stop floor, and their "N-pip" scenarios mean N times that market's baseline spread. No discovery alerts are raised for any of them.
