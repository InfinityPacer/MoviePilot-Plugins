"""
联动清理任务持久化与通用执行引擎。

承载统一任务表（等待、重试、续做、作废）、路径消失判定、种子守卫、空文件夹清理
与五步执行器，输出带原因分类的待处理事项与按次合并的结构化最近动态。
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import threading
import time
import unicodedata
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any, Literal, Optional

from pydantic import BaseModel

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.schemas.file import FileURI
from app.schemas.query import MAX_QUERY_PAGE_SIZE, QueryPageRequest, QuerySort, QuerySortDirection, QuerySortField, TransferHistoryFilter
from app.sdk.config import settings as host_settings
from app.sdk.logging import logger
from app.sdk.queries import get_transfer_history
from app.sdk.string import StringUtils

from .client import is_relative_to, normalize_posix_path, path_parts
from .downloader_bridge import DownloaderBridge, DownloaderInventory, DownloaderQueryError, TorrentSnapshot
from .schemas import (
    AttentionCategory,
    AttentionItem,
    CirvelStatsStatus,
    CleanupFileRecord,
    CleanupTask,
    CleanupTorrentRecord,
    MediaTypeKind,
    RecentCleanupActivity,
    TaskHistoryItem,
)

DEFAULT_PROTECTED_TAGS: tuple[str, ...] = ("H&R",)
RETRY_INTERVAL_SECONDS: float = 600.0
_RETRY_BACKOFF: tuple[float, ...] = (15.0, 30.0, 60.0, 120.0, 300.0, 600.0)
_HIST_ACTIVITY_MERGE_WINDOW: float = 300.0
_MAX_PROCESSED_EVENTS = 2048
_MAX_LOG_ITEMS = 100
_STATS_WINDOW_DAYS = 7
_STATS_RETENTION_DAYS = 30
_STATS_MAX_SEEN_EVENTS = 256
_TAG_SPLIT_RE = re.compile(r"[,，;；\r\n]+")
_EP_TITLE_RE = re.compile(r"S\d{1,2}E\d{1,3}", re.IGNORECASE)
_TRAILING_YEAR_RE = re.compile(r"\s*[\(（](\d{4})[\)）]\s*$")
_UNMATCHED_NOTE_RE = re.compile(r"^(?:共 (\d+) 个文件)?没有找到对应的整理记录，未改动源文件和种子$")
_HISTORY_SORT_DESC = QuerySort(field=QuerySortField.ID, direction=QuerySortDirection.DESC)


def split_title_year(raw_title: str, explicit_year: Optional[int] = None) -> tuple[str, Optional[int]]:
    """剥离标题末尾的「(年份)」或「（年份）」，年份统一归入 year 字段。"""
    text = (raw_title or "").strip()
    year = explicit_year
    if match := _TRAILING_YEAR_RE.search(text):
        parsed = int(match.group(1))
        if 1800 <= parsed <= 2100:
            stripped = text[: match.start()].strip()
            if stripped:
                text = stripped
                if year is None:
                    year = parsed
    return text, year


def _day_key(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def _recent_day_keys(now: float, days: int) -> set[str]:
    return {_day_key(now - i * 86400.0) for i in range(days)}


def _is_effective_cleanup(act: RecentCleanupActivity) -> bool:
    """判断动态是否实际执行了文件/种子/记录或 STRM 清理，取消或跳过类动态不计入清理次数。"""
    return bool(
        act.deleted_files
        or act.removed_torrents
        or act.kept_torrents
        or act.removed_dirs
        or act.deleted_history_count > 0
        or any("已从 Plex 移除 STRM 版本" in note for note in act.kept_notes)
    )


def query_transfer_history(list_history_fn: Callable[..., Any], flt: TransferHistoryFilter) -> list[Any]:
    """按 ID 降序翻页查询符合条件的全部整理记录并按 ID 去重。"""
    seen: set[int] = set()
    out: list[Any] = []
    page_num = 1
    while True:
        page = list_history_fn(flt, QueryPageRequest(page=page_num, count=MAX_QUERY_PAGE_SIZE, sort=_HISTORY_SORT_DESC))
        for rec in page.items:
            if rec.id not in seen:
                seen.add(rec.id)
                out.append(rec)
        if not page.items or page_num * MAX_QUERY_PAGE_SIZE >= page.total:
            break
        page_num += 1
    return out


def query_transfer_history_by_text(list_history_fn: Callable[..., Any], text: str) -> list[Any]:
    """兼容 NFC 与 NFD 文件名翻页查询成功整理记录并去重。"""
    nfc = unicodedata.normalize("NFC", text)
    nfd = unicodedata.normalize("NFD", text)
    rows = query_transfer_history(list_history_fn, TransferHistoryFilter(status=True, text=nfc))
    if nfd != nfc:
        seen = {r.id for r in rows}
        rows.extend(r for r in query_transfer_history(list_history_fn, TransferHistoryFilter(status=True, text=nfd)) if r.id not in seen)
    return rows


def parse_transfer_date(raw_date: Any) -> Optional[float]:
    """解析整理记录日期字段为本地 Unix 时间戳。"""
    if raw_date is None:
        return None
    if isinstance(raw_date, datetime):
        return raw_date.timestamp()
    text = str(raw_date).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def is_record_newer_than(raw_date: Any, after_ts: Optional[float]) -> bool:
    """判断整理记录时间是否晚于删除事件时刻，用于识别重新整理。"""
    if after_ts is None:
        return False
    rec_ts = parse_transfer_date(raw_date)
    return rec_ts is not None and rec_ts > after_ts


class _TaskError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        category: AttentionCategory = "manual_check",
        retry_delay_seconds: Optional[float] = None,
        location: Optional[str] = None,
        size: Optional[int] = None,
        manual_retry_only: bool = False,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.retry_delay_seconds, self.location, self.size = retry_delay_seconds, location, size
        self.manual_retry_only = manual_retry_only


class RetryableStepError(_TaskError):
    """可恢复条件不满足，任务留在任务表中按退避或每 10 分钟重查。"""


class PermanentBlockError(_TaskError):
    """不会自行恢复的条件不满足，任务结束并向用户说明原因与处理办法。"""


class TaskInvalidatedError(_TaskError):
    """等待或续做期间整理记录变化或文件重新出现，取消本次自动清理并记入最近动态。"""


def parse_protected_tags(raw: Any) -> list[str]:
    if raw is None:
        return list(DEFAULT_PROTECTED_TAGS)
    seq = [str(x).strip() for x in raw] if isinstance(raw, (list, tuple, set)) else [p.strip() for p in _TAG_SPLIT_RE.split(str(raw))]
    seen: set[str] = set()
    return [x for x in seq if x and (k := x.casefold()) not in seen and not seen.add(k)]


def format_size(size: Optional[int]) -> str:
    """将字节数格式化为一位小数容量文案，整数不带尾零（如 2.5 GB、4 GB、512 B）。"""
    if size is None or size < 0:
        return "未知大小"
    if size < 1024:
        return f"{int(size)} B"
    value = float(int(size))
    units = ("KB", "MB", "GB", "TB", "PB")
    for idx, unit in enumerate(units):
        value /= 1024.0
        rounded = round(value, 1)
        if rounded < 1024.0 or idx == len(units) - 1:
            text = f"{int(rounded)}" if rounded.is_integer() else f"{rounded:.1f}"
            return f"{text} {unit}"
    return "0 B"


def is_local_storage(storage: Optional[str]) -> bool:
    """宿主规定本地存储实例编号恒为 local，空值按 local 处理。"""
    return not (s := str(storage or "").strip()) or s == "local"


def as_mapping(value: Any) -> Mapping[str, Any]:
    """统一解包 Pydantic 模型或映射对象，其余类型返回空字典。"""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="python")
    return value if isinstance(value, Mapping) else {}


def parse_optional_int(value: Any) -> Optional[int]:
    """用宿主 StringUtils.str_int 解析非负整数文本，非法或空值返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text:
        return None
    head = text.split(".", 1)[0]
    return StringUtils.str_int(head) if head.isdigit() else None


