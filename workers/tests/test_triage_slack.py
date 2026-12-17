"""triage.slack: card rendering, escaping, approver mapping and button handling (no network)."""
import asyncio
import uuid

from temporalio import activity
from temporalio.worker import Worker

from triage import ACT_QUEUE, NOTIFY_QUEUE, RAG_QUEUE, READ_QUEUE
from triage.models import Approval
from triage.slack import APPROVE, REJECT, Notifier, esc, handle_click, parse_approvers, render
from triage.workflows import TriageWorkflow

from test_triage_workflow import alert, env, read_stubs, remediate, retrieve  # noqa: F401  (fixture)

URL = "https://triage.aiops.localhost"


def status(state="awaiting_approval", action="restart_deployment", **extra):
    return {"state": state, "alert": {"name": "ShopApiUnavailable", "labels": {"severity": "critical"}},
            "target": {"namespace": "apps", "deployment": "shop-api", "pod": ""},
            "diagnosis": {"action": action, "confidence": "high", "summary": "stuck <b>", "root_cause": "deadlock",
                          "overridden": ""},
            "runbooks": [{"path": "runbooks/shop-api.md"}], "approval": None, "outcome": "", **extra}


def buttons(blocks):
    return [e.get("action_id") for b in blocks if b["type"] == "actions" for e in b["elements"]]


def test_escape_and_cap():
    assert esc("<!channel> & <http://x|y>") == "&lt;!channel&gt; &amp; &lt;http://x|y&gt;"
    assert len(esc("x" * 5000, 100)) == 100


def test_card_offers_buttons_only_for_runtime_actions():
    _, blocks = render("triage-a-1", status(), URL)
    assert buttons(blocks) == [APPROVE, REJECT, "triage_open"]
    assert "stuck &lt;b&gt;" in str(blocks)                        # model text is escaped
    _, blocks = render("triage-a-1", status(action="rollback_deployment"), URL)
    assert buttons(blocks) == ["triage_open"] and "only be approved on the approval page" in str(blocks)


def test_card_after_decision_and_outcome():
    _, blocks = render("triage-a-1", status(), URL, decided="Approved by *oncall-1* via Slack")
    assert APPROVE not in buttons(blocks) and "oncall-1" in str(blocks)
    done = status(state="done", outcome="remediated", approval={"approved": True, "by": "oncall-1"},
                  verification={"detail": "not firing"})
    text, blocks = render("triage-a-1", done, URL)
    assert "remediated" in text and "Outcome" in str(blocks) and APPROVE not in buttons(blocks)


def test_parse_approvers_drops_malformed_entries():
    assert parse_approvers("U0123ABCD=oncall-1, bad=x, W99ZZ=Ops Lead,U777AAA=oncall-2") == {
        "U0123ABCD": "oncall-1", "U777AAA": "oncall-2"}


async def test_click_rules():
    decided = []

    async def st(run_id):
        return status()

    async def decide(run_id, a):
        decided.append((run_id, a))

    approvers = {"U0123ABCD": "oncall-1"}
    msg, line = await handle_click("U999", APPROVE, "triage-a-1", approvers, st, decide)
    assert "not on the triage approver list" in msg and not decided
    msg, line = await handle_click("U0123ABCD", APPROVE, "triage-a-1", approvers, st, decide)
    assert msg == "" and "Approved by *oncall-1*" in line
    assert decided[-1] == ("triage-a-1", Approval(True, "oncall-1", "via Slack by U0123ABCD"))
    msg, line = await handle_click("U0123ABCD", REJECT, "triage-a-1", approvers, st, decide)
    assert decided[-1][1].approved is False

    async def config_action(run_id):
        return status(action="raise_memory_limit")
    msg, _ = await handle_click("U0123ABCD", APPROVE, "triage-a-1", approvers, config_action, decide)
    assert "approval page" in msg and len(decided) == 2

    async def done(run_id):
        return status(state="done")
    msg, _ = await handle_click("U0123ABCD", APPROVE, "triage-a-1", approvers, done, decide)
    assert "no longer waiting" in msg and len(decided) == 2
    assert await handle_click("U0123ABCD", APPROVE, "bad id!", approvers, st, decide) == ("", "")


async def test_workflow_posts_and_updates_the_card(env):  # noqa: F811
    calls = []

    @activity.defn(name="notify")
    async def notify(run_id: str, st: dict, ts: str) -> str:
        calls.append((ts, st["state"], st["outcome"]))
        return ts or "1700000000.000100"

    wid = f"triage-{uuid.uuid4().hex[:8]}-1"
    inp = alert()
    inp.notify = True
    async with Worker(env.client, task_queue=READ_QUEUE, workflows=[TriageWorkflow], activities=read_stubs()), \
            Worker(env.client, task_queue=ACT_QUEUE, activities=[remediate]), \
            Worker(env.client, task_queue=RAG_QUEUE, activities=[retrieve]), \
            Worker(env.client, task_queue=NOTIFY_QUEUE, activities=[notify]):
        h = await env.client.start_workflow(TriageWorkflow.run, inp, id=wid, task_queue=READ_QUEUE)
        for _ in range(100):
            if (await h.query("status"))["state"] == "awaiting_approval":
                break
            await asyncio.sleep(0.05)
        await h.signal("approve", Approval(True, "oncall-1"))
        r = await h.result()
    assert r.outcome == "remediated"
    assert calls == [("", "awaiting_approval", ""), ("1700000000.000100", "done", "remediated")]


async def test_a_failing_notifier_never_blocks_the_workflow(env):  # noqa: F811
    """Slack down (here: a non-retryable error; in production also a missing worker, which hits the
    2-minute schedule_to_close timeout): the run still completes and the timeline says so."""
    from temporalio.exceptions import ApplicationError

    @activity.defn(name="notify")
    async def notify(run_id: str, st: dict, ts: str) -> str:
        raise ApplicationError("slack is down", non_retryable=True)

    wid = f"triage-{uuid.uuid4().hex[:8]}-1"
    inp = alert()
    inp.notify = True
    async with Worker(env.client, task_queue=READ_QUEUE, workflows=[TriageWorkflow], activities=read_stubs()), \
            Worker(env.client, task_queue=ACT_QUEUE, activities=[remediate]), \
            Worker(env.client, task_queue=RAG_QUEUE, activities=[retrieve]), \
            Worker(env.client, task_queue=NOTIFY_QUEUE, activities=[notify]):
        h = await env.client.start_workflow(TriageWorkflow.run, inp, id=wid, task_queue=READ_QUEUE)
        for _ in range(100):
            if (await h.query("status"))["state"] == "awaiting_approval":
                break
            await asyncio.sleep(0.05)
        await h.signal("approve", Approval(True, "oncall-1"))
        r = await h.result()
        st = await h.query("status")
    assert r.outcome == "remediated" and "Slack card not posted" in st["timeline"][-1]


async def test_notifier_posts_then_updates():
    sent = []

    class Web:
        def chat_postMessage(self, **kw):
            sent.append(("post", kw["channel"]))
            return {"ts": "1.2"}

        def chat_update(self, **kw):
            sent.append(("update", kw["ts"]))

    n = Notifier(Web(), "C0123ABCD", URL)
    assert await n.notify("triage-a-1", status(), "") == "1.2"
    assert await n.notify("triage-a-1", status(state="done", outcome="rejected"), "1.2") == "1.2"
    assert sent == [("post", "C0123ABCD"), ("update", "1.2")]
