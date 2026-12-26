"""
将 Cirvel 推送的入库事件（library.new）转为 MoviePilot 通用结构化通知并交由宿主渠道发送。

发不发只看跨仓契约 Extra.notify（缺省或非 true 均不发，不做二次合并或限流）；
版式与 Cirvel 卡片规则一致，通过 post_message(rich_content=NotificationContent(...), notice_type=...)
交由宿主按渠道能力排版，不按渠道写分支、不带按钮/链接/rich_message，发送失败仅记日志不重试。
"""

from __future__ import annotations

import math
import re
import threading
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Optional
from urllib.parse import urlsplit

from app.schemas.types import MessageType
from app.sdk.logging import logger
from app.sdk.notification import (
    NotificationBlock,
    NotificationContent,
    NotificationField,
    PluginNotificationSample,
    PluginNotificationType,
)

from .cleanup_executor import parse_optional_int, parse_positive_int
from .schemas import RecentCleanupActivity
from .subscribe_backfill import format_episode_span, format_season_label

NOTICE_TYPE_INGEST = "ingest_library"
NOTICE_TYPE_INGEST_SUMMARY = "ingest_summary"

NotifySampleKind = Literal["movie", "season", "summary"]

_MAX_LANGUAGE_ITEMS = 3
_MAX_SUMMARY_TITLES = 5
_EPISODES_COLLAPSE_THRESHOLD = 3
_MAX_SEEN_EVENTS = 2048

_SAMPLE_MOVIE_POSTER = "https://image.tmdb.org/t/p/w1280/xJHokMbljvjADYdit5fK5VQsXEG.jpg"
_SAMPLE_SEASON_POSTER = "https://image.tmdb.org/t/p/w1280/8rvLEmdI4gLrMO1rLqbNdnNcPFE.jpg"
_SAMPLE_DEFAULT_SERVER = "客厅 Plex"

_QUALITY_MAP: dict[str, str] = {
    "DV": "杜比视界",
    "1080P": "1080p",
    "720P": "720p",
    "480P": "480p",
    "H264": "H.264",
    "h264": "H.264",
    "H265": "HEVC",
    "h265": "HEVC",
}
_SUBTITLE_MAP: dict[str, str] = {
    "简中": "简体中文",
    "繁中": "繁体中文",
    "中字": "中文",
}
_SOURCE_LABELS: dict[str, str] = {
    "local": "本地",
    "strm": "STRM",
    "mixed": "本地 + STRM",
}
_AUDIO_NON_LANG_TOKENS = frozenset({
    "truehd", "dd+", "dd", "eac3", "ac3", "dts", "dts:x", "dts-x", "dts-hd",
    "flac", "aac", "opus", "mp3", "lpcm", "pcm", "atmos",
    "1.0", "2.0", "5.1", "6.1", "7.1",
})
_CN_NUMERALS = frozenset("零〇一二两三四五六七八九十百千")
_EP_PLACEHOLDER_RE = re.compile(r"^(?:(?:episode|ep\.?|e)\s*\d+|s\d+e\d+|\d+)$", re.IGNORECASE)
_CH_TOKEN_RE = re.compile(r"^\d+ch$", re.IGNORECASE)


def should_notify_library_new(payload: Mapping[str, Any]) -> bool:
    """按 3C 跨仓契约判断 library.new 是否应发通知与写「入库」动态：仅 Extra.notify 为 True 时为真。"""
    if not isinstance(payload, Mapping):
        return False
    extra = payload.get("Extra")
    return isinstance(extra, Mapping) and extra.get("notify") is True


def _is_han_word(text: str) -> bool:
    return 1 <= len(text) <= 4 and all("\u4e00" <= ch <= "\u9fff" for ch in text)


def _extract_public_image(extra: Mapping[str, Any]) -> Optional[str]:
    """仅接受推送里自带的安全公网 http(s) 图片地址，不含凭据，缺失则不带图。"""
    for key in ("image_url", "image"):
        raw = extra.get(key)
        if not isinstance(raw, str):
            continue
        url = raw.strip()
        if not url or any(ch.isspace() for ch in url):
            continue
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if parsed.scheme.lower() in {"http", "https"} and parsed.hostname and parsed.username is None and parsed.password is None:
            return url
    return None


