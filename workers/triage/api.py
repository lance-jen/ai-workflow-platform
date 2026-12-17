"""triage-api: Alertmanager webhook in, approval page out (docs/triage-agent.md §3, §7).

Two listeners, so NetworkPolicy can tell them apart:
  :8080  POST /v1/alertmanager   Authorization: Bearer <TRIAGE_WEBHOOK_TOKEN>   (Alertmanager only)
  :8090  GET  /                  recent runs                                   (Gateway only)
         GET  /runs/<id>         evidence, diagnosis, policy, proposed action, report
         POST /runs/<id>/decision  decision=approve|reject&key=<personal approver key>&comment=...
  both   GET  /healthz

Approvers are files in TRIAGE_APPROVERS_DIR (Secret triage-approvers): file name = approver, file
content = that person's key. The approver recorded in the workflow is the one whose key matched,
so the name cannot be typed in or spoofed; adding or revoking someone is a Secret change, read
on every decision (no restart). Approver keys are separate from the webhook token: whoever can
send alerts cannot approve. No cookies or sessions exist, so a cross-site form post cannot act
without the key (no CSRF surface).
Everything shown on the page comes from logs and events, so it is HTML-escaped and the page
sends a strict Content-Security-Policy (no scripts at all).
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import re
import threading
from dataclasses import dataclass
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Protocol
from urllib.parse import parse_qs, urlsplit

from . import READ_QUEUE
from .models import Alert, Approval, TriageInput

log = logging.getLogger("triage.api")
MAX_BODY = 256 * 1024
RUN_ID = re.compile(r"^triage-[0-9a-f]{1,32}-\d{8,20}$")
CSP = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
APPROVERS_DIR = "/etc/triage/approvers"
APPROVER_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
MIN_KEY = 24


def load_approvers(directory: str) -> dict[str, str]:
    """name -> key from a mounted Secret directory. Kubelet's ..data symlinks and bad names are skipped;
    keys shorter than MIN_KEY are ignored so a placeholder can never approve."""
    out: dict[str, str] = {}
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return out
    for name in names:
        if not APPROVER_NAME.match(name):
            continue
        try:
            with open(os.path.join(directory, name), encoding="utf-8") as f:
                key = f.read().strip()
        except OSError:
            continue
        if len(key) >= MIN_KEY:
            out[name] = key
    return out


def identify(key: str, approvers: dict[str, str]) -> str | None:
    """The approver whose key this is. Compares against every key so timing does not reveal which one."""
    found = None
    for name, k in approvers.items():
        if hmac.compare_digest(key.encode(), k.encode()):
            found = name
    return found


def workflow_id(fingerprint: str, starts_at: str) -> str:
    return f"triage-{re.sub(r'[^0-9a-f]', '', fingerprint.lower())[:32]}-{re.sub(r'[^0-9]', '', starts_at)[:20]}"


def alerts_from_webhook(body: bytes) -> list[Alert]:
    """Alerts labelled aiops_triage="true" from an Alertmanager webhook payload (version 4)."""
    data = json.loads(body or b"{}")
    out = []
    for a in data.get("alerts", []) if isinstance(data, dict) else []:
        labels = {str(k): str(v) for k, v in (a.get("labels") or {}).items()}
        if labels.get("aiops_triage") != "true" or not a.get("fingerprint") or not a.get("startsAt"):
            continue
        out.append(Alert(name=labels.get("alertname", "unknown"), fingerprint=str(a["fingerprint"]),
                         starts_at=str(a["startsAt"]), status=str(a.get("status", "firing")), labels=labels,
                         annotations={str(k): str(v)[:500] for k, v in (a.get("annotations") or {}).items()}))
    return out


def bearer_ok(header: str | None, token: str) -> bool:
    return bool(header and header.startswith("Bearer ")
                and hmac.compare_digest(header[7:].strip().encode(), token.encode()))


class Backend(Protocol):
    async def start(self, alert: Alert) -> str: ...
    async def resolve(self, alert: Alert) -> str: ...
    async def runs(self) -> list[dict]: ...
    async def status(self, run_id: str) -> dict: ...
    async def decide(self, run_id: str, approval: Approval) -> None: ...


@dataclass
class TemporalBackend:
    client: object
    notify: bool = False      # TRIAGE_NOTIFY=slack: the workflow posts an approval card to Slack

    async def start(self, alert: Alert) -> str:
        from temporalio.common import WorkflowIDReusePolicy
        from temporalio.exceptions import WorkflowAlreadyStartedError
        wid = workflow_id(alert.fingerprint, alert.starts_at)
        try:
            await self.client.start_workflow(
                "TriageWorkflow", TriageInput(alert, notify=self.notify), id=wid, task_queue=READ_QUEUE,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE)
            return "started"
        except WorkflowAlreadyStartedError:
            return "duplicate"   # Alertmanager re-sends firing alerts; one workflow per alert

    async def resolve(self, alert: Alert) -> str:
        from temporalio.service import RPCError
        try:
            await self.client.get_workflow_handle(workflow_id(alert.fingerprint, alert.starts_at)).signal("alert_resolved")
            return "signalled"
        except RPCError:
            return "no running workflow"

    async def runs(self) -> list[dict]:
        out = []
        async for w in self.client.list_workflows('WorkflowType="TriageWorkflow"', limit=25):
            out.append({"id": w.id, "status": w.status.name if w.status else "?",
                        "start": w.start_time.strftime("%Y-%m-%d %H:%M:%S") if w.start_time else ""})
            if len(out) >= 25:
                break
        return out

    async def status(self, run_id: str) -> dict:
        return await self.client.get_workflow_handle(run_id).query("status")

    async def decide(self, run_id: str, approval: Approval) -> None:
        await self.client.get_workflow_handle(run_id).signal("approve", approval)


def page(title: str, body: str) -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{escape(title)}</title><style>
body{{font:14px/1.5 system-ui,sans-serif;max-width:1000px;margin:2em auto;padding:0 1em;color:#222}}
pre{{background:#f4f4f4;padding:.8em;overflow:auto;white-space:pre-wrap}} table{{border-collapse:collapse}}
td,th{{border:1px solid #ddd;padding:.3em .6em;text-align:left}} .tag{{padding:.1em .5em;border-radius:4px;background:#eee}}
.deny{{color:#a00}} .ok{{color:#070}} form{{background:#fffbe6;padding:1em;border:1px solid #e6d58a}}
</style></head><body>{body}</body></html>"""


