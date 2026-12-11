---
name: trader-budget
description: Size a US equity paper trade against the independent virtual account and fractional share limits.
---

# trader-budget

Run from the repository root so all tools share `trader/` artifacts.

```bash
python3 day_trader.py prepare-entry --reason 'Reviewed ORB signal and catalyst'
```

Report the quantity, maximum entry value and planned loss. The paper workflow performs sizing and risk checks in one step. For offline allocation analysis, use trader-budget/size.py --help.

Use `--help` for the tool's supported arguments.
