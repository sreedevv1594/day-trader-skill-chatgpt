# US paper trading remediation | December 2, 2026

**Overall verdict: NOT READY.** The application now stages an attached broker-held stop and provides a persistent entry halt. Mocked lifecycle tests passed. Authenticated read-only checks verified account connectivity and inventory. Broker order acceptance, stop activation, and cancellation and liquidation behavior still require paper order verification. The liquidation handoff can leave temporary unprotected exposure.

## Before and after

| Control | December 2 preflight | Remediation |
|---|---|---|
| Stop-loss | Planned stop and local alerts | One whole-share, regular-hours limit entry using Alpaca GTC OTO with a GTC stop-market sell. Approval binds the exact entry and protective stop. |
| Entry sizing | Fractional quantity possible | Entry restricted to one whole share within existing cash, position, per-trade and daily risk ceilings. An unfundable share or invalid stop is blocked. Fractional sizing remains available in research and legacy or residual exit handling. |
| Protection verification | Alert threshold only | Validate order identity, terms, stop status, cumulative fills, the open-order listing, and broker inventory. Book protective fills in the journal. Unverified protection latches the entry halt. |
| Emergency stop | No application control | Persist the halt before broker access. Serialize entry submission and kill actions through the shared SQLite journal. Cancel working buys by broker ID and preserve protective sells. Recheck orders, positions, and unresolved journal reservations. |
| Liquidation | Separately approved routine limit exit | Explicitly approved full-position market sell for emergencies or a protected handoff. Cancel only the approved stop, confirm terminal cancellation with zero fills, verify inventory and open orders, then send the exact sell. |
| Order ambiguity | Resolve by original client order ID | Preserve the unique-ID reservation and prohibit blind resend. Session-based absence recovery remains available for legacy DAY tickets. Ambiguous GTC entries remain blocked until reconciled. |

## Alpaca order selection

