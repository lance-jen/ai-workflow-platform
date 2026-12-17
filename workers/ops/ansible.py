"""Ansible worker: runs allow-listed playbooks on the Ollama host for the triage workflow.

  python -m ops.ansible      Temporal worker on queue ops-ansible (activity run_playbook,
                             workflow OpsCheckWorkflow for read-only checks from the MCP server)

Only playbooks baked into the image under ops/playbooks and named in PLAYBOOKS can run; the name
is the only input, so a caller cannot pass extra-vars, a host or a module. This is the only Pod
with the SSH key (Secret ops-ansible-ssh) and the only one allowed to reach the host on port 22.
Host, user and the pinned host key come from that Secret too: StrictHostKeyChecking=yes.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

from temporalio import activity, workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from triage.models import PlaybookResult

HERE = Path(__file__).parent
PLAYBOOK_DIR = HERE / "playbooks"
PLAYBOOKS = {"ollama-health": False, "ollama-restart": True}   # name -> changes the host
SSH_DIR = Path(os.environ.get("ANSIBLE_SSH_DIR", "/etc/ops-ansible"))
TIMEOUT_S = 240
MAX_OUTPUT = 3000
log = logging.getLogger("ops.ansible")


def inventory(host: str, user: str, python: str = "/usr/bin/python3") -> str:
    return (f"[all]\nollama-host ansible_host={host} ansible_user={user} "
            f"ansible_python_interpreter={python}\n")


def summarize(name: str, check: bool, rc: int, stdout: str, stderr: str) -> PlaybookResult:
    """PlaybookResult from the ops_summary callback's JSON line (the last line that parses)."""
    tasks: list[dict] = []
    for line in reversed(stdout.splitlines()):
        try:
            tasks = json.loads(line)["tasks"]
            break
        except (ValueError, KeyError, TypeError):
            continue
    if not tasks:
        tail = (stderr or stdout).strip().splitlines()[-3:]
        return PlaybookResult(name, check, False, False, f"ansible-playbook exited {rc}: " + " | ".join(tail)[:300])
    bad = [t for t in tasks if t["status"] in ("failed", "unreachable")]
    lines = [f"{t['status']}{' (changed)' if t['changed'] else ''}: {t['task']}" for t in tasks]
    output = "\n".join(f"## {t['task']}\n{t['output']}" for t in tasks if t["output"])
    return PlaybookResult(name, check, ok=not bad and rc == 0, changed=any(t["changed"] for t in tasks),
                          summary="; ".join(lines)[:600], output=output[:MAX_OUTPUT])


class Runner:
    def __init__(self, host: str, user: str, ssh_dir: Path = SSH_DIR, workdir: Path | None = None) -> None:
        self.work = Path(workdir or tempfile.mkdtemp(prefix="ops-ansible-"))
        self.work.mkdir(parents=True, exist_ok=True)
        # ssh refuses a key it can read but others could too; the Secret mount is root-owned, so
        # copy it into the Pod's memory-backed /tmp with mode 0600.
        self.key = self.work / "id_ed25519"
        shutil.copyfile(ssh_dir / "id_ed25519", self.key)
        self.key.chmod(0o600)
        self.known_hosts = ssh_dir / "known_hosts"
        (self.work / "inventory.ini").write_text(inventory(host, user))

    def env(self) -> dict[str, str]:
        w = str(self.work)
        return {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": w, "LANG": "C.UTF-8",
            "ANSIBLE_HOME": f"{w}/home", "ANSIBLE_LOCAL_TEMP": f"{w}/tmp",
            "ANSIBLE_SSH_CONTROL_PATH_DIR": f"{w}/cp", "ANSIBLE_RETRY_FILES_ENABLED": "false",
            "ANSIBLE_CALLBACK_PLUGINS": str(HERE / "callback_plugins"), "ANSIBLE_STDOUT_CALLBACK": "ops_summary",
            "ANSIBLE_HOST_KEY_CHECKING": "true", "ANSIBLE_PRIVATE_KEY_FILE": str(self.key),
            "ANSIBLE_SSH_ARGS": (f"-o UserKnownHostsFile={self.known_hosts} -o StrictHostKeyChecking=yes "
                                 "-o IdentitiesOnly=yes -o ControlMaster=auto -o ControlPersist=30s"),
            "ANSIBLE_TIMEOUT": "15", "ANSIBLE_NOCOLOR": "1", "ANSIBLE_DEPRECATION_WARNINGS": "false",
            "PYTHONWARNINGS": "ignore",
        }

    async def run(self, name: str, check: bool) -> PlaybookResult:
        if name not in PLAYBOOKS:
            return PlaybookResult(name, check, False, False, f"playbook {name!r} is not on the allow list")
        cmd = ["ansible-playbook", "-i", str(self.work / "inventory.ini"), str(PLAYBOOK_DIR / f"{name}.yml")]
        if check:
            cmd.append("--check")
        proc = await asyncio.create_subprocess_exec(*cmd, env=self.env(), stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), TIMEOUT_S)
        except asyncio.TimeoutError:
            proc.kill()
            return PlaybookResult(name, check, False, False, f"timed out after {TIMEOUT_S} s")
        res = summarize(name, check, proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace"))
        log.info("playbook %s check=%s ok=%s changed=%s", name, check, res.ok, res.changed)
        return res


class AnsibleActivities:
    def __init__(self, runner: Runner) -> None:
        self.runner = runner

    @activity.defn(name="run_playbook")
    async def run_playbook(self, name: str, check: bool) -> PlaybookResult:
        # A playbook that changes the host never runs from a read-only caller: the workflow passes
        # check=False only after approval (triage/workflows.py _host_action).
        return await self.runner.run(name, check)


@workflow.defn
class OpsCheckWorkflow:
    """Read-only check for the MCP server's host_health tool: one health playbook, nothing else."""

    @workflow.run
    async def run(self, name: str) -> PlaybookResult:
        if PLAYBOOKS.get(name, True):
            return PlaybookResult(name, True, False, False, f"{name!r} is not a read-only playbook")
        return await workflow.execute_activity("run_playbook", args=[name, True], result_type=PlaybookResult,
                                               schedule_to_close_timeout=timedelta(minutes=3),
                                               retry_policy=RetryPolicy(maximum_attempts=2))


async def main() -> None:
    from temporalio.client import Client
    from temporalio.contrib.opentelemetry import TracingInterceptor
    from temporalio.worker import Worker

    from rag.codec import codec_from_env, data_converter
    from rag.telemetry import setup_logging, setup_otel
    from rag.temporal_tls import tls_config
    from triage import ANSIBLE_QUEUE

    setup_logging()
    setup_otel("ops-ansible", with_metrics=False)
    host, user = os.environ["ANSIBLE_TARGET_HOST"], os.environ["ANSIBLE_TARGET_USER"]
    runner = Runner(host, user, workdir=Path("/tmp/ops-ansible"))
    client = await Client.connect(os.environ.get("TEMPORAL_ADDRESS", "localhost:7233"),
                                  namespace=os.environ.get("TEMPORAL_NAMESPACE", "default"),
                                  tls=tls_config() or False, interceptors=[TracingInterceptor()],
                                  data_converter=data_converter(codec_from_env()))
    acts = AnsibleActivities(runner)
    worker = Worker(client, task_queue=ANSIBLE_QUEUE, workflows=[OpsCheckWorkflow],
                    activities=[acts.run_playbook], max_concurrent_activities=1)
    log.info("ops-ansible worker on %s (playbooks: %s)", ANSIBLE_QUEUE, ", ".join(PLAYBOOKS))
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
