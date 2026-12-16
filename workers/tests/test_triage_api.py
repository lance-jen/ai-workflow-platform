"""triage-api: webhook parsing, auth and the approval form (triage/api.py)."""
import asyncio
import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from triage.api import alerts_from_webhook, make_handler, render_run, workflow_id
from triage.models import Alert, Approval

TOKEN, KEY = "w" * 30, "k" * 30
PAYLOAD = {"version": "4", "status": "firing", "alerts": [
    {"status": "firing", "fingerprint": "9f86d081884c7d65", "startsAt": "2026-12-16T12:00:00.123Z",
     "labels": {"alertname": "ShopApiUnavailable", "namespace": "apps", "deployment": "shop-api", "aiops_triage": "true"},
     "annotations": {"summary": "down"}},
    {"status": "firing", "fingerprint": "aaaa", "startsAt": "2026-12-16T12:00:00Z", "labels": {"alertname": "Other"}},
]}


class FakeBackend:
    def __init__(self):
        self.started, self.resolved, self.decisions = [], [], []

    async def start(self, a: Alert) -> str:
        self.started.append(a)
        return "started"

    async def resolve(self, a: Alert) -> str:
        self.resolved.append(a)
        return "signalled"

    async def runs(self):
        return [{"id": "triage-9f86-20261216", "status": "RUNNING", "start": "now"}]

    async def status(self, run_id):
        return {"state": "awaiting_approval", "alert": {"name": "ShopApiUnavailable"},
                "target": {"namespace": "apps", "deployment": "shop-api"},
                "diagnosis": {"action": "restart_deployment", "confidence": "high", "summary": "<script>x</script>",
                              "root_cause": "r", "action_reason": "a", "evidence": ["events"], "overridden": ""},
                "policy": {"allowed": True, "reasons": []}, "timeline": [], "evidence": [], "report": ""}

    async def decide(self, run_id, approval: Approval):
        self.decisions.append((run_id, approval))


@pytest.fixture
def servers():
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    b = FakeBackend()
    hook = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(b, loop, webhook_token=TOKEN))
    ui = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(b, loop, approver_key=KEY, role="ui"))
    for s in (hook, ui):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    yield b, hook.server_address[1], ui.server_address[1]
    hook.shutdown(), ui.shutdown()
    loop.call_soon_threadsafe(loop.stop)


def req(port, method, path, body=b"", headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    return r.status, r.read().decode(), dict(r.getheaders())


def test_only_labelled_alerts_are_triaged():
    alerts = alerts_from_webhook(json.dumps(PAYLOAD).encode())
    assert [a.name for a in alerts] == ["ShopApiUnavailable"]
    assert workflow_id(alerts[0].fingerprint, alerts[0].starts_at) == "triage-9f86d081884c7d65-20261216120000123"


def test_webhook_needs_the_token(servers):
    b, hook, _ = servers
    assert req(hook, "POST", "/v1/alertmanager", json.dumps(PAYLOAD).encode())[0] == 401
    st, body, _ = req(hook, "POST", "/v1/alertmanager", json.dumps(PAYLOAD).encode(), {"Authorization": f"Bearer {TOKEN}"})
    assert st == 200 and len(b.started) == 1 and "started" in body


def test_resolved_alert_signals_instead_of_starting(servers):
    b, hook, _ = servers
    p = json.loads(json.dumps(PAYLOAD))
    p["alerts"][0]["status"] = "resolved"
    req(hook, "POST", "/v1/alertmanager", json.dumps(p).encode(), {"Authorization": f"Bearer {TOKEN}"})
    assert len(b.resolved) == 1 and b.started == []


def test_webhook_port_serves_no_ui(servers):
    _, hook, _ = servers
    assert req(hook, "GET", "/")[0] == 404


def test_approval_needs_the_approver_key(servers):
    b, _, ui = servers
    path = "/runs/triage-9f86d081884c7d65-20261216120000123/decision"
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    assert req(ui, "POST", path, b"decision=approve&by=lance&key=" + TOKEN.encode(), form)[0] == 403
    st, _, h = req(ui, "POST", path, b"decision=approve&by=lance&key=" + KEY.encode(), form)
    assert st == 303 and b.decisions[0][1] == Approval(True, "lance", "")


def test_page_escapes_untrusted_text_and_sets_csp(servers):
    _, _, ui = servers
    st, body, h = req(ui, "GET", "/runs/triage-9f86d081884c7d65-20261216120000123")
    assert st == 200 and "<script>" not in body and "&lt;script&gt;" in body
    assert "default-src 'none'" in h["Content-Security-Policy"]
    assert "Approve restart_deployment" in body


def test_render_run_without_diagnosis():
    assert "Timeline" in render_run("triage-1-12345678", {"state": "investigating", "timeline": ["x"]})
