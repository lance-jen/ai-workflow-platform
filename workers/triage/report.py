"""Postmortem draft (Markdown) built from what the workflow saw. Pure: runs inside the workflow."""
from __future__ import annotations

from .models import (Alert, Approval, Diagnosis, PolicyDecision, RemediationResult, Runbook,
                     TriageContext, Verification)

OUTCOME_TEXT = {
    "remediated": "Remediated after approval; the alert cleared.",
    "not_cleared": "Remediated after approval, but the alert did not clear: escalated to on-call.",
    "escalated": "Escalated to on-call: no action was taken.",
    "rejected": "The proposed action was rejected by a human: no action was taken.",
    "expired": "No one answered the approval request in time: no action was taken.",
    "resolved_itself": "The alert resolved before any action was taken.",
}


def render(workflow_id: str, outcome: str, alert: Alert, ctx: TriageContext | None,
           runbooks: list[Runbook], diag: Diagnosis | None, policy: PolicyDecision | None,
           approval: Approval | None, result: RemediationResult | None,
           verification: Verification | None, timeline: list[str]) -> str:
    t = ctx.target if ctx else None
    out = [f"# Incident draft: {alert.name}", "",
           f"- **Outcome:** {outcome} — {OUTCOME_TEXT.get(outcome, '')}",
           f"- **Workflow:** `{workflow_id}`",
           f"- **Started:** {alert.starts_at}"]
    if t:
        out.append(f"- **Target:** `{t.namespace}/{t.deployment or '?'}`" + (f" pod `{t.pod}`" if t.pod else ""))
    if diag:
        out += ["", "## Diagnosis (LLM proposal, model " + (diag.model or "-") + ")", "",
                f"**Summary:** {diag.summary}", "", f"**Probable cause (hypothesis):** {diag.root_cause}", "",
                f"**Proposed action:** `{diag.action}` ({diag.confidence} confidence) — {diag.action_reason}"]
        if diag.overridden:
            out.append(f"\n**Changed by guardrails:** {diag.overridden}")
        if diag.evidence:
            out.append("\n**Evidence cited:** " + ", ".join(f"`{e}`" for e in diag.evidence))
    if policy:
        out += ["", "## Policy check", "",
                "Allowed." if policy.allowed else "Denied:\n" + "\n".join(f"- {r}" for r in policy.reasons)]
    if approval:
        out += ["", "## Approval", "", f"{'Approved' if approval.approved else 'Rejected'} by **{approval.by}**"
                + (f": {approval.comment}" if approval.comment else "")]
    if result:
        out += ["", "## Action", "", f"`{result.action}` on `{result.target}`: {result.detail}"]
    if verification:
        out += ["", "## Verification", "", ("Cleared. " if verification.cleared else "Not cleared. ") + verification.detail]
    if runbooks:
        out += ["", "## Runbooks consulted", ""] + [f"- `{r.path}` > {r.heading} ({r.score:.2f})" for r in runbooks]
    out += ["", "## Timeline", ""] + [f"- {line}" for line in timeline]
    if ctx:
        out += ["", "## Evidence", ""]
        for e in ctx.items:
            out += [f"<details><summary><code>{e.id}</code> — {e.source}</summary>", "", "```", e.text, "```",
                    "", "</details>"]
    out += ["", "## Follow-ups (to fill in)", "", "- [ ] Root cause confirmed by a human",
            "- [ ] Permanent fix (code, config or alert tuning)", "- [ ] Runbook updated if it was missing or wrong"]
    return "\n".join(out)
