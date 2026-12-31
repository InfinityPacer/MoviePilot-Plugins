"""
网盘双向联动（CloudCleaner / CloudStorage）单测与回归：
- 单轨化：仅走目录对应，无匹配目录对应时绝不靠整理记录猜删，安全记动态并结束；
- 运行态开启任一网盘开关但缺目录对应时输出 AttentionItem，配好或关闭开关后自动清除；
- 独立双开关解耦、仅调 delete_file 严禁 delete_media_file 与 any_files；
- 正向删网盘视频后与本地同口径清理白名单附属文件，仅在受控作品/季/分碟目录真正变空时删空目录，
  严守一级目录映射、深层多级分类/合集/纯年份目录、非空子目录与 API 限流报错边界；
- 留存 STRM 冲突保护（删 Movie.strm 留 Movie.mkv.strm 绝不删网盘原片）与无后缀反向保护；
- 重整理保护单条窄列 SQL（EXPLAIN QUERY PLAN 守门）、旧宿主缺 media_id 降级与只读预览。
"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sqlalchemy import text

from app.application.directory import DirectoryHelper
from app.application.storage import scan_storage_accounts
from app.chain.storage import StorageChain
from app.db.oper.systemconfig import SystemConfigOper
from app.db.uow import run_sync_transaction
from app.modules.filemanager.module import FileManagerModule
from app.modules.filemanager.storages.alist import Alist
from app.plugins.cirvel.cloud import CloudCleaner, CloudStorage
from app.plugins.cirvel.history import build_newer_transfers_for_dest_stmt
from app.plugins.cirvel.plex_api import PlexServerEndpoint
from app.plugins.cirvel.schemas import (
    CloudMappingPreviewRequest,
    IntegrationEvent,
    IntegrationEventItem,
    IntegrationEventPart,
    PlexLibraryInfo,
    PlexServerStatus,
)
from app.plugins.cirvel.store import StateStore, matches_work_folder_name
from app.runtime.config import settings as host_runtime_settings
from app.runtime.extensions.module.dispatcher import ModuleInvocationDispatcher
from app.schemas.event import HistoryDeletedEventData
from app.schemas.exception import StorageQueryError
from app.schemas.file import FileItem
from app.schemas.system import StorageConf
from app.schemas.types import SystemConfigKey
from app.startup.composition.configuration import build_chain_runtime_config
from tests.v3.cirvel._helpers import FakeClock, insert_transfer_row, make_plugin, make_test_plex_api


class _FakeCloudChain:
    """忠实复刻真实 u115/alist/StorageChain 契约的测试替身（目录 path 带末尾 /、严格校验 fileid 与 list_files_strict）。"""

    def __init__(self, files: dict[tuple[str, str], FileItem]) -> None:
        self.files: dict[tuple[str, str], FileItem] = {}
        self._seq = 10000
        for (st, raw_path), it in files.items():
            norm = "/" + raw_path.strip("/") if raw_path.strip("/") else "/"
            self._seq += 1
            fid = it.fileid or str(self._seq)
            name = it.name or (Path(norm).name if norm != "/" else "/")
            is_dir = it.type == "dir"
            wire_path = (norm.rstrip("/") + "/") if (is_dir and norm != "/") else norm
            ext = None if is_dir else (it.extension if it.extension is not None else (Path(name).suffix[1:] or None))
            self.files[(st, norm)] = it.model_copy(
                update={
                    "storage": it.storage or st,
                    "fileid": fid,
                    "path": wire_path,
                    "name": name,
                    "basename": it.basename or (name if is_dir else Path(name).stem),
                    "extension": ext,
                }
            )
        self.deleted_items: list[FileItem] = []

    @staticmethod
    def _norm(path: str | Path) -> str:
        s = str(path).strip()
        if not s or s == "/":
            return "/"
        return "/" + s.strip("/")

    def get_file_item_strict(self, storage: str, path: Path) -> FileItem | None:
        found = self.files.get((storage, self._norm(path)))
        return found.model_copy(deep=True) if found is not None else None

    def list_files_strict(self, fileitem: FileItem) -> list[FileItem]:
        if fileitem.type != "dir" or not fileitem.path or not fileitem.storage:
            raise StorageQueryError("缺少有效目录项")
        norm = self._norm(fileitem.path)
        if norm != "/":
            if not fileitem.fileid:
                raise StorageQueryError("缺少存储目录标识")
            stored = self.files.get((fileitem.storage, norm))
            if stored is None or stored.type != "dir" or stored.fileid != fileitem.fileid or stored.path != fileitem.path:
                raise StorageQueryError("未能确认完整的目录清单")
        prefix = "/" if norm == "/" else (norm + "/")
        return [
            it.model_copy(deep=True)
            for (st, p), it in self.files.items()
            if st == fileitem.storage and p != norm and p.startswith(prefix) and "/" not in p[len(prefix) :]
        ]

    def list_files(self, fileitem: FileItem, recursion: bool = False) -> list[FileItem]:
        raise AssertionError("严禁调用非严格 StorageChain.list_files！")

    def delete_file(self, item: FileItem) -> bool:
        if not item.fileid or not str(item.fileid).isdigit():
            return False
        norm = self._norm(item.path or "")
        stored = self.files.get((item.storage or "", norm))
        if stored is None or stored.fileid != item.fileid:
            return False
        self.deleted_items.append(item.model_copy(deep=True))
        self.files.pop((item.storage or "", norm), None)
        if item.type == "dir":
            sub_prefix = norm + "/"
            for key in [k for k in self.files if k[0] == item.storage and k[1].startswith(sub_prefix)]:
                self.files.pop(key, None)
        return True

    def delete_media_file(self, *a: Any, **kw: Any) -> bool:
        raise AssertionError("严禁调用 StorageChain.delete_media_file！")

    def any_files(self, *a: Any, **kw: Any) -> bool:
        raise AssertionError("严禁调用 StorageChain.any_files！")


class _FakeStorageHelper:
    def get_storagies(self):
        return [SimpleNamespace(id="115", name="115网盘", type="u115")]

    def get_storage(self, sid: str):
        return SimpleNamespace(id="115", name="115网盘", type="u115") if sid in {"115", "u115"} else None


def test_cloud_strm_remove_enabled_is_independent_of_cloud_delete_enabled() -> None:
    """cloud_strm_remove_enabled 与 cloud_delete_enabled 彻底解耦，各自独立生效。"""
    deleted_plex: list[tuple[str, int]] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if method == "DELETE" and path == "/library/metadata/700/media/11":
            assert headers.get("X-Cirvel-Skip-Hook") == "1"
            deleted_plex.append(("700", 11))
            return 204, ""
        if path == "/library/sections/1/all" and (query.get("guid") == "tmdb://157336" or query.get("title") == "Interstellar"):
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "700", "title": "Interstellar", "year": 2014,
                "Guid": [{"id": "tmdb://157336"}],
                "Media": [
                    {"id": 10, "Part": [{"id": 100, "file": "/local/Interstellar (2014)/Interstellar.mkv", "size": 5000}]},
                    {"id": 11, "Part": [{"id": 101, "file": "/strm/movies/Interstellar (2014)/Interstellar.strm", "size": 5000}]},
                ],
            }]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    chain = _FakeCloudChain({
        ("115", "/cloud/movies/Other (2020)"): FileItem(storage="115", type="dir", path="/cloud/movies/Other (2020)", name="Other (2020)"),
        ("115", "/cloud/movies/Other (2020)/Other.mkv"): FileItem(storage="115", type="file", path="/cloud/movies/Other (2020)/Other.mkv", name="Other.mkv", size=2000),
    })
    storage = CloudStorage(chain_factory=lambda: chain, helper_factory=_FakeStorageHelper)
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/local", "/strm/movies"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    mgr = CloudCleaner(store=store, plex_api=api, servers_provider=lambda: ([srv], {"MainPlex": ep}), storage=storage, clock=FakeClock())
    mappings = [{"plex_prefix": "/strm/movies", "storage": "115", "cloud_prefix": "/cloud/movies", "server_id": "s1"}]

    mgr.configure(delete_enabled=False, strm_remove_enabled=True, raw_mappings=mappings)
    fwd_ev = IntegrationEvent(event_id="f1", type="media.deleted", deleted_parts=[IntegrationEventPart(path="/strm/movies/Other (2020)/Other.strm", kind="strm", size=2000)])
    assert mgr.build_forward_delete_jobs("id:s1", fwd_ev) == []
    assert chain.deleted_items == []

    rev_ev = HistoryDeletedEventData(
        history_id=12, title="Interstellar", year="2014", type="电影",
        media_source="themoviedb", media_id="157336",
        dest="/cloud/movies/Interstellar (2014)/Interstellar.mkv", dest_storage="115", destination_status="deleted",
    )
    job = mgr.enqueue_reverse_strm_remove(rev_ev)
    assert job is not None
    mgr.process_due_jobs()
    assert deleted_plex == [("700", 11)]

    mgr.configure(delete_enabled=True, strm_remove_enabled=False, raw_mappings=mappings)
    assert mgr.enqueue_reverse_strm_remove(rev_ev) is None
    fwd_jobs = mgr.build_forward_delete_jobs("id:s1", fwd_ev)
    assert len(fwd_jobs) == 1
    store.put_job(fwd_jobs[0])
    mgr.process_due_jobs()
    assert [it.path for it in chain.deleted_items] == [
        "/cloud/movies/Other (2020)/Other.mkv",
        "/cloud/movies/Other (2020)/",
    ]


def test_single_track_unmapped_never_guesses_and_missing_mappings_attention_lifecycle(tmp_path: Path) -> None:
    """
    调整 2 单轨化回归：
    1. 即使 TransferHistory 存在匹配的网盘记录，无匹配目录对应时也绝不靠整理记录猜删，
       只记动态「不在已配置的网盘目录对应范围内，未删除网盘文件」并安全结束；
    2. 运行态开启 delete_enabled 或 strm_remove_enabled 且 mappings 为空时，状态页输出明确 AttentionItem，
       补配映射或关闭两开关后自动清除。
    """
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 3600))
    insert_transfer_row(
        src=str(tmp_path / "m_src.mkv"), dest="/cloud/movies/Movie (2020)/Movie.mkv", dest_storage="115",
        title="Movie", year="2020", media_source="themoviedb", media_id="88001", date=old_date,
    )

    chain = _FakeCloudChain({
        ("115", "/cloud/movies/Movie (2020)"): FileItem(storage="115", type="dir", path="/cloud/movies/Movie (2020)", name="Movie (2020)"),
        ("115", "/cloud/movies/Movie (2020)/Movie.mkv"): FileItem(storage="115", type="file", path="/cloud/movies/Movie (2020)/Movie.mkv", name="Movie.mkv", size=4000),
    })
    storage = CloudStorage(chain_factory=lambda: chain, helper_factory=_FakeStorageHelper)
    plugin, _, _, _ = make_plugin(lambda *a: (200, {}), clock=clock, cloud_storage=storage)

    # 开启正向删网盘但未配目录对应 -> 状态页输出明确提醒
    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "cloud_delete_enabled": True, "cloud_strm_remove_enabled": False, "cloud_mappings": [],
    })
    atts = plugin.get_status().linked_cleanup.attention_items
    assert any(a.item_id == "cloud_mappings_missing" and "目录对应" in a.reason for a in atts)

    # 即使有网盘整理记录，无匹配目录对应时绝不猜删，仅记安全动态
    ev_unmapped = IntegrationEvent(
        event_id="single-track-1", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="Movie", year=2020, guids=["tmdb://88001"]),
        deleted_parts=[IntegrationEventPart(path="/unmapped_strm/Movie (2020)/Movie.strm", kind="strm", size=4000)],
    )
    for j in plugin._cloud.build_forward_delete_jobs("id:s1", ev_unmapped):
        plugin._store.put_job(j)
    plugin._cloud.process_due_jobs()
    assert chain.deleted_items == []
    assert ("115", "/cloud/movies/Movie (2020)/Movie.mkv") in chain.files
    recent = plugin._store.list_recent()
    assert any("不在已配置的网盘目录对应范围内，未删除网盘文件" in a.summary for a in recent)

    # 仅开启反向移 STRM 且无目录对应 -> 同样挂出提醒
    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "cloud_delete_enabled": False, "cloud_strm_remove_enabled": True, "cloud_mappings": [],
    })
    assert any(a.item_id == "cloud_mappings_missing" for a in plugin.get_status().linked_cleanup.attention_items)

    # 补配有效目录对应 -> 提醒自动清除
    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "cloud_delete_enabled": True, "cloud_strm_remove_enabled": True,
        "cloud_mappings": [{"plex_prefix": "/strm/movies", "storage": "115", "cloud_prefix": "/cloud/movies"}],
    })
    assert not any(a.item_id == "cloud_mappings_missing" for a in plugin.get_status().linked_cleanup.attention_items)

    # 两个开关都关掉且映射为空 -> 提醒自动清除
    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "cloud_delete_enabled": False, "cloud_strm_remove_enabled": False, "cloud_mappings": [],
    })
    assert not any(a.item_id == "cloud_mappings_missing" for a in plugin.get_status().linked_cleanup.attention_items)
    plugin.stop_service()


def test_remaining_strm_conflict_protection_mapped_and_suffixless_reverse_guard() -> None:
    """
    1. 有映射分支：删 Movie.strm 留 Movie.mkv.strm 绝不删网盘 Movie.mkv；
    2. 反向移 STRM：删网盘 DualCopy.mkv 后目录仍有同名 DualCopy.mp4 支撑无后缀 DualCopy.strm 时，绝不误移 Plex STRM。
    """
    deleted_plex: list[str] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if method == "DELETE":
            deleted_plex.append(path)
            return 204, ""
        if path == "/library/sections/1/all" and query.get("guid") == "tmdb://77001":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "901", "title": "DualCopy", "year": 2022,
                "Guid": [{"id": "tmdb://77001"}],
                "Media": [{"id": 77, "Part": [{"id": 770, "file": "/strm/movies/DualCopy (2022)/DualCopy.strm"}]}],
            }]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    chain = _FakeCloudChain({
        ("115", "/cloud/movies/Movie (2020)"): FileItem(storage="115", type="dir", path="/cloud/movies/Movie (2020)", name="Movie (2020)"),
        ("115", "/cloud/movies/Movie (2020)/Movie.mkv"): FileItem(storage="115", type="file", path="/cloud/movies/Movie (2020)/Movie.mkv", name="Movie.mkv", size=4000),
        ("115", "/cloud/movies/DualCopy (2022)"): FileItem(storage="115", type="dir", path="/cloud/movies/DualCopy (2022)", name="DualCopy (2022)"),
        ("115", "/cloud/movies/DualCopy (2022)/DualCopy.mp4"): FileItem(storage="115", type="file", path="/cloud/movies/DualCopy (2022)/DualCopy.mp4", name="DualCopy.mp4", size=3500),
    })
    storage = CloudStorage(chain_factory=lambda: chain, helper_factory=_FakeStorageHelper)
    clock = FakeClock()
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/strm/movies"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    mgr = CloudCleaner(store=store, plex_api=api, servers_provider=lambda: ([srv], {"MainPlex": ep}), storage=storage, clock=clock)

    mgr.configure(delete_enabled=True, strm_remove_enabled=True, raw_mappings=[{"plex_prefix": "/strm/movies", "storage": "115", "cloud_prefix": "/cloud/movies"}])
    ev_mapped = IntegrationEvent(
        event_id="c-map-1", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="Movie", year=2020, guids=["tmdb://88001"]),
        deleted_parts=[IntegrationEventPart(path="/strm/movies/Movie (2020)/Movie.strm", kind="strm", size=4000)],
        remaining_parts=[IntegrationEventPart(path="/strm/movies/Movie (2020)/Movie.mkv.strm", kind="strm", size=4000)],
    )
    for j in mgr.build_forward_delete_jobs("id:s1", ev_mapped):
        store.put_job(j)
    mgr.process_due_jobs()
    assert chain.deleted_items == []

    mgr.configure(delete_enabled=False, strm_remove_enabled=True, raw_mappings=[{"plex_prefix": "/strm/movies", "storage": "115", "cloud_prefix": "/cloud/movies"}])
    job_rev = mgr.enqueue_reverse_strm_remove({
        "history_id": 99, "title": "DualCopy", "year": "2022", "type": "电影",
        "media_source": "themoviedb", "media_id": "77001",
        "dest": "/cloud/movies/DualCopy (2022)/DualCopy.mkv", "dest_storage": "115", "destination_status": "deleted",
    })
    assert job_rev is not None
    mgr.process_due_jobs()
    assert deleted_plex == []


def test_reverse_strm_remove_old_host_missing_media_id_fallback() -> None:
    """旧宿主或旧记录缺少 media_id 时，反向移 STRM 降级按 title+year+dest 匹配。"""
    deleted_plex: list[tuple[str, int]] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if method == "DELETE":
            deleted_plex.append((path, 1))
            return 204, ""
        if path == "/library/sections/1/all" and query.get("title") == "OldMovie":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "801", "title": "OldMovie", "year": 2019,
                "Media": [{"id": 22, "Part": [{"id": 202, "file": "/strm/movies/OldMovie (2019)/OldMovie.strm"}]}],
            }]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    chain = _FakeCloudChain({})
    storage = CloudStorage(chain_factory=lambda: chain, helper_factory=_FakeStorageHelper)
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/strm/movies"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    mgr = CloudCleaner(store=store, plex_api=api, servers_provider=lambda: ([srv], {"MainPlex": ep}), storage=storage, clock=FakeClock())
    mgr.configure(delete_enabled=False, strm_remove_enabled=True, raw_mappings=[{"plex_prefix": "/strm/movies", "storage": "115", "cloud_prefix": "/cloud/movies"}])

    job = mgr.enqueue_reverse_strm_remove({"title": "OldMovie", "year": "2019", "type": "电影", "dest": "/cloud/movies/OldMovie (2019)/OldMovie.mkv", "dest_storage": "115", "destination_status": "deleted"})
    assert job is not None
    mgr.process_due_jobs()
    assert deleted_plex == [("/library/metadata/801/media/22", 1)]


def test_cloud_mapping_preview_and_refuse_directory_delete() -> None:
    """单页试算只读返回命中明细；尝试删目录时硬边界拒绝。"""
    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "1", "title": "A", "Media": [{"id": 1, "Part": [{"id": 1, "file": "/strm/movies/A/A.mkv.strm"}]}]}]}}

    api, _ = make_test_plex_api(handler, include_headers=True)
    chain = _FakeCloudChain({("115", "/cloud/movies/A/A.mkv"): FileItem(storage="115", type="file", path="/cloud/movies/A/A.mkv", name="A.mkv", size=1234)})
    storage = CloudStorage(chain_factory=lambda: chain, helper_factory=_FakeStorageHelper)
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/strm/movies"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    mgr = CloudCleaner(store=store, plex_api=api, servers_provider=lambda: ([srv], {"MainPlex": ep}), storage=storage, clock=FakeClock())

    res = mgr.preview_mapping(CloudMappingPreviewRequest(plex_prefix="/strm/movies", storage="115", cloud_prefix="/cloud/movies"))
    assert res.sample_count == 1 and res.matched_count == 1 and res.items[0].status == "matched"
    try:
        storage.delete_single_file(FileItem(storage="115", type="dir", path="/cloud/movies/A", name="A"))
        assert False, "不应允许删除文件夹"
    except Exception as exc:
        assert "文件夹" in str(exc)
    for bad_item, bad_root, expected_kw in (
        (FileItem(storage="115", type="file", path="/Media/A/a.mkv", name="a.mkv"), "/Media", "文件夹"),
        (FileItem(storage="115", type="dir", path="/", name="/"), "/", "一级目录"),
        (FileItem(storage="115", type="dir", path="/Media", name="Media"), "/", "一级目录"),
        (FileItem(storage="115", type="dir", path="/Media/电影", name="电影"), "/Media/电影", "清理边界"),
        (FileItem(storage="115", type="dir", path="/Media/电影", name="电影"), "/Media/电影/外语", "清理边界"),
    ):
        try:
            storage.delete_empty_dir(bad_item, stop_root=bad_root)
            assert False, f"不应允许删目录 {bad_item.path} (stop_root={bad_root})"
        except Exception as exc:
            assert expected_kw in str(exc)


def test_cloud_narrow_retransfer_sql_plan_and_over_500_transfers_guard(tmp_path: Path) -> None:
    """重整理保护单条窄列 SQL 走索引不扫全表，且在新增 505 条其他记录后仍精准拦截第 506 条重整理。"""
    stmt = build_newer_transfers_for_dest_stmt("2025-06-01 00:00:00", "/cloud/movies/ReAdded (2023)/ReAdded.mkv")
    plan = run_sync_transaction(
        lambda s: " | ".join(
            str(r)
            for r in s.execute(
                text(f"EXPLAIN QUERY PLAN {stmt.compile(dialect=s.get_bind().dialect, compile_kwargs={'literal_binds': True})}")
            ).all()
        )
    )
    assert "SCAN transferhistory" not in plan
    assert ("ix_transferhistory_status_date" in plan) or ("ix_transferhistory_date_id" in plan)

    clock = FakeClock(1766700000.0)
    chain = _FakeCloudChain({
        ("115", "/cloud/movies/ReAdded (2023)/ReAdded.mkv"): FileItem(
            storage="115", type="file", path="/cloud/movies/ReAdded (2023)/ReAdded.mkv", name="ReAdded.mkv", size=4000,
        ),
    })
    storage = CloudStorage(chain_factory=lambda: chain, helper_factory=_FakeStorageHelper)
    api, _ = make_test_plex_api(lambda *a: (200, {}))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    mgr = CloudCleaner(store=store, plex_api=api, servers_provider=lambda: ([], {}), storage=storage, clock=clock)

    for i in range(505):
        t_other = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now + 10 + i))
        insert_transfer_row(
            src=str(tmp_path / f"other_{i}.mkv"),
            dest=f"/cloud/movies/Other{i}/Other{i}.mkv",
            dest_storage="115", title=f"Other{i}", year="2023",
            media_source="themoviedb", media_id=str(85000 + i), date=t_other,
        )
    t_readded = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now + 600))
    insert_transfer_row(
        src=str(tmp_path / "readded_new.mkv"),
        dest="/cloud/movies/ReAdded (2023)/ReAdded.mkv",
        dest_storage="115", title="ReAdded", year="2023",
        media_source="themoviedb", media_id="99506", date=t_readded,
    )
    mgr.configure(
        delete_enabled=True, strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/strm/movies", "storage": "115", "cloud_prefix": "/cloud/movies"}],
    )
    ev_re = IntegrationEvent(
        event_id="ev-readded", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="", year=2023, guids=[]),
        deleted_parts=[IntegrationEventPart(path="/strm/movies/ReAdded (2023)/ReAdded.mkv.strm", kind="strm", size=4000)],
    )
    for j in mgr.build_forward_delete_jobs("id:s1", ev_re):
        store.put_job(j)
    mgr.process_due_jobs()
    assert chain.deleted_items == []
    assert ("115", "/cloud/movies/ReAdded (2023)/ReAdded.mkv") in chain.files


def test_reverse_strm_remove_multi_episode_and_plex_error_retry_and_structured_stats() -> None:
    """
    回归 P-BE3 & D3 & 去中文解析统计：
    1. 双集网盘记录（episodes="E01-E02"）反向移 STRM 设 episode=None，一次移除两集绑定的同一 STRM；
    2. 候选库查询抛 PlexClientError 时转 CloudSyncError 重试，绝不误删待办；
    3. 统计计数走结构化 removed_plex_versions，不依赖匹配中文文案。
    """
    deleted_plex: list[tuple[str, int]] = []
    fail_strm_lib = [True]

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if method == "DELETE" and path.startswith("/library/metadata/"):
            parts = path.strip("/").split("/")
            deleted_plex.append((parts[2], int(parts[4])))
            return 204, ""
        if path == "/library/sections/1/all":
            return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}
        if path == "/library/sections/2/all":
            if fail_strm_lib[0]:
                return 503, {"error": "busy"}
            if query.get("guid") == "tmdb://55501":
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                    "ratingKey": "500", "title": "DoubleShow", "year": 2024, "Guid": [{"id": "tmdb://55501"}],
                }]}}
            if query.get("show.id") == "500":
                return 200, {"MediaContainer": {"totalSize": 2, "Metadata": [
                    {"ratingKey": "501", "grandparentRatingKey": "500", "parentIndex": 1, "index": 1, "Media": [{"id": 61, "Part": [{"id": 601, "file": "/strm/tv/DoubleShow/Season 01/DoubleShow.S01E01-E02.strm"}]}]},
                    {"ratingKey": "502", "grandparentRatingKey": "500", "parentIndex": 1, "index": 2, "Media": [{"id": 62, "Part": [{"id": 602, "file": "/strm/tv/DoubleShow/Season 01/DoubleShow.S01E01-E02.strm"}]}]},
                ]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    chain = _FakeCloudChain({})
    storage = CloudStorage(chain_factory=lambda: chain, helper_factory=_FakeStorageHelper)
    clock = FakeClock()
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(
        name="MainPlex",
        host="http://plex:32400",
        server_id="s1",
        libraries=[
            PlexLibraryInfo(id="1", title="LocalTV", type="show", locations=["/local/tv"]),
            PlexLibraryInfo(id="2", title="StrmTV", type="show", locations=["/strm/tv"]),
        ],
        libraries_synced_at=1.0,
    )
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    mgr = CloudCleaner(store=store, plex_api=api, servers_provider=lambda: ([srv], {"MainPlex": ep}), storage=storage, clock=clock)
    mgr.configure(
        delete_enabled=False, strm_remove_enabled=True,
        raw_mappings=[{"plex_prefix": "/strm/tv", "storage": "115", "cloud_prefix": "/cloud/tv", "server_id": "s1"}],
    )

    job = mgr.enqueue_reverse_strm_remove({
        "history_id": 201, "title": "DoubleShow", "year": "2024", "type": "电视剧",
        "media_source": "themoviedb", "media_id": "55501", "seasons": "S01", "episodes": "E01-E02",
        "dest": "/cloud/tv/DoubleShow/Season 01/DoubleShow.S01E01-E02.mkv",
        "dest_storage": "115", "destination_status": "deleted",
    })
    assert job is not None and job.payload["episode"] is None

    # 1. STRM 库报错 -> 不得当成空列表删掉待办，转重试
    mgr.process_due_jobs()
    assert deleted_plex == []
    paused = store.get_job(job.job_id)
    assert paused is not None and paused.category == "disk_offline"

    # 2. STRM 库恢复 -> 一次移除第 1、2 集对应的双集 STRM，且结构化计数入库统计
    fail_strm_lib[0] = False
    clock.advance(60.0)
    mgr.process_due_jobs()
    assert deleted_plex == [("501", 61), ("502", 62)]
    assert store.get_job(job.job_id) is None
    recent = store.list_recent()
    assert recent and recent[0].removed_plex_versions == 2
    assert store.get_stats().week_cleaned_count == 1


def test_forward_delete_cloud_missing_records_storage_parent_dir_and_short_summary() -> None:
    """正向删网盘未找到对应视频文件时，在详情记录存储显示名与网盘父目录，外层摘要输出不含长路径的短句。"""
    api, _ = make_test_plex_api(lambda *a: (200, {}))
    chain = _FakeCloudChain({})
    storage = CloudStorage(chain_factory=lambda: chain, helper_factory=_FakeStorageHelper)
    clock = FakeClock()
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    mgr = CloudCleaner(store=store, plex_api=api, servers_provider=lambda: ([], {}), storage=storage, clock=clock)
    mgr.configure(
        delete_enabled=True,
        strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/strm/movies", "storage": "115", "cloud_prefix": "/cloud/movies"}],
    )

    ev = IntegrationEvent(
        event_id="cloud-miss-1",
        type="media.deleted",
        time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="GhostFilm", year=2024, guids=["tmdb://99100"]),
        deleted_parts=[IntegrationEventPart(path="/strm/movies/GhostFilm (2024)/GhostFilm.strm", kind="strm")],
    )
    for j in mgr.build_forward_delete_jobs("id:s1", ev):
        store.put_job(j)
    mgr.process_due_jobs()

    recent = store.list_recent()
    assert len(recent) == 1
    assert recent[0].summary == "网盘对应目录下未找到视频文件，未改动网盘"
    assert "/cloud/movies" not in recent[0].summary
    assert recent[0].kept_notes == [
        "在「115网盘」目录「/cloud/movies/GhostFilm (2024)」下未找到对应视频文件，未改动网盘文件（请核对网盘目录对应）"
    ]


def test_list_candidates_cloud_error_hides_raw_exception_class_and_colon() -> None:
    """列举网盘目录抛异常或失败时返回自然提示句，不暴露异常类名与冒号。"""

    class _ExplodingChain(_FakeCloudChain):
        def list_files_strict(self, fileitem: FileItem) -> list[FileItem]:
            raise RuntimeError("boom")

    api, _ = make_test_plex_api(lambda *a: (200, {}))
    storage = CloudStorage(chain_factory=lambda: _ExplodingChain({}), helper_factory=_FakeStorageHelper)
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    mgr = CloudCleaner(store=store, plex_api=api, servers_provider=lambda: ([], {}), storage=storage, clock=FakeClock())

    res = mgr.list_candidates(storage="115", cloud_parent="/")
    assert res.cloud_error == "存储「115网盘」列举目录失败，可直接输入路径或稍后重试"
    assert "RuntimeError" not in res.cloud_error
    assert "：" not in res.cloud_error


def _build_cloud_tree(storage_id: str, dirs: list[str], files: list[tuple[str, int]]) -> dict[tuple[str, str], FileItem]:
    """按给定目录与文件列表构造网盘目录树测试夹具，模拟真实 u115 目录末尾 /、无点 extension 与数值 fileid。"""
    tree: dict[tuple[str, str], FileItem] = {}
    seq = [20000]

    def _next_id() -> str:
        seq[0] += 1
        return str(seq[0])

    def _add_dir(raw: str) -> None:
        p = Path(raw)
        for anc in [p, *p.parents]:
            s = anc.as_posix()
            if s != "/" and (storage_id, s) not in tree:
                tree[(storage_id, s)] = FileItem(
                    storage=storage_id,
                    fileid=_next_id(),
                    type="dir",
                    path=f"{s}/",
                    name=anc.name,
                    basename=anc.name,
                    extension=None,
                )

    for d in dirs:
        _add_dir(d)
    for fp, sz in files:
        p = Path(fp)
        _add_dir(p.parent.as_posix())
        tree[(storage_id, fp)] = FileItem(
            storage=storage_id,
            fileid=_next_id(),
            type="file",
            path=fp,
            name=p.name,
            basename=p.stem,
            extension=p.suffix[1:] or None,
            size=sz,
        )
    return tree


def _run_forward_event(
    mgr: CloudCleaner,
    store: StateStore,
    *,
    event_id: str,
    strm_path: str,
    media_type: str = "movie",
    title: str = "",
    show_title: str | None = None,
    year: int | None = None,
    season: int | None = None,
    episode: int | None = None,
    size: int | None = None,
    server_key: str = "id:s1",
) -> None:
    ev = IntegrationEvent(
        event_id=event_id,
        type="media.deleted",
        item=IntegrationEventItem(
            type="episode" if media_type == "tv" else "movie",
            title=title or None,
            show_title=show_title,
            year=year,
            season=season,
            episode=episode,
        ),
        deleted_parts=[IntegrationEventPart(path=strm_path, kind="strm", size=size)],
    )
    jobs = mgr.build_forward_delete_jobs(server_key, ev)
    assert len(jobs) == 1
    store.put_job(jobs[0])
    mgr.process_due_jobs()


def test_forward_delete_one_level_mapping_cleans_empty_movie_dir_and_keeps_nonempty_dir() -> None:
    """
    一级目录映射 /Link ⇄ /Media：
    1. 影片目录直接位于一级目录下（len(path_parts) == 2），清完附属文件变空后正常删除该影片目录并保留 /Media；
    2. 目录内含 Subs/ 子目录或未知文件 notes.pdf 时，仅清顶层白名单附属文件并谨慎保留非空影片目录不盲删。
    """
    tree = _build_cloud_tree(
        "115",
        dirs=["/Media"],
        files=[
            ("/Media/盗梦空间 (2010)/盗梦空间.mkv", 5000),
            ("/Media/盗梦空间 (2010)/盗梦空间.nfo", 200),
            ("/Media/盗梦空间 (2010)/盗梦空间.zh.srt", 300),
            ("/Media/盗梦空间 (2010)/poster.jpg", 400),
            ("/Media/盗梦空间 (2010)/.plexmatch", 50),
            ("/Media/星际穿越 (2014)/星际穿越.mkv", 6000),
            ("/Media/星际穿越 (2014)/星际穿越.nfo", 200),
            ("/Media/星际穿越 (2014)/poster.jpg", 400),
            ("/Media/星际穿越 (2014)/Subs/chs.srt", 100),
            ("/Media/信条 (2020)/信条.mkv", 7000),
            ("/Media/信条 (2020)/poster.jpg", 400),
            ("/Media/信条 (2020)/notes.pdf", 800),
        ],
    )
    chain = _FakeCloudChain(tree)
    storage = CloudStorage(
        chain_factory=lambda: chain,
        helper_factory=_FakeStorageHelper,
        directory_helper_factory=lambda: SimpleNamespace(get_media_cleanup_root=lambda item: None),
    )
    api, _ = make_test_plex_api(lambda *a: (200, {}))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    srv = PlexServerStatus(
        name="MainPlex",
        host="http://plex:32400",
        server_id="s1",
        libraries=[PlexLibraryInfo(id="1", title="All", type="movie", locations=["/Link"])],
        libraries_synced_at=1.0,
    )
    mgr = CloudCleaner(
        store=store,
        plex_api=api,
        servers_provider=lambda: ([srv], {"MainPlex": PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")}),
        storage=storage,
        clock=FakeClock(),
    )
    mgr.configure(
        delete_enabled=True,
        strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/Link", "storage": "115", "cloud_prefix": "/Media", "server_id": "s1"}],
    )

    # 1. 纯白名单附属文件全部删空 -> 删掉 /Media/盗梦空间 (2010)，保留 /Media
    _run_forward_event(
        mgr,
        store,
        event_id="l1-clean",
        strm_path="/Link/盗梦空间 (2010)/盗梦空间.strm",
        title="盗梦空间",
        year=2010,
        size=5000,
    )
    assert ("115", "/Media/盗梦空间 (2010)") not in chain.files
    assert ("115", "/Media") in chain.files
    assert store.list_recent()[0].removed_dirs == ["/Media/盗梦空间 (2010)"]

    # 2. 含 Subs/ 子目录 -> 清理顶层附属文件但谨慎保留 Subs/ 与 /Media/星际穿越 (2014)
    _run_forward_event(
        mgr,
        store,
        event_id="l1-subs",
        strm_path="/Link/星际穿越 (2014)/星际穿越.strm",
        title="星际穿越",
        year=2014,
        size=6000,
    )
    assert ("115", "/Media/星际穿越 (2014)/星际穿越.mkv") not in chain.files
    assert ("115", "/Media/星际穿越 (2014)/星际穿越.nfo") not in chain.files
    assert ("115", "/Media/星际穿越 (2014)/poster.jpg") not in chain.files
    assert ("115", "/Media/星际穿越 (2014)/Subs/chs.srt") in chain.files
    assert ("115", "/Media/星际穿越 (2014)") in chain.files
    assert store.list_recent()[0].removed_dirs == []

    # 3. 含未知文件 notes.pdf -> 清理 poster.jpg，保留 notes.pdf 与 /Media/信条 (2020)
    _run_forward_event(
        mgr,
        store,
        event_id="l1-unknown",
        strm_path="/Link/信条 (2020)/信条.strm",
        title="信条",
        year=2020,
        size=7000,
    )
    assert ("115", "/Media/信条 (2020)/poster.jpg") not in chain.files
    assert ("115", "/Media/信条 (2020)/notes.pdf") in chain.files
    assert ("115", "/Media/信条 (2020)") in chain.files
    assert store.list_recent()[0].removed_dirs == []


def test_forward_delete_stop_root_protects_plex_sublibrary_and_host_cleanup_root() -> None:
    """总目录映射 /Link ⇄ /Media/MP 时，自动按命中的 Plex 子库与宿主 DirectoryHelper 边界锁定 stop_root。"""
    tree = _build_cloud_tree(
        "115",
        dirs=["/Media/MP/电影/外语电影", "/Media/MP/电影/外语经典 (2020)"],
        files=[
            ("/Media/MP/电影/外语电影/盗梦空间 (2010)/盗梦空间.mkv", 4000),
            ("/Media/MP/电影/外语电影/盗梦空间 (2010)/poster.jpg", 300),
            ("/Media/MP/电影/外语电影/直接平铺.mkv", 3000),
            ("/Media/MP/电影/外语电影/直接平铺.nfo", 100),
            ("/Media/MP/电影/外语电影/直接平铺.zh.srt", 100),
            ("/Media/MP/电影/外语电影/poster.jpg", 300),
            ("/Media/MP/电影/外语经典 (2020)/霸王别姬.mkv", 4500),
            ("/Media/MP/电影/外语经典 (2020)/霸王别姬.nfo", 120),
            ("/Media/MP/电影/外语经典 (2020)/poster.jpg", 300),
        ],
    )
    chain = _FakeCloudChain(tree)
    host_roots = {
        "/Media/MP/电影/外语经典 (2020)/霸王别姬.mkv": Path("/Media/MP/电影/外语经典 (2020)"),
    }
    storage = CloudStorage(
        chain_factory=lambda: chain,
        helper_factory=_FakeStorageHelper,
        directory_helper_factory=lambda: SimpleNamespace(
            get_media_cleanup_root=lambda item: host_roots.get(str(item.path))
        ),
    )
    api, _ = make_test_plex_api(lambda *a: (200, {}))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    srv = PlexServerStatus(
        name="MainPlex",
        host="http://plex:32400",
        server_id="s1",
        libraries=[PlexLibraryInfo(id="1", title="外语电影", type="movie", locations=["/Link/电影/外语电影"])],
        libraries_synced_at=1.0,
    )
    mgr = CloudCleaner(
        store=store,
        plex_api=api,
        servers_provider=lambda: ([srv], {"MainPlex": PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")}),
        storage=storage,
        clock=FakeClock(),
    )
    mgr.configure(
        delete_enabled=True,
        strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/Link", "storage": "115", "cloud_prefix": "/Media/MP", "server_id": "s1"}],
    )

    # 1. 子库下的独立电影目录被删空，子库目录 /Media/MP/电影/外语电影 完好保留
    _run_forward_event(
        mgr,
        store,
        event_id="sublib-1",
        strm_path="/Link/电影/外语电影/盗梦空间 (2010)/盗梦空间.strm",
        title="盗梦空间",
        year=2010,
        size=4000,
    )
    assert ("115", "/Media/MP/电影/外语电影/盗梦空间 (2010)") not in chain.files
    assert ("115", "/Media/MP/电影/外语电影") in chain.files

    # 2. 直接散放在子库根下的影片只删同名附属，绝不碰子库公共海报与子库目录
    _run_forward_event(
        mgr,
        store,
        event_id="sublib-flat",
        strm_path="/Link/电影/外语电影/直接平铺.strm",
        title="直接平铺",
        size=3000,
    )
    assert ("115", "/Media/MP/电影/外语电影/直接平铺.nfo") not in chain.files
    assert ("115", "/Media/MP/电影/外语电影/直接平铺.zh.srt") not in chain.files
    assert ("115", "/Media/MP/电影/外语电影/poster.jpg") in chain.files
    assert ("115", "/Media/MP/电影/外语电影") in chain.files

    # 3. 即使目录名带年份，命中宿主 DirectoryHelper 边界时仍绝不删除该边界目录
    _run_forward_event(
        mgr,
        store,
        event_id="host-root-1",
        strm_path="/Link/电影/外语经典 (2020)/霸王别姬.strm",
        title="霸王别姬",
        size=4500,
    )
    assert ("115", "/Media/MP/电影/外语经典 (2020)/霸王别姬.nfo") not in chain.files
    assert ("115", "/Media/MP/电影/外语经典 (2020)/poster.jpg") in chain.files
    assert ("115", "/Media/MP/电影/外语经典 (2020)") in chain.files


def test_forward_delete_deep_category_collection_and_flat_year_dirs_protected() -> None:
    """
    一级目录映射 /Link ⇄ /Media 下多级分类、合集与纯年份目录保护：
    1. 多级深层分类 + 合集目录仅删最内层单片目录，上层漫威系列/欧美/4K/电影/MP/Media 全部保留；
    2. 散装平铺在分类目录香港电影/与纯年份目录 2024/ 的最后一部片删掉后，仅清同名附属并保留分类目录；
    3. 带年份合集目录漫威 (2008)/ 下含未知子目录钢铁侠2 (2010)/ 时，仅清同名附属并保留合集海报与目录。
    """
    tree = _build_cloud_tree(
        "115",
        dirs=["/Media/MP/电影/4K/欧美/漫威系列", "/Media/电影/香港电影", "/Media/MP/电影/香港电影/2024"],
        files=[
            ("/Media/MP/电影/4K/欧美/漫威系列/钢铁侠 (2008)/钢铁侠.mkv", 5000),
            ("/Media/MP/电影/4K/欧美/漫威系列/钢铁侠 (2008)/钢铁侠.nfo", 100),
            ("/Media/MP/电影/4K/欧美/漫威系列/钢铁侠 (2008)/poster.jpg", 200),
            ("/Media/电影/香港电影/无间道.2002.mkv", 4000),
            ("/Media/电影/香港电影/无间道.2002.nfo", 100),
            ("/Media/电影/香港电影/无间道.2002.zh.srt", 100),
            ("/Media/电影/香港电影/poster.jpg", 200),
            ("/Media/MP/电影/香港电影/2024/无间道.mkv", 4000),
            ("/Media/MP/电影/香港电影/2024/无间道.nfo", 100),
            ("/Media/MP/电影/香港电影/2024/无间道.zh.srt", 100),
            ("/Media/MP/电影/香港电影/2024/poster.jpg", 200),
            ("/Media/漫威 (2008)/钢铁侠.mkv", 5000),
            ("/Media/漫威 (2008)/钢铁侠.nfo", 100),
            ("/Media/漫威 (2008)/poster.jpg", 200),
            ("/Media/漫威 (2008)/钢铁侠2 (2010)/钢铁侠2.mkv", 5500),
        ],
    )
    chain = _FakeCloudChain(tree)
    storage = CloudStorage(
        chain_factory=lambda: chain,
        helper_factory=_FakeStorageHelper,
        directory_helper_factory=lambda: SimpleNamespace(get_media_cleanup_root=lambda item: None),
    )
    api, _ = make_test_plex_api(lambda *a: (200, {}))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    srv = PlexServerStatus(
        name="MainPlex",
        host="http://plex:32400",
        server_id="s1",
        libraries=[PlexLibraryInfo(id="1", title="电影", type="movie", locations=["/Link/电影"])],
        libraries_synced_at=1.0,
    )
    mgr = CloudCleaner(
        store=store,
        plex_api=api,
        servers_provider=lambda: ([srv], {"MainPlex": PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")}),
        storage=storage,
        clock=FakeClock(),
    )
    mgr.configure(
        delete_enabled=True,
        strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/Link", "storage": "115", "cloud_prefix": "/Media", "server_id": "s1"}],
    )

    # 1. 多级深层分类 + 合集 -> 只删 钢铁侠 (2008)
    _run_forward_event(
        mgr,
        store,
        event_id="deep-1",
        strm_path="/Link/MP/电影/4K/欧美/漫威系列/钢铁侠 (2008)/钢铁侠.strm",
        title="钢铁侠",
        year=2008,
        size=5000,
    )
    assert ("115", "/Media/MP/电影/4K/欧美/漫威系列/钢铁侠 (2008)") not in chain.files
    for keep_dir in (
        "/Media/MP/电影/4K/欧美/漫威系列",
        "/Media/MP/电影/4K/欧美",
        "/Media/MP/电影/4K",
        "/Media/MP/电影",
        "/Media/MP",
        "/Media",
    ):
        assert ("115", keep_dir) in chain.files

    # 2. 散装平铺在分类目录香港电影/ -> 只删同名附属，保留香港电影与 poster.jpg
    _run_forward_event(
        mgr,
        store,
        event_id="flat-hk",
        strm_path="/Link/电影/香港电影/无间道.2002.strm",
        title="无间道",
        year=2002,
        size=4000,
    )
    assert ("115", "/Media/电影/香港电影/无间道.2002.nfo") not in chain.files
    assert ("115", "/Media/电影/香港电影/无间道.2002.zh.srt") not in chain.files
    assert ("115", "/Media/电影/香港电影/poster.jpg") in chain.files
    assert ("115", "/Media/电影/香港电影") in chain.files

    # 3. 散装平铺在纯年份目录 2024/ -> 绝不误把 2024 当作品目录删掉
    _run_forward_event(
        mgr,
        store,
        event_id="flat-year",
        strm_path="/Link/MP/电影/香港电影/2024/无间道.strm",
        title="无间道",
        year=2002,
        size=4000,
    )
    assert ("115", "/Media/MP/电影/香港电影/2024/无间道.nfo") not in chain.files
    assert ("115", "/Media/MP/电影/香港电影/2024/无间道.zh.srt") not in chain.files
    assert ("115", "/Media/MP/电影/香港电影/2024/poster.jpg") in chain.files
    assert ("115", "/Media/MP/电影/香港电影/2024") in chain.files
    assert ("115", "/Media/MP/电影/香港电影") in chain.files

    # 4. 带年份合集目录下存在未知子目录 -> 仅删同名附属，保护合集公共海报与目录
    _run_forward_event(
        mgr,
        store,
        event_id="col-year",
        strm_path="/Link/漫威 (2008)/钢铁侠.strm",
        title="钢铁侠",
        year=2008,
        size=5000,
    )
    assert ("115", "/Media/漫威 (2008)/钢铁侠.nfo") not in chain.files
    assert ("115", "/Media/漫威 (2008)/poster.jpg") in chain.files
    assert ("115", "/Media/漫威 (2008)/钢铁侠2 (2010)/钢铁侠2.mkv") in chain.files
    assert ("115", "/Media/漫威 (2008)") in chain.files


def test_forward_delete_multi_version_same_dir_only_cleans_safe_same_stem_companions() -> None:
    """同目录多版本留存时绝不删目录，且不误伤另一版本（含前缀包含与同 stem 不同后缀）附属文件及公共海报。"""
    tree = _build_cloud_tree(
        "115",
        dirs=[],
        files=[
            ("/Media/盗梦空间 (2010)/盗梦空间.1080p.mkv", 4000),
            ("/Media/盗梦空间 (2010)/盗梦空间.1080p.nfo", 100),
            ("/Media/盗梦空间 (2010)/盗梦空间.1080p.zh-cn.srt", 100),
            ("/Media/盗梦空间 (2010)/盗梦空间.1080p-thumb.jpg", 100),
            ("/Media/盗梦空间 (2010)/盗梦空间.4K.mkv", 9000),
            ("/Media/盗梦空间 (2010)/盗梦空间.4K.nfo", 100),
            ("/Media/盗梦空间 (2010)/盗梦空间.mkv", 5000),
            ("/Media/盗梦空间 (2010)/盗梦空间.nfo", 100),
            ("/Media/盗梦空间 (2010)/poster.jpg", 300),
            ("/Media/星际穿越 (2014)/星际穿越.mkv", 5000),
            ("/Media/星际穿越 (2014)/星际穿越.mp4", 4500),
            ("/Media/星际穿越 (2014)/星际穿越.nfo", 100),
            ("/Media/星际穿越 (2014)/星际穿越.srt", 100),
        ],
    )
    chain = _FakeCloudChain(tree)
    storage = CloudStorage(
        chain_factory=lambda: chain,
        helper_factory=_FakeStorageHelper,
        directory_helper_factory=lambda: SimpleNamespace(get_media_cleanup_root=lambda item: None),
    )
    api, _ = make_test_plex_api(lambda *a: (200, {}))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    mgr = CloudCleaner(store=store, plex_api=api, servers_provider=lambda: ([], {}), storage=storage, clock=FakeClock())
    mgr.configure(
        delete_enabled=True,
        strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/Link", "storage": "115", "cloud_prefix": "/Media"}],
    )

    # 1. 删 1080p 版 -> 仅清 1080p 同名附属，保留 4K、普通版与 poster.jpg
    _run_forward_event(
        mgr,
        store,
        event_id="mv-1080p",
        strm_path="/Link/盗梦空间 (2010)/盗梦空间.1080p.mkv.strm",
        title="盗梦空间",
        year=2010,
        size=4000,
    )
    assert ("115", "/Media/盗梦空间 (2010)/盗梦空间.1080p.nfo") not in chain.files
    assert ("115", "/Media/盗梦空间 (2010)/盗梦空间.1080p.zh-cn.srt") not in chain.files
    assert ("115", "/Media/盗梦空间 (2010)/盗梦空间.1080p-thumb.jpg") not in chain.files
    assert ("115", "/Media/盗梦空间 (2010)/盗梦空间.4K.nfo") in chain.files
    assert ("115", "/Media/盗梦空间 (2010)/盗梦空间.nfo") in chain.files
    assert ("115", "/Media/盗梦空间 (2010)/poster.jpg") in chain.files
    assert ("115", "/Media/盗梦空间 (2010)") in chain.files

    # 2. 删 盗梦空间.mkv 而 盗梦空间.4K.mkv 仍在 -> 清 盗梦空间.nfo 但不误伤 盗梦空间.4K.nfo
    _run_forward_event(
        mgr,
        store,
        event_id="mv-base",
        strm_path="/Link/盗梦空间 (2010)/盗梦空间.mkv.strm",
        title="盗梦空间",
        year=2010,
        size=5000,
    )
    assert ("115", "/Media/盗梦空间 (2010)/盗梦空间.nfo") not in chain.files
    assert ("115", "/Media/盗梦空间 (2010)/盗梦空间.4K.mkv") in chain.files
    assert ("115", "/Media/盗梦空间 (2010)/盗梦空间.4K.nfo") in chain.files
    assert ("115", "/Media/盗梦空间 (2010)/poster.jpg") in chain.files

    # 3. 删 星际穿越.mkv 但同 stem 星际穿越.mp4 仍在 -> 保留共享的 星际穿越.nfo / 星际穿越.srt
    _run_forward_event(
        mgr,
        store,
        event_id="mv-same-stem",
        strm_path="/Link/星际穿越 (2014)/星际穿越.mkv.strm",
        title="星际穿越",
        year=2014,
        size=5000,
    )
    assert ("115", "/Media/星际穿越 (2014)/星际穿越.mp4") in chain.files
    assert ("115", "/Media/星际穿越 (2014)/星际穿越.nfo") in chain.files
    assert ("115", "/Media/星际穿越 (2014)/星际穿越.srt") in chain.files
    assert ("115", "/Media/星际穿越 (2014)") in chain.files


def test_forward_delete_tv_seasons_release_group_and_movie_multidisc_bounded_cleanup() -> None:
    """
    多级分类下剧集季目录、压制组剧目录与电影分碟目录两步有界清理：
    1. 剧集删单集仅清该集附属、保留季目录；删空 Season 01 时清季目录但因 Season 02 仍在保留剧目录；
    2. 删空 Season 02 后清剧目录附属并删空剧目录，立即停止绝不碰上层日番分类目录；
    3. 压制组命名剧目录 [VCB-Studio] Frieren 与电影分碟指环王 (2003)/CD1、CD2 同口径收尾。
    """
    tree = _build_cloud_tree(
        "115",
        dirs=["/Media/MP/电视剧/日番", "/Media/MP/电影/外语电影"],
        files=[
            ("/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/tvshow.nfo", 200),
            ("/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/poster.jpg", 300),
            ("/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲.S01E01.mkv", 2000),
            ("/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲.S01E01.nfo", 100),
            ("/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲.S01E01.zh.srt", 100),
            ("/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲.S01E02.mkv", 2000),
            ("/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲.S01E02.nfo", 100),
            ("/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/season01-poster.jpg", 200),
            ("/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 02/葬送的芙莉莲.S02E01.mkv", 2100),
            ("/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 02/葬送的芙莉莲.S02E01.nfo", 100),
            ("/Media/MP/电视剧/日番/[VCB-Studio] Frieren/tvshow.nfo", 200),
            ("/Media/MP/电视剧/日番/[VCB-Studio] Frieren/Season 01/[VCB-Studio] Frieren [01][1080p].mkv", 2200),
            ("/Media/MP/电视剧/日番/[VCB-Studio] Frieren/Season 01/[VCB-Studio] Frieren [01][1080p].ass", 80),
            ("/Media/MP/电影/外语电影/指环王 (2003)/poster.jpg", 300),
            ("/Media/MP/电影/外语电影/指环王 (2003)/CD1/指环王.CD1.mkv", 4000),
            ("/Media/MP/电影/外语电影/指环王 (2003)/CD1/指环王.CD1.nfo", 100),
            ("/Media/MP/电影/外语电影/指环王 (2003)/CD2/指环王.CD2.mkv", 4100),
            ("/Media/MP/电影/外语电影/指环王 (2003)/CD2/指环王.CD2.nfo", 100),
        ],
    )
    chain = _FakeCloudChain(tree)
    storage = CloudStorage(
        chain_factory=lambda: chain,
        helper_factory=_FakeStorageHelper,
        directory_helper_factory=lambda: SimpleNamespace(get_media_cleanup_root=lambda item: None),
    )
    api, _ = make_test_plex_api(lambda *a: (200, {}))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    mgr = CloudCleaner(store=store, plex_api=api, servers_provider=lambda: ([], {}), storage=storage, clock=FakeClock())
    mgr.configure(
        delete_enabled=True,
        strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/Link", "storage": "115", "cloud_prefix": "/Media"}],
    )

    # 1. 删 S01E01（S01E02 仍在）-> 仅清 S01E01 同名附属，保留 Season 01 与季海报
    _run_forward_event(
        mgr,
        store,
        event_id="tv-e1",
        strm_path="/Link/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲.S01E01.strm",
        media_type="tv",
        show_title="葬送的芙莉莲",
        title="第 1 集",
        year=2023,
        season=1,
        episode=1,
        size=2000,
    )
    assert ("115", "/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲.S01E01.nfo") not in chain.files
    assert ("115", "/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲.S01E01.zh.srt") not in chain.files
    assert ("115", "/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/season01-poster.jpg") in chain.files
    assert ("115", "/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01") in chain.files

    # 2. 删 S01E02（Season 01 变空，Season 02 仍在）-> 清空并删 Season 01，保留剧目录与 tvshow.nfo/poster.jpg
    _run_forward_event(
        mgr,
        store,
        event_id="tv-e2",
        strm_path="/Link/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲.S01E02.strm",
        media_type="tv",
        show_title="葬送的芙莉莲",
        title="第 2 集",
        year=2023,
        season=1,
        episode=2,
        size=2000,
    )
    assert ("115", "/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 01") not in chain.files
    assert ("115", "/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)") in chain.files
    assert ("115", "/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/tvshow.nfo") in chain.files
    assert ("115", "/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/poster.jpg") in chain.files

    # 3. 删 S02E01（全剧最后一季变空）-> 删 Season 02 并清空删除剧目录，绝不碰上层日番分类目录
    _run_forward_event(
        mgr,
        store,
        event_id="tv-s2e1",
        strm_path="/Link/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 02/葬送的芙莉莲.S02E01.strm",
        media_type="tv",
        show_title="葬送的芙莉莲",
        title="第 1 集",
        year=2023,
        season=2,
        episode=1,
        size=2100,
    )
    assert ("115", "/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 02") not in chain.files
    assert ("115", "/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)") not in chain.files
    assert ("115", "/Media/MP/电视剧/日番") in chain.files
    assert store.list_recent()[0].removed_dirs == [
        "/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)/Season 02",
        "/Media/MP/电视剧/日番/葬送的芙莉莲 (2023)",
    ]

    # 4. 压制组命名剧目录 [VCB-Studio] Frieren -> 清空 Season 01 与剧目录，保日番
    _run_forward_event(
        mgr,
        store,
        event_id="tv-vcb",
        strm_path="/Link/MP/电视剧/日番/[VCB-Studio] Frieren/Season 01/[VCB-Studio] Frieren [01][1080p].strm",
        media_type="tv",
        show_title="葬送的芙莉莲",
        title="第 1 集",
        season=1,
        episode=1,
        size=2200,
    )
    assert ("115", "/Media/MP/电视剧/日番/[VCB-Studio] Frieren/Season 01") not in chain.files
    assert ("115", "/Media/MP/电视剧/日番/[VCB-Studio] Frieren") not in chain.files
    assert ("115", "/Media/MP/电视剧/日番") in chain.files

    # 5. 电影分碟 CD1 / CD2 -> 删空 CD1 保主目录，再删空 CD2 连同指环王 (2003) 一起删，保外语电影
    _run_forward_event(
        mgr,
        store,
        event_id="disc-1",
        strm_path="/Link/MP/电影/外语电影/指环王 (2003)/CD1/指环王.CD1.strm",
        media_type="movie",
        title="指环王",
        year=2003,
        size=4000,
    )
    assert ("115", "/Media/MP/电影/外语电影/指环王 (2003)/CD1") not in chain.files
    assert ("115", "/Media/MP/电影/外语电影/指环王 (2003)") in chain.files
    assert ("115", "/Media/MP/电影/外语电影/指环王 (2003)/poster.jpg") in chain.files

    _run_forward_event(
        mgr,
        store,
        event_id="disc-2",
        strm_path="/Link/MP/电影/外语电影/指环王 (2003)/CD2/指环王.CD2.strm",
        media_type="movie",
        title="指环王",
        year=2003,
        size=4100,
    )
    assert ("115", "/Media/MP/电影/外语电影/指环王 (2003)/CD2") not in chain.files
    assert ("115", "/Media/MP/电影/外语电影/指环王 (2003)") not in chain.files
    assert ("115", "/Media/MP/电影/外语电影") in chain.files


def test_forward_delete_cloud_list_or_companion_error_does_not_delete_dir_or_retry_job() -> None:
    """主视频删除成功后列目录限流报错或附属文件删除偶发失败时，绝不误删文件夹且不打回重试死循环。"""

    class _RateLimitedChain(_FakeCloudChain):
        def __init__(self, files: dict[tuple[str, str], FileItem], *, fail_list_after_delete: bool = False) -> None:
            super().__init__(files)
            self.fail_list_after_delete = fail_list_after_delete
            self.fail_paths: set[str] = set()

        def list_files_strict(self, fileitem: FileItem) -> list[FileItem]:
            if self.fail_list_after_delete and self.deleted_items:
                raise StorageQueryError("OpenList/115 strict pagination failed")
            return super().list_files_strict(fileitem)

        def delete_file(self, item: FileItem) -> bool:
            if str(item.path) in self.fail_paths:
                raise RuntimeError("rate limited")
            return super().delete_file(item)

    # 1. list_files_strict 抛 StorageQueryError -> 绝不删目录，任务正常结束无待办残留
    tree1 = _build_cloud_tree(
        "115",
        dirs=[],
        files=[
            ("/Media/盗梦空间 (2010)/盗梦空间.mkv", 5000),
            ("/Media/盗梦空间 (2010)/poster.jpg", 300),
        ],
    )
    chain1 = _RateLimitedChain(tree1, fail_list_after_delete=True)
    storage1 = CloudStorage(
        chain_factory=lambda: chain1,
        helper_factory=_FakeStorageHelper,
        directory_helper_factory=lambda: SimpleNamespace(get_media_cleanup_root=lambda item: None),
    )
    api, _ = make_test_plex_api(lambda *a: (200, {}))
    data1: dict[str, Any] = {}
    store1 = StateStore(get_data=data1.get, save_data=data1.__setitem__, clock=FakeClock())
    mgr1 = CloudCleaner(
        store=store1, plex_api=api, servers_provider=lambda: ([], {}), storage=storage1, clock=FakeClock()
    )
    mgr1.configure(
        delete_enabled=True,
        strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/Link", "storage": "115", "cloud_prefix": "/Media"}],
    )
    _run_forward_event(
        mgr1,
        store1,
        event_id="err-list",
        strm_path="/Link/盗梦空间 (2010)/盗梦空间.mkv.strm",
        title="盗梦空间",
        year=2010,
        size=5000,
    )
    assert [it.path for it in chain1.deleted_items] == ["/Media/盗梦空间 (2010)/盗梦空间.mkv"]
    assert ("115", "/Media/盗梦空间 (2010)") in chain1.files
    assert ("115", "/Media/盗梦空间 (2010)/poster.jpg") in chain1.files
    assert store1.list_jobs() == []
    assert store1.list_recent()[0].removed_dirs == []

    # 2. 某个附属文件删除抛异常 -> 其余附属照常删，因仍有失败残留文件不删目录，任务仍正常完成不重试
    tree2 = _build_cloud_tree(
        "115",
        dirs=[],
        files=[
            ("/Media/星际穿越 (2014)/星际穿越.mkv", 6000),
            ("/Media/星际穿越 (2014)/星际穿越.nfo", 200),
            ("/Media/星际穿越 (2014)/poster.jpg", 300),
        ],
    )
    chain2 = _RateLimitedChain(tree2)
    chain2.fail_paths.add("/Media/星际穿越 (2014)/poster.jpg")
    storage2 = CloudStorage(
        chain_factory=lambda: chain2,
        helper_factory=_FakeStorageHelper,
        directory_helper_factory=lambda: SimpleNamespace(get_media_cleanup_root=lambda item: None),
    )
    data2: dict[str, Any] = {}
    store2 = StateStore(get_data=data2.get, save_data=data2.__setitem__, clock=FakeClock())
    mgr2 = CloudCleaner(
        store=store2, plex_api=api, servers_provider=lambda: ([], {}), storage=storage2, clock=FakeClock()
    )
    mgr2.configure(
        delete_enabled=True,
        strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/Link", "storage": "115", "cloud_prefix": "/Media"}],
    )
    _run_forward_event(
        mgr2,
        store2,
        event_id="err-comp",
        strm_path="/Link/星际穿越 (2014)/星际穿越.mkv.strm",
        title="星际穿越",
        year=2014,
        size=6000,
    )
    assert ("115", "/Media/星际穿越 (2014)/星际穿越.mkv") not in chain2.files
    assert ("115", "/Media/星际穿越 (2014)/星际穿越.nfo") not in chain2.files
    assert ("115", "/Media/星际穿越 (2014)/poster.jpg") in chain2.files
    assert ("115", "/Media/星际穿越 (2014)") in chain2.files
    assert store2.list_jobs() == []
    assert store2.list_recent()[0].removed_dirs == []


def _make_real_storage_chain(fm: FileManagerModule) -> StorageChain:
    """构造仅挂载真实 FileManagerModule 的隔离 StorageChain，避免加载无关宿主模块或插件。"""

    class _OnlyFileManagerCatalog:
        def get_running_modules(self, method: str) -> list[FileManagerModule]:
            return [fm] if hasattr(fm, method) else []

    class _EmptyPluginCatalog:
        def get_plugin_modules(self) -> dict[Any, Any]:
            return {}

    class _NoopQueue:
        def bind(self, _fn: Any) -> None:
            return None

    class _NoopMessageHelper:
        def put(self, *a: Any, **kw: Any) -> None:
            return None

    ctx = SimpleNamespace(
        module_manager=_OnlyFileManagerCatalog(),
        plugin_manager=_EmptyPluginCatalog(),
        event_manager=None,
        message_oper=None,
        music_artist_alias_repository=None,
        message_helper=_NoopMessageHelper(),
        file_cache=None,
        async_file_cache=None,
        message_queue=_NoopQueue(),
        module_dispatcher_factory=ModuleInvocationDispatcher,
        site_repository=None,
        subscription_activity=None,
        subscription_repository=None,
        subscription_search_repository=None,
        subscription_mutation_scope=None,
        sync_subscription_mutation_scope=None,
        subscription_delete_scope=None,
        sync_subscription_delete_scope=None,
        subscription_completion_scope=None,
        rule_group_mutation_scope=None,
        site_reference_mutation_scope=None,
        download_history_repository=None,
        transfer_history_repository=None,
        transfer_admission_repository=None,
        transfer_execution_repository=None,
        media_server_repository=None,
        download_failure_repository=None,
        download_pending_repository=None,
        user_repository=None,
        classification_service=None,
        legacy_transfer_command=None,
        configuration=build_chain_runtime_config(host_runtime_settings),
        configuration_provider=lambda: build_chain_runtime_config(host_runtime_settings),
        durable_event_writer=None,
        stop_state=None,
        system_service=None,
    )
    return StorageChain(runtime_context=ctx)  # type: ignore[arg-type]


def test_forward_delete_real_u115_driver_full_scraping_matrix_and_aux_dirs(monkeypatch: Any) -> None:
    """
    真实宿主驱动端到端契约验证（StorageChain -> FileManagerModule -> U115Pan）：
    仅在 115 OpenAPI 线协议层（/open/folder/get_info、/open/ufile/files、/open/ufile/delete）注入内存沙盒状态，
    端到端实跑目录末尾 /、fileid/cid 校验、全套 23 类刮削附属白名单、多季剧集、附属子目录、未知文件与限流保护。
    """
    storage_id = "storage-test-u115-0156"
    account = StorageConf(type="u115", name="115网盘", id=storage_id, config={"access_token": "t", "refresh_token": "r"})
    nodes: dict[str, dict[str, Any]] = {}
    id_to_path: dict[int, str] = {0: "/"}
    seq = [1000]

    def _add_dir(raw: str) -> None:
        p = Path(raw)
        for anc in reversed([p, *p.parents]):
            s = anc.as_posix()
            if s != "/" and s not in nodes:
                seq[0] += 1
                nodes[s] = {"id": seq[0], "is_file": False, "name": anc.name, "size": 0}
                id_to_path[seq[0]] = s

    def _add_file(raw: str, size: int) -> None:
        p = Path(raw)
        _add_dir(p.parent.as_posix())
        seq[0] += 1
        nodes[raw] = {"id": seq[0], "is_file": True, "name": p.name, "size": size}
        id_to_path[seq[0]] = raw

    sandbox = "/__cirvel_0156_sandbox_verify__"
    # 1. 全套 23 类白名单刮削附属 + 多级分类目录（电影/欧美/盗梦空间 (2010)）
    movie_dir = f"{sandbox}/电影/欧美/盗梦空间 (2010)"
    _add_file(f"{movie_dir}/盗梦空间.mkv", 5000)
    all_companions = [
        "movie.nfo", "盗梦空间.nfo", "poster.jpg", "fanart.jpeg", "clearlogo.png", "banner.webp",
        "landscape.tbn", "anim.gif", "cover.bmp", "盗梦空间-thumb.jpg", "盗梦空间.zh-Hans.default.srt",
        "盗梦空间.chs.ass", "盗梦空间.cht.ssa", "盗梦空间.sub", "盗梦空间.idx", "盗梦空间.eng.vtt",
        "盗梦空间.zh.sup", "盗梦空间.lrc", "README.txt", "metadata.xml", "盗梦空间.bif",
        ".plexmatch", ".DS_Store", "Thumbs.db", "desktop.ini",
    ]
    for cname in all_companions:
        _add_file(f"{movie_dir}/{cname}", 64)

    # 2. 多季剧集（含同季他集、单集剧照、季海报、剧集根海报与 NFO）
    show_dir = f"{sandbox}/电视剧/日番/葬送的芙莉莲 (2023)"
    for fn in ("tvshow.nfo", "poster.jpg", "fanart.jpg", "clearlogo.png", "banner.jpg", "landscape.jpg"):
        _add_file(f"{show_dir}/{fn}", 80)
    _add_file(f"{show_dir}/Season 01/season01-poster.jpg", 90)
    _add_file(f"{show_dir}/Season 01/葬送的芙莉莲.S01E01.mkv", 2000)
    _add_file(f"{show_dir}/Season 01/葬送的芙莉莲.S01E01.nfo", 50)
    _add_file(f"{show_dir}/Season 01/葬送的芙莉莲.S01E01-thumb.jpg", 50)
    _add_file(f"{show_dir}/Season 01/葬送的芙莉莲.S01E01.chs.ass", 50)
    _add_file(f"{show_dir}/Season 01/葬送的芙莉莲.S01E01.zh.sup", 50)
    _add_file(f"{show_dir}/Season 01/葬送的芙莉莲.S01E02.mkv", 2100)
    _add_file(f"{show_dir}/Season 01/葬送的芙莉莲.S01E02.nfo", 50)
    _add_file(f"{show_dir}/Season 02/葬送的芙莉莲.S02E01.mkv", 2200)
    _add_file(f"{show_dir}/Season 02/葬送的芙莉莲.S02E01.nfo", 50)

    # 3. 含非空附属子目录（.actors / extrafanart / Subs）与未知文件
    aux_dir = f"{sandbox}/电影/欧美/星际穿越 (2014)"
    _add_file(f"{aux_dir}/星际穿越.mkv", 6000)
    _add_file(f"{aux_dir}/poster.jpg", 70)
    _add_file(f"{aux_dir}/.actors/actor1.jpg", 40)
    _add_file(f"{aux_dir}/extrafanart/fanart1.jpg", 40)
    _add_file(f"{aux_dir}/Subs/chs.srt", 40)

    unk_dir = f"{sandbox}/电影/欧美/信条 (2020)"
    _add_file(f"{unk_dir}/信条.mkv", 7000)
    _add_file(f"{unk_dir}/poster.jpg", 70)
    _add_file(f"{unk_dir}/extras.rar", 500)

    # 4. 限流/风控场景（删完视频后 115 /open/ufile/files 返回 None）
    rl_dir = f"{sandbox}/电影/欧美/敦刻尔克 (2017)"
    _add_file(f"{rl_dir}/敦刻尔克.mkv", 4500)
    _add_file(f"{rl_dir}/poster.jpg", 70)

    rate_limit_list = [False]
    deleted_fids: list[int] = []

    class _FakeHttpResp:
        def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
            self.status_code = status_code
            self._payload = payload

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self) -> dict[str, Any]:
            return self._payload

    def fake_u115_http(
        self: Any,
        method: str,
        url: str,
        **kwargs: Any,
    ) -> _FakeHttpResp:
        if url.endswith("/open/folder/get_info"):
            raw_p = str((kwargs.get("data") or {}).get("path") or "").rstrip("/") or "/"
            node = nodes.get(raw_p)
            if node is None:
                return _FakeHttpResp(200, {"state": False, "code": 430004, "message": "not found", "data": {}})
            return _FakeHttpResp(
                200,
                {
                    "state": True,
                    "code": 0,
                    "data": {
                        "file_id": str(node["id"]),
                        "file_category": "1" if node["is_file"] else "0",
                        "file_name": node["name"],
                        "size_byte": node["size"],
                        "pick_code": f"pc{node['id']}",
                        "utime": 1700000000,
                    },
                },
            )
        if url.endswith("/open/ufile/files"):
            if rate_limit_list[0]:
                return _FakeHttpResp(429, {"state": False, "code": 429, "message": "too many requests"})
            params = kwargs.get("params") or {}
            cid = int(params["cid"])
            offset = int(params.get("offset") or 0)
            limit = int(params.get("limit") or 1000)
            parent = id_to_path.get(cid)
            if parent is None:
                return _FakeHttpResp(200, {"state": False, "code": 20004, "message": "not found"})
            prefix = "/" if parent == "/" else f"{parent}/"
            children = [
                {
                    "fid": str(meta["id"]),
                    "fc": "1" if meta["is_file"] else "0",
                    "fn": meta["name"],
                    "ico": (Path(meta["name"]).suffix[1:] if meta["is_file"] else ""),
                    "fs": meta["size"],
                    "upt": 1700000000,
                    "pc": f"pc{meta['id']}",
                }
                for p, meta in sorted(nodes.items())
                if p != parent and p.startswith(prefix) and "/" not in p[len(prefix) :]
            ]
            page = children[offset : offset + limit]
            return _FakeHttpResp(200, {"state": True, "code": 0, "data": page})
        if url.endswith("/open/ufile/delete"):
            fid = int((kwargs.get("data") or {})["file_ids"])
            target = id_to_path.get(fid)
            if target is None or target not in nodes:
                return _FakeHttpResp(200, {"state": False, "code": 20004})
            deleted_fids.append(fid)
            meta = nodes.pop(target)
            id_to_path.pop(fid, None)
            if not meta["is_file"]:
                sub_prefix = f"{target}/"
                for sp in [p for p in list(nodes) if p.startswith(sub_prefix)]:
                    sub_meta = nodes.pop(sp)
                    id_to_path.pop(sub_meta["id"], None)
            return _FakeHttpResp(200, {"state": True, "code": 0})
        raise AssertionError(f"未预期的 115 接口调用: {method} {url}")

    from app.adapters.network.http import RequestUtils
    from app.runtime.rate import QpsRateLimiter

    monkeypatch.setattr(RequestUtils, "request", fake_u115_http)
    monkeypatch.setattr(QpsRateLimiter, "acquire", lambda self: None)
    fm = FileManagerModule()
    fm.init_module()
    try:
        with scan_storage_accounts([account]):
            real_chain = _make_real_storage_chain(fm)
            storage = CloudStorage(
                chain_factory=lambda: real_chain,
                helper_factory=lambda: SimpleNamespace(
                    get_storagies=lambda: [account],
                    get_storage=lambda sid: account if sid in {storage_id, "u115"} else None,
                ),
                directory_helper_factory=lambda: SimpleNamespace(get_media_cleanup_root=lambda item: None),
            )
            api, _ = make_test_plex_api(lambda *a: (200, {}))
            data: dict[str, Any] = {}
            store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
            mgr = CloudCleaner(
                store=store, plex_api=api, servers_provider=lambda: ([], {}), storage=storage, clock=FakeClock()
            )
            mgr.configure(
                delete_enabled=True,
                strm_remove_enabled=False,
                raw_mappings=[{"plex_prefix": "/Link", "storage": storage_id, "cloud_prefix": sandbox}],
            )

            # 1. 无后缀 STRM 触发：验证 u115 目录末尾 / -> list_files_strict -> 清全部 25 个白名单附属 -> 删空电影目录，保分类目录
            _run_forward_event(
                mgr, store, event_id="u115-movie", strm_path="/Link/电影/欧美/盗梦空间 (2010)/盗梦空间.strm",
                title="盗梦空间", year=2010, size=5000,
            )
            assert movie_dir not in nodes
            assert f"{sandbox}/电影/欧美" in nodes and f"{sandbox}/电影" in nodes and sandbox in nodes
            act_movie = store.list_recent()[0]
            assert act_movie.removed_dirs == [movie_dir]
            assert len(act_movie.deleted_files) == 1 + len(all_companions)

            # 2. 多季剧集：删 S01E01 留 S01E02 -> 删空 S01 留剧目录 -> 删空 S02 连带清空剧目录并止步于日番分类目录
            _run_forward_event(
                mgr, store, event_id="u115-s1e1",
                strm_path="/Link/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲.S01E01.strm",
                media_type="tv", show_title="葬送的芙莉莲", title="E01", year=2023, season=1, episode=1, size=2000,
            )
            assert f"{show_dir}/Season 01/葬送的芙莉莲.S01E01.nfo" not in nodes
            assert f"{show_dir}/Season 01/葬送的芙莉莲.S01E01-thumb.jpg" not in nodes
            assert f"{show_dir}/Season 01/葬送的芙莉莲.S01E01.chs.ass" not in nodes
            assert f"{show_dir}/Season 01/葬送的芙莉莲.S01E01.zh.sup" not in nodes
            assert f"{show_dir}/Season 01/season01-poster.jpg" in nodes
            assert f"{show_dir}/Season 01/葬送的芙莉莲.S01E02.mkv" in nodes
            assert f"{show_dir}/tvshow.nfo" in nodes

            _run_forward_event(
                mgr, store, event_id="u115-s1e2",
                strm_path="/Link/电视剧/日番/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲.S01E02.strm",
                media_type="tv", show_title="葬送的芙莉莲", title="E02", year=2023, season=1, episode=2, size=2100,
            )
            assert f"{show_dir}/Season 01" not in nodes
            assert show_dir in nodes and f"{show_dir}/poster.jpg" in nodes and f"{show_dir}/tvshow.nfo" in nodes

            _run_forward_event(
                mgr, store, event_id="u115-s2e1",
                strm_path="/Link/电视剧/日番/葬送的芙莉莲 (2023)/Season 02/葬送的芙莉莲.S02E01.strm",
                media_type="tv", show_title="葬送的芙莉莲", title="E01", year=2023, season=2, episode=1, size=2200,
            )
            assert f"{show_dir}/Season 02" not in nodes and show_dir not in nodes
            assert f"{sandbox}/电视剧/日番" in nodes and f"{sandbox}/电视剧" in nodes
            assert store.list_recent()[0].removed_dirs == [f"{show_dir}/Season 02", show_dir]

            # 3. 含非空 .actors / extrafanart / Subs 子目录 -> 清顶层 poster.jpg，谨慎保留所有子目录与影片目录
            _run_forward_event(
                mgr, store, event_id="u115-aux",
                strm_path="/Link/电影/欧美/星际穿越 (2014)/星际穿越.mkv.strm",
                title="星际穿越", year=2014, size=6000,
            )
            assert f"{aux_dir}/星际穿越.mkv" not in nodes and f"{aux_dir}/poster.jpg" not in nodes
            assert f"{aux_dir}/.actors/actor1.jpg" in nodes
            assert f"{aux_dir}/extrafanart/fanart1.jpg" in nodes
            assert f"{aux_dir}/Subs/chs.srt" in nodes
            assert aux_dir in nodes

            # 4. 含未知文件 extras.rar -> 清 poster.jpg，保留 extras.rar 与影片目录
            _run_forward_event(
                mgr, store, event_id="u115-unk",
                strm_path="/Link/电影/欧美/信条 (2020)/信条.mkv.strm",
                title="信条", year=2020, size=7000,
            )
            assert f"{unk_dir}/信条.mkv" not in nodes and f"{unk_dir}/poster.jpg" not in nodes
            assert f"{unk_dir}/extras.rar" in nodes and unk_dir in nodes

            # 5. 删完主视频后 115 返回 HTTP 429 触发风控冷却 -> U115Pan.list_strict 抛 StorageQueryError，保目录不重试
            def rate_limit_after_delete(self: Any, method: str, url: str, **kw: Any) -> _FakeHttpResp:
                res = fake_u115_http(self, method, url, **kw)
                if url.endswith("/open/ufile/delete"):
                    rate_limit_list[0] = True
                return res

            monkeypatch.setattr(RequestUtils, "request", rate_limit_after_delete)
            _run_forward_event(
                mgr, store, event_id="u115-rl",
                strm_path="/Link/电影/欧美/敦刻尔克 (2017)/敦刻尔克.mkv.strm",
                title="敦刻尔克", year=2017, size=4500,
            )
            assert f"{rl_dir}/敦刻尔克.mkv" not in nodes
            assert f"{rl_dir}/poster.jpg" in nodes and rl_dir in nodes
            assert store.list_jobs() == []
            assert store.list_recent()[0].removed_dirs == []
    finally:
        fm.stop()


def test_forward_delete_real_alist_driver_strict_error_never_deletes_nonempty_dir(monkeypatch: Any) -> None:
    """
    真实宿主 OpenList（Alist）驱动契约验证（StorageChain -> FileManagerModule -> Alist）：
    1. 正常场景：目录 path 带末尾 / 时完成附属清理与空目录删除，保留边界目录；
    2. 异常场景：删完主视频后 /api/fs/list 返回业务报错（非严格 Alist.list 会静默返回 []），
       严格 list_files_strict 抛出 StorageQueryError，绝不误把非空目录当空目录删掉。
    """
    storage_id = "storage-test-alist-0156"
    account = StorageConf(
        type="alist",
        name="OpenList网盘",
        id=storage_id,
        config={"url": "http://openlist.test", "token": "test-token"},
    )
    entries: dict[str, dict[str, Any]] = {}

    def _add_dir(raw: str) -> None:
        p = Path(raw)
        for anc in reversed([p, *p.parents]):
            s = anc.as_posix()
            if s != "/" and s not in entries:
                entries[s] = {"is_dir": True, "name": anc.name, "size": 0}

    def _add_file(raw: str, size: int) -> None:
        p = Path(raw)
        _add_dir(p.parent.as_posix())
        entries[raw] = {"is_dir": False, "name": p.name, "size": size}

    sandbox = "/__cirvel_0156_alist_sandbox__"
    _add_file(f"{sandbox}/盗梦空间 (2010)/盗梦空间.mkv", 5000)
    _add_file(f"{sandbox}/盗梦空间 (2010)/poster.jpg", 200)
    _add_file(f"{sandbox}/盗梦空间 (2010)/.plexmatch", 20)
    _add_file(f"{sandbox}/黑客帝国 (1999)/黑客帝国.1080p.mkv", 4000)
    _add_file(f"{sandbox}/黑客帝国 (1999)/黑客帝国.4K.mkv", 9000)
    _add_file(f"{sandbox}/黑客帝国 (1999)/poster.jpg", 200)

    fail_list = [False]

    class _FakeResp:
        def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
            self.status_code = status_code
            self._payload = payload

        def json(self) -> dict[str, Any]:
            return self._payload

    def fake_post_res(self: Any, url: str, json: dict[str, Any] | None = None, **kwargs: Any) -> _FakeResp:
        body = json or {}
        if url.endswith("/api/fs/get"):
            p = str(body.get("path") or "").rstrip("/") or "/"
            meta = entries.get(p)
            if meta is None:
                return _FakeResp(200, {"code": 500, "message": "object not found"})
            return _FakeResp(
                200,
                {
                    "code": 200,
                    "data": {
                        "name": meta["name"],
                        "size": meta["size"],
                        "is_dir": meta["is_dir"],
                        "modified": "2026-12-30T10:00:00+08:00",
                        "thumb": "",
                    },
                },
            )
        if url.endswith("/api/fs/list"):
            if fail_list[0]:
                return _FakeResp(200, {"code": 500, "message": "rate limit exceeded"})
            p = str(body.get("path") or "").rstrip("/") or "/"
            prefix = "/" if p == "/" else f"{p}/"
            content = [
                {
                    "name": meta["name"],
                    "size": meta["size"],
                    "is_dir": meta["is_dir"],
                    "modified": "2026-12-30T10:00:00+08:00",
                    "thumb": "",
                }
                for ep, meta in sorted(entries.items())
                if ep != p and ep.startswith(prefix) and "/" not in ep[len(prefix) :]
            ]
            return _FakeResp(200, {"code": 200, "data": {"total": len(content), "content": content}})
        if url.endswith("/api/fs/remove"):
            parent = str(body.get("dir") or "").rstrip("/")
            for name in body.get("names") or ():
                target = f"{parent}/{name}" if parent else f"/{name}"
                meta = entries.pop(target, None)
                if meta and meta["is_dir"]:
                    sub_prefix = f"{target}/"
                    for sp in [ep for ep in list(entries) if ep.startswith(sub_prefix)]:
                        entries.pop(sp, None)
            return _FakeResp(200, {"code": 200, "message": "success"})
        raise AssertionError(f"未预期的 OpenList 接口调用: {url}")

    from app.adapters.network.http import RequestUtils

    monkeypatch.setattr(RequestUtils, "post_res", fake_post_res)
    fm = FileManagerModule()
    fm.init_module()
    try:
        with scan_storage_accounts([account]):
            real_chain = _make_real_storage_chain(fm)
            storage = CloudStorage(
                chain_factory=lambda: real_chain,
                helper_factory=lambda: SimpleNamespace(
                    get_storagies=lambda: [account],
                    get_storage=lambda sid: account if sid in {storage_id, "alist"} else None,
                ),
                directory_helper_factory=lambda: SimpleNamespace(get_media_cleanup_root=lambda item: None),
            )
            api, _ = make_test_plex_api(lambda *a: (200, {}))
            data: dict[str, Any] = {}
            store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
            mgr = CloudCleaner(
                store=store, plex_api=api, servers_provider=lambda: ([], {}), storage=storage, clock=FakeClock()
            )
            mgr.configure(
                delete_enabled=True,
                strm_remove_enabled=False,
                raw_mappings=[{"plex_prefix": "/Link", "storage": storage_id, "cloud_prefix": sandbox}],
            )

            # 1. 正常 OpenList 删空目录链路
            _run_forward_event(
                mgr, store, event_id="alist-clean", strm_path="/Link/盗梦空间 (2010)/盗梦空间.strm",
                title="盗梦空间", year=2010, size=5000,
            )
            assert f"{sandbox}/盗梦空间 (2010)" not in entries
            assert sandbox in entries
            assert store.list_recent()[0].removed_dirs == [f"{sandbox}/盗梦空间 (2010)"]

            # 2. 删完 1080p 后 OpenList /api/fs/list 限流报错：非严格 list 会返回 []，严格 list_files_strict 必须拦截保目录
            fail_list[0] = True
            _run_forward_event(
                mgr, store, event_id="alist-err", strm_path="/Link/黑客帝国 (1999)/黑客帝国.1080p.mkv.strm",
                title="黑客帝国", year=1999, size=4000,
            )
            assert f"{sandbox}/黑客帝国 (1999)/黑客帝国.1080p.mkv" not in entries
            assert f"{sandbox}/黑客帝国 (1999)/黑客帝国.4K.mkv" in entries
            assert f"{sandbox}/黑客帝国 (1999)/poster.jpg" in entries
            assert f"{sandbox}/黑客帝国 (1999)" in entries
            assert store.list_jobs() == []
            assert store.list_recent()[0].removed_dirs == []
            # 反证：若走非严格 Alist.list，同样故障会静默返回 []（若非严格就会误判空目录）
            assert Alist(storage_id).list(
                FileItem(storage=storage_id, type="dir", path=f"{sandbox}/黑客帝国 (1999)/", name="黑客帝国 (1999)")
            ) == []
    finally:
        fm.stop()


def test_forward_delete_b1_blocks_year_ranges_dated_categories_ova_and_brand_dash_while_allowing_bilingual() -> None:
    """
    [B1] 回归：
    1. 年份区间目录（2020-2025、漫威合集 (2008-2023)）在删目录门禁与只读 UI 折叠下均不被误判为单部作品目录；
    2. 带年份分类/合集目录（华语电影 2024、漫威 (2008)、外语经典 (2020)）在最后一部散装片删空时仅清同名附属、保留目录；
    3. 散装分类目录 /Media/动漫/OVA 与 /Media/电影/特别篇 因父目录非作品目录被保护，而剧集下的 OVA 子目录可正常清净；
    4. 文件名 "漫威 - 钢铁侠.mkv" 绝不把 "漫威" 切入 work_titles 误删厂牌/合集目录；
    5. 兼容跨语种双语目录（Inception (2010)/盗梦空间.mkv 且 year 精确匹配）与外部 ID 目录（Inception {tmdb-27205}）。
    """
    assert matches_work_folder_name("2020-2025", {"无间道"}, allow_any_year=True) is False
    assert matches_work_folder_name("1990-1999", {"无间道"}, allow_any_year=True) is False
    assert matches_work_folder_name("漫威合集 (2008-2023)", {"钢铁侠"}, allow_any_year=True) is False

    tree = _build_cloud_tree(
        "115",
        dirs=["/Media/动漫", "/Media/电影"],
        files=[
            ("/Media/电影/2020-2025/无间道.mkv", 4000),
            ("/Media/电影/2020-2025/无间道.nfo", 100),
            ("/Media/电影/2020-2025/poster.jpg", 200),
            ("/Media/电影/漫威合集 (2008-2023)/钢铁侠.mkv", 4100),
            ("/Media/电影/漫威合集 (2008-2023)/钢铁侠.nfo", 100),
            ("/Media/电影/漫威合集 (2008-2023)/poster.jpg", 200),
            ("/Media/电影/华语电影 2024/周处除三害.mkv", 4200),
            ("/Media/电影/华语电影 2024/周处除三害.nfo", 100),
            ("/Media/电影/华语电影 2024/poster.jpg", 200),
            ("/Media/漫威 (2008)/钢铁侠.mkv", 4300),
            ("/Media/漫威 (2008)/钢铁侠.nfo", 100),
            ("/Media/漫威 (2008)/poster.jpg", 200),
            ("/Media/外语经典 (2020)/霸王别姬.mkv", 4400),
            ("/Media/外语经典 (2020)/霸王别姬.nfo", 100),
            ("/Media/外语经典 (2020)/poster.jpg", 200),
            ("/Media/动漫/OVA/某集OVA.mkv", 2100),
            ("/Media/动漫/OVA/某集OVA.nfo", 80),
            ("/Media/动漫/OVA/poster.jpg", 200),
            ("/Media/电影/特别篇/某特别篇.mkv", 2200),
            ("/Media/电影/特别篇/某特别篇.nfo", 80),
            ("/Media/电影/特别篇/poster.jpg", 200),
            ("/Media/动漫/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲.S01E01.mkv", 2300),
            ("/Media/动漫/葬送的芙莉莲 (2023)/OVA/葬送的芙莉莲.OVA01.mkv", 2400),
            ("/Media/动漫/葬送的芙莉莲 (2023)/OVA/poster.jpg", 100),
            ("/Media/电影/漫威/漫威 - 钢铁侠.mkv", 4500),
            ("/Media/电影/漫威/漫威 - 钢铁侠.nfo", 100),
            ("/Media/电影/漫威/poster.jpg", 200),
            ("/Media/Inception (2010)/盗梦空间.mkv", 5000),
            ("/Media/Inception (2010)/poster.jpg", 200),
            ("/Media/Interstellar (2014)/星际穿越.mkv", 5100),
            ("/Media/Interstellar (2014)/星际穿越.nfo", 100),
            ("/Media/Interstellar (2014)/poster.jpg", 200),
            ("/Media/The Matrix {tmdb-603}/黑客帝国.mkv", 5200),
            ("/Media/The Matrix {tmdb-603}/poster.jpg", 200),
        ],
    )
    chain = _FakeCloudChain(tree)
    storage = CloudStorage(
        chain_factory=lambda: chain,
        helper_factory=_FakeStorageHelper,
        directory_helper_factory=lambda: SimpleNamespace(get_media_cleanup_root=lambda item: None),
    )
    api, _ = make_test_plex_api(lambda *a: (200, {}))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    mgr = CloudCleaner(store=store, plex_api=api, servers_provider=lambda: ([], {}), storage=storage, clock=FakeClock())
    mgr.configure(
        delete_enabled=True,
        strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/Link", "storage": "115", "cloud_prefix": "/Media"}],
    )

    protected_cases = [
        ("b1-range", "/Link/电影/2020-2025/无间道.strm", "movie", "无间道", None, 2002, 4000, "/Media/电影/2020-2025", "无间道.nfo"),
        ("b1-col-range", "/Link/电影/漫威合集 (2008-2023)/钢铁侠.strm", "movie", "钢铁侠", None, 2008, 4100, "/Media/电影/漫威合集 (2008-2023)", "钢铁侠.nfo"),
        ("b1-cat-year", "/Link/电影/华语电影 2024/周处除三害.strm", "movie", "周处除三害", None, 2024, 4200, "/Media/电影/华语电影 2024", "周处除三害.nfo"),
        ("b1-marvel-last", "/Link/漫威 (2008)/钢铁侠.strm", "movie", "钢铁侠", None, 2008, 4300, "/Media/漫威 (2008)", "钢铁侠.nfo"),
        ("b1-classic-last", "/Link/外语经典 (2020)/霸王别姬.strm", "movie", "霸王别姬", None, 2020, 4400, "/Media/外语经典 (2020)", "霸王别姬.nfo"),
        ("b1-ova-cat", "/Link/动漫/OVA/某集OVA.strm", "tv", "第 1 集", "某集OVA", 2023, 2100, "/Media/动漫/OVA", "某集OVA.nfo"),
        ("b1-sp-cat", "/Link/电影/特别篇/某特别篇.strm", "movie", "某特别篇", None, 2023, 2200, "/Media/电影/特别篇", "某特别篇.nfo"),
        ("b1-brand-dash", "/Link/电影/漫威/漫威 - 钢铁侠.strm", "movie", "钢铁侠", None, 2008, 4500, "/Media/电影/漫威", "漫威 - 钢铁侠.nfo"),
        ("b1-bilingual-wrong-yr", "/Link/Interstellar (2014)/星际穿越.strm", "movie", "星际穿越", None, 2020, 5100, "/Media/Interstellar (2014)", "星际穿越.nfo"),
    ]
    for eid, sp, mtype, title, show_title, yr, sz, folder, nfo in protected_cases:
        _run_forward_event(
            mgr, store, event_id=eid, strm_path=sp, media_type=mtype,
            title=title, show_title=show_title, year=yr, size=sz,
        )
        assert ("115", f"{folder}/{nfo}") not in chain.files, eid
        assert ("115", f"{folder}/poster.jpg") in chain.files, eid
        assert ("115", folder) in chain.files, eid

    # 作品专属剧目录下的 OVA 子目录允许正常删空，同时保留仍有 Season 01 的剧目录
    _run_forward_event(
        mgr, store, event_id="b1-show-ova",
        strm_path="/Link/动漫/葬送的芙莉莲 (2023)/OVA/葬送的芙莉莲.OVA01.strm",
        media_type="tv", show_title="葬送的芙莉莲", title="OVA01", year=2023, size=2400,
    )
    assert ("115", "/Media/动漫/葬送的芙莉莲 (2023)/OVA") not in chain.files
    assert ("115", "/Media/动漫/葬送的芙莉莲 (2023)") in chain.files

    # 跨语种双语目录且 job.year 精确匹配 -> 允许清附属并删空目录
    _run_forward_event(
        mgr, store, event_id="b1-bilingual-ok",
        strm_path="/Link/Inception (2010)/盗梦空间.strm",
        media_type="movie", title="盗梦空间", year=2010, size=5000,
    )
    assert ("115", "/Media/Inception (2010)") not in chain.files

    # 显式外部 ID 目录即使无年份 -> 允许清附属并删空目录
    _run_forward_event(
        mgr, store, event_id="b1-ext-id",
        strm_path="/Link/The Matrix {tmdb-603}/黑客帝国.strm",
        media_type="movie", title="黑客帝国", year=None, size=5200,
    )
    assert ("115", "/Media/The Matrix {tmdb-603}") not in chain.files


def test_forward_delete_b2_real_directory_helper_deeper_auto_category_root_protects_folder() -> None:
    """
    [B2] 回归（不 mock DirectoryHelper）：
    宿主目录配置开启 library_category_folder=True 且视频直接平铺在 library_path 下时，
    真实 DirectoryHelper.get_media_cleanup_root 返回深于 folder 的文件路径；
    即使 folder 名称完全匹配作品标题与年份，_resolve_stop_root 仍必须保留该边界并拒绝删目录。
    """
    account = StorageConf(type="u115", name="115网盘", id="115", config={})
    cfg_oper = SystemConfigOper()
    orig_dirs = cfg_oper.get(SystemConfigKey.Directories)
    tree = _build_cloud_tree(
        "115",
        dirs=["/Media/霸王别姬 (1993)"],
        files=[
            ("/Media/霸王别姬 (1993)/霸王别姬.mkv", 4500),
            ("/Media/霸王别姬 (1993)/霸王别姬.nfo", 120),
            ("/Media/霸王别姬 (1993)/poster.jpg", 300),
        ],
    )
    chain = _FakeCloudChain(tree)
    # 故意不传 directory_helper_factory，直接走真实宿主 DirectoryHelper
    storage = CloudStorage(chain_factory=lambda: chain, helper_factory=_FakeStorageHelper)
    api, _ = make_test_plex_api(lambda *a: (200, {}))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    mgr = CloudCleaner(store=store, plex_api=api, servers_provider=lambda: ([], {}), storage=storage, clock=FakeClock())
    mgr.configure(
        delete_enabled=True,
        strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/Link", "storage": "115", "cloud_prefix": "/Media"}],
    )
    try:
        cfg_oper.set(
            SystemConfigKey.Directories,
            [
                {
                    "name": "云端自动分类根",
                    "storage": "local",
                    "library_storage": "115",
                    "library_path": "/Media/霸王别姬 (1993)",
                    "library_type_folder": False,
                    "library_category_folder": True,
                }
            ],
        )
        with scan_storage_accounts([account]):
            # 先实证真实 DirectoryHelper 返回了深于 folder 的文件路径
            probe = FileItem(storage="115", type="file", path="/Media/霸王别姬 (1993)/霸王别姬.mkv", name="霸王别姬.mkv")
            assert DirectoryHelper().get_media_cleanup_root(probe) == Path("/Media/霸王别姬 (1993)/霸王别姬.mkv")

            _run_forward_event(
                mgr, store, event_id="b2-real-dir-helper",
                strm_path="/Link/霸王别姬 (1993)/霸王别姬.strm",
                media_type="movie", title="霸王别姬", year=1993, size=4500,
            )
            assert ("115", "/Media/霸王别姬 (1993)/霸王别姬.mkv") not in chain.files
            assert ("115", "/Media/霸王别姬 (1993)/霸王别姬.nfo") not in chain.files
            assert ("115", "/Media/霸王别姬 (1993)/poster.jpg") in chain.files
            assert ("115", "/Media/霸王别姬 (1993)") in chain.files
            assert store.list_recent()[0].removed_dirs == []
    finally:
        cfg_oper.set(SystemConfigKey.Directories, orig_dirs)


def test_forward_delete_b3_delete_empty_dir_rechecks_strict_before_recursive_delete() -> None:
    """
    [B3] 回归：
    1. 删完附属文件后、调 delete_file(dir_item) 前若并发写入了新文件，delete_empty_dir 严格复核发现非空直接中止；
    2. 删目录前最终 list_files_strict 抛 StorageQueryError 时，绝不删目录且任务正常收尾不重试。
    """

    class _ConcurrentArrivalChain(_FakeCloudChain):
        def __init__(self, files: dict[tuple[str, str], FileItem], *, mode: str) -> None:
            super().__init__(files)
            self.mode = mode
            self.injected = False
            self.list_calls = 0

        def list_files_strict(self, fileitem: FileItem) -> list[FileItem]:
            self.list_calls += 1
            norm = self._norm(fileitem.path or "")
            if norm == "/Media/盗梦空间 (2010)" and self.list_calls >= 2:
                if self.mode == "error":
                    raise StorageQueryError("final strict recheck failed")
                if self.mode == "concurrent" and not self.injected:
                    self.injected = True
                    new_item = FileItem(
                        storage="115",
                        fileid="99999",
                        type="file",
                        path="/Media/盗梦空间 (2010)/盗梦空间.重整理.mkv",
                        name="盗梦空间.重整理.mkv",
                        size=8888,
                    )
                    self.files[("115", "/Media/盗梦空间 (2010)/盗梦空间.重整理.mkv")] = new_item
            return super().list_files_strict(fileitem)

    api, _ = make_test_plex_api(lambda *a: (200, {}))
    # 1. 并发新文件进入 -> 严格复核拦下目录删除，新文件与目录完好保留
    tree1 = _build_cloud_tree(
        "115",
        dirs=[],
        files=[
            ("/Media/盗梦空间 (2010)/盗梦空间.mkv", 5000),
            ("/Media/盗梦空间 (2010)/poster.jpg", 200),
        ],
    )
    chain1 = _ConcurrentArrivalChain(tree1, mode="concurrent")
    storage1 = CloudStorage(
        chain_factory=lambda: chain1,
        helper_factory=_FakeStorageHelper,
        directory_helper_factory=lambda: SimpleNamespace(get_media_cleanup_root=lambda item: None),
    )
    data1: dict[str, Any] = {}
    store1 = StateStore(get_data=data1.get, save_data=data1.__setitem__, clock=FakeClock())
    mgr1 = CloudCleaner(store=store1, plex_api=api, servers_provider=lambda: ([], {}), storage=storage1, clock=FakeClock())
    mgr1.configure(
        delete_enabled=True,
        strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/Link", "storage": "115", "cloud_prefix": "/Media"}],
    )
    _run_forward_event(
        mgr1, store1, event_id="b3-concurrent",
        strm_path="/Link/盗梦空间 (2010)/盗梦空间.mkv.strm",
        title="盗梦空间", year=2010, size=5000,
    )
    assert chain1.list_calls >= 2
    assert ("115", "/Media/盗梦空间 (2010)") in chain1.files
    assert ("115", "/Media/盗梦空间 (2010)/盗梦空间.重整理.mkv") in chain1.files
    assert store1.list_recent()[0].removed_dirs == []
    assert store1.list_jobs() == []

    # 2. 最终复核抛 StorageQueryError -> 绝不调用 delete_file(dir_item)，任务正常收尾
    tree2 = _build_cloud_tree(
        "115",
        dirs=[],
        files=[
            ("/Media/盗梦空间 (2010)/盗梦空间.mkv", 5000),
            ("/Media/盗梦空间 (2010)/poster.jpg", 200),
        ],
    )
    chain2 = _ConcurrentArrivalChain(tree2, mode="error")
    storage2 = CloudStorage(
        chain_factory=lambda: chain2,
        helper_factory=_FakeStorageHelper,
        directory_helper_factory=lambda: SimpleNamespace(get_media_cleanup_root=lambda item: None),
    )
    data2: dict[str, Any] = {}
    store2 = StateStore(get_data=data2.get, save_data=data2.__setitem__, clock=FakeClock())
    mgr2 = CloudCleaner(store=store2, plex_api=api, servers_provider=lambda: ([], {}), storage=storage2, clock=FakeClock())
    mgr2.configure(
        delete_enabled=True,
        strm_remove_enabled=False,
        raw_mappings=[{"plex_prefix": "/Link", "storage": "115", "cloud_prefix": "/Media"}],
    )
    _run_forward_event(
        mgr2, store2, event_id="b3-recheck-err",
        strm_path="/Link/盗梦空间 (2010)/盗梦空间.mkv.strm",
        title="盗梦空间", year=2010, size=5000,
    )
    assert ("115", "/Media/盗梦空间 (2010)") in chain2.files
    assert store2.list_recent()[0].removed_dirs == []
    assert store2.list_jobs() == []

    # 3. 直接调用 delete_empty_dir 传入非空目录 -> 返回 False 且不触发 delete_file
    nonempty_dir = chain1.get_file_item_strict("115", Path("/Media/盗梦空间 (2010)"))
    assert nonempty_dir is not None
    before_del_count = len(chain1.deleted_items)
    assert storage1.delete_empty_dir(nonempty_dir, stop_root="/Media") is False
    assert len(chain1.deleted_items) == before_del_count
