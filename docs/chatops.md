# Slack ChatOps 核准卡片 · Slack ChatOps Approval Cards

> 中英對照。技術名詞保留英文。
> Bilingual (Traditional Chinese / English). Technical terms stay in English.

---

## 1. 做什麼 · What it does

| 中文 | English |
|---|---|
| 分流 agent 提出修復建議、開始等核准時，Slack 頻道出現一張卡片：告警、目標、診斷摘要、建議動作、引用的 runbook，以及 **Approve / Reject** 按鈕。 | When the triage agent proposes a fix and starts waiting for approval, a card appears in a Slack channel: the alert, the target, the diagnosis summary, the proposed action, the cited runbooks, and **Approve / Reject** buttons. |
| 按鈕送出的就是 Temporal 的 `approve` signal，和核准頁一樣；workflow 結束時同一張卡片換成結果（remediated、rejected、expired…）。 | A button sends Temporal's `approve` signal, exactly like the approval page; when the workflow ends, the same card is replaced with the outcome (remediated, rejected, expired…). |
| `/triage` 列出最近 5 個 run 和它們的狀態（只有自己看得到）。 | `/triage` lists the last five runs and their state (visible only to you). |

```mermaid
sequenceDiagram
  participant AM as Alertmanager
  participant API as triage-api
  participant WF as TriageWorkflow (Temporal)
  participant BOT as triage-slack
  participant S as Slack
  AM->>API: webhook
  API->>WF: start (notify=true)
  WF->>BOT: activity notify (queue triage-notify)
  BOT->>S: chat.postMessage (card)
  S-->>BOT: button click (Socket Mode)
  BOT->>BOT: user on SLACK_APPROVERS? still waiting? runtime action?
  BOT->>WF: signal approve(by=oncall-1)
  WF->>WF: remediate, verify after 5 min
  WF->>BOT: activity notify (outcome)
  BOT->>S: chat.update (outcome)
```

**實測 · Verified (2026-12-17)：** `chaos.sh crash` → 04:49:41 告警 → 04:50:09 診斷 `delete_pod`、卡片出現 → 04:50:33 在 Slack 按 Approve（oncall-1）→ Pod 重建 → 04:55:33 驗證通過，卡片更新為 `remediated`。
`chaos.sh crash` → alert at 04:49:41 → `delete_pod` proposed and card posted at 04:50:09 → Approve in Slack at 04:50:33 (oncall-1) → Pod recreated → verified at 04:55:33, card replaced with `remediated`.

---

## 2. 安全設計 · Security design

| 控制 · Control | 中文 | English |
|---|---|---|
| Socket Mode | Bot 主動連出到 Slack 的 WebSocket；叢集不需要公開網址，Slack 無法連進來。 | The bot opens an outbound WebSocket to Slack; the cluster needs no public URL and Slack cannot call in. |
| 誰能核准 · Who approves | 由 bot 決定，不是 Slack：`SLACK_APPROVERS` 把 Slack user id 對應到核准人名稱，workflow 記錄的就是這個名稱。不在名單上的人按下按鈕只會收到僅自己可見的拒絕訊息。 | Decided by the bot, not by Slack: `SLACK_APPROVERS` maps Slack user ids to approver names, and that name is what the workflow records. Anyone else who clicks gets a message only they can see. |
| 分級 · Tiering | 只有 runtime 動作（`restart_deployment`、`delete_pod`，`SLACK_APPROVE_ACTIONS`）能在 Slack 核准；其他動作的卡片只有「Open approval page」連結（敏感操作導向核准頁，第三階段接 SSO）。 | Only runtime actions (`restart_deployment`, `delete_pod`, `SLACK_APPROVE_ACTIONS`) can be approved in Slack; any other action's card shows only an "Open approval page" link (sensitive actions go to the page, which gets SSO in phase 3). |
| 重複與過期 · Replays and late clicks | 送 signal 前先查詢 workflow：不在等核准、或已有決定，就拒絕；workflow 本身也只接受第一個決定。Approve 有確認對話框。 | Before signalling, the bot queries the workflow and refuses if it is not waiting or already decided; the workflow also accepts only the first decision. Approve has a confirm dialog. |
| 不可信文字 · Untrusted text | 診斷摘要可能含攻擊者寫進 log 的文字；送進 Slack 前跳脫 `& < >` 並截斷，無法產生 `@channel` 或偽造連結。 | The summary may contain text an attacker wrote into logs; `& < >` are escaped and text is truncated before it reaches Slack, so it cannot ping `@channel` or forge links. |
| 最小權限 · Least privilege | Bot 是唯一持有 Slack token 的 Pod；沒有 Kubernetes API token、沒有 LiteLLM key；出口只到 Temporal、OTel 和 `*.slack.com`（FQDN policy）。Slack scope 只有 `chat:write`、`commands`。 | The bot is the only Pod with the Slack tokens; it has no Kubernetes API token and no LiteLLM key; egress goes only to Temporal, OTel and `*.slack.com` (FQDN policy). Slack scopes are only `chat:write` and `commands`. |
| 不是依賴 · Not a dependency | 卡片 activity 不會被等待；bot 掛掉時 2 分鐘後安靜逾時，核准頁照常可用。 | The card activity is never awaited; if the bot is down it times out quietly after 2 minutes and the approval page still works. |
| 工作區 · Workspace | 設了 `SLACK_TEAM_ID` 時，其他 workspace 的請求一律忽略。Channel 和 user id 也封裝在 SealedSecret，公開 repo 不洩漏工作區資訊。 | With `SLACK_TEAM_ID` set, requests from any other workspace are ignored. Channel and user ids are sealed too, so the public repo names no workspace. |

