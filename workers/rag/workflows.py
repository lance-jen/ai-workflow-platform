"""Workflows: deterministic orchestration only. All I/O goes through activities."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from .activities import RagActivities
    from .models import AskInput, AskResult, IngestInput, IngestResult, PruneInput, PruneResult, Source

LLM_RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
    maximum_attempts=4,
    non_retryable_error_types=["LLMRequestRejected", "SecretDetected"],
)

NOT_FOUND = "筆記中沒有找到相關內容，所以不回答，以免臆測。可以換個問法，或先匯入相關筆記。"


@workflow.defn
class IngestDocumentWorkflow:
    """One workflow per document; the workflow id is derived from the path, so concurrent
    ingests of the same file are deduplicated by Temporal."""

    @workflow.run
    async def run(self, inp: IngestInput) -> IngestResult:
        return await workflow.execute_activity_method(
            RagActivities.ingest_document,
            inp,
            start_to_close_timeout=timedelta(minutes=10),
            heartbeat_timeout=timedelta(minutes=2),
            retry_policy=LLM_RETRY,
        )


@workflow.defn
class PruneDocumentsWorkflow:
    """Remove documents that left the corpus: deleted, .ragignore'd, or rejected by the scan."""

    @workflow.run
    async def run(self, inp: PruneInput) -> PruneResult:
        return await workflow.execute_activity_method(
            RagActivities.prune_documents,
            inp,
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=RetryPolicy(maximum_attempts=3, non_retryable_error_types=["UnsafePrune"]),
        )


@workflow.defn
class AskWorkflow:
    """Retrieve, then generate an answer that cites the retrieved chunks.

    If the best chunk scores below min_score the LLM is not called at all: the answer says
    the notes do not cover it. Cheaper, and it removes the main source of hallucination.
    """

    def __init__(self) -> None:
        self._stage = "starting"

    @workflow.query
    def stage(self) -> str:
        return self._stage

    @workflow.run
    async def run(self, inp: AskInput) -> AskResult:
        alt = ""
        if inp.rewrite and not inp.hybrid:
            self._stage = "rewriting"
            try:
                alt = await workflow.execute_activity_method(
                    RagActivities.rewrite_query,
                    inp.question,
                    start_to_close_timeout=timedelta(seconds=60),
                    retry_policy=RetryPolicy(maximum_attempts=2, non_retryable_error_types=["LLMRequestRejected"]),
                )
            except ActivityError:
                alt = ""  # rewriting is an optimisation: fall back to the original question
        self._stage = "retrieving"
        retrieval = await workflow.execute_activity_method(
            RagActivities.retrieve,
            args=[inp.question, inp.top_k, inp.min_score, inp.max_per_file, inp.keyword_boost, inp.hybrid, alt,
                  "", list(inp.scope)],
            start_to_close_timeout=timedelta(seconds=60),
            retry_policy=LLM_RETRY,
        )
        if inp.hybrid:
            # Gate on the best vector score; lexical matches may rank below it and still count.
            hits = retrieval.hits if retrieval.best_score >= inp.min_score else []
        else:
            hits = [h for h in retrieval.hits if h.score >= inp.min_score]
        if not hits:
            self._stage = "done"
            return AskResult(answer=NOT_FOUND, grounded=False, search_query=alt)

        self._stage = "generating"
        gen = await workflow.execute_activity_method(
            RagActivities.generate,
            args=[inp.question, hits],
            start_to_close_timeout=timedelta(minutes=3),
            retry_policy=LLM_RETRY,
        )
        self._stage = "done"
        return AskResult(
            answer=gen.answer,
            grounded=True,
            sources=[
                Source(ref=i, path=h.path, heading=h.heading, score=round(h.score, 3))
                for i, h in enumerate(hits, start=1)
            ],
            model=gen.model,
            input_tokens=gen.input_tokens,
            output_tokens=gen.output_tokens,
            search_query=alt,
        )


@workflow.defn
class BackfillLexicalWorkflow:
    """One-off: fill the lexical index for chunks ingested before hybrid retrieval."""

    @workflow.run
    async def run(self, batch: int = 500) -> int:
        total = 0
        while True:
            n = await workflow.execute_activity_method(
                RagActivities.backfill_lexical, batch,
                start_to_close_timeout=timedelta(minutes=5),
                heartbeat_timeout=timedelta(minutes=2),
                retry_policy=LLM_RETRY,
            )
            total += n
            if n < batch:
                return total