def _format_quality(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    parts = [_QUALITY_MAP.get(p, p) for seg in raw.split("·") if (p := seg.strip())]
    return " · ".join(parts)


def _join_language_items(items: Sequence[str]) -> Optional[str]:
    total = len(items)
    if total == 0:
        return None
    if total <= _MAX_LANGUAGE_ITEMS:
        return " · ".join(items)
    return f"{' · '.join(items[:_MAX_LANGUAGE_ITEMS])} 等 {total} 种"


def _format_audio_list(raw_items: Any) -> Optional[str]:
    if not isinstance(raw_items, Sequence) or isinstance(raw_items, (str, bytes)):
        return None
    parsed: list[tuple[Optional[str], Optional[str]]] = []
    for item in raw_items:
        trimmed = str(item or "").strip()
        if not trimmed:
            continue
        lower = trimmed.lower()
        spatial = "Atmos" if "atmos" in lower else ("DTS:X" if ("dts:x" in lower or "dts-x" in lower) else None)
        first = trimmed.split()[0]
        first_low = first.lower()
        lang = None if (first_low in _AUDIO_NON_LANG_TOKENS or _CH_TOKEN_RE.match(first_low)) else first
        if lang is None and spatial is None:
            continue
        parsed.append((lang, spatial))

    deduped: list[tuple[Optional[str], Optional[str]]] = []
    for lang, spatial in parsed:
        if spatial is None and lang is not None and any(l == lang and s is not None for l, s in parsed):
            continue
        if (lang, spatial) not in deduped:
            deduped.append((lang, spatial))
    if not deduped:
        return None

    deduped.sort(key=lambda pair: 0 if pair[0] == "国语" else (1 if pair[0] == "粤语" else 2))
    formatted = [
        f"{lang} {spatial}" if (lang and spatial) else (lang or spatial or "")
        for lang, spatial in deduped
    ]
    return _join_language_items(formatted)


def _format_subtitle_list(raw_items: Any) -> Optional[str]:
    if not isinstance(raw_items, Sequence) or isinstance(raw_items, (str, bytes)):
        return None
    unique: list[str] = []
    for item in raw_items:
        trimmed = str(item or "").strip()
        if not trimmed:
            continue
        mapped = _SUBTITLE_MAP.get(trimmed, trimmed)
        if mapped not in unique:
            unique.append(mapped)
    return _join_language_items(unique)


def _format_bytes_binary(size_bytes: int) -> str:
    gib = float(1024 * 1024 * 1024)
    mib = float(1024 * 1024)
    if size_bytes >= gib:
        return f"{size_bytes / gib:.1f} GB"
    return f"{max(0.1, size_bytes / mib):.1f} MB"


def _format_file_row(raw_size: Any, raw_source: Any) -> Optional[str]:
    src = _SOURCE_LABELS.get(str(raw_source or "").strip().lower(), "")
    size = parse_positive_int(raw_size)
    if size is not None and src:
        return f"{_format_bytes_binary(size)} · {src}"
    if size is not None:
        return _format_bytes_binary(size)
    return src or None


def _format_duration_zh(raw_ms: Any) -> Optional[str]:
    ms = parse_positive_int(raw_ms)
    if ms is None:
        return None
    total_mins = (ms + 30_000) // 60_000
    if total_mins <= 0:
        return None
    hours, mins = divmod(total_mins, 60)
    if hours == 0:
        return f"{mins} 分钟"
    if mins == 0:
        return f"{hours} 小时"
    return f"{hours} 小时 {mins} 分"


def _is_meaningless_episode_title(raw: str) -> bool:
    trimmed = raw.strip()
    if not trimmed or _EP_PLACEHOLDER_RE.match(trimmed):
        return True
    if trimmed.startswith("第") and trimmed.endswith("集"):
        inner = trimmed[1:-1].strip()
        if inner and all(ch.isdigit() or ch in _CN_NUMERALS for ch in inner):
            return True
    return False


def _format_title_sample(items: Any, total_count: int) -> Optional[str]:
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
        return None
    unique: list[str] = []
    for entry in items:
        raw_title = entry.get("title") if isinstance(entry, Mapping) else entry
        title = str(raw_title or "").strip()
        if title and title not in unique:
            unique.append(title)
    if not unique:
        return None
    shown = min(len(unique), _MAX_SUMMARY_TITLES)
    text = " · ".join(unique[:shown])
    if len(unique) > shown or total_count > shown:
        text = f"{text} 等"
    return text


def _summary_counts_and_title(extra: Mapping[str, Any]) -> tuple[int, int, int, str]:
    movies = extra.get("movies") if isinstance(extra.get("movies"), list) else []
    shows = extra.get("shows") if isinstance(extra.get("shows"), list) else []
    movie_count = parse_optional_int(extra.get("movie_count"))
    if movie_count is None:
        movie_count = len(movies)
    show_count = parse_optional_int(extra.get("show_count"))
    if show_count is None:
        show_count = len(shows)
    ep_count = parse_optional_int(extra.get("episode_count"))
    if ep_count is None:
        ep_count = sum(parse_optional_int(s.get("episode_count")) or 0 for s in shows if isinstance(s, Mapping))

    if movie_count > 0 and show_count > 0:
        title = f"新增 {movie_count + show_count} 部影视"
    elif movie_count > 0:
        title = f"新增 {movie_count} 部电影"
    elif show_count > 0:
        title = f"新增 {show_count} 部电视剧"
    else:
        title = "新增影视"
    return movie_count, show_count, ep_count, title


@dataclass(frozen=True, slots=True)
class PreparedNotification:
    """已按统一版式整理好的待发通知（供入库通知与后续播放/故障等事件共用同一发送路径）。"""

    notice_type: str
    title: str
    image: Optional[str]
    content: NotificationContent


def build_library_new_notification(
    payload: Mapping[str, Any],
    *,
    server_name: Optional[str] = None,
) -> Optional[PreparedNotification]:
    """将 library.new 推送（电影、单集/一季、大批汇总）转为结构化 NotificationContent。"""
    if not isinstance(payload, Mapping):
        return None
    meta = payload.get("Metadata") if isinstance(payload.get("Metadata"), Mapping) else {}
    extra = payload.get("Extra") if isinstance(payload.get("Extra"), Mapping) else {}
    server_obj = payload.get("Server") if isinstance(payload.get("Server"), Mapping) else {}
    footer = (str(server_name or server_obj.get("title") or "").strip()) or None
    image = _extract_public_image(extra)
    kind = str(extra.get("kind") or meta.get("type") or "").strip().lower()

    if kind == "summary":
        movie_count, show_count, ep_count, title = _summary_counts_and_title(extra)
        blocks: list[NotificationBlock] = []
        if movie_count > 0:
            heading = f"电影 {movie_count} 部"
            sample = _format_title_sample(extra.get("movies"), movie_count)
            blocks.append(NotificationBlock(title=heading, text=sample) if sample else NotificationBlock(title=None, text=heading))
        if show_count > 0:
            heading = f"电视剧 {show_count} 部 · {ep_count} 集"
            sample = _format_title_sample(extra.get("shows"), show_count)
            blocks.append(NotificationBlock(title=heading, text=sample) if sample else NotificationBlock(title=None, text=heading))
        content = NotificationContent(title=title, fields=[], blocks=blocks, footer=footer)
        return PreparedNotification(notice_type=NOTICE_TYPE_INGEST_SUMMARY, title=title, image=image, content=content)

    # 规格四行（画质、音轨、字幕、文件），每行独占一列与 Cirvel 卡片表一致。
    spec_fields: list[NotificationField] = []
    if quality := _format_quality(extra.get("quality")):
        spec_fields.append(NotificationField(label="画质", value=quality, full_width=True))
    if audio := _format_audio_list(extra.get("audio")):
        spec_fields.append(NotificationField(label="音轨", value=audio, full_width=True))
    if subtitles := _format_subtitle_list(extra.get("subtitles")):
        spec_fields.append(NotificationField(label="字幕", value=subtitles, full_width=True))
    if file_row := _format_file_row(extra.get("size"), extra.get("source")):
        spec_fields.append(NotificationField(label="文件", value=file_row, full_width=True))

    if kind == "movie":
        raw_title = str(meta.get("title") or "").strip() or "新电影"
        year = parse_positive_int(meta.get("year"))
        title = f"{raw_title} ({year})" if year is not None else raw_title

        raw_genres = extra.get("genres") if isinstance(extra.get("genres"), list) else []
        first_genre = next((g for item in raw_genres if _is_han_word(g := str(item or "").strip())), None)
        if first_genre:
            lead = f"新增{first_genre}" if first_genre.endswith(("电影", "片")) else f"新增{first_genre}电影"
        else:
            lead = "新增电影"
        sub_parts = [lead]
        raw_rating = extra.get("rating")
        if isinstance(raw_rating, (int, float)) and not isinstance(raw_rating, bool) and math.isfinite(raw_rating) and raw_rating > 0:
            sub_parts.append(f"评分 {raw_rating:.1f}")
        if duration := _format_duration_zh(extra.get("duration_ms")):
            sub_parts.append(duration)
        fields = [NotificationField(label="入库", value=" · ".join(sub_parts), full_width=True), *spec_fields]

        blocks = []
        raw_summary = extra.get("summary") if isinstance(extra.get("summary"), str) else meta.get("summary")
        if isinstance(raw_summary, str):
            summary_lines = [line.strip() for line in raw_summary.splitlines() if line.strip()]
            if summary_lines:
                blocks.append(NotificationBlock(title="简介", text="\n".join(summary_lines), collapsed=True))
        content = NotificationContent(title=title, fields=fields, blocks=blocks, footer=footer)
        return PreparedNotification(notice_type=NOTICE_TYPE_INGEST, title=title, image=image, content=content)

    if kind not in {"episode", "season", "show"}:
        return None

    show_title = str(meta.get("grandparentTitle") or meta.get("title") or "").strip() or "新剧集"
    season = parse_optional_int(extra.get("season"))
    if season is None:
        season = parse_optional_int(meta.get("parentIndex"))
    season_label = format_season_label(season)
    title = f"{show_title} · {season_label}" if season_label else show_title

    raw_eps = extra.get("episodes") if isinstance(extra.get("episodes"), list) else []
    episodes = sorted({ep for x in raw_eps if (ep := parse_positive_int(x)) is not None})
    raw_ep_titles = extra.get("episode_titles") if isinstance(extra.get("episode_titles"), list) else []
    if episodes:
        subtitle = f"新增{format_episode_span(episodes)}"
    else:
        ep_count = max(1, len(raw_ep_titles))
        subtitle = f"新增共 {ep_count} 集"
    fields = [NotificationField(label="入库", value=subtitle, full_width=True), *spec_fields]

    blocks = []
    parsed_ep_titles: list[tuple[Optional[int], str]] = []
    for item in raw_ep_titles:
        if isinstance(item, Mapping):
            ep_idx = parse_positive_int(item.get("index"))
            ep_name = str(item.get("title") or "").strip()
            parsed_ep_titles.append((ep_idx, ep_name))
    if parsed_ep_titles and any(not _is_meaningless_episode_title(name) for _, name in parsed_ep_titles):
        ep_lines = [
            f"{idx}. {name}" if (idx is not None and name) else (f"第 {idx} 集" if idx is not None else name)
            for idx, name in parsed_ep_titles
            if idx is not None or name
        ]
        if ep_lines:
            blocks.append(NotificationBlock(title=None, text="\n".join(ep_lines), collapsed=len(ep_lines) > _EPISODES_COLLAPSE_THRESHOLD))
    content = NotificationContent(title=title, fields=fields, blocks=blocks, footer=footer)
    return PreparedNotification(notice_type=NOTICE_TYPE_INGEST, title=title, image=image, content=content)


def build_library_new_activity(
    payload: Mapping[str, Any],
    *,
    event_id: str,
    server_name: Optional[str],
    now: float,
) -> RecentCleanupActivity:
    """将符合 notify=true 的 library.new 转为面向界面的「入库」最近动态（第 0 季写「特别篇」）。"""
    meta = payload.get("Metadata") if isinstance(payload.get("Metadata"), Mapping) else {}
    extra = payload.get("Extra") if isinstance(payload.get("Extra"), Mapping) else {}
    kind_raw = str(extra.get("kind") or meta.get("type") or "").strip().lower()
    raw_ts = extra.get("time")
    completed_at = float(raw_ts) if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool) and raw_ts > 0 else float(now)

    if kind_raw == "summary":
        movie_count, show_count, ep_count, title = _summary_counts_and_title(extra)
        parts: list[str] = []
        if movie_count > 0:
            parts.append(f"电影 {movie_count} 部")
        if show_count > 0:
            parts.append(f"电视剧 {show_count} 部 {ep_count} 集" if ep_count > 0 else f"电视剧 {show_count} 部")
        if server_name:
            parts.append(f"已进入 {server_name}")
        summary = "，".join(parts) if parts else (f"已入库到 {server_name}" if server_name else "已入库")
        media_type: Optional[Literal["movie", "tv"]] = (
            "movie" if (movie_count > 0 and show_count == 0) else ("tv" if (show_count > 0 and movie_count == 0) else None)
        )
        return RecentCleanupActivity(
            activity_id=f"ingest:{event_id}",
            kind="library_new",
            title=title,
            media_type=media_type,
            item_count=max(1, movie_count + show_count),
            summary=summary,
            completed_at=completed_at,
        )

    is_movie = kind_raw == "movie"
    media_type = "movie" if is_movie else ("tv" if kind_raw in {"episode", "season", "show"} else None)
    year = parse_positive_int(meta.get("year"))
    season = parse_optional_int(extra.get("season"))
    if season is None and not is_movie:
        season = parse_optional_int(meta.get("parentIndex"))
    raw_eps = extra.get("episodes")
    episodes = sorted({ep for x in raw_eps if (ep := parse_positive_int(x)) is not None}) if isinstance(raw_eps, list) else []
    if is_movie:
        title = str(meta.get("title") or "").strip() or "新电影"
    else:
        show_title = str(meta.get("grandparentTitle") or meta.get("title") or "").strip() or "新剧集"
        season_label = format_season_label(season)
        title = f"{show_title} {season_label}" if (season_label and season_label not in show_title) else show_title

    quality = _format_quality(extra.get("quality"))
    srv_text = f"已进入 {server_name}" if server_name else "已入库"
    if episodes:
        summary = f"新入库{format_episode_span(episodes)}，{srv_text}"
    else:
        summary = f"已入库到 {server_name}" if server_name else "已入库"
    if quality:
        summary = f"{summary}（{quality}）"

    return RecentCleanupActivity(
        activity_id=f"ingest:{event_id}",
        kind="library_new",
        title=title,
        year=year,
        media_type=media_type,
        item_count=max(1, len(episodes)),
        summary=summary,
        completed_at=completed_at,
    )


