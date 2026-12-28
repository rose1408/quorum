# Candlestick and SMC playbook for Quorum (manual setups)

Owner request (2026-12-28): Quorum should know every candlestick pattern and the Smart Money Concepts (SMC) toolkit used by
manual traders (FVG, CHoCH, BOS, order blocks, liquidity), to help with manual setups. Sources: about 60 owner-supplied
infographics (Fintrade with Deb, Trading India; many labelled "AI content"), the VTA classroom (see
`MTF_SCALPER_RESEARCH_PLAYBOOK.md`) and backtests on the owner's local Exness data (2024-2026, 0.01 lot, cost at least
0.25 USD per ounce on gold and 3 points on US30). Advisory research only: nothing here places orders.

**How to use this file.** Patterns and SMC terms describe *where* and *why* a trade might be taken. On their own they do not
predict direction (see "What the data says"). Use them as a checklist on top of a bias and a level, and judge any rule only by
its tested or live paper record.

## 1. Single candles
Measure each candle as body = |close - open|, range = high - low, upper wick = high - max(open, close), lower wick =
min(open, close) - low.

| Candle | Shape (programmable) | Reading | Where it matters |
|---|---|---|---|
| Hammer | lower wick >= 2x body, upper wick <= 30% of range | sellers pushed down, buyers closed it back up | after a fall, at support/demand |
| Hanging man | hammer shape after a rise | buying is tiring | at resistance/supply |
| Inverted hammer | upper wick >= 2x body, lower wick <= 30% of range, after a fall | buyers tried higher | at support, needs confirmation |
| Shooting star | inverted-hammer shape after a rise | rally rejected | at resistance/supply |
| Pin bar | one wick >= 2/3 of range (hammer or shooting star family) | rejection of a price | at a level or liquidity sweep |
| Doji | body <= 10% of range | indecision, wait | anywhere; meaning comes from location |
| Dragonfly doji | doji, no upper wick | rejection of lows | after a fall |
| Gravestone doji | doji, no lower wick | rejection of highs | after a rise |
| Long-legged doji / high wave | doji with long wicks both sides | strong indecision | after a long move |
| Spinning top | small body, wicks both sides | balance, possible pause | inside ranges or at extremes |
| Bullish / bearish marubozu | body >= 90% of range, larger than ATR | full control by one side, "initiative candle" | breakouts; often leaves an FVG |

## 2. Two- and three-candle patterns
| Pattern | Rule | Claimed meaning |
|---|---|---|
| Bullish engulfing | red candle, then green body opens <= prior close and closes >= prior open | bullish reversal |
| Bearish engulfing | green candle, then red body opens >= prior close and closes <= prior open | bearish reversal |
| Bullish / bearish harami | small body fully inside the prior large opposite body | momentum slowing, possible reversal |
| Piercing pattern | after a red candle, green opens below its close and closes above its midpoint (below its open) | bullish reversal |
| Dark cloud cover | after a green candle, red opens above its close and closes below its midpoint | bearish reversal |
| Tweezer bottom / top | two candles with (nearly) equal lows / highs, second turns the other way | double rejection of a price |
| Bullish / bearish counter-attack | opposite candles closing at about the same price | stalled move |
| On-neck | red, then small green closing near the red low | downtrend continues |
| Morning star / doji star | large red, small body (or doji), green closing above the red midpoint | bullish reversal |
| Evening star / doji star | large green, small body (or doji), red closing below the green midpoint | bearish reversal |
| Abandoned baby | morning/evening star with gaps on both sides of the middle doji (rare in 24-hour markets) | strong reversal |
| Three white soldiers / three black crows | three strong candles in a row, each closing beyond the last | strong momentum |
| Three inside up / down | harami, then a third candle closing beyond the first candle's open | confirmed reversal |
| Three outside up / down | engulfing, then a third candle continuing | confirmed reversal |
| Three-line strike | three candles one way, then one candle engulfing all three | (claimed) reversal of the three |
| Kicker | gap in the opposite direction with a strong candle | sharp sentiment change |
| Tower top / bottom | long candle, several small ones, long opposite candle | slow reversal |
| Island top / bottom | gap, small cluster, gap back the other way | reversal (rare outside stocks) |
| Last engulfing top / bottom | small candle swallowed in the trend direction | trend continues |
| Upside tasuki gap, two black gapping, matching low, breakaway | gap-based continuation/reversal patterns | rare in gold and US30 CFDs |

## 3. Chart patterns
Head and shoulders / inverse, double top / bottom, triple top, rising and falling wedges, ascending / descending /
symmetrical triangles, bull and bear flags (pole + channel). Entry is the close beyond the neckline or pattern edge, stop beyond
the pattern, target the measured move.

