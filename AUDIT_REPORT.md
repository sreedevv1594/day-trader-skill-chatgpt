# Independent audit of the Codex Day Trader

**Verdict:** The offline research-to-journal workflow works, and the implemented broker client is paper-only. The system does not provide unattended protection. The audit also found gaps in rejected-order recovery, fractional exit validation, and point-in-time research. Passing unit tests do not resolve those gaps.

## Scope and evidence

I audited the working tree based on commit `3d0f4ef`, including the existing uncommitted Codex conversion, using Python 3.14.2. I reviewed the broker, budget, journal, replay, alerts, and news code, ran the published offline fixtures and full test suite, and exercised the actual CLI handlers using a fake broker. The successful mock run substituted the Yahoo fetch with the compressed fixture and blocked DNS and socket connections in the harness. An initial setup attempt hit a Yahoo DNS error before the fixture interception was corrected. No brokerage was contacted, no credentials were requested or used, and no real or Alpaca paper orders were submitted.

## Nine-phase assessment

| Phase | Result | Evidence and remaining scope |
|---|---|---|
| 1. Repository analysis | Verified | Original modules, fixtures, and legacy Claude package remain present. `LICENSE` matches HEAD and the README credits Jake Schincariol. Legacy Claude and broker instructions remain in the repository and some are still linked or emitted by Codex tools. |
| 2. Codex skills | Verified locally | All 12 manifests and their referenced paths exist. The documented scripts run from the repository root. A running Codex session’s discovery UI was outside this audit. |
| 3. Time Machine | Replay verified with limitations | Both 10,000-scenario fixture runs succeeded. The Codex replay avoids same-bar signal-fill timing. An unconditional claim of no look-ahead bias is unsupported. |
| 4. Paper trading | Paper-only transport verified, execution controls partially verified | Fixed paper host, fresh IEX checks, offline approval, and partial-fill reconciliation worked. Credentialed compatibility and recovery from permanently absent orders remain open. |
| 5. Trading budget | Defaults and persistence verified | SQLite keeps the starting budget and fills. Local sizing uses virtual cash. Broker cash is a separate submission gate. Broker minimum checks cover entry sizing, with a gap on exits. |
| 6. Workflow | Complete offline mock passed | All research and accounting stages ran. Research and rationale review are coordinated by the master skill. The broker CLI does not require scanner or news artifacts as inputs. |
| 7. Journal and EOD | Verified in the mock | Recorded exact Time Machine ticket report, trade rationale, quantities, aggregate prices/timestamps, estimated fees, quote-relative slippage, realized and unrealized P/L, and virtual cash. EOD generation is manual. |
| 8. Tests | 327 passed | No failures, errors, or skips. Supplemental probes found cases outside the shipped suite. |
| 9. Documentation | Present, with operational discrepancies | The README covers setup, skills, configuration, Alpaca, replay, workflow, and limitations. The legacy alert output contradicts the README’s description of protective orders. |

## Skill and script-path verification

I matched folder names to manifest names, checked each description, resolved all literal Python paths and relative Markdown links, and ran top-level `--help` on each referenced Python script plus the upstream Time Machine tool. All 11 distinct scripts returned exit code 0.

| Skill under `.agents/skills/` | Verified executable path or handoff |
|---|---|
| `day-trader` | `day_trader.py`, with handoffs to the sibling research and execution skills |
| `trader-scanner` | `trader-scanner/scan.py` |
| `trader-news` | `trader-news/news.py` |
| `trader-entry` | `trader-entry/entry.py` |
| `trader-exit` | `trader-exit/exit.py` |
| `trader-timemachine` | `day_trader.py replay`; upstream fan chart in `trader-timemachine/timemachine.py` |
| `trader-risk` | `day_trader.py prepare-entry`; legacy analysis in `trader-risk/check.py` |
| `trader-budget` | `day_trader.py prepare-entry`; legacy sizing in `trader-budget/size.py` |
| `trader-broker` | `day_trader.py show/approve/reconcile/prepare-exit` |
| `trader-alerts` | `trader-alerts/alerts.py`; `day_trader.py quote` |
| `trader-analyst` | `trader-analyst/facts.py` |
| `trader-pelosi` | `trader-pelosi/ptr.py` |

## Offline test run

Command run from the repository root:

```sh
python3 -m unittest discover -s tests -v
```

Actual footer:

```text
----------------------------------------------------------------------
Ran 327 tests in 17.420s

OK
```

