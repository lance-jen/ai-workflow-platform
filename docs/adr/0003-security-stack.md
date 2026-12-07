# ADR 0003: Security stack

## Status
Accepted, 2026-12-07

## Context
An AI agent that can read cluster state and restart workloads is a high-value target: prompt injection through logs could turn it into an attacker's tool. The platform also has to fit in about 12 GB of Docker Desktop memory.

## Decision
- **Cilium** instead of kindnet: identity-aware and FQDN network policy, WireGuard encryption, Hubble flow visibility.
- **Built-in ValidatingAdmissionPolicy** for simple rules (no webhook to run or fail); **Kyverno** only for image signature verification, which CEL cannot do.
- **Pod Security Admission** for Pod hardening instead of duplicating those rules in a policy engine.
- **Falco** for runtime detection (part of the CKS syllabus; integrates with the triage workflow through Falcosidekick).
- **Sealed Secrets** over External Secrets Operator: there is no external secret store on a laptop.

## Consequences
- Cilium's eBPF host routing broke internet DNS from Pods in an earlier lab on Docker Desktop, so `bpf.hostLegacyRouting` is on. Verified 2026-12-07: Pods resolve and reach github.com and host.docker.internal (`scripts/check-cluster-dns.sh`).
- Verified 2026-12-07: a 4 MB host-to-remote-Pod transfer over WireGuard completes with MTU pinned to 1500.
- Verified 2026-12-07: Falco runs with the modern eBPF probe on the Docker Desktop VM kernel, and the custom rule fires on a shell in an `apps` Pod.
- The whole platform layer (Cilium, Argo CD, Kyverno, Falco, Sealed Secrets) uses about 3.7 GB of the 11.7 GB Docker Desktop memory before any workload.
- Accepted risk: Hubble Relay serves without TLS. It is a ClusterIP service reached only by port-forward on a single-user laptop.
- Built-in ValidatingAdmissionPolicy type checking does not see `ResourceRequirements.limits/requests` on Kubernetes 1.37, so that rule uses `dyn()`; `scripts/verify-security.sh` proves it still denies at runtime.