def parse_positive_int(value: Any) -> Optional[int]:
    parsed = parse_optional_int(value)
    return parsed if parsed is not None and parsed > 0 else None


def extract_fileitem_meta(fileitem: Any) -> tuple[Optional[int], Optional[int], Optional[int]]:
    """提取文件项快照中的 (size, dev, ino)。"""
    if not isinstance(fileitem, Mapping):
        return None, None, None
    sz = parse_optional_int(fileitem.get("size"))
    fid = fileitem.get("fileid")
    if isinstance(fid, str) and ":" in fid:
        d_s, _, i_s = fid.partition(":")
        return sz, parse_optional_int(d_s), parse_optional_int(i_s)
    return sz, None, None


def host_video_extensions() -> frozenset[str]:
    return frozenset((t if t.startswith(".") else f".{t}") for item in (host_settings.RMT_MEDIAEXT or ()) if (t := str(item or "").strip().lower()))


def is_video_path(path: str, video_exts: frozenset[str]) -> bool:
    return bool((suf := PurePosixPath(normalize_posix_path(path)).suffix.lower()) and suf in video_exts)


def is_strm_or_video(filename: str, video_exts: frozenset[str]) -> bool:
    low = filename.lower()
    return low.endswith(".strm") or PurePosixPath(low).suffix in video_exts


def dir_tree_has_media(root_dir: str, video_exts: frozenset[str], *, on_error: bool = True) -> bool:
    """检查整棵目录树是否仍有视频或 .strm 文件；读取失败时按 on_error 返回。"""
    try:
        for _cur, _dirs, files in os.walk(root_dir):
            if any(is_strm_or_video(fname, video_exts) for fname in files):
                return True
    except OSError:
        return on_error
    return False


