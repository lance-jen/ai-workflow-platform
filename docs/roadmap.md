# Roadmap

Start: 2026-12-12 (after the CKS exam). Full time.

| Week | Goal | Done when |
|---|---|---|
| 0 (now) | Prerequisites | `scripts/check-prereqs.sh` passes; skeleton in git |
| 1 | Platform | kind `aiops` + Argo CD app-of-apps; security baseline, Falco, Kyverno, Sealed Secrets synced; `check-cluster-dns.sh` passes; CloudNativePG, Temporal (mTLS), kube-prometheus-stack, Tempo, Loki (audit log + Falco events), OTel Collector, Phoenix, LiteLLM (virtual keys, budgets) all synced |
| 2-3 | RAG assistant | Temporal Schedule ingests notes; LangGraph answers with citations; PII redaction; Temporal payload encryption; OTel GenAI metrics; CI with eval gate, Trivy, SBOM, cosign; Kyverno verifies signatures |
| 4-5 | Alert-triage agent | Alertmanager -> Temporal workflow -> read-only tools -> human approval -> remediation; Worker Versioning rollout demo |
| 6 | Showcase | Grafana "AI Ops Overview" dashboard, alert loop demo video, README, ADRs, resume bullets |

## AI metrics to collect

| Layer | Metrics |
|---|---|
| LLM calls | `gen_ai.client.token.usage`, latency p50/p95, time to first token, error rate, per-model usage |
| Cost | shadow cost: token counts priced at Bedrock rates |
| RAG | retrieval hit rate, top-k similarity, empty retrievals |
| Answer quality | faithfulness, answer relevance (offline in CI, sampled online with LLM-as-judge) |
| Agent | steps per run, tool-call failures, approval wait time |
| Temporal | workflow success/failure, activity retries, schedule-to-start latency |
