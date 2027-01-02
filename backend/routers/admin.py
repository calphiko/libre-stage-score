import base64
import csv
import errno
import hashlib
import io
import itertools
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from backend import auth, models, schemas
from backend.pdf_pages import PageRegion, append_a4_page, displayed_size, suggest_spread, validate_regions
from backend.paths import data_root
from backend.sync.outbox import including_deleted, restore_tombstone, soft_delete
from backend.sync import service as sync_service
from backend.sync import key_store, pairing, peer_auth, worker as sync_worker
from backend.utils import mailer


async def user_is_admin(request: Request, db: Session = Depends(auth.get_db)):
    user = auth.get_current_user(request, db)
    auth.require_admin(user)
    return user


async def user_is_editor_or_admin(request: Request, db: Session = Depends(auth.get_db)):
    user = auth.get_current_user(request, db)
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return user
    auth.require_editor_or_admin(user)
    return user


router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(user_is_editor_or_admin)])
logger = logging.getLogger(__name__)
PROJECT_ROOT = data_root()
SCORES_UPLOAD_DIR = PROJECT_ROOT / "backend" / "storage" / "scores"
ORIGINAL_UPLOAD_DIR = PROJECT_ROOT / "backend" / "storage" / "upload"


class SyncPeerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    peer_id: str = Field(min_length=36, max_length=36)
    url: str = Field(min_length=1, max_length=2048)
    credentials_reference: str = Field(min_length=1, max_length=512)


@router.get("/email-settings", dependencies=[Depends(user_is_admin)])
def get_email_settings(db: Session = Depends(auth.get_db)):
    settings = db.get(models.EmailSettings, 1)
    if not settings:
        return {"configured": False, "host": "", "port": 587, "security": "starttls",
                "username": "", "sender": "", "has_password": False}
    return {"configured": True, "host": settings.host, "port": settings.port,
            "security": settings.security, "username": settings.username,
            "sender": settings.sender, "has_password": bool(settings.password)}


@router.put("/email-settings", dependencies=[Depends(user_is_admin)])
def update_email_settings(payload: schemas.EmailSettingsUpdate, db: Session = Depends(auth.get_db)):
    settings = db.get(models.EmailSettings, 1)
    if not settings:
        settings = models.EmailSettings(id=1, password="")
        db.add(settings)
    settings.host = payload.host.strip()
    if not settings.host:
        raise HTTPException(status_code=422, detail="SMTP-Server darf nicht leer sein.")
    settings.port = payload.port
    settings.security = payload.security
    settings.username = payload.username
    settings.sender = str(payload.sender)
    if payload.password is not None:
        settings.password = payload.password
    db.commit()
    return get_email_settings(db)


@router.post("/email-settings/test", dependencies=[Depends(user_is_admin)])
def test_email_settings(payload: schemas.EmailTestRequest, db: Session = Depends(auth.get_db)):
    try:
        mailer.send_email(db, str(payload.recipient), "Libre Stage Score: Test-E-Mail",
                          "Die SMTP-Einstellungen funktionieren.")
    except mailer.MailError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"message": "Test-E-Mail versendet."}


class SyncPeerUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str | None = Field(default=None, min_length=1, max_length=2048)
    credentials_reference: str | None = Field(default=None, min_length=1, max_length=512)
    active: bool | None = None


class SyncConflictResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution: str = Field(min_length=1, max_length=500)


