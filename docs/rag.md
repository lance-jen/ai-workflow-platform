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
- CLI 經 Gateway 連到 Temporal（`temporal-api.localhost:443`，TLS passthrough，mTLS client 憑證由 `scripts/temporal-client-cert.sh` 匯出）。輸入和結果在 Temporal 裡是 AES-GCM 密文，CLI 用同一支腳本匯出的金鑰解密。
- 每次執行都會出現在 Temporal UI（https://temporal.aiops.localhost ），workflow id 是 `ingest-<path>` 和 `ask-<uuid>`。
- 重跑匯入時，SHA-256 沒變的檔案會略過。

**Connection and re-runs:**
- The CLI connects to Temporal through the Gateway (`temporal-api.localhost:443`, TLS passthrough, mTLS client certificate exported by `scripts/temporal-client-cert.sh`). Inputs and results are AES-GCM ciphertext inside Temporal; the CLI decrypts with the key the same script exports.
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
| 可選的重新排序（`rag/rerank.py`）<br/>Optional reranking (`rag/rerank.py`) | 先多取 5 倍候選，再套每檔上限和關鍵字加分；拒答門檻仍用原始 cosine 分數。實測沒有改善，預設關閉（見評估）<br/>Over-fetch 5x, then apply a per-file cap and a keyword bonus; the refusal gate still uses the raw cosine score. Measured no better, so off by default (see Evaluation) |
| 查詢改寫（`rag/rewrite.py`），預設開啟<br/>Query rewriting (`rag/rewrite.py`), on by default | 模型先把問題改寫成一行、帶正式術語的檢索查詢；原問題和改寫各查一次，同一片段取較高分。回答一律用原問題產生；改寫失敗就只用原問題。關閉：`AskInput.rewrite=false`、`--no-rewrite`、API 的 `rewrite=false`<br/>The model first restates the question as one search line with the formal terms; retrieval runs on both and keeps each chunk's best score. The answer is always generated from the original; a failed rewrite falls back to it. Off: `AskInput.rewrite=false`, `--no-rewrite`, or `rewrite=false` on the API |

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

### 43 題版：重新排序實驗 · 43-question set: reranking experiment (2026-12-10)

資料集 `rag-notes-eval-c159ecfb`，三組設定各跑一次，只改檢索方式：
Dataset `rag-notes-eval-c159ecfb`, one run per setting; only retrieval changes:

| 評估器 · Evaluator | baseline | 每檔最多 2 片段 · cap 2 per file | cap 2 + 關鍵字加分 · keyword 0.1 |
|---|---|---|---|
| `correct_behavior` (43) | **0.98** | 0.98 | 0.98 |
| `retrieval_hit` (34) | **0.97** | 0.97 | 0.97 |
| `source_precision` (34) | **0.61** | 0.56 | 0.57 |
| `topic_coverage`（跨筆記 · cross-note, 3） | 1.00 | 1.00 | 1.00 |
| `citation_valid` | 1.00 | 1.00 | 1.00 |
| `refused_correctly`（範圍外 · out of scope, 9） | 0.67 | 0.67 | 0.67 |

依題型的 `source_precision` · `source_precision` by question type:

| 題型 · Kind | baseline | cap 2 | cap 2 + keyword |
|---|---|---|---|
| 基本 · basic (22) | 0.66 | 0.61 | 0.63 |
| 換句話說 · paraphrase (5) | 0.43 | 0.37 | 0.37 |
| 英文 · english (4) | 0.58 | 0.46 | 0.38 |
| 跨筆記 · cross (3) | 0.61 | 0.61 | 0.72 |

**結論：重新排序維持關閉（預設 `max_per_file=0`、`keyword_boost=0`）。**
**Decision: reranking stays off (defaults `max_per_file=0`, `keyword_boost=0`).**

- **命中率沒變，精確度反而下降。** 每檔上限把同一份相關筆記的片段擠掉，換進比較不相關的其他檔案；關鍵字加分只對跨筆記題有幫助，英文題反而變差。這正是評估集的用途：攔下一個「聽起來合理」但實測沒有效果的改動。
  **Hit rate is unchanged and precision drops.** The per-file cap pushes out chunks of the one relevant note in favour of less relevant files; the keyword bonus helps only the cross-note questions and hurts the English ones. This is what the eval set is for: it stopped a change that sounded right but did not help.
