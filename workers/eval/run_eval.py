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
        ex.append({"input": {"question": item["question"]},
                   "output": {"should_refuse": False, "acceptable_sources": acceptable_sources(item["topic"])},
                   "metadata": {"id": item["id"], "scope": "in", "domain": item["id"].split("-")[0]}})
    for item in q["out_of_scope"]:
        ex.append({"input": {"question": item["question"]},
                   "output": {"should_refuse": True, "acceptable_sources": []},
                   "metadata": {"id": item["id"], "scope": "out", "domain": "oos"}})
    return ex


def get_or_create_dataset(client: Client, examples: list[dict]):
    # Name carries a content hash: editing questions.yaml (or the notes' headings) yields a new
    # dataset, so experiments are only ever compared on identical examples.
    digest = hashlib.sha256(json.dumps(examples, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:8]
    name = f"rag-notes-eval-{digest}"
    try:
        return client.datasets.get_dataset(dataset=name)
    except Exception:
        return client.datasets.create_dataset(
            name=name,
            inputs=[e["input"] for e in examples],
            outputs=[e["output"] for e in examples],
            metadata=[e["metadata"] for e in examples],
            dataset_description="Study-notes RAG eval: in-scope questions with acceptable source notes, "
                                "plus out-of-scope questions that must be refused (workers/eval/questions.yaml)",
        )


def make_task(top_k: int, min_score: float):
    async def ask(question: str) -> dict:
        client = await connect()
        r = await client.execute_workflow(
            AskWorkflow.run, AskInput(question, top_k, min_score),
            id=f"eval-{uuid.uuid4()}", task_queue=TASK_QUEUE)
        return {"answer": r.answer, "grounded": r.grounded,
                "sources": [s.path for s in r.sources], "scores": [s.score for s in r.sources],
                "input_tokens": r.input_tokens, "output_tokens": r.output_tokens}

    def task(input) -> dict:  # noqa: A002 - Phoenix binds by parameter name
        return asyncio.run(ask(input["question"]))
    return task


# ---- evaluators (Phoenix binds arguments by name: output = task result, expected = example output)

def correct_behavior(output, expected):
    if expected["should_refuse"]:
        ok = not output["grounded"]
        return (1.0 if ok else 0.0, "refused" if ok else "answered", "out of scope: must refuse")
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
    if not output["grounded"]:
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


EVALUATORS = [correct_behavior, retrieval_hit, source_precision, citation_valid, refused_correctly]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top-k", type=int, default=6)
    ap.add_argument("--min-score", type=float, default=0.55)
    ap.add_argument("--dry-run", type=int, default=0, help="run N examples without logging")
    ap.add_argument("--name", default="")
    args = ap.parse_args()

    trust_local_ca()
    client = phoenix_client()
    examples = build_examples()
    dataset = get_or_create_dataset(client, examples)
    print(f"dataset {dataset.name}: {len(examples)} examples")
    client.experiments.run_experiment(
        dataset=dataset,
        task=make_task(args.top_k, args.min_score),
        evaluators=EVALUATORS,
        experiment_name=args.name or f"top_k={args.top_k} min_score={args.min_score}",
        experiment_metadata={"top_k": args.top_k, "min_score": args.min_score, "model": "qwen3-8b",
                             "embedding": "bge-m3"},
        dry_run=args.dry_run or False,
        timeout=400,
        retries=1,
    )


if __name__ == "__main__":
    main()
