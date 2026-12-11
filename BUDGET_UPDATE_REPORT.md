# Day Trader budget update

| Mode | Cash used for sizing | Maximum entry value | Maximum planned risk per trade | Daily planned loss limit |
| --- | --- | --- | --- | --- |
| `paper_balance` (trial default) | Alpaca paper cash | 5% of current equity | 0.5% of current equity | 2% of current equity |
| `fixed_virtual` | Journal cash starting at USD 20 | USD 10 | USD 0.20 | USD 0.60 |

`max_trades` remains configurable and defaults to three entries per New York
session. The three paper-balance percentages can be lowered in the config.
Sizing uses cash and accounts for estimated fees and slippage. The daily
limit counts the greater of journaled planned risk and realized losses.

Entry staging and approval each use a current paper account snapshot.
A change to the approved quantity, planned risk, or budget mode requires a
new entry ticket. Every entry and exit still requires explicit order-specific
approval. Trading remains restricted to cash-funded, long-only, exchange-listed
US equities on Alpaca Paper Trading. Live trading, margin borrowing, leverage,
short selling, and options are prohibited.

The existing SQLite schema and journal history are retained. Keep
`starting_cash` consistent with the journal when switching modes. The report
identifies the active mode and continues to track cash and equity from the
journal's starting capital and fills. Existing config overrides without a
`budget_mode` inherit the trial default.

## Verification

- `python3 -B -m unittest discover -s tests -v` passed all **344 tests**.
- New coverage checks both modes, cash and equity caps, percentage overrides,
  daily risk and trade limits, approval-time balance changes, and reopening
  the same journal after switching modes.
- The suite covers the 12 Codex skills, Time Machine replay, journal recovery,
  position monitoring, workflow evidence, quote freshness, approval, and
  duplicate-order prevention.
- `git diff --check` passed.
- Broker order paths were exercised with test doubles. No orders were
  submitted to Alpaca. No workspace journal was created or reset.
