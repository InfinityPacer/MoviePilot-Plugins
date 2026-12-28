"""
下载器巡检、宿主路径换算、持锁删种/取消勾选与 rTorrent 单集保护。

整包移种走宿主 ChainBase.remove_torrents(..., delete_file=False)；
单集取消勾选使用 downloader_task_locks.hold([torrent_hash]) 包裹；
rTorrent 整季包删单集不做取消勾选且保留源文件避免停种。
"""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Optional

from app.runtime.locks import downloader_task_locks
from app.schemas.file import FileURI
from app.schemas.system import DownloaderConf, ServiceInfo
from app.sdk.logging import logger
from app.sdk.services import DownloaderHelper

from .store import normalize_posix_path

_QB_DL_STATES = frozenset(
    {
        "downloading",
        "metadl",
        "forceddl",
        "queueddl",
        "stalleddl",
        "allocating",
        "checkingdl",
        "checkingup",
        "checkingresumedata",
    }
)
_TR_DL_STATES = frozenset({"downloading", "download pending", "checking", "check pending"})


class DownloaderQueryError(RuntimeError):
    """下载器未连接、路径换算异常或查询出错。"""


@dataclass(frozen=True, slots=True)
class TorrentFileEntry:
    file_id: Optional[int]
    raw_name: str
    canonical_rel_path: str
    mapped_path: str
    size: int
    wanted: bool


@dataclass(slots=True)
class TorrentSnapshot:
    downloader: str
    downloader_type: str
    hash: str
    raw_hash: str
    name: str
    total_size: int
    raw_save_path: str
    raw_content_path: str
    mapped_save_path: str
    mapped_content_path: str
    tags: tuple[str, ...]
    is_never_completed: bool
    seeding_seconds: Optional[float] = None
    completed_at: Optional[float] = None
    is_downloading: bool = False
    _files: Optional[list[TorrentFileEntry]] = field(default=None, repr=False)


def torrent_elapsed_seconds(
    torrent: TorrentSnapshot, *, now: float, fallback_transfer_ts: Optional[float] = None
) -> Optional[float]:
    """统一做种时长：有种子完成时间按完成时间算，没有则按整理时间算。"""
    if torrent.completed_at and torrent.completed_at > 0 and now >= torrent.completed_at:
        return float(now - torrent.completed_at)
    if fallback_transfer_ts and fallback_transfer_ts > 0 and now >= fallback_transfer_ts:
        return float(now - fallback_transfer_ts)
    if torrent.seeding_seconds is not None and torrent.seeding_seconds >= 0:
        return float(torrent.seeding_seconds)
    return None


def supports_unwanted_files(downloader_type: str) -> bool:
    return downloader_type.strip().lower() in {"qbittorrent", "transmission"}


def _ts(val: Any) -> Optional[float]:
    if isinstance(val, datetime):
        return val.timestamp() if val.timestamp() > 0 else None
    return float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0 else None


def _nonneg(val: Any) -> Optional[float]:
    return float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) and val >= 0 else None


def _field(obj: Any, *names: str) -> Any:
    if isinstance(obj, Mapping):
        return next((obj[n] for n in names if n in obj and obj[n] is not None), None)
    for n in names:
        try:
            if (v := getattr(obj, n)) is not None:
                return v
        except (AttributeError, KeyError):
            continue
    return None


def _tr_field(raw: Any, *names: str) -> Any:
    if (v := _field(raw, *names)) is not None:
        return v
    return _field(f, *names) if isinstance(f := _field(raw, "fields"), Mapping) else None


def _lstat_reg(path: str) -> Optional[os.stat_result]:
    try:
        st = os.lstat(path)
        return st if stat.S_ISREG(st.st_mode) else None
    except OSError:
        return None


def _split_tags(raw: Any) -> tuple[str, ...]:
    if raw is None:
        return ()
    return tuple(
        s for x in (raw if isinstance(raw, (list, tuple, set)) else str(raw).split(",")) if (s := str(x).strip())
    )


def map_downloader_return_path(raw_path: str, *, downloader_name: str, service: ServiceInfo) -> str:
    if not (cleaned := (raw_path or "").strip()):
        return ""
    if service.module is None:
        raise DownloaderQueryError(f"下载器「{downloader_name}」缺少路径换算能力")
    try:
        mapped = str(service.module.normalize_return_path(Path(cleaned), downloader_name))
    except Exception as exc:  # noqa: BLE001
        raise DownloaderQueryError(f"下载器「{downloader_name}」路径换算失败") from exc
    storage, pure = FileURI.split_uri(mapped)
    norm = normalize_posix_path(pure) if storage == "local" else ""
    return norm if norm.startswith("/") else ""


