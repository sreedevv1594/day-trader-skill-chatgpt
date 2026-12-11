# The Day Trader skill for OpenAI Codex

US equity research, intraday replay, and explicitly approved Alpaca paper trading.
Forked from [Jake Schincariol’s day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill).
The original MIT license and attribution are in [LICENSE](LICENSE).

## Install

Clone the fork and open its root in Codex. Use Python 3.10+ with system IANA
time zone data for the paper workflow. No pip dependencies are required.
`pdftotext` is optional for extracting House disclosure PDFs. The original
analysis tools and Claude package remain in the repository for upstream
compatibility. Use the Codex skills in `.agents/skills/` for this workflow.

In Codex, type `$day-trader` to coordinate the workflow, `$trader-scanner`
to screen stocks, or `$trader-timemachine` to replay a plan. The project includes
`$trader-news`, `$trader-entry`, `$trader-exit`, `$trader-risk`,
`$trader-budget`, `$trader-broker`, `$trader-alerts`, `$trader-analyst`, and
`$trader-pelosi`. Run commands below from the repository root.

## Configure

[paper_config.example.json](paper_config.example.json) defines two paper budget
modes. Set `budget_mode` to select one.

| Mode | Cash used for sizing | Maximum entry value | Maximum planned risk per trade | Daily planned loss limit |
| --- | --- | --- | --- | --- |
| `paper_balance` (trial default) | Available Alpaca paper cash | 5% of paper account equity | 0.5% of equity | 2% of equity |
| `fixed_virtual` | Journal cash starting at USD 20 | USD 10 | USD 0.20 | USD 0.60 |

In either mode, `max_trades` sets the maximum entries per New York session
and defaults to 3. In paper-balance mode, set `max_position_pct`,
`max_trade_risk_pct`, and `max_daily_loss_pct` to lower positive percentages
as needed. The app uses current Alpaca equity to calculate the dollar limits
and uses cash to fund the entry and estimated fees. It deducts the greater of
the session's journaled planned risk and realized losses from the daily limit.
Planned risk includes estimated fees and slippage. Each entry requires a fresh
account snapshot at staging and approval. If the approved amount or planned
risk changes, prepare a new ticket. Switching modes also requires a new entry
ticket for any draft staged under the other mode.

For overrides, copy it to `trader/paper-config.json` and use
`python3 day_trader.py --config trader/paper-config.json COMMAND` consistently.
Existing overrides inherit the paper-balance trial default unless they set
`"budget_mode": "fixed_virtual"`. Keep the same `starting_cash` for an existing
journal when switching modes. The journal retains the original starting
capital, recorded trades, and session risk history across modes.
Configuration cannot enable live trading, leverage, margin borrowing,
short selling, or options.

The upstream research tools accept a separate optional `trader/config.json`
for research settings such as opening-range timing. Set an identifying
`SEC_USER_AGENT` locally for SEC requests, or use the relevant command's
`--user-agent` flag. Review each tool's `--help` for settings.

