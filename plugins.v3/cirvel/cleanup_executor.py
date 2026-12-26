"""
联动清理与后续网盘清理/释放本地共用的清单执行与续做引擎。

集中承载：错误分层、单一种子准入守卫、附带文件收集、空文件夹 rmdir 清理、
大小格式化、清单持久化与重启续做复核。
"""

from __future__ import annotations

import os
import re
import stat
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any, Optional

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.schemas.file import FileURI
from app.sdk.config import settings as host_settings
from app.sdk.logging import logger

from .client import normalize_posix_path
from .downloader_bridge import (
    DownloaderBridge,
    DownloaderDisabledError,
    DownloaderInventory,
    DownloaderQueryError,
    TorrentFileEntry,
    TorrentSnapshot,
    torrent_rmdir_stop_dir,
)
from .schemas import (
    AttentionItem,
    CleanupManifest,
    ManifestFileEntry,
    ManifestHistorySnapshot,
    RecentCleanupActivity,
)

DEFAULT_PROTECTED_TAGS: tuple[str, ...] = ("H&R",)
HOURLY_RETRY_SECONDS: float = 3600.0
_RETRY_BACKOFF_STEPS: tuple[float, ...] = (15.0, 30.0, 60.0, 120.0, 300.0)
_MAX_ATTENTION_ITEMS = 100
_MAX_RECENT_ACTIVITIES = 100
_TAG_SPLIT_RE = re.compile(r"[,，;；\r\n]+")


class ManifestInvalidatedError(RuntimeError):
    """续做时发现文件、整理记录变化或已删文件重现，整张清单作废。"""


