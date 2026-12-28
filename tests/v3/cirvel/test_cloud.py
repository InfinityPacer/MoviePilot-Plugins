"""
网盘双向联动（CloudCleaner / CloudStorage）单测与回归：
- 独立双开关解耦、仅调 delete_file 严禁 delete_media_file；
- 留存 STRM 冲突保护（有映射分支与无映射整理记录分支删 Movie.strm 留 Movie.mkv.strm 均绝不删网盘原片）；
- 无视频后缀 .strm 若网盘仍有同名视频支撑绝不误移；
- 重整理保护走 date > cutoff 索引查询、旧宿主缺 media_id 降级与只读预览。
"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.plugins.cirvel.cloud import CloudCleaner, CloudStorage
from app.plugins.cirvel.plex_api import PlexServerEndpoint
from app.plugins.cirvel.schemas import CloudMappingPreviewRequest, IntegrationEvent, IntegrationEventItem, IntegrationEventPart, PlexLibraryInfo, PlexServerStatus
from app.plugins.cirvel.store import StateStore
from app.schemas.event import HistoryDeletedEventData
from app.schemas.file import FileItem
from tests.v3.cirvel._helpers import FakeClock, insert_transfer_row, make_test_plex_api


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
    assert len(chain.deleted_items) == 1
    assert chain.deleted_items[0].path == "/cloud/movies/Other (2020)/Other.mkv"


def test_remaining_strm_conflict_protection_mapped_and_unmapped_and_suffixless_reverse_guard(tmp_path: Path) -> None:
    """
    回归 4b：
    1. 有映射分支：删 Movie.strm 留 Movie.mkv.strm 绝不删网盘 Movie.mkv；
    2. 无映射走整理记录分支：删 Movie.strm 留 Movie.mkv.strm 绝不删网盘 Movie.mkv；
    3. 反向移 STRM：删网盘 Movie.mkv 后目录仍有同名 Movie.mp4 支撑无后缀 Movie.strm 时，绝不误移 Plex STRM。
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

    # 场景 1：有映射分支，删 Movie.strm 但留存 Movie.mkv.strm -> 绝不删网盘原片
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
    assert chain.deleted_items == [], "有映射分支留存同主名 Movie.mkv.strm 时绝不可删网盘原片"

    # 场景 2：无映射走整理记录分支（且含洗版两条 status=True 记录），删 Movie.strm 留 Movie.mkv.strm -> 绝不删网盘原片
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 3600))
    insert_transfer_row(src=str(tmp_path / "m_old.mkv"), dest="/cloud/movies/Movie (2020)/Movie.mkv", dest_storage="115", title="Movie", year="2020", media_source="themoviedb", media_id="88001", date=old_date)
    insert_transfer_row(src=str(tmp_path / "m_new.mkv"), dest="/cloud/movies/Movie (2020)/Movie.mkv", dest_storage="115", title="Movie", year="2020", media_source="themoviedb", media_id="88001", date=old_date)
    mgr.configure(delete_enabled=True, strm_remove_enabled=False, raw_mappings=[])
    ev_unmapped = IntegrationEvent(
        event_id="c-unmap-1", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="Movie", year=2020, guids=["tmdb://88001"]),
        deleted_parts=[IntegrationEventPart(path="/unmapped_strm/Movie (2020)/Movie.strm", kind="strm", size=4000)],
        remaining_parts=[IntegrationEventPart(path="/unmapped_strm/Movie (2020)/Movie.mkv.strm", kind="strm", size=4000)],
    )
    for j in mgr.build_forward_delete_jobs("id:s1", ev_unmapped):
        store.put_job(j)
    mgr.process_due_jobs()
    assert chain.deleted_items == [], "无映射整理记录分支留存 Movie.mkv.strm 时绝不可删网盘原片"

    # 场景 3：反向移 STRM，网盘删了 DualCopy.mkv，但目录仍有 DualCopy.mp4 支撑无后缀 DualCopy.strm -> 绝不误移 Plex STRM
    mgr.configure(delete_enabled=False, strm_remove_enabled=True, raw_mappings=[{"plex_prefix": "/strm/movies", "storage": "115", "cloud_prefix": "/cloud/movies"}])
    job_rev = mgr.enqueue_reverse_strm_remove({
        "history_id": 99, "title": "DualCopy", "year": "2022", "type": "电影",
        "media_source": "themoviedb", "media_id": "77001",
        "dest": "/cloud/movies/DualCopy (2022)/DualCopy.mkv", "dest_storage": "115", "destination_status": "deleted",
    })
    assert job_rev is not None
    mgr.process_due_jobs()
    assert deleted_plex == [], "网盘仍有同主名 DualCopy.mp4 时绝不可移除无后缀 DualCopy.strm"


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
