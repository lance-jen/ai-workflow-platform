# Security design

Defense in depth across four layers. Status: **done** = manifest in this repo and verified on the `aiops` cluster, **planned** = roadmap item.

Run `./scripts/verify-security.sh` to re-check the baseline. It tries what should be denied (`:latest` images, missing limits, auto-mounted tokens, privileged Pods, internet egress, direct model access, Secret reads, exec) and what should be allowed, then checks the audit log. Last run: 24 passed, 0 failed (2026-12-07).

## 1. Cluster and network (CKS / CKNE)

| Control | Where | Status |
|---|---|---|
| API server audit log (secrets at Metadata, exec/RBAC/agent ServiceAccounts at RequestResponse) | `cluster/audit-policy.yaml`, `scripts/enable-audit.sh` | done |
| Cilium CNI, kube-proxy replacement, WireGuard node-to-node encryption, Hubble flow logs | `deploy/platform/cilium/values.yaml` | done |
| Pod Security Admission per namespace (`restricted` for our workloads) | `security-baseline/namespaces.yaml` | done |
| Default-deny NetworkPolicy, explicit allow lists, FQDN egress to the Ollama host only from LiteLLM | `security-baseline/netpol-*.yaml` | done |
| MutatingAdmissionPolicy: Pods that do not ask for a ServiceAccount token get none (validated afterwards) | `admission-policies/policies.yaml` | done |
| Single HTTPS entry point (Cilium Gateway API), loopback-bound, local CA, route allow-list by namespace | `gateway/`, `docs/access.md` | done |
| One Postgres role per application; LiteLLM cannot read Temporal tables | `database/temporal-pg.yaml` | done |
| ValidatingAdmissionPolicy: pinned images, resource limits, no hostNetwork, no auto-mounted tokens | `admission-policies/policies.yaml` | done |
| Least-privilege RBAC: read-only triage reader vs. narrowly scoped remediator | `deploy/apps/triage-agent/rbac.yaml` | done |
| Falco runtime detection with a custom rule for shells in AI workloads | `deploy/platform/falco/values.yaml` | done |
| Ship audit log and Falco events to Loki, alert in Grafana | observability stack | planned (week 1) |

## 2. GitOps and supply chain

| Control | Where | Status |
|---|---|---|
| Argo CD: no web exec, anonymous off, default read-only RBAC, UI only through the loopback-bound Gateway (docs/access.md) | `deploy/platform/argocd/values.yaml` | done |
| AppProjects: `apps` cannot create cluster-scoped objects or touch NetworkPolicy / quotas | `deploy/root/projects.yaml` | done |
| Helm charts pinned to exact versions | `deploy/root/apps/*.yaml` | done |
| Secrets only as SealedSecrets in git | Sealed Secrets controller | done (controller), planned (usage) |
| CI: Trivy scan (fail on HIGH/CRITICAL), Syft SBOM, cosign keyless signing via GitHub OIDC, actions pinned by SHA, gitleaks | `.github/workflows/` | planned (week 2) |
| Kyverno verifies cosign signatures and SBOM attestations of our images at admission | Kyverno policy | planned (week 2) |

## 3. Temporal

| Control | Status |
|---|---|
| mTLS between workers and the Temporal frontend (cert-manager issued) | planned (week 1) |
| Payload encryption with a custom Data Converter codec, so prompts and model output are encrypted at rest in Postgres; codec server for the UI | planned (week 2) |
| Workflow history as the audit trail of every agent decision and human approval | planned (week 4) |

## 4. LLM application (OWASP Top 10 for LLM Applications 2025)

| Risk | Mitigation |
|---|---|
| LLM01 Prompt injection | Logs, alerts and documents are treated as untrusted data; tools are an allow list with typed arguments; any write action needs a human approval signal |
| LLM02 Sensitive information disclosure | PII redaction (Presidio) before text reaches traces; Temporal payload encryption; the reader role cannot read Secrets |
| LLM03 Supply chain | Ollama models pinned by digest; images signed and verified |
| LLM04 Data and model poisoning | RAG ingests only from this git repo, with content hashes recorded per document |
| LLM05 Improper output handling | Model output parsed into Pydantic schemas; never executed as shell |
| LLM06 Excessive agency | Separate reader / remediator ServiceAccounts; remediation only after approval; max agent steps |
| LLM07 System prompt leakage | No secrets or credentials in prompts |
| LLM08 Vector and embedding weaknesses | Metadata filtering per source; no cross-tenant collections |
| LLM09 Misinformation | Answers must cite sources; faithfulness scored in CI and sampled online |
| LLM10 Unbounded consumption | LiteLLM virtual keys scoped to models, with budgets (shadow prices) and rpm limits, verified: 429 past the rate, rejection past the budget; Temporal timeouts; container limits enforced at admission |

## Security metrics on the Grafana dashboard

Admission denials (`apiserver_validating_admission_policy_check_total`), Hubble policy drops, Falco events by rule, guardrail and PII-redaction hits, approvals granted vs. rejected, LiteLLM budget rejections.

Telemetry hygiene: the OTel Collector strips request data (trace/request ids, HTTP headers, key hashes) from GenAI metric labels and keeps only `gen_ai.*` and the key alias (`otel-collector/values.yaml`).
