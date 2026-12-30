from datetime import datetime, time, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    Time,
    UniqueConstraint,
    and_,
)
from sqlalchemy.orm import Mapped, declarative_base, mapped_column, relationship

from backend.sync.clock import new_uuid7, next_hlc
from backend.sync.identity import current_node_id


Base = declarative_base()


class EmailSettings(Base):
    __tablename__ = "email_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    security: Mapped[str] = mapped_column(String(16), nullable=False)
    username: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    password: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sender: Mapped[str] = mapped_column(String(512), nullable=False)


class ReplicatedMixin:
    uuid: Mapped[str] = mapped_column(String(36), default=new_uuid7, unique=True, index=True, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, default=next_hlc, nullable=False)
    updated_by_node: Mapped[str] = mapped_column(String(36), default=current_node_id, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    deleted_at: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class Group(ReplicatedMixin, Base):
    __tablename__ = "groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    user_memberships: Mapped[list["UserGroupMembership"]] = relationship(
        "UserGroupMembership",
        back_populates="group",
        cascade="all, delete-orphan",
    )
    instrument_memberships: Mapped[list["GroupInstrumentMembership"]] = relationship(
        "GroupInstrumentMembership",
        back_populates="group",
        cascade="all, delete-orphan",
    )
    document_accesses: Mapped[list["DocumentAccess"]] = relationship(
        "DocumentAccess",
        back_populates="group",
        cascade="all, delete-orphan",
    )

    @property
    def users(self) -> list["User"]:
        return [membership.user for membership in self.user_memberships if membership.user is not None]

    @property
    def instruments(self) -> list["Instrument"]:
        return [membership.instrument for membership in self.instrument_memberships if membership.instrument is not None]


class User(ReplicatedMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_name: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    user_pw: Mapped[str] = mapped_column(String(512), nullable=False)
    user_group: Mapped[str] = mapped_column(String(128), nullable=False, default="user", server_default="user")
    email: Mapped[str] = mapped_column(String(512), nullable=False)
    clear_name: Mapped[str] = mapped_column(String(1024), nullable=False)
    musician: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_singer: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mm_username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", server_default="active")

    group_memberships: Mapped[list["UserGroupMembership"]] = relationship(
        "UserGroupMembership",
        back_populates="user",
        cascade="all, delete-orphan",
    )

    @property
    def groups(self) -> list["Group"]:
        return [membership.group for membership in self.group_memberships if membership.group is not None]

    user_instruments: Mapped[list["UserInstrument"]] = relationship(
        "UserInstrument",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    document_accesses: Mapped[list["DocumentAccess"]] = relationship(
        "DocumentAccess",
        back_populates="user",
        cascade="all, delete-orphan",
    )


class UserGroupMembership(ReplicatedMixin, Base):
    __tablename__ = "user_groups"
    __table_args__ = (UniqueConstraint("user_id", "group_id", name="uq_user_group"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    group_id: Mapped[int] = mapped_column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False)

    user: Mapped["User"] = relationship("User", back_populates="group_memberships")
    group: Mapped["Group"] = relationship("Group", back_populates="user_memberships")


class DocumentAccess(ReplicatedMixin, Base):
    __tablename__ = "document_access"
    __table_args__ = (
        UniqueConstraint("document_type", "document_id", "user_id", "group_id", name="uq_document_access"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    document_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    document_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    group_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=True)

    user: Mapped["User | None"] = relationship("User", back_populates="document_accesses")
    group: Mapped["Group | None"] = relationship("Group", back_populates="document_accesses")


class UsedPasswordResetToken(Base):
    __tablename__ = "used_password_reset_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    used_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    user: Mapped["User"] = relationship("User", backref="refresh_tokens")


class TokenBlacklist(Base):
    __tablename__ = "token_blacklist"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    blacklisted_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Instrument(ReplicatedMixin, Base):
    __tablename__ = "instruments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    instrument_name: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    instrument_tuning: Mapped[str] = mapped_column(String(32), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    user_instruments: Mapped[list["UserInstrument"]] = relationship(
        "UserInstrument",
        back_populates="instrument",
        cascade="all, delete-orphan",
    )
    group_memberships: Mapped[list["GroupInstrumentMembership"]] = relationship(
        "GroupInstrumentMembership",
        back_populates="instrument",
        cascade="all, delete-orphan",
    )


class SongCollection(ReplicatedMixin, Base):
    __tablename__ = "song_collections"

    song_id: Mapped[int] = mapped_column(Integer, ForeignKey("songs.id", ondelete="CASCADE"), primary_key=True)
    collection_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True
    )


class Collection(ReplicatedMixin, Base):
    __tablename__ = "collections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    songs: Mapped[list["Song"]] = relationship(
        "Song",
        secondary="song_collections",
        primaryjoin="Collection.id == SongCollection.collection_id",
        secondaryjoin=lambda: and_(Song.id == SongCollection.song_id, SongCollection.deleted_at.is_(None)),
        back_populates="collections",
    )

class Ensemble(ReplicatedMixin, Base):
    __tablename__ = "ensembles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

class SongStoragePhysical(ReplicatedMixin, Base):
    __tablename__ = "song_storage_physical"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    storage_path: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

class KindOfSong(ReplicatedMixin, Base):
    __tablename__ = "kind_of_song"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

class DifficultyLevel(ReplicatedMixin, Base):
    __tablename__ = "difficulty_level"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

class SongRythm(ReplicatedMixin, Base):
    __tablename__ = "song_rythm"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

class SongUploads(ReplicatedMixin, Base):
    __tablename__ = "song_uploads"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    song_id: Mapped[int] = mapped_column(Integer, ForeignKey("songs.id", ondelete="CASCADE"), nullable=False)
    upload_path: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    uploaded_by_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

class Song(ReplicatedMixin, Base):
    __tablename__ = "songs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(512), unique=False, index=True, nullable=False)
    arrangement: Mapped[str | None] = mapped_column(String(1024), nullable=True, index=True)
    tune: Mapped[str | None] = mapped_column(String(32), nullable=True)
    composer: Mapped[str | None] = mapped_column(String(1024), nullable=True, index=True)
    publisher: Mapped[str | None] = mapped_column(String(1024), nullable=True, index=True)
    length: Mapped[time | None] = mapped_column(Time, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    physical_storage_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("song_storage_physical.id"), nullable=True)
    ensemble_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("ensembles.id"), nullable=True)
    kind_of_song_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("kind_of_song.id"), nullable=True)
    difficulty_level_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("difficulty_level.id"), nullable=True)
    song_rythm_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("song_rythm.id"), nullable=True)
    score_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    song_with_solo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    collections: Mapped[list["Collection"]] = relationship(
        "Collection",
        secondary="song_collections",
        primaryjoin="Song.id == SongCollection.song_id",
        secondaryjoin=lambda: and_(Collection.id == SongCollection.collection_id, SongCollection.deleted_at.is_(None)),
        back_populates="songs",
    )


