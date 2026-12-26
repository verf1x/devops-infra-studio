import json
import os
import re
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import psycopg
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest

REPLICA = os.environ["REPLICA"]
CREATED = Counter("orders_created", "Orders created", ["replica"]).labels(REPLICA)


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=2)


def initialize():
    with connect() as db:
        # Both replicas may start together. Seed only when creating the table.
        db.execute("SELECT pg_advisory_xact_lock(1)")
        if db.execute("SELECT to_regclass('orders')").fetchone()[0] is None:
            db.execute("CREATE TABLE orders (id text PRIMARY KEY, item text NOT NULL)")
            db.execute("INSERT INTO orders VALUES ('seed-1', 'tea'), ('seed-2', 'coffee')")


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, body=b"", content_type="application/json"):
        self.send_response(status)
        self.send_header("X-Replica", REPLICA)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/metrics":
            return self.respond(200, generate_latest(), CONTENT_TYPE_LATEST)
        self.dispatch()

    def do_POST(self):
        self.dispatch()

    def do_DELETE(self):
        self.dispatch()

    def dispatch(self):
        try:
            if self.command == "GET" and self.path == "/health":
                with connect() as db:
                    db.execute("SELECT id, item FROM orders LIMIT 0")
                return self.respond(200, b"{}")
            if self.command == "POST" and self.path == "/orders":
                return self.create()
            match = re.fullmatch(r"/orders/([a-z0-9-]+)", self.path)
            if match and self.command in ("GET", "DELETE"):
                return self.order(match[1])
            self.respond(404)
        except psycopg.Error:
            self.respond(503)

    def create(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                return self.respond(400)
            item = json.loads(self.rfile.read(size))["item"]
            if not isinstance(item, str) or not item.strip() or "\0" in item:
                return self.respond(400)
            item.encode()
        except (ValueError, KeyError, TypeError, RecursionError):
            return self.respond(400)
        order_id = str(uuid.uuid4())
        with connect() as db:
            db.execute("INSERT INTO orders VALUES (%s, %s)", (order_id, item))
        CREATED.inc()
        self.respond(201, json.dumps({"id": order_id, "item": item}).encode())

    def order(self, order_id):
        delete = self.command == "DELETE"
        query = ("DELETE FROM orders WHERE id = %s RETURNING item" if delete
                 else "SELECT item FROM orders WHERE id = %s")
        with connect() as db:
            row = db.execute(query, (order_id,)).fetchone()
        if row is None:
            return self.respond(404)
        if delete:
            return self.respond(204)
        self.respond(200, json.dumps({"id": order_id, "item": row[0]}).encode())


if __name__ == "__main__":
    initialize()
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
