---
name: trader-analyst
description: Review fundamentals and recent filings using SEC EDGAR company facts.
---

# trader-analyst

Run from the repository root so all tools share `trader/` artifacts.

```bash
python3 trader-analyst/facts.py AAPL
```

Use SEC filing dates and distinguish reported periods from derived quarterly values. Follow the SEC user-agent configuration documented in the README.

Use `--help` for the tool's supported arguments. See the repository's [trader-analyst tool reference](../../../trader-analyst/SKILL.md) for schemas and flags. Apply the Codex paper workflow for order-related steps.
