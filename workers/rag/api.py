"""HTTP API in front of AskWorkflow: the only door chat front ends have into the platform.

Each request starts one AskWorkflow on Temporal, so the answer keeps everything the CLI gets:
retries, the refusal gate, citations, encrypted history, and one trace from the caller down.

  POST /v1/ask   Authorization: Bearer <RAG_API_TOKEN>
                 {"question": "...", "top_k": 6, "hybrid": false, "rewrite": true, "model": "notes-rag"}
                 or the same fields form-encoded (application/x-www-form-urlencoded).
                 ?format=markdown returns the answer and its sources as Markdown; default JSON.

  OpenAI-compatible, for Open WebUI (deploy/platform/open-webui) and any OpenAI client:
  GET  /v1/models             one model per knowledge base (MODELS): notes-rag searches the
                              whole index, handbook-rag the company handbook, platform-rag the
                              platform docs and runbooks
  POST /v1/chat/completions   the last user message is the question (single turn: retrieval
                              does not use earlier turns); "stream": true gets Server-Sent
                              Events with keep-alive comments while the workflow runs, then
                              the whole answer in one chunk.
  GET  /healthz

Reached only from Open WebUI (NetworkPolicy), and still needs the token: the network path is
not the authorisation. Request bodies are never logged.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import threading
import time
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
MODEL_ID = "notes-rag"  # default
# Model name -> knowledge-base scope (AskInput.scope: path prefixes; [] = the whole index).
# A scoped assistant cannot be outranked by unrelated documents: on the golden set, generic study
# notes on incidents and security outranked the company handbook (docs/rag.md, 2026-12-17).
MODELS: dict[str, list[str]] = {
    "notes-rag": [],
    "handbook-rag": ["handbook/"],
    "platform-rag": ["platform-docs/", "runbooks/"],
}
# Knowledge-base routing for the whole-index model (AskInput.route): "", "filter" or "boost".
# Set by the Deployment (deploy/apps/rag-worker/rag-api.yaml) from the eval result in docs/rag.md.
ROUTE = os.environ.get("RAG_ROUTE", "")
KEEPALIVE = 10.0  # seconds between SSE comments while the workflow runs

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
    if "model" in form:
        data["model"] = form["model"]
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
    return validate(data)


def validate(data: dict) -> AskInput:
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
    model = data.get("model", MODEL_ID)
    if model not in MODELS:
        raise BadRequest(f"unknown model; this API serves {', '.join(MODELS)}")
    scope = list(MODELS[model])
    return AskInput(q.strip(), top_k=top_k, hybrid=hybrid, rewrite=rewrite, scope=scope,
                    route="" if scope else ROUTE)


def _text(content) -> str:
    """OpenAI message content: a string, or a list of parts of which only text parts count."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content
                         if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str))
    return ""


def parse_chat(body: bytes) -> tuple[AskInput, bool, str]:
    """An OpenAI chat request -> (question, stream, model). Only the last user message is used."""
    try:
        data = json.loads(body or b"{}")
    except json.JSONDecodeError as e:
        raise BadRequest("body is not JSON") from e
    if not isinstance(data, dict):
        raise BadRequest("body must be a JSON object")
    model = data.get("model", MODEL_ID)
    messages = data.get("messages")
    if not isinstance(messages, list):
        raise BadRequest("messages must be a list")
    users = [m for m in messages if isinstance(m, dict) and m.get("role") == "user"]
    if not users:
        raise BadRequest("no user message")
    inp = validate({"question": _text(users[-1].get("content")), "model": model})
    return inp, data.get("stream") is True, model


def completion(r: AskResult, cid: str, created: int, model: str = MODEL_ID) -> dict:
    return {"id": cid, "object": "chat.completion", "created": created, "model": model,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": to_markdown(r)}}],
            "usage": {"prompt_tokens": r.input_tokens, "completion_tokens": r.output_tokens,
                      "total_tokens": r.input_tokens + r.output_tokens}}