def _validate_sync_peer(peer_id: str, url: str, credentials_reference: str) -> str:
    try:
        normalized_peer_id = str(uuid.UUID(peer_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Peer-ID muss eine gültige UUID sein") from exc
    if not sync_worker.peer_url_is_allowed(url):
        raise HTTPException(
            status_code=422,
            detail="Peer-URL muss HTTPS verwenden; HTTP ist nur für Loopback-Adressen erlaubt",
        )
    try:
        peer_auth.validation_keys(credentials_reference)
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return normalized_peer_id


def _isoformat_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _score_to_out(score: models.Score, song: models.Song, instrument: models.Instrument) -> schemas.ScoreOut:
    return schemas.ScoreOut(
        id=score.id,
        song_id=score.song_id,
        instrument_id=score.instrument_id,
        storage_path=score.storage_path,
        file_hash=score.file_hash,
        notes=score.notes,
        song_name=song.name,
        instrument_name=instrument.instrument_name,
        instrument_tuning=instrument.instrument_tuning,
    )


def _user_allowed_instrument_ids(db: Session, user_id: int) -> list[int]:
    allowed_instrument_ids = (
        db.query(models.GroupInstrumentMembership.instrument_id)
        .join(models.UserGroupMembership, models.UserGroupMembership.group_id == models.GroupInstrumentMembership.group_id)
        .filter(models.UserGroupMembership.user_id == user_id)
        .distinct()
        .all()
    )
    return [instrument_id for (instrument_id,) in allowed_instrument_ids]


def _user_accessible_song_ids(db: Session, user_id: int) -> set[int]:
    allowed_instrument_ids = _user_allowed_instrument_ids(db, user_id)
    if not allowed_instrument_ids:
        return set()
    rows = (
        db.query(models.Score.song_id)
        .filter(models.Score.instrument_id.in_(allowed_instrument_ids))
        .distinct()
        .all()
    )
    return {song_id for (song_id,) in rows}


def _safe_filename_part(value: str) -> str:
    normalized = value
    replacements = {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "Ä": "Ae",
        "Ö": "Oe",
        "Ü": "Ue",
        "ß": "ss",
    }
    for source, target in replacements.items():
        normalized = normalized.replace(source, target)
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", normalized).strip("._-") or "score"


def _normalize_part_name(value: str) -> str:
    normalized = value.lower()
    replacements = {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "ß": "ss",
    }
    for source, target in replacements.items():
        normalized = normalized.replace(source, target)
    return re.sub(r"[^a-z0-9]+", "", normalized)


def _normalize_match_text(value: str) -> str:
    normalized = value.lower()
    replacements = {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "ß": "ss",
    }
    for source, target in replacements.items():
        normalized = normalized.replace(source, target)
    return normalized.strip()


def _canonicalize_match_token(token: str) -> str | None:
    normalized = _normalize_match_text(token).strip()
    if not normalized:
        return None

    ignored_tokens = {
        "in",
        "mit",
        "und",
        "von",
        "for",
        "and",
        "of",
        "to",
        "the",
    }
    if normalized in ignored_tokens:
        return None

    aliases = {
        "picc": "piccoloflote",
        "piccolo": "piccoloflote",
        "piccoloflute": "piccoloflote",
        "piccoloflote": "piccoloflote",
        "piccolofloete": "piccoloflote",
        "fl": "flote",
        "fla": "flote",
        "flauto": "flote",
        "flute": "flote",
        "flutes": "flote",
        "flote": "flote",
        "floete": "flote",
        "ob": "oboe",
        "obo": "oboe",
        "oboe": "oboe",
        "kla": "klarinette",
        "klar": "klarinette",
        "klarinette": "klarinette",
        "clarinet": "klarinette",
        "clarinets": "klarinette",
        "cl": "klarinette",
        "clar": "klarinette",
        "bkl": "bassklarinette",
        "bassklar": "bassklarinette",
        "bassclarinet": "bassklarinette",
        "bassklarinette": "bassklarinette",
        "bassoon": "fagott",
        "bassoons": "fagott",
        "fagott": "fagott",
        "sax": "saxophon",
        "saxophone": "saxophon",
        "saxophones": "saxophon",
        "saxophon": "saxophon",
        "altsax": "altsaxophon",
        "alto": "altsaxophon",
        "altosax": "altsaxophon",
        "altosaxophone": "altsaxophon",
        "alt": "altsaxophon",
        "altsaxophon": "altsaxophon",
        "tenorsax": "tenorsaxophon",
        "tenor": "tenorsaxophon",
        "tenorsaxophone": "tenorsaxophon",
        "tenorsaxophon": "tenorsaxophon",
        "tp": "trompete",
        "trp": "trompete",
        "trumpet": "trompete",
        "trumpets": "trompete",
        "trompete": "trompete",
        "h": "horn",
        "horn": "horn",
        "frenchhorn": "horn",
        "frenchhorns": "horn",
        "pos": "posaune",
        "posaune": "posaune",
        "trombone": "posaune",
        "trombones": "posaune",
        "euph": "euphonium",
        "euphonium": "euphonium",
        "tuba": "tuba",
        "schlag": "schlagzeug",
        "drums": "schlagzeug",
        "drum": "schlagzeug",
        "perc": "schlagzeug",
        "percussion": "schlagzeug",
        "schlagzeug": "schlagzeug",
        "vl": "violine",
        "vln": "violine",
        "violin": "violine",
        "violins": "violine",
        "violine": "violine",
        "vla": "bratsche",
        "viola": "bratsche",
        "bratsche": "bratsche",
        "vc": "violoncello",
        "cello": "violoncello",
        "cellos": "violoncello",
        "violoncello": "violoncello",
        "kb": "kontrabass",
        "doublebass": "kontrabass",
        "kontrabass": "kontrabass",
    }
    if normalized in aliases:
        return aliases[normalized]
    if normalized in {"c", "bb", "eb", "f", "g", "d", "a", "e", "b"}:
        return None
    if re.fullmatch(r"(?:[0-9]+|i|ii|iii|iv|v|vi|vii|viii|ix|x)", normalized):
        return f"num:{normalized}"
    return normalized


def _tokenize_match_value(value: str) -> list[str]:
    normalized = _normalize_match_text(value)
    if not normalized:
        return []
    tokens = [token for token in re.split(r"[^a-z0-9]+", normalized) if token]
    canonical_tokens: list[str] = []
    for token in tokens:
        canonical = _canonicalize_match_token(token)
        if canonical:
            canonical_tokens.append(canonical)
    return canonical_tokens


def _score_instrument_match(chapter_title: str, instrument_name: str) -> float:
    title_tokens = _tokenize_match_value(chapter_title)
    instrument_tokens = _tokenize_match_value(instrument_name)
    if not title_tokens or not instrument_tokens:
        return 0.0

    title_number_tokens = {token for token in title_tokens if token.startswith("num:")}
    instrument_number_tokens = {token for token in instrument_tokens if token.startswith("num:")}
    title_family_tokens = {token for token in title_tokens if not token.startswith("num:")}
    instrument_family_tokens = {token for token in instrument_tokens if not token.startswith("num:")}

    generic_family_tokens = {
        "saxophon",
        "flote",
        "oboe",
        "klarinette",
        "trompete",
        "horn",
        "posaune",
        "schlagzeug",
        "violine",
        "bratsche",
        "violoncello",
        "kontrabass",
        "tuba",
        "euphonium",
        "piccoloflote",
        "bassklarinette",
    }
    title_specific_tokens = title_family_tokens - generic_family_tokens
    instrument_specific_tokens = instrument_family_tokens - generic_family_tokens

    if title_specific_tokens and instrument_specific_tokens:
        overlap = len(title_specific_tokens & instrument_specific_tokens)
        if title_specific_tokens == instrument_specific_tokens:
            family_score = 1.0
        elif instrument_specific_tokens.issubset(title_specific_tokens) or title_specific_tokens.issubset(instrument_specific_tokens):
            family_score = 0.9
        elif overlap > 0:
            family_score = overlap / max(len(instrument_specific_tokens), 1) * 0.8
        else:
            family_score = 0.0
    elif title_family_tokens and instrument_family_tokens:
        if title_family_tokens.isdisjoint(instrument_family_tokens):
            family_score = 0.0
        elif title_family_tokens == instrument_family_tokens:
            family_score = 1.0
        elif instrument_family_tokens.issubset(title_family_tokens) or title_family_tokens.issubset(instrument_family_tokens):
            family_score = 0.9
        else:
            family_score = 0.0
    else:
        family_score = 0.0

    number_score = 0.0
    if title_number_tokens and instrument_number_tokens:
        overlap = len(title_number_tokens & instrument_number_tokens)
        if overlap == len(instrument_number_tokens) and overlap == len(title_number_tokens):
            number_score = 0.35 if family_score > 0.0 else 0.0
        elif overlap > 0:
            number_score = 0.2 if family_score > 0.0 else 0.0
        else:
            number_score = -0.2
    elif title_number_tokens or instrument_number_tokens:
        number_score = 0.1 if family_score > 0.0 else 0.0

    direct_text = _normalize_match_text(chapter_title)
    instrument_text = _normalize_match_text(instrument_name)
    if direct_text and direct_text == instrument_text:
        family_score = max(family_score, 1.0)
    elif instrument_text and instrument_text in direct_text:
        family_score = max(family_score, 0.9)
    elif direct_text and direct_text in instrument_text:
        family_score = max(family_score, 0.85)

    total_score = (family_score * 0.75) + (number_score * 0.25)
    if family_score <= 0.0 and direct_text and instrument_text:
        total_score = 0.0
    return max(0.0, min(1.0, total_score))


def _extract_outline_entries(reader: PdfReader) -> list[tuple[str, int]]:
    entries: list[tuple[str, int]] = []

    def walk(items: list[Any]) -> None:
        for item in items:
            if isinstance(item, list):
                walk(item)
                continue
            title = getattr(item, "title", None)
            if not title:
                continue
            try:
                page_index = reader.get_destination_page_number(item)
            except Exception:
                continue
            entries.append((str(title).strip(), page_index))

    try:
        outline = reader.outline
    except Exception:
        return []
    if isinstance(outline, list):
        walk(outline)
    return entries


def _match_instrument_by_outline_title(
    chapter_title: str,
    instruments_by_normalized_name: dict[str, models.Instrument],
    song_name: str | None = None,
) -> models.Instrument | None:
    candidates: list[str] = [chapter_title]
    if song_name and chapter_title:
        title_parts = [part.strip() for part in re.split(r"\s*[-–—]\s*", chapter_title) if part.strip()]
        normalized_song_name = _normalize_part_name(song_name)
        if len(title_parts) > 1 and normalized_song_name:
            for index, part in enumerate(title_parts):
                if _normalize_part_name(part) != normalized_song_name:
                    continue
                without_song = " - ".join(title_parts[:index] + title_parts[index + 1 :]).strip()
                if without_song:
                    candidates.append(without_song)

    best_match: tuple[float, models.Instrument] | None = None
    for candidate in candidates:
        normalized_title = _normalize_part_name(candidate)
        direct_match = instruments_by_normalized_name.get(normalized_title)
        if direct_match:
            return direct_match

        for normalized_name, instrument in sorted(
            instruments_by_normalized_name.items(), key=lambda item: len(item[0]), reverse=True
        ):
            score = _score_instrument_match(candidate, instrument.instrument_name)
            if score <= 0.0:
                continue
            if score >= 0.7:
                if best_match is None or score > best_match[0]:
                    best_match = (score, instrument)

    if best_match is not None:
        return best_match[1]

    for candidate in candidates:
        normalized_title = _normalize_part_name(candidate)
        for normalized_name, instrument in sorted(
            instruments_by_normalized_name.items(), key=lambda item: len(item[0]), reverse=True
        ):
            if normalized_name and normalized_name in normalized_title:
                return instrument

    return None


def _incoming_upload_dir() -> Path:
    upload_dir = SCORES_UPLOAD_DIR / "_incoming"
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir


def _preview_pdf_path(upload_token: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{32}", upload_token):
        raise HTTPException(status_code=400, detail="Invalid upload token")
    return _incoming_upload_dir() / f"{upload_token}.pdf"


def _preview_metadata_path(upload_token: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{32}", upload_token):
        raise HTTPException(status_code=400, detail="Invalid upload token")
    return _incoming_upload_dir() / f"{upload_token}.json"


def _save_preview_metadata(upload_token: str, source_file: Path, metadata: dict[str, Any]) -> None:
    metadata_path = _preview_metadata_path(upload_token)
    created = False
    completed = False
    try:
        with metadata_path.open("x", encoding="utf-8") as handle:
            created = True
            json.dump(metadata, handle, ensure_ascii=False)
        completed = True
    finally:
        if not completed:
            source_file.unlink(missing_ok=True)
            if created:
                metadata_path.unlink(missing_ok=True)


def _save_uploaded_source(source_file: Path, file: UploadFile) -> None:
    created = False
    completed = False
    try:
        with source_file.open("xb") as output_file:
            created = True
            shutil.copyfileobj(file.file, output_file)
        completed = True
    finally:
        if created and not completed:
            source_file.unlink(missing_ok=True)


def _read_uploaded_pdf(source_file: Path) -> PdfReader:
    try:
        reader = PdfReader(str(source_file))
        if reader.is_encrypted:
            raise HTTPException(status_code=400, detail="Verschlüsselte PDFs werden nicht unterstützt.")
        if not len(reader.pages):
            raise HTTPException(status_code=400, detail="PDF enthält keine Seiten.")
        return reader
    except (PyPdfError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Die PDF-Datei konnte nicht gelesen werden.") from exc


def _render_page_top_preview(source_file: Path, page_index: int, page: Any) -> str:
    renderer = shutil.which("pdftoppm")
    if not renderer:
        raise HTTPException(status_code=503, detail="PDF preview requires the pdftoppm renderer")

    preview_width = 900
    page_width = float(page.mediabox.width)
    page_height = float(page.mediabox.height)
    if page_width <= 0 or page_height <= 0:
        raise HTTPException(status_code=400, detail="PDF page has invalid dimensions")
    preview_height = round(preview_width * page_height / page_width)
    crop_height = max(1, round(preview_height / 5))

    with tempfile.TemporaryDirectory(prefix="stage-pdf-preview-") as tmpdir:
        output_prefix = Path(tmpdir) / "page"
        result = subprocess.run(
            [
                renderer,
                "-f",
                str(page_index + 1),
                "-l",
                str(page_index + 1),
                "-scale-to-x",
                str(preview_width),
                "-scale-to-y",
                "-1",
                "-x",
                "0",
                "-y",
                "0",
                "-W",
                str(preview_width),
                "-H",
                str(crop_height),
                "-png",
                str(source_file),
                str(output_prefix),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        image_paths = sorted(output_prefix.parent.glob(f"{output_prefix.name}-*.png"))
        if result.returncode != 0 or len(image_paths) != 1:
            error_detail = result.stderr.strip() or "renderer did not produce exactly one preview image"
            raise HTTPException(
                status_code=500,
                detail=f"Could not render PDF chapter preview: {error_detail}",
            )
        image_path = image_paths[0]
        image_data = base64.b64encode(image_path.read_bytes()).decode("ascii")
        return f"data:image/png;base64,{image_data}"


def _archive_original_upload(
    source_file: Path,
    *,
    source_filename: str,
    song: models.Song,
    uploaded_by_user_id: int,
    db: Session,
) -> tuple[models.SongUploads, Path]:
    ORIGINAL_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    original_name = Path(source_filename.replace("\\", "/")).name
    original_stem = _safe_filename_part(Path(original_name).stem)[:100] or "upload"
    archive_filename = f"{secrets.token_hex(16)}_{original_stem}.pdf"
    archive_path = ORIGINAL_UPLOAD_DIR / archive_filename
    created = False
    completed = False
    try:
        with source_file.open("rb") as input_file, archive_path.open("xb") as output_file:
            created = True
            shutil.copyfileobj(input_file, output_file)
        storage_path = f"upload/{archive_filename}"
        record = models.SongUploads(
            song_id=song.id,
            upload_path=storage_path,
            uploaded_by_user_id=uploaded_by_user_id,
            notes=json.dumps(
                {
                    "original_filename": original_name,
                    "sha256": _hash_file(archive_path),
                },
                ensure_ascii=False,
            ),
        )
        db.add(record)
        completed = True
    finally:
        if created and not completed:
            archive_path.unlink(missing_ok=True)
    return record, archive_path


def _commit_upload_with_original(
    source_file: Path,
    *,
    source_filename: str,
    song: models.Song,
    uploaded_by_user_id: int,
    db: Session,
) -> None:
    _, archive_path = _archive_original_upload(
        source_file,
        source_filename=source_filename,
        song=song,
        uploaded_by_user_id=uploaded_by_user_id,
        db=db,
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        archive_path.unlink(missing_ok=True)
        raise


def _upload_user_id(request: Request, db: Session) -> int:
    user_id = auth.get_current_user(request, db).get("user_id")
    if user_id is None:
        raise HTTPException(status_code=401, detail="Authenticated user not found")
    return int(user_id)


def _outline_chapters(outline_entries: list[tuple[str, int]], page_count: int) -> list[dict[str, Any]]:
    normalized_entries: list[tuple[str, int]] = []
    for chapter_title, page_index in outline_entries:
        if page_index < 0 or page_index >= page_count:
            continue
        title = chapter_title.strip() or "Unbenanntes Kapitel"
        normalized_entries.append((title, page_index))
    normalized_entries.sort(key=lambda entry: entry[1])

    if normalized_entries and normalized_entries[0][1] > 0:
        normalized_entries.insert(0, ("Seiten vor dem ersten Kapitel", 0))

    chapters: list[dict[str, Any]] = []
    for chapter_index, (chapter_title, start_page) in enumerate(normalized_entries):
        end_page = page_count
        if chapter_index + 1 < len(normalized_entries):
            end_page = max(start_page + 1, normalized_entries[chapter_index + 1][1])
        if end_page <= start_page:
            continue
        chapters.append(
            {
                "chapter_title": chapter_title,
                "start_page": start_page,
                "end_page": end_page,
            }
        )
    return chapters


def _page_previews(source_file: Path, reader: PdfReader, chapters: list[dict[str, Any]]) -> list[schemas.PdfPagePreview]:
    renderer = shutil.which("pdftoppm")
    if not renderer:
        raise HTTPException(status_code=503, detail="PDF preview requires the pdftoppm renderer")
    result = []
    for index, page in enumerate(reader.pages):
        try:
            width, height = displayed_size(page)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        images = []
        for fmt in ("-gray", "-png"):
            try:
                rendered = subprocess.run(
                    [renderer, "-f", str(index + 1), "-l", str(index + 1), "-cropbox",
                     "-scale-to", "500" if fmt == "-gray" else "1200", "-singlefile", fmt, str(source_file)],
                    capture_output=True, timeout=30, check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise HTTPException(status_code=400, detail="PDF page rendering timed out") from exc
            if rendered.returncode != 0:
                raise HTTPException(status_code=400, detail="Could not render PDF page")
            images.append(rendered.stdout)
        match = re.match(rb"P5\s+(\d+)\s+(\d+)\s+255\s", images[0])
        if not match:
            raise HTTPException(status_code=500, detail="Invalid PDF renderer output")
        try:
            pixel_width, pixel_height = int(match[1]), int(match[2])
            grayscale = images[0][match.end():]
            split = suggest_spread(pixel_width, pixel_height, grayscale)
            axis = "horizontal" if split is not None else None
            if split is None and height >= 1000 and pixel_height > pixel_width:
                transposed = bytes(grayscale[y * pixel_width + x] for x in range(pixel_width) for y in range(pixel_height))
                split = suggest_spread(pixel_height, pixel_width, transposed)
                if split is not None:
                    axis = "vertical"
        except ValueError as exc:
            raise HTTPException(status_code=500, detail="Invalid PDF renderer output") from exc
        indices = [i for i, chapter in enumerate(chapters) if chapter["start_page"] <= index < chapter["end_page"]]
        if not indices:
            raise HTTPException(status_code=400, detail=f"PDF page {index + 1} has no chapter")
        result.append(schemas.PdfPagePreview(
            source_page=index, width=width, height=height,
            image_data_url="data:image/png;base64," + base64.b64encode(images[1]).decode("ascii"),
            suggested_split=split, suggested_axis=axis, chapter_indices=indices,
        ))
    return result


def _chapter_previews(source_file: Path, reader: PdfReader, chapters: list[dict[str, Any]]) -> list[schemas.ScoreUploadChapterOut]:
    return [
        schemas.ScoreUploadChapterOut(
            chapter_index=index,
            chapter_title=chapter.get("original_chapter_title") or chapter.get("chapter_title") or f"Kapitel {index + 1}",
            original_chapter_title=chapter.get("original_chapter_title") or chapter.get("chapter_title") or f"Kapitel {index + 1}",
            start_page=chapter["start_page"],
            end_page=chapter["end_page"],
            suggested_instrument_id=chapter.get("suggested_instrument_id"),
            suggested_instrument_name=chapter.get("suggested_instrument_name"),
            suggested_instrument_tuning=chapter.get("suggested_instrument_tuning"),
            top_preview_data_url=_render_page_top_preview(source_file, chapter["start_page"], reader.pages[chapter["start_page"]]),
        )
        for index, chapter in enumerate(chapters)
    ]


def _preview_chapters_from_pdf(reader: PdfReader, db: Session, song_name: str | None = None) -> list[dict[str, Any]]:
    page_count = len(reader.pages)
    outline_entries = _extract_outline_entries(reader)
    chapters = _outline_chapters(outline_entries, page_count)
    if not chapters:
        chapters = [{"chapter_title": "Gesamte PDF", "start_page": 0, "end_page": page_count}]

    instruments = db.query(models.Instrument).all()
    instruments_by_normalized_name = {
        _normalize_part_name(instrument.instrument_name): instrument for instrument in instruments
    }
    for chapter in chapters:
        original_title = str(chapter.get("chapter_title", "")).strip()
        instrument = _match_instrument_by_outline_title(
            original_title, instruments_by_normalized_name, song_name=song_name
        )
        chapter["original_chapter_title"] = original_title
        chapter["suggested_instrument_id"] = instrument.id if instrument else None
        chapter["suggested_instrument_name"] = instrument.instrument_name if instrument else None
        chapter["suggested_instrument_tuning"] = instrument.instrument_tuning if instrument else None
    return chapters


def _clean_extracted_metadata_value(value: str | None, max_length: int) -> str | None:
    if not value:
        return None
    cleaned = re.sub(r"\s+", " ", value).strip(" -:\t")
    if not cleaned:
        return None
    return cleaned[:max_length]


def _normalize_ocr_line(line: str) -> str:
    cleaned = re.sub(r"\s+", " ", line).strip()
    if not cleaned:
        return ""

    replacements = {
        "ﬁ": "fi",
        "ﬂ": "fl",
        "–": "-",
        "—": "-",
        "…": "...",
        "•": " ",
        "|": " ",
        "_": " ",
    }
    for source, target in replacements.items():
        cleaned = cleaned.replace(source, target)

    cleaned = re.sub(r"(?<![A-Za-z0-9])[#*+=]+", " ", cleaned)
    cleaned = re.sub(r"(?<!\w)/(?!\w)", " ", cleaned)
    cleaned = re.sub(r"[\[\]{}<>]+", " ", cleaned)
    cleaned = re.sub(r"[\\/]{2,}", " ", cleaned)
    cleaned = re.sub(r"(?<=\w)[\-–—]{2,}(?=\w)", " ", cleaned)
    cleaned = re.sub(r"[\u200B-\u200D\uFEFF]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" :;,-")
    return cleaned


def _score_title_candidate(line: str) -> tuple[int, int, int]:
    cleaned = _clean_extracted_metadata_value(line, 512)
    if not cleaned:
        return (0, 0, -999)
    cleaned = _normalize_ocr_line(cleaned)
    if not cleaned:
        return (0, 0, -999)

    lower = cleaned.lower()
    if lower.startswith(("page ", "for ", "für ")):
        return (0, 0, -999)
    if len(cleaned) < 3 or len(cleaned) > 100:
        return (0, 0, -999)
    if re.fullmatch(r"[0-9\s./:-]+", cleaned):
        return (0, 0, -999)
    if re.fullmatch(r"[\W_]+", cleaned):
        return (0, 0, -999)
    if cleaned.startswith("(") and cleaned.endswith(")"):
        return (0, 0, -999)
    if re.search(r"[|@#%*<>©]+", cleaned):
        return (0, 0, -999)
    if re.search(r"(?:[\W_]{2,})", cleaned):
        return (0, 0, -999)

    words = cleaned.split()
    word_count = len(words)
    if word_count == 0:
        return (0, 0, -999)
    if word_count == 1 and (len(cleaned) <= 3 or any(ch.isdigit() for ch in cleaned)):
        return (0, 0, -999)
    if sum(ch.isalpha() for ch in cleaned) < len(cleaned.replace(" ", "")) * 0.65:
        return (0, 0, -999)
    if sum(len(re.sub(r"[^a-zA-ZäöüÄÖÜß]", "", word)) >= 2 for word in words) < max(1, word_count * 0.6):
        return (0, 0, -999)

    title_case_words = sum(1 for word in words if word[:1].isupper() or word.isupper())
    uppercase_ratio = title_case_words / word_count
    score = 3
    if 2 <= word_count <= 5:
        score += 8
    if len(cleaned) >= 12:
        score += 5
    if uppercase_ratio >= 0.5:
        score += 4
    if cleaned.isupper():
        score += 6
    if any(token in lower for token in (
        "arrangement", "arrangeur", "composer", "komponist",
        "musik", "music", "stimme", "instrument", "page", "partitur", "score",
        "publisher", "verlag", "copyright", "www.", "recording", "medley",
    )):
        return (0, 0, -999)
    if re.search(
        r"(?i)\b(?:flute|flöte|flote|piccolo|oboe|clarinet|klarinette|horn|"
        r"trompete|trumpet|saxophon|fagott|bassoon|concert band|wind band|"
        r"grade|solo|andante|schneller rock|medium rock|levels|band)\b",
        cleaned,
    ):
        return (0, 0, -999)
    if any(ch.isdigit() for ch in cleaned):
        score -= 3
    if re.search(r"[\W_]{2,}", cleaned):
        score -= 5
    return (score, word_count, len(cleaned))


def _ocr_pdf_first_pages(pdf_path: str | Path | None, page_limit: int = 2) -> list[tuple[str, int]]:
    if not pdf_path:
        return []
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        return []

    if not shutil.which("pdftoppm") or not shutil.which("tesseract"):
        return []

    try:
        with tempfile.TemporaryDirectory(prefix="stage-pdf-ocr-") as tmpdir:
            tmp_dir = Path(tmpdir)
            render = subprocess.run(
                [
                    "pdftoppm",
                    "-png",
                    "-scale-to",
                    "2400",
                    "-x",
                    "0",
                    "-y",
                    "0",
                    "-W",
                    "2400",
                    "-H",
                    "600",
                    "-f",
                    "1",
                    "-l",
                    str(page_limit),
                    str(pdf_path),
                    str(tmp_dir / "page"),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if render.returncode != 0:
                logger.warning("PDF metadata OCR rendering failed: %s", render.stderr.strip())
                return []

            image_paths = sorted(tmp_dir.glob("page-*.png"))
            if not image_paths:
                return []

            lines: list[tuple[str, int]] = []
            for image_path in image_paths:
                result = subprocess.run(
                    ["tesseract", str(image_path), "stdout", "--psm", "11", "tsv"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if result.returncode != 0:
                    logger.warning("PDF metadata OCR failed: %s", result.stderr.strip())
                    continue
                rows = csv.DictReader(io.StringIO(result.stdout), delimiter="\t")
                words = (row for row in rows if row["level"] == "5" and row["text"].strip())
                page_lines: list[tuple[str, int]] = []
                for _, group in itertools.groupby(
                    words, key=lambda row: (row["block_num"], row["par_num"], row["line_num"])
                ):
                    line_words = list(group)
                    text = " ".join(row["text"] for row in line_words)
                    height = max(int(row["height"]) for row in line_words)
                    page_lines.append((text, height))
                lines.extend(page_lines[:30])
            return lines
    except OSError:
        logger.exception("Could not run PDF metadata OCR")
        return []


def _collect_candidate_lines_from_reader(reader: PdfReader, source_file: str | Path | None = None, page_limit: int = 2) -> list[tuple[str, int]]:
    page_text_chunks: list[str] = []

    lines: list[tuple[str, int]] = []
    if source_file is not None:
        lines = _ocr_pdf_first_pages(source_file, page_limit=page_limit)
    if not lines:
        for page in reader.pages[:page_limit]:
            try:
                text = page.extract_text() or ""
            except (ValueError, PyPdfError):
                logger.exception("Could not extract PDF metadata text")
                continue
            if text:
                page_text_chunks.append(text)
        lines = [(line, 0) for line in "\n".join(page_text_chunks).splitlines()]

    return _normalize_candidate_lines(lines)


def _normalize_candidate_lines(lines: list[tuple[str, int]]) -> list[tuple[str, int]]:
    candidate_lines: list[tuple[str, int]] = []
    seen: set[str] = set()
    for line, height in lines:
        if height:
            line = line.split("|", 1)[0]
        cleaned_line = _normalize_ocr_line(line)
        if not cleaned_line:
            continue
        if cleaned_line.lower().startswith("page "):
            continue
        if cleaned_line in seen:
            continue
        seen.add(cleaned_line)
        candidate_lines.append((cleaned_line, height))
    return candidate_lines


def _extract_song_metadata_from_pdf(
    reader: PdfReader,
    source_filename: str | None = None,
    source_file: str | Path | None = None,
    candidate_lines: list[tuple[str, int]] | None = None,
) -> dict[str, str | None]:
    composer: str | None = None
    arrangement: str | None = None
    title: str | None = None

    if candidate_lines is None:
        candidate_lines = _collect_candidate_lines_from_reader(reader, source_file=source_file, page_limit=2)
    top_lines = candidate_lines[:60]
    arrangement_pattern = re.compile(
        r"(?i)\b(?:arrangement|arrangeur|arrangeuer|arranger|arranged\s+by|arr\.?)"
        r"(?=\s|[:\-]|$)\s*[:\-]?\s*"
    )
    composer_pattern = re.compile(
        r"(?i)(?:\b(?:komponist|composer|music by|musik von|musik)|^by)"
        r"(?:\s*[:\-]\s*|\s+)(.+)$"
    )
    title_pattern = re.compile(r"(?i)^(?:title|titel)\s*[:\-]\s*(.+)$")

    def person_name(value: str, min_words: int = 2) -> str | None:
        value = value.strip(" ,;:-")
        words = re.findall(r"[^\W\d_]+(?:[.'-][^\W\d_]+)*\.?", value, re.UNICODE)
        if not min_words <= len(words) <= 10 or any(ch.isdigit() for ch in value):
            return None
        if re.search(r"(?i)\b(?:medley|verlag|publisher|music|musik|composer|komponist|copyright|band|score|"
                     r"flute|flöte|flote|horn|piccolo|klarinette|arrangement)\b", value):
            return None
        if sum(word[0].isupper() for word in words) < min_words:
            return None
        if len(words) == 1 and len(words[0]) < 4:
            return None
        if len("".join(words)) < len(re.sub(r"\s+", "", value)) * 0.7:
            return None
        return _clean_extracted_metadata_value(value, 1024)

    credit_indices: set[int] = set()
    arrangement_index: int | None = None
    for index, (line, _) in enumerate(top_lines):
        title_match = title_pattern.match(line)
        if title is None and title_match:
            title = _clean_extracted_metadata_value(title_match.group(1), 512)
            credit_indices.add(index)
        match = arrangement_pattern.search(line)
        if match and arrangement is None:
            credit_indices.add(index)
            arrangement_index = index
            arrangement = person_name(line[match.end():], min_words=1)
            if arrangement is None and not line[match.end():].strip():
                for next_index in range(index + 1, min(index + 7, len(top_lines))):
                    arrangement = person_name(top_lines[next_index][0])
                    if arrangement:
                        credit_indices.add(next_index)
                        break
            before = line[:match.start()].strip(" ,;:-")
            composer = person_name(before) or composer
        match = composer_pattern.search(line)
        if match and composer is None:
            composer_text = arrangement_pattern.split(match.group(1), maxsplit=1)[0]
            composer = person_name(composer_text, min_words=1)
            if composer:
                credit_indices.add(index)

    # Unlabelled composer credits commonly appear next to a labelled arranger.
    if composer is None and arrangement_index is not None:
        start = max(0, arrangement_index - 3)
        for index in range(start, arrangement_index):
            candidate = person_name(top_lines[index][0])
            has_title = any(
                _score_title_candidate(other_line)[0] > 0
                for other_index, (other_line, _) in enumerate(
                    top_lines[index + 1:arrangement_index], start=index + 1
                )
                if other_index not in credit_indices
            )
            if candidate and candidate != arrangement and has_title:
                composer = candidate
                credit_indices.add(index)
                break

    title_candidates: list[tuple[tuple[int, int, int], str]] = []
    for index, (line, height) in enumerate(top_lines):
        if index in credit_indices:
            continue
        score = _score_title_candidate(line)
        if score[0] <= 0:
            continue
        score = (score[0] + max(0, 4 - index) + min(18, height // 4), -index, score[2])
        title_candidates.append((score, line))

    if title is None and title_candidates:
        title = max(title_candidates, key=lambda item: item[0])[1]
        title = _clean_extracted_metadata_value(title, 512)

    metadata = getattr(reader, "metadata", None)
    if metadata:
        if title is None:
            title = _clean_extracted_metadata_value(getattr(metadata, "title", None), 512)
        if composer is None:
            composer = _clean_extracted_metadata_value(getattr(metadata, "author", None), 1024)

    if title is None and source_filename:
        stem = Path(source_filename).stem
        title = _clean_extracted_metadata_value(re.sub(r"[_\-]+", " ", stem), 512)

    return {
        "name": title,
        "composer": composer,
        "arrangement": arrangement,
    }


def _load_preview_metadata(upload_token: str) -> dict[str, Any]:
    metadata_path = _preview_metadata_path(upload_token)
    if not metadata_path.exists():
        raise HTTPException(status_code=404, detail="Upload session not found")
    with metadata_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _validate_chapter_mappings(
    chapters: list[dict[str, Any]], mappings: list[schemas.ScoreUploadMappingIn]
) -> dict[int, schemas.ScoreUploadMappingIn]:
    if not mappings:
        raise HTTPException(status_code=400, detail="At least one chapter mapping is required")

    mappings_by_index: dict[int, schemas.ScoreUploadMappingIn] = {}
    for mapping in mappings:
        if mapping.chapter_index < 0 or mapping.chapter_index >= len(chapters):
            raise HTTPException(status_code=400, detail=f"Invalid mapping for chapter {mapping.chapter_index}")
        if mapping.chapter_index in mappings_by_index:
            raise HTTPException(status_code=400, detail=f"Duplicate mapping for chapter {mapping.chapter_index}")
        mappings_by_index[mapping.chapter_index] = mapping

    missing_mappings = [str(index) for index in range(len(chapters)) if index not in mappings_by_index]
    if missing_mappings:
        raise HTTPException(status_code=400, detail=f"Missing mappings for chapter(s): {', '.join(missing_mappings)}")

    selected_mapping_count = sum(1 for mapping in mappings if mapping.include)
    if selected_mapping_count <= 0:
        raise HTTPException(status_code=400, detail="Please select at least one chapter to import")

    return mappings_by_index


def _create_scores_from_chapters(
    *,
    song: models.Song,
    source_file: Path,
    chapters: list[dict[str, Any]],
    mappings_by_index: dict[int, schemas.ScoreUploadMappingIn],
    notes: str | None,
    db: Session,
    page_regions: list[schemas.PdfPageRegion] | None = None,
) -> list[tuple[models.Score, models.Instrument]]:
    reader = _read_uploaded_pdf(source_file)
    if page_regions is None:
        page_regions = []
        for page_no, page in enumerate(reader.pages):
            indices = [index for index, chapter in enumerate(chapters) if chapter["start_page"] <= page_no < chapter["end_page"]]
            width, height = displayed_size(page)
            if len(indices) != 1 or width / height >= 1.15 or height >= 1000:
                raise HTTPException(status_code=400, detail="Bitte die Seitentrennung in der PDF-Vorschau prüfen.")
            page_regions.append(schemas.PdfPageRegion(source_page=page_no, left=0, right=1, chapter_index=indices[0]))
    try:
        validate_regions(
            [PageRegion(region.source_page, region.left, region.right, region.top, region.bottom) for region in page_regions],
            len(reader.pages),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    for region in page_regions:
        if region.chapter_index >= len(chapters):
            raise HTTPException(status_code=400, detail="Invalid page chapter")
    for index, mapping in mappings_by_index.items():
        if mapping.include and not any(region.include and region.chapter_index == index for region in page_regions):
            raise HTTPException(status_code=400, detail=f"Kapitel {index + 1} enthält keine Seite")
    with tempfile.TemporaryDirectory(prefix="stage-pdf-parts-") as tmpdir:
        prepared: list[tuple[models.Instrument, Path]] = []
        for chapter_index, chapter in enumerate(chapters):
            mapping = mappings_by_index.get(chapter_index)
            if not mapping:
                raise HTTPException(status_code=400, detail=f"Missing mapping for chapter {chapter_index}")
            if not mapping.include:
                continue
            start_page = int(chapter.get("start_page", -1))
            end_page = int(chapter.get("end_page", -1))
            chapter_title = str(chapter.get("chapter_title", "")).strip() or f"Kapitel {chapter_index + 1}"
            if start_page < 0 or end_page <= start_page or end_page > len(reader.pages):
                raise HTTPException(status_code=400, detail=f"Invalid page range for chapter '{chapter_title}'")
            instrument = _resolve_chapter_instrument(mapping, chapter_title, db)
            writer = PdfWriter()
            for region in page_regions:
                if region.include and region.chapter_index == chapter_index:
                    try:
                        append_a4_page(
                            writer, reader,
                            PageRegion(region.source_page, region.left, region.right, region.top, region.bottom),
                        )
                    except ValueError as exc:
                        raise HTTPException(status_code=400, detail=str(exc)) from exc
            prepared_path = Path(tmpdir) / f"{chapter_index}.pdf"
            with prepared_path.open("wb") as output_file:
                writer.write(output_file)
            prepared.append((instrument, prepared_path))

        created_scores: list[tuple[models.Score, models.Instrument]] = []
        created_files: list[Path] = []
        completed = False
        try:
            for instrument, prepared_path in prepared:
                storage_path = _next_score_storage_relative_path(song, instrument, db)
                part_path = _absolute_score_storage_path(storage_path)
                part_path.parent.mkdir(parents=True, exist_ok=True)
                with prepared_path.open("rb") as input_file, part_path.open("xb") as output_file:
                    created_files.append(part_path)
                    shutil.copyfileobj(input_file, output_file)
                score = models.Score(
                    song_id=song.id,
                    instrument_id=instrument.id,
                    storage_path=storage_path,
                    file_hash=_hash_file(part_path),
                    notes=notes,
                )
                sync_service.register_score_blob(part_path, score.file_hash, db)
                db.add(score)
                db.flush()
                created_scores.append((score, instrument))
            completed = True
        finally:
            if not completed:
                db.rollback()
                for path in created_files:
                    path.unlink(missing_ok=True)
        return created_scores


def _commit_score_upload(
    source_file: Path,
    source_filename: str,
    song: models.Song,
    uploaded_by_user_id: int,
    db: Session,
    created_scores: list[tuple[models.Score, models.Instrument]],
) -> None:
    paths = [_absolute_score_storage_path(score.storage_path) for score, _ in created_scores]
    completed = False
    try:
        _commit_upload_with_original(
            source_file, source_filename=source_filename, song=song,
            uploaded_by_user_id=uploaded_by_user_id, db=db,
        )
        completed = True
    finally:
        if not completed:
            db.rollback()
            for path in paths:
                path.unlink(missing_ok=True)


def _resolve_chapter_instrument(
    mapping: schemas.ScoreUploadMappingIn,
    fallback_title: str,
    db: Session,
) -> models.Instrument:
    if mapping.instrument_id is not None:
        instrument = db.query(models.Instrument).filter(models.Instrument.id == mapping.instrument_id).first()
        if not instrument:
            raise HTTPException(status_code=404, detail=f"Instrument {mapping.instrument_id} not found")
        return instrument
    if mapping.create_instrument_name and mapping.create_instrument_name.strip():
        tuning = (mapping.create_instrument_tuning or "C").strip() or "C"
        return _get_or_create_instrument(db, mapping.create_instrument_name, tuning)
    raise HTTPException(status_code=400, detail=f"Missing instrument mapping for chapter '{fallback_title}'")


def _get_or_create_instrument(db: Session, instrument_name: str, instrument_tuning: str) -> models.Instrument:
    trimmed_name = instrument_name.strip()
    if not trimmed_name:
        raise HTTPException(status_code=400, detail="Instrument name must not be empty")
    existing = db.query(models.Instrument).filter(models.Instrument.instrument_name == trimmed_name).first()
    if existing:
        return existing
    created = models.Instrument(instrument_name=trimmed_name, instrument_tuning=instrument_tuning, notes=None)
    db.add(created)
    db.flush()
    return created


def _build_song_storage_folder_name(song: models.Song, db: Session) -> str:
    base_name = _safe_filename_part(song.name)
    duplicate_name_count = db.query(models.Song).filter(models.Song.name == song.name).count()
    if duplicate_name_count <= 1:
        return base_name

    composer_part = _safe_filename_part(song.composer or "unknown-composer")
    folder_name = f"{base_name}_{composer_part}"
    collision_count = (
        db.query(models.Song)
        .filter(models.Song.name == song.name, models.Song.composer == song.composer, models.Song.id != song.id)
        .count()
    )
    if collision_count > 0:
        folder_name = f"{folder_name}_{song.id}"
    return folder_name


def _next_score_storage_relative_path(song: models.Song, instrument: models.Instrument, db: Session) -> str:
    song_folder = _build_song_storage_folder_name(song, db)
    voice_name = _safe_filename_part(instrument.instrument_name)
    scores_for_voice = (
        db.query(models.Score)
        .filter(models.Score.song_id == song.id, models.Score.instrument_id == instrument.id)
        .order_by(models.Score.id.asc())
        .all()
    )

    next_number = 1
    pattern = re.compile(rf"^{re.escape(song_folder)}/{re.escape(voice_name)}(?:_(\d+))?\.pdf$")
    for existing_score in scores_for_voice:
        storage_path = (existing_score.storage_path or "").replace("\\", "/")
        match = pattern.match(storage_path)
        if not match:
            continue
        existing_number = int(match.group(1)) if match.group(1) else 1
        if existing_number >= next_number:
            next_number = existing_number + 1

    filename = f"{voice_name}.pdf" if next_number == 1 else f"{voice_name}_{next_number}.pdf"
    return f"{song_folder}/{filename}"


def _absolute_score_storage_path(relative_storage_path: str) -> Path:
    candidate = Path(relative_storage_path)
    if candidate.is_absolute():
        return candidate
    if candidate.parts and candidate.parts[0] == "backend":
        return PROJECT_ROOT / candidate
    if candidate.parts and candidate.parts[0] == "scores":
        return PROJECT_ROOT / candidate
    return SCORES_UPLOAD_DIR / candidate


def _relative_storage_path(path: Path) -> str:
    return path.relative_to(SCORES_UPLOAD_DIR).as_posix()


def _archive_song_score_files(db: Session, song: models.Song, moved: list[tuple[Path, Path]]) -> None:
    with including_deleted(db):
        song_paths = db.query(models.Score.storage_path).filter(
            models.Score.song_id == song.id, models.Score.storage_path.is_not(None)
        ).all()
    other_paths = db.query(models.Score.storage_path).filter(
        models.Score.song_id != song.id, models.Score.storage_path.is_not(None)
    ).all()
    shared = {
        _absolute_score_storage_path(path.replace("\\", "/")).resolve()
        for (path,) in other_paths
    }
    scores_root = SCORES_UPLOAD_DIR.resolve()
    sources: set[Path] = set()
    for (storage_path,) in song_paths:
        stored_path = _absolute_score_storage_path(storage_path.replace("\\", "/"))
        source = stored_path.resolve()
        if not source.is_relative_to(scores_root):
            logger.warning("Not archiving score outside scores directory: %s", storage_path)
        elif stored_path.is_symlink():
            logger.warning("Not archiving symbolic link as a score file: %s", stored_path)
        elif source in shared:
            logger.info("Keeping score referenced by another song: %s", source)
        elif not source.is_file():
            logger.warning("Score file to archive not found: %s", source)
        else:
            sources.add(source)

    if not sources:
        return
    deleted_root = SCORES_UPLOAD_DIR.parent / "deleted"
    deleted_root.mkdir(parents=True, exist_ok=True)
    if deleted_root.resolve().is_relative_to(scores_root):
        raise OSError("Deleted archive must be outside the scores directory")
    archive = Path(tempfile.mkdtemp(prefix=f"{song.uuid}-", dir=deleted_root))
    for source in sorted(sources):
        target = archive / source.relative_to(scores_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(source), str(target))
        except Exception:
            if target.is_file() and not source.exists():
                moved.append((source, target))
            elif target.exists():
                logger.warning("Incomplete score archive may remain at %s", target)
            raise
        moved.append((source, target))


def _restore_archived_score_files(moved: list[tuple[Path, Path]]) -> None:
    for source, target in reversed(moved):
        try:
            source.parent.mkdir(parents=True, exist_ok=True)
            if source.exists():
                logger.error("Cannot restore archived score; original path is occupied: %s (archive: %s)", source, target)
                continue
            shutil.move(str(target), str(source))
        except OSError:
            logger.exception("Could not restore archived score %s to %s", target, source)


def _remove_empty_score_directories(moved: list[tuple[Path, Path]]) -> None:
    scores_root = SCORES_UPLOAD_DIR.resolve()
    for source, _ in moved:
        parent = source.parent
        while parent != scores_root and parent.is_relative_to(scores_root):
            try:
                parent.rmdir()
            except OSError as exc:
                if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT):
                    logger.warning("Could not remove empty score directory %s: %s", parent, exc)
                break
            parent = parent.parent


def _move_song_score_files(
    db: Session,
    song: models.Song,
    moved: list[tuple[Path, Path]],
    case_renamed: list[tuple[Path, Path]],
) -> None:
    scores_root = SCORES_UPLOAD_DIR.resolve()

    def resolve(storage_path: str) -> Path:
        return _absolute_score_storage_path(storage_path.replace("\\", "/")).resolve()

    with including_deleted(db):
        scores = db.query(models.Score).filter(
            models.Score.song_id == song.id, models.Score.storage_path.is_not(None)
        ).all()
    other_files = {
        resolve(path)
        for (path,) in db.query(models.Score.storage_path).filter(
            models.Score.song_id != song.id, models.Score.storage_path.is_not(None)
        ).all()
    }
    other_folders = {path.parent for path in other_files}

    sources = {resolve(score.storage_path) for score in scores}
    old_folders = {
        source.parent
        for source in sources
        if source.is_relative_to(scores_root)
        and source.parent != scores_root
        and "_incoming" not in source.relative_to(scores_root).parts
    }
    target_folder = scores_root / _build_song_storage_folder_name(song, db)
    if target_folder in other_folders:
        target_folder = target_folder.with_name(f"{target_folder.name}_{song.id}")

    targets: dict[Path, Path] = {}
    for old_folder in sorted(old_folders):
        if old_folder == target_folder or not old_folder.is_dir():
            continue
        shared = old_folder in other_folders
        if not shared and target_folder.exists() and old_folder.samefile(target_folder):
            # Only the case differs on a case-insensitive filesystem.
            files = [path for path in old_folder.iterdir() if path.is_file()]
            old_folder.rename(target_folder)
            case_renamed.append((old_folder, target_folder))
            targets.update({path: target_folder / path.name for path in files})
            continue
        candidates = [source for source in sources if source.parent == old_folder] if shared else old_folder.iterdir()
        for source in sorted(candidates):
            if source in other_files or source.is_symlink() or not source.is_file():
                continue
            target = target_folder / source.name
            number = 2
            while target.exists():
                target = target_folder / f"{source.stem}_{number}{source.suffix}"
                number += 1
            target_folder.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(target))
            moved.append((source, target))
            targets[source] = target

    for score in scores:
        target = targets.get(resolve(score.storage_path))
        if target is not None:
            score.storage_path = target.relative_to(scores_root).as_posix()


def _commit_song_update(db: Session, song: models.Song, old_name: str) -> None:
    moved: list[tuple[Path, Path]] = []
    case_renamed: list[tuple[Path, Path]] = []
    try:
        if song.name != old_name:
            db.flush()
            _move_song_score_files(db, song, moved, case_renamed)
        db.commit()
    except Exception as exc:
        db.rollback()
        _restore_archived_score_files(moved)
        for old_folder, new_folder in case_renamed:
            new_folder.rename(old_folder)
        if isinstance(exc, OSError):
            logger.exception("Could not rename score folder of song %s", song.id)
            raise HTTPException(status_code=500, detail="Could not rename score folder") from exc
        raise
    _remove_empty_score_directories(moved)


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _filesystem_pdf_manifest() -> dict[str, str]:
    if not SCORES_UPLOAD_DIR.exists():
        return {}

    manifest: dict[str, str] = {}
    for path in SCORES_UPLOAD_DIR.rglob("*.pdf"):
        if "_incoming" in path.parts:
            continue
        manifest[_relative_storage_path(path)] = _hash_file(path)
    return dict(sorted(manifest.items()))


def _database_pdf_manifest(db: Session) -> dict[str, str]:
    manifest: dict[str, str] = {}
    for score in db.query(models.Score).filter(models.Score.storage_path.is_not(None)).all():
        normalized_path = str(score.storage_path).replace("\\", "/")
        manifest[normalized_path] = score.file_hash or ""
    return dict(sorted(manifest.items()))


def _tree_hash(manifest: dict[str, str]) -> str:
    digest = hashlib.sha256()
    for path, file_hash in sorted(manifest.items()):
        digest.update(f"{path}:{file_hash}\n".encode("utf-8"))
    return digest.hexdigest()


def _song_folder_lookup(db: Session) -> dict[str, models.Song]:
    lookup: dict[str, models.Song] = {}
    for song in db.query(models.Song).all():
        lookup[_build_song_storage_folder_name(song, db)] = song
    return lookup


def _instrument_filename_lookup(db: Session) -> dict[str, models.Instrument]:
    return {_safe_filename_part(instrument.instrument_name): instrument for instrument in db.query(models.Instrument).all()}


def _infer_score_from_relative_path(
    relative_path: str,
    songs_by_folder: dict[str, models.Song],
    instruments_by_filename: dict[str, models.Instrument],
) -> tuple[models.Song | None, models.Instrument | None]:
    path = Path(relative_path)
    if len(path.parts) != 2:
        return None, None

    song = songs_by_folder.get(path.parts[0])
    if not song:
        return None, None

    stem = path.stem
    stem = re.sub(r"_\d+$", "", stem)
    instrument = instruments_by_filename.get(stem)
    return song, instrument


def _build_storage_status(
    db: Session,
    filesystem_manifest: dict[str, str] | None = None,
) -> schemas.StorageStatusOut:
    filesystem_manifest = filesystem_manifest if filesystem_manifest is not None else _filesystem_pdf_manifest()
    database_manifest = _database_pdf_manifest(db)

    added_files = sorted(path for path in filesystem_manifest if path not in database_manifest)
    removed_files = sorted(path for path in database_manifest if path not in filesystem_manifest)
    changed_files = sorted(
        path
        for path in filesystem_manifest
        if path in database_manifest and filesystem_manifest[path] != database_manifest[path]
    )

    songs_by_folder = _song_folder_lookup(db)
    instruments_by_filename = _instrument_filename_lookup(db)
    unmatched_files: list[str] = []
    for path in filesystem_manifest:
        song, instrument = _infer_score_from_relative_path(path, songs_by_folder, instruments_by_filename)
        if not song or not instrument:
            unmatched_files.append(path)

    return schemas.StorageStatusOut(
        has_changes=bool(added_files or removed_files or changed_files or unmatched_files),
        database_tree_hash=_tree_hash(database_manifest),
        filesystem_tree_hash=_tree_hash(filesystem_manifest),
        database_file_count=len(database_manifest),
        filesystem_file_count=len(filesystem_manifest),
        added_files=added_files,
        removed_files=removed_files,
        changed_files=changed_files,
        unmatched_files=unmatched_files,
    )


@router.get("/groups", response_model=list[schemas.GroupOut])
def list_groups(db: Session = Depends(auth.get_db)):
    return db.query(models.Group).order_by(models.Group.name.asc()).all()


@router.post("/groups", response_model=schemas.GroupOut)
def create_group(group: schemas.GroupCreate, db: Session = Depends(auth.get_db)):
    normalized_name = group.name.strip()
    if not normalized_name:
        raise HTTPException(status_code=400, detail="Group name must not be empty")
    existing = db.query(models.Group).filter(models.Group.name == normalized_name).first()
    if existing:
        raise HTTPException(status_code=400, detail="Group already exists")
    db_group = models.Group(name=normalized_name, notes=group.notes.strip() if group.notes else None)
    db.add(db_group)
    db.commit()
    db.refresh(db_group)
    return db_group


@router.put("/groups/{group_id}", response_model=schemas.GroupOut)
def update_group(group_id: int, group: schemas.GroupUpdate, db: Session = Depends(auth.get_db)):
    db_group = db.query(models.Group).filter(models.Group.id == group_id).first()
    if not db_group:
        raise HTTPException(status_code=404, detail="Group not found")
    normalized_name = group.name.strip()
    if not normalized_name:
        raise HTTPException(status_code=400, detail="Group name must not be empty")
    duplicate = db.query(models.Group).filter(models.Group.name == normalized_name, models.Group.id != group_id).first()
    if duplicate:
        raise HTTPException(status_code=400, detail="Group already exists")
    db_group.name = normalized_name
    db_group.notes = group.notes.strip() if group.notes else None
    db.commit()
    db.refresh(db_group)
    return db_group


@router.delete("/groups/{group_id}")
def delete_group(group_id: int, db: Session = Depends(auth.get_db)):
    db_group = db.query(models.Group).filter(models.Group.id == group_id).first()
    if not db_group:
        raise HTTPException(status_code=404, detail="Group not found")
    soft_delete(db, db_group)
    db.commit()
    return {"message": "Group deleted"}


@router.get("/users", response_model=list[schemas.UserOut], dependencies=[Depends(user_is_admin)])
def get_all_users(db: Session = Depends(auth.get_db)):
    return db.query(models.User).order_by(models.User.id.asc()).all()


@router.get("/users/assignable", response_model=list[schemas.UserListElem])
def get_assignable_users(db: Session = Depends(auth.get_db)):
    return (
        db.query(models.User)
        .filter(models.User.status == "active")
        .order_by(models.User.clear_name.asc())
        .all()
    )


@router.get("/users/{user_id}/groups", response_model=list[schemas.GroupOut])
def get_user_groups(user_id: int, db: Session = Depends(auth.get_db)):
    user_db = db.query(models.User).filter(models.User.id == user_id).first()
    if not user_db:
        raise HTTPException(status_code=404, detail="User not found")
    return [membership.group for membership in db.query(models.UserGroupMembership).filter(models.UserGroupMembership.user_id == user_id).all()]


@router.put("/users/{user_id}/groups")
def update_user_groups(user_id: int, payload: schemas.UserGroupMembershipUpdate, db: Session = Depends(auth.get_db)):
    user_db = db.query(models.User).filter(models.User.id == user_id).first()
    if not user_db:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.group_ids:
        groups = db.query(models.Group).filter(models.Group.id.in_(payload.group_ids)).all()
        if len(groups) != len(set(payload.group_ids)):
            raise HTTPException(status_code=404, detail="One or more groups not found")
    memberships = db.query(models.UserGroupMembership).filter_by(user_id=user_id).all()
    desired_group_ids = {group.id for group in groups} if payload.group_ids else set()
    for membership in memberships:
        if membership.group_id not in desired_group_ids:
            soft_delete(db, membership)
    active_group_ids = {membership.group_id for membership in memberships}
    for group_id in desired_group_ids - active_group_ids:
        if restore_tombstone(db, models.UserGroupMembership, user_id=user_id, group_id=group_id):
            continue
        db.add(models.UserGroupMembership(user_id=user_id, group_id=group_id))
    db.commit()
    return {"message": "User groups updated"}


@router.get("/groups/{group_id}/instruments", response_model=list[schemas.GroupInstrumentOut])
def get_group_instruments(group_id: int, db: Session = Depends(auth.get_db)):
    group_db = db.query(models.Group).filter(models.Group.id == group_id).first()
    if not group_db:
        raise HTTPException(status_code=404, detail="Group not found")

    assignments = (
        db.query(models.GroupInstrumentMembership, models.Instrument)
        .join(models.Instrument, models.Instrument.id == models.GroupInstrumentMembership.instrument_id)
        .filter(models.GroupInstrumentMembership.group_id == group_id)
        .order_by(models.Instrument.instrument_name.asc())
        .all()
    )

    result = []
    for assignment, instrument in assignments:
        result.append(
            {
                "id": assignment.id,
                "group_id": assignment.group_id,
                "instrument_id": assignment.instrument_id,
                "instrument_name": instrument.instrument_name,
                "instrument_tuning": instrument.instrument_tuning,
                "notes": assignment.notes,
            }
        )
    return result


@router.put("/groups/{group_id}/instruments", response_model=list[schemas.GroupInstrumentOut])
def update_group_instruments(
    group_id: int,
    payload: schemas.GroupInstrumentMembershipUpdate,
    db: Session = Depends(auth.get_db),
):
    group_db = db.query(models.Group).filter(models.Group.id == group_id).first()
    if not group_db:
        raise HTTPException(status_code=404, detail="Group not found")

    instrument_ids = [int(instrument_id) for instrument_id in payload.instrument_ids]
    if instrument_ids:
        instruments = db.query(models.Instrument).filter(models.Instrument.id.in_(instrument_ids)).all()
        if len(instruments) != len(set(instrument_ids)):
            raise HTTPException(status_code=404, detail="One or more instruments not found")

    assignments = db.query(models.GroupInstrumentMembership).filter_by(group_id=group_id).all()
    desired_instrument_ids = set(instrument_ids)
    for assignment in assignments:
        if assignment.instrument_id not in desired_instrument_ids:
            soft_delete(db, assignment)
    active_instrument_ids = {assignment.instrument_id for assignment in assignments}
    for instrument_id in instrument_ids:
        if instrument_id in active_instrument_ids:
            continue
        restored = restore_tombstone(
            db, models.GroupInstrumentMembership, group_id=group_id, instrument_id=instrument_id
        )
        if restored:
            restored.notes = payload.notes
            continue
        db.add(models.GroupInstrumentMembership(group_id=group_id, instrument_id=instrument_id, notes=payload.notes))
    db.commit()
    return get_group_instruments(group_id, db)


@router.post("/users", response_model=schemas.UserOut, dependencies=[Depends(user_is_admin)])
def create_user(user: schemas.UserCreate, db: Session = Depends(auth.get_db)):
    existing = db.query(models.User).filter(models.User.user_name == user.user_name).first()
    if existing:
        raise HTTPException(status_code=400, detail="Username already taken")

    db_user = models.User(
        user_name=user.user_name,
        user_pw=auth.hash_pw(user.user_pw or secrets.token_urlsafe(32)),
        user_group=user.user_group.value,
        email=str(user.email),
        clear_name=user.clear_name,
        musician=user.musician,
        is_singer=user.is_singer,
        mm_username=user.mm_username,
        status=user.status.value,
    )
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    db_user.email_warning = mailer.try_send_email(
        db, db_user.email, "Willkommen bei Libre Stage Score",
        f"Dein Konto wurde erstellt. Benutzername: {db_user.user_name}\n"
        f"Lege dein Passwort über diesen Link fest (15 Minuten gültig):\n{mailer.password_link(db_user)}",
    )
    return db_user


@router.put("/users/{user_id}", response_model=schemas.UserOut)
def update_user(
    user_id: int,
    data: schemas.UserAdminUpdate,
    current=Depends(auth.get_current_user),
    db: Session = Depends(auth.get_db),
):
    user_db = db.query(models.User).filter(models.User.id == user_id).first()
    if not user_db:
        raise HTTPException(status_code=404, detail="User not found")

    if user_db.user_name != data.user_name:
        existing = db.query(models.User).filter(models.User.user_name == data.user_name).first()
        if existing and existing.id != user_id:
            raise HTTPException(status_code=400, detail="Username already taken")

    if data.status.value == "deactivated" and user_db.user_name == current["user_name"]:
        raise HTTPException(status_code=403, detail="You cannot deactivate your own account")

    previous = (user_db.user_name, user_db.clear_name, user_db.email, user_db.user_group,
                user_db.musician, user_db.is_singer, user_db.mm_username, user_db.status)
    user_db.user_name = data.user_name
    user_db.clear_name = data.clear_name
    user_db.email = str(data.email)
    user_db.user_group = data.user_group.value
    if data.musician is not None:
        user_db.musician = data.musician
    if data.is_singer is not None:
        user_db.is_singer = data.is_singer
    user_db.mm_username = data.mm_username

    if data.status.value == "deactivated" and user_db.status != "deactivated":
        db.query(models.RefreshToken).filter(
            models.RefreshToken.user_id == user_id,
            models.RefreshToken.revoked == False,
        ).update({"revoked": True})
    user_db.status = data.status.value

    db.commit()
    db.refresh(user_db)
    updated = (user_db.user_name, user_db.clear_name, user_db.email, user_db.user_group,
               user_db.musician, user_db.is_singer, user_db.mm_username, user_db.status)
    if previous != updated:
        user_db.email_warning = mailer.try_send_email(
            db, user_db.email, "Dein Benutzerkonto wurde geändert",
            "Die Angaben zu deinem Benutzerkonto wurden geändert. "
            "Falls du dies nicht erwartest, wende dich an die Administration.",
        )
    return user_db


@router.delete("/users/{user_id}")
def deactivate_user(user_id: int, current=Depends(auth.get_current_user), db: Session = Depends(auth.get_db)):
    user_db = db.query(models.User).filter(models.User.id == user_id).first()
    if not user_db:
        raise HTTPException(status_code=404, detail="User not found")

    if user_db.user_name == current["user_name"]:
        raise HTTPException(status_code=403, detail="You cannot deactivate your own account")
    if user_db.status == "deactivated":
        raise HTTPException(status_code=400, detail="User is already deactivated")

    user_db.status = "deactivated"
    db.query(models.RefreshToken).filter(
        models.RefreshToken.user_id == user_id,
        models.RefreshToken.revoked == False,
    ).update({"revoked": True})
    db.commit()
    warning = mailer.try_send_email(db, user_db.email, "Dein Benutzerkonto wurde geändert",
                                    "Dein Benutzerkonto wurde deaktiviert.")
    return {"message": f"User {user_id} deactivated", "email_warning": warning}


@router.put("/users/{user_id}/activate")
def activate_user(user_id: int, db: Session = Depends(auth.get_db)):
    user_db = db.query(models.User).filter(models.User.id == user_id).first()
    if not user_db:
        raise HTTPException(status_code=404, detail="User not found")
    if user_db.status == "active":
        raise HTTPException(status_code=400, detail="User is already active")
    user_db.status = "active"
    db.commit()
    warning = mailer.try_send_email(db, user_db.email, "Dein Benutzerkonto wurde geändert",
                                    "Dein Benutzerkonto wurde aktiviert.")
    return {"message": f"User {user_id} activated", "email_warning": warning}


@router.get("/instruments", response_model=list[schemas.InstrumentOut])
def list_instruments(request: Request, view: str | None = None, db: Session = Depends(auth.get_db)):
    user = auth.get_current_user(request, db)
    mode = (view or "").lower()
    if auth.is_admin(user.get("user_group")) or (mode == "editor" and auth.is_editor_or_admin(user.get("user_group"))):
        return db.query(models.Instrument).order_by(models.Instrument.id.asc()).all()

    user_id = user.get("user_id")
    if user_id is None:
        return []

    allowed_instrument_ids = (
        select(models.GroupInstrumentMembership.instrument_id)
        .join(models.UserGroupMembership, models.UserGroupMembership.group_id == models.GroupInstrumentMembership.group_id)
        .filter(models.UserGroupMembership.user_id == user_id)
        .distinct()
    )
    return (
        db.query(models.Instrument)
        .filter(models.Instrument.id.in_(allowed_instrument_ids))
        .distinct()
        .order_by(models.Instrument.id.asc())
        .all()
    )


@router.post("/instruments", response_model=schemas.InstrumentOut)
def create_instrument(instrument: schemas.InstrumentCreate, db: Session = Depends(auth.get_db)):
    normalized_name = instrument.instrument_name.strip()
    if not normalized_name:
        raise HTTPException(status_code=400, detail="Instrument name must not be empty")

    existing = db.query(models.Instrument).filter(models.Instrument.instrument_name == normalized_name).first()
    if existing:
        raise HTTPException(status_code=400, detail="Instrument already exists")

    db_instrument = models.Instrument(
        instrument_name=normalized_name,
        instrument_tuning=instrument.instrument_tuning.strip(),
        notes=instrument.notes.strip() if instrument.notes else None,
    )
    db.add(db_instrument)
    db.commit()
    db.refresh(db_instrument)
    return db_instrument


@router.put("/instruments/{instrument_id}", response_model=schemas.InstrumentOut)
def update_instrument(
    instrument_id: int,
    instrument: schemas.InstrumentUpdate,
    db: Session = Depends(auth.get_db),
):
    db_instrument = db.query(models.Instrument).filter(models.Instrument.id == instrument_id).first()
    if not db_instrument:
        raise HTTPException(status_code=404, detail="Instrument not found")

    normalized_name = instrument.instrument_name.strip()
    if not normalized_name:
        raise HTTPException(status_code=400, detail="Instrument name must not be empty")

    duplicate = (
        db.query(models.Instrument)
        .filter(models.Instrument.instrument_name == normalized_name, models.Instrument.id != instrument_id)
        .first()
    )
    if duplicate:
        raise HTTPException(status_code=400, detail="Instrument already exists")

    db_instrument.instrument_name = normalized_name
    db_instrument.instrument_tuning = instrument.instrument_tuning.strip()
    db_instrument.notes = instrument.notes.strip() if instrument.notes else None
    db.commit()
    db.refresh(db_instrument)
    return db_instrument


@router.delete("/instruments/{instrument_id}")
def delete_instrument(instrument_id: int, db: Session = Depends(auth.get_db)):
    db_instrument = db.query(models.Instrument).filter(models.Instrument.id == instrument_id).first()
    if not db_instrument:
        raise HTTPException(status_code=404, detail="Instrument not found")

    is_used_in_scores = db.query(models.Score).filter(models.Score.instrument_id == instrument_id).first() is not None
    is_used_in_user_assignments = (
        db.query(models.UserInstrument).filter(models.UserInstrument.instrument_id == instrument_id).first() is not None
    )
    is_used_in_group_assignments = (
        db.query(models.GroupInstrumentMembership)
        .filter(models.GroupInstrumentMembership.instrument_id == instrument_id)
        .first()
        is not None
    )
    if is_used_in_scores or is_used_in_user_assignments or is_used_in_group_assignments:
        raise HTTPException(status_code=400, detail="Instrument is still assigned and cannot be deleted")

    soft_delete(db, db_instrument)
    db.commit()
    return {"message": "Instrument deleted"}


@router.get("/users/{user_id}/instruments", response_model=list[schemas.UserInstrumentOut])
def get_user_instruments(user_id: int, db: Session = Depends(auth.get_db)):
    user_db = db.query(models.User).filter(models.User.id == user_id).first()
    if not user_db:
        raise HTTPException(status_code=404, detail="User not found")

    assignments = (
        db.query(models.UserInstrument, models.Instrument)
        .join(models.Instrument, models.Instrument.id == models.UserInstrument.instrument_id)
        .filter(models.UserInstrument.user_id == user_id)
        .order_by(models.Instrument.instrument_name.asc())
        .all()
    )

    result = []
    for assignment, instrument in assignments:
        result.append(
            {
                "id": assignment.id,
                "user_id": assignment.user_id,
                "instrument_id": assignment.instrument_id,
                "instrument_name": instrument.instrument_name,
                "instrument_tuning": instrument.instrument_tuning,
                "notes": assignment.notes,
            }
        )
    return result


@router.post("/users/{user_id}/instruments", response_model=list[schemas.UserInstrumentOut])
def assign_instruments_to_user(
    user_id: int,
    payload: schemas.AssignInstrumentRequest,
    db: Session = Depends(auth.get_db),
):
    user_db = db.query(models.User).filter(models.User.id == user_id).first()
    if not user_db:
        raise HTTPException(status_code=404, detail="User not found")

    for instrument_id in payload.instrument_ids:
        instrument = db.query(models.Instrument).filter(models.Instrument.id == instrument_id).first()
        if not instrument:
            raise HTTPException(status_code=404, detail=f"Instrument {instrument_id} not found")

        existing = (
            db.query(models.UserInstrument)
            .filter(models.UserInstrument.user_id == user_id, models.UserInstrument.instrument_id == instrument_id)
            .first()
        )
        if existing:
            if payload.notes is not None:
                existing.notes = payload.notes
            continue

        db.add(models.UserInstrument(user_id=user_id, instrument_id=instrument_id, notes=payload.notes))

    db.commit()
    return get_user_instruments(user_id, db)


@router.delete("/users/{user_id}/instruments/{instrument_id}")
def remove_instrument_from_user(user_id: int, instrument_id: int, db: Session = Depends(auth.get_db)):
    user_db = db.query(models.User).filter(models.User.id == user_id).first()
    if not user_db:
        raise HTTPException(status_code=404, detail="User not found")

    assignment = (
        db.query(models.UserInstrument)
        .filter(models.UserInstrument.user_id == user_id, models.UserInstrument.instrument_id == instrument_id)
        .first()
    )
    if not assignment:
        raise HTTPException(status_code=404, detail="Assignment not found")

    soft_delete(db, assignment)
    db.commit()
    return {"message": "Instrument assignment removed"}


@router.get("/collections", response_model=list[schemas.CollectionOut])
def list_collections(db: Session = Depends(auth.get_db)):
    return db.query(models.Collection).order_by(models.Collection.name.asc()).all()


@router.get("/song-metadata", response_model=schemas.SongMetadataOptionsOut)
def list_song_metadata(db: Session = Depends(auth.get_db)):
    return {
        "ensembles": db.query(models.Ensemble).order_by(models.Ensemble.name.asc()).all(),
        "physical_storages": db.query(models.SongStoragePhysical)
        .order_by(models.SongStoragePhysical.storage_path.asc())
        .all(),
        "kinds": db.query(models.KindOfSong).order_by(models.KindOfSong.name.asc()).all(),
        "difficulty_levels": db.query(models.DifficultyLevel).order_by(models.DifficultyLevel.name.asc()).all(),
        "rhythms": db.query(models.SongRythm).order_by(models.SongRythm.name.asc()).all(),
    }


SONG_METADATA_MODELS = {
    "ensembles": (models.Ensemble, "name", "ensemble_id"),
    "physical_storages": (models.SongStoragePhysical, "storage_path", "physical_storage_id"),
    "kinds": (models.KindOfSong, "name", "kind_of_song_id"),
    "difficulty_levels": (models.DifficultyLevel, "name", "difficulty_level_id"),
    "rhythms": (models.SongRythm, "name", "song_rythm_id"),
}


def _song_metadata_definition(category: str):
    definition = SONG_METADATA_MODELS.get(category)
    if definition is None:
        raise HTTPException(status_code=404, detail="Song metadata category not found")
    return definition


def _song_metadata_value(category: str, payload: schemas.SongMetadataCreate | schemas.SongMetadataUpdate) -> str | None:
    model, field, _song_field = _song_metadata_definition(category)
    value = getattr(payload, field)
    other_value = payload.storage_path if field == "name" else payload.name
    if other_value is not None:
        raise HTTPException(status_code=422, detail=f"{field} is required for this category")
    value = value.strip() if value is not None else None
    if field == "name" and not value:
        raise HTTPException(status_code=422, detail="Name must not be empty")
    if field == "storage_path" and value == "":
        value = None
    if field == "storage_path" and value is None and not (payload.notes or "").strip():
        raise HTTPException(status_code=422, detail="Storage path or notes must be provided")
    return value


@router.post("/song-metadata/{category}")
def create_song_metadata(
    category: str,
    payload: schemas.SongMetadataCreate,
    db: Session = Depends(auth.get_db),
):
    model, field, _song_field = _song_metadata_definition(category)
    value = _song_metadata_value(category, payload)
    if value is not None and db.query(model).filter(getattr(model, field) == value).first():
        raise HTTPException(status_code=400, detail="Song metadata already exists")
    item = model(**{field: value, "notes": payload.notes})
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.put("/song-metadata/{category}/{item_id}")
def update_song_metadata(
    category: str,
    item_id: int,
    payload: schemas.SongMetadataUpdate,
    db: Session = Depends(auth.get_db),
):
    model, field, _song_field = _song_metadata_definition(category)
    item = db.query(model).filter(model.id == item_id).first()
    if item is None:
        raise HTTPException(status_code=404, detail="Song metadata not found")
    value = _song_metadata_value(category, payload)
    if value is not None and db.query(model).filter(
        getattr(model, field) == value, model.id != item_id
    ).first():
        raise HTTPException(status_code=400, detail="Song metadata already exists")
    setattr(item, field, value)
    item.notes = payload.notes
    db.commit()
    db.refresh(item)
    return item


@router.delete("/song-metadata/{category}/{item_id}")
def delete_song_metadata(category: str, item_id: int, db: Session = Depends(auth.get_db)):
    model, _field, song_field = _song_metadata_definition(category)
    item = db.query(model).filter(model.id == item_id).first()
    if item is None:
        raise HTTPException(status_code=404, detail="Song metadata not found")
    if db.query(models.Song).filter(getattr(models.Song, song_field) == item_id).first():
        raise HTTPException(status_code=409, detail="Song metadata is used by a song")
    soft_delete(db, item)
    db.commit()
    return {"message": "Song metadata deleted"}


@router.post("/collections", response_model=schemas.CollectionOut)
def create_collection(collection: schemas.CollectionCreate, db: Session = Depends(auth.get_db)):
    existing = db.query(models.Collection).filter(models.Collection.name == collection.name).first()
    if existing:
        raise HTTPException(status_code=400, detail="Collection already exists")
    db_collection = models.Collection(**collection.model_dump())
    db.add(db_collection)
    db.commit()
    db.refresh(db_collection)
    return db_collection


@router.put("/collections/{collection_id}", response_model=schemas.CollectionOut)
def update_collection(collection_id: int, collection: schemas.CollectionUpdate, db: Session = Depends(auth.get_db)):
    db_collection = db.query(models.Collection).filter(models.Collection.id == collection_id).first()
    if not db_collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    duplicate = (
        db.query(models.Collection)
        .filter(models.Collection.name == collection.name, models.Collection.id != collection_id)
        .first()
    )
    if duplicate:
        raise HTTPException(status_code=400, detail="Collection already exists")
    for key, value in collection.model_dump().items():
        setattr(db_collection, key, value)
    db.commit()
    db.refresh(db_collection)
    return db_collection


@router.delete("/collections/{collection_id}")
def delete_collection(collection_id: int, db: Session = Depends(auth.get_db)):
    db_collection = db.query(models.Collection).filter(models.Collection.id == collection_id).first()
    if not db_collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    soft_delete(db, db_collection)
    db.commit()
    return {"message": "Collection deleted"}


@router.get("/songs", response_model=list[schemas.SongOut])
def list_songs(request: Request, view: str | None = None, db: Session = Depends(auth.get_db)):
    user = auth.get_current_user(request, db)
    mode = (view or "").lower()
    user_id = user.get("user_id")
    query = db.query(models.Song).options(selectinload(models.Song.collections))
    if not (auth.is_admin(user.get("user_group")) or (mode == "editor" and auth.is_editor_or_admin(user.get("user_group")))):
        if user_id is None:
            return []
        accessible_song_ids = _user_accessible_song_ids(db, user_id)
        if not accessible_song_ids:
            return []
        query = query.filter(models.Song.id.in_(sorted(accessible_song_ids)))

    songs = query.order_by(models.Song.name.asc()).all()
    groups_by_song: dict[int, list[schemas.GroupOut]] = {}
    if user_id is not None and songs:
        group_query = (
            db.query(models.Score.song_id, models.Group.id, models.Group.name, models.Group.notes)
            .join(models.Song, models.Song.id == models.Score.song_id)
            .join(models.Instrument, models.Instrument.id == models.Score.instrument_id)
            .join(models.GroupInstrumentMembership, models.GroupInstrumentMembership.instrument_id == models.Score.instrument_id)
        )
        if auth.is_admin(user.get("user_group")):
            group_query = group_query.join(
                models.Group, models.Group.id == models.GroupInstrumentMembership.group_id
            )
        else:
            group_query = (
                group_query
                .join(models.UserGroupMembership, models.UserGroupMembership.group_id == models.GroupInstrumentMembership.group_id)
                .join(models.Group, models.Group.id == models.UserGroupMembership.group_id)
                .filter(
                    models.UserGroupMembership.user_id == user_id,
                    models.UserGroupMembership.deleted_at.is_(None),
                )
            )
        rows = (
            group_query
            .filter(
                models.Song.deleted_at.is_(None),
                models.Score.deleted_at.is_(None),
                models.Instrument.deleted_at.is_(None),
                models.GroupInstrumentMembership.deleted_at.is_(None),
                models.Group.deleted_at.is_(None),
            )
            .distinct()
            .order_by(models.Group.name.asc(), models.Group.id.asc())
            .all()
        )
        for song_id, group_id, name, notes in rows:
            groups_by_song.setdefault(song_id, []).append(schemas.GroupOut(id=group_id, name=name, notes=notes))
    result = []
    for song in songs:
        output = schemas.SongOut.model_validate(song)
        output.my_groups = groups_by_song.get(song.id, [])
        result.append(output)
    return result


def _validate_song_metadata_references(payload: Any, db: Session) -> None:
    references = (
        ("physical_storage_id", models.SongStoragePhysical),
        ("ensemble_id", models.Ensemble),
        ("kind_of_song_id", models.KindOfSong),
        ("difficulty_level_id", models.DifficultyLevel),
        ("song_rythm_id", models.SongRythm),
    )
    for field, model in references:
        value = getattr(payload, field)
        if value is not None and db.query(model).filter(model.id == value).first() is None:
            raise HTTPException(status_code=404, detail=f"{field} reference not found")


@router.post("/songs", response_model=schemas.SongOut)
def create_song(song: schemas.SongCreate, db: Session = Depends(auth.get_db)):
    _validate_song_metadata_references(song, db)
    db_song = models.Song(**song.model_dump())
    db.add(db_song)
    db.commit()
    db.refresh(db_song)
    return db_song


@router.put("/songs/{song_id}", response_model=schemas.SongOut)
def update_song(song_id: int, song: schemas.SongUpdate, db: Session = Depends(auth.get_db)):
    db_song = db.query(models.Song).options(selectinload(models.Song.collections)).filter(models.Song.id == song_id).first()
    if not db_song:
        raise HTTPException(status_code=404, detail="Song not found")

    _validate_song_metadata_references(song, db)
    old_name = db_song.name
    for key, value in song.model_dump().items():
        setattr(db_song, key, value)
    _commit_song_update(db, db_song, old_name)
    db.refresh(db_song)
    return db_song


@router.patch("/songs/{song_id}", response_model=schemas.SongOut)
def patch_song(song_id: int, song: schemas.SongPatch, db: Session = Depends(auth.get_db)):
    db_song = db.query(models.Song).options(selectinload(models.Song.collections)).filter(models.Song.id == song_id).first()
    if not db_song:
        raise HTTPException(status_code=404, detail="Song not found")

    _validate_song_metadata_references(song, db)
    old_name = db_song.name
    for key, value in song.model_dump(exclude_unset=True).items():
        setattr(db_song, key, value)
    _commit_song_update(db, db_song, old_name)
    db.refresh(db_song)
    return db_song


@router.put("/songs/{song_id}/collections", response_model=schemas.SongOut)
def update_song_collections(
    song_id: int,
    payload: schemas.SongCollectionsUpdate,
    db: Session = Depends(auth.get_db),
):
    db_song = db.query(models.Song).options(selectinload(models.Song.collections)).filter(models.Song.id == song_id).first()
    if not db_song:
        raise HTTPException(status_code=404, detail="Song not found")

    collections = []
    if payload.collection_ids:
        collections = (
            db.query(models.Collection).filter(models.Collection.id.in_(payload.collection_ids)).order_by(models.Collection.name.asc()).all()
        )
        if len(collections) != len(set(payload.collection_ids)):
            raise HTTPException(status_code=404, detail="One or more collections not found")
    assignments = db.query(models.SongCollection).filter_by(song_id=song_id).all()
    desired_collection_ids = {collection.id for collection in collections}
    for assignment in assignments:
        if assignment.collection_id not in desired_collection_ids:
            soft_delete(db, assignment)
    active_collection_ids = {assignment.collection_id for assignment in assignments}
    for collection_id in desired_collection_ids - active_collection_ids:
        if restore_tombstone(db, models.SongCollection, song_id=song_id, collection_id=collection_id):
            continue
        db.add(models.SongCollection(song_id=song_id, collection_id=collection_id))
    db.commit()
    db.refresh(db_song)
    return db_song


@router.delete("/songs/{song_id}")
def delete_song(song_id: int, db: Session = Depends(auth.get_db)):
    db_song = db.query(models.Song).filter(models.Song.id == song_id).first()
    if not db_song:
        raise HTTPException(status_code=404, detail="Song not found")

    moved: list[tuple[Path, Path]] = []
    try:
        _archive_song_score_files(db, db_song, moved)
        soft_delete(db, db_song)
        db.commit()
    except Exception:
        try:
            db.rollback()
        finally:
            _restore_archived_score_files(moved)
        raise
    _remove_empty_score_directories(moved)
    return {"message": "Song deleted"}


@router.get("/storage/status", response_model=schemas.StorageStatusOut)
def get_storage_status(db: Session = Depends(auth.get_db)):
    return schemas.StorageStatusOut(
        has_changes=False,
        database_tree_hash="",
        filesystem_tree_hash="",
        database_file_count=0,
        filesystem_file_count=0,
        added_files=[],
        removed_files=[],
        changed_files=[],
        unmatched_files=[],
    )


@router.post("/storage/rescrape", response_model=schemas.StorageRescrapeOut)
def rescrape_storage(db: Session = Depends(auth.get_db)):
    empty_status = schemas.StorageRescrapeOut(
        has_changes=False,
        database_tree_hash="",
        filesystem_tree_hash="",
        database_file_count=0,
        filesystem_file_count=0,
        added_files=[],
        removed_files=[],
        changed_files=[],
        unmatched_files=[],
        created_scores=0,
        updated_scores=0,
        removed_scores=0,
    )
    return empty_status


@router.get("/sync/status", dependencies=[Depends(user_is_admin)])
def get_sync_admin_status(db: Session = Depends(auth.get_db)):
    peers = db.scalars(select(models.SyncPeer).order_by(models.SyncPeer.peer_id)).all()
    cursors = {
        cursor.peer_id: cursor
        for cursor in db.scalars(select(models.SyncCursor)).all()
    }
    interval = sync_worker.sync_interval_seconds()
    selected_peer_ids = sync_worker.configured_peer_ids()
    stale_after = max(interval * 3, 60)
    now = datetime.now(timezone.utc)
    peer_status = []
    active_last_sent = []
    for peer in peers:
        cursor = cursors.get(peer.peer_id)
        last_success = cursor.last_success_at if cursor else None
        last_success_utc = last_success
        if last_success_utc is not None and last_success_utc.tzinfo is None:
            last_success_utc = last_success_utc.replace(tzinfo=timezone.utc)
        worker_configured = selected_peer_ids is None or peer.peer_id in selected_peer_ids
        if not peer.active:
            reachability = "paused"
        elif not worker_configured:
            reachability = "not_configured"
        elif last_success_utc is None:
            reachability = "unknown"
        elif (now - last_success_utc).total_seconds() <= stale_after:
            reachability = "reachable"
        else:
            reachability = "unreachable"
        if peer.active and worker_configured:
            active_last_sent.append(cursor.last_sent if cursor else 0)
        peer_status.append({
            "peer_id": peer.peer_id,
            "url": peer.url,
            "credentials_reference": peer.credentials_reference,
            "active": peer.active,
            "worker_configured": worker_configured,
            "reachability": reachability,
            "last_successful_sync": _isoformat_utc(last_success),
            "last_sent": cursor.last_sent if cursor else 0,
            "last_received": cursor.last_received if cursor else 0,
        })

    latest_sequence = db.scalar(select(models.ChangeLog.seq).order_by(models.ChangeLog.seq.desc()).limit(1)) or 0
    pending_changes = 0
    if active_last_sent:
        pending_changes = db.scalar(
            select(func.count())
            .select_from(models.ChangeLog)
            .where(models.ChangeLog.seq > min(active_last_sent))
        ) or 0
    else:
        pending_changes = db.scalar(
            select(func.count()).select_from(models.ChangeLog)
        ) or 0
    open_conflict_count = db.scalar(
        select(func.count())
        .select_from(models.SyncConflict)
        .where(models.SyncConflict.status == "open")
    ) or 0
    return {
        "enabled": sync_worker.sync_enabled(),
        "pending_changes": pending_changes,
        "open_conflicts": open_conflict_count,
        "latest_change": latest_sequence,
        "peers": peer_status,
    }


@router.post("/sync/peers", status_code=201, dependencies=[Depends(user_is_admin)])
def create_sync_peer(payload: SyncPeerCreate, db: Session = Depends(auth.get_db)):
    peer_id = _validate_sync_peer(payload.peer_id, payload.url, payload.credentials_reference)
    try:
        local_node_id = sync_service.get_local_node_id(db)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="Lokale Node-Identität ist nicht konfiguriert") from exc
    if peer_id == local_node_id:
        raise HTTPException(status_code=422, detail="Die lokale Node kann nicht als Peer hinzugefügt werden")
    if db.get(models.SyncPeer, peer_id) is not None:
        raise HTTPException(status_code=409, detail="Peer ist bereits vorhanden")
    peer = models.SyncPeer(
        peer_id=peer_id,
        url=payload.url,
        credentials_reference=payload.credentials_reference,
        active=True,
    )
    db.add(peer)
    db.commit()
    return {
        "peer_id": peer.peer_id,
        "url": peer.url,
        "credentials_reference": peer.credentials_reference,
        "active": peer.active,
    }


@router.put("/sync/peers/{peer_id}", dependencies=[Depends(user_is_admin)])
def update_sync_peer(peer_id: str, payload: SyncPeerUpdate, db: Session = Depends(auth.get_db)):
    peer = db.get(models.SyncPeer, peer_id)
    if peer is None:
        raise HTTPException(status_code=404, detail="Peer nicht gefunden")
    changes = payload.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        raise HTTPException(status_code=422, detail="Peer-Felder dürfen nicht auf null gesetzt werden")
    url = changes.get("url", peer.url)
    credentials_reference = changes.get("credentials_reference", peer.credentials_reference)
    if "url" in changes or "credentials_reference" in changes or changes.get("active") is True:
        if url is None or credentials_reference is None:
            raise HTTPException(status_code=422, detail="Aktive Peers benötigen URL und Schlüsselverweis")
        _validate_sync_peer(peer.peer_id, url, credentials_reference)
    for field, value in changes.items():
        setattr(peer, field, value)
    db.commit()
    return {
        "peer_id": peer.peer_id,
        "url": peer.url,
        "credentials_reference": peer.credentials_reference,
        "active": peer.active,
    }


@router.delete("/sync/peers/{peer_id}", dependencies=[Depends(user_is_admin)])
def delete_sync_peer(peer_id: str, db: Session = Depends(auth.get_db)):
    peer = db.get(models.SyncPeer, peer_id)
    if peer is None:
        raise HTTPException(status_code=404, detail="Peer nicht gefunden")
    db.delete(peer)
    db.commit()
    if peer.credentials_reference and peer.credentials_reference.startswith(key_store.PREFIX):
        key_store.delete(peer.credentials_reference)
    return {"peer_id": peer_id, "deleted": True}


@router.post("/sync/pairing-codes", status_code=201, dependencies=[Depends(user_is_admin)])
def create_pairing_code():
    code, expires_at = pairing.create_code()
    return {"code": code, "expires_at": expires_at.isoformat()}


@router.get("/sync/conflicts", dependencies=[Depends(user_is_admin)])
def get_sync_conflicts(db: Session = Depends(auth.get_db)):
    conflicts = db.scalars(
        select(models.SyncConflict)
        .where(models.SyncConflict.status == "open")
        .order_by(models.SyncConflict.detected_at.desc())
        .limit(500)
    ).all()
    return [
        {
            "conflict_id": conflict.conflict_id,
            "table_name": conflict.table_name,
            "record_uuid": conflict.record_uuid,
            "remote_node_id": conflict.remote_node_id,
            "reason": conflict.reason,
            "detected_at": _isoformat_utc(conflict.detected_at),
        }
        for conflict in conflicts
    ]


@router.post("/sync/conflicts/{conflict_id}/resolve", dependencies=[Depends(user_is_admin)])
def resolve_sync_conflict(
    conflict_id: str,
    payload: SyncConflictResolution,
    db: Session = Depends(auth.get_db),
):
    conflict = db.get(models.SyncConflict, conflict_id)
    if conflict is None:
        raise HTTPException(status_code=404, detail="Konflikt nicht gefunden")
    if conflict.status == "open":
        conflict.status = "resolved"
        conflict.resolution = payload.resolution
        conflict.resolved_at = datetime.now(timezone.utc)
        db.commit()
    return {"conflict_id": conflict_id, "status": conflict.status}


@router.get("/sync/blobs", dependencies=[Depends(user_is_admin)])
def get_sync_blob_status(db: Session = Depends(auth.get_db)):
    scores = db.scalars(
        select(models.Score).where(
            models.Score.deleted_at.is_(None),
            models.Score.file_hash.is_not(None),
        )
    ).all()
    missing = {}
    available_hashes = {}
    for score in scores:
        digest = score.file_hash
        if digest is None:
            continue
        if digest not in available_hashes:
            canonical_path = sync_service.file_blob_path(digest)
            available_hashes[digest] = (
                canonical_path.is_file()
                or sync_service.find_score_blob(db, digest) is not None
            )
        if available_hashes[digest]:
            continue
        blob = db.get(models.FileBlob, digest)
        missing.setdefault(digest, {
            "sha256": digest,
            "status": blob.status if blob else "missing",
            "size_bytes": blob.size_bytes if blob else None,
            "score_ids": [],
        })["score_ids"].append(score.id)
    return list(missing.values())


@router.get("/scores", response_model=list[schemas.ScoreOut])
def list_scores(request: Request, song_id: int | None = None, view: str | None = None, db: Session = Depends(auth.get_db)):
    user = auth.get_current_user(request, db)
    mode = (view or "").lower()
    if auth.is_admin(user.get("user_group")) or (mode == "editor" and auth.is_editor_or_admin(user.get("user_group"))):
        query = (
            db.query(models.Score, models.Song, models.Instrument)
            .join(models.Song, models.Song.id == models.Score.song_id)
            .join(models.Instrument, models.Instrument.id == models.Score.instrument_id)
        )
    else:
        user_id = user.get("user_id")
        if user_id is None:
            return []
        allowed_instrument_ids = _user_allowed_instrument_ids(db, user_id)
        if not allowed_instrument_ids:
            return []
        query = (
            db.query(models.Score, models.Song, models.Instrument)
            .join(models.Song, models.Song.id == models.Score.song_id)
            .join(models.Instrument, models.Instrument.id == models.Score.instrument_id)
            .filter(models.Instrument.id.in_(allowed_instrument_ids))
        )

    if song_id is not None:
        query = query.filter(models.Score.song_id == song_id)
    rows = query.order_by(models.Song.name.asc(), models.Instrument.instrument_name.asc()).all()
    return [_score_to_out(score, song, instrument) for score, song, instrument in rows]


@router.post("/scores", response_model=schemas.ScoreOut)
def create_score(score: schemas.ScoreCreate, db: Session = Depends(auth.get_db)):
    song = db.query(models.Song).filter(models.Song.id == score.song_id).first()
    if not song:
        raise HTTPException(status_code=404, detail="Song not found")
    instrument = db.query(models.Instrument).filter(models.Instrument.id == score.instrument_id).first()
    if not instrument:
        raise HTTPException(status_code=404, detail="Instrument not found")

    db_score = models.Score(**score.model_dump())
    if db_score.storage_path:
        file_path = _absolute_score_storage_path(db_score.storage_path)
        if file_path.exists():
            db_score.file_hash = _hash_file(file_path)
    db.add(db_score)
    db.commit()
    db.refresh(db_score)
    return _score_to_out(db_score, song, instrument)


@router.post("/scores/upload/preview", response_model=schemas.ScoreUploadPreviewOut)
def upload_score_pdf_preview(
    request: Request,
    song_id: int = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(auth.get_db),
):
    song = db.query(models.Song).filter(models.Song.id == song_id).first()
    if not song:
        raise HTTPException(status_code=404, detail="Song not found")
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing file name")
    if Path(file.filename).suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")

    file.file.seek(0)
    signature = file.file.read(5)
    file.file.seek(0)
    if signature != b"%PDF-":
        raise HTTPException(status_code=400, detail="Only valid PDF files are allowed")

    upload_token = secrets.token_urlsafe(24)
    source_file = _preview_pdf_path(upload_token)
    _save_uploaded_source(source_file, file)

    completed = False
    try:
        reader = _read_uploaded_pdf(source_file)
        page_count = len(reader.pages)
        chapters = _preview_chapters_from_pdf(reader, db, song_name=song.name)
        pages = _page_previews(source_file, reader, chapters)
        chapter_previews = _chapter_previews(source_file, reader, chapters)
        completed = True
    finally:
        if not completed:
            source_file.unlink(missing_ok=True)

    metadata = {
        "upload_token": upload_token,
        "owner_id": _upload_user_id(request, db),
        "song_id": song_id,
        "kind": "score",
        "source_hash": _hash_file(source_file),
        "source_filename": file.filename,
        "page_count": page_count,
        "chapters": chapters,
    }
    _save_preview_metadata(upload_token, source_file, metadata)

    return schemas.ScoreUploadPreviewOut(
        upload_token=upload_token,
        source_filename=file.filename,
        page_count=page_count,
        pages=pages,
        chapters=chapter_previews,
    )


@router.post("/songs/upload/merge", response_class=Response)
def merge_new_song_pdfs(files: list[UploadFile] = File(...)):
    writer = PdfWriter()
    for file in files:
        filename = Path(file.filename or "").name
        if not filename or Path(filename).suffix.lower() != ".pdf":
            raise HTTPException(status_code=400, detail=f"Ungültiger PDF-Dateiname: {filename}")
        file.file.seek(0)
        if file.file.read(5) != b"%PDF-":
            raise HTTPException(status_code=400, detail=f"Ungültige PDF-Datei: {filename}")
        file.file.seek(0)
        try:
            reader = PdfReader(file.file)
            if reader.is_encrypted:
                raise HTTPException(status_code=400, detail=f"Verschlüsselte PDF-Datei: {filename}")
            if not len(reader.pages):
                raise HTTPException(status_code=400, detail=f"PDF enthält keine Seiten: {filename}")
            start_page = len(writer.pages)
            writer.append(reader, import_outline=False)
            writer.add_outline_item(Path(filename).stem, start_page)
        except (PyPdfError, ValueError, EOFError) as exc:
            raise HTTPException(status_code=400, detail=f"PDF-Datei konnte nicht gelesen werden: {filename}") from exc

    output = io.BytesIO()
    writer.write(output)
    return Response(content=output.getvalue(), media_type="application/pdf")


@router.post("/songs/upload/preview", response_model=schemas.SongUploadPreviewOut)
def upload_new_song_pdf_preview(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(auth.get_db),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing file name")
    if Path(file.filename).suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")

    file.file.seek(0)
    signature = file.file.read(5)
    file.file.seek(0)
    if signature != b"%PDF-":
        raise HTTPException(status_code=400, detail="Only valid PDF files are allowed")

    upload_token = secrets.token_urlsafe(24)
    source_file = _preview_pdf_path(upload_token)
    _save_uploaded_source(source_file, file)

    completed = False
    try:
        reader = _read_uploaded_pdf(source_file)
        page_count = len(reader.pages)
        song_metadata = _extract_song_metadata_from_pdf(reader, file.filename, source_file=source_file)
        chapters = _preview_chapters_from_pdf(reader, db, song_name=song_metadata.get("name"))
        pages = _page_previews(source_file, reader, chapters)
        chapter_previews = _chapter_previews(source_file, reader, chapters)
        completed = True
    finally:
        if not completed:
            source_file.unlink(missing_ok=True)
    metadata = {
        "upload_token": upload_token,
        "owner_id": _upload_user_id(request, db),
        "kind": "song",
        "source_hash": _hash_file(source_file),
        "source_filename": file.filename,
        "page_count": page_count,
        "chapters": chapters,
        "song_metadata": song_metadata,
    }
    _save_preview_metadata(upload_token, source_file, metadata)

    return schemas.SongUploadPreviewOut(
        upload_token=upload_token,
        source_filename=file.filename,
        page_count=page_count,
        pages=pages,
        suggested_song_name=song_metadata.get("name"),
        suggested_composer=song_metadata.get("composer"),
        suggested_arrangement=song_metadata.get("arrangement"),
        chapters=chapter_previews,
    )


@router.post("/songs/upload/suggestions")
def suggest_local_song_pdf_metadata(
    payload: schemas.LocalPdfSuggestionsRequest,
    db: Session = Depends(auth.get_db),
):
    if any(len(title) > 512 for title in payload.chapter_titles):
        raise HTTPException(status_code=422, detail="Kapitelname ist zu lang.")
    reader = SimpleNamespace(metadata=SimpleNamespace(title=payload.title, author=payload.author))
    lines = _normalize_candidate_lines([(line.text, line.height) for line in payload.lines])
    metadata = _extract_song_metadata_from_pdf(reader, payload.filename, candidate_lines=lines)
    instruments = db.query(models.Instrument).all()
    by_name = {_normalize_part_name(instrument.instrument_name): instrument for instrument in instruments}
    matches = [
        _match_instrument_by_outline_title(title, by_name, song_name=metadata["name"])
        for title in payload.chapter_titles
    ]
    return {
        "suggested_song_name": metadata["name"],
        "suggested_composer": metadata["composer"],
        "suggested_arrangement": metadata["arrangement"],
        "instruments": [
            {"id": match.id, "name": match.instrument_name, "tuning": match.instrument_tuning}
            if match else None for match in matches
        ],
    }


@router.post("/songs/upload/commit-file", response_model=schemas.SongUploadCommitOut)
def commit_local_song_pdf(
    request: Request,
    file: UploadFile = File(...),
    data: str = Form(...),
    db: Session = Depends(auth.get_db),
):
    try:
        payload = schemas.LocalSongUploadCommitRequest.model_validate_json(data)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="Ungültige Upload-Daten.") from exc
    if not file.filename or Path(file.filename).suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")
    file.file.seek(0)
    if file.file.read(5) != b"%PDF-":
        raise HTTPException(status_code=400, detail="Only valid PDF files are allowed")
    file.file.seek(0)
    token = secrets.token_urlsafe(24)
    source_file = _preview_pdf_path(token)
    metadata_path = _preview_metadata_path(token)
    _save_uploaded_source(source_file, file)
    try:
        reader = _read_uploaded_pdf(source_file)
        page_count = len(reader.pages)
        chapters = [chapter.model_dump() for chapter in payload.chapters]
        if any(chapter["end_page"] <= chapter["start_page"] or chapter["end_page"] > page_count for chapter in chapters):
            raise HTTPException(status_code=400, detail="Ungültiger Kapitelbereich.")
        if any(not any(chapter["start_page"] <= page < chapter["end_page"] for chapter in chapters)
               for page in range(page_count)):
            raise HTTPException(status_code=400, detail="Nicht alle Seiten sind einem Kapitel zugeordnet.")
        metadata = {
            "owner_id": _upload_user_id(request, db),
            "kind": "song",
            "source_hash": _hash_file(source_file),
            "source_filename": Path(file.filename).name,
            "page_count": page_count,
            "chapters": chapters,
        }
        _save_preview_metadata(token, source_file, metadata)
        commit_data = payload.model_dump(exclude={"chapters", "upload_token"})
        commit_data["upload_token"] = token
        return upload_new_song_pdf_commit(
            schemas.SongUploadCommitRequest.model_validate(commit_data), request, db
        )
    finally:
        source_file.unlink(missing_ok=True)
        metadata_path.unlink(missing_ok=True)


@router.post("/scores/upload/commit-file", response_model=list[schemas.ScoreOut])
def commit_local_score_pdf(
    request: Request,
    file: UploadFile = File(...),
    data: str = Form(...),
    db: Session = Depends(auth.get_db),
):
    try:
        payload = schemas.LocalScoreUploadCommitRequest.model_validate_json(data)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="Ungültige Upload-Daten.") from exc
    if not file.filename or Path(file.filename).suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")
    file.file.seek(0)
    if file.file.read(5) != b"%PDF-":
        raise HTTPException(status_code=400, detail="Only valid PDF files are allowed")
    file.file.seek(0)

    token = secrets.token_urlsafe(24)
    source_file = _preview_pdf_path(token)
    metadata_path = _preview_metadata_path(token)
    _save_uploaded_source(source_file, file)
    try:
        reader = _read_uploaded_pdf(source_file)
        page_count = len(reader.pages)
        chapters = [chapter.model_dump() for chapter in payload.chapters]
        if any(chapter["end_page"] <= chapter["start_page"] or chapter["end_page"] > page_count for chapter in chapters):
            raise HTTPException(status_code=400, detail="Ungültiger Kapitelbereich.")
        if any(not any(chapter["start_page"] <= page < chapter["end_page"] for chapter in chapters)
               for page in range(page_count)):
            raise HTTPException(status_code=400, detail="Nicht alle Seiten sind einem Kapitel zugeordnet.")
        metadata = {
            "owner_id": _upload_user_id(request, db),
            "kind": "score",
            "song_id": payload.song_id,
            "source_hash": _hash_file(source_file),
            "source_filename": Path(file.filename).name,
            "page_count": page_count,
            "chapters": chapters,
        }
        _save_preview_metadata(token, source_file, metadata)
        commit_data = payload.model_dump(exclude={"chapters"})
        commit_data["upload_token"] = token
        return upload_score_pdf_commit(
            schemas.ScoreUploadCommitRequest.model_validate(commit_data), request, db
        )
    finally:
        source_file.unlink(missing_ok=True)
        metadata_path.unlink(missing_ok=True)


@router.post("/scores/upload/commit", response_model=list[schemas.ScoreOut])
def upload_score_pdf_commit(
    payload: schemas.ScoreUploadCommitRequest,
    request: Request,
    db: Session = Depends(auth.get_db),
):
    uploaded_by_user_id = _upload_user_id(request, db)
    song = db.query(models.Song).filter(models.Song.id == payload.song_id).first()
    if not song:
        raise HTTPException(status_code=404, detail="Song not found")

    source_file = _preview_pdf_path(payload.upload_token)
    if not source_file.exists():
        raise HTTPException(status_code=404, detail="Upload file not found")

    metadata = _load_preview_metadata(payload.upload_token)
    if metadata.get("owner_id") != uploaded_by_user_id or metadata.get("kind") != "score" or metadata.get("song_id") != payload.song_id:
        raise HTTPException(status_code=400, detail="Upload-Sitzung ungültig. Bitte die PDF erneut einlesen.")
    if metadata.get("source_hash") != _hash_file(source_file):
        raise HTTPException(status_code=400, detail="Die PDF wurde verändert. Bitte erneut einlesen.")
    chapters = metadata.get("chapters", [])
    source_filename = metadata.get("source_filename")
    if not isinstance(source_filename, str) or not source_filename:
        raise HTTPException(status_code=400, detail="Upload session is missing the original filename")
    if not isinstance(chapters, list) or not chapters:
        raise HTTPException(status_code=400, detail="Upload session has no chapter data")

    mappings_by_index = _validate_chapter_mappings(chapters, payload.mappings)
    created_scores = _create_scores_from_chapters(
        song=song,
        source_file=source_file,
        chapters=chapters,
        mappings_by_index=mappings_by_index,
        notes=payload.notes,
        db=db,
        page_regions=payload.page_regions,
    )

    _commit_score_upload(
        source_file,
        source_filename=source_filename,
        song=song,
        uploaded_by_user_id=uploaded_by_user_id,
        db=db,
        created_scores=created_scores,
    )
    if source_file.exists():
        source_file.unlink()
    metadata_path = _preview_metadata_path(payload.upload_token)
    if metadata_path.exists():
        metadata_path.unlink()

    result: list[schemas.ScoreOut] = []
    for score, instrument in created_scores:
        db.refresh(score)
        result.append(_score_to_out(score, song, instrument))
    return result


@router.post("/songs/upload/commit", response_model=schemas.SongUploadCommitOut)
def upload_new_song_pdf_commit(
    payload: schemas.SongUploadCommitRequest,
    request: Request,
    db: Session = Depends(auth.get_db),
):
    uploaded_by_user_id = _upload_user_id(request, db)
    source_file = _preview_pdf_path(payload.upload_token)
    if not source_file.exists():
        raise HTTPException(status_code=404, detail="Upload file not found")

    metadata = _load_preview_metadata(payload.upload_token)
    if metadata.get("owner_id") != uploaded_by_user_id or metadata.get("kind") != "song":
        raise HTTPException(status_code=400, detail="Upload-Sitzung ungültig. Bitte die PDF erneut einlesen.")
    if metadata.get("source_hash") != _hash_file(source_file):
        raise HTTPException(status_code=400, detail="Die PDF wurde verändert. Bitte erneut einlesen.")
    chapters = metadata.get("chapters", [])
    source_filename = metadata.get("source_filename")
    if not isinstance(source_filename, str) or not source_filename:
        raise HTTPException(status_code=400, detail="Upload session is missing the original filename")
    if not isinstance(chapters, list) or not chapters:
        raise HTTPException(status_code=400, detail="Upload session has no chapter data")

    if payload.additional_chapters:
        if payload.page_regions is None:
            raise HTTPException(status_code=400, detail="Zusätzliche Stimmgruppen erfordern eine Seitenzuordnung.")
        page_count = metadata.get("page_count")
        if not isinstance(page_count, int) or page_count <= 0:
            raise HTTPException(status_code=400, detail="Upload session has invalid page count")
        for title in payload.additional_chapters:
            if not title.strip() or len(title) > 512:
                raise HTTPException(status_code=400, detail="Ungültiger Name für zusätzliche Stimmgruppe.")
        chapters = chapters + [
            {"chapter_title": title.strip(), "start_page": 0, "end_page": page_count}
            for title in payload.additional_chapters
        ]

    mappings_by_index = _validate_chapter_mappings(chapters, payload.mappings)

    song_name = payload.name.strip()
    if not song_name:
        raise HTTPException(status_code=400, detail="Song name must not be empty")

    _validate_song_metadata_references(payload, db)
    song = models.Song(
        name=song_name,
        tune=payload.tune.strip() if payload.tune and payload.tune.strip() else None,
        composer=payload.composer.strip() if payload.composer and payload.composer.strip() else None,
        arrangement=payload.arrangement.strip() if payload.arrangement and payload.arrangement.strip() else None,
        publisher=payload.publisher.strip() if payload.publisher and payload.publisher.strip() else None,
        physical_storage_id=payload.physical_storage_id,
        ensemble_id=payload.ensemble_id,
        kind_of_song_id=payload.kind_of_song_id,
        difficulty_level_id=payload.difficulty_level_id,
        song_rythm_id=payload.song_rythm_id,
        score_completed=payload.score_completed,
        song_with_solo=payload.song_with_solo,
        notes=None,
    )
    db.add(song)
    db.flush()
    created_scores = _create_scores_from_chapters(
        song=song,
        source_file=source_file,
        chapters=chapters,
        mappings_by_index=mappings_by_index,
        notes=payload.score_notes.strip() if payload.score_notes and payload.score_notes.strip() else None,
        db=db,
        page_regions=payload.page_regions,
    )

    _commit_score_upload(
        source_file,
        source_filename=source_filename,
        song=song,
        uploaded_by_user_id=uploaded_by_user_id,
        db=db,
        created_scores=created_scores,
    )
    db.refresh(song)
    if source_file.exists():
        source_file.unlink()
    metadata_path = _preview_metadata_path(payload.upload_token)
    if metadata_path.exists():
        metadata_path.unlink()

    result_scores: list[schemas.ScoreOut] = []
    for score, instrument in created_scores:
        db.refresh(score)
        result_scores.append(_score_to_out(score, song, instrument))

    return schemas.SongUploadCommitOut(song=song, scores=result_scores)


@router.post("/scores/upload", response_model=list[schemas.ScoreOut])
def upload_score_pdf(
    request: Request,
    song_id: int = Form(...),
    instrument_id: int | None = Form(None),
    instrument_name: str | None = Form(None),
    instrument_tuning: str | None = Form(None),
    file: UploadFile = File(...),
    notes: str | None = Form(None),
    db: Session = Depends(auth.get_db),
):
    song = db.query(models.Song).filter(models.Song.id == song_id).first()
    if not song:
        raise HTTPException(status_code=404, detail="Song not found")
    fallback_tuning = (instrument_tuning or "C").strip() or "C"
    fallback_instrument: models.Instrument | None = None
    if instrument_id is not None:
        fallback_instrument = db.query(models.Instrument).filter(models.Instrument.id == instrument_id).first()
        if not fallback_instrument:
            raise HTTPException(status_code=404, detail="Instrument not found")
    elif instrument_name:
        fallback_instrument = _get_or_create_instrument(db, instrument_name, fallback_tuning)
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing file name")
    if Path(file.filename).suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="Only PDF files are allowed")

    file.file.seek(0)
    signature = file.file.read(5)
    file.file.seek(0)
    if signature != b"%PDF-":
        raise HTTPException(status_code=400, detail="Only valid PDF files are allowed")

    upload_dir = SCORES_UPLOAD_DIR / "_incoming"
    upload_dir.mkdir(parents=True, exist_ok=True)
    source_name = _safe_filename_part(Path(file.filename).stem)
    timestamp = datetime.utcnow().strftime("%Y%m%d%H%M%S%f")
    source_file = upload_dir / f"{source_name}_{timestamp}.pdf"
    _save_uploaded_source(source_file, file)

    completed = False
    try:
        reader = _read_uploaded_pdf(source_file)
        completed = True
    finally:
        if not completed:
            source_file.unlink(missing_ok=True)
    outline_entries = _extract_outline_entries(reader)
    starts = [page_index for _, page_index in outline_entries if 0 <= page_index < len(reader.pages)]
    if starts and (min(starts) != 0 or len(starts) != len(set(starts))):
        source_file.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Bitte die Kapitelzuordnung in der PDF-Vorschau prüfen.")
    try:
        for page in reader.pages:
            width, height = displayed_size(page)
            if width / height >= 1.15 or height >= 1000 or page.get("/Annots"):
                raise HTTPException(status_code=400, detail="Bitte die Seitentrennung in der PDF-Vorschau prüfen.")
    except ValueError as exc:
        source_file.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        source_file.unlink(missing_ok=True)
        raise
    instruments = db.query(models.Instrument).all()
    instruments_by_normalized_name = {
        _normalize_part_name(instrument.instrument_name): instrument for instrument in instruments
    }

    matched_parts: list[tuple[int, models.Instrument]] = []
    for chapter_title, page_index in outline_entries:
        instrument = _match_instrument_by_outline_title(
            chapter_title, instruments_by_normalized_name, song_name=song.name
        )
        if not instrument:
            instrument = _get_or_create_instrument(db, chapter_title, fallback_tuning)
            instruments_by_normalized_name[_normalize_part_name(instrument.instrument_name)] = instrument
        if page_index < 0 or page_index >= len(reader.pages):
            continue
        matched_parts.append((page_index, instrument))

    matched_parts = sorted(matched_parts, key=lambda item: item[0])
    deduped_parts: list[tuple[int, models.Instrument]] = []
    seen: set[tuple[int, int]] = set()
    for page_index, instrument in matched_parts:
        key = (page_index, instrument.id)
        if key in seen:
            continue
        seen.add(key)
        deduped_parts.append((page_index, instrument))

    if deduped_parts:
        chapters = []
        mappings = {}
        for part_index, (start_page, instrument) in enumerate(deduped_parts):
            end_page = len(reader.pages)
            if part_index + 1 < len(deduped_parts):
                end_page = deduped_parts[part_index + 1][0]
            chapters.append({"chapter_title": instrument.instrument_name, "start_page": start_page, "end_page": end_page})
            mappings[part_index] = schemas.ScoreUploadMappingIn(chapter_index=part_index, instrument_id=instrument.id)
    else:
        if not fallback_instrument:
            source_file.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="Instrument is required when no chapter-based split is possible")
        chapters = [{"chapter_title": fallback_instrument.instrument_name, "start_page": 0, "end_page": len(reader.pages)}]
        mappings = {0: schemas.ScoreUploadMappingIn(chapter_index=0, instrument_id=fallback_instrument.id)}

    try:
        created_scores = _create_scores_from_chapters(
            song=song, source_file=source_file, chapters=chapters,
            mappings_by_index=mappings, notes=notes, db=db,
        )
        _commit_score_upload(
            source_file,
            source_filename=file.filename,
            song=song,
            uploaded_by_user_id=_upload_user_id(request, db),
            db=db,
            created_scores=created_scores,
        )
    finally:
        source_file.unlink(missing_ok=True)
    result: list[schemas.ScoreOut] = []
    for score, instrument in created_scores:
        db.refresh(score)
        result.append(_score_to_out(score, song, instrument))
    return result


@router.put("/scores/{score_id}", response_model=schemas.ScoreOut)
def update_score(score_id: int, score: schemas.ScoreUpdate, db: Session = Depends(auth.get_db)):
    db_score = db.query(models.Score).filter(models.Score.id == score_id).first()
    if not db_score:
        raise HTTPException(status_code=404, detail="Score not found")

    song = db.query(models.Song).filter(models.Song.id == score.song_id).first()
    if not song:
        raise HTTPException(status_code=404, detail="Song not found")
    instrument = db.query(models.Instrument).filter(models.Instrument.id == score.instrument_id).first()
    if not instrument:
        raise HTTPException(status_code=404, detail="Instrument not found")

    old_instrument_id = db_score.instrument_id
    old_storage_path = db_score.storage_path
    for key, value in score.model_dump().items():
        setattr(db_score, key, value)

    instrument_changed = old_instrument_id != db_score.instrument_id
    if instrument_changed and old_storage_path and Path(old_storage_path).suffix.lower() == ".pdf":
        source_path = _absolute_score_storage_path(old_storage_path)
        if source_path.exists():
            new_storage_path = _next_score_storage_relative_path(song, instrument, db)
            target_path = _absolute_score_storage_path(new_storage_path)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source_path), str(target_path))
            db_score.storage_path = new_storage_path
            db_score.file_hash = _hash_file(target_path)
            sync_service.register_score_blob(target_path, db_score.file_hash, db)
        elif db_score.storage_path:
            file_path = _absolute_score_storage_path(db_score.storage_path)
            db_score.file_hash = _hash_file(file_path) if file_path.exists() else None
            if file_path.is_file():
                sync_service.register_score_blob(file_path, db_score.file_hash, db)
        else:
            db_score.file_hash = None
    elif db_score.storage_path:
        file_path = _absolute_score_storage_path(db_score.storage_path)
        db_score.file_hash = _hash_file(file_path) if file_path.exists() else None
        if file_path.is_file():
            sync_service.register_score_blob(file_path, db_score.file_hash, db)
    db.commit()
    db.refresh(db_score)
    return _score_to_out(db_score, song, instrument)


@router.delete("/scores/{score_id}")
def delete_score(score_id: int, db: Session = Depends(auth.get_db)):
    db_score = db.query(models.Score).filter(models.Score.id == score_id).first()
    if not db_score:
        raise HTTPException(status_code=404, detail="Score not found")

    soft_delete(db, db_score)
    db.commit()
    return {"message": "Score deleted"}


@router.put("/trigger_password_reset/{user_id}")
def trigger_password_reset(user_id: int, db: Session = Depends(auth.get_db)):
    user_db = db.query(models.User).filter(models.User.id == user_id).first()
    if not user_db:
        raise HTTPException(status_code=404, detail="User not found")
    if not user_db.email:
        raise HTTPException(status_code=400, detail="User has no email address")

    try:
        mailer.send_email(
            db, user_db.email, "Passwort zurücksetzen",
            f"Für dein Konto wurde ein Passwort-Reset angefordert. "
            f"Der Link ist 15 Minuten gültig:\n{mailer.password_link(user_db)}",
        )
    except mailer.MailError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"message": "Password reset link sent"}
