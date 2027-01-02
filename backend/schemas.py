from datetime import datetime, time
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=8, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


class UserGroup(str, Enum):
    admin = "admin"
    editor = "editor"
    user = "user"


class AccessScope(str, Enum):
    user = "user"
    group = "group"
    public = "public"


class UserStatus(str, Enum):
    active = "active"
    deactivated = "deactivated"


class UserCreate(BaseModel):
    user_name: str = Field(..., min_length=3, max_length=30, pattern=r"^[a-zA-Z0-9_-]+$")
    clear_name: str
    email: EmailStr
    user_pw: str | None = Field(default=None, min_length=8, max_length=128)
    user_group: UserGroup
    status: UserStatus = UserStatus.active
    musician: bool = False
    is_singer: bool = False
    mm_username: str | None = None


class GroupOut(BaseModel):
    id: int
    name: str
    notes: str | None = None

    model_config = {"from_attributes": True}


class GroupCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    notes: str | None = None


class GroupUpdate(GroupCreate):
    pass


class UserGroupMembershipUpdate(BaseModel):
    group_ids: list[int] = Field(default_factory=list)


class GroupInstrumentMembershipUpdate(BaseModel):
    instrument_ids: list[int] = Field(default_factory=list)
    notes: str | None = None


class UserOut(BaseModel):
    id: int
    user_name: str
    user_group: UserGroup
    email: EmailStr
    clear_name: str
    groups: list[GroupOut] = Field(default_factory=list)

    status: UserStatus = UserStatus.active
    email_warning: str | None = None

    model_config = {"from_attributes": True}


class UserListElem(BaseModel):
    id: int
    user_name: str
    clear_name: str
    is_singer: bool

    model_config = {"from_attributes": True}


class InstrumentCreate(BaseModel):
    instrument_name: str = Field(..., min_length=1, max_length=128)
    instrument_tuning: str = Field(..., min_length=1, max_length=32)
    notes: str | None = None


class InstrumentUpdate(InstrumentCreate):
    pass


class InstrumentOut(InstrumentCreate):
    id: int

    model_config = {"from_attributes": True}


class AssignInstrumentRequest(BaseModel):
    instrument_ids: list[int] = Field(default_factory=list)
    notes: str | None = None


class UserInstrumentOut(BaseModel):
    id: int
    user_id: int
    instrument_id: int
    instrument_name: str | None = None
    instrument_tuning: str | None = None
    notes: str | None = None

    model_config = {"from_attributes": True}


class GroupInstrumentOut(BaseModel):
    id: int
    group_id: int
    instrument_id: int
    instrument_name: str | None = None
    instrument_tuning: str | None = None
    notes: str | None = None

    model_config = {"from_attributes": True}


class CollectionBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    notes: str | None = None


class CollectionCreate(CollectionBase):
    pass


class CollectionUpdate(CollectionBase):
    pass


class CollectionOut(CollectionBase):
    id: int

    model_config = {"from_attributes": True}


class SongCollectionsUpdate(BaseModel):
    collection_ids: list[int] = Field(default_factory=list)


class SongMetadataItemOut(BaseModel):
    id: int
    name: str
    notes: str | None = None

    model_config = {"from_attributes": True}


class SongMetadataCreate(BaseModel):
    model_config = {"extra": "forbid"}

    name: str | None = Field(default=None, min_length=1, max_length=255)
    storage_path: str | None = Field(default=None, max_length=2048)
    notes: str | None = None


class SongMetadataUpdate(SongMetadataCreate):
    pass


class SongStoragePhysicalOut(BaseModel):
    id: int
    storage_path: str | None = None
    notes: str | None = None

    model_config = {"from_attributes": True}


class SongMetadataOptionsOut(BaseModel):
    ensembles: list[SongMetadataItemOut]
    physical_storages: list[SongStoragePhysicalOut]
    kinds: list[SongMetadataItemOut]
    difficulty_levels: list[SongMetadataItemOut]
    rhythms: list[SongMetadataItemOut]


class SongBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=512)
    tune: str | None = Field(default=None, max_length=32)
    composer: str | None = Field(default=None, max_length=1024)
    arrangement: str | None = Field(default=None, max_length=1024)
    publisher: str | None = Field(default=None, max_length=1024)
    length: time | None = None
    notes: str | None = None
    physical_storage_id: int | None = Field(default=None, ge=1)
    ensemble_id: int | None = Field(default=None, ge=1)
    kind_of_song_id: int | None = Field(default=None, ge=1)
    difficulty_level_id: int | None = Field(default=None, ge=1)
    song_rythm_id: int | None = Field(default=None, ge=1)
    score_completed: bool = False
    song_with_solo: bool = False


