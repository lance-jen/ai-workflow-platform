# 存取：所有 UI 和 API · Access: every UI and API

單一 HTTPS 入口，不需要 `kubectl port-forward`：
One HTTPS entry point, no `kubectl port-forward`:

```
這台 Mac 上的瀏覽器 / CLI · browser / CLI on this Mac
  -> https://<service>.aiops.localhost          （macOS 把 *.localhost 解析到 127.0.0.1 · macOS resolves *.localhost to 127.0.0.1）
  -> 127.0.0.1:443   aiops-edge container       （scripts/edge.sh；只綁 loopback · loopback only）
  -> aiops-worker:8443  Cilium Gateway (Envoy)  （TLS 在此終止 · TLS terminates here; deploy/platform/gateway）
  -> HTTPRoute / GRPCRoute -> Service
```

| 服務 · Service | URL | 登入 · Login |
|---|---|---|
| Argo CD | https://argocd.aiops.localhost | `admin`；密碼 · password: `kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' \| base64 -d` |
| Grafana | https://grafana.aiops.localhost | `kubectl -n observability get secret grafana-admin -o jsonpath='{.data.admin-password}' \| base64 -d`（帳號在 `admin-user` 鍵 · user: `admin-user` key） |
| Phoenix（LLM trace、playground、AI 助理 · LLM traces, playground, AI assistant） | https://phoenix.aiops.localhost | `admin@localhost`；密碼是 `observability/phoenix-secret` 裡的 `PHOENIX_DEFAULT_ADMIN_INITIAL_PASSWORD` · password: `PHOENIX_DEFAULT_ADMIN_INITIAL_PASSWORD` in `observability/phoenix-secret`。見下方「Phoenix 模型」· See "Phoenix models" below |
| LiteLLM（API + admin UI 在 `/ui` · at `/ui`） | https://litellm.aiops.localhost | master key: `kubectl -n ai-platform get secret litellm-secrets -o jsonpath='{.data.PROXY_MASTER_KEY}' \| base64 -d` |
| Temporal UI | https://temporal.aiops.localhost | 無 · none |
| Temporal gRPC（CLI、SDK · CLI, SDKs） | `temporal-api.localhost:443`（TLS passthrough） | mTLS client 憑證 · client certificate：先跑 · first run `scripts/temporal-client-cert.sh`，再 · then `source scripts/temporal-env.sh && temporal workflow list` |
| Temporal codec server（UI 解密 · UI decryption） | https://temporal-codec.aiops.localhost | 無；瀏覽器必須信任本機 CA · none; the browser must trust the local CA |
| Open WebUI（聊天 · chat） | https://chat.aiops.localhost | `admin@aiops.localhost`；密碼 · password: `scripts/copy-secret.sh open-webui open-webui-credentials WEBUI_ADMIN_PASSWORD`。不開放註冊 · sign-up closed。見 · see [open-webui.md](open-webui.md) |
| Prometheus | https://prometheus.aiops.localhost | 無 · none |
| Alertmanager | https://alertmanager.aiops.localhost | 無 · none |
| Hubble UI（網路流量 · network flows） | https://hubble.aiops.localhost | 無 · none |

所有 `kubectl` 指令都要加 `--context kind-aiops`。
All `kubectl` commands use `--context kind-aiops`.

**刻意不公開 · Not exposed on purpose:**
- **Postgres**
- **RAG API：** 只有 Open WebUI 能呼叫，且要 Bearer token。
  Only Open WebUI may call it, and it needs the bearer token.
- **Loki：** 透過 Grafana 查詢。
  Query it through Grafana.
- **OTel Collector**
- **Ollama：** 這台 Mac 經 `scripts/ollama-tunnel.sh` 從 http://localhost:11434 存取。
  This Mac reaches it at http://localhost:11434 through `scripts/ollama-tunnel.sh`.

## Phoenix 模型 · Phoenix models

**設定位置 · Where:** AI 助理（Chat 和 Background）以及 playground。
The assistant (Chat and Background) and the playground.

1. **選 provider · Pick the provider:** **Mac mini (LiteLLM)**。
2. **輸入模型名稱 · Type the model name:** 在「Search or enter model name」輸入 **`qwen3-8b`** 或 **`qwen3-8b-thinking`**。選單只列 OpenAI 的名稱，所以要自己輸入。
   Type **`qwen3-8b`** or **`qwen3-8b-thinking`** in "Search or enter model name"; the list shows OpenAI names only.

**這個 provider 從哪來 · Where the provider comes from:**
- 它是 `scripts/phoenix-provider.sh` 建立的 Phoenix custom provider，存在 Phoenix 的資料庫裡，所以重裝 Phoenix 後要重跑一次。
  It is a Phoenix custom provider created by `scripts/phoenix-provider.sh` and stored in Phoenix's database, so re-run the script after reinstalling Phoenix.
- **不要用內建的「OpenAI」：** 它預設用 `gpt-5.6-luna`，會被 LiteLLM 拒絕（403）。
  **Don't use the built-in "OpenAI" entry:** it defaults to `gpt-5.6-luna`, which LiteLLM rejects (403).

## 第一次設定 · First-time setup

```bash
scripts/gateway-cert.sh        # 本機 CA 放在 ~/.config/aiops-ca + 封裝的萬用憑證 · local CA + sealed wildcard certificate
scripts/edge.sh start          # 開放 127.0.0.1:443（Docker 重啟後仍保留）· publish 127.0.0.1:443 (survives Docker restarts)
# 選用：讓瀏覽器信任憑證（請自行執行，會修改 keychain）
# Optional, so browsers trust the certificate (you run this; it changes your keychain):
security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db ~/.config/aiops-ca/ca.crt
```

