# 路線圖 · Roadmap

開始日期：2026-12-12（CKS 考試之後），全職投入。
Start: 2026-12-12 (after the CKS exam). Full time.

| 週 · Week | 目標 · Goal | 完成條件 · Done when |
|---|---|---|
| 0（現在 · now） | 前置需求 · Prerequisites | `scripts/check-prereqs.sh` 通過；骨架已進 git。<br/>`scripts/check-prereqs.sh` passes; skeleton in git. |
| 1 | 平台 · Platform | kind `aiops` + Argo CD app-of-apps；安全基線、Falco、Kyverno、Sealed Secrets 已同步；`check-cluster-dns.sh` 通過；CloudNativePG、Temporal（mTLS）、kube-prometheus-stack、Loki（audit log + Falco 事件）、OTel Collector、Phoenix、LiteLLM（virtual key、預算）全部同步。<br/>kind `aiops` + Argo CD app-of-apps; security baseline, Falco, Kyverno, Sealed Secrets synced; `check-cluster-dns.sh` passes; CloudNativePG, Temporal (mTLS), kube-prometheus-stack, Loki (audit log + Falco events), OTel Collector, Phoenix, LiteLLM (virtual keys, budgets) all synced. |
| 2-3 | RAG 助理 · RAG assistant | Temporal Schedule 匯入筆記；附引用回答；PII 遮罩；Temporal payload 加密；OTel GenAI 指標；CI 含評估門檻、Trivy、SBOM、cosign；Kyverno 驗證簽章。<br/>Temporal Schedule ingests notes; answers with citations; PII redaction; Temporal payload encryption; OTel GenAI metrics; CI with eval gate, Trivy, SBOM, cosign; Kyverno verifies signatures. |
| 4-5 | 告警分流 agent · Alert-triage agent | Alertmanager → Temporal workflow → 唯讀工具 → 人工核准 → 修復；Worker Versioning 漸進部署示範。<br/>Alertmanager → Temporal workflow → read-only tools → human approval → remediation; Worker Versioning rollout demo. |
| 進度 2026-12-16 · Progress 2026-12-16 | ✅ 告警分流 M1–M3、SLO 燃燒率告警、Tempo tracing、AI Ops 儀表板、CI 供應鏈、demo 腳本與履歷重點。⏳ M4（GitOps PR 修復）、Worker Versioning、CI 評估門檻、示範影片。 | ✅ Triage M1–M3, SLO burn-rate alerts, Tempo tracing, AI Ops dashboard, CI supply chain, demo script and resume points. ⏳ M4 (GitOps-PR remediation), Worker Versioning, CI eval gate, demo video. |
| 6 | 成果展示 · Showcase | Grafana「AI Ops Overview」儀表板、告警閉環示範影片、README、ADR、履歷重點。<br/>Grafana "AI Ops Overview" dashboard, alert loop demo video, README, ADRs, resume bullets. |

## 要收集的 AI 指標 · AI metrics to collect

| 層級 · Layer | 指標 · Metrics |
|---|---|
| LLM 呼叫 · LLM calls | `gen_ai.client.token.usage`、延遲 p50/p95、首個 token 時間、錯誤率、各模型用量<br/>`gen_ai.client.token.usage`, latency p50/p95, time to first token, error rate, per-model usage |
| 成本 · Cost | 影子成本：以 Bedrock 價格計算 token 數<br/>Shadow cost: token counts priced at Bedrock rates |
| RAG | 檢索命中率、top-k 相似度、空檢索<br/>Retrieval hit rate, top-k similarity, empty retrievals |
| 回答品質 · Answer quality | 忠實度、回答相關性（CI 離線評估，線上抽樣用 LLM-as-judge）<br/>Faithfulness, answer relevance (offline in CI, sampled online with LLM-as-judge) |
| Agent | 每次執行步數、工具呼叫失敗、等待核准時間<br/>Steps per run, tool-call failures, approval wait time |
| Temporal | Workflow 成功/失敗、activity 重試、schedule-to-start 延遲<br/>Workflow success/failure, activity retries, schedule-to-start latency |
