"""Cirvel 插件状态接口、事件载荷、统一待办队列与配置契约模型。"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

AttentionCategory = Literal[
    "downloader_offline",
    "disk_offline",
    "torrent_active",
    "protected_tag",
    "cloud_ambiguous",
    "cloud_rate_limit",
    "release_unconfirmed",
    "admin_required",
    "unsafe",
    "manual_check",
]
MediaTypeKind = Literal["movie", "tv"]
PendingJobKind = Literal[
    "plex_delete",
    "history_source_cleanup",
    "cloud_delete",
    "cloud_strm_remove",
    "keep_strm_finish",
    "release_run",
    "release_cleanup",
]


class IntegrationEventPart(BaseModel):
    model_config = ConfigDict(extra="ignore")
    path: str
    kind: str
    size: Optional[int] = None


class IntegrationEventItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: str
    title: Optional[str] = None
    show_title: Optional[str] = None
    year: Optional[int] = None
    season: Optional[int] = None
    episode: Optional[int] = None
    guids: list[str] = Field(default_factory=list)
    library_id: Optional[str] = None


class IntegrationEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")
    event_id: str
    type: str
    time: Optional[int] = None
    request_id: Optional[str] = None
    item: Optional[IntegrationEventItem] = None
    deleted_parts: list[IntegrationEventPart] = Field(default_factory=list)
    remaining_parts: list[IntegrationEventPart] = Field(default_factory=list)


class PlexLibraryInfo(BaseModel):
    id: str
    title: str
    type: str
    locations: list[str] = Field(default_factory=list)
    is_multi_root: bool = False


class PlexServerStatus(BaseModel):
    name: str
    host: str
    server_id: Optional[str] = None
    error: Optional[str] = None
    libraries: list[PlexLibraryInfo] = Field(default_factory=list)
    libraries_synced_at: Optional[float] = None
    libraries_error: Optional[str] = None


class DownloaderStatusItem(BaseModel):
    name: str
    type: str = ""
    online: bool = False


class CirvelConnectionStatus(BaseModel):
    connected: bool = False
    last_message_at: Optional[float] = None
    last_server_uuid: Optional[str] = None
    last_server_name: Optional[str] = None
    plugin_key: str = ""


class PendingCleanupStatus(BaseModel):
    mp_dir: str
    created_dirs: list[str] = Field(default_factory=list)
    recreated_at: float
    last_error: Optional[str] = None


class DeleteSyncStatus(BaseModel):
    active: bool = False
    pending_cleanups: list[PendingCleanupStatus] = Field(default_factory=list)


class PendingJob(BaseModel):
    """统一轻量幂等任务队列条目。"""

    model_config = ConfigDict(extra="ignore")
    job_id: str
    kind: PendingJobKind
    title: str = ""
    year: Optional[int] = None
    media_type: Optional[MediaTypeKind] = None
    created_at: float = 0.0
    retry_after: float = 0.0
    attempts: int = Field(default=0, ge=0)
    manual_retry_only: bool = False
    category: AttentionCategory = "manual_check"
    last_reason: Optional[str] = None
    location: Optional[str] = None
    size: Optional[int] = None
    group_key: Optional[str] = None
    payload: dict[str, Any] = Field(default_factory=dict)


class AttentionItem(BaseModel):
    item_id: str
    title: str
    year: Optional[int] = None
    category: AttentionCategory = "manual_check"
    reason: str
    location: Optional[str] = None
    size: Optional[int] = None
    retryable: bool = False
    created_at: float


class CleanupFileRecord(BaseModel):
    name: str
    path: str
    storage: str = "local"
    size: Optional[int] = Field(default=None, ge=0)
    freed_size: int = Field(default=0, ge=0)


class CleanupTorrentRecord(BaseModel):
    name: str
    downloader: str
    hash: str = ""
    reason: Optional[str] = None


class RecentCleanupActivity(BaseModel):
    activity_id: str
    kind: Literal[
        "plex_delete", "history_source_cleanup", "cloud_delete", "release_local", "library_new", "server_alert"
    ]
    title: str
    year: Optional[int] = None
    media_type: Optional[MediaTypeKind] = None
    poster: Optional[str] = None
    backdrop: Optional[str] = None
    posters: list[str] = Field(default_factory=list)
    item_count: int = Field(default=1, ge=1)
    counted_item_keys: list[str] = Field(default_factory=list)
    summary: str
    deleted_files: list[CleanupFileRecord] = Field(default_factory=list)
    removed_torrents: list[CleanupTorrentRecord] = Field(default_factory=list)
    kept_torrents: list[CleanupTorrentRecord] = Field(default_factory=list)
    kept_notes: list[str] = Field(default_factory=list)
    removed_dirs: list[str] = Field(default_factory=list)
    deleted_history_count: int = Field(default=0, ge=0)
    deleted_history_ids: list[int] = Field(default_factory=list)
    removed_plex_versions: int = Field(default=0, ge=0)
    freed_bytes: int = Field(default=0, ge=0)
    completed_at: float


class CleanupTaskActionRequest(BaseModel):
    task_id: str


class LinkedCleanupStatus(BaseModel):
    enabled: bool = False
    protected_tags: list[str] = Field(default_factory=list)
    tasks: list[PendingJob] = Field(default_factory=list)
    attention_items: list[AttentionItem] = Field(default_factory=list)
    recent_activities: list[RecentCleanupActivity] = Field(default_factory=list)


class CloudPathMapping(BaseModel):
    model_config = ConfigDict(extra="ignore")
    mapping_id: str = ""
    plex_prefix: str
    storage: str
    storage_name: str = ""
    cloud_prefix: str
    server_id: Optional[str] = None


class CloudMappingsData(BaseModel):
    enabled: bool = False
    strm_remove_enabled: bool = False
    mappings: list[CloudPathMapping] = Field(default_factory=list)


class PlexDirectoryCandidate(BaseModel):
    server_name: str
    server_id: Optional[str] = None
    library_id: str
    library_title: str
    library_type: str
    path: str


class CloudStorageInfo(BaseModel):
    id: str
    name: str
    type: str


class CloudDirectoryCandidate(BaseModel):
    name: str
    path: str


class CloudMappingCandidatesData(BaseModel):
    plex_roots: list[PlexDirectoryCandidate] = Field(default_factory=list)
    plex_subdirs: list[str] = Field(default_factory=list)
    plex_error: Optional[str] = None
    storages: list[CloudStorageInfo] = Field(default_factory=list)
    cloud_dirs: list[CloudDirectoryCandidate] = Field(default_factory=list)
    cloud_error: Optional[str] = None


class CloudMappingPreviewRequest(BaseModel):
    plex_prefix: str
    storage: str
    cloud_prefix: str
    server_id: Optional[str] = None
    sample_limit: int = Field(default=5, ge=1, le=20)


class CloudMappingPreviewItem(BaseModel):
    plex_path: str
    mapped_cloud_path: str
    status: Literal["matched", "missing", "ambiguous", "is_dir", "error"]
    matched_path: Optional[str] = None
    matched_size: Optional[int] = None
    message: str


class CloudMappingPreviewData(BaseModel):
    plex_prefix: str
    storage: str
    storage_name: str = ""
    cloud_prefix: str
    sample_count: int = Field(default=0, ge=0)
    matched_count: int = Field(default=0, ge=0)
    items: list[CloudMappingPreviewItem] = Field(default_factory=list)
    plex_error: Optional[str] = None


class ReleasePreviewGroup(BaseModel):
    group_id: str
    unit_keys: list[str] = Field(min_length=1)
    title: str
    year: Optional[int] = None
    media_type: Optional[MediaTypeKind] = None
    poster: Optional[str] = None
    item_count: int = Field(default=1, ge=1)
    estimated_freed_bytes: int = Field(default=0, ge=0)
    seeding_days: Optional[float] = None
    torrent_names: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)


class ReleasePreviewData(BaseModel):
    state: Literal["building", "ready"] = "ready"
    scanned: int = Field(default=0, ge=0)
    total: int = Field(default=0, ge=0)
    enabled: bool = False
    confirmed: bool = False
    min_seeding_days: int = Field(default=7, ge=0, le=365)
    include_unseeded: bool = False
    total_groups: int = Field(default=0, ge=0)
    total_estimated_freed_bytes: int = Field(default=0, ge=0)
    groups: list[ReleasePreviewGroup] = Field(default_factory=list)
    seeding_groups: list[ReleasePreviewGroup] = Field(default_factory=list)
    next_cursor: Optional[str] = None
    skipped_notes: list[str] = Field(default_factory=list)


class ReleaseKeptItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    title: str = ""
    year: Optional[int] = None
    media_type: Optional[MediaTypeKind] = None
    item_count: int = Field(default=1, ge=1)
    estimated_freed_bytes: int = Field(default=0, ge=0)
    unit_keys: list[str] = Field(min_length=1)


class ReleaseKeepLocalRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    items: list[ReleaseKeptItem] = Field(default_factory=list)
    unit_keys: list[str] = Field(default_factory=list)


class ReleaseConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    min_seeding_days: int = Field(ge=0, le=365)
    include_unseeded: bool
    skip_favorites: Optional[bool] = None
    skip_collections: Optional[list[str]] = None
    keep_local_unit_keys: list[str] = Field(default_factory=list)


class ReleaseRestoreKeptRequest(BaseModel):
    unit_keys: Optional[list[str]] = None


class ReleaseSearchItem(BaseModel):
    """释放本地搜索栏返回的作品级候选（电影或整部剧）。"""

    unit_key: str
    title: str
    year: Optional[int] = None
    media_type: MediaTypeKind
    server_name: str = ""
    library_title: str = ""
    already_kept: bool = False


class ReleaseLocalStatus(BaseModel):
    enabled: bool = False
    confirmed: bool = False
    confirmed_min_days: Optional[int] = None
    confirmed_skip_favorites: Optional[bool] = None
    confirmed_skip_collections: list[str] = Field(default_factory=list)
    min_seeding_days: int = Field(default=7, ge=0, le=365)
    include_unseeded: bool = False
    skip_favorites: bool = False
    skip_collections: list[str] = Field(default_factory=list)
    available_collections: list[str] = Field(default_factory=list)
    kept_local_count: int = Field(default=0, ge=0)
    kept_items: list[ReleaseKeptItem] = Field(default_factory=list)
    active_jobs: list[PendingJob] = Field(default_factory=list)


class HostCompatStatus(BaseModel):
    history_deleted_supported: bool
    message: Optional[str] = None


class TransferRefreshStatus(BaseModel):
    enabled: bool = True
    pending_count: int = Field(default=0, ge=0)
    attention_items: list[AttentionItem] = Field(default_factory=list)


class SubscribeBackfillActivity(BaseModel):
    activity_id: str
    kind: Literal["subscribe_backfill"] = "subscribe_backfill"
    subscribe_id: int
    title: str
    year: Optional[int] = None
    poster: Optional[str] = None
    season: Optional[int] = None
    episodes: list[int] = Field(default_factory=list)
    summary: str
    completed_at: float


class SubscribeBackfillStatus(BaseModel):
    enabled: bool = True
    delete_cancel_subscribe_enabled: bool = False
    recent_activities: list[SubscribeBackfillActivity] = Field(default_factory=list)


class PlexMatchBackfillSummary(BaseModel):
    scanned_records: int = Field(default=0, ge=0)
    checked_dirs: int = Field(default=0, ge=0)
    written: int = Field(default=0, ge=0)
    updated: int = Field(default=0, ge=0)
    unchanged: int = Field(default=0, ge=0)
    skipped_user_content: int = Field(default=0, ge=0)
    skipped_missing_dir: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)


class PlexMatchStatus(BaseModel):
    enabled: bool = False
    attention_items: list[AttentionItem] = Field(default_factory=list)


class IngestNotifyStatus(BaseModel):
    enabled: bool = False
    play_enabled: bool = False
    delete_enabled: bool = False
    alert_enabled: bool = False


class CirvelStatsStatus(BaseModel):
    week_added_titles: int = Field(default=0, ge=0)
    week_freed_bytes: int = Field(default=0, ge=0)
    week_cleaned_count: int = Field(default=0, ge=0)
    total_freed_bytes: int = Field(default=0, ge=0)
    total_cleaned_count: int = Field(default=0, ge=0)
    since: float = Field(default=0.0, ge=0.0)


class CirvelStatusData(BaseModel):
    plugin_version: str
    enabled: bool
    sidebar_nav_enabled: bool = True
    host_compat: HostCompatStatus
    connection: CirvelConnectionStatus = Field(default_factory=CirvelConnectionStatus)
    stats: CirvelStatsStatus = Field(default_factory=CirvelStatsStatus)
    servers: list[PlexServerStatus] = Field(default_factory=list)
    delete_sync: DeleteSyncStatus = Field(default_factory=DeleteSyncStatus)
    linked_cleanup: LinkedCleanupStatus = Field(default_factory=LinkedCleanupStatus)
    cloud_delete: CloudMappingsData = Field(default_factory=CloudMappingsData)
    release_local: ReleaseLocalStatus = Field(default_factory=ReleaseLocalStatus)
    transfer_refresh: TransferRefreshStatus = Field(default_factory=TransferRefreshStatus)
    subscribe_backfill: SubscribeBackfillStatus = Field(default_factory=SubscribeBackfillStatus)
    plexmatch: PlexMatchStatus = Field(default_factory=PlexMatchStatus)
    ingest_notify: IngestNotifyStatus = Field(default_factory=IngestNotifyStatus)