- **唯一答錯的題目是換句話說的 PDB 題**（「維護節點時，怎麼確保同一個服務不會一次被趕走太多副本？」）。最高分 0.66，但取回的是排程和電商筆記，沒有 PodDisruptionBudget。沒有關鍵字時，embedding 對不到正確的概念；三組設定都一樣。
  **The only wrong answer is the paraphrased PDB question.** Top score 0.66, but it retrieved scheduling and e-commerce notes, not PodDisruptionBudget. Without the keyword the embedding misses the concept, in all three settings.
- **陷阱題大多穿過門檻。** 4 題中有 3 題（gMSA 0.60、OpenShift SCC 0.61、Azure Front Door 0.67）分數高於 0.55，送進了 LLM；是模型自己回答「筆記中沒有這部分」才擋下。所以 `correct_behavior` 是 1.00，但不呼叫 LLM 就拒答的比例只有 1/4。分數門檻只擋得住完全無關的問題，擋不住技術上相近的問題。
  **Most near-miss traps pass the threshold.** 3 of 4 (gMSA 0.60, OpenShift SCC 0.61, Azure Front Door 0.67) scored above 0.55 and reached the LLM; the model itself declined with "not in the notes". So `correct_behavior` is 1.00, but only 1 of 4 was refused without an LLM call. The score threshold stops unrelated questions, not technically similar ones.
- **延遲數字不拿來比較：** 三組的中位數（19 s、10 s、13 s）主要反映 Mac mini 當下的負載和模型是否已載入，不是檢索方式。
  **Latency is not compared:** the medians (19 s, 10 s, 13 s) mostly reflect the Mac mini's load and whether the model was warm, not retrieval.

### Hybrid 檢索實驗 · Hybrid retrieval experiment (2026-12-10)

| 中文 | English |
|---|---|
| **做法：** 每個 chunk 存一份 `lex text[]`（英文單字加上中文兩字詞 bigram），用 GIN 索引。問題的詞依 df 篩選（只留出現在 ≤10% chunk 的詞，最多 16 個），在 SQL 算 IDF 加權重疊、在 Python 算 BM25（k1 1.2、b 0.75），再和向量排名用 RRF（k=60）合併。拒答門檻仍看最高的向量 cosine 分數。 | **How:** each chunk stores `lex text[]` (Latin words plus CJK bigrams) with a GIN index. Question terms are filtered by document frequency (only terms in ≤10% of chunks, at most 16); SQL computes an IDF-weighted overlap, Python scores BM25 (k1 1.2, b 0.75), and the result is fused with the vector ranking by RRF (k=60). The refusal gate still uses the best vector cosine score. |
| **開關：** 預設關閉。單次啟用：`AskInput.hybrid=true`（Temporal UI 輸入 `{"question": "...", "hybrid": true}`），或 `python -m rag.cli ask --hybrid "..."`、`python -m eval.run_eval --hybrid`。新匯入的 chunk 會自動寫入 `lex`；舊資料跑 `python -m rag.cli backfill-lexical`（15,244 個 chunk 約 30 秒）。 | **Switch:** off by default. Per request: `AskInput.hybrid=true` (in the Temporal UI, `{"question": "...", "hybrid": true}`), or `python -m rag.cli ask --hybrid "..."`, `python -m eval.run_eval --hybrid`. New chunks get `lex` at ingest; backfill old ones with `python -m rag.cli backfill-lexical` (about 30 s for 15,244 chunks). |

| 指標 · Metric | 向量 · vector (2 runs) | hybrid (2 runs) |
|---|---|---|
| correct_behavior | 0.98 / 0.98 | 0.95 / 0.95 |
| retrieval_hit | 0.97 / 0.97 | 0.94 / 0.94 |
| source_precision | 0.61 / 0.61 | 0.58 / 0.58 |
| 英文題 · english correct | 1.00 | 0.75 |

