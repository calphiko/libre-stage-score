from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import jwt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import auth, database, models
from backend.main import app
from backend.routers import magic_links
from backend.sync import peer_auth


@pytest.fixture
def api(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)
    monkeypatch.setattr(database, "SessionLocal", sessions)
    monkeypatch.setattr(magic_links, "MAGIC_LINK_SECRET_KEY", "a-magic-link-test-key-with-at-least-32-bytes")
    monkeypatch.setenv("PUBLIC_HUB_FRONTEND_URL", "https://hub.example")
    with TestClient(app) as client:
        yield client, sessions
    engine.dispose()


def editor_headers():
    return {"Authorization": f"Bearer {auth.create_access_token({'sub': 'editor', 'role': 'editor'})}"}


def test_link_email_delivery_and_failure_preserve_link(api, monkeypatch):
    from backend.utils import mailer

    client, sessions = api
    with sessions() as db:
        db.add(models.User(user_name="editor", user_pw="hash", user_group="editor",
                           email="editor@example.com", clear_name="Editor"))
        song = models.Song(name="Shared")
        db.add(song)
        db.flush()
        song_id = song.id
        db.commit()
    sent = []
    monkeypatch.setattr(mailer, "send_email", lambda db, recipient, subject, body: sent.append((recipient, body)))
    payload = {"song_ids": [song_id], "recipient_email": "recipient@example.com"}
    response = client.post("/magic-links", headers=editor_headers(), json=payload)
    assert response.status_code == 200
    assert response.json()["email_warning"] is None
    assert sent == [("recipient@example.com", f"Für dich wurden Inhalte freigegeben:\n{response.json()['link']}")]

    def fail(*args):
        raise mailer.MailError("SMTP ausgefallen")

    monkeypatch.setattr(mailer, "send_email", fail)
    response = client.post("/magic-links", headers=editor_headers(), json=payload)
    assert response.status_code == 200
    assert response.json()["email_warning"] == "SMTP ausgefallen"
    assert response.json()["link"].startswith("https://hub.example/magic#")
    with sessions() as db:
        assert db.get(models.MagicLink, response.json()["id"]) is not None


@pytest.mark.parametrize("now", [
    datetime(2027, 3, 1, 12, 0, tzinfo=timezone.utc),
    datetime(2028, 2, 29, 12, 0, tzinfo=timezone.utc),
])
def test_create_link_for_one_year(api, monkeypatch, now):
    client, sessions = api
    with sessions() as db:
        db.add(models.User(
            user_name="editor",
            user_pw="hash",
            user_group="editor",
            email="editor@example.com",
            clear_name="Editor",
        ))
        song = models.Song(name="Year-long share")
        db.add(song)
        db.flush()
        song_id = song.id
        db.commit()
    monkeypatch.setattr(magic_links, "_utc_now", lambda: now)

    response = client.post(
        "/magic-links",
        headers=editor_headers(),
        json={"expires_in": "1_year", "song_ids": [song_id]},
    )
    assert response.status_code == 200, response.text
    assert datetime.fromisoformat(response.json()["expires_at"]).replace(tzinfo=timezone.utc) == now + timedelta(days=365)


def test_create_redeem_and_share_scope(api):
    client, sessions = api
    with sessions() as db:
        editor = models.User(
            user_name="editor",
            user_pw="hash",
            user_group="editor",
            email="editor@example.com",
            clear_name="Editor",
        )
        instrument = models.Instrument(instrument_name="Flute", instrument_tuning="C")
        song = models.Song(name="Test Song")
        db.add_all([editor, instrument, song])
        db.flush()
        score = models.Score(song_id=song.id, instrument_id=instrument.id)
        db.add(score)
        db.commit()
        ids = {"song": song.id, "score": score.id}

    created = client.post(
        "/magic-links",
        headers=editor_headers(),
        json={"expires_in": "1_week", "song_ids": [ids["song"]]},
    )
    assert created.status_code == 200
    payload = created.json()
    assert payload["link"].startswith("https://hub.example/magic#")
    token = payload["link"].rsplit("#", 1)[1]

    copied = client.post(
        f"/magic-links/{payload['id']}/copy",
        headers=editor_headers(),
    )
    assert copied.status_code == 200
    assert copied.json()["link"] == payload["link"]

    session = client.get("/magic-links/session", headers={"Authorization": f"Bearer {token}"})
    assert session.status_code == 200

    songs = client.get("/magic-links/songs", headers={"Authorization": f"Bearer {token}"})
    assert songs.status_code == 200
    assert [item["id"] for item in songs.json()] == [ids["song"]]

    denied = client.get(
        "/magic-links/scores/999/document",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert denied.status_code == 404


def test_single_score_and_whole_song_shares_are_distinct(api):
    client, sessions = api
    with sessions() as db:
        db.add(models.User(
            user_name="editor",
            user_pw="hash",
            user_group="editor",
            email="editor@example.com",
            clear_name="Editor",
        ))
        song = models.Song(name="Two scores")
        instrument = models.Instrument(instrument_name="Flute", instrument_tuning="C")
        db.add_all([song, instrument])
        db.flush()
        scores = [models.Score(song_id=song.id, instrument_id=instrument.id) for _ in range(2)]
        db.add_all(scores)
        db.flush()
        song_id = song.id
        score_ids = [score.id for score in scores]
        db.commit()

    def share(payload):
        response = client.post("/magic-links", headers=editor_headers(), json=payload)
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['link'].rsplit('#', 1)[1]}"}

    single_headers = share({"expires_in": "1_week", "score_ids": [score_ids[0]]})
    single_scores = client.get("/magic-links/scores", headers=single_headers)
    assert single_scores.status_code == 200
    assert [score["id"] for score in single_scores.json()] == [score_ids[0]]
    assert client.get(f"/magic-links/scores/{score_ids[1]}/document", headers=single_headers).status_code == 403

    song_headers = share({"expires_in": "1_week", "song_ids": [song_id]})
    song_scores = client.get("/magic-links/scores", headers=song_headers)
    assert song_scores.status_code == 200
    assert {score["id"] for score in song_scores.json()} == set(score_ids)


