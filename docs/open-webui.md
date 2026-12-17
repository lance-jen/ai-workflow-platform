# Open WebUI 聊天入口 · Open WebUI Chat Front End

> 中英對照。技術名詞保留英文。
> Bilingual (Traditional Chinese / English). Technical terms stay in English.

---

## 1. 做什麼 · What it does

| 中文 | English |
|---|---|
| 員工在 `https://chat.aiops.localhost` 用瀏覽器聊天。Open WebUI 本身沒有模型也沒有知識庫，只是兩個 OpenAI 相容 API 的 client。 | Staff chat in the browser at `https://chat.aiops.localhost`. Open WebUI holds no model and no knowledge base; it is a client of two OpenAI-compatible APIs. |
| **一般聊天**（`qwen3-8b`）：直接走 LiteLLM，用 Open WebUI 自己的 virtual key（$5 / 30 天、60 rpm）。 | **General chat** (`qwen3-8b`): straight to LiteLLM with Open WebUI's own virtual key ($5 / 30 days, 60 rpm). |
| **筆記問答**（`notes-rag`）：rag-api 為每個問題啟動一個 Temporal `AskWorkflow`（改寫查詢 → 檢索 → 生成），保留出處、拒答門檻、重試與加密歷史。 | **Notes Q&A** (`notes-rag`): rag-api starts one Temporal `AskWorkflow` per question (rewrite → retrieve → generate), keeping citations, the refusal gate, retries and encrypted history. |
| 編排只在 Temporal。前端不做流程、不呼叫工具，這是取代 Dify 的原因（[ADR 0005](adr/0005-open-webui-replaces-dify.md)）。 | Orchestration lives only in Temporal. The front end runs no flows and calls no tools, which is why it replaced Dify ([ADR 0005](adr/0005-open-webui-replaces-dify.md)). |

```mermaid
flowchart LR
  U["使用者 · User<br/>browser"] -->|HTTPS| GW["Cilium Gateway<br/>chat.aiops.localhost"]
  GW --> W["Open WebUI"]
  W -->|"qwen3-8b<br/>own virtual key"| L["LiteLLM"]
  W -->|"notes-rag<br/>OpenAI API + Bearer token"| R["rag-api"]
  R -->|"AskWorkflow, mTLS"| T["Temporal"]
  T --> K["rag-worker"]
  K --> L
  L --> O["Ollama on Mac mini"]
  W -->|"users, chats, file vectors"| P[("Postgres openwebui<br/>pgvector")]
```

---

## 2. 使用 · Use

| 中文 | English |
|---|---|
| 1. 複製管理員密碼（剪貼簿 60 秒後清除）。 | 1. Copy the admin password (the clipboard is cleared after 60 s). |

```bash
./scripts/copy-secret.sh open-webui open-webui-credentials WEBUI_ADMIN_PASSWORD
```

| 中文 | English |
|---|---|
| 2. 開 `https://chat.aiops.localhost`，用 `admin@aiops.localhost` 登入。 | 2. Open `https://chat.aiops.localhost` and sign in as `admin@aiops.localhost`. |
| 3. 左上角選模型：`notes-rag` 搜尋整個索引並自動判斷知識庫（例如「etcd 要怎麼備份？」）、`handbook-rag` 只查公司規範、`platform-rag` 只查平台文件與 runbook，`qwen3-8b` 一般聊天。 | 3. Pick a model at the top left: `notes-rag` searches the whole index and routes automatically (e.g. "How do I back up etcd?"), `handbook-rag` only the company handbook, `platform-rag` only the platform docs and runbooks, `qwen3-8b` general chat. |
| 4. 新增使用者：Admin Panel → Users → 新增（不開放自行註冊）。 | 4. Add users: Admin Panel → Users → add (self sign-up is closed). |

API（任何 OpenAI client 都能用 · works with any OpenAI client）：`ENABLE_API_KEYS` 預設關閉，所以沒有個人的 Open WebUI API key；叢集內可直接呼叫 rag-api。
API: `ENABLE_API_KEYS` is off by default, so per-user Open WebUI API keys are not available; inside the cluster, call rag-api directly.

```bash
curl -s http://rag-api.apps.svc:8082/v1/chat/completions \
  -H "Authorization: Bearer $RAG_API_TOKEN" -H 'Content-Type: application/json' \
  -d '{"model":"notes-rag","messages":[{"role":"user","content":"etcd 要怎麼備份？"}]}'
```

---

## 3. 設定 · Configuration

全部在 `deploy/platform/open-webui/open-webui.yaml`，由 Argo CD（app `open-webui`，wave 5）同步。
Everything is in `deploy/platform/open-webui/open-webui.yaml`, synced by Argo CD (app `open-webui`, wave 5).

