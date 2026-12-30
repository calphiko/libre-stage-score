from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import auth, database, models
from backend.main import app
from backend.routers import magic_links
from backend.sync import magic_link_client, router as sync_router, worker
from backend.sync.outbox import changes_from_peer


@pytest.fixture
def nodes(monkeypatch):
    hub_id, spoke_id, user_uuid, song_uuid = (str(uuid4()) for _ in range(4))
    engines = [
        create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        for _ in range(2)
    ]
    hub_sessions, spoke_sessions = [sessionmaker(bind=engine, autoflush=False) for engine in engines]
    for engine in engines:
        models.Base.metadata.create_all(engine)

    for sessions, node_id, hub_node_id, peer_id, song_id in (
        (hub_sessions, hub_id, None, spoke_id, 10),
        (spoke_sessions, spoke_id, hub_id, hub_id, 20),
    ):
        with sessions() as db:
            db.add_all([
                models.NodeIdentity(id=1, node_id=node_id, hub_node_id=hub_node_id, name="Node"),
                models.SyncPeer(peer_id=peer_id, url="https://hub.example", credentials_reference="TEST_PEER_KEY"),
            ])
            db.commit()
            with changes_from_peer(db, peer_id):
                db.add_all([
                    models.User(
                        uuid=user_uuid, user_name="editor", user_pw="hash", user_group="editor",
                        email="editor@example.com", clear_name="Editor",
                    ),
                    models.Song(id=song_id, uuid=song_uuid, name="Shared song"),
                ])
                db.commit()

    monkeypatch.setenv("TEST_PEER_KEY", "a-peer-test-signing-key-with-at-least-32-bytes")
    monkeypatch.setenv("PUBLIC_HUB_FRONTEND_URL", "https://hub.example")
    monkeypatch.setattr(magic_links, "MAGIC_LINK_SECRET_KEY", "a-magic-link-test-key-with-at-least-32-bytes")
    monkeypatch.setenv("MAGIC_LINK_ALLOWED_SPOKES", spoke_id)
    monkeypatch.setenv("SYNC_PDF_STRATEGY", "metadata")
    monkeypatch.delenv("NODE_ID", raising=False)
    monkeypatch.delenv("MAGIC_LINK_HUB_NODE_ID", raising=False)
    monkeypatch.setattr(database, "SessionLocal", spoke_sessions)
    monkeypatch.setattr(worker, "SessionLocal", spoke_sessions)

    hub_app = FastAPI()
    hub_app.include_router(sync_router.router)
    hub_app.include_router(magic_links.router)

    def hub_db():
        with hub_sessions() as db:
            yield db

    hub_app.dependency_overrides[auth.get_db] = hub_db
    with TestClient(hub_app, base_url="https://hub.example") as hub_client, TestClient(app) as spoke_client:
        actual_client = httpx.Client

        def forward(request):
            response = hub_client.request(
                request.method,
                str(request.url),
                headers=dict(request.headers),
                content=request.read(),
            )
            return httpx.Response(
                response.status_code,
                headers={k: v for k, v in response.headers.items() if k.lower() not in {"content-encoding", "content-length"}},
                content=response.content,
                request=request,
            )

        def make_client(*_args, **_kwargs):
            return actual_client(transport=httpx.MockTransport(forward))

        monkeypatch.setattr(magic_link_client.httpx, "Client", make_client)
        yield spoke_client, hub_client, hub_sessions, spoke_sessions
    for engine in engines:
        engine.dispose()


def _headers():
    return {"Authorization": f"Bearer {auth.create_access_token({'sub': 'editor', 'role': 'editor'})}"}


