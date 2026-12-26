"""
1F 按整理记录与目录对应安全删除网盘视频文件单测。

覆盖全部「必须守住」条目、R8 补充（整理记录直删与大小校验）以及四个管理员目录对应接口。
"""

from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import MagicMock, patch

import pytest

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.client import CirvelHttpClient, PlexServerEndpoint
from app.plugins.cirvel.cloud_delete import CloudStorageAdapter
from app.plugins.cirvel.downloader_bridge import DownloaderBridge
from app.plugins.cirvel.schemas import (
    CloudPathMappingInput,
    IntegrationEvent,
    IntegrationEventItem,
    IntegrationEventPart,
    PlexLibraryInfo,
    PlexServerStatus,
)
from app.schemas.exception import StorageQueryError
from app.schemas.file import FileItem
from app.schemas.system import MediaServerConf, StorageConf

from tests.v3.cirvel.test_hook_receiver import _FIXTURE, _StubAdapter, _mount_plugin
from tests.v3.cirvel.test_linked_cleanup import (
    _FakeDownloaderHelper,
    _FakeQbClient,
    _seed_history,
    _write_file,
)


class _FakeCloudChain:
    """可控的网盘 StorageChain 替身，统计每一次严格查询、列目录与单文件删除请求。"""

    def __init__(self) -> None:
        self.files: dict[tuple[str, str], FileItem] = {}
        self.dirs: set[tuple[str, str]] = set()
        self.strict_calls: list[tuple[str, str]] = []
        self.list_calls: list[tuple[str, str, bool]] = []
        self.delete_calls: list[tuple[str, str]] = []
        self.delete_media_file_calls: int = 0

        self.strict_errors: dict[tuple[str, str], Exception] = {}
        self.list_errors: dict[tuple[str, str], Exception] = {}
        self.empty_list_dirs: set[tuple[str, str]] = set()
        self.delete_errors: dict[tuple[str, str], Exception] = {}
        self.delete_fail_paths: set[tuple[str, str]] = set()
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
        )
        self.files[(storage, norm)] = item
        return item

    def get_file_item_strict(self, storage: str, path: Path) -> Optional[FileItem]:
        norm = path.as_posix().rstrip("/") or "/"
        self.strict_calls.append((storage, norm))
        if (storage, norm) in self.strict_errors:
            raise self.strict_errors[(storage, norm)]
        if (storage, norm) in self.files:
            return self.files[(storage, norm)].model_copy(deep=True)
        if (storage, norm) in self.dirs:
            return FileItem(storage=storage, type="dir", path=f"{norm}/", name=PurePosixPath(norm).name or "/")
        return None

    def list_files(self, fileitem: FileItem, recursion: bool = False) -> Optional[list[FileItem]]:
        norm = (fileitem.path or "/").rstrip("/") or "/"
        self.list_calls.append((fileitem.storage, norm, recursion))
        assert recursion is False, "严禁递归列网盘目录"
        if (fileitem.storage, norm) in self.list_errors:
            raise self.list_errors[(fileitem.storage, norm)]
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
                out.append(FileItem(storage=st, type="dir", path=f"{dp}/", name=PurePosixPath(dp).name))
        return out

    def delete_file(self, fileitem: FileItem) -> bool:
        norm = (fileitem.path or "").rstrip("/") or "/"
        self.delete_calls.append((fileitem.storage, norm))
        if self.on_delete is not None:
            self.on_delete(fileitem.storage, norm)
        if (fileitem.storage, norm) in self.delete_errors:
            raise self.delete_errors[(fileitem.storage, norm)]
        if (fileitem.storage, norm) in self.delete_fail_paths:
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
        return next((s for s in self._storages if s.id == storage or s.type == storage), None)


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
    ]
    adapter = CloudStorageAdapter(
        chain_factory=lambda: chain,
        helper_factory=lambda: _FakeStorageHelper(st_list),
    )

    def _sess():
        import requests
        s = requests.Session()
        s.mount("http://", _StubAdapter(plex_handler or (lambda _h, _p: (404, {}))))
        return s

    data_store = store if store is not None else {}
    now_box = clock_box if clock_box is not None else [10000.0]
    bridge = DownloaderBridge(helper_factory=lambda: dl_helper) if dl_helper is not None else None  # type: ignore[arg-type]
    plugin = Cirvel(
        http_client=CirvelHttpClient(session_factory=_sess),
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
) -> IntegrationEvent:
    return IntegrationEvent(
        event_id=eid,
        type="media.deleted",
        time=1766700000,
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
    """带扩展名 STRM 一正一反 + 查到文件夹拒删：走 get_file_item_strict，只调 delete_file，绝不列目录。"""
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

    # 2. 反例：不存在 -> 不删，进入需要处理写明原因（非重试）
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-ext-miss", "/plex/strm/movies/Ghost (2024)/Ghost (2024).mkv.strm", title="Ghost")])
    plugin._linked_cleanup.process_pending()
    assert len(chain.delete_calls) == 1
    assert any("Ghost" in a.title and not a.retryable for a in plugin.get_status().linked_cleanup.attention_items)

    # 3. 路径其实是文件夹 -> 拒删，写明原因
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-ext-dir", "/plex/strm/movies/DirTrap (2024)/DirTrap (2024).mkv.strm", title="DirTrap")])
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/cloud/movies/DirTrap (2024)/DirTrap (2024).mkv") in chain.dirs
    assert len(chain.delete_calls) == 1
    assert any("DirTrap" in a.title and "文件夹" in a.reason for a in plugin.get_status().linked_cleanup.attention_items)


def test_no_ext_strm_positive_negative_batch_list_once_ambiguous_empty_and_over_500() -> None:
    """不带扩展名 STRM：同目录一批只列一次、一正一反、重名两个不删、列表为空重试、超 500 项照常删、同名文件夹不删。"""
    chain = _FakeCloudChain()
    # A. 整季 3 集 + 保留第 4 集与字幕：同一目录只列 1 次
    for ep in ("S01E01", "S01E02", "S01E03", "S01E04"):
        chain.add_file("openlist-1", f"/cloud/tv/Show (2024)/Season 01/Show - {ep}.mkv", size=2000)
    chain.add_file("openlist-1", "/cloud/tv/Show (2024)/Season 01/Show - S01E01.srt", size=100)

    # B. 同名有两个视频文件（mkv + mp4）
    chain.add_file("openlist-1", "/cloud/movies/Twin (2024)/Twin (2024).mkv", size=3000)
    chain.add_file("openlist-1", "/cloud/movies/Twin (2024)/Twin (2024).mp4", size=3000)

    # C. 非空目录里没有对应视频（只有另一部片）
    chain.add_file("openlist-1", "/cloud/movies/Other (2024)/Other (2024).mkv", size=3000)

    # D. 同名其实是文件夹
    chain.add_dir("openlist-1", "/cloud/movies/OnlyDir (2024)/OnlyDir (2024)")
    chain.add_file("openlist-1", "/cloud/movies/OnlyDir (2024)/readme.txt", size=10)

    # E. 超过 500 项（共 650 个文件，目标在第 620 位）照常删
    for i in range(1, 651):
        chain.add_file("openlist-1", f"/cloud/movies/BigDir/Item_{i:04d}.mkv", size=1000 + i)

    clock_box = [10000.0]
    plugin, _ = _make_cloud_plugin(chain, clock_box=clock_box)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm/tv", storage="openlist-1", cloud_prefix="/cloud/tv"),
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="openlist-1", cloud_prefix="/cloud/movies"),
    ])
    plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True)

    # A. 同批删 3 集：list_files 对 Season 01 仅调用 1 次！
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event(f"ev-ep-{i}", f"/plex/strm/tv/Show (2024)/Season 01/Show - S01E0{i}.strm", item_type="episode", show_title="Show", season=1, episode=i, request_id="req-s1")
        for i in (1, 2, 3)
    ])
    plugin._linked_cleanup.process_pending()
    season_lists = [c for c in chain.list_calls if c[1] == "/cloud/tv/Show (2024)/Season 01"]
    assert len(season_lists) == 1
    assert all(("openlist-1", f"/cloud/tv/Show (2024)/Season 01/Show - S01E0{i}.mkv") not in chain.files for i in (1, 2, 3))
    assert ("openlist-1", "/cloud/tv/Show (2024)/Season 01/Show - S01E04.mkv") in chain.files
    assert ("openlist-1", "/cloud/tv/Show (2024)/Season 01/Show - S01E01.srt") in chain.files

    # B/C/D/E 一起跑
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
    assert att_by_title["Missing (2024)"].category == "cloud_ambiguous"
    assert "文件夹" in att_by_title["OnlyDir (2024)"].reason

    # F. 列表为空算没读到（重试），恢复后自动删掉
    chain.add_file("openlist-1", "/cloud/movies/EmptyRetry/EmptyRetry.mkv", size=1234)
    chain.empty_list_dirs.add(("openlist-1", "/cloud/movies/EmptyRetry"))
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-empty", "/plex/strm/movies/EmptyRetry/EmptyRetry.strm", title="EmptyRetry")])
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/cloud/movies/EmptyRetry/EmptyRetry.mkv") in chain.files
    assert len(plugin.get_status().linked_cleanup.tasks) == 1

    chain.empty_list_dirs.clear()
    clock_box[0] += 60.0
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/cloud/movies/EmptyRetry/EmptyRetry.mkv") not in chain.files
    assert plugin.get_status().linked_cleanup.tasks == []


