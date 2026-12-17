# HB-SEC-004 生成式 AI 使用規範 · Generative AI Usage Policy

> **模擬文件 · Simulated document：** Ridgehawk Cloud 是虛構公司。· Ridgehawk Cloud is a fictional company.
> 版本 v1.3，負責單位資訊安全部。· Version 1.3, owned by Security.

## 1. 可以使用的工具 · Approved tools

- 公司內部 AI 平台：Open WebUI（聊天、問內部文件）與 OpenCode（終端機 agent）。模型呼叫一律經過內部 LiteLLM gateway。
  The internal AI platform: Open WebUI (chat and internal-document questions) and OpenCode (terminal agent). Every model call goes through the internal LiteLLM gateway.
- 外部 AI 服務只能使用公司簽約的企業版（合約保證資料不會被拿去訓練模型）。
  External AI services only in the company's contracted enterprise editions (the contract guarantees data is not used for training).
- **禁止用個人帳號的免費 AI 服務處理任何工作資料。**
  **Personal free-tier AI accounts must never be used with work data.**

## 2. 資料規則 · Data rules

- **Confidential 與 Restricted 資料不得輸入外部 AI 服務。**
  **Confidential and Restricted data must not be entered into external AI services.**
- 內部 AI 平台可以處理 Confidential 資料，但 **Restricted 資料在任何 AI 工具都禁止使用**。
  The internal AI platform may handle Confidential data, but **Restricted data is forbidden in every AI tool**.
- 內部平台的 prompt 與回應保留 30 天供稽核，個資（PII）會自動遮罩。
  The internal platform keeps prompts and responses for 30 days for audit, with PII masked automatically.
- 資料分級的定義見[資訊安全規範](security-policy.md)。
  Data classes are defined in the [information security policy](security-policy.md).

## 3. 金鑰與預算 · Keys and budgets

- **每個團隊一把 LiteLLM virtual key，預設月預算 US$50；** 要提高預算需主管核准。
  **Each team gets one LiteLLM virtual key with a default monthly budget of US$50;** raising it needs the manager's approval.
- 不得在團隊之間共用 key，也不得把 key 寫進程式碼。
  Keys must not be shared between teams or written into code.
- Key 外洩依資訊安全規範的 secret 外洩流程處理（1 小時內撤銷）。
  A leaked key follows the security policy's secret-leak process (revoke within 1 hour).

## 4. AI 產生的程式碼 · AI-generated code

- AI 產生的程式碼一定要經過人工 code review，不得直接 merge。
  AI-generated code always gets a human code review and is never merged directly.
- **含有 AI 產生內容的 PR 要加上 `ai-assisted` label。**
  **PRs with AI-generated content carry the `ai-assisted` label.**
- 不確定授權來源的大段程式碼不得使用。
  Large blocks of code with unclear licensing must not be used.

## 5. AI agent 與自動化 · AI agents and automation

- AI agent 可以做唯讀查詢（log、指標、Kubernetes 狀態、runbook）。
  AI agents may run read-only queries (logs, metrics, Kubernetes state, runbooks).
- **Production 的寫入動作（重啟、刪除、擴縮、設定變更）必須經過人工核准，** agent 只能從預先定義的動作清單中選擇。
  **Production write actions (restart, delete, scale, configuration change) require human approval,** and the agent may only pick from a predefined list of actions.
- **核准紀錄保留 1 年。**
  **Approval records are kept for one year.**
- RAG 助理的回答必須附上來源；AI 的回答不得作為合規或法律判斷的唯一依據。
  RAG assistant answers must cite sources; an AI answer is never the sole basis for a compliance or legal decision.

## 6. 違規處理 · Violations

- 違反本規範視同資安事件，依[資訊安全規範](security-policy.md)處理。
  A breach of this policy is handled as a security incident under the [information security policy](security-policy.md).
