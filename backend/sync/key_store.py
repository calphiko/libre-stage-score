"""Shared keys created by spoke pairing, kept outside the database and its snapshots."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import uuid
from pathlib import Path

from backend.paths import data_root


PREFIX = "PAIRED_"
_lock = threading.Lock()


def reference_for(node_id: str) -> str:
    return f"{PREFIX}{uuid.UUID(node_id).hex}"


def _path() -> Path:
    return data_root() / "backend" / "db" / "peer-keys.json"


def _read() -> dict[str, str]:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _write(keys: dict[str, str]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        json.dump(keys, handle)
    os.replace(handle.name, path)


def get(reference: str) -> str | None:
    if not reference.startswith(PREFIX):
        return None
    return _read().get(reference)


def save(reference: str, secret: str) -> None:
    with _lock:
        _write({**_read(), reference: secret})


def delete(reference: str) -> None:
    with _lock:
        keys = _read()
        if keys.pop(reference, None) is not None:
            _write(keys)
