from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import httpx
import jwt
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from backend import models, schemas
from backend.sync import peer_auth, service, worker
from backend.sync.outbox import including_deleted


def lock_sync_snapshot(db: Session) -> None:
    if db.get_bind().dialect.name != "sqlite":
        raise HTTPException(status_code=503, detail="Magic-Link-Delegation benötigt derzeit SQLite.")
    try:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    except OperationalError as exc:
        raise HTTPException(status_code=503, detail="Magic-Link-Abgleich ist derzeit blockiert.") from exc


def hub_peer(db: Session) -> models.SyncPeer | None:
    identity = db.scalar(select(models.NodeIdentity).order_by(models.NodeIdentity.id).limit(1))
    configured = os.getenv("MAGIC_LINK_HUB_NODE_ID", "").strip()
    try:
        configured_id = str(UUID(configured)) if configured else None
        stored_id = str(UUID(identity.hub_node_id)) if identity and identity.hub_node_id else None
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="Magic-Link-Hub-ID ist ungültig.") from exc
    if configured_id and stored_id and configured_id != stored_id:
        raise HTTPException(status_code=503, detail="Die konfigurierte Hub-ID stimmt nicht mit dem Snapshot überein.")
    hub_id = stored_id or configured_id
    if not hub_id:
        has_peers = db.scalar(select(func.count()).select_from(models.SyncPeer)) or 0
        if has_peers and not os.getenv("MAGIC_LINK_ALLOWED_SPOKES", "").strip():
            raise HTTPException(
                status_code=503,
                detail="Magic-Link-Hub ist nicht konfiguriert; bitte die Hub-Knoten-ID festlegen.",
            )
        return None
    if identity and hub_id == identity.node_id:
        return None
    peer = db.get(models.SyncPeer, hub_id)
    if peer is None or not peer.active or not worker.peer_url_is_allowed(peer.url):
        raise HTTPException(status_code=503, detail="Der konfigurierte Magic-Link-Hub ist nicht verfügbar.")
    return peer


def _uuid(db: Session, model, item_id: int) -> str:
    obj = db.get(model, item_id)
    if obj is None or obj.deleted_at is not None:
        raise HTTPException(status_code=409, detail="Eine Freigabe ist auf dem Spoke nicht mehr verfügbar.")
    return obj.uuid


def _local_id(db: Session, model, item_uuid: str) -> int:
    with including_deleted(db):
        obj = db.scalar(select(model).where(model.uuid == item_uuid))
    if obj is None:
        raise HTTPException(status_code=409, detail="Magic-Link-Daten fehlen auf dem Spoke; bitte synchronisieren.")
    return obj.id


def create_payload(db: Session, payload: schemas.MagicLinkCreate) -> dict:
    return {
        "recipient_name": payload.recipient_name,
        "recipient_email": str(payload.recipient_email) if payload.recipient_email else None,
        "recipient_comment": payload.recipient_comment,
        "expires_in": payload.expires_in,
        "expires_at": payload.expires_at,
        "song_uuids": [_uuid(db, models.Song, value) for value in payload.song_ids],
        "score_uuids": [_uuid(db, models.Score, value) for value in payload.score_ids],
        "collections": [
            {
                "collection_uuid": _uuid(db, models.Collection, item.collection_id),
                "all_instruments": item.all_instruments,
                "group_uuids": [_uuid(db, models.Group, value) for value in item.group_ids],
                "instrument_uuids": [_uuid(db, models.Instrument, value) for value in item.instrument_ids],
            }
            for item in payload.collections
        ],
    }


def localize_link(db: Session, link: dict) -> dict:
    link["song_ids"] = [_local_id(db, models.Song, value) for value in link.pop("song_uuids")]
    link["score_ids"] = [_local_id(db, models.Score, value) for value in link.pop("score_uuids")]
    collections = []
    for share in link["collections"]:
        collections.append({
            "collection_id": _local_id(db, models.Collection, share["collection_uuid"]),
            "all_instruments": share["all_instruments"],
            "group_ids": [_local_id(db, models.Group, value) for value in share["group_uuids"]],
            "instrument_ids": [
                _local_id(db, models.Instrument, value) for value in share["instrument_uuids"]
            ],
        })
    link["collections"] = collections
    link["collection_ids"] = [share["collection_id"] for share in collections]
    return link


def delegate(
    db: Session,
    current: dict,
    peer: models.SyncPeer,
    action: str,
    payload: dict | schemas.MagicLinkCreate,
) -> dict:
    peer_id = peer.peer_id
    peer_url = peer.url
    try:
        node_id = worker._local_node_id()
        timeout = httpx.Timeout(connect=10, read=120, write=120, pool=10)
        with httpx.Client(timeout=timeout, transport=httpx.HTTPTransport(retries=0)) as client:
            worker.sync_peer_once(client, peer, node_id)
            db.expire_all()
            lock_sync_snapshot(db)
            cursor = db.get(models.SyncCursor, peer_id)
            pending = db.scalar(select(func.count()).select_from(models.ChangeLog).where(
                models.ChangeLog.seq > cursor.last_sent
            )) if cursor else 1
            conflicts = db.scalar(select(func.count()).select_from(models.SyncConflict).where(
                models.SyncConflict.status == "open"
            ))
            user = db.get(models.User, current["user_id"])
            if not cursor or not cursor.last_success_at or pending or conflicts or user is None:
                raise HTTPException(status_code=409, detail="Abgleich mit dem Hub unvollständig oder Konflikte offen.")
            if user.deleted_at is not None or user.status != "active" or user.user_group not in {"editor", "admin"}:
                raise HTTPException(status_code=403, detail="Benutzer darf keine Magic-Links verwalten.")
            body = create_payload(db, payload) if isinstance(payload, schemas.MagicLinkCreate) else payload
            encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            now = datetime.now(timezone.utc)
            _key_id, secret = peer_auth.signing_key(peer.credentials_reference)
            delegation = jwt.encode({
                "typ": "magic-link-delegation",
                "iss": node_id,
                "sub": user.uuid,
                "aud": peer_id,
                "iat": now,
                "exp": now + timedelta(minutes=5),
                "jti": str(uuid4()),
                "hub_id": peer_id,
                "spoke_id": node_id,
                "action": action,
                "payload_hash": hashlib.sha256(encoded).hexdigest(),
            }, secret, algorithm="HS256")
            response = client.post(
                f"{peer_url.rstrip('/')}/sync/magic-links/delegate",
                headers=worker._headers(peer, node_id),
                json={
                    "delegation": delegation,
                    "action": action,
                    "payload": body,
                    "spoke_push_cursor": cursor.last_sent,
                    "spoke_pull_cursor": cursor.last_received,
                    "spoke_last_success_at": cursor.last_success_at.isoformat(),
                },
            )
            if not response.is_success:
                try:
                    detail = response.json().get("detail")
                except ValueError:
                    detail = None
                if isinstance(detail, dict):
                    detail = detail.get("detail")
                raise HTTPException(
                    status_code=response.status_code,
                    detail=detail if isinstance(detail, str) else "Magic-Link-Verwaltung am Hub fehlgeschlagen.",
                )
            return response.json()
    except (httpx.HTTPError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Magic-Link-Hub oder Synchronisation nicht erreichbar.") from exc
