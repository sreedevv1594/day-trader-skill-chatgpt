import datetime as dt
from decimal import Decimal as D
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from _load import ROOT
from test_repo import SKILLS, frontmatter

sys.path.insert(0, ROOT)
import day_trader as app


AT = dt.datetime(2026, 10, 19, 15, tzinfo=app.UTC)
DAY = "2026-10-19"
PLAN = Path(ROOT) / "tests/fixtures/trader-budget/plan-tsla.json"
CHART = Path(ROOT) / "tests/fixtures/trader-timemachine/TSLA-60d5m.json.gz"


class Broker:
    def __init__(self):
        self.raw = {"t": AT.isoformat(), "ap": "20", "bp": "19.99"}
        self.positions = []
        self.open_orders = []
        self.cancels = []
        self.legs = {}
        self.posts = []
        self.results = {}
        self.lose_response = False
        self.fractionable = True
        self.cash = "100000"
        self.equity = "100000"

    def request(self, path, order=None):
        if path == "account":
            return dict(id="paper-fixture", status="ACTIVE", currency="USD",
                        trading_blocked=False, account_blocked=False, cash=self.cash, equity=self.equity)
        if path == "clock":
            return {"is_open": True, "next_close": "2026-10-19T16:00:00-04:00"}
        if path.startswith("assets/"):
            return dict(symbol="TSLA", status="active", tradable=True, exchange="NASDAQ",
                        fractionable=self.fractionable, **{"class": "us_equity"})
        if path == "positions":
            return self.positions
        if path in {"orders?status=open&limit=1", "orders?status=open&limit=500"}:
            return self.open_orders[:1] if path.endswith("=1") else list(self.open_orders)
        if path.endswith("?nested=true"):
            broker_id = path.split("/")[1].split("?")[0]
            result = next(r for r in self.results.values() if r["id"] == broker_id)
            return dict(result, legs=self.legs.get(broker_id, []))
        if path == "orders" and order:
            self.posts.append(order)
            result = dict(order, id=f"bk-{len(self.posts)}", filled_qty="0", status="new")
            self.results[order["client_order_id"]] = result
            if self.lose_response:
                raise app.Blocked("Connection lost.")
            return result
        raise AssertionError(path)

    def cancel(self, broker_id):
        self.cancels.append(broker_id)
        order = next(o for o in self.open_orders if o["id"] == broker_id)
        order["status"] = "canceled"
        self.open_orders.remove(order)

    def attach_stop(self, ticket):
        parent = self.results[ticket["id"]]
        leg = dict(id=parent["id"] + "-stop", client_order_id=ticket["id"] + "-broker-stop",
                   side="sell", symbol="TSLA", type="stop", stop_price=ticket["order"]["stop_loss"]["stop_price"],
                   time_in_force="gtc", status="new", qty=ticket["order"]["qty"], filled_qty="0")
        self.legs[parent["id"]] = [leg]
        self.results[leg["client_order_id"]] = leg
        self.open_orders.append(leg)
        return leg

    def latest(self, symbol):
        return self.raw

    def lookup(self, identifier):
        return self.results.get(identifier)


class Codex(unittest.TestCase):
    def test_skill_structure(self):
        directory = Path(ROOT) / ".agents/skills"
        self.assertEqual({path.parent.name for path in directory.glob("*/SKILL.md")},
                         set(SKILLS) | {"day-trader"})
        for name in SKILLS + ["day-trader"]:
            metadata, body = frontmatter(directory / name / "SKILL.md")
            self.assertIn(f"name: {name}\n", metadata + "\n")
            self.assertRegex(metadata, r"description: .+")
            self.assertNotIn("CLAUDE_SKILL_DIR", body)
            self.assertNotIn("place_stock_order", body)


