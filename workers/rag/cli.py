"""Command-line client: ingest a directory of Markdown notes, or ask a question.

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
from temporalio.service import TLSConfig

from . import TASK_QUEUE
from .models import AskInput, IngestInput
from .workflows import AskWorkflow, IngestDocumentWorkflow

MAX_BYTES = 400_000  # skip generated dumps; notes are far smaller
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__"}


async def connect() -> Client:
    addr = os.environ.get("TEMPORAL_ADDRESS", "temporal-api.aiops.localhost:443")
    tls = None
    if addr.endswith(":443"):
        ca = Path(os.environ.get("AIOPS_CA", "~/.config/aiops-ca/ca.crt")).expanduser()
        tls = TLSConfig(server_root_ca_cert=ca.read_bytes())
    return await Client.connect(addr, namespace="default", tls=tls)


def workflow_id_for(path: str) -> str:
    return "ingest-" + re.sub(r"[^A-Za-z0-9._/-]", "_", path)[:200]


async def ingest(root: Path, prefix: str, concurrency: int) -> None:
    client = await connect()
    files = sorted(
        p for p in root.rglob("*.md")
        if not SKIP_DIRS.intersection(p.parts) and p.stat().st_size <= MAX_BYTES
    )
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
    print(json.dumps({"files": len(files), **totals}))


async def ask(question: str, top_k: int, min_score: float) -> None:
    client = await connect()
    r = await client.execute_workflow(
        AskWorkflow.run, AskInput(question, top_k, min_score),
        id=f"ask-{uuid.uuid4()}", task_queue=TASK_QUEUE,
    )
    print(r.answer, "\n")
    for s in r.sources:
        print(f"[{s.ref}] {s.path} > {s.heading}  ({s.score})")
    print(json.dumps({k: v for k, v in asdict(r).items() if k not in ("answer", "sources")}))


def main() -> None:
    ap = argparse.ArgumentParser(prog="rag")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("ingest")
    i.add_argument("root", type=Path)
    i.add_argument("--prefix", default="")
    i.add_argument("--concurrency", type=int, default=4)
    a = sub.add_parser("ask")
    a.add_argument("question")
    a.add_argument("--top-k", type=int, default=6)
    a.add_argument("--min-score", type=float, default=0.5)
    args = ap.parse_args()
    if args.cmd == "ingest":
        asyncio.run(ingest(args.root.expanduser(), args.prefix, args.concurrency))
    else:
        asyncio.run(ask(args.question, args.top_k, args.min_score))


if __name__ == "__main__":
    main()
