# HB-OPS-002 變更管理規範 · Change Management Policy

> **模擬文件 · Simulated document：** Ridgehawk Cloud 是虛構公司。· Ridgehawk Cloud is a fictional company.
> 版本 v2.4，負責單位 Platform Engineering。· Version 2.4, owned by Platform Engineering.

## 1. 變更類型 · Change types

- **標準變更（Standard change）：** 事先核准、低風險、可重複的變更，例如調整 replica 數、開關既有的 feature flag、更新 TLS 憑證。不需要 CAB，照 runbook 執行並留下紀錄即可。
  **Standard change:** pre-approved, low-risk, repeatable changes such as scaling replicas, toggling an existing feature flag, or renewing a TLS certificate. No CAB; follow the runbook and keep a record.
- **一般變更（Normal change）：** 需要 change ticket、至少 1 位 reviewer 核准，以及回滾計畫；高風險的一般變更還要經過 CAB。
  **Normal change:** needs a change ticket, approval from at least one reviewer, and a rollback plan; high-risk normal changes also go to the CAB.
- **緊急變更（Emergency change）：** 只用來修復 SEV1 或 SEV2 事故。Incident Commander 口頭核准即可執行，**24 小時內補開 change ticket**，並在下一次 CAB 追認。
  **Emergency change:** only to fix a SEV1 or SEV2 incident. The Incident Commander's verbal approval is enough; **file the change ticket within 24 hours** and have it ratified at the next CAB.

## 2. 高風險變更與 CAB · High-risk changes and the CAB

- 符合任一條件就是高風險變更：資料庫 schema migration、網路或防火牆規則、IAM 權限、同時影響兩個以上服務、無法在 15 分鐘內回滾。
  A change is high-risk if any of these apply: a database schema migration, network or firewall rules, IAM permissions, more than one service affected, or no rollback within 15 minutes.
- **CAB（Change Advisory Board）每週二與週四 14:00 開會。**
  **The CAB (Change Advisory Board) meets every Tuesday and Thursday at 14:00.**
- 高風險變更要在 CAB 開會前一個工作日 17:00 前提交。
  Submit high-risk changes by 17:00 on the working day before the CAB meeting.
- CAB 成員：Platform Engineering 主管、SRE on-call 代表、資訊安全部代表，以及受影響服務的 owner。
  CAB members: the Platform Engineering manager, an SRE on-call representative, a Security representative and the owners of the affected services.

## 3. 部署時段 · Deployment windows

- **Production 部署時段是週一到週四 10:00 到 17:00（台北時間）。**
  **Production deployment window: Monday to Thursday, 10:00 to 17:00 Taipei time.**
- **週五 14:00 之後與週末不部署 production**，緊急變更除外；國定假日前一天比照週五。
  **No production deploys after 14:00 on Friday or at weekends**, except emergency changes; the day before a public holiday counts as a Friday.
- 部署後有 30 分鐘觀察期，部署者在觀察期內不得離線。
  Every deploy has a 30-minute observation period, and the deployer stays online throughout it.

## 4. 封版期 · Change freeze

- 每月最後 2 個工作日（月結）。
  The last two working days of each month (month-end close).
- 雙 11 檔期：11 月 1 日到 11 月 12 日。
  The Singles' Day campaign: 1 to 12 November.
- 農曆春節前後各 3 個工作日。
  Three working days before and after Lunar New Year.
- **封版期只允許緊急變更；** 其他變更需要 VP Engineering 書面核准。
  **During a freeze only emergency changes are allowed;** anything else needs written approval from the VP Engineering.
- 封版期與[錯誤預算用完造成的功能凍結](slo-policy.md)是兩回事：封版期是全公司、依日曆；功能凍結只針對預算用完的服務。
  A change freeze is not the same as the [feature freeze when an error budget runs out](slo-policy.md): the change freeze is company-wide and calendar-based; the feature freeze applies only to the service that ran out of budget.

## 5. 回滾計畫 · Rollback plan

- 每個一般變更都要寫回滾步驟、預估回滾時間，以及「什麼情況下要回滾」的判斷條件。
  Every normal change states the rollback steps, the expected rollback time, and the conditions that trigger a rollback.
- 資料庫 migration 必須向下相容（expand/contract）：先加新欄位、雙寫，確認後才移除舊欄位。
  Database migrations must be backward compatible (expand/contract): add the new column, write to both, and remove the old column only after verification.

## 6. 紀錄 · Records

- Change ticket 開在 Jira 專案 `CHG`，並附上 GitOps PR 連結。
  Change tickets live in the Jira project `CHG` and link the GitOps PR.
- 所有 production 變更都要經過 Argo CD；細節見[服務部署與容器規範](deployment-standards.md)。
  Every production change goes through Argo CD; see the [deployment standards](deployment-standards.md).
