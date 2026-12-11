"""Poll a dedicated Alpaca paper account and journal. Broker access is read-only."""
import argparse
import datetime as dt
import os
import sqlite3
import signal
import sys
import threading

import day_trader as trader


def flat_due(plan, local, clock):
    if not plan.get("flat_by"):
        return False
    deadline = dt.datetime.combine(local.date(), trader.clock_time(plan["flat_by"]), trader.NY)
    if clock and clock[0] and clock[1].astimezone(trader.NY).date() == local.date():
        deadline = min(deadline, clock[1] - dt.timedelta(minutes=5))
    return local >= deadline


def poll(journal, broker, cfg, clock_now=None):
    clock_now = clock_now or trader.now
    alerts = {}

    def attention(key, message):
        alerts[key] = message

    if journal.halted():
        attention("halt", "Emergency kill switch active. Use kill-status to verify broker state.")
    try:
        account = broker.request("account")
        with journal.db:
            journal.account(account["id"])
        if account.get("trading_blocked") or account.get("account_blocked"):
            attention("account_blocked", "Paper account is blocked. Verify open positions with the broker.")
    except (trader.Blocked, ValueError, KeyError, OSError) as exc:
        attention("account", f"Paper account unavailable or mismatched. Verify broker state. {exc}")
        broker = None

    clock = None
    inventory = None
    remote_open = None
    if broker is not None:
        rows = journal.orders()
        open_entries = {t["entry_id"] for t in trader.ledger(
            journal, clock_now().astimezone(trader.NY).date().isoformat())["positions"]}
        # Reconcile independent exits before checking their entry's protection.
        for row in sorted(rows, key=lambda r: r["side"] == "buy"):
            if row["ticket"].get("protective_leg") or row["status"] == "draft":
                continue
            if row["status"] in trader.TERMINAL and not (
                row["id"] in open_entries and row["ticket"]["order"].get("order_class") == "oto"
            ):
                continue
            identifier = row["id"]
            try:
                outcome = trader.recover(journal, broker, identifier)
                execution = outcome.get("execution", {})
                if execution.get("protection") == "unverified":
                    attention(f"protection:{identifier}",
                              f"Order {identifier} protection is unverified. {execution['protection_issue']}")
                if outcome["classification"] in trader.TERMINAL and row["status"] not in trader.TERMINAL:
                    attention(f"resolved:{identifier}",
                              f"Order {identifier} transitioned to {outcome['classification']}. Review fills.")
            except (trader.Blocked, ValueError, KeyError, TypeError, ArithmeticError, OSError) as exc:
                attention(f"reconcile:{identifier}", f"Order {identifier} could not be reconciled. {exc}")
        for endpoint in ("clock", "positions", "orders?status=open&limit=500"):
            try:
                result = broker.request(endpoint)
                if endpoint == "clock":
                    if type(result["is_open"]) is not bool:
                        raise ValueError("invalid broker session state")
                    clock = (result["is_open"], trader.stamp(result["next_close"]))
                elif endpoint == "positions":
                    inventory = result
                else:
                    remote_open = result
            except (trader.Blocked, ValueError, KeyError, TypeError, OSError) as exc:
                attention(endpoint, f"Paper broker {endpoint} unavailable. Verify broker state. {exc}")

    local = clock_now().astimezone(trader.NY)
    day = local.date().isoformat()
    state = trader.ledger(journal, day)
    known_ids = {row["ticket"]["order"]["client_order_id"]
                 for row in journal.orders() if row["status"] != "draft"}
    for identifier in state["unreconciled"]:
        row = journal.find(identifier)
        suffix = " Regular market is closed." if clock and not clock[0] else ""
        if row["day"] < day:
            suffix += " This order has carried over from an earlier session."
        elif flat_due(row["ticket"]["report"]["plan"], local, clock):
            suffix += " Flat-by deadline reached while this order remains unresolved."
        attention(f"pending:{identifier}",
                  f"Order {identifier} is {row['status']}. Review status and fills.{suffix}")
    if remote_open is not None:
        for order in remote_open:
            identifier = order.get("client_order_id") or order["id"]
            if identifier not in known_ids:
                attention(f"external:{identifier}", f"Untracked broker order {identifier} requires review.")

    tracked = {t["symbol"]: t["open_quantity"] for t in state["positions"]}
    if inventory is not None:
        observed = {p["symbol"]: trader.dec(p["qty"]) for p in inventory if p["side"] == "long"}
        if observed != tracked or len(observed) != len(inventory):
            attention("inventory", "Broker inventory differs from the paper journal. Review positions and fills.")

    for trade in state["positions"]:
        symbol = trade["symbol"]
        key = trade["entry_id"]
        plan = trade["time_machine"]["plan"]
        original_day = trader.stamp(trade["entry_time"]).astimezone(trader.NY).date()
        timing = []
        if local.date() > original_day:
            timing.append("overnight position")
        elif flat_due(plan, local, clock):
            timing.append("flat-by due")
        if clock and not clock[0]:
            timing.append("regular market closed")
        if timing:
            attention(f"deadline:{key}", f"{symbol} remains open ({', '.join(timing)}). Review paper exit.")
        if broker is None or (clock and not clock[0]):
            continue
        try:
            quote = trader.fresh_quote(broker.latest(symbol), cfg, clock_now())
            bid = trader.dec(quote["bid"])
            if bid <= trader.dec(trade["stop"]):
                attention(f"stop:{key}", f"{symbol} IEX bid {bid} reached stop {trade['stop']}. Review paper exit.")
            if bid >= trader.dec(trade["target"]):
                attention(f"target:{key}", f"{symbol} IEX bid {bid} reached target {trade['target']}. Review paper exit.")
        except (trader.Blocked, ValueError, KeyError, TypeError, ArithmeticError, OSError) as exc:
            attention(f"quote:{key}", f"{symbol} price monitoring unavailable. {exc}")
    return alerts


