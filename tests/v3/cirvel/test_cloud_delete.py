"""
按目录对应与整理记录安全删除网盘视频文件单测。

使用贴合宿主真实返回形态的存储替身（115 冷却、阿里云盘非根目录标识、OpenList 空列表与删除返回 False），
覆盖目录对应优先、扩展名与大小校验、多记录精查、留存 STRM、停止/重整理/关开关/按映射作废、
连续失败按存储冷却、三轮空目录收敛、配置页缓存与报错、多服务器校验及双开动态去重计数。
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
from app.plugins.cirvel.cloud_delete import CloudStorageAdapter
from app.plugins.cirvel.downloader_bridge import DownloaderBridge
from app.plugins.cirvel.schemas import (
    CloudMappingPreviewRequest,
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


def _seed_dated_history(*, date_ts: float, **kwargs: Any) -> int:
    hid = _seed_history(**kwargs)
    from app.db.models.transferhistory import TransferHistory
    from app.db.session import SessionFactory

    date_str = datetime.fromtimestamp(date_ts).strftime("%Y-%m-%d %H:%M:%S")
    with SessionFactory() as db:
        row = db.query(TransferHistory).filter(TransferHistory.id == hid).first()
        assert row is not None
        row.date = date_str
        db.commit()
    return hid


class _FakeCloudChain:
    """按宿主真实返回形态编写的 StorageChain 替身：115 冷却、阿里目录标识、OpenList 空列表与删除 False。"""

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
        # 宿主真实行为：115 冷却/OpenList 失败/阿里非根目录缺 fileid 均返回空列表。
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

    def _sess():
        import requests
        s = requests.Session()
        s.mount("http://", _StubAdapter(plex_handler or (lambda _h, _p: (404, {}))))
        return s

    data_store = store if store is not None else {}
    now_box = clock_box if clock_box is not None else [time.time() + 10.0]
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
    """带扩展名 STRM 正反例 + 查到文件夹拒删：确认不存在安静写动态不进需要处理（#12），绝不列目录。"""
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

    # 2. #12 确认不存在 -> 结束并写进最近动态，不进需要处理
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


def test_no_ext_strm_positive_negative_batch_list_once_ambiguous_empty_and_over_500() -> None:
    """不带扩展名 STRM：同目录一批只列一次、重名不删、超 500 项照删、确认不存在写动态（#12）、空目录 3 轮收敛（#12）与恢复。"""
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

    # B/C/D/E 一起跑：非空目录里没有 Missing -> 安静结束写动态（#12），Twin/OnlyDir 仍进需要处理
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
    att_by_title = {a.title: a for a in plugin.get_status().linked_cleanup.attention_items}
    assert att_by_title["Twin (2024)"].category == "cloud_ambiguous"
    assert "文件夹" in att_by_title["OnlyDir (2024)"].reason
    assert "Missing (2024)" not in att_by_title
    assert any("Missing" in a.title and "已不存在" in a.summary for a in plugin.get_status().linked_cleanup.recent_activities)

    # F. 列表为空先重试，恢复后正常删除；持续空目录连续 3 轮后按已不存在结束（#12）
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

    # 真·空目录连续 3 轮（含跨存储冷却等待）-> 第 3 轮直接结束写动态
    chain.add_dir("openlist-1", "/cloud/tv/GoneShow/Season 01")
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event(f"ev-emp3-{i}", f"/plex/strm/tv/GoneShow/Season 01/S01E0{i}.strm", item_type="episode", show_title="GoneShow", season=1, episode=i, request_id="req-emp3")
        for i in (1, 2, 3)
    ])
    for step in range(3):
        plugin._linked_cleanup.process_pending()
        if step < 2:
            assert len(plugin.get_status().linked_cleanup.tasks) == 3
            clock_box[0] += 610.0
    assert plugin.get_status().linked_cleanup.tasks == []
    emp3_acts = [a for a in plugin.get_status().linked_cleanup.recent_activities if a.title == "GoneShow"]
    assert len(emp3_acts) == 1 and emp3_acts[0].item_count == 3 and "已不存在" in emp3_acts[0].summary


