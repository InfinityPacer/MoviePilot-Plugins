"""
四类通知转发（入库、播放、删除、故障）与三级图片闭环。

公网白名单 URL -> ChainBase.obtain_specific_image -> TEMP_PATH 临时文件（native_image=True，
按 24 小时 TTL 与最近 32 张上限延迟清理以兼容宿主免打扰异步队列），
严禁 Base64 或带 X-Plex-Token 的 URL。
"""

from __future__ import annotations

import os
import secrets
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Optional
from urllib.parse import urlsplit

from app.schemas.types import MediaImageType, MediaType, MessageType
from app.sdk.config import settings as host_settings
from app.sdk.logging import logger
from app.sdk.notification import (
    NotificationBlock,
    NotificationContent,
    NotificationField,
    PluginNotificationSample,
    PluginNotificationType,
)

from .plex_api import PlexApi, PlexServerEndpoint
from .schemas import RecentCleanupActivity
from .store import format_size, parse_optional_int, parse_plex_guids, split_title_year

NOTICE_TYPE_INGEST = "ingest_library"
NOTICE_TYPE_INGEST_SUMMARY = "ingest_summary"
NOTICE_TYPE_PLAY = "media_play"
NOTICE_TYPE_DELETE = "media_deleted"
NOTICE_TYPE_ALERT = "server_alert"

_TEMP_IMAGE_PREFIX = "cirvel-notify-"
_TEMP_IMAGE_SUFFIXES = frozenset({".jpg", ".png"})
_TEMP_IMAGE_TTL_SECONDS = 24 * 3600.0
_TEMP_IMAGE_MAX_COUNT = 32
_SUMMARY_POSTER_BUDGET_SECONDS = 2.5
_WHITELIST_HOSTS = frozenset({"image.tmdb.org", "assets.fanart.tv", "plex.tv"})
_TV_MEDIA_KINDS = frozenset({"episode", "season", "show", "tv"})
_MOVIE_MEDIA_KINDS = frozenset({"movie"})
_SAMPLE_IMG = "https://image.tmdb.org/t/p/w1280/xJHokMbljvjADYdit5fK5VQsXEG.jpg"
_SAMPLE_MOVIE: dict[str, Any] = {
    "kind": "movie",
    "image_url": _SAMPLE_IMG,
    "title": "星际穿越 (2014)",
    "subtitle": "新增科幻电影 · 评分 8.5 · 2 小时 49 分",
    "rows": [
        {"label": "画质", "value": "4K · 杜比视界 · HEVC"},
        {"label": "音轨", "value": "国语 · 英语 Atmos"},
        {"label": "字幕", "value": "简体中文"},
        {"label": "文件", "value": "62.4 GB · 本地 + STRM"},
    ],
    "quotes": [
        {
            "lines": ["近未来的地球已不适合耕种。前宇航员库珀告别女儿，穿过土星旁的虫洞，为人类寻找新的家园。"],
            "expandable": False,
        }
    ],
    "footer": "客厅 Plex",
}
_SPECS: tuple[tuple[str, str, str, dict[str, Any]], ...] = (
    (NOTICE_TYPE_INGEST, "入库通知", "电影或剧集入库就绪时发送，同一季多集自动合并", _SAMPLE_MOVIE),
    (
        NOTICE_TYPE_INGEST_SUMMARY,
        "大批入库汇总",
        "一次入库大量影视时合并发送汇总",
        {
            "kind": "summary",
            "image_url": _SAMPLE_IMG,
            "title": "新增 126 部影视",
            "rows": [],
            "quotes": [{"heading": "电影 84 部", "lines": ["星际穿越 · 千与千寻 等"], "expandable": False}],
            "footer": "客厅 Plex",
        },
    ),
    (
        NOTICE_TYPE_PLAY,
        "播放通知",
        "成员开始或停止播放时发送",
        {
            "kind": "play",
            "image_url": _SAMPLE_IMG,
            "title": "小明正在看《星际穿越》",
            "subtitle": "从第 15 分钟接着看",
            "rows": [
                {"label": "设备", "value": "Apple TV · Infuse"},
                {"label": "位置", "value": "上海"},
                {"label": "播放", "value": "1080p 原画 · 网盘直连"},
            ],
            "quotes": [],
            "footer": "客厅 Plex",
        },
    ),
    (
        NOTICE_TYPE_DELETE,
        "删除通知",
        "Plex 删片或释放本地完成后发送汇总通知",
        {
            "kind": "deleted",
            "image_url": _SAMPLE_IMG,
            "title": "张三移除了《星际穿越》的本地版本",
            "subtitle": "媒体库里还有 STRM 版本",
            "rows": [],
            "quotes": [],
            "footer": "客厅 Plex",
        },
    ),
    (
        NOTICE_TYPE_ALERT,
        "故障提醒",
        "网盘限流暂停或媒体库目录不可用时发送",
        {
            "kind": "cloud_pause",
            "title": "网盘暂时拒绝访问",
            "subtitle": "后台读取暂停到 18:30，播放不受影响",
            "rows": [],
            "quotes": [
                {
                    "lines": [
                        "短时间内请求太多时会这样，一般会自己恢复。反复出现时，可在 Cirvel 设置中调低「后台每小时请求上限」。"
                    ],
                    "expandable": False,
                }
            ],
            "footer": "客厅 Plex",
        },
    ),
)


