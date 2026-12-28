"""
Cirvel 插件统一状态存储与通用工具。

PluginData 仅保留 runtime_state 与 activity_log 两个键。
"""

from __future__ import annotations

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
from urllib.parse import urlsplit

from pydantic import BaseModel

from app.sdk.config import settings as host_settings
from app.sdk.logging import logger
from app.sdk.string import StringUtils

from .schemas import (
    AttentionItem,
    CirvelConnectionStatus,
    CirvelStatsStatus,
    MediaTypeKind,
    PendingJob,
    PendingJobKind,
    RecentCleanupActivity,
    SubscribeBackfillActivity,
)

DATA_KEY_RUNTIME_STATE = "runtime_state"
DATA_KEY_ACTIVITY_LOG = "activity_log"
DEFAULT_PROTECTED_TAGS: tuple[str, ...] = ("H&R",)
DEFAULT_RELEASE_MIN_DAYS = 7
MAX_SEEN_HOOKS = 512
MAX_LOG_ITEMS = 100
MAX_ATTENTION_ITEMS = 100
MAX_RETRY_UNITS = 2000
STATS_WINDOW_DAYS = 7
STATS_RETENTION_DAYS = 30
_HIST_MERGE_WIN = 300.0
_VLIB_PREFIX = "/cirvel/vlib"
_TAG_SPLIT_RE = re.compile(r"[,，;；\r\n]+")
_TRAILING_YEAR_RE = re.compile(r"\s*[\(（](\d{4})[\)）]\s*$")
_UNMATCHED_NOTE_RE = re.compile(r"^(?:共 (\d+) 个文件)?没有找到对应的整理记录，未改动源文件和种子$")
SEASON_DIR_RE = re.compile(r"^(?:season\s*\d+|s\d{1,2}|specials|sps|特别篇|第\s*\d+\s*季)$", re.IGNORECASE)
EPISODE_FILE_RE = re.compile(r"(?:^|[\s._\-\(\[])S\d{1,2}\s*E\d{1,3}(?:$|[\s._\-\)\]])|第\s*\d+\s*集", re.IGNORECASE)


def normalize_host(host: str) -> str:
    if not (c := (host or "").strip()):
        return ""
    if not c.startswith(("http://", "https://")):
        c = f"http://{c}"
    try:
        p = urlsplit(c)
        port = p.port
    except ValueError:
        return ""
    if p.scheme.lower() not in {"http", "https"} or not p.hostname:
        return ""
    if port is not None and not (0 < port <= 65535):
        return ""
    h = f"[{p.hostname}]" if ":" in p.hostname else p.hostname
    return f"{p.scheme.lower()}://{h}{f':{port}' if port is not None else ''}"


def normalize_posix_path(path: str) -> str:
    raw = (path or "").strip().replace("\\", "/")
    if not raw:
        return ""
    return PurePosixPath("/" + raw.lstrip("/")).as_posix() if raw.startswith("/") else PurePosixPath(raw).as_posix()


def parent_dir(path: str) -> str:
    n = normalize_posix_path(path)
    return "" if not n or n == "/" else normalize_posix_path(PurePosixPath(n).parent.as_posix())


def path_parts(path: str) -> tuple[str, ...]:
    n = normalize_posix_path(path)
    return tuple(s for s in PurePosixPath(n).parts if s and s != "/") if n else ()


def is_vlib_path(path: str) -> bool:
    n = normalize_posix_path(path)
    return n == _VLIB_PREFIX or n.startswith(f"{_VLIB_PREFIX}/")


def fold_name(name: str) -> str:
    return name.casefold() if name.isascii() else unicodedata.normalize("NFC", name).casefold()


def fold_parts(parts: Sequence[str]) -> tuple[str, ...]:
    return tuple(fold_name(s) for s in parts)


def file_folder_tail(segs: Sequence[str]) -> tuple[str, ...]:
    """提取文件父目录尾部用于比对：剧集季目录取末两级（剧名/季目录），其余取末一级。"""
    if len(segs) >= 3 and SEASON_DIR_RE.match(segs[-2]):
        return fold_parts(segs[-3:-1])
    return fold_parts(segs[-2:-1]) if len(segs) >= 2 else ()


def is_relative_to(path: str, ancestor: str, *, strict: bool = False) -> bool:
    p, a = normalize_posix_path(path), normalize_posix_path(ancestor)
    if not p or not a or (strict and p == a):
        return False
    return p.startswith("/") if a == "/" else (p == a or p.startswith(a + "/"))


def as_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="python")
    return value if isinstance(value, Mapping) else {}


def parse_optional_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    head = str(value).strip().split(".", 1)[0]
    return StringUtils.str_int(head) if head.isdigit() else None


def parse_positive_int(value: Any) -> Optional[int]:
    val = parse_optional_int(value)
    return val if val is not None and val > 0 else None