def torrent_rmdir_stop_dir(t: TorrentSnapshot) -> str:
    sd = normalize_posix_path(t.mapped_save_path)
    if sd and t.downloader_type == "rtorrent" and sd == normalize_posix_path(t.mapped_content_path):
        if (parent := PurePosixPath(sd).parent.as_posix()) and parent != "/":
            return parent
    return sd


def _canonical_rel(dl_type: str, t_name: str, raw_save: str, raw_content: str, raw_file: str) -> str:
    rel = (raw_file or "").strip().replace("\\", "/").lstrip("/")
    if (
        rel
        and dl_type == "rtorrent"
        and t_name
        and raw_save
        and normalize_posix_path(raw_save) == normalize_posix_path(raw_content)
    ):
        top = t_name.strip().replace("\\", "/").strip("/")
        if top and rel != top and not rel.startswith(f"{top}/"):
            return f"{top}/{rel}"
    return rel


def _parse_torrent(name: str, dl_type: str, service: ServiceInfo, raw: Any) -> Optional[TorrentSnapshot]:
    seeding_s, comp_at = None, None
    if dl_type == "transmission":
        raw_hash = str(_tr_field(raw, "hashString", "hash_string", "hash") or "").strip()
        total_size = max(0, int(_tr_field(raw, "total_size", "totalSize") or 0))
        raw_save, raw_content = str(_tr_field(raw, "download_dir", "downloadDir") or ""), ""
        comp_at, seeding_s = (
            _ts(_tr_field(raw, "done_date", "doneDate")),
            _nonneg(_tr_field(raw, "seconds_seeding", "secondsSeeding")),
        )
        lv, pv = _tr_field(raw, "left_until_done", "leftUntilDone"), _tr_field(raw, "percent_done", "percentDone")
        rem = (int(lv) > 0) if lv is not None else (float(pv) < 1.0 if pv is not None else False)
        is_dl = (
            rem
            or str(_tr_field(raw, "status") or "").strip().lower() in _TR_DL_STATES
            or int(_tr_field(raw, "error") or 0) == 3
        )
        tags = _split_tags(_tr_field(raw, "labels"))
    elif dl_type in {"qbittorrent", "rtorrent"}:
        raw_hash = str(_field(raw, "hash") or "").strip()
        total_size = max(0, int(_field(raw, "total_size", "size") or 0))
        raw_save, raw_content = str(_field(raw, "save_path") or ""), str(_field(raw, "content_path") or "")
        if dl_type == "qbittorrent":
            comp_at, seeding_s = _ts(_field(raw, "completion_on")), _nonneg(_field(raw, "seeding_time"))
            lv, pv = _field(raw, "amount_left"), _field(raw, "progress")
            rem = (int(lv) > 0) if lv is not None else (float(pv) < 1.0 if pv is not None else False)
            is_dl = rem or str(_field(raw, "state") or "").strip().lower() in _QB_DL_STATES
        else:
            cf = _field(raw, "complete")
            rem = (str(cf) == "0") if cf is not None else (int(_field(raw, "completed") or 0) < total_size)
            is_dl = rem
        tags = _split_tags(_field(raw, "tags"))
    else:
        raise DownloaderQueryError(f"下载器「{name}」类型「{dl_type}」暂不支持联动清理")

    if not (thash := raw_hash.lower()) or total_size <= 0:
        return None
    t_name = str(_field(raw, "name") or "")
    if not raw_content and raw_save and t_name:
        raw_content = (PurePosixPath(raw_save.replace("\\", "/")) / t_name).as_posix()
    return TorrentSnapshot(
        name,
        dl_type,
        thash,
        raw_hash,
        t_name,
        total_size,
        raw_save,
        raw_content,
        map_downloader_return_path(raw_save, downloader_name=name, service=service),
        map_downloader_return_path(raw_content, downloader_name=name, service=service),
        tags,
        (comp_at is None) and rem,
        seeding_s,
        comp_at,
        is_dl,
    )


