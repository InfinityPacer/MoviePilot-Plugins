"""
混合库删本地保 STRM（DeleteSync）单测与回归：
- 专职单线程仅做 <5ms os.mkdir（零 SQLite 写库、零 HTTP），plan_event 不阻塞事件循环；
- 混合库连删两季（宿主连带删 Show/）时立即补回 Season 01，发扫后满 15s + 连续 2 次空闲才清理全部空目录（含 Show/）；
- 跨容器挂载与旧宿主缺 media_id 时降级 title+year 经 find_work_items 点查。
"""

from __future__ import annotations

import asyncio
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.plugins.cirvel.delete_sync import (
    KEEP_STRM_JOB_ID,
    SCAN_TRIGGER_DELAY_SECONDS,
    DeleteSync,
    cleanup_media_library_folder,
)
from app.plugins.cirvel.plex_api import PlexServerEndpoint
from app.plugins.cirvel.schemas import PlexLibraryInfo, PlexServerStatus
from app.plugins.cirvel.store import StateStore
from app.schemas.event import HistoryDeletedEventData
from app.schemas.system import MediaServerConf, ServiceInfo
from tests.v3.cirvel._helpers import FakeClock, make_plugin, make_test_plex_api


def test_mkdir_is_fast_and_finisher_waits_15s_from_scan_sent_plus_double_idle(tmp_path: Path) -> None:
    root = tmp_path / "movies"
    root.mkdir()
    movie_dir = root / "Interstellar (2014)"
    target_file = movie_dir / "Interstellar.mkv"

    clock = FakeClock(1000.0)
    scanning = [True]
    refreshed: list[str] = []
    idle_checks_http: list[float] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/1/refresh":
            refreshed.append(query.get("path", ""))
            return 200, {}
        if path == "/library/sections":
            idle_checks_http.append(clock.now)
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Movies", "type": "movie", "refreshing": scanning[0], "Location": [{"path": str(root)}, {"path": "/strm/movies"}]}]}}
        if path == "/activities":
            return 200, {"MediaContainer": {"Activity": []}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    sched: list[tuple[str, Any, str, float]] = []
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(root), "/strm/movies"], is_multi_root=True)], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")

    ds = DeleteSync(
        plex_api=api, store=store,
        servers_provider=lambda: ([srv], {"MainPlex": ep}),
        cached_servers_provider=lambda: [srv],
        roots_provider=lambda: ((str(root),), ((str(root), "movie"),)),
        schedule_once=lambda jid, fn, name, d: sched.append((jid, fn, name, d)) or True,
        clock=clock, settle_seconds=15.0,
    )
    ds.start(active=True)
    ev = HistoryDeletedEventData(
        history_id=1, title="Interstellar", year="2014", type="电影",
        media_source="themoviedb", media_id="157336",
        dest=str(target_file), dest_storage="local", destination_status="deleted",
    )
    plan = ds.plan_event(ev)
    assert plan is not None
    res = ds.mkdir_for_plan(plan)
    assert ds.record_mkdir_result(plan, res) is True
    assert movie_dir.is_dir()
    assert sched[-1][0] == KEEP_STRM_JOB_ID and sched[-1][3] == SCAN_TRIGGER_DELAY_SECONDS
    assert store.get_job(KEEP_STRM_JOB_ID) is not None

    # 1.5s 后触发发扫：绝不在发扫同轮查 is_server_scanning 拿假空闲计数
    clock.advance(1.5)
    ds.process_pending_finisher()
    assert refreshed == [str(movie_dir)]
    assert idle_checks_http == []
    assert movie_dir.is_dir()

    # 发扫后 10s 未满 15s -> 绝不查空闲也不 rmdir
    clock.advance(10.0)
    ds.process_pending_finisher()
    assert idle_checks_http == []
    assert movie_dir.is_dir()

    # 发扫后满 15s 但仍在扫描 -> 不 rmdir
    clock.advance(6.0)
    ds.process_pending_finisher()
    assert len(idle_checks_http) == 1
    assert movie_dir.is_dir()

    # 第一次空闲 -> 计数 1，仍不 rmdir
    scanning[0] = False
    ds.process_pending_finisher()
    assert movie_dir.is_dir()

    # 第二次空闲 -> 安全 os.rmdir 并清待办
    ds.process_pending_finisher()
    assert not movie_dir.exists()
    assert root.is_dir()
    assert store.get_job(KEEP_STRM_JOB_ID) is None
    ds.stop()