def test_query_error_115_file_not_found_rate_limit_stop_batch_and_restart_resume() -> None:
    """查询出错与 115 限流 FileNotFoundError 均重试；遇到限流停整批不连续发请求；重启后接着删完。"""
    chain = _FakeCloudChain()
    for i in range(1, 5):
        chain.add_file("u115-1", f"/115/movies/M{i}/M{i}.mkv", size=2000)
    chain.add_file("u115-1", "/115/tv/Show/S01E01.mkv", size=2000)

    # M2 触发 429 限流 -> M3、M4 同批内绝不发请求！
    chain.strict_errors[("u115-1", "/115/movies/M2/M2.mkv")] = StorageQueryError("HTTP 429 Too Many Requests")
    # 115 列目录抛 FileNotFoundError -> 同样按出错/限流重试而非不存在！
    chain.list_errors[("u115-1", "/115/tv/Show")] = FileNotFoundError("【115】/115/tv/Show 检索出错！")

    store: dict[str, Any] = {}
    clock_box = [20000.0]
    p1, _ = _make_cloud_plugin(chain, store=store, clock_box=clock_box)
    p1._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm", storage="u115-1", cloud_prefix="/115")
    ])
    p1._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True)

    p1._linked_cleanup.accept_events("id:srv1", [
        _strm_event("ev-rl-1", "/plex/strm/movies/M1/M1.mkv.strm", title="M1"),
        _strm_event("ev-rl-2", "/plex/strm/movies/M2/M2.mkv.strm", title="M2"),
        _strm_event("ev-rl-3", "/plex/strm/movies/M3/M3.mkv.strm", title="M3"),
        _strm_event("ev-rl-4", "/plex/strm/movies/M4/M4.mkv.strm", title="M4"),
        _strm_event("ev-115-fnf", "/plex/strm/tv/Show/S01E01.strm", item_type="episode", show_title="Show", season=1, episode=1),
    ])
    p1._linked_cleanup.process_pending()

    # M1 删掉；M2 遇 429 停手 -> M3、M4 与 Show 本批绝没有向网盘发查询请求！
    assert ("u115-1", "/115/movies/M1/M1.mkv") not in chain.files
    assert ("u115-1", "/115/movies/M2/M2.mkv") in chain.files
    assert ("u115-1", "/115/movies/M3/M3.mkv") in chain.files
    assert ("u115-1", "/115/movies/M4/M4.mkv") in chain.files
    assert chain.strict_calls == [("u115-1", "/115/movies/M1/M1.mkv"), ("u115-1", "/115/movies/M2/M2.mkv")]
    assert chain.list_calls == []
    assert any(a.category == "cloud_rate_limit" for a in p1.get_status().linked_cleanup.attention_items)

    # 先解除 M2 限流但保留 Show 的 115 FileNotFoundError，并模拟 MoviePilot 重启加载持久化任务
    chain.strict_errors.clear()
    clock_box[0] += 600.0
    p2, _ = _make_cloud_plugin(chain, store=store, clock_box=clock_box)
    p2._linked_cleanup.load_persisted(
        raw_tasks=store.get("cleanup_tasks"),
        raw_processed_events=store.get("processed_event_ids"),
        raw_state_log=store.get("cleanup_state_log"),
        raw_cloud_mappings=store.get("cloud_mappings"),
    )
    p2._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True)
    p2._linked_cleanup.process_pending()
    # M2/M3/M4 全部补删完；Show 因 115 FileNotFoundError 留在任务中等待重试（不当成不存在）
    assert all(("u115-1", f"/115/movies/M{i}/M{i}.mkv") not in chain.files for i in range(1, 5))
    assert ("u115-1", "/115/tv/Show/S01E01.mkv") in chain.files
    assert len(p2.get_status().linked_cleanup.tasks) == 1

    # 115 恢复后推进冷却，Show 自动删完
    chain.list_errors.clear()
    clock_box[0] += 600.0
    p2._linked_cleanup.process_pending()
    assert ("u115-1", "/115/tv/Show/S01E01.mkv") not in chain.files
    assert p2.get_status().linked_cleanup.tasks == []


