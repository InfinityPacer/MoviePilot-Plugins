"""
HistoryDeleted 保护逻辑单测。

覆盖裁定表全部场景：
- 两季连删间隙撞进后台检查（O1）
- 大混合库 3000+ STRM 排在前面、按文件夹名加文件名直接查找、每库每轮只读一次、找到后只盯条目（O2/O3/O4/C-B1/C-B2）
- 单目录库与照片库不查不等（C2）
- 两个本地目录同名剧只删一份（?checkFiles=1 区分）
- 另一块盘掉线时在别处删除绝不在空挂载点建目录（O/C-B4）
- 慢数据库写入不拖住事件处理（O/C1）
- 查询失败与残缺应答绝不提前删空目录（O5/C-B2）
- autoEmptyTrash=0（Media.deletedAt）、原盘目录、HistoryDeletedEventData 模型实例与重启续做
"""

from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path
from typing import Any, Optional

from app.plugins.cirvel.client import ActivePlexPart, PlexClientError, PlexServerEndpoint
from app.plugins.cirvel.delete_sync import (
    CachedLibraryContext,
    DeletedTarget,
    DeleteSyncManager,
    match_part_to_deleted_target,
)
from app.plugins.cirvel.schemas import PlexLibraryInfo, PlexServerStatus
from app.schemas.event import HistoryDeletedEventData


class _ScriptedPlexClient:
    """可控的 Plex 客户端测试桩，记录全库读次数、局部扫描路径与按条目查询次数。"""

    def __init__(self) -> None:
        # `(section_id) -> list[ActivePlexPart]`
        self.section_parts: dict[str, list[ActivePlexPart]] = {}
        # `(rating_key) -> list[ActivePlexPart]`（支持 check_files=True 的 exists 标记）
        self.metadata_parts: dict[str, list[ActivePlexPart]] = {}
        self.section_error: Optional[Exception] = None
        self.metadata_error: Optional[Exception] = None
        self.refresh_error: Optional[Exception] = None
        self.section_calls: list[str] = []
        self.refresh_calls: list[tuple[str, str]] = []
        self.metadata_calls: list[tuple[tuple[str, ...], bool]] = []

    def fetch_section_active_parts(
        self,
        _ep: PlexServerEndpoint,
        section_id: str,
        _section_type: str,
        *,
        page_size: int = 500,
    ) -> list[ActivePlexPart]:
        self.section_calls.append(section_id)
        if self.section_error is not None:
            raise self.section_error
        return list(self.section_parts.get(section_id, []))

    def fetch_metadata_active_parts(
        self,
        _ep: PlexServerEndpoint,
        rating_keys: list[str],
        *,
        check_files: bool = False,
        batch_size: int = 50,
    ) -> dict[str, list[ActivePlexPart]]:
        self.metadata_calls.append((tuple(rating_keys), check_files))
        if self.metadata_error is not None:
            raise self.metadata_error
        return {rk: list(self.metadata_parts[rk]) for rk in rating_keys if rk in self.metadata_parts}

    def refresh_section_path(self, _ep: PlexServerEndpoint, section_id: str, plex_dir: str) -> None:
        self.refresh_calls.append((section_id, plex_dir))
        if self.refresh_error is not None:
            raise self.refresh_error


def _hybrid_ctx(
    *,
    libraries: list[PlexLibraryInfo],
    roots: tuple[str, ...] = (),
    synced_at: Optional[float] = 100.0,
    lib_error: Optional[str] = None,
) -> CachedLibraryContext:
    srv = PlexServerStatus(
        name="LabPlex",
        host="http://127.0.0.1:32400",
        kind="official_plex",
        server_id="srv-1",
        libraries=libraries,
        libraries_synced_at=synced_at,
        libraries_error=lib_error,
    )
    return CachedLibraryContext(servers=(srv,), configured_local_roots=roots)


