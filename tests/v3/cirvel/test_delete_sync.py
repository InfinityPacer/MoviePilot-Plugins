"""
1D 历史删除后保住混合库 STRM 的核心逻辑单测：
只补需要补的库、连同未收尾一并补回、原盘目录目标、deletedAt 算脱钩、
查询失败不误删、仅删自建空目录与重启接着收尾。
"""

from __future__ import annotations

from pathlib import Path

import httpx2

from app.plugins.cirvel.client import CirvelHttpClient, PlexServerEndpoint
from app.plugins.cirvel.delete_sync import (
    CachedLibraryContext,
    DeleteSyncManager,
    mkdir_recording_created,
)
from app.plugins.cirvel.schemas import (
    PlexLibraryInfo,
    PlexServerStatus,
    ResolvedPathMapping,
)


def _make_context(mp_base: Path) -> CachedLibraryContext:
    local_movies = mp_base / "local" / "movies"
    hybrid_tv = mp_base / "hybrid" / "tv-local"
    hybrid_movies = mp_base / "hybrid" / "movies-local"
    for folder in (local_movies, hybrid_tv, hybrid_movies):
        folder.mkdir(parents=True, exist_ok=True)

    libs = [
        PlexLibraryInfo(id="1", title="Local Movies", type="movie", locations=["/plex/local/movies"], is_multi_root=False),
        PlexLibraryInfo(
            id="5",
            title="Hybrid Movies",
            type="movie",
            locations=["/plex/hybrid/movies-local", "/plex/hybrid/movies-strm"],
            is_multi_root=True,
        ),
        PlexLibraryInfo(
            id="6",
            title="Hybrid TV",
            type="show",
            locations=["/plex/hybrid/tv-local", "/plex/hybrid/tv-strm"],
            is_multi_root=True,
        ),
    ]
    server = PlexServerStatus(
        name="LabPlex",
        host="http://127.0.0.1:32400",
        kind="official_plex",
        libraries=libs,
        libraries_synced_at=1000.0,
    )
    mappings = (
        ResolvedPathMapping(server_name="LabPlex", plex_root="/plex/local/movies", mp_root=str(local_movies), source="auto", library_names=["Local Movies"]),
        ResolvedPathMapping(server_name="LabPlex", plex_root="/plex/hybrid/movies-local", mp_root=str(hybrid_movies), source="auto", library_names=["Hybrid Movies"]),
        ResolvedPathMapping(server_name="LabPlex", plex_root="/plex/hybrid/tv-local", mp_root=str(hybrid_tv), source="auto", library_names=["Hybrid TV"]),
    )
    return CachedLibraryContext(
        servers=(server,),
        libraries_by_server={"LabPlex": libs},
        resolved_mappings=mappings,
        unresolved_mappings=(),
        configured_local_roots=(str(local_movies), str(hybrid_movies), str(hybrid_tv)),
        local_storage_ids=frozenset({"local"}),
    )


def test_only_recreates_eligible_multi_root_libraries_and_skips_invalid_statuses(tmp_path: Path) -> None:
    ctx = _make_context(tmp_path)
    saved: list = []
    client = CirvelHttpClient(transport=httpx2.MockTransport(lambda _r: httpx2.Response(200, json={"MediaContainer": {}})))
    mgr = DeleteSyncManager(client=client, save_pending=lambda p: saved.append(p), wake_worker=lambda: None)
    mgr.update_context(ctx)
    mgr.start(active=True)
    try:
        # 单根目录库不补。
        single_dest = str(tmp_path / "local/movies/Movie (2020)/Movie (2020).mp4")
        assert mgr.plan_event({"dest": single_dest, "dest_storage": "local", "destination_status": "deleted"}) is None

        # 不在任何 Plex 库里不补。
        outside_dest = str(tmp_path / "other/Movie (2020)/Movie (2020).mp4")
        assert mgr.plan_event({"dest": outside_dest, "dest_storage": "local", "destination_status": "deleted"}) is None

        # not_requested 与 already_missing 不补（避免掉盘时乱建目录）。
        hybrid_dest = str(tmp_path / "hybrid/movies-local/Film (2020)/Film (2020).mp4")
        assert mgr.plan_event({"dest": hybrid_dest, "dest_storage": "local", "destination_status": "not_requested"}) is None
        assert mgr.plan_event({"dest": hybrid_dest, "dest_storage": "local", "destination_status": "already_missing"}) is None

        # 非本地存储不补。
        assert mgr.plan_event({"dest": hybrid_dest, "dest_storage": "u115", "destination_status": "deleted"}) is None

        # deleted 与 failed 都应补回。
        plan_deleted = mgr.plan_event({"dest": hybrid_dest, "dest_storage": "local", "destination_status": "deleted"})
        assert plan_deleted is not None and plan_deleted.should_recreate_self is True
        plan_failed = mgr.plan_event({"dest": hybrid_dest, "dest_storage": "local", "destination_status": "failed"})
        assert plan_failed is not None and plan_failed.should_recreate_self is True
    finally:
        mgr.stop()
        client.close()


