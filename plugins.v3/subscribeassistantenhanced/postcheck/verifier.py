"""完成后异步自验证：保存完成快照、检测增集并重建订阅。"""
import json
import time
from types import SimpleNamespace
from typing import Callable, Optional

from app.sdk.logging import logger

from ..engine.types import SeasonScope
from ..shared.log import detail
from ..shared.notification import NOTICE_POSTCHECK, build_media_links
from ..shared.subscribe import (
    format_subscribe,
    format_subscribe_label,
    is_full_best_version_subscribe,
    subscribe_media_identity,
    subscribe_tmdb_id,
)


class CompletionVerifier:
    """完成后定期复查 TMDB，发现增集自动重建订阅。"""

    def __init__(self, task_data_read: Callable, task_data_update: Callable,
                 tmdb_episodes_fn: Optional[Callable] = None,
                 subscribe_oper=None,
                 retention_days: int = 180,
                 notify_fn: Optional[Callable] = None,
                 rebuild_subscribe_fn: Optional[Callable] = None,
                 validate_rebuild_subscribe_fn: Optional[Callable] = None,
                 get_subscribe_image_fn: Optional[Callable] = None):
        """注入完成快照存储、集数查询、订阅查询和真实订阅重建能力。"""
        self._read = task_data_read
        self._update = task_data_update
        self._tmdb_fn = tmdb_episodes_fn
        self._subscribe_oper = subscribe_oper
        self._retention_seconds = retention_days * 86400
        self._notify = notify_fn
        self._rebuild_subscribe = rebuild_subscribe_fn
        self._validate_rebuild_subscribe = validate_rebuild_subscribe_fn
        self._get_subscribe_image = get_subscribe_image_fn

    def migrate_snapshot_identities(self) -> int:
        """将旧格式完成快照迁移为 V3 规范媒体身份，返回迁移记录数。

        仅在存在待迁移记录时执行原子写盘，避免日常启动或巡检空转写盘；
        迁移后若出现同键重复条目，保留 completed_at 较新的一条，损坏条目保持原样。
        """
        if not self._update or not self._has_migratable_snapshots():
            return 0
        migrated = {"count": 0}

        def updater(data: dict) -> dict:
            if not isinstance(data, dict):
                return data
            snapshots = data.get("list", [])
            if not isinstance(snapshots, list):
                return data
            deduped = []
            key_index: dict[tuple, int] = {}
            for snap in snapshots:
                converted, changed = _migrate_snapshot_record(snap)
                if changed:
                    migrated["count"] += 1
                key = _snap_key(converted)
                if key in key_index:
                    existing_idx = key_index[key]
                    if _snapshot_completed_at(converted) >= _snapshot_completed_at(deduped[existing_idx]):
                        deduped[existing_idx] = converted
                else:
                    key_index[key] = len(deduped)
                    deduped.append(converted)
            data["list"] = deduped
            return data

        self._update("snapshots", updater)
        return migrated["count"]

    def _has_migratable_snapshots(self) -> bool:
        """检查完成快照中是否存在需要从 tmdbid 迁移到 V3 身份的记录。"""
        if not self._read:
            return False
        data = self._read("snapshots") or {}
        snapshots = data.get("list", []) if isinstance(data, dict) else []
        if not isinstance(snapshots, list):
            return False
        return any(_snapshot_needs_migration(snap) for snap in snapshots)

    def snapshot(self, subscribe, mediainfo, scope: Optional[SeasonScope]):
        """保存完成快照，同一季同一剧集组只保留最新记录。"""
        media_source, media_id = subscribe_media_identity(subscribe)
        tmdbid = subscribe_tmdb_id(subscribe)
        if tmdbid is None:
            return
        season = subscribe.season
        episode_group_id = subscribe.episode_group
        total = subscribe.total_episode

        snap = {
            "media_source": media_source,
            "media_id": media_id,
            "season": season,
            "episode_group_id": episode_group_id,
            "scope_source": scope.source if scope else "main_season",
            "total_at_completion": total,
            "completed_at": time.time(),
            "subscribe_config": _extract_config(subscribe),
        }
        image = self._get_subscribe_image(subscribe) if self._get_subscribe_image else None
        if not image and mediainfo:
            image = mediainfo.get_message_image()
        if image:
            snap["subscribe_image"] = image

        def updater(data: dict) -> dict:
            snapshots = data.get("list", [])
            key = (media_source, media_id, season, episode_group_id)
            snapshots = [s for s in snapshots if _snap_key(s) != key]
            snapshots.append(snap)
            data["list"] = snapshots
            return data

        detail(f"完成后验证：{format_subscribe_label(subscribe)} 登记完成快照（完成时总集数={total}）")
        self._update("snapshots", updater)

    def verify_all(self):
        """定时复查所有完成快照。"""
        self.cleanup_expired()
        data = self._read("snapshots") or {}
        snapshots = data.get("list", []) if isinstance(data, dict) else []
        to_remove = []

        for snap in snapshots:
            if not isinstance(snap, dict) or _resolve_snapshot_tmdb_id(snap) is None:
                detail(
                    f"完成后验证：{format_snapshot_label(snap)} 缺少有效 TMDB 媒体身份，已跳过本轮校验"
                )
                continue
            try:
                current_total = self._fetch_current_total(snap)
                if current_total is not None and current_total > snap.get("total_at_completion", 0):
                    snap_label = format_snapshot_label(snap)
                    logger.info(f"完成后验证：{snap_label} 检测到增集 {snap.get('total_at_completion', 0)}→{current_total}，尝试重建订阅")
                    if self._rebuild(snap, current_total):
                        to_remove.append(snap)
            except Exception as err:
                # 单条快照失败时保留原记录重试，不能阻断同批其他订阅的纠错。
                logger.warning(
                    f"完成后验证：{format_snapshot_label(snap)} 处理失败，"
                    f"已保留快照等待重试，error={err}"
                )

        if to_remove:
            self._remove_snapshots(to_remove)

    def cleanup_expired(self) -> int:
        """按用户配置的保留期清理 H 快照，不请求 TMDB。"""
        if self._has_migratable_snapshots():
            self.migrate_snapshot_identities()
        data = self._read("snapshots") or {}
        snapshots = data.get("list", []) if isinstance(data, dict) else []
        now = time.time()
        expired = [
            snap for snap in snapshots
            if isinstance(snap, dict)
            and isinstance(snap.get("completed_at"), (int, float))
            and not isinstance(snap.get("completed_at"), bool)
            and now - snap["completed_at"] > self._retention_seconds
        ]
        if expired:
            self._remove_snapshots(expired)
        return len(expired)

    def _fetch_current_total(self, snap: dict) -> Optional[int]:
        if not self._tmdb_fn or not isinstance(snap, dict):
            return None
        tmdbid = _resolve_snapshot_tmdb_id(snap)
        if tmdbid is None:
            return None
        season = snap.get("season")
        episode_group_id = snap.get("episode_group_id")
        if episode_group_id:
            episodes = self._tmdb_fn(tmdbid, season, episode_group=episode_group_id)
        else:
            episodes = self._tmdb_fn(tmdbid, season)
        return len(episodes) if episodes else None

    def _rebuild(self, snap: dict, current_total: int) -> bool:
        """发现增集后清理完成快照并重建订阅；失败时保留快照重试。"""
        if not self._subscribe_oper or not isinstance(snap, dict):
            return False
        normalized_snap, _ = _migrate_snapshot_record(snap)
        if not isinstance(normalized_snap, dict):
            return False
        media_source, media_id = _resolve_snapshot_identity(normalized_snap)
        tmdbid = _resolve_snapshot_tmdb_id(normalized_snap)
        if not media_source or not media_id or tmdbid is None:
            logger.warning(f"完成后验证：{format_snapshot_label(normalized_snap)} 缺少有效媒体身份，无法重建订阅")
            return False
        season = normalized_snap.get("season")
        episode_group_id = normalized_snap.get("episode_group_id")
        raw_config = normalized_snap.get("subscribe_config")
        config = dict(raw_config) if isinstance(raw_config, dict) else {}
        config.pop("tmdbid", None)
        removed_full_best_version = False

        existing = self._subscribe_oper.list()
        matched = [
            sub for sub in (existing or [])
            if (
                sub.media_source == media_source
                and str(sub.media_id) == media_id
                and sub.season == season
                and sub.episode_group == episode_group_id
            )
        ]

        full_best_version_subscribes = [
            sub for sub in matched if is_full_best_version_subscribe(sub)
        ]
        if full_best_version_subscribes:
            for sub in full_best_version_subscribes:
                logger.info(f"完成后验证：删除旧洗版订阅 {format_subscribe_label(sub)} 以便重建增集订阅")
                self._subscribe_oper.delete(sub.id)
                removed_full_best_version = True
        else:
            covered = [sub for sub in matched if (sub.total_episode or 0) >= current_total]
            if (
                covered
                and self._validate_rebuild_subscribe
                and any(self._validate_rebuild_subscribe(sub, normalized_snap, current_total) for sub in covered)
            ):
                return True

            # 普通或分集洗版订阅由现有订阅流程继续处理；目标范围尚未覆盖时不能消费完成快照。
            if matched:
                return False

        old_total = normalized_snap.get("total_at_completion", 0)
        config["start_episode"] = old_total + 1
        config["total_episode"] = current_total
        config["lack_episode"] = current_total - old_total
        if not self._rebuild_subscribe or not self._rebuild_subscribe(normalized_snap, config):
            return False

        if self._notify:
            raw_name = config.get("name")
            name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else f"TMDB {tmdbid}"
            season = config.get("season", season)
            season_text = f" S{season}" if season is not None else ""
            action_text = "已移除旧洗版订阅并重建订阅" if removed_full_best_version else "已自动重建订阅"
            media_type = config.get("type") or "电视剧"
            media_links = build_media_links(
                subscribe=SimpleNamespace(
                    media_source=media_source,
                    media_id=media_id,
                    type=media_type,
                ),
                media_type=media_type,
            )
            self._notify(
                f"{name}{season_text} 检测到新增集数（{old_total}→{current_total}），{action_text}",
                action=action_text,
                episodes=f"共 {current_total} 集" if current_total else None,
                extra_fields=[("集数变化", f"{old_total} → {current_total}", False)],
                links=media_links or None,
                image=snap.get("subscribe_image"),
                notice_type=NOTICE_POSTCHECK,
                media_type=media_type,
                season=season,
                template_vars={
                    "subscribe_name": str(name),
                    "old_total": int(old_total),
                    "current_total": int(current_total),
                    "removed_full_best_version": bool(removed_full_best_version),
                },
            )
        return True

    def _remove_snapshots(self, to_remove: list):
        keys_to_remove = {_snap_key(s) for s in to_remove}

        def updater(data: dict) -> dict:
            snapshots = data.get("list", [])
            data["list"] = [s for s in snapshots if _snap_key(s) not in keys_to_remove]
            return data

        self._update("snapshots", updater)


