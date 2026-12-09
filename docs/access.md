# Access: every UI and API

One HTTPS entry point, no `kubectl port-forward`:

```
browser / CLI on this Mac
  -> https://<service>.aiops.localhost          (macOS resolves *.localhost to 127.0.0.1)
  -> 127.0.0.1:443   aiops-edge container       (scripts/edge.sh; loopback only)
  -> aiops-worker:8443  Cilium Gateway (Envoy)  (TLS terminates here; deploy/platform/gateway)
  -> HTTPRoute / GRPCRoute -> Service
```

| Service | URL | Login |
|---|---|---|
| Argo CD | https://argocd.aiops.localhost | `admin`, password: `kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' \| base64 -d` |
| Grafana | https://grafana.aiops.localhost | `kubectl -n observability get secret grafana-admin -o jsonpath='{.data.admin-password}' \| base64 -d` (user: `admin-user` key) |
| Phoenix (LLM traces, playground, AI assistant) | https://phoenix.aiops.localhost | `admin@localhost`, password: `PHOENIX_DEFAULT_ADMIN_INITIAL_PASSWORD` in `observability/phoenix-secret`. Models: in the assistant (Chat and Background) and playground pick provider **Mac mini (LiteLLM)**, model **`qwen3-8b`** or **`qwen3-8b-thinking`** (type the name in "Search or enter model name"; the list shows OpenAI names only). It is a Phoenix custom provider created by `scripts/phoenix-provider.sh` (stored in Phoenix's database: re-run after reinstalling Phoenix). The built-in "OpenAI" entry defaults to `gpt-5.6-luna`, which LiteLLM rejects (403) |
| LiteLLM (API + admin UI at `/ui`) | https://litellm.aiops.localhost | master key: `kubectl -n ai-platform get secret litellm-secrets -o jsonpath='{.data.PROXY_MASTER_KEY}' \| base64 -d` |
| Temporal UI | https://temporal.aiops.localhost | none |
| Temporal gRPC (CLI, SDKs) | `temporal-api.aiops.localhost:443` | none; `temporal --address temporal-api.aiops.localhost:443 --tls --tls-ca-path ~/.config/aiops-ca/ca.crt` |
| Prometheus | https://prometheus.aiops.localhost | none |
| Alertmanager | https://alertmanager.aiops.localhost | none |
| Hubble UI (network flows) | https://hubble.aiops.localhost | none |

All `kubectl` commands use `--context kind-aiops`.

Not exposed on purpose: Postgres, Loki (query it through Grafana), the OTel Collector, Ollama
(this Mac reaches it at http://localhost:11434 through `scripts/ollama-tunnel.sh`).

## First-time setup

```bash
scripts/gateway-cert.sh        # local CA in ~/.config/aiops-ca + sealed wildcard certificate
scripts/edge.sh start          # publish 127.0.0.1:443 (survives Docker restarts)
# Optional, so browsers trust the certificate (you run this; it changes your keychain):
security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db ~/.config/aiops-ca/ca.crt
```

## Security notes

- **Loopback only.** Docker publishes the edge on 127.0.0.1. From another machine on the LAN a TCP
  connection to port 443 is accepted by Docker Desktop and closed without TLS (tested from the
  inference node, curl exit 35). UIs without their own login rely on this.
- **TLS everywhere outside the cluster.** The CA private key never leaves `~/.config/aiops-ca`
  (mode 600); git holds only the SealedSecret of the leaf certificate (397 days, ECDSA P-256).
  Renew with `scripts/gateway-cert.sh --renew`.
- **Route allow-list.** The Gateway accepts routes only from argocd, observability, temporal,
  kube-system and ai-platform. A route created in `apps` is rejected (`NotAllowedByListeners`),
  checked by `scripts/verify-security.sh`.
- **Network policy still applies.** Gateway traffic carries Cilium's `ingress` identity; LiteLLM
  admits it only on :4000 (`litellm-from-gateway`), and every LiteLLM call still needs a key.
- On a shared or cloud cluster, the unauthenticated UIs would sit behind an OIDC proxy
  (oauth2-proxy) instead of relying on loopback.