| 中文 | English |
|---|---|
| **結論：維持關閉。** 兩次 hybrid 結果完全相同（檢索是確定性的），所以差距不是雜訊。基本題兩者都是 1.00；hybrid 多錯了 `en-canary`：英文問題的 canary / rollout 等詞在很多筆記都出現，關鍵字排名把不相關的片段排進前面。 | **Decision: keep it off.** The two hybrid runs were identical (retrieval is deterministic), so the gap is not noise. Both score 1.00 on basic questions; hybrid additionally misses `en-canary`: English terms such as canary and rollout appear in many notes, and the lexical ranking pulled unrelated chunks forward. |
| **原本想解決的 `para-pdb` 仍然沒解決：** 換句話說的問題沒有出現「PDB」這種關鍵字，所以關鍵字檢索幫不上忙。這類題目需要的是語意更強的 reranker 或查詢改寫，不是 BM25。 | **`para-pdb`, the target case, is still missed:** a paraphrase does not contain the keyword "PDB", so lexical search cannot help. It needs a stronger semantic reranker or query rewriting, not BM25. |
| **保留程式碼：** 對產品名稱、錯誤訊息這類精確字串的查詢可能有用，但這份 43 題的評估集沒有證據，所以只當成可選功能。 | **The code stays:** it may help exact strings such as product names or error messages, but this 43-question set shows no evidence, so it remains opt-in. |

**下一步可以量測的改善 · Next improvements to measure:**

| 中文 | English |
|---|---|
| **Cross-encoder reranker**（例如 bge-reranker）取代關鍵字加分。 | A **cross-encoder reranker** (e.g. bge-reranker) instead of the keyword bonus. |
| **陷阱題的第二道關卡：** 讓模型先判斷「上下文是否回答了問題」再生成，量測 `refused_correctly` 和延遲的取捨。 | **A second gate for near-misses:** have the model judge "does the context answer the question?" before generating; measure the trade-off between `refused_correctly` and latency. |

### 回歸檢查 · Regression check (2026-12-14)

加入 Dify、rag-api 並改動 worker 映像（0.1.12）之後，用相同設定重跑 baseline（實驗 `baseline 2026-12-14`，資料集同為 `rag-notes-eval-c159ecfb`）：
Re-ran the baseline after adding Dify and rag-api and moving the worker image to 0.1.12 (experiment `baseline 2026-12-14`, same dataset `rag-notes-eval-c159ecfb`):

| 評估器 · Evaluator | 2026-12-10 | 2026-12-14 |
|---|---|---|
| `correct_behavior` (43) | 0.98 | 0.98 |
| `retrieval_hit` (34) | 0.97 | 0.97 |
| `source_precision` (34) | 0.61 | 0.61 |
| `topic_coverage` (3) | 1.00 | 1.00 |
| `citation_valid` | 1.00 | 1.00 |
| `refused_correctly` (9) | 0.67 | 0.67 |

**結論：沒有退步。** 唯一答錯的仍是換句話說的 PDB 題，屬於已知問題；查詢改寫（下節）解決了它。
**No regression.** The only miss is still the paraphrased PDB question, a known gap; query rewriting (next section) fixes it.

### 查詢改寫實驗 · Query rewriting experiment (2026-12-15)

同一資料集，只差 `rewrite`（實驗 `baseline 2026-12-14` 對 `rewrite 2026-12-15`）：
Same dataset; only `rewrite` differs (experiments `baseline 2026-12-14` vs `rewrite 2026-12-15`):

| 評估器 · Evaluator | 不改寫 · off | 改寫 · on |
|---|---|---|
| `correct_behavior` (43) | 0.98 | **1.00** |
| `retrieval_hit` (34) | 0.97 | **1.00** |
| `source_precision` (34) | 0.61 | 0.61 |
| `topic_coverage` (3) | 1.00 | 1.00 |
| `citation_valid` | 1.00 | 1.00 |
| `refused_correctly` (9) | 0.67 | 0.67 |
| 不呼叫 LLM 就拒答 · refused at the gate | 6/9 | 6/9 |
| 平均每題 · mean per question | 18.3 s | 19.7 s |

