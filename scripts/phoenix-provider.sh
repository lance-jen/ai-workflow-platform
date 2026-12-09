#!/usr/bin/env bash
# Register LiteLLM (models on the Mac mini) as a custom provider in Phoenix, so the AI assistant
# chat, the playground and evaluators can pick qwen3-8b from the model menu.
#
# Phoenix stores custom providers in its own database, not in git, so this runs after Phoenix
# is (re)installed. Idempotent: an existing provider with the same name is left alone unless
# --force is given, which deletes and recreates it (e.g. after rotating the phoenix key).
#
# Uses Chat Completions, not the Responses API: Ollama's chat endpoint is what LiteLLM maps best.
# The API key is read from the phoenix-litellm Secret and sent straight to Phoenix's API; it is
# never printed.
set -euo pipefail
name="Mac mini (LiteLLM)"
ca="$HOME/.config/aiops-ca/ca.crt"
url=https://phoenix.aiops.localhost/graphql
k() { kubectl --context kind-aiops -n observability "$@"; }

admin=$(k get secret phoenix-secret -o jsonpath='{.data.PHOENIX_ADMIN_SECRET}' | base64 -d)
gql() {
  curl -sf --cacert "$ca" -H "Authorization: Bearer $admin" -H 'Content-Type: application/json' \
    "$url" -d "$1"
}

existing=$(gql '{"query":"{ generativeModelCustomProviders { edges { node { id name } } } }"}' \
  | jq -r --arg n "$name" '.data.generativeModelCustomProviders.edges[].node | select(.name==$n) | .id')
if [ -n "$existing" ]; then
  if [ "${1:-}" != --force ]; then echo "keep   provider \"$name\" ($existing)"; exit 0; fi
  gql "$(jq -n --arg id "$existing" '{query: "mutation($i: DeleteGenerativeModelCustomProviderMutationInput!) { deleteGenerativeModelCustomProvider(input: $i) { id } }", variables: {i: {id: $id}}}')" >/dev/null
  echo "deleted provider \"$name\""
fi

key=$(k get secret phoenix-litellm -o jsonpath='{.data.OPENAI_API_KEY}' | base64 -d | tr -d '\n')
body=$(jq -n --arg n "$name" --arg key "$key" '{
  query: "mutation($i: CreateGenerativeModelCustomProviderMutationInput!) { createGenerativeModelCustomProvider(input: $i) { provider { id name } } }",
  variables: {i: {
    name: $n,
    description: "qwen3-8b and qwen3-8b-thinking on the Mac mini via LiteLLM (key: phoenix, $2/30d, 60 rpm)",
    provider: "openai",
    clientConfig: {openai: {
      openaiAuthenticationMethod: {apiKey: $key},
      openaiClientKwargs: {baseUrl: "http://litellm.ai-platform.svc:4000/v1"},
      openaiApiType: "CHAT_COMPLETIONS"}}}}}')
unset key
gql "$body" | jq -c '.errors // .data.createGenerativeModelCustomProvider.provider'
unset body admin
