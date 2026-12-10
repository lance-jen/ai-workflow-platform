"""Payload encryption for everything this platform stores in Temporal (docs/security.md, "Temporal").

Workflow inputs, results and activity arguments (questions, note text, answers) are encrypted
with AES-256-GCM before they leave the client or worker, so the Temporal server, its database
and anyone reading history see only ciphertext. Workers and trusted clients decrypt; the Web UI
decrypts through the codec server (rag.codec_server).

Keys: TEMPORAL_PAYLOAD_KEYS="<id>:<base64 32 bytes>[,<id>:<key>...]". The first key encrypts;
every listed key can decrypt, so a new key is rotated in by putting it first and the old one
is removed once no open workflow history still needs it.
"""
from __future__ import annotations

import base64
import os
from collections.abc import Sequence
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from temporalio.api.common.v1 import Payload
from temporalio.converter import PayloadCodec

ENCODING = b"binary/encrypted"
KEY_ID = "encryption-key-id"
LOCAL_KEYS = Path("~/.config/aiops-ca/temporal/payload-keys").expanduser()


def parse_keys(spec: str) -> dict[str, bytes]:
    keys: dict[str, bytes] = {}
    for item in (s.strip() for s in spec.split(",")):
        if not item:
            continue
        kid, _, b64 = item.partition(":")
        key = base64.b64decode(b64)
        if not kid or len(key) != 32:
            raise ValueError(f"payload key {kid or '?'!r} must be '<id>:<base64 of 32 bytes>'")
        keys[kid] = key
    return keys


class EncryptionCodec(PayloadCodec):
    def __init__(self, keys: dict[str, bytes]) -> None:
        if not keys:
            raise ValueError("no payload keys")
        self._keys = {kid: AESGCM(k) for kid, k in keys.items()}
        self._active = next(iter(keys))

    @property
    def active_key_id(self) -> str:
        return self._active

    async def encode(self, payloads: Sequence[Payload]) -> list[Payload]:
        return [self._encrypt(p) for p in payloads]

    async def decode(self, payloads: Sequence[Payload]) -> list[Payload]:
        return [self._decrypt(p) for p in payloads]

    def _encrypt(self, p: Payload) -> Payload:
        nonce = os.urandom(12)
        kid = self._active.encode()
        # The key id is bound as associated data: swapping it in metadata breaks decryption.
        sealed = self._keys[self._active].encrypt(nonce, p.SerializeToString(), kid)
        return Payload(metadata={"encoding": ENCODING, KEY_ID: kid}, data=nonce + sealed)

    def _decrypt(self, p: Payload) -> Payload:
        if p.metadata.get("encoding") != ENCODING:
            return p  # written before encryption was enabled
        kid = p.metadata.get(KEY_ID, b"").decode()
        if kid not in self._keys:
            raise ValueError(f"unknown payload key id {kid!r}")
        plain = self._keys[kid].decrypt(p.data[:12], p.data[12:], kid.encode())
        out = Payload()
        out.ParseFromString(plain)
        return out


def codec_from_env(local_file: Path | None = LOCAL_KEYS) -> EncryptionCodec | None:
    """Codec from TEMPORAL_PAYLOAD_KEYS, else from local_file (written by
    scripts/temporal-client-cert.sh). None when neither is set: payloads stay plaintext."""
    spec = os.environ.get("TEMPORAL_PAYLOAD_KEYS", "")
    if not spec and local_file is not None and local_file.exists():
        spec = local_file.read_text()
    return EncryptionCodec(parse_keys(spec)) if spec.strip() else None


def data_converter(codec: PayloadCodec | None):
    import dataclasses

    import temporalio.converter

    if codec is None:
        return temporalio.converter.DataConverter.default
    return dataclasses.replace(temporalio.converter.DataConverter.default, payload_codec=codec)
