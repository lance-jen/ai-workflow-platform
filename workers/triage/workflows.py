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

    from . import ACT_QUEUE, NOTIFY_QUEUE, RAG_QUEUE, READ_QUEUE
    from .models import (Approval, Diagnosis, PolicyDecision, RemediationResult, Runbook, TriageContext,
                         TriageInput, TriageResult, Verification)
    from .policy import check_policy, enforce_diagnosis
    from .report import render

RUNBOOK_MIN_SCORE = 0.45
_READ = dict(task_queue=READ_QUEUE, start_to_close_timeout=timedelta(minutes=2),
             retry_policy=RetryPolicy(maximum_attempts=3))
# Slack is a convenience, never a dependency: a missing or failing notifier times out quietly.
_NOTIFY = dict(task_queue=NOTIFY_QUEUE, schedule_to_close_timeout=timedelta(minutes=2),
               retry_policy=RetryPolicy(maximum_attempts=3))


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
        alert = inp.alert
        self._log(f"{alert.name} fired (since {alert.starts_at})")

        self.ctx = await workflow.execute_activity("gather_context", alert, result_type=TriageContext, **_READ)
        self._log(f"gathered {len(self.ctx.items)} evidence items; target "
                  f"{self.ctx.target.namespace}/{self.ctx.target.deployment or '?'}")

        if not inp.use_llm:
            return self._finish("escalated", "evidence-only mode (no LLM)")

        self.runbooks = await self._search_runbooks(alert)
        self.diag = await workflow.execute_activity(
            "diagnose", args=[alert, self.ctx, self.runbooks], result_type=Diagnosis,
            task_queue=READ_QUEUE, start_to_close_timeout=timedelta(minutes=4),
            retry_policy=RetryPolicy(maximum_attempts=2))
        self.diag = enforce_diagnosis(self.diag, self.ctx)
        self._log(f"diagnosis: {self.diag.action} ({self.diag.confidence})"
                  + (f"; guardrail: {self.diag.overridden}" if self.diag.overridden else ""))

        self.policy = check_policy(self.diag.action, self.ctx.target, workflow.now())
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
        self.result = await workflow.execute_activity(
            "remediate", args=[self.diag.action, self.ctx.target, workflow.info().workflow_id],
            result_type=RemediationResult, task_queue=ACT_QUEUE,
            start_to_close_timeout=timedelta(minutes=1), retry_policy=RetryPolicy(maximum_attempts=3))
        self._log(f"{self.result.action} on {self.result.target}: {self.result.detail}")

        self.state = "verifying"
        await workflow.sleep(timedelta(seconds=inp.verify_delay_s))
        self.verification = await workflow.execute_activity(
            "verify", args=[alert, self.ctx.target], result_type=Verification, **_READ)
        self._log(f"verification: {self.verification.detail}")
        # Never a second action: if it did not clear, a human takes over.
        return self._finish("remediated" if self.verification.cleared else "not_cleared", "")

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
