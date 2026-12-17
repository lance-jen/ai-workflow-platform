"""Workflow logic against Temporal's time-skipping test server, with stub activities."""

import uuid

import pytest
from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.client import WorkflowFailureError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from rag.models import AskInput, Generation, Hit, IngestInput, IngestResult, PruneInput, Retrieval
from rag.workflows import NOT_FOUND, AskWorkflow, IngestDocumentWorkflow

calls: list[str] = []


def stubs(top_score: float, reject: bool = False):
    @activity.defn(name="retrieve")
    async def retrieve(question: str, top_k: int, min_score: float, max_per_file: int = 0,
                       keyword_boost: float = 0.0, hybrid: bool = False,
                       alt_query: str = "", path_prefix: str = "", scope: list[str] | None = None,
                       prefer: list[str] | None = None, prefer_boost: float = 0.0) -> Retrieval:
        calls.append("retrieve")
        return Retrieval(hits=[
            Hit("a.md", "A", "alpha", top_score),
            Hit("b.md", "B", "beta", top_score - 0.45),
        ], best_score=top_score)

    @activity.defn(name="generate")
    async def generate(question: str, hits: list[Hit]) -> Generation:
        calls.append("generate")
        if reject:
            raise ApplicationError("budget exceeded", type="LLMRequestRejected", non_retryable=True)
        return Generation(f"answer from {len(hits)} [1]", "qwen3-8b", 10, 5)

    @activity.defn(name="ingest_document")
    async def ingest_document(inp: IngestInput) -> IngestResult:
        return IngestResult(inp.path, 3, False)

    return [retrieve, generate, ingest_document]


@pytest.fixture
async def env():
    async with await WorkflowEnvironment.start_time_skipping() as e:
        yield e


async def run(env, inp, acts):
    calls.clear()
    async with Worker(env.client, task_queue="t", workflows=[AskWorkflow, IngestDocumentWorkflow], activities=acts):
        return await env.client.execute_workflow(AskWorkflow.run, inp, id=str(uuid.uuid4()), task_queue="t")


async def test_low_score_skips_llm(env):
    r = await run(env, AskInput("q", min_score=0.9), stubs(0.6))
    assert r.answer == NOT_FOUND and not r.grounded
    assert calls == ["retrieve"]


async def test_only_hits_above_threshold_are_cited(env):
    r = await run(env, AskInput("q", min_score=0.5), stubs(0.85))
    assert r.grounded and r.answer == "answer from 1 [1]"
    assert [s.path for s in r.sources] == ["a.md"]
    assert calls == ["retrieve", "generate"]


async def test_hybrid_keeps_lexical_hits_below_threshold_when_gate_passes(env):
    r = await run(env, AskInput("q", min_score=0.5, hybrid=True), stubs(0.85))
    assert r.grounded and r.answer == "answer from 2 [1]"   # b.md (0.40) came from the lexical side
    assert [s.path for s in r.sources] == ["a.md", "b.md"]


async def test_hybrid_gate_still_refuses_on_low_vector_score(env):
    r = await run(env, AskInput("q", min_score=0.9, hybrid=True), stubs(0.6))
    assert r.answer == NOT_FOUND and calls == ["retrieve"]


async def test_budget_rejection_is_not_retried(env):
    with pytest.raises(WorkflowFailureError):
        await run(env, AskInput("q"), stubs(0.85, reject=True))
    assert calls == ["retrieve", "generate"]  # exactly one generate attempt


async def test_ingest(env):
    async with Worker(env.client, task_queue="t", workflows=[IngestDocumentWorkflow], activities=stubs(0.9)):
        r = await env.client.execute_workflow(
            IngestDocumentWorkflow.run, IngestInput("x.md", "c", "h"), id="i", task_queue="t")
    assert r.chunks == 3


async def test_secret_in_content_fails_without_retry():
    """The real activity's scan, called directly: SecretDetected is non-retryable."""
    from rag.activities import RagActivities
    acts = RagActivities(llm=None, pool=None)
    with pytest.raises(ApplicationError) as e:
        await acts.ingest_document(IngestInput("x.md", "token AKIA" + "Q" * 16, "h"))
    assert e.value.type == "SecretDetected" and e.value.non_retryable
    assert "AKIA" not in str(e.value)


async def test_prune_refuses_empty_keep_list():
    from rag.activities import RagActivities
    with pytest.raises(ApplicationError) as e:
        await RagActivities(llm=None, pool=None).prune_documents(PruneInput("Learning-Certification", []))
    assert e.value.type == "UnsafePrune"


