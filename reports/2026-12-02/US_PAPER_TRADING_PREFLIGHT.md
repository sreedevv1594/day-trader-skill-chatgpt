# US Paper Trading Preflight - December 2, 2026

**Overall verdict - NOT READY.** The Alpaca paper account was active, the market was open, and the sampled IEX quote was fresh. The workflow has an alert-only stop-loss and no application-level emergency stop was verified.

## Repository and environment

| Item | Verified value |
|---|---|
| Repository | `sreedevv1594/day-trader-skill-chatgpt` |
| Branch and commit | Local `main` at `3d0f4ef` |
| Checkout | `/workspaces/day-trader-skill-chatgpt`. Verification covered the local working tree, including local Codex conversion files. |
| Runtime | Python 3 on Bash. Workspace timezone UTC. Market times below use Eastern Time. |
| Configuration | Default `paper_config.example.json` with `paper: true` and `budget_mode: paper_balance`. A separately supplied session override was **NOT VERIFIED**. |
| Credentials | Both expected paper credential environment variables were present. Successful authenticated GET requests verified that Alpaca accepted them. |

## Codex skills

All 11 converted skills were discoverable. The separate `day-trader` coordinator was also present. The 72 selected offline tests passed. Each result below covers the named fixture or test scope. External provider paths outside the Alpaca probes were **NOT VERIFIED**.

| Skill | Result | Offline evidence |
|---|---|---|
| `trader-alerts` | PASS | Alert rule tests covered stop, target, flat-by, and rearming. |
| `trader-analyst` | PASS | Apple SEC company-facts fixture tests passed. |
| `trader-broker` | PASS | Broker ticket shape tests passed. Actual order execution was **NOT VERIFIED**. |
| `trader-budget` | PASS | Position sizing fixture exercised binding limits. |
| `trader-entry` | PASS | Entry setup fixture tests passed. A current-session entry signal was **NOT VERIFIED**. |
| `trader-exit` | PASS | Exit plan math and stop calculation tests passed. |
| `trader-news` | PASS | News feed fixture tests passed. |
| `trader-pelosi` | PASS | House disclosure parsing fixture tests passed. |
| `trader-risk` | PASS | Offline rule tests covered required stops, stale or future-dated prices, daily loss, and trade count. Operational stop controls are assessed below. |
| `trader-scanner` | PASS | Opening-range breakout fixture tests passed. |
| `trader-timemachine` | PASS | Historical fixture and synthetic replay tests passed, including prior-session selection and next-bar-open entries. |

## Alpaca account and market snapshot

