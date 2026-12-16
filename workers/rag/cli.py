"""Command-line client: ingest a directory of Markdown notes, or ask a question.

Ingest selects git-tracked Markdown only, honours .ragignore, rejects files with secret-like
values (rag/selection.py), then prunes stored documents that left the selection.

  python -m rag.cli ingest ~/Claude/Learning-Certification --prefix Learning-Certification
  python -m rag.cli ask "CKA 考試中 etcd 備份怎麼做？"

Connects to Temporal through the Gateway (TLS, local CA) unless TEMPORAL_ADDRESS is set.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import uuid
from dataclasses import asdict
from pathlib import Path

from temporalio.client import Client, WorkflowFailureError
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy

from . import TASK_QUEUE
from .models import AskInput, IngestInput, PruneInput
from .codec import codec_from_env, data_converter
from .selection import select
from .temporal_tls import tls_config
from .workflows import AskWorkflow, BackfillLexicalWorkflow, IngestDocumentWorkflow, PruneDocumentsWorkflow


async def connect() -> Client:
    # mTLS through the Gateway (TLS passthrough to the frontend); scripts/temporal-client-cert.sh
    # writes the client certificate this reads.
    addr = os.environ.get("TEMPORAL_ADDRESS", "temporal-api.localhost:443")
    return await Client.connect(addr, namespace=os.environ.get("TEMPORAL_NAMESPACE", "default"), tls=tls_config() or False,
                                data_converter=data_converter(codec_from_env()))


def workflow_id_for(path: str) -> str:
    return "ingest-" + re.sub(r"[^A-Za-z0-9._/-]", "_", path)[:200]


async def ingest(root: Path, prefix: str, concurrency: int, dry_run: bool, prune: bool) -> None:
    sel = select(root)
    for rel, reason in sel.excluded.items():
        print(f"EXCLUDE {rel}: {reason}")
    if dry_run:
        print(json.dumps({"included": len(sel.included), "excluded": len(sel.excluded)}))
        return
    client = await connect()
    files = [root / rel for rel in sel.included]
    sem = asyncio.Semaphore(concurrency)
    totals = {"ingested": 0, "skipped": 0, "chunks": 0, "failed": 0}

    async def one(p: Path) -> None:
        rel = f"{prefix}/{p.relative_to(root)}" if prefix else str(p.relative_to(root))
        text = p.read_text(encoding="utf-8", errors="replace")
        inp = IngestInput(rel, text, hashlib.sha256(text.encode()).hexdigest())
        async with sem:
            try:
                r = await client.execute_workflow(
                    IngestDocumentWorkflow.run, inp, id=workflow_id_for(rel), task_queue=TASK_QUEUE,
                    id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
                    id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
                )
            except WorkflowFailureError as e:
                totals["failed"] += 1
                print(f"FAIL {rel}: {e.cause}")
                return
        totals["skipped" if r.skipped else "ingested"] += 1
        totals["chunks"] += r.chunks

    await asyncio.gather(*(one(p) for p in files))
    removed: list[str] = []
    if prune and prefix and sel.included:
        r = await client.execute_workflow(
            PruneDocumentsWorkflow.run,
            PruneInput(prefix, [f"{prefix}/{rel}" for rel in sel.included]),
            id=f"prune-{prefix}", task_queue=TASK_QUEUE,
            id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
        )
        removed = r.removed
        for path in removed:
            print(f"REMOVED {path}")
    print(json.dumps({"files": len(files), "excluded": len(sel.excluded), "removed": len(removed), **totals}))


async def ask(question: str, top_k: int, min_score: float, hybrid: bool, rewrite: bool = True) -> None:
    client = await connect()
    r = await client.execute_workflow(
        AskWorkflow.run, AskInput(question, top_k, min_score, hybrid=hybrid, rewrite=rewrite),
        id=f"ask-{uuid.uuid4()}", task_queue=TASK_QUEUE,
    )
    print(r.answer, "\n")
    for s in r.sources:
        print(f"[{s.ref}] {s.path} > {s.heading}  ({s.score})")
    print(json.dumps({k: v for k, v in asdict(r).items() if k not in ("answer", "sources")}))


async def backfill_lexical() -> None:
    client = await connect()
    n = await client.execute_workflow(
        BackfillLexicalWorkflow.run, 500, id="backfill-lexical", task_queue=TASK_QUEUE)
    print(json.dumps({"chunks_updated": n}))


def main() -> None:
    ap = argparse.ArgumentParser(prog="rag")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("ingest")
    i.add_argument("root", type=Path)
    i.add_argument("--prefix", default="")
    i.add_argument("--concurrency", type=int, default=4)
    i.add_argument("--dry-run", action="store_true", help="only show what would be included")
    i.add_argument("--no-prune", dest="prune", action="store_false",
                   help="keep stored documents that are no longer in the selection")
    a = sub.add_parser("ask")
    a.add_argument("question")
    a.add_argument("--top-k", type=int, default=6)
    a.add_argument("--min-score", type=float, default=0.55)
    a.add_argument("--hybrid", action="store_true", help="vector + BM25 fused by RRF")
    a.add_argument("--rewrite", action=argparse.BooleanOptionalAction, default=True,
                   help="also search with an LLM-rewritten query (default on; --no-rewrite for the old behaviour)")
    sub.add_parser("backfill-lexical", help="build the lexical index for chunks ingested earlier")
    args = ap.parse_args()
    if args.cmd == "ingest":
        asyncio.run(ingest(args.root.expanduser(), args.prefix, args.concurrency, args.dry_run, args.prune))
    elif args.cmd == "backfill-lexical":
        asyncio.run(backfill_lexical())
    else:
        asyncio.run(ask(args.question, args.top_k, args.min_score, args.hybrid, args.rewrite))


if __name__ == "__main__":
    main()
