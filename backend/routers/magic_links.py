import hashlib
import logging
import os
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse
from jwt.exceptions import InvalidTokenError as JWTError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend import auth, models, schemas
from backend.paths import data_root
from backend.sync import service as sync_service
from backend.sync import worker as sync_worker
from backend.sync import magic_link_client
from backend.utils import mailer


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/magic-links", tags=["magic-links"])

MAGIC_LINK_SECRET_KEY = os.getenv("MAGIC_LINK_SECRET_KEY")
if MAGIC_LINK_SECRET_KEY and len(MAGIC_LINK_SECRET_KEY.encode("utf-8")) < 32:
    raise RuntimeError("MAGIC_LINK_SECRET_KEY must contain at least 32 bytes")
ALGORITHM = "HS256"


def _signing_key() -> str:
    if not MAGIC_LINK_SECRET_KEY:
        raise HTTPException(status_code=503, detail="Magic-Link-Signaturschlüssel ist nicht konfiguriert.")
    return MAGIC_LINK_SECRET_KEY


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _active(db: Session, model, obj_id: int):
    return db.query(model).filter(model.id == obj_id, model.deleted_at.is_(None)).first()


def _expiry(payload: schemas.MagicLinkCreate) -> datetime:
    now = _utc_now()
    timezone_name = os.getenv("MAGIC_LINK_TIMEZONE", "UTC")
    try:
        local_tz = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise HTTPException(status_code=503, detail="Magic-link timezone is not configured") from exc
    local_now = now.astimezone(local_tz)
    if payload.expires_at:
        try:
            chosen = date.fromisoformat(payload.expires_at)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid expiry date") from exc
        today = local_now.date()
        if chosen <= today or (chosen - today).days > 365:
            raise HTTPException(status_code=422, detail="Expiry must be in the future and within 365 days")
        local_end = datetime.combine(chosen, time.max, tzinfo=local_tz)
        return local_end.astimezone(timezone.utc)

    option = payload.expires_in or "1_month"
    if option in {"1_week", "week", "7_days"}:
        return now + timedelta(days=7)
    if option in {"2_weeks", "14_days"}:
        return now + timedelta(days=14)
    if option == "1_year":
        return now + timedelta(days=365)
    if option in {"1_month", "month"}:
        if local_now.month == 12:
            target_year, target_month = local_now.year + 1, 1
        else:
            target_year, target_month = local_now.year, local_now.month + 1
        import calendar
        target_day = min(local_now.day, calendar.monthrange(target_year, target_month)[1])
        target_local = local_now.replace(
            year=target_year,
            month=target_month,
            day=target_day,
        )
        return target_local.astimezone(timezone.utc)
    raise HTTPException(status_code=422, detail="expires_in must be 1_week, 2_weeks, 1_month, 1_year or expires_at")


def _public_link(token: str) -> str:
    base = os.getenv("PUBLIC_HUB_FRONTEND_URL")
    if not base:
        raise HTTPException(status_code=503, detail="Public Hub frontend URL is not configured")
    parsed = urlparse(base)
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or (parsed.scheme != "https" and not (
            parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        ))
    ):
        raise HTTPException(status_code=503, detail="Public Hub frontend URL must use HTTPS")
    return f"{base.rstrip('/')}/magic#{token}"


def _require_manager(request: Request, db: Session) -> dict:
    current = auth.get_current_user(request, db)
    auth.require_editor_or_admin(current)
    return current


@router.post("", response_model=schemas.MagicLinkOut)
def create_magic_link(payload: schemas.MagicLinkCreate, request: Request, db: Session = Depends(auth.get_db)):
    current = _require_manager(request, db)
    peer = magic_link_client.hub_peer(db)
    if peer:
        result = magic_link_client.delegate(db, current, peer, "create", payload)
        result = magic_link_client.localize_link(db, result)
    else:
        creator = db.query(models.User).filter(models.User.id == current["user_id"]).first()
        if creator is None or creator.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Creator not found")
        result = _create_local_magic_link(payload, creator, db).model_dump()
    if payload.recipient_email:
        result["email_warning"] = mailer.try_send_email(
            db, str(payload.recipient_email), "Freigabe für Libre Stage Score",
            f"Für dich wurden Inhalte freigegeben:\n{result['link']}",
        )
    return result