class AttentionStore:
    """线程安全的「需要处理」条目存储，供 CleanupExecutor、整理刷新与 .plexmatch 共用。"""

    def __init__(
        self,
        *,
        save_log: Optional[Callable[[dict[str, Any]], None]] = None,
        log_label: str = "提示",
        max_items: int = _MAX_LOG_ITEMS,
    ) -> None:
        self._save_log = save_log
        self._log_label = log_label
        self._max_items = max(1, int(max_items))
        self._lock = threading.RLock()
        self._items: dict[str, AttentionItem] = {}

    def load(self, raw: Any) -> list[AttentionItem]:
        items_src = raw.get("attention_items") if isinstance(raw, dict) else (raw if isinstance(raw, list) else ())
        loaded: dict[str, AttentionItem] = {}
        for entry in items_src or ():
            if isinstance(entry, dict):
                try:
                    att = AttentionItem.model_validate(entry)
                    loaded[att.item_id] = att
                except Exception:  # noqa: BLE001
                    continue
        with self._lock:
            self._items = loaded
            return list(loaded.values())

    def dump_items(self) -> list[dict[str, Any]]:
        with self._lock:
            return [a.model_dump(mode="json") for a in self._items.values()]

    def _persist(self) -> None:
        if self._save_log is None:
            return
        payload = {"attention_items": self.dump_items()}
        try:
            self._save_log(payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 保存{self._log_label}记录失败：{exc}")

    def add(self, item: AttentionItem) -> None:
        with self._lock:
            self._items[item.item_id] = item
            if len(self._items) > self._max_items:
                for stale in sorted(self._items.values(), key=lambda x: x.created_at)[: len(self._items) - self._max_items]:
                    self._items.pop(stale.item_id, None)
        self._persist()

    def clear(self, *item_ids: str) -> bool:
        removed = False
        with self._lock:
            for item_id in item_ids:
                if self._items.pop(item_id, None) is not None:
                    removed = True
        if removed:
            self._persist()
        return removed

    def ignore(self, item_id: str) -> bool:
        return bool((raw := item_id.strip()) and self.clear(raw))

    def get(self, item_id: str) -> Optional[AttentionItem]:
        with self._lock:
            return att.model_copy(deep=True) if (att := self._items.get(item_id.strip())) is not None else None

    def snapshot_map(self) -> dict[str, AttentionItem]:
        with self._lock:
            return {k: v.model_copy(deep=True) for k, v in self._items.items()}

    def list_items(self) -> list[AttentionItem]:
        with self._lock:
            return sorted((a.model_copy(deep=True) for a in self._items.values()), key=lambda x: x.created_at, reverse=True)


def has_valid_size(size: Optional[int]) -> bool:
    return size is not None and size > 0


def sizes_match(a: Optional[int], b: Optional[int]) -> bool:
    """两边都有有效字节大小时才比对大小，缺任一侧即放行。"""
    return not (has_valid_size(a) and has_valid_size(b)) or a == b


def _probe_dir(path: str) -> tuple[Literal["nonempty", "empty", "missing", "unreadable"], Optional[int]]:
    try:
        st = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return "missing", None
    except OSError:
        return "unreadable", None
    if not stat.S_ISDIR(st.st_mode):
        return "unreadable", None
    try:
        with os.scandir(path) as it:
            return ("empty" if next(it, None) is None else "nonempty"), st.st_dev
    except OSError:
        return "unreadable", None


def check_path_gone(
    path: str,
    *,
    roots: Sequence[str] = (),
    allow_empty_root: bool = False,
    expected_dev: Optional[int] = None,
) -> Literal["present", "gone", "unreadable"]:
    """
    判断文件是否已从磁盘消失。
    删本地时的媒体库一侧（allow_empty_root=True）根目录可读即算不在了，空的也行；
    下载目录或删 STRM 时的本地媒体库根目录为空时，须根目录磁盘编号与记录一致才算不在了。
    """
    if not (norm := normalize_posix_path(path)):
        return "unreadable"
    try:
        os.lstat(norm)
        return "present"
    except (FileNotFoundError, NotADirectoryError):
        pass
    except OSError:
        return "unreadable"

    matched_roots = [r for raw in roots if (r := normalize_posix_path(raw)) and r != "/" and is_relative_to(norm, r, strict=True)]
    if matched_roots:
        root = max(matched_roots, key=lambda r: len(path_parts(r)))
        state, dev = _probe_dir(root)
        if state == "nonempty":
            return "gone"
        if state == "empty" and (allow_empty_root or (expected_dev is not None and dev == expected_dev)):
            return "gone"
        return "unreadable"

    cur = PurePosixPath(norm).parent
    first_empty_dev: Optional[int] = None
    while (cur_str := cur.as_posix()) and cur_str != "/":
        state, dev = _probe_dir(cur_str)
        if state == "nonempty":
            return "gone"
        if state == "empty":
            if allow_empty_root:
                return "gone"
            if first_empty_dev is None:
                first_empty_dev = dev
        elif state == "unreadable":
            return "unreadable"
        if cur.parent == cur:
            break
        cur = cur.parent
    return "gone" if (first_empty_dev is not None and expected_dev is not None and first_empty_dev == expected_dev) else "unreadable"


def check_torrent_guard(torrent: TorrentSnapshot, *, protected_tags_folded: frozenset[str], retry_interval_seconds: float = RETRY_INTERVAL_SECONDS) -> None:
    """单一种子准入守卫：核对保护标签与是否从未下完过。"""
    loc = torrent.mapped_content_path or torrent.mapped_save_path
    if protected_tags_folded:
        for tag in torrent.tags:
            if (cleaned := tag.strip()) and cleaned.casefold() in protected_tags_folded:
                raise RetryableStepError(
                    f"种子「{torrent.name}」带有保护标签「{cleaned}」，暂时不删，每 10 分钟会自动重查，如需清理请先去掉这个标签",
                    category="protected_tag", retry_delay_seconds=retry_interval_seconds, location=loc, size=torrent.total_size,
                )
    if torrent.is_never_completed:
        raise RetryableStepError(
            f"种子「{torrent.name}」还没有下载完成，暂时不删，每 10 分钟会自动重查，下完后会自动继续",
            category="torrent_active", retry_delay_seconds=retry_interval_seconds, location=loc, size=torrent.total_size,
        )


def record_media_type(raw_type: Any) -> Optional[MediaTypeKind]:
    cleaned = str(raw_type or "").strip().lower()
    return "movie" if cleaned in {"电影", "movie"} else ("tv" if cleaned in {"电视剧", "show", "tv", "episode"} else None)


def build_history_snapshot(record: Any, *, fallback_dest_size: Optional[int] = None) -> TaskHistoryItem:
    src_sz, src_dev, _ = extract_fileitem_meta(record.src_fileitem)
    dest_sz, dest_dev, _ = extract_fileitem_meta(record.dest_fileitem)
    return TaskHistoryItem(
        history_id=int(record.id), src=normalize_posix_path(str(record.src or "")),
        src_storage=str(record.src_storage or "local").strip() or "local",
        dest=normalize_posix_path(str(record.dest or "")),
        dest_storage=str(record.dest_storage or "local").strip() or "local",
        date=str(record.date) if record.date is not None else None,
        downloader=str(record.downloader or "").strip() or None,
        download_hash=str(record.download_hash or "").strip().lower() or None,
        src_size=src_sz, src_dev=src_dev, dest_size=dest_sz if dest_sz is not None else fallback_dest_size, dest_dev=dest_dev,
        title=str(record.title or "").strip() or None,
        year=parse_optional_int(record.year),
        media_type=record_media_type(record.type),
        image=str(record.image or "").strip() or None,
    )


def history_matches(current: Any, snapshot: TaskHistoryItem) -> bool:
    return (
        current.status is True
        and normalize_posix_path(str(current.src or "")) == snapshot.src
        and normalize_posix_path(str(current.dest or "")) == snapshot.dest
        and (str(current.date) if current.date is not None else None) == snapshot.date
        and (str(current.download_hash or "").strip().lower() or None) == snapshot.download_hash
    )


def rmdir_empty_torrent_dirs(file_paths: Sequence[str], stop_dir: str) -> list[str]:
    """从里往外只删空文件夹，严格止于 stop_dir，不递归。"""
    if not (norm_stop := normalize_posix_path(stop_dir)):
        return []
    stop_path, candidates = PurePosixPath(norm_stop), set()
    for fp in file_paths:
        if norm_fp := normalize_posix_path(fp):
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


def _task_group_key(task: CleanupTask) -> Optional[str]:
    if task.request_id:
        return f"req:{task.server_key or ''}:{task.request_id}"
    if task.kind == "history_source_cleanup" and task.history_hash:
        return f"hash:{task.history_hash}"
    return None


def _attention_group_key(task: CleanupTask) -> Optional[str]:
    if task.kind == "cloud_strm_delete" and task.manual_retry_only and task.server_key:
        return f"plex_strm:{task.server_key}"
    if task.request_id:
        return f"req:{task.server_key or ''}:{task.request_id}"
    if task.event_key:
        return f"ev:{task.event_key}"
    if task.kind == "history_source_cleanup" and task.history_hash:
        return f"hash:{task.history_hash}"
    return None


def build_attention_notice_id(group_key: Optional[str], reason: str, *, fallback_id: str, prefix: str = "block") -> str:
    """同一次删除且同一原因复用同一个提示编号，避免联动清理与删网盘各出一条重复提示。"""
    if group_key and reason:
        digest = hashlib.sha1(reason.encode("utf-8")).hexdigest()[:10]
        return f"{prefix}:{group_key}:{digest}"
    return f"{prefix}:{fallback_id}"


def task_notice_id(task: CleanupTask, reason: str, *, prefix: str = "block") -> str:
    return build_attention_notice_id(_attention_group_key(task), reason, fallback_id=task.task_id, prefix=prefix)


def _same_attention_group(cand: CleanupTask, target: CleanupTask) -> bool:
    if cand.task_id == target.task_id:
        return True
    gk = _attention_group_key(target)
    return bool(gk and target.last_reason and _attention_group_key(cand) == gk and cand.last_reason == target.last_reason)


def _distinct_task_items(group: list[CleanupTask]) -> list[CleanupTask]:
    """同一次删除拆出的网盘与本地双任务共用同一事件路径，按条目去重计数。"""
    seen: set[Any] = set()
    unique: list[CleanupTask] = []
    for t in group:
        key = (t.event_key, t.part_path) if t.event_key else ("id", t.task_id)
        if key not in seen:
            seen.add(key)
            unique.append(t)
    return unique


def _group_title(group: list[CleanupTask]) -> str:
    distinct = _distinct_task_items(group)
    if len(distinct) == 1:
        return distinct[0].title
    unit = "集" if any(t.item_type == "episode" or _EP_TITLE_RE.search(t.title) for t in distinct) else "项"
    return f"{distinct[0].title} 等 {len(distinct)} {unit}"


def _kept_torrent_reason(remaining_videos: Sequence[str]) -> str:
    if len(remaining_videos) > 3:
        return f"还剩 {'、'.join(remaining_videos[:3])} 等 {len(remaining_videos)} 个视频"
    if remaining_videos:
        return f"还剩 {'、'.join(remaining_videos)}"
    return "仍有未删内容"


def _activity_summary(act: RecentCleanupActivity) -> str:
    kept_reasons = list(dict.fromkeys(t.reason for t in act.kept_torrents if t.reason))
    if act.kept_torrents:
        kept_text = f"保留 {len(act.kept_torrents)} 个种子（{'，'.join(kept_reasons)}）" if kept_reasons else f"保留 {len(act.kept_torrents)} 个种子"
    else:
        kept_text = ""
    local_count = sum(1 for f in act.deleted_files if is_local_storage(f.storage))
    cloud_count = len(act.deleted_files) - local_count
    parts = [p for p in (
        f"删除 {local_count} 个本地文件" if local_count else "",
        f"删除 {cloud_count} 个网盘文件" if cloud_count else "",
        f"移除 {len(act.removed_torrents)} 个种子" if act.removed_torrents else "",
        kept_text,
        f"清理 {len(act.removed_dirs)} 个空文件夹" if act.removed_dirs else "",
        f"清理 {act.deleted_history_count} 条整理记录" if act.deleted_history_count > 1 else ("清理整理记录" if act.deleted_history_count == 1 else ""),
        *act.kept_notes,
    ) if p]
    return "，".join(parts) if parts else "已完成核对，无需删除额外内容"


def _merge_kept_notes(existing: Sequence[str], incoming: Sequence[str]) -> list[str]:
    unmatched = 0
    others: list[str] = []
    for note in (*existing, *incoming):
        if m := _UNMATCHED_NOTE_RE.match(note):
            unmatched += int(m.group(1) or "1")
        elif note and note not in others:
            others.append(note)
    if unmatched == 1:
        others.append("没有找到对应的整理记录，未改动源文件和种子")
    elif unmatched > 1:
        others.append(f"共 {unmatched} 个文件没有找到对应的整理记录，未改动源文件和种子")
    return others


def _torrent_record_key(t: CleanupTorrentRecord) -> tuple[str, str]:
    return (t.downloader, t.hash or t.name)


def _merge_activities(existing: RecentCleanupActivity, incoming: RecentCleanupActivity) -> RecentCleanupActivity:
    files_by_key: dict[tuple[str, str], CleanupFileRecord] = {(f.storage, f.path): f for f in existing.deleted_files}
    for f in incoming.deleted_files:
        files_by_key.setdefault((f.storage, f.path), f)
    merged_files = list(files_by_key.values())

    rem_by_key: dict[tuple[str, str], CleanupTorrentRecord] = {_torrent_record_key(t): t for t in existing.removed_torrents}
    for t in incoming.removed_torrents:
        rem_by_key[_torrent_record_key(t)] = t

    kept_by_key: dict[tuple[str, str], CleanupTorrentRecord] = {
        _torrent_record_key(t): t for t in existing.kept_torrents if _torrent_record_key(t) not in rem_by_key
    }
    for t in incoming.kept_torrents:
        if _torrent_record_key(t) not in rem_by_key:
            kept_by_key[_torrent_record_key(t)] = t

    merged_hids = list(dict.fromkeys([*existing.deleted_history_ids, *incoming.deleted_history_ids]))
    merged_dirs = list(dict.fromkeys([*existing.removed_dirs, *incoming.removed_dirs]))
    merged_notes = _merge_kept_notes(existing.kept_notes, incoming.kept_notes)
    freed = sum(f.freed_size for f in merged_files)

    merged_keys = list(dict.fromkeys([*existing.counted_item_keys, *incoming.counted_item_keys]))
    merged_count = (
        len(merged_keys)
        if (existing.counted_item_keys and incoming.counted_item_keys)
        else existing.item_count + incoming.item_count
    )

    merged = RecentCleanupActivity(
        activity_id=existing.activity_id,
        kind="release_local" if (existing.kind == "release_local" or incoming.kind == "release_local") else existing.kind,
        title=existing.title or incoming.title,
        year=existing.year if existing.year is not None else incoming.year,
        media_type=existing.media_type or incoming.media_type,
        poster=existing.poster or incoming.poster,
        backdrop=existing.backdrop or incoming.backdrop,
        item_count=merged_count,
        counted_item_keys=merged_keys,
        summary="",
        deleted_files=merged_files,
        removed_torrents=list(rem_by_key.values()),
        kept_torrents=list(kept_by_key.values()),
        kept_notes=merged_notes,
        removed_dirs=merged_dirs,
        deleted_history_count=len(merged_hids),
        deleted_history_ids=merged_hids,
        freed_bytes=freed,
        completed_at=max(existing.completed_at, incoming.completed_at),
    )
    return merged.model_copy(update={"summary": _activity_summary(merged)})


def build_task_activity(
    task: CleanupTask,
    *,
    now: float,
    deleted_files: Sequence[CleanupFileRecord] = (),
    removed_torrents: Sequence[CleanupTorrentRecord] = (),
    kept_torrents: Sequence[CleanupTorrentRecord] = (),
    kept_notes: Sequence[str] = (),
    removed_dirs: Sequence[str] = (),
    deleted_history_ids: Sequence[int] = (),
) -> RecentCleanupActivity:
    gk = _task_group_key(task)
    act_id = gk if gk else f"done:{task.task_id}:{int(now * 1000)}"
    hids = list(dict.fromkeys(deleted_history_ids))
    files = list(deleted_files)
    if task.kind == "release_source" and task.request_id:
        item_key = f"rel:{task.request_id}:0"
    else:
        item_key = f"ev:{task.event_key}" if task.event_key else f"task:{task.task_id}"
    act_kind = "release_local" if task.kind == "release_source" else ("cloud_delete" if task.kind == "cloud_strm_delete" else task.kind)
    clean_title, act_year = split_title_year(task.media_title or task.title, task.year)
    act = RecentCleanupActivity(
        activity_id=act_id,
        kind=act_kind,
        title=clean_title,
        year=act_year,
        media_type=task.media_type,
        poster=task.poster,
        item_count=1,
        counted_item_keys=[item_key],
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
    return act.model_copy(update={"summary": _activity_summary(act)})


class CleanupExecutor:
    """统一清理任务持久化与五步执行器，可供后续清理流程直接调用。"""

    def __init__(
        self,
        *,
        downloader_bridge: DownloaderBridge,
        get_history_fn: Callable[[int], Any] = get_transfer_history,
        transfer_history_factory: Callable[[], TransferHistoryOper] = TransferHistoryOper,
        download_history_factory: Callable[[], DownloadHistoryOper] = DownloadHistoryOper,
        save_tasks: Callable[[list[dict[str, Any]]], None] = lambda _: None,
        save_processed_events: Callable[[list[str]], None] = lambda _: None,
        save_state_log: Callable[[dict[str, Any]], None] = lambda _: None,
        clock: Callable[[], float] = time.time,
        retry_interval_seconds: float = RETRY_INTERVAL_SECONDS,
    ) -> None:
        self._downloaders, self._get_history_fn = downloader_bridge, get_history_fn
        self._transfer_history_factory, self._download_history_factory = transfer_history_factory, download_history_factory
        self._save_tasks, self._save_processed_events, self._save_state_log = save_tasks, save_processed_events, save_state_log
        self._clock, self._retry_interval = clock, max(1.0, float(retry_interval_seconds))
        self._lock = threading.RLock()
        self._task_commit_lock = threading.Lock()
        self._protected_tags: list[str] = list(DEFAULT_PROTECTED_TAGS)
        self._protected_tags_folded: frozenset[str] = frozenset(t.casefold() for t in DEFAULT_PROTECTED_TAGS)
        self._tasks: dict[str, CleanupTask] = {}
        self._processed_order: deque[str] = deque(maxlen=_MAX_PROCESSED_EVENTS)
        self._processed_set: set[str] = set()
        self._attention = AttentionStore(save_log=None, max_items=_MAX_LOG_ITEMS)
        self._recent: deque[RecentCleanupActivity] = deque(maxlen=_MAX_LOG_ITEMS)
        self._stats_since: float = float(clock())
        self._stats_loaded: bool = False
        self._stats_total_freed: int = 0
        self._stats_total_cleaned: int = 0
        self._stats_daily: dict[str, dict[str, Any]] = {}
        self._stats_seen_added: deque[str] = deque(maxlen=_STATS_MAX_SEEN_EVENTS)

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
            self._protected_tags, self._protected_tags_folded = cleaned, frozenset(t.casefold() for t in cleaned)

    def load_persisted(self, *, raw_tasks: Any = None, raw_processed_events: Any = None, raw_state_log: Any = None) -> None:
        def _valid(cls: Any, items: Any) -> list[Any]:
            out = []
            for item in items if isinstance(items, list) else ():
                if isinstance(item, dict):
                    try:
                        out.append(cls.model_validate(item))
                    except Exception:  # noqa: BLE001
                        continue
            return out

        order: deque[str] = deque(maxlen=_MAX_PROCESSED_EVENTS)
        pset: set[str] = set()
        for key in (raw_processed_events[-_MAX_PROCESSED_EVENTS:] if isinstance(raw_processed_events, list) else ()):
            if isinstance(key, str) and key and key not in pset:
                order.append(key)
                pset.add(key)
        log = raw_state_log if isinstance(raw_state_log, dict) else {}
        now = float(self._clock())
        raw_stats = log.get("stats") if isinstance(log.get("stats"), dict) else None
        raw_since = raw_stats.get("since") if raw_stats else None
        if raw_stats is not None and isinstance(raw_since, (int, float)) and not isinstance(raw_since, bool) and raw_since > 0:
            stats_loaded = True
            stats_since = float(raw_since)
            total_freed = max(0, parse_optional_int(raw_stats.get("total_freed_bytes")) or 0)
            total_cleaned = max(0, parse_optional_int(raw_stats.get("total_cleaned_count")) or 0)
            keep_days = _recent_day_keys(now, _STATS_RETENTION_DAYS)
            daily: dict[str, dict[str, Any]] = {}
            for day, entry in (raw_stats.get("daily") or {}).items() if isinstance(raw_stats.get("daily"), dict) else ():
                if isinstance(day, str) and day in keep_days and isinstance(entry, dict):
                    keys = list(dict.fromkeys(str(k) for k in (entry.get("added_keys") or ()) if isinstance(k, str) and k))
                    daily[day] = {
                        "freed_bytes": max(0, parse_optional_int(entry.get("freed_bytes")) or 0),
                        "cleaned_count": max(0, parse_optional_int(entry.get("cleaned_count")) or 0),
                        "added_keys": keys,
                        "added_extra": max(0, parse_optional_int(entry.get("added_extra")) or 0),
                    }
            seen_added = deque(
                [str(e) for e in (raw_stats.get("seen_added_events") or ()) if isinstance(e, str) and e][-_STATS_MAX_SEEN_EVENTS:],
                maxlen=_STATS_MAX_SEEN_EVENTS,
            )
        else:
            # 升级前已有动态不回填，since 记为开始统计的时间。
            stats_loaded = False
            stats_since = now
            total_freed = total_cleaned = 0
            daily = {}
            seen_added = deque(maxlen=_STATS_MAX_SEEN_EVENTS)
        with self._task_commit_lock, self._lock:
            self._tasks = {t.task_id: t for t in _valid(CleanupTask, raw_tasks)}
            self._processed_order, self._processed_set = order, pset
            self._attention.load(log)
            self._recent = deque(_valid(RecentCleanupActivity, log.get("recent_activities"))[-_MAX_LOG_ITEMS:], maxlen=_MAX_LOG_ITEMS)
            self._stats_loaded = stats_loaded
            self._stats_since = stats_since
            self._stats_total_freed = total_freed
            self._stats_total_cleaned = total_cleaned
            self._stats_daily = daily
            self._stats_seen_added = seen_added

    def is_task_active(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._tasks

    def is_event_known(self, event_key: str) -> bool:
        with self._lock:
            return bool(event_key) and (event_key in self._processed_set or any(t.event_key == event_key for t in self._tasks.values()))

    def due_task_ids(self, *, kinds: Optional[frozenset[str]] = None) -> list[str]:
        now = self._clock()
        cloud_kinds = {"cloud_delete", "cloud_strm_delete"}
        with self._lock:
            # 删网盘与反向清 STRM 先于本地清理执行，按尝试次数少者优先，跳过仅手动重试项。
            return [
                t.task_id for t in sorted(
                    self._tasks.values(),
                    key=lambda x: (0 if x.kind in cloud_kinds else 1, x.attempts if x.kind in cloud_kinds else 0, x.created_at),
                )
                if not t.manual_retry_only and t.retry_after <= now and (kinds is None or t.kind in kinds)
            ]

    def get_task(self, task_id: str) -> Optional[CleanupTask]:
        with self._lock:
            return t.model_copy(deep=True) if (t := self._tasks.get(task_id)) is not None else None

    def next_wait_seconds(self, *, kinds: Optional[frozenset[str]] = None) -> Optional[float]:
        now = self._clock()
        with self._lock:
            return min(
                (max(0.0, t.retry_after - now) for t in self._tasks.values() if not t.manual_retry_only and (kinds is None or t.kind in kinds)),
                default=None,
            )

    def has_tasks(self, *, kinds: Optional[frozenset[str]] = None, auto_only: bool = False) -> bool:
        with self._lock:
            return any((not auto_only or not t.manual_retry_only) and (kinds is None or t.kind in kinds) for t in self._tasks.values())

    def snapshot_state(self) -> tuple[list[CleanupTask], list[AttentionItem], list[RecentCleanupActivity]]:
        with self._lock:
            tasks = sorted((t.model_copy(deep=True) for t in self._tasks.values()), key=lambda t: t.created_at)
            merged = self._attention.snapshot_map()
            grouped: dict[Any, list[CleanupTask]] = {}
            for t in tasks:
                if t.last_reason:
                    gk = _attention_group_key(t)
                    grouped.setdefault((gk, t.last_reason) if gk else ("id", t.task_id), []).append(t)
            for group in grouped.values():
                head = group[0]
                distinct = _distinct_task_items(group)
                reason = head.last_reason or ""
                if gk := _attention_group_key(head):
                    merged.pop(build_attention_notice_id(gk, reason, fallback_id=head.task_id), None)
                clean_title, att_year = (
                    split_title_year(distinct[0].title, head.year) if len(distinct) == 1 else (_group_title(distinct), None)
                )
                merged[f"task:{head.task_id}"] = AttentionItem(
                    item_id=f"task:{head.task_id}", title=clean_title,
                    year=att_year,
                    category=head.last_category,
                    reason=reason, location=head.last_location or head.part_path or head.history_src,
                    size=(head.last_size if head.last_size is not None else head.part_size) if len(distinct) == 1 else None,
                    retryable=True, created_at=head.created_at,
                )
            return tasks, sorted(merged.values(), key=lambda a: a.created_at, reverse=True), list(reversed([a.model_copy(deep=True) for a in self._recent]))

    def _prune_stats_locked(self, now: float) -> None:
        keep_days = _recent_day_keys(now, _STATS_RETENTION_DAYS)
        for day in [d for d in self._stats_daily if d not in keep_days]:
            self._stats_daily.pop(day, None)

    def _day_bucket_locked(self, day: str) -> dict[str, Any]:
        return self._stats_daily.setdefault(day, {"freed_bytes": 0, "cleaned_count": 0, "added_keys": [], "added_extra": 0})

    def ensure_stats_since_persisted(self) -> None:
        """首次启用或升级后尚无统计记录时落盘初始 since 时间，避免重启漂移。"""
        with self._lock:
            if self._stats_loaded:
                return
            self._stats_loaded = True
        self._persist_log()

    def record_added_titles(self, *, event_id: str, title_keys: Sequence[str], extra_count: int = 0) -> None:
        """按天记录新入库部数（一季算一部，同片去重），只保留最近 30 天。"""
        cleaned_keys = [k for k in title_keys if k]
        extra_inc = max(0, int(extra_count))
        if not cleaned_keys and extra_inc <= 0:
            return
        with self._lock:
            if event_id and event_id in self._stats_seen_added:
                return
            now = float(self._clock())
            self._prune_stats_locked(now)
            bucket = self._day_bucket_locked(_day_key(now))
            existing_set = set(bucket["added_keys"])
            for k in cleaned_keys:
                if k not in existing_set:
                    bucket["added_keys"].append(k)
                    existing_set.add(k)
            bucket["added_extra"] += extra_inc
            if event_id:
                self._stats_seen_added.append(event_id)
            self._stats_loaded = True
        self._persist_log()

    def get_stats(self) -> CirvelStatsStatus:
        """汇总近 7 天入库部数、释放字节数与清理次数，以及累计值与开始统计时间。"""
        with self._lock:
            now = float(self._clock())
            week_days = _recent_day_keys(now, _STATS_WINDOW_DAYS)
            seen_keys: set[str] = set()
            week_extra = week_freed = week_cleaned = 0
            for day, bucket in self._stats_daily.items():
                if day in week_days:
                    seen_keys.update(bucket["added_keys"])
                    week_extra += bucket["added_extra"]
                    week_freed += bucket["freed_bytes"]
                    week_cleaned += bucket["cleaned_count"]
            return CirvelStatsStatus(
                week_added_titles=len(seen_keys) + week_extra,
                week_freed_bytes=week_freed,
                week_cleaned_count=week_cleaned,
                total_freed_bytes=self._stats_total_freed,
                total_cleaned_count=self._stats_total_cleaned,
                since=self._stats_since,
            )

    def _persist_log(self) -> None:
        with self._lock:
            self._prune_stats_locked(float(self._clock()))
            payload = {
                "attention_items": self._attention.dump_items(),
                "recent_activities": [a.model_dump(mode="json") for a in self._recent],
                "stats": {
                    "since": self._stats_since,
                    "total_freed_bytes": self._stats_total_freed,
                    "total_cleaned_count": self._stats_total_cleaned,
                    "daily": {k: dict(v, added_keys=list(v["added_keys"])) for k, v in self._stats_daily.items()},
                    "seen_added_events": list(self._stats_seen_added),
                },
            }
        try:
            self._save_state_log(payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 保存联动清理提示记录失败：{exc}")

    def add_attention(self, *, item_id: str, title: str, reason: str, category: AttentionCategory = "manual_check", year: Optional[int] = None, location: Optional[str] = None, size: Optional[int] = None, retryable: bool = False) -> None:
        clean_title, att_year = split_title_year(title, year)
        self._attention.add(
            AttentionItem(
                item_id=item_id, title=clean_title, year=att_year, category=category, reason=reason,
                location=location, size=size, retryable=retryable, created_at=self._clock(),
            )
        )
        self._persist_log()

    def clear_attention(self, *item_ids: str) -> None:
        if self._attention.clear(*item_ids):
            self._persist_log()

    def add_recent(self, activity: RecentCleanupActivity) -> bool:
        """按同一次删除合并写入最近动态（Plex 按 request_id，历史页按短时间内的同主种哈希，入库与故障按 event_id 去重），并按天累加统计。"""
        mergeable_req = activity.activity_id.startswith("req:")
        mergeable_hash = activity.activity_id.startswith("hash:")
        dedup_exact = activity.activity_id.startswith(("ingest:", "alert:"))
        with self._lock:
            if dedup_exact and any(item.activity_id == activity.activity_id for item in self._recent):
                return False
            existing: Optional[RecentCleanupActivity] = None
            kept: list[RecentCleanupActivity] = []
            for item in self._recent:
                same_id = item.activity_id == activity.activity_id
                if same_id and (mergeable_req or (mergeable_hash and abs(activity.completed_at - item.completed_at) <= _HIST_ACTIVITY_MERGE_WINDOW)):
                    existing = item
                else:
                    kept.append(item)
            final_act = _merge_activities(existing, activity) if existing is not None else activity
            kept.append(final_act)
            self._recent = deque(kept[-_MAX_LOG_ITEMS:], maxlen=_MAX_LOG_ITEMS)
            if final_act.kind in {"plex_delete", "history_source_cleanup", "cloud_delete", "release_local"}:
                prev_freed = existing.freed_bytes if existing is not None else 0
                freed_delta = max(0, final_act.freed_bytes - prev_freed)
                was_real = existing is not None and _is_effective_cleanup(existing)
                now_real = _is_effective_cleanup(final_act)
                cleaned_delta = 1 if (now_real and not was_real) else 0
                if freed_delta > 0 or cleaned_delta > 0:
                    now = float(self._clock())
                    self._prune_stats_locked(now)
                    bucket = self._day_bucket_locked(_day_key(now))
                    bucket["freed_bytes"] += freed_delta
                    bucket["cleaned_count"] += cleaned_delta
                    self._stats_total_freed += freed_delta
                    self._stats_total_cleaned += cleaned_delta
                    self._stats_loaded = True
        self._persist_log()
        return True

    def mark_event_processed(self, event_key: Optional[str]) -> None:
        if not event_key:
            return
        with self._lock:
            if event_key in self._processed_set:
                return
            payload = list(deque([*self._processed_order, event_key], maxlen=_MAX_PROCESSED_EVENTS))
        self._save_processed_events(payload)
        with self._lock:
            if event_key not in self._processed_set:
                if len(self._processed_order) == self._processed_order.maxlen:
                    self._processed_set.discard(self._processed_order.popleft())
                self._processed_order.append(event_key)
                self._processed_set.add(event_key)

    def _commit_tasks(self, mutate: Callable[[dict[str, CleanupTask]], bool]) -> bool:
        """存库与换表串行在同一把提交锁内，避免并发收任务与执行任务互相覆盖；落盘失败不改内存。"""
        with self._task_commit_lock:
            with self._lock:
                cand = dict(self._tasks)
            if not mutate(cand):
                return False
            self._save_tasks([t.model_dump(mode="json") for t in cand.values()])
            with self._lock:
                self._tasks = cand
            return True

    def accept_tasks(self, tasks: Sequence[CleanupTask]) -> None:
        if tasks:
            self._commit_tasks(lambda d: (d.update({t.task_id: t for t in tasks}), True)[1])

    def save_task(self, task: CleanupTask) -> bool:
        """仅更新仍在表中的任务，已忽略或已结束的任务绝不被旧副本写回。"""
        def _upd(d: dict[str, CleanupTask]) -> bool:
            if task.task_id not in d:
                return False
            d[task.task_id] = task
            return True
        return self._commit_tasks(_upd)

    def defer_task(
        self,
        task: CleanupTask,
        reason: str,
        *,
        category: AttentionCategory = "manual_check",
        retry_delay_seconds: Optional[float] = None,
        location: Optional[str] = None,
        size: Optional[int] = None,
        increment_attempts: bool = True,
        manual_retry_only: bool = False,
    ) -> bool:
        attempts = task.attempts + 1 if increment_attempts else task.attempts
        delay = retry_delay_seconds if retry_delay_seconds is not None else _RETRY_BACKOFF[min(max(0, attempts - 1), len(_RETRY_BACKOFF) - 1)]
        return self.save_task(task.model_copy(update={
            "last_category": category, "last_reason": reason,
            "last_location": location if location is not None else task.last_location,
            "last_size": size if size is not None else task.last_size,
            "attempts": attempts,
            "manual_retry_only": manual_retry_only,
            "retry_after": 0.0 if manual_retry_only else self._clock() + delay,
        }))

    def _remove_tasks(self, select: Callable[[dict[str, CleanupTask]], list[CleanupTask]]) -> list[CleanupTask]:
        """原子移除选中的待办任务，并在无剩余同事件子任务时标事件已处理。"""
        removed: list[CleanupTask] = []

        def _pop(d: dict[str, CleanupTask]) -> bool:
            removed.clear()
            victims = select(d)
            if not victims:
                return False
            victim_ids = {t.task_id for t in victims}
            for ek in dict.fromkeys(t.event_key for t in victims if t.event_key):
                if not any(t.event_key == ek and t.task_id not in victim_ids for t in d.values()):
                    self.mark_event_processed(ek)
            for vid in victim_ids:
                d.pop(vid, None)
            removed.extend(sorted(victims, key=lambda x: x.created_at))
            return True

        self._commit_tasks(_pop)
        return removed

    def cancel_tasks(self, predicate: Callable[[CleanupTask], bool]) -> list[CleanupTask]:
        return self._remove_tasks(lambda d: [t for t in d.values() if predicate(t)])

    def finish_task(self, task: CleanupTask, *, notice: Optional[AttentionItem] = None, activity: Optional[RecentCleanupActivity] = None) -> bool:
        def _pop(d: dict[str, CleanupTask]) -> bool:
            if task.task_id not in d:
                return False
            if task.event_key and not any(t.event_key == task.event_key and t.task_id != task.task_id for t in d.values()):
                self.mark_event_processed(task.event_key)
            d.pop(task.task_id, None)
            return True

        if not self._commit_tasks(_pop):
            return False
        if notice is not None:
            self.add_attention(item_id=notice.item_id, title=notice.title, reason=notice.reason, category=notice.category, year=notice.year, location=notice.location, size=notice.size, retryable=notice.retryable)
        if activity is not None:
            self.add_recent(activity)
        return True

    def retry_task_now(self, task_id: str) -> bool:
        """立即重试指定任务及其同组同原因的待处理任务。"""
        tid = task_id.strip().removeprefix("task:")
        if not tid:
            return False

        def _retry(d: dict[str, CleanupTask]) -> bool:
            if (target := d.get(tid)) is None:
                return False
            for t in list(d.values()):
                if _same_attention_group(t, target):
                    d[t.task_id] = t.model_copy(update={"retry_after": 0.0, "manual_retry_only": False})
            return True

        return self._commit_tasks(_retry)

    def ignore_task(self, task_id: str) -> bool:
        """忽略指定待处理任务（含同组同原因整组）或清除对应提示事项。"""
        raw = task_id.strip()
        if not raw:
            return False
        tid = raw.removeprefix("task:")
        removed = self._remove_tasks(lambda d: [t for t in d.values() if _same_attention_group(t, target)] if (target := d.get(tid)) is not None else [])
        if removed:
            notice_ids = {
                task_notice_id(t, t.last_reason)
                for t in removed
                if t.last_reason and _attention_group_key(t)
            }
            if notice_ids and self._attention.clear(*notice_ids):
                self._persist_log()
            return True
        if self._attention.ignore(raw):
            self._persist_log()
            return True
        return False

    def _delete_files(self, task: CleanupTask, *, role: Literal["source", "companion"], should_stop: Callable[[], bool]) -> Literal["ok", "paused", "invalid"]:
        for idx, entry in enumerate(task.files):
            if entry.role != role or entry.done:
                continue
            if should_stop() or not self.is_task_active(task.task_id):
                return "paused"
            try:
                st = os.lstat(entry.path)
            except (FileNotFoundError, NotADirectoryError):
                task.files[idx] = entry.model_copy(update={"done": True})
                if not self.save_task(task):
                    return "paused"
                continue
            except OSError as exc:
                logger.warning(f"Cirvel 检查待删文件「{entry.path}」失败：{exc}")
                self.defer_task(task, "读取待删本地文件失败，稍后会自动重试，请检查磁盘连接", category="disk_offline", location=entry.path)
                return "paused"
            if role == "source" and (not stat.S_ISREG(st.st_mode) or (has_valid_size(entry.size) and st.st_size != entry.size)):
                self.finish_task(task, notice=AttentionItem(item_id=f"invalid:{task.task_id}", title=task.title, year=task.year, category="manual_check", reason="源文件大小已变化，可能是重新下载过的文件，已取消本次清理，请手动核对", location=entry.path, size=st.st_size, retryable=False, created_at=self._clock()))
                return "invalid"
            actual_sz = st.st_size if stat.S_ISREG(st.st_mode) else entry.size
            freed_sz = st.st_size if (stat.S_ISREG(st.st_mode) and st.st_nlink <= 1) else 0
            if stat.S_ISREG(st.st_mode):
                try:
                    os.unlink(entry.path)
                except FileNotFoundError:
                    freed_sz = 0
                except OSError as exc:
                    logger.warning(f"Cirvel 删除本地文件「{entry.path}」失败：{exc}")
                    self.defer_task(task, "删除本地文件失败，源文件与整理记录已保留，稍后会自动重试，请检查文件权限", category="disk_offline", location=entry.path)
                    return "paused"
            task.files[idx] = entry.model_copy(update={"done": True, "size": actual_sz, "freed_size": freed_sz})
            if not self.save_task(task):
                return "paused"
        return "ok"

    def execute_task(self, task: CleanupTask, *, batch_inventory: Optional[DownloaderInventory] = None, should_stop: Callable[[], bool] = lambda: False) -> bool:
        """按五步顺序执行已落盘任务，每步划掉并持久化，返回是否已结束。"""
        if (res := self._delete_files(task, role="source", should_stop=should_stop)) != "ok":
            return res == "invalid"

        for idx, entry in enumerate(task.torrents):
            if entry.torrent_done:
                continue
            if should_stop() or not self.is_task_active(task.task_id):
                return False
            ref_hash = entry.raw_hash or entry.hash
            try:
                if entry.action == "keep":
                    ok = True if not entry.unwanted_file_ids else self._downloaders.set_files_unwanted(entry.downloader, ref_hash, entry.unwanted_file_ids)
                    if not ok:
                        if self._downloaders.torrent_exists(entry.downloader, ref_hash) is False:
                            if batch_inventory is not None:
                                batch_inventory.mark_removed(entry.downloader, entry.hash)
                        else:
                            self.defer_task(task, f"在下载器「{entry.downloader}」里取消已删文件勾选失败，稍后会自动重试，请检查下载器连接", category="downloader_offline")
                            return False
                    elif entry.unwanted_file_ids and batch_inventory is not None:
                        batch_inventory.mark_files_unwanted(entry.downloader, entry.hash, entry.unwanted_file_ids)
                    task.torrents[idx] = entry.model_copy(update={"torrent_done": True, "rmdir_done": True})
                else:
                    if not self._downloaders.remove_torrent_keep_data(entry.downloader, ref_hash):
                        if self._downloaders.torrent_exists(entry.downloader, ref_hash) is not False:
                            self.defer_task(task, f"从下载器「{entry.downloader}」移除种子失败，稍后会自动重试，请检查下载器连接", category="downloader_offline")
                            return False
                    if batch_inventory is not None:
                        batch_inventory.mark_removed(entry.downloader, entry.hash)
                    task.torrents[idx] = entry.model_copy(update={"torrent_done": True})
            except DownloaderQueryError as exc:
                if self._downloaders.torrent_exists(entry.downloader, ref_hash) is False:
                    if batch_inventory is not None:
                        batch_inventory.mark_removed(entry.downloader, entry.hash)
                    task.torrents[idx] = entry.model_copy(update={"torrent_done": True, "rmdir_done": entry.action == "keep"})
                else:
                    self.defer_task(task, str(exc), category="downloader_offline")
                    return False
            if not self.save_task(task):
                return False

        if self._delete_files(task, role="companion", should_stop=should_stop) != "ok":
            return False
        removed_dirs: list[str] = []
        for idx, entry in enumerate(task.torrents):
            if entry.action == "remove" and not entry.rmdir_done:
                if should_stop() or not self.is_task_active(task.task_id):
                    return False
                removed_dirs.extend(rmdir_empty_torrent_dirs(entry.torrent_file_paths, entry.cleanup_stop_dir or entry.save_path))
                task.torrents[idx] = entry.model_copy(update={"rmdir_done": True})
                if not self.save_task(task):
                    return False
        if not task.torrents and task.source_cleanup_stop_dir:
            if should_stop() or not self.is_task_active(task.task_id):
                return False
            removed_dirs.extend(rmdir_empty_torrent_dirs([f.path for f in task.files if f.role == "source"], task.source_cleanup_stop_dir))

        deleted_hids: list[int] = []
        h_oper, d_oper = self._transfer_history_factory(), self._download_history_factory()
        for idx, h in enumerate(task.histories):
            if h.done:
                deleted_hids.append(h.history_id)
                continue
            if should_stop() or not self.is_task_active(task.task_id):
                return False
            try:
                if (current := self._get_history_fn(h.history_id)) is not None:
                    if not history_matches(current, h):
                        self.finish_task(task, activity=build_task_activity(
                            task, now=self._clock(), kept_notes=["整理记录已发生变动（可能已重新下载并整理），已取消本次自动清理，无需处理"],
                        ))
                        return True
                    h_oper.delete(h.history_id)
                for fp in dict.fromkeys(p for p in ([h.src] + ([f.path for f in task.files if f.role == "source"] if idx == 0 else [])) if p):
                    d_oper.delete_file_by_fullpath(FileURI(storage="local", path=fp).uri)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 清理整理记录 {h.history_id} 失败：{exc}")
                self.defer_task(task, "清理整理记录失败，稍后会自动重试，请检查 MoviePilot 数据库状态", category="manual_check", location=h.src)
                return False
            task.histories[idx] = h.model_copy(update={"done": True})
            deleted_hids.append(h.history_id)
            if not self.save_task(task):
                return False

        deleted_files = [CleanupFileRecord(name=PurePosixPath(f.path).name or f.path, path=f.path, size=f.size, freed_size=f.freed_size) for f in task.files]
        rem_t = [CleanupTorrentRecord(name=t.name or t.hash, downloader=t.downloader, hash=t.hash) for t in task.torrents if t.action == "remove"]
        kept_t = [CleanupTorrentRecord(name=t.name or t.hash, downloader=t.downloader, hash=t.hash, reason=_kept_torrent_reason(t.remaining_videos)) for t in task.torrents if t.action == "keep"]
        notes = [f"下载器（{'、'.join(task.offline_downloaders)}）当前离线，那里的辅种未处理"] if task.offline_downloaders else []
        activity = build_task_activity(
            task, now=self._clock(), deleted_files=deleted_files, removed_torrents=rem_t,
            kept_torrents=kept_t, kept_notes=notes, removed_dirs=removed_dirs, deleted_history_ids=deleted_hids,
        )
        if task.post_exec_defer:
            if not self.is_task_active(task.task_id):
                return False
            self.add_recent(activity)
            d = task.post_exec_defer
            self.defer_task(
                task.model_copy(update={"phase": "waiting", "files": [], "torrents": [], "histories": [], "offline_downloaders": [], "post_exec_defer": None}),
                str(d["reason"]), category=d.get("category") or "manual_check", retry_delay_seconds=d.get("delay"), location=d.get("location"), size=d.get("size"),
            )
        else:
            self.finish_task(task, activity=activity)
        return True
