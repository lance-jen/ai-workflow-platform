"""Alert-triage agent (docs/triage-agent.md): Temporal workflow that investigates an alert with
read-only tools, proposes one remediation, waits for a human, acts, verifies and reports."""

READ_QUEUE = "triage-read"   # investigation + LLM; ServiceAccount triage-reader
ACT_QUEUE = "triage-act"     # remediation only; ServiceAccount triage-remediator, no LLM key
RAG_QUEUE = "rag"            # runbook search reuses the RAG worker's retrieve activity
ANSIBLE_QUEUE = "ops-ansible" # allow-listed playbooks on the Ollama host (ops/ansible.py); holds the SSH key
NOTIFY_QUEUE = "triage-notify"  # Slack cards (triage/slack.py); holds the Slack token, nothing else
