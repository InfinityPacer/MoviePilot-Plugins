"""
整理历史删除保护核心逻辑单测。

覆盖：按末尾文件夹名匹配（NFC 与忽略大小写）、同名两份一起删、最后一集未入库保护、
同服两个混合库、移除一台 Plex、24 小时兜底与重启续算、坏挂载不拖住好盘、旧记录缺省存储字段、
两季连删间隙、慢数据库不拖住事件、跨盘掉线保护与停止标志防旧线程删目录。
"""

from __future__ import annotations

import os
import shutil
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Optional

from app.plugins.cirvel.client import ActivePlexPart, PlexClientError, PlexServerEndpoint
from app.plugins.cirvel.delete_sync import (
    RETENTION_SECONDS,
    CachedLibraryContext,
    DeleteSyncManager,
    match_part_to_mp_dir,
)
from app.plugins.cirvel.schemas import PlexLibraryInfo, PlexServerStatus
from app.schemas.event import HistoryDeletedEventData


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


class _ScriptedPlexClient:
    """可控的 Plex 客户端测试桩，记录全库读次数、局部扫描路径与分区编号筛选查询。"""

    def __init__(self) -> None:
        # `(server_name, section_id) -> list[ActivePlexPart]`
        self.section_parts: dict[tuple[str, str], list[ActivePlexPart]] = {}
        # `(server_name, section_id, rating_key) -> list[ActivePlexPart]`
        self.item_parts: dict[tuple[str, str, str], list[ActivePlexPart]] = {}
        self.section_error: dict[str, Exception] = {}
        self.item_error: dict[str, Exception] = {}
        self.section_calls: list[tuple[str, str]] = []
        self.refresh_calls: list[tuple[str, str, str]] = []
        self.item_calls: list[tuple[str, str, str, tuple[str, ...]]] = []

    def fetch_section_active_parts(
        self,
        ep: PlexServerEndpoint,
        section_id: str,
        _section_type: str,
        *,
        page_size: int = 500,
    ) -> list[ActivePlexPart]:
        self.section_calls.append((ep.name, section_id))
        if ep.name in self.section_error:
            raise self.section_error[ep.name]
        return list(self.section_parts.get((ep.name, section_id), []))

    def fetch_section_items_active_parts(
        self,
        ep: PlexServerEndpoint,
        section_id: str,
        section_type: str,
        rating_keys: list[str],
        *,
        batch_size: int = 50,
    ) -> dict[str, list[ActivePlexPart]]:
        self.item_calls.append((ep.name, section_id, section_type, tuple(rating_keys)))
        if ep.name in self.item_error:
            raise self.item_error[ep.name]
        return {
            rk: list(self.item_parts[(ep.name, section_id, rk)])
            for rk in rating_keys
            if (ep.name, section_id, rk) in self.item_parts
        }

    def refresh_section_path(self, ep: PlexServerEndpoint, section_id: str, plex_dir: str) -> None:
        self.refresh_calls.append((ep.name, section_id, plex_dir))


def _ctx(
    servers: list[PlexServerStatus],
    *,
    roots: tuple[str, ...] = (),
    config_read_error: bool = False,
) -> CachedLibraryContext:
    return CachedLibraryContext(
        servers=tuple(servers),
        configured_local_roots=roots,
        config_read_error=config_read_error,
    )


def _srv(
    name: str,
    libraries: list[PlexLibraryInfo],
    *,
    synced_at: Optional[float] = 100.0,
    lib_error: Optional[str] = None,
) -> PlexServerStatus:
    return PlexServerStatus(
        name=name,
        host="http://127.0.0.1:32400",
        kind="official_plex",
        server_id=f"id-{name}",
        libraries=libraries,
        libraries_synced_at=synced_at,
        libraries_error=lib_error,
    )


