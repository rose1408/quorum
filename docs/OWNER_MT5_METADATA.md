# What I need from MetaTrader 5 (exact steps; nothing here is a secret)

Do this for each symbol in your datasets (XAUUSD, US30/USA30IDXUSD, BTCUSD) on the **same account and server** that produced the CSV files.
Screenshots are fine. Do not include account numbers, passwords or balances.
1. **Broker and server**: File, Open an Account (or the title bar) shows the server name (for example Exness-MT5Real...). Also state account type (Standard, Pro, Raw...).
2. **Symbol name**: exactly as shown in Market Watch (suffixes included).
3. **Specification**: Market Watch, right-click the symbol, Specification. Capture: Digits, Point/tick size, Contract size, Tick value, Volume min/step/max, Spread (floating or fixed), Swap, trade sessions and quote sessions.
4. **Server time zone**: in MT5 compare the Market Watch tick time with UTC at the same moment (Exness documents server time as GMT+0 with US-DST-linked schedules; confirm for your server).
   State whether the exported CSV timestamps are server time or already shifted.
5. **Price series**: Bid, Ask, or Last used for the candles, and whether the `spread` column is points or price units.
6. **Trading sessions** for each symbol (Specification, Trade sessions) for one winter week and, if available, one summer week.
Send these in chat as text or screenshots. Until they arrive the datasets stay NOT_QUALIFIED and no research starts on them.
Already documented from your earlier screenshots: contract size, volume step 0.01 and digits for the three symbols. Tick size and tick value are still needed for the Premium Fusion slippage and profit conversion.
Bulk tick downloads from Exness stay off until you have read Exness' terms (the archive page states none) and confirm permitted use.
