# AI Workflow Platform

> 中英對照的專案介紹、使用說明與架構圖 · Bilingual overview, user guide and architecture diagrams: [docs/overview.md](docs/overview.md)

A local, GitOps-managed platform for durable AI workflows, built entirely on a laptop:

- **Temporal** for durable execution: retries, timeouts, human-in-the-loop approval, full history
- **Kubernetes (kind) + Argo CD** for GitOps delivery
- **Ollama** (on a second Mac, reached over an SSH tunnel) behind a **LiteLLM** gateway, so swapping in Amazon Bedrock is a config change
- **OpenTelemetry GenAI metrics** with Prometheus, Grafana, Loki and Phoenix for AI observability, sized to a 24 GB laptop ([docs/capacity.md](docs/capacity.md))
- **Defense in depth**: audit logging, Cilium network policy and WireGuard, Pod Security Admission, ValidatingAdmissionPolicy, Falco, Sealed Secrets, least-privilege agent RBAC, OWASP LLM Top 10 mitigations. See [docs/security.md](docs/security.md)

> Status: platform, observability, LiteLLM and the study-notes RAG assistant (with an evaluation set) run and are verified; the alert-triage agent is next. See [docs/roadmap.md](docs/roadmap.md).

## Architecture

```
bootstrap.sh  kind (no kindnet, no kube-proxy) -> audit log on -> Cilium -> namespaces (PSA) -> Argo CD

GitHub repo (source of truth)
  └─ Argo CD app-of-apps (sync waves; AppProjects "platform" and "apps")
       wave -2 Cilium (adopted from bootstrap)
       wave -1 namespaces, NetworkPolicies
       wave 0  ValidatingAdmissionPolicies, Kyverno, Sealed Secrets, CloudNativePG
       wave 1  Falco
       wave 1  Temporal Server (Postgres persistence)
       wave 2  metrics-server, kube-prometheus-stack, Loki, OTel Collector, Phoenix (traces)
       wave 3  LiteLLM proxy
       wave 4  Temporal workers (RAG ingestion, alert-triage agent), API

kind cluster "aiops" --(ExternalName Service "ollama")--> Ollama on macOS host
```

## Workloads

1. **Study-notes RAG assistant** (running, [docs/rag.md](docs/rag.md)): Temporal workflows ingest Markdown notes into pgvector and answer with citations; questions the notes do not cover are refused without calling the LLM. Next: nightly Temporal Schedule and an evaluation set in CI.
2. **Kubernetes alert-triage agent** (planned): Alertmanager webhook starts a Temporal workflow, the agent investigates with read-only tools, and any remediation waits for human approval.

## Prerequisites

| Tool | Purpose |
|---|---|
| Docker Desktop (>= 10 GB memory) | kind nodes |
| kind, kubectl, helm | cluster and charts |
| argocd, kubeseal | GitOps and secrets |
| temporal | local dev server and CLI |
| ollama | local LLM and embeddings |
| uv, Python 3.12 | workers |

Check everything with:

```bash
./scripts/check-prereqs.sh
```

## Bootstrap

```bash
./scripts/set-repo-url.sh https://github.com/<you>/ai-workflow-platform.git
```

```bash
./scripts/bootstrap.sh
```

Creates the `aiops` kind cluster, turns on API server auditing, installs Cilium and Argo CD. Once the repo URL is set and pushed, it also registers the root app-of-apps. Then confirm Pods can reach GitHub and the Ollama host:

```bash
./scripts/check-cluster-dns.sh
```

Prove the security baseline behaves as designed:

```bash
./scripts/verify-security.sh
```

## Access

Every UI and API is served at `https://<service>.aiops.localhost` through the Cilium Gateway,
bound to 127.0.0.1 only: Argo CD, Grafana, Phoenix, LiteLLM, Temporal (UI and gRPC),
Prometheus, Alertmanager, Hubble. URLs, logins and the security model: [docs/access.md](docs/access.md).

## Repository layout

```
cluster/     kind cluster config
deploy/      GitOps manifests watched by Argo CD
  root/      app-of-apps
  platform/  shared services (Temporal, observability, LiteLLM, ...)
  apps/      our workloads
workers/     Temporal workers (Python, uv)
docs/        roadmap and architecture decision records (ADRs)
scripts/     prerequisite check and bootstrap
```
