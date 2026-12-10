import base64
import json

import pytest
from google.protobuf import json_format
from temporalio.api.common.v1 import Payload, Payloads
from temporalio.converter import DataConverter

from rag.codec import ENCODING, EncryptionCodec, codec_from_env, data_converter, parse_keys
from rag.codec_server import transform

K1 = base64.b64encode(b"\x01" * 32).decode()
K2 = base64.b64encode(b"\x02" * 32).decode()


def plain(text: str) -> Payload:
    return Payload(metadata={"encoding": b"json/plain"}, data=json.dumps(text).encode())


async def test_roundtrip_hides_plaintext():
    codec = EncryptionCodec(parse_keys(f"k1:{K1}"))
    [enc] = await codec.encode([plain("etcd 要怎麼備份？")])
    assert enc.metadata["encoding"] == ENCODING and enc.metadata["encryption-key-id"] == b"k1"
    assert "etcd".encode() not in enc.data
    [dec] = await codec.decode([enc])
    assert dec == plain("etcd 要怎麼備份？")


async def test_rotation_old_key_still_decrypts():
    old = EncryptionCodec(parse_keys(f"k1:{K1}"))
    [enc] = await old.encode([plain("x")])
    new = EncryptionCodec(parse_keys(f"k2:{K2},k1:{K1}"))
    assert new.active_key_id == "k2"
    assert (await new.decode([enc]))[0] == plain("x")
    [enc2] = await new.encode([plain("y")])
    with pytest.raises(ValueError, match="unknown payload key"):
        await old.decode([enc2])


async def test_tampered_key_id_fails():
    codec = EncryptionCodec(parse_keys(f"k1:{K1},k2:{K1}"))
    [enc] = await codec.encode([plain("x")])
    enc.metadata["encryption-key-id"] = b"k2"   # same key bytes, different associated data
    with pytest.raises(Exception):
        await codec.decode([enc])


async def test_plaintext_history_passes_through():
    codec = EncryptionCodec(parse_keys(f"k1:{K1}"))
    assert (await codec.decode([plain("old")]))[0] == plain("old")


def test_bad_key_rejected():
    with pytest.raises(ValueError):
        parse_keys("k1:" + base64.b64encode(b"short").decode())


def test_env_and_file(tmp_path, monkeypatch):
    monkeypatch.delenv("TEMPORAL_PAYLOAD_KEYS", raising=False)
    assert codec_from_env(tmp_path / "missing") is None
    f = tmp_path / "keys"
    f.write_text(f"k1:{K1}\n")
    assert codec_from_env(f).active_key_id == "k1"
    monkeypatch.setenv("TEMPORAL_PAYLOAD_KEYS", f"k2:{K2}")
    assert codec_from_env(f).active_key_id == "k2"
    assert data_converter(None) is DataConverter.default


def test_codec_server_decode_matches():
    import asyncio

    codec = EncryptionCodec(parse_keys(f"k1:{K1}"))
    enc = asyncio.run(codec.encode([plain("hello")]))
    body = json_format.MessageToJson(Payloads(payloads=enc)).encode()
    out = json_format.Parse(transform(codec, "/decode", body), Payloads())
    assert list(out.payloads) == [plain("hello")]


def test_codec_server_http_query_string_and_cors():
    import asyncio
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    from rag.codec_server import ALLOWED_ORIGIN, make_handler

    codec = EncryptionCodec(parse_keys(f"k1:{K1}"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(codec))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        enc = asyncio.run(codec.encode([plain("hi")]))
        req = urllib.request.Request(
            f"http://127.0.0.1:{srv.server_port}/decode?preserveStorageRefs=true",
            data=json_format.MessageToJson(Payloads(payloads=enc)).encode(),
            headers={"Origin": ALLOWED_ORIGIN, "Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            assert r.headers["Access-Control-Allow-Origin"] == ALLOWED_ORIGIN
            out = json_format.Parse(r.read(), Payloads())
        assert list(out.payloads) == [plain("hi")]
    finally:
        srv.shutdown()
