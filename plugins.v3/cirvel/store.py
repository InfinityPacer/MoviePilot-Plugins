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
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any, Literal, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel

from app.schemas.types import MediaSource
from app.sdk.config import settings as host_settings
from app.sdk.logging import logger
from app.sdk.string import StringUtils

from .schemas import (
    AttentionCategory,
    AttentionItem,
    CirvelConnectionStatus,
    CirvelStatsStatus,
    MediaTypeKind,
    PendingJob,
    PendingJobKind,
    RecentCleanupActivity,
    ReleaseKeptItem,
    SubscribeBackfillActivity,
)

DATA_KEY_RUNTIME_STATE = "runtime_state"
DATA_KEY_ACTIVITY_LOG = "activity_log"
DEFAULT_PROTECTED_TAGS: tuple[str, ...] = ("H&R",)
DEFAULT_RELEASE_MIN_DAYS = 7
MAX_SEEN_HOOKS = 512
MAX_LOG_ITEMS = 100
MAX_ATTENTION_ITEMS = 100
STATS_WINDOW_DAYS = 7
STATS_RETENTION_DAYS = 30
_HIST_MERGE_WIN = 300.0
_VLIB_PREFIX = "/cirvel/vlib"
_TAG_SPLIT_RE = re.compile(r"[,，;；\r\n]+")
_COLLECTION_SPLIT_RE = re.compile(r"[\r\n,，]+")
_TRAILING_YEAR_RE = re.compile(r"\s*[\(（](\d{4})[\)）]\s*$")
_UNMATCHED_NOTE_RE = re.compile(r"^(?:共 (\d+) 个文件)?没有找到对应的整理记录，未改动(?:本地)?源文件和种子$")
_CLOUD_MISSING_NOTE_RE = re.compile(
    r"^(?:共 (\d+) 个文件)?在「(.+?)」目录「(.+?)」下未找到对应视频文件，"
    r"未改动网盘文件（请核对网盘目录对应）$"
)
_LEGACY_CLOUD_MISSING_NOTE = "网盘文件已不存在"
SEASON_DIR_RE = re.compile(
    r"^(?:season\s*\d+|s\d{1,3}|specials?|sps?|ova|oad|特别篇|第\s*[零一二三四五六七八九十百\d]+\s*季)$",
    re.IGNORECASE,
)
DISC_DIR_RE = re.compile(r"^(?:cd\s*\d+|dis[ck]\s*\d+|dvd\s*\d+|part\s*\d+)$", re.IGNORECASE)
EPISODE_FILE_RE = re.compile(r"(?:^|[\s._\-\(\[])S\d{1,2}\s*E\d{1,3}(?:$|[\s._\-\)\]])|第\s*\d+\s*集", re.IGNORECASE)
_WORK_AUX_SUBDIR_RE = re.compile(
    r"^(?:bdmv|stream|video_ts|extras?|featurettes?|behind\s+the\s+scenes|samples?)$",
    re.IGNORECASE,
)
_WORK_EXT_ID_RE = re.compile(
    r"\{(?:tmdb|imdb|tvdb)-[^}]+\}|\[(?:tmdbid|imdbid|tvdbid)[=-][^\]]+\]",
    re.IGNORECASE,
)
WORK_YEAR_WITH_TITLE_RE = re.compile(r"[.\s_\-\(\[（]((?:19|20)\d{2})(?:$|[.\s_\-\)\]）])")
_YEAR_RANGE_RE = re.compile(
    r"(?:^|[.\s_\-\(\[（])(?:19|20)\d{2}\s*[-_~～]\s*(?:19|20)\d{2}(?:$|[.\s_\-\)\]）])"
)
_PURE_YEAR_RE = re.compile(r"^(?:19|20)\d{2}$")
_CJK_RE = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_CATEGORY_CN_WORDS = (
    "合集",
    "系列",
    "电影",
    "剧集",
    "电视剧",
    "动漫",
    "番剧",
    "日番",
    "国漫",
    "动画",
    "纪录片",
    "综艺",
    "经典",
    "精选",
    "专题",
    "分类",
    "片单",
)
_CATEGORY_EN_RE = re.compile(
    r"\b(?:collections?|series|movies?|films?|tv\s*shows?|anime|antholog(?:y|ies)|box\s*sets?)\b",
    re.IGNORECASE,
)
RELEASE_GROUP_PREFIX_RE = re.compile(r"^(?:\[[^\]]+\]|【[^】]+】)\s*")
COMPANION_EXTS = frozenset(
    {
        ".nfo",
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".tbn",
        ".gif",
        ".bmp",
        ".srt",
        ".ass",
        ".ssa",
        ".sub",
        ".idx",
        ".vtt",
        ".sup",
        ".lrc",
        ".txt",
        ".xml",
        ".bif",
    }
)
COMPANION_NAMES = frozenset({".plexmatch", ".ds_store", "thumbs.db", "desktop.ini"})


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


