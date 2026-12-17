# HB-ENG-002 服務部署與容器規範 · Deployment and Container Standards

> **模擬文件 · Simulated document：** Ridgehawk Cloud 是虛構公司。· Ridgehawk Cloud is a fictional company.
> 版本 v4.1，負責單位 Platform Engineering。· Version 4.1, owned by Platform Engineering.

## 1. Container image

- 只能從內部 registry `registry.ridgehawk.example` 拉 image；外部 image 要先經過 Platform Engineering 鏡像並掃描。
  Images come only from the internal registry `registry.ridgehawk.example`; external images are mirrored and scanned by Platform Engineering first.
- Base image 一律使用公司的 golden image，每月更新一次。
  Base images are always the company golden images, refreshed monthly.
- **Image 必須以 digest 釘住，禁止使用 `latest` tag。**
  **Images must be pinned by digest; the `latest` tag is forbidden.**
- Image 必須通過 Trivy 掃描（有 Critical 弱點就不能部署），並有 cosign 簽章；叢集用 Kyverno 驗證簽章。
  Images must pass a Trivy scan (no deploy with a Critical vulnerability) and carry a cosign signature, which Kyverno verifies in the cluster.

## 2. Pod 設定 · Pod settings

- 以非 root 執行、`readOnlyRootFilesystem: true`、drop ALL capabilities。
  Run as non-root, with `readOnlyRootFilesystem: true` and all capabilities dropped.
- **必須設定 CPU 與 memory 的 requests，以及 memory limit；CPU limit 不強制。**
  **CPU and memory requests and a memory limit are required; a CPU limit is optional.**
- 必須有 readiness probe 與 liveness probe；啟動慢的服務另外加 startup probe。
  Readiness and liveness probes are required; slow starters also get a startup probe.
- 必要 labels：`app.kubernetes.io/name`、`team`、`cost-center`、`tier`。缺少任何一個，admission policy 會拒絕部署。
  Required labels: `app.kubernetes.io/name`, `team`, `cost-center`, `tier`. The admission policy rejects a deploy that lacks any of them.

## 3. 可用性 · Availability

- **Tier-1 服務在 production 至少 3 個 replica，分散在 3 個 Availability Zone；Tier-2 至少 2 個 replica。**
  **Tier-1 services run at least 3 replicas in production, spread over 3 Availability Zones; Tier-2 at least 2.**
- 每個 production Deployment 都要有 PodDisruptionBudget（`maxUnavailable: 1` 或相當的 `minAvailable`）。
  Every production Deployment has a PodDisruptionBudget (`maxUnavailable: 1` or an equivalent `minAvailable`).
- 用 `topologySpreadConstraints` 確保 replica 不會集中在同一個 zone 或節點。
  Use `topologySpreadConstraints` so replicas do not pile up in one zone or node.

## 4. 發布策略 · Release strategy

- **Tier-1 服務一律用 canary：5% → 25% → 50% → 100%，每個階段至少觀察 10 分鐘。**
  **Tier-1 services always use a canary: 5% → 25% → 50% → 100%, watching each step for at least 10 minutes.**
- **自動回滾條件（符合任一項）：** 錯誤率超過 1%、p99 延遲比基準高 30%，或 SLO burn rate 超過 2 倍。
  **Automatic rollback when any of these hold:** error rate above 1%, p99 latency 30% above the baseline, or an SLO burn rate above 2x.
- Tier-2 與 Tier-3 可以用 rolling update（`maxUnavailable: 25%`）。
  Tier-2 and Tier-3 may use a rolling update (`maxUnavailable: 25%`).
- 新功能以 feature flag 預設關閉上線，再逐步開放。
  New features ship behind a feature flag that is off by default, then roll out gradually.

## 5. GitOps 與環境 · GitOps and environments

- 環境順序：dev → staging → production；在 staging 驗證通過後才能進 production。
  Environments go dev → staging → production; production only after staging passes.
- **所有 production 變更都經過 Argo CD；禁止用 `kubectl apply` 或 `kubectl edit` 直接修改 production。**
  **Every production change goes through Argo CD; `kubectl apply` or `kubectl edit` against production is forbidden.**
- 例外是 break-glass：事故中可以直接修改，但 24 小時內要補一個 PR，讓 Git 與叢集狀態一致。
  The exception is break-glass: during an incident you may change the cluster directly, but a PR must follow within 24 hours so Git matches the cluster.
- PR 需要 1 位 code owner 核准；Tier-1 服務需要 2 位。
  PRs need one code owner's approval; Tier-1 services need two.
- 部署時段與封版期見[變更管理規範](change-management.md)。
  Deployment windows and freezes are in the [change management policy](change-management.md).