def test_overlapping_mappings_mapping_change_invalidates_and_switch_isolation(tmp_path: Path) -> None:
    """重叠映射取更深前缀；修改映射后旧映射待办作废；删纯本地网盘不动；关网盘开关时网盘不动但第六节照常处理。"""
    chain = _FakeCloudChain()
    chain.add_file("openlist-1", "/all/movies/Overlap/Overlap.mkv", size=2000)
    chain.add_file("openlist-1", "/dedicated/Overlap/Overlap.mkv", size=2000)
    chain.add_file("openlist-1", "/dedicated/Stale/Stale.mkv", size=2000)
    chain.add_file("openlist-1", "/dedicated/LocalOnly/LocalOnly.mkv", size=2000)
    chain.add_file("openlist-1", "/dedicated/SwitchOff/SwitchOff.mkv", size=2000)

    dl_root = tmp_path / "dl"
    src_off = dl_root / "qb" / "SwitchOff" / "SwitchOff.mkv"
    _write_file(src_off, b"S" * 2000)
    hid_off = _seed_history(
        src=src_off,
        dest=Path("/dedicated/SwitchOff/SwitchOff.mkv"),
        dest_storage="openlist-1",
        dest_fileitem={"storage": "openlist-1", "path": "/dedicated/SwitchOff/SwitchOff.mkv", "size": 2000},
        title="SwitchOff", downloader="qb", download_hash="h-sw-off",
    )
    qb = _FakeQbClient()
    qb.add_torrent(thash="h-sw-off", name="SwitchOff", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "SwitchOff/SwitchOff.mkv", "size": 2000, "priority": 1}])
    dl_helper = _FakeDownloaderHelper()
    dl_helper.register("qb", "qbittorrent", qb)

    clock_box = [30000.0]
    plugin, _ = _make_cloud_plugin(chain, dl_helper=dl_helper, clock_box=clock_box)
    plugin._download_roots = (dl_root.as_posix(),)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm", storage="openlist-1", cloud_prefix="/all"),
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="openlist-1", cloud_prefix="/dedicated"),
    ])
    plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"], cloud_delete_enabled=True)

    # 1. 重叠映射命中更具体的 /plex/strm/movies -> /dedicated，不碰 /all
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-ov", "/plex/strm/movies/Overlap/Overlap.mkv.strm", title="Overlap")])
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/dedicated/Overlap/Overlap.mkv") not in chain.files
    assert ("openlist-1", "/all/movies/Overlap/Overlap.mkv") in chain.files

    # 2. 只删本地版本时网盘不动
    plugin._linked_cleanup.accept_events("id:srv1", [
        IntegrationEvent(
            event_id="ev-local-only", type="media.deleted", time=1766700000,
            item=IntegrationEventItem(type="movie", title="LocalOnly", year=2024),
            deleted_parts=[IntegrationEventPart(path="/plex/strm/movies/LocalOnly/LocalOnly.mkv", kind="local", size=2000)],
            remaining_parts=[IntegrationEventPart(path="/plex/strm/movies/LocalOnly/LocalOnly.mkv.strm", kind="strm", size=2000)],
        )
    ])
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/dedicated/LocalOnly/LocalOnly.mkv") in chain.files

    # 3. 映射修改后按旧映射记下的待办作废（既不删旧目标也不删新目标）
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-stale-map", "/plex/strm/movies/Stale/Stale.mkv.strm", title="Stale")])
    _, new_rev, changed = plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="openlist-1", cloud_prefix="/new-target"),
    ])
    assert changed is True
    plugin._linked_cleanup.invalidate_mapping_cloud_tasks(new_rev)
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/dedicated/Stale/Stale.mkv") in chain.files
    assert any("目录对应已修改" in a.summary for a in plugin.get_status().linked_cleanup.recent_activities)

    # 4. 网盘删文件开关关着时：网盘文件不动，但第六节照常清本地源、种子与整理记录
    plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"], cloud_delete_enabled=False)
    before_cloud_calls = len(chain.strict_calls) + len(chain.list_calls) + len(chain.delete_calls)
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-sw-off", "/plex/strm/movies/SwitchOff/SwitchOff.strm", title="SwitchOff")])
    plugin._linked_cleanup.process_pending()
    assert (len(chain.strict_calls) + len(chain.list_calls) + len(chain.delete_calls)) == before_cloud_calls
    assert ("openlist-1", "/dedicated/SwitchOff/SwitchOff.mkv") in chain.files
    assert not src_off.exists() and "h-sw-off" not in qb.torrents and TransferHistoryOper().get(hid_off) is None


