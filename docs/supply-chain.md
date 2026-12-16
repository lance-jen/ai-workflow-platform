# 供應鏈安全 · Supply chain security

從原始碼到叢集，每一步都要能回答「這是誰做的、裡面有什麼、有沒有被改過」。
From source to cluster, every step should answer: who built this, what is in it, and has it been changed.

## 流程 · Pipeline

```
git push ──▶ CI (.github/workflows/ci.yml)
               ├─ pytest（含 Temporal time-skipping workflow 測試 · incl. workflow tests）
               ├─ promtool：SLO burn-rate 告警單元測試 · SLO alert unit tests
               ├─ gitleaks：整個 git 歷史掃描機密 · secret scan over the whole history
               └─ docker build ─▶ Trivy（CRITICAL 擋下 · blocks on fixable CRITICAL）
                                 ─▶ Syft SBOM（SPDX）
                                 ─▶ [手動 · manual publish] push GHCR ─▶ cosign sign + attest SBOM
                                                                            （keyless：GitHub OIDC → Fulcio → Rekor）
叢集 · Cluster ──▶ Kyverno ImageValidatingPolicy：ghcr.io/lance-jen/* 必須有本 repo CI 的簽章和 SBOM 證明
                                                    must be signed by this repo's CI and carry an SBOM attestation
```

## 控制項 · Controls

| 控制 · Control | 位置 · Where | 中文 | English |
|---|---|---|---|
| Action 釘選 SHA · Actions pinned to SHAs | `ci.yml` | 每個 action 都用完整 commit SHA，不用可以被移動的 tag；Dependabot 每週更新。 | Every action uses a full commit SHA, not a movable tag; Dependabot bumps them weekly. |
| 最小權限 · Least privilege | `ci.yml` | workflow 預設 `contents: read`；只有 image job 拿 `packages: write` 和 `id-token: write`，checkout 不保留 token。 | The workflow defaults to `contents: read`; only the image job gets `packages: write` and `id-token: write`, and checkout keeps no token. |
| 基底映像釘選 · Base image pinned | `workers/Dockerfile` | `python:3.12-slim@sha256:…`，相依套件由 `uv.lock` 鎖定（`--frozen`）。 | `python:3.12-slim@sha256:…`; dependencies locked by `uv.lock` (`--frozen`). |
| 弱點掃描 · Vulnerability scan | Trivy | HIGH 和 CRITICAL 都列出；有修補版本的 CRITICAL 讓 build 失敗。 | HIGH and CRITICAL are reported; a fixable CRITICAL fails the build. |
| SBOM | Syft（SPDX JSON） | 每次 build 產生，存成 artifact；發佈時用 cosign attest 綁到 image digest。 | Produced on every build as an artifact; on publish it is bound to the image digest with cosign attest. |
| 簽章 · Signing | cosign keyless | 沒有長期金鑰：GitHub OIDC 身分換 Fulcio 短期憑證，簽章記錄在 Rekor 公開透明日誌。 | No long-lived key: the GitHub OIDC identity gets a short-lived Fulcio certificate and the signature is logged in the public Rekor transparency log. |
| 部署驗證 · Admission check | `deploy/platform/security-baseline/image-verification.yaml` | Kyverno 驗證簽章者必須是本 repo `ci.yml@refs/heads/main`；目前 Audit，改從 GHCR 部署後改 Deny。 | Kyverno checks the signer is this repo's `ci.yml@refs/heads/main`; Audit for now, Deny once workloads run from GHCR. |
| 機密掃描 · Secret scan | gitleaks | 掃整個歷史；叢集機密只以 SealedSecret 進 Git。 | Scans the full history; cluster secrets enter Git only as SealedSecrets. |

## 限制 · Limits

| 中文 | English |
|---|---|
| 本機 kind 叢集用 `kind load` 載入映像，不經過 registry，所以 Kyverno 先用 Audit；這是刻意的取捨，不是遺漏。 | The local kind cluster loads images with `kind load`, bypassing any registry, so Kyverno runs in Audit; a deliberate trade-off, not an omission. |
| 發佈（push + 簽章）只在手動觸發 `publish=true` 時執行，避免每次 push 都對外發佈映像。 | Publishing (push and sign) runs only on a manual `publish=true` run, so a push never publishes an image by itself. |