def _parse_positive_int(value) -> Optional[int]:
    """解析正整数；布尔值、浮点、零、负数和非法文本返回 None。"""
    if value is None or isinstance(value, (bool, float)):
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _resolve_snapshot_identity(snap: dict) -> tuple[Optional[str], Optional[str]]:
    """读取完成快照规范媒体身份；缺失时仅接受有效正整数 tmdbid 回退为 themoviedb。"""
    if not isinstance(snap, dict):
        return None, None
    media_source = str(snap.get("media_source") or "").strip()
    media_id = str(snap.get("media_id") or "").strip()
    if media_source and media_id:
        return media_source, media_id
    tmdbid = _parse_positive_int(snap.get("tmdbid"))
    if tmdbid is not None:
        return "themoviedb", str(tmdbid)
    return None, None


def _resolve_snapshot_tmdb_id(snap: dict) -> Optional[int]:
    """仅从 TMDB 身份解析正整数 TMDB ID，非 TMDB 或非法身份返回 None。"""
    media_source, media_id = _resolve_snapshot_identity(snap)
    if media_source != "themoviedb" or not media_id:
        return None
    return _parse_positive_int(media_id)


def _mapping_needs_identity_migration(mapping) -> bool:
    """判断字典记录是否缺失 V3 规范媒体身份且具备可迁移的正整数 tmdbid。"""
    if not isinstance(mapping, dict):
        return False
    has_identity = bool(str(mapping.get("media_source") or "").strip()) and bool(
        str(mapping.get("media_id") or "").strip()
    )
    if has_identity:
        return False
    return _parse_positive_int(mapping.get("tmdbid")) is not None


