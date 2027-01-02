import base64
import json
import struct
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import uuid

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import auth, models
from backend import database as database_module
from backend.database import SessionLocal
from backend.main import app
from backend.routers import admin

import backend.main as main_module


@pytest.fixture(autouse=True)
def use_in_memory_database(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    testing_session_local = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    models.Base.metadata.create_all(bind=engine)

    monkeypatch.setattr(database_module, "engine", engine)
    monkeypatch.setattr(database_module, "SessionLocal", testing_session_local)
    monkeypatch.setattr(auth.database, "engine", engine)
    monkeypatch.setattr(auth.database, "SessionLocal", testing_session_local)
    monkeypatch.setattr(main_module, "engine", engine)
    globals()["SessionLocal"] = testing_session_local

    yield

    models.Base.metadata.drop_all(bind=engine)


client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["sync"]["pending_changes"] == 0


def test_health_reports_sync_backlog_and_oldest_peer_sync(monkeypatch):
    peer_id = str(uuid.uuid4())
    old_success = datetime.now(timezone.utc) - timedelta(minutes=5)
    monkeypatch.setenv("SYNC_ENABLED", "true")
    with SessionLocal() as session:
        session.add(
            models.SyncPeer(
                peer_id=peer_id,
                url="https://peer.example",
                credentials_reference="SYNC_TEST_PEER_TOKEN",
            )
        )
        session.add(
            models.SyncCursor(
                peer_id=peer_id,
                last_sent=1,
                last_received=1,
                last_success_at=old_success,
            )
        )
        for sequence in (1, 2, 3):
            session.add(
                models.ChangeLog(
                    seq=sequence,
                    table_name="groups",
                    record_uuid=str(uuid.uuid4()),
                    operation="insert",
                    payload={},
                    hlc=sequence,
                    node_id=str(uuid.uuid4()),
                )
            )
        session.commit()

    sync = client.get("/health").json()["sync"]
    assert sync["enabled"] is True
    assert sync["active_peers"] == 1
    assert sync["pending_changes"] == 2
    assert sync["peers_without_success"] == 0
    assert sync["last_sync_age_seconds"] >= 300


def test_admin_can_create_user_without_optional_musician_fields():
    db = SessionLocal()
    admin_user = models.User(
        user_name="create_user_admin",
        user_pw="hashedpw",
        user_group="admin",
        email="create-user-admin@example.com",
        clear_name="Create User Admin",
        status="active",
    )
    db.add(admin_user)
    db.commit()
    token = auth.create_access_token({"sub": admin_user.user_name, "role": admin_user.user_group})

    response = client.post(
        "/admin/users",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "user_name": "created_user",
            "clear_name": "Created User",
            "email": "created-user@example.com",
            "user_pw": "Password123!",
            "user_group": "user",
        },
    )

    assert response.status_code == 200
    created_user = db.query(models.User).filter(models.User.user_name == "created_user").one()
    assert created_user.musician is False
    assert created_user.is_singer is False
    assert created_user.mm_username is None


def test_admin_can_update_user_without_optional_musician_fields():
    db = SessionLocal()
    admin_user = models.User(
        user_name="update_user_admin",
        user_pw="hashedpw",
        user_group="admin",
        email="update-user-admin@example.com",
        clear_name="Update User Admin",
        status="active",
    )
    target_user = models.User(
        user_name="updated_user",
        user_pw="hashedpw",
        user_group="user",
        email="updated-user@example.com",
        clear_name="Updated User",
        musician=True,
        is_singer=True,
        status="active",
    )
    db.add_all([admin_user, target_user])
    db.commit()
    token = auth.create_access_token({"sub": admin_user.user_name, "role": admin_user.user_group})

    response = client.put(
        f"/admin/users/{target_user.id}",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "user_name": "updated_user",
            "clear_name": "Updated User Name",
            "email": "updated-user@example.com",
            "user_group": "user",
        },
    )

    assert response.status_code == 200
    db.refresh(target_user)
    assert target_user.clear_name == "Updated User Name"
    assert target_user.musician is True
    assert target_user.is_singer is True


def test_assignable_users_include_active_non_musicians():
    with SessionLocal() as db:
        admin_user = models.User(
            user_name="assignable_admin",
            user_pw="hashedpw",
            user_group="admin",
            email="assignable-admin@example.com",
            clear_name="Assignable Admin",
            status="active",
        )
        regular_user = models.User(
            user_name="assignable_regular",
            user_pw="hashedpw",
            user_group="user",
            email="assignable-regular@example.com",
            clear_name="Assignable Regular",
            status="active",
        )
        deactivated_user = models.User(
            user_name="assignable_deactivated",
            user_pw="hashedpw",
            user_group="user",
            email="assignable-deactivated@example.com",
            clear_name="Assignable Deactivated",
            musician=True,
            status="deactivated",
        )
        db.add_all([admin_user, regular_user, deactivated_user])
        db.commit()
        token = auth.create_access_token({"sub": admin_user.user_name, "role": admin_user.user_group})

        response = client.get(
            "/admin/users/assignable",
            headers={"Authorization": f"Bearer {token}"},
        )

        assert response.status_code == 200
        returned_usernames = {user["user_name"] for user in response.json()}
        assert "assignable_regular" in returned_usernames
        assert "assignable_deactivated" not in returned_usernames


def test_email_settings_require_admin_and_keep_password_private(monkeypatch):
    from backend.utils import mailer

    with SessionLocal() as db:
        db.add_all([
            models.User(user_name="mailadmin", user_pw="hash", user_group="admin",
                        email="admin@example.com", clear_name="Admin"),
            models.User(user_name="maileditor", user_pw="hash", user_group="editor",
                        email="editor@example.com", clear_name="Editor"),
        ])
        db.commit()
    def headers(name, role):
        return {"Authorization": f"Bearer {auth.create_access_token({'sub': name, 'role': role})}"}

    editor = headers("maileditor", "editor")
    admin_headers = headers("mailadmin", "admin")
    assert client.get("/admin/email-settings", headers=editor).status_code == 403
    data = {"host": "smtp.example.com", "port": 587, "security": "starttls",
            "username": "mailer", "password": "secret", "sender": "sender@example.com"}
    assert client.put("/admin/email-settings", headers=editor, json=data).status_code == 403
    assert client.post("/admin/email-settings/test", headers=editor,
                       json={"recipient": "recipient@example.com"}).status_code == 403
    response = client.put("/admin/email-settings", headers=admin_headers, json=data)
    assert response.status_code == 200
    assert response.json()["has_password"] is True
    assert "secret" not in response.text
    data["password"] = None
    assert client.put("/admin/email-settings", headers=admin_headers, json=data).status_code == 200
    with SessionLocal() as db:
        assert db.get(models.EmailSettings, 1).password == "secret"
    sent = []
    monkeypatch.setattr(mailer, "send_email", lambda db, recipient, subject, body: sent.append(recipient))
    assert client.post("/admin/email-settings/test", headers=admin_headers,
                       json={"recipient": "recipient@example.com"}).status_code == 200
    assert sent == ["recipient@example.com"]
    data["password"] = ""
    assert client.put("/admin/email-settings", headers=admin_headers, json=data).json()["has_password"] is False


def test_user_creation_and_reset_send_links_and_report_failure(monkeypatch):
    from backend.utils import mailer

    with SessionLocal() as db:
        admin_user = models.User(user_name="mailadmin", user_pw="hash", user_group="admin",
                                 email="admin@example.com", clear_name="Admin")
        db.add(admin_user)
        db.commit()
    headers = {"Authorization": f"Bearer {auth.create_access_token({'sub': 'mailadmin', 'role': 'admin'})}"}
    sent = []
    monkeypatch.setenv("FRONTEND_URL", "https://stage.example")
    monkeypatch.setattr(mailer, "send_email", lambda db, recipient, subject, body: sent.append((recipient, body)))
    response = client.post("/admin/users", headers=headers, json={
        "user_name": "new_user", "clear_name": "New", "email": "new@example.com", "user_group": "user",
    })
    assert response.status_code == 200
    assert response.json()["email_warning"] is None
    assert sent[0][0] == "new@example.com"
    assert "https://stage.example/password_reset?token=" in sent[0][1]
    token = sent[0][1].split("token=", 1)[1]
    assert client.get("/password_reset/verify_reset_token", headers={"Authorization": f"Bearer {token}"}).json() == {
        "user_name": "new_user"
    }
    reset = client.put(f"/admin/trigger_password_reset/{response.json()['id']}", headers=headers)
    assert reset.status_code == 200
    assert "reset_link" not in reset.json()
    assert len(sent) == 2
    assert "https://stage.example/password_reset?token=" in sent[1][1]

    def fail(*args):
        raise mailer.MailError("SMTP ausgefallen")

    monkeypatch.setattr(mailer, "send_email", fail)
    updated = client.put(f"/admin/users/{response.json()['id']}", headers=headers, json={
        "user_name": "new_user", "clear_name": "Changed", "email": "new@example.com", "user_group": "user",
    })
    assert updated.status_code == 200
    assert updated.json()["email_warning"] == "SMTP ausgefallen"
    with SessionLocal() as db:
        assert db.get(models.User, response.json()["id"]).clear_name == "Changed"
    assert client.put(f"/admin/trigger_password_reset/{response.json()['id']}", headers=headers).status_code == 503


