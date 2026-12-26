"""
下载器只读巡检、宿主路径换算与不删数据移除封装。

直接读取已启用下载器并核对错误标志，仅使用宿主下载器模块的 normalize_return_path
换算路径；单台离线记入 unavailable_downloaders，移除种子强制 delete_file=False。
"""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Optional

from app.schemas.file import FileURI
from app.schemas.system import DownloaderConf, ServiceInfo
from app.sdk.logging import logger
from app.sdk.services import DownloaderHelper

from .client import normalize_posix_path


class DownloaderQueryError(RuntimeError):
    """下载器未连接、路径换算异常或查询返回错误标志时抛出。"""


@dataclass(frozen=True, slots=True)
class TorrentFileEntry:
    file_id: Optional[int]
    raw_name: str
    canonical_rel_path: str
    mapped_path: str  # 仅本地绝对路径非空；远程存储为空串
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
    mapped_save_path: str  # 仅本地绝对路径非空；远程存储为空串
    mapped_content_path: str
    tags: tuple[str, ...]
    is_never_completed: bool
    seeding_seconds: Optional[float] = None
    completed_at: Optional[float] = None
    is_downloading: bool = False
    _files: Optional[list[TorrentFileEntry]] = field(default=None, repr=False)


_QB_DOWNLOADING_STATES = frozenset({
    "downloading", "metadl", "forceddl", "queueddl", "stalleddl", "allocating",
    "checkingdl", "checkingup", "checkingresumedata",
})
_TR_DOWNLOADING_STATES = frozenset({"downloading", "download pending", "checking", "check pending"})


def effective_seeding_seconds(torrent: TorrentSnapshot, *, now: float) -> Optional[float]:
    """优先取下载器自记做种时长，取不到时用完成时间推算（Transmission），仍取不到返回 None。"""
    if torrent.seeding_seconds is not None and torrent.seeding_seconds >= 0:
        return float(torrent.seeding_seconds)
    if torrent.completed_at is not None and torrent.completed_at > 0 and now >= torrent.completed_at:
        return float(now - torrent.completed_at)
    return None


def _to_timestamp(val: Any) -> Optional[float]:
    if isinstance(val, datetime):
        ts = val.timestamp()
        return ts if ts > 0 else None
    if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
        return float(val)
    return None


def _to_nonneg_float(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and val >= 0:
        return float(val)
    return None


def _field(obj: Any, *names: str) -> Any:
    if isinstance(obj, Mapping):
        return next((obj[n] for n in names if n in obj and obj[n] is not None), None)
    for n in names:
        try:
            if (val := getattr(obj, n)) is not None:
                return val
        except (AttributeError, KeyError):
            continue
    return None


def _tr_field(raw: Any, *names: str) -> Any:
    if (val := _field(raw, *names)) is not None:
        return val
    fields = _field(raw, "fields")
    return _field(fields, *names) if isinstance(fields, Mapping) else None


def _lstat_reg(path: str) -> Optional[os.stat_result]:
    try:
        st = os.lstat(path)
        return st if stat.S_ISREG(st.st_mode) else None
    except OSError:
        return None


def _split_tags(raw: Any) -> tuple[str, ...]:
    if raw is None:
        return ()
    return tuple(s for x in (raw if isinstance(raw, (list, tuple, set)) else str(raw).split(",")) if (s := str(x).strip()))


def map_downloader_return_path(raw_path: str, *, downloader_name: str, service: ServiceInfo) -> str:
    """仅复用宿主 normalize_return_path，本地路径返回规范绝对路径，远程返回空串。"""
    if not (cleaned := (raw_path or "").strip()):
        return ""
    if service.module is None:
        raise DownloaderQueryError(f"下载器「{downloader_name}」缺少路径换算能力，请检查下载器配置")
    try:
        mapped = str(service.module.normalize_return_path(Path(cleaned), downloader_name))
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"Cirvel 换算下载器「{downloader_name}」路径失败：{exc}")
        raise DownloaderQueryError(f"下载器「{downloader_name}」路径换算失败，请检查路径映射配置") from exc
    storage, pure = FileURI.split_uri(mapped)
    norm = normalize_posix_path(pure) if storage == "local" else ""
    return norm if norm.startswith("/") else ""


