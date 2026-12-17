"""Data passed between the triage workflow, its activities and the API (Temporal payloads)."""
from __future__ import annotations

from dataclasses import dataclass, field

RUNTIME_ACTIONS = ("restart_deployment", "delete_pod")          # done through the K8s API
CONFIG_ACTIONS = ("rollback_deployment", "raise_memory_limit")  # done through a GitOps PR
ACTIONS = RUNTIME_ACTIONS + CONFIG_ACTIONS + ("escalate",)
# Done by an allow-listed Ansible playbook on a host outside the cluster (ops/ansible.py). Never
# in ACTIONS: the LLM cannot propose them; only a person can request one, through the MCP server.
HOST_ACTIONS = ("restart_ollama",)
HOST_PLAYBOOKS = {"restart_ollama": "ollama-restart"}   # action -> playbook that performs it
HEALTH_PLAYBOOKS = {"ollama-host": "ollama-health"}     # host -> read-only playbook (evidence, verify)


@dataclass
class Alert:
    name: str
    fingerprint: str
    starts_at: str
    status: str = "firing"
    labels: dict[str, str] = field(default_factory=dict)
    annotations: dict[str, str] = field(default_factory=dict)

    @property
    def namespace(self) -> str:
        return self.labels.get("namespace", "")


@dataclass
class Target:
    """What the alert is about. Resolved from alert labels and owner references, never by the LLM."""
    namespace: str
    deployment: str = ""
    pod: str = ""
    last_remediation_at: str = ""   # from the Deployment's pod-template annotation
    host: str = ""                  # host actions only: the Ansible inventory name, e.g. ollama-host


@dataclass
class Evidence:
    id: str        # e.g. "events", "logs:shop-api-6d4f-abcde"; the diagnosis must cite these
    source: str    # human description: "Pod status", "Last 80 log lines", ...
    text: str


@dataclass
class TriageContext:
    target: Target
    items: list[Evidence] = field(default_factory=list)

    def ids(self) -> set[str]:
        return {e.id for e in self.items}


@dataclass
class Runbook:
    path: str
    heading: str
    text: str
    score: float


@dataclass
class Diagnosis:
    summary: str
    root_cause: str
    evidence: list[str]
    runbook_refs: list[str]
    confidence: str            # low | medium | high
    action: str                # one of ACTIONS
    action_reason: str
    model: str = ""
    overridden: str = ""       # why deterministic checks changed the LLM's action, if they did


@dataclass
class PolicyDecision:
    allowed: bool
    action: str
    reasons: list[str] = field(default_factory=list)


@dataclass
class Approval:
    approved: bool
    by: str
    comment: str = ""


@dataclass
class RemediationResult:
    action: str
    target: str
    changed: bool
    detail: str


@dataclass
class PlaybookResult:
    playbook: str
    check: bool                # ran with --check: nothing on the host changed
    ok: bool                   # no failed or unreachable task
    changed: bool
    summary: str               # one line per task
    output: str = ""           # clipped task output, already redacted


@dataclass
class Verification:
    cleared: bool
    detail: str


@dataclass
class OpsRequest:
    """A person asked for an action through the ops MCP server (ops/mcp_server.py). The run skips
    the LLM diagnosis but keeps everything else: evidence, policy, approval, action, verification."""
    requester: str             # MCP client name, from the token that matched; never typed in
    action: str                # one of RUNTIME_ACTIONS or HOST_ACTIONS
    reason: str


@dataclass
class TriageInput:
    alert: Alert
    approval_timeout_s: int = 4 * 3600
    verify_delay_s: int = 300
    use_llm: bool = True       # False: evidence-only report (milestone M1, and tests)
    notify: bool = False       # post an approval card to Slack (TRIAGE_NOTIFY=slack on triage-api)
    request: OpsRequest | None = None   # set by the MCP server; None for alerts


@dataclass
class TriageResult:
    outcome: str               # remediated | escalated | rejected | expired | resolved_itself | not_cleared
    report: str                # Markdown postmortem draft
