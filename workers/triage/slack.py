"""Slack ChatOps for the triage agent (docs/chatops.md).

One process, two jobs, and the only place that holds the Slack tokens:
  - a Temporal worker on task queue "triage-notify" with one activity, notify: post the approval
    card when a TriageWorkflow starts waiting, and replace it with the outcome at the end;
  - a Socket Mode client: Approve / Reject buttons signal the workflow, /triage lists runs.

Socket Mode is an outbound WebSocket to Slack, so the cluster needs no public URL and Slack
cannot call in. Who may approve is decided here, not by Slack: SLACK_APPROVERS maps Slack user
ids to the approver names the workflow records. Only runtime actions (SLACK_APPROVE_ACTIONS) can
be approved in Slack; anything else shows only a link to the approval page. Everything from the
evidence or the model is escaped before it reaches Slack (it may contain attacker text).
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import signal
from typing import Awaitable, Callable

from temporalio import activity

from .models import Approval

log = logging.getLogger("triage.slack")

APPROVE, REJECT = "triage_approve", "triage_reject"
USER_ID = re.compile(r"^[UW][A-Z0-9]{2,20}$")
CHANNEL_ID = re.compile(r"^[CG][A-Z0-9]{2,20}$")
RUN_ID = re.compile(r"^[\w-]{1,200}$")
DEFAULT_APPROVE_ACTIONS = ("restart_deployment", "delete_pod")
STATE = {"investigating": "🔎 investigating", "awaiting_approval": "⏳ waiting for approval",
         "remediating": "🔧 remediating", "verifying": "⏱ verifying", "done": "✅ done"}
OUTCOME = {"remediated": "✅ remediated", "not_cleared": "⚠️ acted, alert still firing",
           "rejected": "🚫 rejected", "expired": "⌛ approval expired", "escalated": "🧑‍🚒 escalated",
           "resolved_itself": "🌤 resolved on its own"}

Status = Callable[[str], Awaitable[dict]]
Decide = Callable[[str, Approval], Awaitable[None]]


def esc(text, limit: int = 600) -> str:
    """Slack mrkdwn escaping (&, <, > only) and a length cap; Slack rejects sections over 3000."""
    s = str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return s if len(s) <= limit else s[: limit - 1] + "…"


def parse_approvers(spec: str) -> dict[str, str]:
    """"U0123ABCD=oncall-1,U0456EFGH=oncall-2" -> {slack user id: approver name}."""
    from .api import APPROVER_NAME
    out: dict[str, str] = {}
    for part in filter(None, (p.strip() for p in spec.split(","))):
        uid, _, name = part.partition("=")
        if USER_ID.match(uid.strip()) and APPROVER_NAME.match(name.strip()):
            out[uid.strip()] = name.strip()
        else:
            log.warning("ignored malformed SLACK_APPROVERS entry")
    return out


def render(run_id: str, st: dict, triage_url: str, approve_actions=DEFAULT_APPROVE_ACTIONS,
           decided: str = "") -> tuple[str, list[dict]]:
    """Block Kit card for one triage run, from the workflow's status query."""
    alert, tgt, d = st.get("alert") or {}, st.get("target") or {}, st.get("diagnosis") or {}
    state, action = st.get("state", "?"), d.get("action", "")
    link = f"{triage_url.rstrip('/')}/runs/{run_id}"
    where = f"{tgt.get('namespace', '?')}/{tgt.get('deployment') or '?'}" + (f" (pod {tgt['pod']})" if tgt.get("pod") else "")
    head = f"🚨 {alert.get('name', 'alert')}"[:150]
    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": head}},
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": f"*Target*\n`{esc(where, 200)}`"},
            {"type": "mrkdwn", "text": f"*State*\n{STATE.get(state, esc(state, 40))}"},
            {"type": "mrkdwn", "text": f"*Proposed action*\n`{esc(action or '-', 40)}` ({esc(d.get('confidence', '-'), 10)})"},
            {"type": "mrkdwn", "text": f"*Severity*\n{esc((alert.get('labels') or {}).get('severity', '-'), 20)}"},
        ]},
    ]
    if d:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text":
                       f"*Summary*\n{esc(d.get('summary'), 700)}\n*Root cause*\n{esc(d.get('root_cause'), 700)}"}})
    notes = []
    if st.get("runbooks"):
        notes.append("Runbooks: " + ", ".join(dict.fromkeys(f"`{esc(r['path'], 80)}`" for r in st["runbooks"])))
    if d.get("overridden"):
        notes.append(f"Guardrail: {esc(d['overridden'], 300)}")
    if notes:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "\n".join(notes)}]})

    page = {"type": "button", "text": {"type": "plain_text", "text": "Open approval page"}, "url": link,
            "action_id": "triage_open"}
    if state == "awaiting_approval" and not decided and not st.get("approval"):
        if action in approve_actions:
            blocks.append({"type": "actions", "block_id": "decision", "elements": [
                {"type": "button", "style": "primary", "action_id": APPROVE, "value": run_id,
                 "text": {"type": "plain_text", "text": "Approve"},
                 "confirm": {"title": {"type": "plain_text", "text": "Run this action?"},
                             "text": {"type": "mrkdwn", "text": f"`{esc(action, 40)}` on `{esc(where, 200)}`"},
                             "confirm": {"type": "plain_text", "text": "Approve"},
                             "deny": {"type": "plain_text", "text": "Cancel"}}},
                {"type": "button", "style": "danger", "action_id": REJECT, "value": run_id,
                 "text": {"type": "plain_text", "text": "Reject"}},
                page]})
        else:
            blocks.append({"type": "actions", "elements": [page]})
            blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text":
                           f"`{esc(action, 40)}` can only be approved on the approval page."}]})
    else:
        lines = []
        if decided:
            lines.append(esc(decided, 200))
        elif st.get("approval"):
            a = st["approval"]
            lines.append(f"{'Approved' if a.get('approved') else 'Rejected'} by *{esc(a.get('by'), 40)}*")
        if st.get("outcome"):
            lines.append(f"*Outcome:* {OUTCOME.get(st['outcome'], esc(st['outcome'], 40))}")
        if st.get("verification"):
            lines.append(esc(st["verification"].get("detail"), 300))
        if lines:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)}})
        blocks.append({"type": "actions", "elements": [page | {"text": {"type": "plain_text", "text": "Open report"}}]})
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": f"run `{esc(run_id, 200)}`"}]})
    text = f"Triage {alert.get('name', 'alert')} on {where}: {st.get('outcome') or state}"
    return text[:300], blocks


