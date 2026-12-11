---
name: trader-broker
description: Prepare, reconcile, and report on Alpaca paper orders after exact user approval.
---

# trader-broker

Run from the repository root so all tools share `trader/` artifacts.

```bash
python3 day_trader.py show ORDER_ID
```

Share the exact paper ticket and Time Machine report. Direct the user to run python3 day_trader.py approve ORDER_ID in their own terminal and type the displayed phrase. Use reconcile ORDER_ID to retrieve order status and fills. Use recover ORDER_ID to investigate an ambiguous failure. Follow the README before recording verified absence. Use prepare-exit --reason with an exit rationale, and require separate approval. Use the paper CLI for every broker action.

Use `--help` for the tool's supported arguments.
