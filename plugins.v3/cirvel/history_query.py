"""
整理历史窄列索引查询与内部删表封装。

严禁调用 app.sdk.queries.list_transfer_history，严禁导入 app.db.models.* 或 SessionFactory；
经 run_sync_transaction 与 SQLAlchemy Core 窄列直查复合索引；内部删本地记录绝不触发 HistoryDeleted 且不碰网盘记录。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import Boolean, Integer, JSON, String, column, func, or_, select, table, tuple_

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.db.uow import run_sync_transaction
from app.schemas.file import FileURI
from app.schemas.types import MediaSource, MediaType

from .state_store import is_local_storage, normalize_posix_path

_TH = table(
    "transferhistory",
    column("id", Integer), column("src", String), column("src_storage", String), column("src_fileitem", JSON),
    column("dest", String), column("dest_storage", String), column("dest_fileitem", JSON),
    column("mode", String), column("type", String), column("category", String),
    column("title", String), column("year", String), column("media_source", String), column("media_id", String),
    column("seasons", String), column("episodes", String), column("image", String),
    column("downloader", String), column("download_hash", String), column("status", Boolean), column("date", String),
)
_COLS = tuple(_TH.c)

@dataclass(frozen=True, slots=True)
class TransferRow:
    id: int
    src: Optional[str] = None
    src_storage: Optional[str] = None
    src_fileitem: Any = None
    dest: Optional[str] = None
    dest_storage: Optional[str] = None
    dest_fileitem: Any = None
    mode: Optional[str] = None
    type: Optional[str] = None
    category: Optional[str] = None
    title: Optional[str] = None
    year: Optional[str] = None
    media_source: Optional[str] = None
    media_id: Optional[str] = None
    seasons: Optional[str] = None
    episodes: Optional[str] = None
    image: Optional[str] = None
    downloader: Optional[str] = None
    download_hash: Optional[str] = None
    status: Optional[bool] = None
    date: Optional[str] = None

def _to_row(r: Any) -> TransferRow:
    d = dict(r._mapping)
    d["id"] = int(d["id"])
    return TransferRow(**d)

def _local_dest_cond() -> Any:
    return or_(_TH.c.dest_storage == "local", _TH.c.dest_storage.is_(None))

def fetch_local_transfer_page(*, cursor: Optional[tuple[str, int]] = None, cutoff_date: Optional[str] = None, limit: int = 200) -> list[TransferRow]:
    """按 (date, id) 复合游标升序分页读取本地成功整理记录。"""
    conds: list[Any] = [_TH.c.status.is_(True), _local_dest_cond(), _TH.c.date.is_not(None)]
    if cutoff_date is not None:
        conds.append(_TH.c.date <= cutoff_date)
    if cursor is not None:
        conds.append(tuple_(_TH.c.date, _TH.c.id) > (cursor[0], int(cursor[1])))
    stmt = select(*_COLS).where(*conds).order_by(_TH.c.date.asc(), _TH.c.id.asc()).limit(max(1, int(limit)))
    return run_sync_transaction(lambda s: [_to_row(r) for r in s.execute(stmt).all()])

def count_local_transfers(*, cutoff_date: Optional[str] = None) -> int:
    conds: list[Any] = [_TH.c.status.is_(True), _local_dest_cond(), _TH.c.date.is_not(None)]
    if cutoff_date is not None:
        conds.append(_TH.c.date <= cutoff_date)
    return int(run_sync_transaction(lambda s: s.execute(select(func.count(_TH.c.id)).where(*conds)).scalar() or 0))

def fetch_transfer_by_id(history_id: int) -> Optional[TransferRow]:
    row = run_sync_transaction(lambda s: s.execute(select(*_COLS).where(_TH.c.id == int(history_id)).limit(1)).first())
    return _to_row(row) if row is not None else None

def fetch_transfers_by_hash(download_hash: str) -> list[TransferRow]:
    if not (h := (download_hash or "").strip()):
        return []
    cond = or_(_TH.c.download_hash == h, _TH.c.download_hash == h.lower(), _TH.c.download_hash == h.upper())
    stmt = select(*_COLS).where(_TH.c.status.is_(True), cond).order_by(_TH.c.id.desc())
    return run_sync_transaction(lambda s: [_to_row(r) for r in s.execute(stmt).all()])

def fetch_transfers_by_src(src: str) -> list[TransferRow]:
    if not (norm := normalize_posix_path(src)):
        return []
    stmt = select(*_COLS).where(_TH.c.status.is_(True), _TH.c.src == norm).order_by(_TH.c.id.desc())
    return run_sync_transaction(lambda s: [_to_row(r) for r in s.execute(stmt).all()])

def fetch_transfers_by_dest(dest: str) -> list[TransferRow]:
    if not (norm := normalize_posix_path(dest)):
        return []
    stmt = select(*_COLS).where(_TH.c.status.is_(True), _TH.c.dest == norm).order_by(_TH.c.id.desc())
    return run_sync_transaction(lambda s: [_to_row(r) for r in s.execute(stmt).all()])

def fetch_transfers_by_identity(
    *, media_source: Optional[str] = None, media_id: Optional[str] = None, title: Optional[str] = None,
    year: Optional[str] = None, dest_local_only: bool = False, dest_cloud_only: bool = False, limit: int = 200,
) -> list[TransferRow]:
    conds: list[Any] = [_TH.c.status.is_(True)]
    if dest_local_only:
        conds.append(_local_dest_cond())
    elif dest_cloud_only:
        conds.extend((_TH.c.dest_storage.is_not(None), _TH.c.dest_storage != "local"))
    if media_source and media_id:
        conds.extend((_TH.c.media_source == str(media_source), _TH.c.media_id == str(media_id)))
    elif title:
        conds.append(_TH.c.title == str(title))
        if year:
            conds.append(_TH.c.year == str(year))
    else:
        return []
    stmt = select(*_COLS).where(*conds).order_by(_TH.c.id.desc()).limit(max(1, int(limit)))
    return run_sync_transaction(lambda s: [_to_row(r) for r in s.execute(stmt).all()])

def fetch_transfers_by_guids(
    guids: Any, *, title: Optional[str] = None, year: Optional[str] = None,
    dest_local_only: bool = False, dest_cloud_only: bool = False,
) -> list[TransferRow]:
    """按 Plex GUID 列表或标题索引查询成功整理记录并去重。"""
    from .state_store import parse_plex_guids

    rows, seen = [], set()
    tid, iid, tvdb = parse_plex_guids(guids)
    for src, mid in ((MediaSource.TMDB.value, str(tid) if tid else None), (MediaSource.IMDb.value, iid), (MediaSource.TVDB.value, tvdb)):
        if mid:
            for r in fetch_transfers_by_identity(media_source=src, media_id=mid, dest_local_only=dest_local_only, dest_cloud_only=dest_cloud_only):
                if r.id not in seen:
                    seen.add(r.id)
                    rows.append(r)
    if not rows and title:
        rows = fetch_transfers_by_identity(title=title, year=year, dest_local_only=dest_local_only, dest_cloud_only=dest_cloud_only)
        if not rows and year:
            rows = fetch_transfers_by_identity(title=title, dest_local_only=dest_local_only, dest_cloud_only=dest_cloud_only)
    return rows

def fetch_local_tv_tmdb_page(*, after_id: int = 0, limit: int = 500) -> list[TransferRow]:
    stmt = select(*_COLS).where(
        _TH.c.status.is_(True), _TH.c.type == MediaType.TV.value, _TH.c.media_source == MediaSource.TMDB.value,
        _TH.c.media_id.is_not(None), _local_dest_cond(), _TH.c.id > int(after_id),
    ).order_by(_TH.c.id.asc()).limit(max(1, int(limit)))
    return run_sync_transaction(lambda s: [_to_row(r) for r in s.execute(stmt).all()])

def delete_local_transfer_record(
    history_id: int, *, src_paths: Sequence[str] = (),
    transfer_oper_factory: Any = TransferHistoryOper, download_oper_factory: Any = DownloadHistoryOper,
) -> bool:
    """内部删表清理本地整理记录，不触发 HistoryDeleted，绝不触碰网盘记录。"""
    current = fetch_transfer_by_id(history_id)
    if current is None or not is_local_storage(current.dest_storage):
        return False
    transfer_oper_factory().delete(int(history_id))
    d_oper = download_oper_factory()
    for fp in dict.fromkeys(norm for raw in (current.src or "", *src_paths) if (norm := normalize_posix_path(raw))):
        d_oper.delete_file_by_fullpath(FileURI(storage="local", path=fp).uri)
    return True