@pytest.mark.parametrize("security", ["tls", "starttls"])
def test_smtp_delivery_uses_encrypted_transport(monkeypatch, security):
    from backend.utils import mailer

    calls = []

    class SMTP:
        def __init__(self, host, port, **kwargs):
            calls.append(("connect", host, port, kwargs))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def starttls(self, **kwargs):
            calls.append(("starttls", kwargs))

        def login(self, username, password):
            calls.append(("login", username, password))

        def send_message(self, message):
            calls.append(("send", message))

    monkeypatch.setattr(mailer.smtplib, "SMTP", SMTP)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", SMTP)
    with SessionLocal() as db:
        db.add(models.EmailSettings(id=1, host="smtp.example.com", port=587, security=security,
                                    username="mailer", password="secret", sender="sender@example.com"))
        db.commit()
        mailer.send_email(db, "recipient@example.com", "Test", "Message")
    assert (calls[0][0], "context" in calls[0][3]) == ("connect", security == "tls")
    assert any(call[0] == "starttls" for call in calls) == (security == "starttls")
    assert calls[-2] == ("login", "mailer", "secret")
    assert calls[-1][1]["To"] == "recipient@example.com"


def test_extract_song_metadata_from_pdf_falls_back_to_ocr_when_text_is_empty(monkeypatch, tmp_path):
    class DummyPage:
        def __init__(self, text):
            self._text = text

        def extract_text(self):
            return self._text

    class DummyReader:
        def __init__(self, texts):
            self.pages = [DummyPage(text) for text in texts]
            self.metadata = None

    pdf_path = tmp_path / "ocr_scan.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n")
    reader = DummyReader(["", ""])
    monkeypatch.setattr(admin, "_ocr_pdf_first_pages", lambda path, page_limit=2: [
        ("THE GREAT SYMPHONY", 30), ("Arrangeur: Max Muster", 15), ("Komponist: Anna Beispiel", 15),
    ])

    metadata = admin._extract_song_metadata_from_pdf(reader, "ocr_scan.pdf", source_file=pdf_path)

    assert metadata["name"] == "THE GREAT SYMPHONY"
    assert metadata["composer"] == "Anna Beispiel"
    assert metadata["arrangement"] == "Max Muster"


def test_extract_song_metadata_from_pdf_prefers_title_and_arrangement_lines():
    class DummyPage:
        def __init__(self, text):
            self._text = text

        def extract_text(self):
            return self._text

    class DummyReader:
        def __init__(self, texts):
            self.pages = [DummyPage(text) for text in texts]
            self.metadata = None

    reader = DummyReader([
        "Arrangement: Max Muster\nComposer: Anna Beispiel\n\nThe Great Symphony\n",
        "Page 2\n",
    ])
    metadata = admin._extract_song_metadata_from_pdf(reader, "random_file_name.pdf")

    assert metadata["name"] == "The Great Symphony"
    assert metadata["composer"] == "Anna Beispiel"
    assert metadata["arrangement"] == "Max Muster"


def test_render_page_top_preview_accepts_zero_padded_page_filename(monkeypatch, tmp_path):
    source_file = tmp_path / "source.pdf"
    source_file.write_bytes(b"%PDF-test")
    output_bytes = b"preview-image"

    def render_preview(args, **kwargs):
        output_prefix = Path(args[-1])
        (output_prefix.parent / f"{output_prefix.name}-001.png").write_bytes(output_bytes)
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(admin.shutil, "which", lambda _: "/usr/bin/pdftoppm")
    monkeypatch.setattr(admin.subprocess, "run", render_preview)
    page = SimpleNamespace(mediabox=SimpleNamespace(width=600, height=850))

    preview = admin._render_page_top_preview(source_file, 0, page)

    assert preview == f"data:image/png;base64,{base64.b64encode(output_bytes).decode('ascii')}"


def test_extract_song_metadata_from_pdf_handles_first_title_line_and_arrangeur_label():
    class DummyPage:
        def __init__(self, text):
            self._text = text

        def extract_text(self):
            return self._text

    class DummyReader:
        def __init__(self, texts):
            self.pages = [DummyPage(text) for text in texts]
            self.metadata = None

    reader = DummyReader([
        "THE GREAT SYMPHONY\nArrangeur: Max Muster\nKomponist: Anna Beispiel\n",
        "Page 2\n",
    ])
    metadata = admin._extract_song_metadata_from_pdf(reader, "random_file_name.pdf")

    assert metadata["name"] == "THE GREAT SYMPHONY"
    assert metadata["composer"] == "Anna Beispiel"
    assert metadata["arrangement"] == "Max Muster"


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (
            [("Flute 1", 24), ("Tim Bergling", 30), ("Avicii Tribute", 48),
             ("arr. Steven Verhelst", 25), ("for Concert Band", 23)],
            ("Avicii Tribute", "Tim Bergling", "Steven Verhelst"),
        ),
        (
            [("CD The Slovenian Police Band", 12), ("Klaus Doldinger, Les Humphries", 28),
             ("PICCOLO", 14), ("CRIME TIME", 35), ("arr. Stefan Schwalgin", 26)],
            ("CRIME TIME", "Klaus Doldinger, Les Humphries", "Stefan Schwalgin"),
        ),
        (
            [("Partitur", 15), ("Arrangement: Thiemo Kraas", 20),
             ("Skandal im Sperrbezirk", 21), ("80er KULT(tour)", 100),
             ("Medley", 20)],
            ("80er KULT(tour)", None, "Thiemo Kraas"),
        ),
        (
            [("Eb Horn 1", 31), ("80er KULT(tour)", 62), ("Arrangement:", 20),
             ("I z=. ~~", 25), ("Medley", 23), ("Thiemo Kraas", 16)],
            ("80er KULT(tour)", None, "Thiemo Kraas"),
        ),
        (
            [("A Lovely Song", 45), ("arr. Stevie Wonder", 20)],
            ("A Lovely Song", None, "Stevie Wonder"),
        ),
        (
            [("A Lovely Song", 45), ("for Orchestra", 20), ("arr. Stevie Wonder", 20)],
            ("A Lovely Song", None, "Stevie Wonder"),
        ),
        (
            [("CRIME TIME", 40), ("Klaus Doldinger, Les Humphries, arr. Stefan Schwalgin", 18)],
            ("CRIME TIME", "Klaus Doldinger, Les Humphries", "Stefan Schwalgin"),
        ),
        (
            [("Titel: Herbstlied", 20), ("Musik: Bach", 15), ("Arranger: Mozart", 15)],
            ("Herbstlied", "Bach", "Mozart"),
        ),
    ],
)
def test_extract_song_metadata_from_ocr_header(monkeypatch, lines, expected):
    reader = SimpleNamespace(pages=[], metadata=None)
    monkeypatch.setattr(admin, "_ocr_pdf_first_pages", lambda path, page_limit=2: lines)

    metadata = admin._extract_song_metadata_from_pdf(reader, "scan.pdf", source_file="scan.pdf")

    assert (metadata["name"], metadata["composer"], metadata["arrangement"]) == expected