def test_editor_can_update_own_link_metadata(api):
    client, sessions = api
    with sessions() as db:
        editor = models.User(
            user_name="editor",
            user_pw="hash",
            user_group="editor",
            email="editor@example.com",
            clear_name="Editor",
        )
        song = models.Song(name="Editable Song")
        db.add_all([editor, song])
        db.flush()
        db.commit()
        song_id = song.id

    created = client.post(
        "/magic-links",
        headers=editor_headers(),
        json={"expires_in": "1_week", "song_ids": [song_id]},
    )
    assert created.status_code == 200
    link_id = created.json()["id"]

    updated = client.put(
        f"/magic-links/{link_id}",
        headers=editor_headers(),
        json={
            "recipient_name": "Recipient",
            "recipient_email": "recipient@example.com",
            "recipient_comment": "Updated comment",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["recipient_name"] == "Recipient"
    assert updated.json()["recipient_email"] == "recipient@example.com"


def test_editor_cannot_revoke_other_editor_link(api):
    client, sessions = api
    with sessions() as db:
        creator = models.User(
            user_name="creator",
            user_pw="hash",
            user_group="admin",
            email="creator@example.com",
            clear_name="Creator",
        )
        song = models.Song(name="Other Song")
        db.add_all([creator, song])
        db.flush()
        db.add(
            models.MagicLink(
                jti="11111111-1111-1111-1111-111111111111",
                token_hash="a" * 64,
                creator_id=creator.id,
                created_at=datetime.now(timezone.utc),
                expires_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
        link_id = db.query(models.MagicLink).filter_by(creator_id=creator.id).one().id

    denied = client.delete(f"/magic-links/{link_id}", headers=editor_headers())
    assert denied.status_code in {403, 404}


def test_share_does_not_disclose_other_collections(api):
    client, sessions = api
    with sessions() as db:
        db.add(models.User(
            user_name="editor", user_pw="hash", user_group="editor",
            email="editor@example.com", clear_name="Editor",
        ))
        song = models.Song(name="Shared song")
        instrument = models.Instrument(instrument_name="Flute", instrument_tuning="C")
        allowed = models.Collection(name="Allowed")
        private = models.Collection(name="Private", notes="Private notes")
        db.add_all([song, instrument, allowed, private])
        db.flush()
        db.add_all([
            models.Score(song_id=song.id, instrument_id=instrument.id),
            models.SongCollection(song_id=song.id, collection_id=allowed.id),
            models.SongCollection(song_id=song.id, collection_id=private.id),
        ])
        db.commit()
        allowed_id = allowed.id

    created = client.post("/magic-links", headers=editor_headers(), json={
        "expires_in": "1_week",
        "collections": [{"collection_id": allowed_id, "all_instruments": True}],
    })
    assert created.status_code == 200, created.text
    token = created.json()["link"].split("#", 1)[1]
    response = client.get("/magic-links/collections", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [allowed_id]
    assert response.headers["cache-control"] == "no-store, private"


@pytest.mark.parametrize("missing", ["key", "hub_url"])
def test_missing_hub_configuration_does_not_create_link(api, monkeypatch, missing):
    client, sessions = api
    with sessions() as db:
        db.add(models.User(
            user_name="editor", user_pw="hash", user_group="editor",
            email="editor@example.com", clear_name="Editor",
        ))
        song = models.Song(name="Shared song")
        db.add(song)
        db.commit()
        song_id = song.id
    if missing == "key":
        monkeypatch.setattr(magic_links, "MAGIC_LINK_SECRET_KEY", None)
    else:
        monkeypatch.delenv("PUBLIC_HUB_FRONTEND_URL")
    response = client.post("/magic-links", headers=editor_headers(), json={"song_ids": [song_id]})
    assert response.status_code == 503
    with sessions() as db:
        assert db.query(models.MagicLink).count() == 0


def test_access_aggregation_handles_parallel_requests(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'access.sqlite'}", connect_args={"timeout": 10})
    models.Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions() as db:
        db.add(models.NodeIdentity(node_id=str(uuid4()), name="Hub"))
        user = models.User(
            user_name="editor", user_pw="hash", user_group="editor",
            email="editor@example.com", clear_name="Editor",
        )
        db.add(user)
        db.flush()
        link = models.MagicLink(
            jti=str(uuid4()), token_hash="a" * 64, creator_id=user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
        db.add(link)
        db.commit()
        link_id = link.id

    def record(_):
        with sessions() as db:
            magic_links._record_access(db, link_id, "redeem", None)
            db.commit()

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(record, range(40)))
    with sessions() as db:
        assert db.query(models.MagicLinkAccess).one().access_count == 40
    engine.dispose()


def test_hub_accepts_bound_delegation_once(api, monkeypatch):
    client, sessions = api
    secret = "delegation-test-signing-key-at-least-32-bytes"
    monkeypatch.setenv("SYNC_TEST_DELEGATION_KEY", secret)
    monkeypatch.setattr(peer_auth, "_is_secure_transport", lambda _request: True)

    hub_id = str(uuid4())
    spoke_id = str(uuid4())
    monkeypatch.setenv("MAGIC_LINK_ALLOWED_SPOKES", spoke_id)
    user_uuid = str(uuid4())
    song_uuid = str(uuid4())
    with sessions() as db:
        db.add(models.NodeIdentity(node_id=hub_id, name="Hub"))
        editor = models.User(
            uuid=user_uuid,
            user_name="delegated-editor",
            user_pw="hash",
            user_group="editor",
            email="delegated@example.com",
            clear_name="Delegated Editor",
        )
        song = models.Song(uuid=song_uuid, name="Delegated Song")
        db.add_all([
            editor,
            song,
            models.SyncPeer(
                peer_id=spoke_id,
                url="https://spoke.example",
                credentials_reference="SYNC_TEST_DELEGATION_KEY",
                active=True,
            ),
            models.SyncCursor(
                peer_id=spoke_id,
                last_sent=10,
                last_received=20,
                last_success_at=datetime.now(timezone.utc),
            ),
        ])
        db.commit()

    peer_token = peer_auth.create_token(hub_id, spoke_id, "SYNC_TEST_DELEGATION_KEY")
    payload = {
        "recipient_name": None,
        "recipient_email": None,
        "recipient_comment": None,
        "expires_in": "1_week",
        "expires_at": None,
        "song_uuids": [song_uuid],
        "score_uuids": [],
        "collections": [],
    }
    import hashlib
    import json
    payload_hash = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    now = datetime.now(timezone.utc)
    delegation = jwt.encode(
        {
            "typ": "magic-link-delegation",
            "iss": spoke_id,
            "sub": user_uuid,
            "aud": hub_id,
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "jti": str(uuid4()),
            "hub_id": hub_id,
            "spoke_id": spoke_id,
            "action": "create",
            "payload_hash": payload_hash,
        },
        secret,
        algorithm="HS256",
    )
    headers = {
        "Authorization": f"Bearer {peer_token}",
        "X-Sync-Node-ID": spoke_id,
        "X-Sync-Protocol-Version": "1",
        "X-Sync-Schema-Version": "1",
    }
    body = {
        "delegation": delegation,
        "action": "create",
        "payload": payload,
        "spoke_push_cursor": 20,
        "spoke_pull_cursor": 10,
        "spoke_last_success_at": now.isoformat(),
    }
    altered = {**body, "payload": {**payload, "song_uuids": [str(uuid4())]}}
    assert client.post("/sync/magic-links/delegate", headers=headers, json=altered).status_code == 401
    long_claims = jwt.decode(delegation, options={"verify_signature": False})
    long_claims["exp"] = long_claims["iat"] + 600
    long_body = {**body, "delegation": jwt.encode(long_claims, secret, algorithm="HS256")}
    assert client.post("/sync/magic-links/delegate", headers=headers, json=long_body).status_code == 401
    created = client.post("/sync/magic-links/delegate", headers=headers, json=body)
    assert created.status_code == 200, created.text
    assert created.json()["link"].startswith("https://hub.example/magic#")

    repeated = client.post("/sync/magic-links/delegate", headers=headers, json=body)
    assert repeated.status_code == 409
