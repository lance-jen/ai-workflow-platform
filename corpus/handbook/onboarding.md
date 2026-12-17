# HB-HR-002 新進工程師到職指南 · New Engineer Onboarding

> **模擬文件 · Simulated document：** Ridgehawk Cloud 是虛構公司。· Ridgehawk Cloud is a fictional company.
> 版本 v2.2，負責單位 Engineering Enablement。· Version 2.2, owned by Engineering Enablement.

## 第 1 天 · Day 1

- 領取筆電，啟用 SSO 與 MFA（硬體金鑰在 IT 櫃台領取）。
  Collect your laptop and enable SSO and MFA (pick up the hardware key at the IT desk).
- 加入 Slack 頻道：`#eng-announce`、`#oncall-handover`、`#help-platform`、`#eng-handbook`。
  Join the Slack channels `#eng-announce`, `#oncall-handover`, `#help-platform` and `#eng-handbook`.
- 主管會指派一位 onboarding buddy，前 3 個月有問題先找 buddy。
  Your manager assigns an onboarding buddy; for the first three months, ask your buddy first.

## 第 1 週 · Week 1

- **到職 7 天內完成資安訓練，** 逾期帳號會被限制，只剩 email 與 Slack 可用。
  **Finish the security training within 7 days of joining;** after that your accounts are restricted to email and Slack.
- 閱讀事故管理、變更管理與值班規範。
  Read the incident management, change management and on-call policies.
- 依 `#help-platform` 置頂的說明設定開發環境。
  Set up your development environment from the pinned guide in `#help-platform`.
- 送出第一個 PR（修正文件即可）。
  Open your first PR (a documentation fix is fine).

## 權限申請 · Access requests

- 透過 IT portal 申請，由主管核准；staging 權限第一週就可以申請。
  Request access through the IT portal with your manager's approval; staging access can be requested in week 1.
- **Production 唯讀權限要到職滿 30 天後才能申請，** 寫入權限一律透過 JIT（見[資訊安全規範](security-policy.md)）。
  **Production read access can be requested only after 30 days,** and write access always goes through JIT (see the [information security policy](security-policy.md)).

## 第 30 天 · Day 30

- 在 buddy 陪同下完成第一次 production 部署。
  Do your first production deploy with your buddy.
- 與主管確認 30-60-90 天目標。
  Agree on 30-60-90-day goals with your manager.

## 第 60 天以後 · Day 60 and later

- **到職滿 60 天、完成 2 次 shadow 值班後，才能排 primary on-call**（見[值班規範](oncall-policy.md)）。
  **After 60 days and two shadow rotations you can be scheduled as primary on-call** (see the [on-call policy](oncall-policy.md)).
- 試用期 3 個月，期間每 2 週與主管 1:1 一次。
  Probation lasts three months, with a 1:1 with your manager every two weeks.
