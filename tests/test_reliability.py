import contextlib
import datetime as dt
import gzip
import io
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from _load import FIX, ROOT, load
import test_codex_paper as original
import day_trader as trader
import position_monitor as monitor


class TradingControls(unittest.TestCase):
    setUp = original.Paper.setUp
    write = original.Paper.write
    stage = original.Paper.stage
    submit = original.Paper.submit
    fill = original.Paper.fill

    def test_report_and_research_tampering_block_approval(self):
        ticket = self.stage()
        path = Path(self.paths["time_machine"])
        payload = path.read_bytes()
        path.write_bytes(payload + b" ")
        with self.assertRaisesRegex(trader.Blocked, "changed"):
            self.submit(ticket)
        with self.assertRaisesRegex(trader.Blocked, "was changed"):
            self.stage()
        path.write_bytes(payload)
        self.write("news", dict(trader.read(self.paths["news"]), notes=["changed since staging"]))
        with self.assertRaisesRegex(trader.Blocked, "changed"):
            self.submit(ticket)
        self.assertFalse(self.broker.posts)

    def test_missing_cross_symbol_and_future_evidence(self):
        news = trader.read(self.paths["news"])
        Path(self.paths["news"]).unlink()
        with self.assertRaisesRegex(trader.Blocked, "Missing or invalid news"):
            self.stage()
        self.write("news", dict(news, pinned=True))
        with self.assertRaisesRegex(trader.Blocked, "current online"):
            self.stage()
        self.write("news", dict(news, symbols=["AAPL"]))
        with self.assertRaisesRegex(trader.Blocked, "headline check"):
            self.stage()
        self.write("news", dict(news, items=[{"time": (original.AT + dt.timedelta(seconds=1)).isoformat()}]))
        with self.assertRaisesRegex(trader.Blocked, "future"):
            self.stage()
        self.write("news", news)
        self.write("scanner", dict(trader.read(self.paths["scanner"]), hits=[]))
        with self.assertRaisesRegex(trader.Blocked, "Scanner does not confirm"):
            self.stage()

    def test_stale_evidence_and_required_report_presentation(self):
        ticket = self.stage()
        with self.assertRaisesRegex(trader.Blocked, "presented"):
            trader.submit(self.journal, self.broker, self.cfg, ticket["id"], "APPROVE " + ticket["id"])
        with patch.object(trader, "now", return_value=original.AT + dt.timedelta(minutes=11)):
            with self.assertRaisesRegex(trader.Blocked, "report is stale"):
                self.stage()
        self.assertEqual(self.broker.posts, [])

    def test_confirmed_rejection_allows_new_ticket(self):
        ticket = self.stage()
        self.submit(ticket)
        self.broker.results[ticket["id"]]["status"] = "rejected"
        result = trader.recover(self.journal, self.broker, ticket["id"])
        self.assertEqual(result["classification"], "rejected")
        fresh = self.stage()
        self.assertNotEqual(fresh["id"], ticket["id"])
        self.assertEqual(len(self.broker.posts), 1)

    def test_failed_transmission_cannot_be_retried_and_absence_requires_checks(self):
        ticket = self.stage()
        request = self.broker.request

        def fail(path, order=None):
            if order:
                raise trader.Blocked("Alpaca returned HTTP 422.")
            return request(path)

        with patch.object(self.broker, "request", side_effect=fail):
            with self.assertRaisesRegex(trader.Blocked, "422"):
                self.submit(ticket)
        with self.assertRaisesRegex(trader.Blocked, "already been submitted"):
            self.submit(ticket)
        self.assertEqual(trader.recover(self.journal, self.broker, ticket["id"])["classification"], "ambiguous")
        with patch.object(trader, "now", return_value=original.AT + dt.timedelta(hours=6)):
            with self.assertRaisesRegex(trader.Blocked, "Ambiguous GTC"):
                trader.recover(self.journal, self.broker, ticket["id"], "Reviewed order and fill history")
        self.assertEqual(trader.ledger(self.journal, original.DAY)["cash"], 20)
        self.assertEqual([e["event"] for e in self.journal.events(ticket["id"])],
                         ["reserved", "ambiguous"])

    def test_residual_requires_exact_available_long_and_broker_eligibility(self):
        ticket = self.stage()
        self.submit(ticket)
        self.fill(ticket, "19.99", "canceled", "0.001")
        self.broker.positions = [{"symbol": "TSLA", "qty": "0.001", "side": "long", "qty_available": "0"}]
        with self.assertRaisesRegex(trader.Blocked, "inventory differ"):
            trader.stage_exit(self.journal, self.broker, self.cfg, "Residual")
        self.broker.positions[0]["qty_available"] = "0.001"
        self.broker.fractionable = False
        with self.assertRaisesRegex(trader.Blocked, "no longer supports fractional"):
            trader.stage_exit(self.journal, self.broker, self.cfg, "Residual")
        self.broker.fractionable = True
        closing = trader.stage_exit(self.journal, self.broker, self.cfg, "Residual")
        self.assertIn("Sub-dollar full long close", closing["liquidation_notice"])
        self.assertEqual(closing["order"]["qty"], "0.001")
        self.assertEqual(self.submit(closing)["status"], "new")

    def test_monitor_tracks_pending_stale_target_overnight_and_connectivity(self):
        ticket = self.stage()
        self.submit(ticket)
        messages = monitor.poll(self.journal, self.broker, self.cfg)
        self.assertTrue(any("Review status and fills" in msg for msg in messages.values()))
        at_deadline = original.AT.replace(hour=19, minute=55)
        self.assertTrue(any("Flat-by deadline reached" in msg for msg in monitor.poll(
            self.journal, self.broker, self.cfg, lambda: at_deadline).values()))
        self.fill(ticket, "19.99", "canceled", "0.02")
        self.broker.positions = [{"symbol": "TSLA", "qty": "0.02", "side": "long"}]
        self.broker.raw.update(bp="21", ap="21.01")
        self.assertTrue(any("reached target" in msg for msg in monitor.poll(
            self.journal, self.broker, self.cfg).values()))
        self.broker.raw.update(bp="19", ap="19.01")
        self.assertTrue(any("reached stop" in msg for msg in monitor.poll(
            self.journal, self.broker, self.cfg).values()))
        next_session = original.AT + dt.timedelta(days=1)
        messages = monitor.poll(self.journal, self.broker, self.cfg, lambda: next_session)
        self.assertTrue(any("overnight position" in msg for msg in messages.values()))
        self.assertTrue(any("stale" in msg for msg in messages.values()))
        self.assertFalse(any("reached stop" in msg for msg in messages.values()))
        with patch.object(self.broker, "request", side_effect=trader.Blocked("connection failed")):
            messages = monitor.poll(self.journal, self.broker, self.cfg, lambda: next_session)
        self.assertTrue(any("connection failed" in msg for msg in messages.values()))
        self.assertTrue(any("overnight position" in msg for msg in messages.values()))
        self.assertEqual(len(self.broker.posts), 1)

    def test_monitor_uses_broker_early_close_and_keeps_closed_position_visible(self):
        ticket = self.stage()
        self.submit(ticket)
        self.fill(ticket, "19.99", "canceled", "0.02")
        self.broker.positions = [{"symbol": "TSLA", "qty": "0.02", "side": "long"}]
        at = original.AT.replace(hour=16, minute=54)
        request = self.broker.request

        def early_clock(path, order=None):
            if path == "clock":
                return {"is_open": at.hour < 17, "next_close": original.DAY + "T13:00:00-04:00"}
            return request(path, order)

        with patch.object(self.broker, "request", side_effect=early_clock):
            self.assertFalse(any("flat-by due" in m for m in monitor.poll(
                self.journal, self.broker, self.cfg, lambda: at).values()))
            at += dt.timedelta(minutes=1)
            self.assertTrue(any("flat-by due" in m for m in monitor.poll(
                self.journal, self.broker, self.cfg, lambda: at).values()))
            at += dt.timedelta(minutes=5)
            self.assertTrue(any("regular market closed" in m for m in monitor.poll(
                self.journal, self.broker, self.cfg, lambda: at).values()))
        self.assertEqual(len(self.broker.posts), 1)

    def test_monitor_can_resume_after_interruption_and_update_heartbeat(self):
        path = Path(self.tmp.name) / "status.json"
        monitor.write_status(path, {"at": (original.AT - dt.timedelta(minutes=2)).isoformat(),
                                    "state": "running"})
        emitted = []
        monitor.run(self.journal, lambda: self.broker, self.cfg, path, threading.Event(), once=True,
                    emit=emitted.append)
        self.assertTrue(any("resumed after an interruption" in line for line in emitted))
        self.assertEqual(trader.read(path)["state"], "checked")
        stop = threading.Event()
        stop.set()
        monitor.run(self.journal, lambda: self.broker, self.cfg, path, stop, emit=emitted.append)
        self.assertEqual(trader.read(path)["state"], "stopped")
        self.assertFalse(self.broker.posts)


