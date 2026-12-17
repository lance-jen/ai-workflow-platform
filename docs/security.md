# 安全設計 · Security design

縱深防禦分四層。狀態說明：**done** = manifest 在本 repo 且已在 `aiops` 叢集驗證；**planned** = 路線圖項目。
Defense in depth across four layers. Status: **done** = manifest in this repo and verified on the `aiops` cluster, **planned** = roadmap item.

執行 `./scripts/verify-security.sh` 可重新檢查基線。它會：
- **嘗試該被拒絕的操作：**
  - `:latest` image
  - 沒有資源上限的 Pod
  - 自動掛載 token
  - privileged Pod
  - 對外網路
  - 直接存取模型
  - 讀取 Secret
  - exec
  - 沒有 worker 標籤或沒有 client 憑證就連 Temporal
  - Open WebUI 連外網、直接連 Temporal 或 triage API；同 namespace 其他 Pod 連 RAG API 或 LiteLLM
  - 繞過 OTel Collector（PII 遮罩）直接寫入 Phoenix 或 Loki
- **嘗試該被允許的操作。**
- **最後檢查 audit log。**

最近一次執行：88 通過，0 失敗（2026-12-17，加入維運 MCP server 與 Ansible worker 之後）。

Run `./scripts/verify-security.sh` to re-check the baseline. It:
- **tries what should be denied:**
  - `:latest` images
  - missing limits
  - auto-mounted tokens
  - privileged Pods
  - internet egress
  - direct model access
  - Secret reads
  - exec
  - reaching Temporal without the worker label or a client certificate
  - Open WebUI reaching the internet, Temporal directly or the triage API; other Pods in its namespace reaching the RAG API or LiteLLM
  - writing to Phoenix or Loki around the OTel Collector (PII masking)
- **tries what should be allowed.**
- **checks the audit log.**

Last run: 88 passed, 0 failed (2026-12-17, after the ops MCP server and Ansible worker were added).

## 1. 叢集與網路 · Cluster and network (CKS / CKNE)

| 控制項 · Control | 位置 · Where | 狀態 · Status |
|---|---|---|
| API server audit log（secret 記 Metadata；exec、RBAC、agent ServiceAccount 記 RequestResponse）<br/>API server audit log (secrets at Metadata, exec/RBAC/agent ServiceAccounts at RequestResponse) | `cluster/audit-policy.yaml`, `scripts/enable-audit.sh` | done |
| Cilium CNI、取代 kube-proxy、WireGuard 節點間加密、Hubble 流量記錄<br/>Cilium CNI, kube-proxy replacement, WireGuard node-to-node encryption, Hubble flow logs | `deploy/platform/cilium/values.yaml` | done |
| 每個 namespace 的 Pod Security Admission（我們的工作負載用 `restricted`）<br/>Pod Security Admission per namespace (`restricted` for our workloads) | `security-baseline/namespaces.yaml` | done |
| 預設拒絕的 NetworkPolicy、明確允許清單；只有 LiteLLM 能以 FQDN 連到 Ollama 主機<br/>Default-deny NetworkPolicy, explicit allow lists, FQDN egress to the Ollama host only from LiteLLM | `security-baseline/netpol-*.yaml` | done |
| MutatingAdmissionPolicy：沒有要求 ServiceAccount token 的 Pod 就不給（之後再驗證）<br/>MutatingAdmissionPolicy: Pods that do not ask for a ServiceAccount token get none (validated afterwards) | `admission-policies/policies.yaml` | done |
| 單一 HTTPS 入口（Cilium Gateway API），只綁 loopback，本機 CA，依 namespace 允許 route<br/>Single HTTPS entry point (Cilium Gateway API), loopback-bound, local CA, route allow-list by namespace | `gateway/`, `docs/access.md` | done |
| 每個應用一個 Postgres role；LiteLLM 讀不到 Temporal 的資料表<br/>One Postgres role per application; LiteLLM cannot read Temporal tables | `database/temporal-pg.yaml` | done |
| ValidatingAdmissionPolicy：固定 image 版本、資源上限、禁止 hostNetwork、禁止自動掛載 token<br/>ValidatingAdmissionPolicy: pinned images, resource limits, no hostNetwork, no auto-mounted tokens | `admission-policies/policies.yaml` | done |
| 最小權限 RBAC：唯讀的 triage reader 與範圍很窄的 remediator<br/>Least-privilege RBAC: read-only triage reader vs. narrowly scoped remediator | `deploy/apps/triage-agent/rbac.yaml` | done |
| Falco 執行期偵測，自訂規則偵測 AI 工作負載裡開 shell<br/>Falco runtime detection with a custom rule for shells in AI workloads | `deploy/platform/falco/values.yaml` | done |
| Audit log 和 Falco 事件送進 Loki，在 Grafana 告警<br/>Ship audit log and Falco events to Loki, alert in Grafana | observability stack | planned (week 1) |

