"""Triage activities. Two classes, two workers, two ServiceAccounts (docs/triage-agent.md §2):

ReadActivities (task queue triage-read, SA triage-reader): gather, diagnose, verify.
ActActivities  (task queue triage-act,  SA triage-remediator): remediate, and nothing else.
"""
from __future__ import annotations

import json
import logging
import os

import httpx
import openai
from temporalio import activity
from temporalio.exceptions import ApplicationError

from . import diagnose as dx
from .gather import RESTART_ANNOTATION, TRIAGE_ANNOTATION, gather, now_iso
from .kube import Kube, KubeError
from .models import Alert, Diagnosis, RemediationResult, Runbook, Target, TriageContext, Verification

log = logging.getLogger("triage.activities")
CHAT_MODEL = os.environ.get("LLM_CHAT_MODEL", "qwen3-8b")  # a LiteLLM alias the triage key may use


class Prometheus:
    def __init__(self, url: str, client: httpx.AsyncClient | None = None) -> None:
        self.http = client or httpx.AsyncClient(base_url=url, timeout=10)

    async def vector(self, q: str) -> list[dict]:
        r = await self.http.get("/api/v1/query", params={"query": q})
        r.raise_for_status()
        return r.json()["data"]["result"]

    async def scalar(self, q: str) -> str:
        try:
            res = await self.vector(q)
        except (httpx.HTTPError, KeyError, ValueError) as e:
            return f"(query failed: {type(e).__name__})"
        if not res:
            return "no data"
        return ", ".join(f"{float(r['value'][1]):.3g}" for r in res[:3])


class ReadActivities:
    def __init__(self, kube: Kube, prom: Prometheus, llm: openai.AsyncOpenAI | None) -> None:
        self.kube, self.prom, self.llm = kube, prom, llm

    @activity.defn
    async def gather_context(self, alert: Alert) -> TriageContext:
        return await gather(self.kube, self.prom.scalar, alert)

    @activity.defn
    async def diagnose(self, alert: Alert, ctx: TriageContext, runbooks: list[Runbook]) -> Diagnosis:
        if self.llm is None:
            return dx.fallback("no LLM configured")
        messages = dx.build_messages(alert, ctx, runbooks)
        last = ""
        for attempt in range(2):  # one retry on an unparsable reply, then escalate
            try:
                resp = await self.llm.chat.completions.create(
                    model=CHAT_MODEL, temperature=0.0, max_tokens=700, messages=messages,
                    response_format={"type": "json_object"})
            except openai.APIStatusError as e:
                if e.status_code in (400, 401, 403, 404):  # 429 and 5xx: let Temporal retry
                    raise ApplicationError(f"LLM rejected the request ({e.status_code})", non_retryable=True)
                raise
            raw = resp.choices[0].message.content or ""
            try:
                return dx.parse(raw, model=resp.model or CHAT_MODEL)
            except (ValueError, json.JSONDecodeError) as e:
                last = f"{type(e).__name__}: {e}"
                log.warning("diagnosis attempt %d unparsable: %s", attempt + 1, last)
        return dx.fallback(f"model reply was not valid JSON twice ({last})")

    @activity.defn
    async def verify(self, alert: Alert, target: Target) -> Verification:
        sel = [f'alertname="{alert.name}"', 'alertstate="firing"']
        for k in ("namespace", "deployment", "pod"):
            if alert.labels.get(k):
                sel.append(f'{k}="{alert.labels[k]}"')
        try:
            firing = await self.prom.vector("ALERTS{" + ", ".join(sel) + "}")
        except (httpx.HTTPError, KeyError, ValueError) as e:
            return Verification(False, f"could not query Prometheus ({type(e).__name__})")
        detail = [f"alert {alert.name}: {'still firing' if firing else 'not firing'}"]
        ok = not firing
        if target.deployment:
            try:
                d = await self.kube.get(f"/apis/apps/v1/namespaces/{target.namespace}/deployments/{target.deployment}")
                want, avail = d["spec"].get("replicas", 1), d.get("status", {}).get("availableReplicas", 0)
                detail.append(f"{target.deployment}: {avail}/{want} available")
                ok = ok and avail >= want
            except KubeError as e:
                detail.append(f"deployment lookup failed ({e.status})")
                ok = False
        return Verification(ok, "; ".join(detail))


class ActActivities:
    def __init__(self, kube: Kube) -> None:
        self.kube = kube

    @activity.defn
    async def remediate(self, action: str, target: Target, workflow_id: str) -> RemediationResult:
        ns = target.namespace
        if action == "restart_deployment":
            path = f"/apis/apps/v1/namespaces/{ns}/deployments/{target.deployment}"
            d = await self.kube.get(path)
            ann = d["spec"]["template"].get("metadata", {}).get("annotations", {}) or {}
            if ann.get(TRIAGE_ANNOTATION) == workflow_id:  # a retry after the patch landed
                return RemediationResult(action, target.deployment, False, "already restarted by this run")
            at = now_iso()
            await self.kube.patch(path, {"spec": {"template": {"metadata": {"annotations": {
                RESTART_ANNOTATION: at, TRIAGE_ANNOTATION: workflow_id}}}}})
            return RemediationResult(action, target.deployment, True, f"rollout restart at {at}")
        if action == "delete_pod":
            try:
                await self.kube.delete(f"/api/v1/namespaces/{ns}/pods/{target.pod}")
            except KubeError as e:
                if e.status == 404:
                    return RemediationResult(action, target.pod, False, "pod already gone")
                raise
            return RemediationResult(action, target.pod, True, "pod deleted; its ReplicaSet recreates it")
        raise ApplicationError(f"{action} is not a runtime action", non_retryable=True)
