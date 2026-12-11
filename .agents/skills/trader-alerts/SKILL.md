---
name: trader-alerts
description: Monitor US market hours and watch price levels on open paper positions.
---

# trader-alerts

Run from the repository root so all tools share `trader/` artifacts.

```bash
python3 position_monitor.py --interval 15
```

Run in a separate local terminal or supervisor. Surface stale data, pending orders, overnight positions, and stop, target or flat-by alerts. Monitoring offers no broker protection or execution. Get a current timestamped IEX quote via day_trader.py quote before staging an exit.

Use `--help` and the README for monitor controls.
