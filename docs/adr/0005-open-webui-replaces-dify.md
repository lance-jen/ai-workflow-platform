# ADR 0005：以 Open WebUI 取代 Dify · Open WebUI replaces Dify

## 狀態 · Status
已採用，2026-12-17（取代 Dify 前端，2026-12-11 起）
Accepted, 2026-12-17 (replaces the Dify front end, in place since 2026-12-11)

## 背景 · Context

| 中文 | English |
|---|---|
| 目標架構把職責分清楚：前端只負責和人互動，Temporal 負責長流程、排程與重試，LiteLLM 負責金鑰與預算，維運動作經 MCP 工具執行並需要核准。 | The target architecture separates duties: the front end only talks to people, Temporal owns long-running flows, schedules and retries, LiteLLM owns keys and budgets, and ops actions run through MCP tools behind approval. |
| Dify 本身也是編排引擎（Chatflow、Workflow、外掛、程式沙箱）。它和 Temporal 搶同一個職責，而知識問答最後還是要經 rag-api 進 Temporal，Dify 的編排實際上沒有用到。 | Dify is an orchestration engine in its own right (Chatflow, Workflow, plugins, code sandbox). It competed with Temporal for the same job, while knowledge Q&A had to go through rag-api into Temporal anyway, so Dify's orchestration went unused. |
| 成本：9 個 Pod、閒置約 1.8 GiB、上游映像以 root 執行（namespace 只能用 baseline PSS）、需要 squid SSRF proxy、外掛市集的 FQDN 出口、Redis 與兩個資料庫。 | Cost: 9 Pods, ~1.8 GiB idle, upstream images running as root (the namespace could only use baseline PSS), a squid SSRF proxy, FQDN egress to the plugin marketplace, Redis and two databases. |

## 決策 · Decision

| 中文 | English |
|---|---|
| 用 Open WebUI（`v0.14.0-slim`）當聊天前端。它是 OpenAI API 的 client：一般聊天連 LiteLLM，知識問答連 rag-api 新增的 OpenAI 相容端點（模型 `notes-rag`）。每個問題仍是一個 Temporal `AskWorkflow`。 | Use Open WebUI (`v0.14.0-slim`) as the chat front end. It is an OpenAI API client: general chat goes to LiteLLM, knowledge Q&A to rag-api's new OpenAI-compatible endpoint (model `notes-rag`). Each question is still one Temporal `AskWorkflow`. |
| 設定由 GitOps 擁有（`ENABLE_PERSISTENT_CONFIG=false`）；管理員帳號來自 SealedSecret，不開放註冊。 | GitOps owns the configuration (`ENABLE_PERSISTENT_CONFIG=false`); the admin account comes from a SealedSecret, and sign-up is closed. |
| 刪除 Dify 及其資料（namespace、PVC、`dify` / `dify_plugin` 資料庫與角色、LiteLLM key）。DSL 範本留在 `dify/` 作為歷史紀錄。 | Delete Dify and its data (namespace, PVCs, the `dify` / `dify_plugin` databases and role, its LiteLLM key). The DSL template stays in `dify/` as history. |

## 結果 · Consequences

| 中文 | English |
|---|---|
| **更好：** 1 個 Pod、約 0.34 GiB；非 root、唯讀 root filesystem、restricted PSS；不需要 SSRF proxy，也完全沒有外網出口。 | **Better:** one Pod, ~0.34 GiB; non-root, read-only root filesystem, restricted PSS; no SSRF proxy and no internet egress at all. |
| **更好：** 一條 trace 從 Open WebUI 經 rag-api、Temporal、rag-worker 到 LiteLLM（2026-12-17 在 Tempo 驗證）。 | **Better:** one trace runs from Open WebUI through rag-api, Temporal and rag-worker to LiteLLM (checked in Tempo on 2026-12-17). |
| **更好：** 任何 OpenAI 相容 client（OpenCode、腳本、Slack bot）都能用同一個 `notes-rag` 端點。 | **Better:** any OpenAI-compatible client (OpenCode, scripts, a Slack bot) can use the same `notes-rag` endpoint. |
| **失去：** 低程式碼的視覺化流程編輯。需要多步驟流程時寫成 Temporal workflow，不在前端拼裝。 | **Lost:** visual low-code flow editing. Multi-step flows become Temporal workflows rather than front-end assemblies. |
| **限制：** `notes-rag` 只看最後一則使用者訊息（檢索不帶多輪上下文）；串流是等 workflow 完成後一次送出整段答案，中間只送 keep-alive。 | **Limits:** `notes-rag` reads only the last user message (retrieval is single-turn); streaming sends keep-alives while the workflow runs, then the whole answer at once. |

## 下一步 · Next
Slack ChatOps 卡片（Socket Mode）、SSO 核准頁（Dex + oauth2-proxy）、MCP 維運工具與 OpenCode client。
Slack ChatOps cards (Socket Mode), an SSO approval page (Dex + oauth2-proxy), MCP ops tools and an OpenCode client.