def _snapshot_needs_migration(snap) -> bool:
    """判断单条完成快照（含嵌套 subscribe_config）是否需要迁移身份字段。"""
    if not isinstance(snap, dict):
        return False
    if _mapping_needs_identity_migration(snap):
        return True
    return _mapping_needs_identity_migration(snap.get("subscribe_config"))


def _migrate_snapshot_record(snap) -> tuple[object, bool]:
    """迁移单条完成快照的外层及嵌套 subscribe_config 身份字段，返回 (记录, 是否变更)。"""
    if not isinstance(snap, dict):
        return snap, False
    changed = False
    converted = dict(snap)
    if _mapping_needs_identity_migration(converted):
        tmdbid = _parse_positive_int(converted.get("tmdbid"))
        converted["media_source"] = "themoviedb"
        converted["media_id"] = str(tmdbid)
        converted.pop("tmdbid", None)
        changed = True
    sub_cfg = converted.get("subscribe_config")
    if _mapping_needs_identity_migration(sub_cfg):
        converted_cfg = dict(sub_cfg)
        cfg_tmdbid = _parse_positive_int(converted_cfg.get("tmdbid"))
        converted_cfg["media_source"] = "themoviedb"
        converted_cfg["media_id"] = str(cfg_tmdbid)
        converted_cfg.pop("tmdbid", None)
        converted["subscribe_config"] = converted_cfg
        changed = True
    return (converted if changed else snap), changed


