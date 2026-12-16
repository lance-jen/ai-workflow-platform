"""Triage worker. TRIAGE_ROLE=read runs the workflow and the read/LLM activities on triage-read;
TRIAGE_ROLE=act runs only the remediation activity on triage-act. Same image, different Pods,
ServiceAccounts and NetworkPolicies, so the Pod that reads untrusted logs holds no write token.
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal

import httpx
import openai
from temporalio.client import Client
from temporalio.contrib.opentelemetry import TracingInterceptor
from temporalio.runtime import PrometheusConfig, Runtime, TelemetryConfig
from temporalio.worker import Worker

from rag.codec import codec_from_env, data_converter
from rag.telemetry import setup_logging, setup_otel
from rag.temporal_tls import tls_config

from . import ACT_QUEUE, READ_QUEUE
from .activities import ActActivities, Prometheus, ReadActivities
from .kube import Kube
from .workflows import TriageWorkflow

log = logging.getLogger("triage.worker")


async def main() -> None:
    role = os.environ.get("TRIAGE_ROLE", "read")
    if role not in ("read", "act"):
        raise SystemExit("TRIAGE_ROLE must be read or act")
    setup_logging()
    setup_otel(f"triage-worker-{role}")
    runtime = Runtime(telemetry=TelemetryConfig(metrics=PrometheusConfig(bind_address="0.0.0.0:9090")))
    client = await Client.connect(
        os.environ.get("TEMPORAL_ADDRESS", "temporal-frontend.temporal.svc:7233"),
        namespace=os.environ.get("TEMPORAL_NAMESPACE", "default"),
        interceptors=[TracingInterceptor()], runtime=runtime,
        tls=tls_config(default_dir=None) or False,
        data_converter=data_converter(codec_from_env(local_file=None)),
    )
    kube = Kube()
    if role == "read":
        key = os.environ.get("LITELLM_API_KEY", "").strip()
        llm = openai.AsyncOpenAI(
            base_url=os.environ.get("LITELLM_BASE_URL", "http://litellm.ai-platform.svc:4000"), api_key=key,
            http_client=httpx.AsyncClient(timeout=httpx.Timeout(180, connect=10)), max_retries=0) if key else None
        acts = ReadActivities(kube, Prometheus(os.environ.get(
            "PROMETHEUS_URL", "http://kube-prometheus-stack-prometheus.observability.svc:9090")), llm)
        worker = Worker(client, task_queue=READ_QUEUE, workflows=[TriageWorkflow],
                        activities=[acts.gather_context, acts.diagnose, acts.verify], max_concurrent_activities=2)
    else:
        acts = ActActivities(kube)
        worker = Worker(client, task_queue=ACT_QUEUE, activities=[acts.remediate], max_concurrent_activities=1)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    log.info("triage %s worker started on %s", role, READ_QUEUE if role == "read" else ACT_QUEUE)
    async with worker:
        await stop.wait()


if __name__ == "__main__":
    asyncio.run(main())
