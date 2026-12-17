# HB-OPS-003 值班規範 · On-call Policy

> **模擬文件 · Simulated document：** Ridgehawk Cloud 是虛構公司。· Ridgehawk Cloud is a fictional company.
> 版本 v1.8，負責單位 SRE。· Version 1.8, owned by SRE.

## 1. 輪值方式 · Rotation

- 每週輪一次，**週一 10:00 交接**。每個服務都有 primary 與 secondary 兩位值班人員。
  The rotation changes weekly, with **handover on Monday at 10:00**. Every service has a primary and a secondary on-call engineer.
- 同一個人**連續值班不得超過 2 週**；每季每人最多擔任 4 週 primary。
  Nobody is on call for **more than two consecutive weeks**; each person is primary for at most four weeks per quarter.
- 換班要在值班表系統登記，並在 `#oncall-handover` 頻道告知。
  Swaps are recorded in the scheduling tool and announced in `#oncall-handover`.

## 2. 回應與升級 · Response and escalation

- **電話 page（SEV1 或 SEV2 告警）：primary 必須在 5 分鐘內確認。**
  **Phone pages (SEV1 or SEV2 alerts): the primary must acknowledge within 5 minutes.**
- 非緊急通知（Slack）在工作時間內 1 小時內回覆。
  Non-urgent notifications (Slack) get a reply within one working hour.
- **升級順序：** primary 10 分鐘未確認 → 自動 page secondary；20 分鐘未確認 → page 工程經理（Engineering Manager）；30 分鐘未確認 → page 部門主管。
  **Escalation:** primary unacknowledged for 10 minutes → page the secondary automatically; 20 minutes → page the Engineering Manager; 30 minutes → page the head of department.
- 值班期間要能在 **30 分鐘內**帶著筆電上線處理。
  While on call you must be able to get online with a laptop **within 30 minutes**.

## 3. 交接 · Handover

- 交接單（handover note）要貼在 `#oncall-handover`，內容包括：進行中的事故、目前靜音中的告警（silence）與到期時間、已知風險、待追蹤事項。
  Post the handover note in `#oncall-handover` with: open incidents, active alert silences and when they expire, known risks, and follow-ups.
- 交接時兩人要一起看過一次值班儀表板。
  Outgoing and incoming engineers walk through the on-call dashboard together.

## 4. 補償 · Compensation

- **值班津貼：primary 每週 NT$3,000，secondary 每週 NT$1,500。**
  **On-call allowance: NT$3,000 per week for the primary, NT$1,500 for the secondary.**
- 夜間（22:00 到 08:00）處理事故超過 1 小時，隔天可以晚 4 小時上班，或補休 4 小時。
  Handling an incident for more than one hour at night (22:00 to 08:00) earns a four-hour late start the next day, or four hours of time off.
- 假日處理事故的時數以 1:1 補休。
  Hours spent on incidents on holidays are given back 1:1 as time off.

## 5. 新人加入值班 · New engineers

- **入職滿 60 天，並完成 2 次 shadow 值班**之後，才能排 primary。
  New engineers become primary only **after 60 days in the company and two shadow rotations**.
- Shadow 值班期間收到相同的 page，但不負責確認；由 primary 帶著處理。
  During a shadow rotation you get the same pages but are not responsible for acknowledging them; the primary walks you through.

## 6. 告警品質 · Alert quality

- SRE 每月檢討一次告警；不需要人處理（not actionable）的告警要在 2 週內調整或刪除。
  SRE reviews alerts monthly; alerts that need no action must be tuned or deleted within two weeks.
- **一位 primary 一週被 page 超過 10 次就算告警疲勞（alert fatigue）**，團隊要在下週的 Reliability Review 提出改善計畫。
  **More than 10 pages in a week for one primary counts as alert fatigue**; the team brings an improvement plan to the next Reliability Review.
