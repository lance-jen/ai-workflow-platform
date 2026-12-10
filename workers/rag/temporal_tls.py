"""mTLS settings for connecting to the Temporal frontend (docs/security.md, "Temporal").

The frontend only accepts clients with a certificate from the cluster's Temporal CA. Paths use
the same environment variables as the `temporal` CLI, so one `source scripts/temporal-env.sh`
configures both. In the cluster the worker mounts its cert-manager secret at these paths.
"""
from __future__ import annotations

import os
from pathlib import Path

from temporalio.service import TLSConfig

LOCAL_DIR = Path("~/.config/aiops-ca/temporal").expanduser()


def tls_config(default_dir: Path | None = LOCAL_DIR) -> TLSConfig | None:
    """TLSConfig from TEMPORAL_TLS_* paths, falling back to default_dir/{ca.crt,tls.crt,tls.key}.

    Returns None when no CA is configured or found (plaintext, for a local dev server).
    """
    def path(env: str, name: str) -> Path | None:
        if os.environ.get(env):
            return Path(os.environ[env]).expanduser()
        return default_dir / name if default_dir else None

    ca = path("TEMPORAL_TLS_SERVER_CA_CERT_PATH", "ca.crt")
    if ca is None or not ca.exists():
        return None
    cert = path("TEMPORAL_TLS_CLIENT_CERT_PATH", "tls.crt")
    key = path("TEMPORAL_TLS_CLIENT_KEY_PATH", "tls.key")
    return TLSConfig(
        server_root_ca_cert=ca.read_bytes(),
        client_cert=cert.read_bytes() if cert and cert.exists() else None,
        client_private_key=key.read_bytes() if key and key.exists() else None,
        domain=os.environ.get("TEMPORAL_TLS_SERVER_NAME") or None,
    )
