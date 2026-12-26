"""
将 Cirvel 推送里排好的 Extra.card 转为 MoviePilot 通用结构化通知并交由宿主渠道发送。

卡片内容、合并与限流只在 Cirvel 做一份，插件只按 Extra.card 是否存在决定发不发与写不写动态；
通过 post_message(rich_content=NotificationContent(...), notice_type=...) 交由宿主按渠道排版，
不按渠道写分支、不带按钮/链接/rich_message，发送失败仅记日志不重试。
"""

from __future__ import annotations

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

from .cleanup_executor import parse_optional_int, split_title_year
from .schemas import RecentCleanupActivity

NOTICE_TYPE_INGEST = "ingest_library"
NOTICE_TYPE_INGEST_SUMMARY = "ingest_summary"
NOTICE_TYPE_PLAY = "media_play"
NOTICE_TYPE_ALERT = "server_alert"

_MAX_SEEN_PLAY_EVENTS = 256
_SUMMARY_COUNT_RE = re.compile(r"新增\s*(\d+)\s*部")

_SAMPLE_MOVIE_CARD: dict[str, Any] = {
    "kind": "movie",
    "image_url": "https://image.tmdb.org/t/p/w1280/xJHokMbljvjADYdit5fK5VQsXEG.jpg",
    "title": "星际穿越 (2014)",
    "subtitle": "新增科幻电影 · 评分 8.5 · 2 小时 49 分",
    "rows": [
        {"label": "画质", "value": "4K · 杜比视界 · HEVC"},
        {"label": "音轨", "value": "国语 · 英语 Atmos"},
        {"label": "字幕", "value": "简体中文"},
        {"label": "文件", "value": "62.4 GB · 本地 + STRM"},
    ],
    "quotes": [{"lines": ["近未来的地球已不适合耕种。前宇航员库珀告别女儿，穿过土星旁的虫洞，为人类寻找新的家园。"], "expandable": False}],
    "footer": "客厅 Plex",
}
_SAMPLE_SUMMARY_CARD: dict[str, Any] = {
    "kind": "summary",
    "image_url": "https://image.tmdb.org/t/p/w1280/xJHokMbljvjADYdit5fK5VQsXEG.jpg",
    "title": "新增 126 部影视",
    "rows": [],
    "quotes": [
        {"heading": "电影 84 部", "lines": ["星际穿越 · 千与千寻 · 盗梦空间 · 寄生虫 · 让子弹飞 等"], "expandable": False},
        {"heading": "电视剧 42 部 · 913 集", "lines": ["神探夏洛克 · 绝命毒师 · 琅琊榜 · 漫长的季节 · 黑镜 等"], "expandable": False},
    ],
    "footer": "客厅 Plex",
}
_SAMPLE_PLAY_CARD: dict[str, Any] = {
    "kind": "play",
    "image_url": "https://image.tmdb.org/t/p/w1280/xJHokMbljvjADYdit5fK5VQsXEG.jpg",
    "title": "星际穿越 (2014)",
    "subtitle": "小明开始播放",
    "rows": [
        {"label": "方式", "value": "直接播放 · 4K"},
        {"label": "设备", "value": "Apple TV · Infuse"},
        {"label": "地点", "value": "上海"},
    ],
    "quotes": [],
    "footer": "客厅 Plex",
}
_SAMPLE_ALERT_CARD: dict[str, Any] = {
    "kind": "alert",
    "title": "网盘触发限流",
    "subtitle": "已暂停播放，预计 18:30 恢复",
    "rows": [
        {"label": "范围", "value": "影响该网盘下的 STRM 播放"},
        {"label": "建议", "value": "稍等自动恢复，无需重启服务"},
    ],
    "quotes": [],
    "footer": "客厅 Plex",
}


def _safe_public_url(raw: Any) -> Optional[str]:
    if not isinstance(raw, str) or not (url := raw.strip()) or any(ch.isspace() for ch in url):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme.lower() in {"http", "https"} and parsed.hostname and parsed.username is None and parsed.password is None:
        return url
    return None