def is_ascii_digits(value: str) -> bool:
    """仅接受纯 ASCII 数字串，避免 Unicode 上标/阿拉伯数字通过 str.isdigit()。"""
    return bool(value) and value.isascii() and value.isdigit()


def parse_optional_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    head = str(value).strip().split(".", 1)[0]
    return StringUtils.str_int(head) if is_ascii_digits(head) else None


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
    return f"订阅进度漏记了 Plex 已有的第 {'、'.join(ranges)} 集，已补标为已下载"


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


def normalize_skip_collections(raw: Any) -> list[str]:
    """清洗跳过合集名称列表，保持输入顺序并按大小写折叠去重。"""
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = [p.strip() for p in _COLLECTION_SPLIT_RE.split(raw)]
    elif isinstance(raw, (list, tuple, set)):
        parts = [str(x).strip() for x in raw if isinstance(x, str)]
    else:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for name in parts:
        if name and (key := fold_name(name)) not in seen:
            seen.add(key)
            out.append(name)
    return out


def normalize_media_source(raw: Any) -> Optional[str]:
    """将宿主 MediaSource 枚举或字符串归一化为标准来源名。"""
    if raw is None:
        return None
    val = str(raw.value if isinstance(raw, MediaSource) else raw).strip().lower()
    if val in {MediaSource.TMDB.value, "tmdb"}:
        return MediaSource.TMDB.value
    if val == MediaSource.IMDb.value:
        return MediaSource.IMDb.value
    if val in {MediaSource.TVDB.value, "thetvdb"}:
        return MediaSource.TVDB.value
    if val == MediaSource.Douban.value:
        return MediaSource.Douban.value
    return val or None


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


def parse_work_guids(raw_guids: Any) -> tuple[Optional[int], Optional[str], Optional[str], Optional[str]]:
    """提取 Plex/事件 GUID 中的 TMDB、IMDb、TVDB 与豆瓣编号。"""
    tmdb_id, imdb_id, tvdb_id, douban_id = None, None, None, None
    if not isinstance(raw_guids, Sequence) or isinstance(raw_guids, (str, bytes)):
        return tmdb_id, imdb_id, tvdb_id, douban_id
    for e in raw_guids:
        raw = e.get("id") if isinstance(e, Mapping) else (e if isinstance(e, str) else "")
        if not isinstance(raw, str):
            continue
        c, low = raw.strip(), raw.strip().lower()
        if low.startswith("tmdb://") and is_ascii_digits(v := c[7:].strip()) and int(v) > 0:
            tmdb_id = int(v)
        elif low.startswith("imdb://") and (v := c[7:].strip()):
            imdb_id = v
        elif low.startswith("tvdb://") and (v := c[7:].strip()):
            tvdb_id = v
        elif low.startswith("douban://") and (v := c[9:].strip()):
            douban_id = v
    return tmdb_id, imdb_id, tvdb_id, douban_id


def parse_plex_guids(raw_guids: Any) -> tuple[Optional[int], Optional[str], Optional[str]]:
    tmdb_id, imdb_id, tvdb_id, _ = parse_work_guids(raw_guids)
    return tmdb_id, imdb_id, tvdb_id


_PATH_TMDB_RE = re.compile(r"\{tmdb-(\d+)\}|\[tmdbid[=-](\d+)\]", re.IGNORECASE)