def rewrite_stubs(top_score: float, rewritten: str | None):
    seen: dict = {}

    @activity.defn(name="rewrite_query")
    async def rewrite_query(question: str) -> str:
        calls.append("rewrite")
        if rewritten is None:
            raise ApplicationError("model down", type="LLMRequestRejected", non_retryable=True)
        return rewritten

    @activity.defn(name="retrieve")
    async def retrieve(question: str, top_k: int, min_score: float, max_per_file: int = 0,
                       keyword_boost: float = 0.0, hybrid: bool = False, alt_query: str = "",
                       path_prefix: str = "", scope: list[str] | None = None,
                       prefer: list[str] | None = None, prefer_boost: float = 0.0) -> Retrieval:
        calls.append("retrieve")
        seen["alt"] = alt_query
        seen["scope"] = scope
        if prefer:
            seen["prefer"] = (prefer, prefer_boost)
        score = top_score if scope != ["empty/"] else 0.1
        return Retrieval(hits=[Hit("a.md", "A", "alpha", score)], best_score=score)

    @activity.defn(name="generate")
    async def generate(question: str, hits: list[Hit]) -> Generation:
        calls.append("generate")
        seen["gen_question"] = question
        return Generation("ok [1]", "qwen3-8b", 1, 1)

    return [rewrite_query, retrieve, generate], seen


async def test_rewrite_adds_a_search_query_but_answers_the_original(env):
    acts, seen = rewrite_stubs(0.8, "PodDisruptionBudget drain")
    r = await run(env, AskInput("維護時怎麼保留副本？", rewrite=True), acts)
    assert calls == ["rewrite", "retrieve", "generate"]
    assert seen == {"alt": "PodDisruptionBudget drain", "scope": [], "gen_question": "維護時怎麼保留副本？"}
    assert r.search_query == "PodDisruptionBudget drain"


async def test_rewrite_failure_falls_back_to_original_question(env):
    acts, seen = rewrite_stubs(0.8, None)
    r = await run(env, AskInput("q", rewrite=True), acts)
    assert r.grounded and seen["alt"] == "" and r.search_query == ""


async def test_rewrite_can_be_turned_off_and_is_skipped_for_hybrid(env):
    acts, seen = rewrite_stubs(0.8, "x")
    await run(env, AskInput("q", rewrite=False), acts)
    assert "rewrite" not in calls
    await run(env, AskInput("q", rewrite=True, hybrid=True), acts)
    assert "rewrite" not in calls


async def test_scope_reaches_retrieval(env):
    acts, seen = rewrite_stubs(0.8, "x")
    await run(env, AskInput("SEV1 要多快 ack？", scope=["handbook/"]), acts)
    assert seen["scope"] == ["handbook/"]


def route_stubs(label: str | None, top_score: float = 0.8):
    acts, seen = rewrite_stubs(top_score, "alt")

    @activity.defn(name="route_query")
    async def route_query(question: str) -> str:
        calls.append("route")
        if label is None:
            raise ApplicationError("model down", type="LLMRequestRejected", non_retryable=True)
        return label

    return acts + [route_query], seen


async def test_route_filter_scopes_retrieval_to_the_chosen_kb(env):
    acts, seen = route_stubs("handbook")
    r = await run(env, AskInput("SEV1 要多快 ack？", route="filter"), acts)
    assert sorted(calls) == ["generate", "retrieve", "rewrite", "route"]
    assert seen["scope"] == ["handbook/"] and r.route == "handbook"


async def test_route_boost_keeps_whole_index_and_prefers_the_kb(env):
    acts, seen = route_stubs("platform")
    await run(env, AskInput("核准頁在哪？", route="boost", route_boost=0.08), acts)
    assert seen["scope"] == [] and seen["prefer"] == (["platform-docs/", "runbooks/"], 0.08)


async def test_route_all_or_failure_searches_whole_index(env):
    for label in ("all", None):
        acts, seen = route_stubs(label)
        r = await run(env, AskInput("q", route="filter"), acts)
        assert seen["scope"] == [] and "prefer" not in seen and r.grounded


async def test_route_filter_falls_back_to_whole_index_when_kb_is_empty(env):
    from rag import route as route_mod
    route_mod.SCOPES["emptykb"] = ["empty/"]
    try:
        acts, seen = route_stubs("emptykb")
        r = await run(env, AskInput("q", route="filter"), acts)
    finally:
        del route_mod.SCOPES["emptykb"]
    assert calls.count("retrieve") == 2 and seen["scope"] == [] and r.grounded


async def test_explicit_scope_skips_routing(env):
    acts, seen = route_stubs("notes")
    await run(env, AskInput("q", scope=["handbook/"], route="filter"), acts)
    assert "route" not in calls and seen["scope"] == ["handbook/"]
