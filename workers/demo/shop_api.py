"""shop-api: a tiny service to break on purpose (scripts/chaos.sh).

  GET  /api/orders      the "business" endpoint (fails at the configured error rate)
  GET  /healthz         readiness; 503 once the process is "stuck"
  GET  /metrics         shop_http_requests_total{code}, Prometheus text format (port 9090)
  POST /chaos/<name>    errors?rate=0.3 | stuck | leak | crash | reset   (from inside the Pod only)

A built-in client calls /api/orders twice a second so error-rate alerts have traffic.
Chaos state lives in memory, except "crash", which writes a marker to an emptyDir: it survives
container restarts (CrashLoopBackOff) but not a new Pod.
"""
from __future__ import annotations

import logging
import os
import random
import threading
import time
import urllib.request
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

log = logging.getLogger("shop-api")
STATE = Path(os.environ.get("SHOP_STATE_DIR", "/state"))
CRASH_MARK = STATE / "crash"


class Chaos:
    def __init__(self) -> None:
        self.error_rate = float(os.environ.get("SHOP_ERROR_RATE", "0"))
        self.stuck = False
        self.leak: list[bytes] = []
        self.leaking = False
        self.lock = threading.Lock()
        self.requests: Counter[str] = Counter()

    def count(self, code: int) -> None:
        with self.lock:
            self.requests[str(code)] += 1


chaos = Chaos()


def metrics() -> str:
    lines = ["# HELP shop_http_requests_total Requests to /api/orders by status code.",
             "# TYPE shop_http_requests_total counter"]
    with chaos.lock:
        for code, n in sorted(chaos.requests.items()):
            lines.append(f'shop_http_requests_total{{code="{code}"}} {n}')
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: str, ctype: str = "application/json") -> None:
        out = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/healthz":
            return self._send(503 if chaos.stuck else 200, '{"stuck": true}' if chaos.stuck else '{"status":"ok"}')
        if path == "/metrics":
            return self._send(200, metrics(), "text/plain; version=0.0.4")
        if path == "/api/orders":
            if chaos.stuck:
                code = 503
                log.error("GET /api/orders 503: all 8 request workers blocked on lock 'orders-cache' for over "
                          "60s (deadlock); dependencies healthy: db OK, inventory OK")
            elif random.random() < chaos.error_rate:
                code = 500
                log.error("GET /api/orders 500: upstream payment-service returned malformed response")
            else:
                code = 200
            chaos.count(code)
            return self._send(code, '{"orders": []}' if code == 200 else '{"error": "internal"}')
        self._send(404, '{"error":"not found"}')

    def do_POST(self) -> None:
        url = urlsplit(self.path)
        if not url.path.startswith("/chaos/") or self.client_address[0] != "127.0.0.1":
            return self._send(404, '{"error":"not found"}')
        name = url.path.split("/")[-1]
        if name == "errors":
            chaos.error_rate = float(parse_qs(url.query).get("rate", ["0.3"])[0])
        elif name == "stuck":
            chaos.stuck = True
            log.error("deadlock detected: request workers waiting on lock 'orders-cache' held by a "
                      "thread that will never release it; the process cannot recover by itself")
        elif name == "leak":
            chaos.leaking = True
        elif name == "crash":
            CRASH_MARK.write_text("1")
            threading.Timer(0.5, lambda: os._exit(1)).start()
        elif name == "reset":
            chaos.error_rate, chaos.stuck, chaos.leaking, chaos.leak = 0.0, False, False, []
            CRASH_MARK.unlink(missing_ok=True)
        else:
            return self._send(400, '{"error":"unknown scenario"}')
        log.warning("chaos: %s", name)
        self._send(200, f'{{"chaos": "{name}"}}')

    def log_message(self, fmt: str, *args) -> None:
        pass


def leaker() -> None:
    while True:
        if chaos.leaking:
            chaos.leak.append(b"x" * 8 * 1024 * 1024)   # 8 MiB/s until the OOM killer stops it
            log.warning("cache size %d MiB", len(chaos.leak) * 8)
        time.sleep(1)


def client(port: int) -> None:
    time.sleep(3)
    while True:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/orders", timeout=2).read()
        except Exception:  # noqa: BLE001 - errors are the point
            pass
        time.sleep(0.5)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if CRASH_MARK.exists():
        log.critical("config check failed: SHOP_DB_URL is malformed (marker %s); exiting", CRASH_MARK)
        raise SystemExit(1)
    port = int(os.environ.get("PORT", "8080"))
    for target in (leaker, lambda: client(port)):
        threading.Thread(target=target, daemon=True).start()
    metrics_srv = ThreadingHTTPServer(("0.0.0.0", 9090), Handler)
    threading.Thread(target=metrics_srv.serve_forever, daemon=True).start()
    log.info("shop-api on :%d, metrics on :9090", port)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