def torrent_rmdir_stop_dir(torrent: TorrentSnapshot) -> str:
    """qB/TR 止于保存目录；rTorrent 多文件保存目录即任务目录，止于上一级。"""
    save_dir = normalize_posix_path(torrent.mapped_save_path)
    if save_dir and torrent.downloader_type == "rtorrent" and save_dir == normalize_posix_path(torrent.mapped_content_path):
        if (parent := PurePosixPath(save_dir).parent.as_posix()) and parent != "/":
            return parent
    return save_dir


def _canonical_rel_path(dl_type: str, t_name: str, raw_save: str, raw_content: str, raw_file: str) -> str:
    rel = (raw_file or "").strip().replace("\\", "/").lstrip("/")
    if rel and dl_type == "rtorrent" and t_name and raw_save and normalize_posix_path(raw_save) == normalize_posix_path(raw_content):
        top = t_name.strip().replace("\\", "/").strip("/")
        if top and rel != top and not rel.startswith(f"{top}/"):
            return f"{top}/{rel}"
    return rel


def _parse_torrent(name: str, dl_type: str, service: ServiceInfo, raw: Any) -> Optional[TorrentSnapshot]:
    seeding_seconds: Optional[float] = None
    completed_at: Optional[float] = None
    is_downloading = False
    if dl_type == "transmission":
        raw_hash = str(_tr_field(raw, "hashString", "hash_string", "hash") or "").strip()
        total_size = max(0, int(_tr_field(raw, "total_size", "totalSize") or 0))
        raw_save, raw_content = str(_tr_field(raw, "download_dir", "downloadDir") or ""), ""
        completed_at = _to_timestamp(_tr_field(raw, "done_date", "doneDate"))
        has_done_time = completed_at is not None
        seeding_seconds = _to_nonneg_float(_tr_field(raw, "seconds_seeding", "secondsSeeding"))
        left_val, pct_val = _tr_field(raw, "left_until_done", "leftUntilDone"), _tr_field(raw, "percent_done", "percentDone")
        has_remaining = (int(left_val) > 0) if left_val is not None else (float(pct_val) < 1.0 if pct_val is not None else False)
        status_str = str(_tr_field(raw, "status") or "").strip().lower()
        err_code = int(_tr_field(raw, "error") or 0)
        is_downloading = has_remaining or status_str in _TR_DOWNLOADING_STATES or err_code == 3
        tags = _split_tags(_tr_field(raw, "labels"))
    elif dl_type in {"qbittorrent", "rtorrent"}:
        raw_hash = str(_field(raw, "hash") or "").strip()
        total_size = max(0, int(_field(raw, "total_size", "size") or 0))
        raw_save, raw_content = str(_field(raw, "save_path") or ""), str(_field(raw, "content_path") or "")
        if dl_type == "qbittorrent":
            completed_at = _to_timestamp(_field(raw, "completion_on"))
            has_done_time = completed_at is not None
            seeding_seconds = _to_nonneg_float(_field(raw, "seeding_time"))
            left_val, pct_val = _field(raw, "amount_left"), _field(raw, "progress")
            has_remaining = (int(left_val) > 0) if left_val is not None else (float(pct_val) < 1.0 if pct_val is not None else False)
            state_str = str(_field(raw, "state") or "").strip().lower()
            is_downloading = has_remaining or state_str in _QB_DOWNLOADING_STATES
        else:
            has_done_time = False
            comp_flag = _field(raw, "complete")
            has_remaining = (str(comp_flag) == "0") if comp_flag is not None else (int(_field(raw, "completed") or 0) < total_size)
            is_downloading = has_remaining
        tags = _split_tags(_field(raw, "tags"))
    else:
        raise DownloaderQueryError(f"下载器「{name}」类型「{dl_type}」暂不支持联动清理")

    # 跳过无效哈希与尚未拉取元数据的 0 字节磁力任务。
    if not (thash := raw_hash.lower()) or total_size <= 0:
        return None
    never_done = (not has_done_time) and has_remaining
    t_name = str(_field(raw, "name") or "")
    if not raw_content and raw_save and t_name:
        raw_content = (PurePosixPath(raw_save.replace("\\", "/")) / t_name).as_posix()
    return TorrentSnapshot(
        name, dl_type, thash, raw_hash, t_name, total_size, raw_save, raw_content,
        map_downloader_return_path(raw_save, downloader_name=name, service=service),
        map_downloader_return_path(raw_content, downloader_name=name, service=service),
        tags, never_done, seeding_seconds, completed_at, is_downloading,
    )