## 2. GitOps 與供應鏈 · GitOps and supply chain

| 控制項 · Control | 位置 · Where | 狀態 · Status |
|---|---|---|
| Argo CD：關閉 web exec、關閉匿名存取、預設唯讀 RBAC、UI 只能經 loopback Gateway 存取（docs/access.md）<br/>Argo CD: no web exec, anonymous off, default read-only RBAC, UI only through the loopback-bound Gateway (docs/access.md) | `deploy/platform/argocd/values.yaml` | done |
| AppProject：`apps` 不能建立 cluster 範圍物件，也不能改 NetworkPolicy 或 quota<br/>AppProjects: `apps` cannot create cluster-scoped objects or touch NetworkPolicy / quotas | `deploy/root/projects.yaml` | done |
| Helm chart 固定精確版本<br/>Helm charts pinned to exact versions | `deploy/root/apps/*.yaml` | done |
| Secret 只以 SealedSecret 形式進 git<br/>Secrets only as SealedSecrets in git | Sealed Secrets controller | done |
| CI：Trivy 掃描（HIGH/CRITICAL 即失敗）、Syft SBOM、透過 GitHub OIDC 的 cosign keyless 簽章、actions 以 SHA 固定、gitleaks<br/>CI: Trivy scan (fail on HIGH/CRITICAL), Syft SBOM, cosign keyless signing via GitHub OIDC, actions pinned by SHA, gitleaks | `.github/workflows/` | planned (week 2) |
| Kyverno 在 admission 時驗證我們 image 的 cosign 簽章和 SBOM attestation<br/>Kyverno verifies cosign signatures and SBOM attestations of our images at admission | Kyverno policy | planned (week 2) |

## 3. Temporal

