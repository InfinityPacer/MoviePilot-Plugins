"""
以活跃下载器种子为入口的「释放本地（只留 STRM）」。

- 从活跃下载器种子出发，批量按 download_hash（每批 500）查整理历史，未命中者按
  ux_transferhistory_src_storage 走 B-tree 前缀范围查询覆盖主种已删仅剩同目录辅种场景；
- 跨下载器辅种经 cleanup.resolve_source_and_torrents 求传递闭包去重，全员通过保护标签、
  非下载中、最晚做满天数与主正片 STRM 核对才可释放；
- 保留轻量后台 building/ready 异步预览（300s 缓存 / 30s 错误缓存），支持草稿 protected_tags；
- 仅在内存维护 _cooldown_until（上限 2,048 条，library.new 一行清空唤醒）与 _resume_after_gid
  环形断点续跑，不持久化扫描游标或重试表；
- Phase 1 记录 media_unlinked 与 (local_dev, local_ino)，Phase 2 互斥执行防洗版覆写误删，
  常规 15 秒等待不写入 last_reason，不进入「等你决定」。
"""

from __future__ import annotations

import hashlib
import os
import stat
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath
from typing import Any, Literal, Optional

from app.sdk.logging import logger

from .cleanup import LocalCleanup, check_torrent_guard, is_non_main_feature
from .delete_sync import DeleteSync, cleanup_media_library_folder
from .history import (
    TransferRow,
    dedup_latest_by_dest,
    delete_local_transfer_record,
    fetch_transfers_by_hash,
    fetch_transfers_by_hashes,
    fetch_transfers_by_src_prefix,
    is_latest_local_for_dest,
)
from .notify import Notifier
from .plex_api import PlexApi, PlexClientError, PlexMediaItemInfo, PlexPartInfo, PlexServerEndpoint
from .schemas import (
    AttentionItem,
    CleanupFileRecord,
    MediaTypeKind,
    PendingJob,
    PlexServerStatus,
    RecentCleanupActivity,
    ReleaseLocalStatus,
    ReleasePreviewData,
    ReleasePreviewGroup,
    ReleaseSmallConfirmItem,
)
from .store import (
    DEFAULT_RELEASE_MIN_DAYS,
    StateStore,
    activity_summary,
    extract_fileitem_meta,
    fold_name,
    fold_parts,
    format_size,
    host_video_extensions,
    is_local_storage,
    is_video_path,
    normalize_posix_path,
    parse_optional_int,
    parse_protected_tags,
    parse_transfer_date,
    path_parts,
    record_media_type,
    sizes_match,
    split_title_year,
)
from .torrents import DownloaderClient, DownloaderQueryError, TorrentIndex, TorrentSnapshot, torrent_elapsed_seconds

JOB_ID_RELEASE_MANUAL = "release_run_manual"
JOB_ID_RELEASE_429 = "release_retry_429"
JOB_ID_RELEASE_PREVIEW = "release_preview"
_MAX_GROUPS_PER_CYCLE = 50
_MAX_COOLDOWN_ENTRIES = 2048
_COOLDOWN_CHECK_FAILED_SECONDS = 3600.0
_COOLDOWN_TRANSIENT_SECONDS = 600.0
_PREVIEW_TTL_SECONDS = 300.0
_PREVIEW_ERROR_TTL_SECONDS = 30.0
_PHASE2_NORMAL_DETACH_ATTEMPTS = 8
_RELEASE_CONFIG_ATTENTIONS = (
    "release_admin_required",
    "release_unsupported_server",
    "release_unclaimed",
    "release_secure_required",
)


def make_unit_key(rec: TransferRow) -> str:
    if rec.media_source and rec.media_id:
        if record_media_type(rec.type) == "tv":
            return f"tv:{rec.media_source}:{rec.media_id}:{rec.seasons or ''}:{rec.episodes or ''}"
        return f"movie:{rec.media_source}:{rec.media_id}"
    return f"file:{normalize_posix_path(str(rec.dest or '')) or rec.id}"


@dataclass(slots=True)
class _FilePlan:
    history_id: int
    unit_key: str
    title: str
    local_mp_path: str
    local_size: int
    src_path: Optional[str]
    downloader: Optional[str]
    download_hash: Optional[str]
    server_name: str
    server_id: str
    section_id: str
    section_type: str
    rating_key: str
    local_part_id: int
    local_plex_path: str
    local_plex_dir: str
    strm_checks: list[tuple[int, list[dict[str, Any]]]]
    src_size: Optional[int] = None
    src_dev: Optional[int] = None
    src_ino: Optional[int] = None
    poster: Optional[str] = None
    year: Optional[int] = None
    media_type: Optional[MediaTypeKind] = None
    transfer_ts: Optional[float] = None


@dataclass(slots=True)
class _CandidateGroup:
    gid: str
    latest_ts: float
    fallback_transfer_ts: float
    video_grecs: list[TransferRow]
    dest_stats: dict[int, os.stat_result]
    aux_hids: list[int]
    torrents: list[TorrentSnapshot]
    cov_fids: dict[tuple[str, str], set[int]]
    blocked_reason: Optional[str] = None


@dataclass(slots=True)
class _PreviewSnap:
    min_seeding_days: int = DEFAULT_RELEASE_MIN_DAYS
    protected_tags: frozenset[str] = frozenset()
    state: Literal["idle", "building", "ready", "error"] = "idle"
    scanned: int = 0
    total: int = 0
    built_at: float = 0.0
    error_at: float = 0.0
    error_message: Optional[str] = None
    groups: list[ReleasePreviewGroup] = field(default_factory=list)
    seeding_groups: list[ReleasePreviewGroup] = field(default_factory=list)
    skipped_notes: list[str] = field(default_factory=list)


