# 學習筆記 RAG 助理（第一個 workflow）· Study-notes RAG assistant (first workflow)

對 `Learning-Certification` repo 裡的 Markdown 筆記提問，得到繁體中文回答，並附上編號引用，指到確切的檔案和標題。

Ask questions about the Markdown notes in the `Learning-Certification` repo and get answers in Traditional Chinese, with numbered citations to the exact file and heading.

```
rag.cli ingest ──► Temporal ──► IngestDocumentWorkflow ──► ingest_document activity
                                                               │ 依標題切塊（code fence 保持完整 · code fences kept whole）
                                                               │ embed: LiteLLM ► bge-m3 (Mac mini)
                                                               ▼
                                                     Postgres "rag" + pgvector (HNSW, cosine)
rag.cli ask ─────► Temporal ──► AskWorkflow
                                  1. retrieve activity：embed 問題、取 top-k 片段 · embed question, top-k chunks
                                  2. 最高分 < min_score？─► 「筆記中沒有」，不呼叫 LLM · "not in the notes" (no LLM call)
                                  3. generate activity：LiteLLM ► qwen3-8b，附 [n] 引用回答 · answer with [n] citations
```

架構圖與逐步使用說明見 [overview.md](overview.md)。
Architecture diagrams and a step-by-step guide are in [overview.md](overview.md).

## 使用 · Use it

```bash
cd workers
uv run python -m rag.cli ingest ~/Claude/Learning-Certification --prefix Learning-Certification
uv run python -m rag.cli ask "etcd 要怎麼備份和還原？"
```

### 哪些檔案會被匯入 · What gets ingested

由 `rag/selection.py` 決定；加上 `--dry-run` 只印出判斷結果，不實際匯入。
`rag/selection.py` decides, and `--dry-run` prints the decision without ingesting.

1. **只匯入 git 追蹤的檔案。** 快取、build 產物和沒進 git 的檔案都不會進來；不是 git repo 的資料夾會直接拒絕。
   **Only files tracked by git.** Caches, build output and anything kept out of git stay out. A folder that is not a git repository is refused.
2. **只匯入 `*.md`，且不超過 400 KB。**
   **Only `*.md`, up to 400 KB.**
3. **排除 `.ragignore` 列出的路徑。** `.ragignore` 放在資料夾根目錄，每行一個 glob；`dir/` 代表整個目錄。
   **Not matched by `.ragignore`** in the root of the folder: one glob per line; `dir/` excludes a whole directory.
4. **不能含疑似憑證的值：**
   - **掃描範圍：** AWS key id、私鑰區塊、GitHub / Slack / OpenAI 格式的 token、Google API key、JWT。
   - **命中就整份拒絕：** 報告只寫規則和行號，絕不印出值。
   - **刻意不攔截考試範例：** 例如 `password=p@ssw0rd`。
   - **Worker 端再掃一次：** 拋出 `SecretDetected`，不重試，所以繞過 CLI 的呼叫者也躲不掉。

   **No credential-like values:**
   - **What is scanned:** AWS key ids, private-key blocks, GitHub, Slack and OpenAI-style tokens, Google API keys and JWTs.
   - **A hit rejects the whole file:** the report names only the rule and the line, never the value.
   - **Exam examples are deliberately not matched:** e.g. `password=p@ssw0rd`.
   - **The worker scans again:** `SecretDetected`, not retried, so a caller that skips the CLI cannot bypass it.

**匯入後清理（prune）：** `PruneDocumentsWorkflow` 會刪除 prefix 底下已不再被選中的文件，包括：
- 已刪除的檔案
- 新加入忽略清單的檔案
- 被掃描拒絕的檔案

`--no-prune` 可跳過這一步。保留清單是空的時候，這個 workflow 會拒絕執行，避免路徑打錯把整個索引清空。

**Pruning after ingest:** `PruneDocumentsWorkflow` deletes stored documents under the prefix that are no longer selected:
- deleted files
- newly ignored files
- files rejected by the scan

