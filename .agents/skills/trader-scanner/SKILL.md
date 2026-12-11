---
name: trader-scanner
description: Scan US equity watchlists and opening-range breakouts.
---

# trader-scanner

Run from the repository root so all tools share `trader/` artifacts.

```bash
python3 trader-scanner/scan.py orb --symbols AAPL,MSFT
```

Inspect the scanner's data timestamps, failures, and watchlist. Treat Yahoo bars as potentially delayed. Select a candidate for news review before evaluating its entry.

Use `--help` for the tool's supported arguments. See the repository's [trader-scanner tool reference](../../../trader-scanner/SKILL.md) for schemas and flags. Apply the Codex paper workflow for order-related steps.
