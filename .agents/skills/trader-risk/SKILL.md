---
name: trader-risk
description: Validate paper trade limits, US session, fresh quotes, and long-only inventory.
---

# trader-risk

Run from the repository root so all tools share `trader/` artifacts.

```bash
python3 day_trader.py prepare-entry --reason 'Reviewed ORB signal and catalyst'
```

Report blockers verbatim and stop the workflow if any check fails. The five workflow artifacts must agree and remain current. Approval repeats these checks. For offline analysis of legacy order files, use trader-risk/check.py --help.

Use `--help` for the tool's supported arguments.