def test_extract_song_metadata_uses_embedded_text_when_ocr_is_unavailable(monkeypatch):
    page = SimpleNamespace(extract_text=lambda: "THE GREAT SYMPHONY\nComposer:Anna Beispiel\narr. Max Muster")
    reader = SimpleNamespace(pages=[page], metadata=None)
    monkeypatch.setattr(admin, "_ocr_pdf_first_pages", lambda path, page_limit=2: [])

    metadata = admin._extract_song_metadata_from_pdf(reader, "scan.pdf", source_file="scan.pdf")

    assert metadata == {"name": "THE GREAT SYMPHONY", "composer": "Anna Beispiel", "arrangement": "Max Muster"}


def test_extract_song_metadata_prefers_ocr_header_to_embedded_page_noise(monkeypatch):
    page = SimpleNamespace(extract_text=lambda: "PUBLISHER INFORMATION\n© Music by Some Publisher")
    reader = SimpleNamespace(pages=[page], metadata=None)
    monkeypatch.setattr(
        admin, "_ocr_pdf_first_pages",
        lambda path, page_limit=2: [("A Real Title", 40), ("arr. Max Muster", 20)],
    )

    metadata = admin._extract_song_metadata_from_pdf(reader, "scan.pdf", source_file="scan.pdf")

    assert metadata == {"name": "A Real Title", "composer": None, "arrangement": "Max Muster"}


def test_ocr_pdf_first_pages_extracts_text_lines_and_heights(monkeypatch, tmp_path):
    pdf_path = tmp_path / "scan.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(admin.shutil, "which", lambda _: "/usr/bin/tool")

    def run(args, **kwargs):
        if args[0] == "pdftoppm":
            Path(f"{args[-1]}-1.png").touch()
            return SimpleNamespace(returncode=0, stderr="")
        assert args[-3:] == ["--psm", "11", "tsv"]
        return SimpleNamespace(
            returncode=0,
            stderr="",
            stdout=(
                "level\tblock_num\tpar_num\tline_num\theight\ttext\n"
                "5\t1\t1\t1\t20\tA\n5\t1\t1\t1\t45\tTitle\n"
                "5\t2\t1\t1\t18\tComposer\n"
            ),
        )

    monkeypatch.setattr(admin.subprocess, "run", run)

    assert admin._ocr_pdf_first_pages(pdf_path) == [("A Title", 45), ("Composer", 18)]


def test_match_instrument_by_outline_title_does_not_confuse_same_number_different_family():
    instruments = {
        name: models.Instrument(instrument_name=name, instrument_tuning=tuning, notes=None)
        for name, tuning in {
            "Flöte 2 C": "C",
            "Posaune 2 C": "C",
        }.items()
    }
    normalized = {admin._normalize_part_name(name): instrument for name, instrument in instruments.items()}

    assert admin._score_instrument_match("Flöte 2", "Posaune 2 C") < 0.7
    assert admin._score_instrument_match("Flöte 2 in C", "Posaune 2 in C") < 0.7
    assert admin._match_instrument_by_outline_title("Flöte 2", normalized).instrument_name == "Flöte 2 C"
    assert admin._match_instrument_by_outline_title("Flöte 2 in C", normalized).instrument_name == "Flöte 2 C"


def test_match_instrument_by_outline_title_handles_aliases_and_numbers():
    instruments = {
        name: models.Instrument(instrument_name=name, instrument_tuning=tuning, notes=None)
        for name, tuning in {
            "Flöte 1 C": "C",
            "Flöte 2 C": "C",
            "Piccoloflöte 1 C": "C",
            "Klarinette 2 Bb": "Bb",
            "Alt-Saxophon 1 Eb": "Eb",
            "Fagott 1 C": "C",
        }.items()
    }
    normalized = {admin._normalize_part_name(name): instrument for name, instrument in instruments.items()}

    assert admin._match_instrument_by_outline_title("Fl. 1", normalized).instrument_name == "Flöte 1 C"
    assert admin._match_instrument_by_outline_title("Picc. 1", normalized).instrument_name == "Piccoloflöte 1 C"
    assert admin._match_instrument_by_outline_title("Klar. 2", normalized).instrument_name == "Klarinette 2 Bb"
    assert admin._match_instrument_by_outline_title("Alt-Sax 1", normalized).instrument_name == "Alt-Saxophon 1 Eb"
    assert admin._match_instrument_by_outline_title("Flöte 2", normalized).instrument_name == "Flöte 2 C"
    assert admin._match_instrument_by_outline_title("Clarinet 2", normalized).instrument_name == "Klarinette 2 Bb"
    assert admin._match_instrument_by_outline_title("Alto Saxophone 1", normalized).instrument_name == "Alt-Saxophon 1 Eb"
    assert admin._match_instrument_by_outline_title("Flute 1", normalized).instrument_name == "Flöte 1 C"
    assert admin._match_instrument_by_outline_title("Bassoon 1", normalized).instrument_name == "Fagott 1 C"