Use an existing dedicated Alpaca **paper** workspace with no other writers.
Set `ALPACA_PAPER_KEY_ID` and `ALPACA_PAPER_SECRET_KEY` in your local
environment using your normal secret manager. Keep credentials out of chat,
shell arguments, and tracked files. The client pins the paper trading host and
IEX data host and rejects redirects. No subscription is needed for this
configuration. See [Alpaca Paper Trading](https://docs.alpaca.markets/us/docs/paper-trading)
and [Fractional Trading](https://docs.alpaca.markets/us/docs/fractional-trading).

## Daily workflow

1. Scan candidates and review catalysts and data gaps. Then check a completed
   signal and write its matching exit plan.

   ```sh
   python3 trader-scanner/scan.py orb --symbols AAPL,MSFT
   python3 trader-news/news.py --tickers AAPL --all --dry-run --write trader/news.json
   python3 trader-entry/entry.py check AAPL --setup orb --write
   python3 trader-exit/exit.py plan --from trader/entry.json --write
   ```

   Continue only when the entry check reports a trigger. Yahoo feeds can be
   delayed. Use the analyst and disclosure skills for additional research.

2. Save the Time Machine report and prepare its sized ticket.

   ```sh
   python3 day_trader.py replay --write trader/timemachine.json
   python3 day_trader.py prepare-entry --reason "Reviewed ORB signal and catalyst"
   ```

   Paper staging requires the scanner, news, entry, exit-plan and Time Machine
   files from the same New York session, in that order. The signal and workflow
   artifacts must be within 30 minutes, and the replay and latest completed
   historical-provider bar within 10 minutes. Use a completed 5-minute ORB, a
   supported opening-range or explicit percentage stop, and an R target.
   Pinned or offline Time Machine runs are for research. The ordinary
   `replay --write` command registers the exact report in the SQLite journal.
   The paper ticket binds all five files by hash and the tool checks them again
   at approval. Regenerate the workflow if evidence expires or changes.
   Entries use the selected budget mode and require at least USD 1 at the
   entry limit and current IEX bid. A protected entry is a single whole-share
   regular-hours GTC limit buy with an attached GTC stop-market sell. If the
   budget cannot fund one share within its limits, the entry is blocked. The
   stop activates only after full entry fill. Use one dedicated paper account
   and one shared journal.

3. Review the complete report and ticket. In your own terminal, run
   `python3 day_trader.py approve ORDER_ID`. The CLI prints the full report
   and exact order before accepting the `APPROVE ORDER_ID` phrase. This approval
   includes the attached stop at the displayed trigger and quantity. Budget,
   inventory, quote, artifact and session checks run again. Submission reserves
   the original unique ID in SQLite. A second approval cannot resend it.

4. Keep the standalone monitor running. When an exit requires review, run
   `python3 day_trader.py prepare-exit --reason "Flat-by time reached"`, then
   review and approve that exit separately. A protected close ticket requests
   an exact market sell and cancellation of the identified stop. Use
   `python3 day_trader.py reconcile ORDER_ID` to record broker results, or
   `recover ORDER_ID` to check a failed or unclear submission.

5. At session end, run `python3 day_trader.py report > trader/eod-report.json`.
   The SQLite journal at `trader/paper.sqlite3` records approvals, broker
   statuses, entry and exit prices and timestamps, quantities, reasons, stop
   and target, the exact Time Machine report, estimated fees, slippage versus
   the staged quote, P/L and virtual cash. The report includes the active budget
   mode. Its cash and virtual equity fields track the journal's historical
   starting cash and fills. In paper-balance mode, sizing uses the broker's own
   cash and equity, which can differ from these journal fields. Use `report --mark` for unrealized
   P/L if a fresh bid exists. Otherwise the report shows an unmarked position.
   Preserve the database to retain order IDs and budget history. Save dated
   end-of-day snapshots if comparing sessions.

## Standalone position monitor

Start one monitor from the repository root in a separate terminal or under a
local process supervisor. Pass the same optional `--config` as the CLI.

```sh
python3 position_monitor.py --interval 15 --remind 300
# Headless example, after the working directory and local environment are configured
nohup python3 -u position_monitor.py >> trader/monitor.log 2>&1 &
```

For the headless example create `trader/` first if it does not exist. The
monitor polls Alpaca Paper and IEX, tracks fills by original ID, and reports stop, target, flat-by, market closure, overnight holdings,
pending orders, inventory mismatches, stale quotes, and connectivity issues.
On an early close it uses the earlier of the plan deadline and five minutes
before the broker clock's close. It keeps monitoring carried positions on
later sessions. Alerts go to standard output and the latest state is written
to `trader/monitor-status.json`. Use an external supervisor if you need restarts
or notifications when the host or process stops. A stale heartbeat means the
monitor may be down or its poll may be blocked. `--once` performs one poll.
Stop with Ctrl-C or SIGTERM. A resumed process reports observed heartbeat
gaps. Closing Codex does not stop a separately managed monitor, but loss of
the host, process, connectivity, or data leaves coverage gaps.

The monitor alerts on unverified protection and the emergency latch. A GTC
entry can continue working past flat-by or into the next session. Use `kill`
to cancel a working entry if the trading window has ended. A stop-market
order can fill below its trigger, and equity stops operate in regular hours.

## Emergency paper controls

```sh
python3 day_trader.py kill
python3 day_trader.py kill-status
python3 day_trader.py prepare-liquidation --reason "Emergency close"
python3 day_trader.py approve ORDER_ID
python3 day_trader.py kill-status
```

`kill` persists the entry block before contacting Alpaca and requests
cancellation of working buys. Protective sells remain in place. After a
disconnect or pending cancellation, rerun `kill`. `kill-status` reads broker
orders and positions and reconciles the journal. Check its issues and
`verified_flat` field. The halt survives process restart and has no CLI reset.

Liquidation requires a reconciled full long position, regular-session access
and a separate exact approval. Reconcile the entry by its original ID first.
If there is a working stop, the approval identifies it and authorizes its
cancellation. The CLI checks cancellation, open orders and inventory before
sending the market sell. Alpaca processes cancellation and sale separately.
A delay, rejection or outage during that handoff can leave the position
unprotected. Check `kill-status` and reconcile the original IDs after any
failure before approving a replacement. Orders or positions outside the
journal require review in the dedicated paper dashboard.

## Recover an order

Run `python3 day_trader.py recover ORDER_ID` using the original client order
ID. A visible broker order reconciles normally. A broker-confirmed
`rejected` order is terminal. A failed transmission or lookup with no
matching order is ambiguous and continues to block other orders.

For legacy DAY orders, after the original session ends and the 15-minute grace period has elapsed,
check all orders and fill activity in the dedicated paper dashboard. For a
legacy reservation without a recorded session close, wait 24 hours from
approval. If the original order is absent and no execution occurred, record
the manual review in your own terminal:

```sh
python3 day_trader.py recover ORDER_ID --verified-absent "Reviewed paper order and fill history for the original session"
```

Type the displayed `VERIFY ABSENT ORDER_ID` phrase. The tool checks the bound
account, repeats the original-ID lookup, verifies no broker orders are working,
and compares the full account inventory with the journal. These checks and the
operator note are recorded in SQLite. This is operational verification based on
the information visible to the operator and the API. It is not a broker
certificate of nonexecution. If any source disagrees, leave the reservation
open and investigate. GTC entry reservations cannot be retired on the basis
of a session-close check. A new trade needs a new ticket and approval.

## Fractional residual exits

Buy orders use the USD 1 floor. A sell uses a positive quantity with at most
nine decimals and must match the entire available long position both in the
journal and at Alpaca. A fractional close requires a currently fractionable
asset. The ticket explicitly labels a sub-dollar full close. Alpaca’s Broker
API FAQ describes a buy-only minimum, and the Trading API documents a
full-position liquidation endpoint with fractional quantities. The Codex
client uses an individually approved, quantity-based Trading API DAY limit
sell for an unprotected routine close, or a DAY market sell for a protected
handoff or emergency liquidation. Each sell has a unique client order ID. It does not call the liquidation endpoint,
which does not document a caller-provided client order ID. Credentialed
acceptance of a sub-dollar DAY limit close remains unverified. If the broker
rejects a residual, reconcile the original order and review the broker’s
paper liquidation options. Any outside fill must be accounted for before
continuing with the local journal. [Alpaca Broker API FAQ](https://docs.alpaca.markets/us/docs/broker-api-faq) [Alpaca Trading API liquidation](https://docs.alpaca.markets/us/reference/deleteopenposition-1)

## Time Machine offline example

```sh
python3 day_trader.py replay \
  --plan tests/fixtures/trader-budget/plan-tsla.json \
  --offline tests/fixtures/trader-timemachine/TSLA-60d5m.json.gz \
  --now 2026-10-19T10:45:00-04:00 --quantity 0.02
```

The report includes 10,000 seeded paths, target/stop/neither probabilities,
expected P/L after modeled costs at the requested size, and counts of
historical sessions and triggers. It trains only on complete regular sessions
strictly prior to the plan date. Opening-range replay uses completed signal
bars and next-bar-open entries in the Codex workflow. The upstream CLI
retains its signal-close assumption for compatibility and supports fan charts.
The result is repeatable for the same data, model, and seed. Monte Carlo
resamples historical bars and models costs. The historical replay separately
applies the supplied rule on recorded sessions and reports gross R. Set rules
before evaluation for research. The retrospective sample and full-session
filter can introduce selection bias. Provider snapshots can be revised, and
next-bar-open execution does not model a paper limit order's fill or queue.
News and price headlines with future or unverifiable timestamps are excluded
from the requested as-of view. The vendor feed may still be incomplete.

## Known limitations

- Historical replay supports opening-range breakouts. Data can have gaps or
  revisions. Independent bar resampling loses serial dependence, and OHLC bars
  cannot resolve within-bar order. The model counts a double touch as a stop
  and assumes modeled execution levels. Results are sensitive to costs and
  sample selection and are not trade recommendations.
- Alpaca IEX quotes cover IEX only. The tool rejects stale quotes and reports
  modeled fees rather than broker fee statements. The aggregate order fill
  timestamp may be approximate for orders ending with a partial fill.
- Stop, target, and flat-by are monitored planning levels. Orders can stay open
  until day expiry and can partially fill. The workflow does not submit
  protective orders or automatically exit. Manage working orders in the
  dedicated paper dashboard and reconcile their final status. A loss can
  exceed the planned budget if an exit is late, unfilled, or gaps.
- A funded paper test was outside this implementation run. The tests use
  fixtures and broker doubles. The paper path is limited to US equities.

## Tests

```sh
python3 -m unittest discover -s tests -v
```
