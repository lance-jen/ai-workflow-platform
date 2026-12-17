# 平台使用手冊 · Platform User Guide

> 給使用者看的操作手冊：每一節回答「我想做某件事，要怎麼做」。架構與設計理由在 [overview.md](overview.md) 與 [PROJECT_OVERVIEW.md](../PROJECT_OVERVIEW.md)。
> A task-oriented guide for users: each section answers "I want to do X, how?". Architecture and design reasons are in [overview.md](overview.md) and [PROJECT_OVERVIEW.md](../PROJECT_OVERVIEW.md).

## 1. 這個平台能做什麼 · What the platform does

- **問文件：** 在聊天介面問問題，答案只根據已匯入的文件（學習筆記、公司規範、平台文件、runbook），並附上 [n] 引用來源；找不到相關內容就拒答。
  **Ask the docs:** ask in the chat UI; answers come only from ingested documents (study notes, company handbook, platform docs, runbooks) with [n] citations, and the assistant refuses when nothing relevant is found.
- **告警分流：** 告警觸發後，分流 agent 蒐集證據、查 runbook、提出一個修復動作；人核准後才執行，5 分鐘後自動驗證。
  **Alert triage:** when an alert fires, the triage agent gathers evidence, searches runbooks and proposes one fix; it runs only after a human approves, and is verified 5 minutes later.
- **對話式維運：** 在終端機用 OpenCode 問叢集狀態；需要重啟或刪除時只能送出請求，一樣要人核准。
  **Conversational ops:** ask about the cluster from the terminal with OpenCode; restarts and deletes can only be requested, and still need human approval.

## 2. 開始之前 · Before you start

- 所有網址都是 `https://<服務>.aiops.localhost`，macOS 會自動解析到 127.0.0.1，不需要改 `/etc/hosts`，也不需要 `kubectl port-forward`。
  Every URL is `https://<service>.aiops.localhost`; macOS resolves it to 127.0.0.1, so no `/etc/hosts` edits and no `kubectl port-forward`.
- **瀏覽器出現憑證警告：** 第一次使用要信任本機 CA（`~/.config/aiops-ca/ca.crt`），指令在 [access.md](access.md) 的「第一次設定」。
  **Certificate warning in the browser:** trust the local CA (`~/.config/aiops-ca/ca.crt`) once; the command is under "First-time setup" in [access.md](access.md).
- **所有 `kubectl` 指令都要加 `--context kind-aiops`。**
  **Every `kubectl` command needs `--context kind-aiops`.**
- **取得密碼或金鑰：** 用 `scripts/copy-secret.sh <namespace> <secret> <key>`，值會複製到剪貼簿、不會印在畫面上，60 秒後自動清除。
  **Getting a password or key:** use `scripts/copy-secret.sh <namespace> <secret> <key>`; the value goes to the clipboard, is never printed, and is cleared after 60 seconds.

## 3. 在聊天介面問文件 · Ask the docs in the chat UI

1. 複製管理員密碼：`scripts/copy-secret.sh open-webui open-webui-credentials WEBUI_ADMIN_PASSWORD`。
   Copy the admin password: `scripts/copy-secret.sh open-webui open-webui-credentials WEBUI_ADMIN_PASSWORD`.
2. 開 `https://chat.aiops.localhost`，用 `admin@aiops.localhost` 登入。
   Open `https://chat.aiops.localhost` and sign in as `admin@aiops.localhost`.
3. **左上角選模型（每個模型是一個知識庫）：**
   **Pick a model at the top left (each model is a knowledge base):**
   - `handbook-rag`：公司工程規範（事故、變更、值班、SLO、部署、資安、AI 使用、到職）。
     `handbook-rag`: the company engineering handbook (incidents, changes, on-call, SLOs, deployment, security, AI usage, onboarding).
   - `platform-rag`：這個平台的使用手冊、架構文件與 runbook。
     `platform-rag`: this platform's user guide, architecture docs and runbooks.
   - `notes-rag`：整個索引，包含學習筆記。會先自動判斷問題屬於規範、平台還是筆記，優先引用該知識庫；但選對應的專用模型仍然最準（見 [rag.md](rag.md) 的評估）。
     `notes-rag`: the whole index, including the study notes. It first guesses whether the question is about the handbook, the platform or the notes and ranks that knowledge base first; the dedicated model is still the most precise (see the evaluation in [rag.md](rag.md)).
   - `qwen3-8b`：一般聊天，不查文件。
     `qwen3-8b`: general chat without the documents.
