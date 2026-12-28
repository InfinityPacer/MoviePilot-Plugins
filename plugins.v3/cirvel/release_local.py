"""
极简版「释放本地（只留 STRM）」。

- SQLAlchemy 窄列 (date, id) 复合游标按页落盘 + 独立 retry_units 与新扫双额度；
- 暂无 STRM（no_strm）不占 retry_units，收到 library.new 按作品编号查整理记录精准入队，另保留每日重扫兜底；
- 后台单实例异步只读预览（building / ready / 30s error 缓存），整组含保留项自动排除；
- 删前按需调用 POST /cirvel/api/v1/strm/check（必填 strm_part_id + local_part_id + trigger），
  仅在记录所属下载器离线或源文件命中离线下载器目录根（含从未记录目录根）时退避 600s，无关离线下载器不阻塞；
- 第二阶段（含重启恢复）加互斥锁，先重试未删成文件再确认 Plex 摘除与 STRM 活跃，不再重调核验接口。
"""

from __future__ import annotations

import hashlib
import os
import stat
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any, Literal, Optional

from app.sdk.logging import logger

from .cleanup import LocalCleanup, check_torrent_guard, is_non_main_feature
from .delete_sync import DeleteSync, cleanup_media_library_folder
from .history import (
    TransferRow,
    count_local_transfers,
    dedup_latest_by_dest,
    delete_local_transfer_record,
    fetch_local_transfer_page,
    fetch_transfer_by_id,
    fetch_transfers_by_guids,
    fetch_transfers_by_hash,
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
    MAX_RETRY_UNITS,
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
    parse_plex_guids,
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
_MOVE_MODES = frozenset({"move", "rclone_move"})
_MAX_RETRY_GROUPS_PER_CYCLE = 25
_MAX_CURSOR_GROUPS_PER_CYCLE = 50
_PREVIEW_ERROR_TTL_SECONDS = 30.0
_FULL_RESCAN_INTERVAL_SECONDS = 86400.0
_LIBRARY_NEW_ENQUEUE_LIMIT = 50


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _from_iso(raw: str) -> float:
    try:
        return datetime.fromisoformat(raw).timestamp()
    except ValueError:
        return 0.0


def make_unit_key(rec: TransferRow) -> str:
    if rec.media_source and rec.media_id:
        if record_media_type(rec.type) == "tv":
            return f"tv:{rec.media_source}:{rec.media_id}:{rec.seasons or ''}:{rec.episodes or ''}"
        return f"movie:{rec.media_source}:{rec.media_id}"
    return f"file:{normalize_posix_path(str(rec.dest or '')) or rec.id}"


def _retry_key_for(rec: TransferRow) -> str:
    """同下载哈希的整季包统一以 hash:<hash> 占位，避免单集被删后丢失其余集。"""
    is_move = str(rec.mode or "").strip().lower() in _MOVE_MODES
    dl_h = str(rec.download_hash or "").strip().lower()
    return f"hash:{dl_h}" if (dl_h and not is_move) else f"h:{rec.id}"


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
class _PreviewSnap:
    min_seeding_days: int = DEFAULT_RELEASE_MIN_DAYS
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
    """极简释放本地：增量游标、异步预览、单条核验、两阶段执行与汇总通知。"""

    def __init__(
        self, *, store: StateStore, plex_api: PlexApi, downloaders: DownloaderClient, cleanup: LocalCleanup,
        delete_sync: DeleteSync, notifier: Notifier,
        servers_provider: Callable[[], tuple[list[PlexServerStatus], dict[str, PlexServerEndpoint]]],
        media_roots_provider: Callable[[], tuple[str, ...]], download_roots_provider: Callable[[], tuple[str, ...]],
        exclude_words_provider: Callable[[], Sequence[str]],
        schedule_once: Callable[[str, Callable[[], Any], str, float], bool],
        clock: Callable[[], float] = time.time, delete_history_fn: Callable[..., bool] = delete_local_transfer_record,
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

    def _invalidate_preview(self) -> None:
        with self._lock:
            self._preview = _PreviewSnap(min_seeding_days=self.min_seeding_days)

    def configure(self, *, enabled: bool, min_seeding_days: int = DEFAULT_RELEASE_MIN_DAYS, release_flag: Optional[bool] = None) -> None:
        days = max(0, min(365, int(min_seeding_days)))
        flag = bool(enabled) if release_flag is None else bool(release_flag)
        with self._lock:
            days_changed = self._configured_once and days != self.min_seeding_days
            self._configured_once = True
            self.enabled = bool(enabled)
            self.min_seeding_days = days
            if days_changed:
                self._preview = _PreviewSnap(min_seeding_days=days)

        def _sync(rl: dict[str, Any]) -> None:
            cmd = rl.get("confirmed_min_days")
            keep_ok = flag and bool(rl.get("confirmed")) and isinstance(cmd, int) and days >= cmd
            rl["confirmed"] = keep_ok
            rl["confirmed_min_days"] = cmd if keep_ok else None
            if days_changed or not keep_ok:
                rl["scan_cursor"] = None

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
            out.append(AttentionItem(
                item_id="release_unconfirmed",
                title="待确认释放清单",
                category="release_unconfirmed",
                reason="释放本地已开启但尚未确认释放清单，请先预览并确认后再自动执行",
                retryable=False,
                created_at=float(self._clock()),
            ))
        for s in self._load_smalls(rl):
            out.append(AttentionItem(
                item_id=f"release_small:{s.group_id}",
                title=s.title,
                year=s.year,
                category="release_confirm",
                reason=s.reason,
                size=s.local_size,
                retryable=False,
                created_at=s.created_at,
            ))
        return out

    def get_preview(
        self, *, min_seeding_days: Optional[int] = None, cursor: Optional[str] = None, limit: int = 100,
    ) -> ReleasePreviewData:
        days = max(0, min(365, int(self.min_seeding_days if min_seeding_days is None else min_seeding_days)))
        lim = max(1, min(500, int(limit or 100)))
        now = float(self._clock())
        confirmed = bool(self._store.get_release_state().get("confirmed"))
        need_build = False
        with self._lock:
            s = self._preview
            if s.state == "error" and s.min_seeding_days == days and (now - s.error_at) < _PREVIEW_ERROR_TTL_SECONDS:
                raise ValueError(s.error_message or "生成释放本地预览失败，请稍后重试")
            if s.state == "ready" and s.min_seeding_days == days and (now - s.built_at) < 300.0:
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
            if s.state != "building" or s.min_seeding_days != days:
                self._preview = _PreviewSnap(min_seeding_days=days, state="building", total=count_local_transfers())
                need_build = True
            sc, tot = self._preview.scanned, self._preview.total
        if need_build:
            ok = self._schedule_once(
                JOB_ID_RELEASE_PREVIEW, lambda d=days: self.build_preview_snapshot(d), "构建释放本地预览", 0.0,
            )
            if not ok:
                threading.Thread(target=self.build_preview_snapshot, args=(days,), name="cirvel-preview", daemon=True).start()
        return ReleasePreviewData(
            state="building", scanned=sc, total=tot, enabled=self.enabled, confirmed=confirmed, min_seeding_days=days,
        )

    def build_preview_snapshot(self, min_seeding_days: int) -> None:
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
                notes.append(f"下载器（{'、'.join(sorted(inv.unavailable_downloaders))}）当前离线，涉及该目录的条目已暂缓")

            ready: list[ReleasePreviewGroup] = []
            seeding: list[ReleasePreviewGroup] = []
            seen_gids: set[str] = set()
            seen_rec_ids: set[int] = set()
            db_cur: Optional[tuple[str, int]] = None
            scanned = 0
            min_secs = float(min_seeding_days) * 86400.0
            prot = self._cleanup.protected_tags_folded

            while rows := fetch_local_transfer_page(cursor=db_cur, cutoff_date=None, limit=200):
                for rec in rows:
                    scanned += 1
                    db_cur = (str(rec.date or ""), rec.id)
                    if rec.id in seen_rec_ids or make_unit_key(rec) in kept:
                        continue
                    gid, plans, ts, status, grecs, _aux = self._eval_group(
                        rec, servers=servers, endpoints=endpoints, inventory=inv, min_secs=min_secs,
                        now=now, protected=prot, p_keys=frozenset(), p_files=frozenset(), allow_unmatured=True,
                    )
                    seen_rec_ids.update(r.id for r in grecs)
                    if not plans or gid in seen_gids or status not in {"ready", "seeding"}:
                        continue
                    # 整组内任一单元已标保留本地，整组不出现在预览中也不计入可释放空间
                    if any(p.unit_key in kept for p in plans):
                        continue
                    seen_gids.add(gid)
                    h = plans[0]
                    if ts:
                        els = [e for t in ts if (e := torrent_elapsed_seconds(t, now=now, fallback_transfer_ts=h.transfer_ts)) is not None]
                    else:
                        els = [now - h.transfer_ts] if h.transfer_ts else [0.0]
                    grp = ReleasePreviewGroup(
                        group_id=gid,
                        unit_key=h.unit_key,
                        title=h.title,
                        year=h.year,
                        media_type=h.media_type,
                        poster=h.poster,
                        item_count=len(plans),
                        estimated_freed_bytes=sum(p.local_size for p in plans),
                        seeding_days=round(min(els) / 86400.0, 2) if els else None,
                        torrent_names=[t.name or t.hash for t in ts],
                        files=[p.local_mp_path for p in plans],
                    )
                    (ready if status == "ready" else seeding).append(grp)
                with self._lock:
                    if self._preview.min_seeding_days == min_seeding_days:
                        self._preview.scanned = scanned
            with self._lock:
                if self._preview.min_seeding_days == min_seeding_days:
                    self._preview = _PreviewSnap(
                        min_seeding_days=min_seeding_days,
                        state="ready",
                        scanned=scanned,
                        total=max(scanned, self._preview.total),
                        built_at=float(self._clock()),
                        groups=ready,
                        seeding_groups=seeding,
                        skipped_notes=list(dict.fromkeys(notes)),
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 构建释放本地预览失败：{exc}")
            with self._lock:
                if self._preview.min_seeding_days == min_seeding_days and self._preview.state == "building":
                    self._preview = _PreviewSnap(
                        min_seeding_days=min_seeding_days,
                        state="error",
                        error_at=float(self._clock()),
                        error_message=f"生成释放本地预览失败：{exc}",
                    )

    def confirm_release(self, *, min_seeding_days: int, keep_local_unit_keys: Sequence[str] = ()) -> ReleaseLocalStatus:
        if int(min_seeding_days) != self.min_seeding_days:
            raise ValueError(f"确认天数（{min_seeding_days}）与已保存天数（{self.min_seeding_days}）不一致，请先保存设置")
        keys = [k.strip() for k in keep_local_unit_keys if isinstance(k, str) and k.strip()]

        def _confirm(rl: dict[str, Any]) -> None:
            rl["confirmed"] = True
            rl["confirmed_min_days"] = int(min_seeding_days)
            rl["kept_unit_keys"] = list(dict.fromkeys([*(rl.get("kept_unit_keys") or ()), *keys]))
            rl["scan_cursor"] = None

        self._store.update_release_state(_confirm)
        self._invalidate_preview()
        self._store.put_job(PendingJob(
            job_id=JOB_ID_RELEASE_MANUAL,
            kind="release_run",
            title="执行已确认释放清单",
            created_at=float(self._clock()),
            payload={"trigger": "manual"},
        ))
        self._schedule_once(JOB_ID_RELEASE_MANUAL, lambda: self.run_cycle(trigger="manual"), "释放本地执行", 0.0)
        return self.get_status()

    def decide_small_group(
        self, group_id: str, action: Literal["force_release", "keep_local"],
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
                    self._store.clear_attention("release_admin_required", "release_unsupported_server")
                if res.status != "usable":
                    return False, res.message or f"网盘 STRM 不可用（{res.reason or res.status}），未释放", self.get_status()
        self._store.update_release_state(lambda s: s["small_confirms"].pop(gid, None))
        self._invalidate_preview()
        jid = f"release_force_{gid}"
        self._store.put_job(PendingJob(
            job_id=jid,
            kind="release_run",
            title=item.title,
            year=item.year,
            media_type=item.media_type,
            created_at=float(self._clock()),
            payload={"trigger": "manual", "force_item": item.model_dump(mode="json")},
        ))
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
            if cnt[0]:
                rl["scan_cursor"] = None

        self._store.update_release_state(_mut)
        if cnt[0]:
            self._invalidate_preview()
        return cnt[0], self.get_status()

    def notify_library_new(self, payload: dict[str, Any]) -> None:
        """收到 library.new 时按作品外部编号/片名查本地整理记录，将匹配组入队复查。"""
        if not self.enabled or not isinstance(payload, Mapping):
            return
        extra = payload.get("Extra") if isinstance(payload.get("Extra"), Mapping) else {}
        meta = payload.get("Metadata") if isinstance(payload.get("Metadata"), Mapping) else {}
        guids = extra.get("guids") or meta.get("Guid")
        raw_title = str(meta.get("grandparentTitle") or meta.get("title") or "").strip()
        title, year = split_title_year(raw_title, parse_optional_int(meta.get("year")))
        if not guids and not title:
            return
        vexts = host_video_extensions() - {".strm"}
        rows = fetch_transfers_by_guids(
            guids, title=title or None, year=str(year) if year else None, dest_local_only=True,
        )
        video_rows = [r for r in rows if is_video_path(str(r.dest or ""), vexts)]
        if not video_rows:
            return
        now_iso = _iso(float(self._clock()))
        to_add: dict[str, dict[str, str]] = {}
        for rec in video_rows:
            rkey = _retry_key_for(rec)
            if rkey in to_add:
                continue
            entry = {"retry_at": now_iso, "reason": "library_new"}
            if rec.media_id:
                entry["media_id"] = str(rec.media_id)
            if ct := split_title_year(str(rec.title or "").strip())[0]:
                entry["title"] = fold_name(ct)
            to_add[rkey] = entry
            if len(to_add) >= _LIBRARY_NEW_ENQUEUE_LIMIT:
                break

        def _enqueue(rl: dict[str, Any]) -> None:
            ru: dict[str, dict[str, str]] = rl.setdefault("retry_units", {})
            for rkey, entry in to_add.items():
                if rkey not in ru and len(ru) >= MAX_RETRY_UNITS:
                    ru.pop(min(ru, key=lambda k: ru[k].get("retry_at", "")), None)
                ru[rkey] = entry

        self._store.update_release_state(_enqueue)

    def _match_plex(
        self, rec: TransferRow, dest: str, local_sz: int,
        servers: Sequence[PlexServerStatus], endpoints: dict[str, PlexServerEndpoint],
    ) -> Optional[tuple[PlexServerStatus, PlexMediaItemInfo, PlexPartInfo, list[tuple[int, list[dict[str, Any]]]]]]:
        sec_t: Literal["movie", "show"] = "show" if record_media_type(rec.type) == "tv" else "movie"
        title, year = split_title_year(str(rec.title or "").strip(), parse_optional_int(rec.year))
        season = parse_optional_int(str(rec.seasons or "").strip().lstrip("Ss")) if rec.seasons else None
        segs = path_parts(dest)
        if len(segs) < 2:
            return None
        t2 = fold_parts(segs[-2:])
        t3 = fold_parts(segs[-3:]) if len(segs) >= 3 else ()

        for srv in servers:
            if not srv.server_id or (ep := endpoints.get(srv.name)) is None:
                continue
            try:
                items = self._plex_api.find_work_items(
                    ep, srv, media_type=sec_t, title=title or None, year=year,
                    media_source=rec.media_source, media_id=rec.media_id,
                    season=season, filename_stem=PurePosixPath(dest).stem,
                )
            except PlexClientError:
                continue
            lhits: list[tuple[PlexMediaItemInfo, PlexPartInfo]] = []
            for it in items:
                for p in it.parts:
                    if p.is_strm or p.part_id is None or not sizes_match(p.size, local_sz):
                        continue
                    ps = path_parts(p.part_file)
                    if len(ps) < 2:
                        continue
                    tail_ok = (sec_t == "show" and t3 and len(ps) >= 3 and fold_parts(ps[-3:]) == t3) or (fold_parts(ps[-2:]) == t2)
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

    def _eval_group(
        self, rec: TransferRow, *, servers: Sequence[PlexServerStatus], endpoints: dict[str, PlexServerEndpoint],
        inventory: Optional[TorrentIndex], min_secs: float, now: float, protected: frozenset[str],
        p_keys: frozenset[str], p_files: frozenset[str], allow_unmatured: bool = False,
    ) -> tuple[str, list[_FilePlan], list[TorrentSnapshot], str, list[TransferRow], list[int]]:
        vexts = host_video_extensions() - {".strm"}
        dest = normalize_posix_path(str(rec.dest or ""))
        if not dest or not is_local_storage(rec.dest_storage) or not is_video_path(dest, vexts):
            return "", [], [], "skip_permanent", [rec], []
        try:
            st = os.lstat(dest)
            if not stat.S_ISREG(st.st_mode):
                return "", [], [], "skip_permanent", [rec], []
        except OSError:
            return "", [], [], "skip_permanent", [rec], []

        if not is_latest_local_for_dest(rec):
            return "", [], [], "skip_permanent", [rec], []

        is_move = str(rec.mode or "").strip().lower() in _MOVE_MODES
        dl_h = str(rec.download_hash or "").strip().lower() or None
        raw_grecs = [r for r in fetch_transfers_by_hash(dl_h) if is_local_storage(r.dest_storage)] if (dl_h and not is_move) else [rec]
        if not any(r.id == rec.id for r in raw_grecs):
            raw_grecs.append(rec)

        video_grecs = dedup_latest_by_dest([r for r in raw_grecs if is_video_path(str(r.dest or ""), vexts)])
        aux_hids = [r.id for r in raw_grecs if not is_video_path(str(r.dest or ""), vexts) and is_local_storage(r.dest_storage)]
        if not video_grecs or not all(is_latest_local_for_dest(gr) for gr in video_grecs):
            return "", [], [], "skip_permanent", raw_grecs, []

        # 记录所属下载器离线，或源文件落在离线下载器目录根内（含从未记录目录根）时退避；无关离线下载器不阻塞
        torrents: dict[tuple[str, str], TorrentSnapshot] = {}
        cov_fids: dict[tuple[str, str], set[int]] = {}
        dl_roots = self._dl_roots()
        for gr in video_grecs:
            gsrc = normalize_posix_path(str(gr.src or ""))
            if not is_move and gsrc and is_local_storage(gr.src_storage):
                if inventory is None:
                    return "", [], [], "blocked_retry", raw_grecs, []
                blk, off_dls = inventory.check_record_downloader(str(gr.downloader or "").strip() or None, block_disabled=True)
                if blk:
                    return "", [], [], "blocked_retry", raw_grecs, []
                ov_pre, nv_pre = self._cleanup.offline_root_conflicts([gsrc], off_dls)
                if ov_pre or nv_pre:
                    return "", [], [], "blocked_retry", raw_grecs, []
                ssz, sdev, sino = extract_fileitem_meta(gr.src_fileitem)
                try:
                    mt, fids, _, vfiles, _, _, _ = self._cleanup.resolve_source_and_torrents(
                        inventory,
                        src_path=gsrc,
                        rec_dl=str(gr.downloader or "").strip() or None,
                        rec_hash=str(gr.download_hash or "").strip().lower() or None,
                        src_exp_sz=ssz or st.st_size,
                        src_dev=sdev,
                        src_ino=sino,
                        roots=dl_roots,
                    )
                except Exception:  # noqa: BLE001
                    return "", [], [], "blocked_retry", raw_grecs, []
                ov_post, nv_post = self._cleanup.offline_root_conflicts(list(vfiles), off_dls)
                if ov_post or nv_post:
                    return "", [], [], "blocked_retry", raw_grecs, []
                for k, t in mt.items():
                    torrents[k] = t
                    cov_fids.setdefault(k, set()).update(fids.get(k, ()))

        tlist = [torrents[k] for k in sorted(torrents)]
        seeding_wait = False
        if tlist:
            all_vexts = host_video_extensions()
            exw = tuple(self._ex_words())
            for t in tlist:
                try:
                    check_torrent_guard(t, protected_tags_folded=protected)
                    tfs = inventory.get_files(t) if inventory is not None else []
                except Exception:  # noqa: BLE001
                    return "", [], [], "blocked_retry", raw_grecs, []
                if t.is_downloading:
                    return "", [], [], "blocked_retry", raw_grecs, []
                if min_secs > 0:
                    el = torrent_elapsed_seconds(t, now=now, fallback_transfer_ts=parse_transfer_date(rec.date))
                    if el is None or el < min_secs:
                        seeding_wait = True
                if inventory is not None:
                    rsz = max((f.size for f in tfs if f.wanted and is_video_path(f.raw_name, all_vexts)), default=0)
                    mv = [
                        f for f in tfs
                        if f.wanted
                        and is_video_path(f.raw_name, all_vexts)
                        and not is_non_main_feature(f, torrent_name=t.name, ref_size=rsz, exclude_words=exw)
                    ]
                    cids = cov_fids.get((t.downloader, t.hash), set())
                    cpaths = {normalize_posix_path(str(g.src or "")) for g in video_grecs if g.src}
                    if not mv or not all((f.file_id in cids if f.file_id is not None else f.mapped_path in cpaths) for f in mv):
                        return "", [], [], "no_strm", raw_grecs, []
        elif min_secs > 0:
            rts = parse_transfer_date(rec.date)
            if rts is None or (now - rts) < min_secs:
                seeding_wait = True
        if seeding_wait and not allow_unmatured:
            return "", [], [], "seeding", raw_grecs, []

        plans: list[_FilePlan] = []
        for gr in video_grecs:
            gd = normalize_posix_path(str(gr.dest or ""))
            if not gd:
                return "", [], [], "skip_permanent", raw_grecs, []
            try:
                gst = os.lstat(gd)
                if not stat.S_ISREG(gst.st_mode):
                    return "", [], [], "skip_permanent", raw_grecs, []
            except OSError:
                return "", [], [], "no_strm", raw_grecs, []
            hit = self._match_plex(gr, gd, gst.st_size, servers, endpoints)
            if hit is None:
                return "", [], [], "no_strm", raw_grecs, []
            srv, item, lpart, schecks = hit
            assert lpart.part_id is not None
            if item.rating_key in p_keys or lpart.part_file in p_files:
                return "", [], [], "playing", raw_grecs, []
            ct, yr = split_title_year(str(gr.title or "").strip() or PurePosixPath(gd).stem, parse_optional_int(gr.year))
            ssz, sdev, sino = extract_fileitem_meta(gr.src_fileitem)
            plans.append(_FilePlan(
                history_id=gr.id,
                unit_key=make_unit_key(gr),
                title=ct,
                local_mp_path=gd,
                local_size=gst.st_size,
                src_path=None if is_move else (normalize_posix_path(str(gr.src or "")) or None),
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
            ))
        if len({p.server_id for p in plans}) != 1:
            return "", [], [], "blocked_retry", raw_grecs, []
        if tlist:
            gid = f"torrent:{hashlib.sha1('|'.join(f'{t.downloader}:{t.hash}' for t in tlist).encode()).hexdigest()[:12]}"
        else:
            gid = f"single:{rec.id}"
        return gid, plans, tlist, ("seeding" if seeding_wait else "ready"), raw_grecs, aux_hids

    def _reg_retry(self, key: str, *, retry_at: float, reason: str, rec: TransferRow, allow_evict: bool = True) -> bool:
        ok = [False]
        meta = {"retry_at": _iso(retry_at), "reason": reason}
        if rec.media_id:
            meta["media_id"] = str(rec.media_id)
        if clean_t := split_title_year(str(rec.title or "").strip())[0]:
            meta["title"] = fold_name(clean_t)

        def _mut(rl: dict[str, Any]) -> None:
            ru: dict[str, dict[str, str]] = rl.setdefault("retry_units", {})
            if key not in ru and len(ru) >= MAX_RETRY_UNITS:
                if not allow_evict:
                    return
                ru.pop(min(ru, key=lambda k: ru[k].get("retry_at", "")), None)
            ru[key] = meta
            ok[0] = True

        self._store.update_release_state(_mut)
        return ok[0]

    def _resolve_retry_row(self, rkey: str, *, kept: set[str], vexts: frozenset[str]) -> Optional[TransferRow]:
        if rkey.startswith("hash:"):
            rows = [
                r for r in fetch_transfers_by_hash(rkey[5:])
                if is_local_storage(r.dest_storage) and is_video_path(str(r.dest or ""), vexts)
            ]
            rows = dedup_latest_by_dest(rows)
            return next((r for r in rows if make_unit_key(r) not in kept), None)
        if rkey.startswith("h:") and (hid := parse_optional_int(rkey[2:])) is not None:
            rec = fetch_transfer_by_id(hid)
            if rec is not None and make_unit_key(rec) not in kept:
                return rec
        return None

    def _flush_cursor(self, cursor_val: Optional[dict[str, Any]]) -> None:
        if cursor_val is not None:
            self._store.update_release_state(lambda s: s.__setitem__("scan_cursor", cursor_val))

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
            vexts = host_video_extensions() - {".strm"}
            seen_rec_ids: set[int] = set()

            # 1. 重试队列拥有独立单轮额度，达上限后 break 继续执行新游标扫描，互不饿死
            retry_checked = [0]
            for rkey, info in sorted((rl.get("retry_units") or {}).items(), key=lambda kv: kv[1].get("retry_at", "")):
                if _from_iso(str(info.get("retry_at") or "")) > now:
                    continue
                rec = self._resolve_retry_row(rkey, kept=kept, vexts=vexts)
                if rec is None or rec.id in seen_rec_ids:
                    self._store.pop_release_retry_unit(rkey)
                    continue
                stop_all = self._handle_record(
                    rec, rkey=rkey, trigger=trigger, servers=servers, endpoints=endpoints,
                    inv=inv, min_secs=min_secs, now=now, prot=prot, p_keys=fpk, p_files=fpf,
                    kept=kept, smalls=smalls, seen_rec_ids=seen_rec_ids, checked_groups=retry_checked,
                )
                if stop_all:
                    return
                if retry_checked[0] >= _MAX_RETRY_GROUPS_PER_CYCLE:
                    break

            # 2. 新游标扫描拥有独立单轮额度，并按页批量落盘 scan_cursor 避免逐行写放大
            cur = self._store.get_release_state().get("scan_cursor")
            db_cur: Optional[tuple[str, int]] = (
                (str(cur["date"]), int(cur["id"]))
                if isinstance(cur, dict) and cur.get("date") and cur.get("id") is not None
                else None
            )
            cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - min_secs)) if self.min_seeding_days > 0 else None
            cursor_checked = [0]
            reached_eof = False

            while True:
                rows = fetch_local_transfer_page(cursor=db_cur, cutoff_date=cutoff, limit=200)
                if not rows:
                    reached_eof = True
                    break
                page_cursor: Optional[dict[str, Any]] = None
                for rec in rows:
                    db_cur = (str(rec.date or ""), rec.id)
                    if rec.id in seen_rec_ids or make_unit_key(rec) in kept:
                        if rec.date is not None:
                            page_cursor = {"date": str(rec.date), "id": int(rec.id)}
                        continue
                    rkey = _retry_key_for(rec)
                    stop_all = self._handle_record(
                        rec, rkey=rkey, trigger=trigger, servers=servers, endpoints=endpoints,
                        inv=inv, min_secs=min_secs, now=now, prot=prot, p_keys=fpk, p_files=fpf,
                        kept=kept, smalls=smalls, seen_rec_ids=seen_rec_ids, checked_groups=cursor_checked,
                    )
                    if stop_all:
                        self._flush_cursor(page_cursor)
                        return
                    if rec.date is not None:
                        page_cursor = {"date": str(rec.date), "id": int(rec.id)}
                    if cursor_checked[0] >= _MAX_CURSOR_GROUPS_PER_CYCLE:
                        self._flush_cursor(page_cursor)
                        return
                self._flush_cursor(page_cursor)
                if len(rows) < 200:
                    reached_eof = True
                    break

            # 到达表尾后按 24h 周期兜底重置一次 scan_cursor，避免遗漏未收到 library.new 的作品
            if reached_eof:
                last_reset = float(self._store.get_release_state().get("last_full_reset_at") or 0.0)
                if (now - last_reset) >= _FULL_RESCAN_INTERVAL_SECONDS:
                    self._store.update_release_state(
                        lambda s: (s.__setitem__("scan_cursor", None), s.__setitem__("last_full_reset_at", now)),
                    )

    def _handle_record(
        self, rec: TransferRow, *, rkey: str, trigger: Literal["scheduled", "manual"],
        servers: Sequence[PlexServerStatus], endpoints: dict[str, PlexServerEndpoint],
        inv: TorrentIndex, min_secs: float, now: float, prot: frozenset[str],
        p_keys: frozenset[str], p_files: frozenset[str], kept: set[str], smalls: set[str],
        seen_rec_ids: set[int], checked_groups: list[int],
    ) -> bool:
        def _finish_skip() -> bool:
            self._store.pop_release_retry_unit(rkey)
            return False

        def _defer(delay: float, reason: str) -> bool:
            # 退避表满时按最老条目淘汰，不阻塞游标继续向前推进
            self._reg_retry(rkey, retry_at=now + delay, reason=reason, rec=rec, allow_evict=True)
            return False

        gid, plans, _, status, grecs, aux_hids = self._eval_group(
            rec, servers=servers, endpoints=endpoints, inventory=inv, min_secs=min_secs,
            now=now, protected=prot, p_keys=p_keys, p_files=p_files,
        )
        seen_rec_ids.update(r.id for r in grecs)
        if status == "skip_permanent" or (status == "ready" and (gid in smalls or any(p.unit_key in kept for p in plans))):
            return _finish_skip()
        # 暂无 STRM 不占 retry_units，游标直接越过；待 library.new 或每日重扫再复查
        if status == "no_strm":
            checked_groups[0] += 1
            return _finish_skip()
        checked_groups[0] += 1
        if status != "ready":
            return _defer(3600.0 if status == "seeding" else 600.0, status)
        if (ep := endpoints.get(plans[0].server_name)) is None:
            return _defer(600.0, "plex_offline")

        specs: list[dict[str, Any]] = []
        tot_loc, tot_cld, smaller = 0, 0, False
        strm_sizes: dict[str, int] = {}
        for fp in plans:
            file_cld, primary, checked, seen_strm_paths = 0, None, [], set()
            for lpid, cands in fp.strm_checks:
                chosen, csize, last_res = None, 0, None
                for cand in cands:
                    res = self._plex_api.check_strm(
                        ep, strm_part_id=int(cand["strm_part_id"]), local_part_id=lpid, trigger=trigger,
                    )
                    last_res = res
                    if res.http_status == 200:
                        self._store.clear_attention("release_admin_required", "release_unsupported_server")
                    if res.status == "usable" and res.size is not None:
                        chosen, csize = cand, res.size
                        break
                    if res.status in {"rate_limited", "host_paused", "queue_busy", "quiet_hours"}:
                        ra = max(1, int(res.retry_after or (15 if res.status == "queue_busy" else 600)))
                        _defer(float(ra), res.status)
                        self._store.put_job(PendingJob(
                            job_id=JOB_ID_RELEASE_429,
                            kind="release_run",
                            title="释放本地限流续跑",
                            created_at=now,
                            retry_after=now + ra,
                            payload={"trigger": trigger},
                        ))
                        self._schedule_once(JOB_ID_RELEASE_429, lambda t=trigger: self.run_cycle(trigger=t), "释放本地续跑", float(ra))
                        return True
                    if res.status in {"admin_required", "unsupported_server"}:
                        cat = "admin_required" if res.status == "admin_required" else "manual_check"
                        self._store.add_attention(AttentionItem(
                            item_id=f"release_{res.status}",
                            title="释放本地需要检查 Plex 配置",
                            category=cat,
                            reason=res.message,
                            retryable=True,
                            created_at=now,
                        ))
                        return True
                    if res.status == "unsafe":
                        self._store.add_attention(AttentionItem(
                            item_id=f"release_unsafe:{gid}",
                            title=fp.title,
                            year=fp.year,
                            category="unsafe",
                            reason=res.message or f"安全核验未通过（{res.reason}），已跳过释放",
                            location=fp.local_mp_path,
                            retryable=False,
                            created_at=now,
                        ))
                        return _finish_skip()
                if chosen is None:
                    return _defer(3600.0, last_res.reason if last_res else "check_failed")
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

        _finish_skip()
        h = plans[0]
        if smaller:
            sm = ReleaseSmallConfirmItem(
                group_id=gid,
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
                reason=f"网盘版本（{format_size(tot_cld)}）比本地文件（{format_size(tot_loc)}）小，确认后再释放",
                created_at=now,
            )
            self._store.update_release_state(lambda s: s["small_confirms"].__setitem__(gid, sm.model_dump(mode="json")))
            return False
        self._phase1_unlink(
            gid=gid, title=h.title, year=h.year, mtype=h.media_type,
            poster=h.poster, srv_name=h.server_name, specs=specs, ep=ep, extra_history_ids=aux_hids,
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
        self._phase1_unlink(
            gid=it.group_id, title=it.title, year=it.year, mtype=it.media_type,
            poster=it.poster, srv_name=it.server_name, specs=it.files, ep=ep,
        )

    def _phase1_unlink(
        self, *, gid: str, title: str, year: Optional[int], mtype: Optional[MediaTypeKind],
        poster: Optional[str], srv_name: str, specs: list[dict[str, Any]], ep: PlexServerEndpoint,
        extra_history_ids: Sequence[int] = (),
    ) -> None:
        now, p2_id, freed = float(self._clock()), f"release_p2_{gid}", 0
        p2 = PendingJob(
            job_id=p2_id,
            kind="release_phase2",
            title=title,
            year=year,
            media_type=mtype,
            created_at=now,
            retry_after=now + 15.0,
            payload={
                "group_id": gid,
                "server_name": srv_name,
                "poster": poster,
                "files": specs,
                "extra_history_ids": list(dict.fromkeys(int(h) for h in extra_history_ids)),
                "freed_media_bytes": 0,
            },
        )
        self._store.put_job(p2)
        for s in specs:
            try:
                st = os.lstat(str(s["local_mp_path"]))
                if stat.S_ISREG(st.st_mode):
                    os.unlink(str(s["local_mp_path"]))
                    if st.st_nlink <= 1:
                        freed += st.st_size
            except OSError as exc:
                if not isinstance(exc, FileNotFoundError):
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
        """第二阶段（含重启恢复）：互斥执行，先补删未删成文件，再确认 Plex 本地已摘除且 STRM 仍活跃。"""
        with self._phase2_lock:
            if (job := self._store.get_job(job_id)) is None or job.kind != "release_phase2":
                return True
            p = job.payload
            specs = list(p.get("files") or ())
            srv_name = str(p.get("server_name") or "")
            now = float(self._clock())
            if (ep := self._servers_provider()[1].get(srv_name)) is None:
                self._store.put_job(job.model_copy(update={"retry_after": now + 60.0, "last_reason": f"Plex「{srv_name}」暂不可用"}))
                return False

            # 若 Phase 1 本地媒体文件仍留在磁盘，先重试 unlink；失败退避 600s，不再每 15s 刷 Plex
            retried_unlink = False
            for s in specs:
                lpath = str(s.get("local_mp_path") or "")
                if not lpath or not os.path.lexists(lpath):
                    continue
                try:
                    st = os.lstat(lpath)
                    if stat.S_ISREG(st.st_mode):
                        os.unlink(lpath)
                        if st.st_nlink <= 1:
                            p["freed_media_bytes"] = int(p.get("freed_media_bytes") or 0) + st.st_size
                        retried_unlink = True
                except FileNotFoundError:
                    continue
                except OSError as exc:
                    self._store.put_job(job.model_copy(update={
                        "retry_after": now + 600.0,
                        "category": "disk_offline",
                        "last_reason": f"删除本地媒体文件失败：{exc}",
                    }))
                    return False
            if retried_unlink:
                for sec_id, pdir in dict.fromkeys((str(s["section_id"]), str(s["local_plex_dir"])) for s in specs):
                    try:
                        self._plex_api.refresh_section_path(ep, sec_id, pdir)
                    except PlexClientError:
                        pass
                self._store.put_job(job.model_copy(update={
                    "payload": p,
                    "retry_after": now + 15.0,
                    "last_reason": "已补删本地文件，等待 Plex 摘除本地版本登记",
                }))
                self._schedule_once(job_id, lambda x=job_id: self.process_phase2_job(x), f"释放本地收尾：{job.title}", 15.0)
                return False

            for s in specs:
                try:
                    lmap = self._plex_api.fetch_items_by_keys(ep, str(s["section_id"]), str(s["section_type"]), [str(s["rating_key"])])
                    for cs in (s.get("checked_strms") or [s]):
                        smap = self._plex_api.fetch_items_by_keys(ep, str(cs["strm_section_id"]), str(s["section_type"]), [str(cs["strm_rating_key"])])
                        si = smap.get(str(cs["strm_rating_key"]))
                        strm_ok = bool(
                            si and any(
                                pt.is_strm and (pt.part_id == int(cs["strm_part_id"]) or pt.part_file == str(cs["strm_path"]))
                                for pt in si.parts
                            )
                        )
                        if not strm_ok:
                            self._store.put_job(job.model_copy(update={
                                "retry_after": now + 600.0,
                                "last_reason": f"未在 Plex 看到「{s.get('title', job.title)}」的 STRM，保留源文件与种子",
                            }))
                            return False
                except PlexClientError as exc:
                    self._store.put_job(job.model_copy(update={"retry_after": now + 30.0, "last_reason": f"查询 Plex 失败：{exc}"}))
                    return False
                li = lmap.get(str(s["rating_key"]))
                if li and any(pt.part_file == str(s["local_plex_path"]) for pt in li.parts):
                    try:
                        self._plex_api.refresh_section_path(ep, str(s["section_id"]), str(s["local_plex_dir"]))
                    except PlexClientError:
                        pass
                    self._store.put_job(job.model_copy(update={"retry_after": now + 15.0, "last_reason": "等待 Plex 摘除本地版本登记"}))
                    self._schedule_once(job_id, lambda x=job_id: self.process_phase2_job(x), f"释放本地收尾：{job.title}", 15.0)
                    return False

            media_freed = int(p.get("freed_media_bytes") or 0)
            for s in specs:
                mk = "show" if s.get("section_type") == "show" else "movie"
                _, inc = cleanup_media_library_folder(
                    str(s["local_mp_path"]), media_kind=mk, roots=self._media_roots(), delete_sync=self._delete_sync,  # type: ignore[arg-type]
                )
                media_freed += inc

            all_hids = list(dict.fromkeys([
                *(int(s["history_id"]) for s in specs),
                *(int(h) for h in (p.get("extra_history_ids") or ())),
            ]))
            rem_t, rdirs, dhids, sdel = [], [], [], []
            notes = ["已释放本地版本保留 STRM"]

            if any(s.get("src_path") for s in specs):
                try:
                    inv = self._downloaders.inspect_all()
                    off_dls: set[str] = set()
                    for s in specs:
                        if s.get("src_path"):
                            blk, offs = inv.check_record_downloader(str(s.get("downloader") or "").strip() or None, block_disabled=True)
                            if blk:
                                raise DownloaderQueryError(blk)
                            off_dls.update(offs)
                    sorted_off = sorted(off_dls)
                    mt_all, fids_all, dsz_all, vf_all = {}, {}, {}, {}
                    deferred_meta: list[tuple[str, Optional[tuple[int, int, int]], Optional[tuple[str, int, str]], Optional[str]]] = []
                    for s in specs:
                        if not s.get("src_path"):
                            continue
                        sp = str(s["src_path"])
                        ov, nv = self._cleanup.offline_root_conflicts([sp], sorted_off)
                        if ov or nv:
                            msg = (
                                f"下载器（{'、'.join(nv)}）从未连接成功，无法确认目录归属，请检查配置后再清理"
                                if nv
                                else f"源文件位于离线下载器（{'、'.join(ov)}）目录内，恢复上线后再清理"
                            )
                            raise DownloaderQueryError(msg)
                        mt, fi, ds, vf, st_info, anc, _ = self._cleanup.resolve_source_and_torrents(
                            inv,
                            src_path=sp,
                            rec_dl=s.get("downloader"),
                            rec_hash=s.get("download_hash"),
                            src_exp_sz=s.get("src_size") or int(s.get("local_size") or 0),
                            src_dev=s.get("src_dev"),
                            src_ino=s.get("src_ino"),
                            roots=self._dl_roots(),
                        )
                        mt_all.update(mt)
                        vf_all.update(vf)
                        for k, v in fi.items():
                            fids_all.setdefault(k, set()).update(v)
                        for k, v in ds.items():
                            dsz_all[k] = max(dsz_all.get(k, 0), v)
                        deferred_meta.append((sp, st_info, anc, s.get("download_hash")))
                    ov2, nv2 = self._cleanup.offline_root_conflicts(list(vf_all), sorted_off)
                    if ov2 or nv2:
                        msg = (
                            f"下载器（{'、'.join(nv2)}）从未连接成功，无法确认目录归属，请检查配置后再清理"
                            if nv2
                            else f"源文件位于离线下载器（{'、'.join(ov2)}）目录内，恢复上线后再清理"
                        )
                        raise DownloaderQueryError(msg)
                    for k in sorted(mt_all):
                        check_torrent_guard(mt_all[k], protected_tags_folded=self._cleanup.protected_tags_folded)
                    sdel, rem_t, _, rdirs, dhids = self._cleanup.execute_local_cleanup_step(
                        inventory=inv,
                        matched=mt_all,
                        file_ids=fids_all,
                        del_sizes=dsz_all,
                        video_files=vf_all,
                        histories_to_delete=all_hids,
                    )
                    if sorted_off and deferred_meta:
                        for idx, (sp, st_info, anc, hh) in enumerate(deferred_meta):
                            parent_j = job if len(deferred_meta) == 1 else job.model_copy(update={"job_id": f"{job.job_id}:{idx}"})
                            self._cleanup.enqueue_deferred_cross_seed(
                                parent=parent_j, offline_dls=sorted_off, src_path=sp, stat_info=st_info, anchor=anc, h_hash=hh,
                            )
                        notes.append(f"下载器（{'、'.join(sorted_off)}）当前离线，恢复后将自动补清辅种")
                except Exception as exc:  # noqa: BLE001
                    cat = "downloader_offline" if isinstance(exc, DownloaderQueryError) else getattr(exc, "category", "manual_check")
                    self._store.put_job(job.model_copy(update={"retry_after": now + 600.0, "last_reason": str(exc), "category": cat}))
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
                titles=[job.title], file_count=len(specs), freed_bytes=total_freed, server_name=srv_name, poster=p.get("poster"),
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
