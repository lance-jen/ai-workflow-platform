# Dify 低程式碼應用層 · Dify Low-Code App Layer

> **已移除 · Removed（2026-12-17）**
>
> | 中文 | English |
> |---|---|
> | Dify 已由 Open WebUI 取代（[ADR 0005](adr/0005-open-webui-replaces-dify.md)、[open-webui.md](open-webui.md)）。本文保留作為歷史紀錄；`dify/study-notes-assistant.yml` 仍可匯入任何 Dify，它呼叫的 `POST /v1/ask` 仍在。 | Dify was replaced by Open WebUI ([ADR 0005](adr/0005-open-webui-replaces-dify.md), [open-webui.md](open-webui.md)). This page is kept as history; `dify/study-notes-assistant.yml` still imports into any Dify, and the `POST /v1/ask` it calls still exists. |


> 中英對照。技術名詞保留英文。
> Bilingual (Traditional Chinese / English). Technical terms stay in English.

## 1. 定位 · Role in the platform

**中文**

Dify 是平台的**低程式碼前端與編排層**，不重造任何既有能力：

- **模型：** 透過 LiteLLM，用 Dify 自己的 virtual key（只允許 `qwen3-8b`、`bge-m3`，$5/30 天、300 rpm）。
- **知識問答：** 不在 Dify 裡重建知識庫，而是用 HTTP Request 節點呼叫 **RAG API**，每次請求在 Temporal 上執行一次 `AskWorkflow`，所以重試、拒答門檻、引用來源、payload 加密都和 CLI 一樣。
- **分工：** Dify 負責「誰都能拖拉組合的 UI 與流程」，Temporal 負責「可靠執行」，LiteLLM 負責「模型治理」。

**English**

Dify is the platform's **low-code front end and orchestration layer**. It rebuilds nothing the platform already has:

- **Models:** through LiteLLM with Dify's own virtual key (`qwen3-8b` and `bge-m3` only, $5 per 30 days, 300 rpm).
- **Knowledge Q&A:** no second knowledge base inside Dify. An HTTP Request node calls the **RAG API**, and each request runs one `AskWorkflow` on Temporal, so retries, the refusal gate, citations and payload encryption are the same as for the CLI.
- **Division of labour:** Dify gives a drag-and-drop UI and flow; Temporal gives durable execution; LiteLLM gives model governance.

```mermaid
flowchart LR
  U(["Browser"]) -->|https://dify.aiops.localhost| GW["Cilium Gateway"]
  GW --> PX["dify-proxy (nginx)"]
  PX --> WEB["dify-web"]
  PX --> API["dify-api / worker / beat"]
  API --> PD["plugin-daemon<br/>OpenAI-API-compatible plugin"]
  PD -->|virtual key dify| LLM["LiteLLM"] --> OL["Ollama (Mac mini)"]
  API -->|HTTP Request node| SQ["ssrf-proxy (squid)<br/>allow-list: RAG API only"]
  SQ -->|Bearer token| RA["rag-api (apps)"]
  RA -->|mTLS, encrypted payloads| T["Temporal AskWorkflow"] --> W["rag-worker"]
  API --> PG[("Postgres: dify, dify_plugin<br/>pgvector")]
  API --> R[("Redis")]
  API --> SB["sandbox<br/>code nodes, no egress"]
```

## 2. 部署 · Deployment

| 項目 · Item | 設定 · Setting |
|---|---|
| Chart | `dify` 0.41.0（社群 · community, BorisPolonsky/dify-helm），Dify 1.20.0 |
| Argo CD | `deploy/root/apps/dify.yaml`，wave 5，project `platform` |
| Values | `deploy/platform/dify/values.yaml` |
| Namespace | `dify`（PSA baseline enforce，restricted warn/audit；`security.aiops/enforce`） |
| 元件 · Components | api、worker、beat、web、proxy (nginx)、sandbox、ssrf-proxy (squid)、plugin-daemon、redis |
| 不部署 · Not deployed | 內建 Postgres、Weaviate、agent backend、local sandbox · bundled Postgres, Weaviate, agent backend, local sandbox |
| 資料庫 · Database | 共用 CloudNativePG `temporal-pg`：role `dify`，database `dify`（含 pgvector）與 `dify_plugin` · shared CloudNativePG: role `dify`, databases `dify` (with pgvector) and `dify_plugin` |
| 入口 · Entry | `https://dify.aiops.localhost`（chart 內建 HTTPRoute → Gateway `aiops`） |