def test_dir_target_bluray_recreates_self_and_never_touches_preexisting_parent(tmp_path: Path) -> None:
    ctx = _make_context(tmp_path)
    saved: list = []
    scans: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/refresh"):
            scans.append(str(request.url.params.get("path")))
            return httpx2.Response(200)
        return httpx2.Response(200, json={"MediaContainer": {"totalSize": 0, "Metadata": []}})

    client = CirvelHttpClient(transport=httpx2.MockTransport(handler))
    mgr = DeleteSyncManager(client=client, save_pending=lambda p: saved.append(p), wake_worker=lambda: None)
    mgr.update_context(ctx)
    mgr.start(active=True)
    ep = PlexServerEndpoint(name="LabPlex", host="http://127.0.0.1:32400", token="tok")
    try:
        bdmv_dir = tmp_path / "hybrid/movies-local/Avatar (2009)"
        plan = mgr.plan_event(
            {
                "dest": str(bdmv_dir),
                "dest_storage": "local",
                "dest_fileitem": {"type": "dir", "storage": "local", "path": f"{bdmv_dir}/"},
                "destination_status": "deleted",
            }
        )
        assert plan is not None
        assert plan.is_dir_target is True
        assert plan.mp_dir == str(bdmv_dir)
        assert mgr.execute_plan_on_fs_thread(plan) is True
        assert bdmv_dir.is_dir()

        # 后台收尾：发局部扫描，Plex 确认无本地版本后只删自建的 Avatar (2009)，保留 hybrid/movies-local。
        mgr.process_pending_once({"LabPlex": ep})
        assert scans == ["/plex/hybrid/movies-local/Avatar (2009)"]
        assert not bdmv_dir.exists()
        assert (tmp_path / "hybrid/movies-local").is_dir()
    finally:
        mgr.stop()
        client.close()


def test_two_seasons_deleted_recreates_pending_season1_and_cleans_show_dir_regardless_of_order(tmp_path: Path) -> None:
    ctx = _make_context(tmp_path)
    show_dir = tmp_path / "hybrid/tv-local/Band of Brothers (2001)"
    s1_dir = show_dir / "Season 1"
    s2_dir = show_dir / "Season 2"
    show_dir.mkdir(parents=True)
    # 模拟 MoviePilot 刚删完 Season 1（此时 Season 2 还在，所以 Show 目录还在）。
    s2_dir.mkdir()

    active_dirs = {
        "/plex/hybrid/tv-local/Band of Brothers (2001)/Season 1",
        "/plex/hybrid/tv-local/Band of Brothers (2001)/Season 2",
    }
    scans: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/refresh"):
            scans.append(str(request.url.params.get("path")))
            return httpx2.Response(200)
        metadata = []
        for idx, d in enumerate(sorted(active_dirs), start=1):
            metadata.append({"ratingKey": str(idx), "Media": [{"id": idx, "Part": [{"file": f"{d}/E01.mp4"}]}]})
        return httpx2.Response(200, json={"MediaContainer": {"totalSize": len(metadata), "Metadata": metadata}})

    client = CirvelHttpClient(transport=httpx2.MockTransport(handler))
    mgr = DeleteSyncManager(client=client, save_pending=lambda _p: None, wake_worker=lambda: None)
    mgr.update_context(ctx)
    mgr.start(active=True)
    ep = PlexServerEndpoint(name="LabPlex", host="http://127.0.0.1:32400", token="tok")
    try:
        # 1. Season 1 删完，Show 还在，仅自建 Season 1。
        plan_s1 = mgr.plan_event(
            {"dest": str(s1_dir / "E03.mp4"), "dest_storage": "local", "destination_status": "deleted"}
        )
        assert plan_s1 is not None
        assert mgr.execute_plan_on_fs_thread(plan_s1) is True
        assert s1_dir.is_dir()
        st1 = mgr.get_status()
        assert st1.pending_cleanups[0].created_dirs == [str(s1_dir)]

        # 2. 接着 MoviePilot 删除 Season 2 并把整个 Show（连同刚补回的空 Season 1）一起删除！
        s1_dir.rmdir()
        s2_dir.rmdir()
        show_dir.rmdir()
        assert not show_dir.exists()

        plan_s2 = mgr.plan_event(
            {"dest": str(s2_dir / "E03.mp4"), "dest_storage": "local", "destination_status": "deleted"}
        )
        assert plan_s2 is not None
        assert mgr.execute_plan_on_fs_thread(plan_s2) is True
        # Show、Season 1、Season 2 全部立刻补回！
        assert show_dir.is_dir()
        assert s1_dir.is_dir()
        assert s2_dir.is_dir()

        # 3. 模拟 Season 2 先在 Plex 脱钩（反序），Season 2 删完自己后因 Season 1 仍在而保留 Show。
        active_dirs.discard("/plex/hybrid/tv-local/Band of Brothers (2001)/Season 2")
        mgr.process_pending_once({"LabPlex": ep})
        assert not s2_dir.exists()
        assert s1_dir.is_dir()
        assert show_dir.is_dir()

        # 4. 随后 Season 1 也脱钩（且用 deletedAt 或消失），Season 1 删完自己并把共享自建祖先 Show 一并清干净！
        active_dirs.clear()
        mgr.process_pending_once({"LabPlex": ep})
        assert not s1_dir.exists()
        assert not show_dir.exists()
        assert (tmp_path / "hybrid/tv-local").is_dir()
        assert "/plex/hybrid/tv-local/Band of Brothers (2001)/Season 1" in scans
        assert "/plex/hybrid/tv-local/Band of Brothers (2001)/Season 2" in scans
    finally:
        mgr.stop()
        client.close()


