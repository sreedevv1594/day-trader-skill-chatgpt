---
name: day-trader
description: Coordinate US equity setup research, Time Machine replay, virtual budgeting, and user-approved Alpaca paper trading.
---

# Day Trader

Run commands from the repository root. Use the project's sibling skills in this order.

1. Use `$trader-scanner` to identify candidates. Use `$trader-news` to check catalysts, earnings, filings, and data gaps for the selected symbol. Use `$trader-analyst` or `$trader-pelosi` when the user asks for that research.
2. Use `$trader-entry` to check for a completed trigger. Stop if no current-session trigger exists. Use `$trader-exit` to write the matching plan.
3. Use `$trader-timemachine` to save `trader/timemachine.json` from the exact plan. Give the user the probabilities, net P/L with size and costs, historical sample and triggers, seed, and limitations. Simulation alone never justifies a trade.
4. Use `$trader-budget` and `$trader-risk` through `python3 day_trader.py prepare-entry --reason 'signal and news rationale'`. Review the exact sized report returned in that ticket, the IEX quote age, and the planned risk with the user. Stop on any blocker.
5. Use `$trader-broker`. Present the complete sized Time Machine report before giving the user the ticket ID and terminal approval command. The user enters the exact approval in their own terminal for each entry or exit. Keep credentials out of messages and files. Trade using the dedicated Alpaca paper account only.
6. Reconcile order status by ID. Pending and partial fills need follow-up. Use `$trader-alerts` to run the standalone monitor in a separate local process. Use `recover ORDER_ID` for ambiguous order status. Prepare a separately approved closing order when needed.
7. Run `python3 day_trader.py report` at session end. Report realized P/L, costs, virtual cash and any open position. Use `report --mark` when a fresh IEX quote is available and identify missing marks. The persisted SQLite journal is authoritative for this account.