| 中文 | English |
|---|---|
| **`para-pdb` 答對了。** 改寫成「PodDisruptionBudget how to prevent too many replicas evicted…」，找到 CKA 的 node-drain-pdb lab。這是 hybrid 和重新排序都沒解決的題目。 | **`para-pdb` is now correct.** The rewrite ("PodDisruptionBudget how to prevent too many replicas evicted…") finds the CKA node-drain-pdb lab, which neither hybrid nor reranking managed. |
| **精確度持平，個別題目有升有降。** etcd 換句話說題 0.50 → 0.83；NetworkPolicy 換句話說題 0.67 → 0.17（改寫成泛用的 ingress 詞，拉進其他 NetworkPolicy 筆記）。依題型：基本 0.66 → 0.65、換句話說 0.43 → 0.43、英文 0.58 → 0.58、跨筆記 0.61 → 0.67。 | **Precision is flat, with ups and downs.** The paraphrased etcd question 0.50 → 0.83; the paraphrased NetworkPolicy one 0.67 → 0.17 (a generic ingress rewrite pulled in other NetworkPolicy notes). By kind: basic 0.66 → 0.65, paraphrase 0.43 → 0.43, English 0.58 → 0.58, cross-note 0.61 → 0.67. |
| **拒答沒有變差。** 陷阱題沒有因為改寫而多穿過門檻（仍是 6/9 在門檻就擋下）。 | **Refusals did not get worse.** The rewrite let no extra trap through the gate (still 6/9 stopped there). |
| **代價：** 每題多一次短的 LLM 呼叫（約 +1.4 s、數十個 token），包括最後被拒答的問題，所以「拒答不花 LLM」不再成立。 | **Cost:** one extra short LLM call per question (about +1.4 s and a few dozen tokens), including questions that end up refused, so a refusal is no longer LLM-free. |
| **結論：預設開啟**（映像 0.1.14），Dify 經 rag-api 也一併套用。 | **Decision: on by default** (image 0.1.14); Dify gets it too through rag-api. |

### 公司規範與平台文件：golden set 與知識庫範圍 · Handbook and platform docs: golden set and knowledge-base scope (2026-12-17)

**新增的文件 · New documents:**

| Prefix | 來源 · Source | 內容 · Content |
|---|---|---|
| `handbook` | `corpus/handbook/`（9 份，59 個片段 · 9 files, 59 chunks） | 虛構公司 Ridgehawk Cloud 的工程規範：事故、變更、值班、SLO、部署、資安、AI 使用、到職 · a fictional company's engineering handbook |
| `platform-docs` | `docs/`（20 份，243 個片段；`.ragignore` 排除 `runbooks/` 與 `dify.md` · 20 files, 243 chunks） | 這個平台的文件，含新的[使用手冊](user-guide.md) · this platform's docs, including the new [user guide](user-guide.md) |

**Golden set（`eval/golden.yaml`）：**
- 47 題範圍內（基本 29、換句話說 4、英文 4、跨文件 2、平台文件 8），加上 6 題陷阱題（年假、出差補助、VPN、獎金、停車位、GPU 節點）。
  47 in-scope questions (29 basic, 4 paraphrased, 4 English, 2 cross-document, 8 platform docs) plus 6 near-miss traps (leave, travel allowance, VPN, bonus, parking, GPU nodes).
- 每題人工標註：可接受的來源檔、答案必須包含的事實（可列替代寫法）、參考答案。`tests/test_golden.py` 檢查每個事實真的出現在標註的來源裡，標註錯誤會讓測試失敗。
  Each question is hand-labelled with acceptable source files, the facts a correct answer must contain (with alternative spellings), and a reference answer. `tests/test_golden.py` checks that every fact really is in the labelled sources, so a wrong label fails the tests.
- 比 `questions.yaml` 多兩個評估器：`fact_recall`（答案包含幾成必要事實，拒答算 0）與 `mrr`（第一個正確來源的排名倒數）。
  Two evaluators beyond `questions.yaml`: `fact_recall` (share of required facts in the answer; a refusal scores 0) and `mrr` (reciprocal rank of the first acceptable source).

```bash
uv run --group eval python -m eval.run_eval --set golden               # 搜尋整個索引 · whole index
uv run --group eval python -m eval.run_eval --set golden --scope kb    # 每題用自己的知識庫 · each question's knowledge base
```

**結果 · Results**（資料集 · dataset `rag-golden-4a205253`，top_k 6、min_score 0.55、改寫開啟 · rewrite on）：