| 控制項 · Control | 狀態 · Status |
|---|---|
| 網路層：`temporal` namespace 預設拒絕 ingress；只有 `apps` 中帶 `aiops/role: temporal-worker` 標籤的 Pod 能連 frontend 7233，其他 namespace 一律擋下（`security-baseline/netpol-temporal.yaml`）<br/>Network: default-deny ingress in `temporal`; only Pods labelled `aiops/role: temporal-worker` in `apps` reach the frontend on 7233, every other namespace is blocked (`security-baseline/netpol-temporal.yaml`) | done |
| mTLS：cert-manager 簽發私有 CA 和憑證（internode、frontend、Web UI、rag-worker、本機 CLI），frontend `requireClientAuth`；沒有憑證的 client 在 TLS 握手就被拒。CLI 經 Gateway TLS passthrough（`temporal-api.localhost`）直接出示自己的憑證（`temporal-pki/`、`temporal/values.yaml`）<br/>mTLS: cert-manager issues a private CA and certificates (internode, frontend, Web UI, rag-worker, local CLI); the frontend sets `requireClientAuth`, so a client without a certificate is refused during the TLS handshake. The CLI presents its own certificate through Gateway TLS passthrough (`temporal-api.localhost`) (`temporal-pki/`, `temporal/values.yaml`) | done |
| Payload 加密：AES-256-GCM codec（`workers/rag/codec.py`），key id 綁成 associated data，支援多把金鑰輪替；金鑰是 SealedSecret。Temporal 歷史和 Postgres 裡只有密文；Web UI 透過 codec server（`temporal-codec.aiops.localhost`，路由放在 `temporal` namespace，用 ReferenceGrant 指向 `apps` 的 Service）解密。模型、LiteLLM 和 Phoenix trace 那段仍是明文，見 LLM02<br/>Payload encryption: AES-256-GCM codec (`workers/rag/codec.py`), key id bound as associated data, multi-key rotation; the key is a SealedSecret. Temporal history and Postgres hold only ciphertext; the Web UI decrypts through the codec server (`temporal-codec.aiops.localhost`, route in the `temporal` namespace with a ReferenceGrant to the Service in `apps`). The model, LiteLLM and Phoenix traces still see plaintext, see LLM02 | done |
| 外部呼叫端：Open WebUI 只能經 RAG API（`workers/rag/api.py`）啟動 `AskWorkflow`。RAG API 有自己的 client 憑證（CN `rag-api`，標籤 `aiops/role: temporal-client`，只能連 frontend），只收 Open WebUI 的連線，且要 Bearer token。見 [open-webui.md](open-webui.md)<br/>External callers: Open WebUI starts `AskWorkflow` only through the RAG API (`workers/rag/api.py`). The RAG API has its own client certificate (CN `rag-api`, label `aiops/role: temporal-client`, frontend only), accepts connections only from Open WebUI, and requires a bearer token. See [open-webui.md](open-webui.md) | done |
| Workflow 歷史作為每個 agent 決策和人工核准的稽核紀錄<br/>Workflow history as the audit trail of every agent decision and human approval | planned (week 4) |

## 4. LLM 應用 · LLM application (OWASP Top 10 for LLM Applications 2025)

| 風險 · Risk | 緩解措施 · Mitigation |
|---|---|
| LLM01 Prompt injection | Log、告警和文件一律視為不可信的資料；工具是型別化參數的允許清單；任何寫入動作都要人工核准訊號<br/>Logs, alerts and documents are treated as untrusted data; tools are an allow list with typed arguments; any write action needs a human approval signal |
| LLM02 Sensitive information disclosure | OTel Collector 遮罩 trace 和 log 裡的 PII（見下節）；Temporal payload 加密；reader role 讀不到 Secret<br/>The OTel Collector masks PII in traces and logs (next section); Temporal payload encryption; the reader role cannot read Secrets |
| LLM03 Supply chain | Ollama 模型以 digest 固定；image 簽章並驗證<br/>Ollama models pinned by digest; images signed and verified |
| LLM04 Data and model poisoning | RAG 只從 git repo 匯入，每份文件記錄內容雜湊；匯入前掃描機密<br/>RAG ingests only from a git repo, with content hashes recorded per document; secret scan before ingest |
| LLM05 Improper output handling | 模型輸出解析成 schema，絕不當 shell 執行<br/>Model output parsed into schemas; never executed as shell |
| LLM06 Excessive agency | reader / remediator 分開的 ServiceAccount；核准後才修復；限制 agent 最多步數<br/>Separate reader / remediator ServiceAccounts; remediation only after approval; max agent steps |
| LLM07 System prompt leakage | Prompt 裡不放 secret 或憑證<br/>No secrets or credentials in prompts |
| LLM08 Vector and embedding weaknesses | 依來源做 metadata 過濾；沒有跨租戶的 collection<br/>Metadata filtering per source; no cross-tenant collections |
| LLM09 Misinformation | 回答必須引用來源；分數低於門檻直接拒答；以評估集量測（docs/rag.md）<br/>Answers must cite sources; below the threshold the assistant refuses; measured with the eval set (docs/rag.md) |
| LLM10 Unbounded consumption | LiteLLM virtual key 限定模型、預算（影子價格）和 rpm，已驗證：超過速率回 429、超過預算被拒；Temporal 逾時；admission 強制容器上限<br/>LiteLLM virtual keys scoped to models, with budgets (shadow prices) and rpm limits, verified: 429 past the rate, rejection past the budget; Temporal timeouts; container limits enforced at admission |