def split_title_year(raw_title: str, explicit_year: Optional[int] = None) -> tuple[str, Optional[int]]:
    text, year = (raw_title or "").strip(), explicit_year
    if (m := _TRAILING_YEAR_RE.search(text)) and 1800 <= (p := int(m.group(1))) <= 2100:
        if stripped := text[: m.start()].strip():
            return stripped, (p if year is None else year)
    return text, year


def format_size(size: Optional[int]) -> str:
    if size is None or size < 0:
        return "未知大小"
    if size < 1024:
        return f"{int(size)} B"
    val = float(int(size))
    for i, u in enumerate(("KB", "MB", "GB", "TB", "PB")):
        val /= 1024.0
        r = round(val, 1)
        if r < 1024.0 or i == 4:
            return f"{int(r) if r.is_integer() else f'{r:.1f}'} {u}"
    return "0 B"


def format_season_label(season: Optional[int]) -> Optional[str]:
    if season is None or isinstance(season, bool) or season < 0:
        return None
    return "特别篇" if season == 0 else f"第 {season} 季"


def format_episode_ranges(episodes: Sequence[int]) -> str:
    nums = sorted({int(e) for e in episodes if isinstance(e, int) and not isinstance(e, bool) and e > 0})
    if not nums:
        return ""
    ranges, s, prev = [], nums[0], nums[0]
    for e in nums[1:]:
        if e == prev + 1:
            prev = e
        else:
            ranges.append(f"{s}" if s == prev else f"{s} 至 {prev}")
            s = prev = e
    ranges.append(f"{s}" if s == prev else f"{s} 至 {prev}")
    return f"已有第 {'、'.join(ranges)} 集，不再重复下载"


def parse_protected_tags(raw: Any) -> list[str]:
    if raw is None:
        return list(DEFAULT_PROTECTED_TAGS)
    if isinstance(raw, (list, tuple, set)):
        seq = [str(x).strip() for x in raw]
    else:
        seq = [p.strip() for p in _TAG_SPLIT_RE.split(str(raw))]
    seen: set[str] = set()
    out: list[str] = []
    for x in seq:
        if x and (k := x.casefold()) not in seen:
            seen.add(k)
            out.append(x)
    return out


def is_local_storage(storage: Optional[str]) -> bool:
    s = str(storage or "").strip()
    return not s or s == "local"


def record_media_type(raw_type: Any) -> Optional[MediaTypeKind]:
    c = str(raw_type or "").strip().lower()
    if c in {"电影", "movie"}:
        return "movie"
    if c in {"电视剧", "show", "tv", "episode"}:
        return "tv"
    return None


def parse_plex_guids(raw_guids: Any) -> tuple[Optional[int], Optional[str], Optional[str]]:
    tmdb_id, imdb_id, tvdb_id = None, None, None
    if not isinstance(raw_guids, Sequence) or isinstance(raw_guids, (str, bytes)):
        return tmdb_id, imdb_id, tvdb_id
    for e in raw_guids:
        raw = e.get("id") if isinstance(e, Mapping) else (e if isinstance(e, str) else "")
        if not isinstance(raw, str):
            continue
        c, low = raw.strip(), raw.strip().lower()
        if low.startswith("tmdb://") and (v := c[7:].strip()).isdigit() and int(v) > 0:
            tmdb_id = int(v)
        elif low.startswith("imdb://") and (v := c[7:].strip()):
            imdb_id = v
        elif low.startswith("tvdb://") and (v := c[7:].strip()):
            tvdb_id = v
    return tmdb_id, imdb_id, tvdb_id


def extract_fileitem_meta(fileitem: Any) -> tuple[Optional[int], Optional[int], Optional[int]]:
    if not isinstance(fileitem, Mapping):
        return None, None, None
    sz = parse_optional_int(fileitem.get("size"))
    fid = fileitem.get("fileid")
    if isinstance(fid, str) and ":" in fid:
        d, _, i = fid.partition(":")
        return sz, parse_optional_int(d), parse_optional_int(i)
    return sz, None, None


def host_video_extensions() -> frozenset[str]:
    exts = []
    for x in (host_settings.RMT_MEDIAEXT or ()):
        if t := str(x or "").strip().lower():
            exts.append(t if t.startswith(".") else f".{t}")
    return frozenset(exts)


def is_video_path(path: str, video_exts: frozenset[str]) -> bool:
    s = PurePosixPath(normalize_posix_path(path)).suffix.lower()
    return bool(s and s in video_exts)


def is_strm_or_video(filename: str, video_exts: frozenset[str]) -> bool:
    low = filename.lower()
    return low.endswith(".strm") or PurePosixPath(low).suffix in video_exts


def strip_strm_suffix(name: str) -> str:
    return name[:-5] if name.lower().endswith(".strm") else name


def media_stem(filename: str, video_exts: frozenset[str]) -> str:
    name = strip_strm_suffix((filename or "").strip())
    return PurePosixPath(name).stem if PurePosixPath(name).suffix.lower() in video_exts else name