class TimeMachine(unittest.TestCase):
    def test_fixture_repeats_and_uses_only_prior_sessions(self):
        cfg = app.settings()
        raw = app.read(PLAN)
        when = app.stamp("2026-10-19T10:45:00-04:00")
        report = app.replay(raw, cfg, CHART, when)
        earlier = app.replay(raw, cfg, CHART, when - dt.timedelta(minutes=20))
        self.assertEqual(report["mc"], earlier["mc"])
        self.assertEqual(report["history"], earlier["history"])
        self.assertEqual(report["mc"]["replays"], 10_000)
        self.assertEqual(report["mc"]["pool_sessions"], 59)
        self.assertLess(report["mc"]["pool_to"], DAY)
        self.assertEqual(report["history"]["entry_fill_model"], "next_bar_open")
        self.assertEqual(report["history"]["triggered"], 33)
        mc = report["mc"]
        self.assertAlmostEqual(sum(mc[f"p_{label}"] for label in ("target", "stop", "neither")), 1, places=4)
        self.assertEqual(D(report["costs"]["net_per_share_before_fixed_fees"]),
                         D(str(mc["expected_gross_per_share"])) - D("0.36418"))

    def test_exact_synthetic_calculations_and_next_open(self):
        import importlib.util
        path = Path(ROOT) / "trader-timemachine/timemachine.py"
        spec = importlib.util.spec_from_file_location("fixture_tm", path)
        tm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tm)
        pool = {1: [(1, 1.2, 0.8, 1)]}
        mc = tm.simulate(pool, 10, 9, 11, 0, 1, replays=10, window=0)
        self.assertEqual((mc["p_target"], mc["p_stop"], mc["p_neither"]), (0, 1, 0))
        self.assertEqual(mc["expected_gross_per_share"], -1)
        bars = [dict(o=10, h=10, l=9, c=10), dict(o=10, h=12, l=10, c=11),
                dict(o=12, h=16, l=11, c=15)]
        rule = dict(or_minutes=5, stop_rule="or_low", target_r=1)
        h = tm.history_replay([(DAY, bars)], rule, 2, next_open=True)
        self.assertEqual(h["trades"][0]["entry"], 12)
        self.assertEqual(h["target"], 1)
        self.assertEqual(tm.history_replay([(DAY, bars)], rule, 1, next_open=True)["triggered"], 0)


