---
name: trader-timemachine
description: Replay an intraday setup with 10,000 scenarios and estimate net P/L after costs.
---

# trader-timemachine

Run from the repository root so all tools share `trader/` artifacts.

```bash
python3 day_trader.py replay --plan trader/plan.json --write trader/timemachine.json
```

Show target-first, stop-first, neither, expected net P/L at the stated size, seed, historical sample and trigger counts, data source and warnings. The Codex replay uses next-bar-open historical entries. For a fan chart use the upstream Time Machine CLI.

Use `--help` for the tool's supported arguments.