def test_folder_matching_normalizes_unicode_nfc_and_case_and_skips_strm() -> None:
    nfd_name = unicodedata.normalize("NFD", "ドラえもん (2020)")
    nfc_name = unicodedata.normalize("NFC", "ドラえもん (2020)")
    assert nfd_name != nfc_name

    # Unicode NFD/NFC 与大小写差异应命中
    assert (
        match_part_to_mp_dir(
            f"/plex/tv/{nfd_name}/SEASON 1/ep01.mp4",
            section_type="show",
            locations=["/plex/tv", "/plex/tv-strm"],
            mp_dir=f"/mp/tv/{nfc_name}/season 1",
        )
        == f"/plex/tv/{nfd_name}/SEASON 1"
    )
    # 忽略 .strm，只认本地登记
    assert (
        match_part_to_mp_dir(
            f"/plex/tv-strm/{nfc_name}/Season 1/ep01.strm",
            section_type="show",
            locations=["/plex/tv", "/plex/tv-strm"],
            mp_dir=f"/mp/tv/{nfc_name}/Season 1",
        )
        is None
    )
    # 不同剧的相同 Season 1 不会误中
    assert (
        match_part_to_mp_dir(
            "/plex/tv/Other Show (2020)/Season 1/ep01.mp4",
            section_type="show",
            locations=["/plex/tv", "/plex/tv-strm"],
            mp_dir="/mp/tv/My Show (2020)/Season 1",
        )
        is None
    )
    # 电影原盘目录可穿透 BDMV/STREAM 匹配到电影文件夹
    assert (
        match_part_to_mp_dir(
            "/plex/movies/Avatar (2009)/BDMV/STREAM/00000.m2ts",
            section_type="movie",
            locations=["/plex/movies", "/plex/movies-strm"],
            mp_dir="/mp/movies/avatar (2009)",
        )
        == "/plex/movies/Avatar (2009)"
    )


def test_legacy_history_without_storage_field_defaults_to_local_and_ignores_music_photo() -> None:
    client = _ScriptedPlexClient()
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None)  # type: ignore[arg-type]
    mgr.start(active=True)
    try:
        # 只有单目录影视库、多目录音乐库与多目录照片库：不需要保护
        mgr.update_context(
            _ctx(
                [
                    _srv(
                        "LabPlex",
                        [
                            PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/plex/m"], is_multi_root=False),
                            PlexLibraryInfo(id="2", title="Music", type="artist", locations=["/plex/mu1", "/plex/mu2"], is_multi_root=True),
                            PlexLibraryInfo(id="3", title="Photos", type="photo", locations=["/plex/p1", "/plex/p2"], is_multi_root=True),
                        ],
                    )
                ]
            )
        )
        assert mgr.plan_event({"dest": "/mp/movies/A/A.mp4", "destination_status": "deleted"}) is None

        # 读配置出错时按不确定照补
        mgr.update_context(_ctx([], config_read_error=True))
        assert mgr.plan_event({"dest": "/mp/movies/A/A.mp4", "destination_status": "deleted"}) is not None

        # 旧整理记录没有 dest_storage 与 fileitem.storage：缺省按 local 保护
        mgr.update_context(
            _ctx([_srv("LabPlex", [PlexLibraryInfo(id="5", title="Hybrid", type="movie", locations=["/a", "/b"], is_multi_root=True)])])
        )
        plan_legacy = mgr.plan_event(
            HistoryDeletedEventData(
                history_id=1,
                dest="/mp/movies/Old (2019)/Old (2019).mp4",
                dest_storage=None,
                dest_fileitem={"path": "/mp/movies/Old (2019)/Old (2019).mp4", "type": "file"},
                destination_status="deleted",
            )
        )
        assert plan_legacy is not None
        assert plan_legacy.mp_dir == "/mp/movies/Old (2019)"
        # 明确非本地存储仍跳过
        assert mgr.plan_event({"dest": "/mp/movies/A/A.mp4", "dest_storage": "alipan", "destination_status": "deleted"}) is None
        assert mgr.plan_event({"dest": "/mp/movies/A/A.mp4", "destination_status": "already_missing"}) is None
    finally:
        mgr.stop()