class SongCreate(SongBase):
    pass


class SongUpdate(SongBase):
    pass


class SongPatch(SongBase):
    model_config = {"extra": "forbid"}

    # Omission is allowed; explicitly supplied null must fail validation.
    name: str = Field(default_factory=lambda: None, min_length=1, max_length=512)
    score_completed: bool = Field(default_factory=lambda: None)
    song_with_solo: bool = Field(default_factory=lambda: None)


class SongOut(SongBase):
    id: int
    collections: list[CollectionOut] = Field(default_factory=list)
    my_groups: list[GroupOut] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class ScoreBase(BaseModel):
    song_id: int
    instrument_id: int
    storage_path: str | None = Field(default=None, max_length=2048)
    notes: str | None = None


class ScoreCreate(ScoreBase):
    pass


class ScoreUpdate(ScoreBase):
    pass


class ScoreOut(ScoreBase):
    id: int
    file_hash: str | None = None
    song_name: str | None = None
    instrument_name: str | None = None


class MagicLinkCollectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    collection_id: int = Field(..., ge=1)
    all_instruments: bool = False
    group_ids: list[int] = Field(default_factory=list)
    instrument_ids: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_selection(self):
        if self.all_instruments and (self.group_ids or self.instrument_ids):
            raise ValueError("all_instruments cannot be combined with a group or instrument selection")
        if not self.all_instruments and not self.group_ids and not self.instrument_ids:
            raise ValueError("A collection share requires at least one group or instrument")
        return self


class MagicLinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_name: str | None = Field(default=None, max_length=255)
    recipient_email: EmailStr | None = None
    recipient_comment: str | None = Field(default=None, max_length=2000)
    expires_in: Literal["1_week", "2_weeks", "1_month", "1_year"] | None = None
    expires_at: str | None = None
    song_ids: list[int] = Field(default_factory=list)
    collections: list[MagicLinkCollectionCreate] = Field(default_factory=list)
    score_ids: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_expiry_and_shares(self):
        if self.expires_at is not None and self.expires_in is not None:
            raise ValueError("Use either expires_at or expires_in, not both")
        if not self.song_ids and not self.collections and not self.score_ids:
            raise ValueError("At least one concrete share is required")
        return self


class MagicLinkUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_name: str | None = Field(default=None, max_length=255)
    recipient_email: EmailStr | None = None
    recipient_comment: str | None = Field(default=None, max_length=2000)


class MagicLinkRedeem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=1)


class MagicLinkAccessOut(BaseModel):
    event_type: str
    utc_day: str
    score_id: int | None = None
    first_access_at: datetime
    last_access_at: datetime
    access_count: int


class MagicLinkCollectionOut(BaseModel):
    collection_id: int
    all_instruments: bool
    group_ids: list[int] = Field(default_factory=list)
    instrument_ids: list[int] = Field(default_factory=list)


class MagicLinkOut(BaseModel):
    id: int
    expires_at: datetime
    revoked_at: datetime | None = None
    last_used_at: datetime | None = None
    recipient_name: str | None = None
    recipient_email: str | None = None
    recipient_comment: str | None = None
    creator_id: int
    creator_name: str | None = None
    link: str | None = None
    email_warning: str | None = None
    song_ids: list[int] = Field(default_factory=list)
    collection_ids: list[int] = Field(default_factory=list)
    collections: list[MagicLinkCollectionOut] = Field(default_factory=list)
    score_ids: list[int] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class EmailSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)
    security: Literal["starttls", "tls"]
    username: str = Field(default="", max_length=255)
    password: str | None = Field(default=None, max_length=4096)
    sender: EmailStr


class EmailTestRequest(BaseModel):
    recipient: EmailStr


class ScoreUploadChapterOut(BaseModel):
    chapter_index: int
    chapter_title: str
    original_chapter_title: str | None = None
    start_page: int
    end_page: int
    suggested_instrument_id: int | None = None
    suggested_instrument_name: str | None = None
    suggested_instrument_tuning: str | None = None
    top_preview_data_url: str | None = None


class PdfPageRegion(BaseModel):
    source_page: int = Field(ge=0)
    left: float = Field(ge=0, le=1, allow_inf_nan=False)
    right: float = Field(ge=0, le=1, allow_inf_nan=False)
    top: float = Field(default=0, ge=0, le=1, allow_inf_nan=False)
    bottom: float = Field(default=1, ge=0, le=1, allow_inf_nan=False)
    chapter_index: int = Field(ge=0)
    include: bool = True


class PdfPagePreview(BaseModel):
    source_page: int
    width: float
    height: float
    image_data_url: str
    suggested_split: float | None = None
    suggested_axis: str | None = None
    chapter_indices: list[int]


