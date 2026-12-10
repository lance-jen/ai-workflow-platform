from pathlib import Path

from rag.temporal_tls import tls_config


def _files(d: Path) -> None:
    for n, body in {"ca.crt": b"CA", "tls.crt": b"CERT", "tls.key": b"KEY"}.items():
        (d / n).write_bytes(body)


def test_reads_default_dir(tmp_path, monkeypatch):
    for v in ("TEMPORAL_TLS_SERVER_CA_CERT_PATH", "TEMPORAL_TLS_CLIENT_CERT_PATH",
              "TEMPORAL_TLS_CLIENT_KEY_PATH", "TEMPORAL_TLS_SERVER_NAME"):
        monkeypatch.delenv(v, raising=False)
    _files(tmp_path)
    t = tls_config(tmp_path)
    assert (t.server_root_ca_cert, t.client_cert, t.client_private_key) == (b"CA", b"CERT", b"KEY")
    assert t.domain is None


def test_env_overrides_and_server_name(tmp_path, monkeypatch):
    _files(tmp_path)
    monkeypatch.setenv("TEMPORAL_TLS_SERVER_CA_CERT_PATH", str(tmp_path / "ca.crt"))
    monkeypatch.setenv("TEMPORAL_TLS_CLIENT_CERT_PATH", str(tmp_path / "tls.crt"))
    monkeypatch.setenv("TEMPORAL_TLS_CLIENT_KEY_PATH", str(tmp_path / "tls.key"))
    monkeypatch.setenv("TEMPORAL_TLS_SERVER_NAME", "temporal-frontend.temporal.svc")
    t = tls_config(default_dir=None)
    assert t.client_cert == b"CERT" and t.domain == "temporal-frontend.temporal.svc"


def test_no_ca_means_plaintext(tmp_path, monkeypatch):
    monkeypatch.delenv("TEMPORAL_TLS_SERVER_CA_CERT_PATH", raising=False)
    assert tls_config(tmp_path) is None
    assert tls_config(default_dir=None) is None