def chunk(cid: str, created: int, delta: dict, finish: str | None = None, model: str = MODEL_ID) -> bytes:
    body = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return f"data: {json.dumps(body, ensure_ascii=False)}\n\n".encode()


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
            path = urlsplit(self.path).path
            if path == "/healthz":
                self._send(200, '{"status":"ok"}')
            elif path == "/v1/models":
                if not authorized(self.headers.get("Authorization"), token):
                    self._error(401, "missing or wrong bearer token")
                    return
                self._send(200, json.dumps({"object": "list", "data": [
                    {"id": m, "object": "model", "created": 0, "owned_by": "aiops"} for m in MODELS]}))
            else:
                self._error(404, "not found")

        def do_POST(self) -> None:
            url = urlsplit(self.path)
            route = {"/v1/ask": self._ask, "/v1/chat/completions": self._chat}.get(url.path)
            if route is None:
                self._error(404, "not found")
                return
            # Continue the caller's trace when it sends W3C traceparent; start one otherwise.
            parent = propagate.extract({k.lower(): v for k, v in self.headers.items()})
            with tracer.start_as_current_span(
                f"POST {url.path}", context=parent, kind=SpanKind.SERVER,
                attributes={"http.request.method": "POST", "http.route": url.path},
            ) as span:
                code = route(url)
                span.set_attribute("http.response.status_code", code)
                if code >= 500:
                    span.set_status(Status(StatusCode.ERROR))

        def _body(self) -> bytes | int:
            """The request body, or the status code of the error already sent."""
            if not authorized(self.headers.get("Authorization"), token):
                return self._error(401, "missing or wrong bearer token")
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._error(413, "body too large")
            return self.rfile.read(length)

        def _start(self, inp: AskInput):
            return asyncio.run_coroutine_threadsafe(
                _in_context(otel_context.get_current(), ask, inp), loop)

        def _ask(self, url) -> int:
            body = self._body()
            if isinstance(body, int):
                return body
            try:
                inp = parse_request(body, self.headers.get("Content-Type") or "application/json")
            except BadRequest as e:
                return self._error(400, str(e))
            try:
                r = self._start(inp).result(timeout)
            except Exception as e:  # never echo the question or answer into logs
                log.warning("ask failed: %s", type(e).__name__)
                return self._error(502, f"workflow failed: {type(e).__name__}")
            if parse_qs(url.query).get("format") == ["markdown"]:
                return self._send(200, to_markdown(r), "text/markdown")
            return self._send(200, json.dumps(asdict(r), ensure_ascii=False))

        def _chat(self, url) -> int:
            body = self._body()
            if isinstance(body, int):
                return body
            try:
                inp, stream, model = parse_chat(body)
            except BadRequest as e:
                return self._error(400, str(e))
            cid, created = f"chatcmpl-{uuid.uuid4().hex}", int(time.time())
            fut = self._start(inp)
            if not stream:
                try:
                    r = fut.result(timeout)
                except Exception as e:
                    log.warning("chat failed: %s", type(e).__name__)
                    return self._error(502, f"workflow failed: {type(e).__name__}")
                return self._send(200, json.dumps(completion(r, cid, created, model), ensure_ascii=False))
            # SSE over HTTP/1.0: no Content-Length, the connection closes after [DONE].
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            deadline, code = time.monotonic() + timeout, 200
            try:
                while True:
                    try:
                        r = fut.result(min(KEEPALIVE, max(0.0, deadline - time.monotonic())))
                        text = to_markdown(r)
                        break
                    except TimeoutError:
                        if time.monotonic() >= deadline:
                            fut.cancel()
                            raise
                        self.wfile.write(b": keep-alive\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return 499  # the client went away; the workflow still finishes on its own
            except Exception as e:
                log.warning("chat failed: %s", type(e).__name__)
                text, code = f"workflow failed: {type(e).__name__}", 502
            try:
                self.wfile.write(chunk(cid, created, {"role": "assistant", "content": text}, model=model))
                self.wfile.write(chunk(cid, created, {}, "stop", model=model))
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return 499
            return code

        def log_message(self, fmt: str, *args) -> None:  # request line and status only
            log.info("%s %s %s", self.command, urlsplit(self.path).path, args[1] if len(args) > 1 else "")

    return Handler


def temporal_ask(client) -> Ask:
    from .workflows import AskWorkflow

    async def ask(inp: AskInput) -> AskResult:
        return await client.execute_workflow(
            AskWorkflow.run, inp, id=f"ask-api-{uuid.uuid4()}", task_queue=TASK_QUEUE)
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