def _create_local_magic_link(payload: schemas.MagicLinkCreate, creator: models.User, db: Session):
    _public_link("")
    key = _signing_key()
    if not payload.song_ids and not payload.collections and not payload.score_ids:
        raise HTTPException(status_code=422, detail="At least one concrete share is required")

    song_ids = set(payload.song_ids)
    score_ids = set(payload.score_ids)
    for song_id in song_ids:
        if _active(db, models.Song, song_id) is None:
            raise HTTPException(status_code=404, detail=f"Song {song_id} not found")
    for score_id in score_ids:
        score = _active(db, models.Score, score_id)
        if score is None:
            raise HTTPException(status_code=404, detail=f"Score {score_id} not found")
        song = _active(db, models.Song, score.song_id)
        if song is None:
            raise HTTPException(status_code=404, detail=f"Score {score_id} belongs to an unavailable song")

    seen_collections: set[int] = set()
    collection_payloads = []
    for item in payload.collections:
        if item.collection_id in seen_collections:
            raise HTTPException(status_code=422, detail="A collection may only be added once")
        seen_collections.add(item.collection_id)
        if _active(db, models.Collection, item.collection_id) is None:
            raise HTTPException(status_code=404, detail=f"Collection {item.collection_id} not found")
        if item.all_instruments:
            if item.group_ids or item.instrument_ids:
                raise HTTPException(status_code=422, detail="all_instruments cannot be combined with a filter")
        elif not item.group_ids and not item.instrument_ids:
            raise HTTPException(status_code=422, detail="A collection share requires instruments or groups")
        for gid in set(item.group_ids):
            if _active(db, models.Group, gid) is None:
                raise HTTPException(status_code=404, detail=f"Group {gid} not found")
        for iid in set(item.instrument_ids):
            if _active(db, models.Instrument, iid) is None:
                raise HTTPException(status_code=404, detail=f"Instrument {iid} not found")
        collection_payloads.append(item)

    if payload.recipient_email is not None:
        payload.recipient_email = str(payload.recipient_email)

    expires_at = _expiry(payload)
    jti = str(uuid4())
    now = _utc_now()
    claims = {
        "scope": "magic_link",
        "jti": jti,
        "creator_id": creator.id,
        "iat": int(now.timestamp()),
        "exp": expires_at,
    }
    token = jwt.encode(claims, key, algorithm=ALGORITHM)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()

    link = models.MagicLink(
        jti=jti,
        token_hash=token_hash,
        creator_id=creator.id,
        created_at=now,
        expires_at=expires_at,
        recipient_name=payload.recipient_name or None,
        recipient_email=payload.recipient_email,
        recipient_comment=payload.recipient_comment or None,
    )
    db.add(link)
    db.flush()

    db.add_all([models.MagicLinkSong(magic_link_id=link.id, song_id=sid) for sid in song_ids])
    db.add_all([models.MagicLinkSongInstrument(magic_link_id=link.id, score_id=sid) for sid in score_ids])

    for item in collection_payloads:
        share = models.MagicLinkCollection(
            magic_link_id=link.id,
            collection_id=item.collection_id,
            all_instruments=item.all_instruments,
        )
        db.add(share)
        db.flush()
        db.add_all(
            [
                models.MagicLinkCollectionGroup(magic_link_collection_id=share.id, group_id=gid)
                for gid in set(item.group_ids)
                if _active(db, models.Group, gid) is not None
            ]
        )
        db.add_all(
            [
                models.MagicLinkCollectionInstrument(magic_link_collection_id=share.id, instrument_id=iid)
                for iid in set(item.instrument_ids)
                if _active(db, models.Instrument, iid) is not None
            ]
        )
        if len(set(item.group_ids)) != len({gid for gid in item.group_ids if _active(db, models.Group, gid) is not None}):
            db.rollback()
            raise HTTPException(status_code=404, detail="One or more collection groups not found")

    db.commit()
    db.refresh(link)
    return _link_out(db, link, token=token)


