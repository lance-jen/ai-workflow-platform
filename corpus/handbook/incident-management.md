# HB-OPS-001 事故管理規範 · Incident Management Policy

> **模擬文件 · Simulated document：** Ridgehawk Cloud 是虛構公司。· Ridgehawk Cloud is a fictional company.
> 版本 v3.2，負責單位 SRE。· Version 3.2, owned by SRE.

## 1. 適用範圍 · Scope

- 適用所有在 production 執行、會影響客戶或內部營運的服務。
  Applies to every service running in production that affects customers or internal operations.
- 資安事件同時適用本規範與[資訊安全規範](security-policy.md)；兩者衝突時以資訊安全規範為準。
  Security incidents follow both this policy and the [information security policy](security-policy.md); the security policy wins on conflict.

## 2. 嚴重等級 · Severity levels

- **SEV1：** 核心交易流程（結帳、付款、登入）全面中斷，或超過 25% 使用者受影響，或疑似客戶資料外洩。
  **SEV1:** a core transaction flow (checkout, payment, login) is fully down, more than 25% of users are affected, or customer data may have leaked.
- **SEV2：** 核心功能部分降級、單一 Availability Zone 中斷，或 5% 到 25% 使用者受影響。
  **SEV2:** a core feature is partly degraded, one Availability Zone is down, or 5% to 25% of users are affected.
- **SEV3：** 非核心功能異常（例如推薦、報表），且有替代做法（workaround）。
  **SEV3:** a non-core feature (such as recommendations or reports) misbehaves and a workaround exists.
- **SEV4：** 輕微問題，使用者幾乎察覺不到，例如內部儀表板顯示錯誤。
  **SEV4:** a minor issue users barely notice, such as a wrong value on an internal dashboard.
- **不確定時先開高一級（先高後降）。** 降級由 Incident Commander 決定，並寫進事故時間軸。
  **When unsure, declare one level higher, then downgrade.** The Incident Commander decides downgrades and records them in the timeline.

## 3. 回應時限 · Response times

- **SEV1：** 5 分鐘內確認（ack）；15 分鐘內指派 Incident Commander 並開 war room；每 30 分鐘更新一次狀態頁；30 分鐘內通知 VP Engineering。
  **SEV1:** acknowledge within 5 minutes; assign an Incident Commander and open a war room within 15 minutes; update the status page every 30 minutes; notify the VP Engineering within 30 minutes.
- **SEV2：** 15 分鐘內確認；30 分鐘內指派 Incident Commander；每 60 分鐘更新一次狀態頁。
  **SEV2:** acknowledge within 15 minutes; assign an Incident Commander within 30 minutes; update the status page every 60 minutes.
- **SEV3：** 工作時間內 4 小時回覆，下一個工作日內處理。
  **SEV3:** reply within 4 working hours and handle it by the next working day.
- **SEV4：** 排入團隊 backlog，不需要即時回應。
  **SEV4:** goes into the team backlog; no immediate response needed.

## 4. 角色 · Roles

- **Incident Commander（IC）：** 負責指揮與決策、分派工作、決定嚴重等級與何時結束；IC 不親自動手修復。
  **Incident Commander (IC):** directs and decides, assigns work, sets the severity and decides when the incident ends; the IC does not do the fixing.
- **Ops Lead：** 帶領技術調查與修復，向 IC 回報進度。
  **Ops Lead:** leads the technical investigation and fix, and reports to the IC.
- **Communications Lead：** 負責對內通報與狀態頁更新，協調 Customer Success 對客戶的通知。
  **Communications Lead:** owns internal updates and the status page, and coordinates customer notices with Customer Success.
- **Scribe：** 記錄時間軸、決策與執行過的指令，供事後檢討使用。
  **Scribe:** records the timeline, decisions and commands run, for the postmortem.
- **SEV1 的四個角色必須由四個不同的人擔任；** SEV2 的 IC 可以兼任 Communications Lead。
  **In a SEV1 the four roles must be four different people;** in a SEV2 the IC may also act as Communications Lead.

## 5. 處理流程 · Process

1. **宣告：** 在 Slack 輸入 `/incident declare`，系統會建立 `#inc-<日期>-<短名>` 頻道與視訊會議連結。
   **Declare:** type `/incident declare` in Slack; it creates a `#inc-<date>-<short-name>` channel and a video bridge.
2. **止血優先：** 先降低影響（mitigate），再找根因；最近有部署時，第一個選項是 rollback。
   **Mitigate first:** reduce the impact before looking for the root cause; if there was a recent deploy, rollback is the first option.
3. **結束條件：** 關鍵指標恢復正常並維持 30 分鐘，由 IC 宣告事故結束。
   **Exit criteria:** key metrics are back to normal for 30 minutes and the IC declares the incident over.
4. **事後檢討：** 依第 7 節完成 postmortem。
   **Review:** write the postmortem described in section 7.

## 6. 對外溝通 · External communication

- 狀態頁是 `status.ridgehawk.example`，只有 Communications Lead 可以更新。
  The status page is `status.ridgehawk.example`; only the Communications Lead updates it.
- 給客戶的 email 由 Customer Success 寄出；工程師不得在社群媒體或論壇自行回應事故。
  Customer emails come from Customer Success; engineers must not comment on incidents on social media or forums.
- 資安事件的對外說明須先經資訊安全部與法務審核。
  Public statements about security incidents need review by Security and Legal first.

## 7. 事後檢討 · Postmortem

- **SEV1 與 SEV2 一定要寫 postmortem，** SEV3 由團隊主管決定；單一事故耗掉超過 20% 錯誤預算時也必須寫（見 [SLO 政策](slo-policy.md)）。
  **SEV1 and SEV2 always need a postmortem;** for SEV3 the team manager decides. Any incident that burns more than 20% of the error budget also needs one (see the [SLO policy](slo-policy.md)).
- 草稿要在事故結束後 **5 個工作天內** 完成。
  The draft is due within **5 working days** after the incident ends.
- **Blameless：** 檢討流程與系統，不追究個人責任；文件中不寫個人姓名，用角色代替。
  **Blameless:** examine processes and systems, not people; refer to roles instead of names.
- 必要欄位：摘要、影響（時間、使用者數、營收）、時間軸、根因（5 Whys）、做得好與不好的地方、action items。
  Required sections: summary, impact (duration, users, revenue), timeline, root cause (5 Whys), what went well and badly, action items.
- 每個 action item 要有負責人與期限；**P0 action item 必須在 30 天內完成。**
  Every action item has an owner and a due date; **P0 action items must be done within 30 days.**
- SEV1 的 postmortem 要在每週三的 Reliability Review 會議上報告。
  SEV1 postmortems are presented at the Wednesday Reliability Review meeting.
