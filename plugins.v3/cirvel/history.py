"""
整理历史与媒体服务器同步条目的窄列索引查询与内部删表封装。

经 run_sync_transaction 与 SQLAlchemy Core 窄列直查索引；
不调用 list_transfer_history，不导入 app.db.models.* 或 SessionFactory；
内部删表不触发 HistoryDeleted，默认仅清理本地记录，仅在显式允许时清理网盘整理记录。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import Boolean, Integer, JSON, String, column, func, or_, select, table

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.db.uow import run_sync_transaction
from app.schemas.file import FileURI
from app.schemas.types import MediaSource, MediaType

from .store import fold_name, is_local_storage, normalize_posix_path, parse_plex_guids

_TH = table(
    "transferhistory",
    column("id", Integer),
    column("src", String),
    column("src_storage", String),
    column("src_fileitem", JSON),
    column("dest", String),
    column("dest_storage", String),
    column("dest_fileitem", JSON),
    column("mode", String),
    column("type", String),
    column("category", String),
    column("title", String),
    column("year", String),
    column("media_source", String),
    column("media_id", String),
    column("seasons", String),
    column("episodes", String),
    column("image", String),
    column("downloader", String),
    column("download_hash", String),
    column("status", Boolean),
    column("date", String),
)
_COLS = tuple(_TH.c)
_MSI = table(
    "mediaserveritem",
    column("id", Integer),
    column("server", String),
    column("library", String),
    column("item_id", String),
    column("item_type", String),
    column("title", String),
    column("year", String),
    column("media_source", String),
    column("media_id", String),
    column("seasoninfo", JSON),
)
_MSI_COLS = (
    _MSI.c.server,
    _MSI.c.library,
    _MSI.c.item_id,
    _MSI.c.item_type,
    _MSI.c.title,
    _MSI.c.year,
    _MSI.c.media_source,
    _MSI.c.media_id,
    _MSI.c.seasoninfo,
)
_SPLIT_ITEM_TYPES = (MediaType.MOVIE.value, MediaType.TV.value, "movie", "show", "tv")


@dataclass(frozen=True, slots=True)
class MediaServerSyncRow:
    server: str
    library: str
    item_id: str
    item_type: str
    title: Optional[str] = None
    year: Optional[str] = None
    media_source: str = ""
    media_id: str = ""
    seasoninfo: Any = None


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


def dedup_latest_by_dest(rows: Sequence[TransferRow]) -> list[TransferRow]:
    """同一目标路径存在多次成功整理（洗版/重整）时，仅保留最新主键记录。"""
    latest: dict[tuple[str, str], TransferRow] = {}
    for r in rows:
        st_key = "local" if is_local_storage(r.dest_storage) else str(r.dest_storage or "").strip()
        key = (st_key, fold_name(normalize_posix_path(str(r.dest or ""))))
        if key not in latest or r.id > latest[key].id:
            latest[key] = r
    return list(latest.values())


def build_transfers_by_hash_stmt(download_hash: str) -> Any:
    """只按 download_hash 走 ix_transferhistory_download_hash，不在 SQL 叠加 status 条件。"""
    if not (h := (download_hash or "").strip()):
        raise ValueError("empty download_hash")
    variants = tuple(dict.fromkeys((h, h.lower(), h.upper())))
    return select(*_COLS).where(_TH.c.download_hash.in_(variants)).order_by(_TH.c.id.desc())


def fetch_transfers_by_hash(download_hash: str) -> list[TransferRow]:
    if not (download_hash or "").strip():
        return []
    stmt = build_transfers_by_hash_stmt(download_hash)
    rows = run_sync_transaction(lambda s: [_to_row(r) for r in s.execute(stmt).all()])
    return [r for r in rows if r.status is True]


def build_split_library_rows_stmt(server_name: str) -> Any:
    """单条 SQL 查出同一服务器内共享外部编号且至少存在两条不同已同步条目的 MediaServerItem 窄列。"""
    srv = (server_name or "").strip()
    if not srv:
        raise ValueError("empty server_name")
    dup = (
        select(_MSI.c.media_source, _MSI.c.media_id, _MSI.c.item_type)
        .where(
            _MSI.c.server == srv,
            _MSI.c.library.is_not(None),
            _MSI.c.library != "",
            _MSI.c.item_id.is_not(None),
            _MSI.c.item_id != "",
            _MSI.c.media_source.is_not(None),
            _MSI.c.media_source != "",
            _MSI.c.media_id.is_not(None),
            _MSI.c.media_id != "",
            _MSI.c.item_type.in_(_SPLIT_ITEM_TYPES),
        )
        .group_by(_MSI.c.media_source, _MSI.c.media_id, _MSI.c.item_type)
        .having(func.count(func.distinct(_MSI.c.item_id)) >= 2)
        .subquery("dup")
    )
    return (
        select(*_MSI_COLS)
        .select_from(
            dup.join(
                _MSI,
                (_MSI.c.media_source == dup.c.media_source)
                & (_MSI.c.media_id == dup.c.media_id)
                & (_MSI.c.item_type == dup.c.item_type),
            )
        )
        .where(
            _MSI.c.server == srv,
            _MSI.c.library.is_not(None),
            _MSI.c.library != "",
            _MSI.c.item_id.is_not(None),
            _MSI.c.item_id != "",
        )
        .order_by(_MSI.c.id.asc())
    )


def fetch_split_library_rows(server_name: str) -> list[MediaServerSyncRow]:
    """在单次事务单条 SQL 内返回同一服务器共享外部编号且至少存在两条不同已同步条目的 MediaServerItem 记录。"""
    srv = (server_name or "").strip()
    if not srv:
        return []
    stmt = build_split_library_rows_stmt(srv)
    rows = run_sync_transaction(lambda s: s.execute(stmt).all())
    out: list[MediaServerSyncRow] = []
    for r in rows:
        m = r._mapping
        if m["library"] and m["item_id"] and m["media_source"] and m["media_id"]:
            out.append(
                MediaServerSyncRow(
                    server=str(m["server"] or srv),
                    library=str(m["library"]).strip(),
                    item_id=str(m["item_id"]).strip(),
                    item_type=str(m["item_type"] or "").strip(),
                    title=str(m["title"]).strip() if m["title"] is not None else None,
                    year=str(m["year"]).strip() if m["year"] is not None else None,
                    media_source=str(m["media_source"]).strip(),
                    media_id=str(m["media_id"]).strip(),
                    seasoninfo=m["seasoninfo"],
                )
            )
    return out


def build_mediaserver_items_by_ids_stmt(server_name: str, item_ids: Sequence[str]) -> Any:
    """按 ux_mediaserveritem_server_item_id 唯一索引批量查询条目的外部编号。"""
    srv = (server_name or "").strip()
    unique = tuple(dict.fromkeys(x for raw in item_ids if (x := (raw or "").strip())))
    if not srv or not unique:
        raise ValueError("empty server_name or item_ids")
    return select(_MSI.c.item_id, _MSI.c.media_source, _MSI.c.media_id).where(
        _MSI.c.server == srv,
        _MSI.c.item_id.in_(unique),
    )


def fetch_mediaserver_identities_by_keys(
    server_name: str,
    rating_keys: Sequence[str],
    *,
    batch_size: int = 150,
) -> dict[str, tuple[str, str]]:
    """按 Plex 数字 ratingKey 查 MediaServerItem 同步表，兼容纯数字与 /library/metadata/<id>(/children)。"""
    srv = (server_name or "").strip()
    keys = list(dict.fromkeys(k for raw in rating_keys if (k := (raw or "").strip()) and k.isdigit()))
    if not srv or not keys:
        return {}
    variant_to_key: dict[str, str] = {}
    all_variants: list[str] = []
    for rk in keys:
        for v in (rk, f"/library/metadata/{rk}", f"/library/metadata/{rk}/children"):
            variant_to_key[v] = rk
            all_variants.append(v)
    step = max(3, int(batch_size))
    out: dict[str, tuple[str, str]] = {}
    for i in range(0, len(all_variants), step):
        stmt = build_mediaserver_items_by_ids_stmt(srv, all_variants[i : i + step])
        rows = run_sync_transaction(lambda s, q=stmt: s.execute(q).all())
        for raw_id, msrc, mid in rows:
            if not (msrc and mid):
                continue
            rk = variant_to_key.get(str(raw_id or "").strip())
            if rk and rk not in out:
                out[rk] = (str(msrc).strip(), str(mid).strip())
    return out


def fetch_transfer_by_id(history_id: int) -> Optional[TransferRow]:
    row = run_sync_transaction(lambda s: s.execute(select(*_COLS).where(_TH.c.id == int(history_id)).limit(1)).first())
    return _to_row(row) if row is not None else None


def fetch_transfers_by_src(src: str) -> list[TransferRow]:
    if not (norm := normalize_posix_path(src)):
        return []
    stmt = select(*_COLS).where(_TH.c.src == norm).order_by(_TH.c.id.desc())
    rows = run_sync_transaction(lambda s: [_to_row(r) for r in s.execute(stmt).all()])
    return [r for r in rows if r.status is True]


def fetch_transfers_by_dest(dest: str) -> list[TransferRow]:
    if not (norm := normalize_posix_path(dest)):
        return []
    stmt = select(*_COLS).where(_TH.c.status.is_(True), _TH.c.dest == norm).order_by(_TH.c.id.desc())
    return run_sync_transaction(lambda s: [_to_row(r) for r in s.execute(stmt).all()])


def build_newer_transfers_for_dest_stmt(cutoff_date: str, dest: str) -> Any:
    """按 date > cutoff_date 在 SQLite 内直接过滤 dest 与 status IS 1，仅取窄列判断重整理。"""
    norm = normalize_posix_path(dest)
    if not (cutoff_date or "").strip() or not norm:
        raise ValueError("invalid cutoff_date or dest")
    return select(_TH.c.id, _TH.c.dest_storage, _TH.c.date).where(
        _TH.c.date > cutoff_date,
        _TH.c.dest == norm,
        _TH.c.status.is_(True),
    )


def fetch_newer_transfers_for_dest(
    cutoff_date: str,
    dest: str,
) -> list[tuple[int, Optional[str], Optional[str]]]:
    """查询 cutoff_date 之后同目标路径的成功整理窄列记录 (id, dest_storage, date)。"""
    norm = normalize_posix_path(dest)
    if not (cutoff_date or "").strip() or not norm:
        return []
    stmt = build_newer_transfers_for_dest_stmt(cutoff_date, norm)
    return run_sync_transaction(lambda s: [(int(r[0]), r[1], r[2]) for r in s.execute(stmt).all()])


def build_transfers_by_identity_stmt(
    *,
    media_source: Optional[str] = None,
    media_id: Optional[str] = None,
    title: Optional[str] = None,
    year: Optional[str] = None,
    limit: Optional[int] = None,
) -> Any:
    """只按索引列 media_source+media_id 或 title 查询，避免 SQLite 误选 status_date 索引。"""
    if media_source and media_id:
        conds: list[Any] = [_TH.c.media_source == str(media_source), _TH.c.media_id == str(media_id)]
    elif title:
        conds = [_TH.c.title == str(title)]
        if year:
            conds.append(_TH.c.year == str(year))
    else:
        raise ValueError("missing identity")
    stmt = select(*_COLS).where(*conds).order_by(_TH.c.id.desc())
    if limit is not None and int(limit) > 0:
        stmt = stmt.limit(int(limit))
    return stmt


def fetch_transfers_by_identity(
    *,
    media_source: Optional[str] = None,
    media_id: Optional[str] = None,
    title: Optional[str] = None,
    year: Optional[str] = None,
    dest_local_only: bool = False,
    dest_cloud_only: bool = False,
    limit: Optional[int] = None,
) -> list[TransferRow]:
    """按作品身份或片名取全匹配成功记录，不因超过 200 集截断长剧旧集。"""
    if not ((media_source and media_id) or title):
        return []
    stmt = build_transfers_by_identity_stmt(
        media_source=media_source,
        media_id=media_id,
        title=title,
        year=year,
        limit=None,
    )
    rows = run_sync_transaction(lambda s: [_to_row(r) for r in s.execute(stmt).all()])
    out = [
        r
        for r in rows
        if r.status is True
        and (not dest_local_only or is_local_storage(r.dest_storage))
        and (not dest_cloud_only or not is_local_storage(r.dest_storage))
    ]
    return out[: int(limit)] if (limit is not None and int(limit) > 0) else out


def fetch_transfers_by_guids(
    guids: Any,
    *,
    title: Optional[str] = None,
    year: Optional[str] = None,
    dest_local_only: bool = False,
    dest_cloud_only: bool = False,
) -> list[TransferRow]:
    """按 Plex GUID 列表或标题索引查询成功整理记录并去重。"""
    rows, seen = [], set()
    tid, iid, tvdb = parse_plex_guids(guids)
    identities = (
        (MediaSource.TMDB.value, str(tid) if tid else None),
        (MediaSource.IMDb.value, iid),
        (MediaSource.TVDB.value, tvdb),
    )
    for src, mid in identities:
        if not mid:
            continue
        for r in fetch_transfers_by_identity(
            media_source=src,
            media_id=mid,
            dest_local_only=dest_local_only,
            dest_cloud_only=dest_cloud_only,
        ):
            if r.id not in seen:
                seen.add(r.id)
                rows.append(r)
    if not rows and title:
        rows = fetch_transfers_by_identity(
            title=title,
            year=year,
            dest_local_only=dest_local_only,
            dest_cloud_only=dest_cloud_only,
        )
        if not rows and year:
            rows = fetch_transfers_by_identity(
                title=title,
                dest_local_only=dest_local_only,
                dest_cloud_only=dest_cloud_only,
            )
    return rows


def fetch_local_tv_tmdb_page(*, after_id: int = 0, limit: int = 500) -> list[TransferRow]:
    stmt = (
        select(*_COLS)
        .where(
            _TH.c.status.is_(True),
            _TH.c.type == MediaType.TV.value,
            _TH.c.media_source == MediaSource.TMDB.value,
            _TH.c.media_id.is_not(None),
            _local_dest_cond(),
            _TH.c.id > int(after_id),
        )
        .order_by(_TH.c.id.asc())
        .limit(max(1, int(limit)))
    )
    return run_sync_transaction(lambda s: [_to_row(r) for r in s.execute(stmt).all()])


def delete_transfer_record(
    history_id: int,
    *,
    allow_cloud: bool = False,
    delete_download_files: bool = True,
    src_paths: Sequence[str] = (),
    transfer_oper_factory: Any = TransferHistoryOper,
    download_oper_factory: Any = DownloadHistoryOper,
) -> bool:
    """内部删表清理整理记录，不触发 HistoryDeleted；默认仅限本地记录，且可独立控制是否清理下载文件记录。"""
    current = fetch_transfer_by_id(history_id)
    if current is None or (not allow_cloud and not is_local_storage(current.dest_storage)):
        return False
    transfer_oper_factory().delete(int(history_id))
    if delete_download_files:
        raw_paths = [
            *((current.src,) if is_local_storage(current.src_storage) and current.src else ()),
            *src_paths,
        ]
        local_paths = list(dict.fromkeys(norm for raw in raw_paths if (norm := normalize_posix_path(raw))))
        if local_paths:
            d_oper = download_oper_factory()
            for fp in local_paths:
                d_oper.delete_file_by_fullpath(FileURI(storage="local", path=fp).uri)
    return True


def delete_local_transfer_record(
    history_id: int,
    *,
    src_paths: Sequence[str] = (),
    transfer_oper_factory: Any = TransferHistoryOper,
    download_oper_factory: Any = DownloadHistoryOper,
) -> bool:
    """内部删表清理本地整理记录，不触发 HistoryDeleted，不触碰网盘记录。"""
    return delete_transfer_record(
        history_id,
        allow_cloud=False,
        delete_download_files=True,
        src_paths=src_paths,
        transfer_oper_factory=transfer_oper_factory,
        download_oper_factory=download_oper_factory,
    )