class PointInTime(unittest.TestCase):
    def test_future_and_untimed_news_excluded_without_losing_the_valid_headline(self):
        news = load("trader-news", "news")
        at = trader.stamp("2026-10-19T10:45:00-04:00")
        sample = [{"id": label, "source": "fixture", "time": timestamp, "title": label}
                  for label, timestamp in (("future", at + dt.timedelta(seconds=1)),
                                            ("unknown", None), ("equal", at))]
        self.assertEqual([item["title"] for item in news.select(sample, {}, at)], ["equal"])
        errors = []
        self.assertEqual(news.collect_moves(news.Fetcher(offline=str(Path(FIX) / "trader-news")),
                                            {"TSLA": None}, errors, as_of=at), [])
        self.assertIn("after cutoff", errors[0])

    def test_early_close_is_applied_once_and_old_quotes_do_not_trigger(self):
        alerts = load("trader-alerts", "alerts")
        at = alerts.parse_now("2026-11-27 12:54")
        rules = alerts.rules_from_plan({"symbol": "TSLA", "date": "2026-11-27",
                                        "flat_by": "12:55", "stop": 10, "target": 20})
        quote = {"TSLA": {"price": 9, "time": "2026-11-25T20:59:00Z"}}
        self.assertEqual(alerts.evaluate(rules, quote, alerts.market_status(at), {}, at)[0], [])
        at = alerts.parse_now("2026-11-27 12:55")
        rings, _ = alerts.evaluate(rules, quote, alerts.market_status(at), {}, at)
        self.assertEqual([ring["id"] for ring in rings], ["tsla-flat-by"])
        self.assertIn("day_trader.py prepare-exit", rings[0]["message"])

    def test_codex_replay_does_not_substitute_a_fitted_stop_for_price_or_atr(self):
        raw = dict(trader.read(original.PLAN), stop_rule="atr")
        report = trader.replay(raw, trader.settings(), original.CHART,
                               trader.stamp("2026-10-19T10:45:00-04:00"))
        self.assertEqual(report["mc"]["replays"], 10000)
        self.assertIsNone(report["history"]["rule"])
        self.assertIn("supported", report["history"]["note"])