class DownloaderInventory:
    """单次巡检中全部已启用下载器的只读视图、索引缓存与按需文件清单缓存。"""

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
        self._save_fallback: Optional[dict[str, list[TorrentSnapshot]]] = None
        self._save_devs: dict[str, Optional[int]] = {}
        self._hl_by_dev: dict[int, dict[tuple[int, int], list[tuple[TorrentSnapshot, TorrentFileEntry]]]] = {}
        self._hl_pending: dict[int, list[TorrentSnapshot]] = {}
        self._hl_singles: dict[int, dict[tuple[int, int], list[TorrentSnapshot]]] = {}

    def _reset_caches(self) -> None:
        self._by_size = self._by_content = self._save_fallback = None
        self._hl_by_dev.clear()
        self._hl_pending.clear()
        self._hl_singles.clear()

    def check_record_downloader(self, rec_dl: Optional[str], *, block_disabled: bool = False) -> tuple[Optional[str], list[str]]:
        """核对整理记录所属下载器可用性，返回 (阻断原因, 其他离线下载器名列表)。"""
        if rec_dl:
            if block_disabled and rec_dl in self.disabled_downloaders:
                return f"下载器「{rec_dl}」已停用，暂时无法确认种子状态，请重新启用或移除配置后再试", []
            if rec_dl in self.enabled_configs and rec_dl in self.unavailable_downloaders:
                return self.unavailable_downloaders[rec_dl], []
            return None, sorted(d for d in self.unavailable_downloaders if d != rec_dl)
        if self.enabled_configs and len(self.unavailable_downloaders) == len(self.enabled_configs):
            return "已启用的下载器当前都连不上，恢复后会自动继续，请检查下载器状态", []
        return None, sorted(self.unavailable_downloaders)

    def _ensure_indexes(self) -> None:
        if self._by_size is not None:
            return
        by_size: dict[int, list[TorrentSnapshot]] = {}
        by_content: dict[str, list[TorrentSnapshot]] = {}
        save_fallback: dict[str, list[TorrentSnapshot]] = {}
        for items in self.torrents_by_downloader.values():
            for t in items:
                by_size.setdefault(t.total_size, []).append(t)
                cp, sp = t.mapped_content_path, t.mapped_save_path
                if cp:
                    by_content.setdefault(cp, []).append(t)
                if sp and (not cp or cp == sp or not os.path.exists(cp)):
                    save_fallback.setdefault(sp, []).append(t)
        self._by_size, self._by_content, self._save_fallback = by_size, by_content, save_fallback

    def _save_dir_dev(self, save_dir: str) -> Optional[int]:
        if save_dir not in self._save_devs:
            try:
                st = os.stat(save_dir)
                self._save_devs[save_dir] = st.st_dev if stat.S_ISDIR(st.st_mode) else None
            except OSError:
                self._save_devs[save_dir] = None
        return self._save_devs[save_dir]

    def by_total_size(self, total_size: int) -> list[TorrentSnapshot]:
        self._ensure_indexes()
        return list((self._by_size or {}).get(total_size, ()))

    def candidates_for_paths(self, paths: Sequence[str]) -> list[TorrentSnapshot]:
        self._ensure_indexes()
        if not (norm_paths := [p for raw in paths if (p := normalize_posix_path(raw))]):
            return []
        by_content, save_fb = self._by_content or {}, self._save_fallback or {}
        seen: set[tuple[str, str]] = set()
        hits: list[TorrentSnapshot] = []

        def add_all(torrents: Sequence[TorrentSnapshot]) -> None:
            for t in torrents:
                if (k := (t.downloader, t.hash)) not in seen:
                    seen.add(k)
                    hits.append(t)

        # 按路径及上级目录 O(depth) 命中 content_path 索引，仅对无有效独立 content_path 的种子查 save_fallback。
        for p in norm_paths:
            cur = PurePosixPath(p)
            while True:
                if (c_hits := by_content.get(cs := cur.as_posix())):
                    add_all(c_hits)
                if cur.parent == cur:
                    break
                cur = cur.parent
            prefix = "/" if p == "/" else p + "/"
            for cp, torrents in by_content.items():
                if cp.startswith(prefix):
                    add_all(torrents)
        for save_dir, torrents in save_fb.items():
            prefix = "/" if save_dir == "/" else save_dir + "/"
            if any(p == save_dir or p.startswith(prefix) for p in norm_paths):
                add_all(torrents)
        return hits

    def find_hardlink_matches(self, *, file_size: int, file_dev: int, file_ino: int) -> list[tuple[TorrentSnapshot, TorrentFileEntry]]:
        """按设备一次性建立 (dev, ino) 索引：单文件种子先用 content_path 懒过滤，多文件种子每批只建一次。"""
        if file_dev not in self._hl_by_dev:
            self._hl_by_dev[file_dev], self._hl_singles[file_dev], pending = {}, {}, []
            for items in self.torrents_by_downloader.values():
                for t in items:
                    if not t.mapped_save_path or self._save_dir_dev(t.mapped_save_path) != file_dev:
                        continue
                    if t.mapped_content_path and t.mapped_content_path != t.mapped_save_path and (cst := _lstat_reg(t.mapped_content_path)):
                        self._hl_singles[file_dev].setdefault((cst.st_dev, cst.st_ino), []).append(t)
                    else:
                        pending.append(t)
            self._hl_pending[file_dev] = pending

        idx, still_pending = self._hl_by_dev[file_dev], []
        for t in self._hl_pending[file_dev]:
            if t.total_size < file_size:
                still_pending.append(t)
                continue
            for f in self.get_files(t):
                if f.wanted and f.mapped_path and (fst := _lstat_reg(f.mapped_path)):
                    idx.setdefault((fst.st_dev, fst.st_ino), []).append((t, f))
        self._hl_pending[file_dev] = still_pending

        hits = list(idx.get((file_dev, file_ino), ()))
        for t in self._hl_singles[file_dev].get((file_dev, file_ino), ()):
            if t.total_size >= file_size:
                hits.extend(
                    (t, f) for f in self.get_files(t)
                    if f.wanted and f.mapped_path and (fst := _lstat_reg(f.mapped_path)) and (fst.st_dev, fst.st_ino) == (file_dev, file_ino)
                )
        return hits

    def find_torrent(self, downloader: str, torrent_hash: str) -> Optional[TorrentSnapshot]:
        target = torrent_hash.strip().lower()
        return next((t for t in self.torrents_by_downloader.get(downloader, ()) if t.hash == target), None)

    def mark_removed(self, downloader: str, torrent_hash: str) -> None:
        target = torrent_hash.strip().lower()
        if (items := self.torrents_by_downloader.get(downloader)) is not None:
            self.torrents_by_downloader[downloader] = [t for t in items if t.hash != target]
            self._reset_caches()

    def mark_files_unwanted(self, downloader: str, torrent_hash: str, file_ids: Sequence[int]) -> None:
        id_set = set(file_ids)
        if id_set and (t := self.find_torrent(downloader, torrent_hash)) is not None and t._files is not None:
            t._files = [TorrentFileEntry(f.file_id, f.raw_name, f.canonical_rel_path, f.mapped_path, f.size, False if f.file_id in id_set else f.wanted) for f in t._files]
            self._reset_caches()

    def get_files(self, torrent: TorrentSnapshot) -> list[TorrentFileEntry]:
        if torrent._files is not None:
            return torrent._files
        service = self.services.get(torrent.downloader)
        if service is None or service.instance is None:
            raise DownloaderQueryError(f"下载器「{torrent.downloader}」未连接，无法读取种子文件列表")
        try:
            raw_files = service.instance.get_files(torrent.raw_hash or torrent.hash)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 读取下载器「{torrent.downloader}」文件清单失败：{exc}")
            raise DownloaderQueryError(f"下载器「{torrent.downloader}」读取种子文件失败，恢复后会自动继续") from exc
        if not raw_files:
            raise DownloaderQueryError(f"下载器「{torrent.downloader}」未返回种子文件列表，请检查下载器连接")
        entries: list[TorrentFileEntry] = []
        for item in raw_files:
            if not (raw_name := str(_field(item, "name") or "").strip()):
                continue
            size = max(0, int(_field(item, "size") or 0))
            flag = _field(item, "selected") if torrent.downloader_type == "transmission" else _field(item, "priority")
            wanted = True if flag is None else (bool(flag) if torrent.downloader_type == "transmission" else int(flag) > 0)
            raw_id = _field(item, "id", "index")
            fid = int(raw_id) if isinstance(raw_id, int) and not isinstance(raw_id, bool) else None
            rel = raw_name.replace("\\", "/").lstrip("/")
            full_raw = (PurePosixPath(torrent.raw_save_path.replace("\\", "/")) / rel).as_posix() if torrent.raw_save_path else raw_name.replace("\\", "/")
            entries.append(TorrentFileEntry(
                fid, raw_name, _canonical_rel_path(torrent.downloader_type, torrent.name, torrent.raw_save_path, torrent.raw_content_path, raw_name),
                map_downloader_return_path(full_raw, downloader_name=torrent.downloader, service=service), size, wanted,
            ))
        if not entries:
            raise DownloaderQueryError(f"下载器「{torrent.downloader}」返回的种子文件列表为空，请检查下载器状态")
        torrent._files = entries
        return entries