def test_r8_history_cloud_delete_without_mapping_and_size_check(tmp_path: Path) -> None:
    """R8 补充：整理记录已有网盘路径时无需配目录对应直接删，但必须正好一个文件且大小一致。"""
    chain = _FakeCloudChain()
    chain.add_file("openlist-1", "/115/movies/HistCloudOk (2024)/HistCloudOk (2024).mkv", size=4096)
    chain.add_file("openlist-1", "/115/movies/HistCloudDiff (2024)/HistCloudDiff (2024).mkv", size=9999)

    _seed_history(
        src=tmp_path / "s1.mkv",
        dest=Path("/115/movies/HistCloudOk (2024)/HistCloudOk (2024).mkv"),
        src_storage="local",
        src_fileitem={"storage": "local", "path": (tmp_path / "s1.mkv").as_posix(), "size": 4096},
        dest_storage="openlist-1",
        dest_fileitem={"storage": "openlist-1", "path": "/115/movies/HistCloudOk (2024)/HistCloudOk (2024).mkv", "size": 4096},
        title="HistCloudOk", year="2024", downloader=None, download_hash=None, add_download_file=False, image="https://img/hc.jpg",
    )
    _seed_history(
        src=tmp_path / "s2.mkv",
        dest=Path("/115/movies/HistCloudDiff (2024)/HistCloudDiff (2024).mkv"),
        src_storage="local",
        src_fileitem={"storage": "local", "path": (tmp_path / "s2.mkv").as_posix(), "size": 4096},
        dest_storage="openlist-1",
        dest_fileitem={"storage": "openlist-1", "path": "/115/movies/HistCloudDiff (2024)/HistCloudDiff (2024).mkv", "size": 4096},
        title="HistCloudDiff", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )

    plugin, _ = _make_cloud_plugin(chain)
    # 故意不配任何目录映射！
    assert plugin._linked_cleanup.cloud_delete.mappings == []
    plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True)

    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event("ev-r8-ok", "/any/external/strm/HistCloudOk (2024)/HistCloudOk (2024).strm", title="HistCloudOk"),
        _strm_event("ev-r8-diff", "/any/external/strm/HistCloudDiff (2024)/HistCloudDiff (2024).strm", title="HistCloudDiff"),
    ])
    plugin._linked_cleanup.process_pending()

    assert ("openlist-1", "/115/movies/HistCloudOk (2024)/HistCloudOk (2024).mkv") not in chain.files
    assert ("openlist-1", "/115/movies/HistCloudDiff (2024)/HistCloudDiff (2024).mkv") in chain.files
    assert any("HistCloudDiff" in a.title and "大小" in a.reason for a in plugin.get_status().linked_cleanup.attention_items)
    act = next(a for a in plugin.get_status().linked_cleanup.recent_activities if "HistCloudOk" in a.title)
    assert act.poster == "https://img/hc.jpg" and act.freed_bytes == 4096

    # R8 双开回归：联动清理与删网盘同时开启，且网盘先离线（联动清理先清掉整理记录），恢复后凭绑定记录照常删网盘！
    dl_root = tmp_path / "dl-r8"
    s_both = dl_root / "HistBoth (2024).mkv"
    _write_file(s_both, b"R" * 4096)
    hid_both = _seed_history(
        src=s_both,
        dest=Path("/115/movies/HistBoth (2024)/HistBoth (2024).mkv"),
        src_storage="local",
        dest_storage="openlist-1",
        dest_fileitem={"storage": "openlist-1", "path": "/115/movies/HistBoth (2024)/HistBoth (2024).mkv", "size": 4096},
        title="HistBoth", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.add_file("openlist-1", "/115/movies/HistBoth (2024)/HistBoth (2024).mkv", size=4096)
    chain.strict_errors[("openlist-1", "/115/movies/HistBoth (2024)/HistBoth (2024).mkv")] = StorageQueryError("offline")
    clock_box = [50000.0]
    p_both, _ = _make_cloud_plugin(chain, clock_box=clock_box)
    p_both._download_roots = (dl_root.as_posix(),)
    p_both._linked_cleanup.configure(enabled=True, protected_tags=["H&R"], cloud_delete_enabled=True)
    p_both._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-r8-both", "/any/strm/HistBoth (2024)/HistBoth (2024).strm", title="HistBoth")])
    p_both._linked_cleanup.process_pending()
    # 本地源与整理记录已由第六节清完，网盘任务因离线暂停但已绑定整理记录目标
    assert not s_both.exists() and TransferHistoryOper().get(hid_both) is None
    assert ("openlist-1", "/115/movies/HistBoth (2024)/HistBoth (2024).mkv") in chain.files
    assert len(p_both.get_status().linked_cleanup.tasks) == 1

    # 网盘恢复 -> 无需整理记录仍在表，凭已绑定目标核对大小后删掉网盘文件
    chain.strict_errors.clear()
    clock_box[0] += 60.0
    p_both._linked_cleanup.process_pending()
    assert ("openlist-1", "/115/movies/HistBoth (2024)/HistBoth (2024).mkv") not in chain.files
    assert p_both.get_status().linked_cleanup.tasks == []


def test_cloud_mapping_api_candidates_preview_save_vlib_filter_and_status_feature() -> None:
    """四个网盘映射接口（仅管理员）：排除 /cirvel/vlib/、支持选子目录、试算不删、保存生效、status.features.cloud_delete 为真实值。"""
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    chain = _FakeCloudChain()
    chain.add_dir("openlist-1", "/cloud/movies/SubA")
    chain.add_dir("openlist-1", "/cloud/movies/SubB")
    chain.add_file("openlist-1", "/cloud/movies/SubA/Hit (2024)/Hit (2024).mkv", size=2048)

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
                        }
                    ]
                }
            }
        if path == "/library/sections/3/all":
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
        return 404, {}

    plugin, _ = _make_cloud_plugin(chain, plex_handler=plex_handler)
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

            # 2. 管理员流程：POST /status 返回 features.cloud_delete=True
            admin_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=True))
            st_resp = admin_client.post(_FIXTURE["status"]["path"], json={"server_uuid": known_uuid}, headers={_FIXTURE["header"]: key})
            assert st_resp.status_code == 200 and st_resp.json()["features"]["cloud_delete"] is True

            # 3. 候选列表：排除 /cirvel/vlib/ 虚拟库与 local 存储，支持展开 Plex 与网盘子目录
            c_resp = admin_client.get(
                "/api/v1/plugin/Cirvel/cloud-mappings/candidates",
                params={"plex_server": "HomePlex", "plex_section_id": "3", "plex_parent": "/plex/strm/movies", "storage": "openlist-1", "cloud_parent": "/cloud/movies"},
            )
            assert c_resp.status_code == 200 and c_resp.json()["success"] is True
            cdata = c_resp.json()["data"]
            assert [r["path"] for r in cdata["plex_roots"]] == ["/plex/strm/movies"]
            assert cdata["plex_subdirs"] == ["/plex/strm/movies/SubA"]
            assert all(s["id"] != "local" for s in cdata["storages"])
            assert [d["path"] for d in cdata["cloud_dirs"]] == ["/cloud/movies/SubA", "/cloud/movies/SubB"]

            # 4. 保存前试算：命中 1 条、缺失 1 条、过滤虚拟库，且绝不触发 delete_file
            p_resp = admin_client.post(
                "/api/v1/plugin/Cirvel/cloud-mappings/preview",
                json={"plex_prefix": "/plex/strm/movies/SubA", "storage": "openlist-1", "cloud_prefix": "/cloud/movies/SubA"},
            )
            assert p_resp.status_code == 200 and p_resp.json()["success"] is True
            pdata = p_resp.json()["data"]
            assert pdata["sample_count"] == 2 and pdata["matched_count"] == 1
            assert {it["status"] for it in pdata["items"]} == {"matched", "missing"}
            assert chain.delete_calls == []

            # 5. 拒绝虚拟库路径保存
            bad_resp = admin_client.put(
                "/api/v1/plugin/Cirvel/cloud-mappings",
                json={"mappings": [{"plex_prefix": "/cirvel/vlib/virtual-movies", "storage": "openlist-1", "cloud_prefix": "/cloud/movies"}]},
            )
            assert bad_resp.status_code == 200 and bad_resp.json()["success"] is False

            # 6. 合法保存并回读当前对应
            save_resp = admin_client.put(
                "/api/v1/plugin/Cirvel/cloud-mappings",
                json={"mappings": [{"plex_prefix": "/plex/strm/movies/SubA", "storage": "openlist-1", "cloud_prefix": "/cloud/movies/SubA"}]},
            )
            assert save_resp.status_code == 200 and save_resp.json()["success"] is True
            assert len(save_resp.json()["data"]["mappings"]) == 1 and save_resp.json()["data"]["revision"]

            get_resp = admin_client.get("/api/v1/plugin/Cirvel/cloud-mappings")
            assert get_resp.status_code == 200 and get_resp.json()["data"]["enabled"] is True
            assert get_resp.json()["data"]["mappings"][0]["plex_prefix"] == "/plex/strm/movies/SubA"
        finally:
            plugin.stop_service()