class Paper(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        override = Path(self.tmp.name) / "paper-config.json"
        override.write_text('{"budget_mode": "fixed_virtual", "max_position": 20, "max_trade_risk": 0.55}', encoding="utf-8")
        self.cfg = app.settings(override)
        self.journal = app.Journal(Path(self.tmp.name) / "paper.sqlite3", self.cfg)
        self.addCleanup(self.journal.db.close)
        self.broker = Broker()
        opening = {"high": 19.9, "low": 19.1, "minutes": 15}
        common = dict(symbol="TSLA", side="buy", date=DAY, setup="orb", interval="5m",
                      opening_range=opening)
        self.plan = dict(common, created_by="trader-exit", created_at=AT.isoformat(), flat_by="15:55",
                         entry=20, stop=19.50, target=21, entry_time="11:00 AM", entry_bar=17,
                         stop_rule="or_mid", target_rule="r")
        self.paths = {key: str(Path(self.tmp.name) / (key + ".json"))
                      for key in ("scanner", "news", "entry", "plan", "time_machine")}
        self.write("scanner", dict(created_by="trader-scanner", created_at=AT.isoformat(),
                                   mode="orb", interval="5m", source="yahoo", or_minutes=15,
                                   as_of=DAY + " 11:00 ET",
                                   hits=[dict(symbol="TSLA", setups=["orb"], price=20, at="11:00 AM",
                                              bar_index=17, or_high=19.9, or_low=19.1)]))
        self.write("news", dict(created_by="trader-news", checked=AT.isoformat(), offline=False,
                                symbols=["TSLA"], items=[], moves=[], notes=[]))
        self.write("entry", dict(common, created_by="trader-entry", checked_at=AT.isoformat(),
                                 status="triggered", time="11:00 AM", bar_index=17, price=20, source="yahoo"))
        self.plan["entry_sha256"] = app.artifact(self.paths["entry"])[1]
        self.write("plan", self.plan)
        self.report = dict(created_by="trader-timemachine", created_at=AT.isoformat(),
                           source="Yahoo historical bars", plan=self.plan,
                           plan_sha256=app.artifact(self.paths["plan"])[1],
                           mc={"replays": 10000, "pool_from": "2026-09-01", "pool_to": "2026-10-16",
                               "pool_sessions": 20, "until": "15:55", "p_target": .3, "p_stop": .4,
                               "p_neither": .3, "expected_gross_per_share": .05},
                           history={"rule": {"setup": "orb"}, "entry_fill_model": "next_bar_open",
                                    "sessions": 20, "triggered": 0, "trades": []},
                           data={"last_bar": DAY + " 10:55 ET", "symbol": "TSLA",
                                 "confirmed_orb_close": True, "entry_in_bar_range": True},
                           costs={"round_trip_slippage_per_share": "0.02",
                                  "net_per_share_before_fixed_fees": "0.03", "round_trip_fees": "0"})
        self.write("time_machine", self.report)
        self.journal.register_report(app.artifact(self.paths["time_machine"])[1])
        clock = patch.object(app, "now", return_value=AT)
        clock.start()
        self.addCleanup(clock.stop)

    def write(self, name, document):
        Path(self.paths[name]).write_text(app.encode(document), encoding="utf-8")

    def stage(self):
        return app.stage_entry(self.journal, self.broker, self.cfg, self.paths, "ORB and news checked")

    def submit(self, ticket):
        return app.submit(self.journal, self.broker, self.cfg, ticket["id"], "APPROVE " + ticket["id"],
                          app.ticket_digest(ticket))

    def fill(self, ticket, price, status="filled", quantity=None):
        identifier = ticket["id"]
        result = self.broker.results[identifier]
        result.update(status=status, filled_qty=quantity or ticket["order"]["qty"], filled_avg_price=price,
                      updated_at=AT.isoformat())
        if status == "filled":
            result["filled_at"] = AT.isoformat()
        return app.reconcile_result(self.journal, identifier, broker=self.broker)

    def test_fractional_sizing_and_limits(self):
        cfg = app.settings()
        q, risk = app.size_position(D("20"), D("19.5"), D(20), D(".6"), cfg, True)
        self.assertEqual(q, D(".384615384"))
        self.assertLessEqual(risk, D(".20"))
        self.assertLessEqual(q * 20, 10)
        q, _ = app.size_position(D(10), D("9.99"), D(2), D(".6"), cfg, True)
        self.assertLessEqual(q * 10, 2)
        for cash, daily, fractional in [(20, ".01", True), (20, ".6", False), (".99", ".6", True)]:
            with self.assertRaises(app.Blocked):
                app.size_position(D(20), D("19.5"), D(cash), D(daily), cfg, fractional)

    def test_paper_balance_default_uses_equity_and_rechecks_current_balances(self):
        self.cfg = app.settings()
        self.broker.cash = "1000"
        self.broker.equity = "2000"
        ticket = self.stage()
        self.assertEqual(ticket["budget_mode"], "paper_balance")
        self.assertEqual(D(ticket["order"]["qty"]) * 20, D(20))
        self.assertEqual(self.journal.starting_cash, D(20))
        self.assertEqual(self.broker.posts, [])
        for cash, equity in [("10", "2000"), ("1000", "200")]:
            self.broker.cash, self.broker.equity = cash, equity
            with self.assertRaisesRegex(app.Blocked, "Budget/risk"):
                self.submit(ticket)
            self.assertEqual(self.broker.posts, [])
        self.broker.cash, self.broker.equity = "1000", "2000"
        self.assertEqual(self.submit(ticket)["status"], "new")

    def test_paper_balance_cash_risk_and_daily_limits(self):
        cfg = app.settings()
        asset = {"fractionable": True}
        account = {"cash": "1000", "equity": "1000", "buying_power": "100000"}
        plan = dict(self.plan, stop=10)
        qty, risk = app.buy_size(self.journal, plan, asset, cfg, DAY, "new", account)
        self.assertLessEqual(risk, D(5))
        self.assertGreater(risk, D("4.99"))
        qty, _ = app.buy_size(self.journal, self.plan, asset, cfg, DAY, "new", dict(account, cash="2"))
        self.assertEqual(qty * 20, D(2))
        for invalid in (dict(account, cash="0"), dict(account, equity=None)):
            with self.assertRaises(app.Blocked):
                app.buy_size(self.journal, plan, asset, cfg, DAY, "new", invalid)
        state = app.ledger(self.journal, DAY)
        with patch.object(app, "ledger", return_value=dict(state, planned_risk_today=D(17), losses_today=D(18),
                                                           trades_today=2)):
            _, risk = app.buy_size(self.journal, plan, asset, cfg, DAY, "new", account)
            self.assertLessEqual(risk, D(2))
            self.assertGreater(risk, D("1.99"))
            with self.assertRaisesRegex(app.Blocked, "Daily trade limit"):
                app.buy_size(self.journal, plan, asset, dict(cfg, max_trades=2), DAY, "new", account)

    def test_budget_mode_change_blocks_draft_without_changing_journal(self):
        ticket = self.stage()
        self.assertEqual(ticket["budget_mode"], "fixed_virtual")
        self.cfg = app.settings()
        reopened = app.Journal(Path(self.tmp.name) / "paper.sqlite3", self.cfg)
        try:
            self.assertEqual(reopened.starting_cash, D(20))
            self.assertEqual(reopened.find(ticket["id"])["ticket"], ticket)
        finally:
            reopened.db.close()
        with self.assertRaisesRegex(app.Blocked, "Budget mode changed"):
            self.submit(ticket)
        self.assertEqual(self.journal.find(ticket["id"])["status"], "draft")
        self.assertEqual(self.broker.posts, [])

    def test_budget_config_accepts_lower_percentages_and_rejects_invalid_limits(self):
        override = Path(self.tmp.name) / "limits.json"
        override.write_text(app.encode({"max_position_pct": "2", "max_trades": 4}), encoding="utf-8")
        cfg = app.settings(override)
        account = {"cash": "1000", "equity": "1000"}
        qty, _ = app.buy_size(self.journal, self.plan, {"fractionable": True}, cfg, DAY, "new", account)
        self.assertEqual(qty * 20, D(20))
        self.assertEqual(cfg["max_trades"], 4)
        for key, value in (("budget_mode", "live"), ("max_position_pct", "6"),
                           ("max_trade_risk_pct", "0"), ("max_daily_loss_pct", "3"), ("max_trades", 0)):
            with self.subTest(key=key):
                override.write_text(app.encode({key: value}), encoding="utf-8")
                with self.assertRaisesRegex(app.Blocked, key):
                    app.settings(override)

    def test_trade_count_and_daily_risk_checks(self):
        ticket = self.stage()
        self.submit(ticket)
        self.fill(ticket, "19.99")
        self.broker.positions = [dict(symbol="TSLA", side="long", qty=ticket["order"]["qty"])]
        close = app.stage_exit(self.journal, self.broker, self.cfg, "Flat by")
        self.submit(close)
        self.fill(close, "19.99")
        self.cfg["max_trades"] = 1
        with self.assertRaisesRegex(app.Blocked, "Daily trade limit"):
            app.buy_size(self.journal, self.plan, {"fractionable": True}, self.cfg, DAY, "different")
        self.cfg["max_trades"] = 3
        self.cfg["max_daily_loss"] = D(".20")
        with self.assertRaisesRegex(app.Blocked, "Budget/risk"):
            app.buy_size(self.journal, self.plan, {"fractionable": True}, self.cfg, DAY, "different")

    def test_requires_order_specific_approval(self):
        ticket = self.stage()
        with self.assertRaisesRegex(app.Blocked, "Exact order approval"):
            app.submit(self.journal, self.broker, self.cfg, ticket["id"], "APPROVE other")
        self.assertEqual(self.broker.posts, [])
        self.assertEqual(self.journal.find(ticket["id"])["status"], "draft")

    def test_noninteractive_cli_blocks_without_credentials_or_post(self):
        ticket = self.stage()
        temp_root = Path(self.tmp.name)
        (temp_root / "trader").mkdir()
        copy = sqlite3.connect(temp_root / "trader/paper.sqlite3")
        try:
            self.journal.db.backup(copy)
        finally:
            copy.close()
        with patch.object(app, "ROOT", temp_root), patch.object(app, "settings", return_value=self.cfg), \
                patch.object(sys.stdin, "isatty", return_value=False), patch.object(app, "Alpaca") as client:
            with self.assertRaisesRegex(app.Blocked, "interactive terminal"):
                app.cli(["approve", ticket["id"]])
            client.assert_not_called()

    def test_duplicate_is_blocked_after_lost_response_and_new_draft(self):
        ticket = self.stage()
        duplicate = self.stage()
        self.broker.lose_response = True
        with self.assertRaisesRegex(app.Blocked, "Connection lost"):
            self.submit(ticket)
        with self.assertRaisesRegex(app.Blocked, "already been submitted"):
            self.submit(ticket)
        with self.assertRaisesRegex(app.Blocked, "Reconcile"):
            self.submit(duplicate)
        self.assertEqual(len(self.broker.posts), 1)
        self.assertEqual(app.reconcile_result(self.journal, ticket["id"], broker=self.broker)["status"], "new")

    def test_quote_turns_stale_after_preview(self):
        ticket = self.stage()
        self.broker.raw["t"] = (AT - dt.timedelta(seconds=31)).isoformat()
        with self.assertRaisesRegex(app.Blocked, "stale"):
            self.submit(ticket)
        self.assertFalse(self.broker.posts)
        future = dict(self.broker.raw, t=(AT + dt.timedelta(seconds=1)).isoformat())
        with self.assertRaisesRegex(app.Blocked, "future-dated"):
            app.fresh_quote(future, self.cfg, AT)

    def test_expired_ticket_and_mismatched_execution_are_blocked(self):
        ticket = self.stage()
        with patch.object(app, "now", return_value=AT + dt.timedelta(minutes=3)):
            with self.assertRaisesRegex(app.Blocked, "expired"):
                self.submit(ticket)
        self.assertEqual(self.broker.posts, [])
        self.submit(ticket)
        self.broker.results[ticket["id"]]["symbol"] = "MSFT"
        with self.assertRaisesRegex(app.Blocked, "does not match"):
            app.reconcile_result(self.journal, ticket["id"], broker=self.broker)
        self.assertEqual(self.journal.find(ticket["id"])["status"], "new")

    def test_execution_and_journal(self):
        ticket = self.stage()
        self.submit(ticket)
        self.fill(ticket, "19.90", "partially_filled", "0.2")
        self.assertEqual(app.ledger(self.journal, DAY)["unreconciled"], [ticket["id"]])
        self.fill(ticket, "19.90", "canceled", "0.2")
        self.broker.positions = [dict(symbol="TSLA", side="long", qty="0.2")]
        self.broker.raw.update(bp="20.50", ap="20.51")
        before = app.performance(self.journal, DAY, {"symbol": "TSLA", "bid": "20.50"})
        self.assertEqual(before["unrealized_pnl"], D(".12"))
        exit_ticket = app.stage_exit(self.journal, self.broker, self.cfg, "Closing signal")
        self.submit(exit_ticket)
        self.fill(exit_ticket, "20.50")
        report = app.performance(self.journal, DAY)
        self.assertEqual(report["cash"], D("20.12"))
        self.assertEqual(report["realized_today"], D(".12"))
        self.assertEqual(report["virtual_equity"], D("20.12"))
        trade, = report["trades"]
        self.assertEqual(trade["entry_reason"], "ORB and news checked")
        self.assertEqual(trade["exits"][0]["time"], AT.isoformat())
        self.assertEqual(trade["exits"][0]["reason"], "Closing signal")
        self.assertEqual(trade["time_machine"]["plan"]["stop"], 19.5)
        self.assertEqual(trade["slippage_cost"], D("-.02"))

    def test_live_prevention(self):
        config = Path(self.tmp.name) / "config.json"
        config.write_text('{"paper": false}')
        with self.assertRaisesRegex(app.Blocked, "Only paper"):
            app.settings(config)
        config.write_text('{"base_url": "https://api.alpaca.markets"}')
        with self.assertRaisesRegex(app.Blocked, "Unknown"):
            app.settings(config)
        with patch.dict(app.os.environ, {"ALPACA_PAPER_KEY_ID": "fake",
                                       "ALPACA_PAPER_SECRET_KEY": "fake",
                                       "APCA_API_BASE_URL": "https://api.alpaca.markets"}):
            with patch.object(app, "build_opener") as opener:
                response = opener.return_value.open.return_value.__enter__.return_value
                response.read.return_value = "{}"
                app.Alpaca().request("orders", order={"fake": True})
                request = opener.return_value.open.call_args.args[0]
                self.assertEqual(request.full_url, "https://paper-api.alpaca.markets/v2/orders")
                self.assertIsInstance(opener.call_args.args[0], app.NoRedirect)


if __name__ == "__main__":
    unittest.main()
