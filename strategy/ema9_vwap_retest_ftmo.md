# EMA 9 × VWAP Retest: FTMO strategy (5m)

File: `strategy/ema9_vwap_retest_ftmo.pine` (Pine Script v5, `strategy()`)

## Logic

| Step | Long | Short |
|------|------|-------|
| 1. Trend | `ta.crossover(ema9, vwap_val)` on this bar or within **N** bars, and EMA 9 is still above VWAP | `ta.crossunder` within N bars, EMA 9 still below VWAP |
| 2. Retest | Low within the buffer of EMA 9 or VWAP, on the trigger bar or the last *k* bars and after the cross | High within the buffer of EMA 9 or VWAP |
| 3. Trigger | `close > open` and close above EMA 9 **and** VWAP | `close < open` and close below both |
| 4. Entry | Market order filled at the trigger candle's close (`process_orders_on_close = true`) | same |

**Stop loss**
- If the entry is within `0.5 × ATR` of VWAP, the stop goes just beyond VWAP (or beyond the trigger wick if it pierced VWAP), plus a buffer.
- Otherwise it goes beyond the swing extreme of the last `swingLen` bars, plus a buffer. With `swingLen = 1` that is the trigger bar.
- The buffer is set in ATR, pips/ticks or %. A minimum distance (ATR) stops tiny stops from creating oversized positions. Setups that need a stop wider than the maximum distance (ATR) are skipped.

**Take profit and runner**
- TP1 at 1.5 R closes 50 % of the position.
- After TP1, the stop moves to breakeven (+0.05 R) and/or trails along EMA 9 − buffer. The stop only ever tightens.
- The remaining position closes when a candle closes beyond EMA 9, VWAP, or either one (you choose). An optional hard TP2 can be set in R.

## FTMO risk layer

| Rule | Default | Notes |
|------|---------|-------|
| Risk per trade | 0.5 % of equity | Sized as `risk / (SL distance × pointvalue × FX)`. Converted to the account currency with `strategy.convert_to_account`. |
| Max daily loss | 4.5 % | Resets at **midnight Europe/Prague**, the same time as FTMO. Measured on equity, so floating P&L counts, against the day-start balance. The basis defaults to the *lower* of the initial and day-start balance, which is never looser than FTMO's rule (5 % of the initial balance). |
| Flatten on daily limit | on | Closes open positions and locks new entries until the next FTMO day. |
| Max total loss | 9 % of initial balance | A static floor, as FTMO uses. Once equity reaches it, the strategy closes everything and never trades again. |
| Pre-trade breach check | on | Skips any trade whose full stop-out would cross the daily or total floor. |
| Intrabar worst case | on | Limits are checked with equity at the bar's adverse extreme, not just at the close. |
| Max trades per day | 3 | Counted per FTMO day. |
| Session | `0800-2000:23456` UTC | New entries only, Monday to Friday. |
| Flatten at end of day | off (20:00) | Same timezone as the session. Assumes the session does not cross midnight. |
| Flatten on Friday | on (20:30) | Avoids holding over the weekend. |
| Max distance from VWAP | 1.5 × ATR | Skips over-extended trigger candles. |
| Max leverage | 30× | Caps the position's notional value relative to equity. |
| Profit target lock | off (10 %) | Stops new entries once the challenge target is banked. |

The background turns **red** while the daily limit is locked and **dark red** after the max-loss halt. It turns **green** when the profit target has been reached. A dashboard in the top-right corner shows equity, day P&L, how much of the daily limit is used, room left before max loss, and trades today.

## Setup

1. Open a **5-minute** chart (the script stops with an error on any other timeframe unless you turn the check off). Use a feed that has (tick) volume, such as OANDA, FOREXCOM or PEPPERSTONE. Without volume, VWAP cannot be calculated.
2. Pine Editor: paste the file, then Save and Add to chart.
3. Settings → Properties:
   - Set **Initial capital** to your FTMO account size, because every limit is a percentage of it.
   - Set the **Commission** and **Slippage** your broker charges. The defaults are 0.
   - If you have Premium, enable **Bar magnifier**. It gives more realistic fills when TP1 and the stop are both inside one candle.
4. Check the results in the Strategy Tester before automating.

## Alerts and automation

Create **one** alert on the strategy:

- Condition: *EMA9 x VWAP Retest [FTMO 5m]* → **Order fills and alert() function calls**
- Message: `{{strategy.order.alert_message}}`
- Webhook URL: your bridge, such as WunderTrading, 3Commas, PineConnector or your own server

| Event | Source | JSON `action` | PineConnector |
|-------|--------|---------------|---------------|
| Entry | order fill | `buy` / `sell` (qty, lots, entry, sl, tp1, tp1_close_pct, tp2, risk_pct) | `ID,buy,SYM,risk=0.5,sl=PRICE[,tp=TP2]` |
| TP1 partial | order fill | `close_partial` (close_pct) | `ID,closelongpct,SYM` |
| Stop / trend / forced exit | order fill | `close` (reason) | `ID,closelong,SYM` |
| Breakeven / trail moved | `alert()` | `update_sl` (sl) | `ID,newsltplong,SYM,sl=PRICE` |
| Daily / total limit hit | `alert()` | `risk_event` | not sent |

Example entry payload:

```json
{"action":"buy","symbol":"EURUSD","qty":500000,"lots":5,"entry":1.08500,"sl":1.08400,
 "tp1":1.08650,"tp1_close_pct":50,"tp2":null,"risk_pct":0.5,"strategy":"EMA9_VWAP_FTMO"}
```

**PineConnector settings in the EA:**
- Set the target type to **price**, because `sl=` and `tp=` are sent as prices.
- Set the volume type to **% of balance**, so that `risk=` means risk %.
- Set **Partial Close %** to **50**, which is what `closelongpct` uses.
- PineConnector's syntax depends on the EA version, so check it against your version's docs.

**3Commas / WunderTrading:** these platforms expect their own JSON fields (bot ID, secret, and so on). Map the fields above in their webhook template, or put your secret in the *JSON passphrase* input. Use *Broker symbol* if your broker names the instrument differently from the chart ticker.

## Known limitations

- Backtests fill on OHLC data. When TP1 and the stop are both inside the same candle, the order of fills is approximated. Use the bar magnifier.
- FTMO's news-trading restrictions (on some account types) and weekend gaps are not modelled.
- Daily-loss tracking runs at bar close, with an intrabar estimate. FTMO checks in real time, so keep the safety margin (4.5 % against 5 %, 9 % against 10 %).
- VWAP uses TradingView's standard session anchor, which for forex is the 17:00 New York rollover.