4. 新增使用者：Admin Panel → Users → 新增。平台不開放自行註冊。
   Add users in Admin Panel → Users. Self sign-up is closed.

**回答說「筆記中沒有找到相關內容」代表什麼？** 最相關的文件片段分數低於門檻（`min_score` 0.55），系統不呼叫 LLM、直接拒答，避免模型亂編。換個問法、加上正式術語，或先匯入相關文件。
**What does "筆記中沒有找到相關內容" (nothing relevant found) mean?** The best chunk scored below the threshold (`min_score` 0.55), so the LLM was not called, to avoid made-up answers. Rephrase with the formal terms, or ingest the relevant documents first.

**回答裡出現「文件中沒有這部分」：** 找到的片段只回答了一部分，模型明確標出沒有根據的部分，而不是自己補。
**"文件中沒有這部分" (not in the documents) inside an answer:** the chunks covered only part of the question, and the model marks the part it has no source for instead of filling it in.

**回答為什麼要 20 秒左右？** 模型是 Mac mini 上的 qwen3-8b，每次回答包含查詢改寫、檢索與生成，一般 10 到 30 秒；模型剛被卸載時第一題會更久。
**Why does an answer take about 20 seconds?** The model is qwen3-8b on the Mac mini; each answer includes a query rewrite, retrieval and generation, usually 10 to 30 seconds, and longer for the first question after the model was unloaded.

## 4. 從命令列問文件 · Ask from the command line

```bash
cd workers
uv run python -m rag.cli ask "SEV1 事故要多久內指派 Incident Commander？"
uv run python -m rag.cli ask --top-k 8 --min-score 0.6 "..."   # 調整檢索參數 · tune retrieval
```

- 第一次使用前要先匯出 Temporal 的 mTLS client 憑證：`scripts/temporal-client-cert.sh`。
  Before the first use, export the Temporal mTLS client certificate with `scripts/temporal-client-cert.sh`.
- 每次提問都是一個 `AskWorkflow`，可以在 Temporal UI（`https://temporal.aiops.localhost`）看到，workflow id 是 `ask-<uuid>`。
  Each question is one `AskWorkflow`, visible in the Temporal UI (`https://temporal.aiops.localhost`) as `ask-<uuid>`.

## 5. 把文件匯入 RAG · Ingest documents into RAG

```bash
cd workers
uv run python -m rag.cli ingest ../corpus/handbook --prefix handbook --dry-run   # 先看會匯入哪些 · preview
uv run python -m rag.cli ingest ../corpus/handbook --prefix handbook
```

- **只會匯入 git 追蹤的 `*.md`，每個檔案最多 400 KB；** 新檔案要先 `git add` 才會被選到。
  **Only git-tracked `*.md` files, at most 400 KB each, are ingested;** `git add` a new file before it can be selected.
- 在資料夾根目錄放 `.ragignore`（每行一個 glob，`dir/` 代表整個目錄）可以排除檔案。
  A `.ragignore` in the folder root (one glob per line, `dir/` for a whole directory) excludes files.
- 含有疑似憑證（AWS key、私鑰、token、JWT）的檔案會整份被拒絕，報告只寫規則和行號。
  Files with credential-like values (AWS keys, private keys, tokens, JWTs) are rejected whole; the report names only the rule and the line.
- **重跑匯入時，內容沒變的檔案會略過；** prefix 底下已刪除或被排除的文件會被清掉（加 `--no-prune` 可保留）。
  **Re-running skips unchanged files;** documents under the prefix that were deleted or excluded are removed (`--no-prune` keeps them).