def test_tail_matching_for_movies_shows_and_bdmv_folders() -> None:
    # 电影（不同挂载前缀 + 分类目录）
    assert (
        match_part_to_deleted_target(
            "/plex-root/movies-local/Interstellar (2014)/Interstellar (2014).mp4",
            section_type="movie",
            locations=["/plex-root/movies-local", "/plex-root/movies-strm"],
            target=DeletedTarget("/mp-root/分类/Interstellar (2014)/Interstellar (2014).mp4"),
        )
        == "/plex-root/movies-local/Interstellar (2014)"
    )
    # STRM 扩展名不会误匹配本地 .mp4
    assert (
        match_part_to_deleted_target(
            "/plex-root/movies-strm/Interstellar (2014)/Interstellar (2014).strm",
            section_type="movie",
            locations=["/plex-root/movies-local", "/plex-root/movies-strm"],
            target=DeletedTarget("/mp-root/Interstellar (2014)/Interstellar (2014).mp4"),
        )
        is None
    )
    # 剧集按剧/季/文件三级比对，不会误中另一部剧的同季同文件名
    assert (
        match_part_to_deleted_target(
            "/plex/tv/Show B (2020)/Season 1/S01E01.mp4",
            section_type="show",
            locations=["/plex/tv", "/plex/tv-strm"],
            target=DeletedTarget("/mp/tv/Show A (2020)/Season 1/S01E01.mp4"),
        )
        is None
    )
    assert (
        match_part_to_deleted_target(
            "/plex/tv/Show A (2020)/Season 1/S01E01.mp4",
            section_type="show",
            locations=["/plex/tv", "/plex/tv-strm"],
            target=DeletedTarget("/mp/tv/Show A (2020)/Season 1/S01E01.mp4"),
        )
        == "/plex/tv/Show A (2020)/Season 1"
    )
    # 原盘目录匹配非 STRM 媒体文件并跳过 STRM
    assert (
        match_part_to_deleted_target(
            "/plex/movies/Avatar (2009)/BDMV/STREAM/00000.m2ts",
            section_type="movie",
            locations=["/plex/movies", "/plex/movies-strm"],
            target=DeletedTarget("/mp/movies/Avatar (2009)", is_dir=True),
        )
        == "/plex/movies/Avatar (2009)"
    )
    assert (
        match_part_to_deleted_target(
            "/plex/movies-strm/Avatar (2009)/Avatar (2009).strm",
            section_type="movie",
            locations=["/plex/movies", "/plex/movies-strm"],
            target=DeletedTarget("/mp/movies/Avatar (2009)", is_dir=True),
        )
        is None
    )


def test_plan_event_accepts_model_instance_and_skips_single_root_or_photo_only() -> None:
    client = _ScriptedPlexClient()
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None)  # type: ignore[arg-type]
    mgr.start(active=True)
    try:
        # 全是单目录库 + 多目录照片库：不需要保护
        mgr.update_context(
            _hybrid_ctx(
                libraries=[
                    PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/plex/m"], is_multi_root=False),
                    PlexLibraryInfo(id="2", title="Photos", type="photo", locations=["/plex/p1", "/plex/p2"], is_multi_root=True),
                ]
            )
        )
        ev_model = HistoryDeletedEventData(
            history_id=1,
            dest="/mp/movies/Foo (2020)/Foo (2020).mp4",
            dest_storage="local",
            destination_status="deleted",
        )
        assert mgr.plan_event(ev_model) is None

        # 有多目录影视库：接受 HistoryDeletedEventData 模型实例，且拒绝 already_missing / not_requested / 网盘
        mgr.update_context(
            _hybrid_ctx(
                libraries=[
                    PlexLibraryInfo(id="5", title="Hybrid", type="movie", locations=["/plex/m1", "/plex/m2"], is_multi_root=True)
                ]
            )
        )
        plan = mgr.plan_event(ev_model)
        assert plan is not None
        assert plan.mp_dir == "/mp/movies/Foo (2020)"
        assert mgr.plan_event(ev_model.model_copy(update={"destination_status": "already_missing"})) is None
        assert mgr.plan_event(ev_model.model_copy(update={"destination_status": "not_requested"})) is None
        assert mgr.plan_event(ev_model.model_copy(update={"dest_storage": "alipan"})) is None
    finally:
        mgr.stop()


