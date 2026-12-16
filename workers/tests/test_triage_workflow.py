"""TriageWorkflow against Temporal's time-skipping test server, with stub activities."""
import asyncio
import uuid

import pytest
from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from rag.models import Hit, Retrieval
from triage import ACT_QUEUE, RAG_QUEUE, READ_QUEUE
from triage.models import (Alert, Approval, Diagnosis, Evidence, RemediationResult, Runbook, Target, TriageContext,
                           TriageInput, Verification)
from triage.workflows import TriageWorkflow

remediated: list[tuple[str, str]] = []


def read_stubs(action="restart_deployment", evidence=("events",), deployment="shop-api"):
    @activity.defn(name="gather_context")
    async def gather_context(alert: Alert) -> TriageContext:
        return TriageContext(Target("apps", deployment, alert.labels.get("pod", "")),
                             [Evidence("alert", "a", "x"), Evidence("events", "e", "BackOff")])

    @activity.defn(name="diagnose")
    async def diagnose(alert: Alert, ctx: TriageContext, runbooks: list[Runbook]) -> Diagnosis:
        return Diagnosis("stuck", "pool exhausted", list(evidence), [r.path for r in runbooks], "high", action, "fresh start")

    @activity.defn(name="verify")
    async def verify(alert: Alert, target: Target) -> Verification:
        return Verification(True, "not firing; 1/1 available")

    return [gather_context, diagnose, verify]


@activity.defn(name="remediate")
async def remediate(action: str, target: Target, workflow_id: str) -> RemediationResult:
    remediated.append((action, target.deployment))
    return RemediationResult(action, target.deployment, True, "restarted")


@activity.defn(name="retrieve")
async def retrieve(question: str, top_k: int, min_score: float, max_per_file: int = 0, keyword_boost: float = 0.0,
                   hybrid: bool = False, alt_query: str = "", path_prefix: str = "") -> Retrieval:
    assert path_prefix == "runbooks/"
    return Retrieval([Hit("runbooks/shop-api.md", "Stuck", "restart it", 0.7), Hit("runbooks/x.md", "X", "-", 0.2)], 0.7)


@pytest.fixture
async def env():
    async with await WorkflowEnvironment.start_time_skipping() as e:
        yield e


async def run(env, reads, inp: TriageInput, decide=None):
    remediated.clear()
    wid = f"triage-{uuid.uuid4().hex[:8]}-1"
    async with Worker(env.client, task_queue=READ_QUEUE, workflows=[TriageWorkflow], activities=reads), \
            Worker(env.client, task_queue=ACT_QUEUE, activities=[remediate]), \
            Worker(env.client, task_queue=RAG_QUEUE, activities=[retrieve]):
        h = await env.client.start_workflow(TriageWorkflow.run, inp, id=wid, task_queue=READ_QUEUE)
        if decide:
            for _ in range(100):
                if (await h.query("status"))["state"] == "awaiting_approval":
                    break
                await asyncio.sleep(0.05)
            await decide(h)
        return await h.result(), await h.query("status")


def alert(**labels):
    return TriageInput(Alert("ShopApiUnavailable", "abc", "2026-12-16T12:00:00Z",
                             labels={"namespace": "apps", "deployment": "shop-api", **labels}), verify_delay_s=60)


async def test_approved_restart_is_remediated_and_reported(env):
    r, s = await run(env, read_stubs(), alert(), lambda h: h.signal("approve", Approval(True, "lance")))
    assert r.outcome == "remediated"
    assert remediated == [("restart_deployment", "shop-api")]
    assert "Approved by **lance**" in r.report and "runbooks/shop-api.md" in r.report
    assert [x["path"] for x in s["runbooks"]] == ["runbooks/shop-api.md"]   # low-score runbook dropped


async def test_rejected_takes_no_action(env):
    r, _ = await run(env, read_stubs(), alert(), lambda h: h.signal("approve", Approval(False, "lance", "not now")))
    assert r.outcome == "rejected" and remediated == []


async def test_no_answer_expires(env):
    inp = alert()
    inp.approval_timeout_s = 3600
    r, _ = await run(env, read_stubs(), inp)
    assert r.outcome == "expired" and remediated == []


async def test_resolved_while_waiting_ends_without_action(env):
    r, _ = await run(env, read_stubs(), alert(), lambda h: h.signal("alert_resolved"))
    assert r.outcome == "resolved_itself" and remediated == []


async def test_hallucinated_evidence_escalates(env):
    r, s = await run(env, read_stubs(evidence=("logs:made-up",)), alert())
    assert r.outcome == "escalated" and remediated == []
    assert "never gathered" in s["diagnosis"]["overridden"]


async def test_protected_target_escalates(env):
    r, s = await run(env, read_stubs(deployment="rag-worker"), alert(deployment="rag-worker"))
    assert r.outcome == "escalated" and remediated == []
    assert any("protected" in x for x in s["policy"]["reasons"])


async def test_config_action_is_proposed_not_applied(env):
    r, _ = await run(env, read_stubs(action="raise_memory_limit"), alert())
    assert r.outcome == "escalated" and remediated == [] and "GitOps PR" in r.report


async def test_evidence_only_mode_skips_the_llm(env):
    inp = alert()
    inp.use_llm = False
    r, s = await run(env, read_stubs(), inp)
    assert r.outcome == "escalated" and s["diagnosis"] is None and "## Evidence" in r.report
