# ADR 0001: Temporal for workflow orchestration

## Status
Accepted, 2026-12-07

## Context
AI workflows call slow, flaky models and tools, sometimes wait hours for a human, and must not repeat side effects after a crash. Options considered: n8n, Dify, Argo Workflows, Temporal.

## Decision
Use Temporal. Agent reasoning (LangGraph) runs inside Activities; the Workflow owns retries, timeouts, approval signals and history.

## Consequences
- Crash-safe execution and replayable history for every AI run.
- Workflow code must be deterministic; deploying changed workers needs Worker Versioning or `workflow.patched()`.
- Visual builders (n8n, Dify) are faster to prototype but hide the engineering this project wants to show.
- Argo Workflows stays an option for batch jobs; Argo CD still handles delivery.