def extract_guids_with_path_fallback(raw_guids: Any, *paths: Optional[str]) -> list[str]:
    """提取事件携带的外部编号，缺失 TMDB 编号时从媒体路径中的 {tmdb-xxx} 标记回退补齐。"""
    out: list[str] = []
    if isinstance(raw_guids, Sequence) and not isinstance(raw_guids, (str, bytes)):
        for e in raw_guids:
            val = e.get("id") if isinstance(e, Mapping) else (e if isinstance(e, str) else "")
            if isinstance(val, str) and (s := val.strip()) and s not in out:
                out.append(s)
    if parse_plex_guids(out)[0] is None:
        for p in paths:
            if p and (m := _PATH_TMDB_RE.search(str(p))):
                tid = m.group(1) or m.group(2)
                if tid and tid.isdigit() and int(tid) > 0:
                    out.append(f"tmdb://{int(tid)}")
                    break
    return out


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
    for x in host_settings.RMT_MEDIAEXT or ():
        if t := str(x or "").strip().lower():
            exts.append(t if t.startswith(".") else f".{t}")
    return frozenset(exts)


def is_video_path(path: str, video_exts: frozenset[str]) -> bool:
    s = PurePosixPath(normalize_posix_path(path)).suffix.lower()
    return bool(s and s in video_exts)


def is_strm_or_video(filename: str, video_exts: frozenset[str]) -> bool:
    low = filename.lower()
    return low.endswith(".strm") or PurePosixPath(low).suffix in video_exts


def is_companion_file(
    filename: str,
    *,
    video_exts: frozenset[str],
    only_stem: Optional[str] = None,
    other_video_stems: Collection[str] = (),
) -> bool:
    """判断文件名是否属于可随视频联动清理的白名单附属文件，并避开同目录同主名或更长主名留存视频的附属。"""
    if not filename or is_strm_or_video(filename, video_exts):
        return False
    low = filename.lower()
    if not (low in COMPANION_NAMES or PurePosixPath(low).suffix in COMPANION_EXTS):
        return False
    if only_stem:
        stem_f = fold_name(only_stem)
        fn_f = fold_name(filename)
        if not stem_f or not fn_f.startswith((f"{stem_f}.", f"{stem_f}-")):
            return False
        for raw_other in other_video_stems:
            ost = fold_name(raw_other)
            if not ost:
                continue
            if ost == stem_f or (len(ost) > len(stem_f) and fn_f.startswith((f"{ost}.", f"{ost}-"))):
                return False
    return True


def is_work_aux_dir(name: str) -> bool:
    """判断目录名是否属于季、分碟、光盘或花絮等作品附属子目录。"""
    s = (name or "").strip()
    return bool(s and (SEASON_DIR_RE.match(s) or DISC_DIR_RE.match(s) or _WORK_AUX_SUBDIR_RE.match(s)))


def _has_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text))


def _has_category_or_collection_word(text: str) -> bool:
    return any(w in text for w in _CATEGORY_CN_WORDS) or bool(_CATEGORY_EN_RE.search(text))


def _extract_work_folder_year_and_prefix(name: str) -> Optional[tuple[str, int]]:
    """提取单部作品目录的片名前缀与唯一年份，排除纯年份目录与年份区间目录。"""
    if not name or _YEAR_RANGE_RE.search(name):
        return None
    if (tm := _TRAILING_YEAR_RE.search(name)) is not None:
        yr = int(tm.group(1))
        if 1900 <= yr <= 2099 and (prefix := name[: tm.start()].strip(" ._-([（【")):
            return prefix, yr
    matches: list[tuple[str, int]] = []
    for ym in WORK_YEAR_WITH_TITLE_RE.finditer(name):
        prefix = name[: ym.start()].strip(" ._-([（【")
        if not prefix:
            continue
        if _PURE_YEAR_RE.fullmatch(prefix) and name[ym.start()] not in "([（":
            continue
        matches.append((prefix, int(ym.group(1))))
    return matches[0] if len(matches) == 1 else None


