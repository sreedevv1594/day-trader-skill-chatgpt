---
name: trader-exit
description: Plan a long stock trade's stop, target, and flat-by time from a triggered entry.
---

# trader-exit

Run from the repository root so all tools share `trader/` artifacts.

```bash
python3 trader-exit/exit.py plan --from trader/entry.json --write
```

Review the exact stop, target, entry limit, and reward-to-risk. Pass trader/plan.json to Time Machine. Stops and targets are monitoring levels in the paper workflow.

Use `--help` for the tool's supported arguments. See the repository's [trader-exit tool reference](../../../trader-exit/SKILL.md) for schemas and flags. Apply the Codex paper workflow for order-related steps.
