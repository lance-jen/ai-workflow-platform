# 架構圖 · Architecture Diagrams

> 架構圖（draw.io）· Architecture diagrams (draw.io):
> - High-level（簡化版，三條主線 · simplified, three main paths）：[architecture-high-level.drawio](diagrams/architecture-high-level.drawio) · [在 draw.io 開啟 · open in draw.io](https://app.diagrams.net/#Uhttps%3A%2F%2Fraw.githubusercontent.com%2Flance-jen%2Fai-workflow-platform%2Fmain%2Fdocs%2Fdiagrams%2Farchitecture-high-level.drawio)
> - 完整版 · Full：[architecture.drawio](diagrams/architecture.drawio) · [在 draw.io 開啟 · open in draw.io](https://app.diagrams.net/#Uhttps%3A%2F%2Fraw.githubusercontent.com%2Flance-jen%2Fai-workflow-platform%2Fmain%2Fdocs%2Fdiagrams%2Farchitecture.drawio)

> 中英對照。技術名詞保留英文。圖用 Mermaid 撰寫，GitHub 會直接渲染。
> Bilingual (Traditional Chinese / English). Technical terms stay in English. Diagrams are Mermaid, rendered by GitHub.

本頁是架構圖的主要版本，共五張圖，各從一個角度看同一個平台。
This page is the main set of architecture diagrams: five views of the same platform.

| # | 圖 · View | 回答的問題 · Question it answers |
|---|---|---|
| 1 | 系統全貌 · System overview | 有哪些元件、放在哪裡、怎麼連？ · What runs where, and how is it connected? |
| 2 | 安全分層 · Security layers | 一個請求經過哪些防線？ · Which controls does a request pass? |
| 3 | Temporal 信任鏈 · Temporal trust chain | worker 怎麼被認證、資料怎麼加密？ · How are workers authenticated and payloads encrypted? |
| 4 | 可觀測性 · Observability | 指標、日誌、trace 流向哪裡？ · Where do metrics, logs and traces go? |
| 5 | GitOps 交付 · GitOps delivery | 一次 commit 怎麼變成叢集裡的狀態？ · How does a commit become cluster state? |

---

## 1. 系統全貌 · System overview

```mermaid
flowchart TB
  subgraph LAPTOP["Laptop - macOS"]
    U(["Browser / temporal CLI / rag CLI"])
    EDGE["aiops-edge<br/>127.0.0.1:443"]
    TUN["SSH tunnel<br/>127.0.0.1:11434"]
    subgraph KIND["kind cluster aiops - Cilium eBPF, WireGuard, no kube-proxy"]
      GW["Cilium Gateway - Envoy<br/>HTTPS *.aiops.localhost<br/>TLS passthrough temporal-api.localhost"]
      subgraph NS_T["ns temporal"]
        TF["Temporal frontend<br/>gRPC 7233, mTLS"]
        TH["history / matching / worker<br/>internode mTLS"]
        TW["Temporal Web UI"]
      end
      subgraph NS_A["ns apps"]
        RAG["rag-worker<br/>Python Temporal worker"]
        CODEC["temporal-codec<br/>AES-256-GCM codec server"]
        RAPI["rag-api<br/>HTTP to AskWorkflow, mTLS client"]
        TRI["triage-agent<br/>RBAC only, planned"]
      end
      subgraph NS_W["ns open-webui"]
        OWUI["Open WebUI<br/>chat UI, non-root, read-only rootfs"]
      end
      subgraph NS_AI["ns ai-platform"]
        LLM["LiteLLM<br/>virtual keys, budget, rpm"]
        OSVC["Service ollama<br/>ExternalName"]
      end
      subgraph NS_DB["ns database"]
        PG[("CloudNativePG temporal-pg<br/>Temporal DB + rag pgvector")]
      end
      subgraph NS_O["ns observability"]
        OBS["OTel Collector, Prometheus,<br/>Grafana, Loki, Alloy, Tempo, Phoenix"]
      end
      subgraph NS_SYS["platform services"]
        ARGO["Argo CD"]
        CM["cert-manager<br/>private CA temporal-ca"]
        SEC["Kyverno, VAP, Falco,<br/>Sealed Secrets"]
      end
    end
  end
  MINI["Mac mini M4<br/>Ollama: qwen3 8b, bge-m3"]
  GH[("GitHub repo<br/>source of truth")]

  U -->|HTTPS| EDGE
  EDGE --> GW
  GW -->|UI| TW
  GW -->|passthrough, client cert| TF
  GW -->|decode / encode| CODEC
  GW --> LLM
  GW -->|chat.aiops.localhost| OWUI
  OWUI -->|chat, own virtual key| LLM
  OWUI -->|notes-rag, OpenAI API, Bearer token| RAPI
  RAPI -->|start AskWorkflow, mTLS| TF
  OWUI -->|SQL over TLS| PG
  GW --> OBS
  GW --> ARGO
  TW -->|mTLS| TF
  TF <--> TH
  TH --> PG
  RAG -->|long poll, mTLS| TF
  RAG -->|embed and chat| LLM
  RAG -->|SQL over TLS| PG
  LLM --> OSVC --> TUN -->|SSH| MINI
  RAG -.->|OTLP| OBS
  LLM -.->|OTLP| OBS
  CM -.->|issues certs| TF
  CM -.->|issues certs| RAG
  ARGO -->|pull| GH
```

**中文**

- **單一入口：** 所有 UI 和 API 都經過 `aiops-edge`（只綁 127.0.0.1）再進 Cilium Gateway，不用 `kubectl port-forward`。
- **Temporal gRPC 走 TLS passthrough：** Gateway 不解密，客戶端憑證直接送到 frontend 驗證。
- **Worker 是主動拉（pull）：** rag-worker 長輪詢（long poll）task queue `rag`，Temporal 不需要連到 worker，所以 worker 沒有 Service。
- **推論在叢集外：** LiteLLM 經 ExternalName Service 和 SSH tunnel 到 Mac mini 上的 Ollama，Ollama 不對區網開放。
- **Open WebUI 是聊天前端：** 一般聊天走 LiteLLM（自己的 virtual key）；選「notes-rag」模型時，Open WebUI 用 OpenAI 相容 API 呼叫 rag-api，每個問題由 Temporal 執行一個 `AskWorkflow`。編排只在 Temporal，不在前端，見 [open-webui.md](open-webui.md)。
- **刻意不對外公開：** Postgres、Loki、OTel Collector、Ollama、rag-api。

**English**

- **One entry point:** every UI and API goes through `aiops-edge` (bound to 127.0.0.1) into the Cilium Gateway, with no `kubectl port-forward`.
- **Temporal gRPC uses TLS passthrough:** the Gateway does not terminate TLS, so the client certificate reaches the frontend, which verifies it.
- **Workers pull:** rag-worker long-polls the `rag` task queue. Temporal never connects to the worker, so the worker has no Service.
- **Inference runs outside the cluster:** LiteLLM reaches Ollama on the Mac mini through an ExternalName Service and an SSH tunnel; Ollama is not exposed on the LAN.
- **Open WebUI is the chat front end:** general chat goes to LiteLLM (its own virtual key); the "notes-rag" model calls rag-api over the OpenAI-compatible API, and Temporal runs one `AskWorkflow` per question. Orchestration stays in Temporal, not in the front end. See [open-webui.md](open-webui.md).
- **Not exposed on purpose:** Postgres, Loki, the OTel Collector, Ollama and rag-api.

---

## 2. 安全分層 · Security layers

```mermaid
flowchart TB
  subgraph L1["1. 交付 · Delivery"]
    G1["Git: SealedSecrets only, no plaintext secret"]
    G2["Argo CD AppProjects: platform / apps,<br/>allowed repos and namespaces"]
  end
  subgraph L2["2. 準入 · Admission"]
    A1["Pod Security Admission: restricted"]
    A2["ValidatingAdmissionPolicy + Kyverno:<br/>pinned image tags, limits,<br/>no hostNetwork, no default SA token"]
  end
  subgraph L3["3. 網路 · Network"]
    N1["default-deny NetworkPolicy per namespace"]
    N2["CiliumNetworkPolicy: Gateway only via entity ingress;<br/>FQDN egress allow-lists"]
    N4["Open WebUI egress: LiteLLM, rag-api, Postgres, OTel only; no internet"]
    N3["WireGuard node-to-node encryption"]
  end
  subgraph L4["4. 身分 · Identity"]
    I1["Temporal mTLS: frontend requires client cert<br/>signed by temporal-ca"]
    I4["RAG API bearer token for Open WebUI;<br/>Open WebUI admin from SealedSecret, sign-up closed"]
    I2["LiteLLM virtual key per workload:<br/>model allow-list, budget, rpm"]
    I3["least-privilege ServiceAccount RBAC"]
  end
  subgraph L5["5. 資料 · Data"]
    D1["Payload encryption: AES-256-GCM,<br/>key id bound as AAD"]
    D2["Postgres over TLS"]
    D3["secret scan before ingest,<br/>refuse when notes do not cover"]
  end
  subgraph L6["6. 執行期 · Runtime"]
    R1["Falco syscall rules"]
    R2["Kubernetes audit log -> Loki"]
  end
  L1 --> L2 --> L3 --> L4 --> L5
  L6 -.->|watches all layers| L3
```

**中文**

每一層都假設上一層可能失守。例如：就算某個 Pod 繞過 NetworkPolicy 連到 Temporal frontend，沒有 `temporal-ca` 簽的客戶端憑證仍然連不上；就算有人讀到 Temporal 資料庫，workflow 的輸入和輸出也只是密文。驗證方式見 [security.md](security.md)（`scripts/verify-security.sh`）。

**English**

Each layer assumes the one before it can fail. A Pod that gets past the NetworkPolicy to the Temporal frontend still cannot connect without a client certificate signed by `temporal-ca`. Someone who reads the Temporal database still sees only ciphertext for workflow inputs and results. See [security.md](security.md) for how this is verified (`scripts/verify-security.sh`).

---

## 3. Temporal 信任鏈 · Temporal trust chain

### 3.1 憑證 · Certificates

```mermaid
flowchart LR
  SS["ClusterIssuer selfsigned"] --> CA["Certificate temporal-ca<br/>ns cert-manager, 10 years"]
  CA --> CI["ClusterIssuer temporal-ca"]
  CI --> C1["temporal-internode-tls<br/>history, matching, worker"]
  CI --> C2["temporal-frontend-tls<br/>frontend server cert"]
  CI --> C3["temporal-web-client-tls<br/>Web UI as client"]
  CI --> C4["rag-worker-temporal-client-tls<br/>ns apps, CN rag-worker"]
  CI --> C5["temporal-local-cli-tls<br/>exported to laptop"]
  C5 --> LAP["~/.config/aiops-ca/temporal<br/>scripts/temporal-client-cert.sh"]
```

### 3.2 一次 workflow 的資料流 · Data path of one workflow

```mermaid
sequenceDiagram
  autonumber
  participant CLI as rag CLI (laptop)
  participant GW as Gateway (passthrough)
  participant F as Temporal frontend
  participant DB as Postgres
  participant W as rag-worker
  participant L as LiteLLM / Ollama
  participant UI as Browser + Temporal UI
  participant C as codec server

  CLI->>CLI: encrypt input (AES-256-GCM)
  CLI->>GW: gRPC + client cert
  GW->>F: TLS passthrough, mTLS verified
  F->>DB: store history (ciphertext only)
  W->>F: long poll task queue rag (mTLS)
  F-->>W: task with encrypted payload
  W->>W: decrypt in memory
  W->>L: plaintext prompt (inside cluster)
  L-->>W: answer
  W->>F: encrypted result
  UI->>C: POST /decode (CORS, trusted origin)
  C-->>UI: plaintext, shown in browser only
```

**中文**

- **Temporal 只看到密文：** 加解密在客戶端（CLI、worker）做，Temporal Server 和資料庫從頭到尾沒有金鑰。
- **模型看到明文：** worker 解密後才組 prompt，所以 LiteLLM 和 Ollama 是明文路徑。Phoenix trace 經 OTel Collector 遮罩 PII（email、身分證、電話、卡號），見 security.md。
- **UI 解密在瀏覽器端：** Temporal UI 把 payload 送到 codec server 解密，只有信任 `temporal-ca` 的瀏覽器能連。
- **金鑰輪替：** 金鑰清單第一把用來加密，其餘只用來解密；key id 綁在 AAD，竄改會解密失敗。
- **保留期 30 天：** `default` namespace 的 workflow 歷史保留 30 天後自動刪除，所以輪替後舊金鑰至少要再留 30 天。

**English**

- **Temporal sees only ciphertext:** the clients (CLI and worker) encrypt and decrypt. The Temporal Server and its database never hold the key.
- **The model sees plaintext:** the worker decrypts before building the prompt, so LiteLLM and Ollama are a plaintext path. Phoenix traces have PII (email, ID, phone, card numbers) masked by the OTel Collector; see security.md.
- **The UI decrypts in the browser:** the Temporal UI sends payloads to the codec server. Only a browser that trusts `temporal-ca` can reach it.
- **Key rotation:** the first key in the list encrypts and the rest only decrypt. The key id is bound as AAD, so tampering makes decryption fail.
- **30-day retention:** workflow histories in the `default` namespace are deleted 30 days after they close, so keep an old key for at least 30 days after rotating.

---

## 4. 可觀測性 · Observability

```mermaid
flowchart LR
  subgraph SRC["來源 · Sources"]
    API["rag-api<br/>OTel SDK, W3C traceparent"]
    RAG["rag-worker<br/>OTel SDK + Temporal metrics :9090"]
    LLM["LiteLLM"]
    TS["Temporal Server :9090"]
    K8S["kubelet, kube-state-metrics,<br/>node-exporter, Cilium, Hubble"]
    PODS["Pod logs + audit log"]
    FAL["Falco events"]
  end
  OTEL["OTel Collector<br/>PII masking, gen_ai.* labels only"]
  ALLOY["Alloy"]
  PROM[("Prometheus")]
  LOKI[("Loki")]
  PHX[("Phoenix<br/>OpenInference spans,<br/>datasets, experiments")]
  TEMPO[("Tempo<br/>distributed traces, TraceQL")]
  GRAF["Grafana<br/>RAG, Temporal, LiteLLM dashboards"]
  AM["Alertmanager"]

  API -->|OTLP traces| OTEL
  RAG -->|OTLP traces + metrics| OTEL
  LLM -->|OTLP| OTEL
  OTEL -->|metrics| PROM
  OTEL -->|all traces| PHX
  OTEL -->|tail-sampled traces| TEMPO
  TS -->|ServiceMonitor scrape| PROM
  RAG -->|scrape| PROM
  K8S --> PROM
  PODS --> ALLOY --> LOKI
  FAL --> ALLOY
  PROM --> GRAF
  LOKI --> GRAF
  TEMPO --> GRAF
  PROM --> AM
  AM -->|webhook| TRI["triage-agent workflow"]
  TRI -->|approval card| SLK["Slack (triage-slack bot,<br/>Socket Mode)"]
  SLK -->|approve signal| TRI
  OC["OpenCode (MCP client)"] -->|"ops-mcp: read / request"| TRI
```

**中文**

- **指標：** 用 Prometheus 收，GenAI 指標只留 `gen_ai.*` 標籤，避免高基數。
- **分散式 trace：** 一個請求從 rag-api 經 Temporal（`TracingInterceptor` 把 context 放進 workflow header）到 rag-worker 的每個 activity，再到 LiteLLM（httpx 自動帶 `traceparent`），全部是同一個 trace，存在 Tempo，在 Grafana 用 TraceQL 查。
- **Tail sampling：** Collector 等一個 trace 結束（最多 60 秒）再整條決定要不要留：有錯誤的、超過 30 秒的一律保留，其他留 20%，只套用在送 Tempo 的那條 pipeline；Phoenix 仍然收全部。2026-12-16 用 36 個合成 trace 驗證：錯誤 3/3、慢 3/3、正常 6/30 進 Tempo。
- **從 span 算出 RED 指標：** Collector 的 `spanmetrics` 和 `servicegraph` connector 在取樣**之前**算出每個服務的請求數、錯誤和延遲直方圖，以及服務之間的呼叫關係，所以指標涵蓋每個請求。延遲的資料點帶 exemplar（trace id），在 Grafana 點一下就跳到那條 trace。
- **SLO：** rag-api 可用性 99 %、95 % 在 40 秒內回答；multi-window multi-burn-rate 告警（14.4 倍 page、6 倍 ticket），用 promtool 單元測試（`scripts/test-slo.sh`），見 [runbooks/rag-api-slo.md](runbooks/rag-api-slo.md)。
- **AI Ops Overview 儀表板：** SLO、燃燒率、觸發中的告警、請求與延遲、每段 p95、服務關係圖、LLM token 和影子成本、Temporal 健康狀態在同一頁。
- **Trace 和 log 互相跳轉：** Python log 每行帶 `trace_id=`；Grafana 從 Loki 的 log 行可以點到 Tempo 的 trace，從 span 也可以查回那段時間的 log。
- **LLM trace：** 同一批 span 也送到 Phoenix，看 prompt、回應和 token；評估實驗也在 Phoenix 跑。
- **日誌：** Pod 日誌、audit log、Falco 事件由 Alloy 送到 Loki。
- **告警分流：** Alertmanager 的 webhook 啟動告警分流 workflow（[triage-agent.md](triage-agent.md)）；等核准時 Slack 出現卡片，按鈕送同一個 `approve` signal（[chatops.md](chatops.md)）。

**English**

- **Metrics:** Prometheus collects them. GenAI metrics keep only `gen_ai.*` labels to avoid high cardinality.
- **Distributed traces:** one request is one trace from rag-api through Temporal (`TracingInterceptor` carries the context in workflow headers) to every rag-worker activity and on to LiteLLM (httpx adds `traceparent`). Tempo stores it; Grafana queries it with TraceQL.
- **Tail sampling:** the Collector waits for a trace to finish (up to 60 s), then keeps or drops it whole: every trace with an error or slower than 30 s, and 20 % of the rest. This applies only to the Tempo pipeline; Phoenix still gets everything. Verified on 2026-12-16 with 36 synthetic traces: errors 3/3, slow 3/3, normal 6/30 reached Tempo.
- **RED metrics from spans:** the Collector's `spanmetrics` and `servicegraph` connectors compute per-service request counts, errors, latency histograms and the call graph **before** sampling, so the metrics cover every request. Latency points carry exemplars (trace ids); one click in Grafana opens the trace.
- **SLOs:** rag-api 99 % availability and 95 % of answers within 40 s, with multi-window multi-burn-rate alerts (14.4x pages, 6x tickets) unit-tested with promtool (`scripts/test-slo.sh`); see [runbooks/rag-api-slo.md](runbooks/rag-api-slo.md).
- **AI Ops Overview dashboard:** SLOs, burn rates, firing alerts, requests and latency, p95 per hop, the service graph, LLM tokens and shadow cost, and Temporal health on one page.
- **Traces and logs link both ways:** every Python log line carries `trace_id=`; Grafana jumps from a Loki line to its trace in Tempo and from a span back to the logs around it.
- **LLM traces:** the same spans also go to Phoenix for prompts, responses and tokens; the evaluation experiments run there too.
- **Logs:** Alloy ships Pod logs, the audit log and Falco events to Loki.
- **Alert triage:** an Alertmanager webhook starts the alert-triage workflow ([triage-agent.md](triage-agent.md)); while it waits for approval a card appears in Slack, whose buttons send the same `approve` signal ([chatops.md](chatops.md)).

---

## 5. GitOps 交付 · GitOps delivery

```mermaid
flowchart LR
  DEV["git push main"] --> GH[("GitHub")]
  BOOT["scripts/bootstrap.sh<br/>kind, audit log, Cilium,<br/>namespaces PSA, Argo CD"] --> ROOT
  GH --> ROOT["Argo CD root app<br/>deploy/root"]
  ROOT --> W10["wave -10..-1<br/>AppProjects, Gateway API CRDs,<br/>Cilium, security baseline"]
  W10 --> W0["wave 0<br/>VAP, Kyverno, Sealed Secrets,<br/>cert-manager, metrics-server"]
  W0 --> W1["wave 1<br/>CNPG operator, Falco, Gateway,<br/>kube-prometheus-stack, temporal-pki"]
  W1 --> W2["wave 2<br/>Postgres, Loki, OTel, Phoenix"]
  W2 --> W3["wave 3<br/>Temporal, Alloy, dashboards"]
  W3 --> W4["wave 4<br/>LiteLLM, rag-worker, rag-api,<br/>codec server, triage-agent RBAC"]
  W4 --> W5["wave 5<br/>Open WebUI"]
  IMG["scripts/build-workers.sh<br/>tests, docker build, kind load"] -.-> W4
  SEAL["scripts/seal-secrets.sh<br/>kubeseal"] -.->|SealedSecret YAML| GH
```

**中文**

- **單一事實來源：** 叢集狀態全部來自 Git，Argo CD 用 app-of-apps 和 sync wave 控制順序：CRD 和安全基線先上，工作負載最後。
- **Secret：** 用 `kubeseal` 加密後才 commit。
- **映像檔：** 本機建置後用 `kind load` 載入，不推到外部 registry。

**English**

- **Single source of truth:** all cluster state comes from Git. Argo CD uses app-of-apps and sync waves for ordering: CRDs and the security baseline first, workloads last.
- **Secrets:** they are committed only after `kubeseal` encrypts them.
- **Images:** they are built locally and loaded with `kind load`, not pushed to an external registry.

---

相關文件 · Related: [overview.md](overview.md) · [open-webui.md](open-webui.md) · [security.md](security.md) · [rag.md](rag.md) · [access.md](access.md) · [capacity.md](capacity.md)