class ReleaseLocal:
    """以活跃种子为入口的释放本地：批量反查、传递闭包去重、内存冷却续跑与两阶段执行。"""

    def __init__(
        self,
        *,
        store: StateStore,
        plex_api: PlexApi,
        downloaders: DownloaderClient,
        cleanup: LocalCleanup,
        delete_sync: DeleteSync,
        notifier: Notifier,
        servers_provider: Callable[[], tuple[list[PlexServerStatus], dict[str, PlexServerEndpoint]]],
        media_roots_provider: Callable[[], tuple[str, ...]],
        download_roots_provider: Callable[[], tuple[str, ...]],
        exclude_words_provider: Callable[[], Sequence[str]],
        schedule_once: Callable[[str, Callable[[], Any], str, float], bool],
        clock: Callable[[], float] = time.time,
        delete_history_fn: Callable[..., bool] = delete_local_transfer_record,
    ) -> None:
        self._store = store
        self._plex_api = plex_api
        self._downloaders = downloaders
        self._cleanup = cleanup
        self._delete_sync = delete_sync
        self._notifier = notifier
        self._servers_provider = servers_provider
        self._media_roots = media_roots_provider
        self._dl_roots = download_roots_provider
        self._ex_words = exclude_words_provider
        self._schedule_once = schedule_once
        self._clock = clock
        self._delete_history = delete_history_fn
        self._lock = threading.RLock()
        self._run_lock = threading.Lock()
        self._phase2_lock = threading.Lock()
        self.enabled = False
        self.min_seeding_days = DEFAULT_RELEASE_MIN_DAYS
        self._configured_once = False
        self._preview = _PreviewSnap()
        self._cooldown_until: dict[str, float] = {}
        self._resume_after_gid: Optional[str] = None

    def _invalidate_preview(self) -> None:
        with self._lock:
            self._preview = _PreviewSnap(
                min_seeding_days=self.min_seeding_days,
                protected_tags=self._cleanup.protected_tags_folded,
            )

    def _reset_runtime_progress(self) -> None:
        with self._lock:
            self._cooldown_until.clear()
            self._resume_after_gid = None

    def _set_cooldown(self, gid: str, until: float, now: float) -> None:
        with self._lock:
            if len(self._cooldown_until) >= _MAX_COOLDOWN_ENTRIES and gid not in self._cooldown_until:
                expired = [k for k, v in self._cooldown_until.items() if v <= now]
                for k in expired:
                    self._cooldown_until.pop(k, None)
                if len(self._cooldown_until) >= _MAX_COOLDOWN_ENTRIES:
                    oldest = min(self._cooldown_until, key=self._cooldown_until.__getitem__)
                    self._cooldown_until.pop(oldest, None)
            self._cooldown_until[gid] = until

    def _is_cooled_down(self, gid: str, now: float) -> bool:
        with self._lock:
            exp = self._cooldown_until.get(gid)
            if exp is None:
                return False
            if exp <= now:
                self._cooldown_until.pop(gid, None)
                return False
            return True

    def configure(
        self,
        *,
        enabled: bool,
        min_seeding_days: int = DEFAULT_RELEASE_MIN_DAYS,
        release_flag: Optional[bool] = None,
    ) -> None:
        days = max(0, min(365, int(min_seeding_days)))
        flag = bool(enabled) if release_flag is None else bool(release_flag)
        with self._lock:
            days_changed = self._configured_once and days != self.min_seeding_days
            self._configured_once = True
            self.enabled = bool(enabled)
            self.min_seeding_days = days
            if days_changed:
                self._preview = _PreviewSnap(
                    min_seeding_days=days,
                    protected_tags=self._cleanup.protected_tags_folded,
                )
                self._cooldown_until.clear()
                self._resume_after_gid = None

        def _sync(rl: dict[str, Any]) -> None:
            cmd = rl.get("confirmed_min_days")
            keep_ok = flag and bool(rl.get("confirmed")) and isinstance(cmd, int) and days >= cmd
            rl["confirmed"] = keep_ok
            rl["confirmed_min_days"] = cmd if keep_ok else None

        self._store.update_release_state(_sync)

    def _load_smalls(self, rl: dict[str, Any]) -> list[ReleaseSmallConfirmItem]:
        out = []
        for raw in (rl.get("small_confirms") or {}).values():
            try:
                out.append(ReleaseSmallConfirmItem.model_validate(raw))
            except Exception:  # noqa: BLE001
                continue
        return sorted(out, key=lambda x: x.created_at, reverse=True)

    def get_status(self) -> ReleaseLocalStatus:
        rl = self._store.get_release_state()
        return ReleaseLocalStatus(
            enabled=self.enabled,
            confirmed=bool(rl.get("confirmed")),
            confirmed_min_days=rl.get("confirmed_min_days"),
            min_seeding_days=self.min_seeding_days,
            kept_local_count=len(rl.get("kept_unit_keys") or ()),
            active_jobs=self._store.list_jobs(kinds=frozenset({"release_run", "release_phase2"})),
            small_confirm_items=self._load_smalls(rl),
        )

    def attention_items(self) -> list[AttentionItem]:
        rl = self._store.get_release_state()
        out: list[AttentionItem] = []
        if self.enabled and not rl.get("confirmed"):
            out.append(
                AttentionItem(
                    item_id="release_unconfirmed",
                    title="待确认释放清单",
                    category="release_unconfirmed",
                    reason="释放本地已开启但尚未确认释放清单，请先预览并确认后再自动执行",
                    retryable=False,
                    created_at=float(self._clock()),
                )
            )
        for s in self._load_smalls(rl):
            out.append(
                AttentionItem(
                    item_id=f"release_small:{s.group_id}",
                    title=s.title,
                    year=s.year,
                    category="release_confirm",
                    reason=s.reason,
                    size=s.local_size,
                    retryable=False,
                    created_at=s.created_at,
                )
            )
        return out

    def _active_phase2_guards(self) -> tuple[set[int], set[str]]:
        """收集正处于 release_phase2 收尾阶段的 history_id 与种子哈希，防止窗口期重入。"""
        hids: set[int] = set()
        hashes: set[str] = set()
        for job in self._store.list_jobs(kinds=frozenset({"release_phase2"})):
            payload = job.payload
            for s in (payload.get("files") or ()):
                if isinstance(s, Mapping):
                    if (hid := parse_optional_int(s.get("history_id"))) is not None:
                        hids.add(hid)
                    if dh := str(s.get("download_hash") or "").strip().lower():
                        hashes.add(dh)
            for raw_hid in (payload.get("extra_history_ids") or ()):
                if (hid := parse_optional_int(raw_hid)) is not None:
                    hids.add(hid)
            for raw_h in (payload.get("torrent_hashes") or ()):
                if dh := str(raw_h or "").strip().lower():
                    hashes.add(dh)
        return hids, hashes

    def get_preview(
        self,
        *,
        min_seeding_days: Optional[int] = None,
        protected_tags: Optional[str | Sequence[str]] = None,
        cursor: Optional[str] = None,
        limit: int = 100,
    ) -> ReleasePreviewData:
        days = max(0, min(365, int(self.min_seeding_days if min_seeding_days is None else min_seeding_days)))
        if protected_tags is None:
            prot = self._cleanup.protected_tags_folded
        else:
            prot = frozenset(t.casefold() for t in parse_protected_tags(protected_tags))
        lim = max(1, min(500, int(limit or 100)))
        now = float(self._clock())
        confirmed = bool(self._store.get_release_state().get("confirmed"))
        need_build = False
        with self._lock:
            s = self._preview
            same_key = s.min_seeding_days == days and s.protected_tags == prot
            if s.state == "error" and same_key and (now - s.error_at) < _PREVIEW_ERROR_TTL_SECONDS:
                raise ValueError(s.error_message or "生成释放本地预览失败，请稍后重试")
            if s.state == "ready" and same_key and (now - s.built_at) < _PREVIEW_TTL_SECONDS:
                off = int(cursor) if (cursor and cursor.isdigit()) else 0
                return ReleasePreviewData(
                    state="ready",
                    scanned=s.scanned,
                    total=s.total,
                    enabled=self.enabled,
                    confirmed=confirmed,
                    min_seeding_days=days,
                    total_groups=len(s.groups),
                    total_estimated_freed_bytes=sum(g.estimated_freed_bytes for g in s.groups),
                    groups=s.groups[off : off + lim],
                    seeding_groups=list(s.seeding_groups),
                    next_cursor=str(off + lim) if (off + lim) < len(s.groups) else None,
                    skipped_notes=list(s.skipped_notes),
                )
            if s.state != "building" or not same_key:
                self._preview = _PreviewSnap(min_seeding_days=days, protected_tags=prot, state="building", total=0)
                need_build = True
            sc, tot = self._preview.scanned, self._preview.total
        if need_build:
            ok = self._schedule_once(
                JOB_ID_RELEASE_PREVIEW,
                lambda d=days, p=prot: self.build_preview_snapshot(d, p),
                "构建释放本地预览",
                0.0,
            )
            if not ok:
                threading.Thread(
                    target=self.build_preview_snapshot,
                    args=(days, prot),
                    name="cirvel-preview",
                    daemon=True,
                ).start()
        return ReleasePreviewData(
            state="building",
            scanned=sc,
            total=tot,
            enabled=self.enabled,
            confirmed=confirmed,
            min_seeding_days=days,
        )

    def build_preview_snapshot(
        self,
        min_seeding_days: int,
        protected_tags: Optional[frozenset[str]] = None,
    ) -> None:
        prot = self._cleanup.protected_tags_folded if protected_tags is None else frozenset(protected_tags)
        with self._lock:
            if self._preview.state != "building":
                self._preview = _PreviewSnap(
                    min_seeding_days=min_seeding_days,
                    protected_tags=prot,
                    state="building",
                )
        try:
            now = float(self._clock())
            kept = set(self._store.get_release_state().get("kept_unit_keys") or ())
            servers, endpoints = self._servers_provider()
            notes: list[str] = [] if servers else ["尚未检测到可用的 Plex 服务器"]
            for srv in servers:
                if srv.error:
                    notes.append(f"Plex「{srv.name}」：{srv.error}")
                elif srv.libraries_error:
                    notes.append(f"Plex「{srv.name}」：{srv.libraries_error}")
            inv = None
            try:
                inv = self._downloaders.inspect_all()
            except DownloaderQueryError as exc:
                notes.append(str(exc))
            if inv is not None and inv.unavailable_downloaders:
                off_names = "、".join(sorted(inv.unavailable_downloaders))
                notes.append(f"下载器（{off_names}）当前离线，涉及该目录的条目已暂缓")

            candidates: list[_CandidateGroup] = []
            if inv is not None:
                p2_hids, p2_hashes = self._active_phase2_guards()
                candidates = self._collect_candidate_groups(
                    inv,
                    now=now,
                    kept=kept,
                    phase2_hids=p2_hids,
                    phase2_hashes=p2_hashes,
                )
            tot = len(candidates)
            with self._lock:
                if (
                    self._preview.min_seeding_days == min_seeding_days
                    and self._preview.protected_tags == prot
                    and self._preview.state == "building"
                ):
                    self._preview.total = tot

            ready: list[ReleasePreviewGroup] = []
            seeding: list[ReleasePreviewGroup] = []
            work_cache: dict[tuple[Any, ...], list[PlexMediaItemInfo]] = {}
            min_secs = float(min_seeding_days) * 86400.0
            scanned = 0

            for cand in candidates:
                scanned += 1
                if inv is not None and cand.blocked_reason is None:
                    plans, status = self._eval_candidate(
                        cand,
                        servers=servers,
                        endpoints=endpoints,
                        inventory=inv,
                        min_secs=min_secs,
                        now=now,
                        protected=prot,
                        p_keys=frozenset(),
                        p_files=frozenset(),
                        allow_unmatured=True,
                        work_cache=work_cache,
                    )
                    if plans and status in {"ready", "seeding"} and not any(p.unit_key in kept for p in plans):
                        h = plans[0]
                        els = [
                            e
                            for t in cand.torrents
                            if (
                                e := torrent_elapsed_seconds(
                                    t,
                                    now=now,
                                    fallback_transfer_ts=cand.fallback_transfer_ts or h.transfer_ts,
                                )
                            )
                            is not None
                        ]
                        grp = ReleasePreviewGroup(
                            group_id=cand.gid,
                            unit_key=h.unit_key,
                            title=h.title,
                            year=h.year,
                            media_type=h.media_type,
                            poster=h.poster,
                            item_count=len(plans),
                            estimated_freed_bytes=sum(p.local_size for p in plans),
                            seeding_days=round(min(els) / 86400.0, 2) if els else None,
                            torrent_names=[t.name or t.hash for t in cand.torrents],
                            files=[p.local_mp_path for p in plans],
                        )
                        (ready if status == "ready" else seeding).append(grp)
                with self._lock:
                    if (
                        self._preview.state == "building"
                        and self._preview.min_seeding_days == min_seeding_days
                        and self._preview.protected_tags == prot
                    ):
                        self._preview.scanned = scanned
            with self._lock:
                if (
                    self._preview.state == "building"
                    and self._preview.min_seeding_days == min_seeding_days
                    and self._preview.protected_tags == prot
                ):
                    self._preview = _PreviewSnap(
                        min_seeding_days=min_seeding_days,
                        protected_tags=prot,
                        state="ready",
                        scanned=scanned,
                        total=tot,
                        built_at=float(self._clock()),
                        groups=ready,
                        seeding_groups=seeding,
                        skipped_notes=list(dict.fromkeys(notes)),
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 构建释放本地预览失败：{exc}")
            with self._lock:
                if (
                    self._preview.min_seeding_days == min_seeding_days
                    and self._preview.protected_tags == prot
                    and self._preview.state == "building"
                ):
                    self._preview = _PreviewSnap(
                        min_seeding_days=min_seeding_days,
                        protected_tags=prot,
                        state="error",
                        error_at=float(self._clock()),
                        error_message=f"生成释放本地预览失败：{exc}",
                    )

    def confirm_release(self, *, min_seeding_days: int, keep_local_unit_keys: Sequence[str] = ()) -> ReleaseLocalStatus:
        if int(min_seeding_days) != self.min_seeding_days:
            raise ValueError(
                f"确认天数（{min_seeding_days}）与已保存天数（{self.min_seeding_days}）不一致，请先保存设置"
            )
        keys = [k.strip() for k in keep_local_unit_keys if isinstance(k, str) and k.strip()]

        def _confirm(rl: dict[str, Any]) -> None:
            rl["confirmed"] = True
            rl["confirmed_min_days"] = int(min_seeding_days)
            rl["kept_unit_keys"] = list(dict.fromkeys([*(rl.get("kept_unit_keys") or ()), *keys]))

        self._store.update_release_state(_confirm)
        self._invalidate_preview()
        self._reset_runtime_progress()
        self._store.put_job(
            PendingJob(
                job_id=JOB_ID_RELEASE_MANUAL,
                kind="release_run",
                title="执行已确认释放清单",
                created_at=float(self._clock()),
                payload={"trigger": "manual"},
            )
        )
        self._schedule_once(JOB_ID_RELEASE_MANUAL, lambda: self.run_cycle(trigger="manual"), "释放本地执行", 0.0)
        return self.get_status()

    def decide_small_group(
        self,
        group_id: str,
        action: Literal["force_release", "keep_local"],
    ) -> tuple[bool, str, ReleaseLocalStatus]:
        gid = group_id.strip().removeprefix("release_small:")
        raw = (self._store.get_release_state().get("small_confirms") or {}).get(gid)
        if not isinstance(raw, dict):
            return False, "未找到对应的待确认项", self.get_status()
        item = ReleaseSmallConfirmItem.model_validate(raw)
        if action == "keep_local":
            def _keep(s: dict[str, Any]) -> None:
                s["small_confirms"].pop(gid, None)
                if item.unit_key and item.unit_key not in s["kept_unit_keys"]:
                    s["kept_unit_keys"].append(item.unit_key)

            self._store.update_release_state(_keep)
            self._invalidate_preview()
            return True, "已保留本地，不再自动释放", self.get_status()
        if (ep := self._servers_provider()[1].get(item.server_name)) is None:
            return False, f"找不到 Plex「{item.server_name}」连接配置", self.get_status()
        total_now = 0
        for f in item.files:
            try:
                st = os.lstat(str(f.get("local_mp_path") or ""))
            except OSError:
                return False, "本地文件已不存在，取消释放", self.get_status()
            if not stat.S_ISREG(st.st_mode) or st.st_size > int(f.get("local_size") or 0):
                return False, "本地文件体积已变大，已取消释放", self.get_status()
            total_now += st.st_size
        if total_now > item.local_size:
            return False, "本地文件体积已变大，已取消释放", self.get_status()
        for f in item.files:
            for cs in (f.get("checked_strms") or [f]):
                res = self._plex_api.check_strm(
                    ep,
                    strm_part_id=int(cs["strm_part_id"]),
                    local_part_id=int(cs.get("local_part_id") or f["local_part_id"]),
                    trigger="manual",
                )
                if res.http_status == 200:
                    self._store.clear_attention(*_RELEASE_CONFIG_ATTENTIONS)
                if res.status != "usable":
                    return (
                        False,
                        res.message or f"网盘 STRM 不可用（{res.reason or res.status}），未释放",
                        self.get_status(),
                    )
        self._store.update_release_state(lambda s: s["small_confirms"].pop(gid, None))
        self._invalidate_preview()
        jid = f"release_force_{gid}"
        self._store.put_job(
            PendingJob(
                job_id=jid,
                kind="release_run",
                title=item.title,
                year=item.year,
                media_type=item.media_type,
                created_at=float(self._clock()),
                payload={"trigger": "manual", "force_item": item.model_dump(mode="json")},
            )
        )
        self._schedule_once(jid, lambda x=jid: self._exec_force_job(x), f"释放本地：{item.title}", 0.0)
        return True, "已通过核验并开始立即释放本地文件", self.get_status()

    def restore_kept(self, unit_keys: Optional[Sequence[str]] = None) -> tuple[int, ReleaseLocalStatus]:
        tgts = {k.strip() for k in (unit_keys or ()) if isinstance(k, str) and k.strip()}
        cnt = [0]

        def _mut(rl: dict[str, Any]) -> None:
            prev = list(rl.get("kept_unit_keys") or ())
            kept = [] if not tgts else [k for k in prev if k not in tgts]
            cnt[0] = len(prev) - len(kept)
            rl["kept_unit_keys"] = kept

        self._store.update_release_state(_mut)
        if cnt[0]:
            self._invalidate_preview()
            self._reset_runtime_progress()
        return cnt[0], self.get_status()

    def notify_library_new(self, _payload: Optional[dict[str, Any]] = None) -> None:
        """收到 library.new 时清空内存冷却表，让等待 STRM 的种子组下轮即时复查。"""
        if not self.enabled:
            return
        with self._lock:
            self._cooldown_until.clear()

    def _collect_candidate_groups(
        self,
        inventory: TorrentIndex,
        *,
        now: float,
        kept: set[str],
        phase2_hids: set[int],
        phase2_hashes: set[str],
    ) -> list[_CandidateGroup]:
        """从全部活跃下载器种子反查整理记录并按传递闭包归组，按 (最晚完成或整理时间戳, gid) 排序。"""
        active_torrents = sorted(
            (t for items in inventory.torrents_by_downloader.values() for t in items),
            key=lambda t: (t.downloader, t.hash),
        )
        if not active_torrents:
            return []
        vexts = host_video_extensions() - {".strm"}
        dl_roots = self._dl_roots()

        batch_rows = fetch_transfers_by_hashes(
            [t.hash for t in active_torrents],
            batch_size=500,
            dest_local_only=True,
        )
        hash_rows_cache: dict[str, list[TransferRow]] = {}
        for row in batch_rows:
            if dh := str(row.download_hash or "").strip().lower():
                hash_rows_cache.setdefault(dh, []).append(row)

        # 优先处理命中 hash 的主种，其传递闭包可提前覆盖同目录辅种，避免多余前缀查询
        ordered_torrents = [
            *(t for t in active_torrents if t.hash in hash_rows_cache),
            *(t for t in active_torrents if t.hash not in hash_rows_cache),
        ]
        prefix_rows_cache: dict[str, list[TransferRow]] = {}
        visited_torrents: set[tuple[str, str]] = set()
        visited_history_ids: set[int] = set()
        seen_gids: set[str] = set()
        candidates: list[_CandidateGroup] = []

        for t in ordered_torrents:
            tkey = (t.downloader, t.hash)
            if tkey in visited_torrents:
                continue
            if t.hash in phase2_hashes:
                visited_torrents.add(tkey)
                continue
            if t.hash in hash_rows_cache:
                seed_rows = hash_rows_cache[t.hash]
            elif t.mapped_content_path:
                if t.mapped_content_path not in prefix_rows_cache:
                    prefix_rows_cache[t.mapped_content_path] = fetch_transfers_by_src_prefix(
                        t.mapped_content_path,
                        dest_local_only=True,
                    )
                seed_rows = prefix_rows_cache[t.mapped_content_path]
            else:
                seed_rows = []
            if not seed_rows:
                continue

            seed_videos = [
                r
                for r in seed_rows
                if r.id not in visited_history_ids
                and is_local_storage(r.dest_storage)
                and is_video_path(str(r.dest or ""), vexts)
            ]
            if not seed_videos:
                continue

            grouped_seeds: dict[str, list[TransferRow]] = {}
            for r in seed_videos:
                dl_h = str(r.download_hash or "").strip().lower()
                gkey = dl_h if dl_h else f"nohash:{t.downloader}:{t.hash}"
                grouped_seeds.setdefault(gkey, []).append(r)

            for gkey, sub_rows in grouped_seeds.items():
                if all(r.id in visited_history_ids for r in sub_rows):
                    continue
                if gkey.startswith("nohash:"):
                    raw_grecs = list(seed_rows)
                else:
                    if gkey not in hash_rows_cache:
                        hash_rows_cache[gkey] = [
                            r for r in fetch_transfers_by_hash(gkey) if is_local_storage(r.dest_storage)
                        ]
                    raw_map = {r.id: r for r in hash_rows_cache[gkey]}
                    for r in sub_rows:
                        raw_map.setdefault(r.id, r)
                    raw_grecs = list(raw_map.values())

                visited_history_ids.update(r.id for r in raw_grecs)
                if any(r.id in phase2_hids for r in raw_grecs):
                    visited_torrents.add(tkey)
                    continue

                video_grecs = dedup_latest_by_dest(
                    [r for r in raw_grecs if is_video_path(str(r.dest or ""), vexts)]
                )
                aux_hids = [
                    r.id
                    for r in raw_grecs
                    if not is_video_path(str(r.dest or ""), vexts) and is_local_storage(r.dest_storage)
                ]
                if not video_grecs:
                    continue

                dest_stats: dict[int, os.stat_result] = {}
                valid_dests = True
                for gr in video_grecs:
                    gd = normalize_posix_path(str(gr.dest or ""))
                    if not gd:
                        valid_dests = False
                        break
                    try:
                        gst = os.lstat(gd)
                        if not stat.S_ISREG(gst.st_mode):
                            valid_dests = False
                            break
                    except OSError:
                        valid_dests = False
                        break
                    if not is_latest_local_for_dest(gr):
                        valid_dests = False
                        break
                    dest_stats[gr.id] = gst
                if not valid_dests:
                    continue

                if any(make_unit_key(gr) in kept for gr in video_grecs):
                    visited_torrents.add(tkey)
                    continue

                torrents: dict[tuple[str, str], TorrentSnapshot] = {}
                cov_fids: dict[tuple[str, str], set[int]] = {}
                blocked_reason: Optional[str] = None
                for gr in video_grecs:
                    gsrc = normalize_posix_path(str(gr.src or ""))
                    gst = dest_stats[gr.id]
                    if not gsrc or not is_local_storage(gr.src_storage):
                        continue
                    blk, off_dls = inventory.check_record_downloader(
                        str(gr.downloader or "").strip() or None,
                        block_disabled=True,
                    )
                    if blk:
                        blocked_reason = "blocked_retry"
                        break
                    ov_pre, nv_pre = self._cleanup.offline_root_conflicts([gsrc], off_dls)
                    if ov_pre or nv_pre:
                        blocked_reason = "blocked_retry"
                        break
                    ssz, sdev, sino = extract_fileitem_meta(gr.src_fileitem)
                    try:
                        mt, fids, _, vfiles, _, _, _ = self._cleanup.resolve_source_and_torrents(
                            inventory,
                            src_path=gsrc,
                            rec_dl=str(gr.downloader or "").strip() or None,
                            rec_hash=str(gr.download_hash or "").strip().lower() or None,
                            src_exp_sz=ssz or gst.st_size,
                            src_dev=sdev,
                            src_ino=sino,
                            roots=dl_roots,
                            dest_inode=(gst.st_dev, gst.st_ino),
                        )
                    except Exception:  # noqa: BLE001
                        blocked_reason = "blocked_retry"
                        break
                    ov_post, nv_post = self._cleanup.offline_root_conflicts(list(vfiles), off_dls)
                    if ov_post or nv_post:
                        blocked_reason = "blocked_retry"
                        break
                    for k, mt_t in mt.items():
                        torrents[k] = mt_t
                        cov_fids.setdefault(k, set()).update(fids.get(k, ()))

                visited_torrents.add(tkey)
                visited_torrents.update(torrents.keys())

                if blocked_reason is None and not torrents:
                    continue
                if any(mt_t.hash in phase2_hashes for mt_t in torrents.values()):
                    continue

                tlist = [torrents[k] for k in sorted(torrents)] if torrents else [t]
                gid = (
                    "torrent:"
                    + hashlib.sha1("|".join(f"{x.downloader}:{x.hash}" for x in tlist).encode()).hexdigest()[:12]
                )
                if gid in seen_gids:
                    continue
                seen_gids.add(gid)

                fallback_ts = max(
                    (ts for gr in video_grecs if (ts := parse_transfer_date(gr.date)) is not None),
                    default=0.0,
                )
                t_timestamps: list[float] = []
                for mt_t in tlist:
                    if mt_t.completed_at and mt_t.completed_at > 0:
                        t_timestamps.append(float(mt_t.completed_at))
                    elif fallback_ts > 0:
                        t_timestamps.append(fallback_ts)
                    elif mt_t.seeding_seconds is not None and mt_t.seeding_seconds >= 0:
                        t_timestamps.append(max(0.0, now - float(mt_t.seeding_seconds)))
                    else:
                        t_timestamps.append(0.0)
                latest_ts = max(t_timestamps, default=fallback_ts)

                candidates.append(
                    _CandidateGroup(
                        gid=gid,
                        latest_ts=latest_ts,
                        fallback_transfer_ts=fallback_ts,
                        video_grecs=video_grecs,
                        dest_stats=dest_stats,
                        aux_hids=aux_hids,
                        torrents=tlist,
                        cov_fids=cov_fids,
                        blocked_reason=blocked_reason,
                    )
                )

        candidates.sort(key=lambda g: (g.latest_ts, g.gid))
        return candidates

    def _match_plex(
        self,
        rec: TransferRow,
        dest: str,
        local_sz: int,
        servers: Sequence[PlexServerStatus],
        endpoints: dict[str, PlexServerEndpoint],
        *,
        work_cache: Optional[dict[tuple[Any, ...], list[PlexMediaItemInfo]]] = None,
    ) -> Optional[tuple[PlexServerStatus, PlexMediaItemInfo, PlexPartInfo, list[tuple[int, list[dict[str, Any]]]]]]:
        sec_t: Literal["movie", "show"] = "show" if record_media_type(rec.type) == "tv" else "movie"
        title, year = split_title_year(str(rec.title or "").strip(), parse_optional_int(rec.year))
        season = parse_optional_int(str(rec.seasons or "").strip().lstrip("Ss")) if rec.seasons else None
        segs = path_parts(dest)
        if len(segs) < 2:
            return None
        t2 = fold_parts(segs[-2:])
        t3 = fold_parts(segs[-3:]) if len(segs) >= 3 else ()
        stem = PurePosixPath(dest).stem

        for srv in servers:
            if not srv.server_id or (ep := endpoints.get(srv.name)) is None:
                continue
            cache_key = (
                srv.server_id,
                sec_t,
                rec.media_source or "",
                rec.media_id or "",
                title,
                year,
                season,
                "" if (rec.media_id or title) else stem,
            )
            if work_cache is not None and cache_key in work_cache:
                items = work_cache[cache_key]
            else:
                try:
                    items = self._plex_api.find_work_items(
                        ep,
                        srv,
                        media_type=sec_t,
                        title=title or None,
                        year=year,
                        media_source=rec.media_source,
                        media_id=rec.media_id,
                        season=season,
                        filename_stem=stem,
                    )
                except PlexClientError:
                    continue
                if work_cache is not None:
                    work_cache[cache_key] = items
            lhits: list[tuple[PlexMediaItemInfo, PlexPartInfo]] = []
            for it in items:
                for p in it.parts:
                    if p.is_strm or p.part_id is None or not sizes_match(p.size, local_sz):
                        continue
                    ps = path_parts(p.part_file)
                    if len(ps) < 2:
                        continue
                    tail_ok = (sec_t == "show" and t3 and len(ps) >= 3 and fold_parts(ps[-3:]) == t3) or (
                        fold_parts(ps[-2:]) == t2
                    )
                    if tail_ok:
                        lhits.append((it, p))
            if not lhits:
                continue
            per_hit: list[tuple[int, list[dict[str, Any]]]] = []
            seen_lpid: set[int] = set()
            for hit_it, lpart in lhits:
                assert lpart.part_id is not None
                cands = [
                    {
                        "strm_part_id": p.part_id,
                        "strm_path": p.part_file,
                        "strm_section_id": hit_it.section_id,
                        "strm_rating_key": hit_it.rating_key,
                    }
                    for p in hit_it.parts
                    if p.is_strm and p.part_id is not None
                ]
                if not cands:
                    cands = [
                        {
                            "strm_part_id": p.part_id,
                            "strm_path": p.part_file,
                            "strm_section_id": o.section_id,
                            "strm_rating_key": o.rating_key,
                        }
                        for o in items
                        if o.section_id != hit_it.section_id
                        and (sec_t != "show" or (o.season == hit_it.season and o.episode == hit_it.episode))
                        for p in o.parts
                        if p.is_strm and p.part_id is not None
                    ]
                if not cands:
                    per_hit = []
                    break
                if lpart.part_id not in seen_lpid:
                    seen_lpid.add(lpart.part_id)
                    per_hit.append((lpart.part_id, cands))
            if per_hit:
                return srv, lhits[0][0], lhits[0][1], per_hit
        return None

    def _eval_candidate(
        self,
        cand: _CandidateGroup,
        *,
        servers: Sequence[PlexServerStatus],
        endpoints: dict[str, PlexServerEndpoint],
        inventory: TorrentIndex,
        min_secs: float,
        now: float,
        protected: frozenset[str],
        p_keys: frozenset[str],
        p_files: frozenset[str],
        allow_unmatured: bool = False,
        work_cache: Optional[dict[tuple[Any, ...], list[PlexMediaItemInfo]]] = None,
    ) -> tuple[list[_FilePlan], str]:
        if cand.blocked_reason is not None:
            return [], cand.blocked_reason

        seeding_wait = False
        for t in cand.torrents:
            try:
                check_torrent_guard(t, protected_tags_folded=protected)
            except Exception:  # noqa: BLE001
                return [], "blocked_retry"
            if t.is_downloading:
                return [], "blocked_retry"
            if min_secs > 0:
                el = torrent_elapsed_seconds(t, now=now, fallback_transfer_ts=cand.fallback_transfer_ts or None)
                if el is None or el < min_secs:
                    seeding_wait = True
        if seeding_wait and not allow_unmatured:
            return [], "seeding"

        all_vexts = host_video_extensions()
        exw = tuple(self._ex_words())
        cpaths = {normalize_posix_path(str(g.src or "")) for g in cand.video_grecs if g.src}
        for t in cand.torrents:
            try:
                tfs = inventory.get_files(t)
            except Exception:  # noqa: BLE001
                return [], "blocked_retry"
            rsz = max((f.size for f in tfs if f.wanted and is_video_path(f.raw_name, all_vexts)), default=0)
            mv = [
                f
                for f in tfs
                if f.wanted
                and is_video_path(f.raw_name, all_vexts)
                and not is_non_main_feature(f, torrent_name=t.name, ref_size=rsz, exclude_words=exw)
            ]
            cids = cand.cov_fids.get((t.downloader, t.hash), set())
            if not mv or not all((f.file_id in cids if f.file_id is not None else f.mapped_path in cpaths) for f in mv):
                return [], "no_strm"

        plans: list[_FilePlan] = []
        for gr in cand.video_grecs:
            gd = normalize_posix_path(str(gr.dest or ""))
            gst = cand.dest_stats.get(gr.id)
            if not gd or gst is None:
                return [], "skip_permanent"
            hit = self._match_plex(gr, gd, gst.st_size, servers, endpoints, work_cache=work_cache)
            if hit is None:
                return [], "no_strm"
            srv, item, lpart, schecks = hit
            assert lpart.part_id is not None
            if item.rating_key in p_keys or lpart.part_file in p_files:
                return [], "playing"
            ct, yr = split_title_year(
                str(gr.title or "").strip() or PurePosixPath(gd).stem,
                parse_optional_int(gr.year),
            )
            ssz, sdev, sino = extract_fileitem_meta(gr.src_fileitem)
            plans.append(
                _FilePlan(
                    history_id=gr.id,
                    unit_key=make_unit_key(gr),
                    title=ct,
                    local_mp_path=gd,
                    local_size=gst.st_size,
                    src_path=normalize_posix_path(str(gr.src or "")) or None,
                    downloader=str(gr.downloader or "").strip() or None,
                    download_hash=str(gr.download_hash or "").strip().lower() or None,
                    server_name=srv.name,
                    server_id=srv.server_id or "",
                    section_id=item.section_id,
                    section_type=item.section_type,
                    rating_key=item.rating_key,
                    local_part_id=lpart.part_id,
                    local_plex_path=lpart.part_file,
                    local_plex_dir=lpart.plex_dir,
                    strm_checks=schecks,
                    src_size=ssz,
                    src_dev=sdev,
                    src_ino=sino,
                    poster=str(gr.image or "").strip() or None,
                    year=yr,
                    media_type=record_media_type(gr.type),
                    transfer_ts=parse_transfer_date(gr.date),
                )
            )
        if len({p.server_id for p in plans}) != 1:
            return [], "blocked_retry"
        return plans, ("seeding" if seeding_wait else "ready")

    def run_cycle(self, *, trigger: Literal["scheduled", "manual"] = "scheduled") -> None:
        with self._run_lock:
            rl = self._store.get_release_state()
            if not self.enabled or not rl.get("confirmed"):
                return
            self._store.remove_job(JOB_ID_RELEASE_MANUAL)
            self._store.remove_job(JOB_ID_RELEASE_429)
            servers, endpoints = self._servers_provider()
            if not servers:
                return
            p_keys: set[str] = set()
            p_files: set[str] = set()
            for s in servers:
                if ep := endpoints.get(s.name):
                    try:
                        pk, pf = self._plex_api.fetch_active_sessions(ep)
                        p_keys.update(pk)
                        p_files.update(pf)
                    except PlexClientError:
                        return
            try:
                inv = self._downloaders.inspect_all()
            except DownloaderQueryError:
                return

            now = float(self._clock())
            min_secs = float(self.min_seeding_days) * 86400.0
            prot = self._cleanup.protected_tags_folded
            kept = set(rl.get("kept_unit_keys") or ())
            smalls = set((rl.get("small_confirms") or {}).keys())
            fpk, fpf = frozenset(p_keys), frozenset(p_files)
            p2_hids, p2_hashes = self._active_phase2_guards()

            candidates = self._collect_candidate_groups(
                inv,
                now=now,
                kept=kept,
                phase2_hids=p2_hids,
                phase2_hashes=p2_hashes,
            )
            if not candidates:
                with self._lock:
                    self._resume_after_gid = None
                return

            with self._lock:
                resume_gid = self._resume_after_gid
            if resume_gid:
                idx = next((i for i, c in enumerate(candidates) if c.gid == resume_gid), None)
                if idx is not None:
                    candidates = [*candidates[idx + 1 :], *candidates[: idx + 1]]

            work_cache: dict[tuple[Any, ...], list[PlexMediaItemInfo]] = {}
            checked_groups = 0
            last_completed_gid: Optional[str] = None

            for cand in candidates:
                if cand.gid in smalls or self._is_cooled_down(cand.gid, now):
                    continue
                plans, status = self._eval_candidate(
                    cand,
                    servers=servers,
                    endpoints=endpoints,
                    inventory=inv,
                    min_secs=min_secs,
                    now=now,
                    protected=prot,
                    p_keys=fpk,
                    p_files=fpf,
                    work_cache=work_cache,
                )
                if status == "seeding" or status == "skip_permanent":
                    continue
                if status in {"no_strm", "playing", "blocked_retry"}:
                    self._set_cooldown(cand.gid, now + _COOLDOWN_TRANSIENT_SECONDS, now)
                    checked_groups += 1
                    last_completed_gid = cand.gid
                    if checked_groups >= _MAX_GROUPS_PER_CYCLE:
                        with self._lock:
                            self._resume_after_gid = last_completed_gid
                        return
                    continue
                if any(p.unit_key in kept for p in plans):
                    continue
                checked_groups += 1
                stop_all = self._verify_and_release_group(
                    cand,
                    plans=plans,
                    trigger=trigger,
                    endpoints=endpoints,
                    now=now,
                )
                if stop_all:
                    with self._lock:
                        self._resume_after_gid = last_completed_gid
                    return
                last_completed_gid = cand.gid
                if checked_groups >= _MAX_GROUPS_PER_CYCLE:
                    with self._lock:
                        self._resume_after_gid = last_completed_gid
                    return

            with self._lock:
                self._resume_after_gid = None

    def _verify_and_release_group(
        self,
        cand: _CandidateGroup,
        *,
        plans: list[_FilePlan],
        trigger: Literal["scheduled", "manual"],
        endpoints: dict[str, PlexServerEndpoint],
        now: float,
    ) -> bool:
        if (ep := endpoints.get(plans[0].server_name)) is None:
            self._set_cooldown(cand.gid, now + _COOLDOWN_TRANSIENT_SECONDS, now)
            return False

        specs: list[dict[str, Any]] = []
        tot_loc, tot_cld, smaller = 0, 0, False
        strm_sizes: dict[str, int] = {}
        for fp in plans:
            file_cld, primary, checked, seen_strm_paths = 0, None, [], set()
            for lpid, cands in fp.strm_checks:
                chosen, csize = None, 0
                for cand_strm in cands:
                    res = self._plex_api.check_strm(
                        ep,
                        strm_part_id=int(cand_strm["strm_part_id"]),
                        local_part_id=lpid,
                        trigger=trigger,
                    )
                    if res.http_status == 200:
                        self._store.clear_attention(*_RELEASE_CONFIG_ATTENTIONS)
                    if res.status == "usable" and res.size is not None:
                        chosen, csize = cand_strm, res.size
                        break
                    if res.status in {"rate_limited", "host_paused", "queue_busy", "quiet_hours"}:
                        ra = max(1, int(res.retry_after or (15 if res.status == "queue_busy" else 600)))
                        self._store.put_job(
                            PendingJob(
                                job_id=JOB_ID_RELEASE_429,
                                kind="release_run",
                                title="释放本地限流续跑",
                                created_at=now,
                                retry_after=now + ra,
                                payload={"trigger": trigger},
                            )
                        )
                        self._schedule_once(
                            JOB_ID_RELEASE_429,
                            lambda t=trigger: self.run_cycle(trigger=t),
                            "释放本地续跑",
                            float(ra),
                        )
                        return True
                    if res.status in {"admin_required", "unsupported_server", "unclaimed", "secure_required"}:
                        cat = "admin_required" if res.status == "admin_required" else "manual_check"
                        self._store.add_attention(
                            AttentionItem(
                                item_id=f"release_{res.status}",
                                title="释放本地需要检查 Plex 配置",
                                category=cat,
                                reason=res.message,
                                retryable=True,
                                created_at=now,
                            )
                        )
                        return True
                    if res.status == "unsafe":
                        self._store.add_attention(
                            AttentionItem(
                                item_id=f"release_unsafe:{cand.gid}",
                                title=fp.title,
                                year=fp.year,
                                category="unsafe",
                                reason=res.message or f"安全核验未通过（{res.reason}），已跳过释放",
                                location=fp.local_mp_path,
                                retryable=False,
                                created_at=now,
                            )
                        )
                        self._set_cooldown(cand.gid, now + _COOLDOWN_CHECK_FAILED_SECONDS, now)
                        return False
                if chosen is None:
                    self._set_cooldown(cand.gid, now + _COOLDOWN_CHECK_FAILED_SECONDS, now)
                    return False
                sk = str(chosen["strm_part_id"])
                sp_key = fold_name(normalize_posix_path(str(chosen.get("strm_path") or "")))
                if sk not in strm_sizes and (not sp_key or sp_key not in seen_strm_paths):
                    file_cld += csize
                if sp_key:
                    seen_strm_paths.add(sp_key)
                strm_sizes[sk] = csize
                primary = primary or chosen
                checked.append({**chosen, "local_part_id": lpid})
            assert primary is not None
            tot_loc += fp.local_size
            tot_cld += file_cld
            smaller = smaller or (file_cld < fp.local_size)
            d = asdict(fp)
            d.pop("strm_checks", None)
            specs.append({**d, **primary, "checked_strms": checked})

        h = plans[0]
        if smaller:
            sm = ReleaseSmallConfirmItem(
                group_id=cand.gid,
                unit_key=h.unit_key,
                title=h.title,
                year=h.year,
                media_type=h.media_type,
                poster=h.poster,
                server_id=h.server_id,
                server_name=h.server_name,
                local_size=tot_loc,
                cloud_size=tot_cld,
                checked_at=int(now),
                strm_sizes=strm_sizes,
                local_paths=[fp.local_mp_path for fp in plans],
                files=specs,
                extra_history_ids=cand.aux_hids,
                reason=f"网盘版本（{format_size(tot_cld)}）比本地文件（{format_size(tot_loc)}）小，确认后再释放",
                created_at=now,
            )
            self._store.update_release_state(
                lambda s: s["small_confirms"].__setitem__(cand.gid, sm.model_dump(mode="json"))
            )
            return False

        self._phase1_unlink(
            gid=cand.gid,
            title=h.title,
            year=h.year,
            mtype=h.media_type,
            poster=h.poster,
            srv_name=h.server_name,
            specs=specs,
            ep=ep,
            extra_history_ids=cand.aux_hids,
            torrent_hashes=[t.hash for t in cand.torrents],
        )
        return False

    def _exec_force_job(self, job_id: str) -> None:
        if (job := self._store.get_job(job_id)) is None:
            return
        self._store.remove_job(job_id)
        if not isinstance(raw := job.payload.get("force_item"), dict):
            return
        it = ReleaseSmallConfirmItem.model_validate(raw)
        if (ep := self._servers_provider()[1].get(it.server_name)) is None:
            return
        t_hashes = list(
            dict.fromkeys(
                dh for f in it.files if (dh := str(f.get("download_hash") or "").strip().lower())
            )
        )
        self._phase1_unlink(
            gid=it.group_id,
            title=it.title,
            year=it.year,
            mtype=it.media_type,
            poster=it.poster,
            srv_name=it.server_name,
            specs=it.files,
            ep=ep,
            extra_history_ids=it.extra_history_ids,
            torrent_hashes=t_hashes,
        )

    def _phase1_unlink(
        self,
        *,
        gid: str,
        title: str,
        year: Optional[int],
        mtype: Optional[MediaTypeKind],
        poster: Optional[str],
        srv_name: str,
        specs: list[dict[str, Any]],
        ep: PlexServerEndpoint,
        extra_history_ids: Sequence[int] = (),
        torrent_hashes: Sequence[str] = (),
    ) -> None:
        now, p2_id, freed = float(self._clock()), f"release_p2_{gid}", 0
        # 删前记录原文件 (local_dev, local_ino) 与 media_unlinked 标记，防 Phase 2 误删洗版新文件
        for s in specs:
            s["media_unlinked"] = False
            try:
                st = os.lstat(str(s["local_mp_path"]))
                if stat.S_ISREG(st.st_mode):
                    s["local_dev"] = int(st.st_dev)
                    s["local_ino"] = int(st.st_ino)
            except OSError:
                pass
        p2 = PendingJob(
            job_id=p2_id,
            kind="release_phase2",
            title=title,
            year=year,
            media_type=mtype,
            created_at=now,
            retry_after=now + 15.0,
            category="disk_offline",
            payload={
                "group_id": gid,
                "server_name": srv_name,
                "poster": poster,
                "files": specs,
                "extra_history_ids": list(dict.fromkeys(int(h) for h in extra_history_ids)),
                "torrent_hashes": list(dict.fromkeys(h.strip().lower() for h in torrent_hashes if h and h.strip())),
                "freed_media_bytes": 0,
            },
        )
        self._store.put_job(p2)
        for s in specs:
            lpath = str(s["local_mp_path"])
            try:
                st = os.lstat(lpath)
                if stat.S_ISREG(st.st_mode):
                    if s.get("local_dev") is None or s.get("local_ino") is None:
                        s["local_dev"] = int(st.st_dev)
                        s["local_ino"] = int(st.st_ino)
                    os.unlink(lpath)
                    s["media_unlinked"] = True
                    if st.st_nlink <= 1:
                        freed += st.st_size
            except FileNotFoundError:
                s["media_unlinked"] = True
            except OSError as exc:
                logger.warning(f"Cirvel 释放本地删除文件失败：{exc}")
        p2.payload["freed_media_bytes"] = freed
        self._store.put_job(p2)
        for sec_id, pdir in dict.fromkeys((str(s["section_id"]), str(s["local_plex_dir"])) for s in specs):
            try:
                self._plex_api.refresh_section_path(ep, sec_id, pdir)
            except PlexClientError:
                pass
        self._schedule_once(p2_id, lambda x=p2_id: self.process_phase2_job(x), f"释放本地收尾：{title}", 15.0)

    def process_phase2_job(self, job_id: str) -> bool:
        """第二阶段（含重启恢复）：互斥执行，仅按 inode 补删残留原文件，再确认 Plex 摘除与 STRM 活跃。"""
        with self._phase2_lock:
            if (job := self._store.get_job(job_id)) is None or job.kind != "release_phase2":
                return True
            p = job.payload
            specs = list(p.get("files") or ())
            srv_name = str(p.get("server_name") or "")
            now = float(self._clock())
            if (ep := self._servers_provider()[1].get(srv_name)) is None:
                self._store.put_job(
                    job.model_copy(
                        update={
                            "retry_after": now + 60.0,
                            "category": "disk_offline",
                            "last_reason": f"Plex「{srv_name}」暂不可用",
                        }
                    )
                )
                return False

            # 仅对 Phase 1 未删成且 (st_dev, st_ino) 一致的残留原文件补删；洗版新文件跳过 unlink 与目录清理
            retried_unlink = False
            replaced_paths: set[str] = set()
            for s in specs:
                lpath = str(s.get("local_mp_path") or "")
                if not lpath or not os.path.lexists(lpath):
                    continue
                try:
                    st = os.lstat(lpath)
                except FileNotFoundError:
                    continue
                except OSError as exc:
                    if s.get("media_unlinked"):
                        replaced_paths.add(lpath)
                        continue
                    self._store.put_job(
                        job.model_copy(
                            update={
                                "retry_after": now + 600.0,
                                "category": "disk_offline",
                                "last_reason": f"删除本地媒体文件失败：{exc}",
                            }
                        )
                    )
                    return False
                orig_dev = s.get("local_dev")
                orig_ino = s.get("local_ino")
                same_inode = (
                    orig_dev is not None
                    and orig_ino is not None
                    and st.st_dev == int(orig_dev)
                    and st.st_ino == int(orig_ino)
                )
                if s.get("media_unlinked") or not same_inode:
                    replaced_paths.add(lpath)
                    continue
                if stat.S_ISREG(st.st_mode):
                    try:
                        os.unlink(lpath)
                        s["media_unlinked"] = True
                        if st.st_nlink <= 1:
                            p["freed_media_bytes"] = int(p.get("freed_media_bytes") or 0) + st.st_size
                        retried_unlink = True
                    except FileNotFoundError:
                        s["media_unlinked"] = True
                    except OSError as exc:
                        self._store.put_job(
                            job.model_copy(
                                update={
                                    "retry_after": now + 600.0,
                                    "category": "disk_offline",
                                    "last_reason": f"删除本地媒体文件失败：{exc}",
                                }
                            )
                        )
                        return False
            if retried_unlink:
                for sec_id, pdir in dict.fromkeys((str(s["section_id"]), str(s["local_plex_dir"])) for s in specs):
                    try:
                        self._plex_api.refresh_section_path(ep, sec_id, pdir)
                    except PlexClientError:
                        pass
                # 补删后进入常规 15 秒等待摘除，不写入 last_reason，不打扰「等你决定」
                self._store.put_job(
                    job.model_copy(
                        update={
                            "payload": p,
                            "attempts": 0,
                            "retry_after": now + 15.0,
                            "last_reason": None,
                        }
                    )
                )
                self._schedule_once(job_id, lambda x=job_id: self.process_phase2_job(x), f"释放本地收尾：{job.title}", 15.0)
                return False

            for s in specs:
                try:
                    lmap = self._plex_api.fetch_items_by_keys(
                        ep,
                        str(s["section_id"]),
                        str(s["section_type"]),
                        [str(s["rating_key"])],
                    )
                    for cs in (s.get("checked_strms") or [s]):
                        smap = self._plex_api.fetch_items_by_keys(
                            ep,
                            str(cs["strm_section_id"]),
                            str(s["section_type"]),
                            [str(cs["strm_rating_key"])],
                        )
                        si = smap.get(str(cs["strm_rating_key"]))
                        strm_ok = bool(
                            si
                            and any(
                                pt.is_strm
                                and (pt.part_id == int(cs["strm_part_id"]) or pt.part_file == str(cs["strm_path"]))
                                for pt in si.parts
                            )
                        )
                        if not strm_ok:
                            self._store.put_job(
                                job.model_copy(
                                    update={
                                        "retry_after": now + 600.0,
                                        "category": "disk_offline",
                                        "last_reason": f"未在 Plex 看到「{s.get('title', job.title)}」的 STRM，保留源文件与种子",
                                    }
                                )
                            )
                            return False
                except PlexClientError as exc:
                    self._store.put_job(
                        job.model_copy(
                            update={
                                "retry_after": now + 30.0,
                                "category": "disk_offline",
                                "last_reason": f"查询 Plex 失败：{exc}",
                            }
                        )
                    )
                    return False
                lpath = str(s.get("local_mp_path") or "")
                if lpath in replaced_paths:
                    continue
                li = lmap.get(str(s["rating_key"]))
                if li and any(pt.part_file == str(s["local_plex_path"]) for pt in li.parts):
                    try:
                        self._plex_api.refresh_section_path(ep, str(s["section_id"]), str(s["local_plex_dir"]))
                    except PlexClientError:
                        pass
                    att = job.attempts + 1
                    if att > _PHASE2_NORMAL_DETACH_ATTEMPTS:
                        self._store.put_job(
                            job.model_copy(
                                update={
                                    "attempts": att,
                                    "retry_after": now + 600.0,
                                    "category": "disk_offline",
                                    "last_reason": "等待 Plex 摘除本地版本登记超时，稍后自动重试",
                                }
                            )
                        )
                    else:
                        self._store.put_job(
                            job.model_copy(
                                update={
                                    "attempts": att,
                                    "retry_after": now + 15.0,
                                    "last_reason": None,
                                }
                            )
                        )
                        self._schedule_once(
                            job_id,
                            lambda x=job_id: self.process_phase2_job(x),
                            f"释放本地收尾：{job.title}",
                            15.0,
                        )
                    return False

            media_freed = int(p.get("freed_media_bytes") or 0)
            for s in specs:
                lpath = str(s["local_mp_path"])
                if lpath in replaced_paths:
                    continue
                mk = "show" if s.get("section_type") == "show" else "movie"
                _, inc = cleanup_media_library_folder(
                    lpath,
                    media_kind=mk,  # type: ignore[arg-type]
                    roots=self._media_roots(),
                    delete_sync=self._delete_sync,
                )
                media_freed += inc

            all_hids = list(
                dict.fromkeys(
                    [
                        *(int(s["history_id"]) for s in specs),
                        *(int(h) for h in (p.get("extra_history_ids") or ())),
                    ]
                )
            )
            rem_t, rdirs, dhids, sdel = [], [], [], []
            notes = ["已释放本地版本保留 STRM"]

            if any(s.get("src_path") for s in specs):
                try:
                    sdel, rem_t, rdirs, dhids, extra_notes = self._cleanup.cleanup_release_sources(
                        job=job,
                        specs=specs,
                        histories_to_delete=all_hids,
                        roots=self._dl_roots(),
                    )
                    notes.extend(extra_notes)
                except Exception as exc:  # noqa: BLE001
                    cat = (
                        "downloader_offline"
                        if isinstance(exc, DownloaderQueryError)
                        else getattr(exc, "category", "disk_offline")
                    )
                    self._store.put_job(
                        job.model_copy(
                            update={
                                "retry_after": now + 600.0,
                                "last_reason": str(exc),
                                "category": cat,
                            }
                        )
                    )
                    return False
            else:
                dhids = [hid for hid in all_hids if self._delete_history(hid)]

            self._store.remove_job(job_id)
            src_freed = sum(f.freed_size for f in sdel)
            total_freed = media_freed + src_freed
            del_recs = [
                CleanupFileRecord(
                    name=PurePosixPath(str(s["local_mp_path"])).name,
                    path=str(s["local_mp_path"]),
                    storage="local",
                    size=int(s.get("local_size") or 0),
                    freed_size=media_freed if i == 0 else 0,
                )
                for i, s in enumerate(specs)
            ] + list(sdel)
            act = RecentCleanupActivity(
                activity_id=f"req:release:{p.get('group_id')}",
                kind="release_local",
                title=job.title,
                year=job.year,
                media_type=job.media_type,
                poster=p.get("poster"),
                item_count=len(specs),
                counted_item_keys=[f"rel:{p.get('group_id')}:{i}" for i in range(len(specs))],
                summary="",
                deleted_files=del_recs,
                removed_torrents=rem_t,
                kept_notes=notes,
                removed_dirs=rdirs,
                deleted_history_count=len(dhids),
                deleted_history_ids=dhids,
                freed_bytes=total_freed,
                completed_at=now,
            )
            self._store.add_recent(act.model_copy(update={"summary": activity_summary(act)}))
            self._notifier.send_release_summary(
                titles=[job.title],
                file_count=len(specs),
                freed_bytes=total_freed,
                server_name=srv_name,
                poster=p.get("poster"),
            )
            return True

    def process_due_jobs(self) -> None:
        now = float(self._clock())
        for j in self._store.list_jobs(kinds=frozenset({"release_phase2"})):
            if not j.manual_retry_only and j.retry_after <= now:
                self.process_phase2_job(j.job_id)
        for j in self._store.list_jobs(kinds=frozenset({"release_run"})):
            if not j.manual_retry_only and j.retry_after <= now:
                if j.payload.get("force_item"):
                    self._exec_force_job(j.job_id)
                else:
                    self.run_cycle(trigger="manual" if j.payload.get("trigger") == "manual" else "scheduled")
