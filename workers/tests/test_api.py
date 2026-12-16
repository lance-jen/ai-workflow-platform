"""rag.api: request validation, bearer token, JSON and Markdown answers over real HTTP."""

import asyncio
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from rag.api import BadRequest, authorized, make_handler, parse_request, to_markdown
from rag.models import AskInput, AskResult, Source

TOKEN = "t" * 32


def test_parse_request_defaults_and_limits():
    inp = parse_request(b'{"question": "  etcd backup?  "}')
    assert (inp.question, inp.top_k, inp.hybrid) == ("etcd backup?", 6, False)
    for bad in (b"[]", b"not json", b'{"question": ""}', b'{"question": "q", "top_k": 99}',
                b'{"question": "q", "top_k": true}', b'{"question": "q", "hybrid": "yes"}',
                json.dumps({"question": "x" * 2001}).encode()):
        with pytest.raises(BadRequest):
            parse_request(bad)


def test_parse_form_encoded():
    form = "application/x-www-form-urlencoded; charset=utf-8"
    inp = parse_request('question=%E8%AA%AA+%22hi%22&top_k=3&hybrid=true'.encode(), form)
    assert (inp.question, inp.top_k, inp.hybrid) == ('說 "hi"', 3, True)
    with pytest.raises(BadRequest):
        parse_request(b"top_k=3", form)
    with pytest.raises(BadRequest):
        parse_request(b"question=q&top_k=x", form)


def test_authorized_needs_exact_bearer_token():
    assert authorized(f"Bearer {TOKEN}", TOKEN)
    assert not authorized(None, TOKEN)
    assert not authorized(TOKEN, TOKEN)
    assert not authorized("Bearer wrong", TOKEN)


def test_markdown_lists_sources_only_when_grounded():
    r = AskResult("answer [1]", True, [Source(1, "a.md", "A", 0.712)])
    assert to_markdown(r).splitlines()[-1] == "- [1] `a.md` > A (0.71)"
    assert to_markdown(AskResult("not found", False)) == "not found"


@pytest.fixture
def server():
    seen: list[AskInput] = []

    async def ask(inp: AskInput) -> AskResult:
        seen.append(inp)
        return AskResult(f"echo {inp.question} [1]", True, [Source(1, "a.md", "A", 0.7)], "qwen3-8b", 3, 4)

    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(ask, TOKEN, loop, timeout=5))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", seen
    srv.shutdown()
    loop.call_soon_threadsafe(loop.stop)


def post(url, body, token=TOKEN):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers.get("Content-Type"), r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type"), e.read().decode()


def test_http_json_markdown_and_errors(server):
    base, seen = server
    code, ctype, body = post(f"{base}/v1/ask", {"question": "etcd 備份？", "top_k": 4})
    assert code == 200 and ctype.startswith("application/json")
    data = json.loads(body)
    assert data["answer"] == "echo etcd 備份？ [1]" and data["sources"][0]["path"] == "a.md"
    assert seen[-1].top_k == 4

    req = urllib.request.Request(f"{base}/v1/ask", data=b"question=a%22b", method="POST", headers={
        "Content-Type": "application/x-www-form-urlencoded", "Authorization": f"Bearer {TOKEN}"})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.status == 200 and seen[-1].question == 'a"b'

    code, ctype, body = post(f"{base}/v1/ask?format=markdown", {"question": "q"})
    assert code == 200 and ctype.startswith("text/markdown") and "`a.md`" in body

    assert post(f"{base}/v1/ask", {"question": "q"}, token=None)[0] == 401
    assert post(f"{base}/v1/ask", {"question": "q"}, token="wrong")[0] == 401
    assert post(f"{base}/v1/ask", {"top_k": 1})[0] == 400
    assert post(f"{base}/v1/other", {"question": "q"})[0] == 404
    with urllib.request.urlopen(f"{base}/healthz", timeout=5) as r:
        assert r.status == 200


def test_rewrite_flag_json_and_form():
    assert parse_request(b'{"question": "q", "rewrite": true}').rewrite is True
    form = "application/x-www-form-urlencoded"
    assert parse_request(b"question=q&rewrite=false", form).rewrite is False
    with pytest.raises(BadRequest):
        parse_request(b'{"question": "q", "rewrite": "yes"}')


def test_trace_context_reaches_the_workflow_start(monkeypatch):
    """An incoming W3C traceparent continues into ask(), which runs on another thread's loop."""
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry import trace

    import rag.api as api

    exporter = InMemorySpanExporter()
    tp = TracerProvider()
    tp.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(api, "tracer", tp.get_tracer("test"))
    seen_trace = []

    async def ask(inp: AskInput) -> AskResult:
        seen_trace.append(trace.get_current_span().get_span_context().trace_id)
        return AskResult("ok", True, [], "m", 1, 1)

    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(ask, TOKEN, loop, timeout=5))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
        req = urllib.request.Request(
            f"http://127.0.0.1:{srv.server_port}/v1/ask", data=b'{"question": "q"}', method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}",
                     "traceparent": f"00-{trace_id}-00f067aa0ba902b7-01"})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 200
    finally:
        srv.shutdown()
        loop.call_soon_threadsafe(loop.stop)

    assert seen_trace == [int(trace_id, 16)]
    (span,) = exporter.get_finished_spans()
    assert span.name == "POST /v1/ask" and span.attributes["http.response.status_code"] == 200
    assert format(span.context.trace_id, "032x") == trace_id
