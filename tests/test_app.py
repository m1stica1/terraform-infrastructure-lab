"""Exercise the actual HTTP handler over loopback without Docker or libpq."""
import json
import os
import unittest
from http.client import HTTPConnection
from threading import Thread
from unittest.mock import patch

from app import service


class AppTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, INSTANCE="app-1", ENVIRONMENT="dev")
        env.start()
        self.addCleanup(env.stop)
        query = patch.object(service, "fetch_orders", return_value=(3, 12500))
        self.query = query.start()
        self.addCleanup(query.stop)

        self.server = service.make_server(("127.0.0.1", 0))
        self.addCleanup(self.server.server_close)
        worker = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)

    def get(self, path, status=200):
        client = HTTPConnection(*self.server.server_address, timeout=3)
        try:
            client.request("GET", path)
            response = client.getresponse()
            self.assertEqual(response.status, status)
            return response.read().decode()
        finally:
            client.close()

    def test_summary_is_fresh_and_identifies_replica(self):
        self.assertEqual(json.loads(self.get("/")), {
            "instance": "app-1", "environment": "dev", "status": "ok",
            "orders": 3, "total_cents": 12500,
        })
        self.query.return_value = (0, 0)
        empty = json.loads(self.get("/healthz"))
        self.assertEqual((empty["status"], empty["orders"], empty["total_cents"]), ("ok", 0, 0))

    def test_database_failure_does_not_report_zero_sales(self):
        self.query.return_value = None
        failed = json.loads(self.get("/healthz", 503))
        self.assertEqual(failed["status"], "unavailable")
        self.assertIsNone(failed["orders"])
        self.assertIsNone(failed["total_cents"])
        metrics = self.get("/metrics")
        self.assertIn('til_db_up{instance_id="app-1",environment="dev"} 0\n', metrics)
        self.assertNotIn("til_order", metrics)

    def test_metrics_scrapes_are_excluded_from_request_count(self):
        self.get("/")
        self.get("/healthz")
        self.get("/metrics")
        metrics = self.get("/metrics")
        for name, value in (("til_db_up", 1), ("til_orders", 3),
                            ("til_order_total_cents", 12500), ("til_http_requests_total", 2)):
            self.assertIn(f'{name}{{instance_id="app-1",environment="dev"}} {value}\n', metrics)

    def test_unknown_routes_do_not_query_database(self):
        self.get("/missing", 404)
        self.query.assert_not_called()

    def test_prometheus_label_escaping(self):
        self.assertEqual(service.label('node"\\\n'), 'node\\"\\\\\\n')