def test_two_local_copies_deleted_together_wait_for_both_before_rmdir(tmp_path: Path) -> None:
    """同名两份本地副本一起删：Plex 先去掉第一份时，第二份与第一份的文件夹都不得提前删除。"""
    clock = _FakeClock()
    root_a = tmp_path / "local-a"
    root_b = tmp_path / "local-b"
    root_a.mkdir()
    root_b.mkdir()
    dir_a = root_a / "Same Show (2022)" / "Season 1"
    dir_b = root_b / "Same Show (2022)" / "Season 1"

    client = _ScriptedPlexClient()
    part_a = ActivePlexPart("501", "/plex/a/Same Show (2022)/Season 1/S01E01.mp4", "/plex/a/Same Show (2022)/Season 1")
    part_b = ActivePlexPart("501", "/plex/b/Same Show (2022)/Season 1/S01E01.mp4", "/plex/b/Same Show (2022)/Season 1")
    client.section_parts[("LabPlex", "6")] = [part_a, part_b]
    client.item_parts[("LabPlex", "6", "501")] = [part_a, part_b]

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None, clock=clock)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _ctx(
            [_srv("LabPlex", [PlexLibraryInfo(id="6", title="Hybrid TV", type="show", locations=["/plex/a", "/plex/b", "/plex/strm"], is_multi_root=True)])],
            roots=(str(root_a), str(root_b)),
        )
    )
    try:
        for d in (dir_a, dir_b):
            plan = mgr.plan_event({"dest": str(d / "S01E01.mp4"), "dest_storage": "local", "destination_status": "deleted"})
            assert plan is not None
            assert mgr.execute_plan_on_fs_thread(plan) is True
        assert dir_a.is_dir() and dir_b.is_dir()

        # Plex 先完成 a 的扫描并移除 part_a，b 还在登记中
        mgr.process_pending_once({"LabPlex": ep})
        client.item_parts[("LabPlex", "6", "501")] = [part_b]
        mgr.process_pending_once({"LabPlex": ep})
        assert dir_a.is_dir() and dir_b.is_dir(), "另一份仍在 Plex 登记中，绝不能提前 rmdir！"

        # Plex 完成 b 的扫描并移除 part_b 后，两处均全部确认消失，立即清理干净
        client.item_parts[("LabPlex", "6", "501")] = []
        mgr.process_pending_once({"LabPlex": ep})
        assert not (root_a / "Same Show (2022)").exists()
        assert not (root_b / "Same Show (2022)").exists()
        assert mgr.pending_dirs() == []
    finally:
        mgr.stop()