class ScoreUploadPreviewOut(BaseModel):
    upload_token: str
    source_filename: str
    page_count: int
    chapters: list[ScoreUploadChapterOut] = Field(default_factory=list)
    pages: list[PdfPagePreview] = Field(default_factory=list)


class SongUploadPreviewOut(ScoreUploadPreviewOut):
    suggested_song_name: str | None = None
    suggested_composer: str | None = None
    suggested_arrangement: str | None = None


class ScoreUploadMappingIn(BaseModel):
    chapter_index: int
    include: bool = True
    instrument_id: int | None = None
    create_instrument_name: str | None = Field(default=None, max_length=128)
    create_instrument_tuning: str | None = Field(default=None, max_length=32)


class ScoreUploadCommitRequest(BaseModel):
    song_id: int
    upload_token: str = Field(..., min_length=8, max_length=255)
    notes: str | None = None
    mappings: list[ScoreUploadMappingIn] = Field(default_factory=list)
    page_regions: list[PdfPageRegion] | None = None


class SongUploadCommitRequest(BaseModel):
    upload_token: str = Field(..., min_length=8, max_length=255)
    name: str = Field(..., min_length=1, max_length=512)
    tune: str | None = Field(default=None, max_length=32)
    composer: str | None = Field(default=None, max_length=1024)
    arrangement: str | None = Field(default=None, max_length=1024)
    publisher: str | None = Field(default=None, max_length=1024)
    physical_storage_id: int | None = Field(default=None, ge=1)
    ensemble_id: int | None = Field(default=None, ge=1)
    kind_of_song_id: int | None = Field(default=None, ge=1)
    difficulty_level_id: int | None = Field(default=None, ge=1)
    song_rythm_id: int | None = Field(default=None, ge=1)
    score_completed: bool = False
    song_with_solo: bool = False
    score_notes: str | None = None
    additional_chapters: list[str] = Field(default_factory=list)
    mappings: list[ScoreUploadMappingIn] = Field(default_factory=list)
    page_regions: list[PdfPageRegion] | None = None


class LocalPdfChapter(BaseModel):
    chapter_title: str = Field(min_length=1, max_length=512)
    start_page: int = Field(ge=0)
    end_page: int = Field(ge=1)


class LocalScoreUploadCommitRequest(BaseModel):
    song_id: int = Field(ge=1)
    notes: str | None = None
    chapters: list[LocalPdfChapter] = Field(min_length=1)
    mappings: list[ScoreUploadMappingIn] = Field(default_factory=list)
    page_regions: list[PdfPageRegion] = Field(min_length=1)


class LocalSongUploadCommitRequest(SongUploadCommitRequest):
    upload_token: str | None = None
    chapters: list[LocalPdfChapter] = Field(min_length=1)
    page_regions: list[PdfPageRegion] = Field(min_length=1)


class PdfTextLine(BaseModel):
    text: str = Field(max_length=2048)
    height: int = Field(default=0, ge=0, le=10000)


class LocalPdfSuggestionsRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=512)
    title: str | None = Field(default=None, max_length=1024)
    author: str | None = Field(default=None, max_length=1024)
    lines: list[PdfTextLine] = Field(default_factory=list, max_length=60)
    chapter_titles: list[str] = Field(min_length=1, max_length=1000)


class SongUploadCommitOut(BaseModel):
    song: SongOut
    scores: list[ScoreOut] = Field(default_factory=list)


class StorageStatusOut(BaseModel):
    has_changes: bool
    database_tree_hash: str
    filesystem_tree_hash: str
    database_file_count: int
    filesystem_file_count: int
    added_files: list[str] = Field(default_factory=list)
    removed_files: list[str] = Field(default_factory=list)
    changed_files: list[str] = Field(default_factory=list)
    unmatched_files: list[str] = Field(default_factory=list)


class StorageRescrapeOut(StorageStatusOut):
    created_scores: int = 0
    updated_scores: int = 0
    removed_scores: int = 0


class UserSelfUpdate(BaseModel):
    clear_name: str | None = None
    email: EmailStr | None = None
    mm_username: str | None = None


class UserAdminUpdate(BaseModel):
    user_name: str
    clear_name: str
    email: EmailStr
    user_group: UserGroup
    musician: bool | None = None
    is_singer: bool | None = None
    mm_username: str | None = None
    status: UserStatus = UserStatus.active


class PasswordUpdateRequest(BaseModel):
    user_id: int
    old_password: str
    new_password: str = Field(..., min_length=8, max_length=128)


class PasswordResetRequest(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    csrf_token: str
    token_type: str = "bearer"
    expires_in: int
    message: str
