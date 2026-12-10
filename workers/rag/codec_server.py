"""Codec server: lets the Temporal Web UI show decrypted payloads (docs/security.md, "Temporal").

The UI never gets the key. The browser posts the encrypted payloads it is about to show to
POST /decode (and /encode for payloads a user types, such as signal input); this server, which
holds the key, answers with plaintext. Reached only through the loopback Gateway at
https://temporal-codec.aiops.localhost; in a shared deployment it would also check the
caller's identity (an OIDC token the UI forwards) before decrypting.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from google.protobuf import json_format
from temporalio.api.common.v1 import Payloads

from .codec import EncryptionCodec, codec_from_env

log = logging.getLogger("rag.codec_server")
ALLOWED_ORIGIN = os.environ.get("CODEC_ALLOWED_ORIGIN", "https://temporal.aiops.localhost")


def transform(codec: EncryptionCodec, path: str, body: bytes) -> bytes:
    payloads = json_format.Parse(body, Payloads())
    fn = codec.decode if path == "/decode" else codec.encode
    out = Payloads(payloads=asyncio.run(fn(list(payloads.payloads))))
    return json_format.MessageToJson(out).encode()


def make_handler(codec: EncryptionCodec):
    class Handler(BaseHTTPRequestHandler):
        def _cors(self) -> None:
            if self.headers.get("Origin") == ALLOWED_ORIGIN:
                self.send_header("Access-Control-Allow-Origin", ALLOWED_ORIGIN)
                self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers",
                                 "Content-Type, X-Namespace, Authorization")
                self.send_header("Vary", "Origin")

        def do_OPTIONS(self) -> None:  # CORS preflight from the UI
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_GET(self) -> None:
            self.send_response(200 if urlsplit(self.path).path == "/healthz" else 404)
            self.end_headers()

        def do_POST(self) -> None:
            path = urlsplit(self.path).path   # the UI adds ?preserveStorageRefs=true
            if path not in ("/decode", "/encode"):
                self.send_response(404)
                self.end_headers()
                return
            try:
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                out = transform(codec, path, body)
                code = 200
            except Exception as e:  # never echo payload content into logs
                log.warning("codec %s failed: %s", self.path, type(e).__name__)
                out, code = json.dumps({"error": type(e).__name__}).encode(), 400
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, fmt: str, *args) -> None:  # request lines only, no bodies
            log.info("%s %s", self.command, self.path)

    return Handler


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    codec = codec_from_env(local_file=None)
    if codec is None:
        raise SystemExit("TEMPORAL_PAYLOAD_KEYS is not set")
    port = int(os.environ.get("PORT", "8081"))
    log.info("codec server on :%d, active key %s", port, codec.active_key_id)
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(codec)).serve_forever()


if __name__ == "__main__":
    main()