## 用本地模型跑 Claude Code / Claude Desktop · Claude Code and Claude Desktop on the local model

| 中文 | English |
|---|---|
| LiteLLM 也提供 Anthropic 格式的 `/v1/messages`，所以 Claude Code 和 Claude Desktop 都能改接 Mac mini 上的 qwen3。兩者共用 key `claude-desktop`（只能用 `qwen3-8b`、`qwen3-8b-32k`，每 30 天 $2，60 rpm）。 | LiteLLM also serves the Anthropic `/v1/messages` API, so Claude Code and Claude Desktop can run on qwen3 on the Mac mini. Both use the key `claude-desktop` (`qwen3-8b` and `qwen3-8b-32k` only, $2 per 30 days, 60 rpm). |
| **Claude Code（逐個終端機切換）：** `scripts/claude-local.sh` 只讓該終端機的 Claude Code 改用 `qwen3-8b-32k`；其他地方的 `claude` 和 Claude Desktop 照舊用 Claude。 | **Claude Code (per terminal):** `scripts/claude-local.sh` points only that terminal's Claude Code at `qwen3-8b-32k`; `claude` elsewhere and Claude Desktop keep using Claude. |

```bash
./scripts/claude-local.sh
```

```bash
./scripts/claude-local.sh -p "用一句話解釋 Temporal"
```

| 中文 | English |
|---|---|
| **Claude Desktop（整個 app 切換）：** Developer mode 的第三方推論選 Gateway，Base URL `https://litellm.aiops.localhost`（不加 `/v1`），Auth scheme `x-api-key`，key 用 `scripts/copy-secret.sh apps claude-desktop-litellm LITELLM_API_KEY` 複製。Models 要手動加 `qwen3-8b-32k` 並指定 Claude 等級（例如 `sonnet`），因為自動抓取會濾掉非 Claude 的名稱。開啟後整個 app 改用本地模型，關掉才回到 Claude。 | **Claude Desktop (whole app):** in Developer mode set third-party inference to Gateway, Base URL `https://litellm.aiops.localhost` (no `/v1`), auth scheme `x-api-key`, and copy the key with `scripts/copy-secret.sh apps claude-desktop-litellm LITELLM_API_KEY`. Add `qwen3-8b-32k` to Models by hand with a Claude tier (e.g. `sonnet`): discovery drops non-Claude names. While on, the whole app uses the local model; turn it off to return to Claude. |
| **為什麼用 32k 別名：** Claude Code / Desktop 的 system prompt 加工具定義超過 8k。實測 2026-12-17：25,946 token 的 prompt 正確找回開頭的密語，但花了 205 秒（約 130 token/s 讀取），Ollama 佔用 7.7 GB。每輪要等數分鐘，適合試驗或資料不能出內網的情境。 | **Why the 32k alias:** the Claude Code / Desktop system prompt plus tools exceeds 8k. Tested 2026-12-17: a 25,946-token prompt recalled a passphrase from its start, but took 205 s (~130 tokens/s to read) and Ollama used 7.7 GB. Expect minutes per turn; good for experiments or data that must stay on-prem. |

## 安全說明 · Security notes

| 中文 | English |
|---|---|
| **只綁 loopback。** Docker 只在 127.0.0.1 開放入口。從區網其他機器連 443，TCP 連線會被 Docker Desktop 接受，但不經 TLS 就關閉（從推論節點測試，curl exit 35）。沒有自己登入機制的 UI 就靠這一點保護。 | **Loopback only.** Docker publishes the edge on 127.0.0.1. From another machine on the LAN, a TCP connection to port 443 is accepted by Docker Desktop and closed without TLS (tested from the inference node, curl exit 35). UIs without their own login rely on this. |
| **叢集外一律 TLS。** CA 私鑰不離開 `~/.config/aiops-ca`（權限 600）；git 只存 leaf 憑證的 SealedSecret（397 天，ECDSA P-256）。用 `scripts/gateway-cert.sh --renew` 更新。 | **TLS everywhere outside the cluster.** The CA private key never leaves `~/.config/aiops-ca` (mode 600); git holds only the SealedSecret of the leaf certificate (397 days, ECDSA P-256). Renew with `scripts/gateway-cert.sh --renew`. |
| **Route 允許清單。** Gateway 只接受 argocd、observability、temporal、kube-system、ai-platform 的 route。在 `apps` 建立的 route 會被拒絕（`NotAllowedByListeners`），由 `scripts/verify-security.sh` 檢查。 | **Route allow-list.** The Gateway accepts routes only from argocd, observability, temporal, kube-system and ai-platform. A route created in `apps` is rejected (`NotAllowedByListeners`), checked by `scripts/verify-security.sh`. |
| **網路政策仍然有效。** Gateway 流量帶 Cilium 的 `ingress` 身分；LiteLLM 只在 :4000 接受它（`litellm-from-gateway`），而且每次呼叫 LiteLLM 仍需要金鑰。 | **Network policy still applies.** Gateway traffic carries Cilium's `ingress` identity; LiteLLM admits it only on :4000 (`litellm-from-gateway`), and every LiteLLM call still needs a key. |
| 在共用或雲端叢集上，沒有登入機制的 UI 應該放在 OIDC proxy（oauth2-proxy）後面，而不是依賴 loopback。 | On a shared or cloud cluster, the unauthenticated UIs would sit behind an OIDC proxy (oauth2-proxy) instead of relying on loopback. |