def test_consecutive_two_season_delete_restores_season01_isolates_mkdir_thread_and_cleans_show_root(tmp_path: Path) -> None:
    """
    回归 1：混合库连删两季（宿主连带删掉 Show/ 抹掉 Season 01）：
    - Season 02 触发时 mkdir 专用线程顺手补回 Season 01，且该线程零 SQLite 写库、零 HTTP；
    - 首次事件前内存服务器缓存为空时 plan_event 不发阻塞 HTTP；
    - 发扫后满 15s + 连续 2 次空闲后连同外层 Show/ 全部清净。
    """
    tv_root = tmp_path / "tv"
    tv_root.mkdir()
    show_dir = tv_root / "Andor (2022)"
    s01_dir = show_dir / "Season 01"
    s02_dir = show_dir / "Season 02"

    clock = FakeClock(3000.0)
    scanning = [False]
    refreshed: list[str] = []
    http_threads: list[str] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        http_threads.append(threading.current_thread().name)
        if path == "/library/sections/2/refresh":
            refreshed.append(query.get("path", ""))
            return 200, {}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "2", "title": "TV", "type": "show", "refreshing": scanning[0], "Location": [{"path": str(tv_root)}, {"path": "/strm/tv"}]}]}}
        if path == "/activities":
            return 200, {"MediaContainer": {"Activity": []}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    sec = SimpleNamespace(key="2", title="TV", type="show", locations=[str(tv_root), "/strm/tv"])
    inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier="mid-tv"), _libraries=[sec])
    conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK"})
    svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
    helper = SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})

    save_threads: list[str] = []
    data_store: dict[str, Any] = {}
    plugin, adapter, _, _ = make_plugin(handler, store=data_store, clock=clock, ms_helper_factory=lambda: helper, settle_seconds=15.0)
    orig_save = plugin.save_data

    def spy_save(key: str, val: Any, plugin_id: Any = None) -> None:
        save_threads.append(threading.current_thread().name)
        orig_save(key, val, plugin_id)

    plugin.save_data = spy_save
    plugin._get_directory_roots = lambda: ((str(tv_root),), ((str(tv_root), "show"),))
    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48})

    # 第 1 季删除（首次空缓存）：plan_event 与 mkdir 线程绝不发 HTTP、mkdir 线程绝不写库
    ev1 = SimpleNamespace(event_data=HistoryDeletedEventData(
        history_id=101, title="Andor", year="2022", type="电视剧", seasons="S01",
        media_source="themoviedb", media_id="83867",
        dest=str(s01_dir / "S01E01.mkv"), dest_storage="local", destination_status="deleted",
    ))
    asyncio.run(plugin.on_history_deleted(ev1))
    assert s01_dir.is_dir()
    assert adapter.calls == [], "补目录路径不得在事件循环或 mkdir 线程发 HTTP"
    assert not any(t.startswith("cirvel-mkdir") for t in save_threads), "mkdir 专用线程严禁写 SQLite"

    # 模拟宿主删除第 2 季时连带把整个 Show/（包含空 Season 01）一并删掉
    shutil.rmtree(show_dir)
    assert not show_dir.exists()

    ev2 = SimpleNamespace(event_data=HistoryDeletedEventData(
        history_id=102, title="Andor", year="2022", type="电视剧", seasons="S02",
        media_source="themoviedb", media_id="83867",
        dest=str(s02_dir / "S02E01.mkv"), dest_storage="local", destination_status="deleted",
    ))
    asyncio.run(plugin.on_history_deleted(ev2))
    # Season 02 和被宿主连带抹掉的 Season 01 必须同时补回！
    assert s01_dir.is_dir() and s02_dir.is_dir()
    assert not any(t.startswith("cirvel-mkdir") for t in save_threads)
    assert not any(t.startswith("cirvel-mkdir") for t in http_threads)

    # 发扫阶段（不记空闲）
    clock.advance(2.0)
    plugin._delete_sync.process_pending_finisher()
    assert set(refreshed) == {str(s01_dir), str(s02_dir)}
    assert s01_dir.is_dir() and s02_dir.is_dir()

    # 满 15s 后第一次空闲 -> 仍保留
    clock.advance(16.0)
    plugin._delete_sync.process_pending_finisher()
    assert s01_dir.is_dir() and s02_dir.is_dir()

    # 第二次连续空闲 -> 两季目录与外层 Show/ 根目录全部清理干净，保留 tv_root
    clock.advance(5.0)
    plugin._delete_sync.process_pending_finisher()
    assert not s01_dir.exists()
    assert not s02_dir.exists()
    assert not show_dir.exists()
    assert tv_root.is_dir()
    plugin.stop_service()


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

    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/plex_movies", "/plex_strm"], is_multi_root=True)], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    ds = DeleteSync(
        plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}),
        cached_servers_provider=lambda: [srv],
        roots_provider=lambda: ((str(root),), ((str(root), "movie"),)),
        schedule_once=lambda *a: True, clock=clock, settle_seconds=15.0,
    )
    ds.start(active=True)
    plan = ds.plan_event({"title": "Arrival", "year": "2016", "type": "电影", "dest": str(movie_dir / "Arrival.mkv"), "dest_storage": "local", "destination_status": "deleted"})
    assert plan is not None
    res = ds.mkdir_for_plan(plan)
    ds.record_mkdir_result(plan, res)
    # 先发扫
    clock.advance(2.0)
    ds.process_pending_finisher()
    assert refreshed == ["/plex_movies/Arrival (2016)"]
    # 发扫满 15s + 连续两次空闲后 rmdir
    clock.advance(16.0)
    ds.process_pending_finisher()
    assert movie_dir.is_dir()
    clock.advance(5.0)
    ds.process_pending_finisher()
    assert not movie_dir.exists()
    ds.stop()


