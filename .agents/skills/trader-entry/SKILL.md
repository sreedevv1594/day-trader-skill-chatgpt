---
name: trader-entry
description: Check a US equity opening-range breakout or other supported entry setup.
---

# trader-entry

Run from the repository root so all tools share `trader/` artifacts.

```bash
python3 trader-entry/entry.py check AAPL --setup orb --write
```

Require a triggered signal on a completed bar. Confirm the symbol, session and signal time before using trader/entry.json. Yahoo timestamps can lag.

Use `--help` for the tool's supported arguments. See the repository's [trader-entry tool reference](../../../trader-entry/SKILL.md) for schemas and flags. Apply the Codex paper workflow for order-related steps.