def write_status(path, status):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    temporary.write_text(trader.encode(status) + "\n", encoding="utf-8")
    temporary.replace(path)


def run(journal, broker_factory, cfg, path, stop, interval=15, remind=300, once=False,
        emit=print, clock_now=None):
    clock_now = clock_now or trader.now
    previous = {}
    if path.is_file():
        try:
            previous = trader.read(path)
        except (ValueError, OSError):
            emit("ATTENTION: Previous monitor heartbeat is unreadable.")
    if previous.get("at"):
        age = (clock_now() - trader.stamp(previous["at"])).total_seconds()
        if previous.get("state") == "stopped" or age > 2 * interval:
            emit(f"ATTENTION: Monitoring resumed after an interruption ({max(0, age):.0f}s since last update).")
    broker = None
    last_alert = {}
    last_completed = None
    try:
        while not stop.is_set():
            at = clock_now()
            try:
                if broker is None:
                    broker = broker_factory()
                alerts = poll(journal, broker, cfg, clock_now)
            except (trader.Blocked, KeyError, ValueError, TypeError, ArithmeticError, OSError, sqlite3.Error) as exc:
                alerts = {"poll": f"Monitor poll incomplete. Verify positions and pending orders. {exc}"}
                broker = None
            finished = clock_now()
            if last_completed is not None and (finished - last_completed).total_seconds() > 2 * interval:
                alerts["coverage_gap"] = "Monitor heartbeat gap detected. Review missed price and order events."
            last_completed = finished
            for key, message in alerts.items():
                previous_alert = last_alert.get(key)
                if previous_alert is None or previous_alert[0] != message or (
                        at - previous_alert[1]).total_seconds() >= remind:
                    emit(f"{at.isoformat()} ATTENTION: {message}")
                    last_alert[key] = (message, at)
            last_alert = {key: value for key, value in last_alert.items() if key in alerts}
            write_status(path, {"at": finished.isoformat(), "state": "checked" if once else "running",
                                "alerts": alerts})
            if once:
                return alerts
            stop.wait(interval)
    finally:
        if not once:
            write_status(path, {"at": clock_now().isoformat(), "state": "stopped",
                                "alerts": {key: value[0] for key, value in last_alert.items()}})
            emit("ATTENTION: Position monitor stopped. Review open positions and working orders.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    parser.add_argument("--interval", type=int, default=15, help="seconds between polls")
    parser.add_argument("--remind", type=int, default=300, help="seconds between repeated alerts")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.interval < 1 or args.remind < 1:
        parser.error("poll and reminder intervals must be positive")
    cfg = trader.settings(args.config)
    directory = trader.ROOT / "trader"
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    journal = trader.Journal(directory / "paper.sqlite3", cfg)
    try:
        run(journal, trader.Alpaca, cfg, directory / "monitor-status.json", stop,
            args.interval, args.remind, args.once, emit=lambda message: print(message, flush=True))
    finally:
        journal.db.close()


if __name__ == "__main__":
    try:
        main()
    except (trader.Blocked, OSError, ValueError, sqlite3.Error) as exc:
        print(f"position_monitor: {exc}", file=sys.stderr)
        sys.exit(1)