class DownloaderBridge:
    """对接宿主 DownloaderHelper，封装全量巡检、取消勾选与不删数据移除。"""

    def __init__(self, *, helper_factory: Callable[[], DownloaderHelper] = DownloaderHelper) -> None:
        self._helper_factory = helper_factory

    def _require_active(self, name: str, service: Optional[ServiceInfo]) -> ServiceInfo:
        if service is None or service.instance is None:
            raise DownloaderQueryError(f"下载器「{name}」当前未连接，请检查下载器是否在线")
        if service.instance.is_inactive():
            try:
                service.instance.reconnect()
            except Exception:  # noqa: BLE001
                pass
            if service.instance.is_inactive():
                raise DownloaderQueryError(f"下载器「{name}」当前未连接，请检查下载器是否在线")
        return service

    def make_batch_loader(
        self,
        *,
        wrap_error: Optional[Callable[[DownloaderQueryError], Exception]] = None,
    ) -> tuple[Callable[[], DownloaderInventory], Callable[[], Optional[DownloaderInventory]]]:
        """单批处理内懒加载并复用一次 inspect_all 快照。"""
        box: list[Optional[DownloaderInventory]] = [None]
        err: list[Optional[Exception]] = [None]

        def load() -> DownloaderInventory:
            if err[0] is not None:
                raise err[0]
            if box[0] is None:
                try:
                    box[0] = self.inspect_all()
                except DownloaderQueryError as exc:
                    err[0] = wrap_error(exc) if wrap_error is not None else exc
                    raise err[0] from exc
            return box[0]

        return load, lambda: box[0]

    def inspect_all(self) -> DownloaderInventory:
        """查询全部已启用下载器；单台离线记入 unavailable_downloaders，停用配置记入 disabled_downloaders。"""
        try:
            helper = self._helper_factory()
            all_configs = helper.get_configs(include_disabled=True)
            running_services = helper.get_services()
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 读取下载器配置失败：{exc}")
            raise DownloaderQueryError("暂时无法读取下载器配置，恢复后会自动继续") from exc

        enabled_configs = {n: c for n, c in all_configs.items() if c.enabled}
        disabled_names = [n for n, c in all_configs.items() if not c.enabled]
        services: dict[str, ServiceInfo] = {}
        torrents_by_dl: dict[str, list[TorrentSnapshot]] = {}
        unavailable: dict[str, str] = {}
        for name in sorted(enabled_configs):
            try:
                service = self._require_active(name, running_services.get(name))
                raw_res = service.instance.get_torrents()
                if not isinstance(raw_res, tuple) or len(raw_res) != 2 or raw_res[1]:
                    raise DownloaderQueryError(f"下载器「{name}」查询任务出错，请检查下载器是否在线")
                dl_type = str(service.type or enabled_configs[name].type or "").strip().lower()
                parsed = [s for it in (raw_res[0] or ()) if (s := _parse_torrent(name, dl_type, service, it)) is not None]
                services[name], torrents_by_dl[name] = service, parsed
            except DownloaderQueryError as exc:
                unavailable[name] = str(exc)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"Cirvel 查询下载器「{name}」失败：{exc}")
                unavailable[name] = f"下载器「{name}」暂时连不上或查询出错，请检查下载器是否在线"
        return DownloaderInventory(
            enabled_configs=enabled_configs, services=services, torrents_by_downloader=torrents_by_dl,
            unavailable_downloaders=unavailable, disabled_downloaders=disabled_names,
        )

    def list_statuses(self) -> list[tuple[str, str, bool]]:
        """读取已启用下载器的在线状态；仅查询 transfer_info，不拉种子列表也不主动重连。"""
        helper = self._helper_factory()
        all_configs = helper.get_configs(include_disabled=True)
        running_services = helper.get_services()
        statuses: list[tuple[str, str, bool]] = []
        for name, conf in all_configs.items():
            if not conf.enabled:
                continue
            service = running_services.get(name)
            dl_type = str((service.type if service else None) or conf.type or "").strip().lower()
            online = False
            if service is not None and service.instance is not None:
                try:
                    online = bool(service.instance.transfer_info())
                except Exception:  # noqa: BLE001
                    online = False
            statuses.append((name, dl_type, online))
        return statuses

    def _get_client(self, downloader: str) -> tuple[Any, str]:
        try:
            service = self._require_active(downloader, self._helper_factory().get_service(name=downloader))
        except DownloaderQueryError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 获取下载器「{downloader}」连接失败：{exc}")
            raise DownloaderQueryError(f"下载器「{downloader}」暂时连不上，恢复后会自动继续") from exc
        return service.instance, str(service.type or (service.config.type if service.config else "") or "").strip().lower()

    def torrent_exists(self, downloader: str, torrent_hash: str) -> Optional[bool]:
        """核对种子是否仍在下载器中；连不上或查询出错返回 None。"""
        try:
            client, _ = self._get_client(downloader)
            raw_res = client.get_torrents(ids=torrent_hash)
            if not isinstance(raw_res, tuple) or len(raw_res) != 2 or raw_res[1]:
                return None
            return bool(raw_res[0])
        except Exception:  # noqa: BLE001
            return None

    def set_files_unwanted(self, downloader: str, torrent_hash: str, file_ids: Sequence[int]) -> bool:
        if not (ids := list(dict.fromkeys(int(fid) for fid in file_ids))):
            return True
        client, dl_type = self._get_client(downloader)
        try:
            if dl_type == "transmission":
                return bool(client.set_unwanted_files(tid=torrent_hash, file_ids=ids))
            if dl_type in {"qbittorrent", "rtorrent"}:
                return bool(client.set_files(torrent_hash=torrent_hash, file_ids=ids, priority=0))
            raise DownloaderQueryError(f"下载器「{downloader}」暂不支持设置文件不下载")
        except DownloaderQueryError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 设置下载器「{downloader}」文件不下载失败：{exc}")
            raise DownloaderQueryError(f"下载器「{downloader}」设置文件不下载失败，稍后会自动重试") from exc

    def remove_torrent_keep_data(self, downloader: str, torrent_hash: str) -> bool:
        client, _ = self._get_client(downloader)
        try:
            return bool(client.delete_torrents(delete_file=False, ids=torrent_hash))
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 移除下载器「{downloader}」种子失败：{exc}")
            raise DownloaderQueryError(f"从下载器「{downloader}」移除种子失败，稍后会自动重试") from exc
