"""Evaluator logic (pure functions). Skipped when the eval dependency group is not installed."""

import pytest

pytest.importorskip("phoenix.client")
from eval.run_eval import (  # noqa: E402
    citation_valid, correct_behavior, refused_correctly, retrieval_hit, source_precision,
)

IN = {"should_refuse": False, "acceptable_sources": ["L/a.md", "L/b.md"]}
OUT = {"should_refuse": True, "acceptable_sources": []}


def ans(sources, grounded=True, text="see [1]", tokens=100):
    return {"answer": text, "grounded": grounded, "sources": sources, "input_tokens": tokens}


def test_in_scope_hit_and_precision():
    o = ans(["L/a.md", "L/x.md"])
    assert correct_behavior(o, IN)[0] == 1.0
    assert retrieval_hit(o, IN)[0] == 1.0
    assert source_precision(o, IN)[0] == 0.5


def test_in_scope_wrong_refusal_and_miss():
    assert correct_behavior(ans([], grounded=False, tokens=0), IN)[1] == "wrongly refused"
    assert retrieval_hit(ans(["L/x.md"]), IN)[0] == 0.0


def test_out_of_scope():
    refused = ans([], grounded=False, text="no", tokens=0)
    assert correct_behavior(refused, OUT)[0] == 1.0
    assert refused_correctly(refused, OUT)[0] == 1.0
    assert retrieval_hit(refused, OUT)[0] is None          # not applicable
    leaked = ans(["L/x.md"], grounded=True, tokens=900)
    assert correct_behavior(leaked, OUT)[0] == 0.0 and refused_correctly(leaked, OUT)[0] == 0.0


def test_citations():
    assert citation_valid(ans(["L/a.md"], text="x [1]"))[0] == 1.0
    assert citation_valid(ans(["L/a.md"], text="x [2]"))[0] == 0.0
    assert citation_valid(ans(["L/a.md"], text="no refs"))[1] == "no citation"


def test_near_miss_refused_by_the_model_counts_as_refusal():
    from eval.run_eval import correct_behavior as cb
    said_no = ans(["L/x.md"], grounded=True, text="筆記中沒有這部分。", tokens=900)
    assert cb(said_no, OUT)[0] == 1.0 and "model" in cb(said_no, OUT)[2]
    assert refused_correctly(said_no, OUT)[0] == 0.0     # strict: it still cost an LLM call
    assert citation_valid(said_no)[0] is None


def test_topic_coverage_for_cross_note_questions():
    from eval.run_eval import topic_coverage
    exp = {"should_refuse": False, "acceptable_sources": ["L/a.md", "L/b.md"],
           "source_groups": [["L/a.md"], ["L/b.md"]]}
    assert topic_coverage(ans(["L/a.md"]), exp)[0] == 0.5
    assert topic_coverage(ans(["L/a.md", "L/b.md"]), exp)[0] == 1.0
    assert topic_coverage(ans(["L/a.md"]), IN)[0] is None  # single-topic question
