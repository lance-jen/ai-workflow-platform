# 維運 MCP 工具與 OpenCode · Ops MCP Tools and OpenCode

> 中英對照。技術名詞保留英文。
> Bilingual (Traditional Chinese / English). Technical terms stay in English.

---

## 1. 做什麼 · What it does

| 中文 | English |
|---|---|
| `ops-mcp` 是一個 MCP server，把叢集的唯讀資訊和告警分流 workflow 變成工具，任何 MCP client（OpenCode、Claude Code、其他 agent）都能用。 | `ops-mcp` is an MCP server that turns the cluster's read-only views and the alert-triage workflow into tools for any MCP client (OpenCode, Claude Code, other agents). |
| **讀取工具**直接回答：Pod、Deployment、事件、log（遮罩後）、PromQL、runbook（RAG）、分流紀錄、Ollama 主機健康狀態。 | **Read tools** answer directly: Pods, Deployments, events, logs (redacted), PromQL, runbooks (RAG), triage runs, Ollama host health. |
| **請求工具**不會自己執行：重啟 Deployment、刪 Pod、重啟 Ollama 都只會啟動一次分流 run，套用同一套 policy，等人在 Slack 卡片或核准頁核准後才執行並驗證。 | **Request tools** never act on their own: restarting a Deployment, deleting a Pod or restarting Ollama only starts a triage run, which applies the same policy and acts and verifies only after a person approves in Slack or on the approval page. |
| 這呼應「不跟 Temporal 搶編排」：agent 負責問與提議，Temporal 負責流程、核准、重試與稽核紀錄。 | This keeps "do not compete with Temporal for orchestration": the agent asks and proposes; Temporal owns the flow, the approval, retries and the audit trail. |

```mermaid
flowchart LR
  OC["OpenCode / 任何 MCP client"] -->|"HTTPS + bearer token"| MCP["ops-mcp<br/>mcp.aiops.localhost"]
  MCP -->|"get/list (apps)"| K8S["Kubernetes API"]
  MCP --> PROM["Prometheus"]
  MCP -->|"AskWorkflow"| RAG["rag-worker"]
  MCP -->|"start TriageWorkflow<br/>(OpsRequest)"| WF["TriageWorkflow"]
  WF --> CARD["Slack 卡片 / 核准頁<br/>Slack card / approval page"]
  CARD -->|"approve"| WF
  WF -->|"restart / delete"| ACT["triage-worker-act"]
  WF -->|"restart_ollama"| ANS["ops-ansible"]
  ANS -->|"SSH, allow-listed playbook"| MINI["Mac mini (Ollama)"]
```

**實測 · Verified (2026-12-17)：** MCP `request_delete_pod`（client opencode）→ 05:53:05 分流 run `ops-opencode-249668408cac` 開始、蒐證 7 項、Slack 卡片 → 05:53:15 在 Slack 核准（oncall-1）→ Pod 刪除重建 → 05:54:16 驗證通過，`remediated`。`host_health` 經 Ansible 從叢集 SSH 到 Mac mini，四項檢查全過。
MCP `request_delete_pod` (client opencode) → triage run `ops-opencode-249668408cac` started at 05:53:05, 7 evidence items, Slack card → approved in Slack at 05:53:15 (oncall-1) → Pod deleted and recreated → verified at 05:54:16, `remediated`. `host_health` ran over SSH from the cluster to the Mac mini via Ansible; all four checks passed.

---

## 2. 工具 · Tools

| 工具 · Tool | 類型 · Kind | 中文 | English |
|---|---|---|---|
| `list_pods` | read | `apps` 的 Pod：phase、ready、重啟次數、上次終止原因、limits | Pods in `apps`: phase, readiness, restarts, last termination, limits |
| `describe_deployment` | read | 副本、image、conditions、上次修復時間 | Replicas, image, conditions, last remediation |
| `recent_events` | read | 最新事件（最多 50 筆） | Newest events (at most 50) |
| `pod_logs` | read | 最後 N 行（最多 200），遮罩 PII，包在 `<untrusted>` 裡 | Last N lines (at most 200), PII-redacted, wrapped in `<untrusted>` |
| `query_prometheus` | read | Instant PromQL（最多 500 字元） | Instant PromQL (at most 500 characters) |
| `ask_runbooks` | read | 用 RAG 回答並附來源 | RAG answer with sources |
| `list_triage_runs` / `triage_run` | read | 分流與請求 run 的狀態、核准、驗證、時間軸 | State, approval, verification and timeline of triage and request runs |
| `host_health` | read | Ollama 主機：brew service、已載入模型、磁碟、API（唯讀 playbook） | Ollama host: brew service, loaded models, disk, API (read-only playbook) |
| `request_restart_deployment` | request | 要求 rolling restart | Ask for a rolling restart |
| `request_delete_pod` | request | 要求刪除一個 Pod | Ask to delete one Pod |
| `request_restart_ollama` | request | 要求重啟 Ollama（只能在核准頁核准） | Ask to restart Ollama (approved on the approval page only) |

---

## 3. 安全設計 · Security design