### 2.1 Secret 處理 · Secrets

**中文**

這個 chart 會把 values 裡的密碼直接渲染成自己的 Secret。為了不讓明文進 Git：

- values 裡所有密碼欄位都是 `unused-see-dify-credentials` 佔位字串。
- 真正的值放在 SealedSecret `dify-credentials`（`scripts/seal-secrets.sh` 產生），透過 `extraEnv` 的 `secretKeyRef` 注入。
- Kubernetes 規則是 `env` 優先於 `envFrom` 的同名變數，所以佔位字串永遠不會被使用。
- Redis 子 chart 直接用 `auth.existingSecret`。

**English**

The chart renders its own Secrets from values. To keep plaintext out of Git:

- Every password field in values is the placeholder `unused-see-dify-credentials`.
- The real values live in the SealedSecret `dify-credentials` (made by `scripts/seal-secrets.sh`) and are injected through `extraEnv` with `secretKeyRef`.
- Kubernetes gives `env` precedence over a same-named variable from `envFrom`, so the placeholders are never used.
- The Redis subchart uses `auth.existingSecret` directly.

## 3. 安全 · Security

| 控制 · Control | 做法 · How |
|---|---|
| 預設拒絕 · Default deny | `netpol-dify.yaml`：namespace 內互通，其餘全擋 · pods talk inside the namespace, everything else is denied |
| 入口 · Ingress | 只有 Gateway（Cilium entity `ingress`）能連 nginx 8080 · only the Gateway reaches nginx on 8080 |
| 資料庫 · Database | 只有 api、worker、beat、plugin-daemon 能連 Postgres 5432，且 `sslmode=require` · only these four reach Postgres, over TLS |
| 模型 · Models | 只有 plugin-daemon 能連 LiteLLM，且要用 Dify 自己的 virtual key · only the plugin daemon reaches LiteLLM, with Dify's own key |
| 對外 · Internet | api、worker、plugin-daemon 只能連 `marketplace.dify.ai` 和 PyPI；SSRF proxy 另可連 marketplace 的套件 bucket（Cloudflare R2，下載外掛用）。刻意不開 `*.dify.ai`，所以 Dify 送往 `otel.dify.ai` 的遙測會被擋 · api, worker and plugin daemon reach only `marketplace.dify.ai` and PyPI; the SSRF proxy also reaches the marketplace's package bucket (Cloudflare R2, for plugin downloads). `*.dify.ai` is deliberately not allowed, so Dify's telemetry to `otel.dify.ai` is blocked |
| SSRF | HTTP Request 節點（在 Celery worker 執行）和 sandbox 都經過 squid；squid 白名單只有 RAG API 和外掛下載，其他（含叢集內服務）回 403 · HTTP Request nodes (run by the Celery worker) and the sandbox go through squid, which allows only the RAG API and plugin downloads |
| RAG API | NetworkPolicy 只收 ssrf-proxy 的連線，仍要 Bearer token；Temporal 用獨立的 client 憑證 `rag-api`（mTLS） · only the SSRF proxy may connect, a bearer token is still required, and it has its own Temporal client certificate |
| Admission | 映像檔 tag 全部固定（chart 預設的 `nginx:latest`、`ubuntu/squid:latest` 已改掉），每個容器都有記憶體上限 · all image tags pinned, every container has a memory limit |

驗證 · Verify: `scripts/verify-security.sh`（`--- dify isolation`）。

**已知限制 · Known limits**

- **中文：** Dify 上游映像檔以 root 執行，所以 namespace 只能 enforce `baseline`（其他 namespace 是 `restricted`）。
  **English:** Dify's upstream images run as root, so the namespace enforces `baseline` (the other namespaces enforce `restricted`).