class RetryableStepError(RuntimeError):
    """可恢复条件不满足（离线/掉盘按短期退避，保护标签/下载中/下载器停用按每小时重查）。"""

    def __init__(
        self,
        message: str,
        *,
        retry_delay_seconds: Optional[float] = None,
        location: Optional[str] = None,
        size: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.retry_delay_seconds = retry_delay_seconds
        self.location = location
        self.size = size


class PermanentBlockError(RuntimeError):
    """不会自行恢复的条件不满足（软链接、大小不符、多条同名等），不删并列给用户。"""

    def __init__(self, message: str, *, location: Optional[str] = None, size: Optional[int] = None) -> None:
        super().__init__(message)
        self.location = location
        self.size = size


def parse_protected_tags(raw: Any) -> list[str]:
    if raw is None:
        return list(DEFAULT_PROTECTED_TAGS)
    items = [str(x).strip() for x in raw] if isinstance(raw, (list, tuple, set)) else [
        p.strip() for p in _TAG_SPLIT_RE.split(str(raw))
    ]
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and (key := item.casefold()) not in seen:
            seen.add(key)
            out.append(item)
    return out


def format_size_human(size: Optional[int]) -> str:
    if size is None or size < 0:
        return "未知大小"
    val = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{int(val)} B" if unit == "B" else f"{val:.2f} {unit}"
        val /= 1024.0
    return f"{size} B"


def host_video_extensions() -> frozenset[str]:
    """直接读取宿主 RMT_MEDIAEXT 视频扩展名配置，不手工维护视频后缀表。"""
    raw = getattr(host_settings, "RMT_MEDIAEXT", None) or ()
    return frozenset(
        (t if t.startswith(".") else f".{t}")
        for item in raw
        if (t := str(item or "").strip().lower())
    )


def is_video_path(path: str, video_exts: frozenset[str]) -> bool:
    suffix = PurePosixPath(normalize_posix_path(path)).suffix.lower()
    return bool(suffix and suffix in video_exts)


def is_relative_to(path: str, ancestor: str) -> bool:
    p, a = normalize_posix_path(path), normalize_posix_path(ancestor)
    if not p or not a:
        return False
    if a == "/":
        return p.startswith("/")
    return p == a or p.startswith(a + "/")


def coerce_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        try:
            return int(float(text))
        except ValueError:
            return None


def coerce_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def extract_fileitem_meta(fileitem: Any) -> tuple[Optional[int], Optional[int], Optional[float], Optional[int]]:
    if not isinstance(fileitem, Mapping):
        return None, None, None, None
    raw_fid = fileitem.get("fileid")
    dev_id = coerce_int(raw_fid.partition(":")[0]) if isinstance(raw_fid, str) and ":" in raw_fid else None
    return coerce_int(fileitem.get("size")), coerce_int(fileitem.get("modify_time_ns")), coerce_float(fileitem.get("modify_time")), dev_id


def dir_readable_dev(dir_path: str) -> Optional[int]:
    norm = normalize_posix_path(dir_path)
    if not norm:
        return None
    try:
        st = os.stat(norm)
        if not stat.S_ISDIR(st.st_mode):
            return None
        with os.scandir(norm) as it:
            next(it, None)
        return st.st_dev
    except OSError:
        return None


def dir_is_empty(dir_path: str) -> Optional[bool]:
    norm = normalize_posix_path(dir_path)
    if not norm:
        return None
    try:
        with os.scandir(norm) as it:
            return next(it, None) is None
    except OSError:
        return None


def retry_backoff(attempts: int) -> float:
    return _RETRY_BACKOFF_STEPS[max(0, min(attempts, len(_RETRY_BACKOFF_STEPS) - 1))]


def check_dest_disk_state(dest_path: str, dest_fileitem: Any, library_roots: Sequence[str]) -> str:
    norm_dest = normalize_posix_path(dest_path)
    if not norm_dest:
        return "unreadable"
    try:
        os.lstat(norm_dest)
        return "present"
    except (FileNotFoundError, NotADirectoryError):
        pass
    except OSError:
        return "unreadable"

    roots = sorted((normalize_posix_path(r) for r in library_roots if normalize_posix_path(r)), key=len, reverse=True)
    matched_root = next((r for r in roots if is_relative_to(norm_dest, r)), None)
    if matched_root:
        root_dev = dir_readable_dev(matched_root)
        if root_dev is None:
            return "unreadable"
        _, _, _, dest_dev = extract_fileitem_meta(dest_fileitem)
        if dest_dev is not None and root_dev != dest_dev and dir_is_empty(matched_root) is True:
            return "unreadable"
        return "gone"
    for anc in list(PurePosixPath(norm_dest).parents)[:4]:
        anc_str = anc.as_posix()
        if anc_str == "/":
            return "unreadable"
        if dir_readable_dev(anc_str) is not None:
            return "gone"
    return "unreadable"


def check_torrent_guard(
    torrent: TorrentSnapshot,
    *,
    protected_tags_folded: frozenset[str],
    hourly_retry_seconds: float = HOURLY_RETRY_SECONDS,
    min_seeding_seconds: Optional[int] = None,
    expected_save_dev: Optional[int] = None,
    live_files: Optional[Sequence[TorrentFileEntry]] = None,
) -> int:
    """单一入口核对保护标签、下载中、做种时长、本地保存目录可读性与文件可见性，返回 st_dev。"""
    loc = torrent.mapped_content_path or torrent.mapped_save_path
    if protected_tags_folded:
        for tag in torrent.tags:
            if tag.strip().casefold() in protected_tags_folded:
                raise RetryableStepError(
                    f"关联种子「{torrent.name}」（{torrent.downloader}）带有保护标签「{tag.strip()}」，每小时重查一次",
                    retry_delay_seconds=hourly_retry_seconds,
                    location=loc,
                    size=torrent.total_size,
                )
    if torrent.is_downloading:
        raise RetryableStepError(
            f"关联种子「{torrent.name}」（{torrent.downloader}）仍在下载中，每小时重查一次",
            retry_delay_seconds=hourly_retry_seconds,
            location=loc,
            size=torrent.total_size,
        )
    if min_seeding_seconds is not None and (
        torrent.seeding_time_seconds is None or torrent.seeding_time_seconds < min_seeding_seconds
    ):
        raise RetryableStepError(
            f"关联种子「{torrent.name}」（{torrent.downloader}）尚未达到要求的做种时长，每小时重查一次",
            retry_delay_seconds=hourly_retry_seconds,
            location=loc,
            size=torrent.total_size,
        )
    if not torrent.save_path_is_local:
        raise PermanentBlockError(
            f"关联种子「{torrent.name}」所在目录 MoviePilot 无法访问，未自动清理",
            location=torrent.mapped_save_path,
            size=torrent.total_size,
        )
    cur_dev = dir_readable_dev(torrent.mapped_save_path)
    if cur_dev is None or (expected_save_dev is not None and cur_dev != expected_save_dev):
        raise RetryableStepError(
            f"下载器「{torrent.downloader}」的下载目录不可读或磁盘可能掉线，恢复后会自动继续",
            location=torrent.mapped_save_path,
            size=torrent.total_size,
        )
    if live_files is not None and any(f.wanted and not f.is_local for f in live_files):
        raise PermanentBlockError(
            f"关联种子「{torrent.name}」包含 MoviePilot 无法访问的文件路径，未自动清理",
            location=torrent.mapped_save_path,
            size=torrent.total_size,
        )
    return cur_dev


def collect_companion_files(
    *,
    eligible_torrents: Sequence[TorrentSnapshot],
    blocked_staying_torrents: Sequence[TorrentSnapshot],
    inventory: DownloaderInventory,
    planned_video_paths: set[str],
    video_exts: frozenset[str],
    is_movie_item: bool,
    now: float,
) -> tuple[list[ManifestFileEntry], list[AttentionItem]]:
    """
    当种子全部选中视频本次将被删光时，收集其清单内现存且未被保留种子共用的非软链接附带文件。
    """
    draining: list[tuple[TorrentSnapshot, list[TorrentFileEntry]]] = []
    staying: list[tuple[TorrentSnapshot, list[TorrentFileEntry]]] = []
    notices: list[AttentionItem] = []

    for bt in blocked_staying_torrents:
        try:
            staying.append((bt, [f for f in inventory.get_files(bt) if f.wanted]))
        except DownloaderQueryError as exc:
            raise RetryableStepError(str(exc)) from exc

    for torrent in eligible_torrents:
        try:
            all_files = inventory.get_files(torrent)
        except DownloaderQueryError as exc:
            raise RetryableStepError(str(exc)) from exc
        selected = [f for f in all_files if f.wanted]
        if not any(is_video_path(f.raw_name, video_exts) for f in all_files):
            staying.append((torrent, selected))
            continue
        videos = [f for f in selected if is_video_path(f.raw_name, video_exts)]

        remaining_videos: list[TorrentFileEntry] = []
        for vf in videos:
            if vf.mapped_path in planned_video_paths:
                continue
            try:
                os.lstat(vf.mapped_path)
                remaining_videos.append(vf)
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError as exc:
                raise RetryableStepError(f"核对种子视频文件失败（{exc}），恢复后会自动继续") from exc

        if remaining_videos:
            staying.append((torrent, selected))
            if is_movie_item or any("sample" in f.raw_name.lower() for f in remaining_videos):
                names = "、".join(PurePosixPath(f.raw_name).name for f in remaining_videos[:3])
                notices.append(
                    AttentionItem(
                        item_id=f"remain-video:{torrent.downloader}:{torrent.hash}",
                        title=torrent.name,
                        reason=f"种子内仍有视频文件留存（{names}），种子与附带文件已保留",
                        location=torrent.mapped_content_path or torrent.mapped_save_path,
                        size=torrent.total_size,
                        retryable=False,
                        created_at=now,
                    )
                )
        else:
            draining.append((torrent, selected))

    if not draining:
        return [], notices

    protected_paths: set[str] = set()
    protected_inodes: set[tuple[int, int]] = set()
    for _, st_files in staying:
        for sf in st_files:
            if not sf.is_local or not sf.mapped_path:
                continue
            protected_paths.add(sf.mapped_path)
            try:
                sst = os.lstat(sf.mapped_path)
                if not stat.S_ISLNK(sst.st_mode):
                    protected_inodes.add((sst.st_dev, sst.st_ino))
            except OSError:
                continue

    companions: dict[str, ManifestFileEntry] = {}
    for torrent, selected in draining:
        save_dev = dir_readable_dev(torrent.mapped_save_path)
        for cf in selected:
            if is_video_path(cf.raw_name, video_exts) or not cf.is_local or not cf.mapped_path:
                continue
            if cf.mapped_path in protected_paths or cf.mapped_path in companions:
                continue
            try:
                cst = os.lstat(cf.mapped_path)
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError as exc:
                raise RetryableStepError(f"读取种子附带文件失败（{exc}），恢复后会自动继续") from exc
            if stat.S_ISLNK(cst.st_mode):
                notices.append(
                    AttentionItem(
                        item_id=f"companion-symlink:{torrent.downloader}:{torrent.hash}:{cf.mapped_path}",
                        title=f"{torrent.name} / {PurePosixPath(cf.mapped_path).name}",
                        reason="附带文件是软链接，未自动删除，种子已保留",
                        location=cf.mapped_path,
                        size=cf.size,
                        retryable=False,
                        created_at=now,
                    )
                )
                continue
            if not stat.S_ISREG(cst.st_mode) or (cst.st_dev, cst.st_ino) in protected_inodes:
                continue
            companions[cf.mapped_path] = ManifestFileEntry(
                path=cf.mapped_path,
                storage="local",
                role="companion",
                size=cst.st_size,
                file_id=f"{cst.st_dev}:{cst.st_ino}",
                mtime_ns=cst.st_mtime_ns,
                save_path=torrent.mapped_save_path,
                save_path_dev=save_dev,
                done=False,
            )
    return sorted(companions.values(), key=lambda f: f.path), notices


def history_snapshot_matches(current: Any, snapshot: ManifestHistorySnapshot) -> bool:
    """核对整理记录当前内容与清单落盘快照完全一致，防止重新整理沿用旧编号后误删。"""
    cur_sz, cur_ns, cur_mt, _ = extract_fileitem_meta(current.src_fileitem)
    return (
        current.status is True
        and normalize_posix_path(str(current.src or "")) == snapshot.src
        and normalize_posix_path(str(current.dest or "")) == snapshot.dest
        and (str(current.src_storage or "local").strip() or "local") == snapshot.src_storage
        and (str(current.dest_storage or "local").strip() or "local") == snapshot.dest_storage
        and (str(current.date) if current.date is not None else None) == snapshot.date
        and (str(current.downloader or "").strip() or None) == snapshot.downloader
        and (str(current.download_hash or "").strip().lower() or None) == snapshot.download_hash
        and (cur_sz, cur_ns, cur_mt) == (snapshot.src_size, snapshot.src_mtime_ns, snapshot.src_mtime)
    )


def build_history_snapshot(record: Any, *, fallback_dest_size: Optional[int] = None) -> ManifestHistorySnapshot:
    """从宿主整理记录构造清单落盘快照，供主视频记录与附带文件记录共用。"""
    exp_sz, exp_ns, exp_s, _ = extract_fileitem_meta(record.src_fileitem)
    dest_sz, _, _, dest_dev = extract_fileitem_meta(record.dest_fileitem)
    return ManifestHistorySnapshot(
        history_id=int(record.id),
        src=normalize_posix_path(str(record.src or "")),
        src_storage=str(record.src_storage or "local").strip() or "local",
        dest=normalize_posix_path(str(record.dest or "")),
        dest_storage=str(record.dest_storage or "local").strip() or "local",
        date=str(record.date) if record.date is not None else None,
        mode=str(record.mode) if record.mode is not None else None,
        title=str(record.title) if record.title is not None else None,
        year=str(record.year) if record.year is not None else None,
        seasons=str(record.seasons) if record.seasons is not None else None,
        episodes=str(record.episodes) if record.episodes is not None else None,
        downloader=str(record.downloader or "").strip() or None,
        download_hash=str(record.download_hash or "").strip().lower() or None,
        src_size=exp_sz,
        src_mtime_ns=exp_ns,
        src_mtime=exp_s,
        dest_size=dest_sz if dest_sz is not None else fallback_dest_size,
        dest_dev=dest_dev,
        done=False,
    )


def rmdir_empty_torrent_dirs(file_paths: Sequence[str], stop_dir: str) -> list[str]:
    """种子移除后从里往外只删空文件夹，严格止于 stop_dir，不递归、不碰软链接目录。"""
    norm_stop = normalize_posix_path(stop_dir)
    if not norm_stop:
        return []
    stop_path = PurePosixPath(norm_stop)
    candidates: set[str] = set()
    for fp in file_paths:
        norm_fp = normalize_posix_path(fp)
        if not norm_fp:
            continue
        cur = PurePosixPath(norm_fp).parent
        while cur != stop_path and cur.is_relative_to(stop_path):
            candidates.add(cur.as_posix())
            if cur.parent == cur:
                break
            cur = cur.parent

    removed: list[str] = []
    for d in sorted(candidates, key=lambda x: (-len(PurePosixPath(x).parts), x)):
        try:
            st = os.lstat(d)
            if not stat.S_ISLNK(st.st_mode) and stat.S_ISDIR(st.st_mode):
                os.rmdir(d)
                removed.append(d)
        except OSError:
            continue
    return removed


class CleanupExecutor:
    """持久化清理清单执行与重启续做器，供联动清理、网盘清理与释放本地共用。"""

    def __init__(
        self,
        *,
        downloader_bridge: DownloaderBridge,
        transfer_history_factory: Callable[[], TransferHistoryOper] = TransferHistoryOper,
        download_history_factory: Callable[[], DownloadHistoryOper] = DownloadHistoryOper,
        library_roots_provider: Callable[[], Sequence[str]] = lambda: (),
        save_manifests: Callable[[list[dict[str, Any]]], None] = lambda _: None,
        save_state_log: Callable[[dict[str, Any]], None] = lambda _: None,
        clock: Callable[[], float] = time.time,
        hourly_retry_seconds: float = HOURLY_RETRY_SECONDS,
    ) -> None:
        self._downloaders = downloader_bridge
        self._transfer_history_factory = transfer_history_factory
        self._download_history_factory = download_history_factory
        self._library_roots_provider = library_roots_provider
        self._save_manifests = save_manifests
        self._save_state_log = save_state_log
        self._clock = clock
        self._hourly_retry_seconds = max(1.0, float(hourly_retry_seconds))
        self._lock = threading.RLock()
        self._protected_tags: list[str] = list(DEFAULT_PROTECTED_TAGS)
        self._protected_tags_folded: frozenset[str] = frozenset(t.casefold() for t in DEFAULT_PROTECTED_TAGS)
        self._manifests: dict[str, CleanupManifest] = {}
        self._attention_items: dict[str, AttentionItem] = {}
        self._recent_activities: deque[RecentCleanupActivity] = deque(maxlen=_MAX_RECENT_ACTIVITIES)

    @property
    def protected_tags(self) -> list[str]:
        with self._lock:
            return list(self._protected_tags)

    @property
    def protected_tags_folded(self) -> frozenset[str]:
        with self._lock:
            return self._protected_tags_folded

    def set_protected_tags(self, tags: Sequence[str]) -> None:
        cleaned = parse_protected_tags(list(tags))
        with self._lock:
            self._protected_tags = cleaned
            self._protected_tags_folded = frozenset(t.casefold() for t in cleaned)

    def load_persisted(self, *, raw_manifests: Any = None, raw_state_log: Any = None) -> None:
        manifests: dict[str, CleanupManifest] = {}
        for item in raw_manifests if isinstance(raw_manifests, list) else ():
            if isinstance(item, dict):
                try:
                    m = CleanupManifest.model_validate(item)
                    manifests[m.manifest_id] = m
                except Exception:  # noqa: BLE001
                    continue
        attention: dict[str, AttentionItem] = {}
        recent: deque[RecentCleanupActivity] = deque(maxlen=_MAX_RECENT_ACTIVITIES)
        if isinstance(raw_state_log, dict):
            for item in raw_state_log.get("attention_items") or ():
                if isinstance(item, dict):
                    try:
                        att = AttentionItem.model_validate(item)
                        attention[att.item_id] = att
                    except Exception:  # noqa: BLE001
                        continue
            for item in (raw_state_log.get("recent_activities") or ())[-_MAX_RECENT_ACTIVITIES:]:
                if isinstance(item, dict):
                    try:
                        recent.append(RecentCleanupActivity.model_validate(item))
                    except Exception:  # noqa: BLE001
                        continue
        with self._lock:
            self._manifests, self._attention_items, self._recent_activities = manifests, attention, recent

    def has_active_manifests(self) -> bool:
        with self._lock:
            return bool(self._manifests)

    def has_event_in_manifests(self, event_id: str) -> bool:
        with self._lock:
            return any(m.event_id == event_id for m in self._manifests.values())

    def next_manifest_wait(self) -> Optional[float]:
        now = self._clock()
        with self._lock:
            return min((max(0.0, m.retry_after - now) for m in self._manifests.values()), default=None)

    def snapshot_state(self) -> tuple[list[CleanupManifest], list[AttentionItem], list[RecentCleanupActivity]]:
        with self._lock:
            return (
                sorted((m.model_copy(deep=True) for m in self._manifests.values()), key=lambda m: m.created_at),
                sorted((a.model_copy(deep=True) for a in self._attention_items.values()), key=lambda a: a.created_at, reverse=True),
                list(reversed([a.model_copy(deep=True) for a in self._recent_activities])),
            )

    def _persist_manifests(self) -> None:
        with self._lock:
            payload = [m.model_dump(mode="json") for m in self._manifests.values()]
        self._save_manifests(payload)

    def _persist_state_log(self) -> None:
        with self._lock:
            payload = {
                "attention_items": [a.model_dump(mode="json") for a in self._attention_items.values()],
                "recent_activities": [a.model_dump(mode="json") for a in self._recent_activities],
            }
        try:
            self._save_state_log(payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 保存联动清理动态记录失败：{exc}")

    def add_attention(
        self, *, item_id: str, title: str, reason: str, location: Optional[str] = None, size: Optional[int] = None, retryable: bool = False
    ) -> None:
        item = AttentionItem(item_id=item_id, title=title, reason=reason, location=location, size=size, retryable=retryable, created_at=self._clock())
        with self._lock:
            self._attention_items[item_id] = item
            if len(self._attention_items) > _MAX_ATTENTION_ITEMS:
                for stale in sorted(self._attention_items.values(), key=lambda x: x.created_at)[: len(self._attention_items) - _MAX_ATTENTION_ITEMS]:
                    self._attention_items.pop(stale.item_id, None)
        self._persist_state_log()

    def clear_attention(self, item_id: str) -> None:
        with self._lock:
            removed = self._attention_items.pop(item_id, None)
        if removed is not None:
            self._persist_state_log()

    def add_recent(self, activity: RecentCleanupActivity) -> None:
        with self._lock:
            self._recent_activities.append(activity)
        self._persist_state_log()

    def persist_new_manifest(self, manifest: CleanupManifest) -> None:
        with self._lock:
            self._manifests[manifest.manifest_id] = manifest
        self._persist_manifests()

    def resume_due_manifests(self, *, should_stop: Callable[[], bool] = lambda: False) -> None:
        now = self._clock()
        with self._lock:
            due_ids = [m.manifest_id for m in sorted(self._manifests.values(), key=lambda x: x.created_at) if m.retry_after <= now]
        for mid in due_ids:
            if should_stop():
                return
            with self._lock:
                manifest = self._manifests.get(mid)
            if manifest is not None:
                self.execute_manifest(manifest, is_resume=True, should_stop=should_stop)

    def _validate_manifest_before_continue(
        self, manifest: CleanupManifest, *, is_resume: bool
    ) -> tuple[DownloaderInventory, dict[tuple[str, str], list[TorrentFileEntry]]]:
        required_dl = manifest.history.downloader if manifest.history is not None else None
        targets = [(t.downloader, t.hash) for t in manifest.torrents if not t.done]
        try:
            inventory = self._downloaders.inspect_targets(targets, required_downloader=required_dl)
        except DownloaderDisabledError as exc:
            raise RetryableStepError(f"{exc}，每小时重查一次", retry_delay_seconds=self._hourly_retry_seconds) from exc
        except DownloaderQueryError as exc:
            raise RetryableStepError(str(exc)) from exc

        h_oper = self._transfer_history_factory()
        all_files_and_torrents_done = all(f.done for f in manifest.files) and all(t.done for t in manifest.torrents)
        if manifest.history is not None and not manifest.history.done:
            h = manifest.history
            dest_state = check_dest_disk_state(h.dest, {"fileid": f"{h.dest_dev}:1"} if h.dest_dev is not None else None, self._library_roots_provider())
            if dest_state == "present":
                raise ManifestInvalidatedError("媒体库文件重新出现，可能已重新整理，整张清理清单已作废")
            if dest_state == "unreadable":
                raise RetryableStepError("媒体库目录暂时不可读或磁盘可能掉线，恢复后会自动继续")
            current = h_oper.get(h.history_id)
            if current is None:
                if not all_files_and_torrents_done:
                    raise ManifestInvalidatedError("整理记录已不存在，整张清理清单已作废")
            elif not history_snapshot_matches(current, h):
                raise ManifestInvalidatedError("整理记录内容已变化（可能已重新整理），整张清理清单已作废")

        for ch in manifest.companion_histories:
            if ch.done:
                continue
            current = h_oper.get(ch.history_id)
            if current is None:
                if not all_files_and_torrents_done:
                    raise ManifestInvalidatedError("附带文件整理记录已不存在，整张清理清单已作废")
            elif not history_snapshot_matches(current, ch):
                raise ManifestInvalidatedError("附带文件整理记录内容已变化（可能已重新整理），整张清理清单已作废")

        changed = False
        for idx, entry in enumerate(manifest.files):
            if entry.storage != "local":
                raise ManifestInvalidatedError("清单中出现非本地文件，已作废")
            cur_dev = dir_readable_dev(entry.save_path or PurePosixPath(entry.path).parent.as_posix())
            if cur_dev is None or (entry.save_path_dev is not None and cur_dev != entry.save_path_dev):
                raise RetryableStepError("下载目录不可读或挂载发生变化，恢复后会自动继续")
            try:
                st = os.lstat(entry.path)
            except (FileNotFoundError, NotADirectoryError):
                if not entry.done:
                    manifest.files[idx] = entry.model_copy(update={"done": True})
                    changed = True
                continue
            except OSError as exc:
                raise RetryableStepError(f"无法检查待删文件状态（{exc}），恢复后会自动继续") from exc
            if entry.done:
                raise ManifestInvalidatedError(f"已划掉的文件「{PurePosixPath(entry.path).name}」重新出现（可能已重新下载），整张清理清单已作废")
            if (
                stat.S_ISLNK(st.st_mode)
                or not stat.S_ISREG(st.st_mode)
                or st.st_size != entry.size
                or f"{st.st_dev}:{st.st_ino}" != entry.file_id
                or st.st_mtime_ns != entry.mtime_ns
            ):
                raise ManifestInvalidatedError(f"文件「{PurePosixPath(entry.path).name}」的大小、文件编号或修改时间与清单不符（可能已重新下载），整张清理清单已作废")
        if changed:
            with self._lock:
                self._manifests[manifest.manifest_id] = manifest
            self._persist_manifests()

        live_files_map: dict[tuple[str, str], list[TorrentFileEntry]] = {}
        protected = self.protected_tags_folded
        for entry in manifest.torrents:
            if entry.done:
                continue
            cur_dev = dir_readable_dev(entry.save_path)
            if cur_dev is None or (entry.save_path_dev is not None and cur_dev != entry.save_path_dev):
                raise RetryableStepError(f"下载器「{entry.downloader}」的下载目录不可读或挂载发生变化，恢复后会自动继续")
            live = inventory.find_torrent(entry.downloader, entry.hash)
            if live is None:
                continue
            try:
                t_files = inventory.get_files(live)
            except DownloaderQueryError as exc:
                raise RetryableStepError(str(exc)) from exc
            check_torrent_guard(
                live,
                protected_tags_folded=protected,
                hourly_retry_seconds=self._hourly_retry_seconds,
                min_seeding_seconds=manifest.min_seeding_seconds,
                expected_save_dev=entry.save_path_dev,
                live_files=t_files,
            )
            if is_resume and manifest.kind == "plex_delete" and entry.name and live.name != entry.name:
                raise ManifestInvalidatedError("关联种子信息已变化，整张清理清单已作废")
            live_files_map[(entry.downloader, entry.hash)] = t_files
        return inventory, live_files_map

    def _invalidate_manifest(self, manifest: CleanupManifest, reason: str) -> None:
        with self._lock:
            self._manifests.pop(manifest.manifest_id, None)
        self._persist_manifests()
        self.clear_attention(f"manifest:{manifest.manifest_id}")
        self.add_attention(
            item_id=f"invalidated:{manifest.manifest_id}",
            title=manifest.title,
            reason=reason,
            location=manifest.history.src if manifest.history else None,
            retryable=False,
        )

    def _defer_manifest(
        self, manifest: CleanupManifest, reason: str, *, retryable: bool, retry_delay_seconds: Optional[float] = None
    ) -> None:
        now = self._clock()
        attempts = manifest.attempts + 1
        delay = retry_delay_seconds if retry_delay_seconds is not None else (retry_backoff(attempts - 1) if retryable else self._hourly_retry_seconds)
        with self._lock:
            self._manifests[manifest.manifest_id] = manifest.model_copy(update={"last_error": reason, "attempts": attempts, "retry_after": now + delay})
        self._persist_manifests()
        self.add_attention(
            item_id=f"manifest:{manifest.manifest_id}",
            title=manifest.title,
            reason=reason,
            location=manifest.history.src if manifest.history else None,
            retryable=retryable,
        )

    def _save_manifest_progress(self, manifest: CleanupManifest) -> None:
        with self._lock:
            self._manifests[manifest.manifest_id] = manifest
        self._persist_manifests()

    def execute_manifest(
        self,
        manifest: CleanupManifest,
        *,
        is_resume: bool,
        batch_inventory: Optional[DownloaderInventory] = None,
        should_stop: Callable[[], bool] = lambda: False,
    ) -> None:
        try:
            inventory, live_files_map = self._validate_manifest_before_continue(manifest, is_resume=is_resume)
        except ManifestInvalidatedError as exc:
            logger.warning(f"Cirvel 清理清单作废（{manifest.manifest_id}）：{exc}")
            self._invalidate_manifest(manifest, str(exc))
            return
        except RetryableStepError as exc:
            self._defer_manifest(manifest, str(exc), retryable=True, retry_delay_seconds=exc.retry_delay_seconds)
            return
        except PermanentBlockError as exc:
            self._defer_manifest(manifest, str(exc), retryable=False)
            return

        # 步骤 1：逐个删单子里的本地文件（源文件与附带文件），删完即划掉并持久化
        for idx, entry in enumerate(manifest.files):
            if should_stop():
                return
            if entry.done:
                continue
            try:
                st = os.lstat(entry.path)
            except (FileNotFoundError, NotADirectoryError):
                manifest.files[idx] = entry.model_copy(update={"done": True})
                self._save_manifest_progress(manifest)
                continue
            except OSError as exc:
                self._defer_manifest(manifest, f"检查待删文件失败（{exc}），稍后重试", retryable=True)
                return
            if (
                stat.S_ISLNK(st.st_mode)
                or not stat.S_ISREG(st.st_mode)
                or st.st_size != entry.size
                or f"{st.st_dev}:{st.st_ino}" != entry.file_id
                or st.st_mtime_ns != entry.mtime_ns
            ):
                self._invalidate_manifest(manifest, "删除前核对发现本地文件已变化，整张清理清单已作废")
                return
            try:
                os.unlink(entry.path)
            except FileNotFoundError:
                pass
            except OSError as exc:
                self._defer_manifest(manifest, f"删除本地文件失败（{exc}），源文件保留，整理记录同步保留", retryable=True)
                return
            manifest.files[idx] = entry.model_copy(update={"done": True})
            self._save_manifest_progress(manifest)

        if any(not f.done for f in manifest.files):
            return

        # 步骤 2：选中文件一个都不剩才按 delete_file=False 移除种子；全部关联种子收尾后再统一 rmdir 空目录，
        # 避免先移除的种子删掉任务目录后导致同清单里 rTorrent 的 save_path 核验误判掉盘。
        pending_rmdir: list[tuple[list[str], str]] = []
        for idx, entry in enumerate(manifest.torrents):
            if should_stop():
                return
            if entry.done:
                continue
            cur_dev = dir_readable_dev(entry.save_path)
            if cur_dev is None or (entry.save_path_dev is not None and cur_dev != entry.save_path_dev):
                self._defer_manifest(manifest, f"下载器「{entry.downloader}」的下载目录不可读或挂载变化，恢复后会自动继续", retryable=True)
                return
            live = inventory.find_torrent(entry.downloader, entry.hash)
            if live is None:
                manifest.torrents[idx] = entry.model_copy(update={"done": True, "outcome": "already_gone"})
                self._save_manifest_progress(manifest)
                continue
            all_live_files = live_files_map.get((entry.downloader, entry.hash), ())
            selected_files = [f for f in all_live_files if f.wanted]
            if not selected_files:
                self._defer_manifest(manifest, f"无法确认种子「{live.name}」的选中文件清单，暂停移除", retryable=True)
                return

            has_remaining = False
            for sf in selected_files:
                try:
                    os.lstat(sf.mapped_path)
                    has_remaining = True
                    break
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except OSError as exc:
                    self._defer_manifest(manifest, f"核对种子剩余文件失败（{exc}），恢复后会自动继续", retryable=True)
                    return

            if has_remaining:
                # 种子保留时，将本次已删文件在下载器中设为不下载；先删文件再设，失败按重试走，做完即划掉。
                ids_to_unwant = [
                    fid for fid in entry.unwanted_file_ids
                    if any(sf.file_id == fid for sf in selected_files)
                ]
                if ids_to_unwant:
                    try:
                        ok = self._downloaders.set_files_unwanted(entry.downloader, live.raw_hash or entry.hash, ids_to_unwant)
                    except DownloaderQueryError as exc:
                        self._defer_manifest(manifest, str(exc), retryable=True)
                        return
                    if not ok:
                        self._defer_manifest(manifest, f"设置下载器「{entry.downloader}」已删文件不下载失败，稍后重试", retryable=True)
                        return
                    if batch_inventory is not None:
                        batch_inventory.mark_files_unwanted(entry.downloader, entry.hash, ids_to_unwant)
                manifest.torrents[idx] = entry.model_copy(update={"done": True, "outcome": "kept_remaining_files"})
            else:
                try:
                    removed = self._downloaders.remove_torrent_keep_data(entry.downloader, live.raw_hash or entry.hash)
                except DownloaderQueryError as exc:
                    self._defer_manifest(manifest, str(exc), retryable=True)
                    return
                if not removed:
                    self._defer_manifest(manifest, f"从下载器「{entry.downloader}」移除种子失败，稍后重试", retryable=True)
                    return
                if batch_inventory is not None:
                    batch_inventory.mark_removed(entry.downloader, entry.hash)
                stop_dir = entry.cleanup_stop_dir or torrent_rmdir_stop_dir(live) or entry.save_path
                pending_rmdir.append(([f.mapped_path for f in all_live_files if f.is_local], stop_dir))
                manifest.torrents[idx] = entry.model_copy(update={"done": True, "outcome": "removed"})
            self._save_manifest_progress(manifest)

        if any(not t.done for t in manifest.torrents):
            return

        removed_dirs: list[str] = []
        for rmdir_paths, stop_dir in pending_rmdir:
            removed_dirs.extend(rmdir_empty_torrent_dirs(rmdir_paths, stop_dir))

        # 步骤 3：删主整理记录及附带文件整理记录，把本地源文件在下载文件表标成已删除，删完再查一次确认生效
        deleted_history_ids: list[int] = []
        h_oper = self._transfer_history_factory()
        d_oper = self._download_history_factory()

        def mark_download_files_deleted(paths: Sequence[str]) -> bool:
            for fp in dict.fromkeys(p for p in paths if p):
                uri = FileURI(storage="local", path=fp).uri
                d_oper.delete_file_by_fullpath(uri)
                if any(getattr(row, "state", None) == 1 for row in (d_oper.get_files_by_fullpath(uri) or [])):
                    return False
            return True

        if manifest.history is not None and not manifest.history.done:
            if should_stop():
                return
            h = manifest.history
            try:
                current = h_oper.get(h.history_id)
                if current is not None:
                    if not history_snapshot_matches(current, h):
                        self._invalidate_manifest(manifest, "删除前核对发现整理记录内容已变化，整张清理清单已作废")
                        return
                    h_oper.delete(h.history_id)
                    if h_oper.get(h.history_id) is not None:
                        self._defer_manifest(manifest, "整理记录未能成功删除，稍后重试", retryable=True)
                        return
                src_paths = [h.src, *(f.path for f in manifest.files if f.storage == "local" and f.role == "source")]
                if not mark_download_files_deleted(src_paths):
                    self._defer_manifest(manifest, "下载文件记录未能标记为已删除，稍后重试", retryable=True)
                    return
            except Exception as exc:  # noqa: BLE001
                self._defer_manifest(manifest, f"清理整理记录或下载文件状态失败（{exc}），稍后重试", retryable=True)
                return
            manifest.history = h.model_copy(update={"done": True})
            deleted_history_ids.append(h.history_id)
            self._save_manifest_progress(manifest)

        for idx, ch in enumerate(manifest.companion_histories):
            if ch.done:
                continue
            if should_stop():
                return
            try:
                current = h_oper.get(ch.history_id)
                if current is not None:
                    if not history_snapshot_matches(current, ch):
                        self._invalidate_manifest(manifest, "删除前核对发现附带文件整理记录内容已变化，整张清理清单已作废")
                        return
                    h_oper.delete(ch.history_id)
                    if h_oper.get(ch.history_id) is not None:
                        self._defer_manifest(manifest, "附带文件整理记录未能成功删除，稍后重试", retryable=True)
                        return
                if not mark_download_files_deleted([ch.src]):
                    self._defer_manifest(manifest, "附带下载文件记录未能标记为已删除，稍后重试", retryable=True)
                    return
            except Exception as exc:  # noqa: BLE001
                self._defer_manifest(manifest, f"清理附带文件整理记录失败（{exc}），稍后重试", retryable=True)
                return
            manifest.companion_histories[idx] = ch.model_copy(update={"done": True})
            deleted_history_ids.append(ch.history_id)
            self._save_manifest_progress(manifest)

        if any(not ch.done for ch in manifest.companion_histories):
            return

        with self._lock:
            self._manifests.pop(manifest.manifest_id, None)
        self._persist_manifests()
        self.clear_attention(f"manifest:{manifest.manifest_id}")

        deleted_files = [f.path for f in manifest.files]
        removed_torrents = [f"{t.downloader}/{t.hash}" for t in manifest.torrents if t.outcome == "removed"]
        kept_torrents = [f"{t.downloader}/{t.hash}" for t in manifest.torrents if t.outcome == "kept_remaining_files"]
        unique_dirs = list(dict.fromkeys(removed_dirs))
        history_summary = (
            f"清理 {len(deleted_history_ids)} 条整理记录"
            if len(deleted_history_ids) > 1
            else ("清理整理记录" if deleted_history_ids else "")
        )
        parts = [
            p for p in (
                f"删除 {len(deleted_files)} 个本地文件" if deleted_files else "",
                f"移除 {len(removed_torrents)} 个种子" if removed_torrents else "",
                f"保留 {len(kept_torrents)} 个仍有其余文件的种子" if kept_torrents else "",
                f"清理 {len(unique_dirs)} 个空文件夹" if unique_dirs else "",
                history_summary,
            ) if p
        ]
        self.add_recent(
            RecentCleanupActivity(
                activity_id=f"done:{manifest.manifest_id}:{int(self._clock() * 1000)}",
                kind=manifest.kind,
                title=manifest.title,
                summary="，".join(parts) if parts else "已完成核对，无需删除额外项",
                deleted_files=deleted_files,
                removed_torrents=removed_torrents,
                kept_torrents=kept_torrents,
                removed_dirs=unique_dirs,
                deleted_history_ids=deleted_history_ids,
                completed_at=self._clock(),
            )
        )