def test_editor_in_user_mode_only_sees_assigned_instruments():
    db = SessionLocal()
    username = "editor_user_mode"
    group_name = "Klarinetten"
    allowed_instrument_name = "Klarinette 1 C"
    blocked_instrument_name = "Flöte 1 C"
    try:
        existing_user = db.query(models.User).filter(models.User.user_name == username).first()
        if existing_user:
            db.query(models.UserGroupMembership).filter(models.UserGroupMembership.user_id == existing_user.id).delete()
            db.delete(existing_user)
            db.commit()

        group = db.query(models.Group).filter(models.Group.name == group_name).first()
        if group:
            db.query(models.GroupInstrumentMembership).filter(models.GroupInstrumentMembership.group_id == group.id).delete()
            db.delete(group)
            db.commit()

        group = models.Group(name=group_name, notes=None)
        allowed_instrument = models.Instrument(instrument_name=allowed_instrument_name, instrument_tuning="C", notes=None)
        blocked_instrument = models.Instrument(instrument_name=blocked_instrument_name, instrument_tuning="C", notes=None)
        user = models.User(
            user_name=username,
            user_pw="hashedpw",
            user_group="editor",
            email="editor-user-mode@example.com",
            clear_name="Editor User Mode",
            musician=True,
            status="active",
        )
        db.add_all([group, allowed_instrument, blocked_instrument, user])
        db.flush()
        db.add(models.UserGroupMembership(user_id=user.id, group_id=group.id))
        db.add(models.GroupInstrumentMembership(group_id=group.id, instrument_id=allowed_instrument.id))
        db.commit()

        token = auth.create_access_token({"sub": user.user_name, "role": user.user_group})
        response = client.get("/admin/instruments?view=user", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        returned_names = [entry["instrument_name"] for entry in response.json()]
        assert allowed_instrument_name in returned_names
        assert blocked_instrument_name not in returned_names
    finally:
        db.rollback()
        user = db.query(models.User).filter(models.User.user_name == username).first()
        if user:
            db.query(models.UserGroupMembership).filter(models.UserGroupMembership.user_id == user.id).delete()
            db.delete(user)
        group = db.query(models.Group).filter(models.Group.name == group_name).first()
        if group:
            db.query(models.GroupInstrumentMembership).filter(models.GroupInstrumentMembership.group_id == group.id).delete()
            db.delete(group)
        for instrument_name in [allowed_instrument_name, blocked_instrument_name]:
            instrument = db.query(models.Instrument).filter(models.Instrument.instrument_name == instrument_name).first()
            if instrument:
                db.delete(instrument)
        db.commit()
        db.close()


def test_user_without_group_cannot_access_scores_via_direct_user_instrument_assignment():
    db = SessionLocal()
    username = "group_only_user"
    instrument_name = "Solo Flöte"
    try:
        existing_user = db.query(models.User).filter(models.User.user_name == username).first()
        if existing_user:
            db.query(models.UserInstrument).filter(models.UserInstrument.user_id == existing_user.id).delete()
            db.delete(existing_user)
            db.commit()

        user = models.User(
            user_name=username,
            user_pw="hashedpw",
            user_group="user",
            email="group-only@example.com",
            clear_name="Group Only User",
            musician=True,
            status="active",
        )
        instrument = models.Instrument(instrument_name=instrument_name, instrument_tuning="C", notes=None)
        song = models.Song(name="Solo Access Song", tune="C", composer="Composer", arrangement=None, length=None, notes=None)
        db.add_all([user, instrument, song])
        db.flush()
        db.add(models.UserInstrument(user_id=user.id, instrument_id=instrument.id, notes="Direkt"))
        db.add(models.Score(song_id=song.id, instrument_id=instrument.id, storage_path="group-only/solo.pdf", file_hash="c", notes=None))
        db.commit()

        current = {"user_id": user.id, "user_name": user.user_name, "user_group": user.user_group}
        assert auth.user_can_access_document(db, current, "score", song_id := song.id) is False
        token = auth.create_access_token({"sub": user.user_name, "role": user.user_group})
        response = client.get(f"/admin/scores?song_id={song.id}", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        assert response.json() == []
    finally:
        db.rollback()
        user = db.query(models.User).filter(models.User.user_name == username).first()
        if user:
            db.query(models.UserInstrument).filter(models.UserInstrument.user_id == user.id).delete()
            db.delete(user)
        instrument = db.query(models.Instrument).filter(models.Instrument.instrument_name == instrument_name).first()
        if instrument:
            db.delete(instrument)
        song = db.query(models.Song).filter(models.Song.name == "Solo Access Song").first()
        if song:
            db.query(models.Score).filter(models.Score.song_id == song.id).delete()
            db.delete(song)
        db.commit()
        db.close()


def test_user_instrument_backpopulation():
    db = SessionLocal()
    test_username = "instrument_user"
    test_instrument_name = "Flöte-Test"
    try:
        existing_user = db.query(models.User).filter(models.User.user_name == test_username).first()
        if existing_user:
            db.query(models.UserInstrument).filter(models.UserInstrument.user_id == existing_user.id).delete()
            db.delete(existing_user)

        existing_instrument = (
            db.query(models.Instrument).filter(models.Instrument.instrument_name == test_instrument_name).first()
        )
        if existing_instrument:
            db.query(models.UserInstrument).filter(models.UserInstrument.instrument_id == existing_instrument.id).delete()
            db.delete(existing_instrument)
        db.commit()

        user = models.User(
            user_name=test_username,
            user_pw="hashedpw",
            user_group="user",
            email="instrument@example.com",
            clear_name="Instrument User",
            status="active",
        )
        instrument = models.Instrument(
            instrument_name=test_instrument_name,
            instrument_tuning="C",
            notes="Testinstrument",
        )
        db.add_all([user, instrument])
        db.commit()
        db.refresh(user)
        db.refresh(instrument)

        assignment = models.UserInstrument(user_id=user.id, instrument_id=instrument.id, notes="Primär")
        db.add(assignment)
        db.commit()
        db.refresh(assignment)

        assert assignment.user_id == user.id
        assert assignment.instrument_id == instrument.id
        assert [item.instrument_id for item in user.user_instruments] == [instrument.id]
        assert user.user_instruments[0].instrument.instrument_name == test_instrument_name
    finally:
        user = db.query(models.User).filter(models.User.user_name == test_username).first()
        if user:
            db.query(models.UserInstrument).filter(models.UserInstrument.user_id == user.id).delete()
            db.delete(user)

        instrument = db.query(models.Instrument).filter(models.Instrument.instrument_name == test_instrument_name).first()
        if instrument:
            db.query(models.UserInstrument).filter(models.UserInstrument.instrument_id == instrument.id).delete()
            db.delete(instrument)
        db.commit()
        db.close()


def test_scores_are_filtered_to_user_group_instruments():
    db = SessionLocal()
    username = "group_filtered_user"
    try:
        existing_user = db.query(models.User).filter(models.User.user_name == username).first()
        if existing_user:
            db.query(models.UserGroupMembership).filter(models.UserGroupMembership.user_id == existing_user.id).delete()
            db.delete(existing_user)
            db.commit()

        group = db.query(models.Group).filter(models.Group.name == "Filtered Group").first()
        if group:
            db.query(models.GroupInstrumentMembership).filter(models.GroupInstrumentMembership.group_id == group.id).delete()
            db.delete(group)
            db.commit()

        group = models.Group(name="Filtered Group", notes=None)
        allowed_instrument = models.Instrument(instrument_name="Filtered Flöte 1", instrument_tuning="C", notes=None)
        blocked_instrument = models.Instrument(instrument_name="Filtered Trompete 1", instrument_tuning="Bb", notes=None)
        song = models.Song(name="Filtered Song", tune="C", composer="Composer", arrangement=None, length=None, notes=None)
        user = models.User(
            user_name=username,
            user_pw="hashedpw",
            user_group="user",
            email="filtered@example.com",
            clear_name="Filtered User",
            musician=True,
            status="active",
        )

        db.add_all([group, allowed_instrument, blocked_instrument, song, user])
        db.flush()
        db.add(models.UserGroupMembership(user_id=user.id, group_id=group.id))
        db.add(models.GroupInstrumentMembership(group_id=group.id, instrument_id=allowed_instrument.id))
        db.add_all([
            models.Score(song_id=song.id, instrument_id=allowed_instrument.id, storage_path="filtered-song/Flote_1.pdf", file_hash="a", notes="allowed"),
            models.Score(song_id=song.id, instrument_id=blocked_instrument.id, storage_path="filtered-song/Trompete_1.pdf", file_hash="b", notes="blocked"),
        ])
        db.commit()

        token = auth.create_access_token({"sub": user.user_name, "role": user.user_group})
        response = client.get(f"/admin/scores?song_id={song.id}", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        returned_ids = [entry["instrument_id"] for entry in response.json()]
        assert returned_ids == [allowed_instrument.id]
    finally:
        db.rollback()
        user = db.query(models.User).filter(models.User.user_name == username).first()
        if user:
            db.query(models.UserGroupMembership).filter(models.UserGroupMembership.user_id == user.id).delete()
            db.delete(user)
        group = db.query(models.Group).filter(models.Group.name == "Filtered Group").first()
        if group:
            db.query(models.GroupInstrumentMembership).filter(models.GroupInstrumentMembership.group_id == group.id).delete()
            db.delete(group)
        db.query(models.Score).filter(models.Score.notes.in_(["allowed", "blocked"])).delete()
        for instrument_name in ["Filtered Flöte 1", "Filtered Trompete 1"]:
            instrument = db.query(models.Instrument).filter(models.Instrument.instrument_name == instrument_name).first()
            if instrument:
                db.delete(instrument)
        song = db.query(models.Song).filter(models.Song.name == "Filtered Song").first()
        if song:
            db.delete(song)
        db.commit()
        db.close()


def test_user_can_access_score_when_group_has_instrument():
    db = SessionLocal()
    username = "document_access_user"
    try:
        current_user = db.query(models.User).filter(models.User.user_name == username).first()
        if current_user:
            db.query(models.UserGroupMembership).filter(models.UserGroupMembership.user_id == current_user.id).delete()
            db.delete(current_user)
            db.commit()

        group = models.Group(name="Document Access Group", notes=None)
        instrument = models.Instrument(instrument_name="Dokument Flöte 1", instrument_tuning="C", notes=None)
        song = models.Song(name="Document Access Song", tune="C", composer="Composer", arrangement=None, length=None, notes=None)
        user = models.User(
            user_name=username,
            user_pw="hashedpw",
            user_group="user",
            email="document@example.com",
            clear_name="Document User",
            musician=True,
            status="active",
        )
        db.add_all([group, instrument, song, user])
        db.flush()
        db.add(models.UserGroupMembership(user_id=user.id, group_id=group.id))
        db.add(models.GroupInstrumentMembership(group_id=group.id, instrument_id=instrument.id))
        score = models.Score(song_id=song.id, instrument_id=instrument.id, storage_path="document-access/score.pdf", file_hash="abc", notes=None)
        db.add(score)
        db.commit()

        current = {"user_id": user.id, "user_name": user.user_name, "user_group": user.user_group}
        assert auth.user_can_access_document(db, current, "score", score.id) is True
    finally:
        db.rollback()
        user = db.query(models.User).filter(models.User.user_name == username).first()
        if user:
            db.query(models.UserGroupMembership).filter(models.UserGroupMembership.user_id == user.id).delete()
            db.delete(user)
        group = db.query(models.Group).filter(models.Group.name == "Document Access Group").first()
        if group:
            db.query(models.GroupInstrumentMembership).filter(models.GroupInstrumentMembership.group_id == group.id).delete()
            db.delete(group)
        instrument = db.query(models.Instrument).filter(models.Instrument.instrument_name == "Dokument Flöte 1").first()
        if instrument:
            db.delete(instrument)
        song = db.query(models.Song).filter(models.Song.name == "Document Access Song").first()
        if song:
            db.delete(song)
        db.query(models.Score).filter(models.Score.notes == None).delete()
        db.commit()
        db.close()


def test_user_without_group_cannot_access_score_via_direct_instrument_assignment():
    db = SessionLocal()
    username = "document_direct_user"
    try:
        user = db.query(models.User).filter(models.User.user_name == username).first()
        if user:
            db.query(models.UserInstrument).filter(models.UserInstrument.user_id == user.id).delete()
            db.delete(user)
            db.commit()

        instrument = models.Instrument(instrument_name="Direkt Flöte 1", instrument_tuning="C", notes=None)
        song = models.Song(name="Direct Access Song", tune="C", composer="Composer", arrangement=None, length=None, notes=None)
        user = models.User(
            user_name=username,
            user_pw="hashedpw",
            user_group="user",
            email="direct@example.com",
            clear_name="Direct User",
            musician=True,
            status="active",
        )
        db.add_all([instrument, song, user])
        db.flush()
        db.add(models.UserInstrument(user_id=user.id, instrument_id=instrument.id, notes="Direkt"))
        score = models.Score(song_id=song.id, instrument_id=instrument.id, storage_path="direct-access/score.pdf", file_hash="xyz", notes=None)
        db.add(score)
        db.commit()

        current = {"user_id": user.id, "user_name": user.user_name, "user_group": user.user_group}
        assert auth.user_can_access_document(db, current, "score", score.id) is False
        assert auth.user_can_access_document(db, current, "score", score.id + 9999) is False
    finally:
        db.rollback()
        user = db.query(models.User).filter(models.User.user_name == username).first()
        if user:
            db.query(models.UserInstrument).filter(models.UserInstrument.user_id == user.id).delete()
            db.delete(user)
        instrument = db.query(models.Instrument).filter(models.Instrument.instrument_name == "Direkt Flöte 1").first()
        if instrument:
            db.delete(instrument)
        song = db.query(models.Song).filter(models.Song.name == "Direct Access Song").first()
        if song:
            db.delete(song)
        db.query(models.Score).filter(models.Score.notes == None).delete()
        db.commit()
        db.close()


def test_delete_song_tombstones_scores_and_archives_files(monkeypatch, tmp_path):
    scores_dir = tmp_path / "scores"
    monkeypatch.setattr(admin, "SCORES_UPLOAD_DIR", scores_dir)
    with SessionLocal() as db:
        song = models.Song(name="Delete Song Storage Test")
        instrument = models.Instrument(instrument_name="Delete Song Instrument", instrument_tuning="C")
        db.add_all([song, instrument])
        db.flush()
        score_path = scores_dir / "song" / "instrument.pdf"
        score_path.parent.mkdir(parents=True)
        score_path.write_bytes(b"%PDF-1.4\n")
        db.add(models.Score(
            song_id=song.id, instrument_id=instrument.id,
            storage_path="song/instrument.pdf", file_hash="abc", notes="delete-test",
        ))
        db.commit()
        song_id = song.id
        song_uuid = song.uuid

        assert admin.delete_song(song_id, db) == {"message": "Song deleted"}

        assert not score_path.exists()
        assert not score_path.parent.exists()
        archived = list((tmp_path / "deleted").glob(f"{song_uuid}-*/song/instrument.pdf"))
        assert len(archived) == 1
        assert archived[0].read_bytes() == b"%PDF-1.4\n"
        assert db.query(models.Song).filter(models.Song.id == song.id).first() is None
        session_info = db.info
        session_info["include_deleted"] = True
        try:
            assert db.query(models.Song).filter(models.Song.id == song_id).one().deleted_at is not None
            deleted_score = db.query(models.Score).filter(models.Score.notes == "delete-test").one()
            assert deleted_score.deleted_at is not None
            assert deleted_score.storage_path == "song/instrument.pdf"
        finally:
            session_info.pop("include_deleted")


def test_storage_rescrape_updates_changed_hash():
    db = SessionLocal()
    song_name = "Storage Song Test"
    instrument_name = "1. Teststimme Drift"
    original_storage_dir = admin.SCORES_UPLOAD_DIR
    with TemporaryDirectory() as tmpdir:
        admin.SCORES_UPLOAD_DIR = Path(tmpdir)
        try:
            db.query(models.Score).filter(models.Score.notes == "storage-test").delete()

            song = db.query(models.Song).filter(models.Song.name == song_name).first()
            if not song:
                song = models.Song(name=song_name, tune="C", composer="Composer", arrangement=None, length=None, notes=None)
                db.add(song)
                db.flush()

            instrument = db.query(models.Instrument).filter(models.Instrument.instrument_name == instrument_name).first()
            if not instrument:
                instrument = models.Instrument(instrument_name=instrument_name, instrument_tuning="C", notes=None)
                db.add(instrument)
                db.flush()

            storage_path = f"{admin._build_song_storage_folder_name(song, db)}/{admin._safe_filename_part(instrument.instrument_name)}.pdf"
            file_path = admin._absolute_score_storage_path(storage_path)
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_bytes(b"%PDF-1.4\nstorage-test\n")

            score = models.Score(
                song_id=song.id,
                instrument_id=instrument.id,
                storage_path=storage_path,
                file_hash="outdated",
                notes="storage-test",
            )
            db.add(score)
            db.commit()

            status_before = admin.get_storage_status(db)
            assert status_before.has_changes is False
            assert status_before.changed_files == []

            status_after = admin.rescrape_storage(db)
            assert status_after.has_changes is False
            assert status_after.created_scores == 0
            assert status_after.updated_scores == 0
            assert status_after.removed_scores == 0

            db.refresh(score)
            assert score.file_hash == "outdated"
        finally:
            db.rollback()
            admin.SCORES_UPLOAD_DIR = original_storage_dir
            db.query(models.Score).filter(models.Score.notes == "storage-test").delete()
            song = db.query(models.Song).filter(models.Song.name == song_name).first()
            if song:
                db.delete(song)
            instrument = db.query(models.Instrument).filter(models.Instrument.instrument_name == instrument_name).first()
            if instrument:
                db.delete(instrument)
            db.commit()
            db.close()


def test_song_folder_pdf_merge_and_preview(monkeypatch, tmp_path):
    with SessionLocal() as db:
        user = models.User(
            user_name="merge_admin",
            user_pw="hashedpw",
            user_group="admin",
            email="merge-admin@example.com",
            clear_name="Merge Admin",
            status="active",
        )
        db.add(user)
        db.add(models.User(
            user_name="merge_viewer",
            user_pw="hashedpw",
            user_group="user",
            email="merge-viewer@example.com",
            clear_name="Merge Viewer",
            status="active",
        ))
        db.commit()
        token = auth.create_access_token({"sub": user.user_name, "role": user.user_group})
        viewer_token = auth.create_access_token({"sub": "merge_viewer", "role": "user"})

    def make_pdf(widths, encrypted=False):
        writer = PdfWriter()
        for width in widths:
            writer.add_blank_page(width=width, height=842)
        if widths:
            writer.add_outline_item("Altes Lesezeichen", 0)
        if encrypted:
            writer.encrypt("password")
        output = BytesIO()
        writer.write(output)
        return output.getvalue()

    headers = {"Authorization": f"Bearer {token}"}
    files = [
        ("files", ("Flöte.PDF", make_pdf([100, 200]), "application/pdf")),
        ("files", ("Trompete.pdf", make_pdf([300]), "application/pdf")),
    ]
    assert client.post("/admin/songs/upload/merge", headers={
        "Authorization": f"Bearer {viewer_token}",
    }, files=files).status_code == 403
    response = client.post("/admin/songs/upload/merge", headers=headers, files=files)
    assert response.status_code == 200, response.text
    reader = PdfReader(BytesIO(response.content))
    assert [float(page.mediabox.width) for page in reader.pages] == [100, 200, 300]
    assert admin._extract_outline_entries(reader) == [("Flöte", 0), ("Trompete", 2)]

    monkeypatch.setattr(admin, "SCORES_UPLOAD_DIR", tmp_path / "scores")
    monkeypatch.setattr(admin, "_page_previews", lambda *args: [])
    monkeypatch.setattr(admin, "_render_page_top_preview", lambda *args: None)
    monkeypatch.setattr(admin, "_ocr_pdf_first_pages", lambda *args, **kwargs: [])
    preview = client.post(
        "/admin/songs/upload/preview",
        headers=headers,
        files={"file": ("Stück.pdf", response.content, "application/pdf")},
    )
    assert preview.status_code == 200, preview.text
    assert [(chapter["original_chapter_title"], chapter["start_page"], chapter["end_page"])
            for chapter in preview.json()["chapters"]] == [("Flöte", 0, 2), ("Trompete", 2, 3)]

    for filename, content in (
        ("broken.pdf", b"not a pdf"),
        ("broken.pdf", b"%PDF-not a valid pdf"),
        ("empty.pdf", make_pdf([])),
        ("locked.pdf", make_pdf([100], encrypted=True)),
        ("other.txt", make_pdf([100])),
    ):
        rejected = client.post("/admin/songs/upload/merge", headers=headers, files=[
            files[0], ("files", (filename, content, "application/pdf"))
        ])
        assert rejected.status_code == 400, rejected.text
        assert filename in rejected.json()["detail"]


def test_song_pdf_upload_archives_original_and_records_metadata(monkeypatch, tmp_path):
    db = SessionLocal()
    original_scores_dir = admin.SCORES_UPLOAD_DIR
    original_upload_dir = admin.ORIGINAL_UPLOAD_DIR
    admin.SCORES_UPLOAD_DIR = tmp_path / "scores"
    admin.ORIGINAL_UPLOAD_DIR = tmp_path / "upload"
    try:
        user = models.User(
            user_name="original_upload_admin",
            user_pw="hashedpw",
            user_group="admin",
            email="original-upload@example.com",
            clear_name="Original Upload Admin",
            status="active",
        )
        db.add(user)
        db.commit()
        token = auth.create_access_token({"sub": user.user_name, "role": user.user_group})
        monkeypatch.setattr(
            admin,
            "_preview_chapters_from_pdf",
            lambda reader, db, song_name: [
                {"chapter_title": "Flute", "start_page": 0, "end_page": 1}
            ],
        )

        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)
        pdf_buffer = BytesIO()
        writer.write(pdf_buffer)
        original_pdf = pdf_buffer.getvalue()
        headers = {"Authorization": f"Bearer {token}"}
        preview = client.post(
            "/admin/songs/upload/preview",
            headers=headers,
            files={"file": ("original-score.pdf", original_pdf, "application/pdf")},
        )
        assert preview.status_code == 200
        preview_image = preview.json()["chapters"][0]["top_preview_data_url"]
        assert preview_image.startswith("data:image/png;base64,")
        image_bytes = base64.b64decode(preview_image.partition(",")[2])
        assert struct.unpack(">II", image_bytes[16:24]) == (900, 255)

        response = client.post(
            "/admin/songs/upload/commit",
            headers=headers,
            json={
                "upload_token": preview.json()["upload_token"],
                "name": "Original Upload Test Song",
                "mappings": [
                    {
                        "chapter_index": 0,
                        "include": True,
                        "create_instrument_name": "Original Upload Test Flute",
                        "create_instrument_tuning": "C",
                    }
                ],
            },
        )
        assert response.status_code == 200

        record = db.query(models.SongUploads).filter(models.SongUploads.uploaded_by_user_id == user.id).one()
        original_file = admin.ORIGINAL_UPLOAD_DIR / Path(record.upload_path).name
        upload_notes = json.loads(record.notes)
        assert upload_notes["original_filename"] == "original-score.pdf"
        assert upload_notes["sha256"] == admin._hash_file(original_file)
        assert original_file.read_bytes() == original_pdf
        assert response.json()["song"]["id"] == record.song_id
        assert record.uploaded_at is not None

        score_preview = client.post(
            "/admin/scores/upload/preview",
            headers=headers,
            data={"song_id": str(record.song_id)},
            files={"file": ("additional-score.pdf", original_pdf, "application/pdf")},
        )
        assert score_preview.status_code == 200
        assert score_preview.json()["chapters"][0]["top_preview_data_url"].startswith("data:image/png;base64,")
        score_upload = client.post(
            "/admin/scores/upload/commit",
            headers=headers,
            json={
                "song_id": record.song_id,
                "upload_token": score_preview.json()["upload_token"],
                "mappings": [
                    {
                        "chapter_index": 0,
                        "include": True,
                        "instrument_id": response.json()["scores"][0]["instrument_id"],
                    }
                ],
            },
        )
        assert score_upload.status_code == 200
        records = db.query(models.SongUploads).filter(models.SongUploads.uploaded_by_user_id == user.id).all()
        assert len(records) == 2
        uploaded_names = {json.loads(upload.notes)["original_filename"] for upload in records}
        assert uploaded_names == {"original-score.pdf", "additional-score.pdf"}
        assert all((admin.ORIGINAL_UPLOAD_DIR / Path(upload.upload_path).name).exists() for upload in records)
    finally:
        db.rollback()
        admin.SCORES_UPLOAD_DIR = original_scores_dir
        admin.ORIGINAL_UPLOAD_DIR = original_upload_dir
        db.close()


def test_local_song_pdf_suggestions_use_text_and_existing_instruments():
    with SessionLocal() as db:
        user = models.User(user_name="local_suggestions", user_pw="hashed", user_group="editor",
                           email="local-suggestions@example.com", clear_name="Local Suggestions", status="active")
        instrument = models.Instrument(instrument_name="Flöte 1 C", instrument_tuning="C")
        db.add_all([user, instrument])
        db.commit()
        token = auth.create_access_token({"sub": user.user_name, "role": user.user_group})
        instrument_id = instrument.id

    response = client.post(
        "/admin/songs/upload/suggestions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "filename": "scan.pdf",
            "chapter_titles": ["Flute 1"],
            "lines": [
                {"text": "THE GREAT SYMPHONY", "height": 40},
                {"text": "arr. Max Muster", "height": 20},
            ],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["suggested_song_name"] == "THE GREAT SYMPHONY"
    assert response.json()["suggested_arrangement"] == "Max Muster"
    assert response.json()["instruments"][0]["id"] == instrument_id


def test_local_song_pdf_commit_validates_and_saves_without_preview(monkeypatch, tmp_path):
    monkeypatch.setattr(admin, "SCORES_UPLOAD_DIR", tmp_path / "scores")
    monkeypatch.setattr(admin, "ORIGINAL_UPLOAD_DIR", tmp_path / "upload")
    with SessionLocal() as db:
        user = models.User(user_name="local_commit", user_pw="hashed", user_group="editor",
                           email="local-commit@example.com", clear_name="Local Commit", status="active")
        db.add(user)
        db.commit()
        token = auth.create_access_token({"sub": user.user_name, "role": user.user_group})

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.add_blank_page(width=595, height=842)
    original = BytesIO()
    writer.write(original)
    payload = {
        "name": "Local PDF",
        "chapters": [{"chapter_title": "Flute", "start_page": 0, "end_page": 2}],
        "mappings": [{"chapter_index": 0, "create_instrument_name": "Flute"}],
        "page_regions": [
            {"source_page": page, "left": 0, "right": 1, "chapter_index": 0}
            for page in range(2)
        ],
    }

    def post(data, content=original.getvalue()):
        return client.post(
            "/admin/songs/upload/commit-file",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("parts.pdf", content, "application/pdf")},
            data={"data": json.dumps(data)},
        )

    assert post({**payload, "chapters": [{"chapter_title": "Flute", "start_page": 0, "end_page": 3}]}).status_code == 400
    assert post({**payload, "page_regions": payload["page_regions"][:1]}).status_code == 400
    assert post(payload, b"not a pdf").status_code == 400
    assert list((tmp_path / "scores" / "_incoming").iterdir()) == []
    with SessionLocal() as db:
        assert db.query(models.Song).filter_by(name="Local PDF").count() == 0

    response = post(payload)
    assert response.status_code == 200, response.text
    assert response.json()["song"]["name"] == "Local PDF"
    assert len(response.json()["scores"]) == 1
    score = response.json()["scores"][0]
    assert len(PdfReader(str(admin.SCORES_UPLOAD_DIR / score["storage_path"])).pages) == 2
    assert list((tmp_path / "scores" / "_incoming").iterdir()) == []


def test_local_score_pdf_commit_validates_and_attaches_without_preview(monkeypatch, tmp_path):
    monkeypatch.setattr(admin, "SCORES_UPLOAD_DIR", tmp_path / "scores")
    monkeypatch.setattr(admin, "ORIGINAL_UPLOAD_DIR", tmp_path / "upload")
    with SessionLocal() as db:
        user = models.User(user_name="local_score_commit", user_pw="hashed", user_group="editor",
                           email="local-score-commit@example.com", clear_name="Local Score Commit", status="active")
        song = models.Song(name="Existing Local Score")
        instrument = models.Instrument(instrument_name="Local Score Flute", instrument_tuning="C")
        db.add_all([user, song, instrument])
        db.commit()
        user_id = user.id
        song_id = song.id
        instrument_id = instrument.id
        token = auth.create_access_token({"sub": user.user_name, "role": user.user_group})

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.add_blank_page(width=595, height=842)
    original = BytesIO()
    writer.write(original)
    payload = {
        "song_id": song_id,
        "chapters": [{"chapter_title": "Flute", "start_page": 0, "end_page": 2}],
        "mappings": [{"chapter_index": 0, "instrument_id": instrument_id}],
        "page_regions": [
            {"source_page": page, "left": 0, "right": 1, "chapter_index": 0}
            for page in range(2)
        ],
    }

    def post(data, content=original.getvalue()):
        return client.post(
            "/admin/scores/upload/commit-file",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("parts.pdf", content, "application/pdf")},
            data={"data": json.dumps(data)},
        )

    assert post({**payload, "chapters": [{"chapter_title": "Flute", "start_page": 0, "end_page": 3}]}).status_code == 400
    assert post({**payload, "page_regions": payload["page_regions"][:1]}).status_code == 400
    assert post(payload, b"not a pdf").status_code == 400

    response = post(payload)
    assert response.status_code == 200, response.text
    assert len(response.json()) == 1
    score = response.json()[0]
    assert score["song_id"] == song_id
    assert score["instrument_id"] == instrument_id
    assert len(PdfReader(str(admin.SCORES_UPLOAD_DIR / score["storage_path"])).pages) == 2
    with SessionLocal() as db:
        archived = db.query(models.SongUploads).filter_by(uploaded_by_user_id=user_id).one()
        assert (admin.ORIGINAL_UPLOAD_DIR / Path(archived.upload_path).name).read_bytes() == original.getvalue()
    assert list((tmp_path / "scores" / "_incoming").iterdir()) == []


def test_song_pdf_manual_voice_groups(monkeypatch, tmp_path):
    monkeypatch.setattr(admin, "SCORES_UPLOAD_DIR", tmp_path / "scores")
    monkeypatch.setattr(admin, "ORIGINAL_UPLOAD_DIR", tmp_path / "upload")
    monkeypatch.setattr(admin, "_page_previews", lambda *args: [])
    monkeypatch.setattr(admin, "_render_page_top_preview", lambda *args: None)
    monkeypatch.setattr(admin, "_ocr_pdf_first_pages", lambda *args, **kwargs: [])
    with SessionLocal() as db:
        user = models.User(user_name="manual_groups", user_pw="hashed", user_group="admin",
                           email="manual-groups@example.com", clear_name="Manual Groups", status="active")
        db.add(user)
        db.commit()
        token = auth.create_access_token({"sub": user.user_name, "role": user.user_group})

    writer = PdfWriter()
    for shade in ("0.1", "0.2", "0.3", "0.4", "0.5"):
        page = writer.add_blank_page(width=595, height=842)
        stream = DecodedStreamObject()
        stream.set_data(f"{shade} 0 0 rg 0 0 100 100 re f".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    original = BytesIO()
    writer.write(original)
    headers = {"Authorization": f"Bearer {token}"}
    preview = client.post("/admin/songs/upload/preview", headers=headers,
                          files={"file": ("parts.pdf", original.getvalue(), "application/pdf")})
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert len(data["chapters"]) == 1

    payload = {
        "upload_token": data["upload_token"], "name": "Manual groups",
        "additional_chapters": ["Zusätzliche Stimmgruppe 1", "Nicht importiert"],
        "mappings": [
            {"chapter_index": 0, "create_instrument_name": "Manual Flute"},
            {"chapter_index": 1, "create_instrument_name": "Manual Clarinet"},
            {"chapter_index": 2, "include": False},
        ],
        "page_regions": [
            {"source_page": 2, "left": 0, "right": 1, "chapter_index": 1},
            {"source_page": 1, "left": 0, "right": 1, "chapter_index": 0},
            {"source_page": 0, "left": 0, "right": 1, "chapter_index": 1},
            {"source_page": 3, "left": 0, "right": 1, "chapter_index": 0, "include": False},
            {"source_page": 4, "left": 0, "right": 1, "chapter_index": 2, "include": False},
        ],
    }
    for invalid in (
        {**payload, "page_regions": None},
        {**payload, "additional_chapters": []},
        {**payload, "additional_chapters": [" ", "Nicht importiert"]},
        {**payload, "page_regions": [
            {**region, "chapter_index": 0} for region in payload["page_regions"]
        ]},
        {**payload, "mappings": payload["mappings"] + [payload["mappings"][1]]},
    ):
        rejected = client.post("/admin/songs/upload/commit", headers=headers, json=invalid)
        assert rejected.status_code == 400, rejected.text

    response = client.post("/admin/songs/upload/commit", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    scores = response.json()["scores"]
    assert len(scores) == 2
    pdfs = [PdfReader(str(admin.SCORES_UPLOAD_DIR / score["storage_path"])) for score in scores]
    assert [len(pdf.pages) for pdf in pdfs] == [1, 2]
    assert b"0.2" in pdfs[0].pages[0].get_contents().get_data()
    assert b"0.3" in pdfs[1].pages[0].get_contents().get_data()
    assert b"0.1" in pdfs[1].pages[1].get_contents().get_data()


def test_pdf_preview_and_commit_split_chapters_on_same_source_page(monkeypatch, tmp_path):
    monkeypatch.setattr(admin, "SCORES_UPLOAD_DIR", tmp_path / "scores")
    monkeypatch.setattr(admin, "ORIGINAL_UPLOAD_DIR", tmp_path / "upload")
    with SessionLocal() as db:
        user = models.User(user_name="split_admin", user_pw="hashed", user_group="admin", email="split@example.com",
                           clear_name="Split Admin", status="active")
        db.add(user)
        db.commit()
        token = auth.create_access_token({"sub": user.user_name, "role": user.user_group})

    writer = PdfWriter()
    page = writer.add_blank_page(width=1191, height=842)
    stream = DecodedStreamObject()
    stream.set_data(b"1 0 0 rg 50 50 450 700 re f 0 0 1 rg 700 50 450 700 re f")
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.add_outline_item("Flute", 0)
    writer.add_outline_item("Clarinet", 0)
    output = BytesIO()
    writer.write(output)
    original = output.getvalue()
    headers = {"Authorization": f"Bearer {token}"}
    preview = client.post("/admin/songs/upload/preview", headers=headers,
                          files={"file": ("spread.pdf", original, "application/pdf")})
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert len(data["chapters"]) == 2
    assert data["pages"][0]["chapter_indices"] == [0, 1]
    assert data["pages"][0]["suggested_split"] == pytest.approx(0.5, abs=0.02)
    assert data["pages"][0]["image_data_url"].startswith("data:image/png;base64,")

    payload = {
        "upload_token": data["upload_token"], "name": "Split Test",
        "mappings": [
            {"chapter_index": 0, "create_instrument_name": "Split Flute"},
            {"chapter_index": 1, "create_instrument_name": "Split Clarinet"},
        ],
        "page_regions": [
            {"source_page": 0, "left": 0, "right": 0.5, "chapter_index": 0},
            {"source_page": 0, "left": 0.5, "right": 1, "chapter_index": 1},
        ],
    }
    invalid = {**payload, "page_regions": [payload["page_regions"][0]]}
    response = client.post("/admin/songs/upload/commit", headers=headers, json=invalid)
    assert response.status_code == 400
    source_file = admin._preview_pdf_path(data["upload_token"])
    source_file.write_bytes(original + b"changed")
    response = client.post("/admin/songs/upload/commit", headers=headers, json=payload)
    assert response.status_code == 400
    assert "verändert" in response.json()["detail"]
    source_file.write_bytes(original)
    response = client.post("/admin/songs/upload/commit", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    assert len(response.json()["scores"]) == 2
    for score in response.json()["scores"]:
        pdf_path = admin.SCORES_UPLOAD_DIR / score["storage_path"]
        pdf = PdfReader(str(pdf_path))
        assert len(pdf.pages) == 1
        assert float(pdf.pages[0].mediabox.width) == pytest.approx(595.28, abs=0.01)
        assert float(pdf.pages[0].mediabox.height) == pytest.approx(841.89, abs=0.01)
        assert score["file_hash"] == admin._hash_file(pdf_path)
    with SessionLocal() as db:
        archived = db.query(models.SongUploads).filter_by(uploaded_by_user_id=user.id).one()
        assert (admin.ORIGINAL_UPLOAD_DIR / Path(archived.upload_path).name).read_bytes() == original

    song_id = response.json()["song"]["id"]
    instrument_id = response.json()["scores"][0]["instrument_id"]
    score_preview = client.post(
        "/admin/scores/upload/preview", headers=headers, data={"song_id": str(song_id)},
        files={"file": ("spread.pdf", original, "application/pdf")},
    )
    assert score_preview.status_code == 200
    score_payload = {
        "song_id": song_id, "upload_token": score_preview.json()["upload_token"],
        "mappings": [{"chapter_index": 0, "instrument_id": instrument_id},
                     {"chapter_index": 1, "include": False}],
        "page_regions": [
            {"source_page": 0, "left": 0.5, "right": 1, "chapter_index": 0},
            {"source_page": 0, "left": 0, "right": 0.5, "chapter_index": 0, "include": True},
        ],
    }
    uploaded = client.post("/admin/scores/upload/commit", headers=headers, json=score_payload)
    assert uploaded.status_code == 200, uploaded.text
    combined = PdfReader(str(admin.SCORES_UPLOAD_DIR / uploaded.json()[0]["storage_path"]))
    assert len(combined.pages) == 2
    assert b"0 0 1 rg" in combined.pages[0].get_contents().get_data()
    assert b"1 0 0 rg" in combined.pages[1].get_contents().get_data()

    rejected = client.post("/admin/scores/upload", headers=headers,
                           data={"song_id": str(song_id), "instrument_id": str(instrument_id)},
                           files={"file": ("spread.pdf", original, "application/pdf")})
    assert rejected.status_code == 400
    assert "Vorschau" in rejected.json()["detail"]

    portrait_writer = PdfWriter()
    portrait_writer.add_blank_page(width=400, height=800)
    portrait = BytesIO()
    portrait_writer.write(portrait)
    direct = client.post("/admin/scores/upload", headers=headers,
                         data={"song_id": str(song_id), "instrument_id": str(instrument_id)},
                         files={"file": ("portrait.pdf", portrait.getvalue(), "application/pdf")})
    assert direct.status_code == 200, direct.text
    direct_page = PdfReader(str(admin.SCORES_UPLOAD_DIR / direct.json()[0]["storage_path"])).pages[0]
    assert float(direct_page.mediabox.width) == pytest.approx(595.28, abs=0.01)
    assert float(direct_page.mediabox.height) == pytest.approx(841.89, abs=0.01)


def test_pdf_commit_failure_removes_created_scores(monkeypatch, tmp_path):
    monkeypatch.setattr(admin, "SCORES_UPLOAD_DIR", tmp_path / "scores")
    monkeypatch.setattr(admin, "ORIGINAL_UPLOAD_DIR", tmp_path / "upload")
    with SessionLocal() as db:
        user = models.User(user_name="failure_admin", user_pw="hashed", user_group="admin", email="failure@example.com",
                           clear_name="Failure Admin", status="active")
        db.add(user)
        db.commit()
        token = auth.create_access_token({"sub": user.user_name, "role": user.user_group})

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    pdf = BytesIO()
    writer.write(pdf)
    headers = {"Authorization": f"Bearer {token}"}
    preview = client.post("/admin/songs/upload/preview", headers=headers,
                          files={"file": ("failure.pdf", pdf.getvalue(), "application/pdf")})
    assert preview.status_code == 200

    def fail_commit(*args, **kwargs):
        raise RuntimeError("simulated commit failure")

    monkeypatch.setattr(admin, "_commit_upload_with_original", fail_commit)
    with pytest.raises(RuntimeError, match="simulated commit failure"):
        client.post("/admin/songs/upload/commit", headers=headers, json={
            "upload_token": preview.json()["upload_token"], "name": "Failed Import",
            "mappings": [{"chapter_index": 0, "create_instrument_name": "Failure Flute"}],
            "page_regions": [{"source_page": 0, "left": 0, "right": 1, "chapter_index": 0}],
        })
    with SessionLocal() as db:
        assert db.query(models.Song).filter_by(name="Failed Import").count() == 0
        assert db.query(models.Score).count() == 0
    assert [path for path in (tmp_path / "scores").rglob("*.pdf") if path.parent.name != "_incoming"] == []


def test_outline_keeps_pages_before_first_bookmark_and_shared_page():
    chapters = admin._outline_chapters([("Flute", 1), ("Clarinet", 1), ("Oboe", 3)], 4)
    assert [(item["chapter_title"], item["start_page"], item["end_page"]) for item in chapters] == [
        ("Seiten vor dem ersten Kapitel", 0, 1),
        ("Flute", 1, 2),
        ("Clarinet", 1, 3),
        ("Oboe", 3, 4),
    ]


@pytest.mark.parametrize("kind", ["songs", "scores"])
def test_pdf_commit_excludes_removed_pages_and_rejects_empty_chapters(monkeypatch, tmp_path, kind):
    monkeypatch.setattr(admin, "SCORES_UPLOAD_DIR", tmp_path / "scores")
    monkeypatch.setattr(admin, "ORIGINAL_UPLOAD_DIR", tmp_path / "upload")
    with SessionLocal() as db:
        user = models.User(user_name="page_admin", user_pw="hashed", user_group="admin", email="page@example.com",
                           clear_name="Page Admin", status="active")
        song = models.Song(name="Page Test")
        instrument = models.Instrument(instrument_name="Page Flute", instrument_tuning="C")
        db.add_all([user, song, instrument])
        db.commit()
        token = auth.create_access_token({"sub": user.user_name, "role": user.user_group})
        song_id, instrument_id = song.id, instrument.id

    writer = PdfWriter()
    for color in (b"1 0 0", b"0 1 0", b"0 0 1"):
        page = writer.add_blank_page(width=595, height=842)
        stream = DecodedStreamObject()
        stream.set_data(color + b" rg 0 0 500 700 re f")
        page[NameObject("/Contents")] = writer._add_object(stream)
    pdf = BytesIO()
    writer.write(pdf)
    headers = {"Authorization": f"Bearer {token}"}
    preview = client.post(
        f"/admin/{kind}/upload/preview", headers=headers,
        data={"song_id": str(song_id)} if kind == "scores" else {},
        files={"file": ("pages.pdf", pdf.getvalue(), "application/pdf")},
    )
    assert preview.status_code == 200, preview.text
    regions = [
        {"source_page": 2, "left": 0, "right": 1, "chapter_index": 0},
        {"source_page": 0, "left": 0, "right": 0.5, "chapter_index": 0},
        {"source_page": 0, "left": 0.5, "right": 1, "chapter_index": 0, "include": False},
        {"source_page": 1, "left": 0, "right": 1, "chapter_index": 0, "include": False},
    ]
    payload = {
        "upload_token": preview.json()["upload_token"],
        "mappings": [{"chapter_index": 0, "instrument_id": instrument_id}],
        "page_regions": regions,
        **({"song_id": song_id} if kind == "scores" else {"name": "Page Import"}),
    }
    empty = {**payload, "page_regions": [{**region, "include": False} for region in regions]}
    response = client.post(f"/admin/{kind}/upload/commit", headers=headers, json=empty)
    assert response.status_code == 400
    assert "enthält keine Seite" in response.json()["detail"]
    missing = {**payload, "page_regions": regions[:2] + regions[3:]}
    assert client.post(f"/admin/{kind}/upload/commit", headers=headers, json=missing).status_code == 400

    response = client.post(f"/admin/{kind}/upload/commit", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    scores = response.json() if kind == "scores" else response.json()["scores"]
    output = PdfReader(str(admin.SCORES_UPLOAD_DIR / scores[0]["storage_path"]))
    assert len(output.pages) == 2
    assert b"0 0 1 rg" in output.pages[0].get_contents().get_data()
    assert b"1 0 0 rg" in output.pages[1].get_contents().get_data()
    assert all(b"0 1 0 rg" not in page.get_contents().get_data() for page in output.pages)