def has_valid_size(size: Optional[int]) -> bool:
    return size is not None and size > 0


def sizes_match(a: Optional[int], b: Optional[int]) -> bool:
    return not (has_valid_size(a) and has_valid_size(b)) or a == b


def parse_transfer_date(raw_date: Any) -> Optional[float]:
    if raw_date is None:
        return None
    if isinstance(raw_date, datetime):
        return raw_date.timestamp()
    try:
        return datetime.fromisoformat(str(raw_date).strip()).timestamp()
    except ValueError:
        return None


def is_record_newer_than(raw_date: Any, after_ts: Optional[float]) -> bool:
    if after_ts is None:
        return False
    ts = parse_transfer_date(raw_date)
    return ts is not None and ts > after_ts


def dir_tree_has_media(root_dir: str, video_exts: frozenset[str], *, on_error: bool = True) -> bool:
    try:
        return any(is_strm_or_video(f, video_exts) for _c, _d, files in os.walk(root_dir) for f in files)
    except OSError:
        return on_error


def _probe_dir(path: str) -> tuple[Literal["nonempty", "empty", "missing", "unreadable"], Optional[int]]:
    try:
        st = os.stat(path)
        if not stat.S_ISDIR(st.st_mode):
            return "unreadable", None
        with os.scandir(path) as it:
            return ("empty" if next(it, None) is None else "nonempty"), st.st_dev
    except (FileNotFoundError, NotADirectoryError):
        return "missing", None
    except OSError:
        return "unreadable", None


def check_path_gone(
    path: str, *, roots: Sequence[str] = (), allow_empty_root: bool = False, expected_dev: Optional[int] = None,
) -> Literal["present", "gone", "unreadable"]:
    if not (norm := normalize_posix_path(path)):
        return "unreadable"
    try:
        os.lstat(norm)
        return "present"
    except (FileNotFoundError, NotADirectoryError):
        pass
    except OSError:
        return "unreadable"
    matched = [r for raw in roots if (r := normalize_posix_path(raw)) and r != "/" and is_relative_to(norm, r, strict=True)]
    if matched:
        state, dev = _probe_dir(max(matched, key=lambda r: len(path_parts(r))))
        if state == "nonempty":
            return "gone"
        if state == "empty" and (allow_empty_root or (expected_dev is not None and dev == expected_dev)):
            return "gone"
        return "unreadable"
    cur, first_dev = PurePosixPath(norm).parent, None
    while (cs := cur.as_posix()) and cs != "/":
        state, dev = _probe_dir(cs)
        if state == "nonempty" or (state == "empty" and allow_empty_root):
            return "gone"
        if state == "empty" and first_dev is None:
            first_dev = dev
        elif state == "unreadable":
            return "unreadable"
        if cur.parent == cur:
            break
        cur = cur.parent
    return "gone" if (first_dev is not None and expected_dev is not None and first_dev == expected_dev) else "unreadable"


def rmdir_empty_dirs(file_paths: Sequence[str], stop_dir: str) -> list[str]:
    if not (ns := normalize_posix_path(stop_dir)):
        return []
    stop_p, cands = PurePosixPath(ns), set()
    for fp in file_paths:
        if nfp := normalize_posix_path(fp):
            cur = PurePosixPath(nfp).parent
            while cur != stop_p and cur.is_relative_to(stop_p):
                cands.add(cur.as_posix())
                if cur.parent == cur:
                    break
                cur = cur.parent
    removed = []
    for d in sorted(cands, key=lambda x: (-len(PurePosixPath(x).parts), x)):
        try:
            st = os.lstat(d)
            if not stat.S_ISLNK(st.st_mode) and stat.S_ISDIR(st.st_mode):
                os.rmdir(d)
                removed.append(d)
        except OSError:
            continue
    return removed


