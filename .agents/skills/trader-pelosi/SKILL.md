---
name: trader-pelosi
description: Review US House financial disclosures and report filing delays and transaction ranges.
---

# trader-pelosi

Run from the repository root so all tools share `trader/` artifacts.

```bash
python3 trader-pelosi/ptr.py --help
```

Report the filer, trade and filing dates, reported amount range, and whether stock identification is uncertain. Public disclosures can be delayed.

Use `--help` for the tool's supported arguments. See the repository's [trader-pelosi tool reference](../../../trader-pelosi/SKILL.md) for schemas and flags. Apply the Codex paper workflow for order-related steps.