def matches_work_folder_name(
    folder_name: str,
    folded_titles: set[str],
    *,
    allow_any_year: bool = True,
    expected_year: Optional[int] = None,
) -> bool:
    """判断目录名是否属于单部作品专属目录。

    只读目录折叠（allow_any_year=True）放行带单作品年份的目录，仍排除年份区间与纯年份分类目录；
    删目录门禁（allow_any_year=False）必须命中外部编号、作品标题，或跨语种双语目录且精确匹配 expected_year。
    """
    name = (folder_name or "").strip()
    if not name:
        return False
    if _WORK_EXT_ID_RE.search(name):
        return True
    if folded_titles:
        stem, _ = split_title_year(name)
        cands = {fold_name(stem)}
        stripped = RELEASE_GROUP_PREFIX_RE.sub("", stem).strip()
        if stripped:
            cands.add(fold_name(stripped))
            if (stripped.startswith("[") and stripped.endswith("]")) or (
                stripped.startswith("【") and stripped.endswith("】")
            ):
                if inner := stripped[1:-1].strip():
                    cands.add(fold_name(inner))
        for folded in cands:
            if not folded:
                continue
            if any(
                wt
                and (
                    folded == wt
                    or folded.startswith(
                        (
                            f"{wt}.",
                            f"{wt} ",
                            f"{wt}_",
                            f"{wt}-",
                            f"{wt}(",
                            f"{wt}（",
                            f"{wt}[",
                            f"{wt}【",
                            f"{wt}{{",
                        )
                    )
                )
                for wt in folded_titles
            ):
                return True
    year_info = _extract_work_folder_year_and_prefix(name)
    if year_info is None:
        return False
    if allow_any_year:
        return True
    prefix, folder_year = year_info
    if expected_year is None or folder_year != expected_year or _has_category_or_collection_word(prefix):
        return False
    if not folded_titles:
        return False
    return _has_cjk(prefix) != any(_has_cjk(wt) for wt in folded_titles)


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
    path: str,
    *,
    roots: Sequence[str] = (),
    allow_empty_root: bool = False,
    expected_dev: Optional[int] = None,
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
    if expected_dev is not None:
        # 无论挂载点为空或父目录非空，只要最近现存父目录设备号不匹配即判为掉盘，防止子挂载掉线误判已删。
        anc = PurePosixPath(norm).parent
        while True:
            state, dev = _probe_dir(anc.as_posix())
            if state == "unreadable":
                return "unreadable"
            if state in {"nonempty", "empty"}:
                if dev != expected_dev:
                    return "unreadable"
                break
            if anc.parent == anc:
                return "unreadable"
            anc = anc.parent
    matched = [
        r for raw in roots if (r := normalize_posix_path(raw)) and r != "/" and is_relative_to(norm, r, strict=True)
    ]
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
    return (
        "gone" if (first_dev is not None and expected_dev is not None and first_dev == expected_dev) else "unreadable"
    )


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


def job_counted_item_key(job: PendingJob) -> str:
    """为待办任务生成跨模块一致的去重计数键，同一被删文件在本地与网盘联动中只计一次。"""
    p = job.payload
    if part_path := normalize_posix_path(str(p.get("part_path") or "")):
        return f"part:{part_path}"
    if hist_src := normalize_posix_path(str(p.get("history_src") or "")):
        return f"src:{hist_src}"
    if cloud_path := normalize_posix_path(str(p.get("cloud_path") or "")):
        storage = str(p.get("cloud_storage") or "").strip()
        return f"cloud:{storage}:{cloud_path}" if storage else f"cloud:{cloud_path}"
    return f"job:{job.job_id}"


def _activity_has_effect(act: RecentCleanupActivity) -> bool:
    return bool(
        act.deleted_files
        or act.removed_torrents
        or act.kept_torrents
        or act.removed_dirs
        or act.deleted_history_count
        or act.removed_plex_versions
    )


def _is_cloud_missing_note(note: str) -> bool:
    return note == _LEGACY_CLOUD_MISSING_NOTE or bool(_CLOUD_MISSING_NOTE_RE.match(note))


