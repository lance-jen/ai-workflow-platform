"""Evidence gathering against a fake Kubernetes API (triage/gather.py)."""
from triage.gather import budget, clip, gather, redact
from triage.kube import KubeError
from triage.models import Alert, Evidence

POD = {"metadata": {"name": "shop-api-7d9-abc", "ownerReferences": [{"kind": "ReplicaSet", "name": "shop-api-7d9"}]},
       "spec": {"nodeName": "n1", "containers": [{"name": "app", "resources": {"limits": {"memory": "96Mi"}}}]},
       "status": {"phase": "Running", "containerStatuses": [{
           "name": "app", "ready": False, "restartCount": 4, "state": {"waiting": {"reason": "CrashLoopBackOff"}},
           "lastState": {"terminated": {"reason": "Error", "exitCode": 1, "finishedAt": "t"}}}]}}
RS = {"metadata": {"name": "shop-api-7d9", "annotations": {"deployment.kubernetes.io/revision": "3"},
                   "ownerReferences": [{"kind": "Deployment", "name": "shop-api"}], "creationTimestamp": "t"},
      "spec": {"template": {"spec": {"containers": [{"image": "aiops/rag-worker:0.1.16"}]}}}, "status": {"replicas": 1}}
DEP = {"metadata": {"annotations": {"deployment.kubernetes.io/revision": "3"}},
       "spec": {"replicas": 1, "selector": {"matchLabels": {"app": "shop-api"}},
                "template": {"metadata": {"annotations": {}}, "spec": {"containers": [{"name": "app", "image": "i"}]}}},
       "status": {"readyReplicas": 0, "availableReplicas": 0}}


class FakeKube:
    def __init__(self):
        self.calls = []

    async def get(self, path, **params):
        self.calls.append(path)
        table = {"/api/v1/namespaces/apps/pods/shop-api-7d9-abc": POD,
                 "/apis/apps/v1/namespaces/apps/replicasets/shop-api-7d9": RS,
                 "/apis/apps/v1/namespaces/apps/deployments/shop-api": DEP,
                 "/apis/apps/v1/namespaces/apps/replicasets": {"items": [RS]},
                 "/api/v1/namespaces/apps/events": {"items": [
                     {"type": "Warning", "reason": "BackOff", "message": "Back-off restarting failed container",
                      "involvedObject": {"kind": "Pod", "name": "shop-api-7d9-abc"}, "lastTimestamp": "t2"},
                     {"type": "Normal", "reason": "Pulled", "message": "unrelated",
                      "involvedObject": {"kind": "Pod", "name": "rag-worker-1"}, "lastTimestamp": "t1"}]}}
        if path not in table:
            raise KubeError(404, "not found")
        return table[path]

    async def text(self, path, **params):
        return "config check failed: password=hunter2 for ops@example.com" if params.get("previous") == "true" else "starting"


async def prom(q):
    return "4"


async def test_resolves_deployment_from_pod_owner_chain():
    alert = Alert("KubePodCrashLooping", "f", "t", labels={"namespace": "apps", "pod": "shop-api-7d9-abc"})
    ctx = await gather(FakeKube(), prom, alert)
    assert ctx.target.deployment == "shop-api"
    ids = ctx.ids()
    assert {"alert", "deployment", "rollout", "pod:shop-api-7d9-abc", "events",
            "logs:shop-api-7d9-abc", "logs:shop-api-7d9-abc:previous", "metrics"} <= ids
    events = next(e for e in ctx.items if e.id == "events").text
    assert "BackOff" in events and "rag-worker" not in events
    prev = next(e for e in ctx.items if e.id.endswith(":previous")).text
    assert "hunter2" not in prev and "ops@example.com" not in prev


async def test_alert_without_namespace_gathers_only_the_alert():
    ctx = await gather(FakeKube(), prom, Alert("NodePressure", "f", "t", labels={"node": "n1"}))
    assert [e.id for e in ctx.items] == ["alert"]


def test_redact_and_clip():
    assert redact("Authorization: Bearer abc.def") == "Authorization: Bearer <token>"
    assert clip("x" * 5000).endswith("(truncated)") and len(clip("x" * 5000)) <= 2500


def test_budget_caps_total_size():
    items = [Evidence(str(i), "s", "y" * 3000) for i in range(10)]
    assert sum(len(e.text) for e in budget(items, 12000)) <= 12000
