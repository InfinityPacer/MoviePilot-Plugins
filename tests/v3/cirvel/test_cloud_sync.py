"""
网盘双向联动（Bug ① 独立双开关解耦、仅调 delete_file 严禁 delete_media_file、
反向移 STRM 零整库点查与旧宿主降级）单测。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.plugins.cirvel.cloud_sync import CloudStorageAdapter, CloudSyncManager
from app.plugins.cirvel.plex_gateway import PlexServerEndpoint
from app.plugins.cirvel.schemas import CloudMappingPreviewRequest, IntegrationEvent, IntegrationEventItem, IntegrationEventPart, PlexLibraryInfo, PlexServerStatus
from app.plugins.cirvel.state_store import CirvelStateStore
from app.schemas.event import HistoryDeletedEventData
from app.schemas.file import FileItem
from tests.v3.cirvel._helpers import FakeClock, make_test_gateway


class _FakeCloudChain:
    def __init__(self, files: dict[tuple[str, str], FileItem]) -> None:
        self.files = dict(files)
        self.deleted_items: list[FileItem] = []

    def get_file_item_strict(self, storage: str, path: Path) -> FileItem | None:
        return self.files.get((storage, str(path)))

    def list_files(self, fileitem: FileItem, recursion: bool = False) -> list[FileItem]:
        prefix = str(fileitem.path).rstrip("/") + "/"
        return [it for (st, p), it in self.files.items() if st == fileitem.storage and p.startswith(prefix) and "/" not in p[len(prefix):]]

    def delete_file(self, item: FileItem) -> bool:
        self.deleted_items.append(item)
        self.files.pop((item.storage, str(item.path)), None)
        return True

    def delete_media_file(self, *a: Any, **kw: Any) -> bool:
        raise AssertionError("严禁调用 StorageChain.delete_media_file！")


class _FakeStorageHelper:
    def get_storagies(self):
        return [SimpleNamespace(id="115", name="115网盘", type="u115")]

    def get_storage(self, sid: str):
        return SimpleNamespace(id="115", name="115网盘", type="u115") if sid in {"115", "u115"} else None


def test_bug1_cloud_strm_remove_enabled_is_independent_of_cloud_delete_enabled() -> None:
    """Bug ①：cloud_strm_remove_enabled 与 cloud_delete_enabled 彻底解耦，各自独立生效。"""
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

    gw, _ = make_test_gateway(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    chain = _FakeCloudChain({
        ("115", "/cloud/movies/Other (2020)"): FileItem(storage="115", type="dir", path="/cloud/movies/Other (2020)", name="Other (2020)"),
        ("115", "/cloud/movies/Other (2020)/Other.mkv"): FileItem(storage="115", type="file", path="/cloud/movies/Other (2020)/Other.mkv", name="Other.mkv", size=2000),
    })
    adapter = CloudStorageAdapter(chain_factory=lambda: chain, helper_factory=_FakeStorageHelper)
    data: dict[str, Any] = {}
    store = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/local", "/strm/movies"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    mgr = CloudSyncManager(store=store, gateway=gw, servers_provider=lambda: ([srv], {"MainPlex": ep}), storage_adapter=adapter, clock=FakeClock())
    mappings = [{"plex_prefix": "/strm/movies", "storage": "115", "cloud_prefix": "/cloud/movies", "server_id": "s1"}]

    # 场景 A：只开 cloud_strm_remove_enabled=True，关闭 cloud_delete_enabled=False
    mgr.configure(delete_enabled=False, strm_remove_enabled=True, raw_mappings=mappings)
    # 正向 Plex 删 STRM -> 不建任务，不删网盘
    fwd_ev = IntegrationEvent(event_id="f1", type="media.deleted", deleted_parts=[IntegrationEventPart(path="/strm/movies/Other (2020)/Other.strm", kind="strm", size=2000)])
    assert mgr.build_forward_delete_jobs("id:s1", fwd_ev) == []
    assert chain.deleted_items == []

    # 反向 HistoryDeleted 删网盘 -> 独立生效！经 find_work_items 点查移除 Plex STRM 版本（保留本地版本）
    rev_ev = HistoryDeletedEventData(
        history_id=12, title="Interstellar", year="2014", type="电影",
        media_source="themoviedb", media_id="157336",
        dest="/cloud/movies/Interstellar (2014)/Interstellar.mkv", dest_storage="115", destination_status="deleted",
    )
    job = mgr.enqueue_reverse_strm_remove(rev_ev)
    assert job is not None
    mgr.process_due_jobs()
    assert deleted_plex == [("700", 11)]

    # 场景 B：只开 cloud_delete_enabled=True，关闭 cloud_strm_remove_enabled=False
    mgr.configure(delete_enabled=True, strm_remove_enabled=False, raw_mappings=mappings)
    assert mgr.enqueue_reverse_strm_remove(rev_ev) is None
    fwd_jobs = mgr.build_forward_delete_jobs("id:s1", fwd_ev)
    assert len(fwd_jobs) == 1
    store.put_job(fwd_jobs[0])
    mgr.process_due_jobs()
    assert len(chain.deleted_items) == 1
    assert chain.deleted_items[0].path == "/cloud/movies/Other (2020)/Other.mkv"


def test_reverse_strm_remove_old_host_missing_media_id_fallback() -> None:
    """旧宿主或旧记录缺少 media_id 时，反向移 STRM 降级按 title+year+dest 匹配，缺全部信息时挂提示不崩溃。"""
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

    gw, _ = make_test_gateway(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    chain = _FakeCloudChain({})
    adapter = CloudStorageAdapter(chain_factory=lambda: chain, helper_factory=_FakeStorageHelper)
    data: dict[str, Any] = {}
    store = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/strm/movies"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    mgr = CloudSyncManager(store=store, gateway=gw, servers_provider=lambda: ([srv], {"MainPlex": ep}), storage_adapter=adapter, clock=FakeClock())
    mgr.configure(delete_enabled=False, strm_remove_enabled=True, raw_mappings=[{"plex_prefix": "/strm/movies", "storage": "115", "cloud_prefix": "/cloud/movies"}])

    # 缺 media_source / media_id，仅带 title + year + dest
    job = mgr.enqueue_reverse_strm_remove({"title": "OldMovie", "year": "2019", "type": "电影", "dest": "/cloud/movies/OldMovie (2019)/OldMovie.mkv", "dest_storage": "115", "destination_status": "deleted"})
    assert job is not None
    mgr.process_due_jobs()
    assert deleted_plex == [("/library/metadata/801/media/22", 1)]


def test_cloud_mapping_preview_and_refuse_directory_delete() -> None:
    """单页试算只读返回命中明细；尝试删目录时硬边界拒绝。"""
    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "1", "title": "A", "Media": [{"id": 1, "Part": [{"id": 1, "file": "/strm/movies/A/A.mkv.strm"}]}]}]}}

    gw, _ = make_test_gateway(handler, include_headers=True)
    chain = _FakeCloudChain({("115", "/cloud/movies/A/A.mkv"): FileItem(storage="115", type="file", path="/cloud/movies/A/A.mkv", name="A.mkv", size=1234)})
    adapter = CloudStorageAdapter(chain_factory=lambda: chain, helper_factory=_FakeStorageHelper)
    data: dict[str, Any] = {}
    store = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/strm/movies"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    mgr = CloudSyncManager(store=store, gateway=gw, servers_provider=lambda: ([srv], {"MainPlex": ep}), storage_adapter=adapter, clock=FakeClock())

    res = mgr.preview_mapping(CloudMappingPreviewRequest(plex_prefix="/strm/movies", storage="115", cloud_prefix="/cloud/movies"))
    assert res.sample_count == 1 and res.matched_count == 1 and res.items[0].status == "matched"
    # 硬边界：拒绝删文件夹
    try:
        adapter.delete_single_file(FileItem(storage="115", type="dir", path="/cloud/movies/A", name="A"))
        assert False, "不应允许删除文件夹"
    except Exception as exc:
        assert "文件夹" in str(exc)