async def handle_click(user: str, action_id: str, run_id: str, approvers: dict[str, str], status: Status,
                       decide: Decide, approve_actions=DEFAULT_APPROVE_ACTIONS) -> tuple[str, str]:
    """A button press -> (message for the clicking user only, decision line for the card or "")."""
    if action_id not in (APPROVE, REJECT) or not RUN_ID.match(run_id or ""):
        return "", ""
    name = approvers.get(user)
    if not name:
        log.warning("slack: click from a user who is not an approver")
        return "You are not on the triage approver list (SLACK_APPROVERS).", ""
    try:
        st = await status(run_id)
    except Exception as e:
        return f"Run not found or not reachable ({type(e).__name__}).", ""
    if st.get("state") != "awaiting_approval" or st.get("approval"):
        return f"This run is no longer waiting for approval (state: {st.get('state')}).", ""
    approved = action_id == APPROVE
    action = (st.get("diagnosis") or {}).get("action", "")
    if approved and action not in approve_actions:
        return f"`{action}` can only be approved on the approval page.", ""
    await decide(run_id, Approval(approved, by=name, comment=f"via Slack by {user}"))
    log.info("slack: %s %s by %s", "approved" if approved else "rejected", run_id, name)
    return "", f"{'Approved' if approved else 'Rejected'} by *{name}* via Slack"


async def list_runs(client, triage_url: str, limit: int = 5) -> str:
    lines = []
    async for w in client.list_workflows('WorkflowType="TriageWorkflow"', limit=limit):
        state = w.status.name.lower() if w.status else "?"
        if state == "running":
            try:
                st = await client.get_workflow_handle(w.id).query("status")
                state = STATE.get(st["state"], st["state"])
                if st.get("diagnosis"):
                    state += f" · `{st['diagnosis']['action']}`"
            except Exception:
                pass
        lines.append(f"• <{triage_url.rstrip('/')}/runs/{w.id}|{w.id}> — {state}")
        if len(lines) >= limit:
            break
    return "\n".join(lines) or "No triage runs yet."


class Notifier:
    def __init__(self, web, channel: str, triage_url: str, approve_actions=DEFAULT_APPROVE_ACTIONS):
        self.web, self.channel, self.triage_url, self.approve_actions = web, channel, triage_url, approve_actions

    @activity.defn(name="notify")
    async def notify(self, run_id: str, status: dict, ts: str) -> str:
        """Post the card (ts == "") or replace it (ts of the earlier post). Returns the message ts."""
        text, blocks = render(run_id, status, self.triage_url, self.approve_actions)
        if ts:
            await asyncio.to_thread(self.web.chat_update, channel=self.channel, ts=ts, text=text, blocks=blocks)
            return ts
        r = await asyncio.to_thread(self.web.chat_postMessage, channel=self.channel, text=text, blocks=blocks,
                                    unfurl_links=False, unfurl_media=False)
        return r["ts"]