def test_115_cooldown_consecutive_failure_pause_storage_isolation_attempts_order_and_restart() -> None:
    """#13 & #19：115 冷却真实返回形态、连续 2 次状态无法确认（含删除 False）按存储停 10 分钟、跨逐条推送生效、他盘不受影响、少重试先做、重启续做。"""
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

    # 模拟逐条推送（每次 accept + process）：115 处于冷却期，M1 失败(1次)、M2 失败(2次 -> u115-1 停 10 分钟)
    chain.u115_cooldown_storages.add("u115-1")
    p1._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-c1", "/plex/115/movies/M1/M1.mkv.strm", title="M1")])
    p1._linked_cleanup.process_pending()
    assert len(chain.strict_calls) == 1
    assert p1._linked_cleanup.cloud_delete.storage_paused_remaining("u115-1") is None

    p1._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-c2", "/plex/115/movies/M2/M2.mkv.strm", title="M2")])
    p1._linked_cleanup.process_pending()
    assert len(chain.strict_calls) == 2
    assert p1._linked_cleanup.cloud_delete.storage_paused_remaining("u115-1") == pytest.approx(600.0, abs=2.0)

    # M3、M4 在 10 分钟内逐条到达：绝不向 u115-1 发请求！而 openlist-1 上的 OL1 正常立刻删掉（他盘不受影响）
    p1._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-c3", "/plex/115/movies/M3/M3.mkv.strm", title="M3")])
    p1._linked_cleanup.process_pending()
    p1._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-ol1", "/plex/ol/movies/OL1/OL1.mkv.strm", title="OL1")])
    p1._linked_cleanup.process_pending()
    assert [c for c in chain.strict_calls if c[0] == "u115-1"] == [
        ("u115-1", "/115/movies/M1/M1.mkv"),
        ("u115-1", "/115/movies/M2/M2.mkv"),
    ]
    assert ("openlist-1", "/ol/movies/OL1/OL1.mkv") not in chain.files

    # 验证少尝试次数优先：M3 attempts=0，M1/M2 attempts=1 -> 10 分钟后恢复时先处理 M3 再处理 M1/M2
    chain.u115_cooldown_storages.clear()
    # 故意让 M1 删除返回 False，确认 M3(attempts=0) 在 M1(attempts=1) 之前先删掉！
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
    assert ("u115-1", "/115/movies/M1/M1.mkv") in chain.files  # 删除返回 False 留待重试

    # 连续两次删除返回 False 同样触发 10 分钟停盘（即使精确查询每次都成功！），一次成功后计数清零
    chain.add_file("u115-1", "/115/movies/DF1/DF1.mkv", size=2000)
    chain.add_file("u115-1", "/115/movies/DF2/DF2.mkv", size=2000)
    chain.delete_fail_storages.add("u115-1")
    p2._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-df1", "/plex/115/movies/DF1/DF1.mkv.strm", title="DF1")])
    p2._linked_cleanup.process_pending()
    assert p2._linked_cleanup.cloud_delete.storage_paused_remaining("u115-1") is None
    p2._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-df2", "/plex/115/movies/DF2/DF2.mkv.strm", title="DF2")])
    p2._linked_cleanup.process_pending()
    assert p2._linked_cleanup.cloud_delete.storage_paused_remaining("u115-1") is not None

    # 冷却结束且恢复后，剩余任务全部删完且失败计数清零
    chain.delete_fail_storages.clear()
    chain.delete_fail_paths.clear()
    clock_box[0] += 610.0
    p2._linked_cleanup.process_pending()
    assert p2._linked_cleanup.get_status().tasks == []
    assert p2._linked_cleanup.cloud_delete.storage_paused_remaining("u115-1") is None