| 控制 · Control | 中文 | English |
|---|---|---|
| 身分 · Identity | 每個 client 一把 token（Secret `ops-mcp-clients`，檔名 = client 名稱）。workflow 記錄的請求者來自比對到的 token，不是呼叫者傳的值。沒有 token 一律 401。 | One token per client (Secret `ops-mcp-clients`, file name = client). The requester recorded in the workflow comes from the token that matched, never from the caller. No token means 401. |
| 最小權限 · Least privilege | ServiceAccount `ops-mcp` 只能在 `apps` get/list Pod、log、事件、Deployment、ReplicaSet；不能刪、不能讀 Secret、看不到其他 namespace。沒有 LiteLLM key。 | ServiceAccount `ops-mcp` can only get/list Pods, logs, events, Deployments and ReplicaSets in `apps`; it cannot delete, read Secrets or see other namespaces. It has no LiteLLM key. |
| 寫入走核准 · Writes need approval | 請求變成 `TriageWorkflow`（`OpsRequest`）：略過 LLM 診斷，但 policy（namespace、受保護清單、每小時一次）、核准、驗證、報告全部照舊。 | A request becomes a `TriageWorkflow` with an `OpsRequest`: the LLM diagnosis is skipped, but the policy (namespace, protected list, one action per hour), approval, verification and report all still apply. |
| 主機動作 · Host actions | `restart_ollama` 不在 LLM 的動作清單裡，只有人透過請求才會出現；Slack 卡片不能核准它，要到核准頁。 | `restart_ollama` is not in the LLM's action list; only a person's request can produce it, and the Slack card cannot approve it: the approval page does. |
| Ansible | 只跑 image 內白名單 playbook（`ollama-health` 唯讀、`ollama-restart`），呼叫端只能給名稱，不能給 extra-vars、主機或 module。主機金鑰固定（`StrictHostKeyChecking=yes`）。 | Only allow-listed playbooks baked into the image run (`ollama-health` read-only, `ollama-restart`); the caller gives a name only, no extra-vars, host or module. The host key is pinned (`StrictHostKeyChecking=yes`). |
| SSH 金鑰 · SSH key | 只有 `ops-ansible` Pod 持有（SealedSecret，複製到記憶體型 `/tmp`）；`authorized_keys` 加 `restrict,from="<Mac IP>"`；只有這個 Pod 能連主機的 22 port（CiliumNetworkPolicy）。 | Only the `ops-ansible` Pod holds it (SealedSecret, copied to memory-backed `/tmp`); `authorized_keys` has `restrict,from="<Mac IP>"`; only this Pod may reach the host's port 22 (CiliumNetworkPolicy). |
| 不可信文字 · Untrusted text | log 包在 `<untrusted>`，agent 的 system prompt 說明那是資料；就算 agent 被 log 裡的指令誘導，它也只能「提出請求」，仍要人核准。 | Logs are wrapped in `<untrusted>` and the agent's system prompt says they are data; even an agent misled by text in a log can only request, and a person still approves. |
| 入口 · Entry point | `mcp.aiops.localhost` 經 Gateway（綁 127.0.0.1、本機 CA）；MCP SDK 的 DNS rebinding 保護只接受預期的 Host。 | `mcp.aiops.localhost` through the Gateway (bound to 127.0.0.1, local CA); the MCP SDK's DNS-rebinding protection accepts only the expected Host. |

---

## 4. OpenCode

| 中文 | English |
|---|---|
| repo 根目錄的 `opencode.json` 定義 provider `aiops`（LiteLLM，qwen3-8b）、remote MCP server `aiops-ops`，以及預設 agent `ops`：除了 aiops-ops 的 MCP 工具，其他工具（shell、編輯、網路）全部拒絕。 | `opencode.json` at the repo root defines the `aiops` provider (LiteLLM, qwen3-8b), the remote MCP server `aiops-ops`, and the default agent `ops`: every tool other than aiops-ops's MCP tools (shell, edit, web) is denied. |
| `scripts/opencode.sh` 啟動時從叢集讀出 OpenCode 專用的 LiteLLM key（`opencode-litellm`：只能用 qwen3-8b、每 30 天 $2、60 rpm）和 MCP token，只放在該 process 的環境變數。 | `scripts/opencode.sh` reads OpenCode's own LiteLLM key (`opencode-litellm`: qwen3-8b only, $2 per 30 days, 60 rpm) and its MCP token from the cluster at start-up, into that process's environment only. |

```bash
./scripts/opencode.sh
```

```bash
./scripts/opencode.sh run "shop-api 正常嗎？"
```