def extract_card(payload: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
    """从 Webhook 载荷中取出有效 Extra.card；无卡片表示按契约不通知也不写动态。"""
    extra = payload.get("Extra") if isinstance(payload, Mapping) else None
    card = extra.get("card") if isinstance(extra, Mapping) else None
    return card if isinstance(card, Mapping) and str(card.get("title") or "").strip() else None


def _notice_route_for_card(event_type: str, card: Mapping[str, Any]) -> Optional[tuple[str, str]]:
    """按事件名与卡片种类映射通知类型及副行字段标签。"""
    if event_type == "library.new":
        kind = str(card.get("kind") or "").strip().lower()
        return (NOTICE_TYPE_INGEST_SUMMARY if kind == "summary" else NOTICE_TYPE_INGEST), "入库"
    if event_type in {"media.play", "media.stop"}:
        return NOTICE_TYPE_PLAY, "播放"
    if event_type == "server.alert":
        return NOTICE_TYPE_ALERT, "故障"
    return None


@dataclass(frozen=True, slots=True)
class PreparedNotification:
    """已转为宿主结构化通知模型的待发条目，供全部带 card 的事件共用发送路径。"""

    notice_type: str
    title: str
    image: Optional[str]
    content: NotificationContent


def card_to_notification(
    card: Mapping[str, Any], *, notice_type: str, subtitle_label: str = "入库", fallback_footer: Optional[str] = None
) -> Optional[PreparedNotification]:
    """将 Cirvel 排好的 NotifyCard 通用转换为 MoviePilot NotificationContent。"""
    if not isinstance(card, Mapping) or not (title := str(card.get("title") or "").strip()):
        return None
    fields: list[NotificationField] = []
    if subtitle := str(card.get("subtitle") or "").strip():
        fields.append(NotificationField(label=subtitle_label, value=subtitle, full_width=True))
    for row in card.get("rows") if isinstance(card.get("rows"), list) else ():
        if isinstance(row, Mapping) and (label := str(row.get("label") or "").strip()) and (value := str(row.get("value") or "").strip()):
            fields.append(NotificationField(label=label, value=value, full_width=True))

    blocks: list[NotificationBlock] = []
    for quote in card.get("quotes") if isinstance(card.get("quotes"), list) else ():
        if not isinstance(quote, Mapping):
            continue
        heading = str(quote.get("heading") or "").strip() or None
        lines = [s for line in (quote.get("lines") if isinstance(quote.get("lines"), list) else ()) if (s := str(line or "").strip())]
        if lines:
            blocks.append(NotificationBlock(title=heading, text="\n".join(lines), collapsed=bool(quote.get("expandable", False))))
        elif heading:
            # 避免仅带 title 无 text 的块触发宿主 HTML 分节模式。
            blocks.append(NotificationBlock(title=None, text=heading))

    footer = str(card.get("footer") or "").strip() or (str(fallback_footer or "").strip() or None)
    return PreparedNotification(
        notice_type=notice_type,
        title=title,
        image=_safe_public_url(card.get("image_url")),
        content=NotificationContent(title=title, fields=fields, blocks=blocks, footer=footer),
    )


def _preferred_guid(guids: Any) -> Optional[str]:
    if not isinstance(guids, Sequence) or isinstance(guids, (str, bytes)):
        return None
    cleaned = [g.strip().lower() for g in guids if isinstance(g, str) and g.strip()]
    for prefix in ("tmdb://", "imdb://", "tvdb://"):
        if hit := next((g for g in cleaned if g.startswith(prefix)), None):
            return hit
    return cleaned[0] if cleaned else None


def extract_library_new_stat_items(payload: Mapping[str, Any]) -> tuple[list[str], int]:
    """从 library.new 载荷提取按天去重的规范部键（电影按片、剧集按季）及无明细汇总的回退部数。"""
    extra = payload.get("Extra") if isinstance(payload.get("Extra"), Mapping) else {}
    meta = payload.get("Metadata") if isinstance(payload.get("Metadata"), Mapping) else {}
    card = extra.get("card") if isinstance(extra.get("card"), Mapping) else {}
    kind = str(extra.get("kind") or meta.get("type") or card.get("kind") or "").strip().lower()

    def _movie_key(guids: Any, title: Any, year: Any) -> Optional[str]:
        if gid := _preferred_guid(guids):
            return f"movie:{gid}"
        t, y = split_title_year(str(title or "").strip(), parse_optional_int(year))
        return f"movie:{t.casefold()}:{y or ''}" if t else None

    def _show_key(guids: Any, title: Any, year: Any, season: Any) -> Optional[str]:
        sec = parse_optional_int(season)
        sec_tag = f":s{sec}" if sec is not None else ""
        if gid := _preferred_guid(guids):
            return f"show:{gid}{sec_tag}"
        t, y = split_title_year(str(title or "").strip(), parse_optional_int(year))
        return f"show:{t.casefold()}:{y or ''}{sec_tag}" if t else None

    if kind == "summary":
        keys: list[str] = []
        if isinstance(raw_movies := extra.get("movies"), list):
            for mv in raw_movies:
                if isinstance(mv, Mapping) and (k := _movie_key(mv.get("guids"), mv.get("title"), mv.get("year"))):
                    keys.append(k)
        if isinstance(raw_shows := extra.get("shows"), list):
            for sh in raw_shows:
                if isinstance(sh, Mapping) and (k := _show_key(sh.get("guids"), sh.get("title"), sh.get("year"), sh.get("season"))):
                    keys.append(k)
        keys = list(dict.fromkeys(keys))
        declared = (parse_optional_int(extra.get("movie_count")) or 0) + (parse_optional_int(extra.get("show_count")) or 0)
        return keys, (max(0, declared - len(keys)) if declared > 0 else 0)

    guids = extra.get("guids") or [g.get("id") for g in (meta.get("Guid") or ()) if isinstance(g, Mapping)]
    if kind == "movie":
        k = _movie_key(guids, meta.get("title") or card.get("title"), meta.get("year"))
        return ([k] if k else []), 0
    if kind in {"episode", "season", "show"}:
        season = extra.get("season") if extra.get("season") is not None else meta.get("parentIndex")
        show_title = meta.get("grandparentTitle") or meta.get("title") or card.get("title")
        k = _show_key(guids, show_title, meta.get("year"), season)
        return ([k] if k else []), 0
    return [], 0


def _summary_item_count(card: Mapping[str, Any], extra: Optional[Mapping[str, Any]]) -> int:
    if isinstance(extra, Mapping):
        mc = parse_optional_int(extra.get("movie_count")) or 0
        sc = parse_optional_int(extra.get("show_count")) or 0
        if mc + sc > 0:
            return mc + sc
        movies = extra.get("movies") if isinstance(extra.get("movies"), list) else ()
        shows = extra.get("shows") if isinstance(extra.get("shows"), list) else ()
        if len(movies) + len(shows) > 0:
            return len(movies) + len(shows)
    if m := _SUMMARY_COUNT_RE.search(str(card.get("title") or "")):
        return max(1, int(m.group(1)))
    return 1


def build_card_activity(
    card: Mapping[str, Any],
    *,
    event_id: str,
    completed_at: float,
    kind: Literal["library_new", "server_alert"] = "library_new",
    extra: Optional[Mapping[str, Any]] = None,
    year: Optional[int] = None,
) -> RecentCleanupActivity:
    """依据 Extra.card 构造面向界面的入库或故障动态：标题剥离年份、横图进 backdrop、汇总写真实部数。"""
    is_alert = kind == "server_alert"
    raw_title = str(card.get("title") or "").strip() or ("服务故障" if is_alert else "新入库")
    clean_title, act_year = split_title_year(raw_title, year)
    kind_raw = str(card.get("kind") or "").strip().lower()
    is_summary = (not is_alert) and kind_raw == "summary"
    media_type: Optional[Literal["movie", "tv"]] = (
        None
        if (is_alert or is_summary)
        else ("movie" if kind_raw == "movie" else ("tv" if kind_raw in {"episode", "season"} else None))
    )
    subtitle = str(card.get("subtitle") or "").strip()
    rows = card.get("rows") if isinstance(card.get("rows"), list) else ()
    if is_alert:
        if subtitle:
            summary = subtitle
        else:
            row_vals = [v for row in rows if isinstance(row, Mapping) and (v := str(row.get("value") or "").strip())]
            summary = "，".join(row_vals[:2]) if row_vals else "收到故障提醒"
        return RecentCleanupActivity(
            activity_id=f"alert:{event_id}", kind="server_alert", title=clean_title, year=act_year,
            media_type=None, summary=summary, completed_at=completed_at,
        )
    quality = next(
        (str(row.get("value") or "").strip() for row in rows if isinstance(row, Mapping) and str(row.get("label") or "").strip() == "画质"),
        "",
    )
    if subtitle:
        summary = f"{subtitle}（{quality}）" if quality else subtitle
    else:
        headings = [h for q in (card.get("quotes") if isinstance(card.get("quotes"), list) else ()) if isinstance(q, Mapping) and (h := str(q.get("heading") or "").strip())]
        base = "，".join(headings) if headings else "已入库"
        summary = f"{base}（{quality}）" if quality else base
    # 通知卡片的 image_url 为 16:9 横图，仅入 backdrop，不放竖图字段 poster；汇总卡不用单片图冒充。
    backdrop = None if is_summary else _safe_public_url(card.get("image_url"))
    item_count = _summary_item_count(card, extra) if is_summary else 1
    return RecentCleanupActivity(
        activity_id=f"ingest:{event_id}", kind="library_new", title=clean_title, year=None if is_summary else act_year,
        media_type=media_type, poster=None, backdrop=backdrop, item_count=item_count,
        summary=summary, completed_at=completed_at,
    )


def build_plugin_notification_types() -> list[PluginNotificationType]:
    """静态声明 Cirvel 通知类型及入库、汇总、播放、故障卡片预览样本。"""
    movie = card_to_notification(_SAMPLE_MOVIE_CARD, notice_type=NOTICE_TYPE_INGEST)
    summary = card_to_notification(_SAMPLE_SUMMARY_CARD, notice_type=NOTICE_TYPE_INGEST_SUMMARY)
    play = card_to_notification(_SAMPLE_PLAY_CARD, notice_type=NOTICE_TYPE_PLAY, subtitle_label="播放")
    alert = card_to_notification(_SAMPLE_ALERT_CARD, notice_type=NOTICE_TYPE_ALERT, subtitle_label="故障")
    assert movie is not None and summary is not None and play is not None and alert is not None
    return [
        PluginNotificationType(
            type=NOTICE_TYPE_INGEST, name="入库通知", description="电影或剧集入库就绪时发送，同一季多集自动合并",
            sample=PluginNotificationSample(title=movie.title, text=movie.content.plain_text(), image=movie.image, content=movie.content),
        ),
        PluginNotificationType(
            type=NOTICE_TYPE_INGEST_SUMMARY, name="大批入库汇总", description="一次入库大量影视时合并发送汇总",
            sample=PluginNotificationSample(title=summary.title, text=summary.content.plain_text(), image=summary.image, content=summary.content),
        ),
        PluginNotificationType(
            type=NOTICE_TYPE_PLAY, name="播放通知", description="成员开始或停止播放时发送",
            sample=PluginNotificationSample(title=play.title, text=play.content.plain_text(), image=play.image, content=play.content),
        ),
        PluginNotificationType(
            type=NOTICE_TYPE_ALERT, name="故障提醒", description="网盘限流暂停或媒体库目录不可用时发送",
            sample=PluginNotificationSample(title=alert.title, text=alert.content.plain_text(), image=alert.image, content=alert.content),
        ),
    ]


class IngestNotifyManager:
    """管理入库、播放与故障通知开关、后台单次投递与测试发送（失败仅记日志不重试）。"""

    def __init__(self, *, post_message_fn: Callable[..., Any], wake_worker: Callable[[], None] = lambda: None) -> None:
        self._post_message_fn, self._wake_worker = post_message_fn, wake_worker
        self._lock = threading.RLock()
        self._enabled = False
        self._play_enabled = False
        self._alert_enabled = False
        self._pending: deque[PreparedNotification] = deque()
        self._seen_play_order: deque[str] = deque(maxlen=_MAX_SEEN_PLAY_EVENTS)
        self._seen_play_set: set[str] = set()

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def play_enabled(self) -> bool:
        with self._lock:
            return self._play_enabled

    @property
    def alert_enabled(self) -> bool:
        with self._lock:
            return self._alert_enabled

    def is_event_enabled(self, event_type: str) -> bool:
        with self._lock:
            if event_type == "library.new":
                return self._enabled
            if event_type in {"media.play", "media.stop"}:
                return self._play_enabled
            if event_type == "server.alert":
                return self._alert_enabled
            return False

    def configure(self, *, enabled: bool, play_enabled: bool = False, alert_enabled: bool = False) -> None:
        with self._lock:
            self._enabled = bool(enabled)
            self._play_enabled = bool(play_enabled)
            self._alert_enabled = bool(alert_enabled)
            if not (self._enabled or self._play_enabled or self._alert_enabled):
                self._pending.clear()

    def has_pending(self) -> bool:
        with self._lock:
            return bool(self._pending)

    def enqueue_card(
        self,
        event_type: str,
        card: Mapping[str, Any],
        *,
        fallback_server: Optional[str] = None,
        event_id: Optional[str] = None,
    ) -> bool:
        """将卡片转为待发通知并入队，立刻返回；播放事件按 event_id 在内存去重。"""
        if not self.is_event_enabled(event_type) or (route := _notice_route_for_card(event_type, card)) is None:
            return False
        prepared = card_to_notification(card, notice_type=route[0], subtitle_label=route[1], fallback_footer=fallback_server)
        if prepared is None:
            return False
        with self._lock:
            if not self.is_event_enabled(event_type):
                return False
            if event_type in {"media.play", "media.stop"} and event_id:
                if event_id in self._seen_play_set:
                    return False
                if len(self._seen_play_order) == self._seen_play_order.maxlen:
                    self._seen_play_set.discard(self._seen_play_order.popleft())
                self._seen_play_order.append(event_id)
                self._seen_play_set.add(event_id)
            self._pending.append(prepared)
        self._wake_worker()
        return True

    def _deliver(self, item: PreparedNotification) -> None:
        self._post_message_fn(
            mtype=MessageType.MediaServer, title=item.title, image=item.image, rich_content=item.content, notice_type=item.notice_type
        )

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

    def send_test(self, *, server_name: Optional[str] = None) -> str:
        """使用电影示例卡片发送一条测试通知，供接口与配置页开关共用。"""
        card = {**_SAMPLE_MOVIE_CARD, "footer": (server_name or "").strip() or _SAMPLE_MOVIE_CARD["footer"]}
        prepared = card_to_notification(card, notice_type=NOTICE_TYPE_INGEST)
        assert prepared is not None
        self._deliver(prepared)
        return prepared.title
