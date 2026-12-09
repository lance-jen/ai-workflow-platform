# Study-notes RAG assistant (first workflow)

Ask questions about the Markdown notes in the `Learning-Certification` repo and get answers in
Traditional Chinese with numbered citations to the exact file and heading.

```
rag.cli ingest ──► Temporal ──► IngestDocumentWorkflow ──► ingest_document activity
                                                               │ chunk by heading (code fences kept whole)
                                                               │ embed: LiteLLM ► bge-m3 (Mac mini)
                                                               ▼
                                                     Postgres "rag" + pgvector (HNSW, cosine)
rag.cli ask ─────► Temporal ──► AskWorkflow
                                  1. retrieve activity: embed question, top-k chunks
                                  2. best score < min_score? ─► "not in the notes" (no LLM call)
                                  3. generate activity: LiteLLM ► qwen3-8b, answer with [n] citations
```

## Use it

```bash
cd workers
uv run python -m rag.cli ingest ~/Claude/Learning-Certification --prefix Learning-Certification
uv run python -m rag.cli ask "etcd 要怎麼備份和還原？"
```

### What gets ingested

`rag/selection.py` decides, and `--dry-run` prints the decision without ingesting:

1. Only files **tracked by git**. Caches, build output and anything kept out of git stay out. A folder that is not a git repository is refused.
2. Only `*.md`, up to 400 KB.
3. Not matched by **`.ragignore`** in the root of the folder: one glob per line; `dir/` excludes a whole directory.
4. **No credential-like values**:
   - The scan looks for AWS key ids, private-key blocks, GitHub, Slack and OpenAI-style tokens, Google API keys and JWTs.
   - A hit rejects the whole file. The report names only the rule and the line, never the value.
   - Exam examples such as `password=p@ssw0rd` are deliberately not matched.
   - The worker runs the same scan again (`SecretDetected`, not retried), so a caller that skips the CLI cannot bypass it.

After ingesting, `PruneDocumentsWorkflow` deletes stored documents under the prefix that are no longer selected: deleted files, newly ignored files, and files rejected by the scan. `--no-prune` skips this. The workflow refuses an empty keep list, so a wrong path cannot wipe the index.

