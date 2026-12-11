"""US equity paper workflow. Use one local journal and a dedicated paper account."""
import argparse
import datetime as dt
from decimal import Decimal, ROUND_DOWN
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
NY = ZoneInfo("America/New_York")
UTC = dt.timezone.utc
PAPER = "https://paper-api.alpaca.markets"
DATA = "https://data.alpaca.markets"
CENT = Decimal("0.01")
SHARE = Decimal("0.000000001")
TERMINAL = {"filled", "canceled", "expired", "rejected", "verified_absent", "not_sent"}


class Blocked(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Blocked(message)


def dec(value):
    number = Decimal(str(value))
    require(number.is_finite(), "Expected a finite number.")
    return number


def now():
    return dt.datetime.now(UTC)


def stamp(value):
    require(isinstance(value, str), "Timestamp is missing.")
    result = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(result.utcoffset() is not None, "Timestamp has no timezone.")
    return result


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def encode(value):
    return json.dumps(value, default=str, allow_nan=False)


def settings(path=None):
    cfg = read(ROOT / "paper_config.example.json")
    overrides = read(path) if path else {}
    require(overrides.keys() <= cfg.keys(), "Unknown paper configuration setting.")
    cfg.update(overrides)
    require(cfg["paper"] is True, "Only paper trading is supported.")
    require(cfg["budget_mode"] in ("fixed_virtual", "paper_balance"), "Invalid budget_mode.")
    for key, ceiling in (("max_position_pct", "5"), ("max_trade_risk_pct", "0.5"),
                         ("max_daily_loss_pct", "2")):
        cfg[key] = dec(cfg[key])
        require(0 < cfg[key] <= Decimal(ceiling), f"Invalid {key}. Expected a percentage up to {ceiling}.")
    for key in ("max_trades", "quote_max_age_seconds", "approval_seconds"):
        require(type(cfg[key]) is int and cfg[key] > 0, f"Invalid {key}.")
    for key in ("starting_cash", "max_position", "max_trade_risk", "max_daily_loss",
                "estimated_fee_per_order", "estimated_round_trip_slippage_bps"):
        cfg[key] = dec(cfg[key])
        require(cfg[key] >= 0, f"Invalid {key}.")
    return cfg


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Alpaca:
    def __init__(self):
        self.headers = {
            "APCA-API-KEY-ID": os.environ.get("ALPACA_PAPER_KEY_ID", ""),
            "APCA-API-SECRET-KEY": os.environ.get("ALPACA_PAPER_SECRET_KEY", ""),
            "Content-Type": "application/json",
        }
        require(all(self.headers.values()), "Set the two Alpaca paper credential variables locally.")

    def request(self, path, order=None, market_data=False, method=None):
        url = (DATA if market_data else PAPER) + "/v2/" + path
        request = Request(url, data=encode(order).encode() if order else None, headers=self.headers, method=method)
        try:
            with build_opener(NoRedirect()).open(request, timeout=15) as response:
                return None if response.status == 204 else json.load(response)
        except HTTPError as exc:
            if exc.code == 404 and path.startswith("orders:by_client_order_id?"):
                return None
            raise Blocked(f"Alpaca returned HTTP {exc.code}.") from None
        except (URLError, TimeoutError):
            raise Blocked("Alpaca connection failed.") from None

    def cancel(self, broker_id):
        self.request("orders/" + quote(broker_id, safe=""), method="DELETE")

    def latest(self, symbol):
        query = urlencode({"symbols": symbol, "feed": "iex"})
        return self.request("stocks/quotes/latest?" + query, market_data=True)["quotes"][symbol]

    def lookup(self, client_id):
        return self.request("orders:by_client_order_id?" + urlencode({"client_order_id": client_id}))


def fresh_quote(raw, cfg, at):
    age = (at - stamp(raw["t"])).total_seconds()
    require(0 <= age <= cfg["quote_max_age_seconds"],
            f"Alpaca IEX quote is stale or future-dated ({age:.1f} seconds old).")
    bid, ask = dec(raw["bp"]), dec(raw["ap"])
    require(0 < bid <= ask, "IEX quote has invalid bid/ask.")
    return {"source": "Alpaca IEX", "timestamp": raw["t"], "age_seconds": round(age, 3),
            "bid": str(bid), "ask": str(ask)}


def size_position(entry, stop, cash, daily_available, cfg, fractionable):
    fee = cfg["estimated_fee_per_order"]
    slip = entry * cfg["estimated_round_trip_slippage_bps"] / 10000
    unit = SHARE if fractionable else Decimal(1)
    require(0 < stop < entry, "Entry must exceed a positive stop.")
    per_share = entry - stop + slip
    quantity = min(cfg["max_position"] / entry, (cash - 2 * fee) / entry,
                   (min(cfg["max_trade_risk"], daily_available) - 2 * fee) / per_share)
    quantity = quantity.quantize(unit, rounding=ROUND_DOWN)
    require(quantity > 0 and quantity * entry >= 1,
            "Budget/risk cannot fund an eligible order at the USD 1 floor.")
    return quantity, quantity * per_share + 2 * fee


def load_time_machine():
    path = ROOT / "trader-timemachine/timemachine.py"
    spec = importlib.util.spec_from_file_location("original_timemachine", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def replay(raw, cfg, offline=None, at=None, until=None):
    at = at or now()
    tm = load_time_machine()
    try:
        plan = tm.normalize_plan(raw)
        text = tm.read_offline(os.fspath(offline), plan["symbol"]) if offline else tm.fetch_chart(plan["symbol"])
        utc_naive = at.astimezone(UTC).replace(tzinfo=None)
        doc = tm.time_machine(text, plan, utc_naive, until=until or plan["flat_by"],
                              source="offline" if offline else "Yahoo historical bars", next_open=True)
    except tm.TMError as exc:
        raise Blocked(str(exc)) from None
    for name in ("sample_paths", "bands", "hist"):
        del doc["mc"][name]
    last_start = dt.datetime.strptime(doc["data"]["last_bar"], "%Y-%m-%d %H:%M ET")
    bar_close = last_start.replace(tzinfo=NY) + dt.timedelta(minutes=5)
    age = (at - bar_close).total_seconds()
    doc["data"]["last_bar_close_age_seconds"] = age
    doc["data"]["freshness"] = ("historical fixture" if offline else
                                "stale for intraday use" if age > 600 else "recent completed bar")
    entry = dec(plan["entry"])
    slip = entry * cfg["estimated_round_trip_slippage_bps"] / 10000
    doc["costs"] = {"round_trip_slippage_per_share": str(slip),
                    "round_trip_fees": str(2 * cfg["estimated_fee_per_order"]),
                    "net_per_share_before_fixed_fees": str(dec(doc["mc"]["expected_gross_per_share"]) - slip)}
    doc["warnings"] += [
        "Yahoo historical bars can lag or be revised. The pool excludes the plan date and incomplete sessions.",
        "OHLC cannot establish intrabar ordering. Stop takes precedence and simulation fills at modeled levels.",
        "Resampled bars break serial dependence. Historical replay uses next-bar opens and the supplied rule.",
        "Costs are estimates. Gaps, slippage, and unfilled limits can produce larger losses.",
        "Historical replays apply the supplied rule retrospectively; full-session selection and revised vendor snapshots can bias results.",
        "The entry model does not reproduce paper limit orders, queue position, or actual fill rates.",
    ]
    return doc


def digest(data):
    return hashlib.sha256(data).hexdigest()


def ticket_digest(ticket):
    return digest(json.dumps(ticket, sort_keys=True, allow_nan=False).encode())


def artifact(path):
    data = Path(path).read_bytes()
    return json.loads(data), digest(data)


def evidence_paths(args):
    return {name: str(Path(getattr(args, name)).resolve())
            for name in ("scanner", "news", "entry", "plan", "time_machine")}


def clock_time(value):
    for fmt in ("%H:%M", "%I:%M %p"):
        try:
            return dt.datetime.strptime(value, fmt).time()
        except ValueError:
            continue
    raise Blocked("Invalid signal time in workflow artifacts.")


def workflow_evidence(paths, cfg, at, expected=None):
    names = ("scanner", "news", "entry", "plan", "time_machine")
    loaded = {}
    for name in names:
        try:
            loaded[name] = artifact(paths[name])
        except (OSError, ValueError) as exc:
            raise Blocked(f"Missing or invalid {name} artifact. Regenerate the workflow.") from exc
    hashes = {name: loaded[name][1] for name in names}
    require(expected is None or hashes == expected, "Workflow artifacts changed. Prepare a new ticket.")
    scan, news, entry, plan, report = (loaded[name][0] for name in names)
    for name, doc in zip(("scanner", "news", "entry", "exit", "timemachine"),
                         (scan, news, entry, plan, report)):
        require(doc.get("created_by") == "trader-" + name, f"Invalid {name} artifact.")

    day = at.astimezone(NY).date()
    symbol = plan["symbol"]
    require(re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", symbol), "Invalid workflow symbol.")
    require(scan["mode"] == entry["setup"] == plan["setup"] == "orb"
            and scan["interval"] == entry["interval"] == plan["interval"] == "5m"
            and scan["source"] == entry["source"] == "yahoo" and not scan.get("offline")
            and news.get("offline") is False and report["source"] == "Yahoo historical bars"
            and not any(doc.get("pinned") for doc in (scan, news, entry, plan)),
            "Paper entry requires current online ORB evidence. Historical artifacts are for research.")
    marks = [stamp(scan["created_at"]), stamp(news["checked"]), stamp(entry["checked_at"]),
             stamp(plan["created_at"]), stamp(report["created_at"])]
    require(marks == sorted(marks) and all(t.astimezone(NY).date() == day and
            0 <= (at - t).total_seconds() <= 1800 for t in marks),
            "Workflow artifacts must be current, ordered and from the same New York session.")
    require((at - marks[-1]).total_seconds() <= 600, "Time Machine report is stale.")
    require(symbol in news["symbols"] and isinstance(news["notes"], list)
            and not any(note.startswith(f"headlines for {symbol}:") for note in news["notes"]),
            "News evidence is missing a successful headline check for the symbol.")
    require(all(stamp(item["time"]) <= marks[1] for item in news["items"] + news["moves"]),
            "News artifact contains future or unverified observations.")

    as_of = dt.datetime.strptime(scan["as_of"], "%Y-%m-%d %H:%M ET").replace(tzinfo=NY)
    signal = dt.datetime.combine(day, clock_time(entry["time"]), NY)
    hit = next((hit for hit in scan["hits"] if hit["symbol"] == symbol and "orb" in hit["setups"]), None)
    require(hit is not None and signal <= as_of <= marks[0] and
            0 <= (at - signal).total_seconds() <= 1800,
            "Scanner does not confirm a recent signal for the plan.")
    opening = entry["opening_range"]
    require(entry["symbol"] == symbol and entry["date"] == plan["date"] == day.isoformat()
            and entry["status"] == "triggered" and entry["side"] == plan["side"] == "buy"
            and entry["bar_index"] == plan["entry_bar"] == hit["bar_index"]
            and clock_time(hit["at"]) == clock_time(plan["entry_time"]) == signal.time()
            and dec(hit["price"]) == dec(entry["price"]) == dec(plan["entry"])
            and opening == plan["opening_range"] and opening["minutes"] == scan["or_minutes"]
            and dec(opening["high"]) == dec(hit["or_high"]) and dec(opening["low"]) == dec(hit["or_low"])
            and plan.get("entry_sha256") == hashes["entry"], "Scanner, entry and exit plan disagree.")

    rp, mc = report["plan"], report["mc"]
    for key in ("symbol", "date", "setup", "side", "interval", "entry_bar", "entry", "stop",
                "target", "flat_by", "opening_range"):
        require(rp[key] == plan[key], f"Time Machine report and exit plan disagree on {key}.")
    require(report.get("plan_sha256") == hashes["plan"] and rp["stop_rule"] == plan["stop_rule"]
            and clock_time(rp["entry_time"]) == signal.time()
            and mc["until"] == plan["flat_by"] and mc["replays"] == 10000
            and mc["pool_sessions"] >= 20 and mc["pool_from"] <= mc["pool_to"] < plan["date"]
            and plan.get("target_rule") == "r"
            and plan["stop_rule"] in {"or_mid", "or_low", "pct"}
            and report["history"].get("entry_fill_model") == "next_bar_open"
            and report["history"]["sessions"] == mc["pool_sessions"]
            and report["history"]["triggered"] == len(report["history"]["trades"]),
            "Time Machine report is incomplete or inconsistent with the exact plan.")
    probabilities = [dec(mc[key]) for key in ("p_target", "p_stop", "p_neither")]
    require(all(0 <= p <= 1 for p in probabilities) and abs(sum(probabilities) - 1) <= dec("0.0002")
            and dec(report["costs"]["round_trip_fees"]) == 2 * cfg["estimated_fee_per_order"]
            and dec(report["costs"]["round_trip_slippage_per_share"]) ==
            dec(plan["entry"]) * cfg["estimated_round_trip_slippage_bps"] / 10000
            and dec(report["costs"]["net_per_share_before_fixed_fees"]) ==
            dec(mc["expected_gross_per_share"]) - dec(report["costs"]["round_trip_slippage_per_share"]),
            "Time Machine probabilities or cost assumptions are inconsistent.")
    data = report["data"]
    last = dt.datetime.strptime(data["last_bar"], "%Y-%m-%d %H:%M ET").replace(tzinfo=NY)
    completed = last + dt.timedelta(minutes=5)
    require(data["confirmed_orb_close"] and data["entry_in_bar_range"] and data["symbol"] in
            {symbol, symbol.replace(".", "-")} and signal <= completed <= marks[-1]
            and 0 <= (at - completed).total_seconds() <= 600,
            "Time Machine data is stale or does not confirm the breakout.")
    return report, hashes


class Journal:
    def __init__(self, path, cfg):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY, day TEXT NOT NULL, idea TEXT NOT NULL, side TEXT NOT NULL,
                ticket TEXT NOT NULL, status TEXT NOT NULL, execution TEXT,
                approved_at TEXT
            );
            CREATE TABLE IF NOT EXISTS replay_evidence (sha256 TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS order_events (
                order_id TEXT NOT NULL, at TEXT NOT NULL, event TEXT NOT NULL, details TEXT NOT NULL
            );
        """)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO settings VALUES ('cash', ?)",
                            (str(cfg["starting_cash"]),))
        self.starting_cash = dec(self.db.execute(
            "SELECT value FROM settings WHERE key = 'cash'").fetchone()[0])
        require(self.starting_cash == cfg["starting_cash"], "Starting cash differs from this journal.")

    def halted(self):
        return self.db.execute("SELECT 1 FROM settings WHERE key = 'emergency_halt'").fetchone() is not None

    def halt(self):
        self.db.execute("INSERT OR IGNORE INTO settings VALUES ('emergency_halt', ?)",
                        (now().isoformat(),))

    def orders(self):
        return [dict(row, ticket=json.loads(row["ticket"]),
                     execution=json.loads(row["execution"] or "{}"))
                for row in self.db.execute("SELECT * FROM orders ORDER BY rowid")]

    def account(self, identifier):
        self.db.execute("INSERT OR IGNORE INTO settings VALUES ('account', ?)", (identifier,))
        stored = self.db.execute("SELECT value FROM settings WHERE key = 'account'").fetchone()[0]
        require(identifier == stored, "This journal belongs to a different paper account.")

    def add(self, ticket):
        self.db.execute("INSERT INTO orders (id, day, idea, side, ticket, status) VALUES (?, ?, ?, ?, ?, 'draft')",
                        (ticket["id"], ticket["day"], ticket["idea"], ticket["order"]["side"], encode(ticket)))

    def find(self, identifier):
        return next((row for row in self.orders() if row["id"] == identifier), None)

    def update(self, row, status, execution=None, approved_at=None):
        self.db.execute("""
            UPDATE orders SET status = ?, execution = COALESCE(?, execution),
                approved_at = COALESCE(?, approved_at) WHERE id = ?
        """, (status, encode(execution) if execution is not None else None, approved_at, row["id"]))


    def register_report(self, sha256):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO replay_evidence VALUES (?)", (sha256,))

    def verify_report(self, sha256):
        require(self.db.execute("SELECT 1 FROM replay_evidence WHERE sha256 = ?", (sha256,)).fetchone(),
                "The Time Machine report was changed or was not generated by replay --write for this journal.")

    def event(self, identifier, event, details):
        self.db.execute("INSERT INTO order_events VALUES (?, ?, ?, ?)",
                        (identifier, now().isoformat(), event, encode(details)))

    def events(self, identifier):
        return [dict(row, details=json.loads(row["details"])) for row in self.db.execute(
            "SELECT at, event, details FROM order_events WHERE order_id = ? ORDER BY rowid", (identifier,))]


def trading_context(broker):
    account = broker.request("account")
    require(account["status"] == "ACTIVE" and account["currency"] == "USD"
            and account["trading_blocked"] is False and account.get("account_blocked") is False,
            "Paper account is unavailable for trading.")
    clock = broker.request("clock")
    require(clock["is_open"] is True and stamp(clock["next_close"]) > now(),
            "Regular paper market session is closed.")
    return account, stamp(clock["next_close"])


def asset_for(broker, symbol):
    asset = broker.request("assets/" + quote(symbol, safe=""))
    require(asset["symbol"] == symbol and asset["class"] == "us_equity"
            and asset["status"] == "active" and asset["tradable"] is True
            and asset["exchange"] not in {"OTC", "CRYPTO"},
            "Asset must be an active, tradable, exchange-listed US equity.")
    return asset


def ledger(journal, day, mark=None):
    cash = journal.starting_cash
    planned = Decimal(0)
    trades_today = 0
    daily_realized = Decimal(0)
    daily_losses = Decimal(0)
    trades = {}
    pending = []
    for row in journal.orders():
        if row["status"] == "draft":
            continue
        ticket, fill = row["ticket"], row["execution"]
        if row["status"] not in TERMINAL and not ticket.get("protective_leg"):
            pending.append(row["id"])
        quantity = dec(fill.get("filled_qty", 0))
        if row["side"] == "buy" and row["day"] == day:
            if quantity or row["status"] not in TERMINAL:
                planned += dec(ticket["planned_risk"])
                trades_today += 1
        if not quantity:
            continue
        price, fee = dec(fill["filled_avg_price"]), dec(ticket["fee_per_order"])
        if row["side"] == "buy":
            cash -= quantity * price + fee
            trades[row["id"]] = {
                "entry_id": row["id"], "symbol": ticket["order"]["symbol"], "quantity": quantity,
                "open_quantity": quantity, "entry_price": price, "entry_time": fill["fill_time"],
                "entry_reason": ticket["reason"], "entry_fee": fee, "fees": fee,
                "stop": ticket["report"]["plan"]["stop"], "target": ticket["report"]["plan"]["target"],
                "time_machine": ticket["report"], "exits": [], "realized_pnl": Decimal(0),
                "slippage_cost": quantity * (price - dec(ticket["reference_price"])),
            }
        else:
            trade = trades[ticket["entry_id"]]
            cash += quantity * price - fee
            pnl = quantity * (price - trade["entry_price"]) - fee - trade["entry_fee"] * quantity / trade["quantity"]
            trade["realized_pnl"] += pnl
            trade["open_quantity"] -= quantity
            trade["fees"] += fee
            slippage = quantity * (dec(ticket["reference_price"]) - price)
            trade["slippage_cost"] += slippage
            trade["exits"].append({"price": price, "time": fill["fill_time"], "quantity": quantity,
                                   "reason": ticket["reason"], "fee": fee, "slippage_cost": slippage, "pnl": pnl})
            if stamp(fill["fill_time"]).astimezone(NY).date().isoformat() == day:
                daily_realized += pnl
                daily_losses += max(Decimal(0), -pnl)
    remaining = []
    for trade in trades.values():
        q = trade["open_quantity"]
        trade["unrealized_pnl"] = Decimal(0) if q == 0 else None
        if q:
            remaining.append(trade)
            if mark and mark["symbol"] == trade["symbol"]:
                trade["mark"] = mark
                trade["unrealized_pnl"] = (q * (dec(mark["bid"]) - trade["entry_price"])
                                           - trade["entry_fee"] * q / trade["quantity"])
    return {"cash": cash, "planned_risk_today": planned, "trades_today": trades_today,
            "realized_today": daily_realized, "losses_today": daily_losses,
            "positions": remaining, "trades": list(trades.values()), "unreconciled": pending}


def buy_size(journal, plan, asset, cfg, day, idea, account=None, protected=False):
    state = ledger(journal, day)
    require(not state["unreconciled"] and not state["positions"],
            "Reconcile pending orders and close the current position first.")
    require(not any(row["idea"] == idea and row["status"] not in {"draft", "rejected", "verified_absent", "not_sent"}
                    for row in journal.orders()), "This entry setup has already been submitted.")
    require(state["trades_today"] < cfg["max_trades"], "Daily trade limit reached.")
    cash = state["cash"]
    if cfg["budget_mode"] == "paper_balance":
        require(account is not None and account.get("cash") is not None and account.get("equity") is not None,
                "Alpaca paper cash and equity are required for paper-balance sizing.")
        cash = dec(account["cash"])
        equity = dec(account["equity"])
        require(cash > 0 and equity > 0, "Alpaca paper cash and equity must be positive for entries.")
        cfg = dict(cfg, max_position=equity * cfg["max_position_pct"] / 100,
                   max_trade_risk=equity * cfg["max_trade_risk_pct"] / 100,
                   max_daily_loss=equity * cfg["max_daily_loss_pct"] / 100)
    available = cfg["max_daily_loss"] - max(state["planned_risk_today"], state["losses_today"])
    if protected:
        cfg = dict(cfg, max_position=min(cfg["max_position"], dec(plan["entry"])))
    return size_position(dec(plan["entry"]), dec(plan["stop"]), cash, available,
                         cfg, not protected and asset["fractionable"] is True)


def entry_window(plan, at, closing):
    local = at.astimezone(NY)
    day = local.date().isoformat()
    end = dt.time.fromisoformat(plan["flat_by"])
    require(plan["date"] == day and dt.time(9, 45) <= local.time() < min(end, dt.time(15, 30))
            and (closing - at).total_seconds() >= 300,
            "Entry window is closed or the plan belongs to another session.")
    return day


def entry_quote(plan, snapshot):
    require(dec(plan["stop"]) < dec(snapshot["bid"]) and dec(snapshot["ask"]) <= dec(plan["entry"]),
            "IEX quote is below the stop or above the planned entry limit.")


def make_ticket(side, symbol, quantity, limit, day, idea, report, reason, snapshot, cfg,
                entry_id=None, risk=None):
    identifier = "dt-" + secrets.token_hex(16)
    limit_step = CENT if limit >= 1 else Decimal("0.0001")
    require(limit > 0 and limit == limit.quantize(limit_step), "Order limit has invalid price precision.")
    return {"id": identifier, "day": day, "idea": idea, "report": report, "reason": reason,
            "quote": snapshot, "reference_price": snapshot["ask" if side == "buy" else "bid"],
            "fee_per_order": str(cfg["estimated_fee_per_order"]), "planned_risk": str(risk),
            "entry_id": entry_id, "expires_at": (now() + dt.timedelta(seconds=cfg["approval_seconds"])).isoformat(),
            "order": {"symbol": symbol, "qty": str(quantity), "limit_price": str(limit),
                      "side": side, "time_in_force": "day", "type": "limit", "extended_hours": False,
                      "client_order_id": identifier}}


def protection(plan):
    stop = dec(plan["stop"])
    entry = dec(plan["entry"])
    step = CENT if stop >= 1 else Decimal("0.0001")
    require(stop > 0 and stop == stop.quantize(step) and entry - stop >= CENT,
            "Stop price does not meet Alpaca precision and minimum trigger distance.")
    return {"order_class": "oto", "time_in_force": "gtc", "stop_loss": {"stop_price": str(stop)}}


def stage_entry(journal, broker, cfg, paths, reason):
    require(bool(reason.strip()), "An entry rationale is required.")
    require(not journal.halted(), "Emergency kill switch is active.")
    report, hashes = workflow_evidence(paths, cfg, now())
    journal.verify_report(hashes["time_machine"])
    plan = report["plan"]
    account, closing = trading_context(broker)
    asset = asset_for(broker, plan["symbol"])
    latest = broker.latest(plan["symbol"])
    at = now()
    day = entry_window(plan, at, closing)
    snapshot = fresh_quote(latest, cfg, at)
    entry_quote(plan, snapshot)
    idea = f"{plan['symbol']}:{day}:entry"
    with journal.db:
        journal.db.execute("BEGIN IMMEDIATE")
        journal.account(account["id"])
        workflow_evidence(paths, cfg, now(), hashes)
        require(not journal.halted(), "Emergency kill switch is active.")
        require(broker.request("positions") == [] and broker.request("orders?status=open&limit=1") == [],
                "Paper account has positions or open orders.")
        quantity, risk = buy_size(journal, plan, asset, cfg, day, idea, account, protected=True)
        require(quantity * dec(snapshot["bid"]) >= 1, "Entry is below the USD 1 floor at the IEX bid.")
        costs = report["costs"]
        costs["quantity"] = str(quantity)
        costs["expected_net_pnl"] = str(quantity * dec(costs["net_per_share_before_fixed_fees"])
                                        - dec(costs["round_trip_fees"]))
        ticket = make_ticket("buy", plan["symbol"], quantity, dec(plan["entry"]), day, idea,
                             report, reason, snapshot, cfg, risk=risk)
        ticket["order"].update(protection(plan))
        ticket["protective_exit_authorization"] = (
            "Authorize the attached broker-held GTC stop-market sell for the entry share. "
            "Activation follows full fill. The execution price can differ from the trigger.")
        ticket["budget_mode"] = cfg["budget_mode"]
        ticket["evidence"] = {"paths": paths, "sha256": hashes}
        journal.add(ticket)
    return ticket


def validate_close(positions, symbol, quantity, asset, reserved=False):
    require(quantity > 0 and quantity == quantity.quantize(SHARE),
            "Closing quantity must be positive and have at most nine decimal places.")
    require(asset["fractionable"] is True or quantity == quantity.to_integral_value(),
            "The asset no longer supports fractional orders. Review liquidation in the paper dashboard.")
    require(len(positions) == 1 and positions[0]["symbol"] == symbol
            and positions[0]["side"] == "long" and dec(positions[0]["qty"]) == quantity
            and (reserved or dec(positions[0].get("qty_available", positions[0]["qty"])) == quantity),
            "Broker and journal inventory differ. Only a verified full long close is supported.")


def stage_exit(journal, broker, cfg, reason, emergency=False):
    require(bool(reason.strip()), "An exit rationale is required.")
    account, _ = trading_context(broker)
    day = now().astimezone(NY).date().isoformat()
    with journal.db:
        journal.db.execute("BEGIN IMMEDIATE")
        journal.account(account["id"])
        state = ledger(journal, day)
        require(not state["unreconciled"] and len(state["positions"]) == 1,
                "An exit requires one reconciled open position.")
        trade = state["positions"][0]
        symbol = trade["symbol"]
        asset = asset_for(broker, symbol)
        stop = allowed_exit_stop(journal, broker, trade["entry_id"])
        require(not emergency or journal.halted(), "Activate the emergency kill switch first.")
        validate_close(broker.request("positions"), symbol, trade["open_quantity"], asset, reserved=bool(stop))
        latest = broker.latest(symbol)
        snapshot = fresh_quote(latest, cfg, now())
        bid = dec(snapshot["bid"])
        limit = bid.quantize(CENT if bid >= 1 else Decimal("0.0001"), rounding=ROUND_DOWN)
        ticket = make_ticket("sell", symbol, trade["open_quantity"], limit, day, trade["entry_id"],
                             trade["time_machine"], reason, snapshot, cfg, entry_id=trade["entry_id"])
        if stop or emergency:
            ticket["order"].pop("limit_price")
            ticket["order"]["type"] = "market"
            ticket["emergency"] = emergency
            ticket["stop_to_cancel"] = stop
            ticket["handoff"] = (
                "Authorize cancellation of the identified protective stop and submission of this exact "
                "market sell only after cancellation and inventory verification. A protection gap can occur.")
        if not (stop or emergency) and trade["open_quantity"] * limit < 1:
            ticket["liquidation_notice"] = (
                "Sub-dollar full long close. Confirm broker eligibility if rejected. "
                "This is a quantity-based DAY limit sell for the entire reconciled position.")
        journal.add(ticket)
    return ticket


def record_execution(journal, row, result):
    ticket = row["ticket"]
    order = ticket["order"]
    require(result.get("id") and all(result.get(k) == order[k] for k in
                                    ("client_order_id", "symbol", "side", "type", "time_in_force"))
            and dec(result["qty"]) == dec(order["qty"])
            and (order["type"] != "limit" or dec(result["limit_price"]) == dec(order["limit_price"]))
            and (order["type"] != "stop" or dec(result["stop_price"]) == dec(order["stop_price"]))
            and (not order.get("order_class") or result.get("order_class") == order["order_class"]),
            "Alpaca response does not match the approved order. Reconcile before proceeding.")
    if row["execution"]:
        require(result["id"] == row["execution"]["broker_order_id"], "Broker order ID changed.")
    quantity = dec(result["filled_qty"])
    status = result["status"]
    require(dec(row["execution"].get("filled_qty", 0)) <= quantity <= dec(order["qty"])
            and (status != "filled" or quantity == dec(order["qty"])),
            "Unexpected cumulative fill quantity.")
    execution = {"broker_order_id": result["id"], "filled_qty": str(quantity), "status": status}
    if quantity:
        price = dec(result["filled_avg_price"])
        limit = dec(order["limit_price"]) if order["type"] == "limit" else None
        require(price > 0 and (limit is None or (price <= limit if order["side"] == "buy" else price >= limit)),
                "Fill price violated the approved limit.")
        previous = row["execution"]
        fill_time = result.get("filled_at")
        if not fill_time:
            fill_time = (previous.get("fill_time") if quantity == dec(previous.get("filled_qty", 0))
                         else result.get("updated_at"))
        execution.update(filled_avg_price=str(price), fill_time=stamp(fill_time).isoformat(),
                         timestamp_kind="filled_at" if result.get("filled_at") else "estimated")
    journal.update(row, status, execution)
    if ticket.get("stop_to_cancel") and status in TERMINAL - {"filled"}:
        journal.halt()
    return execution


def open_orders(broker):
    orders = broker.request("orders?status=open&limit=500")
    require(isinstance(orders, list) and len(orders) < 500,
            "Cannot verify the complete set of open paper orders.")
    require(all(isinstance(o, dict) and o.get("id") and o.get("side") in {"buy", "sell"}
                for o in orders) and len({o["id"] for o in orders}) == len(orders),
            "Paper broker returned invalid or duplicate open orders.")
    return orders


def check_protection(journal, broker, row):
    ticket, fill = row["ticket"], row["execution"]
    outcome = dict(fill)
    if not dec(fill["filled_qty"]):
        return outcome
    try:
        parent = broker.request("orders/" + quote(fill["broker_order_id"], safe="") + "?nested=true")
        require(parent["id"] == fill["broker_order_id"] and parent["client_order_id"] == row["id"],
                "Nested entry identity changed.")
        legs = parent.get("legs") or []
        child_id = row["id"] + "-stop"
        child = journal.find(child_id)
        if len(legs) == 1:
            leg = legs[0]
            require(dec(leg["qty"]) == dec(fill["filled_qty"])
                    and leg["client_order_id"] and leg["client_order_id"] != row["id"]
                    and leg.get("group_role", "stop_loss") == "stop_loss"
                    and leg.get("group_id") == parent.get("group_id"),
                    "Protective quantity or identity differs from the entry fill.")
            if child is None:
                stop = ticket["order"]["stop_loss"]["stop_price"]
                exit_ticket = dict(ticket, id=child_id, entry_id=row["id"], protective_leg=True,
                                   reason="Broker-held protective stop", reference_price=stop)
                exit_ticket["order"] = {
                    "symbol": ticket["order"]["symbol"], "qty": fill["filled_qty"], "type": "stop",
                    "stop_price": stop, "side": "sell", "time_in_force": "gtc",
                    "client_order_id": leg["client_order_id"],
                }
                # Validate before inserting, so malformed broker data cannot reserve a child identity.
                journal.db.execute("SAVEPOINT protective_leg")
                try:
                    journal.add(exit_ticket)
                    child = journal.find(child_id)
                    execution = record_execution(journal, child, leg)
                except Exception:
                    journal.db.execute("ROLLBACK TO protective_leg")
                    raise
                finally:
                    journal.db.execute("RELEASE protective_leg")
            else:
                execution = record_execution(journal, child, leg)
        else:
            require(not legs and child is None, "Protective order is missing or duplicated.")
            execution = None

        state = ledger(journal, now().astimezone(NY).date().isoformat())
        expected = {p["symbol"]: p["open_quantity"] for p in state["positions"]}
        positions = broker.request("positions")
        actual = {p["symbol"]: dec(p["qty"]) for p in positions}
        require(len(actual) == len(positions) and all(p["side"] == "long" for p in positions)
                and actual == expected, "Paper inventory disagrees with the journal.")
        quantity = next((p["open_quantity"] for p in state["positions"] if p["entry_id"] == row["id"]), 0)
        if execution and execution["status"] in {"new", "partially_filled"}:
            require(fill["status"] in TERMINAL, "Entry can still fill beyond the active stop quantity.")
            remaining = dec(fill["filled_qty"]) - dec(execution["filled_qty"])
            require(quantity == remaining and quantity > 0, "Active stop and inventory quantities differ.")
            require(any(o["id"] == execution["broker_order_id"] and o["side"] == "sell"
                        for o in open_orders(broker)), "Protective stop is absent from open paper orders.")
            outcome["protection"] = "active"
        else:
            require(quantity == 0, "Open inventory has no verified active stop.")
            outcome["protection"] = "flat"
    except (Blocked, ValueError, KeyError, TypeError, ArithmeticError, OSError) as exc:
        journal.halt()
        outcome["protection"] = "unverified"
        outcome["protection_issue"] = str(exc) if isinstance(exc, Blocked) else type(exc).__name__
    return outcome


def reconcile_protected(journal, broker, row, result=None):
    if row["status"] in {"not_sent", "verified_absent"}:
        return row["execution"]
    result = broker.lookup(row["id"]) if result is None else result
    require(result is not None, "Broker has no matching entry. Submission remains unresolved.")
    record_execution(journal, row, result)
    return check_protection(journal, broker, journal.find(row["id"]))


def allowed_exit_stop(journal, broker, entry_id):
    orders = open_orders(broker)
    if not orders:
        return None
    child = journal.find(entry_id + "-stop")
    require(child and len(orders) == 1, "Reconcile the protective stop and resolve other open orders first.")
    live = orders[0]
    require(child["execution"].get("broker_order_id") == live["id"]
            and live.get("side") == "sell" and live.get("status") == "new"
            and live.get("symbol") == child["ticket"]["order"]["symbol"]
            and live.get("type") == "stop"
            and dec(live["filled_qty"]) == 0
            and dec(live["qty"]) == dec(child["ticket"]["order"]["qty"])
            and dec(live["stop_price"]) == dec(child["ticket"]["order"]["stop_price"]),
            "The live stop is triggered, changing, or inconsistent. Reconcile before closing.")
    return live["id"]


def exit_handoff(journal, broker, ticket, asset, closing):
    """Run under the submission lock after the sell reservation is committed."""
    order = ticket["order"]
    stop = allowed_exit_stop(journal, broker, ticket["entry_id"])
    require(stop == ticket.get("stop_to_cancel"), "Protective order changed before liquidation.")
    quantity = dec(order["qty"])
    validate_close(broker.request("positions"), order["symbol"], quantity, asset, reserved=bool(stop))
    if stop:
        broker.cancel(stop)
        child = journal.find(ticket["entry_id"] + "-stop")
        for attempt in range(5):
            require(now() < min(closing, stamp(ticket["expires_at"])), "Exit approval expired during handoff.")
            result = broker.lookup(child["ticket"]["order"]["client_order_id"])
            require(result and result.get("id") == stop, "Protective stop cancellation is unverified.")
            execution = record_execution(journal, journal.find(child["id"]), result)
            if execution["status"] in TERMINAL or dec(execution["filled_qty"]) > 0:
                break
            if attempt < 4:
                time.sleep(0.25)
        require(execution["status"] == "canceled" and dec(execution["filled_qty"]) == 0,
                "Protective stop filled or cancellation is still pending.")
    require(not open_orders(broker), "Open paper orders prevent liquidation.")
    validate_close(broker.request("positions"), order["symbol"], quantity, asset)
    require(now() < min(closing, stamp(ticket["expires_at"])), "Exit approval expired during handoff.")


def emergency_snapshot(journal, broker, cancel=False):
    issues = []
    with journal.db:
        journal.db.execute("BEGIN IMMEDIATE")
        journal.account(broker.request("account")["id"])
        if cancel:
            require(journal.halted(), "Persist the kill switch before canceling entries.")
            for order in open_orders(broker):
                if order["side"] == "buy":
                    try:
                        broker.cancel(order["id"])
                    except (Blocked, OSError) as exc:
                        issues.append(str(exc))
        rows = [r for r in journal.orders() if r["status"] not in {"draft", "not_sent", "verified_absent"}
                and not r["ticket"].get("protective_leg")]
        # Book manual sells first so position comparison reflects previously executed liquidations.
        for row in sorted(rows, key=lambda r: r["side"] == "buy"):
            try:
                if row["ticket"]["order"].get("order_class") == "oto":
                    if row["status"] in TERMINAL and not dec(row["execution"].get("filled_qty", 0)):
                        continue
                    execution = reconcile_protected(journal, broker, row)
                    if execution.get("protection") == "unverified":
                        issues.append(execution["protection_issue"])
                elif row["status"] not in TERMINAL:
                    result = broker.lookup(row["id"])
                    require(result is not None, "An approved order is unresolved.")
                    record_execution(journal, row, result)
            except (Blocked, ValueError, KeyError, TypeError, ArithmeticError, OSError) as exc:
                issues.append(str(exc) if isinstance(exc, Blocked) else type(exc).__name__)
        positions = broker.request("positions")
        orders = open_orders(broker)
        require(isinstance(positions, list), "Cannot verify paper positions.")
        state = ledger(journal, now().astimezone(NY).date().isoformat())
        expected = {p["symbol"]: p["open_quantity"] for p in state["positions"]}
        if state["unreconciled"]:
            issues.append("Approved orders remain unresolved in the journal.")
        if not positions and not orders and broker.request("positions") != []:
            issues.append("Paper inventory changed during flat verification.")
        actual = {p["symbol"]: dec(p["qty"]) for p in positions}
        if len(positions) != len(actual) or any(p["side"] != "long" for p in positions) or actual != expected:
            issues.append("Paper inventory disagrees with the journal.")
        pending = sum(o["side"] == "buy" for o in orders)
        if pending:
            issues.append("Pending paper entries remain. Run kill again to retry cancellation.")
        return {"halted": journal.halted(), "positions": positions, "open_orders": orders,
                "pending_entries": pending, "issues": issues,
                "verified_flat": not positions and not orders and not issues}


def submit(journal, broker, cfg, identifier, approval, presented=None):
    require(approval == "APPROVE " + identifier, "Exact order approval required.")
    with journal.db:
        journal.db.execute("BEGIN IMMEDIATE")
        row = journal.find(identifier)
        require(row and row["status"] == "draft", "Order is unknown or has already been submitted.")
        ticket = row["ticket"]
        require(presented == ticket_digest(ticket), "The complete ticket must be presented before approval.")
        order = ticket["order"]
        if order["side"] == "buy":
            require(not journal.halted(), "Emergency kill switch is active.")
            expected = protection(ticket["report"]["plan"])
            require(all(order.get(k) == v for k, v in expected.items())
                    and ticket.get("protective_exit_authorization") and dec(order["qty"]) == 1,
                    "Entry lacks the required approved protection. Prepare a new ticket.")
        account, closing = trading_context(broker)
        journal.account(account["id"])
        symbol = order["symbol"]
        asset = asset_for(broker, symbol)
        if order["side"] == "buy":
            require(broker.request("orders?status=open&limit=1") == [], "The paper account has an open broker order.")
        positions = broker.request("positions")
        latest = broker.latest(symbol)
        at = now()
        day = at.astimezone(NY).date().isoformat()
        require(day == ticket["day"] and at < stamp(ticket["expires_at"]), "Approval ticket has expired.")
        snapshot = fresh_quote(latest, cfg, at)
        quantity = dec(order["qty"])
        limit = dec(order["limit_price"]) if order["type"] == "limit" else None
        require(asset["fractionable"] is True or quantity == quantity.to_integral_value(),
                "Asset is no longer eligible for fractional orders.")
        require(dec(ticket["fee_per_order"]) == cfg["estimated_fee_per_order"],
                "Cost configuration changed. Prepare a new ticket.")
        if order["side"] == "buy":
            evidence = ticket.get("evidence")
            require(evidence is not None, "Legacy entry draft has no workflow evidence. Prepare a new ticket.")
            require(ticket.get("budget_mode", "fixed_virtual") == cfg["budget_mode"],
                    "Budget mode changed. Prepare a new ticket.")
            source_report, _ = workflow_evidence(evidence["paths"], cfg, at, evidence["sha256"])
            journal.verify_report(evidence["sha256"]["time_machine"])
            displayed = ticket["report"]
            staged_costs = dict(displayed["costs"])
            staged_qty = dec(staged_costs.pop("quantity"))
            staged_net = dec(staged_costs.pop("expected_net_pnl"))
            original_costs = {key: value for key, value in source_report["costs"].items()
                              if key not in {"quantity", "expected_net_pnl"}}
            require(staged_qty == quantity and staged_costs == original_costs
                    and staged_net == quantity * dec(staged_costs["net_per_share_before_fixed_fees"])
                    - dec(staged_costs["round_trip_fees"])
                    and dict(displayed, costs=original_costs) == dict(source_report, costs=original_costs)
                    and order["symbol"] == source_report["plan"]["symbol"]
                    and limit == dec(source_report["plan"]["entry"]),
                    "Displayed report or order differs from the verified workflow evidence.")
            entry_window(ticket["report"]["plan"], at, closing)
            entry_quote(ticket["report"]["plan"], snapshot)
            sized, risk = buy_size(journal, ticket["report"]["plan"], asset, cfg, day, ticket["idea"], account, protected=True)
            require(quantity * dec(snapshot["bid"]) >= 1, "Entry is below the USD 1 floor at the IEX bid.")
            require(quantity == sized and dec(ticket["planned_risk"]) == risk,
                    "Budget or cost assumptions changed. Prepare a new ticket.")
            require(positions == [] and dec(account["cash"]) >= quantity * limit,
                    "Paper account has an existing position or insufficient cash.")
        else:
            state = ledger(journal, day)
            require(not state["unreconciled"] and len(state["positions"]) == 1
                    and state["positions"][0]["entry_id"] == ticket["entry_id"]
                    and state["positions"][0]["open_quantity"] == quantity,
                    "The journal position changed. Prepare a new exit ticket.")
            stop = allowed_exit_stop(journal, broker, ticket["entry_id"])
            require(stop == ticket.get("stop_to_cancel"), "Protective order changed. Prepare a new exit ticket.")
            require(not ticket.get("emergency") or journal.halted(), "Emergency kill switch is inactive.")
            validate_close(positions, symbol, quantity, asset, reserved=bool(stop))
            require(limit is None or dec(snapshot["bid"]) >= limit, "IEX bid moved below the approved exit limit.")
        require(broker.lookup(identifier) is None, "Alpaca already knows this order ID.")
        approved_at = now()
        require(approved_at < min(closing, stamp(ticket["expires_at"])),
                "Ticket expired during preflight.")
        fresh_quote(latest, cfg, approved_at)
        journal.update(row, "submitting", approved_at=approved_at.isoformat())
        journal.event(identifier, "reserved", {"session_close": closing.isoformat(),
                                               "ticket_sha256": presented})
    # Retain the committed reservation if the process stops or the transport result is ambiguous.
    # Serialize the outbound request with recovery and never repeat it.
    with journal.db:
        journal.db.execute("BEGIN IMMEDIATE")
        row = journal.find(identifier)
        require(row["status"] == "submitting", "Reservation status changed before transmission.")
        try:
            require(now() < min(closing, stamp(ticket["expires_at"])),
                    "Reservation expired before transmission.")
            fresh_quote(latest, cfg, now())
            if order["side"] == "buy":
                require(not journal.halted(), "Emergency kill switch is active.")
                workflow_evidence(evidence["paths"], cfg, now(), evidence["sha256"])
                entry_window(ticket["report"]["plan"], now(), closing)
            else:
                exit_handoff(journal, broker, ticket, asset, closing)
        except (Blocked, ValueError, KeyError, TypeError, ArithmeticError, OSError) as exc:
            if ticket.get("stop_to_cancel"):
                journal.halt()
            outcome = {"status": "not_sent", "filled_qty": "0"}
            journal.update(row, "not_sent", outcome)
            journal.event(identifier, "not_sent", outcome)
            failure = exc
        else:
            try:
                result = broker.request("orders", order=order)
                outcome = record_execution(journal, row, result)
                if order["side"] == "buy" and dec(outcome["filled_qty"]) > 0:
                    outcome = check_protection(journal, broker, journal.find(identifier))
                return outcome
            except (Blocked, ValueError, KeyError, TypeError, ArithmeticError, OSError) as exc:
                if ticket.get("stop_to_cancel"):
                    journal.halt()
                journal.event(identifier, "ambiguous", {"error_type": type(exc).__name__})
                failure = exc
    raise failure


def reconcile_result(journal, identifier, result=None, broker=None):
    with journal.db:
        journal.db.execute("BEGIN IMMEDIATE")
        row = journal.find(identifier)
        require(row and row["status"] != "draft", "Order was never approved and submitted.")
        if broker and row["ticket"]["order"].get("order_class") == "oto":
            journal.account(broker.request("account")["id"])
            return reconcile_protected(journal, broker, row)
        if row["status"] in TERMINAL:
            return row["execution"]
        if broker:
            journal.account(broker.request("account")["id"])
            result = broker.lookup(identifier)
        require(result is not None, "Broker has no matching order yet. Submission remains unresolved.")
        return record_execution(journal, row, result)


def recover(journal, broker, identifier, evidence=None):
    """Read the original order ID, or retire a verified-absent reservation after manual review."""
    with journal.db:
        journal.db.execute("BEGIN IMMEDIATE")
        row = journal.find(identifier)
        require(row and row["status"] != "draft", "Recovery requires a submitted ticket.")
        journal.account(broker.request("account")["id"])
        if row["ticket"]["order"].get("order_class") == "oto":
            result = broker.lookup(identifier)
            if result is not None:
                execution = reconcile_protected(journal, broker, row, result)
                return {"classification": execution["status"], "execution": execution}
        if row["status"] in TERMINAL:
            return {"classification": row["status"], "execution": row["execution"]}
        result = broker.lookup(identifier)
        if result is not None:
            execution = record_execution(journal, row, result)
            return {"classification": execution["status"], "execution": execution}
        if evidence is None:
            return {"classification": "ambiguous", "client_order_id": identifier,
                    "message": "The broker returned no order for this ID. The reservation stays in place."}
        require(row["ticket"]["order"].get("order_class") != "oto",
                "Ambiguous GTC entry cannot be retired by session-based absence checks.")
        require(row["status"] == "submitting" and not row["execution"],
                "A previously acknowledged broker order cannot be declared absent.")
        reserved = next((event for event in journal.events(identifier) if event["event"] == "reserved"), None)
        if reserved:
            after = stamp(reserved["details"]["session_close"]) + dt.timedelta(minutes=15)
        else:
            # Older journals lack the session close. Use a conservative full-day wait.
            after = stamp(row["approved_at"]) + dt.timedelta(hours=24)
        require(now() >= after, "Wait until the original session is closed and its recovery grace has elapsed.")
        require(not broker.request("orders?status=open&limit=1"), "Resolve broker open orders before verifying absence.")
        state = ledger(journal, now().astimezone(NY).date().isoformat())
        expected = {t["symbol"]: t["open_quantity"] for t in state["positions"]}
        positions = broker.request("positions")
        actual = {p["symbol"]: dec(p["qty"]) for p in positions}
        require(all(p["side"] == "long" for p in positions) and len(actual) == len(positions)
                and actual == expected, "Paper inventory disagrees with the journal. Absence is unverified.")
        require(broker.lookup(identifier) is None, "The original order is now visible. Reconcile its fills.")
        outcome = {"status": "verified_absent", "filled_qty": "0",
                   "evidence": evidence, "checked_at": now().isoformat()}
        journal.update(row, "verified_absent", outcome)
        journal.event(identifier, "verified_absent", outcome)
        return {"classification": "verified_absent", "execution": outcome}


def performance(journal, day, mark=None):
    state = ledger(journal, day, mark)
    positions = state["positions"]
    unrealized = (sum((trade["unrealized_pnl"] for trade in positions), Decimal(0))
                  if all(trade["unrealized_pnl"] is not None for trade in positions) else None)
    equity = None if unrealized is None else state["cash"] + sum(
        (trade["open_quantity"] * dec(trade["mark"]["bid"]) for trade in positions), Decimal(0))
    orders = [{"id": row["id"], "status": row["status"], "side": row["side"],
               "symbol": row["ticket"]["order"]["symbol"], "execution": row["execution"]}
              for row in journal.orders() if row["day"] == day and row["status"] != "draft"]
    return dict(state, session=day, generated_at=now().isoformat(), unrealized_pnl=unrealized,
                virtual_equity=equity, session_orders=orders)


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", help="Optional overrides for paper_config.example.json")
    sub = parser.add_subparsers(dest="command", required=True)

    simulate = sub.add_parser("replay")
    simulate.add_argument("--plan", default=str(ROOT / "trader/plan.json"))
    simulate.add_argument("--offline")
    simulate.add_argument("--now", help="Historical ISO 8601 timestamp with offset")
    simulate.add_argument("--until")
    simulate.add_argument("--write", metavar="PATH", help="save report evidence for prepare-entry")
    simulate.add_argument("--quantity", default="1", help="Quantity for the expected net P/L estimate")

    entry = sub.add_parser("prepare-entry")
    entry.add_argument("--plan", default=str(ROOT / "trader/plan.json"))
    entry.add_argument("--reason", required=True)
    for option, filename in (("scanner", "watchlist.json"), ("news", "news.json"),
                             ("entry", "entry.json"), ("time-machine", "timemachine.json")):
        entry.add_argument("--" + option, default=str(ROOT / "trader" / filename))
    exit_order = sub.add_parser("prepare-exit")
    exit_order.add_argument("--reason", required=True)
    liquidation = sub.add_parser("prepare-liquidation")
    liquidation.add_argument("--reason", required=True)
    sub.add_parser("kill")
    sub.add_parser("kill-status")
    sub.add_parser("approve").add_argument("id")
    sub.add_parser("reconcile").add_argument("id")
    recovery = sub.add_parser("recover")
    recovery.add_argument("id")
    recovery.add_argument("--verified-absent", metavar="EVIDENCE",
                          help="record a manual paper order/activity history review after the grace period")
    sub.add_parser("show").add_argument("id")
    sub.add_parser("quote").add_argument("symbol")
    sub.add_parser("report").add_argument("--mark", action="store_true",
                                           help="Mark the open position with a fresh IEX bid")
    args = parser.parse_args(argv)
    cfg = settings(args.config)
    if args.command == "replay":
        plan, plan_hash = artifact(args.plan)
        doc = replay(plan, cfg, args.offline, stamp(args.now) if args.now else None, args.until)
        doc["plan_sha256"] = plan_hash
        cost = doc["costs"]
        quantity = dec(args.quantity)
        require(quantity > 0, "Simulation quantity must be positive.")
        cost.update(quantity=quantity, expected_net_pnl=quantity * dec(cost["net_per_share_before_fixed_fees"])
                    - dec(cost["round_trip_fees"]))
        if args.write:
            path = Path(args.write)
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = (encode(doc) + "\n").encode("utf-8")
            path.write_bytes(payload)
            if not args.offline and not args.now:
                journal = Journal(ROOT / "trader/paper.sqlite3", cfg)
                try:
                    journal.register_report(digest(payload))
                finally:
                    journal.db.close()
        return doc
    if args.command == "quote":
        symbol = args.symbol.upper()
        require(re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", symbol), "Invalid US equity symbol.")
        raw = Alpaca().latest(symbol)
        return fresh_quote(raw, cfg, now())
    journal = Journal(ROOT / "trader/paper.sqlite3", cfg)
    try:
        if args.command == "report":
            day = now().astimezone(NY).date().isoformat()
            mark = None
            positions = ledger(journal, day)["positions"]
            if args.mark and positions:
                symbol = positions[0]["symbol"]
                raw = Alpaca().latest(symbol)
                mark = dict(fresh_quote(raw, cfg, now()), symbol=symbol)
            return dict(performance(journal, day, mark), budget_mode=cfg["budget_mode"])
        if args.command in {"show", "approve"}:
            row = journal.find(args.id)
            require(row is not None, "Unknown ticket.")
            if args.command == "show":
                return dict(row, events=journal.events(args.id))
            require(row["status"] == "draft", "Approval is only available for draft orders.")
            require(sys.stdin.isatty() and sys.stdout.isatty(),
                    "Run approve in your own interactive terminal after reviewing the report.")
            print(json.dumps(row["ticket"], indent=2), flush=True)
            approval = input(f"Type APPROVE {args.id} to authorize the displayed paper order and any displayed stop actions: ")
            require(approval == "APPROVE " + args.id, "Exact order approval required.")
            return submit(journal, Alpaca(), cfg, args.id, approval, ticket_digest(row["ticket"]))
        if args.command == "kill":
            with journal.db:
                journal.db.execute("BEGIN IMMEDIATE")
                journal.halt()
        broker = Alpaca()
        if args.command in {"kill", "kill-status"}:
            return emergency_snapshot(journal, broker, cancel=args.command == "kill")
        if args.command == "prepare-entry":
            return stage_entry(journal, broker, cfg, evidence_paths(args), args.reason)
        if args.command in {"prepare-exit", "prepare-liquidation"}:
            return stage_exit(journal, broker, cfg, args.reason, emergency=args.command == "prepare-liquidation")
        if args.command == "recover":
            evidence = args.verified_absent
            if evidence is not None:
                require(evidence.strip() and sys.stdin.isatty() and sys.stdout.isatty(),
                        "Verified absence requires a manual evidence note and an interactive terminal.")
                phrase = "VERIFY ABSENT " + args.id
                require(input(f"After checking all paper orders and fill activity, type {phrase}: ") == phrase,
                        "Verified absence was not confirmed.")
            return recover(journal, broker, args.id, evidence)
        return reconcile_result(journal, args.id, broker=broker)
    finally:
        journal.db.close()


if __name__ == "__main__":
    try:
        result = cli()
        print(json.dumps(result, indent=2, default=str, allow_nan=False))
        if result.get("issues") or result.get("protection") == "unverified":
            sys.exit(1)
    except (Blocked, ValueError, ArithmeticError, KeyError, TypeError, sqlite3.Error, OSError, EOFError) as exc:
        print(f"day_trader: {exc}", file=sys.stderr)
        sys.exit(1)