def test_overlapping_mappings_per_mapping_id_invalidation_and_switch_off_cancel(tmp_path: Path) -> None:
    """#9 & #10：重叠映射取更深前缀；加无关对应不作废旧任务；改删用到的对应才作废并写「网盘文件未删除」；关开关作废待办，停用整个插件不作废。"""
    chain = _FakeCloudChain()
    chain.add_file("openlist-1", "/all/movies/Overlap/Overlap.mkv", size=2000)
    chain.add_file("openlist-1", "/dedicated/Overlap/Overlap.mkv", size=2000)
    chain.add_file("openlist-1", "/dedicated/Stale/Stale.mkv", size=2000)
    chain.add_file("openlist-1", "/dedicated/KeepRunning/KeepRunning.mkv", size=2000)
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
    qb = _FakeQbClient()
    qb.add_torrent(thash="h-sw-off", name="SwitchOff", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "SwitchOff/SwitchOff.mkv", "size": 2000, "priority": 1}])
    dl_helper = _FakeDownloaderHelper()
    dl_helper.register("qb", "qbittorrent", qb)

    clock_box = [time.time() + 10.0]
    plugin, _ = _make_cloud_plugin(chain, dl_helper=dl_helper, clock_box=clock_box)
    plugin._download_roots = (dl_root.as_posix(),)
    saved1, _ = plugin._linked_cleanup.cloud_delete.save_mappings([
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

    # 3. #10 新增一条无关对应 -> 原对应 mapping_id 不变，旧待办 KeepRunning 不作废照常删！
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-keep-run", "/plex/strm/movies/KeepRunning/KeepRunning.mkv.strm", title="KeepRunning")])
    saved2, removed2 = plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm", storage="openlist-1", cloud_prefix="/all"),
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="openlist-1", cloud_prefix="/dedicated"),
        CloudPathMappingInput(plex_prefix="/plex/other", storage="u115-1", cloud_prefix="/other"),
    ])
    assert removed2 == set()
    assert next(m.mapping_id for m in saved2 if m.plex_prefix == "/plex/strm/movies") == mid_movies
    assert plugin._linked_cleanup.invalidate_mapping_cloud_tasks(removed2) == 0
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/dedicated/KeepRunning/KeepRunning.mkv") not in chain.files

    # 4. #10 修改用到的那条对应 -> 仅作废它的待办，提示写「网盘文件未删除」，不写「无需处理」
    plugin._linked_cleanup.accept_events("id:srv1", [_strm_event("ev-stale-map", "/plex/strm/movies/Stale/Stale.mkv.strm", title="Stale")])
    _, removed3 = plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="openlist-1", cloud_prefix="/new-target"),
    ])
    assert mid_movies in removed3
    assert plugin._linked_cleanup.invalidate_mapping_cloud_tasks(removed3) == 1
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/dedicated/Stale/Stale.mkv") in chain.files
    stale_act = next(a for a in plugin.get_status().linked_cleanup.recent_activities if "Stale" in a.title)
    assert "网盘文件未删除" in stale_act.summary and "无需处理" not in stale_act.summary

    # 5. #9 停用整个插件不作废未删完待办；关掉「删除网盘文件」开关才作废并写「已停止，还有 N 个网盘文件未删除」
    chain.add_file("openlist-1", "/new-target/PendA/PendA.mkv", size=2000)
    chain.add_file("openlist-1", "/new-target/PendB/PendB.mkv", size=2000)
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event("ev-pa", "/plex/strm/movies/PendA/PendA.mkv.strm", title="PendA", request_id="req-pend"),
        _strm_event("ev-pb", "/plex/strm/movies/PendB/PendB.mkv.strm", title="PendB", request_id="req-pend"),
    ])
    # 停用整个插件 -> 待办保留
    plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=False, plugin_enabled=False)
    assert len([t for t in plugin.get_status().linked_cleanup.tasks if t.kind == "cloud_delete"]) == 2

    # 仅关掉「删除网盘文件」（插件整体仍启用）-> 立即作废并写动态，之后重开也不再删旧文件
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

    # 重开开关后旧 PendA/PendB 绝不会突然被删
    plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"], cloud_delete_enabled=True, plugin_enabled=True)
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/new-target/PendA/PendA.mkv") in chain.files
    assert ("openlist-1", "/new-target/PendB/PendB.mkv") in chain.files