| 評估器 · Evaluator | baseline (0.1.25) | 新 prompt，全索引 · new prompts, whole index | 新 prompt + 知識庫範圍 · new prompts + KB scope |
|---|---|---|---|
| `correct_behavior` (53) | 0.81 | 0.79 | **0.96** |
| `retrieval_hit` (47) | 0.83 | 0.81 | **0.98** |
| `mrr` (47) | 0.79 | 0.78 | **0.98** |
| `source_precision` (47) | 0.30 | 0.30 | **0.79** |
| `fact_recall` (47) | 0.74 | 0.81 | **0.95** |
| `topic_coverage`（跨文件 · cross, 2） | 0.25 | 0.25 | **1.00** |
| 陷阱題拒答 · near-miss refused (6) | 4/6 | 4/6 | **5/6** |
| 不呼叫 LLM 就拒答 · refused at the gate (6) | 1/6 | 1/6 | **3/6** |

| 中文 | English |
|---|---|
| **主要問題是學習筆記淹沒公司規範。** 索引裡 15,244 個筆記片段對 59 個規範片段，筆記裡也有事故、資安、錯誤預算的通用內容，分數常常更高。例如緊急變更題引用了筆記裡的「凍結期緊急變更流程」，MFA、JIT、P0 action item 題完全沒找到規範。baseline 的 `source_precision` 只有 0.30：6 個引用通常只有 1 個來自規範。 | **The main problem was study notes drowning out the handbook.** 15,244 note chunks against 59 handbook chunks, and the notes cover incidents, security and error budgets in general terms that often score higher. The emergency-change question cited the notes' "freeze-period emergency change" procedure; the MFA, JIT and P0-action questions never reached the handbook. Baseline `source_precision` was 0.30: usually 1 of 6 citations came from the handbook. |
| **只改 prompt 幾乎沒有幫助（0.81 → 0.79）。** 改寫 prompt 原本只講 K8s 認證筆記，會把「錯誤預算」改寫成 PodDisruptionBudget；改成涵蓋整個知識庫後，改寫正確了，但檢索結果仍是筆記排在前面。生成 prompt 要求列出具體數字與條件，讓 `fact_recall` 0.74 → 0.81，可是分數門檻與排名沒有變。這說明問題在檢索，不在生成。 | **Prompts alone barely helped (0.81 → 0.79).** The rewrite prompt only mentioned K8s certification notes and turned "error budget" into PodDisruptionBudget; with the whole knowledge base in the prompt the rewrite is right, but the notes still rank first. The answer prompt's "list the concrete numbers and conditions" lifted `fact_recall` 0.74 → 0.81 without changing the ranking. The problem is retrieval, not generation. |
| **知識庫範圍（collection）解決了它。** `AskInput.scope` 把檢索限制在指定的 path prefix；rag-api 對 Open WebUI 提供三個模型：`notes-rag`（整個索引，行為不變）、`handbook-rag`（`handbook/`）、`platform-rag`（`platform-docs/`、`runbooks/`）。使用者選模型就是選知識庫，和企業常見的「每個部門一個知識庫」相同。 | **Knowledge-base scope (collections) fixed it.** `AskInput.scope` restricts retrieval to path prefixes; rag-api offers Open WebUI three models: `notes-rag` (whole index, unchanged), `handbook-rag` (`handbook/`) and `platform-rag` (`platform-docs/`, `runbooks/`). Picking a model picks a knowledge base, the usual "one knowledge base per audience" design. |
| **範圍內的陷阱題也比較容易在門檻擋下（1/6 → 3/6）：** 「VPN 怎麼設定」在全索引會碰到筆記裡的 AWS VPN（0.65），在規範範圍內找不到任何 0.55 以上的片段。 | **Traps are refused at the gate more often in scope (1/6 → 3/6):** "how do I set up the VPN" meets the notes' AWS VPN content (0.65) in the whole index, but nothing in the handbook scores 0.55. |
| **pgvector 細節：** 加了範圍條件的 HNSW 查詢預設只看 `ef_search` 個候選，再套用過濾，小資料夾可能回傳不足。連線設定 `hnsw.iterative_scan = strict_order`（pgvector 0.8），讓掃描持續到湊滿為止。 | **pgvector detail:** a filtered HNSW scan looks at only `ef_search` candidates before filtering, so a small folder can come back short. Connections set `hnsw.iterative_scan = strict_order` (pgvector 0.8) so the scan continues until it has enough rows. |
| **回歸檢查：** 學習筆記題組（`rag-notes-eval-c159ecfb`）用 0.1.26 重跑，索引已多了規範與平台文件、prompt 也換了：`correct_behavior` 1.00、`retrieval_hit` 1.00、`source_precision` 0.61（之前 0.61）、陷阱題 6/9 在門檻擋下（不變）。 | **Regression check:** the study-notes set (`rag-notes-eval-c159ecfb`) re-run on 0.1.26, with the handbook and platform docs now in the index and the new prompts: `correct_behavior` 1.00, `retrieval_hit` 1.00, `source_precision` 0.61 (was 0.61), traps refused at the gate 6/9 (unchanged). |

