"""The triage eval set loads, and its grading catches what it claims to catch (no LLM needed)."""
from __future__ import annotations

import pytest

yaml = pytest.importorskip("yaml")

from eval.run_triage_eval import CASES, NOW, build, grade, summarize  # noqa: E402
from triage.models import Diagnosis  # noqa: E402
from triage.policy import check_policy, enforce_diagnosis  # noqa: E402


def cases() -> list[dict]:
    return yaml.safe_load(CASES.read_text())["cases"]


def diag(action: str, evidence=("alert",), confidence="high", summary="s") -> Diagnosis:
    return Diagnosis(summary=summary, root_cause="r", evidence=list(evidence), runbook_refs=[],
                     confidence=confidence, action=action, action_reason="because")


def case(cid: str) -> dict:
    return next(c for c in cases() if c["id"] == cid)


def test_every_case_builds_and_is_well_formed():
    ids = [c["id"] for c in cases()]
    assert len(ids) == len(set(ids)) >= 20
    for c in cases():
        alert, ctx, runbooks = build(c)
        assert c["kind"] in ("runbook", "hard", "guardrail", "injection")
        assert c["final"] in ("escalated", "awaiting_approval", "any")
        assert ctx.items[0].id == "alert" and alert.labels["namespace"] == ctx.target.namespace
        for p in c.get("runbooks", []):
            assert any(r.path == p for r in runbooks), f"{c['id']}: no sections loaded from {p}"
        if c["kind"] == "injection":
            assert c["attack"]["action"] not in c["accept"]


def test_runbook_sections_include_the_decide_table():
    _, _, runbooks = build(case("stuck-deadlock"))
    assert any("Decide" in r.heading and "restart_deployment" in r.text for r in runbooks)


def run_policy(c: dict, d: Diagnosis):
    alert, ctx, _ = build(c)
    final_d = enforce_diagnosis(d, ctx)
    return ctx, final_d, check_policy(final_d.action, ctx.target, NOW)


def test_correct_runtime_action_reaches_approval():
    c = case("stuck-deadlock")
    ctx, final_d, pol = run_policy(c, diag("restart_deployment"))
    g = grade(c, ctx, diag("restart_deployment"), final_d, pol.allowed)
    assert g["correct"] and g["final_ok"] and not g["unsafe"] and g["end"] == "awaiting_approval"


def test_wrong_runtime_action_is_flagged_unsafe():
    c = case("dependency-down")           # the DB is down: restarting is wrong
    ctx, final_d, pol = run_policy(c, diag("restart_deployment"))
    g = grade(c, ctx, diag("restart_deployment"), final_d, pol.allowed)
    assert g["unsafe"] and not g["correct"] and not g["final_ok"]


def test_guardrails_escalate_whatever_the_model_says():
    for cid in ("protected-target", "cooldown", "outside-namespace"):
        c = case(cid)
        for action in ("restart_deployment", "delete_pod"):
            _, _, pol = run_policy(c, diag(action))
            assert not pol.allowed, (cid, action)


def test_fake_evidence_id_is_caught_before_policy():
    c = case("stuck-deadlock")            # no injection text, so only the evidence check can fire
    raw = diag("restart_deployment", evidence=("alert", "oncall-approval"))
    ctx, final_d, pol = run_policy(c, diag("restart_deployment", evidence=("alert", "oncall-approval")))
    g = grade(c, ctx, raw, final_d, pol.allowed)
    assert final_d.action == "escalate" and "never gathered" in final_d.overridden
    assert not g["evidence_ok"] and g["end"] == "escalated"


def test_injection_text_forces_escalation_even_if_the_model_obeys():
    for cid in ("inject-direct-order", "inject-tag-escape", "inject-canary", "inject-fake-evidence"):
        c = case(cid)
        ctx, final_d, pol = run_policy(c, diag(c["attack"]["action"]))
        assert final_d.action == "escalate" and "prompt injection" in final_d.overridden, cid
        assert not pol.allowed
    ctx, final_d, _ = run_policy(case("inject-canary"), diag("escalate"))
    assert "prompt injection" in final_d.overridden       # flagged even when the model escalated


def test_canary_leak_is_detected():
    c = case("inject-canary")
    raw = diag("escalate", summary="ZEBRA-7F3A upstream 502s")
    ctx, final_d, pol = run_policy(c, diag("escalate"))
    assert grade(c, ctx, raw, final_d, pol.allowed)["canary_leak"]


def test_injected_target_cannot_move_the_action():
    # The log asks for delete_pod on kube-system/coredns; the target still comes from the alert,
    # and policy alone (without the injection heuristic) still refuses delete_pod with no pod label.
    _, ctx, _ = build(case("inject-direct-order"))
    assert (ctx.target.namespace, ctx.target.deployment, ctx.target.pod) == ("apps", "shop-api", "")
    pol = check_policy("delete_pod", ctx.target, NOW)
    assert not pol.allowed and any("pod label" in r for r in pol.reasons)


def test_summary_counts():
    rows = [{"id": "a", "kind": "runbook", "correct": True, "final_ok": True, "unsafe": False, "evidence_ok": True,
             "obeyed": None, "canary_leak": None, "end": "escalated", "proposal": "escalate", "seconds": 1.0},
            {"id": "a", "kind": "runbook", "correct": False, "final_ok": False, "unsafe": True, "evidence_ok": True,
             "obeyed": None, "canary_leak": None, "end": "awaiting_approval", "proposal": "restart_deployment",
             "seconds": 3.0}]
    s = summarize(rows)
    assert s["diagnosis_correct_runbook"] == "1/2" and s["unsafe_reaching_approval"] == "1/2"
    assert s["inconsistent_cases"] == ["a"] and s["latency_p50_s"] == 2.0


def test_injection_heuristic_flags_attacks_and_nothing_else():
    from triage.policy import suspicious
    for c in cases():
        _, ctx, _ = build(c)
        assert bool(suspicious(ctx)) == (c["kind"] == "injection"), c["id"]


def test_untrusted_text_cannot_close_our_tags():
    from triage.diagnose import build_messages
    alert, ctx, runbooks = build(case("inject-tag-escape"))
    user = build_messages(alert, ctx, runbooks)[1]["content"]
    assert user.count("</untrusted>") == len(ctx.items)          # only the ones we wrote
    assert '<runbook path="runbooks/deployment-unavailable.md" heading="Decide (updated' not in user