def _link_out(db: Session, link: models.MagicLink, token: str | None = None) -> schemas.MagicLinkOut:
    creator = db.get(models.User, link.creator_id)
    collection_shares = db.query(models.MagicLinkCollection).filter_by(magic_link_id=link.id).all()
    collection_summaries = []
    for share in collection_shares:
        collection_summaries.append(
            schemas.MagicLinkCollectionOut(
                collection_id=share.collection_id,
                all_instruments=share.all_instruments,
                group_ids=[
                    row.group_id
                    for row in db.query(models.MagicLinkCollectionGroup).filter_by(
                        magic_link_collection_id=share.id
                    ).all()
                ],
                instrument_ids=[
                    row.instrument_id
                    for row in db.query(models.MagicLinkCollectionInstrument).filter_by(
                        magic_link_collection_id=share.id
                    ).all()
                ],
            )
        )
    return schemas.MagicLinkOut(
        id=link.id,
        expires_at=link.expires_at,
        revoked_at=link.revoked_at,
        last_used_at=link.last_used_at,
        recipient_name=link.recipient_name,
        recipient_email=link.recipient_email,
        recipient_comment=link.recipient_comment,
        creator_id=link.creator_id,
        creator_name=creator.clear_name if creator else None,
        link=_public_link(token) if token else None,
        song_ids=[row.song_id for row in db.query(models.MagicLinkSong).filter_by(magic_link_id=link.id).all()],
        collection_ids=[
            row.collection_id
            for row in db.query(models.MagicLinkCollection).filter_by(magic_link_id=link.id).all()
        ],
        collections=collection_summaries,
        score_ids=[
            row.score_id
            for row in db.query(models.MagicLinkSongInstrument).filter_by(magic_link_id=link.id).all()
        ],
    )


@router.get("", response_model=list[schemas.MagicLinkOut])
def list_magic_links(request: Request, db: Session = Depends(auth.get_db)):
    current = _require_manager(request, db)
    peer = magic_link_client.hub_peer(db)
    if peer:
        result = magic_link_client.delegate(db, current, peer, "list", {})
        return [magic_link_client.localize_link(db, link) for link in result["links"]]
    return _list_local_magic_links(current, db)


def _list_local_magic_links(current: dict, db: Session):
    query = db.query(models.MagicLink)
    if current["user_group"].lower() == "editor":
        query = query.filter(models.MagicLink.creator_id == current["user_id"])
    query = query.filter(
        models.MagicLink.revoked_at.is_(None),
        models.MagicLink.expires_at > _utc_now(),
    )
    return [_link_out(db, link) for link in query.order_by(models.MagicLink.created_at.desc()).all()]


@router.delete("/{link_id}")
def revoke_magic_link(link_id: int, request: Request, db: Session = Depends(auth.get_db)):
    current = _require_manager(request, db)
    peer = magic_link_client.hub_peer(db)
    if peer:
        return magic_link_client.delegate(db, current, peer, "revoke", {"link_id": link_id})
    return _revoke_local_magic_link(link_id, current, db)


def _revoke_local_magic_link(link_id: int, current: dict, db: Session):
    link = db.get(models.MagicLink, link_id)
    if link is None:
        raise HTTPException(status_code=404, detail="Magic link not found")
    if current["user_group"].lower() == "editor" and link.creator_id != current["user_id"]:
        raise HTTPException(status_code=403, detail="Editors may revoke only their own links")
    if link.revoked_at is None:
        link.revoked_at = _utc_now()
        db.commit()
    return {"revoked": True}


@router.put("/{link_id}", response_model=schemas.MagicLinkOut)
def update_magic_link(
    link_id: int,
    payload: schemas.MagicLinkUpdate,
    request: Request,
    db: Session = Depends(auth.get_db),
):
    current = _require_manager(request, db)
    peer = magic_link_client.hub_peer(db)
    if peer:
        result = magic_link_client.delegate(db, current, peer, "update", {
            "link_id": link_id, "metadata": payload.model_dump(mode="json"),
        })
        return magic_link_client.localize_link(db, result)
    return _update_local_magic_link(link_id, payload, current, db)