def test_rmdir_keeps_non_empty_dir_and_never_deletes_preexisting_show_dir(tmp_path: Path) -> None:
    ctx = _make_context(tmp_path)
    show_dir = tmp_path / "hybrid/tv-local/The Wire (2002)"
    s1_dir = show_dir / "Season 1"
    show_dir.mkdir(parents=True)
    # Show 目录原本就存在（不是插件创建的）。
    client = CirvelHttpClient(
        transport=httpx2.MockTransport(
            lambda _r: httpx2.Response(200, json={"MediaContainer": {"totalSize": 0, "Metadata": []}})
        )
    )
    mgr = DeleteSyncManager(client=client, save_pending=lambda _p: None, wake_worker=lambda: None)
    mgr.update_context(ctx)
    mgr.start(active=True)
    ep = PlexServerEndpoint(name="LabPlex", host="http://127.0.0.1:32400", token="tok")
    try:
        plan = mgr.plan_event({"dest": str(s1_dir / "E01.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan is not None
        mgr.execute_plan_on_fs_thread(plan)
        assert s1_dir.is_dir()

        # 收尾只删自己建的 Season 1，即使 Show 空了也绝不删原本存在的 Show。
        mgr.process_pending_once({"LabPlex": ep})
        assert not s1_dir.exists()
        assert show_dir.is_dir()

        # 再测试目录里有别的文件时 rmdir 失败并安全保留。
        plan2 = mgr.plan_event({"dest": str(s1_dir / "E02.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan2 is not None
        mgr.execute_plan_on_fs_thread(plan2)
        (s1_dir / "user_note.txt").write_text("keep", encoding="utf-8")
        mgr.process_pending_once({"LabPlex": ep})
        assert s1_dir.is_dir()
        assert (s1_dir / "user_note.txt").is_file()
    finally:
        mgr.stop()
        client.close()


def test_plex_query_error_keeps_empty_dir_and_marks_stuck_then_recovers_after_restart(tmp_path: Path) -> None:
    ctx = _make_context(tmp_path)
    now = {"t": 1000.0}
    persisted: list[dict] = []
    plex_mode = {"state": "error"}

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/refresh"):
            return httpx2.Response(200)
        if plex_mode["state"] == "error":
            return httpx2.Response(503, json={"error": "plex_unavailable"})
        # 关掉自动清空回收站：Media 带 deletedAt 视为已脱钩。
        return httpx2.Response(
            200,
            json={
                "MediaContainer": {
                    "totalSize": 1,
                    "Metadata": [
                        {
                            "ratingKey": "99",
                            "Media": [
                                {
                                    "id": 990,
                                    "deletedAt": 1798234698,
                                    "Part": [{"file": "/plex/hybrid/movies-local/Matrix (1999)/Matrix.mp4"}],
                                }
                            ],
                        }
                    ],
                }
            },
        )

    client = CirvelHttpClient(transport=httpx2.MockTransport(handler))
    mgr1 = DeleteSyncManager(
        client=client,
        save_pending=lambda p: (persisted.clear(), persisted.extend(p)),
        wake_worker=lambda: None,
        stuck_after_seconds=30.0,
        clock=lambda: now["t"],
    )
    mgr1.update_context(ctx)
    mgr1.start(active=True)
    ep = PlexServerEndpoint(name="LabPlex", host="http://127.0.0.1:32400", token="tok")
    movie_dir = tmp_path / "hybrid/movies-local/Matrix (1999)"
    try:
        plan = mgr1.plan_event({"dest": str(movie_dir / "Matrix.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan is not None
        mgr1.execute_plan_on_fs_thread(plan)
        assert movie_dir.is_dir()
        assert len(persisted) == 1

        # Plex 查询持续失败：绝不删目录，超时后转入 stuck 状态并说明原因。
        now["t"] = 1040.0
        mgr1.process_pending_once({"LabPlex": ep})
        assert movie_dir.is_dir()
        status1 = mgr1.get_status()
        assert len(status1.stuck_cleanups) == 1
        assert "503" in (status1.stuck_cleanups[0].last_error or "")
    finally:
        mgr1.stop()

    # 模拟 MoviePilot 中途重启：全新管理器加载持久化记录，Plex 恢复后自动接着收尾。
    plex_mode["state"] = "soft_deleted"
    mgr2 = DeleteSyncManager(
        client=client,
        save_pending=lambda p: (persisted.clear(), persisted.extend(p)),
        wake_worker=lambda: None,
        clock=lambda: now["t"],
    )
    mgr2.update_context(ctx)
    mgr2.load_pending(persisted)
    mgr2.start(active=True)
    try:
        mgr2.process_pending_once({"LabPlex": ep}, include_stuck=True)
        assert not movie_dir.exists()
        assert persisted == []
    finally:
        mgr2.stop()
        client.close()


def test_unsynced_server_recreates_conservatively_and_shared_single_plus_multi_root_recreates(tmp_path: Path) -> None:
    # 1. 还没取到过 Plex 的目录时照补。
    mp_movies = tmp_path / "movies"
    mp_movies.mkdir()
    unsynced_server = PlexServerStatus(name="BootingPlex", host="http://127.0.0.1:32400", libraries_synced_at=None)
    ctx_unsynced = CachedLibraryContext(
        servers=(unsynced_server,),
        libraries_by_server={},
        resolved_mappings=(),
        unresolved_mappings=(),
        configured_local_roots=(str(mp_movies),),
        local_storage_ids=frozenset({"local"}),
    )
    client = CirvelHttpClient(transport=httpx2.MockTransport(lambda _r: httpx2.Response(200, json={"MediaContainer": {}})))
    mgr = DeleteSyncManager(client=client, save_pending=lambda _p: None, wake_worker=lambda: None)
    mgr.update_context(ctx_unsynced)
    mgr.start(active=True)
    try:
        dest = str(mp_movies / "Dune (2021)/Dune (2021).mp4")
        plan = mgr.plan_event({"dest": dest, "dest_storage": "local", "destination_status": "deleted"})
        assert plan is not None
        assert plan.should_recreate_self is True
        assert plan.needs_target_refresh is True
        assert mgr.execute_plan_on_fs_thread(plan) is True
        assert (mp_movies / "Dune (2021)").is_dir()

        # 2. 同一目录同时属于单根目录库与多根目录库时，只要有一个库是多根目录就必须补回并跟踪两个库。
        shared_dir = tmp_path / "shared"
        shared_dir.mkdir()
        libs = [
            PlexLibraryInfo(id="1", title="Single", type="movie", locations=["/plex/shared"], is_multi_root=False),
            PlexLibraryInfo(id="2", title="Multi", type="movie", locations=["/plex/shared", "/plex/strm"], is_multi_root=True),
        ]
        ctx_shared = CachedLibraryContext(
            servers=(PlexServerStatus(name="P1", host="http://127.0.0.1:32400", libraries=libs, libraries_synced_at=100.0),),
            libraries_by_server={"P1": libs},
            resolved_mappings=(
                ResolvedPathMapping(server_name="P1", plex_root="/plex/shared", mp_root=str(shared_dir), source="auto"),
            ),
            configured_local_roots=(str(shared_dir),),
            local_storage_ids=frozenset({"local"}),
        )
        mgr.update_context(ctx_shared)
        plan2 = mgr.plan_event(
            {"dest": str(shared_dir / "Tenet (2020)/Tenet.mp4"), "dest_storage": "local", "destination_status": "deleted"}
        )
        assert plan2 is not None
        assert plan2.should_recreate_self is True
        assert {t.section_id for t in plan2.targets} == {"1", "2"}
    finally:
        mgr.stop()
        client.close()


def test_mkdir_recording_created_refuses_missing_boundary(tmp_path: Path) -> None:
    missing_root = tmp_path / "unmounted-drive"
    assert mkdir_recording_created(str(missing_root / "Movie/Sub"), stop_at=str(missing_root)) == []
    assert not missing_root.exists()