- **中文：** Dify 自己的登入是唯一的使用者驗證；入口只綁 127.0.0.1。共用部署時要加 SSO（Dify 企業版或 Gateway 前加 OIDC）。
  **English:** Dify's own login is the only user authentication, and the entry point is bound to 127.0.0.1. A shared deployment needs SSO (Dify Enterprise, or OIDC in front of the Gateway).

## 4. 使用 · Usage

### 4.1 第一次設定 · First-time setup

**中文**

1. 打開 `https://dify.aiops.localhost/install`，自己建立管理員帳號（密碼只有你知道）。
2. **設定 → 模型供應商 → 安裝 `OpenAI-API-compatible`**（從 marketplace 下載）。
3. 新增模型：
   - `qwen3-8b`（LLM），API endpoint `http://litellm.ai-platform.svc:4000/v1`
   - `bge-m3`（Text Embedding），同一個 endpoint
   - API Key：執行下面的指令，把 key 複製到剪貼簿後貼上（不會印在畫面上，60 秒後清除）。
4. 匯入範例應用：**建立應用 → 匯入 DSL 檔案 → `dify/study-notes-assistant.yml`**，再到應用的「環境變數」填 `RAG_API_TOKEN`（同樣用下面的指令複製）。

**English**

1. Open `https://dify.aiops.localhost/install` and create the admin account yourself (only you know the password).
2. **Settings → Model Provider → install `OpenAI-API-compatible`** (downloaded from the marketplace).
3. Add the models:
   - `qwen3-8b` (LLM), API endpoint `http://litellm.ai-platform.svc:4000/v1`
   - `bge-m3` (Text Embedding), same endpoint
   - API key: run the command below, which puts the key on the clipboard without printing it (cleared after 60 s), and paste it.
4. Import the sample app: **Create app → Import DSL file → `dify/study-notes-assistant.yml`**, then set `RAG_API_TOKEN` under the app's environment variables (copied with the command below as well).

```bash
scripts/copy-secret.sh dify dify-litellm LITELLM_API_KEY
```

```bash
scripts/copy-secret.sh apps rag-api-token RAG_API_TOKEN
```

### 4.2 RAG API

```
POST http://rag-api.apps.svc.cluster.local:8082/v1/ask[?format=markdown]
Authorization: Bearer <RAG_API_TOKEN>
{"question": "etcd 要怎麼備份？", "top_k": 6, "hybrid": false}
```

| 回應 · Response | 內容 · Body |
|---|---|
| 200 JSON | `answer`, `grounded`, `sources[]`, `model`, `input_tokens`, `output_tokens` |
| 200 `text/markdown` | 回答加「來源 · Sources」清單，給 Answer 節點直接顯示 · the answer plus a sources list, for an Answer node to show as is |
| 400 / 401 / 413 / 502 | 參數錯誤、token 錯誤、body 太大、workflow 失敗 · bad input, bad token, body too large, workflow failed |

**調整檢索片段數 · Tuning top_k：** 範例應用把 `top_k` 放在環境變數 `TOP_K`（預設 6，範圍 1–12），在應用的「環境變數」改值後發布即可，不用改節點或重新部署。`hybrid` 和 `rewrite` 也能照同樣方式加進 HTTP 節點的 body。
The sample app reads `top_k` from the `TOP_K` environment variable (default 6, range 1–12): change it under the app's environment variables and publish, with no node edits or redeploy. `hybrid` and `rewrite` can be added to the HTTP node's body the same way.

**中文：** 問題和回答都不寫進 log；Temporal 裡只存密文（workflow id 前綴 `ask-dify-`）。
**English:** Questions and answers are never logged; Temporal stores only ciphertext (workflow ids start with `ask-dify-`).

## 5. 資源 · Resources