def activity_summary(act: RecentCleanupActivity) -> str:
    notes = [n.strip() for n in act.kept_notes if n and n.strip()]
    if not _activity_has_effect(act) and notes:
        has_cloud_missing = any(_is_cloud_missing_note(n) for n in notes)
        has_unmapped_cloud = any("不在已配置的网盘目录对应范围内" in n for n in notes)
        has_unmatched_hist = any(_UNMATCHED_NOTE_RE.match(n) for n in notes)
        has_other = any(
            not _is_cloud_missing_note(n)
            and "不在已配置的网盘目录对应范围内" not in n
            and not _UNMATCHED_NOTE_RE.match(n)
            for n in notes
        )
        if not has_other:
            if has_cloud_missing and not has_unmapped_cloud and not has_unmatched_hist:
                return "网盘对应目录下未找到视频文件，未改动网盘"
            if has_cloud_missing and has_unmatched_hist and not has_unmapped_cloud:
                return "网盘对应目录下未找到视频文件，且无整理记录，未改动网盘、本地源文件与种子"
            if has_unmapped_cloud and has_unmatched_hist and not has_cloud_missing:
                return "未匹配到关联目录或整理记录，未改动网盘、本地源文件与种子"
        if len(notes) >= 2:
            return f"已完成核对，未改动文件与种子（共 {len(notes)} 项说明）"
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
    summary_notes = list(
        dict.fromkeys(
            "网盘对应目录下未找到视频文件" if _is_cloud_missing_note(n) else n
            for n in notes
            if not (cc > 0 and n == "按目录对应清理网盘文件")
            and not (cc > 0 and lc == 0 and _UNMATCHED_NOTE_RE.match(n))
        )
    )
    parts = [
        p
        for p in (
            f"删除 {lc} 个本地文件" if lc else "",
            f"删除 {cc} 个网盘文件" if cc else "",
            f"移除 {len(act.removed_torrents)} 个种子" if act.removed_torrents else "",
            kept_txt,
            f"清理 {len(act.removed_dirs)} 个空文件夹" if act.removed_dirs else "",
            hist_txt,
            *summary_notes,
        )
        if p
    ]
    return "，".join(parts) if parts else "已完成核对，无需删除额外内容"


def _merge_activities(a: RecentCleanupActivity, b: RecentCleanupActivity) -> RecentCleanupActivity:
    files = {(f.storage, f.path): f for f in [*a.deleted_files, *b.deleted_files]}
    rem = {(t.downloader, t.hash or t.name): t for t in [*a.removed_torrents, *b.removed_torrents]}
    kept = {
        (t.downloader, t.hash or t.name): t
        for t in [*a.kept_torrents, *b.kept_torrents]
        if (t.downloader, t.hash or t.name) not in rem
    }
    hids = list(dict.fromkeys([*a.deleted_history_ids, *b.deleted_history_ids]))
    dirs = list(dict.fromkeys([*a.removed_dirs, *b.removed_dirs]))
    unmatched = 0
    cloud_missing_counts: dict[tuple[str, str], int] = {}
    notes: list[str] = []
    for n in (*a.kept_notes, *b.kept_notes):
        if m := _UNMATCHED_NOTE_RE.match(n):
            unmatched += int(m.group(1) or "1")
        elif cm := _CLOUD_MISSING_NOTE_RE.match(n):
            key = (cm.group(2), cm.group(3))
            cloud_missing_counts[key] = cloud_missing_counts.get(key, 0) + int(cm.group(1) or "1")
        elif n and n not in notes:
            notes.append(n)
    for (storage_lbl, cloud_dir), cnt in cloud_missing_counts.items():
        prefix = "" if cnt == 1 else f"共 {cnt} 个文件"
        notes.append(
            f"{prefix}在「{storage_lbl}」目录「{cloud_dir}」下未找到对应视频文件，"
            "未改动网盘文件（请核对网盘目录对应）"
        )
    if unmatched:
        notes.append(
            "没有找到对应的整理记录，未改动本地源文件和种子"
            if unmatched == 1
            else f"共 {unmatched} 个文件没有找到对应的整理记录，未改动本地源文件和种子"
        )
    keys = list(dict.fromkeys([*a.counted_item_keys, *b.counted_item_keys]))
    is_card_event = a.kind in {"library_new", "server_alert"} or b.kind in {"library_new", "server_alert"}
    merged = RecentCleanupActivity(
        activity_id=a.activity_id,
        kind="release_local" if "release_local" in {a.kind, b.kind} else a.kind,
        title=a.title or b.title,
        year=a.year if a.year is not None else b.year,
        media_type=a.media_type or b.media_type,
        poster=a.poster or b.poster,
        backdrop=a.backdrop or b.backdrop,
        posters=list(dict.fromkeys([*a.posters, *b.posters]))[:4],
        item_count=(
            max(a.item_count, b.item_count)
            if is_card_event
            else (len(keys) if (a.counted_item_keys and b.counted_item_keys) else a.item_count + b.item_count)
        ),
        counted_item_keys=keys,
        summary=a.summary or b.summary if is_card_event else "",
        deleted_files=list(files.values()),
        removed_torrents=list(rem.values()),
        kept_torrents=list(kept.values()),
        kept_notes=notes,
        removed_dirs=dirs,
        deleted_history_count=len(hids),
        deleted_history_ids=hids,
        removed_plex_versions=a.removed_plex_versions + b.removed_plex_versions,
        freed_bytes=sum(f.freed_size for f in files.values()),
        completed_at=max(a.completed_at, b.completed_at),
    )
    if is_card_event:
        return merged
    return merged.model_copy(update={"summary": activity_summary(merged)})