def _check_url(raw: Any, *, whitelist_only: bool) -> Optional[str]:
    if not isinstance(raw, str) or not (url := raw.strip()) or any(ch.isspace() for ch in url):
        return None
    low = url.lower()
    if low.startswith("data:") or "x-plex-token" in low:
        return None
    try:
        p = urlsplit(url)
    except ValueError:
        return None
    host = (p.hostname or "").lower()
    if not host or p.username is not None or p.password is not None:
        return None
    if whitelist_only:
        return (
            url if (p.scheme.lower() == "https" and (host in _WHITELIST_HOSTS or host.endswith(".plex.tv"))) else None
        )
    return url if p.scheme.lower() in {"http", "https"} else None


def _detect_temp_image_suffix(raw: bytes) -> Optional[str]:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if raw.startswith(b"\xff\xd8\xff") and len(raw) >= 5:
        return ".jpg"
    return None


def safe_whitelisted_image_url(raw: Any) -> Optional[str]:
    return _check_url(raw, whitelist_only=True)


def extract_card(payload: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
    extra = payload.get("Extra") if isinstance(payload, Mapping) else None
    card = extra.get("card") if isinstance(extra, Mapping) else None
    return card if isinstance(card, Mapping) and str(card.get("title") or "").strip() else None


def _notice_route(event_type: str, card: Mapping[str, Any]) -> Optional[str]:
    if event_type == "library.new":
        return (
            NOTICE_TYPE_INGEST_SUMMARY
            if str(card.get("kind") or "").strip().lower() == "summary"
            else NOTICE_TYPE_INGEST
        )
    return {
        "media.play": NOTICE_TYPE_PLAY,
        "media.stop": NOTICE_TYPE_PLAY,
        "media.deleted": NOTICE_TYPE_DELETE,
        "server.alert": NOTICE_TYPE_ALERT,
    }.get(event_type)


@dataclass
class _TelegramOnlyFooterContent(NotificationContent):
    """仅在 Telegram rich_html 输出 <footer> 服务器名，并在含副标题导语时将其排在字段表格之前。"""

    has_lead: bool = False

    def render(self, text_format: Any) -> str:
        fmt_val = getattr(text_format, "value", text_format)
        eff_footer = self.footer if fmt_val == "rich_html" else None
        if self.has_lead and self.blocks and self.fields:
            head = NotificationContent(title=self.title, blocks=[self.blocks[0]]).render(text_format)
            tail = NotificationContent(
                title=None,
                fields=self.fields,
                blocks=self.blocks[1:],
                links=self.links,
                footer=eff_footer,
            ).render(text_format)
            if fmt_val == "rich_html":
                return f"{head}{tail}"
            return "\n\n".join(part for part in (head, tail) if part)
        base = NotificationContent(
            title=self.title,
            blocks=self.blocks,
            fields=self.fields,
            links=self.links,
            footer=eff_footer,
        )
        return base.render(text_format)

    def plain_text(self) -> str:
        if self.has_lead and self.blocks and self.fields:
            head = NotificationContent(blocks=[self.blocks[0]]).plain_text()
            tail = NotificationContent(
                fields=self.fields,
                blocks=self.blocks[1:],
                links=self.links,
            ).plain_text()
            return "\n\n".join(part for part in (head, tail) if part)
        base = NotificationContent(
            title=self.title,
            blocks=self.blocks,
            fields=self.fields,
            links=self.links,
            footer=None,
        )
        return base.plain_text()


@dataclass(frozen=True, slots=True)
class PreparedNotification:
    notice_type: str
    title: str
    plain_text: str
    image: Optional[str]
    content: NotificationContent


def _build_plain_fallback_text(
    *,
    subtitle: str,
    fields: Sequence[NotificationField],
    quote_chunks: Sequence[str],
) -> str:
    """为企业微信图文等非富文本渠道生成副标题前置、省略末尾服务器名页脚的紧凑正文。"""
    parts: list[str] = []
    if subtitle:
        parts.append(subtitle)
    if fields:
        parts.append("\n".join(f"{f.label}：{f.value}" for f in fields))
    parts.extend(c for c in quote_chunks if c)
    return "\n\n".join(parts)


def card_to_notification(
    card: Mapping[str, Any],
    *,
    notice_type: str,
    fallback_footer: Optional[str] = None,
) -> Optional[PreparedNotification]:
    if not isinstance(card, Mapping) or not (title := str(card.get("title") or "").strip()):
        return None
    fields: list[NotificationField] = []
    for r in card.get("rows") if isinstance(card.get("rows"), list) else ():
        if (
            isinstance(r, Mapping)
            and (lbl := str(r.get("label") or "").strip())
            and (val := str(r.get("value") or "").strip())
        ):
            fields.append(NotificationField(label=lbl, value=val, full_width=True))
    # 副标题作为首段正文块呈现，避免与 NotifyCard.rows 中的「播放」「删除」等字段标签重名；
    # quotes 统一启用折叠引用块，避免在宿主 Telegram 富文本中退化为裸段落与副标题粘连。
    blocks: list[NotificationBlock] = []
    subtitle = str(card.get("subtitle") or "").strip()
    has_lead = False
    if subtitle:
        blocks.append(NotificationBlock(title=None, text=subtitle))
        has_lead = True
    quote_chunks: list[str] = []
    for q in card.get("quotes") if isinstance(card.get("quotes"), list) else ():
        if not isinstance(q, Mapping):
            continue
        heading = str(q.get("heading") or "").strip() or None
        lines = [
            ln for x in (q.get("lines") if isinstance(q.get("lines"), list) else ()) if (ln := str(x or "").strip())
        ]
        if lines:
            joined = "\n".join(lines)
            blocks.append(NotificationBlock(title=heading, text=joined, collapsed=True))
            quote_chunks.append(f"{heading}\n{joined}" if heading else joined)
        elif heading:
            blocks.append(NotificationBlock(title=None, text=heading, collapsed=True))
            quote_chunks.append(heading)
    footer = str(card.get("footer") or "").strip() or (str(fallback_footer or "").strip() or None)
    plain_text = _build_plain_fallback_text(subtitle=subtitle, fields=fields, quote_chunks=quote_chunks)
    return PreparedNotification(
        notice_type,
        title,
        plain_text,
        safe_whitelisted_image_url(card.get("image_url")),
        _TelegramOnlyFooterContent(title=title, fields=fields, blocks=blocks, footer=footer, has_lead=has_lead),
    )


def extract_library_new_stat_key(payload: Mapping[str, Any]) -> Optional[str]:
    extra = payload.get("Extra") if isinstance(payload.get("Extra"), Mapping) else {}
    meta = payload.get("Metadata") if isinstance(payload.get("Metadata"), Mapping) else {}
    card = extra.get("card") if isinstance(extra.get("card"), Mapping) else {}
    kind = str(extra.get("kind") or meta.get("type") or card.get("kind") or "").strip().lower()
    if kind == "movie":
        t, y = split_title_year(str(meta.get("title") or card.get("title") or ""), parse_optional_int(meta.get("year")))
        return f"movie:{t.casefold()}:{y or ''}" if t else None
    if kind in {"episode", "season", "show"}:
        raw_t = str(meta.get("grandparentTitle") or meta.get("title") or card.get("title") or "")
        t, y = split_title_year(raw_t, parse_optional_int(meta.get("year")))
        s = parse_optional_int(extra.get("season") if extra.get("season") is not None else meta.get("parentIndex"))
        return f"show:{t.casefold()}:{y or ''}:{'' if s is None else s}" if t else None
    return None


def _extract_whitelisted_posters(
    card: Mapping[str, Any],
    extra: Optional[Mapping[str, Any]],
    *,
    limit: int = 4,
) -> list[str]:
    """从卡片或扩展载荷提取最多 limit 张白名单公网海报地址并去重。"""
    sources = (card.get("posters"), extra.get("posters") if isinstance(extra, Mapping) else None)
    out: list[str] = []
    seen: set[str] = set()
    for seq in sources:
        if not isinstance(seq, (list, tuple)):
            continue
        for item in seq:
            if (url := safe_whitelisted_image_url(item)) and url not in seen:
                seen.add(url)
                out.append(url)
                if len(out) >= limit:
                    return out
    return out


def build_card_activity(
    card: Mapping[str, Any],
    *,
    event_id: str,
    completed_at: float,
    kind: Literal["library_new", "server_alert"] = "library_new",
    extra: Optional[Mapping[str, Any]] = None,
    year: Optional[int] = None,
) -> RecentCleanupActivity:
    is_alert = kind == "server_alert"
    raw_title = str(card.get("title") or "").strip() or ("服务故障" if is_alert else "新入库")
    clean_title, act_year = split_title_year(raw_title, year)
    kind_raw = str(card.get("kind") or "").strip().lower()
    extra_kind = str(extra.get("kind") or "").strip().lower() if isinstance(extra, Mapping) else ""
    is_sum = (not is_alert) and (kind_raw == "summary" or extra_kind == "summary")
    sub = str(card.get("subtitle") or "").strip()
    rows = card.get("rows") if isinstance(card.get("rows"), list) else ()
    if is_alert:
        vals = [v for r in rows if isinstance(r, Mapping) and (v := str(r.get("value") or "").strip())]
        return RecentCleanupActivity(
            activity_id=f"alert:{event_id}",
            kind="server_alert",
            title=clean_title,
            year=act_year,
            summary=sub or ("，".join(vals[:2]) if vals else "收到故障提醒"),
            completed_at=completed_at,
        )
    qual = next(
        (
            str(r.get("value") or "").strip()
            for r in rows
            if isinstance(r, Mapping) and str(r.get("label") or "").strip() == "画质"
        ),
        "",
    )
    headings = [
        h
        for q in (card.get("quotes") if isinstance(card.get("quotes"), list) else ())
        if isinstance(q, Mapping) and (h := str(q.get("heading") or "").strip())
    ]
    base = sub or ("，".join(headings) or "已入库")
    mtype: Optional[Literal["movie", "tv"]] = (
        None if is_sum else ("movie" if kind_raw == "movie" else ("tv" if kind_raw in {"episode", "season"} else None))
    )
    if is_sum and isinstance(extra, Mapping):
        cnt = max(
            1, (parse_optional_int(extra.get("movie_count")) or 0) + (parse_optional_int(extra.get("show_count")) or 0)
        )
    else:
        cnt = 1
    return RecentCleanupActivity(
        activity_id=f"ingest:{event_id}",
        kind="library_new",
        title=clean_title,
        year=None if is_sum else act_year,
        media_type=mtype,
        backdrop=None if is_sum else safe_whitelisted_image_url(card.get("image_url")),
        posters=_extract_whitelisted_posters(card, extra) if is_sum else [],
        item_count=cnt,
        summary=f"{base}（{qual}）" if qual else base,
        completed_at=completed_at,
    )


def build_plugin_notification_types() -> list[PluginNotificationType]:
    out = []
    for ntype, name, desc, sample in _SPECS:
        prep = card_to_notification(sample, notice_type=ntype)
        assert prep is not None
        out.append(
            PluginNotificationType(
                type=ntype,
                name=name,
                description=desc,
                sample=PluginNotificationSample(
                    title=prep.title,
                    text=prep.plain_text,
                    image=prep.image,
                    content=prep.content,
                ),
            )
        )
    return out


class Notifier:
    """四类通知发送器与三级图片闭环。"""

    def __init__(
        self,
        *,
        post_message_fn: Callable[..., Any],
        obtain_specific_image_fn: Optional[Callable[..., Optional[str]]] = None,
        plex_api: Optional[PlexApi] = None,
        temp_dir_provider: Callable[[], Path] = lambda: Path(host_settings.TEMP_PATH),
    ) -> None:
        self._post_message_fn = post_message_fn
        self._obtain_img = obtain_specific_image_fn
        self._plex_api = plex_api
        self._temp_dir = temp_dir_provider
        self.ingest_enabled = False
        self.play_enabled = False
        self.delete_enabled = False
        self.alert_enabled = False

    def configure(self, *, ingest: bool, play: bool, delete: bool, alert: bool) -> None:
        self.ingest_enabled = bool(ingest)
        self.play_enabled = bool(play)
        self.delete_enabled = bool(delete)
        self.alert_enabled = bool(alert)

    def is_event_enabled(self, event_type: str) -> bool:
        return {
            "library.new": self.ingest_enabled,
            "media.play": self.play_enabled,
            "media.stop": self.play_enabled,
            "media.deleted": self.delete_enabled,
            "server.alert": self.alert_enabled,
        }.get(event_type, False)

    def cleanup_temp_images(self, *, keep_path: Optional[Path] = None) -> int:
        """按 24 小时 TTL 与最近 32 张上限清理 TEMP_PATH 下的通知临时图，兼容免打扰异步队列。"""
        td = self._temp_dir()
        if not td.is_dir():
            return 0
        now = time.time()
        keep_name = keep_path.name if keep_path is not None else None
        entries: list[tuple[float, Path]] = []
        removed = 0
        try:
            candidates = [p for p in td.glob(f"{_TEMP_IMAGE_PREFIX}*") if p.suffix.lower() in _TEMP_IMAGE_SUFFIXES]
        except OSError:
            return 0
        for path in candidates:
            try:
                st = path.stat()
            except OSError:
                continue
            if keep_name and path.name == keep_name:
                entries.append((st.st_mtime, path))
                continue
            if (now - st.st_mtime) > _TEMP_IMAGE_TTL_SECONDS:
                try:
                    os.unlink(path)
                    removed += 1
                except OSError:
                    pass
            else:
                entries.append((st.st_mtime, path))
        if len(entries) > _TEMP_IMAGE_MAX_COUNT:
            entries.sort(key=lambda item: (item[0], item[1].name))
            excess = len(entries) - _TEMP_IMAGE_MAX_COUNT
            pruned = 0
            for _mtime, path in entries:
                if pruned >= excess:
                    break
                if keep_name and path.name == keep_name:
                    continue
                try:
                    os.unlink(path)
                    removed += 1
                    pruned += 1
                except OSError:
                    pass
        return removed

    @staticmethod
    def _resolve_media_type(payload: Mapping[str, Any], card: Mapping[str, Any]) -> MediaType:
        """按媒体类别判定电影或剧集，不把卡片动作名（play/stop/deleted）当成媒体类型。"""
        meta = payload.get("Metadata") if isinstance(payload.get("Metadata"), Mapping) else {}
        extra = payload.get("Extra") if isinstance(payload.get("Extra"), Mapping) else {}
        for raw in (meta.get("type"), extra.get("kind"), card.get("kind")):
            val = str(raw or "").strip().lower()
            if val in _TV_MEDIA_KINDS:
                return MediaType.TV
            if val in _MOVIE_MEDIA_KINDS:
                return MediaType.MOVIE
        if (parse_optional_int(extra.get("show_count")) or 0) > 0 and not (
            parse_optional_int(extra.get("movie_count")) or 0
        ):
            return MediaType.TV
        return MediaType.MOVIE

    def obtain_poster_url(self, guids: Sequence[str], media_type: Literal["movie", "tv"]) -> Optional[str]:
        """按 TMDB 编号无状态补取一张海报地址，失败静默返回 None。"""
        if self._obtain_img is None or (tmdb_id := parse_plex_guids(guids)[0]) is None:
            return None
        mtype = MediaType.TV if media_type == "tv" else MediaType.MOVIE
        try:
            return _check_url(
                self._obtain_img(mediaid=tmdb_id, mtype=mtype, image_type=MediaImageType.Poster),
                whitelist_only=False,
            )
        except Exception:  # noqa: BLE001
            return None

    def obtain_summary_posters(self, extra: Mapping[str, Any], *, limit: int = 4) -> list[str]:
        """在 2.5s 总预算内交错提取大批汇总里的电影/剧集白名单海报（上限 limit 张）。"""
        cap = max(0, int(limit))
        if cap <= 0 or not isinstance(extra, Mapping):
            return []

        def _iter_candidates(seq: Any, mtype: Literal["movie", "tv"]):
            if not isinstance(seq, Sequence) or isinstance(seq, (str, bytes)):
                return
            seen_ids: set[int] = set()
            for entry in seq:
                if not isinstance(entry, Mapping):
                    continue
                raw_guids = entry.get("guids")
                if not isinstance(raw_guids, Sequence) or isinstance(raw_guids, (str, bytes)):
                    continue
                tmdb_id = parse_plex_guids(raw_guids)[0]
                if tmdb_id is None or tmdb_id in seen_ids:
                    continue
                seen_ids.add(tmdb_id)
                yield (mtype, raw_guids)

        deadline = time.monotonic() + _SUMMARY_POSTER_BUDGET_SECONDS
        max_attempts = max(cap * 4, 16)
        active = [
            _iter_candidates(extra.get("movies"), "movie"),
            _iter_candidates(extra.get("shows"), "tv"),
        ]
        posters: list[str] = []
        seen_urls: set[str] = set()
        attempts = 0
        while active and len(posters) < cap and attempts < max_attempts:
            next_active = []
            for it in active:
                if len(posters) >= cap or attempts >= max_attempts or time.monotonic() >= deadline:
                    return posters
                try:
                    mtype, guids = next(it)
                except StopIteration:
                    continue
                next_active.append(it)
                attempts += 1
                url = safe_whitelisted_image_url(self.obtain_poster_url(guids, mtype))
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    posters.append(url)
                    if len(posters) >= cap:
                        return posters
            active = next_active
        return posters

    def obtain_backdrop_url(self, payload: Mapping[str, Any], card: Mapping[str, Any]) -> Optional[str]:
        """入库记录缺少公网 image_url 时，按 TMDB 编号补取一张白名单公网横版剧照。"""
        if self._obtain_img is None:
            return None
        extra = payload.get("Extra") if isinstance(payload.get("Extra"), Mapping) else {}
        meta = payload.get("Metadata") if isinstance(payload.get("Metadata"), Mapping) else {}
        tmdb_id = parse_plex_guids(extra.get("guids"))[0] or parse_plex_guids(meta.get("Guid"))[0]
        if tmdb_id is None:
            return None
        mtype = self._resolve_media_type(payload, card)
        try:
            return _check_url(
                self._obtain_img(mediaid=tmdb_id, mtype=mtype, image_type=MediaImageType.Backdrop),
                whitelist_only=True,
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug(f"Cirvel 补取入库横版剧照失败：{exc}")
            return None

    def _obtain_from_guids(self, payload: Mapping[str, Any], card: Mapping[str, Any]) -> Optional[str]:
        if self._obtain_img is None:
            return None
        extra = payload.get("Extra") if isinstance(payload.get("Extra"), Mapping) else {}
        meta = payload.get("Metadata") if isinstance(payload.get("Metadata"), Mapping) else {}
        tmdb_id = parse_plex_guids(extra.get("guids"))[0] or parse_plex_guids(meta.get("Guid"))[0]
        if tmdb_id is None:
            return None
        mtype = self._resolve_media_type(payload, card)
        for itype in (MediaImageType.Backdrop, MediaImageType.Poster):
            try:
                if url := _check_url(
                    self._obtain_img(mediaid=tmdb_id, mtype=mtype, image_type=itype), whitelist_only=False
                ):
                    return url
            except Exception as exc:  # noqa: BLE001
                logger.debug(f"Cirvel 补图失败：{exc}")
        return None

    def deliver_card(
        self,
        event_type: str,
        payload: Mapping[str, Any],
        *,
        fallback_server: Optional[str] = None,
        thumb_bytes: Optional[bytes] = None,
        endpoint: Optional[PlexServerEndpoint] = None,
    ) -> bool:
        if (
            not self.is_event_enabled(event_type)
            or (card := extract_card(payload)) is None
            or (notice_type := _notice_route(event_type, card)) is None
        ):
            return False
        if (prep := card_to_notification(card, notice_type=notice_type, fallback_footer=fallback_server)) is None:
            return False
        img_url = prep.image or (self._obtain_from_guids(payload, card) if event_type != "server.alert" else None)
        native_image, send_img = False, img_url
        try:
            if not send_img and event_type != "server.alert":
                extra = payload.get("Extra")
                art_path = str(extra.get("art_path") or "").strip() if isinstance(extra, Mapping) else ""
                raw_bytes = thumb_bytes or (
                    self._plex_api.fetch_art_bytes(endpoint, art_path)
                    if (art_path and endpoint and self._plex_api)
                    else None
                )
                if raw_bytes and (suffix := _detect_temp_image_suffix(raw_bytes)):
                    td = self._temp_dir()
                    td.mkdir(parents=True, exist_ok=True)
                    temp_file = td / f"{_TEMP_IMAGE_PREFIX}{secrets.token_hex(8)}{suffix}"
                    temp_file.write_bytes(raw_bytes)
                    self.cleanup_temp_images(keep_path=temp_file)
                    send_img, native_image = str(temp_file), True
            self._post_message_fn(
                mtype=MessageType.MediaServer,
                title=prep.title,
                text=prep.plain_text or None,
                image=send_img,
                native_image=native_image,
                rich_content=prep.content,
                notice_type=prep.notice_type,
            )
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 发送通知「{prep.title}」失败：{exc}")
            return False

    def send_release_summary(
        self,
        *,
        titles: list[str],
        file_count: int,
        freed_bytes: int,
        server_name: Optional[str] = None,
        poster: Optional[str] = None,
        guids: Sequence[str] = (),
        media_type: Optional[Literal["movie", "tv"]] = None,
    ) -> bool:
        if not self.delete_enabled or file_count <= 0:
            return False
        clean_titles = [t.strip() for t in titles if t and t.strip()]
        if freed_bytes > 0:
            freed_txt = format_size(freed_bytes)
            if len(clean_titles) == 1:
                title = f"《{clean_titles[0]}》已释放本地空间"
                if file_count > 1:
                    subtitle = f"移除 {file_count} 个本地文件，腾出 {freed_txt}，媒体库仍可播放 STRM 版本"
                else:
                    subtitle = f"移除本地文件，腾出 {freed_txt}，媒体库仍可播放 STRM 版本"
            elif len(clean_titles) > 1:
                title = f"已释放 {len(clean_titles)} 部影视的本地空间"
                subtitle = f"共移除 {file_count} 个本地文件，腾出 {freed_txt}，媒体库仍可播放 STRM 版本"
            else:
                title = f"已释放 {file_count} 个本地文件"
                subtitle = f"腾出 {freed_txt}，媒体库仍可播放 STRM 版本"
        else:
            if len(clean_titles) == 1:
                title = f"《{clean_titles[0]}》已移除本地版本"
            elif len(clean_titles) > 1:
                title = f"已移除 {len(clean_titles)} 部影视的本地版本"
            else:
                title = f"已移除 {file_count} 个本地文件"
            subtitle = "文件还有其他硬链接，暂未腾出空间，媒体库仍可播放 STRM 版本"
        quotes = (
            [
                {
                    "lines": [" · ".join(clean_titles[:5]) + (" 等" if len(clean_titles) > 5 else "")],
                    "expandable": False,
                }
            ]
            if len(clean_titles) > 1
            else []
        )
        card = {
            "kind": "deleted",
            "image_url": poster,
            "title": title,
            "subtitle": subtitle,
            "rows": [],
            "quotes": quotes,
            "footer": server_name or "Cirvel",
        }
        extra: dict[str, Any] = {"card": card}
        if cleaned_guids := [str(g).strip() for g in guids if isinstance(g, str) and str(g).strip()]:
            extra["guids"] = cleaned_guids
        payload: dict[str, Any] = {"Extra": extra}
        if media_type in {"movie", "tv"}:
            payload["Metadata"] = {"type": "show" if media_type == "tv" else "movie"}
        return self.deliver_card("media.deleted", payload, fallback_server=server_name)

    def send_test(self, *, server_name: Optional[str] = None) -> str:
        sample = {**_SAMPLE_MOVIE, "footer": (server_name or "").strip() or _SAMPLE_MOVIE["footer"]}
        prep = card_to_notification(sample, notice_type=NOTICE_TYPE_INGEST)
        assert prep is not None
        self._post_message_fn(
            mtype=MessageType.MediaServer,
            title=prep.title,
            text=prep.plain_text or None,
            image=prep.image,
            native_image=False,
            rich_content=prep.content,
            notice_type=prep.notice_type,
        )
        return prep.title