## Time Machine replay

Both runs used the original TSLA history fixture and the original TSLA plan fixture, pinned at **2026-10-19 10:45 ET**. The scripts use different horizons by default. The upstream CLI ran to the market close, while the Codex workflow used the plan’s 15:55 flat-by. The complete upstream console report and Codex JSON are appended below.

| Output | Upstream CLI | Codex workflow |
|---|---:|---:|
| Simulation count / seed | 10,000 / 19 | 10,000 / 19 |
| End time (ET) | 16:00 | 15:55 |
| Target first | 29.4% | 29.17% |
| Stop first | 25.5% | 24.20% |
| Neither | 45.1% | 46.63% |
| Green | 51.7% | 52.06% |
| Median terminal price; 5th–95th percentiles | $364.36; $355.54–$373.54 | $364.37; $355.78–$373.19 |
| Simulated mean R | +0.034R | +0.045R |
| Full historical sessions | 59, July 27–October 16 | 59, July 27–October 16 |
| Historical triggers | 33 | 33 |
| Historical target / stop / neither | 13 / 15 / 5 | 12 / 15 / 6 |
| Historical mean R | −0.062R | −0.081R |
| Historical entry assumption | Signal-bar close | Next-bar open |
| Expected net P/L at 0.020 shares | Upstream console reports R | **−$0.002027013302560962** |

Codex gross expectation was **+$0.2628293348719519 per share**. The model deducts **$0.36418 per share** at 10 bps round trip and **$0.00** in fixed fees. At 0.020 shares, that is about **+$0.00526 gross**, **$0.00728 modeled costs**, and **−$0.00203 net**. These are simulated expectations. The cost estimate applies to the Monte Carlo results. Historical replay reports gross R with idealized execution.

```sh
python3 trader-timemachine/timemachine.py run \
  --plan tests/fixtures/trader-budget/plan-tsla.json \
  --offline tests/fixtures/trader-timemachine/TSLA-60d5m.json.gz \
  --now '2026-10-19 10:45'
python3 day_trader.py replay \
  --plan tests/fixtures/trader-budget/plan-tsla.json \
  --offline tests/fixtures/trader-timemachine/TSLA-60d5m.json.gz \
  --now 2026-10-19T10:45:00-04:00 --quantity 0.02
```

### Look-ahead and execution assumptions

- **Verified on the Codex fixture.** The parser requires closed regular-session bars. The simulation pool excludes the entire plan date, and rule inference sees only the plan-day bars through the signal. Historical signals use the opening range and then the first qualifying completed bar. Entry uses the following bar’s open, and outcomes use bars from that entry onward. I multiplied 32 post-signal OHLC fields by seven and reran the fixture. The Monte Carlo and historical result objects matched verbatim. The shipped tests also compare runs at two as-of times and check a synthetic next-bar-open entry.
- **Limits on a broader claim.** The replay applies a rule and reward/risk parameters selected for the current plan to the earlier sample. Rule selection and exclusions are not proven point-in-time for those earlier dates. For example, unsupported stop types can become a percentage inferred from the current plan, and selection of complete historical sessions uses bars later than each historical signal. The source is a saved vendor snapshot with no revision history. Next-bar-open fills use a modeled market-style fill and recompute levels, while the CLI submits a capped day limit at the planned price. The upstream CLI retains its optimistic signal-close execution assumption. Neither result establishes a point-in-time strategy backtest or fill-rate estimate.
- **Separate historical news defect.** The 10:45 ET mock news command printed a 10:52 ET price move. `collect_moves` does not apply the pinned cutoff, and the separate headline filter allows a ten-minute future tolerance. I excluded the future price move from the mock rationale. This defect is outside the Monte Carlo calculation but affects any claim that the complete historical workflow is as-of safe.

## Trading control checks