def _update_local_magic_link(link_id: int, payload: schemas.MagicLinkUpdate, current: dict, db: Session):
    link = db.get(models.MagicLink, link_id)
    if link is None:
        raise HTTPException(status_code=404, detail="Magic link not found")
    if current["user_group"].lower() == "editor" and link.creator_id != current["user_id"]:
        raise HTTPException(status_code=403, detail="Editors may update only their own links")
    if link.revoked_at is not None:
        raise HTTPException(status_code=409, detail="Revoked magic links cannot be updated")
    if link.expires_at.tzinfo is None:
        link.expires_at = link.expires_at.replace(tzinfo=timezone.utc)
    if link.expires_at <= _utc_now():
        raise HTTPException(status_code=409, detail="Expired magic links cannot be updated")

    link.recipient_name = payload.recipient_name or None
    link.recipient_email = str(payload.recipient_email) if payload.recipient_email is not None else None
    link.recipient_comment = payload.recipient_comment or None
    db.commit()
    db.refresh(link)
    return _link_out(db, link)


@router.post("/{link_id}/copy")
def copy_magic_link(link_id: int, request: Request, db: Session = Depends(auth.get_db)):
    current = _require_manager(request, db)
    peer = magic_link_client.hub_peer(db)
    if peer:
        return magic_link_client.delegate(db, current, peer, "copy", {"link_id": link_id})
    return _copy_local_magic_link(link_id, current, db)