| 設定 · Setting | 中文 | English |
|---|---|---|
| `ENABLE_PERSISTENT_CONFIG=false` | 環境變數永遠優先，管理介面的修改在重啟後回到 Git 的值。 | Env vars always win; changes made in the admin UI revert to Git on restart. |
| `OPENAI_API_BASE_URLS` / `OPENAI_API_KEYS` | LiteLLM 與 rag-api 兩個連線；金鑰來自 Secret，用 `$(VAR)` 組合。 | Two connections, LiteLLM and rag-api; keys come from Secrets, combined with `$(VAR)`. |
| `TASK_MODEL_EXTERNAL=qwen3-8b` | 對話標題等背景任務走小模型，不會觸發 `notes-rag` workflow。追問建議、標籤、自動完成都關閉，減輕單台 Ollama 的負載。 | Background tasks such as chat titles use the small model and never start a `notes-rag` workflow. Follow-ups, tags and autocomplete are off to spare the single Ollama host. |
| `RAG_EMBEDDING_ENGINE=openai` + `bge-m3` | 聊天中附加的檔案經 LiteLLM 做 embedding，存進 `openwebui` 資料庫的 pgvector。 | Files attached in a chat are embedded through LiteLLM and stored with pgvector in the `openwebui` database. |
| `WEBUI_ADMIN_EMAIL` + Secret `WEBUI_ADMIN_PASSWORD` | 第一次啟動時建立管理員，之後註冊關閉（`ENABLE_SIGNUP=false`）。 | Creates the admin on first start; sign-up stays closed (`ENABLE_SIGNUP=false`). |
| `OFFLINE_MODE`、`ENABLE_WEB_SEARCH=false` 等 · etc. | 不下載模型、不查版本、不搜尋網路、不分享到社群。 | No model downloads, update checks, web search or community sharing. |
| `ENABLE_OTEL_TRACES=true` | Trace 送到 OTel Collector（PII 遮罩後才進 Tempo / Phoenix）。 | Traces go to the OTel Collector (PII is masked before Tempo / Phoenix). |

Secrets（`scripts/seal-secrets.sh`、`scripts/litellm-key.sh`）：
- `open-webui/open-webui-credentials`：`DATABASE_URL`、`WEBUI_SECRET_KEY`、`WEBUI_ADMIN_PASSWORD`、`RAG_API_TOKEN`（與 `apps/rag-api-token` 同值，兩者一起產生 · same value as `apps/rag-api-token`, generated together）。
- `open-webui/open-webui-litellm`：`LITELLM_API_KEY`（`scripts/litellm-key.sh open-webui open-webui qwen3-8b,bge-m3 5 60`）。
- `database/openwebui-db-credentials`：CNPG managed role `openwebui`。

---

## 4. 安全 · Security

| 控制 · Control | 中文 | English |
|---|---|---|
| Pod | 非 root（UID 10001）、唯讀 root filesystem、drop ALL capabilities、restricted PSS；可寫的只有 PVC、`/tmp`、`/var/static`。 | Non-root (UID 10001), read-only root filesystem, all capabilities dropped, restricted PSS; only the PVC, `/tmp` and `/var/static` are writable. |
| 網路 · Network | `netpol-open-webui.yaml`：進只允許 Gateway；出只允許 DNS、LiteLLM、rag-api、Postgres、OTel Collector。rag-api 只收 Open WebUI 的連線。 | `netpol-open-webui.yaml`: ingress from the Gateway only; egress to DNS, LiteLLM, rag-api, Postgres and the OTel Collector only. rag-api accepts connections from Open WebUI only. |
| 身分 · Identity | rag-api 要 Bearer token；LiteLLM key 限模型、預算、rpm；使用者不能自加連線（`ENABLE_DIRECT_CONNECTIONS=false`）。 | rag-api needs the bearer token; the LiteLLM key is scoped by model, budget and rpm; users cannot add their own connections (`ENABLE_DIRECT_CONNECTIONS=false`). |
| 驗證 · Verified | `scripts/verify-security.sh` 的 open-webui 區段 9 項檢查（2026-12-17 全數通過）。 | Nine checks in the open-webui section of `scripts/verify-security.sh` (all passed on 2026-12-17). |

---

## 5. 2026-12-17 驗證 · Verified on 2026-12-17

| 項目 · Check | 結果 · Result |
|---|---|
| 管理員登入、註冊被拒 · admin sign-in, sign-up refused | 成功；註冊 403 · OK; sign-up 403 |
| 模型清單 · model list | `qwen3-8b`、`bge-m3`、`notes-rag` |
| `notes-rag`「etcd 要怎麼備份？」 | 有出處的答案（CKA etcd 筆記，score 0.74）；非串流 22 秒、串流 9 秒 · cited answer (CKA etcd notes, score 0.74); 22 s non-streaming, 9 s streaming |
| `qwen3-8b` 一般聊天 · general chat | 3 秒 · 3 s |
| Tempo trace | 同一個 trace：`open-webui` → `rag-api` → `StartWorkflow:AskWorkflow` → `rag-worker`（rewrite / retrieve / generate）→ `litellm` · one trace across all five services |
| 記憶體 · memory | 約 336 MiB（Dify 9 個 Pod 約 1.8 GiB）· ~336 MiB (Dify's nine Pods ~1.8 GiB) |

---

## 6. 限制 · Limits

| 中文 | English |
|---|---|
| `notes-rag` 只用最後一則使用者訊息；追問時要把問題寫完整。 | `notes-rag` uses only the last user message; ask follow-ups as complete questions. |
| 串流是「等 workflow 完成後一次送出」，等待期間每 10 秒送 keep-alive，不是逐字輸出。 | Streaming waits for the workflow and then sends the whole answer, with keep-alives every 10 s, not token by token. |
| 管理員仍是本機帳號密碼，沒有 SSO / MFA；規劃接 Dex + oauth2-proxy。 | The admin is still a local password account without SSO / MFA; Dex + oauth2-proxy is planned. |

相關文件 · Related: [architecture.md](architecture.md) · [rag.md](rag.md) · [security.md](security.md) · [access.md](access.md) · [ADR 0005](adr/0005-open-webui-replaces-dify.md)