| Control | Result |
|---|---|
| Live trading | Verified for the unchanged implemented client. Configuration rejects `paper=false` and endpoint overrides. The transport constructs trading URLs from the fixed Alpaca paper host, uses a separate fixed data host for IEX, and blocks redirects. The shipped intercepted-HTTP test verified a paper POST URL even with a live URL environment override. This finding covers the Codex client, not external tools, source edits, or the legacy Claude integration. [Alpaca paper endpoint and account details](https://docs.alpaca.markets/us/docs/paper-trading) |
| Fractional sizing | Verified that entries floor quantity to nine decimals for fractionable assets and to whole shares otherwise. The mock buy was 0.027458948 shares at a $364.18 limit, for $9.99999968264 of entry value and $0.17090943496264 of planned risk. A $1 minimum gate applies to entry sizing. Brokerage acceptance of any particular order is unverified; Alpaca’s fractional page describes day limits in its supported-types section and also contains a market-only statement. [Alpaca fractional order types and minimum](https://docs.alpaca.markets/us/docs/fractional-trading) |
| Broker minimum on exits | Gap. A mocked 0.001-share canceled partial fill produced a $0.36414 sell ticket and reached the fake broker. The exit path has no $1 check or explicit full-position liquidation exception. Whether the broker accepts that residual under its closing-order rules is unverified. [Alpaca fractional trading](https://docs.alpaca.markets/us/docs/fractional-trading) |
| Starting cash and restart | Verified. An empty journal reported $20.00. Staging at broker cash balances of $100,000 and $20 produced identical quantities. Approval at $0.99 broker cash was blocked independently. A new Python process opened the same SQLite file and recovered $20.0612 after the fill cycle. |
| Approval and report presentation | Verified for normal CLI use. Both buy and sell tickets printed their full Time Machine report and exact order before the input callback ran. The suite verified that noninteractive approval stops before broker initialization, a different ID’s phrase is rejected, and a three-minute-old ticket is rejected. The CLI proves presentation in that terminal flow, not that a person read it or that Codex had already posted it in chat. The internal Python submission helper checks only the approval string; local code with access to the journal and credentials is inside the trust boundary. |
| Duplicate prevention | Verified on the same journal. The CLI refused a second approval of the same ID and refused a separate draft while the first was pending. The unit test lost a POST response and recovered the same broker ID without a second POST. Reservation is committed before the request. Independent journals or outside writers remain outside the guarantee. |
| Partial fills | Verified. A partial entry was marked pending, blocked an exit while still working, then became a journaled long holding when the remaining order was canceled. The journal uses cumulative fill quantity and weighted average price. Partial timestamps can be estimated and the ledger does not retain each individual fill event. |
| Rejection and failed transmission | An explicit broker order object with status `rejected` reconciled to a terminal state, releasing the reservation. A mocked HTTP 422 with no matching order left `submitting` indefinitely; the public CLI has no verified-absent resolution path. The same symbol/session remains blocked after any submitted entry, including a terminal rejection, by design. |
| Stale data | The shipped suite rejects a 31-second IEX quote, a future timestamp, and an expired approval. Paper entry also gates on recent completed Yahoo data. The legacy alert evaluator has its own gap: a previous-session mocked price still produced a current stop alert. |

## Stops, targets, and flat-by with Codex closed

`alerts.py add --from-plan` writes stop, target, and time rules for the plan’s date. `alerts.py check` is a one-shot local poll. It prints any threshold or time event found at that invocation. Nothing in the repository autonomously polls or sends a notification after Codex closes or disconnects. An independently running scheduler could invoke the alerts script, but no scheduler or automatic submission was installed or tested. A paper position stays open until an exit fills. A working broker-side DAY limit can remain eligible to fill through the broker session even if the local process is gone, including after the planned flat-by time.

The 15:55 offline poll emitted a flat-by alert. It also incorrectly said that bracket protection already sits at the broker and pointed to legacy ticket commands. The audited paper client submits simple DAY limit orders and does not attach stop-loss or take-profit orders. A further probe confirmed that a plan already adjusted to **12:55 ET** on the **2026-11-27** early close was shifted a second time by the alert helper, to **09:55 ET**. Date-bound plan alerts also do not follow an overnight position into a later session.

## Complete offline mock workflow

I ran the scanner, news, entry, and exit-planner CLIs with the repository fixtures and wrote their outputs under a temporary directory. The scanner nominated TSLA from a 15-minute opening range of **$354.47–$362.18**, with a **$364.18** breakout close at **10:15 ET**. The news review identified earnings and deal headlines, no TSLA SEC CIK in the fixture, and the out-of-time price move discussed above. The entry tool confirmed the signal, and the exit tool wrote the matching **$358.32 stop**, **$370.04 target**, and **15:55 ET flat-by**. I selected a 1R target to match the supplied Time Machine plan fixture.

The harness then ran `prepare-entry`, `approve`, `reconcile`, `report --mark`, `prepare-exit`, separate `approve` and `reconcile`, and finally `report` at a pinned 16:00 ET. It reused the real replay algorithm, with the fixture standing in for Yahoo, and used synthetic IEX-style quotes and broker responses. Those quotes exist only to exercise the lifecycle and are independent of the historical chart. The approval input callback asserted the report and exact order were already printed. This was a mock of the manual decision, not a brokerage execution.

| Step | Observed result |
|---|---|
| Preview and risk validation | 0.027458948 shares at $364.18; planned risk $0.17090943496264; expected net P/L −$0.002782982643516486 for the staged size |
| Entry approval | One fake order accepted as `new`; duplicate ID and then alternate draft blocked |
| Entry reconciliation | 0.010 shares partial; ultimately 0.020 shares at $364.15 with unfilled remainder canceled |
| Mark open position | Cash $12.7170; 0.020 shares marked at synthetic bid $365.00; unrealized P/L +$0.0170 |
| Exit approval and fill | Separate fake sell for 0.020 shares with limit $367.20; filled at $367.21 at 15:55 ET |
| End-of-day journal | Realized +$0.0612, unrealized $0, estimated fees $0, quote-relative slippage cost −$0.0004, no open position or unresolved order, $20.0612 cash/equity |
| Restart | A separate Python process recovered $20.0612 cash from the same SQLite database |

## Defect and release summary

1. **High — protective coverage and misleading output.** The bot offers manual monitoring only; the alert text claims broker-side bracket protection the Codex client never creates. Early-close alerts can fire three hours early, stale quotes can ring alerts, and dated rules expire even when a position remains open. See [alert evaluation](trader-alerts/alerts.py#L420), [plan alerts](trader-alerts/alerts.py#L500), and [alert output](trader-alerts/alerts.py#L588).
2. **High — unresolved submission can halt the account workflow.** With a failed POST and no broker order found, the durable reservation remains pending indefinitely. Retain the no-blind-retry guarantee and distinguish a confirmed rejection or verified-absent order from an ambiguous submission. See [submission and reconciliation](day_trader.py#L425).
3. **Medium — residual fractional exit minimum lacks a policy.** Sub-dollar exits reach the mock POST. Verify Alpaca’s full-liquidation behavior before treating these as valid or rejecting them locally. See [entry sizing](day_trader.py#L123) and [exit staging](day_trader.py#L372).
4. **Medium — point-in-time claims need narrower scope.** The current signal and Codex fill timing pass the fixture checks. Historical rule selection and completeness filters, fill modeling, and the separate news cutoff prevent a blanket no-look-ahead claim. See [historical replay](trader-timemachine/timemachine.py#L452), [news selection](trader-news/news.py#L411), and [price moves](trader-news/news.py#L308).
5. **Medium — human approval and research order are workflow controls.** The supported terminal shows the report before accepting approval, but the tool cannot attest that the operator read it or that the Codex chat delivered it first. Scanner and news outputs are not required by the broker CLI. See [staging](day_trader.py#L340) and [CLI approval](day_trader.py#L552).
6. **Verification boundary.** Exact Alpaca behavior for supported account types, assets, fractional residuals, or brokerage rejections remains unverified without a credentialed test. This audit used no credentials or broker access. The audited code was left unchanged.

## Appendix A — Full upstream fixture console report

```text
TSLA buy, Monday 2026-10-19: entry 364.18 at 10:15 AM (bar 8), stop 358.32, target 370.04 (1R, risk 5.86 a share).
10,000 replays of the rest of the session, 10:15 AM to 4:00 PM (69 five-minute bars), seed 19.
Each bar is drawn whole from TSLA's own 5-min bars at the same time of day (+-2 bars) over its last 59 full sessions (2026-07-27 to 2026-10-16).

  target first   29.4 %
  stop first     25.5 %
  neither        45.1 %   still open at 4:00 PM
  green          51.7 %   target first, or above the entry at 4:00 PM

  Price at 4:00 PM: median 364.36, 90 % of replays between 355.54 and 373.54.
  Average R: +0.034 (R = the 5.86 risk: +1R at the target, -1R at the stop).

History: the same rule (15-min opening range, stop at the opening-range midpoint, 1R target) on each of those 59 real sessions fired 33 times: 13 target, 15 stop, 5 neither. Average R -0.062.

Close to a coin flip: target first 29.4 % vs stop first 25.5 %.
45.1 % of the replays hit neither by 4:00 PM; the price at 4:00 PM decides those.

A simulation built from TSLA's own last 59 full sessions. It is not a prediction: earnings, news and halts can do things those sessions never did. Same seed, same numbers. Repeat this run with --seed 19.
Next: /trader-budget sizes it to your budget and your max loss per trade.
```

## Appendix B — Full Codex offline Time Machine JSON

```json
{
  "created_by": "trader-timemachine",
  "created_at": "2026-10-19T14:45:00Z",
  "source": "offline",
  "data": {
    "symbol": "TSLA",
    "interval": "5m",
    "range": "60d",
    "last_bar": "2026-10-19 10:40 ET",
    "confirmed_orb_close": true,
    "entry_in_bar_range": true,
    "dropped": {
      "no_price": 0,
      "off_grid": 1,
      "not_complete": 1,
      "outside_hours": 0
    },
    "short_sessions_left_out": [],
    "last_bar_close_age_seconds": 0.0,
    "freshness": "historical fixture"
  },
  "plan": {
    "symbol": "TSLA",
    "side": "buy",
    "date": "2026-10-19",
    "setup": "orb",
    "entry": 364.18,
    "entry_time": "10:15 AM",
    "entry_bar": 8,
    "stop": 358.32,
    "target": 370.04,
    "risk_per_share": 5.86,
    "target_r": 1.0,
    "opening_range": {
      "high": 362.18,
      "low": 354.47,
      "minutes": 15
    },
    "stop_rule": "or_mid",
    "interval": "5m",
    "flat_by": "15:55",
    "from": "flags"
  },
  "mc": {
    "replays": 10000,
    "seed": 19,
    "window": 2,
    "bars_left": 68,
    "p_target": 0.2917,
    "p_stop": 0.242,
    "p_neither": 0.4663,
    "p_green": 0.5206,
    "median_close": 364.37,
    "p5_close": 355.78,
    "p95_close": 373.19,
    "avg_R": 0.045,
    "expected_gross_per_share": 0.2628293348719519,
    "r_at_target": 1.0,
    "band_paths": 2000,
    "until": "15:55",
    "pool_sessions": 59,
    "pool_from": "2026-07-27",
    "pool_to": "2026-10-16",
    "band_times": [
      "10:15",
      "10:20",
      "10:25",
      "10:30",
      "10:35",
      "10:40",
      "10:45",
      "10:50",
      "10:55",
      "11:00",
      "11:05",
      "11:10",
      "11:15",
      "11:20",
      "11:25",
      "11:30",
      "11:35",
      "11:40",
      "11:45",
      "11:50",
      "11:55",
      "12:00",
      "12:05",
      "12:10",
      "12:15",
      "12:20",
      "12:25",
      "12:30",
      "12:35",
      "12:40",
      "12:45",
      "12:50",
      "12:55",
      "13:00",
      "13:05",
      "13:10",
      "13:15",
      "13:20",
      "13:25",
      "13:30",
      "13:35",
      "13:40",
      "13:45",
      "13:50",
      "13:55",
      "14:00",
      "14:05",
      "14:10",
      "14:15",
      "14:20",
      "14:25",
      "14:30",
      "14:35",
      "14:40",
      "14:45",
      "14:50",
      "14:55",
      "15:00",
      "15:05",
      "15:10",
      "15:15",
      "15:20",
      "15:25",
      "15:30",
      "15:35",
      "15:40",
      "15:45",
      "15:50",
      "15:55"
    ]
  },
  "history": {
    "sessions": 59,
    "triggered": 33,
    "target": 12,
    "stop": 15,
    "close": 6,
    "green": 15,
    "avg_R": -0.081,
    "rule": {
      "setup": "orb",
      "or_minutes": 15,
      "stop_rule": "or_mid",
      "target_r": 1.0
    },
    "trades": [
      {
        "date": "2026-07-28",
        "time": "11:50 AM",
        "entry": 307.98,
        "stop": 304.89,
        "target": 311.07,
        "outcome": "target",
        "R": 1.0
      },
      {
        "date": "2026-07-30",
        "time": "10:05 AM",
        "entry": 307.77,
        "stop": 304.42,
        "target": 311.12,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-08-03",
        "time": "10:00 AM",
        "entry": 318.83,
        "stop": 314.41,
        "target": 323.25,
        "outcome": "target",
        "R": 1.0
      },
      {
        "date": "2026-08-04",
        "time": "1:25 PM",
        "entry": 327.29,
        "stop": 323.97,
        "target": 330.61,
        "outcome": "close",
        "R": -0.04
      },
      {
        "date": "2026-08-05",
        "time": "10:10 AM",
        "entry": 326.4,
        "stop": 323.08,
        "target": 329.72,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-08-06",
        "time": "10:00 AM",
        "entry": 320.23,
        "stop": 317.48,
        "target": 322.98,
        "outcome": "target",
        "R": 1.0
      },
      {
        "date": "2026-08-07",
        "time": "9:50 AM",
        "entry": 326.92,
        "stop": 323.89,
        "target": 329.95,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-08-10",
        "time": "10:00 AM",
        "entry": 329.48,
        "stop": 327.78,
        "target": 331.18,
        "outcome": "target",
        "R": 1.0
      },
      {
        "date": "2026-08-11",
        "time": "10:05 AM",
        "entry": 334.9,
        "stop": 331.66,
        "target": 338.14,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-08-13",
        "time": "9:55 AM",
        "entry": 332.5,
        "stop": 328.46,
        "target": 336.54,
        "outcome": "target",
        "R": 1.0
      },
      {
        "date": "2026-08-14",
        "time": "9:50 AM",
        "entry": 348.33,
        "stop": 344.9,
        "target": 351.76,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-08-17",
        "time": "9:50 AM",
        "entry": 342.69,
        "stop": 339.45,
        "target": 345.93,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-08-19",
        "time": "10:30 AM",
        "entry": 342.38,
        "stop": 339.41,
        "target": 345.35,
        "outcome": "target",
        "R": 1.0
      },
      {
        "date": "2026-08-21",
        "time": "10:00 AM",
        "entry": 354.37,
        "stop": 349.23,
        "target": 359.51,
        "outcome": "target",
        "R": 1.0
      },
      {
        "date": "2026-08-25",
        "time": "10:10 AM",
        "entry": 352.46,
        "stop": 350.72,
        "target": 354.2,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-08-27",
        "time": "10:15 AM",
        "entry": 352.37,
        "stop": 348.1,
        "target": 356.64,
        "outcome": "close",
        "R": 0.65
      },
      {
        "date": "2026-08-31",
        "time": "9:50 AM",
        "entry": 359.42,
        "stop": 351.54,
        "target": 367.3,
        "outcome": "target",
        "R": 1.0
      },
      {
        "date": "2026-09-03",
        "time": "9:50 AM",
        "entry": 377.43,
        "stop": 370.54,
        "target": 384.32,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-09-08",
        "time": "10:25 AM",
        "entry": 363.95,
        "stop": 359.2,
        "target": 368.7,
        "outcome": "target",
        "R": 1.0
      },
      {
        "date": "2026-09-10",
        "time": "9:50 AM",
        "entry": 366.37,
        "stop": 361.53,
        "target": 371.21,
        "outcome": "close",
        "R": -0.66
      },
      {
        "date": "2026-09-16",
        "time": "9:50 AM",
        "entry": 359.98,
        "stop": 357.19,
        "target": 362.77,
        "outcome": "target",
        "R": 1.0
      },
      {
        "date": "2026-09-17",
        "time": "10:10 AM",
        "entry": 372.95,
        "stop": 367.25,
        "target": 378.65,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-09-21",
        "time": "9:55 AM",
        "entry": 377.6,
        "stop": 373.8,
        "target": 381.4,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-09-22",
        "time": "1:55 PM",
        "entry": 379.34,
        "stop": 376.06,
        "target": 382.62,
        "outcome": "close",
        "R": 0.03
      },
      {
        "date": "2026-09-23",
        "time": "10:00 AM",
        "entry": 385.14,
        "stop": 381.77,
        "target": 388.51,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-09-24",
        "time": "10:00 AM",
        "entry": 378.87,
        "stop": 377.43,
        "target": 380.31,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-09-30",
        "time": "1:35 PM",
        "entry": 352.59,
        "stop": 349.46,
        "target": 355.72,
        "outcome": "close",
        "R": 0.37
      },
      {
        "date": "2026-10-01",
        "time": "10:50 AM",
        "entry": 358.64,
        "stop": 356.86,
        "target": 360.42,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-10-02",
        "time": "10:05 AM",
        "entry": 371.37,
        "stop": 365.37,
        "target": 377.37,
        "outcome": "close",
        "R": -0.01
      },
      {
        "date": "2026-10-05",
        "time": "9:50 AM",
        "entry": 374.1,
        "stop": 368.36,
        "target": 379.84,
        "outcome": "target",
        "R": 1.0
      },
      {
        "date": "2026-10-09",
        "time": "9:50 AM",
        "entry": 387.54,
        "stop": 384.25,
        "target": 390.83,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-10-13",
        "time": "10:45 AM",
        "entry": 375.49,
        "stop": 373.09,
        "target": 377.89,
        "outcome": "stop",
        "R": -1.0
      },
      {
        "date": "2026-10-15",
        "time": "10:45 AM",
        "entry": 360.75,
        "stop": 358.94,
        "target": 362.56,
        "outcome": "target",
        "R": 1.0
      }
    ],
    "entry_fill_model": "next_bar_open"
  },
  "verdict": "Close to a coin flip: target first 29.2 % vs stop first 24.2 %.",
  "verdict_notes": [
    "46.6 % of the replays hit neither by 3:55 PM; the price at 3:55 PM decides those."
  ],
  "warnings": [
    "Yahoo historical bars can lag or be revised. The pool excludes the plan date and incomplete sessions.",
    "OHLC cannot establish intrabar ordering. Stop takes precedence and simulation fills at modeled levels.",
    "Resampled bars break serial dependence. Historical replay uses next-bar opens and the supplied rule.",
    "Costs are estimates. Gaps, slippage, and unfilled limits can produce larger losses."
  ],
  "note": "A simulation built from TSLA's own last 59 full sessions. It is not a prediction: earnings, news and halts can do things those sessions never did. Same seed, same numbers.",
  "costs": {
    "round_trip_slippage_per_share": "0.36418",
    "round_trip_fees": "0.00",
    "net_per_share_before_fixed_fees": "-0.1013506651280481",
    "quantity": "0.02",
    "expected_net_pnl": "-0.002027013302560962"
  }
}
```

## Appendix C — Mock execution evidence

IDs below are local mock identifiers. Totals in this appendix include the main workflow and isolated edge-case probes.

```json
{
  "initial_cash": "20.00",
  "first_ticket": {
    "symbol": "TSLA",
    "qty": "0.027458948",
    "limit_price": "364.18",
    "side": "buy",
    "time_in_force": "day",
    "type": "limit",
    "extended_hours": false,
    "client_order_id": "dt-eda78a0226628fb023973ae8d3fbbe11"
  },
  "planned_risk": "0.17090943496264",
  "staged_net": "-0.0027829826435164861193988",
  "insufficient_broker_cash": "Paper account has an existing position or insufficient cash.",
  "duplicate": "Approval is only available for draft orders.",
  "alternate": "Reconcile pending orders and close the current position first.",
  "partial": {
    "broker_order_id": "bk-1",
    "filled_qty": "0.010000000",
    "status": "partially_filled",
    "filled_avg_price": "364.15",
    "fill_time": "2026-10-19T10:45:15-04:00",
    "timestamp_kind": "estimated"
  },
  "blocked_exit": "An exit requires one reconciled open position.",
  "buy": {
    "broker_order_id": "bk-1",
    "filled_qty": "0.020000000",
    "status": "canceled",
    "filled_avg_price": "364.15",
    "fill_time": "2026-10-19T10:45:25-04:00",
    "timestamp_kind": "estimated"
  },
  "open_cash": "12.71700000000",
  "open_pnl": "0.01700000000",
  "exit_order": {
    "symbol": "TSLA",
    "qty": "0.020000000",
    "limit_price": "367.20",
    "side": "sell",
    "time_in_force": "day",
    "type": "limit",
    "extended_hours": false,
    "client_order_id": "dt-8757374bb21e839e44d941ec972025d8"
  },
  "exit_fill": {
    "broker_order_id": "bk-2",
    "filled_qty": "0.020000000",
    "status": "filled",
    "filled_avg_price": "367.21",
    "fill_time": "2026-10-19T15:55:00-04:00",
    "timestamp_kind": "filled_at"
  },
  "closing_cash": "20.06120000000",
  "session_pnl": "0.06120000000",
  "restart_cash": "20.06120000000",
  "total_mock_posts": 5,
  "probes": {
    "explicit_rejected": "rejected",
    "absent_after_error": [
      "Alpaca returned HTTP 422.",
      "Broker has no matching order yet. Submission remains unresolved."
    ],
    "subdollar_exit": {
      "mock_post_value": "0.36414"
    }
  }
}
```