- 目前的 prefix：`Learning-Certification`（學習筆記）、`handbook`（公司規範）、`platform-docs`（平台文件）、`runbooks`（分流 agent 用的 runbook）。
  Current prefixes: `Learning-Certification` (study notes), `handbook` (company handbook), `platform-docs` (platform docs) and `runbooks` (runbooks for the triage agent).

## 6. 核准分流 agent 的修復動作 · Approve a triage action

1. 告警觸發後，分流 agent 會在 Slack 頻道貼出核准卡片，同時在核准頁 `https://triage.aiops.localhost` 出現一筆 run。
   When an alert fires, the triage agent posts an approval card in Slack and a run appears on the approval page `https://triage.aiops.localhost`.
2. **在 Slack 按 Approve 或 Reject；** 只有 `SLACK_APPROVERS` 名單上的人能按，而且只有 runtime 動作（`restart_deployment`、`delete_pod`）能在 Slack 核准。
   **Press Approve or Reject in Slack;** only people on `SLACK_APPROVERS` can, and only runtime actions (`restart_deployment`, `delete_pod`) are approvable there.
3. **其他動作（例如重啟 Ollama）只能在核准頁核准：** 貼上個人核准金鑰（`scripts/copy-secret.sh apps triage-approvers oncall-1`）再按 Approve。紀錄的核准人由金鑰決定。
   **Other actions (such as restarting Ollama) are approved on the approval page only:** paste your personal approver key (`scripts/copy-secret.sh apps triage-approvers oncall-1`) and press Approve. The recorded approver is the key's owner.
4. 核准後由另一個 ServiceAccount 執行，5 分鐘後驗證；Slack 卡片會換成結果（remediated、rejected、expired…）。
   After approval a separate ServiceAccount acts, and the result is verified 5 minutes later; the Slack card is replaced with the outcome (remediated, rejected, expired…).
- **等核准最多 4 小時，** 逾時就自動結束、不執行；告警先解除也會自動結束。
  **The approval wait lasts at most 4 hours;** after that the run ends without acting, and it also ends if the alert resolves first.
- 在 Slack 輸入 `/triage` 可以看最近 5 個 run（只有自己看得到）。
  Type `/triage` in Slack to see the last five runs (visible only to you).
- 想練習時用 `scripts/chaos.sh crash` 製造故障，結束後 `scripts/chaos.sh reset`。
  To practise, break shop-api with `scripts/chaos.sh crash`, then clear it with `scripts/chaos.sh reset`.

## 7. 用 OpenCode 查叢集 · Query the cluster with OpenCode

```bash
./scripts/opencode.sh                                  # 互動模式 · interactive TUI
./scripts/opencode.sh run "列出 apps namespace 的 Pod"   # 單次問答 · one-shot
```

- `scripts/opencode.sh` 會從叢集讀出 OpenCode 專用的 LiteLLM key 和 MCP token，只放在這個 process 的環境變數；請自己在終端機執行。
  `scripts/opencode.sh` reads OpenCode's own LiteLLM key and MCP token from the cluster into this process's environment only; run it yourself in a terminal.
- 預設 agent `ops` 只能用維運 MCP 工具（查 Pod、log、事件、PromQL、runbook、分流紀錄、Mac mini 主機健康），shell、檔案編輯與網路工具都被拒絕。
  The default agent `ops` can only use the ops MCP tools (Pods, logs, events, PromQL, runbooks, triage runs, Mac mini host health); shell, file editing and web tools are denied.
- **要求重啟或刪除時，工具只會送出請求（`request_restart_deployment`、`request_delete_pod`、`request_restart_ollama`），** 要等人在 Slack 或核准頁核准才會執行。
  **Asking for a restart or delete only files a request (`request_restart_deployment`, `request_delete_pod`, `request_restart_ollama`)** that runs after someone approves it in Slack or on the approval page.
