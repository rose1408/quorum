# Quorum strategy advisory (research, paper trading only)

Evidence date 2026-12-03. Sources: MT5 exports (gold M15 2018-2026, US30 M15 2018-2026, Step Index M5 2022-2026) and Quorum's own live data.
Method for every test: rules fixed before looking at results, entry at the next open, stop checked first, time splits (development, validation, holdout),
assumed costs plus a stress run, and the number of tests counted. Costs are assumptions because the exports carry no usable spread. This is advice about evidence, not a forecast and not an order.

## Step Index (M5, Deriv synthetic)
- Behaviour: a driftless random walk. Variance ratio 0.96 to 1.0 every year, no hour or weekday structure, no volatility clustering (autocorrelation of absolute returns 0.006).
- Evidence: 14 pre-registered ideas, none profitable after costs in both development and validation; with zero cost every average is about zero.
- Advice: do not expect a directional rule to earn. Any positive paper result on Step Index should be treated as luck until it repeats on data it has not seen. The cost is about 7% of a typical bar's range, so every extra trade costs real money. Use it as a low-cost test bed for execution and risk handling, and keep position size small.

## XAUUSD (M5 and M15, news and scalping)
- Behaviour: strong volatility clustering (autocorrelation of absolute returns 0.33). Busiest 12:00 to 15:00 UTC (20:00 to 23:00 Manila), quietest and widest-spread 21:00 to 22:00 UTC. Typical 15-minute range doubled in 2026 (about 24 basis points against 10 to 12 before).
- Evidence: 10 simple ideas, 9 scalping variants on M5 and M15, news reaction after NFP and FOMC, and a 12-hour trend idea (variance ratio above 1 in 8 of 9 years). Gross results are about zero everywhere and costs make them negative. The gains seen in 2024-2026 coincide with gold rising 77%.
- Advice: no scalping or news-reaction rule is supported. Size by current volatility (the 2026 range makes a fixed stop much looser in money terms), avoid the 21:00 to 22:00 UTC rollover, and wait for the economic-calendar table to collect consensus and actuals before testing a surprise-based news rule. At the 0.01 lot minimum (1 oz) a normal 2 ATR stop on M15 is about 10 USD.

## US30 (M15/M5)
- Behaviour: busiest 13:00 to 15:00 and 19:00 UTC; Sunday and Monday drift positive (t 2.1 and 3.1), 12-hour variance ratio below 1 in 7 of 9 years (mild mean reversion, not tradable in the multi-hour fade test).
- Monday dip (the owner's rule, run exactly as specified on 8 years): 154 trades, +0.36% per trade net of 3 points, t 2.6. The same 45-hour holds started on other weekdays below the 25-day average averaged -0.02%, and a permutation test (random below-average windows) gives p 0.015. Positive in 2018-21 (+0.55%) and 2024-26 (+0.50%), about flat in 2022-23 (+0.04%). Above-average Mondays: +0.01%.
- All-day-long: 690 trades, about -9 points per trade net, no edge.
- Caveats: one hypothesis tested here but many tests run overall, the index doubled during the sample so part of any long bias is drift, 2022-23 shows no effect, a 5% stop is rarely relevant, drawdown on the dip trades was 11 points of notional. Costs and gap risk at the weekly open are assumptions.
- Advice: the Monday dip is the one candidate worth paper-trading prospectively. It now runs in the cloud on Biquote candles seeded with 40 earlier daily closes from the MT5 history (a 0.1% feed difference can flip a borderline below-average call). Judge it on the live paper record, not on this backtest. Drop the all-day-long rule from priority.

## What would change this advice
Consensus-versus-actual data from the new news table (a few months of NFP, CPI releases), Biquote or broker history long enough for the V12 research to run, and a clean record of the Monday dip on live data.
