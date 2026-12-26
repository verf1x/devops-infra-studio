import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import cycle
from pathlib import Path
from threading import Thread
from time import sleep
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import grade


class Orders(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, order=None):
        self.server.paths.append(self.path)
        self.send_response(status)
        self.send_header("X-Replica", self.server.replica(self.path))
        self.end_headers()
        if self.server.slow:
            self.server.slow = False
            sleep(1.1)
            self.wfile.write(b" ")
            sleep(1.1)
        if order:
            self.wfile.write(json.dumps(order).encode())

    def do_GET(self):
        key = self.path.removeprefix("/orders/")
        self.respond(200, {"id": key, "item": self.server.orders.get(key)})

    def do_POST(self):
        item = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["item"]
        status = next(self.server.post)
        if status is None:
            return
        if status != 201:
            self.respond(status)
            return
        key = str(uuid4())
        self.server.orders[key] = item
        self.respond(201, {"id": key, "item": item})

    def do_DELETE(self):
        if next(self.server.delete) == 502:
            self.respond(502)
            return
        del self.server.orders[self.path.removeprefix("/orders/")]
        self.respond(204)


class GradeTest(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), Orders)
        self.server.paths = []
        self.server.slow = False
        self.server.post = cycle([201])
        self.server.delete = cycle([204])
        self.initial = {"seed-1": "tea", "seed-2": "coffee", "other": "milk"}
        self.server.orders = self.initial.copy()
        replicas = cycle(["api-a", "api-b"])
        self.server.replica = lambda path: next(replicas)
        self.addCleanup(self.server.server_close)
        Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def check(self, expected, incident=False):
        output = io.StringIO()
        with redirect_stdout(output):
            result = grade.main(incident, self.server.server_port)
        self.assertEqual(expected, result, output.getvalue())
        self.assertEqual(self.initial, self.server.orders)
        return output.getvalue()

    def test_create_and_read_four_orders(self):
        self.assertIn("Зачёт.", self.check(0))
        self.assertEqual(4, self.server.paths.count("/orders"))
        self.assertEqual(8, self.server.paths.count("/orders/seed-1"))
        self.assertEqual(8, self.server.paths.count("/orders/seed-2"))
        self.assertEqual(28, len(self.server.paths))

    def test_incident_only_accepts_mixed_201_and_502(self):
        for statuses in ([201], [502], [201, 502, 503, 502]):
            self.server.post = cycle(statuses)
            self.check(1, incident=True)
        self.server.post = cycle([201, 502])
        self.server.delete = cycle([502, 502, 204])
        self.assertEqual("", self.check(0, incident=True))

    def test_interrupted_post_preserves_completed_results(self):
        self.server.post = iter([None])
        self.assertEqual(self.check(2).splitlines(), [
            "[+] Исходные заказы доступны без ошибок.",
            "[+] Обе реплики обслуживают клиентов.",
            "Проверка не завершена.",
        ])

    def test_disconnect_overrides_failed_criterion(self):
        self.server.replica = lambda path: "api-a"
        self.server.post = iter([201, None])
        self.assertIn("Проверка не завершена.", self.check(2))

    @unittest.skipUnless(sys.platform == "linux", "Linux only")
    def test_deadline_covers_entire_response(self):
        self.server.slow = True
        self.check(2)

    def test_requires_both_replicas_for_each_seed(self):
        self.server.replica = lambda path: "api-a" if path.endswith("seed-1") else "api-b"
        self.assertIn("Нет зачёта.", self.check(1))


if __name__ == "__main__":
    unittest.main()
