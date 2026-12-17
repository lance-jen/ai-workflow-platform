"""Stdout callback for ops/ansible.py: one JSON line with each task's status and clipped output,
so the worker parses results instead of scraping Ansible's human-readable log."""
from __future__ import annotations

import json

from ansible.plugins.callback import CallbackBase

MAX_OUT = 1500


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "stdout"
    CALLBACK_NAME = "ops_summary"

    def __init__(self) -> None:
        super().__init__()
        self.tasks: list[dict] = []

    def _add(self, result, status: str) -> None:
        r = getattr(result, "result", None) or getattr(result, "_result", {}) or {}
        task = getattr(result, "task", None) or getattr(result, "_task", None)
        out = r.get("stdout") or r.get("content") or r.get("msg") or ""
        self.tasks.append({"task": task.get_name() if task else "?", "status": status,
                           "changed": bool(r.get("changed")), "output": str(out)[:MAX_OUT]})

    def v2_runner_on_ok(self, result) -> None:
        self._add(result, "ok")

    def v2_runner_on_failed(self, result, ignore_errors: bool = False) -> None:
        self._add(result, "ignored" if ignore_errors else "failed")

    def v2_runner_on_unreachable(self, result) -> None:
        self._add(result, "unreachable")

    def v2_runner_on_skipped(self, result) -> None:
        self._add(result, "skipped")

    def v2_playbook_on_stats(self, stats) -> None:
        self._display.display(json.dumps({"tasks": self.tasks}))