def render_runs(runs: list[dict]) -> str:
    rows = "".join(f'<tr><td><a href="/runs/{escape(r["id"])}">{escape(r["id"])}</a></td>'
                   f'<td>{escape(r["status"])}</td><td>{escape(r["start"])}</td></tr>' for r in runs)
    return page("Triage runs", "<h1>Alert triage runs</h1><table><tr><th>Run</th><th>Status</th><th>Started</th></tr>"
                + (rows or '<tr><td colspan="3">No runs yet.</td></tr>') + "</table>")


def render_run(run_id: str, s: dict) -> str:
    e = lambda v: escape(str(v if v is not None else ""))  # noqa: E731
    a, d, p, t = s.get("alert") or {}, s.get("diagnosis"), s.get("policy"), s.get("target") or {}
    h = [f'<p><a href="/">← all runs</a></p><h1>{e(a.get("name"))}</h1>',
         f'<p>Run <code>{e(run_id)}</code> · state <span class="tag">{e(s.get("state"))}</span> · '
         f'target <code>{e(t.get("namespace"))}/{e(t.get("deployment"))}</code>'
         + (f' pod <code>{e(t.get("pod"))}</code>' if t.get("pod") else "") + "</p>"]
    if d:
        h.append(f'<h2>Proposed action: <code>{e(d["action"])}</code> ({e(d["confidence"])})</h2>'
                 f'<p>{e(d["summary"])}</p><p><b>Probable cause (hypothesis):</b> {e(d["root_cause"])}</p>'
                 f'<p><b>Why this action:</b> {e(d["action_reason"])}</p>'
                 + (f'<p class="deny"><b>Guardrail:</b> {e(d["overridden"])}</p>' if d.get("overridden") else "")
                 + f'<p><b>Evidence cited:</b> {", ".join("<code>" + e(x) + "</code>" for x in d["evidence"]) or "none"}</p>')
    if p:
        h.append('<p class="ok"><b>Policy:</b> allowed</p>' if p["allowed"] else
                 '<p class="deny"><b>Policy denied:</b></p><ul>' + "".join(f"<li>{e(r)}</li>" for r in p["reasons"]) + "</ul>")
    if s.get("state") == "awaiting_approval":
        h.append(f'<form method="post" action="/runs/{e(run_id)}/decision"><b>Decision</b><br>'
                 '<label>Your approver key <input name="key" type="password" required autocomplete="off"></label><br>'
                 '<label>Comment <input name="comment" maxlength="200" size="60"></label><br><br>'
                 f'<button name="decision" value="approve">Approve {e(d["action"] if d else "")}</button> '
                 '<button name="decision" value="reject">Reject</button></form>')
    if s.get("report"):
        h.append(f'<h2>Report draft</h2><pre>{e(s["report"])}</pre>')
    else:
        h.append("<h2>Timeline</h2><ul>" + "".join(f"<li>{e(x)}</li>" for x in s.get("timeline", [])) + "</ul>")
        for ev in s.get("evidence", []):
            h.append(f'<h3><code>{e(ev["id"])}</code> — {e(ev["source"])}</h3><pre>{e(ev["text"])}</pre>')
    return page(f"Triage {a.get('name', '')}", "".join(h))


