"""Pair a spoke with a hub using a short-lived, single-use code."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import tempfile
import threading
import time
import zipfile
from collections import deque
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from alembic.script import ScriptDirectory

from backend import models
from backend.sync import key_store, service
from backend.sync.clock import new_uuid7
from backend.sync.identity import configured_node_id
from backend.sync.worker import SPOKE_PLACEHOLDER_URL, peer_url_is_allowed


CODE_LIFETIME_SECONDS = 600
KEY_HEADER = "X-Pairing-Key"
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_LENGTH = 12
_MAX_FAILURES_PER_MINUTE = 10
_lock = threading.Lock()
# In memory only: the hub runs as a single process, and a restart just voids open codes.
_codes: dict[str, float] = {}
_failures: deque[float] = deque()


class PairingError(RuntimeError):
    pass


class TooManyAttempts(PairingError):
    pass


def _digest(code: str) -> str:
    normalized = "".join(char for char in code.upper() if char.isalnum())
    return hashlib.sha256(normalized.encode()).hexdigest()


def create_code() -> tuple[str, datetime]:
    code = "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_LENGTH))
    with _lock:
        now = time.monotonic()
        for digest, expires in list(_codes.items()):
            if expires <= now:
                del _codes[digest]
        _codes[_digest(code)] = now + CODE_LIFETIME_SECONDS
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=CODE_LIFETIME_SECONDS)
    return "-".join(code[i:i + 4] for i in range(0, _CODE_LENGTH, 4)), expires_at


def consume_code(code: str) -> None:
    with _lock:
        now = time.monotonic()
        while _failures and _failures[0] <= now - 60:
            _failures.popleft()
        if len(_failures) >= _MAX_FAILURES_PER_MINUTE:
            raise TooManyAttempts("Zu viele Fehlversuche; bitte eine Minute warten")
        if _codes.pop(_digest(code), 0) <= now:
            _failures.append(now)
            raise PairingError("Kopplungscode ist ungültig oder abgelaufen")


def _require_known_revision(database: bytes, temp_dir: Path) -> None:
    """Refuse a newer hub before restoring a database this app could not migrate."""
    path = temp_dir / "revision.sqlite3"
    path.write_bytes(database)
    with closing(sqlite3.connect(path)) as connection:
        try:
            row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        except sqlite3.OperationalError:
            return
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic"))
    if row and row[0] not in {script.revision for script in scripts.walk_revisions()}:
        raise PairingError("Der Hub ist neuer als diese Instanz; bitte zuerst die App aktualisieren")


def register_spoke(db, spoke_id: str, code: str, schema_version: int) -> tuple[bytes, str]:
    """Hub side: check the code, create a shared key, register the peer and export a snapshot."""
    from backend.operations import export_snapshot

    consume_code(code)
    if schema_version != service.SCHEMA_VERSION:
        raise PairingError("Hub und Spoke verwenden unterschiedliche Versionen")
    local_id = service.get_local_node_id(db)
    if local_id == "unconfigured":
        raise PairingError("Dem Hub fehlt die Node-Identität")
    if spoke_id == local_id:
        raise PairingError("Hub und Spoke dürfen nicht dieselbe Node-ID haben")
    reference = key_store.reference_for(spoke_id)
    peer = db.get(models.SyncPeer, spoke_id)
    if peer is not None and peer.credentials_reference != reference:
        raise PairingError("Diese Node-ID ist bereits als manueller Peer eingetragen")

    with tempfile.TemporaryDirectory() as temp_dir:
        output = Path(temp_dir) / "snapshot.zip"
        export_snapshot(output, strip_private_data=True)
        snapshot = output.read_bytes()
        with zipfile.ZipFile(output) as archive:
            cursor_position = json.loads(archive.read("manifest.json"))["change_cursor"]

    key = secrets.token_urlsafe(48)
    key_store.save(reference, key)
    if peer is None:
        peer = models.SyncPeer(peer_id=spoke_id, credentials_reference=reference)
        db.add(peer)
    peer.url = SPOKE_PLACEHOLDER_URL
    peer.active = True
    cursor = db.get(models.SyncCursor, spoke_id)
    if cursor is None:
        cursor = models.SyncCursor(peer_id=spoke_id)
        db.add(cursor)
    cursor.last_sent = cursor_position
    cursor.last_received = 0
    db.commit()
    return snapshot, key


def pair_with_hub(hub_url: str, code: str) -> str:
    """Register with the hub and restore its snapshot into the empty local database."""
    from backend.operations import _sqlite_path, prepare_database_directory, restore_snapshot

    base = hub_url.strip().rstrip("/")
    if "://" not in base:
        base = f"https://{base}"
    if not peer_url_is_allowed(base):
        raise PairingError("Die Hub-Adresse muss HTTPS verwenden")
    prepare_database_directory()
    database = _sqlite_path()
    if database.exists():
        raise PairingError("Koppeln ist nur mit einer leeren Datenbank möglich")

    node_id = configured_node_id() or new_uuid7()
    candidates = [base] if base.endswith("/api") else [f"{base}/api", base]
    request = {"code": code, "node_id": node_id, "schema_version": service.SCHEMA_VERSION}
    try:
        with httpx.Client(timeout=httpx.Timeout(10, read=120)) as client:
            for url in candidates:
                response = client.post(f"{url}/sync/pair", json=request)
                if response.status_code not in {404, 405}:
                    break
    except httpx.HTTPError as exc:
        raise PairingError(f"Hub ist nicht erreichbar: {exc}") from exc
    if response.status_code != 200:
        try:
            detail = response.json()["detail"]
        except (ValueError, KeyError, TypeError):
            detail = f"HTTP {response.status_code}"
        raise PairingError(f"Hub lehnt die Kopplung ab: {detail}")
    key = response.headers.get(KEY_HEADER)
    if not key:
        raise PairingError("Unter dieser Adresse antwortet kein kompatibler Hub")

    with tempfile.TemporaryDirectory(dir=database.parent) as temp_dir:
        snapshot = Path(temp_dir) / "snapshot.zip"
        snapshot.write_bytes(response.content)
        with zipfile.ZipFile(snapshot) as archive:
            hub_id = json.loads(archive.read("manifest.json"))["source_node_id"]
            _require_known_revision(archive.read("database.sqlite3"), Path(temp_dir))
        reference = key_store.reference_for(hub_id)
        key_store.save(reference, key)
        restore_snapshot(snapshot, url, reference, node_id=node_id)
    return hub_id
