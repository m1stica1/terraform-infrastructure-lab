"""Read-only order summary served by every replica."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock


def fetch_orders():
    # Keep database credentials out of the image, command line and container env.
    import psycopg2
    try:
        connection = psycopg2.connect(
            host=os.environ.get("DB_HOST", "db"),
            dbname=os.environ.get("DB_NAME", "orders"),
            user=os.environ.get("DB_USER", "reader"),
            password=Path("/run/til/reader").read_text(encoding="ascii").strip(),
            connect_timeout=2,
            options="-c statement_timeout=1000 -c default_transaction_read_only=on",
        )
        try:
            with connection.cursor() as cur:
                cur.execute("SELECT count(*), coalesce(sum(amount_cents), 0) FROM public.orders")
                return cur.fetchone()
        finally:
            connection.close()
    except (OSError, psycopg2.Error):
        # No raw libpq errors, connection parameters or filesystem details in logs.
        return None


def summary(instance, environment, orders):
    count, total = orders if orders is not None else (None, None)
    return {
        "instance": instance, "environment": environment,
        "orders": count, "total_cents": total,
        "status": "ok" if orders is not None else "unavailable",
    }


def label(value):
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def metrics(data, requests):
    labels = f'{{instance_id="{label(data["instance"])}",environment="{label(data["environment"])}"}}'
    ok = data["status"] == "ok"
    values = [
        ("til_db_up", "gauge", "Last order summary query succeeded.", int(ok)),
        ("til_http_requests_total", "counter", "Root and health requests since startup.", requests),
    ]
    if ok:
        values.extend([
            ("til_orders", "gauge", "Orders visible to the reader.", data["orders"]),
            ("til_order_total_cents", "gauge", "Sum of all order amounts in cents.", data["total_cents"]),
        ])
    return "".join(f"# HELP {name} {help_text}\n# TYPE {name} {kind}\n{name}{labels} {value}\n"
                   for name, kind, help_text, value in values)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.partition("?")[0]
        if path not in ("/", "/healthz", "/metrics"):
            self.send_error(404)
            return
        data = summary(os.environ["INSTANCE"], os.environ["ENVIRONMENT"], fetch_orders())
        with self.server.lock:
            if path != "/metrics":
                self.server.requests += 1
            count = self.server.requests
        if path == "/metrics":
            body = metrics(data, count).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        else:
            body = json.dumps(data).encode()
            self.send_response(200 if data["status"] == "ok" else 503)
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        # Avoid recording URL parameters from client requests.
        pass


def make_server(address=("", 8080)):
    server = ThreadingHTTPServer(address, Handler)
    server.requests = 0
    server.lock = Lock()
    return server


if __name__ == "__main__":
    with make_server() as httpd:
        httpd.serve_forever()