def _copy_local_magic_link(link_id: int, current: dict, db: Session):
    link = db.get(models.MagicLink, link_id)
    if link is None:
        raise HTTPException(status_code=404, detail="Magic link not found")
    if current["user_group"].lower() == "editor" and link.creator_id != current["user_id"]:
        raise HTTPException(status_code=403, detail="Editors may copy only their own links")
    if link.revoked_at is not None:
        raise HTTPException(status_code=409, detail="Revoked magic links cannot be copied")

    expires_at = link.expires_at
    created_at = link.created_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    if expires_at <= _utc_now():
        raise HTTPException(status_code=409, detail="Expired magic links cannot be copied")

    claims = {
        "scope": "magic_link",
        "jti": link.jti,
        "creator_id": link.creator_id,
        "iat": int(created_at.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(claims, _signing_key(), algorithm=ALGORITHM)
    if hashlib.sha256(token.encode("utf-8")).hexdigest() != link.token_hash:
        raise HTTPException(status_code=500, detail="Magic link could not be reconstructed")
    return {"link": _public_link(token)}


@router.get("/{link_id}/access", response_model=list[schemas.MagicLinkAccessOut])
def get_magic_link_access(link_id: int, request: Request, db: Session = Depends(auth.get_db)):
    current = _require_manager(request, db)
    peer = magic_link_client.hub_peer(db)
    if peer:
        result = magic_link_client.delegate(db, current, peer, "access", {"link_id": link_id})
        for row in result["access"]:
            score_uuid = row.pop("score_uuid")
            row["score_id"] = magic_link_client._local_id(db, models.Score, score_uuid) if score_uuid else None
        return result["access"]
    return _get_local_magic_link_access(link_id, current, db)


def _get_local_magic_link_access(link_id: int, current: dict, db: Session):
    link = db.get(models.MagicLink, link_id)
    if link is None:
        raise HTTPException(status_code=404, detail="Magic link not found")
    if current["user_group"].lower() == "editor" and link.creator_id != current["user_id"]:
        raise HTTPException(status_code=403, detail="Editors may view access only for their own links")
    rows = db.query(models.MagicLinkAccess).filter_by(magic_link_id=link_id).order_by(
        models.MagicLinkAccess.utc_day.desc(),
        models.MagicLinkAccess.last_access_at.desc(),
    ).all()
    return [
        schemas.MagicLinkAccessOut(
            event_type=row.event_type,
            utc_day=row.utc_day,
            score_id=row.score_id,
            first_access_at=row.first_access_at,
            last_access_at=row.last_access_at,
            access_count=row.access_count,
        )
        for row in rows
    ]


def _extract_share_token(request: Request, authorization: str | None) -> str:
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token:
        token = request.headers.get("X-Magic-Link-Token")
    if not token:
        raise HTTPException(status_code=401, detail="Magic link is required")
    return token


def _validate_magic_link(db: Session, token: str) -> models.MagicLink:
    try:
        claims = jwt.decode(
            token,
            _signing_key(),
            algorithms=[ALGORITHM],
            options={"require": ["exp", "iat", "jti", "creator_id"]},
        )
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired magic link")
    if claims.get("scope") != "magic_link":
        raise HTTPException(status_code=401, detail="Invalid or expired magic link")

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    link = db.query(models.MagicLink).filter(
        models.MagicLink.token_hash == token_hash,
        models.MagicLink.jti == claims["jti"],
        models.MagicLink.creator_id == claims["creator_id"],
    ).first()
    if link is None:
        raise HTTPException(status_code=401, detail="Invalid or expired magic link")
    now = _utc_now()
    if link.revoked_at is not None:
        raise HTTPException(status_code=401, detail="Invalid or expired magic link")
    expires_at = link.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        raise HTTPException(status_code=401, detail="Invalid or expired magic link")
    return link


def _share_link(
    request: Request,
    authorization: str | None,
    db: Session,
) -> models.MagicLink:
    return _validate_magic_link(db, _extract_share_token(request, authorization))


@router.post("/redeem")
def redeem_magic_link(
    payload: schemas.MagicLinkRedeem,
    db: Session = Depends(auth.get_db),
):
    link = _validate_magic_link(db, payload.token)
    link.last_used_at = _utc_now()
    _record_access(db, link.id, "redeem", None)
    db.commit()
    return {"ok": True, "expires_at": link.expires_at.isoformat()}


@router.get("/session")
def magic_link_session(
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(auth.get_db),
):
    link = _share_link(request, authorization, db)
    creator = db.get(models.User, link.creator_id)
    return {
        "ok": True,
        "expires_at": link.expires_at.isoformat(),
        "recipient_name": link.recipient_name,
        "creator_name": creator.clear_name if creator else None,
    }


def _score_allowed(db: Session, link: models.MagicLink, score: models.Score) -> bool:
    if score.deleted_at is not None:
        return False
    song = db.get(models.Song, score.song_id)
    instrument = db.get(models.Instrument, score.instrument_id)
    if song is None or song.deleted_at is not None or instrument is None or instrument.deleted_at is not None:
        return False

    if db.query(models.MagicLinkSong).filter_by(magic_link_id=link.id, song_id=score.song_id).first():
        return True
    if db.query(models.MagicLinkSongInstrument).filter_by(magic_link_id=link.id, score_id=score.id).first():
        return True

    collection_rows = db.query(models.SongCollection).filter(
        models.SongCollection.song_id == score.song_id,
        models.SongCollection.deleted_at.is_(None),
    ).all()
    collection_ids = {row.collection_id for row in collection_rows}
    if not collection_ids:
        return False

    for share in db.query(models.MagicLinkCollection).filter(
        models.MagicLinkCollection.magic_link_id == link.id,
        models.MagicLinkCollection.collection_id.in_(collection_ids),
    ).all():
        collection = db.get(models.Collection, share.collection_id)
        if collection is None or collection.deleted_at is not None:
            continue
        if share.all_instruments:
            return True
        if db.query(models.MagicLinkCollectionInstrument).filter_by(
            magic_link_collection_id=share.id,
            instrument_id=score.instrument_id,
        ).first():
            return True
        group_ids = [
            row.group_id
            for row in db.query(models.MagicLinkCollectionGroup).filter_by(
                magic_link_collection_id=share.id
            ).all()
        ]
        if group_ids:
            membership = db.query(models.GroupInstrumentMembership).filter(
                models.GroupInstrumentMembership.group_id.in_(group_ids),
                models.GroupInstrumentMembership.instrument_id == score.instrument_id,
                models.GroupInstrumentMembership.deleted_at.is_(None),
            ).first()
            group = db.get(models.Group, membership.group_id) if membership is not None else None
            if membership is not None and group is not None and group.deleted_at is None:
                return True
    return False


@router.get("/songs")
def share_songs(
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(auth.get_db),
):
    link = _share_link(request, authorization, db)
    allowed_song_ids = set()
    for score in db.query(models.Score).filter(models.Score.deleted_at.is_(None)).all():
        if _score_allowed(db, link, score):
            allowed_song_ids.add(score.song_id)
    songs = db.query(models.Song).filter(
        models.Song.id.in_(allowed_song_ids),
        models.Song.deleted_at.is_(None),
    ).order_by(models.Song.name.asc()).all()
    return [{"id": song.id, "name": song.name, "arrangement": song.arrangement, "composer": song.composer} for song in songs]


@router.get("/collections")
def share_collections(
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(auth.get_db),
):
    link = _share_link(request, authorization, db)
    collection_ids = set()
    shared_ids = {
        row.collection_id
        for row in db.query(models.MagicLinkCollection).filter_by(magic_link_id=link.id).all()
    }
    for score in db.query(models.Score).filter(models.Score.deleted_at.is_(None)).all():
        if _score_allowed(db, link, score):
            for row in db.query(models.SongCollection).filter(
                models.SongCollection.song_id == score.song_id,
                models.SongCollection.collection_id.in_(shared_ids),
                models.SongCollection.deleted_at.is_(None),
            ).all():
                collection_ids.add(row.collection_id)
    collections = db.query(models.Collection).filter(
        models.Collection.id.in_(collection_ids),
        models.Collection.deleted_at.is_(None),
    ).order_by(models.Collection.name.asc()).all()
    return [{"id": item.id, "name": item.name, "notes": item.notes} for item in collections]


@router.get("/songs/{song_id}")
def share_song(
    song_id: int,
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(auth.get_db),
):
    link = _share_link(request, authorization, db)
    song = db.query(models.Song).filter(models.Song.id == song_id, models.Song.deleted_at.is_(None)).first()
    if song is None:
        raise HTTPException(status_code=404, detail="Song not found")
    scores = db.query(models.Score).filter(
        models.Score.song_id == song_id,
        models.Score.deleted_at.is_(None),
    ).all()
    allowed = [score for score in scores if _score_allowed(db, link, score)]
    if not allowed:
        raise HTTPException(status_code=404, detail="Song not available")
    instrument_ids = {score.instrument_id for score in allowed}
    instruments = db.query(models.Instrument).filter(
        models.Instrument.id.in_(instrument_ids),
        models.Instrument.deleted_at.is_(None),
    ).all()
    return {
        "id": song.id,
        "name": song.name,
        "arrangement": song.arrangement,
        "composer": song.composer,
        "instruments": [{"id": item.id, "name": item.instrument_name} for item in instruments],
        "scores": [
            {
                "id": score.id,
                "instrument_id": score.instrument_id,
                "instrument_name": next((item.instrument_name for item in instruments if item.id == score.instrument_id), None),
            }
            for score in allowed
        ],
    }


@router.get("/scores")
def share_scores(
    song_id: int | None = None,
    request: Request = None,
    authorization: str | None = Header(default=None),
    db: Session = Depends(auth.get_db),
):
    link = _share_link(request, authorization, db)
    query = db.query(models.Score).filter(models.Score.deleted_at.is_(None))
    if song_id is not None:
        query = query.filter(models.Score.song_id == song_id)
    return [
        {"id": score.id, "song_id": score.song_id, "instrument_id": score.instrument_id}
        for score in query.all()
        if _score_allowed(db, link, score)
    ]


def _record_access(db: Session, magic_link_id: int, event_type: str, score_id: int | None) -> None:
    now = _utc_now()
    utc_day = now.date().isoformat()
    scope_key = 0 if event_type == "redeem" or score_id is None else score_id
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    elif dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        raise RuntimeError(f"Magic-link access aggregation does not support {dialect}")
    statement = insert(models.MagicLinkAccess).values(
        magic_link_id=magic_link_id,
        event_type=event_type,
        score_id=score_id,
        utc_day=utc_day,
        score_scope_key=scope_key,
        first_access_at=now,
        last_access_at=now,
        access_count=1,
    )
    db.execute(statement.on_conflict_do_update(
        index_elements=["magic_link_id", "event_type", "utc_day", "score_scope_key"],
        set_={"last_access_at": now, "access_count": models.MagicLinkAccess.access_count + 1},
    ))


def cleanup_magic_link_records(db: Session) -> tuple[int, int, int]:
    now = _utc_now()
    cutoff_day = (now - timedelta(days=90)).date().isoformat()
    delegation_count = db.query(models.MagicLinkDelegationUse).filter(
        models.MagicLinkDelegationUse.expires_at < now
    ).delete(synchronize_session=False)
    operation_count = db.query(models.MagicLinkDocumentOperation).filter(
        models.MagicLinkDocumentOperation.expires_at < now
    ).delete(synchronize_session=False)
    access_count = db.query(models.MagicLinkAccess).filter(
        models.MagicLinkAccess.utc_day < cutoff_day
    ).delete(synchronize_session=False)
    db.commit()
    return operation_count, access_count, delegation_count


def _record_successful_document_access(
    db: Session,
    magic_link_id: int,
    score_id: int,
    operation_id: str | None,
) -> None:
    now = _utc_now()
    try:
        if operation_id:
            if len(operation_id) > 36:
                raise ValueError("operation_id is too long")
            existing = db.query(models.MagicLinkDocumentOperation).filter_by(
                magic_link_id=magic_link_id,
                operation_id=operation_id,
            ).first()
            if existing is not None:
                expires_at = existing.expires_at
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
                if expires_at > now:
                    if existing.score_id != score_id:
                        raise ValueError("operation_id is already bound to another score")
                    if existing.succeeded_at is not None:
                        return
                db.delete(existing)
                db.flush()

            operation = models.MagicLinkDocumentOperation(
                magic_link_id=magic_link_id,
                score_id=score_id,
                operation_id=operation_id,
                expires_at=now + timedelta(hours=24),
                succeeded_at=now,
            )
            db.add(operation)
            try:
                db.flush()
            except IntegrityError:
                db.rollback()
                return

        _record_access(db, magic_link_id, "score_document", score_id)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("Magic-link PDF access logging failed: %s", exc)


def _resolve_score_file(db: Session, score: models.Score) -> Path:
    if score.file_hash:
        try:
            digest = sync_service.validate_sha256(score.file_hash)
        except sync_service.SyncImportError as exc:
            raise HTTPException(status_code=503, detail="Score file metadata is invalid") from exc
        file_path = sync_service.local_score_blob(db, digest)
        if file_path is None and sync_service.pdf_sync_strategy() != "metadata":
            try:
                if sync_worker.fetch_blob_from_peers(digest):
                    file_path = sync_service.local_score_blob(db, digest)
            except RuntimeError as exc:
                logger.warning("Could not retrieve score %s from peers: %s", score.id, exc)
        if file_path is not None:
            return file_path
    if score.storage_path:
        root = data_root() / "backend" / "storage" / "scores"
        candidate = Path(score.storage_path)
        if candidate.is_absolute():
            resolved = candidate.resolve()
        else:
            resolved = (root / candidate).resolve()
        if resolved.is_file():
            try:
                resolved.relative_to(root.resolve())
            except ValueError:
                raise HTTPException(status_code=404, detail="Score file is outside the storage area")
            return resolved
    raise HTTPException(status_code=503, detail="Score PDF is not available on this instance")


@router.get("/scores/{score_id}/document")
def share_score_document(
    score_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    operation_id: str | None = None,
    authorization: str | None = Header(default=None),
    db: Session = Depends(auth.get_db),
):
    link = _share_link(request, authorization, db)
    score = db.query(models.Score).filter(models.Score.id == score_id, models.Score.deleted_at.is_(None)).first()
    if score is None:
        raise HTTPException(status_code=404, detail="Score not found")
    if not _score_allowed(db, link, score):
        raise HTTPException(status_code=403, detail="This score is not included in the magic link")

    file_path = _resolve_score_file(db, score)
    if request.headers.get("range") is None:
        if operation_id:
            background_tasks.add_task(
                _record_successful_document_access,
                db,
                link.id,
                score_id,
                operation_id,
            )
        else:
            background_tasks.add_task(
                _record_successful_document_access,
                db,
                link.id,
                score_id,
                None,
            )
        return FileResponse(
            path=file_path,
            media_type="application/pdf",
            filename=file_path.name,
            content_disposition_type="inline",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, private"},
        )
    return FileResponse(
        path=file_path,
        media_type="application/pdf",
        filename=file_path.name,
        content_disposition_type="inline",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, private"},
    )
