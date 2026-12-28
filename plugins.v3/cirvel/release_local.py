"""
极简版「释放本地（只留 STRM）」。

- SQLAlchemy 窄列 (date, id) 复合游标 + scan_cursor + retry_units（<=2000），严禁 list_transfer_history 与整库扫 Plex；
- 后台单实例异步只读预览（building/ready），绝不旁路写库；
- 删前按需调用 POST /cirvel/api/v1/strm/check（必填 strm_part_id + local_part_id + trigger），
  妥善处理 429 quiet_hours/queue_busy（按 Retry-After 唤醒，零原地短等）、401 admin_required、unsafe 与网盘更小确认；
- 第二阶段重启恢复仅确认 Plex 本地已摘除且 strm_part_id 仍活跃，不再无 local_part_id 重调核验接口。
"""

from __future__ import annotations

import hashlib
import os
import stat
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any, Literal, Optional

from app.sdk.logging import logger

from .cleanup import LocalCleanupManager, check_torrent_guard, is_non_main_feature
from .delete_sync import DeleteSyncManager, cleanup_media_library_folder
from .history_query import TransferRow, count_local_transfers, delete_local_transfer_record, fetch_local_transfer_page, fetch_transfer_by_id, fetch_transfers_by_hash
from .notify_relay import NotifyRelay
from .plex_gateway import PlexClientError, PlexGateway, PlexMediaItemInfo, PlexPartInfo, PlexServerEndpoint
from .schemas import AttentionItem, CleanupFileRecord, MediaTypeKind, PendingJob, PlexServerStatus, RecentCleanupActivity, ReleaseLocalStatus, ReleasePreviewData, ReleasePreviewGroup, ReleaseSmallConfirmItem
from .state_store import (
    DEFAULT_RELEASE_MIN_DAYS, MAX_RETRY_UNITS, CirvelStateStore, activity_summary, extract_fileitem_meta, fold_parts, format_size,
    host_video_extensions, is_local_storage, is_video_path, normalize_posix_path, parse_optional_int, parse_transfer_date,
    path_parts, record_media_type, sizes_match, split_title_year,
)
from .torrents import DownloaderBridge, DownloaderInventory, DownloaderQueryError, TorrentSnapshot, torrent_elapsed_seconds

JOB_ID_RELEASE_MANUAL = "release_run_manual"
JOB_ID_RELEASE_429 = "release_retry_429"
JOB_ID_RELEASE_PREVIEW = "release_preview"
_MOVE_MODES = frozenset({"move", "rclone_move"})
_REMOTE_FS = frozenset({"fuse", "nfs", "nfs4", "cifs", "smb3", "webdav"})

def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()

def _from_iso(raw: str) -> float:
    try:
        return datetime.fromisoformat(raw).timestamp()
    except ValueError:
        return 0.0

def is_path_on_remote_mount(path: str) -> bool:
    norm = normalize_posix_path(path)
    if not norm or not os.path.isfile("/proc/mounts"):
        return False
    best_len, best_fs = -1, ""
    try:
        for line in open("/proc/mounts", "r", encoding="utf-8", errors="ignore"):
            cols = line.split()
            if len(cols) >= 3 and (mp := normalize_posix_path(cols[1].replace("\\040", " "))) and (norm == mp or norm.startswith(mp.rstrip("/") + "/")) and len(mp) > best_len:
                best_len, best_fs = len(mp), cols[2].lower()
    except OSError:
        return False
    return best_fs in _REMOTE_FS or best_fs.startswith("fuse.")

def make_unit_key(rec: TransferRow) -> str:
    if rec.media_source and rec.media_id:
        return f"tv:{rec.media_source}:{rec.media_id}:{rec.seasons or ''}:{rec.episodes or ''}" if record_media_type(rec.type) == "tv" else f"movie:{rec.media_source}:{rec.media_id}"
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
    poster: Optional[str] = None
    year: Optional[int] = None
    media_type: Optional[MediaTypeKind] = None
    transfer_ts: Optional[float] = None

@dataclass(slots=True)
class _PreviewSnap:
    min_seeding_days: int = DEFAULT_RELEASE_MIN_DAYS
    state: Literal["idle", "building", "ready"] = "idle"
    scanned: int = 0
    total: int = 0
    built_at: float = 0.0
    groups: list[ReleasePreviewGroup] = field(default_factory=list)
    seeding_groups: list[ReleasePreviewGroup] = field(default_factory=list)
    skipped_notes: list[str] = field(default_factory=list)

