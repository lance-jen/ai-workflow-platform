"""HTTP API in front of AskWorkflow, for Dify (docs/dify.md).

Dify is the low-code front end and orchestration layer; this API is the only door it has into
the platform. Each request starts one AskWorkflow on Temporal, so the answer keeps everything
the CLI gets: retries, the refusal gate, citations, encrypted history.

  POST /v1/ask   Authorization: Bearer <RAG_API_TOKEN>
                 {"question": "...", "top_k": 6, "hybrid": false, "rewrite": true}
                 or the same fields form-encoded (application/x-www-form-urlencoded), which
                 is what a Dify HTTP Request node should send: Dify encodes form values,
                 while a JSON template breaks on a question that contains a quote.
                 ?format=markdown returns the answer and its sources as Markdown (for an
                 Answer node that shows the body as is); the default is JSON.
  GET  /healthz

Reached only from Dify's SSRF proxy (NetworkPolicy + squid allow-list), and still needs the
token: the network path is not the authorisation. Request bodies are never logged.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import threading
import uuid
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Awaitable, Callable
from urllib.parse import parse_qs, urlsplit

from opentelemetry import context as otel_context
from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind, Status, StatusCode

from . import TASK_QUEUE
from .models import AskInput, AskResult

log = logging.getLogger("rag.api")
tracer = trace.get_tracer("rag.api")

MAX_BODY = 16 * 1024
MAX_QUESTION = 2000
MAX_TOP_K = 12

Ask = Callable[[AskInput], Awaitable[AskResult]]


class BadRequest(ValueError):
    pass


def parse_form(body: bytes) -> dict:
    form = {k: v[-1] for k, v in parse_qs(body.decode("utf-8", "strict"), keep_blank_values=True).items()}
    data: dict = {"question": form.get("question")}
    if "top_k" in form:
        if not form["top_k"].isdigit():
            raise BadRequest("top_k must be an integer")
        data["top_k"] = int(form["top_k"])
    for flag in ("hybrid", "rewrite"):
        if flag in form:
            data[flag] = form[flag].lower() in ("1", "true", "yes", "on")
    return data


def parse_request(body: bytes, content_type: str = "application/json") -> AskInput:
    if content_type.split(";")[0].strip().lower() == "application/x-www-form-urlencoded":
        try:
            data = parse_form(body)
        except UnicodeDecodeError as e:
            raise BadRequest("form is not UTF-8") from e
    else:
        try:
            data = json.loads(body or b"{}")
        except json.JSONDecodeError as e:
            raise BadRequest("body is not JSON") from e
    if not isinstance(data, dict):
        raise BadRequest("body must be a JSON object")
    q = data.get("question")
    if not isinstance(q, str) or not q.strip():
        raise BadRequest("question is required")
    if len(q) > MAX_QUESTION:
        raise BadRequest(f"question is longer than {MAX_QUESTION} characters")
    top_k = data.get("top_k", 6)
    if not isinstance(top_k, int) or isinstance(top_k, bool) or not 1 <= top_k <= MAX_TOP_K:
        raise BadRequest(f"top_k must be an integer from 1 to {MAX_TOP_K}")
    hybrid = data.get("hybrid", False)
    if not isinstance(hybrid, bool):
        raise BadRequest("hybrid must be true or false")
    rewrite = data.get("rewrite", AskInput.rewrite)
    if not isinstance(rewrite, bool):
        raise BadRequest("rewrite must be true or false")
    return AskInput(q.strip(), top_k=top_k, hybrid=hybrid, rewrite=rewrite)


def to_markdown(r: AskResult) -> str:
    if not r.sources:
        return r.answer
    lines = [r.answer, "", "**來源 · Sources**", ""]
    lines += [f"- [{s.ref}] `{s.path}` > {s.heading} ({s.score:.2f})" for s in r.sources]
    return "\n".join(lines)


def authorized(header: str | None, token: str) -> bool:
    if not header or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[len("Bearer "):].strip().encode(), token.encode())


async def _in_context(ctx: otel_context.Context, ask: Ask, inp: AskInput) -> AskResult:
    """Run ask on the event loop thread inside the HTTP request's trace context.

    run_coroutine_threadsafe does not carry contextvars across threads, so without this the
    Temporal client would start the workflow with no parent span and the trace would break."""
    token = otel_context.attach(ctx)
    try:
        return await ask(inp)
    finally:
        otel_context.detach(token)


def make_handler(ask: Ask, token: str, loop: asyncio.AbstractEventLoop, timeout: float = 300):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: str, ctype: str = "application/json") -> int:
            out = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return code

        def _error(self, code: int, msg: str) -> int:
            return self._send(code, json.dumps({"error": msg}))

        def do_GET(self) -> None:
            if urlsplit(self.path).path == "/healthz":
                self._send(200, '{"status":"ok"}')
            else:
                self._error(404, "not found")

        def do_POST(self) -> None:
            url = urlsplit(self.path)
            if url.path != "/v1/ask":
                self._error(404, "not found")
                return
            # Continue the caller's trace when it sends W3C traceparent; start one otherwise.
            parent = propagate.extract({k.lower(): v for k, v in self.headers.items()})
            with tracer.start_as_current_span(
                "POST /v1/ask", context=parent, kind=SpanKind.SERVER,
                attributes={"http.request.method": "POST", "http.route": "/v1/ask"},
            ) as span:
                code = self._ask(url)
                span.set_attribute("http.response.status_code", code)
                if code >= 500:
                    span.set_status(Status(StatusCode.ERROR))

        def _ask(self, url) -> int:
            if not authorized(self.headers.get("Authorization"), token):
                return self._error(401, "missing or wrong bearer token")
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._error(413, "body too large")
            try:
                inp = parse_request(self.rfile.read(length),
                                    self.headers.get("Content-Type") or "application/json")
            except BadRequest as e:
                return self._error(400, str(e))
            try:
                r = asyncio.run_coroutine_threadsafe(
                    _in_context(otel_context.get_current(), ask, inp), loop).result(timeout)
            except Exception as e:  # never echo the question or answer into logs
                log.warning("ask failed: %s", type(e).__name__)
                return self._error(502, f"workflow failed: {type(e).__name__}")
            if parse_qs(url.query).get("format") == ["markdown"]:
                return self._send(200, to_markdown(r), "text/markdown")
            return self._send(200, json.dumps(asdict(r), ensure_ascii=False))

        def log_message(self, fmt: str, *args) -> None:  # request line and status only
            log.info("%s %s %s", self.command, urlsplit(self.path).path, args[1] if len(args) > 1 else "")

    return Handler


def temporal_ask(client) -> Ask:
    from .workflows import AskWorkflow

    async def ask(inp: AskInput) -> AskResult:
        return await client.execute_workflow(
            AskWorkflow.run, inp, id=f"ask-dify-{uuid.uuid4()}", task_queue=TASK_QUEUE)
    return ask


def main() -> None:
    from temporalio.client import Client

    from temporalio.contrib.opentelemetry import TracingInterceptor

    from .codec import codec_from_env, data_converter
    from .telemetry import setup_logging, setup_otel
    from .temporal_tls import tls_config

    setup_logging()
    setup_otel("rag-api", with_metrics=False)
    token = os.environ.get("RAG_API_TOKEN", "").strip()
    if len(token) < 24:
        raise SystemExit("RAG_API_TOKEN is not set (or shorter than 24 characters)")
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    client = asyncio.run_coroutine_threadsafe(Client.connect(
        os.environ.get("TEMPORAL_ADDRESS", "temporal-frontend.temporal.svc:7233"),
        namespace=os.environ.get("TEMPORAL_NAMESPACE", "default"),
        interceptors=[TracingInterceptor()],  # StartWorkflow span; context travels in Temporal headers
        tls=tls_config(default_dir=None) or False,
        data_converter=data_converter(codec_from_env(local_file=None)),
    ), loop).result(60)
    port = int(os.environ.get("PORT", "8082"))
    log.info("rag api on :%d", port)
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(temporal_ask(client), token, loop)).serve_forever()


if __name__ == "__main__":
    main()
