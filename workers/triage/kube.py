"""A small Kubernetes API client over httpx: just the calls the agent makes.

The ServiceAccount token is a projected volume (1 hour, rotated by the kubelet), so it is read
from disk on every request instead of once at start-up. No kubeconfig, no exec plugins.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx

SA_DIR = Path(os.environ.get("KUBE_SA_DIR", "/var/run/secrets/kube-api"))


class KubeError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"{status}: {message}")
        self.status = status


class Kube:
    def __init__(self, base_url: str = "https://kubernetes.default.svc", sa_dir: Path = SA_DIR,
                 client: httpx.AsyncClient | None = None) -> None:
        self.sa_dir = sa_dir
        self.http = client or httpx.AsyncClient(
            base_url=base_url, verify=str(sa_dir / "ca.crt"), timeout=httpx.Timeout(20, connect=5))

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        token = (self.sa_dir / "token").read_text().strip()
        return {"Authorization": f"Bearer {token}", **(extra or {})}

    async def _req(self, method: str, path: str, **kw: Any) -> httpx.Response:
        r = await self.http.request(method, path, headers=self._headers(kw.pop("headers", None)), **kw)
        if r.status_code >= 400:
            try:
                msg = r.json().get("message", r.text)
            except ValueError:
                msg = r.text
            raise KubeError(r.status_code, msg[:300])
        return r

    async def get(self, path: str, **params: Any) -> dict:
        return (await self._req("GET", path, params=params or None)).json()

    async def text(self, path: str, **params: Any) -> str:
        return (await self._req("GET", path, params=params or None)).text

    async def patch(self, path: str, body: dict, kind: str = "strategic-merge-patch+json") -> dict:
        return (await self._req("PATCH", path, json=body,
                                headers={"Content-Type": f"application/{kind}"})).json()

    async def delete(self, path: str) -> dict:
        return (await self._req("DELETE", path)).json()
