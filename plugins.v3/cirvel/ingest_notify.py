"""
将 Cirvel 推送里排好的 Extra.card 转为 MoviePilot 通用结构化通知并交由宿主渠道发送。

卡片内容、合并与限流只在 Cirvel 做一份，插件只按 Extra.card 是否存在决定发不发与写不写动态；
通过 post_message(rich_content=NotificationContent(...), notice_type=...) 交由宿主按渠道排版，
不按渠道写分支、不带按钮/链接/rich_message，发送失败仅记日志不重试。
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable, Mapping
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

from .schemas import RecentCleanupActivity

NOTICE_TYPE_INGEST = "ingest_library"
NOTICE_TYPE_INGEST_SUMMARY = "ingest_summary"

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
    """按事件名与卡片种类映射通知类型及副行字段标签（后续其他带 card 事件直接在此追加）。"""
    if event_type == "library.new":
        kind = str(card.get("kind") or "").strip().lower()
        return (NOTICE_TYPE_INGEST_SUMMARY if kind == "summary" else NOTICE_TYPE_INGEST), "入库"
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


def build_card_activity(card: Mapping[str, Any], *, event_id: str, completed_at: float) -> RecentCleanupActivity:
    """仅依据 Extra.card 的标题、副行与画质行拼出一条面向界面的「入库」最近动态。"""
    title = str(card.get("title") or "").strip() or "新入库"
    kind_raw = str(card.get("kind") or "").strip().lower()
    media_type: Optional[Literal["movie", "tv"]] = "movie" if kind_raw == "movie" else ("tv" if kind_raw in {"episode", "season"} else None)
    subtitle = str(card.get("subtitle") or "").strip()
    quality = next(
        (str(row.get("value") or "").strip() for row in (card.get("rows") if isinstance(card.get("rows"), list) else ())
         if isinstance(row, Mapping) and str(row.get("label") or "").strip() == "画质"),
        "",
    )
    if subtitle:
        summary = f"{subtitle}（{quality}）" if quality else subtitle
    else:
        headings = [h for q in (card.get("quotes") if isinstance(card.get("quotes"), list) else ()) if isinstance(q, Mapping) and (h := str(q.get("heading") or "").strip())]
        base = "，".join(headings) if headings else "已入库"
        summary = f"{base}（{quality}）" if quality else base
    return RecentCleanupActivity(
        activity_id=f"ingest:{event_id}", kind="library_new", title=title, media_type=media_type, summary=summary, completed_at=completed_at,
    )


def build_plugin_notification_types() -> list[PluginNotificationType]:
    """静态声明 Cirvel 通知类型及电影、汇总两份卡片预览样本。"""
    movie = card_to_notification(_SAMPLE_MOVIE_CARD, notice_type=NOTICE_TYPE_INGEST)
    summary = card_to_notification(_SAMPLE_SUMMARY_CARD, notice_type=NOTICE_TYPE_INGEST_SUMMARY)
    assert movie is not None and summary is not None
    return [
        PluginNotificationType(
            type=NOTICE_TYPE_INGEST, name="入库通知", description="电影或剧集入库就绪时发送，同一季多集自动合并",
            sample=PluginNotificationSample(title=movie.title, text=movie.content.plain_text(), image=movie.image, content=movie.content),
        ),
        PluginNotificationType(
            type=NOTICE_TYPE_INGEST_SUMMARY, name="大批入库汇总", description="一次入库大量影视时合并发送汇总",
            sample=PluginNotificationSample(title=summary.title, text=summary.content.plain_text(), image=summary.image, content=summary.content),
        ),
    ]


class IngestNotifyManager:
    """管理入库通知开关、后台单次投递与测试发送（去重复用最近动态存储，失败仅记日志不重试）。"""

    def __init__(self, *, post_message_fn: Callable[..., Any], wake_worker: Callable[[], None] = lambda: None) -> None:
        self._post_message_fn, self._wake_worker = post_message_fn, wake_worker
        self._lock = threading.RLock()
        self._enabled = False
        self._pending: deque[PreparedNotification] = deque()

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

    def enqueue_card(self, event_type: str, card: Mapping[str, Any], *, fallback_server: Optional[str] = None) -> bool:
        """将已通过去重的卡片转为待发通知并入队，立刻返回。"""
        if not self.enabled or (route := _notice_route_for_card(event_type, card)) is None:
            return False
        prepared = card_to_notification(card, notice_type=route[0], subtitle_label=route[1], fallback_footer=fallback_server)
        if prepared is None:
            return False
        with self._lock:
            if not self._enabled:
                return False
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
