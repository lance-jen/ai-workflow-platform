"""Worker entrypoint. Configuration comes from the environment (Deployment env + SealedSecrets)."""

from __future__ import annotations

import asyncio
import logging
import os
import signal

import httpx
import openai
from psycopg_pool import AsyncConnectionPool
from temporalio.client import Client
from temporalio.contrib.opentelemetry import TracingInterceptor
from temporalio.runtime import PrometheusConfig, Runtime, TelemetryConfig
from temporalio.worker import Worker

from . import TASK_QUEUE
from .activities import RagActivities, SchemaMismatch, configure_connection, ensure_schema
from .codec import codec_from_env, data_converter
from .telemetry import setup_logging, setup_otel
from .temporal_tls import tls_config
from .workflows import AskWorkflow, BackfillLexicalWorkflow, IngestDocumentWorkflow, PruneDocumentsWorkflow

log = logging.getLogger("rag.worker")


async def main() -> None:
    setup_logging()
    key = os.environ.get("LITELLM_API_KEY", "").strip()
    if not key:
        raise SystemExit("LITELLM_API_KEY is not set (SealedSecret rag-worker-litellm, scripts/litellm-key.sh)")
    setup_otel("rag-worker")

    # Temporal SDK metrics (task latency, schedule-to-start, slots) on :9090 for Prometheus.
    runtime = Runtime(
        telemetry=TelemetryConfig(metrics=PrometheusConfig(bind_address="0.0.0.0:9090"))
    )
    client = await Client.connect(
        os.environ.get("TEMPORAL_ADDRESS", "temporal-frontend.temporal.svc:7233"),
        namespace=os.environ.get("TEMPORAL_NAMESPACE", "default"),
        interceptors=[TracingInterceptor()],
        runtime=runtime,
        # Client certificate mounted from cert-manager; the frontend rejects workers without one.
        tls=tls_config(default_dir=None) or False,
        # Payloads (questions, note text, answers) are AES-GCM encrypted before they reach Temporal.
        data_converter=data_converter(codec_from_env(local_file=None)),
    )
    llm = openai.AsyncOpenAI(
        base_url=os.environ.get("LITELLM_BASE_URL", "http://litellm.ai-platform.svc:4000"),
        api_key=key,
        http_client=httpx.AsyncClient(timeout=httpx.Timeout(180, connect=10)),
        max_retries=0,  # Temporal owns retries
    )
    # libpq reads PGHOST/PGUSER/PGPASSWORD/PGDATABASE/PGSSLMODE from the environment.
    pool = AsyncConnectionPool("", min_size=1, max_size=4, configure=configure_connection, open=False)
    await pool.open(wait=True, timeout=60)
    try:
        await ensure_schema(pool)
    except SchemaMismatch as e:
        raise SystemExit(str(e)) from e

    acts = RagActivities(llm, pool)
    worker = Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=[IngestDocumentWorkflow, AskWorkflow, PruneDocumentsWorkflow, BackfillLexicalWorkflow],
        activities=[acts.ingest_document, acts.prune_documents, acts.retrieve, acts.generate, acts.rewrite_query, acts.route_query,
                    acts.backfill_lexical],
        max_concurrent_activities=4,  # one inference node: do not flood Ollama
    )

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    log.info("worker started on task queue %s", TASK_QUEUE)
    async with worker:
        await stop.wait()
        log.info("shutting down")
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