The CLI connects to Temporal through the Gateway (`temporal-api.aiops.localhost:443`, local CA).
Each run shows up in the Temporal UI (https://temporal.aiops.localhost): workflow ids are
`ingest-<path>` and `ask-<uuid>`. Re-running ingest skips files whose SHA-256 has not changed.

## Design choices

| Choice | Why |
|---|---|
| Temporal workflows, all I/O in activities | Retries, timeouts and history for every LLM and DB call; a crashed worker resumes instead of re-running everything |
| One workflow per document, id derived from the path | Temporal deduplicates concurrent ingests of the same file; one bad file fails alone |
| Refuse below `min_score` (0.55) without calling the LLM | Cheapest and most reliable hallucination guard. Measured: on-topic questions 0.66-0.79; off-topic ones (weather, films) about 0.50. At 0.5 a weather question slipped through and only the prompt rule stopped it |
| Budget and model-scope rejections are non-retryable (`LLMRequestRejected`) | Retrying a 4xx from LiteLLM only burns time; transient 5xx and timeouts still retry |
| Prompt treats `<context>` as data | Notes are untrusted input to the model (OWASP LLM01 indirect prompt injection) |
| No LangGraph here | The flow is linear and Temporal already orchestrates it; LangGraph comes with the multi-step triage agent |
| pgvector in the existing CNPG cluster | One more database, not one more system; the operator installs the extension, the `rag` role is not superuser |

## Security

- **LiteLLM key:** its own virtual key, `scripts/litellm-key.sh rag-worker apps qwen3-8b,bge-m3 5 600`.
  - Limited to two models, $5 per 30 days, 600 rpm.
  - Sealed into git; rotate it by running the script again with `--force`.
- **Network:**
  - The worker reaches only Temporal, LiteLLM, the OTel Collector and Postgres (`rag-worker-db-egress`).
  - Other workers in `apps` cannot reach Postgres, and the RAG worker cannot reach the internet. Both are checked by `scripts/verify-security.sh`.
- **Database:** the `rag` role owns only the `rag` database and cannot read Temporal or LiteLLM data (checked).
- **Image:**
  - Base image pinned by digest, dependencies locked by `uv.lock`.
  - Runs as non-root UID 10001 with a read-only root filesystem, all capabilities dropped and no ServiceAccount token.
- **Incident found while building this:**
  - The first sealed key had a trailing newline. httpx rejected the header, and its error printed the key into the worker log, which is shipped to Loki.
  - The key was revoked (it now gets 401) and re-issued. The script now writes keys without a newline, and the worker strips the key as well.

## Observability

Grafana dashboard **RAG assistant** (https://grafana.aiops.localhost/d/aiops-rag): questions, refusal rate, best-score distribution, p95 answer time, activity latency, worker saturation, tokens, shadow cost, ingest. Source: `deploy/platform/dashboards/rag.json` (dashboards as code; the UI copy is read-only).


| Signal | Where |
|---|---|
| Activity span ► HTTP ► LiteLLM proxy ► model call, one trace per LLM call | Phoenix (`RunActivity:retrieve`, `RunActivity:generate`) |
| `rag_retrieval_top_score` histogram, `rag_retrieval_below_threshold_total`, `rag_ingest_chunks_total` | Prometheus via OTel Collector |
| Temporal SDK metrics: activity latency, schedule-to-start, slots | Prometheus via PodMonitor on `:9090` |
| GenAI tokens, latency and cost by model and key alias (`rag-worker`) | Prometheus (LiteLLM OTel) |

## Evaluation

```bash
cd workers
uv run --group eval python -m eval.run_eval                       # full run, logged to Phoenix
uv run --group eval python -m eval.run_eval --min-score 0.6 --top-k 8 --name "try 0.6/8"
uv run --group eval python -m eval.run_eval --dry-run 3           # smoke test, nothing logged
```

- **Questions:** `eval/questions.yaml` has 22 in-scope questions across CKA, CKS, Istio, GitOps, Terraform, Vault, AWS and SRE, plus 5 out-of-scope questions.
- **Ground truth:**
  - Each in-scope question has a topic regex. Every git-tracked note with a heading matching it counts as an acceptable source.
  - The list is computed by the runner, so it is reproducible and not hand-picked.
  - The dataset name carries a content hash, so experiments are compared only on identical examples.
- **Where to see results:** in Phoenix, open Datasets, then `rag-notes-eval-<hash>`, then Experiments. Select two runs and use Compare to see per-question differences.
- **Evaluators:** all are code, not an LLM judge. They are deterministic, cost nothing, and no 8B model grades itself.

| Evaluator | Measures | Baseline (top_k 6, min_score 0.55) |
|---|---|---|
| `correct_behavior` | In scope: answered with an acceptable source. Out of scope: refused | **1.00** (27/27) |
| `retrieval_hit` | hit@6: at least one cited source is acceptable | **1.00** (22/22) |
| `source_precision` | Share of cited sources that are acceptable | **0.66** |
| `citation_valid` | Every `[n]` points at an existing source, and at least one is present | **1.00** |
| `refused_correctly` | Out-of-scope questions refused without an LLM call | **1.00** (5/5) |

Median time per question is 21 s.

How to read the baseline:

- **The set is too easy to rank changes.** Hit rate and refusals are already at 100 %. The next version needs harder cases:
  - questions phrased without the note's keywords
  - questions in English
  - questions that span two notes
  - near-miss out-of-scope questions, such as Kubernetes features that are not in the notes
- **`source_precision` has two causes.**
  - *Real cross-domain noise:* for the CodeDeploy blue/green question, 5 of 6 sources were Kubernetes blue-green notes. Retrieval matches the pattern, not the product.
  - *Under-counted ground truth:* for Aurora, the "unacceptable" sources are mock-exam pages about Aurora whose headings are question numbers, not topics. The heading rule cannot see them, so precision is a lower bound.
- **Possible improvements to measure with this set:**
  - Diversify sources: at most 2 chunks per file. Today the same file often fills several slots.
  - Add a domain filter, or rerank with a cross-encoder.
  - Mark mock-exam pages so the ground truth can include them.



```bash
scripts/build-workers.sh 0.1.3              # tests, docker build, kind load
# then bump the tag in deploy/apps/rag-worker/deployment.yaml, commit, push; Argo CD rolls it out
```

There is no registry: the image is loaded straight into the kind nodes. Signing and SBOM go into
the CI pipeline (roadmap).

## Next

- **Temporal Schedule** to re-ingest nightly, and delete chunks of files that were removed.
- **Evaluation in CI:** run `eval.run_eval` on pull requests that touch `workers/rag`, and fail the build when `correct_behavior` drops. This needs a CI runner that can reach Temporal and the Mac mini.
- **One trace per question:** start workflows with the tracing interceptor on the client too, so the activities of one question share a trace.
- **Claim-check for large notes:** the note text travels in the workflow input, and 300 KB notes exceed Temporal's 512 KB payload warning once JSON-escaped. Store the text in the database (or an object store) and pass a reference instead.
- **PII redaction** and Temporal payload encryption (codec), since questions and answers are stored in workflow history.
