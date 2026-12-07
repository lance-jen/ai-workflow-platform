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
- Cilium's eBPF host routing broke internet DNS from Pods in an earlier lab on Docker Desktop, so `bpf.hostLegacyRouting` is on; `scripts/check-cluster-dns.sh` verifies it.
- Kyverno and Falco cost roughly 1 GB together; both run single replicas.
- Falco's modern eBPF driver depends on the Docker Desktop VM kernel; verify on first install.