- MCP 回 401 時，通常是連到了舊的共用背景 server：`opencode service stop` 後再執行腳本（腳本本身已經用 `--standalone`）。
  If MCP returns 401, you probably reached a stale shared background server: run `opencode service stop`, then the script again (the script already uses `--standalone`).

## 8. 看執行紀錄與追蹤 · See runs and traces

- **Temporal UI** `https://temporal.aiops.localhost`：每次提問、匯入、分流的 workflow 與每一步的輸入輸出。payload 是 AES-GCM 加密的，要解密需在 UI 設定 codec server `https://temporal-codec.aiops.localhost`。
  **Temporal UI** `https://temporal.aiops.localhost`: every ask, ingest and triage workflow with each step's input and output. Payloads are AES-GCM encrypted; set the codec server `https://temporal-codec.aiops.localhost` in the UI to decrypt them.
- **Phoenix** `https://phoenix.aiops.localhost`：LLM trace，可以看到檢索到哪些片段、分數、prompt 與回答，也有評估實驗結果。
  **Phoenix** `https://phoenix.aiops.localhost`: LLM traces with the retrieved chunks, scores, prompts and answers, plus evaluation experiments.
- **Grafana** `https://grafana.aiops.localhost`：儀表板 **RAG assistant**（提問數、拒答率、分數分布、p95 回答時間、token 成本）與分散式 trace（Tempo）。
  **Grafana** `https://grafana.aiops.localhost`: the **RAG assistant** dashboard (questions, refusal rate, score distribution, p95 answer time, token cost) and distributed traces (Tempo).

## 9. 評估 RAG 品質 · Evaluate RAG quality

```bash
cd workers
uv run --group eval python -m eval.run_eval                  # 學習筆記題組 · study-notes set
uv run --group eval python -m eval.run_eval --set golden     # 公司規範與平台文件 golden set
uv run --group eval python -m eval.run_eval --dry-run 3      # 冒煙測試 · smoke test
```

- 結果在 Phoenix → Datasets → 實驗（Experiments），勾兩次實驗按 Compare 可以逐題比較。
  Results are in Phoenix → Datasets → Experiments; select two runs and press Compare for a per-question diff.
- 評估方法與歷次結果見 [rag.md](rag.md) 的「評估」。
  Method and past results are under "Evaluation" in [rag.md](rag.md).

## 10. 常見問題 · FAQ

- **Temporal UI 顯示 "Codec Server could not connect"：** 瀏覽器不信任本機 CA，或 codec 被關掉了；可以在 UI 右上角的 codec 設定關閉解密，只看密文。
  **The Temporal UI says "Codec Server could not connect":** the browser does not trust the local CA, or the codec is off; you can turn decryption off in the UI's codec settings and view ciphertext.
- **LLM 呼叫很慢或失敗：** 先看 Mac mini 的 SSH tunnel 是否還在（`scripts/ollama-tunnel.sh`），以及 MCP 工具 `host_health` 的結果。Temporal 會自動重試暫時性錯誤，被預算或權限拒絕（4xx）則不重試。
  **LLM calls are slow or fail:** check that the Mac mini SSH tunnel is up (`scripts/ollama-tunnel.sh`) and what the MCP tool `host_health` says. Temporal retries transient errors; budget or permission rejections (4xx) are not retried.
- **LiteLLM key 要輪替：** `scripts/litellm-key.sh <alias> <namespace> <models> <budget> <rpm> --force` 會重新產生並封裝成 SealedSecret。
  **Rotating a LiteLLM key:** `scripts/litellm-key.sh <alias> <namespace> <models> <budget> <rpm> --force` re-issues it and seals it as a SealedSecret.
- **安全設定是否都還正常：** 執行 `scripts/verify-security.sh`，它會檢查網路政策、Gateway route 允許清單、admission 政策等。
  **Are the security controls still in place:** run `scripts/verify-security.sh`; it checks network policies, the Gateway route allow-list, admission policies and more.