## 4. Smart Money Concepts
- **Market structure.** Higher highs and higher lows = uptrend; lower highs and lower lows = downtrend. Swing points are local
  extremes (for example the highest high of 3 bars each side).
- **BOS (break of structure).** A candle *body close* beyond the last swing in the trend direction: continuation.
- **CHoCH / MSS (change of character / market structure shift).** The first close beyond the last swing *against* the trend
  (in a downtrend, a close above the last lower high): the first sign of reversal.
- **Liquidity.** Stops rest above swing highs and equal highs (buy-side liquidity, BSL) and below swing lows and equal lows
  (sell-side liquidity, SSL). A **sweep / stop hunt / Judas swing** trades through that level and closes back inside.
  An **inducement** is a small swing that invites early entries before the real level is taken.
- **FVG (fair value gap / imbalance).** Three candles where candle 3's low is above candle 1's high (bullish) or candle 3's
  high is below candle 1's low (bearish). The gap is the zone; price often returns into it ("magnet").
- **Order block (OB).** The last opposite candle before an impulse that breaks structure (last down candle before a bullish
  displacement). Valid when the impulse leaves an FVG and breaks structure; invalid without them. **Mitigation** = price returns
  to the OB; a **mitigation block** forms when a lower high fails to sweep and structure breaks down; a **breaker** is a failed
  OB that flips.
- **Premium / discount.** Above / below the 50% of the current dealing range; buy in discount, sell in premium. OTE (optimal
  trade entry) = the 62-79% retracement.
- **CRT (candle range theory).** Take a higher-timeframe candle's high, low and 50%. A sweep beyond one end that closes back
  inside targets the 50% or the other end. Models: 2-candle, 3-candle, multiple-candle, inside bar.
- **Power of 3 (AMD).** Accumulation (range after the 00:00 New York open), manipulation (sweep of the range), distribution
  (the real move the other way).
- **Exhaustion candle.** Long candle after an extended move with no follow-through: possible profit-taking top/bottom.

## 5. Multi-timeframe workflow used by manual traders
| Timeframe | Job |
|---|---|
| Daily | key levels, bias |
| H4 | trend, swing liquidity, structure breaks |
| H1 | reversal zones, order blocks, FVGs |
| M15 / M5 | refinement and confirmation (candle pattern, sweep, CHoCH) |

Entry types: limit order at the zone, candle-confirmation entry (engulfing/pin closes at the zone), or pullback-structure
entry (wait for the CHoCH, enter the retest). Rules most posts share: trade with the higher-timeframe trend, enter near a level,
risk 1-2% per trade, always place the stop beyond the pattern or zone.

### Owner's manual checklist: H1 FVG pullback -> M5 confirmation
1. On H1, mark the latest FVG left by a strong candle in the trend direction (bullish FVG in an uptrend, bearish in a downtrend).
2. Wait for an H1 wick to trade back into the FVG (pullback / retracement). Skip it if an H1 candle closes through the far side.
3. Drop to M5. Inside the zone, wait for a CHoCH (close beyond the last M5 swing) made by an engulfing candle in the trade direction.
4. Extra confluence: the FVG sits next to an order block, or the pullback swept a nearby low (high).
5. Stop beyond the lowest (highest) point of the pullback; target 1:2 or the last H1 swing.

## 6. What the data says (owner's local data, 2024-2026, with costs)
- **Candlestick "accuracy" claims are not supported.** Across 24 patterns on gold M15/H1 and US30 M15, price moved the claimed
  way 44-58% of the time over the next 3 and 10 candles, against 51-54% for any random candle. Three-line strike (claimed 84%)
  48-52%, three black crows (claimed 78%) 43-48%, evening star (claimed 72%) 40-50%.
- **Rules that lost after costs:** candle patterns at 50-bar support/resistance, ICT 9/15 EMA sweep setup, sweep + order block
  (1:2 and 1:4), 9/21 EMA cross retest, double top/bottom, CRT on 1h/4h/daily candles, 200 EMA pullback (M15 negative, H1 flat),
  ICT Power of 3, inducement sweep + structure shift, S/R + candle + EMA cross checklist.
- **H1 FVG -> M5 CHoCH + engulfing (owner's checklist above):** the best SMC entry tested on gold so far (Exness XAUUSDm +49R over
  289 trades at 1:2, positive each year), but weak against a random-direction placebo, flat on a second gold feed and negative
  on US30. Details in `MTF_SCALPER_RESEARCH_PLAYBOOK.md`, section "H1 FVG pullback". The CHoCH matters: engulfing alone lost.
- **What did survive:** rules that add a trend filter, a time window and a fixed exit (VTA momentum stall, HYP3RSHOT, Asia
  breakout with the H1 EMA 50/200 filter), now running as live-only paper tests.
