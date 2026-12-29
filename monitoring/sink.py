"""A small in-memory record of the lab's local Alertmanager notifications."""
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
import json

EVENTS = deque(maxlen=100)


class Receiver(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/events":
            return self.send_error(404)
        body = json.dumps(list(EVENTS)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/alerts":
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 65536:
                return self.send_error(413)
            alerts = json.loads(self.rfile.read(size))["alerts"]
            items = [
                {"name": a["labels"]["alertname"], "component": a["labels"].get("component"),
                 "status": a["status"], "start": a["startsAt"]}
                for a in alerts
            ]
        except (ValueError, KeyError, TypeError):
            return self.send_error(400)
        EVENTS.extend(items)
        self.send_response(204)
        self.end_headers()


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8080), Receiver).serve_forever()