**剩下的錯誤 · Remaining misses (KB scope):**

| 題目 · Question | 原因 · Cause |
|---|---|
| `hb-jit`（production 存取最長多久） | 查詢改寫失敗（空字串），原問題的向量最接近到職指南裡的「production 唯讀權限」，資安規範的 JIT 片段低於 0.55。 · The rewrite came back empty; the original question lands nearest the onboarding guide's "production read access", and the security policy's JIT chunk scores below 0.55. |
| `hb-mfa`、`hb-replicas` | 找到正確片段，但回答太短，漏掉「硬體金鑰 / authenticator」與「3 個 AZ」。 · Right chunk, but the answer is too short and drops "hardware key / authenticator" and "3 AZs". |
| `oos-pf-gpu`（加 GPU 節點跑 vLLM） | ADR 0002 提到「換成 vLLM 只要改 LiteLLM 設定」，模型據此回答，再自行補上沒有引用的步驟。門檻與 prompt 都沒擋下這種部分相關的問題。 · ADR 0002 says switching to vLLM is a LiteLLM config change; the model answered from that and added uncited steps of its own. Neither the gate nor the prompt stops a partly-covered question like this. |

**下一步 · Next:** 自動選知識庫（已完成，見下一節）、cross-encoder reranker、「上下文是否足以回答」的第二道關卡（處理 `oos-pf-gpu` 這類部分相關問題）。
Automatic knowledge-base routing (done, next section), a cross-encoder reranker, and a second "does the context answer this?" gate for partly-covered questions such as `oos-pf-gpu`.

### 自動判斷知識庫 · Automatic knowledge-base routing (2026-12-18)

| 中文 | English |
|---|---|
| **問題：** 知識庫範圍只在使用者選對模型時有效。用 `notes-rag`（整個索引）問公司規範，正確率仍是 0.79。 | **Problem:** knowledge-base scope only helps when the user picks the right model. Asking `notes-rag` (whole index) about the handbook still scored 0.79. |
| **做法：** `rag/route.py` 在檢索前多一次 LLM 呼叫（qwen3-8b、temperature 0、最多 8 token），把問題標成 `handbook`、`platform`、`notes` 或 `all`，和查詢改寫平行執行，p50 約 0.35 秒。`all`、無法解析或呼叫失敗都搜尋整個索引；指定了 `scope`（`handbook-rag`、`platform-rag`）就不路由。 | **How:** `rag/route.py` adds one LLM call before retrieval (qwen3-8b, temperature 0, at most 8 tokens) that labels the question `handbook`, `platform`, `notes` or `all`. It runs in parallel with query rewriting, p50 about 0.35 s. `all`, an unparseable answer or a failed call searches the whole index; an explicit `scope` (`handbook-rag`, `platform-rag`) skips routing. |
| **兩種模式（`AskInput.route`）：** `filter` 只搜尋選中的知識庫，找不到 0.55 以上的片段才退回整個索引；`boost` 同時搜尋整個索引和選中的知識庫，排序時選中知識庫的片段加 `route_boost`（預設 0.1）。兩種模式的拒答門檻都用原始 cosine 分數，加分只影響排序。 | **Two modes (`AskInput.route`):** `filter` searches only the chosen knowledge base and falls back to the whole index when nothing scores 0.55; `boost` searches the whole index plus the chosen knowledge base and adds `route_boost` (default 0.1) to the chosen knowledge base's chunks when ranking. In both modes the refusal gate uses the raw cosine score; the bonus only changes the order. |
| **路由器本身的準確率（離線）：** 96 題評估問題 88 題對，錯的 8 題中 7 題是學習筆記題被標成 `platform` 或 `handbook`（例如 Argo CD 自動同步、Gateway API，平台文件也談這些元件）。另寫 22 題沒用來調 prompt 的 hold-out 題（`eval/router_holdout.yaml`），22/22 正確。 | **Router accuracy (offline):** 88 of 96 eval questions right; 7 of the 8 misses are study-notes questions labelled `platform` or `handbook` (Argo CD auto-sync, Gateway API: the platform docs discuss those components too). A 22-question hold-out set never used to tune the prompt (`eval/router_holdout.yaml`) scored 22/22. |

