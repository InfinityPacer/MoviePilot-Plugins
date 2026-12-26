"""
按目录对应与整理记录安全删除网盘视频文件单测。

使用贴合宿主真实返回形态的存储替身（115 冷却、阿里云盘非根目录标识、宿主列目录失败返回 None、
OpenList 空列表与删除返回 False），覆盖目录对应优先、扩展名与大小校验、多记录分目录防误删、
留存 STRM（网盘与本地清理双线）、双开重整理防误删、停止/关开关/按对应作废、连续失败按存储冷却与
查询成功清零、空目录 10 分钟固定间隔三轮收敛（逐集推送）、配置页缓存报错及单/多台服务器校验。
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import MagicMock, patch

import pytest

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.client import CirvelHttpClient, PlexServerEndpoint
from app.plugins.cirvel.cloud_delete import CloudDeleteBatchState, CloudStorageAdapter
from app.plugins.cirvel.downloader_bridge import DownloaderBridge
from app.plugins.cirvel.schemas import (
    CleanupTask,
    CloudPathMappingInput,
    IntegrationEvent,
    IntegrationEventItem,
    IntegrationEventPart,
    PlexServerStatus,
)
from app.schemas.exception import StorageQueryError
from app.schemas.file import FileItem
from app.schemas.system import MediaServerConf, StorageConf

from tests.v3.cirvel._helpers import make_test_client
from tests.v3.cirvel.test_hook_receiver import _FIXTURE, _mount_plugin
from tests.v3.cirvel.test_linked_cleanup import (
    _FakeDownloaderHelper,
    _FakeQbClient,
    _seed_history,
    _write_file,
)


def _seed_dated_history(*, date_ts: float, **kwargs: Any) -> int:
    return _seed_history(date_ts=date_ts, **kwargs)


class _FakeCloudChain:
    """按宿主真实返回形态编写的 StorageChain 替身：115 冷却、阿里目录标识、列目录失败返回 None 与删除返回 False。"""

    def __init__(self) -> None:
        self.files: dict[tuple[str, str], FileItem] = {}
        self.dirs: set[tuple[str, str]] = set()
        self.strict_calls: list[tuple[str, str]] = []
        self.list_calls: list[tuple[str, str, Optional[str], Optional[str], bool]] = []
        self.delete_calls: list[tuple[str, str]] = []
        self.delete_media_file_calls: int = 0

        self.u115_cooldown_storages: set[str] = set()
        self.alipan_storages: set[str] = {"alipan-1"}
        self.openlist_fail_storages: set[str] = set()
        self.strict_errors: dict[tuple[str, str], Exception] = {}
        self.list_none_dirs: set[tuple[str, str]] = set()
        self.empty_list_dirs: set[tuple[str, str]] = set()
        self.delete_fail_paths: set[tuple[str, str]] = set()
        self.delete_fail_storages: set[str] = set()
        self.on_strict: Optional[Any] = None
        self.on_delete: Optional[Any] = None

    def add_dir(self, storage: str, path: str) -> None:
        norm = PurePosixPath(path).as_posix().rstrip("/") or "/"
        self.dirs.add((storage, norm))
        cur = PurePosixPath(norm)
        while cur.as_posix() != "/":
            self.dirs.add((storage, cur.as_posix()))
            cur = cur.parent
        self.dirs.add((storage, "/"))

    def add_file(self, storage: str, path: str, *, size: Optional[int] = 1024, fileid: Optional[str] = None) -> FileItem:
        norm = PurePosixPath(path).as_posix()
        parent = PurePosixPath(norm).parent.as_posix()
        self.add_dir(storage, parent)
        p = PurePosixPath(norm)
        item = FileItem(
            storage=storage,
            type="file",
            path=norm,
            name=p.name,
            basename=p.stem,
            extension=p.suffix.lstrip(".") or None,
            size=size,
            fileid=fileid or f"fid-{p.name}",
            drive_id="drv-1" if storage in self.alipan_storages else None,
        )
        self.files[(storage, norm)] = item
        return item

    def get_file_item_strict(self, storage: str, path: Path) -> Optional[FileItem]:
        norm = path.as_posix().rstrip("/") or "/"
        self.strict_calls.append((storage, norm))
        if self.on_strict is not None:
            self.on_strict(storage, norm)
        if storage in self.u115_cooldown_storages:
            raise StorageQueryError(f"【115】无法确认文件状态（请求失败或接口错误）: {norm}")
        if storage in self.openlist_fail_storages:
            raise StorageQueryError(f"【OpenList】查询文件 {norm} 失败，无法连接服务")
        if (storage, norm) in self.strict_errors:
            raise self.strict_errors[(storage, norm)]
        if (storage, norm) in self.files:
            return self.files[(storage, norm)].model_copy(deep=True)
        if (storage, norm) in self.dirs:
            return FileItem(
                storage=storage,
                type="dir",
                path=f"{norm}/" if norm != "/" else "/",
                name=PurePosixPath(norm).name or "/",
                fileid=f"dir-{norm}",
                drive_id="drv-1" if storage in self.alipan_storages else None,
            )
        return None

    def list_files(self, fileitem: FileItem, recursion: bool = False) -> Optional[list[FileItem]]:
        norm = (fileitem.path or "/").rstrip("/") or "/"
        self.list_calls.append((fileitem.storage, norm, fileitem.fileid, fileitem.drive_id, recursion))
        assert recursion is False, "严禁递归列网盘目录"
        # 宿主普通模块调度在列目录抛异常（如 115 FileNotFoundError）时吞掉异常并返回 None。
        if (fileitem.storage, norm) in self.list_none_dirs:
            return None
        if fileitem.storage in self.u115_cooldown_storages or fileitem.storage in self.openlist_fail_storages:
            return []
        if fileitem.storage in self.alipan_storages and norm != "/" and (not fileitem.fileid or not fileitem.drive_id):
            return []
        if (fileitem.storage, norm) in self.empty_list_dirs:
            return []
        out: list[FileItem] = []
        seen_dirs: set[str] = set()
        for (st, fp), it in self.files.items():
            if st == fileitem.storage and (PurePosixPath(fp).parent.as_posix().rstrip("/") or "/") == norm:
                out.append(it.model_copy(deep=True))
        for st, dp in sorted(self.dirs):
            if st != fileitem.storage or dp == norm or dp == "/":
                continue
            parent = PurePosixPath(dp).parent.as_posix().rstrip("/") or "/"
            if parent == norm and dp not in seen_dirs:
                seen_dirs.add(dp)
                out.append(FileItem(
                    storage=st, type="dir", path=f"{dp}/", name=PurePosixPath(dp).name,
                    fileid=f"dir-{dp}", drive_id="drv-1" if st in self.alipan_storages else None,
                ))
        return out

    def delete_file(self, fileitem: FileItem) -> bool:
        norm = (fileitem.path or "").rstrip("/") or "/"
        self.delete_calls.append((fileitem.storage, norm))
        if self.on_delete is not None:
            self.on_delete(fileitem.storage, norm)
        if (
            fileitem.storage in self.u115_cooldown_storages
            or fileitem.storage in self.openlist_fail_storages
            or fileitem.storage in self.delete_fail_storages
            or (fileitem.storage, norm) in self.delete_fail_paths
        ):
            return False
        self.files.pop((fileitem.storage, norm), None)
        return True

    def delete_media_file(self, *_a: Any, **_kw: Any) -> bool:
        self.delete_media_file_calls += 1
        raise AssertionError("严禁调用 StorageChain.delete_media_file")


class _FakeStorageHelper:
    def __init__(self, storages: list[StorageConf]) -> None:
        self._storages = list(storages)

    def get_storagies(self) -> list[StorageConf]:
        return list(self._storages)

    def get_storage(self, storage: str) -> Optional[StorageConf]:
        return next(
            (s for s in self._storages if s.id == storage),
            next((s for s in self._storages if s.type == storage), None),
        )


def _make_cloud_plugin(
    chain: _FakeCloudChain,
    *,
    storages: Optional[list[StorageConf]] = None,
    plex_handler: Optional[Any] = None,
    dl_helper: Optional[_FakeDownloaderHelper] = None,
    store: Optional[dict[str, Any]] = None,
    clock_box: Optional[list[float]] = None,
    servers: Optional[list[PlexServerStatus]] = None,
) -> tuple[Cirvel, dict[str, Any]]:
    st_list = storages if storages is not None else [
        StorageConf(id="local", type="local", name="本地"),
        StorageConf(id="openlist-1", type="alist", name="OpenList 网盘"),
        StorageConf(id="u115-1", type="u115", name="115 网盘"),
        StorageConf(id="alipan-1", type="alipan", name="阿里云盘"),
    ]
    adapter = CloudStorageAdapter(
        chain_factory=lambda: chain,
        helper_factory=lambda: _FakeStorageHelper(st_list),
    )

    raw_plex_handler = plex_handler or (lambda _h, _p: (404, {}))
    http_client, _ = make_test_client(lambda h, p, _q: raw_plex_handler(h, p))

    data_store = store if store is not None else {}
    now_box = clock_box if clock_box is not None else [time.time() + 10.0]
    bridge = DownloaderBridge(helper_factory=lambda: dl_helper) if dl_helper is not None else None  # type: ignore[arg-type]
    plugin = Cirvel(
        http_client=http_client,
        downloader_bridge=bridge,
        cloud_storage_adapter=adapter,
        clock=lambda: now_box[0],
    )
    plugin.save_data = lambda k, v, plugin_id=None: data_store.__setitem__(k, v)
    async def _asave(k: str, v: Any, plugin_id: Any = None) -> None:
        data_store[k] = v
    plugin.async_save_data = _asave  # type: ignore[method-assign]
    plugin.get_data = lambda k=None, plugin_id=None: data_store.get(k) if k else dict(data_store)
    plugin.update_config = lambda _cfg, plugin_id=None: True
    if servers is not None:
        for srv in servers:
            plugin._servers[srv.name] = srv
            plugin._endpoints[srv.name] = PlexServerEndpoint(srv.name, srv.host, "tok")
    return plugin, data_store


def _strm_event(
    eid: str,
    plex_path: str,
    *,
    size: Optional[int] = None,
    item_type: str = "movie",
    title: str = "CloudFilm",
    show_title: Optional[str] = None,
    season: Optional[int] = None,
    episode: Optional[int] = None,
    request_id: Optional[str] = None,
    remaining_parts: Optional[list[IntegrationEventPart]] = None,
    event_time: Optional[int] = None,
) -> IntegrationEvent:
    return IntegrationEvent(
        event_id=eid,
        type="media.deleted",
        time=int(event_time) if event_time is not None else int(time.time()) + 5,
        request_id=request_id or f"req-{eid}",
        item=IntegrationEventItem(
            type=item_type, title=title, show_title=show_title, year=2024, season=season, episode=episode, library_id="3"
        ),
        deleted_parts=[IntegrationEventPart(path=plex_path, kind="strm", size=size)],
        remaining_parts=list(remaining_parts or []),
    )


@pytest.fixture(autouse=True)
def _clean_db() -> None:
    TransferHistoryOper().truncate()
    DownloadHistoryOper().truncate_files()
    DownloadHistoryOper().truncate()


def test_ext_strm_positive_negative_and_folder_guard() -> None:
    """带扩展名 STRM 正反例与查到文件夹拒删：确认不存在安静写动态不进需要处理，绝不列目录。"""
    chain = _FakeCloudChain()
    chain.add_file("openlist-1", "/cloud/movies/Dune (2024)/Dune (2024).mkv", size=5000)
    chain.add_file("openlist-1", "/cloud/movies/Dune (2024)/Dune (2024).zh.srt", size=200)
    chain.add_dir("openlist-1", "/cloud/movies/DirTrap (2024)/DirTrap (2024).mkv")

    plugin, _ = _make_cloud_plugin(chain)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="openlist-1", cloud_prefix="/cloud/movies")
    ])
    plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True)

    # 1. 正例：命中唯一文件，1 次 strict + 1 次 delete_file，旁边字幕与目录保留
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-ext-ok", "/plex/strm/movies/Dune (2024)/Dune (2024).mkv.strm", size=5000, title="Dune")])
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/cloud/movies/Dune (2024)/Dune (2024).mkv") not in chain.files
    assert ("openlist-1", "/cloud/movies/Dune (2024)/Dune (2024).zh.srt") in chain.files
    assert ("openlist-1", "/cloud/movies/Dune (2024)") in chain.dirs
    assert chain.strict_calls == [("openlist-1", "/cloud/movies/Dune (2024)/Dune (2024).mkv")]
    assert chain.delete_calls == [("openlist-1", "/cloud/movies/Dune (2024)/Dune (2024).mkv")]
    assert chain.list_calls == [] and chain.delete_media_file_calls == 0

    # 2. 确认不存在 -> 结束并写进最近动态，不进需要处理
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-ext-miss", "/plex/strm/movies/Ghost (2024)/Ghost (2024).mkv.strm", title="Ghost")])
    plugin._linked_cleanup.process_pending()
    assert len(chain.delete_calls) == 1
    assert not any("Ghost" in a.title for a in plugin.get_status().linked_cleanup.attention_items)
    assert any("Ghost" in a.title and "已不存在" in a.summary for a in plugin.get_status().linked_cleanup.recent_activities)

    # 3. 路径其实是文件夹 -> 拒删，写明原因进需要处理
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-ext-dir", "/plex/strm/movies/DirTrap (2024)/DirTrap (2024).mkv.strm", title="DirTrap")])
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/cloud/movies/DirTrap (2024)/DirTrap (2024).mkv") in chain.dirs
    assert len(chain.delete_calls) == 1
    assert any("DirTrap" in a.title and "文件夹" in a.reason for a in plugin.get_status().linked_cleanup.attention_items)


def test_no_ext_strm_batch_cache_over_500_empty_dir_one_by_one_and_list_none_error() -> None:
    """不带扩展名 STRM：同目录一批只列一次、超 500 项照删不误伤邻项、空目录按逐条推送 10 分钟重查且不停整盘、列目录返回 None 按失败重试绝不弃删。"""
    chain = _FakeCloudChain()
    for ep in ("S01E01", "S01E02", "S01E03", "S01E04"):
        chain.add_file("openlist-1", f"/cloud/tv/Show (2024)/Season 01/Show - {ep}.mkv", size=2000)
    chain.add_file("openlist-1", "/cloud/tv/Show (2024)/Season 01/Show - S01E01.srt", size=100)

    chain.add_file("openlist-1", "/cloud/movies/Twin (2024)/Twin (2024).mkv", size=3000)
    chain.add_file("openlist-1", "/cloud/movies/Twin (2024)/Twin (2024).mp4", size=3000)
    chain.add_file("openlist-1", "/cloud/movies/Other (2024)/Other (2024).mkv", size=3000)
    chain.add_dir("openlist-1", "/cloud/movies/OnlyDir (2024)/OnlyDir (2024)")
    chain.add_file("openlist-1", "/cloud/movies/OnlyDir (2024)/readme.txt", size=10)
    for i in range(1, 651):
        chain.add_file("openlist-1", f"/cloud/movies/BigDir/Item_{i:04d}.mkv", size=1000 + i)

    clock_box = [time.time() + 10.0]
    plugin, _ = _make_cloud_plugin(chain, clock_box=clock_box)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm/tv", storage="openlist-1", cloud_prefix="/cloud/tv"),
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="openlist-1", cloud_prefix="/cloud/movies"),
    ])
    plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True)

    # A. 同批删 3 集：先严查目录项再列目录，Season 01 仅列 1 次
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event(f"ev-ep-{i}", f"/plex/strm/tv/Show (2024)/Season 01/Show - S01E0{i}.strm", item_type="episode", show_title="Show", season=1, episode=i, request_id="req-s1")
        for i in (1, 2, 3)
    ])
    plugin._linked_cleanup.process_pending()
    season_lists = [c for c in chain.list_calls if c[1] == "/cloud/tv/Show (2024)/Season 01"]
    assert len(season_lists) == 1 and season_lists[0][2] == "dir-/cloud/tv/Show (2024)/Season 01"
    assert all(("openlist-1", f"/cloud/tv/Show (2024)/Season 01/Show - S01E0{i}.mkv") not in chain.files for i in (1, 2, 3))
    assert ("openlist-1", "/cloud/tv/Show (2024)/Season 01/Show - S01E04.mkv") in chain.files
    assert ("openlist-1", "/cloud/tv/Show (2024)/Season 01/Show - S01E01.srt") in chain.files

    # B/C/D/E：超 500 项删第 620 项，相邻第 619/621 项完好；非空目录无匹配写动态
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event("ev-twin", "/plex/strm/movies/Twin (2024)/Twin (2024).strm", title="Twin"),
        _strm_event("ev-none", "/plex/strm/movies/Other (2024)/Missing (2024).strm", title="Missing"),
        _strm_event("ev-dir", "/plex/strm/movies/OnlyDir (2024)/OnlyDir (2024).strm", title="OnlyDir"),
        _strm_event("ev-620", "/plex/strm/movies/BigDir/Item_0620.strm", title="Item_0620"),
    ])
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/cloud/movies/Twin (2024)/Twin (2024).mkv") in chain.files
    assert ("openlist-1", "/cloud/movies/Twin (2024)/Twin (2024).mp4") in chain.files
    assert ("openlist-1", "/cloud/movies/Other (2024)/Other (2024).mkv") in chain.files
    assert ("openlist-1", "/cloud/movies/OnlyDir (2024)/OnlyDir (2024)") in chain.dirs
    assert ("openlist-1", "/cloud/movies/BigDir/Item_0620.mkv") not in chain.files
    assert ("openlist-1", "/cloud/movies/BigDir/Item_0619.mkv") in chain.files
    assert ("openlist-1", "/cloud/movies/BigDir/Item_0621.mkv") in chain.files
    att_by_title = {a.title: a for a in plugin.get_status().linked_cleanup.attention_items}
    assert att_by_title["Twin (2024)"].category == "cloud_ambiguous"
    assert "文件夹" in att_by_title["OnlyDir (2024)"].reason
    assert "Missing (2024)" not in att_by_title
    assert any("Missing" in a.title and "已不存在" in a.summary for a in plugin.get_status().linked_cleanup.recent_activities)

    # F. 空目录固定 10 分钟重查且不计入连续失败：恢复前不误弃，60 秒未到不重查，满 10 分钟恢复后删掉
    chain.add_file("openlist-1", "/cloud/movies/EmptyRetry/EmptyRetry.mkv", size=1234)
    chain.empty_list_dirs.add(("openlist-1", "/cloud/movies/EmptyRetry"))
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-empty", "/plex/strm/movies/EmptyRetry/EmptyRetry.strm", title="EmptyRetry")])
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/cloud/movies/EmptyRetry/EmptyRetry.mkv") in chain.files
    assert len(plugin.get_status().linked_cleanup.tasks) == 1
    assert plugin._linked_cleanup.cloud_delete.storage_paused_remaining("openlist-1") is None

    chain.empty_list_dirs.clear()
    clock_box[0] += 60.0  # 未满 10 分钟不到重查时间
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/cloud/movies/EmptyRetry/EmptyRetry.mkv") in chain.files
    clock_box[0] += 550.0  # 满 10 分钟后恢复删除
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/cloud/movies/EmptyRetry/EmptyRetry.mkv") not in chain.files

    # G. 真实逐条推送（一集一次推送）删空目录整季：不触发整盘停 10 分钟（同盘其他电影立刻可删），
    #    后续同一批第 3 轮只列 1 次目录，连续 3 轮（间隔各 10 分钟）后收敛为 1 条动态
    chain.add_dir("openlist-1", "/cloud/tv/GoneShow/Season 01")
    chain.add_file("openlist-1", "/cloud/movies/NormalNow/NormalNow.mkv", size=2000)
    for i in (1, 2, 3):
        plugin._linked_cleanup.accept_events("id:srv1", [
            _strm_event(f"ev-emp3-{i}", f"/plex/strm/tv/GoneShow/Season 01/S01E0{i}.strm", item_type="episode", show_title="GoneShow", season=1, episode=i, request_id="req-emp3")
        ])
        plugin._linked_cleanup.process_pending()
    assert plugin._linked_cleanup.cloud_delete.storage_paused_remaining("openlist-1") is None
    assert len(plugin.get_status().linked_cleanup.tasks) == 3

    # 同存储上的正常电影不受空目录影响，立刻删掉
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-norm-now", "/plex/strm/movies/NormalNow/NormalNow.mkv.strm", title="NormalNow")])
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/cloud/movies/NormalNow/NormalNow.mkv") not in chain.files

    # 第 2 轮（+610s）与第 3 轮（+610s）：每轮整季同目录只列 1 次，第 3 轮全部收敛合并为 1 条动态
    clock_box[0] += 610.0
    before_r2 = len([c for c in chain.list_calls if c[1] == "/cloud/tv/GoneShow/Season 01"])
    plugin._linked_cleanup.process_pending()
    assert len([c for c in chain.list_calls if c[1] == "/cloud/tv/GoneShow/Season 01"]) == before_r2 + 1
    assert len(plugin.get_status().linked_cleanup.tasks) == 3

    clock_box[0] += 610.0
    before_r3 = len([c for c in chain.list_calls if c[1] == "/cloud/tv/GoneShow/Season 01"])
    plugin._linked_cleanup.process_pending()
    assert len([c for c in chain.list_calls if c[1] == "/cloud/tv/GoneShow/Season 01"]) == before_r3 + 1
    assert plugin.get_status().linked_cleanup.tasks == []
    emp3_acts = [a for a in plugin.get_status().linked_cleanup.recent_activities if a.title == "GoneShow"]
    assert len(emp3_acts) == 1 and emp3_acts[0].item_count == 3 and "已不存在" in emp3_acts[0].summary

    # H. 宿主 list_files 返回 None 算读取失败，绝不当空目录累计三轮弃删，恢复后正常删掉
    chain.add_file("openlist-1", "/cloud/movies/ListNone/ListNone.mkv", size=2000)
    chain.list_none_dirs.add(("openlist-1", "/cloud/movies/ListNone"))
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-lnone", "/plex/strm/movies/ListNone/ListNone.strm", title="ListNone")])
    for _ in range(4):
        plugin._linked_cleanup.process_pending()
        clock_box[0] += 610.0
    assert ("openlist-1", "/cloud/movies/ListNone/ListNone.mkv") in chain.files
    assert len(plugin.get_status().linked_cleanup.tasks) == 1
    assert plugin.get_status().linked_cleanup.tasks[0].empty_dir_rounds == 0

    chain.list_none_dirs.clear()
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/cloud/movies/ListNone/ListNone.mkv") not in chain.files
    assert plugin.get_status().linked_cleanup.tasks == []


def test_115_cooldown_cache_pause_query_success_reset_attempts_order_and_restart() -> None:
    """115 冷却真实返回形态、暂停检查先于目录缓存、查询成功清零连续失败、他盘不受影响、少重试先做与重启续做。"""
    chain = _FakeCloudChain()
    for i in range(1, 5):
        chain.add_file("u115-1", f"/115/movies/M{i}/M{i}.mkv", size=2000)
    chain.add_file("openlist-1", "/ol/movies/OL1/OL1.mkv", size=2000)

    store: dict[str, Any] = {}
    clock_box = [time.time() + 10.0]
    p1, _ = _make_cloud_plugin(chain, store=store, clock_box=clock_box)
    p1._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/115", storage="u115-1", cloud_prefix="/115"),
        CloudPathMappingInput(plex_prefix="/plex/ol", storage="openlist-1", cloud_prefix="/ol"),
    ])
    p1._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True)

    # 1. 逐条推送：115 冷却时 M1 失败(1次)、M2 失败(2次 -> u115-1 停 10 分钟)，M3 期间零请求，openlist-1 照删
    chain.u115_cooldown_storages.add("u115-1")
    p1._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-c1", "/plex/115/movies/M1/M1.mkv.strm", title="M1")])
    p1._linked_cleanup.process_pending()
    assert len(chain.strict_calls) == 1
    assert p1._linked_cleanup.cloud_delete.storage_paused_remaining("u115-1") is None

    p1._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-c2", "/plex/115/movies/M2/M2.mkv.strm", title="M2")])
    p1._linked_cleanup.process_pending()
    assert len(chain.strict_calls) == 2
    assert p1._linked_cleanup.cloud_delete.storage_paused_remaining("u115-1") == pytest.approx(600.0, abs=2.0)

    p1._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-c3", "/plex/115/movies/M3/M3.mkv.strm", title="M3")])
    p1._linked_cleanup.process_pending()
    p1._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-ol1", "/plex/ol/movies/OL1/OL1.mkv.strm", title="OL1")])
    p1._linked_cleanup.process_pending()
    assert [c for c in chain.strict_calls if c[0] == "u115-1"] == [
        ("u115-1", "/115/movies/M1/M1.mkv"),
        ("u115-1", "/115/movies/M2/M2.mkv"),
    ]
    assert ("openlist-1", "/ol/movies/OL1/OL1.mkv") not in chain.files

    # 2. 少尝试次数优先 + 重启续做：M3(attempts=0) 在 M1(attempts=1) 前先删
    chain.u115_cooldown_storages.clear()
    chain.delete_fail_paths.add(("u115-1", "/115/movies/M1/M1.mkv"))
    clock_box[0] += 605.0
    p2, _ = _make_cloud_plugin(chain, store=store, clock_box=clock_box)
    p2._linked_cleanup.load_persisted(
        raw_tasks=store.get("cleanup_tasks"),
        raw_processed_events=store.get("processed_event_ids"),
        raw_state_log=store.get("cleanup_state_log"),
        raw_cloud_mappings=store.get("cloud_mappings"),
    )
    p2._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True)
    p2._linked_cleanup.process_pending()
    u115_del_order = [p for st, p in chain.delete_calls if st == "u115-1"]
    assert u115_del_order[0] == "/115/movies/M3/M3.mkv"
    assert ("u115-1", "/115/movies/M3/M3.mkv") not in chain.files
    assert ("u115-1", "/115/movies/M2/M2.mkv") not in chain.files
    assert ("u115-1", "/115/movies/M1/M1.mkv") in chain.files

    # 3. 查询成功即清零连续失败：M1 刚删除失败(streak=1) -> M4 精确查询成功(streak 清零) -> M4 删除返回 False(streak=1，不停盘！)
    chain.delete_fail_paths.add(("u115-1", "/115/movies/M4/M4.mkv"))
    p2._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-c4", "/plex/115/movies/M4/M4.mkv.strm", title="M4")])
    p2._linked_cleanup.process_pending()
    assert p2._linked_cleanup.cloud_delete.storage_paused_remaining("u115-1") is None

    # 4. 暂停检查先于目录缓存：同季 3 集（不带扩展名）列目录命中缓存后，前两集连续删除返回 False 触发暂停，第 3 集绝不发删除请求！
    chain.delete_fail_paths.clear()
    for ep in (1, 2, 3):
        chain.add_file("u115-1", f"/115/tv/BatchFail/Season 01/S01E0{ep}.mkv", size=2000)
    chain.delete_fail_storages.add("u115-1")
    before_del = len(chain.delete_calls)
    p2._linked_cleanup.accept_events("id:srv1", [
        _strm_event(f"ev-bf-{ep}", f"/plex/115/tv/BatchFail/Season 01/S01E0{ep}.strm", item_type="episode", show_title="BatchFail", season=1, episode=ep, request_id="req-bf")
        for ep in (1, 2, 3)
    ])
    p2._linked_cleanup.process_pending()
    bf_dels = [p for st, p in chain.delete_calls[before_del:] if st == "u115-1" and "BatchFail" in p]
    assert len(bf_dels) == 2
    assert p2._linked_cleanup.cloud_delete.storage_paused_remaining("u115-1") is not None

    # 冷却结束且恢复后，剩余全部删完且失败计数清零
    chain.delete_fail_storages.clear()
    clock_box[0] += 610.0
    p2._linked_cleanup.process_pending()
    assert p2._linked_cleanup.get_status().tasks == []
    assert p2._linked_cleanup.cloud_delete.storage_paused_remaining("u115-1") is None


def test_overlapping_mappings_match_based_invalidation_and_switch_off_cancel(tmp_path: Path) -> None:
    """重叠映射取更深前缀；加无关对应不作废旧任务；改删对应、新增更具体子目录对应或给无对应任务补配对应均作废；关开关作废，停用插件不作废。"""
    chain = _FakeCloudChain()
    chain.add_file("openlist-1", "/all/movies/Overlap/Overlap.mkv", size=2000)
    chain.add_file("openlist-1", "/dedicated/Overlap/Overlap.mkv", size=2000)
    chain.add_file("openlist-1", "/dedicated/Stale/Stale.mkv", size=2000)
    chain.add_file("openlist-1", "/dedicated/KeepRunning/KeepRunning.mkv", size=2000)
    chain.add_file("openlist-1", "/all/archive/SubShow/S01E01.mkv", size=2000)
    chain.add_file("u115-1", "/u/LateMapped/LateMapped.mkv", size=2000)
    chain.add_file("openlist-1", "/dedicated/LocalOnly/LocalOnly.mkv", size=2000)
    chain.add_file("openlist-1", "/new-target/SwitchOff/SwitchOff.mkv", size=2000)

    dl_root = tmp_path / "dl"
    src_off = dl_root / "qb" / "SwitchOff" / "SwitchOff.mkv"
    _write_file(src_off, b"S" * 2000)
    hid_off = _seed_history(
        src=src_off,
        dest=Path("/new-target/SwitchOff/SwitchOff.mkv"),
        dest_storage="openlist-1",
        dest_fileitem={"storage": "openlist-1", "path": "/new-target/SwitchOff/SwitchOff.mkv", "size": 2000},
        title="SwitchOff", downloader="qb", download_hash="h-sw-off",
    )
    _seed_history(
        src=tmp_path / "lm.mkv",
        dest=Path("/u/LateMapped/LateMapped.mkv"),
        dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/LateMapped/LateMapped.mkv", "size": 2000},
        title="LateMapped", downloader=None, download_hash=None, add_download_file=False,
    )
    qb = _FakeQbClient()
    qb.add_torrent(thash="h-sw-off", name="SwitchOff", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "SwitchOff/SwitchOff.mkv", "size": 2000, "priority": 1}])
    dl_helper = _FakeDownloaderHelper()
    dl_helper.register("qb", "qbittorrent", qb)

    clock_box = [time.time() + 10.0]
    plugin, _ = _make_cloud_plugin(chain, dl_helper=dl_helper, clock_box=clock_box)
    plugin._download_roots = (dl_root.as_posix(),)
    saved1 = plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm", storage="openlist-1", cloud_prefix="/all"),
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="openlist-1", cloud_prefix="/dedicated"),
    ])
    mid_movies = next(m.mapping_id for m in saved1 if m.plex_prefix == "/plex/strm/movies")
    plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"], cloud_delete_enabled=True)

    # 1. 重叠映射命中更具体的 /plex/strm/movies -> /dedicated
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-ov", "/plex/strm/movies/Overlap/Overlap.mkv.strm", title="Overlap")])
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/dedicated/Overlap/Overlap.mkv") not in chain.files
    assert ("openlist-1", "/all/movies/Overlap/Overlap.mkv") in chain.files

    # 2. 只删本地版本时网盘不动
    plugin._linked_cleanup.accept_events("id:srv1", [
        IntegrationEvent(
            event_id="ev-local-only", type="media.deleted", time=int(clock_box[0]),
            item=IntegrationEventItem(type="movie", title="LocalOnly", year=2024),
            deleted_parts=[IntegrationEventPart(path="/plex/strm/movies/LocalOnly/LocalOnly.mkv", kind="local", size=2000)],
            remaining_parts=[IntegrationEventPart(path="/plex/strm/movies/LocalOnly/LocalOnly.mkv.strm", kind="strm", size=2000)],
        )
    ])
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/dedicated/LocalOnly/LocalOnly.mkv") in chain.files

    # 3. 新增无关对应 -> KeepRunning 不受影响；新增更具体子目录对应 -> 覆盖到的 SubShow 作废；给无对应任务补配对应 -> LateMapped 作废
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event("ev-keep-run", "/plex/strm/movies/KeepRunning/KeepRunning.mkv.strm", title="KeepRunning"),
        _strm_event("ev-child-cov", "/plex/strm/archive/SubShow/S01E01.mkv.strm", title="SubShow"),
        _strm_event("ev-late-map", "/plex/late/LateMapped/LateMapped.mkv.strm", title="LateMapped"),
    ])
    saved2 = plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm", storage="openlist-1", cloud_prefix="/all"),
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="openlist-1", cloud_prefix="/dedicated"),
        CloudPathMappingInput(plex_prefix="/plex/strm/archive", storage="u115-1", cloud_prefix="/archive"),
        CloudPathMappingInput(plex_prefix="/plex/late", storage="openlist-1", cloud_prefix="/late"),
        CloudPathMappingInput(plex_prefix="/plex/other", storage="u115-1", cloud_prefix="/other"),
    ])
    assert next(m.mapping_id for m in saved2 if m.plex_prefix == "/plex/strm/movies") == mid_movies
    assert plugin._linked_cleanup.invalidate_mapping_cloud_tasks() == 2
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/dedicated/KeepRunning/KeepRunning.mkv") not in chain.files
    assert ("openlist-1", "/all/archive/SubShow/S01E01.mkv") in chain.files
    assert ("u115-1", "/u/LateMapped/LateMapped.mkv") in chain.files

    # 4. 修改用到的那条对应 -> 仅作废它的待办，提示写「网盘文件未删除」，不写「无需处理」
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-stale-map", "/plex/strm/movies/Stale/Stale.mkv.strm", title="Stale")])
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="openlist-1", cloud_prefix="/new-target"),
    ])
    assert plugin._linked_cleanup.invalidate_mapping_cloud_tasks() == 1
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/dedicated/Stale/Stale.mkv") in chain.files
    stale_act = next(a for a in plugin.get_status().linked_cleanup.recent_activities if "Stale" in a.title)
    assert "网盘文件未删除" in stale_act.summary and "无需处理" not in stale_act.summary

    # 5. 停用整个插件不作废待办；关「删除网盘文件」作废并写「已停止，还有 2 个网盘文件未删除」，重开不再删旧文件
    chain.add_file("openlist-1", "/new-target/PendA/PendA.mkv", size=2000)
    chain.add_file("openlist-1", "/new-target/PendB/PendB.mkv", size=2000)
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event("ev-pa", "/plex/strm/movies/PendA/PendA.mkv.strm", title="PendA", request_id="req-pend"),
        _strm_event("ev-pb", "/plex/strm/movies/PendB/PendB.mkv.strm", title="PendB", request_id="req-pend"),
    ])
    plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=False, plugin_enabled=False)
    assert len([t for t in plugin.get_status().linked_cleanup.tasks if t.kind == "cloud_delete"]) == 2

    plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"], cloud_delete_enabled=False, plugin_enabled=True)
    assert [t for t in plugin.get_status().linked_cleanup.tasks if t.kind == "cloud_delete"] == []
    assert any("已停止，还有 2 个网盘文件未删除" in a.summary for a in plugin.get_status().linked_cleanup.recent_activities)

    # 关开关期间本地联动清理照常清本地源、种子与整理记录
    before_cloud_calls = len(chain.strict_calls) + len(chain.list_calls) + len(chain.delete_calls)
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-sw-off", "/plex/strm/movies/SwitchOff/SwitchOff.strm", title="SwitchOff")])
    plugin._linked_cleanup.process_pending()
    assert (len(chain.strict_calls) + len(chain.list_calls) + len(chain.delete_calls)) == before_cloud_calls
    assert ("openlist-1", "/new-target/SwitchOff/SwitchOff.mkv") in chain.files
    assert not src_off.exists() and "h-sw-off" not in qb.torrents and TransferHistoryOper().get(hid_off) is None

    plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"], cloud_delete_enabled=True, plugin_enabled=True)
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/new-target/PendA/PendA.mkv") in chain.files
    assert ("openlist-1", "/new-target/PendB/PendB.mkv") in chain.files


def test_history_cloud_delete_without_mapping_size_rules_and_dual_switch_dedup(tmp_path: Path) -> None:
    """无对应按整理记录直删：115 旧记录源大小准放行、缺大小不拒删、两侧不等才停；双开离线续做与动态同集只算 1 项。"""
    chain = _FakeCloudChain()
    chain.add_file("openlist-1", "/115/movies/HistCloudOk (2024)/HistCloudOk (2024).mkv", size=4096)
    chain.add_file("openlist-1", "/115/movies/HistCloudDiff (2024)/HistCloudDiff (2024).mkv", size=9999)
    chain.add_file("u115-1", "/115/movies/Old115Fast (2024)/Old115Fast (2024).mkv", size=3412345)
    chain.add_file("openlist-1", "/115/movies/NoCloudSize (2024)/NoCloudSize (2024).mkv", size=None)

    base_ts = time.time() - 3600.0
    _seed_dated_history(
        src=tmp_path / "s1.mkv", dest=Path("/115/movies/HistCloudOk (2024)/HistCloudOk (2024).mkv"), date_ts=base_ts,
        src_storage="local", src_fileitem={"storage": "local", "path": (tmp_path / "s1.mkv").as_posix(), "size": 4096},
        dest_storage="openlist-1", dest_fileitem={"storage": "openlist-1", "path": "/115/movies/HistCloudOk (2024)/HistCloudOk (2024).mkv", "size": 4096},
        title="HistCloudOk", year="2024", downloader=None, download_hash=None, add_download_file=False, image="https://img/hc.jpg",
    )
    _seed_dated_history(
        src=tmp_path / "s2.mkv", dest=Path("/115/movies/HistCloudDiff (2024)/HistCloudDiff (2024).mkv"), date_ts=base_ts,
        src_storage="local", src_fileitem={"storage": "local", "path": (tmp_path / "s2.mkv").as_posix(), "size": 4096},
        dest_storage="openlist-1", dest_fileitem={"storage": "openlist-1", "path": "/115/movies/HistCloudDiff (2024)/HistCloudDiff (2024).mkv", "size": 4096},
        title="HistCloudDiff", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    _seed_dated_history(
        src=tmp_path / "s3.mkv", dest=Path("/115/movies/Old115Fast (2024)/Old115Fast (2024).mkv"), date_ts=base_ts,
        src_storage="local", src_fileitem={"storage": "local", "path": (tmp_path / "s3.mkv").as_posix(), "size": 3412345},
        dest_storage="u115-1", dest_fileitem={"storage": "u115-1", "path": "/115/movies/Old115Fast (2024)/Old115Fast (2024).mkv", "size": 3400000},
        title="Old115Fast", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    _seed_dated_history(
        src=tmp_path / "s4.mkv", dest=Path("/115/movies/NoCloudSize (2024)/NoCloudSize (2024).mkv"), date_ts=base_ts,
        src_storage="local", src_fileitem={"storage": "local", "path": (tmp_path / "s4.mkv").as_posix(), "size": 4096},
        dest_storage="openlist-1", dest_fileitem={"storage": "openlist-1", "path": "/115/movies/NoCloudSize (2024)/NoCloudSize (2024).mkv", "size": 4096},
        title="NoCloudSize", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )

    plugin, _ = _make_cloud_plugin(chain)
    plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True)
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event("ev-h-ok", "/any/external/strm/HistCloudOk (2024)/HistCloudOk (2024).strm", title="HistCloudOk"),
        _strm_event("ev-h-diff", "/any/external/strm/HistCloudDiff (2024)/HistCloudDiff (2024).strm", title="HistCloudDiff"),
        _strm_event("ev-h-115", "/any/external/strm/Old115Fast (2024)/Old115Fast (2024).strm", size=3412345, title="Old115Fast"),
        _strm_event("ev-h-nosz", "/any/external/strm/NoCloudSize (2024)/NoCloudSize (2024).strm", title="NoCloudSize"),
    ])
    plugin._linked_cleanup.process_pending()

    assert ("openlist-1", "/115/movies/HistCloudOk (2024)/HistCloudOk (2024).mkv") not in chain.files
    assert ("u115-1", "/115/movies/Old115Fast (2024)/Old115Fast (2024).mkv") not in chain.files
    assert ("openlist-1", "/115/movies/NoCloudSize (2024)/NoCloudSize (2024).mkv") not in chain.files
    assert ("openlist-1", "/115/movies/HistCloudDiff (2024)/HistCloudDiff (2024).mkv") in chain.files
    assert any("HistCloudDiff" in a.title and "大小" in a.reason for a in plugin.get_status().linked_cleanup.attention_items)
    act = next(a for a in plugin.get_status().linked_cleanup.recent_activities if "HistCloudOk" in a.title)
    assert act.poster == "https://img/hc.jpg" and act.freed_bytes == 4096

    # 双开离线续做 + 同集动态只算 1 项
    dl_root = tmp_path / "dl-dual"
    s_both = dl_root / "HistBoth (2024).mkv"
    _write_file(s_both, b"R" * 4096)
    hid_both = _seed_dated_history(
        src=s_both, dest=Path("/115/movies/HistBoth (2024)/HistBoth (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="openlist-1",
        dest_fileitem={"storage": "openlist-1", "path": "/115/movies/HistBoth (2024)/HistBoth (2024).mkv", "size": 4096},
        title="HistBoth", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.add_file("openlist-1", "/115/movies/HistBoth (2024)/HistBoth (2024).mkv", size=4096)
    chain.openlist_fail_storages.add("openlist-1")
    clock_box = [time.time() + 10.0]
    p_both, _ = _make_cloud_plugin(chain, clock_box=clock_box)
    p_both._download_roots = (dl_root.as_posix(),)
    p_both._linked_cleanup.configure(enabled=True, protected_tags=["H&R"], cloud_delete_enabled=True)
    p_both._linked_cleanup.accept_events("id:srv1", [
        _strm_event("ev-both-1", "/any/strm/HistBoth (2024)/HistBoth (2024).strm", title="HistBoth", request_id="req-both-1")
    ])
    p_both._linked_cleanup.process_pending()
    assert not s_both.exists() and TransferHistoryOper().get(hid_both) is None
    assert ("openlist-1", "/115/movies/HistBoth (2024)/HistBoth (2024).mkv") in chain.files
    assert len(p_both.get_status().linked_cleanup.tasks) == 1

    chain.openlist_fail_storages.clear()
    clock_box[0] += 60.0
    p_both._linked_cleanup.process_pending()
    assert ("openlist-1", "/115/movies/HistBoth (2024)/HistBoth (2024).mkv") not in chain.files
    assert p_both.get_status().linked_cleanup.tasks == []
    both_acts = [a for a in p_both.get_status().linked_cleanup.recent_activities if a.title == "HistBoth"]
    assert len(both_acts) == 1 and both_acts[0].item_count == 1


def test_mapping_priority_extension_strm_exclusion_and_multi_history_cross_dir_guard(tmp_path: Path) -> None:
    """目录对应优先；带扩展名完整匹配；排除 .strm；无对应且缺大小时跨目录/跨盘多记录停下提示配对应，同目录换后缀或已知大小照删。"""
    chain = _FakeCloudChain()
    base_ts = time.time() - 3600.0
    dl_root = tmp_path / "dl"

    # 1. 目录对应优先：u115 有 4K 整理记录与本地源，openlist 配了 1080p 对应 -> 只删 openlist 1080p，不动 u115 与本地源
    src_4k = dl_root / "Foo.4K.mkv"
    _write_file(src_4k, b"4" * 5000)
    hid_4k = _seed_dated_history(
        src=src_4k, dest=Path("/4k/Foo (2024)/Foo (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/4k/Foo (2024)/Foo (2024).mkv", "size": 5000},
        title="Foo", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.add_file("u115-1", "/4k/Foo (2024)/Foo (2024).mkv", size=5000)
    chain.add_file("openlist-1", "/1080p/Foo (2024)/Foo (2024).mkv", size=2000)

    # 2. 带扩展名 STRM（Bar.mp4.strm）绝不匹配 Bar.mkv 记录
    src_bar = dl_root / "Bar.mkv"
    _write_file(src_bar, b"B" * 3000)
    hid_bar = _seed_dated_history(
        src=src_bar, dest=Path("/u/Bar (2024)/Bar (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/Bar (2024)/Bar (2024).mkv", "size": 3000},
        title="Bar", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.add_file("u115-1", "/u/Bar (2024)/Bar (2024).mkv", size=3000)

    # 3. 排除网盘 .strm 候选与目标为 .strm 的整理记录
    chain.add_file("openlist-1", "/1080p/MixStrm (2024)/MixStrm (2024).mkv", size=2000)
    chain.add_file("openlist-1", "/1080p/MixStrm (2024)/MixStrm (2024).strm", size=80)
    chain.add_file("openlist-1", "/1080p/OnlyStrm (2024)/OnlyStrm (2024).strm", size=80)
    _seed_dated_history(
        src=tmp_path / "st.strm", dest=Path("/u/RecStrm (2024)/RecStrm (2024).strm"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/RecStrm (2024)/RecStrm (2024).strm", "size": 80},
        title="RecStrm", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.add_file("u115-1", "/u/RecStrm (2024)/RecStrm (2024).strm", size=80)

    # 4a. 同目录洗版换后缀（mkv 已删，mp4 仍在），缺大小也照删
    _seed_dated_history(
        src=tmp_path / "u1.mkv", dest=Path("/u/Upgraded (2024)/Upgraded (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/Upgraded (2024)/Upgraded (2024).mkv", "size": 3000},
        title="Upgraded", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    _seed_dated_history(
        src=tmp_path / "u2.mp4", dest=Path("/u/Upgraded (2024)/Upgraded (2024).mp4"), date_ts=base_ts + 60,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/Upgraded (2024)/Upgraded (2024).mp4", "size": 3500},
        title="Upgraded", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.add_file("u115-1", "/u/Upgraded (2024)/Upgraded (2024).mp4", size=3500)

    # 4b. 同目录两条都还在 -> 停下
    _seed_dated_history(
        src=tmp_path / "b1.mkv", dest=Path("/u/BothLive (2024)/BothLive (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/BothLive (2024)/BothLive (2024).mkv", "size": 3000},
        title="BothLive", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    _seed_dated_history(
        src=tmp_path / "b2.mp4", dest=Path("/u/BothLive (2024)/BothLive (2024).mp4"), date_ts=base_ts + 60,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/BothLive (2024)/BothLive (2024).mp4", "size": 3500},
        title="BothLive", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.add_file("u115-1", "/u/BothLive (2024)/BothLive (2024).mkv", size=3000)
    chain.add_file("u115-1", "/u/BothLive (2024)/BothLive (2024).mp4", size=3500)

    # 4c. 跨目录多记录（1080p 早已不在，只剩 4K）且 STRM 大小未知 -> 绝不能改删 4K，必须停下提示配目录对应！
    _seed_dated_history(
        src=tmp_path / "cd1.mkv", dest=Path("/1080p/CrossDir (2024)/CrossDir (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/1080p/CrossDir (2024)/CrossDir (2024).mkv", "size": 2000},
        title="CrossDir", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    _seed_dated_history(
        src=tmp_path / "cd2.mkv", dest=Path("/4k/CrossDir (2024)/CrossDir (2024).mkv"), date_ts=base_ts + 60,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/4k/CrossDir (2024)/CrossDir (2024).mkv", "size": 8000},
        title="CrossDir", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.add_file("u115-1", "/4k/CrossDir (2024)/CrossDir (2024).mkv", size=8000)

    # 4d. 跨目录多记录但 STRM 大小已知（匹配唯一大小）-> 照常删除
    _seed_dated_history(
        src=tmp_path / "ks1.mkv", dest=Path("/dir-a/KnownSz (2024)/KnownSz (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/dir-a/KnownSz (2024)/KnownSz (2024).mkv", "size": 7777},
        title="KnownSz", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    _seed_dated_history(
        src=tmp_path / "ks2.mkv", dest=Path("/dir-b/KnownSz (2024)/KnownSz (2024).mkv"), date_ts=base_ts + 60,
        src_storage="local", dest_storage="openlist-1",
        dest_fileitem={"storage": "openlist-1", "path": "/dir-b/KnownSz (2024)/KnownSz (2024).mkv", "size": 7777},
        title="KnownSz", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.add_file("openlist-1", "/dir-b/KnownSz (2024)/KnownSz (2024).mkv", size=7777)

    plugin, _ = _make_cloud_plugin(chain)
    plugin._download_roots = (dl_root.as_posix(),)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm-1080p", storage="openlist-1", cloud_prefix="/1080p")
    ])
    plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"], cloud_delete_enabled=True)

    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event("ev-p1", "/plex/strm-1080p/Foo (2024)/Foo (2024).strm", title="Foo"),
        _strm_event("ev-ext", "/unmapped/Bar (2024)/Bar (2024).mp4.strm", title="Bar"),
        _strm_event("ev-mix", "/plex/strm-1080p/MixStrm (2024)/MixStrm (2024).strm", title="MixStrm"),
        _strm_event("ev-onlys", "/plex/strm-1080p/OnlyStrm (2024)/OnlyStrm (2024).strm", title="OnlyStrm"),
        _strm_event("ev-recs", "/unmapped/RecStrm (2024)/RecStrm (2024).strm", title="RecStrm"),
        _strm_event("ev-upg", "/unmapped/Upgraded (2024)/Upgraded (2024).strm", title="Upgraded"),
        _strm_event("ev-both", "/unmapped/BothLive (2024)/BothLive (2024).strm", title="BothLive"),
        _strm_event("ev-xdir", "/unmapped/CrossDir (2024)/CrossDir (2024).strm", size=None, title="CrossDir"),
        _strm_event("ev-ksz", "/unmapped/KnownSz (2024)/KnownSz (2024).strm", size=7777, title="KnownSz"),
    ])
    plugin._linked_cleanup.process_pending()

    assert ("openlist-1", "/1080p/Foo (2024)/Foo (2024).mkv") not in chain.files
    assert ("u115-1", "/4k/Foo (2024)/Foo (2024).mkv") in chain.files
    assert src_4k.exists() and TransferHistoryOper().get(hid_4k) is not None
    assert ("u115-1", "/u/Bar (2024)/Bar (2024).mkv") in chain.files
    assert src_bar.exists() and TransferHistoryOper().get(hid_bar) is not None
    assert ("openlist-1", "/1080p/MixStrm (2024)/MixStrm (2024).mkv") not in chain.files
    assert ("openlist-1", "/1080p/MixStrm (2024)/MixStrm (2024).strm") in chain.files
    assert ("openlist-1", "/1080p/OnlyStrm (2024)/OnlyStrm (2024).strm") in chain.files
    assert ("u115-1", "/u/RecStrm (2024)/RecStrm (2024).strm") in chain.files
    assert ("u115-1", "/u/Upgraded (2024)/Upgraded (2024).mp4") not in chain.files
    assert ("u115-1", "/u/BothLive (2024)/BothLive (2024).mkv") in chain.files
    assert ("u115-1", "/u/BothLive (2024)/BothLive (2024).mp4") in chain.files
    assert ("u115-1", "/4k/CrossDir (2024)/CrossDir (2024).mkv") in chain.files
    assert any("CrossDir" in a.title and "目录对应" in a.reason for a in plugin.get_status().linked_cleanup.attention_items)
    assert ("openlist-1", "/dir-b/KnownSz (2024)/KnownSz (2024).mkv") not in chain.files


def test_remaining_strm_both_lines_dual_retransfer_stop_guard_and_alipan_non_root(tmp_path: Path) -> None:
    """留存 STRM 同时保护网盘与本地清理（含无关版本照删）；双开离线期间重整理两端均不删；发删前停手拦截；阿里云盘非根目录先查目录项再列。"""
    chain = _FakeCloudChain()
    base_ts = time.time() - 3600.0
    dl_root = tmp_path / "dl"

    # A. 映射分支留存同文件 STRM（双开）：网盘文件与本地源文件、种子、整理记录全部保留，且零网盘请求
    src_same = dl_root / "qb" / "Same" / "Same.mkv"
    _write_file(src_same, b"S" * 2000)
    hid_same = _seed_dated_history(
        src=src_same, dest=Path("/shared/Same (2024)/Same (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="openlist-1",
        dest_fileitem={"storage": "openlist-1", "path": "/shared/Same (2024)/Same (2024).mkv", "size": 2000},
        title="Same", year="2024", downloader="qb", download_hash="h-same",
    )
    chain.add_file("openlist-1", "/shared/Same (2024)/Same (2024).mkv", size=2000)

    # B. 无映射分支留存同名未知大小 STRM（双开）：网盘与本地清理均拒删并提示配目录对应，4K 本地源与种子完好
    src_hs = dl_root / "qb" / "HistSame" / "HistSame.mkv"
    _write_file(src_hs, b"H" * 3000)
    hid_hs = _seed_dated_history(
        src=src_hs, dest=Path("/u/HistSame (2024)/HistSame (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/HistSame (2024)/HistSame (2024).mkv", "size": 3000},
        title="HistSame", year="2024", downloader="qb", download_hash="h-hs",
    )
    chain.add_file("u115-1", "/u/HistSame (2024)/HistSame (2024).mkv", size=3000)

    # C. 无关留存版本（不同扩展名 / 明确不同大小）：网盘与本地清理照常清净
    src_hd = dl_root / "qb" / "HistDiffSz" / "HistDiffSz.mkv"
    _write_file(src_hd, b"D" * 3000)
    hid_hd = _seed_dated_history(
        src=src_hd, dest=Path("/u/HistDiffSz (2024)/HistDiffSz (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/HistDiffSz (2024)/HistDiffSz (2024).mkv", "size": 3000},
        title="HistDiffSz", year="2024", downloader="qb", download_hash="h-hd",
    )
    chain.add_file("u115-1", "/u/HistDiffSz (2024)/HistDiffSz (2024).mkv", size=3000)
    chain.add_file("openlist-1", "/shared/DiffExt (2024)/DiffExt (2024).mp4", size=2000)
    chain.add_file("openlist-1", "/shared/DiffExt (2024)/DiffExt (2024).mkv", size=4000)

    # D. 阿里云盘非根目录
    chain.add_file("alipan-1", "/ali/movies/AliHit (2024)/AliHit (2024).mkv", size=2048)

    qb = _FakeQbClient()
    for th, name, rel, sz in (
        ("h-same", "Same", "Same/Same.mkv", 2000),
        ("h-hs", "HistSame", "HistSame/HistSame.mkv", 3000),
        ("h-hd", "HistDiffSz", "HistDiffSz/HistDiffSz.mkv", 3000),
    ):
        qb.add_torrent(thash=th, name=name, save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": rel, "size": sz, "priority": 1}])
    dl_helper = _FakeDownloaderHelper()
    dl_helper.register("qb", "qbittorrent", qb)

    clock_box = [time.time() + 10.0]
    plugin, _ = _make_cloud_plugin(chain, dl_helper=dl_helper, clock_box=clock_box)
    plugin._download_roots = (dl_root.as_posix(),)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/old", storage="openlist-1", cloud_prefix="/shared"),
        CloudPathMappingInput(plex_prefix="/plex/new", storage="openlist-1", cloud_prefix="/shared"),
        CloudPathMappingInput(plex_prefix="/plex/ali", storage="alipan-1", cloud_prefix="/ali"),
    ])
    plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"], cloud_delete_enabled=True)

    # A. 映射留存同一网盘文件 -> 0 网盘请求、网盘与本地源/种子/记录全保留
    before_req = len(chain.strict_calls) + len(chain.list_calls) + len(chain.delete_calls)
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event(
            "ev-rem-same", "/plex/old/Same (2024)/Same (2024).strm", title="Same",
            remaining_parts=[IntegrationEventPart(path="/plex/new/Same (2024)/Same (2024).mkv.strm", kind="strm")],
        ),
    ])
    plugin._linked_cleanup.process_pending()
    assert (len(chain.strict_calls) + len(chain.list_calls) + len(chain.delete_calls)) == before_req
    assert ("openlist-1", "/shared/Same (2024)/Same (2024).mkv") in chain.files
    assert src_same.exists() and "h-same" in qb.torrents and TransferHistoryOper().get(hid_same) is not None
    assert any("另一个版本还在用这份网盘文件" in a.summary for a in plugin.get_status().linked_cleanup.recent_activities)

    # B/C/D：无映射留存同名未知大小双线均保住；无关留存版本双线均清净；阿里非根目录正常删
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event(
            "ev-rem-diffext", "/plex/old/DiffExt (2024)/DiffExt (2024).mp4.strm", title="DiffExt",
            remaining_parts=[IntegrationEventPart(path="/plex/old/DiffExt (2024)/DiffExt (2024).mkv.strm", kind="strm")],
        ),
        _strm_event(
            "ev-rem-hs", "/unmapped/HistSame (2024)/HistSame (2024).strm", title="HistSame",
            remaining_parts=[IntegrationEventPart(path="/other/HistSame (2024)/HistSame (2024).strm", kind="strm", size=None)],
        ),
        _strm_event(
            "ev-rem-hd", "/unmapped/HistDiffSz (2024)/HistDiffSz (2024).strm", size=3000, title="HistDiffSz",
            remaining_parts=[IntegrationEventPart(path="/other/HistDiffSz (2024)/HistDiffSz (2024).strm", kind="strm", size=9000)],
        ),
        _strm_event("ev-ali-hit", "/plex/ali/movies/AliHit (2024)/AliHit (2024).strm", title="AliHit"),
        _strm_event("ev-ali-gone", "/plex/ali/movies/NoSuchDir (2024)/NoSuchDir (2024).strm", title="NoSuchDir"),
    ])
    plugin._linked_cleanup.process_pending()

    assert ("openlist-1", "/shared/DiffExt (2024)/DiffExt (2024).mp4") not in chain.files
    assert ("openlist-1", "/shared/DiffExt (2024)/DiffExt (2024).mkv") in chain.files
    assert ("u115-1", "/u/HistSame (2024)/HistSame (2024).mkv") in chain.files
    assert src_hs.exists() and "h-hs" in qb.torrents and TransferHistoryOper().get(hid_hs) is not None
    hs_atts = [a for a in plugin.get_status().linked_cleanup.attention_items if "HistSame" in a.title]
    assert len(hs_atts) == 1 and "目录对应" in hs_atts[0].reason
    assert ("u115-1", "/u/HistDiffSz (2024)/HistDiffSz (2024).mkv") not in chain.files
    assert not src_hd.exists() and "h-hd" not in qb.torrents and TransferHistoryOper().get(hid_hd) is None
    assert ("alipan-1", "/ali/movies/AliHit (2024)/AliHit (2024).mkv") not in chain.files
    assert not any(c[1] == "/ali/movies/NoSuchDir (2024)" for c in chain.list_calls)
    assert any("NoSuchDir" in a.title and "已不存在" in a.summary for a in plugin.get_status().linked_cleanup.recent_activities)

    # E. 双开时重新整理：事件 T 后重新整理了同路径同大小新源文件与新网盘文件，网盘先离线 ->
    #    本地清理不删新源也不核销新记录，网盘恢复后同样看到新记录不删新网盘文件！
    ev_ts = int(clock_box[0])
    src_rx_new = dl_root / "qb" / "ReXferDual" / "ReXferDual.mkv"
    _write_file(src_rx_new, b"N" * 4000)
    chain.add_file("u115-1", "/u/ReXferDual (2024)/ReXferDual (2024).mkv", size=4000)
    chain.add_file("openlist-1", "/shared/ReXferMap (2024)/ReXferMap (2024).mkv", size=4000)
    # 模拟事件延迟送达期间已完成重新整理（记录时间晚于事件时刻 T）
    hid_rx_new = _seed_dated_history(
        src=src_rx_new, dest=Path("/u/ReXferDual (2024)/ReXferDual (2024).mkv"), date_ts=ev_ts + 120,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/ReXferDual (2024)/ReXferDual (2024).mkv", "size": 4000},
        title="ReXferDual", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    _seed_dated_history(
        src=tmp_path / "rx_map.mkv", dest=Path("/shared/ReXferMap (2024)/ReXferMap (2024).mkv"), date_ts=ev_ts + 120,
        src_storage="local", dest_storage="openlist-1",
        dest_fileitem={"storage": "openlist-1", "path": "/shared/ReXferMap (2024)/ReXferMap (2024).mkv", "size": 4000},
        title="ReXferMap", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.u115_cooldown_storages.add("u115-1")
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event("ev-rx-dual", "/unmapped/ReXferDual (2024)/ReXferDual (2024).mkv.strm", size=4000, title="ReXferDual", event_time=ev_ts),
        _strm_event("ev-rx-map", "/plex/old/ReXferMap (2024)/ReXferMap (2024).mkv.strm", size=4000, title="ReXferMap", event_time=ev_ts),
    ])
    plugin._linked_cleanup.process_pending()
    # 离线期间本地任务已作废，新源文件与新整理记录均未被删
    assert src_rx_new.exists() and TransferHistoryOper().get(hid_rx_new) is not None
    assert ("openlist-1", "/shared/ReXferMap (2024)/ReXferMap (2024).mkv") in chain.files

    # 网盘恢复 -> 网盘任务同样识别到新记录并作废，新网盘文件完好
    chain.u115_cooldown_storages.clear()
    clock_box[0] += 610.0
    plugin._linked_cleanup.process_pending()
    assert ("u115-1", "/u/ReXferDual (2024)/ReXferDual (2024).mkv") in chain.files
    assert src_rx_new.exists() and TransferHistoryOper().get(hid_rx_new) is not None
    assert sum(1 for a in plugin.get_status().linked_cleanup.recent_activities if "已重新整理，未删除" in a.summary) >= 2

    # F. 发删前查询期间触发停止/忽略/修改映射及 on_task_bound 保存失败 -> 绝不发出 delete_file
    chain.add_file("openlist-1", "/shared/InFlightStop/InFlightStop.mkv", size=2000)
    chain.add_file("openlist-1", "/shared/InFlightIgnore/InFlightIgnore.mkv", size=2000)
    chain.add_file("openlist-1", "/shared/InFlightMapEdit/InFlightMapEdit.mkv", size=2000)
    stop_flag = {"stop": False}
    plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True)
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event("ev-stop", "/plex/old/InFlightStop/InFlightStop.mkv.strm", title="InFlightStop"),
        _strm_event("ev-ign", "/plex/old/InFlightIgnore/InFlightIgnore.mkv.strm", title="InFlightIgnore"),
        _strm_event("ev-maped", "/plex/old/InFlightMapEdit/InFlightMapEdit.mkv.strm", title="InFlightMapEdit"),
    ])
    ign_tid = next(t.task_id for t in plugin.get_status().linked_cleanup.tasks if "InFlightIgnore" in t.title)

    def _on_strict(_st: str, path: str) -> None:
        if "InFlightStop" in path:
            stop_flag["stop"] = True
        if "InFlightIgnore" in path:
            plugin._linked_cleanup.ignore_task(ign_tid)
        if "InFlightMapEdit" in path:
            plugin._linked_cleanup.cloud_delete.save_mappings([
                CloudPathMappingInput(plex_prefix="/plex/old", storage="openlist-1", cloud_prefix="/changed-midflight"),
                CloudPathMappingInput(plex_prefix="/plex/new", storage="openlist-1", cloud_prefix="/shared"),
                CloudPathMappingInput(plex_prefix="/plex/ali", storage="alipan-1", cloud_prefix="/ali"),
            ])

    chain.on_strict = _on_strict
    plugin._linked_cleanup.process_pending(should_stop=lambda: stop_flag["stop"])
    assert ("openlist-1", "/shared/InFlightStop/InFlightStop.mkv") in chain.files
    stop_flag["stop"] = False
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/shared/InFlightIgnore/InFlightIgnore.mkv") in chain.files
    assert ("openlist-1", "/shared/InFlightMapEdit/InFlightMapEdit.mkv") in chain.files
    assert not any("InFlightIgnore" in p or "InFlightMapEdit" in p for _, p in chain.delete_calls)

    chain.on_strict = None
    chain.add_file("u115-1", "/u/BindFail (2024)/BindFail (2024).mkv", size=3000)
    _seed_dated_history(
        src=tmp_path / "bf.mkv", dest=Path("/u/BindFail (2024)/BindFail (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/BindFail (2024)/BindFail (2024).mkv", "size": 3000},
        title="BindFail", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    bf_task = CleanupTask(
        task_id="cloud:bind-fail", kind="cloud_delete", title="BindFail", created_at=clock_box[0],
        part_path="/unmapped/BindFail (2024)/BindFail (2024).strm", part_kind="strm", cloud_source="history",
    )
    assert plugin._linked_cleanup.cloud_delete.execute_cloud_task(
        bf_task, depth=2, batch=CloudDeleteBatchState(), on_task_bound=lambda _t: False
    ) is None
    assert ("u115-1", "/u/BindFail (2024)/BindFail (2024).mkv") in chain.files


def test_cloud_mapping_api_candidates_preview_cache_errors_and_server_id_autofill() -> None:
    """管理接口权限与虚拟库/本地存储过滤；10 分钟子目录缓存；试算命中缺失且不删；每部剧取 1 条；Plex 报错；单台自动填 server_id、多台必带。"""
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    chain = _FakeCloudChain()
    chain.add_dir("openlist-1", "/cloud/movies/SubA")
    chain.add_dir("openlist-1", "/cloud/movies/SubB")
    chain.add_dir("alipan-1", "/ali/movies/SubAli")
    chain.add_file("openlist-1", "/cloud/movies/SubA/Hit (2024)/Hit (2024).mkv", size=2048)

    plex_state = {"fail_all": False, "all_calls": 0}

    def plex_handler(_h: str, path: str):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {
                "MediaContainer": {
                    "Directory": [
                        {
                            "key": "3", "title": "STRM Movies", "type": "movie",
                            "Location": [{"path": "/plex/strm/movies"}, {"path": "/cirvel/vlib/virtual-movies"}],
                        },
                        {
                            "key": "4", "title": "STRM Shows", "type": "show",
                            "Location": [{"path": "/plex/strm/shows"}],
                        },
                    ]
                }
            }
        if path == "/library/sections/3/all":
            plex_state["all_calls"] += 1
            if plex_state["fail_all"]:
                return 500, {}
            return 200, {
                "MediaContainer": {
                    "totalSize": 3, "size": 3,
                    "Metadata": [
                        {"ratingKey": "1", "Media": [{"id": 1, "Part": [{"file": "/plex/strm/movies/SubA/Hit (2024)/Hit (2024).mkv.strm"}]}]},
                        {"ratingKey": "2", "Media": [{"id": 2, "Part": [{"file": "/plex/strm/movies/SubA/Miss (2024)/Miss (2024).mkv.strm"}]}]},
                        {"ratingKey": "3", "Media": [{"id": 3, "Part": [{"file": "/cirvel/vlib/virtual-movies/V/V.strm"}]}]},
                    ],
                }
            }
        if path == "/library/sections/4/all":
            plex_state["all_calls"] += 1
            if plex_state["fail_all"]:
                return 500, {}
            return 200, {
                "MediaContainer": {
                    "totalSize": 4, "size": 4,
                    "Metadata": [
                        {"ratingKey": "101", "grandparentRatingKey": "sh-a", "Media": [{"id": 1, "Part": [{"file": "/plex/strm/shows/ShowA/S01/E01.mkv.strm"}]}]},
                        {"ratingKey": "102", "grandparentRatingKey": "sh-a", "Media": [{"id": 2, "Part": [{"file": "/plex/strm/shows/ShowA/S01/E02.mkv.strm"}]}]},
                        {"ratingKey": "103", "grandparentRatingKey": "sh-a", "Media": [{"id": 3, "Part": [{"file": "/plex/strm/shows/ShowA/S01/E03.mkv.strm"}]}]},
                        {"ratingKey": "201", "grandparentRatingKey": "sh-b", "Media": [{"id": 4, "Part": [{"file": "/plex/strm/shows/ShowB/S01/E01.mkv.strm"}]}]},
                    ],
                }
            }
        return 404, {}

    clock_box = [100000.0]
    plugin, _ = _make_cloud_plugin(chain, plex_handler=plex_handler, clock_box=clock_box)
    ms_configs = {"HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})}

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []
        plugin.init_plugin({"enabled": True, "linked_cleanup_enabled": False, "cloud_delete_enabled": True})
        try:
            plugin.refresh_servers_and_libraries()
            key = plugin.get_status().connection.plugin_key

            # 1. 普通用户调用 4 个映射接口一律 403
            user_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=False))
            assert user_client.get("/api/v1/plugin/Cirvel/cloud-mappings").status_code == 403
            assert user_client.get("/api/v1/plugin/Cirvel/cloud-mappings/candidates").status_code == 403
            assert user_client.post("/api/v1/plugin/Cirvel/cloud-mappings/preview", json={"plex_prefix": "/plex/strm/movies", "storage": "openlist-1", "cloud_prefix": "/cloud/movies"}).status_code == 403
            assert user_client.put("/api/v1/plugin/Cirvel/cloud-mappings", json={"mappings": []}).status_code == 403

            admin_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=True))
            st_resp = admin_client.post(_FIXTURE["status"]["path"], json={"server_uuid": known_uuid}, headers={_FIXTURE["header"]: key})
            assert st_resp.status_code == 200 and st_resp.json()["features"]["cloud_delete"] is True

            # 2. 候选列表排除虚拟库与本地存储，支持阿里非根目录浏览，10 分钟内复用同库 Plex 扫描
            c1 = admin_client.get(
                "/api/v1/plugin/Cirvel/cloud-mappings/candidates",
                params={"plex_server": "HomePlex", "plex_section_id": "3", "plex_parent": "/plex/strm/movies", "storage": "alipan-1", "cloud_parent": "/ali/movies"},
            ).json()["data"]
            assert [r["path"] for r in c1["plex_roots"] if r["library_id"] == "3"] == ["/plex/strm/movies"]
            assert c1["plex_subdirs"] == ["/plex/strm/movies/SubA"] and c1["plex_error"] is None
            assert all(s["id"] != "local" for s in c1["storages"])
            assert [d["path"] for d in c1["cloud_dirs"]] == ["/ali/movies/SubAli"]
            calls_after_c1 = plex_state["all_calls"]

            c2 = admin_client.get(
                "/api/v1/plugin/Cirvel/cloud-mappings/candidates",
                params={"plex_server": "HomePlex", "plex_section_id": "3", "plex_parent": "/plex/strm/movies/SubA"},
            ).json()["data"]
            assert c2["plex_subdirs"] == ["/plex/strm/movies/SubA/Hit (2024)", "/plex/strm/movies/SubA/Miss (2024)"]
            assert plex_state["all_calls"] == calls_after_c1

            # 3. 电影试算返回命中与缺失且绝不删文件；剧集试算每部剧只取 1 条样本
            p_mv = admin_client.post(
                "/api/v1/plugin/Cirvel/cloud-mappings/preview",
                json={"plex_prefix": "/plex/strm/movies/SubA", "storage": "openlist-1", "cloud_prefix": "/cloud/movies/SubA"},
            ).json()["data"]
            assert p_mv["sample_count"] == 2 and p_mv["matched_count"] == 1
            assert {it["status"] for it in p_mv["items"]} == {"matched", "missing"}
            assert chain.delete_calls == []

            p_show = admin_client.post(
                "/api/v1/plugin/Cirvel/cloud-mappings/preview",
                json={"plex_prefix": "/plex/strm/shows", "storage": "openlist-1", "cloud_prefix": "/cloud/shows", "sample_limit": 5},
            ).json()["data"]
            assert p_show["sample_count"] == 2
            assert [it["plex_path"] for it in p_show["items"]] == [
                "/plex/strm/shows/ShowA/S01/E01.mkv.strm",
                "/plex/strm/shows/ShowB/S01/E01.mkv.strm",
            ]

            # 4. Plex 失败时候选与试算均返回 plex_error
            plex_state["fail_all"] = True
            clock_box[0] += 700.0
            c_err = admin_client.get(
                "/api/v1/plugin/Cirvel/cloud-mappings/candidates",
                params={"plex_server": "HomePlex", "plex_section_id": "3", "plex_parent": "/plex/strm/movies"},
            ).json()["data"]
            assert c_err["plex_error"] and "失败" in c_err["plex_error"]
            p_err = admin_client.post(
                "/api/v1/plugin/Cirvel/cloud-mappings/preview",
                json={"plex_prefix": "/plex/strm/movies/SubA", "storage": "openlist-1", "cloud_prefix": "/cloud/movies/SubA"},
            ).json()["data"]
            assert p_err["plex_error"] and "失败" in p_err["plex_error"]
            plex_state["fail_all"] = False

            # 5. 拒绝虚拟库；单台 Plex 未传 server_id 时自动填入该服务器 ID，并通过 GET 回读验证
            bad_resp = admin_client.put(
                "/api/v1/plugin/Cirvel/cloud-mappings",
                json={"mappings": [{"plex_prefix": "/cirvel/vlib/virtual-movies", "storage": "openlist-1", "cloud_prefix": "/cloud/movies"}]},
            )
            assert bad_resp.status_code == 200 and bad_resp.json()["success"] is False

            save_resp = admin_client.put(
                "/api/v1/plugin/Cirvel/cloud-mappings",
                json={"mappings": [{"plex_prefix": "/plex/strm/movies/SubA", "storage": "openlist-1", "cloud_prefix": "/cloud/movies/SubA"}]},
            )
            assert save_resp.status_code == 200 and save_resp.json()["success"] is True
            assert len(save_resp.json()["data"]["mappings"]) == 1
            assert save_resp.json()["data"]["mappings"][0]["server_id"] == known_uuid

            get_resp = admin_client.get("/api/v1/plugin/Cirvel/cloud-mappings")
            assert get_resp.status_code == 200 and get_resp.json()["data"]["enabled"] is True
            assert get_resp.json()["data"]["mappings"][0]["plex_prefix"] == "/plex/strm/movies/SubA"

            # 6. 加入第二台 Plex 后：旧映射已绑定第一台，绝不会套到第二台；新保存不带 server_id 报错、带上通过
            plugin._servers["SecondPlex"] = PlexServerStatus(name="SecondPlex", host="http://plex2:32400", server_id="srv-uuid-2", online=True, libraries=[])
            assert plugin._linked_cleanup.cloud_delete.match_mapping("/plex/strm/movies/SubA/Hit (2024)/Hit (2024).mkv.strm", server_id="srv-uuid-2") is None
            assert plugin._linked_cleanup.cloud_delete.match_mapping("/plex/strm/movies/SubA/Hit (2024)/Hit (2024).mkv.strm", server_id=known_uuid) is not None

            no_sid = admin_client.put(
                "/api/v1/plugin/Cirvel/cloud-mappings",
                json={"mappings": [{"plex_prefix": "/plex/strm/movies/SubA", "storage": "openlist-1", "cloud_prefix": "/cloud/movies/SubA"}]},
            )
            assert no_sid.status_code == 200 and no_sid.json()["success"] is False and "服务器" in no_sid.json()["message"]

            with_sid = admin_client.put(
                "/api/v1/plugin/Cirvel/cloud-mappings",
                json={"mappings": [{"plex_prefix": "/plex/strm/movies/SubA", "storage": "openlist-1", "cloud_prefix": "/cloud/movies/SubA", "server_id": known_uuid}]},
            )
            assert with_sid.status_code == 200 and with_sid.json()["success"] is True
            assert with_sid.json()["data"]["mappings"][0]["server_id"] == known_uuid
        finally:
            plugin.stop_service()


def test_dual_enabled_same_deletion_same_reason_merges_attention_and_actions(tmp_path: Path):
    """联动清理与删网盘同时开启时，同一次删除同原因只出一条需要处理，忽略或重试对两边同时生效。"""
    base_ts = time.time() - 3600.0
    clock_box = [time.time() + 10.0]
    chain = _FakeCloudChain()
    dl_root = tmp_path / "dl"
    qb = _FakeQbClient()
    dl_helper = _FakeDownloaderHelper()
    dl_helper.register("qb", "qbittorrent", qb)

    plugin, _ = _make_cloud_plugin(chain, dl_helper=dl_helper, clock_box=clock_box)
    try:
        plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"], cloud_delete_enabled=True, plugin_enabled=True)
        ex = plugin._linked_cleanup.executor

        # 1. 永久阻断（真实 115 场景：无映射且留存同名 STRM，带与不带 request_id 均只合成一条，忽略一次即清干净）
        src_a = dl_root / "qb" / "DupBlockA" / "DupBlockA.mkv"
        _write_file(src_a, b"A" * 2048)
        chain.add_file("u115-1", "/u/DupBlockA (2024)/DupBlockA (2024).mkv", size=2048)
        _seed_dated_history(
            src=src_a, dest=Path("/u/DupBlockA (2024)/DupBlockA (2024).mkv"), date_ts=base_ts,
            src_storage="local", dest_storage="u115-1",
            dest_fileitem={"storage": "u115-1", "path": "/u/DupBlockA (2024)/DupBlockA (2024).mkv", "size": 2048},
            title="DupBlockA", year="2024", downloader="qb", download_hash="h-ba",
        )
        qb.add_torrent(thash="h-ba", name="DupBlockA", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "DupBlockA/DupBlockA.mkv", "size": 2048, "priority": 1}], completion_on=int(base_ts))

        src_b = dl_root / "qb" / "DupBlockB" / "DupBlockB.mkv"
        _write_file(src_b, b"B" * 2048)
        chain.add_file("u115-1", "/u/DupBlockB (2024)/DupBlockB (2024).mkv", size=2048)
        _seed_dated_history(
            src=src_b, dest=Path("/u/DupBlockB (2024)/DupBlockB (2024).mkv"), date_ts=base_ts,
            src_storage="local", dest_storage="u115-1",
            dest_fileitem={"storage": "u115-1", "path": "/u/DupBlockB (2024)/DupBlockB (2024).mkv", "size": 2048},
            title="DupBlockB", year="2024", downloader="qb", download_hash="h-bb",
        )
        qb.add_torrent(thash="h-bb", name="DupBlockB", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "DupBlockB/DupBlockB.mkv", "size": 2048, "priority": 1}], completion_on=int(base_ts))

        ev_no_req = _strm_event(
            "ev-dup-noreq", "/unmapped/DupBlockB (2024)/DupBlockB (2024).strm", title="DupBlockB",
            remaining_parts=[IntegrationEventPart(path="/other/DupBlockB (2024)/DupBlockB (2024).strm", kind="strm", size=None)],
        ).model_copy(update={"request_id": None})
        plugin._linked_cleanup.accept_events("id:srv1", [
            _strm_event(
                "ev-dup-req", "/unmapped/DupBlockA (2024)/DupBlockA (2024).strm", title="DupBlockA", request_id="req-dup-a",
                remaining_parts=[IntegrationEventPart(path="/other/DupBlockA (2024)/DupBlockA (2024).strm", kind="strm", size=None)],
            ),
            ev_no_req,
        ])
        plugin._linked_cleanup.process_pending()

        atts_a = [a for a in plugin.get_status().linked_cleanup.attention_items if "DupBlockA" in a.title]
        atts_b = [a for a in plugin.get_status().linked_cleanup.attention_items if "DupBlockB" in a.title]
        assert len(atts_a) == 1 and len(atts_b) == 1
        assert "目录对应" in atts_a[0].reason and "目录对应" in atts_b[0].reason
        assert plugin._linked_cleanup.ignore_task(atts_a[0].item_id) is True
        assert plugin._linked_cleanup.ignore_task(atts_b[0].item_id) is True
        assert plugin.get_status().linked_cleanup.attention_items == []

        # 2. 可重试双任务同一次删除同原因（带 request_id 与无 request_id）：合成 1 条且标题不误报“等 2 项”，重试与忽略同时作用到两边
        for suffix, req_id in (("withreq", "req-retry-1"), ("noreq", None)):
            ek = f"id:srv1:ev-defer-{suffix}"
            part = f"/plex/m/DualRetry_{suffix} (2024)/DualRetry_{suffix} (2024).strm"
            t_cloud = CleanupTask(
                task_id=f"cloud:{ek}:0", kind="cloud_delete", phase="waiting",
                title=f"DualRetry_{suffix}", created_at=clock_box[0], event_key=ek, request_id=req_id,
                server_key="id:srv1", part_path=part, part_kind="strm", part_size=4096,
                last_reason="同一临时原因，稍后重试", last_category="disk_offline", retry_after=clock_box[0] + 600.0,
            )
            t_plex = CleanupTask(
                task_id=f"plex:{ek}:0", kind="plex_delete", phase="waiting",
                title=f"DualRetry_{suffix}", created_at=clock_box[0] + 0.01, event_key=ek, request_id=req_id,
                server_key="id:srv1", part_path=part, part_kind="strm", part_size=4096,
                last_reason="同一临时原因，稍后重试", last_category="disk_offline", retry_after=clock_box[0] + 600.0,
            )
            ex.accept_tasks([t_cloud, t_plex])

            atts = [a for a in plugin.get_status().linked_cleanup.attention_items if a.title.startswith(f"DualRetry_{suffix}")]
            assert len(atts) == 1
            assert atts[0].title == f"DualRetry_{suffix}"
            assert atts[0].size == 4096 and atts[0].retryable is True

            assert plugin._linked_cleanup.retry_task_now(atts[0].item_id) is True
            assert ex.get_task(t_cloud.task_id).retry_after == 0.0  # type: ignore[union-attr]
            assert ex.get_task(t_plex.task_id).retry_after == 0.0  # type: ignore[union-attr]

            assert plugin._linked_cleanup.ignore_task(atts[0].item_id) is True
            assert ex.get_task(t_cloud.task_id) is None and ex.get_task(t_plex.task_id) is None
            assert ex.is_event_known(ek) is True

        # 3. 同一次删除不同原因：仍分别展示，忽略一条不影响另一条
        ek_diff = "id:srv1:ev-diff-reason"
        ex.accept_tasks([
            CleanupTask(
                task_id=f"cloud:{ek_diff}:0", kind="cloud_delete", phase="waiting",
                title="DiffReason", created_at=clock_box[0], event_key=ek_diff, request_id="req-diff",
                server_key="id:srv1", part_path="/plex/m/DiffReason/DiffReason.strm", part_kind="strm",
                last_reason="网盘限流", last_category="cloud_rate_limit", retry_after=clock_box[0] + 600.0,
            ),
            CleanupTask(
                task_id=f"plex:{ek_diff}:0", kind="plex_delete", phase="waiting",
                title="DiffReason", created_at=clock_box[0] + 0.01, event_key=ek_diff, request_id="req-diff",
                server_key="id:srv1", part_path="/plex/m/DiffReason/DiffReason.strm", part_kind="strm",
                last_reason="种子带保护标签", last_category="protected_tag", retry_after=clock_box[0] + 600.0,
            ),
        ])
        diff_atts = [a for a in plugin.get_status().linked_cleanup.attention_items if a.title == "DiffReason"]
        assert len(diff_atts) == 2
        cloud_att = next(a for a in diff_atts if a.reason == "网盘限流")
        assert plugin._linked_cleanup.ignore_task(cloud_att.item_id) is True
        remain = [a for a in plugin.get_status().linked_cleanup.attention_items if a.title == "DiffReason"]
        assert len(remain) == 1 and remain[0].reason == "种子带保护标签"
    finally:
        plugin.stop_service()