def test_cleanup_media_library_folder_protects_longer_sibling_version_companions(tmp_path: Path) -> None:
    """[N1] 回归：本地与网盘共用 is_companion_file，删基础版视频留更长后缀 STRM 时绝不误删留存版字幕与 NFO。"""
    root = tmp_path / "movies"
    movie_dir = root / "盗梦空间 (2010)"
    movie_dir.mkdir(parents=True)
    for name in (
        "盗梦空间.nfo",
        "盗梦空间.zh.srt",
        "盗梦空间.4K.strm",
        "盗梦空间.4K.zh.srt",
        "盗梦空间-2160p.strm",
        "盗梦空间-2160p.nfo",
        "poster.jpg",
    ):
        (movie_dir / name).write_text("x", encoding="utf-8")

    removed, _ = cleanup_media_library_folder(
        str(movie_dir / "盗梦空间.mkv"),
        media_kind="movie",
        roots=[str(root)],
    )
    assert set(removed) == {str(movie_dir / "盗梦空间.nfo"), str(movie_dir / "盗梦空间.zh.srt")}
    assert (movie_dir / "盗梦空间.4K.strm").exists()
    assert (movie_dir / "盗梦空间.4K.zh.srt").exists()
    assert (movie_dir / "盗梦空间-2160p.strm").exists()
    assert (movie_dir / "盗梦空间-2160p.nfo").exists()
    assert (movie_dir / "poster.jpg").exists()