def test_spoke_manages_hub_link_with_different_local_ids(nodes):
    client, hub_client, hub_sessions, spoke_sessions = nodes
    created = client.post("/magic-links", headers=_headers(), json={"expires_in": "1_week", "song_ids": [20]})
    assert created.status_code == 200, created.text
    link = created.json()
    assert link["link"].startswith("https://hub.example/magic#")
    assert link["song_ids"] == [20]
    with hub_sessions() as db:
        assert db.scalar(select(models.MagicLinkSong.song_id)) == 10
        assert db.scalar(select(models.MagicLink.id)) == link["id"]
    with spoke_sessions() as db:
        assert db.scalar(select(models.MagicLink.id)) is None

    token = link["link"].split("#", 1)[1]
    session = hub_client.get("/magic-links/session", headers={"Authorization": f"Bearer {token}"})
    assert session.status_code == 200, session.text

    listed = client.get("/magic-links", headers=_headers())
    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["song_ids"] == [20]
    copied = client.post(f"/magic-links/{link['id']}/copy", headers=_headers())
    assert copied.status_code == 200, copied.text
    assert copied.json()["link"] == link["link"]
    updated = client.put(
        f"/magic-links/{link['id']}", headers=_headers(), json={"recipient_name": "Guest"}
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["recipient_name"] == "Guest"
    access = client.get(f"/magic-links/{link['id']}/access", headers=_headers())
    assert access.status_code == 200, access.text
    revoked = client.delete(f"/magic-links/{link['id']}", headers=_headers())
    assert revoked.status_code == 200, revoked.text
    with hub_sessions() as db:
        assert db.get(models.MagicLink, link["id"]).revoked_at is not None


def test_spoke_emails_the_hub_link_once(nodes, monkeypatch):
    from backend.utils import mailer

    client, _hub_client, _hub_sessions, _spoke_sessions = nodes
    sent = []
    monkeypatch.setattr(mailer, "send_email", lambda db, recipient, subject, body: sent.append((recipient, body)))
    response = client.post("/magic-links", headers=_headers(), json={
        "song_ids": [20], "recipient_email": "recipient@example.com",
    })
    assert response.status_code == 200, response.text
    assert sent == [("recipient@example.com", f"Für dich wurden Inhalte freigegeben:\n{response.json()['link']}")]


def test_spoke_does_not_create_locally_when_hub_is_unavailable(nodes, monkeypatch):
    client, _hub_client, hub_sessions, spoke_sessions = nodes

    def offline(*_args, **_kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(worker, "sync_peer_once", offline)
    response = client.post("/magic-links", headers=_headers(), json={"expires_in": "1_week", "song_ids": [20]})
    assert response.status_code == 503
    with hub_sessions() as db:
        assert db.scalar(select(models.MagicLink.id)) is None
    with spoke_sessions() as db:
        assert db.scalar(select(models.MagicLink.id)) is None


def test_spoke_pushes_new_song_to_hub_before_creating_link(nodes):
    client, _hub_client, hub_sessions, spoke_sessions = nodes
    with spoke_sessions() as db:
        song = models.Song(name="New local song")
        db.add(song)
        db.commit()
        song_id, song_uuid = song.id, song.uuid
    response = client.post("/magic-links", headers=_headers(), json={"song_ids": [song_id]})
    assert response.status_code == 200, response.text
    with hub_sessions() as db:
        hub_song = db.scalar(select(models.Song).where(models.Song.uuid == song_uuid))
        assert hub_song is not None
        assert db.scalar(select(models.MagicLinkSong.song_id)) == hub_song.id


def test_spoke_translates_collection_and_instrument_uuids(nodes):
    client, _hub_client, hub_sessions, spoke_sessions = nodes
    collection_uuid, instrument_uuid, group_uuid = (str(uuid4()) for _ in range(3))
    for sessions, number in ((hub_sessions, 1), (spoke_sessions, 2)):
        with sessions() as db:
            with changes_from_peer(db, str(uuid4())):
                db.add_all([
                    models.Collection(id=number, uuid=collection_uuid, name="Concert"),
                    models.Instrument(id=number, uuid=instrument_uuid, instrument_name="Flute", instrument_tuning="C"),
                    models.Group(id=number, uuid=group_uuid, name="Wind"),
                ])
                db.commit()
    response = client.post("/magic-links", headers=_headers(), json={
        "collections": [{"collection_id": 2, "group_ids": [2], "instrument_ids": [2]}],
    })
    assert response.status_code == 200, response.text
    assert response.json()["collections"] == [{
        "collection_id": 2, "all_instruments": False, "group_ids": [2], "instrument_ids": [2],
    }]
    with hub_sessions() as db:
        assert db.scalar(select(models.MagicLinkCollection.collection_id)) == 1
        assert db.scalar(select(models.MagicLinkCollectionGroup.group_id)) == 1
        assert db.scalar(select(models.MagicLinkCollectionInstrument.instrument_id)) == 1


def test_hub_rejects_spoke_without_delegation_permission(nodes, monkeypatch):
    client, _hub_client, hub_sessions, spoke_sessions = nodes
    monkeypatch.setenv("MAGIC_LINK_ALLOWED_SPOKES", str(uuid4()))
    response = client.post("/magic-links", headers=_headers(), json={"song_ids": [20]})
    assert response.status_code == 403
    with hub_sessions() as db:
        assert db.scalar(select(models.MagicLink.id)) is None
    with spoke_sessions() as db:
        assert db.scalar(select(models.MagicLink.id)) is None


def test_hub_enforces_its_current_user_role(nodes):
    client, _hub_client, hub_sessions, spoke_sessions = nodes
    with hub_sessions() as db:
        with changes_from_peer(db, str(uuid4())):
            db.scalar(select(models.User).where(models.User.user_name == "editor")).user_group = "user"
            db.commit()
    response = client.post("/magic-links", headers=_headers(), json={"song_ids": [20]})
    assert response.status_code == 403
    with spoke_sessions() as db:
        assert db.scalar(select(models.MagicLink.id)) is None


def test_open_sync_conflict_blocks_delegation(nodes):
    client, _hub_client, hub_sessions, _spoke_sessions = nodes
    with hub_sessions() as db:
        db.add(models.SyncConflict(
            table_name="songs", record_uuid=str(uuid4()), remote_node_id=str(uuid4()),
            reason="conflict", status="open",
        ))
        db.commit()
    response = client.post("/magic-links", headers=_headers(), json={"song_ids": [20]})
    assert response.status_code == 409
    with hub_sessions() as db:
        assert db.scalar(select(models.MagicLink.id)) is None


def test_unknown_existing_node_fails_closed(nodes, monkeypatch):
    client, _hub_client, _hub_sessions, spoke_sessions = nodes
    monkeypatch.delenv("MAGIC_LINK_ALLOWED_SPOKES")
    with spoke_sessions() as db:
        db.get(models.NodeIdentity, 1).hub_node_id = None
        db.commit()
    response = client.post("/magic-links", headers=_headers(), json={"song_ids": [20]})
    assert response.status_code == 503
    with spoke_sessions() as db:
        assert db.scalar(select(models.MagicLink.id)) is None
