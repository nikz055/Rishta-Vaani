"""Disk cache of API responses, so repeating a request costs nothing.

Each entry keeps the latency of the original call, so timing reports stay
honest when they are re-run from cache.
"""

import hashlib
import json
from pathlib import Path


def make_key(product: str, params: dict, payload: bytes | None = None) -> str:
    h = hashlib.sha256()
    h.update(product.encode())
    h.update(json.dumps(params, sort_keys=True, ensure_ascii=False).encode())
    if payload is not None:
        h.update(hashlib.sha256(payload).digest())
    return h.hexdigest()


class Cache:
    def __init__(self, directory: Path, enabled: bool = True):
        self.dir = directory
        self.enabled = enabled

    def _path(self, key: str) -> Path:
        return self.dir / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict | None:
        if not self.enabled:
            return None
        p = self._path(key)
        if not p.exists():
            return None
        return json.loads(p.read_text(encoding="utf-8"))

    def put(self, key: str, entry: dict) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
