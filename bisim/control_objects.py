"""Encrypted, resumable objects stored by tenant and digest."""

from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
from pathlib import Path

from .repo_store import Denied, require, uid

CHUNK = 256 * 1024
OBJECT_LIMIT = 64 * 1024 * 1024


class Objects:
    """Each tenant has its own key. A chunk is bound to its tenant, digest and position."""

    def __init__(self, root, keys):
        self.root = Path(root).resolve()
        self.keys = {tenant: base64.b64decode(key, validate=True) for tenant, key in keys.items()}
        require(all(len(k) == 32 for k in self.keys.values()), "invalid_key")

    def path(self, tenant, name):
        require(
            tenant in self.keys and re.fullmatch("[0-9a-f]{64}", str(name)), "artifact_unavailable"
        )
        return self.root / tenant / name

    def _cipher(self, tenant):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        return AESGCM(self.keys[tenant])

    def write(self, tenant, name, number, data):
        folder = self.path(tenant, name)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        nonce = os.urandom(12)
        bound = f"{tenant}|{name}|{number}".encode()
        temp = folder / (uid() + ".part")
        temp.write_bytes(nonce + self._cipher(tenant).encrypt(nonce, data, bound))
        temp.replace(folder / str(number))

    def present(self, tenant, name, chunks):
        folder = self.path(tenant, name)
        return [n for n in range(chunks) if (folder / str(n)).is_file()]

    def read_chunk(self, tenant, name, number):
        from cryptography.exceptions import InvalidTag

        try:
            raw = (self.path(tenant, name) / str(number)).read_bytes()
            bound = f"{tenant}|{name}|{number}".encode()
            return self._cipher(tenant).decrypt(raw[:12], raw[12:], bound)
        except OSError:
            raise Denied("artifact_unavailable") from None
        except (InvalidTag, ValueError):
            raise Denied("artifact_changed") from None

    def read(self, tenant, name, chunks):
        data = b"".join(self.read_chunk(tenant, name, n) for n in range(chunks))
        require(hashlib.sha256(data).hexdigest() == name, "artifact_changed")
        return data

    def delete(self, tenant, name):
        folder = self.path(tenant, name)
        if folder.exists():
            shutil.rmtree(folder)


class Transfers:
    """Resumable transfers over offer, chunk and fetch. Shared with the HTTP client."""

    def put(self, token, fence, kind, data, *, stop_after=None):
        name = hashlib.sha256(data).hexdigest()
        missing = self.offer(token, fence, kind, name, len(data))["missing"]
        for number in missing[:stop_after]:
            part = data[number * CHUNK : (number + 1) * CHUNK]
            self.chunk(token, fence, name, number, part)
        return {"digest": name, "missing": [] if stop_after is None else missing[stop_after:]}

    def get(self, token, fence, name):
        first = self.fetch(token, fence, name, 0)
        parts = [first["data"]]
        parts += [self.fetch(token, fence, name, n)["data"] for n in range(1, first["chunks"])]
        data = b"".join(parts)
        require(hashlib.sha256(data).hexdigest() == name, "artifact_changed")
        return data
