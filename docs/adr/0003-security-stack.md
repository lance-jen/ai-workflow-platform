# ADR 0003：安全技術選型 · Security stack

## 狀態 · Status
已採用，2026-12-07
Accepted, 2026-12-07

## 背景 · Context
一個能讀取叢集狀態、還能重啟工作負載的 AI agent，是很有價值的攻擊目標：攻擊者可以透過 log 做 prompt injection，把它變成自己的工具。同時，整個平台必須塞進大約 12 GB 的 Docker Desktop 記憶體。

An AI agent that can read cluster state and restart workloads is a high-value target: prompt injection through logs could turn it into an attacker's tool. The platform also has to fit in about 12 GB of Docker Desktop memory.

## 決策 · Decision

| 選擇 · Choice | 中文 | English |
|---|---|---|
| **Cilium**（取代 kindnet · instead of kindnet） | 依身分和 FQDN 的網路政策、WireGuard 加密、Hubble 流量可視化。 | Identity-aware and FQDN network policy, WireGuard encryption, Hubble flow visibility. |
| **內建 ValidatingAdmissionPolicy** · **Built-in ValidatingAdmissionPolicy** | 處理簡單規則，不需要另外跑 webhook，也就不會有 webhook 掛掉的問題。 | Simple rules, with no webhook to run or fail. |
| **Kyverno** | 只用來驗證 image 簽章，這是 CEL 做不到的。 | Only for image signature verification, which CEL cannot do. |
| **Pod Security Admission** | 用來強化 Pod，不在 policy engine 裡重寫同樣的規則。 | Pod hardening, instead of duplicating those rules in a policy engine. |
| **Falco** | 執行期偵測：屬於 CKS 範圍，也能透過 Falcosidekick 接到 triage workflow。 | Runtime detection: part of the CKS syllabus, and it integrates with the triage workflow through Falcosidekick. |
| **Sealed Secrets**（而非 External Secrets Operator · over ESO） | 筆電上沒有外部的 secret store。 | There is no external secret store on a laptop. |

## 影響 · Consequences

| 中文 | English |
|---|---|
| 之前在 Docker Desktop 上做實驗時，Cilium 的 eBPF host routing 讓 Pod 解析不到外部 DNS，所以開啟 `bpf.hostLegacyRouting`。2026-12-07 已驗證：Pod 能解析並連到 github.com 和 host.docker.internal（`scripts/check-cluster-dns.sh`）。 | Cilium's eBPF host routing broke internet DNS from Pods in an earlier lab on Docker Desktop, so `bpf.hostLegacyRouting` is on. Verified 2026-12-07: Pods resolve and reach github.com and host.docker.internal (`scripts/check-cluster-dns.sh`). |
| 2026-12-07 已驗證：MTU 固定為 1500 時，主機到遠端 Pod 經 WireGuard 傳 4 MB 可以完成。 | Verified 2026-12-07: a 4 MB host-to-remote-Pod transfer over WireGuard completes with MTU pinned to 1500. |
| 2026-12-07 已驗證：Falco 在 Docker Desktop VM 核心上用 modern eBPF probe 運作；在 `apps` Pod 裡開 shell，自訂規則會觸發。 | Verified 2026-12-07: Falco runs with the modern eBPF probe on the Docker Desktop VM kernel, and the custom rule fires on a shell in an `apps` Pod. |
| 還沒部署任何工作負載前，平台層（Cilium、Argo CD、Kyverno、Falco、Sealed Secrets）就用掉 11.7 GB 中的約 3.7 GB。 | The whole platform layer (Cilium, Argo CD, Kyverno, Falco, Sealed Secrets) uses about 3.7 GB of the 11.7 GB Docker Desktop memory before any workload. |
| 接受的風險：Hubble Relay 沒有 TLS。它是 ClusterIP service，只在單人使用的筆電上透過 port-forward 存取。 | Accepted risk: Hubble Relay serves without TLS. It is a ClusterIP service reached only by port-forward on a single-user laptop. |
| Kubernetes 1.37 內建 VAP 的型別檢查看不到 `ResourceRequirements.limits/requests`，所以那條規則用 `dyn()`；`scripts/verify-security.sh` 證明它在執行期仍會拒絕。 | Built-in ValidatingAdmissionPolicy type checking does not see `ResourceRequirements.limits/requests` on Kubernetes 1.37, so that rule uses `dyn()`; `scripts/verify-security.sh` proves it still denies at runtime. |