def test_history_cloud_delete_without_mapping_size_rules_and_dual_switch_dedup(tmp_path: Path) -> None:
    """#4 & #17：无对应按整理记录直删；115 旧记录目标大小不准但源大小准放行、缺大小不拒删、两侧都不等才停；双开同集动态只算 1 项。"""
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
    # #4：115 旧记录目标大小不准（按 3.2MB 约数），源大小 3412345 准确 -> 照删
    _seed_dated_history(
        src=tmp_path / "s3.mkv", dest=Path("/115/movies/Old115Fast (2024)/Old115Fast (2024).mkv"), date_ts=base_ts,
        src_storage="local", src_fileitem={"storage": "local", "path": (tmp_path / "s3.mkv").as_posix(), "size": 3412345},
        dest_storage="u115-1", dest_fileitem={"storage": "u115-1", "path": "/115/movies/Old115Fast (2024)/Old115Fast (2024).mkv", "size": 3400000},
        title="Old115Fast", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    # #4：网盘返回 size=None -> 取不到大小不比，不拒删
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

    # 双开回归 + #17：网盘先离线（本地先清记录），恢复后凭绑定目标照删；同集本地+网盘合成 1 项（不翻倍成 2）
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

    chain.openlist_fail_storages.clear()
    clock_box[0] += 60.0
    p_both._linked_cleanup.process_pending()
    assert ("openlist-1", "/115/movies/HistBoth (2024)/HistBoth (2024).mkv") not in chain.files
    both_acts = [a for a in p_both.get_status().linked_cleanup.recent_activities if a.title == "HistBoth"]
    assert len(both_acts) == 1 and both_acts[0].item_count == 1


def test_mapping_priority_extension_guard_strm_exclusion_and_multi_history(tmp_path: Path) -> None:
    """#1 #2 #3 #5：目录对应优先于同名整理记录；带扩展名要求完整文件名一致（含 linked_cleanup）；网盘排除 .strm；多条记录逐条精查。"""
    chain = _FakeCloudChain()
    base_ts = time.time() - 3600.0
    dl_root = tmp_path / "dl"

    # #1 & #2：u115-1 有 4K 整理记录（含本地源），openlist-1 配了 1080p 目录对应 -> 删 1080p STRM 只删 openlist-1，不动 u115-1 也不动 4K 本地源！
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

    # #2：带扩展名 STRM（Bar.mp4.strm）绝不匹配 Bar.mkv 整理记录（云端与本地均不误删）
    src_bar = dl_root / "Bar.mkv"
    _write_file(src_bar, b"B" * 3000)
    hid_bar = _seed_dated_history(
        src=src_bar, dest=Path("/u/Bar (2024)/Bar (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/Bar (2024)/Bar (2024).mkv", "size": 3000},
        title="Bar", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.add_file("u115-1", "/u/Bar (2024)/Bar (2024).mkv", size=3000)

    # #3：网盘同目录并存 .mkv 与 .strm -> 只删 .mkv 不报重名；目录里只有 .strm 不误删；整理记录 dest 为 .strm 跳过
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

    # #5：多条匹配记录（洗版换后缀 mkv -> mp4）：旧 mkv 已不在，只剩 mp4 -> 照删；两条都还在 -> 停下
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
    ])
    plugin._linked_cleanup.process_pending()

    # #1 & #2：Foo 1080p 已删，u115 4K 与本地源完好
    assert ("openlist-1", "/1080p/Foo (2024)/Foo (2024).mkv") not in chain.files
    assert ("u115-1", "/4k/Foo (2024)/Foo (2024).mkv") in chain.files
    assert src_4k.exists() and TransferHistoryOper().get(hid_4k) is not None
    # #2：Bar.mp4.strm 未误删 Bar.mkv
    assert ("u115-1", "/u/Bar (2024)/Bar (2024).mkv") in chain.files
    assert src_bar.exists() and TransferHistoryOper().get(hid_bar) is not None
    # #3：MixStrm 只删 .mkv 留 .strm；OnlyStrm 和 RecStrm 的 .strm 均完好
    assert ("openlist-1", "/1080p/MixStrm (2024)/MixStrm (2024).mkv") not in chain.files
    assert ("openlist-1", "/1080p/MixStrm (2024)/MixStrm (2024).strm") in chain.files
    assert ("openlist-1", "/1080p/OnlyStrm (2024)/OnlyStrm (2024).strm") in chain.files
    assert ("u115-1", "/u/RecStrm (2024)/RecStrm (2024).strm") in chain.files
    # #5：Upgraded 删掉唯一存活的 mp4；BothLive 两个都在 -> 停下
    assert ("u115-1", "/u/Upgraded (2024)/Upgraded (2024).mp4") not in chain.files
    assert ("u115-1", "/u/BothLive (2024)/BothLive (2024).mkv") in chain.files
    assert ("u115-1", "/u/BothLive (2024)/BothLive (2024).mp4") in chain.files
    assert any("BothLive" in a.title and a.category == "cloud_ambiguous" for a in plugin.get_status().linked_cleanup.attention_items)


