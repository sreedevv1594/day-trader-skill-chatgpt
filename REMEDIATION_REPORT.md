# Codex Day Trader remediation report

This implementation addresses the findings in [AUDIT_REPORT.md](AUDIT_REPORT.md). The 12 Codex skills, SQLite journal, original MIT license, and paper-only Alpaca transport remain in place. All trading verification used offline fixtures and an in-memory fake broker. No brokerage connection, credentials, orders, financial transactions, or subscriptions were used.

## Corrective changes

| Audit finding | Implementation |
|---|---|
| Misleading bracket and exit claims | Legacy alert output, alerts documentation, and exit-plan text now distinguish alerts and planned levels from broker execution. The paper CLI requires a separate approval for each exit. |
| No monitoring outside Codex | The standalone monitor tracks open positions, working and unresolved orders, inventory differences, stop/target bid levels, flat-by, and closed or overnight exposure. The broker calls are reads. Matching fills can update the local journal. |
| Stale data and interruptions | Stale or future IEX timestamps suppress level alerts and produce a coverage warning. Provider and account failures, missed heartbeats, and resumption are surfaced. The one-shot legacy alert evaluator also rejects unusable quote times. |
| Early-close double adjustment and overnight rules | Exit plans carry absolute session times. The legacy alert honors an already-adjusted deadline. The monitor can bring a deadline forward to five minutes before the broker-reported close and keeps raising attention for unresolved positions in later sessions. |
| Failed or unresolved submissions | The journal preserves the original client order ID before transmission and tracks reservation, ambiguous failure, and recovery events. A broker-returned rejection is terminal. A missing ID remains ambiguous until a manual paper order/activity history review and account checks establish operational absence. Locally aborted transmissions are recorded as `not_sent`. There is no automatic retry. |
| Fractional exit minimum gap | The local USD 1 buy gate now checks both the approved limit and a fresh IEX bid. Exit quantity must be positive, within nine decimals, and equal the entire available long position in both the journal and at the broker. Fractional closes require asset eligibility. Sub-dollar full closes are explicitly labeled in the approval ticket. |
| Point-in-time news leakage and estimated rules | Future or unverified timestamps are filtered from headline and market-move output. The Codex historical replay stops substituting implied percent stops for unsupported stop types. It uses the specified percent and R parameters when available and labels unsupported historical replay separately from Monte Carlo. The original legacy replay and simulation remain available. |
| Workflow order and evidence integrity | Entry preparation requires scanner, news, entry, exit-plan, and Time Machine files. It checks source, session, signal, symbol, prices, opening range, plan linkage and freshness. Pinned and offline artifacts cannot be used for paper entry. The journal registers the exact bytes of a current report. The draft binds all five files and revalidates them before transmission. |
| Report presentation and approval | The terminal prints and flushes the complete sized report and exact order before asking for the order-specific phrase. The submission path checks that digest against the stored ticket, validates the displayed report against registered evidence for a buy, and rechecks quote, inventory, budget and expiration. An exit shows the stored original Time Machine report so an older open position can still be closed. |

### Recovery policy

`recover ORDER_ID` checks the original client ID and reconciles a visible broker result, including a confirmed rejection. A failed request, missing response, or missing lookup result alone does not release the reservation. The verified-absence command requires:

1. The original regular session close plus 15 minutes, or 24 hours from approval for a legacy reservation without a recorded close.
2. A manual review of paper order and fill history and a typed `VERIFY ABSENT ORDER_ID` confirmation in a terminal.
3. Matching journal and full broker inventory, no working broker orders, and repeated lookup of the exact original client ID.

The SQLite event stores the operator’s evidence note and the classification. This is an operational verification based on available evidence. A new entry or exit requires a new ticket and separate approval.

### Fractional liquidation evidence

