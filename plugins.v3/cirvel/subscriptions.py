"""
通用订阅查询/动作接口、剧集组汇总与 Plex 删空自动取消订阅。

同时服务于 Cirvel 跨仓线协议（POST /subscriptions/query、/subscriptions/action、/episode-groups）
与本地入库补订阅（library.SubscribeBackfill 共用 match_subscriptions 作品匹配纯函数）。
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Optional
from urllib.parse import urlencode, urlsplit

from app.application.subscription.contract import SubscriptionIdentityConflictError
from app.application.subscription.delete import SubscribeDeletionActor
from app.application.subscription.mutation import SubscriptionActor
from app.schemas.types import MediaSource, MediaType, MessageType
from app.sdk.config import settings as host_settings
from app.sdk.logging import logger

from .history import fetch_latest_tv_episode_groups
from .plex_api import PlexApi, PlexClientError, PlexServerEndpoint
from .schemas import IntegrationEvent, MediaTypeKind, PlexServerStatus
from .store import (
    extract_guids_with_path_fallback,
    fold_name,
    format_season_label,
    is_ascii_digits,
    normalize_media_source,
    parse_positive_int,
    parse_work_guids,
    record_media_type,
    split_title_year,
)

MAX_QUERY_ITEMS = 50
_ALLOWED_ACTIONS = frozenset({"subscribe", "backfill_missing", "upgrade", "search", "resume", "cancel"})
_IMDB_ID_RE = re.compile(r"^tt\d+$", re.IGNORECASE)
SubscriptionMode = Literal["none", "subscribe", "upgrade"]


class SubscriptionApiError(RuntimeError):
    """公开订阅接口的可预期业务或入参错误，携带 HTTP 状态码与错误码。"""

    def __init__(self, status_code: int, error: str, message: str = "") -> None:
        super().__init__(message or error)
        self.status_code = status_code
        self.error = error
        self.message = message


@dataclass(frozen=True, slots=True)
class WorkIdentity:
    """宿主中立的作品身份（电影或剧集某一季）。"""

    media_type: MediaTypeKind
    tmdb_id: Optional[int] = None
    imdb_id: Optional[str] = None
    tvdb_id: Optional[str] = None
    douban_id: Optional[str] = None
    title: Optional[str] = None
    year: Optional[int] = None
    season: Optional[int] = None
    episode_group: Optional[str] = None


def match_subscriptions(subs: Sequence[Any], work: WorkIdentity) -> list[Any]:
    """
    在未归档订阅列表中按作品身份与季号匹配订阅，不漏查带 episode_group 的记录。

    支持 TMDB / IMDb / TVDB / 豆瓣精确匹配与片名+年份回退（存在同源编号冲突时拒绝标题回退）；
    剧集严格按 is not None 比对季号，完整支持 season = 0 特别篇。
    """
    if work.media_type == "tv" and work.season is None:
        return []
    q_title, q_year = split_title_year(str(work.title or "").strip(), work.year)
    q_title_folded = fold_name(q_title) if q_title else ""
    q_imdb = work.imdb_id.strip().casefold() if work.imdb_id else None
    q_tvdb = work.tvdb_id.strip() if work.tvdb_id else None
    q_douban = work.douban_id.strip() if work.douban_id else None

    matched: list[Any] = []
    for sub in subs:
        if sub is None or record_media_type(sub.type) != work.media_type:
            continue
        if work.media_type == "tv":
            sub_season = int(sub.season) if sub.season is not None else 1
            if sub_season != int(work.season):  # type: ignore[arg-type]
                continue
        src = normalize_media_source(sub.media_source)
        mid = str(sub.media_id or "").strip()

        id_matched = False
        id_conflict = False
        if src == MediaSource.TMDB.value and mid and work.tmdb_id is not None:
            if is_ascii_digits(mid) and int(mid) == int(work.tmdb_id):
                id_matched = True
            else:
                id_conflict = True
        elif src == MediaSource.IMDb.value and mid and q_imdb is not None:
            if mid.casefold() == q_imdb:
                id_matched = True
            else:
                id_conflict = True
        elif src == MediaSource.TVDB.value and mid and q_tvdb is not None:
            if mid == q_tvdb:
                id_matched = True
            else:
                id_conflict = True
        elif src == MediaSource.Douban.value and mid and q_douban is not None:
            if mid == q_douban:
                id_matched = True
            else:
                id_conflict = True

        if id_matched:
            matched.append(sub)
            continue
        if id_conflict or not q_title_folded or q_year is None:
            continue
        sub_title, sub_year = split_title_year(str(sub.name or "").strip(), parse_positive_int(sub.year))
        if sub_title and fold_name(sub_title) == q_title_folded and sub_year == q_year:
            matched.append(sub)
    return matched


def _parse_pos_int(raw: Any, *, field: str) -> int:
    if isinstance(raw, bool):
        raise SubscriptionApiError(400, "invalid_payload", f"{field} 必须为正整数")
    if isinstance(raw, int):
        if raw > 0:
            return raw
        raise SubscriptionApiError(400, "invalid_payload", f"{field} 必须为正整数")
    if isinstance(raw, str) and is_ascii_digits(s := raw.strip()) and int(s) > 0:
        return int(s)
    raise SubscriptionApiError(400, "invalid_payload", f"{field} 必须为正整数")


def _parse_optional_pos_int(raw: Any, *, field: str) -> Optional[int]:
    if raw is None or raw == "":
        return None
    return _parse_pos_int(raw, field=field)


def _parse_optional_season(raw: Any) -> Optional[int]:
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        raise SubscriptionApiError(400, "invalid_payload", "season 必须为非负整数")
    if isinstance(raw, int):
        if raw >= 0:
            return raw
        raise SubscriptionApiError(400, "invalid_payload", "season 必须为非负整数")
    if isinstance(raw, str) and is_ascii_digits(s := raw.strip()):
        return int(s)
    raise SubscriptionApiError(400, "invalid_payload", "season 必须为非负整数")


def _parse_optional_str(raw: Any, *, allow_int: bool = False) -> Optional[str]:
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise SubscriptionApiError(400, "invalid_payload", "字符串字段格式无效")
    if allow_int and isinstance(raw, int):
        return str(raw) if raw > 0 else None
    if not isinstance(raw, str):
        raise SubscriptionApiError(400, "invalid_payload", "字符串字段格式无效")
    return raw.strip() or None


def _parse_work(raw: Any, *, require_tv_season: bool, include_episode_group: bool) -> WorkIdentity:
    if not isinstance(raw, Mapping):
        raise SubscriptionApiError(400, "invalid_payload", "作品信息格式无效")
    mt_raw = str(raw.get("media_type") or "").strip().lower()
    if mt_raw not in {"movie", "tv"}:
        raise SubscriptionApiError(400, "invalid_payload", "media_type 仅支持 movie 或 tv")
    media_type: MediaTypeKind = "movie" if mt_raw == "movie" else "tv"
    tmdb_id = _parse_optional_pos_int(raw.get("tmdb_id"), field="tmdb_id")
    imdb_id = _parse_optional_str(raw.get("imdb_id"))
    tvdb_id = _parse_optional_str(raw.get("tvdb_id"), allow_int=True)
    douban_id = _parse_optional_str(raw.get("douban_id"), allow_int=True)
    title = _parse_optional_str(raw.get("title"))
    year = _parse_optional_pos_int(raw.get("year"), field="year")
    season = _parse_optional_season(raw.get("season")) if media_type == "tv" else None
    if media_type == "tv" and require_tv_season and season is None:
        raise SubscriptionApiError(400, "invalid_payload", "剧集操作缺少季号")
    episode_group = (
        _parse_optional_str(raw.get("episode_group")) if (include_episode_group and media_type == "tv") else None
    )
    return WorkIdentity(
        media_type=media_type,
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        tvdb_id=tvdb_id,
        douban_id=douban_id,
        title=title,
        year=year,
        season=season,
        episode_group=episode_group,
    )


def _preferred_host_media_identity(work: WorkIdentity) -> tuple[Optional[MediaSource], Optional[str]]:
    """仅挑选宿主实现 recognize_media 的来源（TMDB > Douban > 合法 IMDb），排除 TVDB。"""
    if work.tmdb_id is not None:
        return MediaSource.TMDB, str(work.tmdb_id)
    if work.douban_id:
        return MediaSource.Douban, work.douban_id
    if work.imdb_id and _IMDB_ID_RE.match(work.imdb_id):
        return MediaSource.IMDb, work.imdb_id
    return None, None


def _preferred_plex_identity(work: WorkIdentity) -> tuple[Optional[MediaSource], Optional[str]]:
    if work.tmdb_id is not None:
        return MediaSource.TMDB, str(work.tmdb_id)
    if work.imdb_id:
        return MediaSource.IMDb, work.imdb_id
    if work.tvdb_id:
        return MediaSource.TVDB, work.tvdb_id
    return None, None


def _build_web_path(work: WorkIdentity, *, subscribed: bool) -> Optional[str]:
    if subscribed:
        return "/subscribe/movie" if work.media_type == "movie" else "/subscribe/tv"
    src, mid = _preferred_host_media_identity(work)
    if src is None or not mid:
        return None
    params: list[tuple[str, str]] = [
        ("media_source", src.value),
        ("media_id", mid),
        ("type", MediaType.MOVIE.value if work.media_type == "movie" else MediaType.TV.value),
    ]
    if work.title:
        params.append(("title", work.title))
    if work.year is not None:
        params.append(("year", str(work.year)))
    return f"/media?{urlencode(params)}"


def _build_web_url(web_path: Optional[str]) -> Optional[str]:
    if not web_path or not web_path.startswith("/") or web_path.startswith("//"):
        return None
    raw = str(host_settings.APP_DOMAIN or "").strip()
    if not raw or any(ch.isspace() for ch in raw):
        return None
    try:
        parsed = urlsplit(raw)
        _ = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    return f"{raw.rstrip('/')}{web_path}"


def _pick_effective_sub(subs: Sequence[Any], *, preferred_episode_group: Optional[str] = None) -> Optional[Any]:
    if not subs:
        return None

    def _rank(sub: Any) -> tuple[bool, bool, bool, int]:
        eg = str(sub.episode_group or "").strip() or None
        not_paused = str(sub.state or "").strip().upper() != "S"
        eg_match = bool(preferred_episode_group and eg == preferred_episode_group)
        is_upgrade = bool(sub.best_version)
        return (not_paused, eg_match, is_upgrade, int(sub.id or 0))

    return max(subs, key=_rank)


def _summarize_status(work: WorkIdentity, matched: Sequence[Any]) -> dict[str, Any]:
    best = _pick_effective_sub(matched)
    if best is None:
        web_path = _build_web_path(work, subscribed=False)
        return {
            "mode": "none",
            "paused": False,
            "episode_group": None,
            "web_path": web_path,
            "web_url": _build_web_url(web_path),
        }
    mode: SubscriptionMode = "upgrade" if bool(best.best_version) else "subscribe"
    paused = str(best.state or "").strip().upper() == "S"
    eg = str(best.episode_group or "").strip() or None
    web_path = _build_web_path(work, subscribed=True)
    return {
        "mode": mode,
        "paused": paused,
        "episode_group": eg,
        "web_path": web_path,
        "web_url": _build_web_url(web_path),
    }


def _normalize_note(raw: Any) -> list[int]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return []
    out: set[int] = set()
    for item in raw:
        if isinstance(item, int) and not isinstance(item, bool) and item > 0:
            out.add(item)
        elif isinstance(item, str) and is_ascii_digits(s := item.strip()) and int(s) > 0:
            out.add(int(s))
    return sorted(out)


def _normalize_episode_priority(raw: Any) -> dict[str, int]:
    if not isinstance(raw, Mapping):
        return {}
    out: dict[str, int] = {}
    for k, v in raw.items():
        if isinstance(v, bool):
            continue
        k_str = str(k).strip()
        if not is_ascii_digits(k_str):
            continue
        try:
            ep = int(k_str)
            prio = int(v)
        except (TypeError, ValueError):
            continue
        if ep > 0:
            out[str(ep)] = prio
    return out


def _compute_backfill_patch(sub: Any, missing_episodes: Sequence[int]) -> dict[str, Any]:
    miss_set = {int(e) for e in missing_episodes if e > 0}
    is_tv = record_media_type(sub.type) == "tv"
    total = int(sub.total_episode or 0)
    start = max(1, int(sub.start_episode or 1))

    if not miss_set:
        new_note: list[int] = []
        new_ep_prio: dict[str, int] = {}
        new_cur_prio: Optional[int] = None
    else:
        new_note = [e for e in _normalize_note(sub.note) if e not in miss_set]
        old_prio = _normalize_episode_priority(sub.episode_priority)
        # 分集洗版剧在 episode_priority 为空但 current_priority 非空时，先按目标集展开基线再剔除缺集。
        if (
            not old_prio
            and bool(sub.best_version)
            and not bool(sub.best_version_full)
            and is_tv
            and sub.current_priority is not None
            and total >= start
        ):
            old_prio = {str(ep): int(sub.current_priority) for ep in range(start, total + 1)}
        new_ep_prio = {k: v for k, v in old_prio.items() if int(k) not in miss_set}
        new_cur_prio = None

    if is_tv:
        if total >= start:
            target_eps = set(range(start, total + 1))
            covered = (set(new_note) | {int(k) for k, v in new_ep_prio.items() if v > 0}) & target_eps
            new_lack = max(0, len(target_eps) - len(covered))
        else:
            new_lack = len(miss_set) if miss_set else max(0, int(sub.lack_episode or 0))
    else:
        new_lack = 1 if not new_note else 0

    return {
        "note": new_note,
        "episode_priority": new_ep_prio,
        "current_priority": new_cur_prio,
        "lack_episode": new_lack,
        "state": "R",
    }


def _has_episode_group_conflict(all_subs: Sequence[Any], target: Any, episode_group: str) -> bool:
    t_src = normalize_media_source(target.media_source)
    t_mid = str(target.media_id or "").strip()
    t_owner = target.owner_identity or target.username
    for other in all_subs:
        if other is None or other.id == target.id:
            continue
        if (
            other.type == target.type
            and normalize_media_source(other.media_source) == t_src
            and str(other.media_id or "").strip() == t_mid
            and other.season == target.season
            and (str(other.episode_group or "").strip() or None) == episode_group
            and (other.owner_identity or other.username) == t_owner
        ):
            return True
    return False


def _safe_poster_url(raw: Any) -> Optional[str]:
    if not isinstance(raw, str) or not (url := raw.strip()) or any(ch.isspace() for ch in url):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    return url if parsed.scheme.lower() in {"http", "https"} and parsed.hostname else None


class SubscriptionService:
    """通用订阅联动与删空退订服务。"""

    def __init__(
        self,
        *,
        plex_api: PlexApi,
        servers_provider: Callable[[], tuple[list[PlexServerStatus], dict[str, PlexServerEndpoint]]],
        subscribe_chain_factory: Callable[[], Any],
        schedule_once: Callable[[str, Callable[[], Any], str, float], bool],
        post_message_fn: Callable[..., Any],
        best_version_filter_groups_provider: Callable[[], list[str]],
    ) -> None:
        self._plex_api = plex_api
        self._servers_provider = servers_provider
        self._chain_factory = subscribe_chain_factory
        self._schedule_once = schedule_once
        self._post_message_fn = post_message_fn
        self._best_version_groups_provider = best_version_filter_groups_provider
        self._delete_cancel_enabled = False
        self._cancel_lock = threading.Lock()

    @property
    def delete_cancel_enabled(self) -> bool:
        return self._delete_cancel_enabled

    def configure(self, *, delete_cancel_enabled: bool) -> None:
        self._delete_cancel_enabled = bool(delete_cancel_enabled)

    def _schedule_search(self, sid: int) -> None:
        sub_id = int(sid)
        self._schedule_once(
            f"subscribe_search_{sub_id}",
            lambda s=sub_id: self._chain_factory().search(sid=s, state=None, manual=True),
            f"搜索订阅 #{sub_id}",
            0.0,
        )

    @staticmethod
    def _update_subscription(chain: Any, sub: Any, payload: dict[str, Any], *, scene: str) -> Optional[Any]:
        actor = SubscriptionActor(name="cirvel", is_superuser=True)
        with chain.sync_subscription_mutation_scope() as mutation:
            change = mutation.update(int(sub.id), payload, actor, existing=sub, scene=scene)
        return change.snapshot if change is not None else None

    @staticmethod
    def _delete_subscription(chain: Any, sid: int) -> bool:
        actor = SubscribeDeletionActor(username="cirvel", is_superuser=True)
        with chain.sync_subscription_delete_scope() as command:
            return bool(command.execute(int(sid), actor))

    def _try_attach_episode_group(
        self, chain: Any, all_subs: Sequence[Any], sub: Any, episode_group: str
    ) -> Optional[Any]:
        if _has_episode_group_conflict(all_subs, sub, episode_group):
            return sub
        try:
            # 宿主 mutation 在身份字段变化时会重清进度，因此先单独写入 episode_group 再由调用方写入目标进度。
            return self._update_subscription(chain, sub, {"episode_group": episode_group}, scene="cirvel_eg")
        except SubscriptionIdentityConflictError:
            return sub

    def _apply_existing_action(
        self,
        chain: Any,
        action: str,
        work: WorkIdentity,
        all_subs: Sequence[Any],
        target: Any,
        missing_episodes: Sequence[int],
    ) -> Optional[Any]:
        """对已命中的未归档订阅执行 subscribe/backfill_missing/upgrade 更新；若并发消失则返回 None。"""
        if action == "subscribe":
            if str(target.state or "").strip().upper() == "S":
                return self._update_subscription(chain, target, {"state": "R"}, scene="cirvel_subscribe")
            return target
        if action == "backfill_missing":
            patch = _compute_backfill_patch(target, missing_episodes)
            if work.media_type == "tv" and work.episode_group and not str(target.episode_group or "").strip():
                attached = self._try_attach_episode_group(chain, all_subs, target, work.episode_group)
                if attached is None:
                    return None
                target = attached
            return self._update_subscription(chain, target, patch, scene="cirvel_backfill_missing")
        if action == "upgrade":
            if work.media_type == "tv" and work.episode_group and not str(target.episode_group or "").strip():
                attached = self._try_attach_episode_group(chain, all_subs, target, work.episode_group)
                if attached is None:
                    return None
                target = attached
            patch: dict[str, Any] = {
                "best_version": 1,
                "current_priority": None,
                "episode_priority": {},
                "lack_episode": int(target.total_episode) if target.total_episode is not None else 0,
                "state": "R",
            }
            if not (target.filter_groups or []):
                if default_groups := self._best_version_groups_provider():
                    patch["filter_groups"] = list(default_groups)
            return self._update_subscription(chain, target, patch, scene="cirvel_upgrade")
        return target

    def query_subscriptions(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        raw_items = payload.get("items")
        if not isinstance(raw_items, list):
            raise SubscriptionApiError(400, "invalid_payload")
        if not raw_items:
            return {"items": {}}
        if len(raw_items) > MAX_QUERY_ITEMS:
            raise SubscriptionApiError(400, "invalid_payload")

        parsed_items: list[tuple[str, WorkIdentity]] = []
        for entry in raw_items:
            if not isinstance(entry, Mapping):
                raise SubscriptionApiError(400, "invalid_payload")
            raw_key = entry.get("key")
            if not isinstance(raw_key, str) or not (item_key := raw_key.strip()):
                raise SubscriptionApiError(400, "invalid_payload")
            try:
                work = _parse_work(entry, require_tv_season=False, include_episode_group=False)
            except SubscriptionApiError as exc:
                raise SubscriptionApiError(400, "invalid_payload") from exc
            parsed_items.append((item_key, work))

        chain = self._chain_factory()
        subs = list(chain.subscription_repository.list() or ())
        result: dict[str, dict[str, Any]] = {}
        for item_key, work in parsed_items:
            matched = match_subscriptions(subs, work)
            result[item_key] = _summarize_status(work, matched)
        return {"items": result}

    def execute_action(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        action = str(payload.get("action") or "").strip()
        if action not in _ALLOWED_ACTIONS:
            raise SubscriptionApiError(400, "invalid_payload", "不支持的订阅动作")
        work = _parse_work(payload.get("work"), require_tv_season=True, include_episode_group=True)
        if (
            work.tmdb_id is None
            and not work.imdb_id
            and not work.tvdb_id
            and not work.douban_id
            and not work.title
        ):
            raise SubscriptionApiError(400, "invalid_payload", "缺少作品编号或片名")

        raw_missing = payload.get("missing_episodes")
        missing_episodes: list[int] = []
        if raw_missing is not None:
            if not isinstance(raw_missing, list):
                raise SubscriptionApiError(400, "invalid_payload", "missing_episodes 必须为正整数数组")
            parsed_missing: set[int] = set()
            for entry in raw_missing:
                if entry is None or entry == "":
                    raise SubscriptionApiError(400, "invalid_payload", "missing_episodes 不能包含空值")
                parsed_missing.add(_parse_pos_int(entry, field="missing_episodes"))
            missing_episodes = sorted(parsed_missing)

        chain = self._chain_factory()
        all_subs = list(chain.subscription_repository.list() or ())
        existing_ids = {int(s.id) for s in all_subs if s is not None and s.id is not None}
        matched = match_subscriptions(all_subs, work)
        target = _pick_effective_sub(matched, preferred_episode_group=work.episode_group)

        if action == "cancel":
            for sub in matched:
                if sub.id is not None:
                    self._delete_subscription(chain, int(sub.id))
            return {"status": _summarize_status(work, ())}

        if action == "search":
            if target is None or target.id is None:
                raise SubscriptionApiError(404, "not_found", "未找到对应订阅")
            self._schedule_search(int(target.id))
            return {"status": _summarize_status(work, matched)}

        if action == "resume":
            if target is None or target.id is None:
                raise SubscriptionApiError(404, "not_found", "未找到对应订阅")
            updated = self._update_subscription(chain, target, {"state": "R"}, scene="cirvel_resume")
            if updated is None:
                raise SubscriptionApiError(404, "not_found", "未找到对应订阅")
            self._schedule_search(int(target.id))
            refreshed = [updated if s.id == target.id else s for s in matched]
            return {"status": _summarize_status(work, refreshed)}

        if target is not None and target.id is not None:
            updated = self._apply_existing_action(chain, action, work, all_subs, target, missing_episodes)
            if updated is not None:
                self._schedule_search(int(target.id))
                refreshed = [updated if s.id == target.id else s for s in matched]
                return {"status": _summarize_status(work, refreshed)}

        best_version = 0 if action == "backfill_missing" else (1 if action == "upgrade" else None)
        created_sid, already_existed = self._create_subscription(
            chain, work, best_version=best_version, existing_ids=existing_ids
        )
        if already_existed:
            # 宿主跨源识别命中已有订阅时，补执行对应动作的既有订阅更新分支，避免请求静默空转。
            latest_subs = list(chain.subscription_repository.list() or ())
            if (existing_sub := chain.subscription_repository.get(created_sid)) is not None:
                self._apply_existing_action(chain, action, work, latest_subs, existing_sub, missing_episodes)
        self._schedule_search(created_sid)

        fresh_subs = list(chain.subscription_repository.list() or ())
        fresh_matched = match_subscriptions(fresh_subs, work)
        if not any(s.id == created_sid for s in fresh_matched):
            if created := chain.subscription_repository.get(created_sid):
                fresh_matched.append(created)
        return {"status": _summarize_status(work, fresh_matched)}

    @staticmethod
    def _create_subscription(
        chain: Any,
        work: WorkIdentity,
        *,
        best_version: Optional[int],
        existing_ids: set[int],
    ) -> tuple[int, bool]:
        mtype = MediaType.TV if work.media_type == "tv" else MediaType.MOVIE
        media_source, media_id = _preferred_host_media_identity(work)
        add_kwargs: dict[str, Any] = {
            "title": work.title or "",
            "year": str(work.year) if work.year is not None else "",
            "mtype": mtype,
            "season": work.season if work.media_type == "tv" else None,
            "episode_group": work.episode_group if work.media_type == "tv" else None,
            "media_source": media_source,
            "media_id": media_id,
            "exist_ok": True,
            "message": False,
        }
        if best_version is not None:
            add_kwargs["best_version"] = int(best_version)
        try:
            sid, err_msg = chain.add(**add_kwargs)
        except SubscriptionIdentityConflictError as exc:
            raise SubscriptionApiError(409, "conflict", str(exc) or "订阅已存在") from exc
        except Exception as exc:  # noqa: BLE001
            raise SubscriptionApiError(502, "subscribe_failed", f"创建订阅失败：{exc}") from exc
        if not sid:
            msg = str(err_msg or "").strip() or "添加订阅失败"
            code = 409 if "已存在" in msg else 502
            raise SubscriptionApiError(code, "conflict" if code == 409 else "subscribe_failed", msg)
        sid_int = int(sid)
        already_existed = sid_int in existing_ids or "已存在" in str(err_msg or "")
        return sid_int, already_existed

    def list_episode_groups(self) -> dict[str, dict[str, str]]:
        """汇总剧集 TMDB 编号到剧集组映射：未归档订阅优先于成功整理记录，最新记录为空不回退旧组。"""
        chain = self._chain_factory()
        subs = list(chain.subscription_repository.list() or ())
        sub_latest: dict[int, tuple[tuple[str, int], Optional[str]]] = {}
        for sub in subs:
            if sub is None or record_media_type(sub.type) != "tv":
                continue
            if normalize_media_source(sub.media_source) != MediaSource.TMDB.value:
                continue
            if (tid := parse_positive_int(sub.media_id)) is None:
                continue
            rank = (str(sub.date or ""), int(sub.id or 0))
            eg = str(sub.episode_group or "").strip() or None
            if tid not in sub_latest or rank >= sub_latest[tid][0]:
                sub_latest[tid] = (rank, eg)

        hist_latest = fetch_latest_tv_episode_groups()
        groups: dict[str, str] = {}
        for tid in sorted(set(sub_latest) | set(hist_latest)):
            eg = sub_latest[tid][1] if tid in sub_latest else hist_latest.get(tid)
            if eg:
                groups[str(tid)] = eg
        return {"groups": groups}

    def handle_plex_deleted_cancel(self, server_uuid: str, event: IntegrationEvent) -> bool:
        """
        Plex 删片且事件无剩余版本时，向同台已同步 Plex 实时拉最新库并核对全库存活数为 0 后取消匹配订阅并单发提醒。
        """
        if not self._delete_cancel_enabled or event.remaining_parts or event.item is None:
            return False
        item = event.item
        raw_type = str(item.type or "").strip().lower()
        if raw_type == "movie":
            media_type: MediaTypeKind = "movie"
            plex_type: Literal["movie", "show"] = "movie"
            season: Optional[int] = None
            raw_title = str(item.title or "").strip()
        elif raw_type in {"episode", "season", "show", "tv"}:
            media_type = "tv"
            plex_type = "show"
            if item.season is None or item.season < 0:
                return False
            season = int(item.season)
            raw_title = str(item.show_title or item.title or "").strip()
        else:
            return False

        guids = extract_guids_with_path_fallback(item.guids, *(p.path for p in event.deleted_parts))
        tmdb_id, imdb_id, tvdb_id, douban_id = parse_work_guids(guids)
        clean_title, year = split_title_year(raw_title, parse_positive_int(item.year))
        work = WorkIdentity(
            media_type=media_type,
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            tvdb_id=tvdb_id,
            douban_id=douban_id,
            title=clean_title or None,
            year=year,
            season=season,
        )
        if not any((work.tmdb_id, work.imdb_id, work.tvdb_id, work.douban_id, work.title)):
            return False

        chain = self._chain_factory()
        try:
            initial_subs = list(chain.subscription_repository.list() or ())
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 删片取消订阅读取订阅列表失败：{exc}")
            return False
        if not match_subscriptions(initial_subs, work):
            return False

        servers, endpoints = self._servers_provider()
        srv = next((s for s in servers if s.server_id == server_uuid), None)
        if (
            srv is None
            or srv.libraries_synced_at is None
            or srv.libraries_error is not None
            or srv.name not in endpoints
        ):
            return False

        ep = endpoints[srv.name]
        try:
            # 退订前实时重读一次最新物理库清单（不污染共享缓存），防止漏查新建媒体库中的存活副本。
            live_libs = self._plex_api.fetch_libraries(ep)
        except PlexClientError as exc:
            logger.warning(f"Cirvel 删片取消订阅获取最新 Plex 媒体库失败，已放弃退订：{exc}")
            return False
        if not any(lib.type == plex_type for lib in live_libs):
            return False
        live_srv = srv.model_copy(update={"libraries": live_libs, "libraries_error": None})

        pref_src, pref_mid = _preferred_plex_identity(work)
        try:
            # 任一库查询出错必须立刻中止，绝不将失败当作 0 存活误退订。
            surviving = self._plex_api.find_work_items(
                ep,
                live_srv,
                media_type=plex_type,
                title=work.title,
                year=work.year,
                media_source=pref_src.value if pref_src is not None else None,
                media_id=pref_mid,
                guids=guids,
                season=season if media_type == "tv" else None,
                strict_errors=True,
            )
        except PlexClientError as exc:
            logger.warning(f"Cirvel 删片取消订阅核对 Plex 存活条目失败，已放弃退订：{exc}")
            return False

        if media_type == "tv":
            still_alive = any(it.season == season and bool(it.parts) for it in surviving)
        else:
            still_alive = any(bool(it.parts) for it in surviving)
        if still_alive:
            return False

        deleted_subs: list[Any] = []
        with self._cancel_lock:
            live_subs = list(chain.subscription_repository.list() or ())
            for sub in match_subscriptions(live_subs, work):
                if sub.id is not None and self._delete_subscription(chain, int(sub.id)):
                    deleted_subs.append(sub)

        if not deleted_subs:
            return False

        head = deleted_subs[0]
        display_name = str(head.name or "").strip() or work.title or "未知作品"
        # 优先使用 16:9 横版背景图（与宿主通知卡片规范一致），缺失时再退回竖版海报。
        image = next(
            (url for s in deleted_subs if (url := _safe_poster_url(getattr(s, "backdrop", None)))),
            None,
        ) or next((url for s in deleted_subs if (url := _safe_poster_url(s.poster))), None)
        if media_type == "tv":
            s_lbl = format_season_label(season)
            target_label = f"《{display_name}》{s_lbl}" if s_lbl else f"《{display_name}》"
            title = f"已停止追更{target_label}"
            text = f"Plex 中已没有{target_label}的在库内容，已自动取消订阅，不会再继续下载。"
        else:
            title = f"已取消订阅《{display_name}》"
            text = f"Plex 中已没有《{display_name}》的在库内容，已自动取消订阅，不会再继续下载。"
        try:
            self._post_message_fn(mtype=MessageType.Subscribe, title=title, text=text, image=image)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 发送自动取消订阅提醒失败：{exc}")
        return True