`--no-prune` skips this. The workflow refuses an empty keep list, so a wrong path cannot wipe the index.

**連線與重跑：**
- CLI 經 Gateway 連到 Temporal（`temporal-api.aiops.localhost:443`，本機 CA）。
- 每次執行都會出現在 Temporal UI（https://temporal.aiops.localhost ），workflow id 是 `ingest-<path>` 和 `ask-<uuid>`。
- 重跑匯入時，SHA-256 沒變的檔案會略過。

**Connection and re-runs:**
- The CLI connects to Temporal through the Gateway (`temporal-api.aiops.localhost:443`, local CA).
- Each run shows up in the Temporal UI (https://temporal.aiops.localhost); workflow ids are `ingest-<path>` and `ask-<uuid>`.
- Re-running ingest skips files whose SHA-256 has not changed.

## 設計選擇 · Design choices

| 選擇 · Choice | 理由 · Why |
|---|---|
| Temporal workflow，所有 I/O 都在 activity<br/>Temporal workflows, all I/O in activities | 每次 LLM 和 DB 呼叫都有重試、逾時和歷史；worker 當機後從中斷處續跑，不用全部重來<br/>Retries, timeouts and history for every LLM and DB call; a crashed worker resumes instead of re-running everything |
| 每份文件一個 workflow，id 由路徑決定<br/>One workflow per document, id derived from the path | Temporal 會去除同一檔案的重複匯入；一個壞檔案只會自己失敗<br/>Temporal deduplicates concurrent ingests of the same file; one bad file fails alone |
| 分數低於 `min_score`（0.55）就拒答，不呼叫 LLM<br/>Refuse below `min_score` (0.55) without calling the LLM | 最便宜也最可靠的防幻覺手段。實測：相關問題 0.66-0.79，無關問題（天氣、電影）約 0.50。門檻 0.5 時有一題天氣問題漏過，只靠 prompt 規則擋下<br/>Cheapest and most reliable hallucination guard. Measured: on-topic questions 0.66-0.79; off-topic ones (weather, films) about 0.50. At 0.5 a weather question slipped through and only the prompt rule stopped it |
| 預算或模型範圍被拒時不重試（`LLMRequestRejected`）<br/>Budget and model-scope rejections are non-retryable (`LLMRequestRejected`) | 重試 LiteLLM 的 4xx 只是浪費時間；暫時性的 5xx 和逾時仍會重試<br/>Retrying a 4xx from LiteLLM only burns time; transient 5xx and timeouts still retry |
| Prompt 把 `<context>` 當成資料<br/>Prompt treats `<context>` as data | 筆記對模型來說是不可信的輸入（OWASP LLM01 間接 prompt injection）<br/>Notes are untrusted input to the model (OWASP LLM01 indirect prompt injection) |
| 這裡不用 LangGraph<br/>No LangGraph here | 流程是線性的，Temporal 已經負責編排；LangGraph 留給多步驟的 triage agent<br/>The flow is linear and Temporal already orchestrates it; LangGraph comes with the multi-step triage agent |
| pgvector 放在既有的 CNPG 叢集<br/>pgvector in the existing CNPG cluster | 多一個資料庫，而不是多一套系統；extension 由 operator 安裝，`rag` role 不是 superuser<br/>One more database, not one more system; the operator installs the extension, and the `rag` role is not a superuser |
| 可選的重新排序（`rag/rerank.py`）<br/>Optional reranking (`rag/rerank.py`) | 先多取 5 倍候選，再套每檔上限和關鍵字加分；拒答門檻仍用原始 cosine 分數。是否預設開啟由評估結果決定<br/>Over-fetch 5x, then apply a per-file cap and a keyword bonus; the refusal gate still uses the raw cosine score. Whether it is on by default is decided by the evaluation |

## 安全 · Security

- **LiteLLM 金鑰 · LiteLLM key:** 專屬的 virtual key（own virtual key）：`scripts/litellm-key.sh rag-worker apps qwen3-8b,bge-m3 5 600`。
  - 只能用兩個模型、每 30 天 $5、600 rpm。
    Limited to two models, $5 per 30 days, 600 rpm.
  - 封裝成 SealedSecret 進 git；加 `--force` 重跑腳本即可輪替。
    Sealed into git; rotate it by running the script again with `--force`.
- **網路 · Network:**
  - Worker 只能連 Temporal、LiteLLM、OTel Collector 和 Postgres（`rag-worker-db-egress`）。
    The worker reaches only Temporal, LiteLLM, the OTel Collector and Postgres (`rag-worker-db-egress`).
  - `apps` 裡其他 worker 連不到 Postgres，RAG worker 也不能上網；兩者都由 `scripts/verify-security.sh` 檢查。
    Other workers in `apps` cannot reach Postgres, and the RAG worker cannot reach the internet; both are checked by `scripts/verify-security.sh`.
- **資料庫 · Database:** `rag` role 只擁有 `rag` 資料庫，讀不到 Temporal 或 LiteLLM 的資料（已驗證）。
  The `rag` role owns only the `rag` database and cannot read Temporal or LiteLLM data (checked).
- **Image：**
  - Base image 以 digest 固定，相依套件由 `uv.lock` 鎖定。
    Base image pinned by digest, dependencies locked by `uv.lock`.
  - 以非 root（UID 10001）執行，root filesystem 唯讀、拿掉所有 capability、不掛 ServiceAccount token。
    Runs as non-root UID 10001 with a read-only root filesystem, all capabilities dropped and no ServiceAccount token.
- **開發過程中發現的事件 · Incident found while building this:**
  - 第一把封裝的金鑰結尾多了換行。httpx 拒絕這個 header，錯誤訊息把金鑰印進 worker log，而 log 會送進 Loki。
    The first sealed key had a trailing newline. httpx rejected the header, and its error printed the key into the worker log, which is shipped to Loki.
  - 該金鑰已撤銷（現在會回 401）並重新簽發。腳本現在寫入時不帶換行，worker 也會去掉頭尾空白。
    The key was revoked (it now gets 401) and re-issued. The script now writes keys without a newline, and the worker strips the key as well.

## 可觀測性 · Observability

Grafana 儀表板 **RAG assistant**（https://grafana.aiops.localhost/d/aiops-rag ）的內容：
- 提問數、拒答率、最高分分布
- p95 回答時間、activity 延遲、worker 飽和度
- token、影子成本、匯入量

來源是 `deploy/platform/dashboards/rag.json`：儀表板即程式碼，UI 上的副本是唯讀的。

The Grafana dashboard **RAG assistant** (https://grafana.aiops.localhost/d/aiops-rag) shows:
- questions, refusal rate, best-score distribution
- p95 answer time, activity latency, worker saturation
- tokens, shadow cost, ingest

Source: `deploy/platform/dashboards/rag.json` (dashboards as code; the UI copy is read-only).

| 訊號 · Signal | 位置 · Where |
|---|---|
| Activity span ► HTTP ► LiteLLM proxy ► 模型呼叫；retrieve 是 OpenInference RETRIEVER span，含每個片段的內容和分數<br/>Activity span ► HTTP ► LiteLLM proxy ► model call; retrieve is an OpenInference RETRIEVER span with each chunk's content and score | Phoenix（`RunActivity:retrieve`、`RunActivity:generate`） |
| `rag_retrieval_top_score` histogram、`rag_retrieval_below_threshold_total`、`rag_ingest_chunks_total` | Prometheus（經 OTel Collector · via OTel Collector） |
| Temporal SDK 指標：activity 延遲、schedule-to-start、slot<br/>Temporal SDK metrics: activity latency, schedule-to-start, slots | Prometheus（PodMonitor `:9090`） |
| 依模型和 key alias（`rag-worker`）分的 GenAI token、延遲和成本<br/>GenAI tokens, latency and cost by model and key alias (`rag-worker`) | Prometheus（LiteLLM OTel） |

## 評估 · Evaluation

```bash
cd workers
uv run --group eval python -m eval.run_eval                       # 完整執行並記錄到 Phoenix · full run, logged to Phoenix
uv run --group eval python -m eval.run_eval --min-score 0.6 --top-k 8 --name "try 0.6/8"
uv run --group eval python -m eval.run_eval --max-per-file 2 --keyword-boost 0.1 --name "rerank"
uv run --group eval python -m eval.run_eval --dry-run 3           # 冒煙測試，不記錄 · smoke test, nothing logged
```

- **題目 · Questions:** `eval/questions.yaml`：
  - **基本題：** 22 題範圍內，涵蓋 CKA、CKS、Istio、GitOps、Terraform、Vault、AWS、SRE。
  - **較難的題目：** 12 題，包括換句話說、英文、跨兩份筆記。
  - **範圍外題目：** 5 題無關，加上 4 題「看起來相關、筆記其實沒有」的陷阱題。

  `eval/questions.yaml` contains:
  - **Basic:** 22 in-scope questions across CKA, CKS, Istio, GitOps, Terraform, Vault, AWS and SRE.
  - **Harder:** 12 questions: paraphrased, English and cross-note.
  - **Out of scope:** 5 unrelated questions plus 4 near-miss traps.
- **標準答案 · Ground truth:**
  - 每題範圍內的問題有一個主題 regex；凡是有標題符合它、且被 git 追蹤的筆記，都算可接受的來源。跨筆記題每個主題各一組。
    Each in-scope question has a topic regex; every git-tracked note with a matching heading is an acceptable source. Cross-note questions have one group per topic.
  - 清單由 runner 計算，可重現，不是人工挑選。
    The list is computed by the runner, so it is reproducible and not hand-picked.
  - 資料集名稱帶內容雜湊，所以只會在相同題目上比較實驗。
    The dataset name carries a content hash, so experiments are compared only on identical examples.
- **看結果 · Where to see results:**
  - Phoenix → Datasets → `rag-notes-eval-<hash>` → Experiments。勾兩次實驗按 Compare，可以逐題比較。
    Phoenix → Datasets → `rag-notes-eval-<hash>` → Experiments. Select two runs and use Compare for a per-question diff.
- **評估器 · Evaluators:**
  - 全部是程式碼，不用 LLM 當評審：結果固定、不花錢，也不會讓 8B 模型評自己。
    All are code, not an LLM judge: deterministic, free, and no 8B model grades itself.
  - 陷阱題只要被門檻擋下，或模型自己說「筆記中沒有」，就算正確拒答。
    A near-miss counts as refused when the gate blocks it or the model itself says the notes do not cover it.

| 評估器 · Evaluator | 量測內容 · Measures | 第一版基準 · First baseline (27 題 · questions, top_k 6, min_score 0.55) |
|---|---|---|
| `correct_behavior` | 範圍內：有回答且引用可接受來源；範圍外：拒答<br/>In scope: answered with an acceptable source; out of scope: refused | **1.00** (27/27) |
| `retrieval_hit` | hit@6：至少一個引用來源可接受<br/>hit@6: at least one cited source is acceptable | **1.00** (22/22) |
| `source_precision` | 引用來源中可接受的比例<br/>Share of cited sources that are acceptable | **0.66** |
| `citation_valid` | 每個 `[n]` 都對得上來源，且至少有一個<br/>Every `[n]` points at an existing source, and at least one is present | **1.00** |
| `refused_correctly` | 範圍外題目在不呼叫 LLM 的情況下拒答<br/>Out-of-scope questions refused without an LLM call | **1.00** (5/5) |
| `topic_coverage` | 跨筆記題：每個主題至少被引用一次的比例（43 題版新增）<br/>Cross-note questions: share of topics cited at least once (added with the 43-question set) | — |

每題中位數 21 秒。
Median time per question is 21 s.

**怎麼解讀第一版基準 · How to read the first baseline:**

- **題目太簡單，分不出好壞。** 命中率和拒答率都已經 100 %，所以新增了較難的題目（見上方）。
  **The set was too easy to rank changes.** Hit rate and refusals were already at 100 %, so harder questions were added (above).
- **`source_precision` 偏低有兩個原因 · `source_precision` has two causes:**
  - *真的跨領域雜訊：* CodeDeploy blue/green 的題目，6 個來源中有 5 個是 Kubernetes blue-green 筆記。檢索比對的是模式，不是產品。
    *Real cross-domain noise:* for the CodeDeploy blue/green question, 5 of 6 sources were Kubernetes blue-green notes. Retrieval matches the pattern, not the product.
  - *標準答案少算：* Aurora 題被判為不可接受的來源，其實是談 Aurora 的模擬考頁面，標題是題號而不是主題。標題規則看不到它們，所以 precision 是下限。
    *Under-counted ground truth:* for Aurora, the "unacceptable" sources are mock-exam pages about Aurora whose headings are question numbers. The heading rule cannot see them, so precision is a lower bound.
- **用這個評估集量測的改善 · Improvements measured with this set:**
  - 每個檔案最多 2 個片段（`--max-per-file`）。
    At most 2 chunks per file (`--max-per-file`).
  - 問題中產品名稱的關鍵字加分（`--keyword-boost`）。
    A keyword bonus for product names in the question (`--keyword-boost`).
  - 之後可考慮：domain filter、cross-encoder reranker、標記模擬考頁面讓標準答案納入它們。
    Later: a domain filter, a cross-encoder reranker, and marking mock-exam pages so the ground truth can include them.

## 建置與部署 · Build and deploy

```bash
scripts/build-workers.sh 0.1.7              # 測試、docker build、kind load · tests, docker build, kind load
# 接著改 deploy/apps/rag-worker/deployment.yaml 的 tag，commit、push，Argo CD 會部署
# then bump the tag in deploy/apps/rag-worker/deployment.yaml, commit, push; Argo CD rolls it out
```

沒有 registry：image 直接載入 kind 節點。簽章和 SBOM 會放進 CI pipeline（見路線圖）。
There is no registry: the image is loaded straight into the kind nodes. Signing and SBOM go into the CI pipeline (roadmap).

## 下一步 · Next

| 中文 | English |
|---|---|
| **Temporal Schedule：** 每晚重新匯入，並刪除已移除檔案的片段。 | **Temporal Schedule** to re-ingest nightly, and delete chunks of files that were removed. |
| **CI 評估：** 修改 `workers/rag` 的 pull request 跑 `eval.run_eval`，`correct_behavior` 下降就讓 build 失敗。需要能連到 Temporal 和 Mac mini 的 CI runner。 | **Evaluation in CI:** run `eval.run_eval` on pull requests that touch `workers/rag`, and fail the build when `correct_behavior` drops. This needs a CI runner that can reach Temporal and the Mac mini. |
| **一個問題一條 trace：** client 端也啟用 tracing interceptor，讓同一個問題的 activity 共用一條 trace。 | **One trace per question:** start workflows with the tracing interceptor on the client too, so the activities of one question share a trace. |
| **大型筆記用 claim-check：** 筆記內容放在 workflow input 裡，300 KB 的筆記 JSON 轉義後會超過 Temporal 的 512 KB payload 警告。改成把內容存進資料庫（或 object store），只傳參照。 | **Claim-check for large notes:** the note text travels in the workflow input, and 300 KB notes exceed Temporal's 512 KB payload warning once JSON-escaped. Store the text in the database (or an object store) and pass a reference instead. |
| **PII 遮罩**與 Temporal payload 加密（codec），因為問題和回答會存在 workflow 歷史裡。 | **PII redaction** and Temporal payload encryption (codec), since questions and answers are stored in workflow history. |