class TorrentIndex:
    """单次巡检中全部已启用下载器的只读索引、按需文件清单与设备级 (dev, ino) 惰性缓存。"""

    def __init__(
        self,
        *,
        enabled_configs: dict[str, DownloaderConf],
        services: dict[str, ServiceInfo],
        torrents_by_downloader: dict[str, list[TorrentSnapshot]],
        unavailable_downloaders: Optional[dict[str, str]] = None,
        disabled_downloaders: Sequence[str] = (),
    ) -> None:
        self.enabled_configs, self.services = enabled_configs, services
        self.torrents_by_downloader = torrents_by_downloader
        self.unavailable_downloaders: dict[str, str] = dict(unavailable_downloaders or {})
        self.disabled_downloaders: frozenset[str] = frozenset(disabled_downloaders)
        self._by_size: Optional[dict[int, list[TorrentSnapshot]]] = None
        self._by_content: Optional[dict[str, list[TorrentSnapshot]]] = None
        self._save_fb: Optional[dict[str, list[TorrentSnapshot]]] = None
        self._save_devs: dict[str, Optional[int]] = {}
        self._inode_by_dev: dict[int, dict[tuple[int, int], list[tuple[TorrentSnapshot, TorrentFileEntry]]]] = {}

    def _reset_caches(self) -> None:
        self._by_size = self._by_content = self._save_fb = None
        self._inode_by_dev.clear()

    def check_record_downloader(
        self, rec_dl: Optional[str], *, block_disabled: bool = False
    ) -> tuple[Optional[str], list[str]]:
        if rec_dl:
            if block_disabled and rec_dl in self.disabled_downloaders:
                return f"下载器「{rec_dl}」已停用，请重新启用或移除配置后再试", []
            if rec_dl in self.enabled_configs and rec_dl in self.unavailable_downloaders:
                return self.unavailable_downloaders[rec_dl], []
            return None, sorted(d for d in self.unavailable_downloaders if d != rec_dl)
        if self.enabled_configs and len(self.unavailable_downloaders) == len(self.enabled_configs):
            return "已启用的下载器当前都连不上，恢复后会自动继续", []
        return None, sorted(self.unavailable_downloaders)

    def _ensure_indexes(self) -> None:
        if self._by_size is not None:
            return
        bs, bc, sf = {}, {}, {}
        for items in self.torrents_by_downloader.values():
            for t in items:
                bs.setdefault(t.total_size, []).append(t)
                if t.mapped_content_path:
                    bc.setdefault(t.mapped_content_path, []).append(t)
                if t.mapped_save_path and (
                    not t.mapped_content_path
                    or t.mapped_content_path == t.mapped_save_path
                    or not os.path.exists(t.mapped_content_path)
                ):
                    sf.setdefault(t.mapped_save_path, []).append(t)
        self._by_size, self._by_content, self._save_fb = bs, bc, sf

    def _save_dir_dev(self, save_dir: str) -> Optional[int]:
        if save_dir not in self._save_devs:
            try:
                st = os.stat(save_dir)
                self._save_devs[save_dir] = st.st_dev if stat.S_ISDIR(st.st_mode) else None
            except OSError:
                self._save_devs[save_dir] = None
        return self._save_devs[save_dir]

    def _ensure_inode_index(
        self, file_dev: int
    ) -> dict[tuple[int, int], list[tuple[TorrentSnapshot, TorrentFileEntry]]]:
        if (cached := self._inode_by_dev.get(file_dev)) is not None:
            return cached
        idx: dict[tuple[int, int], list[tuple[TorrentSnapshot, TorrentFileEntry]]] = {}
        for items in self.torrents_by_downloader.values():
            for t in items:
                if not t.mapped_save_path or self._save_dir_dev(t.mapped_save_path) != file_dev:
                    continue
                for f in self.get_files(t):
                    if f.wanted and f.mapped_path and (fst := _lstat_reg(f.mapped_path)) is not None:
                        idx.setdefault((fst.st_dev, fst.st_ino), []).append((t, f))
        self._inode_by_dev[file_dev] = idx
        return idx

    def by_total_size(self, total_size: int, *, downloaders: Optional[frozenset[str]] = None) -> list[TorrentSnapshot]:
        self._ensure_indexes()
        return [
            t for t in (self._by_size or {}).get(total_size, ()) if downloaders is None or t.downloader in downloaders
        ]

    def candidates_for_paths(
        self, paths: Sequence[str], *, downloaders: Optional[frozenset[str]] = None
    ) -> list[TorrentSnapshot]:
        self._ensure_indexes()
        if not (norm_paths := [p for raw in paths if (p := normalize_posix_path(raw))]):
            return []
        bc, sf, seen, hits = self._by_content or {}, self._save_fb or {}, set(), []

        def add_all(ts: Sequence[TorrentSnapshot]) -> None:
            for t in ts:
                if (downloaders is None or t.downloader in downloaders) and (k := (t.downloader, t.hash)) not in seen:
                    seen.add(k)
                    hits.append(t)

        for p in norm_paths:
            cur = PurePosixPath(p)
            while True:
                if ch := bc.get(cur.as_posix()):
                    add_all(ch)
                if cur.parent == cur:
                    break
                cur = cur.parent
            prefix = "/" if p == "/" else p + "/"
            for cp, ts in bc.items():
                if cp.startswith(prefix):
                    add_all(ts)
        for sd, ts in sf.items():
            prefix = "/" if sd == "/" else sd + "/"
            if any(p == sd or p.startswith(prefix) for p in norm_paths):
                add_all(ts)
        return hits

    def find_hardlink_matches(
        self, *, file_size: int, file_dev: int, file_ino: int, downloaders: Optional[frozenset[str]] = None
    ) -> list[tuple[TorrentSnapshot, TorrentFileEntry]]:
        idx = self._ensure_inode_index(file_dev)
        return [
            (t, f)
            for t, f in idx.get((file_dev, file_ino), ())
            if t.total_size >= file_size and (downloaders is None or t.downloader in downloaders)
        ]

    def find_torrent(self, downloader: str, torrent_hash: str) -> Optional[TorrentSnapshot]:
        target = torrent_hash.strip().lower()
        return next((t for t in self.torrents_by_downloader.get(downloader, ()) if t.hash == target), None)

    def mark_removed(self, downloader: str, torrent_hash: str) -> None:
        if (items := self.torrents_by_downloader.get(downloader)) is not None:
            self.torrents_by_downloader[downloader] = [t for t in items if t.hash != torrent_hash.strip().lower()]
            self._reset_caches()

    def mark_files_unwanted(self, downloader: str, torrent_hash: str, file_ids: Sequence[int]) -> None:
        ids = set(file_ids)
        if ids and (t := self.find_torrent(downloader, torrent_hash)) is not None and t._files is not None:
            t._files = [
                TorrentFileEntry(
                    f.file_id,
                    f.raw_name,
                    f.canonical_rel_path,
                    f.mapped_path,
                    f.size,
                    False if f.file_id in ids else f.wanted,
                )
                for f in t._files
            ]
            self._reset_caches()

    def get_files(self, t: TorrentSnapshot) -> list[TorrentFileEntry]:
        if t._files is not None:
            return t._files
        svc = self.services.get(t.downloader)
        if svc is None or svc.instance is None:
            raise DownloaderQueryError(f"下载器「{t.downloader}」未连接，无法读取种子文件列表")
        try:
            raw_files = svc.instance.get_files(t.raw_hash or t.hash)
        except Exception as exc:  # noqa: BLE001
            raise DownloaderQueryError(f"下载器「{t.downloader}」读取种子文件失败") from exc
        if not raw_files:
            raise DownloaderQueryError(f"下载器「{t.downloader}」未返回种子文件列表")
        entries = []
        for item in raw_files:
            if not (rn := str(_field(item, "name") or "").strip()):
                continue
            flag = _field(item, "selected") if t.downloader_type == "transmission" else _field(item, "priority")
            wanted = True if flag is None else (bool(flag) if t.downloader_type == "transmission" else int(flag) > 0)
            rid = _field(item, "id", "index")
            fid = int(rid) if isinstance(rid, int) and not isinstance(rid, bool) else None
            rel = rn.replace("\\", "/").lstrip("/")
            full = (
                (PurePosixPath(t.raw_save_path.replace("\\", "/")) / rel).as_posix()
                if t.raw_save_path
                else rn.replace("\\", "/")
            )
            entries.append(
                TorrentFileEntry(
                    file_id=fid,
                    raw_name=rn,
                    canonical_rel_path=_canonical_rel(
                        t.downloader_type, t.name, t.raw_save_path, t.raw_content_path, rn
                    ),
                    mapped_path=map_downloader_return_path(full, downloader_name=t.downloader, service=svc),
                    size=max(0, int(_field(item, "size") or 0)),
                    wanted=wanted,
                )
            )
        if not entries:
            raise DownloaderQueryError(f"下载器「{t.downloader}」返回的种子文件列表为空")
        t._files = entries
        return entries