def test_season_delete_when_last_episode_unindexed_in_plex_still_protects_season(tmp_path: Path) -> None:
    """删整季时触发补文件夹的最后一集未入 Plex 库，但前面几集仍在库中：按文件夹定位并完成保护。"""
    clock = _FakeClock()
    mp_root = tmp_path / "mp-tv"
    mp_root.mkdir()
    season_dir = mp_root / "Fargo (2014)" / "Season 1"

    client = _ScriptedPlexClient()
    # Plex 里只登记了第 1、2 集，没有第 3 集（最后被删触发补文件夹的那一集）
    p1 = ActivePlexPart("11", "/plex/tv/Fargo (2014)/Season 1/Fargo - S01E01.mp4", "/plex/tv/Fargo (2014)/Season 1")
    p2 = ActivePlexPart("12", "/plex/tv/Fargo (2014)/Season 1/Fargo - S01E02.mp4", "/plex/tv/Fargo (2014)/Season 1")
    client.section_parts[("LabPlex", "6")] = [p1, p2]
    client.item_parts[("LabPlex", "6", "11")] = [p1]
    client.item_parts[("LabPlex", "6", "12")] = [p2]

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None, clock=clock)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _ctx(
            [_srv("LabPlex", [PlexLibraryInfo(id="6", title="Hybrid TV", type="show", locations=["/plex/tv", "/plex/strm"], is_multi_root=True)])],
            roots=(str(mp_root),),
        )
    )
    try:
        plan = mgr.plan_event({"dest": str(season_dir / "Fargo - S01E03.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan is not None
        assert mgr.execute_plan_on_fs_thread(plan) is True
        assert season_dir.is_dir()

        mgr.process_pending_once({"LabPlex": ep})
        assert ("LabPlex", "6", "/plex/tv/Fargo (2014)/Season 1") in client.refresh_calls
        assert season_dir.is_dir()

        # 前两集全部从 Plex 移除后，安全收尾
        client.item_parts.clear()
        mgr.process_pending_once({"LabPlex": ep})
        assert not (mp_root / "Fargo (2014)").exists()
    finally:
        mgr.stop()


def test_two_hybrid_libraries_on_same_plex_require_both_confirmed(tmp_path: Path) -> None:
    """同一台 Plex 上有两个混合库都命中候选路径时，先扫完的库不能短路未扫完的库。"""
    clock = _FakeClock()
    mp_root = tmp_path / "mp-movies"
    mp_root.mkdir()
    mv_dir = mp_root / "Dune (2021)"

    client = _ScriptedPlexClient()
    p5 = ActivePlexPart("51", "/plex/lib5/Dune (2021)/Dune (2021).mp4", "/plex/lib5/Dune (2021)")
    p8 = ActivePlexPart("81", "/plex/lib8/Dune (2021)/Dune (2021).mp4", "/plex/lib8/Dune (2021)")
    client.section_parts[("LabPlex", "5")] = [p5]
    client.section_parts[("LabPlex", "8")] = [p8]
    client.item_parts[("LabPlex", "5", "51")] = [p5]
    client.item_parts[("LabPlex", "8", "81")] = [p8]

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None, clock=clock)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _ctx(
            [
                _srv(
                    "LabPlex",
                    [
                        PlexLibraryInfo(id="5", title="Hybrid A", type="movie", locations=["/plex/lib5", "/plex/s5"], is_multi_root=True),
                        PlexLibraryInfo(id="8", title="Hybrid B", type="movie", locations=["/plex/lib8", "/plex/s8"], is_multi_root=True),
                    ],
                )
            ],
            roots=(str(mp_root),),
        )
    )
    try:
        plan = mgr.plan_event({"dest": str(mv_dir / "Dune (2021).mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan is not None
        mgr.execute_plan_on_fs_thread(plan)

        mgr.process_pending_once({"LabPlex": ep})
        # 先只移除库 5，库 8 仍活跃：不得提前 rmdir
        client.item_parts[("LabPlex", "5", "51")] = []
        mgr.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir()

        # 库 8 也移除后立即 rmdir
        client.item_parts[("LabPlex", "8", "81")] = []
        mgr.process_pending_once({"LabPlex": ep})
        assert not mv_dir.exists()
    finally:
        mgr.stop()


def test_removing_plex_server_unblocks_pending_cleanup(tmp_path: Path) -> None:
    """去掉一台已故障的 Plex 后，旧服务器的跟踪项自动裁掉，由剩余启用的 Plex 正常收尾。"""
    clock = _FakeClock()
    mp_root = tmp_path / "mp-movies"
    mp_root.mkdir()
    mv_dir = mp_root / "Arrival (2016)"

    client = _ScriptedPlexClient()
    pa = ActivePlexPart("10", "/plex-a/Arrival (2016)/Arrival (2016).mp4", "/plex-a/Arrival (2016)")
    pb = ActivePlexPart("20", "/plex-b/Arrival (2016)/Arrival (2016).mp4", "/plex-b/Arrival (2016)")
    client.section_parts[("PlexA", "5")] = [pa]
    client.section_parts[("PlexB", "5")] = [pb]
    client.item_parts[("PlexA", "5", "10")] = [pa]
    client.item_parts[("PlexB", "5", "20")] = [pb]

    ep_a = PlexServerEndpoint("PlexA", "http://127.0.0.1:32400", "tok")
    ep_b = PlexServerEndpoint("PlexB", "http://127.0.0.1:32401", "tok")
    srv_a = _srv("PlexA", [PlexLibraryInfo(id="5", title="H", type="movie", locations=["/plex-a", "/sa"], is_multi_root=True)])
    srv_b = _srv("PlexB", [PlexLibraryInfo(id="5", title="H", type="movie", locations=["/plex-b", "/sb"], is_multi_root=True)])

    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None, clock=clock)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(_ctx([srv_a, srv_b], roots=(str(mp_root),)))
    try:
        plan = mgr.plan_event({"dest": str(mv_dir / "Arrival (2016).mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan is not None
        mgr.execute_plan_on_fs_thread(plan)

        mgr.process_pending_once({"PlexA": ep_a, "PlexB": ep_b})
        # PlexA 移除，PlexB 故障不消失
        client.item_parts[("PlexA", "5", "10")] = []
        client.item_error["PlexB"] = PlexClientError("连不上")
        mgr.process_pending_once({"PlexA": ep_a, "PlexB": ep_b})
        assert mv_dir.is_dir()

        # 用户在 MoviePilot 中去掉 PlexB，仅保留 PlexA -> 立即收尾！
        mgr.update_context(_ctx([srv_a], roots=(str(mp_root),)))
        mgr.process_pending_once({"PlexA": ep_a})
        assert not mv_dir.exists()
        assert mgr.pending_dirs() == []
    finally:
        mgr.stop()


def test_24h_retention_persists_across_restart_and_waits_if_plex_unreadable(tmp_path: Path) -> None:
    """未找到或另有同名副本时留满 24 小时，重启后接着算；满 24 小时但 Plex 读不到媒体库时继续留着。"""
    clock = _FakeClock(start=10_000.0)
    mp_root = tmp_path / "mp-movies"
    mp_root.mkdir()
    mv_dir = mp_root / "Unmatched (2020)"
    persisted: list[dict[str, Any]] = []

    client = _ScriptedPlexClient()
    client.section_parts[("LabPlex", "5")] = []  # 混合库里查不到
    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    readable_ctx = _ctx(
        [_srv("LabPlex", [PlexLibraryInfo(id="5", title="H", type="movie", locations=["/a", "/b"], is_multi_root=True)])],
        roots=(str(mp_root),),
    )

    mgr1 = DeleteSyncManager(
        client=client,  # type: ignore[arg-type]
        save_pending=lambda p: (persisted.clear(), persisted.extend(p)),
        wake_worker=lambda: None,
        clock=clock,
    )
    mgr1.start(active=True)
    mgr1.update_context(readable_ctx)
    try:
        plan = mgr1.plan_event({"dest": str(mv_dir / "Unmatched (2020).mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan is not None
        mgr1.execute_plan_on_fs_thread(plan)

        # 一开始就没找到：不立刻 rmdir，且退出 2 秒快速轮询
        summary = mgr1.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir()
        assert summary.has_fast_watch is False
        assert persisted and persisted[0]["recreated_at"] == 10_000.0
    finally:
        mgr1.stop()

    # 过了 23 小时后重启，recreated_at 沿用 10_000.0
    clock.advance(23 * 3600.0)
    mgr2 = DeleteSyncManager(
        client=client,  # type: ignore[arg-type]
        save_pending=lambda p: (persisted.clear(), persisted.extend(p)),
        wake_worker=lambda: None,
        clock=clock,
    )
    mgr2.start(active=True)
    mgr2.update_context(readable_ctx)
    mgr2.load_pending(persisted)
    try:
        mgr2.process_pending_once({"LabPlex": ep}, include_slow=True)
        assert mv_dir.is_dir(), "未满 24 小时不应清理"

        # 满 24 小时，但启用的 Plex 读不到媒体库 -> 继续留着！
        clock.advance(3600.0)
        unreadable_ctx = _ctx(
            [_srv("LabPlex", [], synced_at=None, lib_error="连接超时")],
            roots=(str(mp_root),),
        )
        mgr2.update_context(unreadable_ctx)
        mgr2.process_pending_once({"LabPlex": ep}, include_slow=True)
        assert mv_dir.is_dir(), "满 24 小时仍有启用 Plex 读不到媒体库时必须继续留着"

        # Plex 恢复可读 -> 立即清理！
        mgr2.update_context(readable_ctx)
        mgr2.process_pending_once({"LabPlex": ep}, include_slow=True)
        assert not mv_dir.exists()
        assert persisted == []
    finally:
        mgr2.stop()


def test_hung_mount_during_cleanup_does_not_block_healthy_disk_recreation(tmp_path: Path, monkeypatch) -> None:
    """坏挂载点在后台清理时卡住，绝不阻塞独立补文件夹线程为好盘补回目录。"""
    clock = _FakeClock()
    bad_root = tmp_path / "hung-mount"
    good_root = tmp_path / "good-ssd"
    bad_root.mkdir()
    good_root.mkdir()
    bad_dir = bad_root / "Old Movie (2020)"
    good_dir = good_root / "Fresh Movie (2024)"

    client = _ScriptedPlexClient()
    p_bad = ActivePlexPart("1", "/plex/bad/Old Movie (2020)/Old.mp4", "/plex/bad/Old Movie (2020)")
    client.section_parts[("LabPlex", "5")] = [p_bad]
    client.item_parts[("LabPlex", "5", "1")] = []

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None, clock=clock)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _ctx(
            [_srv("LabPlex", [PlexLibraryInfo(id="5", title="H", type="movie", locations=["/plex/bad", "/plex/s"], is_multi_root=True)])],
            roots=(str(bad_root), str(good_root)),
        )
    )

    entered_rmdir = threading.Event()
    release_rmdir = threading.Event()
    real_rmdir = os.rmdir

    def slow_rmdir(path: str) -> None:
        if path == str(bad_dir):
            entered_rmdir.set()
            release_rmdir.wait(timeout=5.0)
        real_rmdir(path)

    monkeypatch.setattr(os, "rmdir", slow_rmdir)
    try:
        plan_bad = mgr.plan_event({"dest": str(bad_dir / "Old.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan_bad is not None
        mgr.execute_plan_on_fs_thread(plan_bad)

        bg = threading.Thread(target=lambda: mgr.process_pending_once({"LabPlex": ep}))
        bg.start()
        assert entered_rmdir.wait(timeout=2.0)

        # 后台线程正卡在坏挂载的 rmdir 上时，好盘经专属单线程补目录必须在毫秒级完成
        t0 = time.monotonic()
        plan_good = mgr.plan_event({"dest": str(good_dir / "Fresh.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan_good is not None
        assert mgr.fs_executor is not None
        assert mgr.fs_executor.submit(mgr.execute_plan_on_fs_thread, plan_good).result(timeout=1.0) is True
        assert (time.monotonic() - t0) < 0.3
        assert good_dir.is_dir()

        release_rmdir.set()
        bg.join(timeout=2.0)
    finally:
        release_rmdir.set()
        mgr.stop()


def test_two_seasons_gap_keeps_season1_and_recreates_both(tmp_path: Path) -> None:
    """两季连删时剧目录已删、第二个事件还没到前后台检查恰好运行：不移出第一季，随后两季一并补回。"""
    clock = _FakeClock()
    mp_root = tmp_path / "mp-tv"
    mp_root.mkdir()
    show_dir = mp_root / "Breaking Bad (2008)"
    s1_dir = show_dir / "Season 1"
    s2_dir = show_dir / "Season 2"

    client = _ScriptedPlexClient()
    p1 = ActivePlexPart("101", "/plex/tv-local/Breaking Bad (2008)/Season 1/S01E07.mp4", "/plex/tv-local/Breaking Bad (2008)/Season 1")
    p2 = ActivePlexPart("201", "/plex/tv-local/Breaking Bad (2008)/Season 2/S02E10.mp4", "/plex/tv-local/Breaking Bad (2008)/Season 2")
    client.section_parts[("LabPlex", "6")] = [p1, p2]
    client.item_parts[("LabPlex", "6", "101")] = [p1]
    client.item_parts[("LabPlex", "6", "201")] = [p2]

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None, clock=clock)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _ctx([_srv("LabPlex", [PlexLibraryInfo(id="6", title="Hybrid TV", type="show", locations=["/plex/tv-local", "/plex/strm"], is_multi_root=True)])], roots=(str(mp_root),))
    )
    try:
        plan1 = mgr.plan_event({"dest": str(s1_dir / "S01E07.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan1 is not None and mgr.execute_plan_on_fs_thread(plan1) is True
        shutil.rmtree(show_dir)

        mgr.process_pending_once({"LabPlex": ep})
        assert str(s1_dir) in mgr.pending_dirs()

        plan2 = mgr.plan_event({"dest": str(s2_dir / "S02E10.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan2 is not None and mgr.execute_plan_on_fs_thread(plan2) is True
        assert s1_dir.is_dir() and s2_dir.is_dir()

        mgr.process_pending_once({"LabPlex": ep})
        client.item_parts.clear()
        mgr.process_pending_once({"LabPlex": ep})
        assert not show_dir.exists()
        assert mgr.pending_dirs() == []
    finally:
        mgr.stop()


def test_offline_disk_untouched_slow_db_nonblocking_debounce_and_stop_flag(tmp_path: Path) -> None:
    """覆盖跨盘掉线不动空挂载点、2 秒防抖、慢写库不拖住补目录、以及停止标志阻止旧线程 rmdir。"""
    clock = _FakeClock()
    disk_a = tmp_path / "disk_a"
    disk_b = tmp_path / "disk_b"
    disk_a.mkdir()
    disk_b.mkdir()
    old_a = disk_a / "Show A (2020)" / "Season 1"
    del_b1 = disk_b / "Movie 1 (2020)"
    del_b2 = disk_b / "Movie 2 (2020)"

    db_entered = threading.Event()
    db_release = threading.Event()

    def slow_save(_payload: list[dict[str, Any]]) -> None:
        db_entered.set()
        db_release.wait(timeout=3.0)

    client = _ScriptedPlexClient()
    p_b1 = ActivePlexPart("1", "/plex/b/Movie 1 (2020)/M1.mp4", "/plex/b/Movie 1 (2020)")
    client.section_parts[("LabPlex", "5")] = [p_b1]
    client.item_parts[("LabPlex", "5", "1")] = []

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=slow_save, wake_worker=lambda: None, clock=clock)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _ctx([_srv("LabPlex", [PlexLibraryInfo(id="5", title="H", type="movie", locations=["/plex/b", "/plex/s"], is_multi_root=True)])], roots=(str(disk_a), str(disk_b)))
    )
    mgr.load_pending([{"mp_dir": str(old_a), "mp_root": str(disk_a), "created_dirs": [str(old_a), str(old_a.parent)], "recreated_at": 1.0}])

    try:
        # 1. 补 B 盘不动掉线的 A 盘空挂载点，且 2 秒内防抖未到期
        p1 = mgr.plan_event({"dest": str(del_b1 / "M1.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert p1 is not None and mgr.execute_plan_on_fs_thread(p1) is True
        assert list(disk_a.iterdir()) == []
        assert mgr.unlocated_debounce_remaining(2.0) > 0.0
        clock.advance(2.0)
        assert mgr.unlocated_debounce_remaining(2.0) == 0.0

        # 2. 慢写库卡住期间，新事件补目录不被阻塞
        flusher = threading.Thread(target=mgr.flush_pending)
        flusher.start()
        assert db_entered.wait(timeout=2.0)
        t0 = time.monotonic()
        p2 = mgr.plan_event({"dest": str(del_b2 / "M2.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert p2 is not None and mgr.execute_plan_on_fs_thread(p2) is True
        assert (time.monotonic() - t0) < 0.3
        db_release.set()
        flusher.join(timeout=2.0)

        # 3. 停止标志已置位时，绝不执行 rmdir
        mgr.process_pending_once({"LabPlex": ep}, should_stop=lambda: True)
        assert del_b1.is_dir()

        # 4. 正常运行且超过 2 分钟后，无新事件时不再高频轮询
        clock.advance(RETENTION_SECONDS / 2)
        summary = mgr.process_pending_once({"LabPlex": ep}, include_slow=True)
        assert not del_b1.exists()
        assert summary.has_fast_watch is False
    finally:
        db_release.set()
        mgr.stop()
