"""Offline lifecycle tests. The only broker used here is the fixture."""
from pathlib import Path
import unittest
from unittest.mock import patch

import test_codex_paper as fixture
from test_codex_paper import AT, DAY, app


class Protection(unittest.TestCase):
    setUp = fixture.Paper.setUp
    write = fixture.Paper.write
    stage = fixture.Paper.stage
    submit = fixture.Paper.submit
    fill = fixture.Paper.fill

    def protected_position(self):
        ticket = self.stage()
        self.submit(ticket)
        stop = self.broker.attach_stop(ticket)
        self.broker.positions = [dict(symbol="TSLA", side="long", qty="1", qty_available="0")]
        self.assertEqual(self.fill(ticket, "20")["protection"], "active")
        return ticket, stop

    def halt(self):
        with self.journal.db:
            self.journal.halt()

    def test_entry_approval_binds_attached_stop(self):
        ticket = self.stage()
        self.assertEqual(ticket["order"]["qty"], "1")
        self.assertEqual(ticket["order"]["time_in_force"], "gtc")
        self.assertEqual(ticket["order"]["order_class"], "oto")
        self.assertEqual(ticket["order"]["stop_loss"], {"stop_price": "19.5"})
        self.assertIn("stop-market", ticket["protective_exit_authorization"])
        self.submit(ticket)
        self.assertEqual(self.broker.posts, [ticket["order"]])

    def test_fractional_only_capacity_rejects_entry(self):
        self.cfg["max_position"] = app.dec("19.99")
        with self.assertRaisesRegex(app.Blocked, "Budget/risk"):
            self.stage()
        self.assertEqual(self.broker.posts, [])

    def test_stop_trigger_fill_is_booked_once_at_actual_price(self):
        ticket, stop = self.protected_position()
        self.broker.positions = []
        self.broker.open_orders = []
        stop.update(status="filled", filled_qty="1", filled_avg_price="18.25", filled_at=AT.isoformat())
        for _ in range(2):
            result = app.reconcile_result(self.journal, ticket["id"], broker=self.broker)
            self.assertEqual(result["protection"], "flat")
        report = app.performance(self.journal, DAY)
        self.assertEqual(report["positions"], [])
        self.assertEqual(report["realized_today"], app.dec("-1.75"))
        self.assertEqual(len(report["trades"][0]["exits"]), 1)
        self.assertFalse(self.journal.halted())

    def test_unexpected_partial_and_stop_rejection_latch(self):
        ticket = self.stage()
        self.submit(ticket)
        self.broker.positions = [dict(symbol="TSLA", side="long", qty="0.25")]
        result = self.fill(ticket, "19.99", status="partially_filled", quantity="0.25")
        self.assertEqual(result["protection"], "unverified")
        self.assertTrue(self.journal.halted())
        with self.assertRaisesRegex(app.Blocked, "kill switch"):
            self.stage()

    def test_held_or_rejected_stop_is_not_credited_as_protection(self):
        ticket, stop = self.protected_position()
        for status in ("held", "rejected"):
            stop["status"] = status
            with self.subTest(status=status):
                result = app.reconcile_result(self.journal, ticket["id"], broker=self.broker)
                self.assertEqual(result["protection"], "unverified")
        self.assertTrue(self.journal.halted())

    def test_kill_cancels_pending_buy_and_preserves_protective_sell(self):
        ticket, stop = self.protected_position()
        self.broker.open_orders.append(dict(id="pending-buy", side="buy", status="new"))
        self.halt()
        result = app.emergency_snapshot(self.journal, self.broker, cancel=True)
        self.assertEqual(self.broker.cancels, ["pending-buy"])
        self.assertEqual(result["open_orders"], [stop])
        self.assertEqual(result["pending_entries"], 0)
        self.assertFalse(result["verified_flat"])
        self.assertFalse(result["issues"])

    def test_latch_survives_restart_and_blocks_outstanding_draft(self):
        ticket = self.stage()
        self.halt()
        journal = app.Journal(Path(self.tmp.name) / "paper.sqlite3", self.cfg)
        try:
            self.assertTrue(journal.halted())
            with self.assertRaisesRegex(app.Blocked, "kill switch"):
                app.submit(journal, self.broker, self.cfg, ticket["id"], "APPROVE " + ticket["id"],
                           app.ticket_digest(ticket))
        finally:
            journal.db.close()
        self.assertFalse(self.broker.posts)

    def test_kill_latches_before_creating_broker_client(self):
        with patch.object(app, "ROOT", Path(self.tmp.name)), patch.object(app, "settings", return_value=self.cfg):
            with patch.object(app, "Alpaca", side_effect=app.Blocked("connection failed")):
                with self.assertRaisesRegex(app.Blocked, "connection failed"):
                    app.cli(["kill"])
            journal = app.Journal(Path(self.tmp.name) / "trader/paper.sqlite3", self.cfg)
            try:
                self.assertTrue(journal.halted())
            finally:
                journal.db.close()

    def test_cancel_failure_then_retry_and_verify_flat(self):
        ticket = self.stage()
        self.submit(ticket)
        self.broker.open_orders.append(self.broker.results[ticket["id"]])
        self.halt()
        with patch.object(self.broker, "cancel", side_effect=app.Blocked("connection failed")):
            failed = app.emergency_snapshot(self.journal, self.broker, cancel=True)
        self.assertFalse(failed["verified_flat"])
        self.assertEqual(failed["pending_entries"], 1)
        self.assertTrue(failed["issues"])
        verified = app.emergency_snapshot(self.journal, self.broker, cancel=True)
        self.assertTrue(verified["verified_flat"])
        self.assertTrue(verified["halted"])

    def test_approved_liquidation_cancels_stop_then_verifies_flat(self):
        _, stop = self.protected_position()
        self.halt()
        ticket = app.stage_exit(self.journal, self.broker, self.cfg, "Emergency", emergency=True)
        self.assertEqual(ticket["order"]["type"], "market")
        self.assertEqual(ticket["stop_to_cancel"], stop["id"])
        self.assertFalse(self.broker.cancels)
        self.broker.positions[0]["qty_available"] = "1"
        self.assertEqual(self.submit(ticket)["status"], "new")
        self.assertEqual(self.broker.cancels, [stop["id"]])
        self.broker.positions = []
        self.fill(ticket, "19.98")
        self.assertTrue(app.emergency_snapshot(self.journal, self.broker)["verified_flat"])

    def test_stop_fill_racing_cancel_prevents_duplicate_sell(self):
        _, stop = self.protected_position()
        self.halt()
        ticket = app.stage_exit(self.journal, self.broker, self.cfg, "Emergency", emergency=True)

        def filled_while_canceling(_):
            stop.update(status="filled", filled_qty="1", filled_avg_price="19.50", filled_at=AT.isoformat())
            self.broker.open_orders.clear()
            self.broker.positions.clear()

        with patch.object(self.broker, "cancel", side_effect=filled_while_canceling):
            with self.assertRaisesRegex(app.Blocked, "filled or cancellation"):
                self.submit(ticket)
        self.assertEqual(len(self.broker.posts), 1)
        self.assertEqual(self.journal.find(ticket["id"])["status"], "not_sent")
        self.assertTrue(app.emergency_snapshot(self.journal, self.broker)["verified_flat"])

    def test_uncertain_handoff_does_not_send_sell_or_clear_halt(self):
        _, stop = self.protected_position()
        self.halt()
        ticket = app.stage_exit(self.journal, self.broker, self.cfg, "Emergency", emergency=True)
        with patch.object(self.broker, "cancel", side_effect=app.Blocked("connection failed")):
            with self.assertRaisesRegex(app.Blocked, "connection failed"):
                self.submit(ticket)
        self.assertTrue(self.journal.halted())
        self.assertEqual(self.broker.open_orders, [stop])
        self.assertEqual(len(self.broker.posts), 1)

    def test_liquidation_post_timeout_never_retries(self):
        _, stop = self.protected_position()
        self.halt()
        ticket = app.stage_exit(self.journal, self.broker, self.cfg, "Emergency", emergency=True)
        self.broker.positions[0]["qty_available"] = "1"
        self.broker.lose_response = True
        with self.assertRaisesRegex(app.Blocked, "Connection lost"):
            self.submit(ticket)
        self.assertEqual(self.broker.cancels, [stop["id"]])
        with self.assertRaisesRegex(app.Blocked, "already been submitted"):
            self.submit(ticket)
        self.assertEqual(len(self.broker.posts), 2)
        self.assertFalse(app.emergency_snapshot(self.journal, self.broker)["verified_flat"])

    def test_uncertain_positions_prevent_flat_verification(self):
        self.halt()
        original_request = self.broker.request
        snapshots = iter([[], [{"symbol": "TSLA", "side": "long", "qty": "1"}]])

        def request(path, order=None):
            return next(snapshots) if path == "positions" else original_request(path, order)

        with patch.object(self.broker, "request", side_effect=request):
            result = app.emergency_snapshot(self.journal, self.broker)
        self.assertFalse(result["verified_flat"])
        self.assertIn("Paper inventory changed during flat verification.", result["issues"])

    def test_delete_204_uses_only_paper_host(self):
        with patch.dict(app.os.environ, ALPACA_PAPER_KEY_ID="fixture", ALPACA_PAPER_SECRET_KEY="fixture"):
            with patch.object(app, "build_opener") as opener:
                response = opener.return_value.open.return_value.__enter__.return_value
                response.status = 204
                app.Alpaca().cancel("order/id")
                request = opener.return_value.open.call_args.args[0]
                self.assertEqual(request.get_method(), "DELETE")
                self.assertEqual(request.full_url, app.PAPER + "/v2/orders/order%2Fid")
                response.read.assert_not_called()

    def test_liquidation_waits_for_terminal_cancellation(self):
        _, stop = self.protected_position()
        self.halt()
        ticket = app.stage_exit(self.journal, self.broker, self.cfg, "Emergency", emergency=True)
        self.broker.positions[0]["qty_available"] = "1"
        lookup = self.broker.lookup

        def read_order(identifier):
            result = lookup(identifier)
            if identifier == stop["client_order_id"]:
                read_order.probes += 1
                if read_order.probes == 1:
                    return dict(result, status="pending_cancel")
            return result

        read_order.probes = 0
        with patch.object(self.broker, "lookup", side_effect=read_order), patch.object(app.time, "sleep"):
            self.assertEqual(self.submit(ticket)["status"], "new")
        self.assertEqual(read_order.probes, 2)
