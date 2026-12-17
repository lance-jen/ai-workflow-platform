"""TriageWorkflow: alert -> evidence -> runbooks -> diagnosis -> policy -> approval -> action ->
verification -> report. The workflow decides; activities only read or (one of them) act.

Activities are called by name so this module imports no I/O libraries into the sandbox.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from rag.models import Retrieval

    from . import ACT_QUEUE, ANSIBLE_QUEUE, NOTIFY_QUEUE, RAG_QUEUE, READ_QUEUE
    from .models import (HEALTH_PLAYBOOKS, HOST_ACTIONS, HOST_PLAYBOOKS, Approval, Diagnosis, Evidence,
                         PlaybookResult, PolicyDecision, RemediationResult, Runbook, Target, TriageContext,
                         TriageInput, TriageResult, Verification)
    from .policy import check_policy, enforce_diagnosis
    from .report import render

RUNBOOK_MIN_SCORE = 0.45
_READ = dict(task_queue=READ_QUEUE, start_to_close_timeout=timedelta(minutes=2),
             retry_policy=RetryPolicy(maximum_attempts=3))
# Slack is a convenience, never a dependency: a missing or failing notifier times out quietly.
_NOTIFY = dict(task_queue=NOTIFY_QUEUE, schedule_to_close_timeout=timedelta(minutes=2),
               retry_policy=RetryPolicy(maximum_attempts=3))
# A read-only playbook may retry; one that changes the host runs once (a restart is not idempotent).
_HEALTH = dict(task_queue=ANSIBLE_QUEUE, schedule_to_close_timeout=timedelta(minutes=3),
               retry_policy=RetryPolicy(maximum_attempts=2))


@workflow.defn
class TriageWorkflow:
    def __init__(self) -> None:
        self.state = "investigating"
        self.inp: TriageInput | None = None
        self.ctx: TriageContext | None = None
        self.runbooks: list[Runbook] = []
        self.diag: Diagnosis | None = None
        self.policy: PolicyDecision | None = None
        self.approval: Approval | None = None
        self.result: RemediationResult | None = None
        self.verification: Verification | None = None
        self.resolved = False
        self.timeline: list[str] = []
        self.report = ""
        self.outcome = ""
        self.card = None          # handle of the activity that posts the Slack card

    def _log(self, msg: str) -> None:
        self.timeline.append(f"{workflow.now().strftime('%H:%M:%S')} {msg}")

    @workflow.signal
    def approve(self, decision: Approval) -> None:
        # Only the pending request can be answered, and only once: replays and late clicks are ignored.
        if self.state == "awaiting_approval" and self.approval is None:
            self.approval = decision

    @workflow.signal
    def alert_resolved(self) -> None:
        if not self.resolved:
            self.resolved = True
            self._log("Alertmanager reported the alert resolved")

    @workflow.query
    def status(self) -> dict:
        a = self.inp.alert if self.inp else None
        return {
            "state": self.state,
            "alert": asdict(a) if a else None,
            "target": asdict(self.ctx.target) if self.ctx else None,
            "evidence": [asdict(e) for e in self.ctx.items] if self.ctx else [],
            "runbooks": [asdict(r) for r in self.runbooks],
            "diagnosis": asdict(self.diag) if self.diag else None,
            "policy": asdict(self.policy) if self.policy else None,
            "approval": asdict(self.approval) if self.approval else None,
            "result": asdict(self.result) if self.result else None,
            "verification": asdict(self.verification) if self.verification else None,
            "timeline": self.timeline,
            "report": self.report,
            "outcome": self.outcome,
        }

    @workflow.run
    async def run(self, inp: TriageInput) -> TriageResult:
        result = await self._run(inp)
        if self.card is not None:
            await self._update_card()
        return result

    async def _update_card(self) -> None:
        """Replace the Slack card with the outcome. Runs after the report, so it changes nothing."""
        wid = workflow.info().workflow_id
        try:
            ts = await self.card
            await workflow.execute_activity("notify", args=[wid, self.status(), ts], result_type=str, **_NOTIFY)
        except ActivityError:
            self.timeline.append(f"{workflow.now().strftime('%H:%M:%S')} Slack card not posted or not updated")

    async def _run(self, inp: TriageInput) -> TriageResult:
        self.inp = inp
        alert, req = inp.alert, inp.request
        if req:
            self._log(f"{req.action} requested by {req.requester}")
        else:
            self._log(f"{alert.name} fired (since {alert.starts_at})")

        if req and req.action in HOST_ACTIONS:
            self.ctx = await self._host_evidence(alert.labels.get("host", ""))
            self._log(f"gathered {len(self.ctx.items)} evidence items; target host {self.ctx.target.host or '?'}")
        else:
            self.ctx = await workflow.execute_activity("gather_context", alert, result_type=TriageContext, **_READ)
            self._log(f"gathered {len(self.ctx.items)} evidence items; target "
                      f"{self.ctx.target.namespace}/{self.ctx.target.deployment or '?'}")

        if req:
            # A person chose the action: no LLM, so nothing for enforce_diagnosis to check. The
            # policy below still applies in full, and so does the approval.
            self.diag = Diagnosis(
                summary=f"{req.action} requested by {req.requester} through the ops MCP server",
                root_cause="not diagnosed: a person asked for this action", evidence=[], runbook_refs=[],
                confidence="n/a", action=req.action, action_reason=req.reason)
        elif not inp.use_llm:
            return self._finish("escalated", "evidence-only mode (no LLM)")
        else:
            self.runbooks = await self._search_runbooks(alert)
            self.diag = await workflow.execute_activity(
                "diagnose", args=[alert, self.ctx, self.runbooks], result_type=Diagnosis,
                task_queue=READ_QUEUE, start_to_close_timeout=timedelta(minutes=4),
                retry_policy=RetryPolicy(maximum_attempts=2))
            self.diag = enforce_diagnosis(self.diag, self.ctx)
            self._log(f"diagnosis: {self.diag.action} ({self.diag.confidence})"
                      + (f"; guardrail: {self.diag.overridden}" if self.diag.overridden else ""))

        self.policy = check_policy(self.diag.action, self.ctx.target, workflow.now(), requested=req is not None)
        if not self.policy.allowed:
            for r in self.policy.reasons:
                workflow.metric_meter().create_counter(
                    "triage_policy_denied_total", "Actions blocked by check_policy").add(1, {"reason": r.split(" ")[0]})
            return self._finish("escalated", "policy denied: " + "; ".join(self.policy.reasons))
        if self.resolved:
            return self._finish("resolved_itself", "resolved during investigation")

        self.state = "awaiting_approval"
        self._log(f"waiting for approval of {self.diag.action}")
        if inp.notify:   # not awaited: approval never waits for Slack
            self.card = workflow.start_activity("notify", args=[workflow.info().workflow_id, self.status(), ""],
                                                result_type=str, **_NOTIFY)
        try:
            await workflow.wait_condition(lambda: self.approval is not None or self.resolved,
                                          timeout=timedelta(seconds=inp.approval_timeout_s))
        except asyncio.TimeoutError:
            return self._finish("expired", "no answer to the approval request")
        if self.approval is None:
            return self._finish("resolved_itself", "resolved while waiting for approval")
        self._log(f"{'approved' if self.approval.approved else 'rejected'} by {self.approval.by}")
        if not self.approval.approved:
            return self._finish("rejected", "")

        self.state = "remediating"
        if self.diag.action in HOST_ACTIONS:
            self.result = await self._host_action(self.diag.action, self.ctx.target.host)
        else:
            self.result = await workflow.execute_activity(
                "remediate", args=[self.diag.action, self.ctx.target, workflow.info().workflow_id],
                result_type=RemediationResult, task_queue=ACT_QUEUE,
                start_to_close_timeout=timedelta(minutes=1), retry_policy=RetryPolicy(maximum_attempts=3))
        self._log(f"{self.result.action} on {self.result.target}: {self.result.detail}")

        self.state = "verifying"
        await workflow.sleep(timedelta(seconds=inp.verify_delay_s))
        if self.diag.action in HOST_ACTIONS:
            self.verification = await self._host_verify(self.ctx.target.host)
        else:
            self.verification = await workflow.execute_activity(
                "verify", args=[alert, self.ctx.target], result_type=Verification, **_READ)
        self._log(f"verification: {self.verification.detail}")
        # Never a second action: if it did not clear, a human takes over.
        return self._finish("remediated" if self.verification.cleared else "not_cleared", "")

    async def _health(self, host: str) -> PlaybookResult | None:
        name = HEALTH_PLAYBOOKS.get(host)
        if not name:
            return None
        try:
            return await workflow.execute_activity("run_playbook", args=[name, True], result_type=PlaybookResult,
                                                   **_HEALTH)
        except ActivityError:
            return None

    async def _host_evidence(self, host: str) -> TriageContext:
        pb = await self._health(host)
        text = f"{pb.summary}\n{pb.output}" if pb else "health check could not run (host unreachable or no playbook)"
        return TriageContext(Target(namespace="", host=host),
                             [Evidence(f"ansible:{HEALTH_PLAYBOOKS.get(host, 'health')}", f"Health of {host} (Ansible)",
                                       text[:4000])])

    async def _host_action(self, action: str, host: str) -> RemediationResult:
        try:
            pb = await workflow.execute_activity(
                "run_playbook", args=[HOST_PLAYBOOKS[action], False], result_type=PlaybookResult,
                task_queue=ANSIBLE_QUEUE, schedule_to_close_timeout=timedelta(minutes=5),
                retry_policy=RetryPolicy(maximum_attempts=1))
        except ActivityError as e:
            return RemediationResult(action, host, False, f"playbook failed: {e.cause or e}")
        return RemediationResult(action, host, pb.changed, pb.summary if pb.ok else f"playbook failed: {pb.summary}")

    async def _host_verify(self, host: str) -> Verification:
        pb = await self._health(host)
        if pb is None:
            return Verification(False, f"{host}: health check could not run")
        return Verification(pb.ok, f"{host}: {pb.summary}")

    async def _search_runbooks(self, alert) -> list[Runbook]:
        query = f"{alert.name} {alert.annotations.get('summary', '')} {alert.annotations.get('description', '')}"
        try:
            r = await workflow.execute_activity(
                "retrieve", args=[query.strip(), 4, 0.0, 3, 0.0, False, "", "runbooks/"],
                result_type=Retrieval, task_queue=RAG_QUEUE,
                schedule_to_close_timeout=timedelta(minutes=2), retry_policy=RetryPolicy(maximum_attempts=2))
        except ActivityError:
            self._log("runbook search failed; continuing without runbooks")
            return []
        books = [Runbook(h.path, h.heading, h.text, h.score) for h in r.hits if h.score >= RUNBOOK_MIN_SCORE]
        paths = list(dict.fromkeys(b.path for b in books))
        self._log(f"runbooks: {', '.join(paths) or 'none above threshold'}")
        return books

    def _finish(self, outcome: str, why: str) -> TriageResult:
        self.state = "done"
        self.outcome = outcome
        self._log(f"outcome {outcome}" + (f": {why}" if why else ""))
        workflow.metric_meter().create_counter("triage_runs_total", "Triage runs by outcome").add(1, {"outcome": outcome})
        self.report = render(workflow.info().workflow_id, outcome, self.inp.alert, self.ctx, self.runbooks,
                             self.diag, self.policy, self.approval, self.result, self.verification, self.timeline)
        return TriageResult(outcome, self.report)
