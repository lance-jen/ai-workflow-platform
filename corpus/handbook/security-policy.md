# HB-SEC-001 資訊安全規範 · Information Security Policy

> **模擬文件 · Simulated document：** Ridgehawk Cloud 是虛構公司。· Ridgehawk Cloud is a fictional company.
> 版本 v5.0，負責單位資訊安全部。· Version 5.0, owned by Security.

## 1. 資料分級 · Data classification

- **公開（Public）：** 可以對外公開的資料，例如官網內容、公開 API 文件。
  **Public:** data that may be published, such as website content and public API docs.
- **內部（Internal）：** 只限員工使用，例如內部 wiki、架構圖。
  **Internal:** employees only, such as the internal wiki and architecture diagrams.
- **機密（Confidential）：** 客戶個資（PII）、合約、未公開財報。
  **Confidential:** customer personal data (PII), contracts, unpublished financials.
- **極機密（Restricted）：** 信用卡號、密碼、加密金鑰、身分證字號。
  **Restricted:** card numbers, passwords, encryption keys, national ID numbers.
- **Restricted 資料不得出現在非 production 環境；** 測試資料必須去識別化。
  **Restricted data must never be in non-production environments;** test data must be de-identified.

## 2. 帳號與存取 · Accounts and access

- 所有系統強制 SSO 加 MFA；MFA 只接受硬體金鑰或 authenticator app，**不接受簡訊（SMS）**。
  SSO with MFA is mandatory everywhere; MFA accepts hardware keys or an authenticator app only, **not SMS**.
- 權限採最小權限原則（least privilege）。
  Access follows least privilege.
- **Production 存取透過 JIT（just-in-time）申請，每次最長 8 小時，到期自動收回。**
  **Production access is requested just in time (JIT), for at most 8 hours each time, and revoked automatically.**
- Break-glass 帳號使用後，要在 24 小時內通報資訊安全部。
  After using a break-glass account, report it to Security within 24 hours.
- 每季做一次存取權限檢討（access review），由主管逐一確認。
  Access is reviewed quarterly, with each manager confirming every grant.
- 員工離職當天停用所有帳號。
  All accounts are disabled on an employee's last day.

## 3. Secrets 管理 · Secrets management

- **禁止把 secret 寫進 Git、Slack、Wiki 或 ticket。**
  **Never put secrets in Git, Slack, the wiki or tickets.**
- Kubernetes 上的 secret 用 Sealed Secrets，或 External Secrets 搭配 Vault。
  Secrets on Kubernetes use Sealed Secrets, or External Secrets with Vault.
- 服務帳號的金鑰與 API key 每 90 天輪替一次。
  Service account keys and API keys rotate every 90 days.
- **Secret 外洩時：1 小時內撤銷並輪替，** 寄信到 `security@ridgehawk.example` 並在 `#sec-incident` 通報，依[事故管理規範](incident-management.md)開 SEV2 事故；涉及 Restricted 資料時開 SEV1。
  **When a secret leaks: revoke and rotate it within 1 hour,** email `security@ridgehawk.example`, post in `#sec-incident`, and open a SEV2 incident under the [incident management policy](incident-management.md); a SEV1 if Restricted data is involved.

## 4. 弱點修補時限 · Vulnerability remediation SLA

- **Critical：7 天；High：30 天；Medium：90 天；Low：下一個版本。**
  **Critical: 7 days; High: 30 days; Medium: 90 days; Low: next release.**
- **已有公開 exploit 的 Critical 弱點：72 小時內修補。**
  **A Critical vulnerability with a public exploit: patch within 72 hours.**
- 無法如期修補時要申請例外，由資訊安全部核准，例外最長 90 天，並要有緩解措施。
  If a deadline cannot be met, request an exception approved by Security, for at most 90 days and with a mitigation in place.

## 5. 端點與設備 · Endpoints and devices

- 筆電必須全碟加密，閒置 10 分鐘自動鎖定，作業系統更新要在 14 天內安裝。
  Laptops use full-disk encryption, lock after 10 idle minutes, and install OS updates within 14 days.
- 設備遺失或被竊，要在 1 小時內通報 IT 與資訊安全部。
  Report a lost or stolen device to IT and Security within 1 hour.

## 6. 第三方服務與開源授權 · Third parties and open source

- 導入新的 SaaS 服務前要經過資訊安全部審查。
  New SaaS services need a Security review before adoption.
- 產品程式碼要使用 GPL 或 AGPL 授權的套件，需要法務核准。
  Using GPL- or AGPL-licensed packages in product code needs Legal approval.
- 生成式 AI 工具的使用規則見[生成式 AI 使用規範](ai-usage-policy.md)。
  Rules for generative AI tools are in the [generative AI usage policy](ai-usage-policy.md).