### PII 遮罩 · PII masking (2026-12-15)

| 中文 | English |
|---|---|
| **位置：** OTel Collector 的 `transform/pii-redact` processor（`deploy/platform/otel-collector/values.yaml`），套用在 traces 和 logs pipeline。rag-worker 和 LiteLLM 都不用改程式。 | **Where:** the OTel Collector's `transform/pii-redact` processor (`deploy/platform/otel-collector/values.yaml`) on the traces and logs pipelines. Neither rag-worker nor LiteLLM changes. |
| **遮罩項目：** email → `<EMAIL>`、身分證 → `<TW_ID>`、手機和市話 → `<PHONE>`、16 位數卡號 → `<CARD>`。 | **Masked:** email → `<EMAIL>`, Taiwan national ID → `<TW_ID>`, mobile and landline numbers → `<PHONE>`, 16-digit card numbers → `<CARD>`. |
| **沒有繞道：** Phoenix 只接受 Collector 和 Gateway 的連線，Loki 只接受 Collector、Alloy 和 Grafana，Tempo 只接受 Collector 寫入、Grafana 和 Prometheus 查詢（`netpol-observability.yaml`）。加上這條之前，observability namespace 沒有任何 NetworkPolicy，同 namespace 的 pod 可以直接寫入 Phoenix，是 `verify-security.sh` 抓到的。 | **No way around it:** Phoenix accepts only the Collector and the Gateway, Loki only the Collector, Alloy and Grafana, and Tempo only writes from the Collector and queries from Grafana and Prometheus (`netpol-observability.yaml`). Before this the observability namespace had no NetworkPolicy and any pod in it could write to Phoenix directly; `verify-security.sh` caught it. |
| **驗證：** 送出含假 email、手機、身分證、卡號的問題，Phoenix 裡 `retrieve`、`rewrite_query`、`generate` 三個 span 只看得到遮罩符號，原值 0 筆。 | **Verified:** a question with a fake email, phone, ID and card number shows only the placeholders in the `retrieve`, `rewrite_query` and `generate` spans in Phoenix; no raw value. |
| **限制：** 只用 regex，抓得到格式固定的識別碼，抓不到自由文字裡的人名、地址（需要 NER，例如 Presidio，中文效果有限）。模型和 LiteLLM 仍看到原文；Phoenix 實驗結果是評估腳本經 REST 直接上傳，不經過 Collector（內容是固定的評估題，沒有個資）；log 規則已設定，但只實測了 trace。 | **Limits:** regex only, so fixed-format identifiers are caught but names and addresses in free text are not (that needs NER such as Presidio, which is weak on Chinese). The model and LiteLLM still see the original text; Phoenix experiment results are uploaded by the eval runner over REST, not through the Collector (they hold the fixed eval questions, no personal data); the log rules are configured but only traces were tested end to end. |

## Grafana 上的安全指標 · Security metrics on the Grafana dashboard

Admission 拒絕次數（`apiserver_validating_admission_policy_check_total`）、Hubble 政策丟棄、各規則的 Falco 事件、guardrail 與 PII 遮罩命中、核准與拒絕次數、LiteLLM 預算拒絕。

Admission denials (`apiserver_validating_admission_policy_check_total`), Hubble policy drops, Falco events by rule, guardrail and PII-redaction hits, approvals granted vs. rejected, LiteLLM budget rejections.

**遙測衛生：** OTel Collector 會從 GenAI 指標標籤移除請求資料（trace/request id、HTTP header、key hash），只保留 `gen_ai.*` 和 key alias（`otel-collector/values.yaml`）。

**Telemetry hygiene:** the OTel Collector strips request data (trace/request ids, HTTP headers, key hashes) from GenAI metric labels and keeps only `gen_ai.*` and the key alias (`otel-collector/values.yaml`).