Alpaca’s Broker API FAQ describes the USD 1 minimum as a buy-only check. The Trading API documents a position-liquidation endpoint that accepts fractional quantities up to nine decimal places. That endpoint does not document a caller-provided client order ID. The application retains individually approved, exact-quantity DAY limit exits through the Trading API order endpoint, including eligible full-position residuals, so it can reconcile the original client ID. If the broker declines the close, inspect the exact rejection and broker paper liquidation options. An outside fill requires separate journal reconciliation before continued use. Acceptance of sub-dollar Trading API DAY limits on a real paper account remains unverified. [Alpaca Broker API FAQ](https://docs.alpaca.markets/us/docs/broker-api-faq) [Alpaca Trading API Close a Position](https://docs.alpaca.markets/us/reference/deleteopenposition-1) [Alpaca Fractional Trading](https://docs.alpaca.markets/us/docs/fractional-trading)

## Modified files

- [day_trader.py](day_trader.py) adds linked workflow artifacts, report registration, approval binding, residual validation, and order recovery events in SQLite.
- [position_monitor.py](position_monitor.py) adds the independently runnable monitor, local heartbeat, and read-only broker polling.
- [trader-alerts/alerts.py](trader-alerts/alerts.py), [alerts.example.json](trader-alerts/alerts.example.json), and [trader-alerts/SKILL.md](trader-alerts/SKILL.md) update early-close, stale-price, and alert behavior and instructions.
- [trader-scanner/scan.py](trader-scanner/scan.py), [trader-news/news.py](trader-news/news.py), [trader-entry/entry.py](trader-entry/entry.py), [trader-exit/exit.py](trader-exit/exit.py), and [trader-timemachine/timemachine.py](trader-timemachine/timemachine.py) update artifact provenance, cutoff and linkage without replacing the original signal, exit-planning, or Monte Carlo algorithms.
- The Codex skill manifests for `day-trader`, `trader-alerts`, `trader-broker`, `trader-news`, `trader-risk`, and `trader-timemachine` route to the new workflow. All 12 manifests and relative documentation paths were checked.
- [README.md](README.md) documents monitoring, evidence, manual recovery, residual exits, and research limitations.
- [tests/test_reliability.py](tests/test_reliability.py) adds 13 regressions, including the complete offline workflow. Existing tests in `test_alerts.py`, `test_codex_paper.py`, `test_entry.py`, and `test_news.py` were updated for the corrected behavior and new evidence contract. The repository lint test preserves the historical audit report verbatim.

## Offline verification

The existing suite was rerun and all **327** cases passed (14.057 seconds). The final combined run passed **340** tests in **21.357 seconds**, with zero failures, errors or skips. This includes **13** additional regressions. Regression coverage includes stale IEX and legacy quotes, late and undated historical news, early closes, pending and overnight positions, interruption and reconnect visibility, explicit rejection, ambiguous failure and manual verified absence, valid and blocked fractional residuals, missing or changed workflow artifacts, stale evidence, and exact report presentation.

The original TSLA Time Machine fixture again produced **10,000 scenarios**, seed **19**, **59** historical sessions and **33** historical triggers. To 15:55 ET, it reported **29.17% target first**, **24.20% stop first**, and **46.63% neither**. The expected net P/L for 0.02 shares was **−$0.002027013302560962** with the configured modeled costs.

The end-to-end regression supplied vendor fixtures to the scanner, news, entry, exit, and Time Machine code and blocked network resolution and socket connections. It created and verified all five artifacts and drove the actual preparation, approval, reconciliation, monitoring, and reporting handlers against a fake broker. Both approval callbacks verified the complete report was already displayed. The mock bought 0.02 TSLA shares at $364.15 after a partial entry and canceled remainder, and separately sold the full position at $367.21. The end-of-day report showed **+$0.0612 realized P/L**, **$20.0612 virtual cash**, and no open position. A new Python process read the same balance from SQLite. The original risk tests and default configuration enforce $20 starting cash independent of broker balance, $10 maximum entry value, $0.20 planned risk per trade, $0.60 daily planned loss and three entries per session. The client still refuses live configuration, margin borrowing, shorts, leverage and options.

## Run and operate

From the repository root, run the complete offline suite:

```sh
python3 -m unittest discover -s tests -v
```

Run only the remediation tests, including the complete fake broker workflow:

```sh
python3 -m unittest discover -s tests -p test_reliability.py -v
```

For a future operator on a dedicated paper account, follow the setup in [README.md](README.md). Open the repository in Codex and invoke `$day-trader`. The default research outputs are `trader/watchlist.json`, `trader/news.json`, `trader/entry.json`, `trader/plan.json`, and `trader/timemachine.json`. From a separate terminal or local supervisor, use:

```sh
python3 position_monitor.py --interval 15 --remind 300
```

Read alerts in the process output and check `trader/monitor-status.json` for the last heartbeat. The monitor does not send orders. The paper CLI requires `approve ORDER_ID` in the operator’s terminal for either side. If a result is unclear, use:

```sh
python3 day_trader.py recover ORDER_ID
python3 day_trader.py recover ORDER_ID --verified-absent "Reviewed paper order and fill history for the original session"
python3 day_trader.py report > trader/eod-report.json
```

The second command applies only when the verification conditions above are met. Use the same optional `--config` for the monitor and the paper CLI.

## Remaining limits

- Monitoring depends on a running host, a healthy process, and fresh data. Alerts reach the local process output and heartbeat file. External supervision, delivery, and escalation are deployment concerns. Polling can miss transient events. No stop, target, or flat-by alert guarantees execution or limits loss. A working DAY order can fill after the planned flat-by.
- Broker compatibility was assessed against public documentation and mocks. No credentialed end-to-end acceptance, external dashboard liquidation, or actual order fill was verified. The journal records aggregate broker fills and estimated fee and partial-fill timestamps where appropriate.
- The approval flow ensures report presentation and requires an exact phrase. It cannot prove someone read the report, attest what appeared in chat, or protect a local system whose journal and code are under an untrusted writer’s control.
- Monte Carlo resamples historical bars and reports modeled estimates. The separate retrospective replay applies a supplied setup to historical sessions with next-bar-open fills. Choosing the setup after viewing the sample, selecting complete sessions, revised snapshots, same-bar ambiguity, data gaps, and simulated fills can bias results. This is not an independently point-in-time strategy backtest or a model of limit order fills.
