# US Day Trader Time Machine | December 2, 2026

**Final verdict: Historical replay completed.** Four of six symbols triggered the opening-range scanner. Two simulated trades filled and both closed before the session ended. Gross P/L was **−$8.12**, net P/L was **−$9.07**, and ending simulated equity was **$99,990.93**. The net win rate was **0 of 2 (0%)**. Maximum drawdown at five-minute equity marks was **$10.53 (0.0105%)**. No positions remained open. These figures are historical simulations. Alpaca supplied market data, and no paper or live broker order was placed.

## Data sources and coverage

Alpaca Market Data v2 supplied raw consolidated SIP five-minute OHLCV bars for NVDA, AAPL, MSFT, TSLA, AMD, and SPY. The query began September 1, 2026 UTC and ended December 2 at 20:59:59 UTC. Pagination was exhausted. The replay used the December 2 regular session, 09:30–16:00 Eastern (14:30–21:00 UTC). Each symbol had all 78 expected bars, from 09:30 through the bar starting 15:55, with unique timestamps and valid OHLCV. The forecast sample used 63 complete prior regular sessions per symbol from September 1 through December 1. The 42-bar November 27 early close was excluded. [Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars) · [Alpaca SIP feed notes](https://docs.alpaca.markets/us/v1.1/docs/market-data-faq)

The downloaded bar snapshot SHA-256 was `866dc48ba877a27445a0fe713d40b5b2cf003403ccc1954822d9d87100cf0b60`. Bars were adapted to the existing Time Machine input schema and replayed offline through the coordinator. No strategy, repository configuration, or paper journal was changed.

## Market analysis

SPY closed 0.04% below the prior session's final five-minute close after trading on both sides of it. Only MSFT in this six-symbol watchlist finished higher on that basis. NVDA and AMD opened below their previous session marks and ended down 3.07% and 1.28%, respectively. AMD's early breakout reversed to its stop. The table describes the full session after the fact. Those full-session values were excluded from entry decisions.

| Symbol | Prior final bar close | Open | High | Low | Final bar close | Change | Volume |
|---|---:|---:|---:|---:|---:|---:|---:|
| NVDA | 156.6350 | 153.1200 | 153.4300 | 149.2200 | 151.8300 | -3.07% | 173,215,255 |
| AAPL | 351.2300 | 352.0100 | 352.3050 | 349.4600 | 351.0400 | -0.05% | 23,472,600 |
| MSFT | 475.5600 | 476.1800 | 478.2200 | 468.0650 | 476.7300 | +0.25% | 15,948,821 |
| TSLA | 424.9900 | 420.0000 | 427.8600 | 415.4300 | 424.4900 | -0.12% | 21,410,947 |
| AMD | 463.7900 | 453.9500 | 469.6400 | 452.0800 | 457.8400 | -1.28% | 19,556,211 |
| SPY | 739.1300 | 737.9500 | 741.3200 | 736.7525 | 738.8200 | -0.04% | 28,465,255 |

## Scanner and rejected opportunities

The existing scanner and entry logic evaluated a 15-minute opening range (09:30–09:45 ET) using five-minute closes. The first completed close above the range high was the opportunity for each symbol. The 15:30 coordinator entry cutoff and one-open-position rule applied. Simultaneous signals were ranked alphabetically, following scanner order, before any next-bar open was read. Skipped first signals were recorded without re-entry later on the same setup.

| Symbol | Opening range low–high | First breakout ET | Signal close | Decision |
|---|---:|---:|---:|---|
| AMD | 452.27–462.13 | 09:50 | 465.12 | Selected ahead of SPY by alphabetical tie-break. |
| SPY | 736.75–739.26 | 09:50 | 740.31 | Rejected at the decision point because AMD took the simultaneous slot. |
| TSLA | 415.43–422.00 | 10:15 | 422.21 | Rejected because AMD was still open. |
| MSFT | 468.06–476.22 | 14:40 | 476.47 | Selected with no open position. |
| AAPL | 349.46–352.31 | None | N/A | No completed breakout close above the raw range high. |
| NVDA | 150.31–153.27 | None | N/A | No completed breakout close above the raw range high. |

Ranges are displayed to cents. Signal comparisons used raw bar values. No third trade was forced.

## Entry, exit and stop-loss performance

The exit planner used the existing opening-range midpoint stop and 2R target, calculated from the signal limit and kept fixed after entry. Entry eligibility was modeled at the next bar's open only. A buy filled only if that print was strictly below the limit and above the stop. Equality, an adverse gap, or later intrabar touches received no fill. In a five-minute feed the next bar's opening label coincides with the signal bar's completion. The fill used the next bar's open, never the signal close. Flat-by was executed at the 15:55 bar open.

| Symbol | Signal ET | Entry bar ET | Limit | Entry | Qty | Stop | Target | Exit ET | Exit price | Reason | Gross P/L | Slippage | Net P/L |
|---|---|---|---:|---:|---:|---:|---:|---|---:|---|---:|---:|---:|
| AMD | 09:50 | 09:50 | 465.12 | 465.08 | 1 | 457.20 | 480.96 | 10:20–10:25 | 457.20 | Stop hit within bar | −7.88000 | 0.46508 | −8.34508 |
| MSFT | 14:40 | 14:40 | 476.47 | 476.45 | 1 | 472.14 | 485.13 | 15:55 open | 476.2055 | Flat-by | −0.24450 | 0.47645 | −0.72095 |
| **Total** | | | | | **2** | | | | | | **−8.12450** | **0.94153** | **−9.06603** |

The model filled stops at the open for gaps through the stop and otherwise at the trigger on an intrabar touch. Target limits required trade-through and were credited at the target price. If both thresholds appeared in the same bar and the open had not already established an exit, the stop was applied first. Neither trade had an ambiguous stop/target bar. AMD's exact stop execution time is unavailable at five-minute resolution. The estimate deducts 10 bps of entry notional once per round trip. The effective estimated fee was $0 per order.

### Prior-session Time Machine estimates

Each selected signal ran 10,000 scenarios at its signal cutoff via the coordinator, seed 19. These are modeled estimates conditional on the setup, separate from the simulated fills above. They did not rank or filter trades. The prior-session historical rule used next-bar-open entries.

| Signal | Prior triggers | Target first | Stop first | Neither | Expected net per share |
|---|---:|---:|---:|---:|---:|
| AMD | 41 / 63 | 18.93% | 58.92% | 22.15% | −$1.2447 |
| MSFT | 31 / 63 | 0.02% | 6.80% | 93.18% | −$0.8803 |

## Equity curve

Five-minute marks include unrealized P/L and reserve the full estimated round-trip cost while a position is open. The table lists every equity change plus the initial mark. Equity was flat between listed times. The peak was $100,000.87492 at 09:55 and the subsequent low was $99,990.34847 at 15:00.

| Time ET | Equity USD |
|---|---:|
| 09:30 | 100,000.00 |
| 09:55 | 100,000.87 |
| 10:00 | 99,999.12 |
| 10:05 | 99,999.51 |
| 10:10 | 99,998.56 |
| 10:15 | 99,995.90 |
| 10:20 | 99,993.46 |
| 10:25 | 99,991.65 |
| 14:45 | 99,991.26 |
| 14:50 | 99,990.57 |
| 14:55 | 99,990.40 |
| 15:00 | 99,990.35 |
| 15:05 | 99,990.70 |
| 15:10 | 99,990.57 |
| 15:15 | 99,991.45 |
| 15:20 | 99,991.80 |
| 15:25 | 99,992.43 |
| 15:30 | 99,992.66 |
| 15:35 | 99,991.62 |
| 15:40 | 99,991.62 |
| 15:45 | 99,991.81 |
| 15:50 | 99,991.77 |
| 15:55 | 99,990.91 |
| 16:00 | 99,990.93 |

## Risk management compliance

| Guardrail | Limit | Result |
|---|---:|---|
| Starting equity | $100,000 | Applied. |
| Quantity and concurrency | One whole share per entry, one open position | Passed. |
| Maximum trades | 3 | Passed. Two fills. |
| Position ceiling | 5% of decision equity | Passed. Largest approved entry notional $476.47 against a ceiling above $4,999. |
| Risk per trade | 0.5% of decision equity | Passed. Largest planned risk $8.38512 including costs, against a ceiling above $499. |
| Daily loss ceiling | 2% of decision equity | Passed. Cumulative planned risk $13.19159 and net realized losses $9.06603. The gate used the larger measure plus the proposed trade's risk. |
| Estimated round-trip slippage | 10 bps | Applied. $0.94153 total. |
| Flat-by and end of session | 15:55 ET / 16:00 ET | Passed. Zero unresolved positions or entry attempts. |

## Limitations and final verdict

- The historical bars are an after-session vendor snapshot. The replay advanced only on completed bars, and calibration excluded the session under test. Availability of the exact vendor values at each historical instant, late prints and corrections, and publication latency are unverified.
- SIP trade bars do not establish quoted spread, market depth, queue priority, routing latency, or Alpaca fill behavior. The AMD and MSFT opening prints improved on their limits by only $0.04 and $0.02. A small price change or ordinary delay could remove either simulated fill. The estimated slippage affects P/L and does not verify executable entry prices. Stops may execute below the modeled price, and five-minute equity marks can understate intrabar drawdown.
- A point-in-time news and catalyst archive was unavailable for this run. The result covers the ORB price rules and stated risk model. It does not verify the coordinator's live news, quote, order approval, or paper execution gates.
- One session and two trades do not establish profitability or operational readiness. No broker account activity, orders, credentials, commits, or pushes were produced by this replay.

**Final verdict: Completed with a $9.07 simulated net loss and no unresolved positions. Actual Alpaca paper execution remains unverified.**