The authenticated paper GET requests for account, positions, open orders, and clock succeeded. The effective trading endpoint was `https://paper-api.alpaca.markets`. The market data request used `https://data.alpaca.markets` with `feed=iex`. [Alpaca paper trading](https://docs.alpaca.markets/us/docs/paper-trading) · [Latest quote feeds](https://docs.alpaca.markets/us/reference/stocklatestquotes-1)

| Item | Result |
|---|---|
| Account status | ACTIVE in USD. Alpaca returned `trading_blocked: false` and `account_blocked: false` for the paper account. |
| Account balance | A separate balance field was **NOT VERIFIED**. The verified cash balance was **$100,000.00 USD**. |
| Equity | **$100,000.00 USD** |
| Cash | **$100,000.00 USD** |
| Buying power | **$200,000.00 USD** |
| Positions | None returned. |
| Open orders | None returned. |
| Market clock | Regular session open at **12:43:51 p.m. ET** on December 2. Next close **4:00 p.m. ET** on December 2. Next open **9:30 a.m. ET** on December 3. |
| Market data | SPY quote from **IEX**, timestamp **2026-12-02 17:43:51.970812973 UTC**. Bid **$740.38**, ask **$740.45**. |
| Freshness | **0.01 seconds** old at validation, within the **30-second** limit. This was a point-in-time sample. |

## Time Machine and look-ahead controls

- The historical fixture ran **10,000 scenarios** using **59 prior sessions**, with the sample ending October 16 for the October 19 replay. The test checked repeatability and prior-session sampling.
- The as-of cutoff screened out unfinished bars. At the **10:25 a.m. ET** replay cutoff, the last included five-minute bar began at **10:20 a.m. ET**. Historical entries used the next bar's open.
- The historical replay completed with guards that would fail the check if the replay opened the broker client or journal.
- The fixture verified the bar and session cutoffs. Point-in-time integrity of revised vendor data and historical setup selection was **NOT VERIFIED**. Retrospective selection can introduce look-ahead bias, and bar data cannot establish the intrabar sequence of a stop and target.

## Budget, risk, and execution safeguards

| Control | Configured value or verified behavior |
|---|---|
| Trading budget | `paper_balance` sizing uses available paper cash and paper equity. At the snapshot both were **$100,000.00**. |
| Maximum position | **5%** of equity, or **$5,000.00** at the snapshot. Available cash and risk can reduce the size further. |
| Risk per trade | **0.5%** of equity, or **$500.00** in planned risk at the snapshot. The entry-to-stop distance and estimated costs inform sizing. |
| Position sizing | Fractional quantity is allowed for an eligible asset. Sizing considers available cash, maximum notional, stop distance, estimated costs, and remaining daily risk. |
| Daily loss limit | **2%** of equity, or **$2,000.00** at the snapshot. The entry gate uses the greater of planned risk used and realized losses. |
| Daily trade limit | **3 trades**. |
| Stop-loss | A planned stop is required and the monitor can alert when it is crossed. The broker ticket is a regular-hours day limit order. Exiting requires separate approval. A broker-held protective stop was absent from the verified workflow. |
| Emergency stop | **FAIL** for readiness. An application-level emergency cancel-and-flatten control was **NOT VERIFIED**. |
| Timing and cost settings | **30 seconds** maximum quote age, **120 seconds** approval window, **10 bps** estimated round-trip slippage, **$0.00** estimated fee per order. |

The client hardcodes the Alpaca paper trading host and rejects redirects. Local checks rejected both `paper: false` and a live base URL override. Code inspection confirmed that order submission requires exact, order-specific approval and repeats the preflight checks. Entry controls include regular-session timing, a long-only US equity requirement, and checks for unresolved orders or positions. The preflight sent only GET requests to Alpaca. Broker execution and actual exit behavior were **NOT VERIFIED**.

## PASS/FAIL checklist

| Check | Result | Supporting evidence |
|---|---|---|
| US repository and branch | PASS | Local Git origin, `main`, and commit `3d0f4ef`. |
| Converted Codex skills | PASS | All 11 discoverable, with 72 selected offline tests passing. |
| Credentials and connectivity | PASS | Authenticated Alpaca paper and IEX reads succeeded. |
| Paper endpoint and live-trading block | PASS | Hardcoded paper host and local rejection of live configuration. |
| Account, positions, and open orders | PASS | Active USD paper account, verified equity and cash, empty positions and open orders. |
| Market clock and data freshness | PASS | Open regular session and fresh IEX quote at the snapshot. |
| Time Machine replay and cutoff | PASS | Prior-session fixture, completed-bar cutoff, next-bar entry, and guarded broker access. |
| Budget and entry risk limits | PASS | Default config, sizing and risk tests, and inspection of the approval path. |
| Operational stop-loss | FAIL | Alert and separately approved exit only. No broker-held protective stop in the order path. |
| Emergency stop | FAIL | Emergency cancel-and-flatten capability **NOT VERIFIED**. |

## Issues and recommended remediation

1. Add and verify broker-held protective stops in the paper workflow. Test how partial fills and fractional positions affect protection. Exits can exceed planned risk when prices gap, slippage increases, or an order stays unfilled.
2. Define and verify an emergency procedure that blocks new entries, cancels open paper orders, and handles any remaining exposure under the project's approval requirements. Test it against a simulated broker before enabling a paper session.
3. Use point-in-time data and record when replay inputs became available if historical results will support decisions. The successful fixture confirms cutoff mechanics under its test inputs.

**Final verdict - NOT READY.** The stop-loss and emergency stop findings block readiness. This report records the completed preflight. No orders were placed, no trading settings were changed, and neither live trading nor the Indian Day Trader repository was accessed.
