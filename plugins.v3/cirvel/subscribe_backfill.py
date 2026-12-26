"""
将 Plex 媒体库里已有的剧集补进 MoviePilot 订阅已下载记录。

只通过宿主 SubscribeChain.backfill_existing_episodes 写入，不直接操作订阅表；
支持新建订阅、打开或重新启用开关时全量补一次（真正跑完一轮才记已完成）与后台处理 Cirvel library.new 推送。
查不到或查询出错时不清空已有记录，失败项隔 10 分钟重试，洗版订阅直接交给宿主函数处理。
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Optional

from app.chain.subscribe import SubscribeChain
from app.schemas.types import MediaSource, MediaType
from app.sdk.logging import logger

from .cleanup_executor import as_mapping, parse_optional_int, parse_positive_int, split_title_year
from .client import CirvelHttpClient, PlexClientError, PlexServerEndpoint, PlexShowSummary, fold_name, parse_plex_guids
from .schemas import PlexServerStatus, SubscribeBackfillActivity, SubscribeBackfillStatus

DEFAULT_RETRY_DELAY_SECONDS = 600.0
_MAX_RECENT_ACTIVITIES = 100


def _fold_title(value: Optional[str]) -> str:
    text = str(value or "").strip()
    return fold_name(text) if text else ""


def format_episode_span(episodes: Sequence[int]) -> str:
    """将集号列表格式化为紧凑中文区间（不含前后缀），如「第 1 至 12 集」。"""
    nums = sorted({int(ep) for ep in episodes if isinstance(ep, int) and not isinstance(ep, bool) and ep > 0})
    if not nums:
        return ""
    ranges: list[str] = []
    start = prev = nums[0]
    for ep in nums[1:]:
        if ep == prev + 1:
            prev = ep
        else:
            ranges.append(f"{start}" if start == prev else f"{start} 至 {prev}")
            start = prev = ep
    ranges.append(f"{start}" if start == prev else f"{start} 至 {prev}")
    return f"第 {'、'.join(ranges)} 集"


def format_season_label(season: Optional[int]) -> Optional[str]:
    """格式化季号展示文案：第 0 季写「特别篇」，正整数写「第 N 季」。"""
    if season is None or isinstance(season, bool) or season < 0:
        return None
    return "特别篇" if season == 0 else f"第 {season} 季"


def format_episode_ranges(episodes: Sequence[int]) -> str:
    """将集号列表格式化为紧凑中文说明，如「已有第 1 至 12 集，不再重复下载」。"""
    span = format_episode_span(episodes)
    return f"已有{span}，不再重复下载" if span else ""


def _subscription_title(subscribe: Any) -> tuple[str, Optional[int]]:
    raw_name = str(subscribe.name or "").strip() or f"订阅 #{subscribe.id}"
    name, year = split_title_year(raw_name, parse_positive_int(subscribe.year))
    label = format_season_label(subscribe.season)
    return (f"{name} · {label}" if label else name), year


def _show_matches_subscription(show: PlexShowSummary, subscribe: Any) -> bool:
    """按外部编号核对剧目与订阅；同来源编号冲突拒绝，按片名回退时须两边都有年份且相等。"""
    source = subscribe.media_source
    media_id = str(subscribe.media_id or "").strip()
    if source and media_id:
        if source == MediaSource.TMDB and show.tmdb_id is not None and media_id.isdigit():
            return show.tmdb_id == int(media_id)
        if source == MediaSource.IMDb and show.imdb_id is not None:
            return show.imdb_id.casefold() == media_id.casefold()
        if source == MediaSource.TVDB and show.tvdb_id is not None:
            return show.tvdb_id == media_id

    sub_title = _fold_title(subscribe.name)
    if not sub_title:
        return False
    show_titles = {_fold_title(show.title), _fold_title(show.original_title)} - {""}
    if sub_title not in show_titles:
        return False
    sub_year = parse_positive_int(subscribe.year)
    return sub_year is not None and show.year is not None and sub_year == show.year


def _season_matches_subscription(subscribe: Any, season: Optional[int]) -> bool:
    if season is None:
        return False
    return int(subscribe.season) == int(season) if subscribe.season is not None else int(season) == 1


@dataclass(frozen=True, slots=True)
class _ParsedLibraryNew:
    show: PlexShowSummary
    season: int
    episodes: tuple[int, ...]


def _parse_library_new_payload(payload: Mapping[str, Any]) -> Optional[_ParsedLibraryNew]:
    if not isinstance(payload, Mapping):
        return None
    event_name = str(payload.get("event") or "").strip().lower()
    if event_name and event_name != "library.new":
        return None
    meta = payload.get("Metadata") if isinstance(payload.get("Metadata"), Mapping) else {}
    extra = payload.get("Extra") if isinstance(payload.get("Extra"), Mapping) else {}
    if str(extra.get("kind") or meta.get("type") or "").strip().lower() in {"movie", "summary"}:
        return None
    season = parse_optional_int(extra.get("season"))
    if season is None:
        return None
    raw_eps = extra.get("episodes")
    if not isinstance(raw_eps, Sequence) or isinstance(raw_eps, (str, bytes)):
        return None
    episodes = tuple(sorted({ep for x in raw_eps if (ep := parse_positive_int(x)) is not None}))
    if not episodes:
        return None
    tmdb_id, imdb_id, tvdb_id = parse_plex_guids(extra.get("guids"))
    title = str(meta.get("grandparentTitle") or "").strip()
    if not tmdb_id and not imdb_id and not tvdb_id and not _fold_title(title):
        return None
    show = PlexShowSummary("", title, None, parse_positive_int(meta.get("year")), tmdb_id, imdb_id, tvdb_id)
    return _ParsedLibraryNew(show=show, season=season, episodes=episodes)


class SubscribeBackfillManager:
    """管理已有剧集补进订阅的触发、队列调度、查询与动态记录。"""

    def __init__(
        self,
        *,
        client: CirvelHttpClient,
        subscribe_chain_factory: Callable[[], Any] = SubscribeChain,
        mark_full_backfill_done: Callable[[], None] = lambda: None,
        save_log: Callable[[dict[str, Any]], None] = lambda _: None,
        wake_worker: Callable[[], None] = lambda: None,
        clock: Callable[[], float] = time.time,
        retry_delay_seconds: float = DEFAULT_RETRY_DELAY_SECONDS,
    ) -> None:
        self._client = client
        self._subscribe_chain_factory = subscribe_chain_factory
        self._mark_full_backfill_done = mark_full_backfill_done
        self._save_log, self._wake_worker, self._clock = save_log, wake_worker, clock
        self._retry_delay_seconds = max(1.0, float(retry_delay_seconds))

        self._lock = threading.RLock()
        self._enabled = True
        self._full_backfill_requested = False
        self._pending_subscribe_ids: list[int] = []
        self._pending_subscribe_set: set[int] = set()
        self._pending_library_new: deque[_ParsedLibraryNew] = deque()
        self._retry_after = 0.0
        self._recent: deque[SubscribeBackfillActivity] = deque(maxlen=_MAX_RECENT_ACTIVITIES)

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def configure(self, *, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled)
            if not self._enabled:
                self._full_backfill_requested = False
                self._pending_subscribe_ids.clear()
                self._pending_subscribe_set.clear()
                self._pending_library_new.clear()
                self._retry_after = 0.0

    def load_persisted(self, raw: Any) -> None:
        loaded: list[SubscribeBackfillActivity] = []
        for item in (raw.get("recent_activities") or () if isinstance(raw, dict) else ()):
            if isinstance(item, dict):
                try:
                    loaded.append(SubscribeBackfillActivity.model_validate(item))
                except Exception:  # noqa: BLE001
                    continue
        with self._lock:
            self._recent = deque(loaded[-_MAX_RECENT_ACTIVITIES:], maxlen=_MAX_RECENT_ACTIVITIES)

    def _persist_log(self) -> None:
        with self._lock:
            payload = {"recent_activities": [a.model_dump(mode="json") for a in self._recent]}
        try:
            self._save_log(payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 保存订阅补集动态失败：{exc}")

    def _record_activity(self, subscribe: Any, accepted: Sequence[int]) -> Optional[SubscribeBackfillActivity]:
        nums = sorted({int(ep) for ep in accepted if isinstance(ep, int) and not isinstance(ep, bool) and ep > 0})
        if not nums:
            return None
        now = self._clock()
        sub_title, sub_year = _subscription_title(subscribe)
        poster = str(subscribe.poster or "").strip() or None
        activity = SubscribeBackfillActivity(
            activity_id=f"sub:{subscribe.id}:{int(now * 1000)}",
            subscribe_id=int(subscribe.id),
            title=sub_title,
            year=sub_year,
            poster=poster,
            season=subscribe.season,
            episodes=nums,
            summary=format_episode_ranges(nums),
            completed_at=now,
        )
        with self._lock:
            self._recent.append(activity)
        self._persist_log()
        return activity

    def get_status(self) -> SubscribeBackfillStatus:
        with self._lock:
            return SubscribeBackfillStatus(
                enabled=self._enabled,
                recent_activities=list(reversed([a.model_copy(deep=True) for a in self._recent])),
            )

    def has_pending(self) -> bool:
        with self._lock:
            return self._enabled and (
                self._full_backfill_requested or bool(self._pending_subscribe_ids) or bool(self._pending_library_new)
            )

    def next_wait_seconds(self) -> Optional[float]:
        now = self._clock()
        with self._lock:
            if not self._enabled:
                return None
            if self._pending_library_new:
                return 0.0
            if (self._full_backfill_requested or self._pending_subscribe_ids) and self._retry_after > now:
                return self._retry_after - now
            return None

    def request_full_backfill(self) -> None:
        with self._lock:
            if not self._enabled:
                return
            self._full_backfill_requested = True
            self._retry_after = 0.0
        self._wake_worker()

    def enqueue_subscribe_added(self, event_data: Any) -> bool:
        if not self.enabled:
            return False
        sub_id = parse_positive_int(as_mapping(event_data).get("subscribe_id"))
        if sub_id is None:
            return False
        with self._lock:
            if sub_id not in self._pending_subscribe_set:
                self._pending_subscribe_ids.append(sub_id)
                self._pending_subscribe_set.add(sub_id)
            self._retry_after = 0.0
        self._wake_worker()
        return True

    def enqueue_library_new(self, payload: Mapping[str, Any]) -> bool:
        """入队时一次性解析 library.new 推送，入口立即返回不阻塞事件循环。"""
        if not self.enabled:
            return False
        parsed = _parse_library_new_payload(payload)
        if parsed is None:
            return False
        with self._lock:
            self._pending_library_new.append(parsed)
        self._wake_worker()
        return True

    def _apply_backfill(self, chain: Any, subscribe: Any, episodes: Sequence[int]) -> bool:
        nums = sorted({int(ep) for ep in episodes if isinstance(ep, int) and not isinstance(ep, bool) and ep > 0})
        if not nums:
            return True
        try:
            summary = chain.backfill_existing_episodes(subscribe, nums, priority=None, scene="cirvel")
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 补订阅「{subscribe.name}」(id={subscribe.id}) 已有集数失败：{exc}")
            return False
        accepted = summary.get("accepted") if isinstance(summary, Mapping) else None
        if accepted:
            activity = self._record_activity(subscribe, accepted)
            if activity is not None:
                logger.info(f"Cirvel 订阅补集：{activity.title}，{activity.summary}")
        return True

    @staticmethod
    def _synced_show_sections(
        servers: Sequence[PlexServerStatus], endpoints_by_name: Mapping[str, PlexServerEndpoint]
    ) -> list[tuple[PlexServerStatus, PlexServerEndpoint, str]]:
        return [
            (srv, endpoints_by_name[srv.name], lib.id)
            for srv in servers
            if srv.libraries_synced_at is not None and srv.libraries_error is None and srv.name in endpoints_by_name
            for lib in srv.libraries
            if lib.type == "show"
        ]

    def _query_and_backfill(
        self,
        subscribes: Sequence[Any],
        *,
        chain: Any,
        synced_sections: Sequence[tuple[PlexServerStatus, PlexServerEndpoint, str]],
        should_stop: Callable[[], bool] = lambda: False,
    ) -> tuple[set[int], bool]:
        """返回 ``(failed_sub_ids, all_ok)``；任一库或宿主写回出错即标为未完成。"""
        tv_subs = [s for s in subscribes if s is not None and s.type == MediaType.TV.value]
        if not tv_subs:
            return set(), True

        all_ok = True
        section_shows: list[tuple[PlexServerStatus, PlexServerEndpoint, str, list[PlexShowSummary]]] = []
        for srv, ep, sec_id in synced_sections:
            if should_stop():
                return {int(s.id) for s in tv_subs}, False
            try:
                shows = self._client.fetch_section_shows(ep, sec_id)
            except PlexClientError as exc:
                logger.warning(f"Cirvel 查询 Plex「{srv.name}」剧集库（section={sec_id}）失败，跳过本库补集：{exc}")
                all_ok = False
                continue
            if shows:
                section_shows.append((srv, ep, sec_id, shows))

        if not section_shows:
            return ({int(s.id) for s in tv_subs} if not all_ok else set()), all_ok

        episodes_cache: dict[tuple[str, str, str], Optional[dict[int, list[int]]]] = {}
        failed_ids: set[int] = set() if all_ok else {int(s.id) for s in tv_subs}
        for sub in tv_subs:
            if should_stop():
                failed_ids.add(int(sub.id))
                return failed_ids, False
            target_season = int(sub.season) if sub.season is not None else 1
            found: set[int] = set()
            sub_ok = all_ok
            for srv, ep, sec_id, shows in section_shows:
                if should_stop():
                    failed_ids.add(int(sub.id))
                    return failed_ids, False
                for show in shows:
                    if not _show_matches_subscription(show, sub):
                        continue
                    ckey = (srv.name, sec_id, show.rating_key)
                    if ckey not in episodes_cache:
                        try:
                            episodes_cache[ckey] = self._client.fetch_show_season_episodes(ep, sec_id, show.rating_key)
                        except PlexClientError as exc:
                            logger.warning(f"Cirvel 查询 Plex「{srv.name}」剧集「{show.title}」分集失败，跳过：{exc}")
                            episodes_cache[ckey] = None
                            all_ok = sub_ok = False
                    if episodes_cache[ckey] is None:
                        sub_ok = False
                    elif season_map := episodes_cache[ckey]:
                        found.update(season_map.get(target_season) or ())
            if found and not self._apply_backfill(chain, sub, sorted(found)):
                all_ok = sub_ok = False
            if not sub_ok:
                failed_ids.add(int(sub.id))
        return failed_ids, all_ok

    def _run_full_backfill(
        self,
        servers: Sequence[PlexServerStatus],
        endpoints_by_name: Mapping[str, PlexServerEndpoint],
        should_stop: Callable[[], bool],
    ) -> bool:
        synced = self._synced_show_sections(servers, endpoints_by_name)
        if not self.enabled or should_stop() or not synced:
            return False
        chain = self._subscribe_chain_factory()
        try:
            subscribes = list(chain.subscription_repository.list() or ())
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 读取当前订阅列表失败：{exc}")
            return False
        _, all_ok = self._query_and_backfill(subscribes, chain=chain, synced_sections=synced, should_stop=should_stop)
        return all_ok

    def _run_subscription_ids(
        self,
        subscribe_ids: Sequence[int],
        servers: Sequence[PlexServerStatus],
        endpoints_by_name: Mapping[str, PlexServerEndpoint],
        should_stop: Callable[[], bool],
    ) -> set[int]:
        synced = self._synced_show_sections(servers, endpoints_by_name)
        if not self.enabled or not subscribe_ids or should_stop() or not synced:
            return set(subscribe_ids)
        chain = self._subscribe_chain_factory()
        subscribes: list[Any] = []
        failed_reads: set[int] = set()
        for sid in dict.fromkeys(subscribe_ids):
            try:
                if (sub := chain.subscription_repository.get(sid)) is not None:
                    subscribes.append(sub)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 读取订阅 {sid} 失败：{exc}")
                failed_reads.add(sid)
        failed_backfill, _ = self._query_and_backfill(
            subscribes, chain=chain, synced_sections=synced, should_stop=should_stop
        )
        return failed_reads | failed_backfill

    def _apply_library_new(self, item: _ParsedLibraryNew) -> None:
        chain = self._subscribe_chain_factory()
        try:
            all_subs = list(chain.subscription_repository.list() or ())
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 处理 library.new 时读取订阅列表失败：{exc}")
            return
        for sub in all_subs:
            if sub.type == MediaType.TV.value and _season_matches_subscription(sub, item.season) and _show_matches_subscription(item.show, sub):
                self._apply_backfill(chain, sub, item.episodes)

    def process_pending(
        self,
        *,
        servers: Sequence[PlexServerStatus],
        endpoints_by_name: Mapping[str, PlexServerEndpoint],
        should_stop: Callable[[], bool] = lambda: False,
    ) -> Optional[float]:
        """后台消费 library.new 推送、全量补集与新订阅补集；失败项 10 分钟后重试。"""
        if not self.enabled or should_stop():
            return None

        # 1. 先消费后台 library.new 推送队列（自带集号，不依赖 Plex 同步）。
        while not should_stop():
            with self._lock:
                item = self._pending_library_new.popleft() if self._pending_library_new else None
            if item is None:
                break
            try:
                self._apply_library_new(item)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 后台处理 library.new 补集出错：{exc}")

        if should_stop() or not self._synced_show_sections(servers, endpoints_by_name):
            return self.next_wait_seconds()

        now = self._clock()
        with self._lock:
            if self._retry_after > now:
                return self._retry_after - now
            run_full, queued_ids = self._full_backfill_requested, list(self._pending_subscribe_ids)

        if run_full:
            completed = self._run_full_backfill(servers, endpoints_by_name, should_stop)
            if completed:
                with self._lock:
                    self._full_backfill_requested = False
                    self._retry_after = 0.0
                    covered = set(queued_ids)
                    self._pending_subscribe_ids = [sid for sid in self._pending_subscribe_ids if sid not in covered]
                    self._pending_subscribe_set.difference_update(covered)
                self._mark_full_backfill_done()
            else:
                with self._lock:
                    self._retry_after = self._clock() + self._retry_delay_seconds
            return self.next_wait_seconds()

        if queued_ids:
            failed_ids = self._run_subscription_ids(queued_ids, servers, endpoints_by_name, should_stop)
            succeeded = set(queued_ids) - failed_ids
            with self._lock:
                if succeeded:
                    self._pending_subscribe_ids = [sid for sid in self._pending_subscribe_ids if sid not in succeeded]
                    self._pending_subscribe_set.difference_update(succeeded)
                self._retry_after = (self._clock() + self._retry_delay_seconds) if failed_ids else 0.0
        return self.next_wait_seconds()