class DownloaderClient:
    """对接宿主 DownloaderHelper、ChainBase.remove_torrents 与 downloader_task_locks。"""

    def __init__(
        self,
        *,
        helper_factory: Callable[[], DownloaderHelper] = DownloaderHelper,
        remove_torrents_fn: Optional[Callable[..., bool]] = None,
        on_roots_observed: Optional[Callable[[str, Sequence[str]], None]] = None,
    ) -> None:
        self._helper_factory = helper_factory
        self._remove_torrents_fn = remove_torrents_fn
        self._on_roots_observed = on_roots_observed

    def _require_active(self, name: str, svc: Optional[ServiceInfo]) -> ServiceInfo:
        if svc is None or svc.instance is None:
            raise DownloaderQueryError(f"下载器「{name}」当前未连接")
        if svc.instance.is_inactive():
            try:
                svc.instance.reconnect()
            except Exception:  # noqa: BLE001
                pass
            if svc.instance.is_inactive():
                raise DownloaderQueryError(f"下载器「{name}」当前未连接")
        return svc

    def inspect_all(self, *, only_downloaders: Optional[frozenset[str]] = None) -> TorrentIndex:
        try:
            helper = self._helper_factory()
            all_cfgs, running = helper.get_configs(include_disabled=True), helper.get_services()
        except Exception as exc:  # noqa: BLE001
            raise DownloaderQueryError("暂时无法读取下载器配置") from exc
        enabled = {n: c for n, c in all_cfgs.items() if c.enabled}
        services, by_dl, unavail = {}, {}, {}
        for name in sorted(enabled):
            if only_downloaders is not None and name not in only_downloaders:
                continue
            try:
                svc = self._require_active(name, running.get(name))
                res = svc.instance.get_torrents()
                if not isinstance(res, tuple) or len(res) != 2 or res[1]:
                    raise DownloaderQueryError(f"下载器「{name}」查询任务出错")
                dt = str(svc.type or enabled[name].type or "").strip().lower()
                parsed = [s for it in (res[0] or ()) if (s := _parse_torrent(name, dt, svc, it)) is not None]
                services[name], by_dl[name] = svc, parsed
                if self._on_roots_observed:
                    self._on_roots_observed(name, [t.mapped_save_path for t in parsed if t.mapped_save_path])
            except DownloaderQueryError as exc:
                unavail[name] = str(exc)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 查询下载器「{name}」失败：{exc}")
                unavail[name] = f"下载器「{name}」暂时连不上"
        return TorrentIndex(
            enabled_configs=enabled,
            services=services,
            torrents_by_downloader=by_dl,
            unavailable_downloaders=unavail,
            disabled_downloaders=[n for n, c in all_cfgs.items() if not c.enabled],
        )

    def list_statuses(self) -> list[tuple[str, str, bool]]:
        helper = self._helper_factory()
        all_cfgs, running = helper.get_configs(include_disabled=True), helper.get_services()
        out = []
        for name, conf in all_cfgs.items():
            if not conf.enabled:
                continue
            svc = running.get(name)
            dt = str((svc.type if svc else None) or conf.type or "").strip().lower()
            online = False
            if svc is not None and svc.instance is not None:
                try:
                    online = bool(svc.instance.transfer_info())
                except Exception:  # noqa: BLE001
                    online = False
            out.append((name, dt, online))
        return out

    def _get_client(self, downloader: str) -> tuple[Any, str]:
        svc = self._require_active(downloader, self._helper_factory().get_service(name=downloader))
        return svc.instance, str(svc.type or (svc.config.type if svc.config else "") or "").strip().lower()

    def torrent_exists(self, downloader: str, torrent_hash: str) -> Optional[bool]:
        try:
            client, _ = self._get_client(downloader)
            res = client.get_torrents(ids=torrent_hash)
            return None if (not isinstance(res, tuple) or len(res) != 2 or res[1]) else bool(res[0])
        except Exception:  # noqa: BLE001
            return None

    def set_files_unwanted(self, downloader: str, torrent_hash: str, file_ids: Sequence[int]) -> bool:
        if not (ids := list(dict.fromkeys(int(fid) for fid in file_ids))):
            return True
        client, dt = self._get_client(downloader)
        if not supports_unwanted_files(dt):
            return False
        try:
            with downloader_task_locks.hold([torrent_hash]):
                return bool(
                    client.set_unwanted_files(tid=torrent_hash, file_ids=ids)
                    if dt == "transmission"
                    else client.set_files(torrent_hash=torrent_hash, file_ids=ids, priority=0)
                )
        except Exception as exc:  # noqa: BLE001
            raise DownloaderQueryError(f"下载器「{downloader}」设置文件不下载失败") from exc

    def remove_torrent_keep_data(self, downloader: str, torrent_hash: str) -> bool:
        if self._remove_torrents_fn is not None:
            try:
                return bool(self._remove_torrents_fn(hashs=torrent_hash, delete_file=False, downloader=downloader))
            except Exception as exc:  # noqa: BLE001
                raise DownloaderQueryError(f"从下载器「{downloader}」移除种子失败") from exc
        client, _ = self._get_client(downloader)
        try:
            with downloader_task_locks.hold([torrent_hash]):
                return bool(client.delete_torrents(delete_file=False, ids=torrent_hash))
        except Exception as exc:  # noqa: BLE001
            raise DownloaderQueryError(f"从下载器「{downloader}」移除种子失败") from exc