def test_two_seasons_background_check_in_gap_keeps_season1_and_recreates_both(tmp_path: Path) -> None:
    """O1 核心回归：删完第二季把剧目录连同第一季空文件夹一起删掉后、第二个事件还没到前后台检查恰好运行。"""
    mp_root = tmp_path / "mp-tv"
    mp_root.mkdir()
    show_dir = mp_root / "Breaking Bad (2008)"
    s1_dir = show_dir / "Season 1"
    s2_dir = show_dir / "Season 2"

    client = _ScriptedPlexClient()
    p1 = ActivePlexPart("101", "/plex/tv-local/Breaking Bad (2008)/Season 1/S01E07.mp4", "/plex/tv-local/Breaking Bad (2008)/Season 1", exists=False)
    p2 = ActivePlexPart("201", "/plex/tv-local/Breaking Bad (2008)/Season 2/S02E10.mp4", "/plex/tv-local/Breaking Bad (2008)/Season 2", exists=False)
    client.section_parts["6"] = [p1, p2]
    client.metadata_parts["101"] = [p1]
    client.metadata_parts["201"] = [p2]

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _hybrid_ctx(
            libraries=[PlexLibraryInfo(id="6", title="Hybrid TV", type="show", locations=["/plex/tv-local", "/plex/tv-strm"], is_multi_root=True)],
            roots=(str(mp_root),),
        )
    )
    try:
        # 1. 第一季删完，补回 Season 1
        plan1 = mgr.plan_event({"dest": str(s1_dir / "S01E07.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan1 is not None
        assert mgr.execute_plan_on_fs_thread(plan1) is True
        assert s1_dir.is_dir()

        # 2. MoviePilot 删第二季最后一集时把整个剧目录连同 Season 1 一起删掉
        shutil.rmtree(show_dir)
        assert not show_dir.exists()

        # 3. 在第二季事件到达前，后台检查恰好跑了一轮（此时 Plex 仍未移除第一季本地版本）
        mgr.process_pending_once({"LabPlex": ep})
        # 第一季记录绝不能被当成 already_gone 移出清单！
        assert str(s1_dir) in mgr.pending_dirs()

        # 4. 第二季事件到达：必须把 Season 2 与同一部剧的 Season 1 一并补回！
        plan2 = mgr.plan_event({"dest": str(s2_dir / "S02E10.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan2 is not None
        assert mgr.execute_plan_on_fs_thread(plan2) is True
        assert s2_dir.is_dir()
        assert s1_dir.is_dir()

        # 5. 触发两季扫描并确认 Plex 摘除两季本地版本后，连同剧目录一并收尾干净
        mgr.process_pending_once({"LabPlex": ep})
        assert ("6", "/plex/tv-local/Breaking Bad (2008)/Season 1") in client.refresh_calls
        assert ("6", "/plex/tv-local/Breaking Bad (2008)/Season 2") in client.refresh_calls
        client.metadata_parts.clear()
        mgr.process_pending_once({"LabPlex": ep})
        assert not s1_dir.exists()
        assert not s2_dir.exists()
        assert not show_dir.exists()
        assert mp_root.is_dir()
        assert mgr.pending_dirs() == []
    finally:
        mgr.stop()


def test_large_library_batch_reads_section_once_and_watches_only_matched_items(tmp_path: Path) -> None:
    """大混合库（3000+ STRM 排前面）+ 一批 20 部电影：每库每轮只读一次，找到后只盯条目。"""
    mp_root = tmp_path / "mp-movies"
    mp_root.mkdir()
    client = _ScriptedPlexClient()
    parts: list[ActivePlexPart] = [
        ActivePlexPart(f"s{i}", f"/plex/strm/A_Strm_{i:04d}/A_Strm_{i:04d}.strm", f"/plex/strm/A_Strm_{i:04d}", exists=True)
        for i in range(1, 3051)
    ]
    movie_dirs: list[Path] = []
    for i in range(1, 21):
        name = f"Z_Local_{i:02d} (2020)"
        d = mp_root / name
        movie_dirs.append(d)
        p = ActivePlexPart(f"m{i}", f"/plex/local/{name}/{name}.mp4", f"/plex/local/{name}", exists=False)
        parts.append(p)
        client.metadata_parts[f"m{i}"] = [p]
    client.section_parts["5"] = parts

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _hybrid_ctx(
            libraries=[
                PlexLibraryInfo(id="5", title="Hybrid Movies", type="movie", locations=["/plex/local", "/plex/strm"], is_multi_root=True),
                PlexLibraryInfo(id="1", title="Single Movies", type="movie", locations=["/plex/single"], is_multi_root=False),
                PlexLibraryInfo(id="9", title="Photos", type="photo", locations=["/plex/p1", "/plex/p2"], is_multi_root=True),
            ],
            roots=(str(mp_root),),
        )
    )
    try:
        for i, d in enumerate(movie_dirs, 1):
            name = f"Z_Local_{i:02d} (2020)"
            plan = mgr.plan_event({"dest": str(d / f"{name}.mp4"), "dest_storage": "local", "destination_status": "deleted"})
            assert plan is not None
            assert mgr.execute_plan_on_fs_thread(plan) is True
            assert d.is_dir()

        # 第 1 轮：只读一次 section 5（不读单目录库 1 与照片库 9），统一发出全部 20 个 Plex 路径的局部扫描
        mgr.process_pending_once({"LabPlex": ep})
        assert client.section_calls == ["5"]
        assert len(client.refresh_calls) == 20
        assert all(path.startswith("/plex/local/") for _sec, path in client.refresh_calls)

        # 第 2 轮（Plex 尚未摘除）：只按 ratingKey 盯条目，绝不重读整个库！
        mgr.process_pending_once({"LabPlex": ep})
        assert client.section_calls == ["5"]
        assert len(client.metadata_calls) >= 2

        # 第 3 轮（Plex 已摘除）：全部清理干净，且仍未重读整个库
        client.metadata_parts.clear()
        mgr.process_pending_once({"LabPlex": ep})
        assert client.section_calls == ["5"]
        assert all(not d.exists() for d in movie_dirs)
        assert mgr.pending_dirs() == []
    finally:
        mgr.stop()


def test_two_local_dirs_same_show_only_scans_and_cleans_deleted_copy(tmp_path: Path) -> None:
    """两个本地目录有同名剧，只删 A 份时通过 checkFiles=1 排除仍存在的 B 份，A 空目录顺利收尾且 B 不受影响。"""
    mp_a = tmp_path / "mp-local-a"
    mp_a.mkdir()
    s1_a = mp_a / "Same Show (2022)" / "Season 1"

    client = _ScriptedPlexClient()
    part_a = ActivePlexPart("501", "/plex/tv-a/Same Show (2022)/Season 1/S01E01.mp4", "/plex/tv-a/Same Show (2022)/Season 1", exists=False)
    part_b = ActivePlexPart("501", "/plex/tv-b/Same Show (2022)/Season 1/S01E01.mp4", "/plex/tv-b/Same Show (2022)/Season 1", exists=True)
    part_strm = ActivePlexPart("501", "/plex/tv-strm/Same Show (2022)/Season 1/S01E01.strm", "/plex/tv-strm/Same Show (2022)/Season 1", exists=True)
    client.section_parts["6"] = [part_a, part_b, part_strm]
    client.metadata_parts["501"] = [part_a, part_b, part_strm]

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _hybrid_ctx(
            libraries=[PlexLibraryInfo(id="6", title="Hybrid TV", type="show", locations=["/plex/tv-a", "/plex/tv-b", "/plex/tv-strm"], is_multi_root=True)],
            roots=(str(mp_a),),
        )
    )
    try:
        plan = mgr.plan_event({"dest": str(s1_a / "S01E01.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan is not None
        assert mgr.execute_plan_on_fs_thread(plan) is True
        assert s1_a.is_dir()

        mgr.process_pending_once({"LabPlex": ep})
        # 只扫描被删的 tv-a，绝不扫描完好的 tv-b
        assert client.refresh_calls == [("6", "/plex/tv-a/Same Show (2022)/Season 1")]

        # Plex 仅移除了 tv-a 版本，tv-b 与 STRM 依然存活 -> A 空文件夹仍能正常收尾！
        client.metadata_parts["501"] = [part_b, part_strm]
        mgr.process_pending_once({"LabPlex": ep})
        assert not (mp_a / "Same Show (2022)").exists()
        assert mgr.pending_dirs() == []
    finally:
        mgr.stop()


def test_offline_disk_mountpoint_untouched_when_deleting_on_another_disk(tmp_path: Path) -> None:
    """O/C-B4：磁盘 A 掉线留下空挂载点且有未收尾记录，此时在磁盘 B 删除绝不在磁盘 A 空挂载点里建目录。"""
    disk_a = tmp_path / "disk_a"
    disk_b = tmp_path / "disk_b"
    disk_a.mkdir()
    disk_b.mkdir()
    old_a = disk_a / "Show A (2020)" / "Season 1"
    del_b = disk_b / "Show B (2021)" / "Season 1"

    client = _ScriptedPlexClient()
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _hybrid_ctx(
            libraries=[PlexLibraryInfo(id="6", title="Hybrid TV", type="show", locations=["/plex/a", "/plex/b"], is_multi_root=True)],
            roots=(str(disk_a), str(disk_b)),
        )
    )
    # 模拟磁盘 A 上留有一条重启恢复/卡住的记录，但磁盘 A 已掉线卸载（disk_a 成为空挂载点）
    mgr.load_pending(
        [
            {
                "mp_dir": str(old_a),
                "mp_root": str(disk_a),
                "created_dirs": [str(old_a), str(old_a.parent)],
                "deleted_files": [{"mp_path": str(old_a / "S01E01.mp4"), "is_dir": False}],
                "state": "stuck",
                "created_at": 1.0,
            }
        ]
    )
    try:
        plan_b = mgr.plan_event({"dest": str(del_b / "S01E01.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan_b is not None
        assert mgr.execute_plan_on_fs_thread(plan_b) is True
        assert del_b.is_dir()
        # 磁盘 A 空挂载点必须完全干净，绝不允许建目录！
        assert list(disk_a.iterdir()) == []
    finally:
        mgr.stop()


def test_slow_database_write_does_not_block_event_planning_or_recreation(tmp_path: Path) -> None:
    """O/C1：数据库写入被卡住时，事件入口与补目录都在毫秒级完成，既不直接写库也不等持锁写库。"""
    mp_root = tmp_path / "mp-movies"
    mp_root.mkdir()
    db_entered = threading.Event()
    db_release = threading.Event()
    saved_snapshots: list[list[dict[str, Any]]] = []

    def slow_save(payload: list[dict[str, Any]]) -> None:
        db_entered.set()
        db_release.wait(timeout=3.0)
        saved_snapshots.append(payload)

    client = _ScriptedPlexClient()
    mgr = DeleteSyncManager(client=client, save_pending=slow_save, wake_worker=lambda: None)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _hybrid_ctx(
            libraries=[PlexLibraryInfo(id="5", title="Hybrid", type="movie", locations=["/plex/a", "/plex/b"], is_multi_root=True)],
            roots=(str(mp_root),),
        )
    )
    try:
        d1 = mp_root / "Movie 1 (2020)"
        t1 = time.monotonic()
        p1 = mgr.plan_event({"dest": str(d1 / "Movie 1.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert p1 is not None
        assert mgr.execute_plan_on_fs_thread(p1) is True
        assert (time.monotonic() - t1) < 0.3, "补目录不应同步等待慢数据库写入"
        assert not db_entered.is_set()

        # 在后台线程触发一次被卡住的落盘
        flusher = threading.Thread(target=mgr.flush_pending)
        flusher.start()
        assert db_entered.wait(timeout=2.0)

        # 数据库写锁正被占用时，立即处理第二个删除事件：不能被阻塞！
        d2 = mp_root / "Movie 2 (2020)"
        t2 = time.monotonic()
        p2 = mgr.plan_event({"dest": str(d2 / "Movie 2.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert p2 is not None
        assert mgr.execute_plan_on_fs_thread(p2) is True
        assert (time.monotonic() - t2) < 0.3, "事件处理被慢数据库拖住"
        assert d2.is_dir()

        db_release.set()
        flusher.join(timeout=2.0)
        # 再次 flush 应把写入期间新增的 d2 落盘
        mgr.flush_pending()
        assert any(any(item["mp_dir"] == str(d2) for item in snap) for snap in saved_snapshots)
    finally:
        db_release.set()
        mgr.stop()


def test_query_failure_keeps_folder_and_restart_resumes_cleanup(tmp_path: Path) -> None:
    """查询失败/残缺应答绝不删空目录，且持久化后重启可接着收尾。"""
    mp_root = tmp_path / "mp-movies"
    mp_root.mkdir()
    mv_dir = mp_root / "Dune (2021)"
    persisted: list[dict[str, Any]] = []

    client = _ScriptedPlexClient()
    client.section_error = PlexClientError("Plex 分页应答内容不完整")
    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    ctx = _hybrid_ctx(
        libraries=[PlexLibraryInfo(id="5", title="Hybrid", type="movie", locations=["/plex/a", "/plex/b"], is_multi_root=True)],
        roots=(str(mp_root),),
    )

    mgr1 = DeleteSyncManager(
        client=client,  # type: ignore[arg-type]
        save_pending=lambda payload: (persisted.clear(), persisted.extend(payload)),
        wake_worker=lambda: None,
        stuck_after_seconds=5.0,
        clock=lambda: 100.0,
    )
    mgr1.start(active=True)
    mgr1.update_context(ctx)
    try:
        plan = mgr1.plan_event({"dest": str(mv_dir / "Dune (2021).mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan is not None
        mgr1.execute_plan_on_fs_thread(plan)
        mgr1.process_pending_once({"LabPlex": ep})
        # 查询失败：必须保留空文件夹并落盘
        assert mv_dir.is_dir()
        assert len(persisted) == 1
    finally:
        mgr1.stop()

    # 模拟 MoviePilot 重启后恢复，Plex 恢复正常并移除本地版本
    client.section_error = None
    part = ActivePlexPart("701", "/plex/a/Dune (2021)/Dune (2021).mp4", "/plex/a/Dune (2021)", exists=False)
    client.section_parts["5"] = [part]
    client.metadata_parts["701"] = [part]

    mgr2 = DeleteSyncManager(
        client=client,  # type: ignore[arg-type]
        save_pending=lambda payload: (persisted.clear(), persisted.extend(payload)),
        wake_worker=lambda: None,
    )
    mgr2.start(active=True)
    mgr2.update_context(ctx)
    mgr2.load_pending(persisted)
    try:
        mgr2.process_pending_once({"LabPlex": ep})
        assert ("5", "/plex/a/Dune (2021)") in client.refresh_calls
        assert mv_dir.is_dir()

        client.metadata_parts.clear()
        mgr2.process_pending_once({"LabPlex": ep})
        assert not mv_dir.exists()
        assert persisted == []
    finally:
        mgr2.stop()
