"""OpenTelemetry setup shared by rag-worker and rag-api.

Spans go to the OTel Collector over OTLP/HTTP, which masks PII and fans out to Tempo (system
traces) and Phoenix (LLM traces). Log lines carry "trace_id=<32 hex>" so Grafana can jump from
a Loki line to its trace in Tempo; the line never carries request text.
"""

from __future__ import annotations

import logging
import os

from opentelemetry import metrics, trace

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s trace_id=%(trace_id)s %(message)s"


class TraceIdFilter(logging.Filter):
    """Adds the current trace id (or "-") to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = trace.get_current_span().get_span_context()
        record.trace_id = format(ctx.trace_id, "032x") if ctx.is_valid else "-"
        return True


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    for h in logging.getLogger().handlers:
        h.addFilter(TraceIdFilter())


def setup_otel(default_service: str, with_metrics: bool = True) -> bool:
    """Install the global tracer (and meter) provider. Returns False when no endpoint is set."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return False
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create({"service.name": os.environ.get("OTEL_SERVICE_NAME", default_service)})
    tp = TracerProvider(resource=resource)
    tp.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(tp)
    if with_metrics:
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

        metrics.set_meter_provider(
            MeterProvider(
                resource=resource,
                metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter(), 15_000)],
            )
        )
    HTTPXClientInstrumentor().instrument()  # W3C traceparent on outgoing calls (LiteLLM)
    return True
