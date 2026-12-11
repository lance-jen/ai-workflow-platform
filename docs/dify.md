# Dify 低程式碼應用層 · Dify Low-Code App Layer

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
| 對外 · Internet | 只允許 `marketplace.dify.ai`、`*.dify.ai`、PyPI（FQDN 政策，安裝外掛用） · only the marketplace and PyPI, by FQDN, for plugin installs |
| SSRF | HTTP Request 節點和 sandbox 都經過 squid；squid 白名單只有 RAG API，其他（含叢集內服務）回 403 · HTTP nodes and the sandbox go through squid, which allows the RAG API only |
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