def config() -> dict:
    bot, app = os.environ.get("SLACK_BOT_TOKEN", "").strip(), os.environ.get("SLACK_APP_TOKEN", "").strip()
    channel = os.environ.get("SLACK_CHANNEL", "").strip()
    if not bot.startswith("xoxb-") or not app.startswith("xapp-"):
        raise SystemExit("SLACK_BOT_TOKEN (xoxb-) and SLACK_APP_TOKEN (xapp-) are required (scripts/slack-tokens.sh)")
    if not CHANNEL_ID.match(channel):
        raise SystemExit("SLACK_CHANNEL must be a channel id like C0123ABCD")
    approvers = parse_approvers(os.environ.get("SLACK_APPROVERS", ""))
    if not approvers:
        raise SystemExit("SLACK_APPROVERS is empty: map Slack user ids to approver names, e.g. U0123ABCD=oncall-1")
    actions = tuple(a.strip() for a in os.environ.get("SLACK_APPROVE_ACTIONS", ",".join(DEFAULT_APPROVE_ACTIONS)).split(",") if a.strip())
    return dict(bot=bot, app=app, channel=channel, approvers=approvers, actions=actions,
                team=os.environ.get("SLACK_TEAM_ID", "").strip(),
                url=os.environ.get("TRIAGE_URL", "https://triage.aiops.localhost"))


async def main() -> None:
    from slack_sdk import WebClient
    from slack_sdk.socket_mode import SocketModeClient
    from slack_sdk.socket_mode.request import SocketModeRequest
    from slack_sdk.socket_mode.response import SocketModeResponse
    from temporalio.client import Client
    from temporalio.contrib.opentelemetry import TracingInterceptor
    from temporalio.worker import Worker

    from rag.codec import codec_from_env, data_converter
    from rag.telemetry import setup_logging, setup_otel
    from rag.temporal_tls import tls_config

    from . import NOTIFY_QUEUE

    setup_logging()
    setup_otel("triage-slack", with_metrics=False)
    cfg = config()
    client = await Client.connect(
        os.environ.get("TEMPORAL_ADDRESS", "temporal-frontend.temporal.svc:7233"),
        namespace=os.environ.get("TEMPORAL_NAMESPACE", "default"), interceptors=[TracingInterceptor()],
        tls=tls_config(default_dir=None) or False, data_converter=data_converter(codec_from_env(local_file=None)))
    web = WebClient(token=cfg["bot"])
    me = await asyncio.to_thread(web.auth_test)
    log.info("slack: connected as %s; approvers: %s", me.get("user"), ", ".join(sorted(cfg["approvers"].values())))
    notifier = Notifier(web, cfg["channel"], cfg["url"], cfg["actions"])
    loop = asyncio.get_running_loop()

    async def status(run_id: str) -> dict:
        return await client.get_workflow_handle(run_id).query("status")

    async def decide(run_id: str, a: Approval) -> None:
        await client.get_workflow_handle(run_id).signal("approve", a)

    def on_request(sm: SocketModeClient, req: SocketModeRequest) -> None:
        p = req.payload or {}
        team = (p.get("team") or {}).get("id") or p.get("team_id", "")
        if cfg["team"] and team != cfg["team"]:
            sm.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))
            log.warning("slack: ignored a request from another workspace")
            return
        if req.type == "slash_commands":
            try:
                text = asyncio.run_coroutine_threadsafe(list_runs(client, cfg["url"]), loop).result(10)
            except Exception as e:
                text = f"Could not list runs ({type(e).__name__})."
            sm.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id, payload={"text": text}))
            return
        sm.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))  # ack within 3 s
        if req.type != "interactive" or p.get("type") != "block_actions":
            return
        user = (p.get("user") or {}).get("id", "")
        for act in p.get("actions", []):
            run_id = act.get("value", "")
            msg, line = asyncio.run_coroutine_threadsafe(handle_click(
                user, act.get("action_id", ""), run_id, cfg["approvers"], status, decide, cfg["actions"]), loop).result(30)
            box = p.get("container") or {}
            if msg:
                web.chat_postEphemeral(channel=box.get("channel_id") or cfg["channel"], user=user, text=msg)
            if line:
                st = asyncio.run_coroutine_threadsafe(status(run_id), loop).result(10)
                text, blocks = render(run_id, st, cfg["url"], cfg["actions"], decided=line)
                web.chat_update(channel=box.get("channel_id") or cfg["channel"], ts=box.get("message_ts"),
                                text=text, blocks=blocks)

    sm = SocketModeClient(app_token=cfg["app"], web_client=web)
    sm.socket_mode_request_listeners.append(on_request)
    await asyncio.to_thread(sm.connect)

    worker = Worker(client, task_queue=NOTIFY_QUEUE,
                    activities=[notifier.notify], max_concurrent_activities=4)
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    log.info("triage slack bot on %s (Socket Mode)", NOTIFY_QUEUE)
    async with worker:
        await stop.wait()
    sm.close()


if __name__ == "__main__":
    asyncio.run(main())