def _default_release_state() -> dict[str, Any]:
    return {
        "confirmed": False,
        "confirmed_min_days": None,
        "confirmed_include_unseeded": False,
        "confirmed_skip_favorites": False,
        "confirmed_skip_collections": [],
        "kept_unit_keys": [],
        "kept_items": [],
    }


class StateStore:
    """统一管理 PluginData 的两个键：runtime_state 与 activity_log。"""

    def __init__(
        self,
        *,
        get_data: Callable[[str], Any],
        save_data: Callable[[str, Any], None],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._get_data = get_data
        self._save_data = save_data
        self._clock = clock
        self._lock = threading.RLock()
        self._save_lock = threading.Lock()
        self._conn: dict[str, Any] = {"last_message_at": None, "last_server_uuid": None, "last_server_name": None}
        self._seen_hooks: dict[tuple[str, str], None] = {}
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
            n
            for r in (rt.get("ignored_unmatched_roots") or ())
            if isinstance(r, str) and (n := normalize_posix_path(r))
        }

    @staticmethod
    def _normalize_kept_items(raw: Any) -> list[dict[str, Any]]:
        if not isinstance(raw, list):
            return []
        out: list[dict[str, Any]] = []
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            raw_keys = entry.get("unit_keys")
            if not isinstance(raw_keys, list):
                continue
            keys = list(dict.fromkeys(k.strip() for k in raw_keys if isinstance(k, str) and k.strip()))
            if not keys:
                continue
            try:
                item = ReleaseKeptItem.model_validate({**entry, "unit_keys": keys})
            except Exception:  # noqa: BLE001
                continue
            out.append(item.model_dump(mode="json"))
        return out

    @staticmethod
    def _parse_release_state(src: Any) -> dict[str, Any]:
        rl = _default_release_state()
        if not isinstance(src, dict):
            return rl
        rl["confirmed"] = bool(src.get("confirmed", False))
        cmd = src.get("confirmed_min_days")
        rl["confirmed_min_days"] = int(cmd) if isinstance(cmd, int) and not isinstance(cmd, bool) and cmd >= 0 else None
        rl["confirmed_include_unseeded"] = bool(src.get("confirmed_include_unseeded", False))
        rl["confirmed_skip_favorites"] = bool(src.get("confirmed_skip_favorites", False))
        rl["confirmed_skip_collections"] = normalize_skip_collections(src.get("confirmed_skip_collections"))
        kept_items = StateStore._normalize_kept_items(src.get("kept_items"))
        raw_keys = [k.strip() for k in (src.get("kept_unit_keys") or ()) if isinstance(k, str) and k.strip()]
        item_keys = [k for it in kept_items for k in it["unit_keys"]]
        rl["kept_unit_keys"] = list(dict.fromkeys([*raw_keys, *item_keys]))
        rl["kept_items"] = kept_items
        return rl

    def _load_activity_locked(self, al: dict[str, Any], now: float) -> None:
        self._recent = deque(
            self._valid(RecentCleanupActivity, al.get("recent_activities"))[-MAX_LOG_ITEMS:], maxlen=MAX_LOG_ITEMS
        )
        self._sub_acts = deque(
            self._valid(SubscribeBackfillActivity, al.get("subscribe_activities"))[-MAX_LOG_ITEMS:],
            maxlen=MAX_LOG_ITEMS,
        )
        rs = al.get("stats") if isinstance(al.get("stats"), dict) else {}
        since = rs.get("since")
        self._stats_since = (
            float(since) if isinstance(since, (int, float)) and not isinstance(since, bool) and since > 0 else now
        )
        self._stats_freed = max(0, int(rs.get("total_freed_bytes") or 0))
        self._stats_cleaned = max(0, int(rs.get("total_cleaned_count") or 0))
        keep = _recent_days(now, STATS_RETENTION_DAYS)
        raw_daily = rs.get("daily")
        self._stats_daily = (
            {
                d: {
                    "freed_bytes": max(0, int(e.get("freed_bytes") or 0)),
                    "cleaned_count": max(0, int(e.get("cleaned_count") or 0)),
                    "added_keys": list(
                        dict.fromkeys(str(k) for k in (e.get("added_keys") or ()) if isinstance(k, str) and k)
                    ),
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
            "confirmed_skip_collections": list(self._release.get("confirmed_skip_collections") or ()),
            "kept_unit_keys": list(self._release["kept_unit_keys"]),
            "kept_items": [
                {**item, "unit_keys": list(item.get("unit_keys") or ())}
                for item in (self._release.get("kept_items") or ())
                if isinstance(item, dict)
            ],
        }

    def _runtime_payload_locked(self) -> dict[str, Any]:
        return {
            "connection": dict(self._conn),
            "seen_hooks": [[u, e] for u, e in list(self._seen_hooks)[-MAX_SEEN_HOOKS:]],
            "keep_strm_dirs": list(self._keep_dirs.values()),
            "pending_jobs": {k: v.model_dump(mode="json") for k, v in self._jobs.items()},
            "attention_items": {k: v.model_dump(mode="json") for k, v in self._att.items()},
            "release_local": self._release_copy_locked(),
            "ignored_unmatched_roots": sorted(self._ignored_roots),
            "subscribe_backfill_done": self._sub_done,
        }

    def save_runtime_state(self) -> None:
        # 统一以 _save_lock -> _lock 顺序串行化快照与落盘，避免并发晚写覆盖新状态或死锁。
        with self._save_lock:
            with self._lock:
                payload = self._runtime_payload_locked()
            self._save_data(DATA_KEY_RUNTIME_STATE, payload)

    def save_activity_log(self) -> None:
        with self._save_lock:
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
                        "daily": {
                            k: {**v, "added_keys": list(v["added_keys"])} for k, v in self._stats_daily.items()
                        },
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

    def record_contact(
        self, server_uuid: Optional[str], server_name: Optional[str], *, force_persist: bool = False
    ) -> None:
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

    def _record_seen_hook_locked(self, seen_hook: tuple[str, str]) -> None:
        self._seen_hooks[seen_hook] = None
        while len(self._seen_hooks) > MAX_SEEN_HOOKS:
            self._seen_hooks.pop(next(iter(self._seen_hooks)))

    def mark_hook_seen(self, suid: str, eid: str) -> bool:
        """原子登记并持久化去重标记；已存在返回 False，首次落盘返回 True，失败回滚并抛错。"""
        return self.put_jobs((), seen_hook=(suid, eid))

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

    def put_jobs(
        self,
        jobs: Sequence[PendingJob],
        *,
        seen_hook: Optional[tuple[str, str]] = None,
    ) -> bool:
        """同一次事件派生的全部任务与去重标记在单次落盘内整批提交，失败全量回滚；去重标记已存在则返回 False。"""
        if not jobs and seen_hook is None:
            return True
        with self._save_lock, self._lock:
            if seen_hook is not None and seen_hook in self._seen_hooks:
                return False
            prev_jobs: dict[str, Optional[PendingJob]] = {}
            for job in jobs:
                if job.job_id not in prev_jobs:
                    prev_jobs[job.job_id] = self._jobs.get(job.job_id)
            prev_seen = dict(self._seen_hooks) if seen_hook is not None else None
            for job in jobs:
                self._jobs[job.job_id] = job.model_copy(deep=True)
            if seen_hook is not None:
                self._record_seen_hook_locked(seen_hook)
            try:
                self._save_data(DATA_KEY_RUNTIME_STATE, self._runtime_payload_locked())
            except Exception:
                for jid, prev in prev_jobs.items():
                    if prev is None:
                        self._jobs.pop(jid, None)
                    else:
                        self._jobs[jid] = prev
                if prev_seen is not None:
                    self._seen_hooks = prev_seen
                raise
            return True

    def put_job(self, job: PendingJob) -> None:
        self.put_jobs((job,))

    def remove_job(self, job_id: str) -> Optional[PendingJob]:
        with self._lock:
            job = self._jobs.pop(job_id, None)
        if job is not None:
            self.save_runtime_state()
        return job

    def fail_job(
        self,
        job: PendingJob,
        *,
        reason: str,
        category: AttentionCategory,
        retryable: bool,
        backoff: Sequence[float],
        retry_delay: Optional[float] = None,
        manual_retry_only: bool = False,
        location: Optional[str] = None,
        size: Optional[int] = None,
    ) -> bool:
        """统一处理任务失败：不可重试转入提醒并移出队列（返回 True），可重试按退避重新入队（返回 False）。"""
        now = float(self._clock())
        loc = location or job.location
        sz = size if size is not None else job.size
        if not retryable:
            self.remove_job(job.job_id)
            self.add_attention(
                AttentionItem(
                    item_id=f"block:{job.job_id}",
                    title=job.title or job.job_id,
                    year=job.year,
                    category=category,
                    reason=reason,
                    location=loc,
                    size=sz,
                    retryable=False,
                    created_at=now,
                )
            )
            return True
        att = job.attempts + 1
        delay = 0.0 if manual_retry_only else float(retry_delay or backoff[min(att - 1, len(backoff) - 1)])
        self.put_job(
            job.model_copy(
                update={
                    "attempts": att,
                    "category": category,
                    "last_reason": reason,
                    "location": loc,
                    "size": sz,
                    "manual_retry_only": manual_retry_only,
                    "retry_after": 0.0 if manual_retry_only else now + delay,
                }
            )
        )
        return False

    @staticmethod
    def _same_job_group(target: PendingJob, candidate: PendingJob) -> bool:
        return bool(
            target.group_key and candidate.group_key == target.group_key and candidate.last_reason == target.last_reason
        )

    def retry_job_now(self, task_id: str) -> Optional[PendingJob]:
        tid = task_id.strip().removeprefix("task:")
        with self._lock:
            if (target := self._jobs.get(tid)) is None:
                return None
            for jid, j in list(self._jobs.items()):
                if jid == tid or self._same_job_group(target, j):
                    self._jobs[jid] = j.model_copy(update={"retry_after": 0.0, "manual_retry_only": False})
            updated = self._jobs[tid].model_copy(deep=True)
        self.save_runtime_state()
        return updated

    def ignore_job_or_attention(self, task_id: str) -> bool:
        raw = task_id.strip()
        tid = raw.removeprefix("task:")
        changed = False
        with self._lock:
            if (target := self._jobs.get(tid)) is not None:
                matching = [k for k, v in self._jobs.items() if k == tid or self._same_job_group(target, v)]
                for jid in matching:
                    self._jobs.pop(jid, None)
                    changed = True
            changed = (self._att.pop(raw, None) is not None) or changed
            if raw.startswith("refresh_unmatched:") and (
                root := normalize_posix_path(raw.removeprefix("refresh_unmatched:"))
            ):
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
            removed = False
            for item_id in item_ids:
                if self._att.pop(item_id, None) is not None:
                    removed = True
        if removed:
            self.save_runtime_state()
        return removed

    def get_attention(self, item_id: str) -> Optional[AttentionItem]:
        with self._lock:
            it = self._att.get(item_id.strip())
            return it.model_copy(deep=True) if it is not None else None

    def list_attention(
        self, *, prefix: Optional[str] = None, exclude_prefixes: Sequence[str] = ()
    ) -> list[AttentionItem]:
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

    def add_recent(self, activity: RecentCleanupActivity) -> None:
        is_ingest = activity.activity_id.startswith("ingest:")
        merge_req = activity.activity_id.startswith(("req:", "ev:"))
        merge_win = activity.activity_id.startswith(("hash:", "win:"))
        with self._lock:
            if activity.activity_id.startswith("alert:") and any(
                i.activity_id == activity.activity_id for i in self._recent
            ):
                return
            if is_ingest:
                items = list(self._recent)
                for idx, item in enumerate(items):
                    if item.activity_id == activity.activity_id:
                        merged = _merge_activities(item, activity)
                        if merged == item:
                            return
                        items[idx] = merged
                        self._recent = deque(items[-MAX_LOG_ITEMS:], maxlen=MAX_LOG_ITEMS)
                        break
                else:
                    self._recent.append(activity)
            else:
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
                    cd = int(_activity_has_effect(final) and not (existing and _activity_has_effect(existing)))
                    if fd or cd:
                        b = self._bucket_locked(float(self._clock()))
                        b["freed_bytes"] += fd
                        b["cleaned_count"] += cd
                        self._stats_freed += fd
                        self._stats_cleaned += cd
        self.save_activity_log()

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
