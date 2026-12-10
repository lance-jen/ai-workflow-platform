# ADR 0001：以 Temporal 做 workflow 編排 · Temporal for workflow orchestration

## 狀態 · Status
已採用，2026-12-07
Accepted, 2026-12-07

## 背景 · Context
AI workflow 有三個特性：
- 會呼叫又慢又不穩定的模型和工具。
- 有時要等人工核准好幾個小時。
- 當機後不能重複執行有副作用的動作。

評估過的選項：n8n、Dify、Argo Workflows、Temporal。

AI workflows have three properties:
- They call slow, flaky models and tools.
- They sometimes wait hours for a human.
- They must not repeat side effects after a crash.

Options considered: n8n, Dify, Argo Workflows, Temporal.

## 決策 · Decision
採用 Temporal。
- **Agent 推理**在 Activity 裡執行。
- **Workflow** 負責重試、逾時、核准訊號和執行歷史。

（備註：RAG 助理最後沒有用 LangGraph，直接呼叫 LiteLLM，見 [rag.md](../rag.md)。）

Use Temporal.
- **Agent reasoning** runs inside Activities.
- **The Workflow** owns retries, timeouts, approval signals and history.

(Note: the RAG assistant ended up calling LiteLLM directly, without LangGraph; see [rag.md](../rag.md).)

## 影響 · Consequences

| 中文 | English |
|---|---|
| 每次 AI 執行都能在當機後安全續跑，歷史可重播。 | Crash-safe execution and replayable history for every AI run. |
| Workflow 程式碼必須是 deterministic；部署改過的 worker 需要 Worker Versioning 或 `workflow.patched()`。 | Workflow code must be deterministic; deploying changed workers needs Worker Versioning or `workflow.patched()`. |
| 視覺化工具（n8n、Dify）做原型比較快，但會把這個專案想展示的工程細節藏起來。 | Visual builders (n8n, Dify) are faster to prototype but hide the engineering this project wants to show. |
| Argo Workflows 仍可用於批次工作；交付依然由 Argo CD 負責。 | Argo Workflows stays an option for batch jobs; Argo CD still handles delivery. |
