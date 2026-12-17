"""The golden set must be consistent with the documents it labels (eval/golden.yaml).

Every listed source exists, and every required fact appears in at least one of the question's
sources, so a failing fact_recall means the answer missed it, not that the label is wrong.
Runs without the eval dependency group: only PyYAML and the repo files are needed.
"""

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
ROOTS = {"handbook": REPO / "corpus" / "handbook", "platform-docs": REPO / "docs"}
GOLDEN = yaml.safe_load((REPO / "workers" / "eval" / "golden.yaml").read_text())


def local(path: str) -> Path:
    prefix, rel = path.split("/", 1)
    return ROOTS[prefix] / rel


def norm(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


@pytest.mark.parametrize("item", GOLDEN["in_scope"], ids=lambda i: i["id"])
def test_sources_exist_and_contain_the_facts(item):
    paths = {p for g in item.get("groups") or [item["sources"]] for p in g}
    for p in paths:
        assert local(p).is_file(), p
    text = norm("\n".join(local(p).read_text() for p in paths))
    for fact in item["facts"]:
        assert any(norm(alt) in text for alt in fact.split("|")), f"{item['id']}: {fact!r} not in sources"


def test_ids_are_unique_and_out_of_scope_is_present():
    ids = [i["id"] for i in GOLDEN["in_scope"] + GOLDEN["out_of_scope"]]
    assert len(ids) == len(set(ids))
    assert len(GOLDEN["out_of_scope"]) >= 5


def test_fact_matching():
    pytest.importorskip("phoenix.client")
    from eval.run_eval import fact_matches, fact_recall, mrr
    assert fact_matches("SEV1 要在 5分鐘 內 ack", ["5 分鐘|5 min", "IC"]) == [True, False]
    exp = {"should_refuse": False, "acceptable_sources": ["h/a.md"], "facts": ["5 分鐘", "IC"]}
    out = {"answer": "5 分鐘內確認，IC 指揮 [1]", "grounded": True, "sources": ["h/x.md", "h/a.md"]}
    assert fact_recall(out, exp)[0] == 1.0
    assert mrr(out, exp)[0] == 0.5
    refused = {"answer": "筆記中沒有找到", "grounded": False, "sources": []}
    assert fact_recall(refused, exp)[0] == 0.0 and mrr(refused, exp)[0] == 0.0