class ReleaseLocalManager:
    """极简释放本地管理器：增量游标、异步预览、单条核验、两阶段执行与汇总通知。"""

    def __init__(self, *, store: CirvelStateStore, gateway: PlexGateway, downloaders: DownloaderBridge, cleanup: LocalCleanupManager, delete_sync: DeleteSyncManager, notify_relay: NotifyRelay, servers_provider: Callable[[], tuple[list[PlexServerStatus], dict[str, PlexServerEndpoint]]], media_roots_provider: Callable[[], tuple[str, ...]], download_roots_provider: Callable[[], tuple[str, ...]], exclude_words_provider: Callable[[], Sequence[str]], schedule_once: Callable[[str, Callable[[], Any], str, float], bool], clock: Callable[[], float] = time.time, remote_mount_check: Callable[[str], bool] = is_path_on_remote_mount, delete_history_fn: Callable[..., bool] = delete_local_transfer_record) -> None:
        self._store, self._gateway, self._downloaders, self._cleanup = store, gateway, downloaders, cleanup
        self._delete_sync, self._notify, self._servers_provider = delete_sync, notify_relay, servers_provider
        self._media_roots, self._dl_roots, self._ex_words = media_roots_provider, download_roots_provider, exclude_words_provider
        self._schedule_once, self._clock, self._remote_mount_check, self._delete_history = schedule_once, clock, remote_mount_check, delete_history_fn
        self._lock, self._run_lock, self.enabled, self.min_seeding_days, self._configured_once, self._preview = threading.RLock(), threading.Lock(), False, DEFAULT_RELEASE_MIN_DAYS, False, _PreviewSnap()

    def configure(self, *, enabled: bool, min_seeding_days: int = DEFAULT_RELEASE_MIN_DAYS, release_flag: Optional[bool] = None) -> None:
        days = max(0, min(365, int(min_seeding_days)))
        flag = bool(enabled) if release_flag is None else bool(release_flag)
        with self._lock:
            days_changed = self._configured_once and days != self.min_seeding_days
            self._configured_once, self.enabled, self.min_seeding_days = True, bool(enabled), days
            if days_changed:
                self._preview = _PreviewSnap(min_seeding_days=days)

        def _sync(rl: dict[str, Any]) -> None:
            cmd = rl.get("confirmed_min_days")
            keep_ok = flag and bool(rl.get("confirmed")) and isinstance(cmd, int) and days >= cmd
            rl["confirmed"], rl["confirmed_min_days"] = keep_ok, (cmd if keep_ok else None)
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
        return ReleaseLocalStatus(enabled=self.enabled, confirmed=bool(rl.get("confirmed")), confirmed_min_days=rl.get("confirmed_min_days"), min_seeding_days=self.min_seeding_days, kept_local_count=len(rl.get("kept_unit_keys") or ()), active_jobs=self._store.list_jobs(kinds=frozenset({"release_run", "release_phase2"})), small_confirm_items=self._load_smalls(rl))

    def attention_items(self) -> list[AttentionItem]:
        rl = self._store.get_release_state()
        out = [AttentionItem(item_id="release_unconfirmed", title="待确认释放清单", category="release_confirm", reason="释放本地已开启但尚未确认释放清单，请先预览并确认后再自动执行", retryable=False, created_at=float(self._clock()))] if (self.enabled and not rl.get("confirmed")) else []
        out.extend(AttentionItem(item_id=f"release_small:{s.group_id}", title=s.title, year=s.year, category="release_confirm", reason=s.reason, size=s.local_size, retryable=False, created_at=s.created_at) for s in self._load_smalls(rl))
        return out

    def get_preview(self, *, min_seeding_days: Optional[int] = None, cursor: Optional[str] = None, limit: int = 100) -> ReleasePreviewData:
        days, lim, now = max(0, min(365, int(self.min_seeding_days if min_seeding_days is None else min_seeding_days))), max(1, min(500, int(limit or 100))), float(self._clock())
        confirmed, need_build = bool(self._store.get_release_state().get("confirmed")), False
        with self._lock:
            s = self._preview
            if s.state == "ready" and s.min_seeding_days == days and (now - s.built_at) < 300.0:
                off = int(cursor) if (cursor and cursor.isdigit()) else 0
                return ReleasePreviewData(state="ready", scanned=s.scanned, total=s.total, enabled=self.enabled, confirmed=confirmed, min_seeding_days=days, total_groups=len(s.groups), total_estimated_freed_bytes=sum(g.estimated_freed_bytes for g in s.groups), groups=s.groups[off : off + lim], seeding_groups=s.seeding_groups if off == 0 else [], next_cursor=str(off + lim) if (off + lim) < len(s.groups) else None, skipped_notes=list(s.skipped_notes))
            if s.state != "building" or s.min_seeding_days != days:
                self._preview, need_build = _PreviewSnap(min_seeding_days=days, state="building", total=count_local_transfers()), True
            sc, tot = self._preview.scanned, self._preview.total
        if need_build and not self._schedule_once(JOB_ID_RELEASE_PREVIEW, lambda d=days: self.build_preview_snapshot(d), "构建释放本地预览", 0.0):
            threading.Thread(target=self.build_preview_snapshot, args=(days,), name="cirvel-preview", daemon=True).start()
        return ReleasePreviewData(state="building", scanned=sc, total=tot, enabled=self.enabled, confirmed=confirmed, min_seeding_days=days)

    def build_preview_snapshot(self, min_seeding_days: int) -> None:
        now, kept = float(self._clock()), set(self._store.get_release_state().get("kept_unit_keys") or ())
        servers, endpoints = self._servers_provider()
        notes, inv = ([] if servers else ["尚未检测到可用的 Plex 服务器"]), None
        try:
            inv = self._downloaders.inspect_all()
        except DownloaderQueryError as exc:
            notes.append(str(exc))
        ready, seeding, seen, db_cur, scanned = [], [], set(), None, 0
        min_secs, prot = float(min_seeding_days) * 86400.0, self._cleanup.protected_tags_folded
        while rows := fetch_local_transfer_page(cursor=db_cur, cutoff_date=None, limit=200):
            for rec in rows:
                scanned += 1
                db_cur = (str(rec.date or ""), rec.id)
                if make_unit_key(rec) in kept:
                    continue
                gid, plans, ts, status = self._eval_group(rec, servers=servers, endpoints=endpoints, inventory=inv, min_secs=min_secs, now=now, protected=prot, p_keys=frozenset(), p_files=frozenset(), allow_unmatured=True)
                if not plans or gid in seen or status not in {"ready", "seeding"}:
                    continue
                seen.add(gid)
                h = plans[0]
                els = [e for e in ([torrent_elapsed_seconds(t, now=now, fallback_transfer_ts=h.transfer_ts) for t in ts] if ts else ([now - h.transfer_ts] if h.transfer_ts else [0.0])) if e is not None]
                (ready if status == "ready" else seeding).append(ReleasePreviewGroup(group_id=gid, unit_key=h.unit_key, title=h.title, year=h.year, media_type=h.media_type, poster=h.poster, item_count=len(plans), estimated_freed_bytes=sum(p.local_size for p in plans), seeding_days=round(min(els) / 86400.0, 2) if els else None, torrent_names=[t.name or t.hash for t in ts], files=[p.local_mp_path for p in plans]))
            with self._lock:
                if self._preview.min_seeding_days == min_seeding_days:
                    self._preview.scanned = scanned
        with self._lock:
            if self._preview.min_seeding_days == min_seeding_days:
                self._preview = _PreviewSnap(min_seeding_days, "ready", scanned, max(scanned, self._preview.total), float(self._clock()), ready, seeding, notes)

    def confirm_release(self, *, min_seeding_days: int, keep_local_unit_keys: Sequence[str] = ()) -> ReleaseLocalStatus:
        if int(min_seeding_days) != self.min_seeding_days:
            raise ValueError(f"确认天数（{min_seeding_days}）与已保存天数（{self.min_seeding_days}）不一致，请先保存设置")
        keys = [k.strip() for k in keep_local_unit_keys if isinstance(k, str) and k.strip()]
        self._store.update_release_state(lambda rl: rl.update({"confirmed": True, "confirmed_min_days": int(min_seeding_days), "kept_unit_keys": list(dict.fromkeys([*(rl.get("kept_unit_keys") or ()), *keys])), "scan_cursor": None}))
        self._store.put_job(PendingJob(job_id=JOB_ID_RELEASE_MANUAL, kind="release_run", title="执行已确认释放清单", created_at=float(self._clock()), payload={"trigger": "manual"}))
        self._schedule_once(JOB_ID_RELEASE_MANUAL, lambda: self.run_cycle(trigger="manual"), "释放本地执行", 0.0)
        return self.get_status()

    def decide_small_group(self, group_id: str, action: Literal["force_release", "keep_local"]) -> tuple[bool, str, ReleaseLocalStatus]:
        gid = group_id.strip().removeprefix("release_small:")
        if not isinstance(raw := (self._store.get_release_state().get("small_confirms") or {}).get(gid), dict):
            return False, "未找到对应的待确认项", self.get_status()
        item = ReleaseSmallConfirmItem.model_validate(raw)
        if action == "keep_local":
            self._store.update_release_state(lambda s: (s["small_confirms"].pop(gid, None), s["kept_unit_keys"].append(item.unit_key) if (item.unit_key and item.unit_key not in s["kept_unit_keys"]) else None))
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
                res = self._gateway.check_strm(ep, strm_part_id=int(cs["strm_part_id"]), local_part_id=int(cs.get("local_part_id") or f["local_part_id"]), trigger="manual")
                if res.status != "usable":
                    return False, res.message or f"网盘 STRM 不可用（{res.reason or res.status}），未释放", self.get_status()
        self._store.update_release_state(lambda s: s["small_confirms"].pop(gid, None))
        jid = f"release_force_{gid}"
        self._store.put_job(PendingJob(job_id=jid, kind="release_run", title=item.title, year=item.year, media_type=item.media_type, created_at=float(self._clock()), payload={"trigger": "manual", "force_item": item.model_dump(mode="json")}))
        self._schedule_once(jid, lambda x=jid: self._exec_force_job(x), f"释放本地：{item.title}", 0.0)
        return True, "已通过核验并开始立即释放本地文件", self.get_status()

    def restore_kept(self, unit_keys: Optional[Sequence[str]] = None) -> tuple[int, ReleaseLocalStatus]:
        tgts, cnt = {k.strip() for k in (unit_keys or ()) if isinstance(k, str) and k.strip()}, [0]

        def _mut(rl: dict[str, Any]) -> None:
            prev = list(rl.get("kept_unit_keys") or ())
            kept = [] if not tgts else [k for k in prev if k not in tgts]
            cnt[0], rl["kept_unit_keys"] = len(prev) - len(kept), kept
            if cnt[0]:
                rl["scan_cursor"] = None

        self._store.update_release_state(_mut)
        return cnt[0], self.get_status()

    def notify_library_new(self, payload: dict[str, Any]) -> None:
        if self.enabled:
            now_iso = _iso(float(self._clock()))
            self._store.update_release_state(lambda rl: [info.__setitem__("retry_at", now_iso) for info in rl.get("retry_units", {}).values() if info.get("reason") == "no_strm"])

    def _match_plex(self, rec: TransferRow, dest: str, local_sz: int, servers: Sequence[PlexServerStatus], endpoints: dict[str, PlexServerEndpoint]) -> Optional[tuple[PlexServerStatus, PlexMediaItemInfo, PlexPartInfo, list[tuple[int, list[dict[str, Any]]]]]]:
        sec_t: Literal["movie", "show"] = "show" if record_media_type(rec.type) == "tv" else "movie"
        title, year = split_title_year(str(rec.title or "").strip(), parse_optional_int(rec.year))
        season = parse_optional_int(str(rec.seasons or "").strip().lstrip("Ss")) if rec.seasons else None
        if len(segs := path_parts(dest)) < 2:
            return None
        t2, t3 = fold_parts(segs[-2:]), (fold_parts(segs[-3:]) if len(segs) >= 3 else ())
        for srv in servers:
            if not srv.server_id or (ep := endpoints.get(srv.name)) is None:
                continue
            try:
                items = self._gateway.find_work_items(ep, srv, media_type=sec_t, title=title or None, year=year, media_source=rec.media_source, media_id=rec.media_id, season=season, filename_stem=PurePosixPath(dest).stem)
            except PlexClientError:
                continue
            lhits = [(it, p) for it in items for p in it.parts if not p.is_strm and p.part_id is not None and len(ps := path_parts(p.part_file)) >= 2 and ((sec_t == "show" and t3 and len(ps) >= 3 and fold_parts(ps[-3:]) == t3) or fold_parts(ps[-2:]) == t2) and sizes_match(p.size, local_sz)]
            if not lhits:
                continue
            per_hit, seen_lpid = [], set()
            for hit_it, lpart in lhits:
                assert lpart.part_id is not None
                cands = [{"strm_part_id": p.part_id, "strm_path": p.part_file, "strm_section_id": hit_it.section_id, "strm_rating_key": hit_it.rating_key} for p in hit_it.parts if p.is_strm and p.part_id is not None] or [{"strm_part_id": p.part_id, "strm_path": p.part_file, "strm_section_id": o.section_id, "strm_rating_key": o.rating_key} for o in items if o.section_id != hit_it.section_id and (sec_t != "show" or (o.season == hit_it.season and o.episode == hit_it.episode)) for p in o.parts if p.is_strm and p.part_id is not None]
                if not cands:
                    per_hit = []
                    break
                if lpart.part_id not in seen_lpid:
                    seen_lpid.add(lpart.part_id)
                    per_hit.append((lpart.part_id, cands))
            if per_hit:
                return srv, lhits[0][0], lhits[0][1], per_hit
        return None

    def _eval_group(self, rec: TransferRow, *, servers: Sequence[PlexServerStatus], endpoints: dict[str, PlexServerEndpoint], inventory: Optional[DownloaderInventory], min_secs: float, now: float, protected: frozenset[str], p_keys: frozenset[str], p_files: frozenset[str], allow_unmatured: bool = False) -> tuple[str, list[_FilePlan], list[TorrentSnapshot], str]:
        dest = normalize_posix_path(str(rec.dest or ""))
        if not dest or not is_local_storage(rec.dest_storage) or self._remote_mount_check(dest):
            return "", [], [], "skip_permanent"
        try:
            st = os.lstat(dest)
            if not stat.S_ISREG(st.st_mode):
                return "", [], [], "skip_permanent"
        except OSError:
            return "", [], [], "skip_permanent"

        is_move, dl_h = str(rec.mode or "").strip().lower() in _MOVE_MODES, str(rec.download_hash or "").strip().lower() or None
        grecs = [r for r in fetch_transfers_by_hash(dl_h) if is_local_storage(r.dest_storage)] if (dl_h and not is_move) else [rec]
        if not any(r.id == rec.id for r in grecs):
            grecs.append(rec)

        torrents, cov_fids, dl_roots = {}, {}, self._dl_roots()
        for gr in grecs:
            gsrc = normalize_posix_path(str(gr.src or ""))
            if not is_move and gsrc and is_local_storage(gr.src_storage):
                if inventory is None or inventory.check_record_downloader(str(gr.downloader or "").strip() or None, block_disabled=True)[0]:
                    return "", [], [], "blocked_retry"
                ssz, sdev, sino = extract_fileitem_meta(gr.src_fileitem)
                try:
                    mt, fids, _, _, _, _ = self._cleanup.resolve_source_and_torrents(inventory, src_path=gsrc, rec_dl=str(gr.downloader or "").strip() or None, rec_hash=str(gr.download_hash or "").strip().lower() or None, src_exp_sz=ssz or st.st_size, src_dev=sdev, src_ino=sino, roots=dl_roots)
                except Exception:  # noqa: BLE001
                    return "", [], [], "blocked_retry"
                for k, t in mt.items():
                    torrents[k] = t
                    cov_fids.setdefault(k, set()).update(fids.get(k, ()))

        tlist, seeding_wait = [torrents[k] for k in sorted(torrents)], False
        if tlist:
            vexts, exw = host_video_extensions(), tuple(self._ex_words())
            for t in tlist:
                try:
                    check_torrent_guard(t, protected_tags_folded=protected)
                    tfs = inventory.get_files(t) if inventory is not None else []
                except Exception:  # noqa: BLE001
                    return "", [], [], "blocked_retry"
                if t.is_downloading:
                    return "", [], [], "blocked_retry"
                if min_secs > 0 and ((el := torrent_elapsed_seconds(t, now=now, fallback_transfer_ts=parse_transfer_date(rec.date))) is None or el < min_secs):
                    seeding_wait = True
                if inventory is not None:
                    rsz = max((f.size for f in tfs if f.wanted and is_video_path(f.raw_name, vexts)), default=0)
                    mv = [f for f in tfs if f.wanted and is_video_path(f.raw_name, vexts) and not is_non_main_feature(f, torrent_name=t.name, ref_size=rsz, exclude_words=exw)]
                    cids, cpaths = cov_fids.get((t.downloader, t.hash), set()), {normalize_posix_path(str(g.src or "")) for g in grecs if g.src}
                    if not mv or not all((f.file_id in cids if f.file_id is not None else f.mapped_path in cpaths) for f in mv):
                        return "", [], [], "no_strm"
        elif min_secs > 0 and ((rts := parse_transfer_date(rec.date)) is None or (now - rts) < min_secs):
            seeding_wait = True
        if seeding_wait and not allow_unmatured:
            return "", [], [], "seeding"

        plans = []
        for gr in grecs:
            gd = normalize_posix_path(str(gr.dest or ""))
            if not gd or self._remote_mount_check(gd):
                return "", [], [], "skip_permanent"
            try:
                gst = os.lstat(gd)
                if not stat.S_ISREG(gst.st_mode):
                    return "", [], [], "skip_permanent"
            except OSError:
                return "", [], [], "no_strm"
            if (hit := self._match_plex(gr, gd, gst.st_size, servers, endpoints)) is None:
                return "", [], [], "no_strm"
            srv, item, lpart, schecks = hit
            assert lpart.part_id is not None
            if item.rating_key in p_keys or lpart.part_file in p_files:
                return "", [], [], "playing"
            ct, yr = split_title_year(str(gr.title or "").strip() or PurePosixPath(gd).stem, parse_optional_int(gr.year))
            plans.append(_FilePlan(gr.id, make_unit_key(gr), ct, gd, gst.st_size, None if is_move else (normalize_posix_path(str(gr.src or "")) or None), str(gr.downloader or "").strip() or None, str(gr.download_hash or "").strip().lower() or None, srv.name, srv.server_id or "", item.section_id, item.section_type, item.rating_key, lpart.part_id, lpart.part_file, lpart.plex_dir, schecks, str(gr.image or "").strip() or None, yr, record_media_type(gr.type), parse_transfer_date(gr.date)))
        if len({p.server_id for p in plans}) != 1:
            return "", [], [], "blocked_retry"
        gid = f"torrent:{hashlib.sha1('|'.join(f'{t.downloader}:{t.hash}' for t in tlist).encode()).hexdigest()[:12]}" if tlist else f"single:{rec.id}"
        return gid, plans, tlist, ("seeding" if seeding_wait else "ready")

    def _reg_retry(self, key: str, *, retry_at: float, reason: str, allow_evict: bool = True) -> bool:
        ok = [False]

        def _mut(rl: dict[str, Any]) -> None:
            ru: dict[str, dict[str, str]] = rl.setdefault("retry_units", {})
            if key not in ru and len(ru) >= MAX_RETRY_UNITS:
                if not allow_evict:
                    return
                ru.pop(min(ru, key=lambda k: ru[k].get("retry_at", "")), None)
            ru[key], ok[0] = {"retry_at": _iso(retry_at), "reason": reason}, True

        self._store.update_release_state(_mut)
        return ok[0]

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
            p_keys, p_files = set(), set()
            for s in servers:
                if ep := endpoints.get(s.name):
                    try:
                        pk, pf = self._gateway.fetch_active_sessions(ep)
                        p_keys.update(pk)
                        p_files.update(pf)
                    except PlexClientError:
                        return
            try:
                inv = self._downloaders.inspect_all()
            except DownloaderQueryError:
                return
            now, min_secs, prot = float(self._clock()), float(self.min_seeding_days) * 86400.0, self._cleanup.protected_tags_folded
            kept, smalls, fpk, fpf = set(rl.get("kept_unit_keys") or ()), set((rl.get("small_confirms") or {}).keys()), frozenset(p_keys), frozenset(p_files)

            for rkey, info in sorted((rl.get("retry_units") or {}).items(), key=lambda kv: kv[1].get("retry_at", "")):
                if _from_iso(str(info.get("retry_at") or "")) > now:
                    continue
                rec = fetch_transfer_by_id(hid) if (rkey.startswith("h:") and (hid := parse_optional_int(rkey[2:])) is not None) else None
                if rec is None or make_unit_key(rec) in kept:
                    self._store.update_release_state(lambda s, rk=rkey: s["retry_units"].pop(rk, None))
                    continue
                if self._handle_record(rec, rkey=rkey, trigger=trigger, servers=servers, endpoints=endpoints, inv=inv, min_secs=min_secs, now=now, prot=prot, p_keys=fpk, p_files=fpf, kept=kept, smalls=smalls):
                    return

            cur = self._store.get_release_state().get("scan_cursor")
            db_cur = (str(cur["date"]), int(cur["id"])) if isinstance(cur, dict) and cur.get("date") and cur.get("id") is not None else None
            cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - min_secs)) if self.min_seeding_days > 0 else None
            for rec in fetch_local_transfer_page(cursor=db_cur, cutoff_date=cutoff, limit=200):
                if make_unit_key(rec) in kept:
                    self._advance_cursor(rec)
                elif self._handle_record(rec, rkey=f"h:{rec.id}", trigger=trigger, servers=servers, endpoints=endpoints, inv=inv, min_secs=min_secs, now=now, prot=prot, p_keys=fpk, p_files=fpf, kept=kept, smalls=smalls, advance=True):
                    return

    def _advance_cursor(self, rec: TransferRow) -> None:
        if rec.date is not None:
            self._store.update_release_state(lambda s: s.__setitem__("scan_cursor", {"date": str(rec.date), "id": int(rec.id)}))

    def _handle_record(self, rec: TransferRow, *, rkey: str, trigger: Literal["scheduled", "manual"], servers: Sequence[PlexServerStatus], endpoints: dict[str, PlexServerEndpoint], inv: DownloaderInventory, min_secs: float, now: float, prot: frozenset[str], p_keys: frozenset[str], p_files: frozenset[str], kept: set[str], smalls: set[str], advance: bool = False) -> bool:
        def _finish_skip() -> bool:
            self._store.update_release_state(lambda s: s["retry_units"].pop(rkey, None))
            if advance:
                self._advance_cursor(rec)
            return False

        def _defer(delay: float, reason: str) -> bool:
            ok = self._reg_retry(rkey, retry_at=now + delay, reason=reason, allow_evict=not advance)
            if advance and ok:
                self._advance_cursor(rec)
            return not ok

        gid, plans, _, status = self._eval_group(rec, servers=servers, endpoints=endpoints, inventory=inv, min_secs=min_secs, now=now, protected=prot, p_keys=p_keys, p_files=p_files)
        if status == "skip_permanent" or (status == "ready" and (gid in smalls or any(p.unit_key in kept for p in plans))):
            return _finish_skip()
        if status != "ready":
            return _defer(3600.0 if status in {"no_strm", "seeding"} else 600.0, status)
        if (ep := endpoints.get(plans[0].server_name)) is None:
            return _defer(600.0, "plex_offline")

        specs, tot_loc, tot_cld, smaller, strm_sizes = [], 0, 0, False, {}
        for fp in plans:
            file_cld, primary, checked = 0, None, []
            for lpid, cands in fp.strm_checks:
                chosen, csize, last_res = None, 0, None
                for cand in cands:
                    res = self._gateway.check_strm(ep, strm_part_id=int(cand["strm_part_id"]), local_part_id=lpid, trigger=trigger)
                    last_res = res
                    if res.status == "usable" and res.size is not None:
                        chosen, csize = cand, res.size
                        break
                    if res.status in {"rate_limited", "host_paused", "queue_busy", "quiet_hours"}:
                        ra = max(1, int(res.retry_after or (15 if res.status == "queue_busy" else 600)))
                        _defer(float(ra), res.status)
                        self._store.put_job(PendingJob(job_id=JOB_ID_RELEASE_429, kind="release_run", title="释放本地限流续跑", created_at=now, retry_after=now + ra, payload={"trigger": trigger}))
                        self._schedule_once(JOB_ID_RELEASE_429, lambda t=trigger: self.run_cycle(trigger=t), "释放本地续跑", float(ra))
                        return True
                    if res.status in {"admin_required", "unsupported_server"}:
                        self._store.add_attention(AttentionItem(item_id=f"release_{res.status}", title="释放本地需要检查 Plex 配置", category="manual_check", reason=res.message, retryable=False, created_at=now))
                        return True
                    if res.status == "unsafe":
                        self._store.add_attention(AttentionItem(item_id=f"release_unsafe:{gid}", title=fp.title, year=fp.year, category="manual_check", reason=res.message or f"安全核验未通过（{res.reason}），已跳过释放", location=fp.local_mp_path, retryable=False, created_at=now))
                        return _finish_skip()
                if chosen is None:
                    return _defer(3600.0, last_res.reason if last_res else "check_failed")
                sk = str(chosen["strm_part_id"])
                if sk not in strm_sizes:
                    file_cld += csize
                strm_sizes[sk], primary = csize, primary or chosen
                checked.append({**chosen, "local_part_id": lpid})
            assert primary is not None
            tot_loc, tot_cld, smaller = tot_loc + fp.local_size, tot_cld + file_cld, smaller or (file_cld < fp.local_size)
            d = asdict(fp)
            d.pop("strm_checks", None)
            specs.append({**d, **primary, "checked_strms": checked})

        _finish_skip()
        h = plans[0]
        if smaller:
            sm = ReleaseSmallConfirmItem(group_id=gid, unit_key=h.unit_key, title=h.title, year=h.year, media_type=h.media_type, poster=h.poster, server_id=h.server_id, server_name=h.server_name, local_size=tot_loc, cloud_size=tot_cld, checked_at=int(now), strm_sizes=strm_sizes, local_paths=[fp.local_mp_path for fp in plans], files=specs, reason=f"网盘版本（{format_size(tot_cld)}）比本地文件（{format_size(tot_loc)}）小，确认后再释放", created_at=now)
            self._store.update_release_state(lambda s: s["small_confirms"].__setitem__(gid, sm.model_dump(mode="json")))
            return False
        self._phase1_unlink(gid=gid, title=h.title, year=h.year, mtype=h.media_type, poster=h.poster, srv_name=h.server_name, specs=specs, ep=ep)
        return False

    def _exec_force_job(self, job_id: str) -> None:
        if (job := self._store.get_job(job_id)) is None:
            return
        self._store.remove_job(job_id)
        if isinstance(raw := job.payload.get("force_item"), dict) and (ep := self._servers_provider()[1].get((it := ReleaseSmallConfirmItem.model_validate(raw)).server_name)):
            self._phase1_unlink(gid=it.group_id, title=it.title, year=it.year, mtype=it.media_type, poster=it.poster, srv_name=it.server_name, specs=it.files, ep=ep)

    def _phase1_unlink(self, *, gid: str, title: str, year: Optional[int], mtype: Optional[MediaTypeKind], poster: Optional[str], srv_name: str, specs: list[dict[str, Any]], ep: PlexServerEndpoint) -> None:
        now, p2_id, freed = float(self._clock()), f"release_p2_{gid}", 0
        p2 = PendingJob(job_id=p2_id, kind="release_phase2", title=title, year=year, media_type=mtype, created_at=now, retry_after=now + 15.0, payload={"group_id": gid, "server_name": srv_name, "poster": poster, "files": specs, "freed_media_bytes": 0})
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
                self._gateway.refresh_section_path(ep, sec_id, pdir)
            except PlexClientError:
                pass
        self._schedule_once(p2_id, lambda x=p2_id: self.process_phase2_job(x), f"释放本地收尾：{title}", 15.0)

    def process_phase2_job(self, job_id: str) -> bool:
        """第二阶段（含重启恢复）：仅确认 Plex 本地已摘除且 strm_part_id 仍活跃，不再重调 v1/strm/check。"""
        if (job := self._store.get_job(job_id)) is None or job.kind != "release_phase2":
            return True
        p, specs, srv_name, now = job.payload, list(job.payload.get("files") or ()), str(job.payload.get("server_name") or ""), float(self._clock())
        if (ep := self._servers_provider()[1].get(srv_name)) is None:
            self._store.put_job(job.model_copy(update={"retry_after": now + 60.0, "last_reason": f"Plex「{srv_name}」暂不可用"}))
            return False
        for s in specs:
            try:
                lmap = self._gateway.fetch_items_by_keys(ep, str(s["section_id"]), str(s["section_type"]), [str(s["rating_key"])])
                for cs in (s.get("checked_strms") or [s]):
                    smap = self._gateway.fetch_items_by_keys(ep, str(cs["strm_section_id"]), str(s["section_type"]), [str(cs["strm_rating_key"])])
                    si = smap.get(str(cs["strm_rating_key"]))
                    if not (si and any(pt.is_strm and (pt.part_id == int(cs["strm_part_id"]) or pt.part_file == str(cs["strm_path"])) for pt in si.parts)):
                        self._store.put_job(job.model_copy(update={"retry_after": now + 600.0, "last_reason": f"未在 Plex 看到「{s.get('title', job.title)}」的 STRM，保留源文件与种子"}))
                        return False
            except PlexClientError as exc:
                self._store.put_job(job.model_copy(update={"retry_after": now + 30.0, "last_reason": f"查询 Plex 失败：{exc}"}))
                return False
            if (li := lmap.get(str(s["rating_key"]))) and any(pt.part_file == str(s["local_plex_path"]) for pt in li.parts):
                try:
                    self._gateway.refresh_section_path(ep, str(s["section_id"]), str(s["local_plex_dir"]))
                except PlexClientError:
                    pass
                self._store.put_job(job.model_copy(update={"retry_after": now + 15.0, "last_reason": "等待 Plex 摘除本地版本登记"}))
                self._schedule_once(job_id, lambda x=job_id: self.process_phase2_job(x), f"释放本地收尾：{job.title}", 15.0)
                return False

        freed = int(p.get("freed_media_bytes") or 0) + sum(cleanup_media_library_folder(str(s["local_mp_path"]), media_kind="show" if s.get("section_type") == "show" else "movie", roots=self._media_roots(), delete_sync=self._delete_sync)[1] for s in specs)
        rem_t, rdirs, dhids, sdel = [], [], [], []
        if any(s.get("src_path") for s in specs):
            try:
                inv = self._downloaders.inspect_all()
                mt_all, fids_all, dsz_all, vf_all = {}, {}, {}, {}
                for s in specs:
                    if s.get("src_path"):
                        mt, fi, ds, vf, _, _ = self._cleanup.resolve_source_and_torrents(inv, src_path=str(s["src_path"]), rec_dl=s.get("downloader"), rec_hash=s.get("download_hash"), src_exp_sz=int(s.get("local_size") or 0), roots=self._dl_roots())
                        mt_all.update(mt)
                        vf_all.update(vf)
                        for k, v in fi.items():
                            fids_all.setdefault(k, set()).update(v)
                        for k, v in ds.items():
                            dsz_all[k] = max(dsz_all.get(k, 0), v)
                sdel, rem_t, _, rdirs, dhids = self._cleanup.execute_local_cleanup_step(inventory=inv, matched=mt_all, file_ids=fids_all, del_sizes=dsz_all, video_files=vf_all, histories_to_delete=[int(s["history_id"]) for s in specs])
                freed += sum(f.freed_size for f in sdel)
            except Exception as exc:  # noqa: BLE001
                cat = "downloader_offline" if isinstance(exc, DownloaderQueryError) else "manual_check"
                self._store.put_job(job.model_copy(update={"retry_after": now + 600.0, "last_reason": str(exc), "category": cat}))
                return False
        else:
            dhids = [int(s["history_id"]) for s in specs if self._delete_history(int(s["history_id"]))]

        self._store.remove_job(job_id)
        del_recs = [CleanupFileRecord(name=PurePosixPath(str(s["local_mp_path"])).name, path=str(s["local_mp_path"]), storage="local", size=int(s.get("local_size") or 0), freed_size=freed if i == 0 else 0) for i, s in enumerate(specs)] + list(sdel)
        act = RecentCleanupActivity(activity_id=f"req:release:{p.get('group_id')}", kind="release_local", title=job.title, year=job.year, media_type=job.media_type, poster=p.get("poster"), item_count=len(specs), counted_item_keys=[f"rel:{p.get('group_id')}:{i}" for i in range(len(specs))], summary="", deleted_files=del_recs, removed_torrents=rem_t, kept_notes=["已释放本地版本保留 STRM"], removed_dirs=rdirs, deleted_history_count=len(dhids), deleted_history_ids=dhids, freed_bytes=freed, completed_at=now)
        self._store.add_recent(act.model_copy(update={"summary": activity_summary(act)}))
        self._notify.send_release_summary(titles=[job.title], file_count=len(specs), freed_bytes=freed, server_name=srv_name, poster=p.get("poster"))
        return True

    def process_due_jobs(self) -> None:
        now = float(self._clock())
        for j in self._store.list_jobs(kinds=frozenset({"release_phase2"})):
            if not j.manual_retry_only and j.retry_after <= now:
                self.process_phase2_job(j.job_id)
        for j in self._store.list_jobs(kinds=frozenset({"release_run"})):
            if not j.manual_retry_only and j.retry_after <= now:
                self._exec_force_job(j.job_id) if j.payload.get("force_item") else self.run_cycle(trigger="manual" if j.payload.get("trigger") == "manual" else "scheduled")
