"""
混合库删本地保 STRM（delete_sync）单测：
- 专职单线程 ThreadPoolExecutor(max_workers=1) 仅做 <5ms mkdir 补目录；
- 15s + 双次空闲确认收尾落入 pending_jobs 由 add_plugin_once_job(15) 唤醒；
- 定位 Plex 改用 HistoryDeleted 的 media_source/media_id 走 find_work_items（兼容旧宿主降级 title+year）。
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.plugins.cirvel.delete_sync import KEEP_STRM_JOB_ID, DeleteSyncManager
from app.plugins.cirvel.schemas import PlexLibraryInfo, PlexServerStatus
from app.plugins.cirvel.state_store import CirvelStateStore
from app.schemas.event import HistoryDeletedEventData
from tests.v3.cirvel._helpers import FakeClock, make_test_gateway


def test_mkdir_is_fast_and_finisher_waits_15s_plus_double_idle(tmp_path: Path) -> None:
    root = tmp_path / "movies"
    root.mkdir()
    movie_dir = root / "Interstellar (2014)"
    target_file = movie_dir / "Interstellar.mkv"
    # 模拟 MoviePilot 已把文件和空父目录一起删掉

    clock = FakeClock(1000.0)
    scanning = [True]
    refreshed: list[str] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/1/refresh":
            refreshed.append(query.get("path", ""))
            return 200, {}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Movies", "type": "movie", "refreshing": scanning[0], "Location": [{"path": str(root)}, {"path": "/strm/movies"}]}]}}
        if path == "/activities":
            return 200, {"MediaContainer": {"Activity": []}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    fake_oper = SimpleNamespace(exists=lambda **kw: None)
    gw, _ = make_test_gateway(handler, include_headers=True, ms_oper_factory=lambda: fake_oper)
    data: dict[str, Any] = {}
    store = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    sched: list[tuple[str, Any, str, float]] = []
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(root), "/strm/movies"], is_multi_root=True)], libraries_synced_at=1.0)
    from app.plugins.cirvel.plex_gateway import PlexServerEndpoint
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")

    mgr = DeleteSyncManager(
        gateway=gw, store=store,
        servers_provider=lambda: ([srv], {"MainPlex": ep}),
        roots_provider=lambda: ((str(root),), ((str(root), "movie"),)),
        schedule_once=lambda jid, fn, name, d: sched.append((jid, fn, name, d)) or True,
        clock=clock, settle_seconds=15.0,
    )
    mgr.start(active=True)
    ev = HistoryDeletedEventData(
        history_id=1, title="Interstellar", year="2014", type="电影",
        media_source="themoviedb", media_id="157336",
        dest=str(target_file), dest_storage="local", destination_status="deleted",
    )
    plan = mgr.plan_event(ev)
    assert plan is not None
    assert mgr.execute_plan_on_mkdir_thread(plan) is True
    # 立即补回目录且落入 pending_jobs + 15s once_job
    assert movie_dir.is_dir()
    assert sched[-1][0] == KEEP_STRM_JOB_ID and sched[-1][3] == 15.0
    assert store.get_job(KEEP_STRM_JOB_ID) is not None

    # 10 秒时未满 15 秒 -> 发了局部扫描但绝不 rmdir
    clock.advance(10.0)
    mgr.process_pending_finisher()
    assert refreshed == [str(movie_dir)]
    assert movie_dir.is_dir()

    # 满 15 秒但仍在扫描 -> 绝不 rmdir
    clock.advance(6.0)
    mgr.process_pending_finisher()
    assert movie_dir.is_dir()

    # 第一次空闲确认 -> 计数 1，仍不 rmdir
    scanning[0] = False
    mgr.process_pending_finisher()
    assert movie_dir.is_dir()

    # 第二次空闲确认 -> 安全 os.rmdir 并清待办
    mgr.process_pending_finisher()
    assert not movie_dir.exists()
    assert root.is_dir()
    assert store.get_job(KEEP_STRM_JOB_ID) is None
    mgr.stop()


def test_delete_sync_cross_mount_uses_find_work_items_and_old_host_fallback(tmp_path: Path) -> None:
    """跨容器前缀不同且旧宿主缺失 media_id 时，走 title+year 经 find_work_items 点查不崩溃。"""
    root = tmp_path / "mp_movies"
    root.mkdir()
    movie_dir = root / "Arrival (2016)"
    clock = FakeClock(2000.0)
    refreshed: list[str] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/1/all" and query.get("title") == "Arrival":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "99", "title": "Arrival", "year": 2016,
                "Media": [{"id": 1, "Part": [{"id": 10, "file": "/plex_movies/Arrival (2016)/Arrival.mkv", "size": 1000}]}],
            }]}}
        if path == "/library/sections/1/refresh":
            refreshed.append(query.get("path", ""))
            return 200, {}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "refreshing": False}]}}
        if path == "/activities":
            return 200, {"MediaContainer": {"Activity": []}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    gw, _ = make_test_gateway(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/plex_movies", "/plex_strm"], is_multi_root=True)], libraries_synced_at=1.0)
    from app.plugins.cirvel.plex_gateway import PlexServerEndpoint
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    mgr = DeleteSyncManager(
        gateway=gw, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}),
        roots_provider=lambda: ((str(root),), ((str(root), "movie"),)),
        schedule_once=lambda *a: True, clock=clock, settle_seconds=15.0,
    )
    mgr.start(active=True)
    # 模拟旧宿主 dict 无 media_source / media_id
    plan = mgr.plan_event({"title": "Arrival", "year": "2016", "type": "电影", "dest": str(movie_dir / "Arrival.mkv"), "dest_storage": "local", "destination_status": "deleted"})
    assert plan is not None
    mgr.execute_plan_on_mkdir_thread(plan)
    clock.advance(20.0)
    mgr.process_pending_finisher()
    assert refreshed == ["/plex_movies/Arrival (2016)"]
    mgr.process_pending_finisher()
    assert not movie_dir.exists()
    mgr.stop()
