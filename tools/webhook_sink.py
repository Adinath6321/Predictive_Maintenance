"""Tiny local webhook receiver for testing alerts:  python tools/webhook_sink.py
Then set ALERT_WEBHOOK_URL=http://127.0.0.1:9000/alert in .env and restart the app."""
import json
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

LOG = Path(__file__).resolve().parents[1] / "logs" / "webhook_received.jsonl"


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        LOG.parent.mkdir(exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(body.decode("utf-8") + "\n")
        try:
            text = json.loads(body).get("text", "")
        except ValueError:
            text = body[:100]
        print(f"[{datetime.now():%H:%M:%S}] WEBHOOK RECEIVED: {text}", flush=True)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9000
    print(f"Webhook sink listening on http://0.0.0.0:{port}/alert")
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()