def sample_library_new_payload(sample: NotifySampleKind, *, server_name: Optional[str] = None) -> dict[str, Any]:
    """构造测试发送与通知类型预览共用的三种标准样例（电影、合并一季、大批汇总）。"""
    srv = (server_name or "").strip() or _SAMPLE_DEFAULT_SERVER
    if sample == "season":
        return {
            "event": "library.new",
            "Server": {"title": srv, "uuid": "sample-server"},
            "Metadata": {
                "type": "show",
                "title": "神探夏洛克 第 1 季 第 1 至 3 集",
                "grandparentTitle": "神探夏洛克",
                "parentIndex": 1,
                "year": 2010,
            },
            "Extra": {
                "event_id": "sample-season",
                "kind": "season",
                "notify": True,
                "season": 1,
                "episodes": [1, 2, 3],
                "episode_titles": [
                    {"index": 1, "title": "粉色的研究"},
                    {"index": 2, "title": "盲眼银行家"},
                    {"index": 3, "title": "致命游戏"},
                ],
                "quality": "1080P · H264",
                "subtitles": ["简中", "英文"],
                "size": 13_529_146_982,
                "source": "strm",
                "image_url": _SAMPLE_SEASON_POSTER,
            },
        }
    if sample == "summary":
        return {
            "event": "library.new",
            "Server": {"title": srv, "uuid": "sample-server"},
            "Metadata": {"type": "movie", "title": "新增 126 部影视"},
            "Extra": {
                "event_id": "sample-summary",
                "kind": "summary",
                "notify": True,
                "movie_count": 84,
                "show_count": 42,
                "episode_count": 913,
                "movies": [
                    {"title": "星际穿越"},
                    {"title": "千与千寻"},
                    {"title": "盗梦空间"},
                    {"title": "寄生虫"},
                    {"title": "让子弹飞"},
                ],
                "shows": [
                    {"title": "神探夏洛克"},
                    {"title": "绝命毒师"},
                    {"title": "琅琊榜"},
                    {"title": "漫长的季节"},
                    {"title": "黑镜"},
                ],
                "image_url": _SAMPLE_MOVIE_POSTER,
            },
        }
    return {
        "event": "library.new",
        "Server": {"title": srv, "uuid": "sample-server"},
        "Metadata": {
            "type": "movie",
            "title": "星际穿越",
            "year": 2014,
            "summary": "近未来的地球已不适合耕种。前宇航员库珀告别女儿，穿过土星旁的虫洞，为人类寻找新的家园。",
        },
        "Extra": {
            "event_id": "sample-movie",
            "kind": "movie",
            "notify": True,
            "quality": "4K · DV · HEVC",
            "audio": ["英语 TrueHD Atmos 7.1", "国语 AAC 2.0"],
            "subtitles": ["简中"],
            "size": 67_001_489_817,
            "source": "mixed",
            "rating": 8.5,
            "duration_ms": 10_140_000,
            "genres": ["科幻", "冒险"],
            "summary": "近未来的地球已不适合耕种。前宇航员库珀告别女儿，穿过土星旁的虫洞，为人类寻找新的家园。",
            "image_url": _SAMPLE_MOVIE_POSTER,
        },
    }