---

## 3. 設定步驟 · Setup

| # | 中文 | English |
|---|---|---|
| 1 | 到 https://api.slack.com/apps → **Create New App** → **From a manifest** → 選 workspace → 貼上 `deploy/slack/slack-app-manifest.yaml`。 | Go to https://api.slack.com/apps → **Create New App** → **From a manifest** → pick the workspace → paste `deploy/slack/slack-app-manifest.yaml`. |
| 2 | **Basic Information → App-Level Tokens → Generate**，scope 選 `connections:write`，得到 `xapp-…`。 | **Basic Information → App-Level Tokens → Generate** with scope `connections:write`; this gives `xapp-…`. |
| 3 | **Install App → Install to Workspace**，得到 Bot User OAuth Token `xoxb-…`。 | **Install App → Install to Workspace**; this gives the Bot User OAuth Token `xoxb-…`. |
| 4 | 建一個頻道（例如 `#aiops-triage`），在頻道輸入 `/invite @aiops-triage`；頻道名稱 → About 最下方複製 Channel ID（`C…`）。 | Create a channel (e.g. `#aiops-triage`) and run `/invite @aiops-triage` in it; channel name → About, bottom: copy the Channel ID (`C…`). |
| 5 | 自己的頭像 → Profile → ⋮ → **Copy member ID**（`U…`）。 | Your avatar → Profile → ⋮ → **Copy member ID** (`U…`). |
| 6 | 執行 `scripts/slack-tokens.sh`：token 輸入時不顯示；核准人填 `U…=oncall-1`。產生 `deploy/platform/secrets/apps-triage-slack.yaml`（加密）。 | Run `scripts/slack-tokens.sh`: tokens are typed without echo; approvers are `U…=oncall-1`. It writes `deploy/platform/secrets/apps-triage-slack.yaml` (encrypted). |
| 7 | Commit 加密後的 secret，Argo CD 同步（repo 中 bot 已是 1 個副本、`TRIAGE_NOTIFY=slack`；要關閉時改回 0 並移除該變數）。 | Commit the SealedSecret and let Argo CD sync (the repo already runs the bot at 1 replica with `TRIAGE_NOTIFY=slack`; to switch off, set 0 and drop the variable). |
| 8 | 測試：`./scripts/chaos.sh stuck`，約 3 分鐘後卡片出現在頻道。 | Test: `./scripts/chaos.sh stuck`; the card appears in the channel after about 3 minutes. |

```bash
./scripts/slack-tokens.sh
```

---

## 4. 元件 · Pieces

| 檔案 · File | 中文 | English |
|---|---|---|
| `workers/triage/slack.py` | Bot：notify activity、卡片 Block Kit、按鈕與 `/triage` 處理。 | The bot: notify activity, Block Kit card, button and `/triage` handling. |
| `workers/triage/workflows.py` | 等核准時啟動 `notify`（不等待），結束時更新卡片。 | Starts `notify` when waiting for approval (not awaited) and updates the card at the end. |
| `deploy/apps/triage-agent/slack.yaml` | Deployment、ServiceAccount（無 RBAC）。 | Deployment and ServiceAccount (no RBAC). |
| `deploy/platform/temporal-pki/pki.yaml` | Temporal client 憑證 CN `triage-slack`。 | Temporal client certificate, CN `triage-slack`. |
| `deploy/platform/security-baseline/netpol-apps.yaml` | `triage-slack-egress`：只允許 `slack.com`、`*.slack.com`:443。 | `triage-slack-egress`: only `slack.com` and `*.slack.com`:443. |
| `deploy/slack/slack-app-manifest.yaml` | Slack app 定義（Socket Mode、`/triage`、兩個 scope）。 | The Slack app definition (Socket Mode, `/triage`, two scopes). |
| `scripts/slack-tokens.sh` | 互動式封裝 token 成 SealedSecret。 | Seals the tokens into a SealedSecret, interactively. |

---

## 5. 限制 · Limits

| 中文 | English |
|---|---|
| Teams 需要公開的 HTTPS 端點（Bot Framework），本機 kind 不適合；Slack 先行。 | Teams needs a public HTTPS endpoint (Bot Framework), which a laptop kind cluster cannot offer; Slack comes first. |
| Slack 身分只是對應表，不是 SSO；第三階段的 SSO 核准頁才有 MFA 與集中稽核。 | The Slack identity is a lookup table, not SSO; MFA and central audit come with the phase-3 SSO approval page. |
| 從核准頁核准時，卡片要到 workflow 結束才更新（按鈕在那之前按會被拒絕並說明原因）。 | If someone approves on the page, the card updates only when the workflow ends (a button press before then is refused with the reason). |

相關文件 · Related: [triage-agent.md](triage-agent.md) · [security.md](security.md) · [ADR 0005](adr/0005-open-webui-replaces-dify.md)