def make_handler(backend: Backend, loop: asyncio.AbstractEventLoop, *, webhook_token: str = "",
                 approvers_dir: str = APPROVERS_DIR, role: str = "webhook"):
    def run(coro, timeout: float = 30):
        return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: str, ctype: str = "application/json", extra: dict | None = None) -> None:
            out = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(out)))
            if ctype == "text/html":
                self.send_header("Content-Security-Policy", CSP)
                self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(out)

        def _body(self) -> bytes | None:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                self._send(413, '{"error":"body too large"}')
                return None
            return self.rfile.read(n)

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/healthz":
                return self._send(200, '{"status":"ok"}')
            if role != "ui":
                return self._send(404, '{"error":"not found"}')
            if path == "/":
                return self._send(200, render_runs(run(backend.runs())), "text/html")
            m = re.fullmatch(r"/runs/([\w-]+)", path)
            if m and RUN_ID.match(m.group(1)):
                try:
                    return self._send(200, render_run(m.group(1), run(backend.status(m.group(1)))), "text/html")
                except Exception as exc:  # noqa: BLE001 - unknown id, workflow not queryable
                    return self._send(404, page("Not found", f"<p>No such run ({escape(type(exc).__name__)}).</p>"), "text/html")
            self._send(404, '{"error":"not found"}')

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            if role == "webhook" and path == "/v1/alertmanager":
                return self._webhook()
            m = re.fullmatch(r"/runs/([\w-]+)/decision", path)
            if role == "ui" and m and RUN_ID.match(m.group(1)):
                return self._decision(m.group(1))
            self._send(404, '{"error":"not found"}')

        def _webhook(self) -> None:
            if not bearer_ok(self.headers.get("Authorization"), webhook_token):
                return self._send(401, '{"error":"missing or wrong bearer token"}')
            body = self._body()
            if body is None:
                return
            try:
                alerts = alerts_from_webhook(body)
            except (json.JSONDecodeError, UnicodeDecodeError):
                return self._send(400, '{"error":"body is not JSON"}')
            results = {}
            for a in alerts:
                op = backend.resolve(a) if a.status == "resolved" else backend.start(a)
                results[workflow_id(a.fingerprint, a.starts_at)] = run(op)
            log.info("webhook: %s", results)
            self._send(200, json.dumps({"handled": results}))

        def _decision(self, run_id: str) -> None:
            body = self._body()
            if body is None:
                return
            form = {k: v[-1] for k, v in parse_qs(body.decode("utf-8", "replace")).items()}
            by = identify(form.get("key", "").strip(), load_approvers(approvers_dir))
            if by is None:
                log.warning("decision on %s refused: unknown approver key", run_id)
                return self._send(403, page("Forbidden", "<p>Unknown approver key.</p>"), "text/html")
            if form.get("decision") not in ("approve", "reject"):
                return self._send(400, page("Bad request", "<p>A decision is required.</p>"), "text/html")
            run(backend.decide(run_id, Approval(form["decision"] == "approve", by, form.get("comment", "")[:200])))
            log.info("decision %s on %s by %s", form["decision"], run_id, by)
            self._send(303, "", "text/plain", {"Location": f"/runs/{run_id}"})

        def log_message(self, fmt: str, *args) -> None:
            log.info("%s %s %s", self.command, urlsplit(self.path).path, args[1] if len(args) > 1 else "")

    return Handler


def main() -> None:
    from temporalio.client import Client
    from temporalio.contrib.opentelemetry import TracingInterceptor

    from rag.codec import codec_from_env, data_converter
    from rag.telemetry import setup_logging, setup_otel
    from rag.temporal_tls import tls_config

    setup_logging()
    setup_otel("triage-api", with_metrics=False)
    webhook = os.environ.get("TRIAGE_WEBHOOK_TOKEN", "").strip()
    approvers_dir = os.environ.get("TRIAGE_APPROVERS_DIR", APPROVERS_DIR)
    if len(webhook) < MIN_KEY:
        raise SystemExit("TRIAGE_WEBHOOK_TOKEN must be set (24+ characters)")
    if not load_approvers(approvers_dir):
        raise SystemExit(f"no approver keys in {approvers_dir} (Secret triage-approvers, scripts/seal-secrets.sh)")
    log.info("approvers: %s", ", ".join(load_approvers(approvers_dir)))
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    client = asyncio.run_coroutine_threadsafe(Client.connect(
        os.environ.get("TEMPORAL_ADDRESS", "temporal-frontend.temporal.svc:7233"),
        namespace=os.environ.get("TEMPORAL_NAMESPACE", "default"),
        interceptors=[TracingInterceptor()],
        tls=tls_config(default_dir=None) or False,
        data_converter=data_converter(codec_from_env(local_file=None)),
    ), loop).result(60)
    backend = TemporalBackend(client, notify=os.environ.get("TRIAGE_NOTIFY", "") == "slack")
    log.info("slack cards: %s", "on" if backend.notify else "off")
    ui = ThreadingHTTPServer(("0.0.0.0", 8090), make_handler(backend, loop, approvers_dir=approvers_dir, role="ui"))
    threading.Thread(target=ui.serve_forever, daemon=True).start()
    log.info("triage api: webhook :8080, ui :8090")
    ThreadingHTTPServer(("0.0.0.0", 8080), make_handler(backend, loop, webhook_token=webhook)).serve_forever()


if __name__ == "__main__":
    main()