| Order type | Evaluation |
|---|---|
| Bracket | Both exits activate after full entry fill. The additional take-profit order changes the separately approved exit workflow and introduces the documented possibility of both exits filling in fast conditions. [Alpaca order documentation](https://docs.alpaca.markets/us/docs/orders-at-alpaca) |
| OTO | Uses the approved stop price and a single conditional sell. The stop becomes active after full entry fill. The one-share restriction avoids ordinary whole-share partial executions. An unexpected fractional execution is reconciled and blocks further entries if protection is unverified. [Alpaca order documentation](https://docs.alpaca.markets/us/docs/orders-at-alpaca) |
| Standalone stop | Requires existing sellable inventory. An entry followed by a separate stop creates an exposure gap. Regular-hours fractional stops are DAY-only. The current workflow rejects fractional entry capacity and preserves separately approved exits for legacy and fractional residual inventory. [Alpaca fractional order documentation](https://docs.alpaca.markets/us/docs/fractional-trading) |

## Files changed

| File | Change |
|---|---|
| `day_trader.py` | OTO ticket and approval, nested-leg reconciliation, stop fill accounting, persistent halt, selective cancel, liquidation handoff and status verification. |
| `position_monitor.py` | Monitor active protection and the halt, reconcile child fills through the original entry, and recognize broker leg IDs. |
| `README.md` | Protected entry, emergency operation, approval, and recovery instructions. |
| `tests/test_codex_paper.py` | Extend broker fixtures and adapt staging expectations to protected whole-share orders while retaining default fractional sizing checks. |
| `tests/test_reliability.py` | Check that an ambiguous GTC submission stays reserved beyond session close. |
| `tests/test_paper_protection.py` | New mocked protection, cancellation, liquidation, and verification tests. |
| `reports/2026-12-02/US_PAPER_TRADING_PREFLIGHT.md` | Replace three em dashes to satisfy the existing repository style check. Findings are preserved. |
| `reports/2026-12-02/US_PAPER_TRADING_REMEDIATION.md` | This report. |

## Test results

- Baseline full offline suite before remediation: 344 tests, with 343 passing and one failure from three em dashes in the existing preflight report.
- Final full offline suite: `python -m unittest discover -s tests -q`. **360 passed**, including 344 existing regression tests and 16 new mock-broker tests.
- Existing coverage includes all 11 converted skills and their coordinator, research and strategy fixtures, Time Machine cutoff and isolation, budget and risk settings, and paper endpoint restrictions.
- New coverage includes attached stop terms, stop activation and cumulative fills, rejected or held stops, unexpected partial fills, fractional-only capacity, retry after cancellation failure, persisted halt, stop preservation, approval and fill races, cancellation confirmation, ambiguous liquidation, changing inventory, and paper-host DELETE handling.
- Python compilation and `git diff --check` passed.

## Authenticated read-only broker preflight

The retry started at **2026-12-02 23:57:25 UTC (6:57:25 p.m. ET)**. The checkout was local `main` at `3d0f4ef` with working-tree changes in the US repository. The effective configuration was `paper_config.example.json`. The documented local override path was absent and no override was supplied. The session used `paper: true`, `paper_balance`, 5% position, 0.5% per-trade risk, 2% daily loss, three trades per day, a 30-second quote limit, a 120-second approval window, 10 bps estimated round-trip slippage, and zero estimated fees. Configuration files and limits were preserved.

| GET probe | Actual result |
|---|---|
| Paper account | ACTIVE in USD. Trading and account blocks both false. Cash and equity $100,000 each. Buying power $200,000. |
| Positions and open orders | Zero returned for each. |
| Market clock | Regular session closed. Next open December 3 at 9:30 a.m. ET and next close at 4:00 p.m. ET. |
| SPY IEX quote | Response received. Quote age was 10,632 seconds and failed the 30-second check. |
| Broker execution lifecycle | Unverified. Preflight used GET requests only. |

## Remaining limitations

- The OTO stop activates after full fill. An unexpected fractional fill, held or rejected child, or missing broker evidence can leave exposure without active protection. The CLI latches the halt and reports the issue. A stop market order can execute below its trigger or remain unfilled during a halt. Equity stop execution is limited to regular hours.
- A GTC entry can rest beyond flat-by or into the next session. The monitor alerts. The operator must cancel working entries through `kill`, and repeat it after transport errors or pending cancels. The halt persists and has no CLI reset. It governs this application's shared journal and cannot prevent orders placed through another client or journal.
- Cancel-then-sell is not atomic at Alpaca. A disconnect, expiry, rejection, delayed fill or restart after stop cancellation can leave exposure unprotected. The application blocks a duplicate sell and requires reconciliation and fresh approval for a replacement. The handoff provides no guarantee of uninterrupted stop coverage.
- Liquidation supports one reconciled full long position during the regular session. Untracked orders or positions, unsupported fractional inventory and uncertain broker responses require operator review. Autonomous liquidation is disabled.
- Time Machine remains based on the existing historical replay assumptions. Vendor revisions, setup selection, and intrabar sequence remain outside the scope of these checks.

## PASS/FAIL checklist

| Check | Result | Evidence |
|---|---|---|
| US repository, skills, strategies, replay and risk settings | PASS | Existing offline regression suite and configuration inspection. |
| Hardcoded paper host and exact entry/exit approval | PASS | Offline client and approval tests. |
| Protective stop payload, activation and reconciliation | PASS | Offline mocked lifecycle only. |
| Kill latch, selective cancel, restart and retry | PASS | Offline mocked lifecycle only. |
| Separately approved liquidation and duplicate prevention | PASS | Offline mocked lifecycle only. |
| Uninterrupted protection through manual liquidation | FAIL | Broker cancellation and liquidation are separate operations. |
| Paper account, positions and open orders | PASS | Authenticated GET checks during this run. |
| Open regular session and fresh IEX data | FAIL | Session closed and SPY IEX quote stale. |
| Broker execution verification | FAIL | No actual paper orders, cancels or liquidations were authorized during remediation. |

No broker orders were submitted or canceled during remediation. No real-money trading, Indian repository access, credential disclosure, commits, or pushes occurred.