def build_plugin_notification_types() -> list[PluginNotificationType]:
    """声明 Cirvel 插件通知类型及预览样本（静态声明，不读外部服务或插件数据）。"""
    movie = build_library_new_notification(sample_library_new_payload("movie"))
    summary = build_library_new_notification(sample_library_new_payload("summary"))
    assert movie is not None and summary is not None
    return [
        PluginNotificationType(
            type=NOTICE_TYPE_INGEST,
            name="入库通知",
            description="电影或剧集入库就绪时发送，同一季多集自动合并",
            sample=PluginNotificationSample(
                title=movie.title,
                text=movie.content.plain_text(),
                image=movie.image,
                content=movie.content,
            ),
        ),
        PluginNotificationType(
            type=NOTICE_TYPE_INGEST_SUMMARY,
            name="大批入库汇总",
            description="一次入库大量影视时合并发送汇总",
            sample=PluginNotificationSample(
                title=summary.title,
                text=summary.content.plain_text(),
                image=summary.image,
                content=summary.content,
            ),
        ),
    ]


class IngestNotifyManager:
    """管理入库通知开关、按 event_id 去重入队与后台单次投递（失败仅记日志不重试）。"""

    def __init__(
        self,
        *,
        post_message_fn: Callable[..., Any],
        wake_worker: Callable[[], None] = lambda: None,
    ) -> None:
        self._post_message_fn = post_message_fn
        self._wake_worker = wake_worker
        self._lock = threading.RLock()
        self._enabled = False
        self._pending: deque[PreparedNotification] = deque()
        self._seen_order: deque[str] = deque(maxlen=_MAX_SEEN_EVENTS)
        self._seen_set: set[str] = set()

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def configure(self, *, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled)
            if not self._enabled:
                self._pending.clear()

    def has_pending(self) -> bool:
        with self._lock:
            return bool(self._pending)

    def enqueue_library_new(
        self,
        payload: Mapping[str, Any],
        *,
        event_id: str,
        server_name: Optional[str] = None,
    ) -> bool:
        """按契约校验 notify=true 后解析入队并立刻返回；同一 event_id 去重。"""
        if not self.enabled or not should_notify_library_new(payload):
            return False
        prepared = build_library_new_notification(payload, server_name=server_name)
        if prepared is None:
            return False
        key = event_id.strip()
        with self._lock:
            if not self._enabled:
                return False
            if key:
                if key in self._seen_set:
                    return False
                if len(self._seen_order) == self._seen_order.maxlen:
                    self._seen_set.discard(self._seen_order.popleft())
                self._seen_order.append(key)
                self._seen_set.add(key)
            self._pending.append(prepared)
        self._wake_worker()
        return True

    def _deliver(self, item: PreparedNotification) -> None:
        self._post_message_fn(
            mtype=MessageType.MediaServer,
            title=item.title,
            image=item.image,
            rich_content=item.content,
            notice_type=item.notice_type,
        )

    def send_test(self, sample: NotifySampleKind = "movie", *, server_name: Optional[str] = None) -> str:
        """同步发一条示例通知，供插件接口「发一条测试」使用。"""
        prepared = build_library_new_notification(sample_library_new_payload(sample, server_name=server_name))
        assert prepared is not None
        self._deliver(prepared)
        return prepared.title

    def enqueue_test(self, sample: NotifySampleKind = "movie", *, server_name: Optional[str] = None) -> None:
        """在配置页勾选发测试后入后台队列发送一次，不阻塞保存配置。"""
        prepared = build_library_new_notification(sample_library_new_payload(sample, server_name=server_name))
        if prepared is None:
            return
        with self._lock:
            self._pending.append(prepared)
        self._wake_worker()

    def process_pending(self, *, should_stop: Callable[[], bool] = lambda: False) -> None:
        """在后台线程逐条交给宿主发送；失败仅记日志不重试（宿主自有发送队列）。"""
        while not should_stop():
            with self._lock:
                item = self._pending.popleft() if self._pending else None
            if item is None:
                return
            try:
                self._deliver(item)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 发送入库通知「{item.title}」失败：{exc}")
