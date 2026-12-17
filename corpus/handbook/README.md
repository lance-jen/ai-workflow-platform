# Ridgehawk Cloud 工程手冊 · Ridgehawk Cloud Engineering Handbook

> **模擬文件 · Simulated document：** Ridgehawk Cloud（鷹嶺雲端）是虛構公司，本手冊只用來示範與評估 RAG，內容不代表任何真實組織。
> Ridgehawk Cloud is a fictional company. This handbook exists only to demonstrate and evaluate RAG and does not describe any real organization.

## 公司簡介 · About the company

- Ridgehawk Cloud 是一家經營電商 SaaS 平台的公司，工程部約 120 人，總部在台北，服務部署在三個 AWS Availability Zone。
  Ridgehawk Cloud runs an e-commerce SaaS platform with about 120 engineers, headquartered in Taipei, deployed across three AWS Availability Zones.
- 主要團隊：平台工程部（Platform Engineering）、SRE、資訊安全部（Security）、支付團隊（Payments）、商品與搜尋團隊（Catalog & Search）。
  Main teams: Platform Engineering, SRE, Security, Payments, and Catalog & Search.

## 文件清單 · Documents

| 編號 · ID | 文件 · Document | 負責單位 · Owner |
|---|---|---|
| HB-OPS-001 | [事故管理規範 · Incident management](incident-management.md) | SRE |
| HB-OPS-002 | [變更管理規範 · Change management](change-management.md) | Platform Engineering |
| HB-OPS-003 | [值班規範 · On-call policy](oncall-policy.md) | SRE |
| HB-SRE-001 | [SLO 與錯誤預算政策 · SLO and error budget policy](slo-policy.md) | SRE |
| HB-ENG-002 | [服務部署與容器規範 · Deployment and container standards](deployment-standards.md) | Platform Engineering |
| HB-SEC-001 | [資訊安全規範 · Information security policy](security-policy.md) | Security |
| HB-SEC-004 | [生成式 AI 使用規範 · Generative AI usage policy](ai-usage-policy.md) | Security |
| HB-HR-002 | [新進工程師到職指南 · New engineer onboarding](onboarding.md) | Engineering Enablement |

## 文件維護 · Maintaining the handbook

- 每份規範由負責單位每半年檢討一次（1 月與 7 月）；修改要開 PR，由負責單位的主管核准。
  Each owner reviews its documents every six months (January and July); changes go through a PR approved by the owning team's manager.
- 規範之間有衝突時，以資訊安全規範為準，其次是事故管理規範。
  When documents conflict, the information security policy wins, then the incident management policy.
- 問題請到 Slack 頻道 `#eng-handbook` 提出。
  Ask questions in the Slack channel `#eng-handbook`.
