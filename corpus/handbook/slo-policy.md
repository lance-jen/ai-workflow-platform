# HB-SRE-001 SLO 與錯誤預算政策 · SLO and Error Budget Policy

> **模擬文件 · Simulated document：** Ridgehawk Cloud 是虛構公司。· Ridgehawk Cloud is a fictional company.
> 版本 v2.0，負責單位 SRE。· Version 2.0, owned by SRE.

## 1. 服務分級與 SLO · Service tiers and SLOs

- **Tier-1**（結帳、付款、登入、API gateway）：可用性 SLO **99.95%**，p99 延遲低於 500 ms。
  **Tier-1** (checkout, payment, login, API gateway): availability SLO **99.95%**, p99 latency under 500 ms.
- **Tier-2**（搜尋、推薦、會員中心）：可用性 SLO **99.9%**，p99 延遲低於 1 秒。
  **Tier-2** (search, recommendations, member center): availability SLO **99.9%**, p99 latency under 1 s.
- **Tier-3**（內部工具、報表）：可用性 SLO **99.5%**，沒有延遲 SLO。
  **Tier-3** (internal tools, reports): availability SLO **99.5%**, no latency SLO.
- 新服務上線前，要在 production readiness review 定義 tier 與 SLO。
  New services define their tier and SLO in the production readiness review before launch.

## 2. 量測方式 · Measurement

- SLI 是「好的請求」比例：回應不是 5xx，且延遲低於該 tier 的門檻。
  The SLI is the share of good requests: not a 5xx response, and faster than the tier's latency threshold.
- **SLO 視窗是滾動 28 天（rolling 28 days）。**
  **The SLO window is a rolling 28 days.**

## 3. 錯誤預算 · Error budget

- 錯誤預算 = 1 − SLO。以 28 天計算：
  Error budget = 1 − SLO. Over 28 days:
  - Tier-1（99.95%）：約 **20 分鐘**。· Tier-1 (99.95%): about **20 minutes**.
  - Tier-2（99.9%）：約 **40 分鐘**。· Tier-2 (99.9%): about **40 minutes**.
  - Tier-3（99.5%）：約 **3.4 小時**。· Tier-3 (99.5%): about **3.4 hours**.

## 4. Burn-rate 告警 · Burn-rate alerts

- 採用 multi-window、multi-burn-rate 告警：
  Alerts use multiple windows and multiple burn rates:
  - 1 小時與 5 分鐘視窗都超過 **14.4 倍** → page（約 2% 預算在 1 小時內耗掉）。
    Both the 1-hour and 5-minute windows above **14.4x** → page (about 2% of the budget gone in one hour).
  - 6 小時與 30 分鐘視窗都超過 **6 倍** → page。
    Both the 6-hour and 30-minute windows above **6x** → page.
  - 3 天視窗超過 **1 倍** → 開 ticket，不 page。
    The 3-day window above **1x** → open a ticket, no page.

## 5. 預算政策 · Budget policy

- **預算消耗超過 50%：** 團隊要檢討近期風險，減少高風險變更，並在週會報告。
  **More than 50% of the budget used:** the team reviews recent risks, cuts back high-risk changes and reports at the weekly meeting.
- **預算用完（100%）就進入功能凍結（feature freeze）：** 只允許可靠性修復與安全修補，直到 28 天視窗內的預算恢復為正值。
  **When the budget is used up (100%), the service enters a feature freeze:** only reliability fixes and security patches ship until the budget in the 28-day window is positive again.
- 功能凍結要解除，需要 SRE lead 同意。
  Lifting a feature freeze needs the SRE lead's agreement.
- **單一事故耗掉超過 20% 預算時，必須寫 postmortem**，即使它只是 SEV3。
  **Any single incident that burns more than 20% of the budget needs a postmortem**, even if it is only a SEV3.
- 雲端供應商造成的中斷仍然計入預算；團隊可以在季度檢討時申請例外。
  Outages caused by the cloud provider still count against the budget; teams may ask for an exception at the quarterly review.

## 6. 檢討 · Reviews

- 每季檢討一次 SLO：目標是否太鬆或太緊、SLI 是否反映使用者體驗。
  SLOs are reviewed quarterly: is the target too loose or too tight, and does the SLI reflect user experience.