class FixtureWorkflow(unittest.TestCase):
    def test_scanner_to_journal_offline(self):
        root = Path(ROOT)
        fixtures = Path(FIX)
        scan = load("trader-scanner", "scan")
        news = load("trader-news", "news")
        entry = load("trader-entry", "entry")
        planner = load("trader-exit", "exit")
        tm = trader.load_time_machine()
        chart = (fixtures / "trader-entry/TSLA-2026-10-19-5m.json").read_text()
        spark, failures = scan.load_offline(str(fixtures / "trader-scanner/wall5m-2026-10-19.json.gz"))
        with gzip.open(original.CHART, "rt") as fh:
            history = fh.read()
        cfg = trader.settings()
        at = trader.stamp("2026-10-19T10:45:00-04:00")
        naive = at.astimezone(trader.UTC).replace(tzinfo=None)
        clock = [at]
        broker = original.Broker()
        broker.raw.update(t=at.isoformat(), bp="364.14", ap="364.16")
        actual_request = broker.request

        def broker_request(path, order=None):
            if path == "clock":
                return {"is_open": clock[0].hour < 20, "next_close": "2026-10-19T16:00:00-04:00"}
            return actual_request(path, order)

        broker.request = broker_request
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            work = Path(tmp)
            directory = work / "trader"
            directory.mkdir()
            stack.enter_context(patch.object(socket, "getaddrinfo", side_effect=AssertionError("DNS disabled")))
            stack.enter_context(patch.object(socket.socket, "connect", side_effect=AssertionError("network disabled")))
            stack.enter_context(patch.object(trader, "ROOT", work))
            stack.enter_context(patch.object(trader, "settings", return_value=cfg))
            stack.enter_context(patch.object(trader, "now", side_effect=lambda: clock[0]))
            stack.enter_context(patch.object(trader, "Alpaca", return_value=broker))
            stack.enter_context(patch.object(trader, "load_time_machine", return_value=tm))
            stack.enter_context(patch.object(tm, "fetch_chart", return_value=history))
            stack.enter_context(patch.object(scan, "parse_now", return_value=naive))
            stack.enter_context(patch.object(scan, "fetch_spark", return_value=(spark, failures)))
            stack.enter_context(patch.object(scan, "yahoo_get", return_value=chart))
            stack.enter_context(patch.object(news, "utc_now", return_value=at))
            stack.enter_context(patch.object(news.Fetcher, "get", side_effect=lambda _, name, **kw:
                                            (fixtures / "trader-news" / name).read_bytes()))
            stack.enter_context(patch.object(entry, "utc_now", return_value=naive))
            stack.enter_context(patch.object(entry, "yahoo_get", return_value=chart))
            stack.enter_context(patch.object(planner, "utc_now", return_value=naive))

            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(scan.main(["orb", "--symbols", "TSLA", "--out", str(directory / "watchlist.json"),
                                            "--pause", "0"]), 0)
                self.assertEqual(news.main(["--tickers", "TSLA", "--no-sec", "--all", "--dry-run",
                                            "--write", str(directory / "news.json")]), 0)
                self.assertEqual(entry.main(["check", "TSLA", "--setup", "orb", "--write",
                                             str(directory / "entry.json")]), 0)
                self.assertEqual(planner.main(["plan", "--from", str(directory / "entry.json"), "--target", "1R",
                                               "--write", str(directory / "plan.json")]), 0)
            self.assertEqual(trader.read(directory / "news.json")["moves"], [])
            report = trader.cli(["replay", "--write", str(directory / "timemachine.json")])
            self.assertEqual(report["mc"]["replays"], 10000)
            self.assertEqual(report["mc"]["pool_sessions"], 59)
            self.assertEqual(trader.cli(["report"])["cash"], 20)
            buy = trader.cli(["prepare-entry", "--reason", "Fixture ORB and timestamped headlines reviewed"])

            def approve(ticket):
                output = io.StringIO()

                def response(_prompt):
                    presented = json.loads(output.getvalue())
                    self.assertEqual(presented["report"], ticket["report"])
                    self.assertEqual(presented["order"], ticket["order"])
                    return "APPROVE " + ticket["id"]

                with contextlib.redirect_stdout(output), patch.object(sys.stdin, "isatty", return_value=True), \
                        patch.object(output, "isatty", return_value=True), patch("builtins.input", side_effect=response):
                    return trader.cli(["approve", ticket["id"]])

            self.assertEqual(approve(buy)["status"], "new")
            broker.results[buy["id"]].update(status="canceled", filled_qty="0.02", filled_avg_price="364.15",
                                              updated_at=at.isoformat())
            trader.cli(["reconcile", buy["id"]])
            broker.positions = [{"symbol": "TSLA", "qty": "0.02", "side": "long"}]
            clock[0] = trader.stamp("2026-10-19T15:55:00-04:00")
            broker.raw.update(t=clock[0].isoformat(), bp="367.20", ap="367.21")
            journal = trader.Journal(directory / "paper.sqlite3", cfg)
            try:
                alerts = monitor.poll(journal, broker, cfg)
            finally:
                journal.db.close()
            self.assertTrue(any("flat-by due" in text for text in alerts.values()))
            sell = trader.cli(["prepare-exit", "--reason", "Fixture flat-by alert"])
            self.assertEqual(approve(sell)["status"], "new")
            broker.results[sell["id"]].update(status="filled", filled_qty="0.02", filled_avg_price="367.21",
                                               filled_at=clock[0].isoformat())
            trader.cli(["reconcile", sell["id"]])
            clock[0] += dt.timedelta(minutes=5)
            end = trader.cli(["report"])
            self.assertEqual(end["realized_today"], trader.dec(".0612"))
            self.assertEqual(end["cash"], trader.dec("20.0612"))
            self.assertEqual(end["positions"], [])
            self.assertEqual(len(broker.posts), 2)
            restarted = subprocess.check_output([sys.executable, "-c",
                "import day_trader as a, sys; j=a.Journal(sys.argv[1],a.settings());"
                "print(a.ledger(j,'2026-10-19')['cash']); j.db.close()",
                str(directory / "paper.sqlite3")], cwd=root, text=True)
            self.assertEqual(trader.dec(restarted.strip()), end["cash"])