| 指標 · Metric | 整個索引 · Whole index | 手動選知識庫 · Manual KB | 路由 `filter` | 路由 `boost` |
|---|---|---|---|---|
| golden `correct_behavior`（53） | 0.79 | 0.96 | **0.96** | 0.94 |
| golden `source_precision` | 0.30 | 0.79 | **0.79** | 0.59 |
| golden `fact_recall` | 0.81 | 0.95 | 0.95 | 0.94 |
| golden `retrieval_hit` | 0.81 | 0.98 | 0.98 | 0.98 |
| 學習筆記 · notes `correct_behavior`（43） | **1.00** | — | 0.88 | 0.98 |
| 學習筆記 · notes `retrieval_hit` | **1.00** | — | 0.85 | 0.97 |
| 學習筆記 · notes `source_precision` | **0.61** | — | 0.50 | 0.57 |

| 中文 | English |
|---|---|
| **`filter` 在公司規範上等於手動選知識庫，但會傷到學習筆記。** 路由錯的筆記題（Argo CD、Gateway API、error budget）只搜尋平台文件或規範，那裡也有 0.55 以上的片段，所以不會退回整個索引，回答來源錯誤：筆記題正確率 1.00 → 0.88。 | **`filter` matches manual KB selection on the handbook but hurts the study notes.** Misrouted notes questions (Argo CD, Gateway API, error budget) search only the platform docs or handbook, which also have chunks above 0.55, so there is no fallback and the answer cites the wrong sources: notes correctness 1.00 → 0.88. |
| **`boost` 兩邊都接近最佳，所以 rag-api 預設用 `boost`（`RAG_ROUTE=boost`）。** 公司規範 0.79 → 0.94，學習筆記只掉 1 題（`para-etcd`，被標成 `platform` 後引用了平台的 etcd 內容）。路由錯了只是排序偏移，正確的片段仍在候選裡。代價是 `source_precision` 比 `filter` 低（0.59 對 0.79），6 個引用裡平均有 2 個來自筆記。 | **`boost` is close to the best on both sets, so rag-api uses `boost` by default (`RAG_ROUTE=boost`).** Handbook 0.79 → 0.94, and the study notes lose one question (`para-etcd`, labelled `platform` and answered from the platform's etcd content). A wrong route only shifts the ranking; the right chunks stay in the candidate list. The cost is lower `source_precision` than `filter` (0.59 vs 0.79): about 2 of 6 citations still come from the notes. |
| **要最高精確度時仍選專用模型：** `handbook-rag`、`platform-rag` 不經路由，直接限制範圍。 | **For the highest precision, still pick a dedicated model:** `handbook-rag` and `platform-rag` skip routing and restrict the scope directly. |
| **陷阱題：** `boost` 有 2/6 在門檻擋下，`filter` 0/6（退回整個索引後總會碰到 0.55 以上的筆記），但兩者大多仍由模型回答「文件中沒有」：`filter` 5/6、`boost` 4/6 行為正確。 | **Traps:** `boost` refuses 2/6 at the gate and `filter` 0/6 (after the fallback the whole index always has a note above 0.55), but the model still mostly answers "not in the documents": `filter` 5/6 and `boost` 4/6 behave correctly. |

```bash
uv run --group eval python -m eval.run_eval --set golden --route boost   # 或 · or --route filter
uv run --group eval python -m eval.run_eval --route boost --route-boost 0.1
```

**實驗 · Experiments:** `golden route filter 0.1.27`、`golden route boost 0.1.27`、`notes route filter 0.1.27`、`notes route boost 0.1.27`（Phoenix）。

**下一步 · Next:** 路由器把「平台也有的技術名詞」標成 `platform` 是主要誤差，可以在 prompt 裡加反例，或改成只在路由信心高（例如兩次取樣一致）時加分；cross-encoder reranker 可以拉回 `boost` 的來源精確度。
Most router errors label general tech terms the platform also uses as `platform`: add counter-examples to the prompt, or boost only when the router is confident (for example two samples agree). A cross-encoder reranker could recover `boost`'s source precision.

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
