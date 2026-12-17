"""Evidence gathering: turn Kubernetes objects, logs and metrics into short, cited text items.

Everything here is read-only. Each item gets an id the diagnosis must cite, and is truncated so
the whole context stays small enough for a local 8B model (MAX_TOTAL characters).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Awaitable, Callable

from .kube import Kube, KubeError
from .models import Alert, Evidence, Target, TriageContext

MAX_ITEM = 2500
MAX_TOTAL = 12000
LOG_LINES = 80
RESTART_ANNOTATION = "kubectl.kubernetes.io/restartedAt"
TRIAGE_ANNOTATION = "aiops.triage/workflow"

_REDACT = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<email>"),
    (re.compile(r"(?i)(bearer\s+)[\w.~+/-]+=*"), r"\1<token>"),
    (re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key)(\s*[=:]\s*)\S+"), r"\1\2<redacted>"),
]


def redact(text: str) -> str:
    for rx, repl in _REDACT:
        text = rx.sub(repl, text)
    return text


def clip(text: str, limit: int = MAX_ITEM) -> str:
    text = redact(text.strip())
    return text if len(text) <= limit else text[: limit - 20] + "\n…(truncated)"


def describe_pod(pod: dict) -> str:
    st = pod.get("status", {})
    lines = [f"phase={st.get('phase')} node={pod.get('spec', {}).get('nodeName')}"]
    for c in st.get("containerStatuses", []):
        state = next(iter(c.get("state", {})), "?")
        reason = c.get("state", {}).get(state, {}).get("reason", "")
        last = c.get("lastState", {}).get("terminated", {})
        lines.append(
            f"container {c['name']}: ready={c.get('ready')} restarts={c.get('restartCount', 0)} "
            f"state={state}{'(' + reason + ')' if reason else ''}"
            + (f" last_terminated={last.get('reason')} exit={last.get('exitCode')} at={last.get('finishedAt')}"
               if last else ""))
    for spec in pod.get("spec", {}).get("containers", []):
        lim = spec.get("resources", {}).get("limits", {})
        if lim:
            lines.append(f"container {spec['name']} limits: {lim}")
    return "\n".join(lines)


def describe_deployment(d: dict) -> str:
    spec, st = d.get("spec", {}), d.get("status", {})
    tmpl = spec.get("template", {})
    ann = tmpl.get("metadata", {}).get("annotations", {}) or {}
    lines = [
        f"replicas desired={spec.get('replicas')} ready={st.get('readyReplicas', 0)} "
        f"available={st.get('availableReplicas', 0)} updated={st.get('updatedReplicas', 0)}",
        f"revision={d.get('metadata', {}).get('annotations', {}).get('deployment.kubernetes.io/revision')}",
    ]
    for c in tmpl.get("spec", {}).get("containers", []):
        lines.append(f"container {c['name']} image={c.get('image')} "
                     f"limits={c.get('resources', {}).get('limits', {})}")
    for cond in st.get("conditions", []):
        lines.append(f"condition {cond['type']}={cond['status']} {cond.get('reason', '')}: {cond.get('message', '')}")
    if RESTART_ANNOTATION in ann:
        lines.append(f"last restart (template annotation) at {ann[RESTART_ANNOTATION]}")
    return "\n".join(lines)


def describe_events(events: list[dict], limit: int = 15) -> str:
    def when(e: dict) -> str:
        return e.get("lastTimestamp") or e.get("eventTime") or e.get("metadata", {}).get("creationTimestamp") or ""
    rows = sorted(events, key=when)[-limit:]
    return "\n".join(
        f"{when(e)} {e.get('type')} {e.get('reason')} {e.get('involvedObject', {}).get('kind')}/"
        f"{e.get('involvedObject', {}).get('name')} x{e.get('count', 1)}: {e.get('message', '').strip()}"
        for e in rows) or "(no events)"


def age(ts: str, now: datetime | None = None) -> str:
    """'12m', '5h', '3d': how long ago an RFC 3339 timestamp was. The model has no clock of its own,
    so "was there a recent rollout?" must be answered here, not guessed from raw timestamps."""
    try:
        then = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return "?"
    mins = max(0, int(((now or datetime.now(timezone.utc)) - then).total_seconds() // 60))
    return f"{mins}m" if mins < 120 else f"{mins // 60}h" if mins < 48 * 60 else f"{mins // 1440}d"


def describe_rollout(replicasets: list[dict], deployment: str, now: datetime | None = None) -> str:
    owned = [rs for rs in replicasets
             if any(o.get("kind") == "Deployment" and o.get("name") == deployment
                    for o in rs.get("metadata", {}).get("ownerReferences", []))]
    owned.sort(key=lambda rs: int(rs["metadata"].get("annotations", {}).get("deployment.kubernetes.io/revision", 0)))
    return "\n".join(
        f"revision {rs['metadata'].get('annotations', {}).get('deployment.kubernetes.io/revision')}: "
        f"replicas={rs.get('status', {}).get('replicas', 0)} created={rs['metadata'].get('creationTimestamp')} "
        f"(age {age(rs['metadata'].get('creationTimestamp', ''), now)}) "
        f"images={[c.get('image') for c in rs.get('spec', {}).get('template', {}).get('spec', {}).get('containers', [])]}"
        for rs in owned[-5:]) or "(no ReplicaSets)"


def last_remediation(deployment: dict) -> str:
    ann = deployment.get("spec", {}).get("template", {}).get("metadata", {}).get("annotations", {}) or {}
    return ann.get(RESTART_ANNOTATION, "") if TRIAGE_ANNOTATION in ann else ""


def budget(items: list[Evidence], total: int = MAX_TOTAL) -> list[Evidence]:
    """Keep items in order until the total size is reached; later items are cut, then dropped."""
    out, used = [], 0
    for e in items:
        room = total - used
        if room < 200:
            break
        text = e.text if len(e.text) <= room else e.text[: room - 20] + "\n…(truncated)"
        out.append(Evidence(e.id, e.source, text))
        used += len(text)
    return out


Query = Callable[[str], Awaitable[str]]


async def gather(kube: Kube, prom: Query, alert: Alert) -> TriageContext:
    ns = alert.namespace
    target = Target(namespace=ns, deployment=alert.labels.get("deployment", ""), pod=alert.labels.get("pod", ""))
    items = [Evidence("alert", "Alert labels and annotations", clip(
        f"{alert.name} status={alert.status} since {alert.starts_at}\nlabels: {alert.labels}\n"
        f"annotations: {alert.annotations}"))]
    if not ns:
        return TriageContext(target, items)

    pod = None
    if target.pod:
        try:
            pod = await kube.get(f"/api/v1/namespaces/{ns}/pods/{target.pod}")
        except KubeError as e:
            items.append(Evidence(f"pod:{target.pod}", "Pod lookup", f"pod not found ({e.status})"))
    # Resolve the Deployment from the Pod's owner chain when the alert only names a Pod.
    if pod and not target.deployment:
        rs_name = next((o["name"] for o in pod["metadata"].get("ownerReferences", []) if o["kind"] == "ReplicaSet"), "")
        if rs_name:
            try:
                rs = await kube.get(f"/apis/apps/v1/namespaces/{ns}/replicasets/{rs_name}")
                target.deployment = next((o["name"] for o in rs["metadata"].get("ownerReferences", [])
                                          if o["kind"] == "Deployment"), "")
            except KubeError:
                pass

    dep = None
    if target.deployment:
        try:
            dep = await kube.get(f"/apis/apps/v1/namespaces/{ns}/deployments/{target.deployment}")
            target.last_remediation_at = last_remediation(dep)
            items.append(Evidence("deployment", f"Deployment {target.deployment}", clip(describe_deployment(dep))))
            rss = await kube.get(f"/apis/apps/v1/namespaces/{ns}/replicasets")
            items.append(Evidence("rollout", "Rollout history (ReplicaSets)",
                                  clip(describe_rollout(rss.get("items", []), target.deployment))))
        except KubeError as e:
            items.append(Evidence("deployment", "Deployment lookup", f"not found ({e.status})"))

    # Pods to look at: the alert's Pod, else the Deployment's Pods (at most 2).
    pods = [pod] if pod else []
    if not pods and dep:
        sel = ",".join(f"{k}={v}" for k, v in dep["spec"]["selector"].get("matchLabels", {}).items())
        pods = (await kube.get(f"/api/v1/namespaces/{ns}/pods", labelSelector=sel)).get("items", [])[:2]
    for p in pods:
        name = p["metadata"]["name"]
        items.append(Evidence(f"pod:{name}", f"Pod {name} status", clip(describe_pod(p))))

    involved = {target.deployment, *(p["metadata"]["name"] for p in pods)} - {""}
    evs = (await kube.get(f"/api/v1/namespaces/{ns}/events")).get("items", [])
    evs = [e for e in evs if any(e.get("involvedObject", {}).get("name", "").startswith(n) for n in involved)]
    items.append(Evidence("events", "Recent events", clip(describe_events(evs))))

    for p in pods[:1]:
        name = p["metadata"]["name"]
        for c in p.get("status", {}).get("containerStatuses", [])[:1]:
            for previous in ([False, True] if c.get("restartCount", 0) else [False]):
                try:
                    log = await kube.text(f"/api/v1/namespaces/{ns}/pods/{name}/log", container=c["name"],
                                          tailLines=LOG_LINES, previous=str(previous).lower())
                except KubeError as e:
                    log = f"(logs unavailable: {e.status})"
                key = f"logs:{name}" + (":previous" if previous else "")
                items.append(Evidence(key, f"Last {LOG_LINES} log lines" + (" of the previous container" if previous else ""),
                                      clip(log or "(empty)")))

    if target.deployment:
        d = target.deployment
        queries = {
            "restarts_15m": f'sum(increase(kube_pod_container_status_restarts_total{{namespace="{ns}", pod=~"{d}-.*"}}[15m]))',
            "memory_vs_limit": f'max(container_memory_working_set_bytes{{namespace="{ns}", pod=~"{d}-.*", container!=""}})'
                               f' / max(kube_pod_container_resource_limits{{namespace="{ns}", pod=~"{d}-.*", resource="memory"}})',
            "error_ratio_5m": f'sum(rate(shop_http_requests_total{{namespace="{ns}", code=~"5.."}}[5m]))'
                              f' / sum(rate(shop_http_requests_total{{namespace="{ns}"}}[5m]))' if d == "shop-api" else "",
        }
        lines = []
        for key, q in queries.items():
            if q:
                lines.append(f"{key} = {await prom(q)}")
        items.append(Evidence("metrics", "Prometheus", clip("\n".join(lines))))

    return TriageContext(target, budget(items))


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
