"""Run the RAG evaluation set as a Phoenix experiment.

  uv run --group eval python -m eval.run_eval                 # full run, logged to Phoenix
  uv run --group eval python -m eval.run_eval --dry-run 3     # 3 examples, nothing logged
  uv run --group eval python -m eval.run_eval --min-score 0.6 --top-k 8   # compare settings

Each example runs the real AskWorkflow through Temporal (same path as `rag.cli ask`), so the
numbers include retrieval, the refusal threshold and the model. Code evaluators only: they are
deterministic, free, and do not depend on an 8B model judging itself.

  correct_behavior  in scope: answered and cited an acceptable note; out of scope: refused
  retrieval_hit     in scope: at least one cited source is an acceptable note (hit@k)
  source_precision  in scope: share of cited sources that are acceptable notes
  citation_valid    answered: every [n] in the answer refers to an existing source, and there is one
  refused_correctly out of scope: refused without calling the LLM

Acceptable notes per question = git-tracked notes with a heading matching the question's topic
regex (eval/questions.yaml), computed here so the ground truth is reproducible.

`--set golden` runs eval/golden.yaml instead: hand-labelled questions about the company handbook
and the platform docs, with acceptable source files and the facts a correct answer must contain.
It adds two evaluators:
  fact_recall       answered: share of required facts present in the answer (0 when refused)
  mrr               in scope: 1 / rank of the first acceptable source among the cited chunks
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import uuid
from pathlib import Path

import httpx
import yaml
from phoenix.client import Client

from rag import TASK_QUEUE
from rag.cli import connect
from rag.models import AskInput
from rag.workflows import AskWorkflow

HERE = Path(__file__).parent
NOTES = Path(os.environ.get("RAG_NOTES_ROOT", "~/Claude/Learning-Certification")).expanduser()
PREFIX = "Learning-Certification"
PHOENIX = "https://phoenix.aiops.localhost"
CA = Path(os.environ.get("AIOPS_CA", "~/.config/aiops-ca/ca.crt")).expanduser()
NA = (None, "n/a", "not applicable to this example")


def trust_local_ca() -> None:
    # Experiment task traces go out through the OTLP/HTTP exporter (requests), which does not use
    # our httpx client: point it at the local CA as well, or every span export fails TLS.
    os.environ.setdefault("OTEL_EXPORTER_OTLP_CERTIFICATE", str(CA))
    os.environ.setdefault("REQUESTS_CA_BUNDLE", str(CA))


def phoenix_client() -> Client:
    key = os.environ.get("PHOENIX_API_KEY") or subprocess.run(
        ["kubectl", "--context", "kind-aiops", "-n", "observability", "get", "secret",
         "phoenix-secret", "-o", "jsonpath={.data.PHOENIX_ADMIN_SECRET}"],
        check=True, capture_output=True, text=True).stdout
    if not os.environ.get("PHOENIX_API_KEY"):
        import base64
        key = base64.b64decode(key).decode()
    http = httpx.Client(base_url=PHOENIX, verify=str(CA),
                        headers={"Authorization": f"Bearer {key}"}, timeout=60)
    return Client(base_url=PHOENIX, api_key=key, http_client=http)


def acceptable_sources(topic: str) -> list[str]:
    rx = re.compile(topic)
    files = subprocess.run(["git", "-C", str(NOTES), "ls-files", "*.md"],
                           check=True, capture_output=True, text=True).stdout.split()
    out = []
    for f in files:
        heads = [l for l in (NOTES / f).read_text(errors="replace").splitlines()
                 if re.match(r"#{1,4} ", l)]
        if any(rx.search(h) for h in heads):
            out.append(f"{PREFIX}/{f}")
    return out


def build_examples() -> list[dict]:
    q = yaml.safe_load((HERE / "questions.yaml").read_text())
    ex = []
    for item in q["in_scope"]:
        # `topics` (cross-note questions): one acceptable-source group per topic; the answer
        # should cite every group. `topic`: a single group.
        groups = [acceptable_sources(t) for t in item.get("topics", [item.get("topic")])]
        ex.append({"input": {"question": item["question"]},
                   "output": {"should_refuse": False,
                              "acceptable_sources": sorted({f for g in groups for f in g}),
                              "source_groups": groups},
                   "metadata": {"id": item["id"], "scope": "in", "kind": item.get("kind", "basic")}})
    for item in q["out_of_scope"]:
        ex.append({"input": {"question": item["question"]},
                   "output": {"should_refuse": True, "acceptable_sources": [], "source_groups": []},
                   "metadata": {"id": item["id"], "scope": "out", "kind": item.get("kind", "off-topic")}})
    return ex


def build_golden_examples() -> list[dict]:
    q = yaml.safe_load((HERE / "golden.yaml").read_text())
    ex = []
    for item in q["in_scope"]:
        groups = item.get("groups") or [item["sources"]]
        ex.append({"input": {"question": item["question"]},
                   "output": {"should_refuse": False,
                              "acceptable_sources": sorted({f for g in groups for f in g}),
                              "source_groups": groups, "facts": item["facts"],
                              "reference": item["reference"]},
                   "metadata": {"id": item["id"], "scope": "in", "kind": item.get("kind", "basic"),
                                "corpus": groups[0][0].split("/")[0]}})
    for item in q["out_of_scope"]:
        ex.append({"input": {"question": item["question"]},
                   "output": {"should_refuse": True, "acceptable_sources": [], "source_groups": [],
                              "facts": [], "reference": ""},
                   "metadata": {"id": item["id"], "scope": "out", "kind": item.get("kind", "off-topic")}})
    return ex


DATASETS = {
    "notes": ("rag-notes-eval", build_examples,
              "Study-notes RAG eval: in-scope questions with acceptable source notes, plus out-of-scope "
              "questions that must be refused (workers/eval/questions.yaml)"),
    "golden": ("rag-golden", build_golden_examples,
               "Golden set: company handbook + platform docs, hand-labelled sources and required facts, "
               "plus near-miss questions that must be refused (workers/eval/golden.yaml)"),
}


def get_or_create_dataset(client: Client, examples: list[dict], prefix: str = "rag-notes-eval",
                          description: str = DATASETS["notes"][2]):
    # Name carries a content hash: editing questions.yaml (or the notes' headings) yields a new
    # dataset, so experiments are only ever compared on identical examples.
    digest = hashlib.sha256(json.dumps(examples, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:8]
    name = f"{prefix}-{digest}"
    try:
        return client.datasets.get_dataset(dataset=name)
    except Exception:
        return client.datasets.create_dataset(
            name=name,
            inputs=[e["input"] for e in examples],
            outputs=[e["output"] for e in examples],
            metadata=[e["metadata"] for e in examples],
            dataset_description=description,
        )


# Golden questions belong to one knowledge base; with --scope kb each is asked through that
# knowledge base's rag-api model (rag/api.py MODELS), as a user would pick it in Open WebUI.
KB_MODEL = {"handbook": "handbook-rag", "platform-docs": "platform-rag"}


def golden_corpus() -> dict[str, str]:
    """Question id -> knowledge base, for in-scope (from the sources) and out-of-scope items."""
    q = yaml.safe_load((HERE / "golden.yaml").read_text())
    out = {i["id"]: (i.get("groups") or [i["sources"]])[0][0].split("/")[0] for i in q["in_scope"]}
    out.update({i["id"]: i["corpus"] for i in q["out_of_scope"]})
    return out


def make_task(top_k: int, min_score: float, max_per_file: int, keyword_boost: float, hybrid: bool,
              rewrite: bool = True, scope_kb: bool = False, route: str = "", route_boost: float = 0.1):
    from rag.api import MODELS
    corpus = golden_corpus() if scope_kb else {}

    async def ask(question: str, scope: list[str]) -> dict:
        client = await connect()
        r = await client.execute_workflow(
            AskWorkflow.run,
            AskInput(question, top_k, min_score, max_per_file=max_per_file, keyword_boost=keyword_boost,
                     hybrid=hybrid, rewrite=rewrite, scope=scope, route=route, route_boost=route_boost),
            id=f"eval-{uuid.uuid4()}", task_queue=TASK_QUEUE)
        return {"answer": r.answer, "grounded": r.grounded,
                "sources": [s.path for s in r.sources], "scores": [s.score for s in r.sources],
                "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
                "search_query": r.search_query, "route": r.route}

    def task(input, metadata) -> dict:  # noqa: A002 - Phoenix binds by parameter name
        scope = MODELS[KB_MODEL[corpus[metadata["id"]]]] if scope_kb else []
        return asyncio.run(ask(input["question"], list(scope)))
    return task


# ---- evaluators (Phoenix binds arguments by name: output = task result, expected = example output)

# The system prompt's phrase for "not covered" ("文件中沒有" since 2026-12-17, "筆記中沒有" before).
DECLINE = re.compile(r"(筆記|文件)中沒有")


def declined(output) -> bool:
    """Refused by the retrieval gate, or the model itself said the documents do not cover it."""
    return not output["grounded"] or (bool(DECLINE.search(output["answer"]))
                                      and not re.search(r"\[\d+\]", output["answer"]))


def correct_behavior(output, expected):
    if expected["should_refuse"]:
        ok = declined(output)
        how = ("gate" if not output["grounded"] else "model") if ok else "answered"
        return (1.0 if ok else 0.0, "refused" if ok else "answered", f"must refuse; refused by: {how}")
    hit = bool(set(output["sources"]) & set(expected["acceptable_sources"]))
    if not output["grounded"]:
        return (0.0, "wrongly refused", "in scope but best score below min_score")
    return (1.0 if hit else 0.0, "grounded+hit" if hit else "answered, no acceptable source", "")


def retrieval_hit(output, expected):
    if expected["should_refuse"]:
        return NA
    hit = bool(set(output["sources"]) & set(expected["acceptable_sources"]))
    return (1.0 if hit else 0.0, "hit" if hit else "miss", f'{len(output["sources"])} cited sources')


def source_precision(output, expected):
    if expected["should_refuse"] or not output["sources"]:
        return NA
    good = sum(s in set(expected["acceptable_sources"]) for s in output["sources"])
    return (good / len(output["sources"]), None, f'{good}/{len(output["sources"])} sources acceptable')


def citation_valid(output):
    if declined(output):
        return NA
    refs = [int(n) for n in re.findall(r"\[(\d+)\]", output["answer"])]
    if not refs:
        return (0.0, "no citation", "answer has no [n]")
    bad = [n for n in refs if n < 1 or n > len(output["sources"])]
    return (0.0 if bad else 1.0, "invalid ref" if bad else "valid", f"refs {sorted(set(refs))}")


def refused_correctly(output, expected):
    if not expected["should_refuse"]:
        return NA
    ok = not output["grounded"] and output["input_tokens"] == 0
    return (1.0 if ok else 0.0, "refused, no LLM call" if ok else "reached the LLM", "")


def topic_coverage(output, expected):
    """Cross-note questions: share of required source groups that at least one citation covers."""
    groups = expected.get("source_groups") or []
    if expected["should_refuse"] or len(groups) < 2:
        return NA
    cited = set(output["sources"])
    covered = sum(bool(cited & set(g)) for g in groups)
    return (covered / len(groups), None, f"{covered}/{len(groups)} topics cited")


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def fact_matches(answer: str, facts: list[str]) -> list[bool]:
    """Each fact is "alt1|alt2|..."; it matches when any alternative is in the answer."""
    a = _norm(answer)
    return [any(_norm(alt) in a for alt in fact.split("|") if alt.strip()) for fact in facts]


def fact_recall(output, expected):
    facts = expected.get("facts") or []
    if expected["should_refuse"] or not facts:
        return NA
    if declined(output):
        return (0.0, "refused", f"0/{len(facts)} facts")
    hits = fact_matches(output["answer"], facts)
    missing = [f for f, h in zip(facts, hits) if not h]
    return (sum(hits) / len(facts), None, "missing: " + "; ".join(missing) if missing else "all facts")


def mrr(output, expected):
    if expected["should_refuse"]:
        return NA
    ok = set(expected["acceptable_sources"])
    rank = next((i for i, s in enumerate(output["sources"], start=1) if s in ok), 0)
    return (1.0 / rank if rank else 0.0, None, f"first acceptable at rank {rank}" if rank else "none cited")


EVALUATORS = [correct_behavior, retrieval_hit, source_precision, citation_valid, refused_correctly,
              topic_coverage]
GOLDEN_EVALUATORS = EVALUATORS + [fact_recall, mrr]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top-k", type=int, default=6)
    ap.add_argument("--min-score", type=float, default=0.55)
    ap.add_argument("--max-per-file", type=int, default=0, help="0 = no per-file cap")
    ap.add_argument("--keyword-boost", type=float, default=0.0)
    ap.add_argument("--hybrid", action="store_true", help="vector + BM25 fused by RRF")
    ap.add_argument("--rewrite", action=argparse.BooleanOptionalAction, default=True,
                   help="also search with an LLM-rewritten query (default on; --no-rewrite for the old behaviour)")
    ap.add_argument("--dry-run", type=int, default=0, help="run N examples without logging")
    ap.add_argument("--name", default="")
    ap.add_argument("--route", choices=["", "filter", "boost"], default="",
                    help="knowledge-base routing when no scope is given (rag/route.py)")
    ap.add_argument("--route-boost", type=float, default=0.1)
    ap.add_argument("--scope", choices=["all", "kb"], default="all",
                    help="golden set only: all = search the whole index; kb = each question's knowledge base")
    ap.add_argument("--set", dest="which", choices=sorted(DATASETS), default="notes",
                    help="notes = study notes (questions.yaml); golden = handbook + platform docs (golden.yaml)")
    args = ap.parse_args()

    trust_local_ca()
    client = phoenix_client()
    prefix, builder, description = DATASETS[args.which]
    examples = builder()
    dataset = get_or_create_dataset(client, examples, prefix, description)
    print(f"dataset {dataset.name}: {len(examples)} examples")
    client.experiments.run_experiment(
        dataset=dataset,
        task=make_task(args.top_k, args.min_score, args.max_per_file, args.keyword_boost, args.hybrid,
                       args.rewrite, scope_kb=args.which == "golden" and args.scope == "kb",
                       route=args.route, route_boost=args.route_boost),
        evaluators=GOLDEN_EVALUATORS if args.which == "golden" else EVALUATORS,
        experiment_name=args.name or f"top_k={args.top_k} min_score={args.min_score}",
        experiment_metadata={"top_k": args.top_k, "min_score": args.min_score,
                             "max_per_file": args.max_per_file, "keyword_boost": args.keyword_boost,
                             "hybrid": args.hybrid, "rewrite": args.rewrite, "set": args.which,
                             "scope": args.scope, "route": args.route, "route_boost": args.route_boost,
                             "model": "qwen3-8b",
                             "embedding": "bge-m3"},
        dry_run=args.dry_run or False,
        timeout=400,
        retries=1,
    )


if __name__ == "__main__":
    main()