def test_remaining_strm_stop_before_delete_retransfer_and_alipan_non_root(tmp_path: Path) -> None:
    """#6 #7 #8 #11：留存 STRM 指向同一网盘文件不删（0请求）；发删前停止/忽略/改映射拦截；重整理作废；阿里云盘非根目录先查目录项再列。"""
    chain = _FakeCloudChain()
    base_ts = time.time() - 3600.0

    # #6 映射分支：两个 Plex 目录对应同一网盘目录（或 .strm 与 .mkv.strm 共存），不发请求、写「另一个版本还在用这份网盘文件」
    chain.add_file("openlist-1", "/shared/Same (2024)/Same (2024).mkv", size=2000)
    chain.add_file("openlist-1", "/shared/DiffExt (2024)/DiffExt (2024).mp4", size=2000)
    chain.add_file("openlist-1", "/shared/DiffExt (2024)/DiffExt (2024).mkv", size=4000)

    # #6 整理记录分支：留存同名 STRM 大小未知 -> 拒删并提示配目录对应；留存 STRM 大小明确不同 -> 照删
    _seed_dated_history(
        src=tmp_path / "hs.mkv", dest=Path("/u/HistSame (2024)/HistSame (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/HistSame (2024)/HistSame (2024).mkv", "size": 3000},
        title="HistSame", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.add_file("u115-1", "/u/HistSame (2024)/HistSame (2024).mkv", size=3000)
    _seed_dated_history(
        src=tmp_path / "hd.mkv", dest=Path("/u/HistDiffSz (2024)/HistDiffSz (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/HistDiffSz (2024)/HistDiffSz (2024).mkv", "size": 3000},
        title="HistDiffSz", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    chain.add_file("u115-1", "/u/HistDiffSz (2024)/HistDiffSz (2024).mkv", size=3000)

    # #11 阿里云盘非根目录：先 get_file_item_strict 拿 fileid+drive_id 再 list_files；父目录不存在则直接按已不存在结束
    chain.add_file("alipan-1", "/ali/movies/AliHit (2024)/AliHit (2024).mkv", size=2048)

    clock_box = [time.time() + 10.0]
    plugin, _ = _make_cloud_plugin(chain, clock_box=clock_box)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/old", storage="openlist-1", cloud_prefix="/shared"),
        CloudPathMappingInput(plex_prefix="/plex/new", storage="openlist-1", cloud_prefix="/shared"),
        CloudPathMappingInput(plex_prefix="/plex/ali", storage="alipan-1", cloud_prefix="/ali"),
    ])
    plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True)

    # #6 映射分支：同一文件留着另一份 STRM -> 不发网盘请求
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
    assert any("另一个版本还在用这份网盘文件" in a.summary for a in plugin.get_status().linked_cleanup.recent_activities)

    # #6 映射分支不同扩展名照删；整理记录分支留存同名未知大小拒删并提示配目录对应；明确不同大小照删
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
    assert any("HistSame" in a.title and "目录对应" in a.reason for a in plugin.get_status().linked_cleanup.attention_items)
    assert ("u115-1", "/u/HistDiffSz (2024)/HistDiffSz (2024).mkv") not in chain.files
    # #11 阿里云盘非根目录删除成功，且不存在的父目录不调 list_files 直接结束写动态
    assert ("alipan-1", "/ali/movies/AliHit (2024)/AliHit (2024).mkv") not in chain.files
    assert not any(c[1] == "/ali/movies/NoSuchDir (2024)" for c in chain.list_calls)
    assert any("NoSuchDir" in a.title and "已不存在" in a.summary for a in plugin.get_status().linked_cleanup.recent_activities)

    # #8 重新整理过的不删（两种来源同一规则，即使同路径同大小）
    ev_ts = int(clock_box[0])
    chain.add_file("openlist-1", "/shared/ReXferMap (2024)/ReXferMap (2024).mkv", size=4000)
    chain.add_file("u115-1", "/u/ReXferHist (2024)/ReXferHist (2024).mkv", size=4000)
    _seed_dated_history(
        src=tmp_path / "rx1.mkv", dest=Path("/u/ReXferHist (2024)/ReXferHist (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/ReXferHist (2024)/ReXferHist (2024).mkv", "size": 4000},
        title="ReXferHist", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    # 断线期间入队，随后重新整理同路径同大小文件（晚于事件时刻）
    plugin._linked_cleanup.accept_events("id:srv1", [
        _strm_event("ev-rx-map", "/plex/old/ReXferMap (2024)/ReXferMap (2024).mkv.strm", size=4000, title="ReXferMap", event_time=ev_ts),
        _strm_event("ev-rx-hist", "/unmapped/ReXferHist (2024)/ReXferHist (2024).mkv.strm", size=4000, title="ReXferHist", event_time=ev_ts),
    ])
    _seed_dated_history(
        src=tmp_path / "rx_new1.mkv", dest=Path("/shared/ReXferMap (2024)/ReXferMap (2024).mkv"), date_ts=ev_ts + 120,
        src_storage="local", dest_storage="openlist-1",
        dest_fileitem={"storage": "openlist-1", "path": "/shared/ReXferMap (2024)/ReXferMap (2024).mkv", "size": 4000},
        title="ReXferMap", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    _seed_dated_history(
        src=tmp_path / "rx_new2.mkv", dest=Path("/u/ReXferHist (2024)/ReXferHist (2024).mkv"), date_ts=ev_ts + 120,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/ReXferHist (2024)/ReXferHist (2024).mkv", "size": 4000},
        title="ReXferHist", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    plugin._linked_cleanup.process_pending()
    assert ("openlist-1", "/shared/ReXferMap (2024)/ReXferMap (2024).mkv") in chain.files
    assert ("u115-1", "/u/ReXferHist (2024)/ReXferHist (2024).mkv") in chain.files
    assert sum(1 for a in plugin.get_status().linked_cleanup.recent_activities if "已重新整理，未删除" in a.summary) >= 2

    # #7 发删除前查询期间触发停止/忽略/修改映射，以及 on_task_bound 保存失败 -> 绝不发出 delete_file
    chain.add_file("openlist-1", "/shared/InFlightStop/InFlightStop.mkv", size=2000)
    chain.add_file("openlist-1", "/shared/InFlightIgnore/InFlightIgnore.mkv", size=2000)
    chain.add_file("openlist-1", "/shared/InFlightMapEdit/InFlightMapEdit.mkv", size=2000)
    stop_flag = {"stop": False}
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

    # #7 on_task_bound 保存失败立即停手不删除
    chain.on_strict = None
    chain.add_file("u115-1", "/u/BindFail (2024)/BindFail (2024).mkv", size=3000)
    _seed_dated_history(
        src=tmp_path / "bf.mkv", dest=Path("/u/BindFail (2024)/BindFail (2024).mkv"), date_ts=base_ts,
        src_storage="local", dest_storage="u115-1",
        dest_fileitem={"storage": "u115-1", "path": "/u/BindFail (2024)/BindFail (2024).mkv", "size": 3000},
        title="BindFail", year="2024", downloader=None, download_hash=None, add_download_file=False,
    )
    from app.plugins.cirvel.cloud_delete import CloudDeleteBatchState
    from app.plugins.cirvel.schemas import CleanupTask

    bf_task = CleanupTask(
        task_id="cloud:bind-fail", kind="cloud_delete", title="BindFail", created_at=clock_box[0],
        part_path="/unmapped/BindFail (2024)/BindFail (2024).strm", part_kind="strm", cloud_source="history",
    )
    assert plugin._linked_cleanup.cloud_delete.execute_cloud_task(
        bf_task, depth=2, batch=CloudDeleteBatchState(), on_task_bound=lambda _t: False
    ) is None
    assert ("u115-1", "/u/BindFail (2024)/BindFail (2024).mkv") in chain.files


def test_cloud_mapping_api_candidates_cache_errors_per_work_sample_and_multi_plex_server_id() -> None:
    """#14 #15 #16：管理接口权限与虚拟库过滤；子目录 10 分钟缓存与阿里非根目录浏览；试算每部剧只取 1 条；Plex 报错返回原因；多台 Plex 必须带 server_id。"""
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
            # 剧 A 有 3 集，剧 B 有 1 集 -> 试算每部剧只取 1 条，不会全取剧 A 的 3 集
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

            # 2. #15 & #11：候选列表排除虚拟库、支持阿里云盘非根目录浏览，且 10 分钟内复用同库 Plex 子目录扫描不重发请求
            c1 = admin_client.get(
                "/api/v1/plugin/Cirvel/cloud-mappings/candidates",
                params={"plex_server": "HomePlex", "plex_section_id": "3", "plex_parent": "/plex/strm/movies", "storage": "alipan-1", "cloud_parent": "/ali/movies"},
            ).json()["data"]
            assert [r["path"] for r in c1["plex_roots"] if r["library_id"] == "3"] == ["/plex/strm/movies"]
            assert c1["plex_subdirs"] == ["/plex/strm/movies/SubA"] and c1["plex_error"] is None
            assert [d["path"] for d in c1["cloud_dirs"]] == ["/ali/movies/SubAli"]
            calls_after_c1 = plex_state["all_calls"]

            # 展开下一层子目录命中 10 分钟缓存 -> Plex 请求数零增长
            c2 = admin_client.get(
                "/api/v1/plugin/Cirvel/cloud-mappings/candidates",
                params={"plex_server": "HomePlex", "plex_section_id": "3", "plex_parent": "/plex/strm/movies/SubA"},
            ).json()["data"]
            assert c2["plex_subdirs"] == ["/plex/strm/movies/SubA/Hit (2024)", "/plex/strm/movies/SubA/Miss (2024)"]
            assert plex_state["all_calls"] == calls_after_c1

            # 3. #15：试算每部剧只取 1 条样本（ShowA + ShowB = 2 条，不取 ShowA 全部 3 集）
            p_show = admin_client.post(
                "/api/v1/plugin/Cirvel/cloud-mappings/preview",
                json={"plex_prefix": "/plex/strm/shows", "storage": "openlist-1", "cloud_prefix": "/cloud/shows", "sample_limit": 5},
            ).json()["data"]
            assert p_show["sample_count"] == 2
            assert [it["plex_path"] for it in p_show["items"]] == [
                "/plex/strm/shows/ShowA/S01/E01.mkv.strm",
                "/plex/strm/shows/ShowB/S01/E01.mkv.strm",
            ]

            # 4. #14：Plex 失败时，候选与试算都返回 plex_error 原因
            plex_state["fail_all"] = True
            clock_box[0] += 700.0  # 超过 10 分钟缓存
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

            # 5. 保存校验与多台 Plex（#16）必须带 server_id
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
            assert len(save_resp.json()["data"]["mappings"]) == 1 and save_resp.json()["data"]["mappings"][0]["mapping_id"]

            # 加入第二台 Plex -> 保存不带 server_id 必须报错，带上 server_id 成功
            plugin._servers["SecondPlex"] = PlexServerStatus(name="SecondPlex", host="http://plex2:32400", server_id="srv-uuid-2", online=True, libraries=[])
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