| 中文 | English |
|---|---|
| **為什麼 `codemode: false`：** OpenCode 2.5 預設把 MCP 工具包成 Code Mode：只給模型一個 `execute` 工具，要模型寫 JavaScript 去呼叫工具。qwen3-8b 做不到，回覆解析不出來，結果是空的。關掉後 12 個工具直接以 function 送出，模型就會正常呼叫。 | **Why `codemode: false`:** OpenCode 2.5 wraps MCP tools in Code Mode by default: the model gets one `execute` tool and must write JavaScript that calls the tools. qwen3-8b cannot do that; its reply could not be parsed and came back empty. With Code Mode off, the 12 tools are sent as plain functions and the model calls them. |
| **為什麼 `--standalone`：** OpenCode 2.x 預設連到共用的背景 server，那個 server 保留它第一次啟動時的環境變數，看不到啟動腳本給的 key 和 token（MCP 會回 401）。 | **Why `--standalone`:** OpenCode 2.x connects to a shared background server by default; that server keeps the environment it first started with and never sees the launcher's key and token (MCP returns 401). |
| **為什麼逐一拒絕內建工具：** 「全部拒絕、只開放 MCP」的寫法會連 MCP 工具一起擋掉，模型看不到工具就會編造輸出。 | **Why deny built-in tools one by one:** a "deny all, allow MCP" rule also filtered out the MCP tools, and a model with no tools invents output. |
| 除錯：`AIOPS_LLM_URL=http://127.0.0.1:18080/v1 scripts/opencode.sh` 可讓請求先經過本機的記錄 proxy。 | Debugging: `AIOPS_LLM_URL=http://127.0.0.1:18080/v1 scripts/opencode.sh` sends requests through a local logging proxy first. |
| **實測 · Verified (2026-12-17)：** `scripts/opencode.sh run "列出 apps namespace 的 Pod"` → 模型呼叫 `aiops-ops_list_pods`（ops-mcp 記錄 `tool list_pods by opencode`），列出的 10 個 Pod 與叢集一致。 | `scripts/opencode.sh run "列出 apps namespace 的 Pod"` → the model called `aiops-ops_list_pods` (ops-mcp logged `tool list_pods by opencode`) and listed the same 10 Pods the cluster runs. |
| 限制：qwen3-8b 的 context 是 16k（`num_ctx` 16384），工具呼叫比大型模型不穩；需要時可換成較大的模型（LiteLLM 加一個 alias，key 加上該模型）。 | Limit: qwen3-8b has a 16k context (`num_ctx` 16384) and calls tools less reliably than large models; switch to a bigger model when needed (add a LiteLLM alias and allow it on the key). |

---

## 5. 設定 · Setup

| # | 中文 | English |
|---|---|---|
| 1 | `scripts/ops-secrets.sh clients`：產生每個 client 的 token 並封裝。 | `scripts/ops-secrets.sh clients`: a token per client, sealed. |
| 2 | `ANSIBLE_HOST=<LAN 位址> ANSIBLE_USER=<SSH 帳號> scripts/ops-secrets.sh ansible`（兩個都必填，repo 不寫死）：產生 SSH 金鑰、固定主機金鑰（取自本機 `~/.ssh/known_hosts`）、封裝，並印出要加到主機 `authorized_keys` 的那一行。 | `ANSIBLE_HOST=<LAN address> ANSIBLE_USER=<SSH user> scripts/ops-secrets.sh ansible` (both required; the repo hard-codes neither): an SSH key, the host key pinned from this Mac's `~/.ssh/known_hosts`, sealed; prints the line to add to the host's `authorized_keys`. |
| 3 | `scripts/litellm-key.sh opencode apps qwen3-8b 2 60`：OpenCode 的 LiteLLM key。 | `scripts/litellm-key.sh opencode apps qwen3-8b 2 60`: OpenCode's LiteLLM key. |
| 4 | `brew install opencode`，然後 `scripts/opencode.sh`。 | `brew install opencode`, then `scripts/opencode.sh`. |

---

## 6. 元件 · Pieces

| 檔案 · File | 中文 | English |
|---|---|---|
| `workers/ops/mcp_server.py` | MCP server（MCP SDK 2.3 `MCPServer`，streamable HTTP、stateless、JSON 回應）與 token 驗證。 | MCP server (MCP SDK 2.3 `MCPServer`, streamable HTTP, stateless, JSON responses) and token check. |
| `workers/ops/ansible.py`、`playbooks/`、`callback_plugins/` | Ansible worker、白名單 playbook、把結果輸出成 JSON 的 callback。 | Ansible worker, allow-listed playbooks, a callback that reports results as JSON. |
| `workers/triage/workflows.py`、`policy.py`、`models.py` | `OpsRequest`、主機動作分支、`check_policy(requested=True)`。 | `OpsRequest`, the host-action branch, `check_policy(requested=True)`. |
| `deploy/apps/triage-agent/ops-mcp.yaml`、`ops-ansible.yaml` | Deployment、ServiceAccount、Role、Service、ReferenceGrant。 | Deployments, ServiceAccounts, Role, Service, ReferenceGrant. |
| `deploy/platform/security-baseline/netpol-apps.yaml` | `ops-mcp-ingress`、`ops-mcp-prometheus-egress`、`ops-ansible-egress`。 | `ops-mcp-ingress`, `ops-mcp-prometheus-egress`, `ops-ansible-egress`. |
| `opencode.json`、`scripts/opencode.sh` | OpenCode 設定與啟動腳本。 | OpenCode config and launcher. |

相關文件 · Related: [chatops.md](chatops.md) · [triage-agent.md](triage-agent.md) · [security.md](security.md)
