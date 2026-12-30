"""
网盘双向联动（CloudCleaner / CloudStorage）单测与回归：
- 单轨化：仅走目录对应，无匹配目录对应时绝不靠整理记录猜删，安全记动态并结束；
- 运行态开启任一网盘开关但缺目录对应时输出 AttentionItem，配好或关闭开关后自动清除；
- 独立双开关解耦、仅调 delete_file 严禁 delete_media_file；
- 留存 STRM 冲突保护（删 Movie.strm 留 Movie.mkv.strm 绝不删网盘原片）与无后缀反向保护；
- 重整理保护单条窄列 SQL（EXPLAIN QUERY PLAN 守门）、旧宿主缺 media_id 降级与只读预览。
"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sqlalchemy import text

from app.db.uow import run_sync_transaction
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
from app.plugins.cirvel.store import StateStore
from app.schemas.event import HistoryDeletedEventData
from app.schemas.file import FileItem
from tests.v3.cirvel._helpers import FakeClock, insert_transfer_row, make_plugin, make_test_plex_api


class _FakeCloudChain:
    def __init__(self, files: dict[tuple[str, str], FileItem]) -> None:
        self.files = dict(files)
        self.deleted_items: list[FileItem] = []

    def get_file_item_strict(self, storage: str, path: Path) -> FileItem | None:
        return self.files.get((storage, str(path)))

    def list_files(self, fileitem: FileItem, recursion: bool = False) -> list[FileItem]:
        prefix = str(fileitem.path).rstrip("/") + "/"
        return [
            it
            for (st, p), it in self.files.items()
            if st == fileitem.storage and p.startswith(prefix) and "/" not in p[len(prefix) :]
        ]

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
