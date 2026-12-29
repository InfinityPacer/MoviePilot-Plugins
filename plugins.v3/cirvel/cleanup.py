"""
联动清理、整理历史删源收尾与离线辅种补清。

清理顺序：允许删源时先持锁移除整包（ChainBase.remove_torrents）或单集取消勾选（downloader_task_locks.hold），
再 os.unlink 源文件与空目录，最后走内部删表路径删除对应整理记录（不触发 HistoryDeleted）；
Plex 删 STRM 时支持清理能明确对应的网盘整理记录，不要求开启删网盘或配置目录对应，
且将清理整理记录与删除下载源/种子权限分离（保留本地版本或源非本地时仅清记录不动源与种）；
rTorrent 整季包删单集在整包删完前保留源文件避免停种；
辅种下载器离线时，源路径不在离线下载器根目录内则先清在线项并登记 deferred_cross_seed，
落在离线下载器根目录内或该离线下载器从未记录根目录时暂缓删源以保护离线 H&R 辅种。
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Optional

from .delete_sync import DeleteSync, cleanup_media_library_folder
from .history import (
    TransferRow,
    dedup_latest_by_dest,
    delete_transfer_record,
    fetch_transfers_by_dest,
    fetch_transfers_by_guids,
    fetch_transfers_by_hash,
    fetch_transfers_by_src,
)
from .schemas import (
    AttentionCategory,
    AttentionItem,
    CleanupFileRecord,
    CleanupTorrentRecord,
    IntegrationEvent,
    IntegrationEventPart,
    LinkedCleanupStatus,
    MediaTypeKind,
    PendingJob,
    PlexServerStatus,
    RecentCleanupActivity,
)
from .store import (
    DEFAULT_PROTECTED_TAGS,
    StateStore,
    activity_summary,
    as_mapping,
    check_path_gone,
    extract_fileitem_meta,
    file_folder_tail,
    fold_name,
    format_season_label,
    has_valid_size,
    host_video_extensions,
    is_local_storage,
    is_record_newer_than,
    is_relative_to,
    is_video_path,
    media_stem,
    normalize_posix_path,
    parse_optional_int,
    parse_protected_tags,
    path_parts,
    record_media_type,
    rmdir_empty_dirs,
    sizes_match,
    split_title_year,
    strip_strm_suffix,
)
from .torrents import (
    DownloaderClient,
    DownloaderQueryError,
    TorrentFileEntry,
    TorrentIndex,
    TorrentSnapshot,
    supports_unwanted_files,
    torrent_elapsed_seconds,
    torrent_rmdir_stop_dir,
)

RETRY_INTERVAL_SECONDS = 600.0
_BACKOFF: tuple[float, ...] = (15.0, 30.0, 60.0, 120.0, 300.0, 600.0)
_EXTRA_DIRS = frozenset(
    {
        "sample",
        "samples",
        "extra",
        "extras",
        "bonus",
        "bonuses",
        "bonus features",
        "featurette",
        "featurettes",
        "trailer",
        "trailers",
        "behind the scenes",
        "deleted scenes",
        "interviews",
        "making of",
        "menu",
        "menus",
        "pv",
        "cm",
        "ncop",
        "nced",
        "sps",
        "花絮",
        "特典",
        "预告",
        "预告片",
        "样片",
    }
)
_EXTRA_RE = re.compile(
    r"(?:^|[\s._\-\[\(])(?:sample|trailer|ncop|nced|preview|promo|teaser|"
    r"making[\s._\-]?of|behind[\s._\-]?the[\s._\-]?scenes)(?:$|[\s._\-\]\)\d])",
    re.IGNORECASE,
)


class CleanupError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        category: AttentionCategory = "manual_check",
        retryable: bool = True,
        retry_delay: Optional[float] = None,
        location: Optional[str] = None,
        size: Optional[int] = None,
        code: str = "",
    ) -> None:
        super().__init__(message)
        self.category = category
        self.retryable = retryable
        self.retry_delay = retry_delay
        self.location = location
        self.size = size
        self.code = code


@dataclass(frozen=True, slots=True)
class _DownloadDeletedSnap:
    hash: str
    downloader: Optional[str]
    title: str
    total_size: int
    save_path: Optional[str]
    content_path: Optional[str]
    recorded_at: float


def _is_extra(entry: TorrentFileEntry, *, torrent_name: str, exclude_words: Sequence[str]) -> bool:
    for raw in exclude_words:
        if not (w := str(raw or "").strip()):
            continue
        for tgt in (entry.mapped_path, entry.raw_name, entry.canonical_rel_path):
            if not tgt:
                continue
            try:
                if re.search(w, tgt, re.IGNORECASE):
                    return True
            except re.error:
                if w.casefold() in tgt.casefold():
                    return True
    segs = tuple(
        s for s in PurePosixPath(entry.canonical_rel_path.replace("\\", "/").lstrip("/")).parts if s and s != "/"
    )
    if len(segs) >= 3:
        dirs = segs[1:-1]
    elif len(segs) == 2 and segs[0].casefold() != torrent_name.strip().casefold():
        dirs = segs[:1]
    else:
        dirs = ()
    stem = PurePosixPath(entry.raw_name).stem
    return any(s.strip().casefold() in _EXTRA_DIRS for s in dirs) or bool(stem and _EXTRA_RE.search(stem))


def is_non_main_feature(
    entry: TorrentFileEntry, *, torrent_name: str, ref_size: int, exclude_words: Sequence[str]
) -> bool:
    if not (
        _is_extra(entry, torrent_name=torrent_name, exclude_words=exclude_words)
        or (ref_size > 0 and entry.size * 10 < ref_size)
    ):
        return False
    return not (entry.mapped_path and fetch_transfers_by_src(entry.mapped_path))


def _ends_with_rel(full_path: str, rel_path: str) -> bool:
    fp = path_parts(full_path)
    rp = tuple(s for s in PurePosixPath(rel_path.replace("\\", "/").lstrip("/")).parts if s and s != "/")
    return bool(fp and rp and len(fp) >= len(rp) and fp[-len(rp) :] == rp)


def check_torrent_guard(
    t: TorrentSnapshot,
    *,
    protected_tags_folded: frozenset[str],
    retry_interval: float = RETRY_INTERVAL_SECONDS,
) -> None:
    loc = t.mapped_content_path or t.mapped_save_path
    for tag in t.tags:
        if (c := tag.strip()) and c.casefold() in protected_tags_folded:
            raise CleanupError(
                f"种子「{t.name}」带有保护标签「{c}」，暂时不删，稍后自动重查",
                category="protected_tag",
                retry_delay=retry_interval,
                location=loc,
                size=t.total_size,
            )
    if t.is_never_completed:
        raise CleanupError(
            f"种子「{t.name}」还没有下载完成，暂时不删，下完后自动继续",
            category="torrent_active",
            retry_delay=retry_interval,
            location=loc,
            size=t.total_size,
        )


def _event_title(ev: IntegrationEvent, part: IntegrationEventPart) -> str:
    if (it := ev.item) is not None:
        if it.type == "episode" and (show := split_title_year(it.show_title or it.title or "")[0]):
            if it.season is not None and it.episode is not None:
                return f"{show} S{it.season:02d}E{it.episode:02d}"
            if it.season is not None and (lbl := format_season_label(it.season)):
                return f"{show} · {lbl}"
            return show
        if it.title:
            return split_title_year(it.title)[0]
    return PurePosixPath(normalize_posix_path(part.path)).name or part.path or ev.event_id


def _is_local_part(part: IntegrationEventPart) -> bool:
    return (
        str(part.kind or "").strip().lower() == "local"
        and bool(part.path)
        and not part.path.lower().endswith(".strm")
    )


def _is_strm_part(part: IntegrationEventPart) -> bool:
    return bool(part.path) and (str(part.kind or "").strip().lower() == "strm" or part.path.lower().endswith(".strm"))


def _matches_plex_part(
    rec: TransferRow,
    *,
    part_path: str,
    part_size: Any,
    is_local: bool,
    video_exts: frozenset[str],
) -> bool:
    """按目录尾部、文件名/主名与字节大小判断整理记录是否对应指定 Plex 文件。"""
    segs = path_parts(part_path)
    rs = path_parts(normalize_posix_path(str(rec.dest or "")))
    if len(segs) < 2 or len(rs) < 2 or file_folder_tail(rs) != file_folder_tail(segs):
        return False
    leaf = segs[-1] if is_local else strip_strm_suffix(segs[-1])
    has_ext = (not is_local) and PurePosixPath(leaf).suffix.lower() in video_exts
    tgt = fold_name(segs[-1] if is_local else (leaf if has_ext else media_stem(segs[-1], video_exts)))
    rl = rs[-1] if is_local else (strip_strm_suffix(rs[-1]) if has_ext else media_stem(rs[-1], video_exts))
    if fold_name(rl) != tgt:
        return False
    dsz = extract_fileitem_meta(rec.dest_fileitem)[0]
    ssz = extract_fileitem_meta(rec.src_fileitem)[0]
    return sizes_match(dsz if has_valid_size(dsz) else ssz, part_size)


def _propagate_blocked_paths(
    eligible: dict[tuple[str, str], TorrentSnapshot],
    staying: list[TorrentSnapshot],
    blocked_paths: set[str],
    mpaths: Mapping[tuple[str, str], set[str]],
) -> None:
    """把与受保护/冲突路径共用磁盘文件的其余种子一并迁入 staying，避免误删共享源文件。"""
    changed = True
    while changed:
        changed = False
        for k in list(eligible):
            kpaths = mpaths.get(k, set())
            if kpaths & blocked_paths:
                staying.append(eligible.pop(k))
                blocked_paths.update(kpaths)
                changed = True


def _derive_rel(snap: _DownloadDeletedSnap, src_path: str) -> Optional[str]:
    ns, top = normalize_posix_path(src_path), snap.title.strip().strip("/")
    if snap.save_path and is_relative_to(ns, snap.save_path):
        rel = PurePosixPath(ns).relative_to(PurePosixPath(snap.save_path)).as_posix()
        if rel and rel != ".":
            same_sc = snap.content_path and snap.save_path == snap.content_path
            if same_sc and top and rel != top and not rel.startswith(f"{top}/"):
                return f"{top}/{rel}"
            return rel
    if snap.content_path:
        if ns == snap.content_path:
            return top
        if is_relative_to(ns, snap.content_path):
            sub = PurePosixPath(ns).relative_to(PurePosixPath(snap.content_path)).as_posix()
            return f"{top}/{sub}" if top else sub
    return None


class LocalCleanup:
    """统一本地联动清理、历史页删源收尾与离线辅种补清。"""

    def __init__(
        self,
        *,
        store: StateStore,
        downloaders: DownloaderClient,
        delete_sync: DeleteSync,
        servers_provider: Callable[[], Sequence[PlexServerStatus]],
        roots_provider: Callable[[], tuple[str, ...]],
        media_roots_provider: Callable[[], tuple[str, ...]],
        exclude_words_provider: Callable[[], Sequence[str]],
        schedule_once: Callable[[str, Callable[[], Any], str, float], bool],
        release_enabled_provider: Callable[[], bool] = lambda: False,
        clock: Callable[[], float] = time.time,
        delete_history_fn: Callable[..., bool] = delete_transfer_record,
    ) -> None:
        self._store = store
        self._downloaders = downloaders
        self._delete_sync = delete_sync
        self._servers_provider = servers_provider
        self._roots_provider = roots_provider
        self._media_roots_provider = media_roots_provider
        self._exclude_words_provider = exclude_words_provider
        self._schedule_once = schedule_once
        self._release_enabled_provider = release_enabled_provider
        self._clock = clock
        self._delete_history_fn = delete_history_fn
        self._lock = threading.RLock()
        self._exec_lock = threading.Lock()
        self.enabled = False
        self.protected_tags: list[str] = list(DEFAULT_PROTECTED_TAGS)
        self.protected_tags_folded: frozenset[str] = frozenset(t.casefold() for t in DEFAULT_PROTECTED_TAGS)
        self._dd_snaps: dict[str, _DownloadDeletedSnap] = {}

    def check_release_torrents_ready(
        self,
        torrents: Sequence[TorrentSnapshot],
        *,
        inventory: TorrentIndex,
        min_secs: float,
        now: float,
        fallback_transfer_ts: Optional[float],
        cov_fids: Optional[Mapping[tuple[str, str], set[int]]] = None,
        covered_paths: frozenset[str] = frozenset(),
        protected_tags_folded: Optional[frozenset[str]] = None,
        allow_unmatured: bool = False,
        retry_interval: float = RETRY_INTERVAL_SECONDS,
    ) -> str:
        """自动释放统一的种子资格核对：保护标签、非下载中、做种天数与整包正片全覆盖。"""
        prot = self.protected_tags_folded if protected_tags_folded is None else protected_tags_folded
        seeding_wait = False
        min_days = int(round(min_secs / 86400.0)) if min_secs > 0 else 0
        for t in torrents:
            loc = t.mapped_content_path or t.mapped_save_path
            check_torrent_guard(t, protected_tags_folded=prot, retry_interval=retry_interval)
            if t.is_downloading:
                raise CleanupError(
                    f"种子「{t.name}」正在下载中，暂时不删，下完后自动继续",
                    category="torrent_active",
                    retry_delay=retry_interval,
                    location=loc,
                    size=t.total_size,
                    code="downloading",
                )
            if min_secs > 0:
                el = torrent_elapsed_seconds(t, now=now, fallback_transfer_ts=fallback_transfer_ts or None)
                if el is None or el < min_secs:
                    if not allow_unmatured:
                        raise CleanupError(
                            f"种子「{t.name}」做种未满 {min_days} 天，满期后自动继续",
                            category="torrent_active",
                            retry_delay=retry_interval,
                            location=loc,
                            size=t.total_size,
                            code="unmatured",
                        )
                    seeding_wait = True

        all_vexts = host_video_extensions()
        exw = tuple(self._exclude_words_provider())
        fids_map = cov_fids or {}
        for t in torrents:
            loc = t.mapped_content_path or t.mapped_save_path
            tfs = inventory.get_files(t)
            rsz = max((f.size for f in tfs if f.wanted and is_video_path(f.raw_name, all_vexts)), default=0)
            mv = [
                f
                for f in tfs
                if f.wanted
                and is_video_path(f.raw_name, all_vexts)
                and not is_non_main_feature(f, torrent_name=t.name, ref_size=rsz, exclude_words=exw)
            ]
            cids = fids_map.get((t.downloader, t.hash), set())
            if not mv or not all(
                (
                    f.file_id in cids
                    if (f.file_id is not None and cids)
                    else normalize_posix_path(f.mapped_path) in covered_paths
                )
                for f in mv
            ):
                raise CleanupError(
                    f"种子「{t.name}」包含未覆盖的正片文件，整包保留不拆种",
                    category="manual_check",
                    retryable=False,
                    location=loc,
                    size=t.total_size,
                    code="incomplete_pack",
                )
        return "seeding" if seeding_wait else "ready"

    def configure(self, *, enabled: bool, protected_tags: Sequence[str]) -> None:
        cleaned = parse_protected_tags(list(protected_tags))
        with self._lock:
            self.enabled = bool(enabled)
            self.protected_tags = cleaned
            self.protected_tags_folded = frozenset(t.casefold() for t in cleaned)

    def record_download_deleted(self, event_data: Any) -> None:
        data = as_mapping(event_data)
        if not isinstance(torrents := data.get("torrents"), list):
            return
        raw_h, now = str(data.get("hash") or "").strip().lower(), float(self._clock())
        with self._lock:
            for e in torrents:
                if not isinstance(e, Mapping):
                    continue
                h = str(e.get("hash") or raw_h).strip().lower()
                t = str(e.get("title") or "").strip()
                sz = parse_optional_int(e.get("size")) or 0
                if h and t and sz > 0:
                    self._dd_snaps[h] = _DownloadDeletedSnap(
                        hash=h,
                        downloader=str(e.get("downloader") or "").strip() or None,
                        title=t,
                        total_size=sz,
                        save_path=normalize_posix_path(str(e.get("save_path") or "")) or None,
                        content_path=normalize_posix_path(str(e.get("content_path") or e.get("path") or "")) or None,
                        recorded_at=now,
                    )
            if len(self._dd_snaps) > 50:
                excess = len(self._dd_snaps) - 50
                for st in sorted(self._dd_snaps.values(), key=lambda x: x.recorded_at)[:excess]:
                    self._dd_snaps.pop(st.hash, None)

    def get_status(self) -> LinkedCleanupStatus:
        base_kinds = frozenset(
            {"plex_delete", "history_source_cleanup", "deferred_cross_seed", "cloud_delete", "cloud_strm_remove"}
        )
        jobs = self._store.list_jobs(kinds=base_kinds)
        stuck_rel = [j for j in self._store.list_jobs(kinds=frozenset({"release_cleanup"})) if j.last_reason]
        all_tasks = sorted([*jobs, *stuck_rel], key=lambda j: j.created_at)
        merged = {a.item_id: a for a in self._store.list_attention(exclude_prefixes=("refresh_", "plexmatch_"))}
        for j in all_tasks:
            if j.last_reason:
                merged[f"task:{j.job_id}"] = AttentionItem(
                    item_id=f"task:{j.job_id}",
                    title=j.title or j.job_id,
                    year=j.year,
                    category=j.category,
                    reason=j.last_reason,
                    location=j.location,
                    size=j.size,
                    retryable=True,
                    created_at=j.created_at,
                )
        return LinkedCleanupStatus(
            enabled=self.enabled,
            protected_tags=list(self.protected_tags),
            tasks=all_tasks,
            attention_items=sorted(merged.values(), key=lambda a: a.created_at, reverse=True),
            recent_activities=self._store.list_recent(),
        )

    def build_plex_delete_jobs(self, server_key: str, event: IntegrationEvent) -> list[PendingJob]:
        if not self.enabled or event.type != "media.deleted":
            return []
        video_exts, now = host_video_extensions(), float(self._clock())
        locals_ = [p for p in event.deleted_parts if _is_local_part(p)]
        strms = [p for p in event.deleted_parts if _is_strm_part(p)]
        has_remaining_local = any(_is_local_part(p) for p in event.remaining_parts)
        rem_strms = [{"path": p.path, "size": p.size} for p in event.remaining_parts if _is_strm_part(p)]
        lstems = {
            (file_folder_tail(s), fold_name(media_stem(s[-1], video_exts)))
            for lp in locals_
            if len(s := path_parts(lp.path)) >= 2
        }
        chosen: list[tuple[IntegrationEventPart, str]] = [(p, "local") for p in locals_] + [
            (p, "strm") for p in strms
        ]
        it = event.item
        mtype: Optional[MediaTypeKind] = (
            "tv" if (it and it.type == "episode") else ("movie" if (it and it.type == "movie") else None)
        )
        raw_t = ((it.show_title or it.title) if it and it.type == "episode" else (it.title if it else "")) or ""
        mtitle, myear = split_title_year(raw_t, it.year if it else None)
        ek = f"{server_key}:{event.event_id}"
        gkey = f"req:{server_key}:{event.request_id}" if event.request_id else f"ev:{ek}"
        ev_time = float(event.time) if (event.time and event.time > 0) else now
        out: list[PendingJob] = []
        for idx, (p, pk) in enumerate(chosen):
            paired_deleted_local = (
                pk == "strm"
                and len(s := path_parts(p.path)) >= 2
                and (file_folder_tail(s), fold_name(media_stem(s[-1], video_exts))) in lstems
            )
            out.append(
                PendingJob(
                    job_id=f"plex:{ek}:{idx}",
                    kind="plex_delete",
                    title=_event_title(event, p),
                    year=myear,
                    media_type=mtype,
                    created_at=now,
                    location=p.path,
                    size=p.size,
                    group_key=gkey,
                    payload={
                        "server_key": server_key,
                        "event_key": ek,
                        "request_id": event.request_id,
                        "part_path": p.path,
                        "part_kind": pk,
                        "part_size": p.size,
                        "event_time": ev_time,
                        "media_title": mtitle or None,
                        "item_type": it.type if it else None,
                        "guids": list(it.guids) if it else [],
                        "has_remaining_local": has_remaining_local if pk == "strm" else False,
                        "paired_deleted_local": paired_deleted_local,
                        "remaining_strms": rem_strms if pk == "strm" else [],
                    },
                )
            )
        return out

    def enqueue_history_source_deleted(self, event_data: Any) -> Optional[PendingJob]:
        if not self.enabled:
            return None
        data = as_mapping(event_data)
        if str(data.get("source_status") or "").strip().lower() not in {"deleted", "already_missing"}:
            return None
        src = normalize_posix_path(str(data.get("src") or ""))
        if not src or not is_local_storage(str(data.get("src_storage") or "").strip() or None):
            return None
        now = float(self._clock())
        hid = parse_optional_int(data.get("history_id"))
        src_sz, src_dev, src_ino = extract_fileitem_meta(data.get("src_fileitem"))
        raw_h = str(data.get("download_hash") or "").strip().lower() or None
        mtype = record_media_type(data.get("type"))
        mtitle, myear = split_title_year(str(data.get("title") or "").strip(), parse_optional_int(data.get("year")))
        if mtitle and mtype == "tv" and data.get("seasons") is not None:
            sec = parse_optional_int(str(data["seasons"]).strip().lstrip("Ss"))
            if sec is not None and (lbl := format_season_label(sec)):
                mtitle = f"{mtitle} · {lbl}"
        job = PendingJob(
            job_id=f"hist:{hid or 0}:{int(now * 1000)}:{hashlib.sha1(src.encode()).hexdigest()[:8]}",
            kind="history_source_cleanup",
            title=mtitle or PurePosixPath(src).name or src,
            year=myear,
            media_type=mtype,
            created_at=now,
            location=src,
            size=src_sz,
            group_key=f"hash:{raw_h}" if raw_h else None,
            payload={
                "history_id": hid,
                "history_src": src,
                "src_dev": src_dev,
                "src_ino": src_ino,
                "src_size": src_sz,
                "download_hash": raw_h,
                "downloader": str(data.get("downloader") or "").strip() or None,
                "poster": str(data.get("image") or "").strip() or None,
                "media_title": mtitle or None,
            },
        )
        self._store.put_job(job)
        return job

    def resolve_source_and_torrents(
        self,
        inventory: TorrentIndex,
        *,
        src_path: str,
        rec_dl: Optional[str],
        rec_hash: Optional[str],
        src_exp_sz: Optional[int],
        src_dev: Optional[int] = None,
        src_ino: Optional[int] = None,
        roots: Sequence[str] = (),
        downloaders_filter: Optional[frozenset[str]] = None,
        saved_anchor: Optional[tuple[str, int, str]] = None,
        dest_inode: Optional[tuple[int, int]] = None,
    ) -> tuple[
        dict[tuple[str, str], TorrentSnapshot],
        dict[tuple[str, str], set[int]],
        dict[tuple[str, str], int],
        dict[str, int],
        Optional[tuple[int, int, int]],
        Optional[tuple[str, int, str]],
        dict[tuple[str, str], set[str]],
    ]:
        rec_dl_on = bool(
            rec_dl
            and rec_dl in inventory.enabled_configs
            and (downloaders_filter is None or rec_dl in downloaders_filter)
        )
        p_path, p_stat, vfiles = None, None, {}
        matched: dict[tuple[str, str], TorrentSnapshot] = {}
        mfile: dict[tuple[str, str], TorrentFileEntry] = {}
        fids: dict[tuple[str, str], set[int]] = {}
        dsizes: dict[tuple[str, str], int] = {}
        mpaths: dict[tuple[str, str], set[str]] = {}

        def hit(t: TorrentSnapshot, f: TorrentFileEntry) -> None:
            k = (t.downloader, t.hash)
            matched[k] = t
            mfile.setdefault(k, f)
            dsizes[k] = max(dsizes.get(k, 0), f.size or (src_exp_sz or 0))
            if f.file_id is not None:
                fids.setdefault(k, set()).add(f.file_id)
            if f.mapped_path:
                mpaths.setdefault(k, set()).add(f.mapped_path)

        if src_path:
            try:
                st: Optional[os.stat_result] = os.lstat(src_path)
            except (FileNotFoundError, NotADirectoryError):
                st = None
            except OSError as exc:
                raise CleanupError(
                    "暂时读不到源文件，恢复后自动继续", category="disk_offline", location=src_path
                ) from exc
            if st is not None:
                if not stat.S_ISREG(st.st_mode) or (has_valid_size(src_exp_sz) and st.st_size != src_exp_sz):
                    raise CleanupError(
                        "源文件类型或大小与整理记录不一致，未自动清理",
                        retryable=False,
                        location=src_path,
                        size=st.st_size,
                    )
                p_path, p_stat, vfiles[src_path] = src_path, st, st.st_size
            elif downloaders_filter is None:
                if rec_dl_on and rec_hash and (cand := inventory.find_torrent(rec_dl, rec_hash)) is not None:
                    r3 = [
                        f
                        for f in inventory.get_files(cand)
                        if sizes_match(f.size, src_exp_sz) and _ends_with_rel(src_path, f.canonical_rel_path)
                    ]
                    if len(r3) == 1:
                        hit(cand, r3[0])
                        if cand.mapped_save_path and r3[0].mapped_path:
                            try:
                                hst = os.lstat(r3[0].mapped_path)
                                if stat.S_ISREG(hst.st_mode) and sizes_match(hst.st_size, src_exp_sz):
                                    p_path, p_stat, vfiles[r3[0].mapped_path] = r3[0].mapped_path, hst, hst.st_size
                            except OSError:
                                pass
                if (
                    p_path is None
                    and check_path_gone(src_path, roots=roots, allow_empty_root=False, expected_dev=src_dev)
                    == "unreadable"
                ):
                    raise CleanupError("下载目录暂时读不到，可能磁盘掉线", category="disk_offline", location=src_path)

        base_paths = [p for p in dict.fromkeys((src_path, p_path)) if p]
        for t in inventory.candidates_for_paths(base_paths, downloaders=downloaders_filter):
            for f in inventory.get_files(t):
                if f.mapped_path in base_paths and (f.wanted or t.hash == rec_hash):
                    hit(t, f)

        h_dev = p_stat.st_dev if p_stat is not None else src_dev
        h_ino = p_stat.st_ino if p_stat is not None else src_ino
        h_sz = p_stat.st_size if p_stat is not None else src_exp_sz
        # 普通本地硬链接（src 与仍在盘的 dest 共享 inode）st_nlink 恒为 2，扣除 dest 本身避免误触发全下载器 get_files
        dest_same_inode = p_stat is not None and dest_inode is not None and (p_stat.st_dev, p_stat.st_ino) == dest_inode
        need_hardlink_scan = p_stat is None or p_stat.st_nlink > 1 + int(dest_same_inode)
        if h_dev is not None and h_ino is not None and has_valid_size(h_sz) and need_hardlink_scan:
            for t, f in inventory.find_hardlink_matches(
                file_size=int(h_sz),
                file_dev=int(h_dev),
                file_ino=int(h_ino),
                downloaders=downloaders_filter,
            ):
                if (t.downloader, t.hash) not in matched:
                    hit(t, f)
                elif f.mapped_path:
                    mpaths.setdefault((t.downloader, t.hash), set()).add(f.mapped_path)
                if f.mapped_path:
                    vfiles[f.mapped_path] = int(h_sz)

        anchor = saved_anchor
        if anchor is None and rec_hash:
            anchor = next(
                ((t.name, t.total_size, mfile[k].canonical_rel_path) for k, t in matched.items() if t.hash == rec_hash),
                None,
            )
            if anchor is None:
                with self._lock:
                    snap = self._dd_snaps.get(rec_hash)
                if snap is not None and (rel := _derive_rel(snap, src_path)):
                    anchor = (snap.title, snap.total_size, rel)
        if anchor is None and matched:
            fk = next(iter(matched))
            anchor = (matched[fk].name, matched[fk].total_size, mfile[fk].canonical_rel_path)

        if anchor and anchor[0] and anchor[1] > 0:
            an, atot, arel = anchor
            r4_discovered: list[tuple[str, os.stat_result]] = []
            known_paths = set(base_paths)
            for t in inventory.by_total_size(atot, downloaders=downloaders_filter):
                if (t.downloader, t.hash) in matched or t.name != an:
                    continue
                tfs = inventory.get_files(t)
                r4 = [f for f in tfs if f.canonical_rel_path == arel and sizes_match(f.size, h_sz)]
                if not r4 and has_valid_size(h_sz):
                    r4 = [f for f in tfs if f.size == h_sz]
                if len(r4) == 1:
                    hit(t, r4[0])
                    if t.mapped_save_path and (rp := r4[0].mapped_path):
                        try:
                            cst = os.lstat(rp)
                            if stat.S_ISREG(cst.st_mode) and sizes_match(cst.st_size, h_sz):
                                vfiles[rp] = cst.st_size
                                if rp not in known_paths:
                                    known_paths.add(rp)
                                    r4_discovered.append((rp, cst))
                        except OSError:
                            pass
            if r4_discovered:
                new_paths = [rp for rp, _ in r4_discovered]
                new_path_set = set(new_paths)
                for t in inventory.candidates_for_paths(new_paths, downloaders=downloaders_filter):
                    for f in inventory.get_files(t):
                        if f.mapped_path in new_path_set and (f.wanted or t.hash == rec_hash):
                            hit(t, f)
                for _rp, nst in r4_discovered:
                    r4_same_dest = dest_inode is not None and (nst.st_dev, nst.st_ino) == dest_inode
                    if nst.st_nlink > 1 + int(r4_same_dest):
                        for t, f in inventory.find_hardlink_matches(
                            file_size=nst.st_size,
                            file_dev=nst.st_dev,
                            file_ino=nst.st_ino,
                            downloaders=downloaders_filter,
                        ):
                            hit(t, f)
                            if f.mapped_path:
                                vfiles[f.mapped_path] = nst.st_size

        stat_info = (
            (int(h_dev), int(h_ino), int(h_sz))
            if (h_dev is not None and h_ino is not None and has_valid_size(h_sz))
            else None
        )
        return matched, fids, dsizes, vfiles, stat_info, anchor, mpaths

    def _has_peer_in_folder(
        self,
        t: TorrentSnapshot,
        all_files: Sequence[TorrentFileEntry],
        *,
        inventory: TorrentIndex,
        removing_keys: set[tuple[str, str]],
        staying: Sequence[TorrentSnapshot],
    ) -> bool:
        if not (dirs := {PurePosixPath(f.mapped_path).parent.as_posix() for f in all_files if f.mapped_path}):
            return False
        scope = set(dirs)
        stop_dir = torrent_rmdir_stop_dir(t)
        if (
            t.mapped_content_path
            and t.mapped_content_path != stop_dir
            and any(is_relative_to(d, t.mapped_content_path) for d in dirs)
        ):
            scope.add(t.mapped_content_path)
        seen: set[tuple[str, str]] = set()
        for ot in [*staying, *inventory.candidates_for_paths(list(scope))]:
            ok = (ot.downloader, ot.hash)
            if ok in removing_keys or ok in seen:
                continue
            seen.add(ok)
            for of in inventory.get_files(ot):
                if of.wanted and of.mapped_path:
                    op = PurePosixPath(of.mapped_path).parent.as_posix()
                    if any(is_relative_to(op, d) for d in scope):
                        return True
        return False

    def execute_local_cleanup_step(
        self,
        *,
        inventory: TorrentIndex,
        matched: dict[tuple[str, str], TorrentSnapshot],
        file_ids: dict[tuple[str, str], set[int]],
        del_sizes: dict[tuple[str, str], int],
        video_files: Mapping[str, int],
        histories_to_delete: Sequence[int],
        staying: Sequence[TorrentSnapshot] = (),
        blocked_paths: frozenset[str] = frozenset(),
        src_stop_dir: Optional[str] = None,
        allow_cloud_history: bool = False,
    ) -> tuple[list[CleanupFileRecord], list[CleanupTorrentRecord], list[CleanupTorrentRecord], list[str], list[int]]:
        """先持锁删/改种，再 os.unlink 源文件与附属文件，再 rmdir，最后内部删表清对应整理记录。"""
        vexts, ex_words = host_video_extensions(), tuple(self._exclude_words_provider())
        removing: dict[tuple[str, str], tuple[TorrentSnapshot, list[TorrentFileEntry]]] = {}
        rem_rec: list[CleanupTorrentRecord] = []
        kept_rec: list[CleanupTorrentRecord] = []
        retained_paths: set[str] = set(blocked_paths)

        for key in sorted(matched):
            t = matched[key]
            dids = file_ids.get(key, set())
            rsz = del_sizes.get(key, 0)
            all_files = inventory.get_files(t)
            has_vid = any(is_video_path(f.raw_name, vexts) for f in all_files)
            ref_h = t.raw_hash or t.hash
            rem = [
                f
                for f in all_files
                if f.wanted
                and is_video_path(f.raw_name, vexts)
                and f.file_id not in dids
                and not is_non_main_feature(f, torrent_name=t.name, ref_size=rsz, exclude_words=ex_words)
            ]
            if has_vid and not rem:
                removing[key] = (t, all_files)
                if (
                    not self._downloaders.remove_torrent_keep_data(t.downloader, ref_h)
                    and self._downloaders.torrent_exists(t.downloader, ref_h) is not False
                ):
                    raise CleanupError(f"从下载器「{t.downloader}」移除种子失败", category="downloader_offline")
                inventory.mark_removed(t.downloader, t.hash)
                rem_rec.append(CleanupTorrentRecord(name=t.name or t.hash, downloader=t.downloader, hash=t.hash))
            elif not supports_unwanted_files(t.downloader_type):
                retained_paths.update(f.mapped_path for f in all_files if f.file_id in dids and f.mapped_path)
                kept_rec.append(
                    CleanupTorrentRecord(
                        name=t.name or t.hash,
                        downloader=t.downloader,
                        hash=t.hash,
                        reason="rTorrent 整包仍有其他集，保留源文件维持做种",
                    )
                )
            else:
                if dids:
                    if (
                        not self._downloaders.set_files_unwanted(t.downloader, ref_h, sorted(dids))
                        and self._downloaders.torrent_exists(t.downloader, ref_h) is not False
                    ):
                        raise CleanupError(f"在下载器「{t.downloader}」取消文件勾选失败", category="downloader_offline")
                    inventory.mark_files_unwanted(t.downloader, t.hash, sorted(dids))
                names = [PurePosixPath(f.raw_name).name for f in rem]
                if len(names) > 3:
                    reason = f"还剩 {'、'.join(names[:3])} 等 {len(names)} 个视频"
                elif names:
                    reason = f"还剩 {'、'.join(names)}"
                else:
                    reason = "仍有未删内容"
                kept_rec.append(
                    CleanupTorrentRecord(name=t.name or t.hash, downloader=t.downloader, hash=t.hash, reason=reason)
                )

        all_vid_paths = set(video_files) - retained_paths
        comp_paths: set[str] = set()
        for key, (t, all_files) in removing.items():
            if any(f.mapped_path in retained_paths for f in all_files if f.mapped_path):
                continue
            if not self._has_peer_in_folder(
                t, all_files, inventory=inventory, removing_keys=set(removing), staying=staying
            ):
                rsz = del_sizes.get(key, 0)
                for f in all_files:
                    if not f.mapped_path or f.mapped_path in all_vid_paths or f.mapped_path in retained_paths:
                        continue
                    if not os.path.exists(f.mapped_path):
                        continue
                    if is_video_path(f.raw_name, vexts) and not is_non_main_feature(
                        f, torrent_name=t.name, ref_size=rsz, exclude_words=ex_words
                    ):
                        continue
                    comp_paths.add(f.mapped_path)

        del_files: list[CleanupFileRecord] = []
        for path in sorted(all_vid_paths) + sorted(comp_paths):
            try:
                st = os.lstat(path)
                if not stat.S_ISREG(st.st_mode):
                    continue
                freed = st.st_size if st.st_nlink <= 1 else 0
                os.unlink(path)
                del_files.append(
                    CleanupFileRecord(
                        name=PurePosixPath(path).name or path,
                        path=path,
                        storage="local",
                        size=st.st_size,
                        freed_size=freed,
                    )
                )
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError as exc:
                raise CleanupError(f"删除本地文件失败：{exc}", category="disk_offline", location=path) from exc

        removed_dirs: list[str] = []
        for _key, (t, all_files) in removing.items():
            if any(f.mapped_path in retained_paths for f in all_files if f.mapped_path):
                continue
            if not self._has_peer_in_folder(
                t, all_files, inventory=inventory, removing_keys=set(removing), staying=staying
            ):
                removed_dirs.extend(
                    rmdir_empty_dirs([f.mapped_path for f in all_files if f.mapped_path], torrent_rmdir_stop_dir(t))
                )
        if not removing and not kept_rec and not staying and src_stop_dir:
            removed_dirs.extend(rmdir_empty_dirs(sorted(all_vid_paths), src_stop_dir))

        # 附属字幕等源文件删除后，连带清理对应本地字幕整理记录（目标文件已不在磁盘时）
        comp_hids: list[int] = []
        for cp in sorted(comp_paths):
            for rec in fetch_transfers_by_src(cp):
                if is_local_storage(rec.dest_storage) and (not rec.dest or not os.path.lexists(str(rec.dest))):
                    comp_hids.append(rec.id)

        unlinked = [f.path for f in del_files]
        primary_hids = list(dict.fromkeys(histories_to_delete))
        primary_set = set(primary_hids)
        del_hids = [
            hid
            for hid in primary_hids
            if self._delete_history_fn(hid, allow_cloud=allow_cloud_history, src_paths=unlinked)
        ]
        for hid in dict.fromkeys(comp_hids):
            if hid not in primary_set and self._delete_history_fn(hid, allow_cloud=False, src_paths=unlinked):
                del_hids.append(hid)
        return del_files, rem_rec, kept_rec, list(dict.fromkeys(removed_dirs)), del_hids

    def _find_history_for_plex_delete(self, job: PendingJob) -> tuple[Optional[TransferRow], bool]:
        """定位 Plex 删除条目唯一对应的整理记录，并返回是否仍检测到同片本地目标在盘。"""
        p = job.payload
        part_path = normalize_posix_path(str(p.get("part_path") or ""))
        is_local = str(p.get("part_kind") or "local") == "local"
        cloud_only = (not is_local) and (
            bool(p.get("has_remaining_local", False)) or bool(p.get("paired_deleted_local", False))
        )
        if len(path_parts(part_path)) < 2:
            return None, False

        vexts = host_video_extensions() - {".strm"}
        rem_strms = [
            (normalize_posix_path(str(r.get("path") or "")), r.get("size"))
            for r in (p.get("remaining_strms") or ())
            if isinstance(r, Mapping) and r.get("path")
        ]

        def _filter_rows(rows: Sequence[TransferRow]) -> list[TransferRow]:
            out = []
            for rec in rows:
                if rec.status is not True:
                    continue
                if is_local and not is_local_storage(rec.dest_storage):
                    continue
                if cloud_only and is_local_storage(rec.dest_storage):
                    continue
                if _matches_plex_part(
                    rec,
                    part_path=part_path,
                    part_size=p.get("part_size"),
                    is_local=is_local,
                    video_exts=vexts,
                ):
                    out.append(rec)
            return dedup_latest_by_dest(out)

        rows = fetch_transfers_by_guids(
            p.get("guids"),
            title=str(p.get("media_title") or "").strip() or None,
            year=str(job.year) if job.year else None,
            dest_local_only=is_local,
            dest_cloud_only=cloud_only,
        )
        cands = _filter_rows(rows)
        if not cands and is_local:
            cands = _filter_rows(fetch_transfers_by_dest(part_path))

        cloud_cands = [rec for rec in cands if not is_local_storage(rec.dest_storage)] if not is_local else []
        local_cands = [rec for rec in cands if is_local_storage(rec.dest_storage)]

        roots, local_gone, local_present = self._roots_provider(), [], False
        for rec in local_cands:
            st = check_path_gone(
                str(rec.dest or ""),
                roots=roots,
                allow_empty_root=is_local,
                expected_dev=extract_fileitem_meta(rec.dest_fileitem)[1],
            )
            if st == "unreadable":
                raise CleanupError("媒体库目录暂时读不到，可能磁盘掉线", category="disk_offline", location=rec.dest)
            if st == "present":
                if not is_local:
                    local_present = True
                    continue
                raise CleanupError(
                    "媒体库里的这个文件还在磁盘上，暂时不删", retry_delay=RETRY_INTERVAL_SECONDS, location=rec.dest
                )
            local_gone.append(rec)

        # 网盘记录即使全部被剩余 STRM 占用，也不能改删旧本地记录。
        selected = [
            rec
            for rec in (cloud_cands or local_gone)
            if not any(
                _matches_plex_part(rec, part_path=rp, part_size=rsz, is_local=False, video_exts=vexts)
                for rp, rsz in rem_strms
            )
        ]
        if not selected:
            return None, local_present
        if len(selected) > 1:
            raise CleanupError(
                f"找到 {len(selected)} 条匹配的整理记录，无法确定删哪一条", retryable=False, location=part_path
            )
        target = selected[0]
        if is_record_newer_than(target.date, p.get("event_time")):
            return None, local_present
        return target, local_present

    def enqueue_deferred_cross_seed(
        self,
        *,
        parent: PendingJob,
        offline_dls: Sequence[str],
        src_path: str = "",
        stat_info: Optional[tuple[int, int, int]] = None,
        anchor: Optional[tuple[str, int, str]] = None,
        h_hash: Optional[str] = None,
        source: Optional[str] = None,
        items: Optional[Sequence[dict[str, Any]]] = None,
        min_seeding_days: Optional[int] = None,
        fallback_transfer_ts: Optional[float] = None,
    ) -> None:
        if not offline_dls:
            return
        normalized_items = (
            list(items)
            if items is not None
            else [
                {
                    "src_path": src_path,
                    "src_dev": stat_info[0] if stat_info else None,
                    "src_ino": stat_info[1] if stat_info else None,
                    "src_size": stat_info[2] if stat_info else None,
                    "anchor": list(anchor) if anchor else None,
                    "history_hash": h_hash,
                }
            ]
        )
        if not normalized_items:
            return
        first = normalized_items[0]
        now = float(self._clock())
        never = [d for d in offline_dls if not self._store.has_seen_downloader(d)]
        reason = (
            f"下载器（{'、'.join(never)}）从未连接成功，请检查配置后再补清辅种"
            if never
            else f"下载器（{'、'.join(offline_dls)}）当前离线，上线后自动补清辅种"
        )
        payload: dict[str, Any] = {
            "offline_downloaders": list(offline_dls),
            "items": normalized_items,
            "never_seen": never,
        }
        if source:
            payload["source"] = source
        if min_seeding_days is not None:
            payload["min_seeding_days"] = int(min_seeding_days)
        if fallback_transfer_ts is not None:
            payload["fallback_transfer_ts"] = float(fallback_transfer_ts)
        self._store.put_job(
            PendingJob(
                job_id=f"xseed:{parent.job_id}",
                kind="deferred_cross_seed",
                title=parent.title,
                year=parent.year,
                media_type=parent.media_type,
                created_at=now,
                retry_after=now + RETRY_INTERVAL_SECONDS,
                category="downloader_offline",
                last_reason=reason,
                location=str(first["src_path"]),
                size=first["src_size"] if first.get("src_size") is not None else parent.size,
                group_key=parent.group_key,
                payload=payload,
            )
        )

    def _can_process_job(self, job: PendingJob) -> bool:
        if job.kind == "deferred_cross_seed" and job.payload.get("source") == "release_local":
            return bool(self._release_enabled_provider()) and bool(self._store.get_release_state().get("confirmed"))
        return self.enabled

    def process_job(self, job: PendingJob, *, inventory_box: Optional[list[Optional[TorrentIndex]]] = None) -> bool:
        if not self._can_process_job(job):
            return False

        def _inv() -> TorrentIndex:
            if inventory_box is not None:
                if inventory_box[0] is None:
                    inventory_box[0] = self._downloaders.inspect_all()
                return inventory_box[0]
            return self._downloaders.inspect_all()

        try:
            if job.kind == "plex_delete":
                return self._run_plex_delete(job, _inv)
            if job.kind == "history_source_cleanup":
                return self._run_history_source(job, _inv)
            if job.kind == "deferred_cross_seed":
                return self._run_deferred_xseed(job, _inv)
            return False
        except (CleanupError, DownloaderQueryError) as exc:
            retryable = True if isinstance(exc, DownloaderQueryError) else exc.retryable
            cat: AttentionCategory = "downloader_offline" if isinstance(exc, DownloaderQueryError) else exc.category
            if not retryable:
                self._store.remove_job(job.job_id)
                self._store.add_attention(
                    AttentionItem(
                        item_id=f"block:{job.job_id}",
                        title=job.title or job.job_id,
                        year=job.year,
                        category=cat,
                        reason=str(exc),
                        location=getattr(exc, "location", None) or job.location,
                        size=getattr(exc, "size", None) or job.size,
                        retryable=False,
                        created_at=float(self._clock()),
                    )
                )
                return True
            att = job.attempts + 1
            delay = getattr(exc, "retry_delay", None) or _BACKOFF[min(att - 1, len(_BACKOFF) - 1)]
            self._store.put_job(
                job.model_copy(
                    update={
                        "attempts": att,
                        "category": cat,
                        "last_reason": str(exc),
                        "location": getattr(exc, "location", None) or job.location,
                        "size": getattr(exc, "size", None) or job.size,
                        "retry_after": float(self._clock()) + float(delay),
                    }
                )
            )
            return False

    def offline_root_conflicts(self, paths: Sequence[str], offline_dls: Sequence[str]) -> tuple[list[str], list[str]]:
        """判断待删源文件是否落在离线下载器已知根目录内，或存在从未记录过目录根的离线下载器。"""
        overlap: list[str] = []
        never_seen: list[str] = []
        norm_paths = [n for p in paths if (n := normalize_posix_path(p))]
        if not norm_paths or not offline_dls:
            return overlap, never_seen
        for dl in offline_dls:
            if not self._store.has_seen_downloader(dl):
                never_seen.append(dl)
            elif any(is_relative_to(p, r) for p in norm_paths for r in self._store.downloader_roots_for(dl)):
                overlap.append(dl)
        return overlap, never_seen

    def _offline_blocked_paths(self, paths: Sequence[str], offline_dls: Sequence[str]) -> set[str]:
        """筛选落在离线下载器已知根目录内（或离线下载器从未记录根目录时全部）的受保护路径。"""
        if not paths or not offline_dls:
            return set()
        overlap, never_seen = self.offline_root_conflicts(paths, offline_dls)
        if never_seen:
            return set(paths)
        if not overlap:
            return set()
        off_roots = [r for dl in overlap for r in self._store.downloader_roots_for(dl)]
        return {fp for fp in paths if any(is_relative_to(fp, r) for r in off_roots)}

    def offline_root_conflict_message(self, paths: Sequence[str], offline_dls: Sequence[str]) -> Optional[str]:
        overlap, never_seen = self.offline_root_conflicts(paths, offline_dls)
        if never_seen:
            return f"下载器（{'、'.join(never_seen)}）从未连接成功，无法确认目录归属，请检查配置后再清理"
        if overlap:
            return f"源文件位于离线下载器（{'、'.join(overlap)}）目录内，恢复上线后再清理"
        return None

    def cleanup_release_sources(
        self,
        *,
        job: PendingJob,
        specs: Sequence[Mapping[str, Any]],
        histories_to_delete: Sequence[int],
        roots: Sequence[str],
        min_seeding_days: int = 0,
        fallback_transfer_ts: Optional[float] = None,
        authorized_torrents: Optional[frozenset[tuple[str, str]]] = None,
    ) -> tuple[list[CleanupFileRecord], list[CleanupTorrentRecord], list[str], list[int], list[str]]:
        """释放本地成功移除本地版并保留 STRM 后复用清理：统一复核做种、整包与离线目录，只清确认范围。"""
        inv = self._downloaders.inspect_all()
        off_dls: set[str] = set()
        for s in specs:
            if s.get("src_path"):
                blk, offs = inv.check_record_downloader(
                    str(s.get("downloader") or "").strip() or None, block_disabled=True
                )
                if blk:
                    raise DownloaderQueryError(blk)
                off_dls.update(offs)
        sorted_off = sorted(off_dls)
        mt_all: dict[tuple[str, str], TorrentSnapshot] = {}
        fids_all: dict[tuple[str, str], set[int]] = {}
        dsz_all: dict[tuple[str, str], int] = {}
        vf_all: dict[str, int] = {}
        mpaths_all: dict[tuple[str, str], set[str]] = {}
        deferred_items: list[dict[str, Any]] = []
        for s in specs:
            if not s.get("src_path"):
                continue
            sp = str(s["src_path"])
            if conflict := self.offline_root_conflict_message([sp], sorted_off):
                raise DownloaderQueryError(conflict)
            mt, fi, ds, vf, st_info, anc, mpaths = self.resolve_source_and_torrents(
                inv,
                src_path=sp,
                rec_dl=s.get("downloader"),
                rec_hash=s.get("download_hash"),
                src_exp_sz=s.get("src_size") or int(s.get("local_size") or 0),
                src_dev=s.get("src_dev"),
                src_ino=s.get("src_ino"),
                roots=roots,
            )
            mt_all.update(mt)
            vf_all.update(vf)
            for k, v in fi.items():
                fids_all.setdefault(k, set()).update(v)
            for k, v in ds.items():
                dsz_all[k] = max(dsz_all.get(k, 0), v)
            for k, ps in mpaths.items():
                mpaths_all.setdefault(k, set()).update(ps)
            deferred_items.append(
                {
                    "src_path": sp,
                    "src_dev": st_info[0] if st_info else s.get("src_dev"),
                    "src_ino": st_info[1] if st_info else s.get("src_ino"),
                    "src_size": st_info[2] if st_info else (s.get("src_size") or int(s.get("local_size") or 0)),
                    "anchor": list(anc) if anc else None,
                    "history_hash": s.get("download_hash"),
                }
            )
        if conflict2 := self.offline_root_conflict_message(list(vf_all), sorted_off):
            raise DownloaderQueryError(conflict2)

        notes: list[str] = []
        if not mt_all and authorized_torrents:
            # 关联种子中途消失不可视作仍获授权清源，仅清理已删除本地版对应的本地整理记录
            dhids = [
                hid
                for hid in dict.fromkeys(histories_to_delete)
                if self._delete_history_fn(hid, allow_cloud=False, delete_download_files=False)
            ]
            notes.append("关联种子已不在下载器中，未改动下载源")
            return [], [], [], dhids, notes

        confirmed_paths = {normalize_posix_path(p) for ps in mpaths_all.values() for p in ps if p}
        vf_confirmed = {p: sz for p, sz in vf_all.items() if normalize_posix_path(p) in confirmed_paths}
        self.check_release_torrents_ready(
            [mt_all[k] for k in sorted(mt_all)],
            inventory=inv,
            min_secs=max(0, int(min_seeding_days)) * 86400.0,
            now=float(self._clock()),
            fallback_transfer_ts=fallback_transfer_ts,
            cov_fids=fids_all,
            covered_paths=frozenset(confirmed_paths),
        )
        sdel, rem_t, _, rdirs, dhids = self.execute_local_cleanup_step(
            inventory=inv,
            matched=mt_all,
            file_ids=fids_all,
            del_sizes=dsz_all,
            video_files=vf_confirmed,
            histories_to_delete=histories_to_delete,
        )
        if sorted_off and deferred_items:
            self.enqueue_deferred_cross_seed(
                parent=job,
                offline_dls=sorted_off,
                source="release_local",
                items=deferred_items,
                min_seeding_days=min_seeding_days,
                fallback_transfer_ts=fallback_transfer_ts,
            )
            notes.append(f"下载器（{'、'.join(sorted_off)}）当前离线，恢复后将自动补清辅种")
        return sdel, rem_t, rdirs, dhids, notes

    def _delete_companion_histories(
        self, *, removed_paths: Sequence[str], rec: TransferRow, job: PendingJob
    ) -> list[int]:
        if not removed_paths:
            return []
        target_set = {fold_name(normalize_posix_path(p)) for p in removed_paths}
        cands: list[TransferRow] = []
        if rec.download_hash:
            cands.extend(fetch_transfers_by_hash(rec.download_hash))
        cands.extend(
            fetch_transfers_by_guids(
                job.payload.get("guids"),
                title=str(job.payload.get("media_title") or "").strip() or None,
                year=str(job.year) if job.year else None,
                dest_local_only=True,
            )
        )
        ids = {
            r.id
            for r in cands
            if r.id != rec.id
            and is_local_storage(r.dest_storage)
            and fold_name(normalize_posix_path(str(r.dest or ""))) in target_set
        }
        return [hid for hid in sorted(ids) if self._delete_history_fn(hid, allow_cloud=False)]

    def _run_plex_delete(self, job: PendingJob, get_inv: Callable[[], TorrentIndex]) -> bool:
        rec, local_present = self._find_history_for_plex_delete(job)
        now = float(self._clock())
        is_local = str(job.payload.get("part_kind") or "local") == "local"
        has_remaining_local = bool(job.payload.get("has_remaining_local", False))
        paired_deleted_local = bool(job.payload.get("paired_deleted_local", False))
        if rec is None:
            self._store.remove_job(job.job_id)
            if not ((not is_local) and paired_deleted_local):
                self._record_act(
                    job, now=now, kind="plex_delete", kept_notes=["没有找到对应的整理记录，未改动源文件和种子"]
                )
            return True
        allow_cloud_record = not is_local
        can_clean_source = (
            (is_local or not has_remaining_local)
            and not local_present
            and is_local_storage(rec.src_storage)
        )
        dfiles: list[CleanupFileRecord] = []
        rt: list[CleanupTorrentRecord] = []
        kt: list[CleanupTorrentRecord] = []
        rdirs: list[str] = []
        dhids: list[int] = []
        notes: list[str] = []
        if not can_clean_source:
            if self._delete_history_fn(rec.id, allow_cloud=allow_cloud_record, delete_download_files=False):
                dhids = [rec.id]
        else:
            inv = get_inv()
            rec_dl = str(rec.downloader or "").strip() or None
            rec_h = str(rec.download_hash or "").strip().lower() or None
            blk, off_dls = inv.check_record_downloader(rec_dl)
            if blk:
                raise CleanupError(blk, category="downloader_offline")
            roots = tuple(dict.fromkeys((*self._roots_provider(), *self._store.all_downloader_roots())))
            src = normalize_posix_path(str(rec.src or ""))
            ssz, sdev, sino = extract_fileitem_meta(rec.src_fileitem)
            dsz = extract_fileitem_meta(rec.dest_fileitem)[0]
            exp_sz = ssz if has_valid_size(ssz) else (dsz if has_valid_size(dsz) else job.payload.get("part_size"))
            matched, fids, dsizes, vfiles, stat_info, anchor, _mpaths = self.resolve_source_and_torrents(
                inv,
                src_path=src,
                rec_dl=rec_dl,
                rec_hash=rec_h,
                src_exp_sz=exp_sz,
                src_dev=sdev,
                src_ino=sino,
                roots=roots,
            )
            for k in sorted(matched):
                check_torrent_guard(matched[k], protected_tags_folded=self.protected_tags_folded)
            # 若待删源路径落在离线下载器根目录内（或离线下载器从未记录根目录），暂缓删源防止误伤离线 H&R 辅种
            if conflict := self.offline_root_conflict_message([src, *vfiles], off_dls):
                raise CleanupError(
                    conflict, category="downloader_offline", retry_delay=RETRY_INTERVAL_SECONDS, location=src
                )
            src_stop = (
                max(
                    (r for r in roots if is_relative_to(src, r, strict=True)),
                    key=lambda r: len(path_parts(r)),
                    default=None,
                )
                if (not matched and src)
                else None
            )
            dfiles, rt, kt, rdirs, dhids = self.execute_local_cleanup_step(
                inventory=inv,
                matched=matched,
                file_ids=fids,
                del_sizes=dsizes,
                video_files=vfiles,
                histories_to_delete=[rec.id],
                src_stop_dir=src_stop,
                allow_cloud_history=allow_cloud_record,
            )
            if off_dls:
                self.enqueue_deferred_cross_seed(
                    parent=job, offline_dls=off_dls, src_path=src, stat_info=stat_info, anchor=anchor, h_hash=rec_h
                )
                notes.append(f"下载器（{'、'.join(off_dls)}）当前离线，恢复后将自动补清辅种")
        if is_local and is_local_storage(rec.dest_storage) and rec.dest and not os.path.lexists(rec.dest):
            mk = (
                "show"
                if (job.payload.get("item_type") == "episode" or record_media_type(rec.type) == "tv")
                else "movie"
            )
            removed_comp, _ = cleanup_media_library_folder(
                rec.dest,
                media_kind=mk,
                roots=self._media_roots_provider(),
                delete_sync=self._delete_sync,  # type: ignore[arg-type]
            )
            if removed_comp:
                dhids = list(
                    dict.fromkeys(
                        [*dhids, *self._delete_companion_histories(removed_paths=removed_comp, rec=rec, job=job)]
                    )
                )
        self._store.remove_job(job.job_id)
        self._record_act(
            job,
            now=now,
            kind="plex_delete",
            poster=str(rec.image or "").strip() or None,
            deleted_files=dfiles,
            removed_torrents=rt,
            kept_torrents=kt,
            kept_notes=notes,
            removed_dirs=rdirs,
            deleted_history_ids=dhids,
        )
        return True

    def _run_history_source(self, job: PendingJob, get_inv: Callable[[], TorrentIndex]) -> bool:
        p = job.payload
        src = normalize_posix_path(str(p.get("history_src") or ""))
        if not src:
            self._store.remove_job(job.job_id)
            return True
        roots = tuple(dict.fromkeys((*self._roots_provider(), *self._store.all_downloader_roots())))
        st = check_path_gone(src, roots=roots, allow_empty_root=False, expected_dev=p.get("src_dev"))
        if st == "present":
            self._store.remove_job(job.job_id)
            return True
        if st == "unreadable":
            raise CleanupError("下载目录暂时读不到，可能磁盘掉线", category="disk_offline", location=src)
        inv = get_inv()
        if inv.enabled_configs and len(inv.unavailable_downloaders) == len(inv.enabled_configs):
            raise CleanupError("已启用的下载器当前都连不上，恢复后自动继续", category="downloader_offline")
        off_dls = sorted(inv.unavailable_downloaders)
        sa = tuple(p["anchor"]) if isinstance(p.get("anchor"), list) and len(p["anchor"]) == 3 else None
        matched, fids, dsizes, cfiles, stat_info, anchor, mpaths = self.resolve_source_and_torrents(
            inv,
            src_path=src,
            rec_dl=p.get("downloader"),
            rec_hash=p.get("download_hash"),
            src_exp_sz=p.get("src_size"),
            src_dev=p.get("src_dev"),
            src_ino=p.get("src_ino"),
            roots=roots,
            saved_anchor=sa,  # type: ignore[arg-type]
        )
        if anchor is not None:
            p["anchor"] = list(anchor)
        if not matched:
            if p.get("download_hash") and not anchor and job.attempts == 0:
                self._store.put_job(job.model_copy(update={"attempts": 1, "retry_after": float(self._clock()) + 30.0}))
                return False
            if off_dls:
                self.enqueue_deferred_cross_seed(
                    parent=job,
                    offline_dls=off_dls,
                    src_path=src,
                    stat_info=stat_info,
                    anchor=anchor,
                    h_hash=p.get("download_hash"),
                )
            self._store.remove_job(job.job_id)
            return True
        eligible, staying, blk_err = {}, [], None
        for k in sorted(matched):
            try:
                check_torrent_guard(matched[k], protected_tags_folded=self.protected_tags_folded)
                eligible[k] = matched[k]
            except CleanupError as exc:
                staying.append(matched[k])
                blk_err = blk_err or exc
        blocked_paths: set[str] = {mp for t in staying for mp in mpaths.get((t.downloader, t.hash), ())}
        _propagate_blocked_paths(eligible, staying, blocked_paths, mpaths)
        if not eligible and blk_err is not None:
            if anchor is not None:
                self._store.put_job(job)
            raise blk_err
        safe_vfiles = {fp: sz for fp, sz in cfiles.items() if fp != src and fp not in blocked_paths}
        off_err: Optional[CleanupError] = None
        if off_dls and safe_vfiles:
            conflict_paths = self._offline_blocked_paths(list(safe_vfiles), off_dls)
            if conflict_paths:
                conflict_msg = self.offline_root_conflict_message(sorted(conflict_paths), off_dls) or (
                    f"下载器（{'、'.join(off_dls)}）当前离线，恢复上线后再清理"
                )
                off_err = CleanupError(
                    conflict_msg,
                    category="downloader_offline",
                    retry_delay=RETRY_INTERVAL_SECONDS,
                    location=src,
                )
                blocked_paths.update(conflict_paths)
                _propagate_blocked_paths(eligible, staying, blocked_paths, mpaths)
                safe_vfiles = {fp: sz for fp, sz in safe_vfiles.items() if fp not in blocked_paths}
        if not eligible and (blk_err is not None or off_err is not None):
            if anchor is not None:
                self._store.put_job(job)
            raise blk_err or off_err  # type: ignore[misc]
        dfiles, rt, kt, rdirs, _ = self.execute_local_cleanup_step(
            inventory=inv,
            matched=eligible,
            file_ids=fids,
            del_sizes=dsizes,
            video_files=safe_vfiles,
            histories_to_delete=(),
            staying=staying,
            blocked_paths=frozenset(blocked_paths),
        )
        notes = []
        if off_dls and off_err is None:
            self.enqueue_deferred_cross_seed(
                parent=job,
                offline_dls=off_dls,
                src_path=src,
                stat_info=stat_info,
                anchor=anchor,
                h_hash=p.get("download_hash"),
            )
            notes.append(f"下载器（{'、'.join(off_dls)}）当前离线，恢复后将自动补清辅种")
        self._record_act(
            job,
            now=float(self._clock()),
            kind="history_source_cleanup",
            poster=p.get("poster"),
            deleted_files=dfiles,
            removed_torrents=rt,
            kept_torrents=kt,
            kept_notes=notes,
            removed_dirs=rdirs,
        )
        if blk_err is not None or off_err is not None:
            if anchor is not None:
                self._store.put_job(job)
            raise blk_err or off_err  # type: ignore[misc]
        self._store.remove_job(job.job_id)
        return True

    def _run_deferred_xseed(self, job: PendingJob, get_inv: Callable[[], TorrentIndex]) -> bool:
        p = job.payload
        pending_dls = [str(d) for d in (p.get("offline_downloaders") or ()) if isinstance(d, str) and d]
        if not pending_dls:
            self._store.remove_job(job.job_id)
            return True
        inv = get_inv()
        still_off = [d for d in pending_dls if d in inv.enabled_configs and d in inv.unavailable_downloaders]
        online = [d for d in pending_dls if d in inv.enabled_configs and d not in inv.unavailable_downloaders]
        if not online:
            if not still_off:
                self._store.remove_job(job.job_id)
                return True
            raise CleanupError(
                f"下载器（{'、'.join(still_off)}）仍离线，上线后自动补清辅种",
                category="downloader_offline",
                retry_delay=RETRY_INTERVAL_SECONDS,
            )
        is_release = p.get("source") == "release_local"
        matched: dict[tuple[str, str], TorrentSnapshot] = {}
        fids: dict[tuple[str, str], set[int]] = {}
        dsizes: dict[tuple[str, str], int] = {}
        vfiles: dict[str, int] = {}
        mpaths: dict[tuple[str, str], set[str]] = {}
        for item in p["items"]:
            sa = tuple(item["anchor"]) if isinstance(item.get("anchor"), list) and len(item["anchor"]) == 3 else None
            mt, fi, ds, vf, _, _, mp = self.resolve_source_and_torrents(
                inv,
                src_path=str(item.get("src_path") or ""),
                rec_dl=None,
                rec_hash=item.get("history_hash"),
                src_exp_sz=item.get("src_size"),
                src_dev=item.get("src_dev"),
                src_ino=item.get("src_ino"),
                downloaders_filter=frozenset(online),
                saved_anchor=sa,  # type: ignore[arg-type]
            )
            matched.update(mt)
            vfiles.update(vf)
            for k, v in fi.items():
                fids.setdefault(k, set()).update(v)
            for k, v in ds.items():
                dsizes[k] = max(dsizes.get(k, 0), v)
            for k, ps in mp.items():
                mpaths.setdefault(k, set()).update(ps)

        if is_release:
            # 自动释放延迟辅种只清理当前仍匹配且满足做种/保护/整包条件的确认范围，绝不凭空删文件
            confirmed_paths = {normalize_posix_path(fp) for ps in mpaths.values() for fp in ps if fp}
            vfiles = {fp: sz for fp, sz in vfiles.items() if normalize_posix_path(fp) in confirmed_paths}
            if matched:
                if conflict := self.offline_root_conflict_message(list(vfiles), still_off):
                    raise CleanupError(conflict, category="downloader_offline", retry_delay=RETRY_INTERVAL_SECONDS)
                self.check_release_torrents_ready(
                    [matched[k] for k in sorted(matched)],
                    inventory=inv,
                    min_secs=max(0, int(p["min_seeding_days"])) * 86400.0,
                    now=float(self._clock()),
                    fallback_transfer_ts=p.get("fallback_transfer_ts"),
                    cov_fids=fids,
                    covered_paths=frozenset(confirmed_paths),
                )
            blocked_paths: set[str] = set()
        else:
            if not still_off:
                for prev_fp in p.get("deferred_paths") or ():
                    norm_fp = normalize_posix_path(str(prev_fp or ""))
                    if not norm_fp or norm_fp in vfiles:
                        continue
                    try:
                        pst = os.lstat(norm_fp)
                    except OSError:
                        continue
                    if stat.S_ISREG(pst.st_mode) and not inv.candidates_for_paths([norm_fp]):
                        vfiles[norm_fp] = pst.st_size
            for k in sorted(matched):
                check_torrent_guard(matched[k], protected_tags_folded=self.protected_tags_folded)
            blocked_paths = self._offline_blocked_paths(list(vfiles), still_off) if (still_off and vfiles) else set()
        if matched or ((not is_release) and (set(vfiles) - blocked_paths)):
            dfiles, rt, kt, rdirs, _ = self.execute_local_cleanup_step(
                inventory=inv,
                matched=matched,
                file_ids=fids,
                del_sizes=dsizes,
                video_files=vfiles,
                histories_to_delete=(),
                blocked_paths=frozenset(blocked_paths),
            )
            self._record_act(
                job,
                now=float(self._clock()),
                kind="release_local" if is_release else "plex_delete",
                deleted_files=dfiles,
                removed_torrents=rt,
                kept_torrents=kt,
                kept_notes=["已补清恢复上线下载器的辅种"],
                removed_dirs=rdirs,
            )
        if still_off:
            deferred_paths = sorted({*(str(x) for x in (p.get("deferred_paths") or ()) if x), *blocked_paths})
            next_payload = {**p, "offline_downloaders": still_off}
            if deferred_paths:
                next_payload["deferred_paths"] = deferred_paths
            self._store.put_job(
                job.model_copy(
                    update={
                        "payload": next_payload,
                        "last_reason": f"下载器（{'、'.join(still_off)}）仍离线，上线后自动补清辅种",
                        "retry_after": float(self._clock()) + RETRY_INTERVAL_SECONDS,
                    }
                )
            )
            return False
        self._store.remove_job(job.job_id)
        return True

    def _record_act(
        self,
        job: PendingJob,
        *,
        now: float,
        kind: str,
        poster: Optional[str] = None,
        deleted_files: Sequence[CleanupFileRecord] = (),
        removed_torrents: Sequence[CleanupTorrentRecord] = (),
        kept_torrents: Sequence[CleanupTorrentRecord] = (),
        kept_notes: Sequence[str] = (),
        removed_dirs: Sequence[str] = (),
        deleted_history_ids: Sequence[int] = (),
    ) -> None:
        title, year = split_title_year(str(job.payload.get("media_title") or job.title or job.job_id), job.year)
        hids = list(dict.fromkeys(deleted_history_ids))
        files = list(deleted_files)
        act = RecentCleanupActivity(
            activity_id=job.group_key or f"done:{job.job_id}:{int(now * 1000)}",
            kind=kind,  # type: ignore[arg-type]
            title=title,
            year=year,
            media_type=job.media_type,
            poster=poster,
            item_count=1,
            counted_item_keys=[f"job:{job.job_id}"],
            summary="",
            deleted_files=files,
            removed_torrents=list(removed_torrents),
            kept_torrents=list(kept_torrents),
            kept_notes=list(dict.fromkeys(n for n in kept_notes if n)),
            removed_dirs=list(dict.fromkeys(removed_dirs)),
            deleted_history_count=len(hids),
            deleted_history_ids=hids,
            freed_bytes=sum(f.freed_size for f in files),
            completed_at=now,
        )
        self._store.add_recent(act.model_copy(update={"summary": activity_summary(act)}))

    def process_due_jobs(self) -> None:
        with self._exec_lock:
            now = float(self._clock())
            due = [
                j
                for j in self._store.list_jobs(
                    kinds=frozenset({"plex_delete", "history_source_cleanup", "deferred_cross_seed"}),
                )
                if not j.manual_retry_only and j.retry_after <= now and self._can_process_job(j)
            ]
            if not due:
                return
            inv_box: list[Optional[TorrentIndex]] = [None]
            for job in due:
                self.process_job(job, inventory_box=inv_box)