def _day_key(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def _recent_days(now: float, days: int) -> set[str]:
    return {_day_key(now - i * 86400.0) for i in range(days)}


def activity_summary(act: RecentCleanupActivity) -> str:
    reasons = list(dict.fromkeys(t.reason for t in act.kept_torrents if t.reason))
    if act.kept_torrents and reasons:
        kept_txt = f"保留 {len(act.kept_torrents)} 个种子（{'，'.join(reasons)}）"
    elif act.kept_torrents:
        kept_txt = f"保留 {len(act.kept_torrents)} 个种子"
    else:
        kept_txt = ""
    lc = sum(1 for f in act.deleted_files if is_local_storage(f.storage))
    cc = len(act.deleted_files) - lc
    hist_txt = (
        f"清理 {act.deleted_history_count} 条整理记录"
        if act.deleted_history_count > 1
        else ("清理整理记录" if act.deleted_history_count == 1 else "")
    )
    parts = [
        p for p in (
            f"删除 {lc} 个本地文件" if lc else "",
            f"删除 {cc} 个网盘文件" if cc else "",
            f"移除 {len(act.removed_torrents)} 个种子" if act.removed_torrents else "",
            kept_txt,
            f"清理 {len(act.removed_dirs)} 个空文件夹" if act.removed_dirs else "",
            hist_txt,
            *act.kept_notes,
        )
        if p
    ]
    return "，".join(parts) if parts else "已完成核对，无需删除额外内容"


def _merge_activities(a: RecentCleanupActivity, b: RecentCleanupActivity) -> RecentCleanupActivity:
    files = {(f.storage, f.path): f for f in [*a.deleted_files, *b.deleted_files]}
    rem = {(t.downloader, t.hash or t.name): t for t in [*a.removed_torrents, *b.removed_torrents]}
    kept = {(t.downloader, t.hash or t.name): t for t in [*a.kept_torrents, *b.kept_torrents] if (t.downloader, t.hash or t.name) not in rem}
    hids = list(dict.fromkeys([*a.deleted_history_ids, *b.deleted_history_ids]))
    dirs = list(dict.fromkeys([*a.removed_dirs, *b.removed_dirs]))
    unmatched, notes = 0, []
    for n in (*a.kept_notes, *b.kept_notes):
        if m := _UNMATCHED_NOTE_RE.match(n):
            unmatched += int(m.group(1) or "1")
        elif n and n not in notes:
            notes.append(n)
    if unmatched:
        notes.append(
            "没有找到对应的整理记录，未改动源文件和种子"
            if unmatched == 1
            else f"共 {unmatched} 个文件没有找到对应的整理记录，未改动源文件和种子"
        )
    keys = list(dict.fromkeys([*a.counted_item_keys, *b.counted_item_keys]))
    merged = RecentCleanupActivity(
        activity_id=a.activity_id,
        kind="release_local" if "release_local" in {a.kind, b.kind} else a.kind,
        title=a.title or b.title,
        year=a.year if a.year is not None else b.year,
        media_type=a.media_type or b.media_type,
        poster=a.poster or b.poster,
        backdrop=a.backdrop or b.backdrop,
        item_count=len(keys) if (a.counted_item_keys and b.counted_item_keys) else a.item_count + b.item_count,
        counted_item_keys=keys,
        summary="",
        deleted_files=list(files.values()),
        removed_torrents=list(rem.values()),
        kept_torrents=list(kept.values()),
        kept_notes=notes,
        removed_dirs=dirs,
        deleted_history_count=len(hids),
        deleted_history_ids=hids,
        freed_bytes=sum(f.freed_size for f in files.values()),
        completed_at=max(a.completed_at, b.completed_at),
    )
    return merged.model_copy(update={"summary": activity_summary(merged)})


def _default_release_state() -> dict[str, Any]:
    return {
        "confirmed": False,
        "confirmed_min_days": None,
        "kept_unit_keys": [],
        "small_confirms": {},
        "scan_cursor": None,
        "retry_units": {},
        "last_full_reset_at": 0.0,
    }


class StateStore:
    """统一管理 PluginData 的两个键：runtime_state 与 activity_log。"""

    def __init__(self, *, get_data: Callable[[str], Any], save_data: Callable[[str, Any], None], clock: Callable[[], float] = time.time) -> None:
        self._get_data = get_data
        self._save_data = save_data
        self._clock = clock
        self._lock = threading.RLock()
        self._conn: dict[str, Any] = {"last_message_at": None, "last_server_uuid": None, "last_server_name": None}
        self._seen_hooks: dict[tuple[str, str], None] = {}
        self._dl_roots: dict[str, list[str]] = {}
        self._keep_dirs: dict[str, dict[str, Any]] = {}
        self._jobs: dict[str, PendingJob] = {}
        self._att: dict[str, AttentionItem] = {}
        self._release: dict[str, Any] = _default_release_state()
        self._ignored_roots: set[str] = set()
        self._sub_done, self._last_conn_save = False, 0.0
        self._recent: deque[RecentCleanupActivity] = deque(maxlen=MAX_LOG_ITEMS)
        self._sub_acts: deque[SubscribeBackfillActivity] = deque(maxlen=MAX_LOG_ITEMS)
        self._stats_since = float(clock())
        self._stats_freed, self._stats_cleaned = 0, 0
        self._stats_daily: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _valid(cls: Any, items: Any) -> list[Any]:
        seq = items.values() if isinstance(items, dict) else (items if isinstance(items, list) else ())
        out = []
        for e in seq:
            if isinstance(e, dict):
                try:
                    out.append(cls.model_validate(e))
                except Exception:  # noqa: BLE001
                    continue
        return out

    def load(self) -> None:
        raw_rt = self._get_data(DATA_KEY_RUNTIME_STATE)
        raw_al = self._get_data(DATA_KEY_ACTIVITY_LOG)
        rt = raw_rt if isinstance(raw_rt, dict) else {}
        al = raw_al if isinstance(raw_al, dict) else {}
        now = float(self._clock())
        with self._lock:
            self._load_runtime_locked(rt)
            self._load_activity_locked(al, now)

    def _load_runtime_locked(self, rt: dict[str, Any]) -> None:
        c = rt.get("connection") if isinstance(rt.get("connection"), dict) else {}
        ts = c.get("last_message_at")
        self._conn = {
            "last_message_at": float(ts) if isinstance(ts, (int, float)) and not isinstance(ts, bool) else None,
            "last_server_uuid": c["last_server_uuid"] if isinstance(c.get("last_server_uuid"), str) else None,
            "last_server_name": c["last_server_name"] if isinstance(c.get("last_server_name"), str) else None,
        }
        self._seen_hooks = {
            (p[0], p[1]): None
            for p in (rt.get("seen_hooks") or ())[-MAX_SEEN_HOOKS:]
            if isinstance(p, (list, tuple)) and len(p) == 2 and all(isinstance(x, str) and x for x in p)
        }
        raw_roots = rt.get("downloader_roots")
        self._dl_roots = (
            {
                dl: sorted({n for p in ps if isinstance(p, str) and (n := normalize_posix_path(p))})
                for dl, ps in raw_roots.items()
                if isinstance(dl, str) and isinstance(ps, list)
            }
            if isinstance(raw_roots, dict)
            else {}
        )
        self._keep_dirs = {
            md: {**e, "mp_dir": md}
            for e in (rt.get("keep_strm_dirs") or ())
            if isinstance(e, dict) and (md := normalize_posix_path(str(e.get("mp_dir") or "")))
        }
        self._jobs = {j.job_id: j for j in self._valid(PendingJob, rt.get("pending_jobs"))}
        self._att = {a.item_id: a for a in self._valid(AttentionItem, rt.get("attention_items"))}
        self._release = self._parse_release_state(rt.get("release_local"))
        self._sub_done = bool(rt.get("subscribe_backfill_done", False))
        self._ignored_roots = {
            n for r in (rt.get("ignored_unmatched_roots") or ())
            if isinstance(r, str) and (n := normalize_posix_path(r))
        }

    @staticmethod
    def _parse_release_state(src: Any) -> dict[str, Any]:
        rl = _default_release_state()
        if not isinstance(src, dict):
            return rl
        rl["confirmed"] = bool(src.get("confirmed", False))
        cmd = src.get("confirmed_min_days")
        rl["confirmed_min_days"] = int(cmd) if isinstance(cmd, int) and not isinstance(cmd, bool) and cmd >= 0 else None
        rl["kept_unit_keys"] = list(dict.fromkeys(str(k) for k in (src.get("kept_unit_keys") or ()) if isinstance(k, str) and k))
        if isinstance(src.get("small_confirms"), dict):
            rl["small_confirms"] = {str(k): v for k, v in src["small_confirms"].items() if isinstance(v, dict)}
        cur = src.get("scan_cursor")
        if isinstance(cur, dict) and isinstance(cur.get("date"), str) and isinstance(cur.get("id"), int):
            rl["scan_cursor"] = {"date": cur["date"], "id": int(cur["id"])}
        lfr = src.get("last_full_reset_at")
        if isinstance(lfr, (int, float)) and not isinstance(lfr, bool) and lfr >= 0:
            rl["last_full_reset_at"] = float(lfr)
        if isinstance(src.get("retry_units"), dict):
            ru: dict[str, dict[str, str]] = {}
            for k, v in src["retry_units"].items():
                if len(ru) >= MAX_RETRY_UNITS:
                    break
                if isinstance(v, dict) and isinstance(v.get("retry_at"), str):
                    entry = {"retry_at": v["retry_at"], "reason": str(v.get("reason") or "")}
                    if v.get("media_id"):
                        entry["media_id"] = str(v["media_id"])
                    if v.get("title"):
                        entry["title"] = str(v["title"])
                    ru[str(k)] = entry
            rl["retry_units"] = ru
        return rl

    def _load_activity_locked(self, al: dict[str, Any], now: float) -> None:
        self._recent = deque(self._valid(RecentCleanupActivity, al.get("recent_activities"))[-MAX_LOG_ITEMS:], maxlen=MAX_LOG_ITEMS)
        self._sub_acts = deque(self._valid(SubscribeBackfillActivity, al.get("subscribe_activities"))[-MAX_LOG_ITEMS:], maxlen=MAX_LOG_ITEMS)
        rs = al.get("stats") if isinstance(al.get("stats"), dict) else {}
        since = rs.get("since")
        self._stats_since = float(since) if isinstance(since, (int, float)) and not isinstance(since, bool) and since > 0 else now
        self._stats_freed = max(0, int(rs.get("total_freed_bytes") or 0))
        self._stats_cleaned = max(0, int(rs.get("total_cleaned_count") or 0))
        keep = _recent_days(now, STATS_RETENTION_DAYS)
        raw_daily = rs.get("daily")
        self._stats_daily = (
            {
                d: {
                    "freed_bytes": max(0, int(e.get("freed_bytes") or 0)),
                    "cleaned_count": max(0, int(e.get("cleaned_count") or 0)),
                    "added_keys": list(dict.fromkeys(str(k) for k in (e.get("added_keys") or ()) if isinstance(k, str) and k)),
                }
                for d, e in raw_daily.items()
                if isinstance(d, str) and d in keep and isinstance(e, dict)
            }
            if isinstance(raw_daily, dict)
            else {}
        )

    def _release_copy_locked(self) -> dict[str, Any]:
        return {
            **self._release,
            "kept_unit_keys": list(self._release["kept_unit_keys"]),
            "small_confirms": dict(self._release["small_confirms"]),
            "scan_cursor": dict(self._release["scan_cursor"]) if self._release["scan_cursor"] else None,
            "retry_units": {k: dict(v) for k, v in self._release["retry_units"].items()},
        }

    def save_runtime_state(self) -> None:
        with self._lock:
            payload = {
                "connection": dict(self._conn),
                "seen_hooks": [[u, e] for u, e in list(self._seen_hooks)[-MAX_SEEN_HOOKS:]],
                "downloader_roots": {k: list(v) for k, v in self._dl_roots.items()},
                "keep_strm_dirs": list(self._keep_dirs.values()),
                "pending_jobs": {k: v.model_dump(mode="json") for k, v in self._jobs.items()},
                "attention_items": {k: v.model_dump(mode="json") for k, v in self._att.items()},
                "release_local": self._release_copy_locked(),
                "ignored_unmatched_roots": sorted(self._ignored_roots),
                "subscribe_backfill_done": self._sub_done,
            }
        self._save_data(DATA_KEY_RUNTIME_STATE, payload)

    def save_activity_log(self) -> None:
        with self._lock:
            keep = _recent_days(float(self._clock()), STATS_RETENTION_DAYS)
            self._stats_daily = {d: v for d, v in self._stats_daily.items() if d in keep}
            payload = {
                "recent_activities": [a.model_dump(mode="json") for a in self._recent],
                "subscribe_activities": [a.model_dump(mode="json") for a in self._sub_acts],
                "stats": {
                    "since": self._stats_since,
                    "total_freed_bytes": self._stats_freed,
                    "total_cleaned_count": self._stats_cleaned,
                    "daily": {k: {**v, "added_keys": list(v["added_keys"])} for k, v in self._stats_daily.items()},
                },
            }
        try:
            self._save_data(DATA_KEY_ACTIVITY_LOG, payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 保存动态记录失败：{type(exc).__name__}")

    def get_connection(self, plugin_key: str) -> CirvelConnectionStatus:
        with self._lock:
            return CirvelConnectionStatus(
                connected=self._conn["last_message_at"] is not None,
                last_message_at=self._conn["last_message_at"],
                last_server_uuid=self._conn["last_server_uuid"],
                last_server_name=self._conn["last_server_name"],
                plugin_key=plugin_key,
            )

    def record_contact(self, server_uuid: Optional[str], server_name: Optional[str], *, force_persist: bool = False) -> None:
        now = float(self._clock())
        with self._lock:
            changed = (
                self._conn["last_message_at"] is None
                or (server_uuid and server_uuid != self._conn["last_server_uuid"])
                or (server_name and server_name != self._conn["last_server_name"])
            )
            self._conn["last_message_at"] = now
            if server_uuid:
                self._conn["last_server_uuid"] = server_uuid
            if server_name:
                self._conn["last_server_name"] = server_name
            should_save = force_persist or changed or (now - self._last_conn_save) >= 5.0
            if should_save:
                self._last_conn_save = now
        if should_save:
            try:
                self.save_runtime_state()
            except Exception:  # noqa: BLE001
                pass

    def _save_rt_after(self, fn: Callable[[], Any], *, ignore_error: bool = False) -> Any:
        with self._lock:
            res = fn()
        try:
            self.save_runtime_state()
        except Exception:  # noqa: BLE001
            if not ignore_error:
                raise
        return res

    def is_hook_seen(self, suid: str, eid: str) -> bool:
        with self._lock:
            return (suid, eid) in self._seen_hooks

    def mark_hook_seen(self, suid: str, eid: str) -> None:
        def _mut() -> None:
            self._seen_hooks[(suid, eid)] = None
            while len(self._seen_hooks) > MAX_SEEN_HOOKS:
                self._seen_hooks.pop(next(iter(self._seen_hooks)))
        self._save_rt_after(_mut)

    def record_downloader_roots(self, dl: str, roots: Sequence[str]) -> None:
        with self._lock:
            merged = sorted(set(self._dl_roots.get(dl) or ()) | {n for r in roots if (n := normalize_posix_path(r))})
            if self._dl_roots.get(dl) == merged and dl in self._dl_roots:
                return
            self._dl_roots[dl] = merged
        self._save_rt_after(lambda: None, ignore_error=True)

    def has_seen_downloader(self, dl: str) -> bool:
        with self._lock:
            return dl in self._dl_roots

    def downloader_roots_for(self, dl: str) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._dl_roots.get(dl) or ())

    def all_downloader_roots(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted({p for ps in self._dl_roots.values() for p in ps}))

    def list_keep_strm_dirs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(v) for v in self._keep_dirs.values()]

    def upsert_keep_strm_dir(self, mp_dir: str, entry: dict[str, Any]) -> None:
        self._save_rt_after(lambda: self._keep_dirs.__setitem__(normalize_posix_path(mp_dir), dict(entry)))

    def remove_keep_strm_dir(self, mp_dir: str) -> bool:
        with self._lock:
            removed = self._keep_dirs.pop(normalize_posix_path(mp_dir), None) is not None
        if removed:
            self.save_runtime_state()
        return removed

    def list_jobs(self, *, kinds: Optional[frozenset[PendingJobKind]] = None) -> list[PendingJob]:
        with self._lock:
            return sorted(
                (j.model_copy(deep=True) for j in self._jobs.values() if kinds is None or j.kind in kinds),
                key=lambda j: j.created_at,
            )

    def get_job(self, job_id: str) -> Optional[PendingJob]:
        with self._lock:
            j = self._jobs.get(job_id)
            return j.model_copy(deep=True) if j is not None else None

    def put_job(self, job: PendingJob, *, seen_hook: Optional[tuple[str, str]] = None) -> None:
        with self._lock:
            prev_job = self._jobs.get(job.job_id)
            prev_seen = dict(self._seen_hooks) if seen_hook else None
            self._jobs[job.job_id] = job.model_copy(deep=True)
            if seen_hook:
                self._seen_hooks[seen_hook] = None
                while len(self._seen_hooks) > MAX_SEEN_HOOKS:
                    self._seen_hooks.pop(next(iter(self._seen_hooks)))
            try:
                self.save_runtime_state()
            except Exception:
                if prev_job is None:
                    self._jobs.pop(job.job_id, None)
                else:
                    self._jobs[job.job_id] = prev_job
                if prev_seen is not None:
                    self._seen_hooks = prev_seen
                raise

    def remove_job(self, job_id: str) -> Optional[PendingJob]:
        with self._lock:
            job = self._jobs.pop(job_id, None)
        if job is not None:
            self.save_runtime_state()
        return job

    def retry_job_now(self, task_id: str) -> Optional[PendingJob]:
        tid = task_id.strip().removeprefix("task:")
        with self._lock:
            if (target := self._jobs.get(tid)) is None:
                return None
            for jid, j in list(self._jobs.items()):
                same_group = bool(target.group_key and j.group_key == target.group_key and j.last_reason == target.last_reason)
                if jid == tid or same_group:
                    self._jobs[jid] = j.model_copy(update={"retry_after": 0.0, "manual_retry_only": False})
            updated = self._jobs[tid].model_copy(deep=True)
        self.save_runtime_state()
        return updated

    def ignore_job_or_attention(self, task_id: str) -> bool:
        raw, tid, changed = task_id.strip(), task_id.strip().removeprefix("task:"), False
        with self._lock:
            if (target := self._jobs.get(tid)) is not None:
                matching = [
                    k for k, v in self._jobs.items()
                    if k == tid or (target.group_key and v.group_key == target.group_key and v.last_reason == target.last_reason)
                ]
                for jid in matching:
                    self._jobs.pop(jid, None)
                    changed = True
            changed = (self._att.pop(raw, None) is not None) or changed
            if raw.startswith("refresh_unmatched:") and (root := normalize_posix_path(raw.removeprefix("refresh_unmatched:"))):
                self._ignored_roots.add(root)
                changed = True
        if changed:
            self.save_runtime_state()
        return changed

    def add_attention(self, item: AttentionItem) -> None:
        def _mut() -> None:
            self._att[item.item_id] = item
            excess = max(0, len(self._att) - MAX_ATTENTION_ITEMS)
            for stale in sorted(self._att.values(), key=lambda x: x.created_at)[:excess]:
                self._att.pop(stale.item_id, None)
        self._save_rt_after(_mut)

    def clear_attention(self, *item_ids: str) -> bool:
        with self._lock:
            removed = any(self._att.pop(i, None) is not None for i in item_ids)
        if removed:
            self.save_runtime_state()
        return removed

    def get_attention(self, item_id: str) -> Optional[AttentionItem]:
        with self._lock:
            it = self._att.get(item_id.strip())
            return it.model_copy(deep=True) if it is not None else None

    def list_attention(self, *, prefix: Optional[str] = None, exclude_prefixes: Sequence[str] = ()) -> list[AttentionItem]:
        with self._lock:
            items = [
                a.model_copy(deep=True)
                for a in self._att.values()
                if (prefix is None or a.item_id.startswith(prefix))
                and not any(a.item_id.startswith(ep) for ep in exclude_prefixes)
            ]
            return sorted(items, key=lambda a: a.created_at, reverse=True)

    def get_release_state(self) -> dict[str, Any]:
        with self._lock:
            return self._release_copy_locked()

    def update_release_state(self, mutator: Callable[[dict[str, Any]], Any]) -> Any:
        return self._save_rt_after(lambda: mutator(self._release))

    def pop_release_retry_unit(self, key: str) -> bool:
        """仅当 retry_units 中实际存在该键时才移除并写盘，避免空删写放大。"""
        with self._lock:
            ru = self._release.get("retry_units")
            if not isinstance(ru, dict) or key not in ru:
                return False
            ru.pop(key, None)
        self.save_runtime_state()
        return True

    def is_root_ignored(self, root: str) -> bool:
        with self._lock:
            return normalize_posix_path(root) in self._ignored_roots

    def clear_ignored_root(self, root: str) -> None:
        with self._lock:
            if (n := normalize_posix_path(root)) not in self._ignored_roots:
                return
            self._ignored_roots.discard(n)
        self.save_runtime_state()

    def is_subscribe_backfill_done(self) -> bool:
        with self._lock:
            return self._sub_done

    def set_subscribe_backfill_done(self, done: bool) -> None:
        with self._lock:
            if self._sub_done == bool(done):
                return
            self._sub_done = bool(done)
        self.save_runtime_state()

    def _bucket_locked(self, now: float) -> dict[str, Any]:
        keep = _recent_days(now, STATS_RETENTION_DAYS)
        self._stats_daily = {d: v for d, v in self._stats_daily.items() if d in keep}
        return self._stats_daily.setdefault(_day_key(now), {"freed_bytes": 0, "cleaned_count": 0, "added_keys": []})

    def add_recent(self, activity: RecentCleanupActivity) -> bool:
        merge_req = activity.activity_id.startswith("req:")
        merge_win = activity.activity_id.startswith(("hash:", "win:"))
        with self._lock:
            if activity.activity_id.startswith(("ingest:", "alert:", "delcard:")) and any(
                i.activity_id == activity.activity_id for i in self._recent
            ):
                return False
            existing, kept = None, []
            for item in self._recent:
                same_id = item.activity_id == activity.activity_id
                in_win = merge_win and abs(activity.completed_at - item.completed_at) <= _HIST_MERGE_WIN
                if same_id and (merge_req or in_win):
                    existing = item
                else:
                    kept.append(item)
            final = _merge_activities(existing, activity) if existing is not None else activity
            kept.append(final)
            self._recent = deque(kept[-MAX_LOG_ITEMS:], maxlen=MAX_LOG_ITEMS)
            if final.kind in {"plex_delete", "history_source_cleanup", "cloud_delete", "release_local"}:
                fd = max(0, final.freed_bytes - (existing.freed_bytes if existing else 0))

                def _eff(a: RecentCleanupActivity) -> bool:
                    return bool(
                        a.deleted_files or a.removed_torrents or a.kept_torrents or a.removed_dirs
                        or a.deleted_history_count or any("已从 Plex 移除 STRM 版本" in n for n in a.kept_notes)
                    )

                cd = int(_eff(final) and not (existing and _eff(existing)))
                if fd or cd:
                    b = self._bucket_locked(float(self._clock()))
                    b["freed_bytes"] += fd
                    b["cleaned_count"] += cd
                    self._stats_freed += fd
                    self._stats_cleaned += cd
        self.save_activity_log()
        return True

    def list_recent(self) -> list[RecentCleanupActivity]:
        with self._lock:
            return list(reversed([a.model_copy(deep=True) for a in self._recent]))

    def add_subscribe_activity(self, activity: SubscribeBackfillActivity) -> None:
        with self._lock:
            self._sub_acts.append(activity)
        self.save_activity_log()

    def list_subscribe_activities(self) -> list[SubscribeBackfillActivity]:
        with self._lock:
            return list(reversed([a.model_copy(deep=True) for a in self._sub_acts]))

    def record_added_titles(self, title_keys: Sequence[str]) -> None:
        if not (keys := [k for k in title_keys if k]):
            return
        with self._lock:
            b = self._bucket_locked(float(self._clock()))
            b["added_keys"] = list(dict.fromkeys([*b["added_keys"], *keys]))
        self.save_activity_log()

    def get_stats(self) -> CirvelStatsStatus:
        with self._lock:
            wd = _recent_days(float(self._clock()), STATS_WINDOW_DAYS)
            wb = [b for d, b in self._stats_daily.items() if d in wd]
            return CirvelStatsStatus(
                week_added_titles=len({k for b in wb for k in b["added_keys"]}),
                week_freed_bytes=sum(b["freed_bytes"] for b in wb),
                week_cleaned_count=sum(b["cleaned_count"] for b in wb),
                total_freed_bytes=self._stats_freed,
                total_cleaned_count=self._stats_cleaned,
                since=self._stats_since,
            )