| 元件 · Component | 上限 · Limit |
|---|---|
| api、worker、plugin-daemon | 各 1 GiB · 1 GiB each |
| beat、web | 各 384 MiB · 384 MiB each |
| sandbox | 256 MiB |
| ssrf-proxy、redis | 各 128 MiB · 128 MiB each |
| proxy (nginx) | 64 MiB |

Docker Desktop VM 為此從 11.7 GB 調到約 15.6 GB。見 [capacity.md](capacity.md)。
The Docker Desktop VM was raised from 11.7 GB to about 15.6 GB for this. See [capacity.md](capacity.md).

## 6. 部署時踩到的坑 · Lessons from the rollout (2026-12-11)

| 現象 · Symptom | 原因與修正 · Cause and fix |
|---|---|
| squid 啟動就 OOMKilled · squid OOMKilled at start | 依容器的 fd 上限（約 100 萬）配置記憶體；設 `max_filedescriptors 1024`。<br/>It sizes tables by the container's fd limit (~1M); set `max_filedescriptors 1024`. |
| 經 squid 到 RAG API 得到 404 · 404 from the RAG API through squid | chart 把 sandbox 設成 originserver `cache_peer`，所有請求都送去 sandbox；加 `always_direct allow rag_api`。<br/>The chart declares the sandbox as an originserver `cache_peer`, so every request went there; add `always_direct allow rag_api`. |
| 外掛安裝失敗 · Plugin install failed | dify-api 經 SSRF proxy 下載外掛，白名單只有 RAG API；加上 marketplace 和它的 R2 bucket（squid 與 FQDN 政策都要）。<br/>dify-api downloads plugins through the SSRF proxy, which allowed only the RAG API; allow the marketplace and its R2 bucket (in squid and in the FQDN policy). |
| Chatflow 的 HTTP 節點逾時 · HTTP node timed out | Dify 1.20 由 Celery worker 執行 workflow，但 chart 只在 api 設 SSRF proxy；worker 直連 rag-api 被 NetworkPolicy 擋下。把 `SSRF_PROXY_HTTP(S)_URL` 也加到 worker 和 beat。<br/>Dify 1.20 runs workflows in the Celery worker, but the chart sets the SSRF proxy only on the api; the worker went direct and NetworkPolicy dropped it. Add `SSRF_PROXY_HTTP(S)_URL` to the worker and beat too. |
| 「開啟 Web 應用」連到 `http://` 打不開 · "Open web app" link was `http://` and failed | 沒設 `APP_WEB_URL` 時 Dify 依請求推算網址，而 Gateway 後面進來的是 HTTP；設 `APP_WEB_URL`、`SERVICE_API_URL`、`FILES_URL` 為 `https://dify.aiops.localhost`。<br/>With `APP_WEB_URL` unset, Dify derives it from the request, which arrives as HTTP behind the Gateway; set `APP_WEB_URL`, `SERVICE_API_URL` and `FILES_URL` to `https://dify.aiops.localhost`. |
| beat OOMKilled | Celery beat 會載入整個 Dify 程式；384 MiB → 640 MiB。<br/>Celery beat imports the whole Dify app; 384 MiB → 640 MiB. |

**驗證結果 · Verified (2026-12-11):** 在 Dify 預覽中問「NetworkPolicy 預設拒絕要怎麼寫？」，經 worker → squid → rag-api → Temporal `AskWorkflow`，約 19 秒回答並附 6 個來源。
Asking "NetworkPolicy 預設拒絕要怎麼寫？" in the Dify preview went worker → squid → rag-api → Temporal `AskWorkflow` and answered in ~19 s with 6 sources.

**已發佈 · Published (2026-12-11):** 「學習筆記助理」以 Web 應用發佈在 `https://dify.aiops.localhost/chat/<token>`（在 Dify 工作室 → 應用 → 發佈 → 開啟 Web 應用可取得網址）。只綁 127.0.0.1，不對外；Web 應用本身不需登入，靠 loopback 保護。
The Study-notes assistant is published as a web app at `https://dify.aiops.localhost/chat/<token>` (get the link from Studio → app → Publish → Open web app). It is bound to 127.0.0.1 only; the web app itself needs no login and relies on loopback for protection.