class Score(ReplicatedMixin, Base):
    __tablename__ = "scores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    song_id: Mapped[int] = mapped_column(Integer, ForeignKey("songs.id"), nullable=False)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id"), nullable=False)
    storage_path: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    file_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class UserInstrument(ReplicatedMixin, Base):
    __tablename__ = "user_instruments"
    __table_args__ = (UniqueConstraint("user_id", "instrument_id", name="uq_user_instrument"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    user: Mapped["User"] = relationship("User", back_populates="user_instruments")
    instrument: Mapped["Instrument"] = relationship("Instrument", back_populates="user_instruments")


class GroupInstrumentMembership(ReplicatedMixin, Base):
    __tablename__ = "group_instruments"
    __table_args__ = (UniqueConstraint("group_id", "instrument_id", name="uq_group_instrument"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    group_id: Mapped[int] = mapped_column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False)
    instrument_id: Mapped[int] = mapped_column(Integer, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    group: Mapped["Group"] = relationship("Group", back_populates="instrument_memberships")
    instrument: Mapped["Instrument"] = relationship("Instrument", back_populates="group_memberships")


class MagicLink(Base):
    __tablename__ = "magic_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    jti: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    creator_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recipient_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recipient_email: Mapped[str | None] = mapped_column(String(512), nullable=True)
    recipient_comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    creator: Mapped["User"] = relationship("User")


class MagicLinkSong(Base):
    __tablename__ = "magic_link_song"
    __table_args__ = (UniqueConstraint("magic_link_id", "song_id", name="uq_magic_link_song"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    magic_link_id: Mapped[int] = mapped_column(Integer, ForeignKey("magic_links.id", ondelete="CASCADE"), nullable=False)
    song_id: Mapped[int] = mapped_column(Integer, ForeignKey("songs.id", ondelete="CASCADE"), nullable=False)


class MagicLinkCollection(Base):
    __tablename__ = "magic_link_collections"
    __table_args__ = (UniqueConstraint("magic_link_id", "collection_id", name="uq_magic_link_collection"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    magic_link_id: Mapped[int] = mapped_column(Integer, ForeignKey("magic_links.id", ondelete="CASCADE"), nullable=False)
    collection_id: Mapped[int] = mapped_column(Integer, ForeignKey("collections.id", ondelete="CASCADE"), nullable=False)
    all_instruments: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class MagicLinkCollectionGroup(Base):
    __tablename__ = "magic_link_collection_groups"
    __table_args__ = (UniqueConstraint("magic_link_collection_id", "group_id", name="uq_magic_link_collection_group"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    magic_link_collection_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("magic_link_collections.id", ondelete="CASCADE"), nullable=False
    )
    group_id: Mapped[int] = mapped_column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False)


class MagicLinkCollectionInstrument(Base):
    __tablename__ = "magic_link_collection_instruments"
    __table_args__ = (
        UniqueConstraint("magic_link_collection_id", "instrument_id", name="uq_magic_link_collection_instrument"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    magic_link_collection_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("magic_link_collections.id", ondelete="CASCADE"), nullable=False
    )
    instrument_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False
    )


class MagicLinkSongInstrument(Base):
    __tablename__ = "magic_link_song_instrument"
    __table_args__ = (UniqueConstraint("magic_link_id", "score_id", name="uq_magic_link_score"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    magic_link_id: Mapped[int] = mapped_column(Integer, ForeignKey("magic_links.id", ondelete="CASCADE"), nullable=False)
    score_id: Mapped[int] = mapped_column(Integer, ForeignKey("scores.id", ondelete="CASCADE"), nullable=False)


class MagicLinkAccess(Base):
    __tablename__ = "magic_link_access"
    __table_args__ = (
        UniqueConstraint(
            "magic_link_id",
            "event_type",
            "utc_day",
            "score_scope_key",
            name="uq_magic_link_access_scope",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    magic_link_id: Mapped[int] = mapped_column(Integer, ForeignKey("magic_links.id", ondelete="CASCADE"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    score_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("scores.id", ondelete="SET NULL"), nullable=True)
    utc_day: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    first_access_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_access_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    access_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    score_scope_key: Mapped[int] = mapped_column(Integer, nullable=False)


class MagicLinkDocumentOperation(Base):
    __tablename__ = "magic_link_document_operations"
    __table_args__ = (
        UniqueConstraint("magic_link_id", "operation_id", name="uq_magic_link_document_operation"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    magic_link_id: Mapped[int] = mapped_column(Integer, ForeignKey("magic_links.id", ondelete="CASCADE"), nullable=False)
    score_id: Mapped[int] = mapped_column(Integer, ForeignKey("scores.id", ondelete="CASCADE"), nullable=False)
    operation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    succeeded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MagicLinkDelegationUse(Base):
    __tablename__ = "magic_link_delegation_uses"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    hub_id: Mapped[str] = mapped_column(String(36), nullable=False)
    spoke_id: Mapped[str] = mapped_column(String(36), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NodeIdentity(Base):
    __tablename__ = "node_identity"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    node_id: Mapped[str] = mapped_column(String(36), default=new_uuid7, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="local-node")
    key_reference: Mapped[str | None] = mapped_column(String(512), nullable=True)
    hub_node_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class SyncPeer(Base):
    __tablename__ = "sync_peers"

    peer_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    credentials_reference: Mapped[str | None] = mapped_column(String(512), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class SyncCursor(Base):
    __tablename__ = "sync_cursors"

    peer_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sync_peers.peer_id", ondelete="CASCADE"), primary_key=True
    )
    last_sent: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    last_received: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ChangeLog(Base):
    __tablename__ = "change_log"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    table_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    record_uuid: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    hlc: Mapped[int] = mapped_column(BigInteger, nullable=False)
    node_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )


class SyncConflict(Base):
    __tablename__ = "sync_conflicts"

    conflict_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid7)
    table_name: Mapped[str] = mapped_column(String(128), nullable=False)
    record_uuid: Mapped[str] = mapped_column(String(36), nullable=False)
    local_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    remote_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    remote_node_id: Mapped[str] = mapped_column(String(36), nullable=False)
    reason: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SyncAudit(Base):
    __tablename__ = "sync_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    remote_node_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    change_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    table_name: Mapped[str] = mapped_column(String(128), nullable=False)
    record_uuid: Mapped[str] = mapped_column(String(36), nullable=False)
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    hlc: Mapped[int] = mapped_column(BigInteger, nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )


class FileBlob(Base):
    __tablename__ = "file_blobs"
    __table_args__ = (
        CheckConstraint("status IN ('missing', 'present', 'transferring')", name="ck_file_blobs_status"),
    )

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="missing", nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, default=next_hlc, nullable=False)