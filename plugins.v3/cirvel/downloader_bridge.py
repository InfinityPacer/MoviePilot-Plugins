"""
下载器只读巡检与安全移除封装。

绕开宿主统一 list_torrents 丢弃错误标志与默认按系统标签过滤的问题，直接向全部已启用下载器
客户端读取全量任务并严格核对客户端错误标志。按宿主 path_mapping 换算路径，移除任务时
始终强制 delete_file=False，绝不让下载器连带删数据。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Optional

from app.schemas.file import FileURI
from app.schemas.system import DownloaderConf, ServiceInfo
from app.sdk.logging import logger
from app.sdk.services import DownloaderHelper

from .client import normalize_posix_path

_QB_DOWNLOADING_STATES = frozenset(
    {
        "allocating",
        "checkingdl",
        "checkingresumedata",
        "downloading",
        "forceddl",
        "metadl",
        "moving",
        "pauseddl",
        "queueddl",
        "stalleddl",
        "stoppeddl",
    }
)
_QB_MISSING_OR_ERROR_STATES = frozenset({"missingfiles", "error"})
_TR_DOWNLOADING_STATES = frozenset({"check pending", "checking", "download pending", "downloading"})
_TR_LOCAL_ERROR = 3


class DownloaderQueryError(RuntimeError):
    """下载器未连接、已初始化失败或查询返回错误标志时抛出，绝不当成没有种子。"""


class DownloaderDisabledError(DownloaderQueryError):
    """整理记录对应的下载器已被用户停用时抛出。"""


@dataclass(frozen=True, slots=True)
class TorrentFileEntry:
    """单个种子内文件条目的统一快照。"""

    file_id: Optional[int]
    raw_name: str
    canonical_rel_path: str
    mapped_path: str
    is_local: bool
    size: int
    wanted: bool


@dataclass(slots=True)
class TorrentSnapshot:
    """单个下载器任务的只读快照，文件列表按需查询并缓存于本轮巡检中。"""

    downloader: str
    downloader_type: str
    hash: str
    name: str
    total_size: int
    raw_save_path: str
    raw_content_path: str
    mapped_save_path: str
    save_path_is_local: bool
    mapped_content_path: str
    content_path_is_local: bool
    tags: tuple[str, ...]
    is_downloading: bool
    raw_hash: str = ""
    seeding_time_seconds: Optional[int] = None
    _files: Optional[list[TorrentFileEntry]] = field(default=None, repr=False)


def _split_csv_tags(raw: Any) -> tuple[str, ...]:
    if raw is None:
        return ()
    if isinstance(raw, (list, tuple, set)):
        return tuple(str(item).strip() for item in raw if str(item).strip())
    return tuple(item.strip() for item in str(raw).split(",") if item.strip())


def _replace_path_prefix(path_str: str, source_prefix: str, target_prefix: str) -> Optional[str]:
    norm_path = normalize_posix_path(path_str)
    src_storage, src_raw = FileURI.split_uri(source_prefix)
    tgt_storage, tgt_raw = FileURI.split_uri(target_prefix)
    norm_src = normalize_posix_path(src_raw)
    if not norm_path or not norm_src:
        return None
    if src_storage != "local":
        # 反向映射的源是下载器路径，不应带远端前缀；按原样比较前缀。
        norm_src = normalize_posix_path(source_prefix)
    p = PurePosixPath(norm_path)
    s = PurePosixPath(norm_src)
    if not p.is_relative_to(s):
        return None
    rel = p.relative_to(s)
    norm_tgt = normalize_posix_path(tgt_raw)
    joined = (PurePosixPath(norm_tgt) / rel).as_posix() if rel.parts else norm_tgt
    return joined if tgt_storage == "local" else f"{tgt_storage}:{joined}"


def map_downloader_return_path(
    raw_path: str,
    *,
    downloader_name: str,
    service: Optional[ServiceInfo],
    config: Optional[DownloaderConf],
) -> tuple[str, bool]:
    """
    复用宿主下载器模块的 normalize_return_path 换算路径，并返回是否为 MoviePilot 可见的本地路径。
    """
    cleaned = (raw_path or "").strip()
    if not cleaned:
        return "", False
    mapped: Optional[str] = None
    module = service.module if service is not None else None
    normalize_fn = getattr(module, "normalize_return_path", None) if module is not None else None
    if callable(normalize_fn):
        try:
            mapped = str(normalize_fn(Path(cleaned), downloader_name))
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 换算下载器「{downloader_name}」路径失败：{exc}")
            mapped = None
    if mapped is None:
        mapped = cleaned.replace("\\", "/")
        if config and config.path_mapping:
            for storage_path, download_path in config.path_mapping:
                replaced = _replace_path_prefix(mapped, download_path, storage_path)
                if replaced is not None:
                    mapped = replaced
                    break
        mapped = mapped.removeprefix("local:")

    storage, pure_path = FileURI.split_uri(mapped)
    if storage != "local":
        return mapped, False
    norm = normalize_posix_path(pure_path)
    return norm, bool(norm and norm.startswith("/"))


def torrent_rmdir_stop_dir(torrent: TorrentSnapshot) -> str:
    """
    计算种子移除后清理空文件夹的停止边界。

    qBittorrent 与 Transmission 止于保存目录本身；rTorrent 多文件任务的保存目录就是任务目录，
    需退到其上一级目录作为停止边界，确保空任务目录能被清掉而上级目录不被删。
    """
    save_dir = normalize_posix_path(torrent.mapped_save_path)
    if not save_dir:
        return ""
    if torrent.downloader_type == "rtorrent":
        content_dir = normalize_posix_path(torrent.mapped_content_path)
        if content_dir and save_dir == content_dir:
            parent = PurePosixPath(save_dir).parent.as_posix()
            if parent and parent != "/":
                return parent
    return save_dir


def _canonical_rel_path(
    downloader_type: str,
    torrent_name: str,
    raw_save_path: str,
    raw_content_path: str,
    raw_file_name: str,
) -> str:
    """
    把三个下载器的任务内文件相对路径统一到「单文件为文件名，多文件带顶层任务目录」口径。

    qBittorrent 与 Transmission 的多文件任务默认带顶层目录；rTorrent 多文件任务的 save_path
    本身就是任务目录，f.path 不含顶层目录，需要补齐顶层目录以便跨下载器比对。
    """
    rel = (raw_file_name or "").strip().replace("\\", "/").lstrip("/")
    if not rel:
        return ""
    if downloader_type == "rtorrent" and torrent_name:
        norm_save = normalize_posix_path(raw_save_path)
        norm_content = normalize_posix_path(raw_content_path)
        # rTorrent 多文件任务的 d.directory 与 d.base_path 相同且末尾即任务目录名。
        if norm_save and norm_content and norm_save == norm_content:
            top = torrent_name.strip().replace("\\", "/").strip("/")
            if top and not rel.startswith(f"{top}/") and rel != top:
                return f"{top}/{rel}"
    return rel


def _extract_attr_or_key(obj: Any, *names: str) -> Any:
    if isinstance(obj, dict):
        for name in names:
            if name in obj and obj[name] is not None:
                return obj[name]
        return None
    for name in names:
        try:
            value = getattr(obj, name)
        except (AttributeError, KeyError):
            continue
        if value is not None:
            return value
    return None


def _is_positive_completion_value(value: Any) -> bool:
    """判断下载器历史完成时间（Unix 秒数或 datetime）是否表明任务曾经下完过。"""
    if isinstance(value, datetime):
        return value.timestamp() > 0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value > 0
    return False


def _parse_qb_torrent(
    downloader_name: str,
    service: ServiceInfo,
    config: DownloaderConf,
    raw: Any,
) -> Optional[TorrentSnapshot]:
    raw_hash = str(_extract_attr_or_key(raw, "hash") or "").strip()
    thash = raw_hash.lower()
    if not thash:
        return None
    name = str(_extract_attr_or_key(raw, "name") or "")
    total_size_raw = _extract_attr_or_key(raw, "total_size", "size")
    total_size = max(0, int(total_size_raw or 0))
    raw_save = str(_extract_attr_or_key(raw, "save_path") or "")
    raw_content = str(_extract_attr_or_key(raw, "content_path") or "")
    if not raw_content and raw_save and name:
        raw_content = (PurePosixPath(raw_save.replace("\\", "/")) / name).as_posix()

    mapped_save, save_local = map_downloader_return_path(
        raw_save, downloader_name=downloader_name, service=service, config=config
    )
    mapped_content, content_local = map_downloader_return_path(
        raw_content, downloader_name=downloader_name, service=service, config=config
    )

    # qBittorrent 的 completion_on 在删集、手动校验与重启后仍保留；大于 0 表示曾经下完过，不算下载中。
    ever_completed = _is_positive_completion_value(_extract_attr_or_key(raw, "completion_on"))
    if ever_completed:
        is_downloading = False
    else:
        state = str(_extract_attr_or_key(raw, "state") or "").strip().lower()
        amount_left = _extract_attr_or_key(raw, "amount_left")
        progress = _extract_attr_or_key(raw, "progress")
        is_downloading = state in _QB_DOWNLOADING_STATES
        if not is_downloading and state not in _QB_MISSING_OR_ERROR_STATES:
            if amount_left is not None and int(amount_left) > 0:
                is_downloading = True
            elif progress is not None and float(progress) < 1.0:
                is_downloading = True

    seeding_raw = _extract_attr_or_key(raw, "seeding_time")
    seeding_seconds = int(seeding_raw) if isinstance(seeding_raw, (int, float)) and seeding_raw >= 0 else None
    return TorrentSnapshot(
        downloader=downloader_name,
        downloader_type="qbittorrent",
        hash=thash,
        raw_hash=raw_hash,
        name=name,
        total_size=total_size,
        raw_save_path=raw_save,
        raw_content_path=raw_content,
        mapped_save_path=mapped_save,
        save_path_is_local=save_local,
        mapped_content_path=mapped_content,
        content_path_is_local=content_local,
        tags=_split_csv_tags(_extract_attr_or_key(raw, "tags")),
        is_downloading=is_downloading,
        seeding_time_seconds=seeding_seconds,
    )


def _parse_tr_torrent(
    downloader_name: str,
    service: ServiceInfo,
    config: DownloaderConf,
    raw: Any,
) -> Optional[TorrentSnapshot]:
    raw_hash = str(_extract_attr_or_key(raw, "hashString", "hash_string", "hash") or "").strip()
    thash = raw_hash.lower()
    if not thash:
        return None
    name = str(_extract_attr_or_key(raw, "name") or "")
    total_size_raw = _extract_attr_or_key(raw, "total_size", "totalSize")
    total_size = max(0, int(total_size_raw or 0))
    raw_save = str(_extract_attr_or_key(raw, "download_dir", "downloadDir") or "")
    raw_content = (
        (PurePosixPath(raw_save.replace("\\", "/")) / name).as_posix() if raw_save and name else ""
    )

    mapped_save, save_local = map_downloader_return_path(
        raw_save, downloader_name=downloader_name, service=service, config=config
    )
    mapped_content, content_local = map_downloader_return_path(
        raw_content, downloader_name=downloader_name, service=service, config=config
    )

    # Transmission 的 doneDate（transmission_rpc.Torrent.done_date）在删集、手动校验与重启后仍保留。
    raw_done = _extract_attr_or_key(raw, "done_date", "doneDate")
    if raw_done is None:
        raw_fields = getattr(raw, "fields", None)
        if isinstance(raw_fields, Mapping):
            raw_done = raw_fields.get("doneDate")
    ever_completed = _is_positive_completion_value(raw_done)
    if ever_completed:
        is_downloading = False
    else:
        status = str(_extract_attr_or_key(raw, "status") or "").strip().lower()
        tr_error = int(_extract_attr_or_key(raw, "error") or 0)
        left_until_done = _extract_attr_or_key(raw, "left_until_done", "leftUntilDone")
        percent_done = _extract_attr_or_key(raw, "percent_done", "percentDone")
        is_downloading = status in _TR_DOWNLOADING_STATES
        if not is_downloading and tr_error != _TR_LOCAL_ERROR:
            if left_until_done is not None and int(left_until_done) > 0:
                is_downloading = True
            elif percent_done is not None and float(percent_done) < 1.0:
                is_downloading = True

    seeding_raw = _extract_attr_or_key(raw, "seconds_seeding", "secondsSeeding")
    seeding_seconds = int(seeding_raw) if isinstance(seeding_raw, (int, float)) and seeding_raw >= 0 else None
    return TorrentSnapshot(
        downloader=downloader_name,
        downloader_type="transmission",
        hash=thash,
        raw_hash=raw_hash,
        name=name,
        total_size=total_size,
        raw_save_path=raw_save,
        raw_content_path=raw_content,
        mapped_save_path=mapped_save,
        save_path_is_local=save_local,
        mapped_content_path=mapped_content,
        content_path_is_local=content_local,
        tags=_split_csv_tags(_extract_attr_or_key(raw, "labels")),
        is_downloading=is_downloading,
        seeding_time_seconds=seeding_seconds,
    )


def _parse_rt_torrent(
    downloader_name: str,
    service: ServiceInfo,
    config: DownloaderConf,
    raw: Any,
) -> Optional[TorrentSnapshot]:
    raw_hash = str(_extract_attr_or_key(raw, "hash") or "").strip()
    thash = raw_hash.lower()
    if not thash:
        return None
    name = str(_extract_attr_or_key(raw, "name") or "")
    total_size = max(0, int(_extract_attr_or_key(raw, "total_size") or 0))
    raw_save = str(_extract_attr_or_key(raw, "save_path") or "")
    raw_content = str(_extract_attr_or_key(raw, "content_path") or "")
    if not raw_content and raw_save and name:
        raw_content = (PurePosixPath(raw_save.replace("\\", "/")) / name).as_posix()

    mapped_save, save_local = map_downloader_return_path(
        raw_save, downloader_name=downloader_name, service=service, config=config
    )
    mapped_content, content_local = map_downloader_return_path(
        raw_content, downloader_name=downloader_name, service=service, config=config
    )

    complete = _extract_attr_or_key(raw, "complete")
    is_downloading = str(complete) == "0"
    return TorrentSnapshot(
        downloader=downloader_name,
        downloader_type="rtorrent",
        hash=thash,
        raw_hash=raw_hash,
        name=name,
        total_size=total_size,
        raw_save_path=raw_save,
        raw_content_path=raw_content,
        mapped_save_path=mapped_save,
        save_path_is_local=save_local,
        mapped_content_path=mapped_content,
        content_path_is_local=content_local,
        tags=_split_csv_tags(_extract_attr_or_key(raw, "tags")),
        is_downloading=is_downloading,
        seeding_time_seconds=None,
    )


class DownloaderInventory:
    """单次巡检中全部已启用下载器的只读视图、路径/大小索引与按需文件清单缓存。"""

    def __init__(
        self,
        *,
        enabled_configs: dict[str, DownloaderConf],
        services: dict[str, ServiceInfo],
        torrents_by_downloader: dict[str, list[TorrentSnapshot]],
    ) -> None:
        self.enabled_configs = enabled_configs
        self.services = services
        self.torrents_by_downloader = torrents_by_downloader
        self._by_size: Optional[dict[int, list[TorrentSnapshot]]] = None
        self._by_save_dir: Optional[dict[str, list[TorrentSnapshot]]] = None
        self._by_content_path: Optional[dict[str, list[TorrentSnapshot]]] = None

    def _ensure_indexes(self) -> None:
        if self._by_size is not None:
            return
        by_size: dict[int, list[TorrentSnapshot]] = {}
        by_save: dict[str, list[TorrentSnapshot]] = {}
        by_content: dict[str, list[TorrentSnapshot]] = {}
        for items in self.torrents_by_downloader.values():
            for t in items:
                by_size.setdefault(t.total_size, []).append(t)
                if t.save_path_is_local and t.mapped_save_path:
                    by_save.setdefault(t.mapped_save_path, []).append(t)
                if t.content_path_is_local and t.mapped_content_path:
                    by_content.setdefault(t.mapped_content_path, []).append(t)
        self._by_size, self._by_save_dir, self._by_content_path = by_size, by_save, by_content

    def all_torrents(self) -> list[TorrentSnapshot]:
        return [t for items in self.torrents_by_downloader.values() for t in items]

    def by_total_size(self, total_size: int) -> list[TorrentSnapshot]:
        self._ensure_indexes()
        return list((self._by_size or {}).get(total_size, ()))

    def candidates_for_paths(self, paths: Sequence[str]) -> list[TorrentSnapshot]:
        """按保存目录前缀与精确内容路径返回可能命中规则 1 的种子，避免逐个扫全部种子。"""
        self._ensure_indexes()
        norm_paths = [normalize_posix_path(p) for p in paths if normalize_posix_path(p)]
        if not norm_paths:
            return []
        seen: set[tuple[str, str]] = set()
        hits: list[TorrentSnapshot] = []
        for p in norm_paths:
            for t in (self._by_content_path or {}).get(p, ()):
                key = (t.downloader, t.hash)
                if key not in seen:
                    seen.add(key)
                    hits.append(t)
        for save_dir, torrents in (self._by_save_dir or {}).items():
            prefix = "/" if save_dir == "/" else save_dir + "/"
            if any(p == save_dir or p.startswith(prefix) for p in norm_paths):
                for t in torrents:
                    key = (t.downloader, t.hash)
                    if key not in seen:
                        seen.add(key)
                        hits.append(t)
        return hits

    def find_torrent(self, downloader: str, torrent_hash: str) -> Optional[TorrentSnapshot]:
        target = torrent_hash.strip().lower()
        for item in self.torrents_by_downloader.get(downloader, ()):
            if item.hash == target:
                return item
        return None

    def mark_removed(self, downloader: str, torrent_hash: str) -> None:
        """在批次共享视图中同步移除已被步骤 2 删掉的种子，并失效索引。"""
        target = torrent_hash.strip().lower()
        items = self.torrents_by_downloader.get(downloader)
        if items is not None:
            self.torrents_by_downloader[downloader] = [t for t in items if t.hash != target]
            self._by_size = self._by_save_dir = self._by_content_path = None

    def mark_files_unwanted(self, downloader: str, torrent_hash: str, file_ids: Sequence[int]) -> None:
        """在批次共享视图中把已设为不下载的文件标记为未选中，保持同批后续事件视图一致。"""
        id_set = set(file_ids)
        if not id_set:
            return
        torrent = self.find_torrent(downloader, torrent_hash)
        if torrent is None or torrent._files is None:
            return
        torrent._files = [
            TorrentFileEntry(
                file_id=f.file_id,
                raw_name=f.raw_name,
                canonical_rel_path=f.canonical_rel_path,
                mapped_path=f.mapped_path,
                is_local=f.is_local,
                size=f.size,
                wanted=False if (f.file_id in id_set) else f.wanted,
            )
            for f in torrent._files
        ]

    def get_files(self, torrent: TorrentSnapshot) -> list[TorrentFileEntry]:
        """读取并缓存单个种子的文件清单；下载器返回 None 或报错时立即抛错。"""
        if torrent._files is not None:
            return torrent._files
        service = self.services.get(torrent.downloader)
        config = self.enabled_configs.get(torrent.downloader)
        if service is None or service.instance is None or config is None:
            raise DownloaderQueryError(f"下载器「{torrent.downloader}」未连接，无法读取种子文件清单")
        client = service.instance
        try:
            raw_files = client.get_files(torrent.raw_hash or torrent.hash)
        except Exception as exc:  # noqa: BLE001
            raise DownloaderQueryError(f"读取下载器「{torrent.downloader}」种子文件清单失败：{exc}") from exc
        if not raw_files:
            raise DownloaderQueryError(f"读取下载器「{torrent.downloader}」种子文件清单失败，请检查下载器连接")

        entries: list[TorrentFileEntry] = []
        try:
            for item in raw_files:
                raw_name = str(_extract_attr_or_key(item, "name") or "").strip()
                if not raw_name:
                    continue
                size = max(0, int(_extract_attr_or_key(item, "size") or 0))
                if torrent.downloader_type == "transmission":
                    selected = _extract_attr_or_key(item, "selected")
                    wanted = True if selected is None else bool(selected)
                else:
                    priority = _extract_attr_or_key(item, "priority")
                    wanted = True if priority is None else int(priority) > 0
                raw_id = _extract_attr_or_key(item, "id", "index")
                file_id = int(raw_id) if isinstance(raw_id, int) and not isinstance(raw_id, bool) else None
                full_raw = (
                    (PurePosixPath(torrent.raw_save_path.replace("\\", "/")) / raw_name.replace("\\", "/").lstrip("/")).as_posix()
                    if torrent.raw_save_path
                    else raw_name.replace("\\", "/")
                )
                mapped_path, is_local = map_downloader_return_path(
                    full_raw,
                    downloader_name=torrent.downloader,
                    service=service,
                    config=config,
                )
                entries.append(
                    TorrentFileEntry(
                        file_id=file_id,
                        raw_name=raw_name,
                        canonical_rel_path=_canonical_rel_path(
                            torrent.downloader_type,
                            torrent.name,
                            torrent.raw_save_path,
                            torrent.raw_content_path,
                            raw_name,
                        ),
                        mapped_path=mapped_path,
                        is_local=is_local,
                        size=size,
                        wanted=wanted,
                    )
                )
        finally:
            clear_fn = getattr(raw_files, "clear", None)
            if callable(clear_fn):
                try:
                    clear_fn()
                except Exception:  # noqa: BLE001
                    pass

        torrent._files = entries
        return entries


class DownloaderBridge:
    """对接宿主 DownloaderHelper，封装全量可靠查询与不删数据的种子移除。"""

    def __init__(self, *, helper_factory: Callable[[], DownloaderHelper] = DownloaderHelper) -> None:
        self._helper_factory = helper_factory

    def _load_config_and_services(
        self,
        *,
        required_downloader: Optional[str] = None,
    ) -> tuple[dict[str, DownloaderConf], dict[str, ServiceInfo]]:
        try:
            helper = self._helper_factory()
            enabled_configs = helper.get_configs()
            running_services = helper.get_services()
        except Exception as exc:  # noqa: BLE001
            raise DownloaderQueryError(f"读取下载器配置失败：{exc}") from exc

        if required_downloader and required_downloader not in enabled_configs:
            raise DownloaderDisabledError(f"整理记录对应的下载器「{required_downloader}」已停用，未执行清理")

        services_by_name: dict[str, ServiceInfo] = {}
        for name in sorted(enabled_configs):
            service = running_services.get(name)
            if service is None or service.instance is None:
                raise DownloaderQueryError(f"下载器「{name}」未连接，恢复后会自动继续")
            services_by_name[name] = service
        return enabled_configs, services_by_name

    @staticmethod
    def _query_client_torrents(
        name: str,
        service: ServiceInfo,
        conf: DownloaderConf,
        *,
        ids: Optional[list[str]] = None,
    ) -> list[TorrentSnapshot]:
        client = service.instance
        try:
            raw_result = client.get_torrents(ids=ids) if ids is not None else client.get_torrents()
        except Exception as exc:  # noqa: BLE001
            raise DownloaderQueryError(f"查询下载器「{name}」任务失败：{exc}") from exc
        if not isinstance(raw_result, tuple) or len(raw_result) != 2:
            raise DownloaderQueryError(f"下载器「{name}」返回的任务结果格式异常")
        raw_torrents, query_error = raw_result
        if query_error:
            raise DownloaderQueryError(f"下载器「{name}」查询任务出错，恢复后会自动继续")

        dl_type = str(service.type or conf.type or "").strip().lower()
        parsed: list[TorrentSnapshot] = []
        try:
            for raw_item in raw_torrents or ():
                if dl_type == "qbittorrent":
                    snap = _parse_qb_torrent(name, service, conf, raw_item)
                elif dl_type == "transmission":
                    snap = _parse_tr_torrent(name, service, conf, raw_item)
                elif dl_type == "rtorrent":
                    snap = _parse_rt_torrent(name, service, conf, raw_item)
                else:
                    raise DownloaderQueryError(f"下载器「{name}」类型「{dl_type}」暂不支持安全核对，未执行清理")
                if snap is not None:
                    parsed.append(snap)
        finally:
            clear_fn = getattr(raw_torrents, "clear", None)
            if callable(clear_fn):
                try:
                    clear_fn()
                except Exception:  # noqa: BLE001
                    pass
        return parsed

    def inspect_all(self, *, required_downloader: Optional[str] = None) -> DownloaderInventory:
        """
        逐个查询全部已启用下载器的全量种子（不按标签筛选）。

        任一已启用下载器无运行实例、返回错误标志或抛出异常，或记录对应的下载器已停用，
        均立即抛出 DownloaderQueryError，绝不把查询失败当成没有种子。
        """
        enabled_configs, services_by_name = self._load_config_and_services(required_downloader=required_downloader)
        torrents_by_downloader = {
            name: self._query_client_torrents(name, services_by_name[name], enabled_configs[name])
            for name in sorted(enabled_configs)
        }
        return DownloaderInventory(
            enabled_configs=enabled_configs,
            services=services_by_name,
            torrents_by_downloader=torrents_by_downloader,
        )

    def inspect_targets(
        self,
        targets: Sequence[tuple[str, str]],
        *,
        required_downloader: Optional[str] = None,
    ) -> DownloaderInventory:
        """
        动手前定向现读单子里涉及的种子，仍校验全部已启用下载器连接状态与必需下载器启用状态。
        """
        enabled_configs, services_by_name = self._load_config_and_services(required_downloader=required_downloader)
        hashes_by_dl: dict[str, list[str]] = {}
        for dl_name, thash in targets:
            if dl_name not in enabled_configs:
                raise DownloaderDisabledError(f"关联种子对应的下载器「{dl_name}」已停用，暂缓清理")
            norm_hash = thash.strip().lower()
            if norm_hash:
                bucket = hashes_by_dl.setdefault(dl_name, [])
                if norm_hash not in bucket:
                    bucket.append(norm_hash)

        torrents_by_downloader: dict[str, list[TorrentSnapshot]] = {name: [] for name in enabled_configs}
        for dl_name, hashes in hashes_by_dl.items():
            torrents_by_downloader[dl_name] = self._query_client_torrents(
                dl_name, services_by_name[dl_name], enabled_configs[dl_name], ids=hashes
            )
        return DownloaderInventory(
            enabled_configs=enabled_configs,
            services=services_by_name,
            torrents_by_downloader=torrents_by_downloader,
        )

    def set_files_unwanted(self, downloader: str, torrent_hash: str, file_ids: Sequence[int]) -> bool:
        """
        调用宿主下载器客户端现成的文件选择接口，把保留种子内已删文件设为不下载。
        """
        ids = list(dict.fromkeys(int(fid) for fid in file_ids))
        if not ids:
            return True
        try:
            helper = self._helper_factory()
            service = helper.get_service(name=downloader)
        except Exception as exc:  # noqa: BLE001
            raise DownloaderQueryError(f"获取下载器「{downloader}」连接失败：{exc}") from exc
        if service is None or service.instance is None:
            raise DownloaderQueryError(f"下载器「{downloader}」未连接，无法取消已删文件下载")
        client = service.instance
        dl_type = str(service.type or (service.config.type if service.config else "") or "").strip().lower()
        try:
            if dl_type == "transmission":
                ok = bool(client.set_unwanted_files(tid=torrent_hash, file_ids=ids))
            elif dl_type in {"qbittorrent", "rtorrent"}:
                ok = bool(client.set_files(torrent_hash=torrent_hash, file_ids=ids, priority=0))
            else:
                raise DownloaderQueryError(f"下载器「{downloader}」类型「{dl_type}」暂不支持设置文件不下载")
        except DownloaderQueryError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise DownloaderQueryError(f"设置下载器「{downloader}」已删文件不下载失败：{exc}") from exc
        return ok

    def remove_torrent_keep_data(self, downloader: str, torrent_hash: str) -> bool:
        """
        移除指定种子任务，强制 delete_file=False，绝不让下载器连带删除磁盘文件。
        """
        try:
            helper = self._helper_factory()
            service = helper.get_service(name=downloader)
        except Exception as exc:  # noqa: BLE001
            raise DownloaderQueryError(f"获取下载器「{downloader}」连接失败：{exc}") from exc
        if service is None or service.instance is None:
            raise DownloaderQueryError(f"下载器「{downloader}」未连接，无法移除种子")
        client = service.instance
        try:
            ok = bool(client.delete_torrents(delete_file=False, ids=torrent_hash))
        except Exception as exc:  # noqa: BLE001
            raise DownloaderQueryError(f"从下载器「{downloader}」移除种子失败：{exc}") from exc
        return ok
