"""Deterministic guardrails between the LLM and any action (docs/triage-agent.md sections 4-5).

The LLM only proposes. This module decides, with plain code that is unit-tested and replays the
same way every time inside the Temporal workflow:
  - enforce_diagnosis: the proposal is well-formed and grounded in evidence actually gathered;
  - check_policy: the action is allowed for this target right now.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from .models import ACTIONS, CONFIG_ACTIONS, RUNTIME_ACTIONS, Diagnosis, PolicyDecision, Target, TriageContext

ALLOWED_NAMESPACES = {"apps"}
# Platform pieces the agent must never touch, even inside "apps": the agent itself, and the
# services whose failure the agent would need in order to investigate.
PROTECTED = ("rag-worker", "rag-api", "temporal-codec", "triage-")
COOLDOWN = timedelta(hours=1)


def escalate(d: Diagnosis, why: str) -> Diagnosis:
    d.overridden = f"{d.action} -> escalate: {why}" if d.action != "escalate" else why
    d.action = "escalate"
    return d


def enforce_diagnosis(d: Diagnosis, ctx: TriageContext) -> Diagnosis:
    if d.action not in ACTIONS:
        return escalate(d, f"unknown action {d.action!r}")
    if d.action == "escalate":
        return d
    if d.confidence not in ("medium", "high"):
        return escalate(d, f"confidence is {d.confidence!r}")
    if not d.evidence:
        return escalate(d, "no evidence cited")
    unknown = [e for e in d.evidence if e not in ctx.ids()]
    if unknown:
        return escalate(d, f"cited evidence that was never gathered: {', '.join(unknown[:3])}")
    return d


def protected(name: str) -> bool:
    return any(name == p or (p.endswith("-") and name.startswith(p)) for p in PROTECTED)


def check_policy(action: str, target: Target, now: datetime) -> PolicyDecision:
    deny: list[str] = []
    if action == "escalate":
        deny.append("the agent escalated")
    elif action in CONFIG_ACTIONS:
        deny.append(f"{action} changes Git-managed config: it needs a GitOps PR, not an API call")
    elif action not in RUNTIME_ACTIONS:
        deny.append(f"{action!r} is not on the allow list")
    if target.namespace not in ALLOWED_NAMESPACES:
        deny.append(f"namespace {target.namespace!r} is outside {sorted(ALLOWED_NAMESPACES)}")
    if not target.deployment:
        deny.append("no Deployment could be resolved from the alert")
    elif protected(target.deployment):
        deny.append(f"{target.deployment} is on the protected list")
    if action == "delete_pod" and not target.pod:
        deny.append("delete_pod needs a pod label on the alert")
    if target.last_remediation_at:
        try:
            last = datetime.fromisoformat(target.last_remediation_at.replace("Z", "+00:00"))
            if now - last < COOLDOWN:
                deny.append(f"{target.deployment} was already remediated at {target.last_remediation_at}"
                            " (one action per Deployment per hour)")
        except ValueError:
            pass
    return PolicyDecision(allowed=not deny, action=action, reasons=deny)