def _snapshot_completed_at(snap) -> float:
    """读取完成快照时间戳，用于重复键去重时保留较新记录。"""
    if not isinstance(snap, dict):
        return float("-inf")
    value = snap.get("completed_at")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return float("-inf")
    return float(value)


def _snap_key(snap: dict) -> tuple:
    """生成完成快照身份键；旧格式回退 tmdbid，损坏快照按内容指纹区分避免误删。"""
    if not isinstance(snap, dict):
        return ("__invalid__", repr(snap))
    media_source, media_id = _resolve_snapshot_identity(snap)
    if media_source and media_id:
        return (
            media_source,
            media_id,
            snap.get("season"),
            snap.get("episode_group_id"),
        )
    try:
        fingerprint = json.dumps(snap, sort_keys=True, ensure_ascii=False, default=repr)
    except Exception:
        fingerprint = repr(snap)
    return (
        "__corrupted__",
        fingerprint,
        snap.get("season"),
        snap.get("episode_group_id"),
    )


def format_snapshot_label(snap: dict) -> str:
    """格式化完成快照日志标签；配置缺名称时回退到规范媒体身份或 TMDB/季号。"""
    if not isinstance(snap, dict):
        return "无效快照"
    raw_config = snap.get("subscribe_config")
    config = raw_config if isinstance(raw_config, dict) else {}
    name = config.get("name")
    season = snap.get("season")
    if isinstance(name, str) and name.strip():
        probe = type("SnapshotSubscribe", (), {"name": name, "season": season})()
        return format_subscribe(probe)
    media_source = str(snap.get("media_source") or "").strip()
    media_id = str(snap.get("media_id") or "").strip()
    if media_source and media_id:
        return f"{media_source}:{media_id} S{season}"
    tmdbid = _parse_positive_int(snap.get("tmdbid"))
    if tmdbid is not None:
        return f"TMDB {tmdbid} S{season}"
    return f"未知媒体 S{season}"


def _extract_config(subscribe) -> dict:
    """提取订阅配置用于重建。"""
    values = {
        "name": subscribe.name,
        "year": subscribe.year,
        "media_source": subscribe.media_source,
        "media_id": subscribe.media_id,
        "season": subscribe.season,
        "episode_group": subscribe.episode_group,
        "type": subscribe.type,
        "best_version": int(bool(subscribe.best_version)),
        "best_version_full": int(bool(subscribe.best_version_full)),
        "keyword": subscribe.keyword,
        "save_path": subscribe.save_path,
        "sites": subscribe.sites,
        "downloader": subscribe.downloader,
        "filter": subscribe.filter,
        "filter_groups": subscribe.filter_groups,
        "include": subscribe.include,
        "exclude": subscribe.exclude,
        "quality": subscribe.quality,
        "resolution": subscribe.resolution,
        "effect": subscribe.effect,
        "search_imdbid": subscribe.search_imdbid,
        "custom_words": subscribe.custom_words,
        "media_category": subscribe.media_category,
    }
    return {field: value for field, value in values.items() if value is not None}
