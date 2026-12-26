"""
整理历史删除保护核心逻辑单测。

覆盖：按末尾文件夹名匹配（含 NFC、大小写与 Windows 盘符路径）、同名两份一起删、最后一集未入库保护、
同服两个混合库、移除/换台/删库裁剪、扫描完成判定规则（找到刚发扫、发扫失败、Plex 停机恢复、
停用重启、未找到满 2 分钟且不在扫描、退避轮询）、大库索引定位、确定性并发 mkdir/rmdir、
2 秒防抖重置、状态页旧警告清除、坏挂载不拖住好盘与停止标志防旧线程删目录。
"""

from __future__ import annotations

import os
import shutil
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Optional

from app.plugins.cirvel.client import ActivePlexPart, PlexClientError, PlexServerEndpoint, fold_parts, path_parts
from app.plugins.cirvel.delete_sync import (
    SCAN_SETTLE_SECONDS,
    UNFOUND_SETTLE_SECONDS,
    CachedLibraryContext,
    DeleteSyncManager,
    _build_section_folder_index,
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
    """可控的 Plex 客户端测试桩，记录全库读次数、局部扫描路径、扫描状态与条目查询先后顺序。"""

    def __init__(self) -> None:
        self.section_parts: dict[tuple[str, str], list[ActivePlexPart]] = {}
        self.item_parts: dict[tuple[str, str, str], list[ActivePlexPart]] = {}
        self.section_error: dict[str, Exception] = {}
        self.item_error: dict[str, Exception] = {}
        self.refresh_error: dict[str, Exception] = {}
        self.scanning: dict[str, bool] = {}
        self.scanning_error: dict[str, Exception] = {}
        self.section_calls: list[tuple[str, str]] = []
        self.refresh_calls: list[tuple[str, str, str]] = []
        self.item_calls: list[tuple[str, str, str, tuple[str, ...]]] = []
        self.scan_status_calls: list[str] = []
        self.call_log: list[str] = []

    def fetch_section_active_parts(
        self,
        ep: PlexServerEndpoint,
        section_id: str,
        _section_type: str,
        *,
        page_size: int = 500,
    ) -> list[ActivePlexPart]:
        self.section_calls.append((ep.name, section_id))
        self.call_log.append(f"section:{ep.name}:{section_id}")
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
        self.call_log.append(f"items:{ep.name}:{section_id}")
        if ep.name in self.item_error:
            raise self.item_error[ep.name]
        return {
            rk: list(self.item_parts[(ep.name, section_id, rk)])
            for rk in rating_keys
            if (ep.name, section_id, rk) in self.item_parts
        }

    def refresh_section_path(self, ep: PlexServerEndpoint, section_id: str, plex_dir: str) -> None:
        self.refresh_calls.append((ep.name, section_id, plex_dir))
        self.call_log.append(f"refresh:{ep.name}:{section_id}")
        if ep.name in self.refresh_error:
            raise self.refresh_error[ep.name]

    def is_server_scanning(self, ep: PlexServerEndpoint) -> bool:
        self.scan_status_calls.append(ep.name)
        self.call_log.append(f"scan_status:{ep.name}")
        if ep.name in self.scanning_error:
            raise self.scanning_error[ep.name]
        return bool(self.scanning.get(ep.name, False))


def _ctx(
    servers: list[PlexServerStatus],
    *,
    roots: tuple[str, ...] = (),
    config_read_error: bool = False,
    dir_types: tuple[tuple[str, Any], ...] = (),
) -> CachedLibraryContext:
    return CachedLibraryContext(
        servers=tuple(servers),
        configured_local_roots=roots,
        config_read_error=config_read_error,
        directory_media_types=dir_types,
    )


def _srv(
    name: str,
    libraries: list[PlexLibraryInfo],
    *,
    host: str = "http://127.0.0.1:32400",
    synced_at: Optional[float] = 100.0,
    lib_error: Optional[str] = None,
) -> PlexServerStatus:
    return PlexServerStatus(
        name=name,
        host=host,
        kind="cirvel_integration",
        server_id=f"id-{name}",
        libraries=libraries,
        libraries_synced_at=synced_at,
        libraries_error=lib_error,
    )


def test_folder_matching_normalizes_unicode_nfc_and_case_and_skips_strm() -> None:
    def _lookup(part_file: str, *, section_type: str, locations: list[str], mp_dir: str) -> Optional[str]:
        local = [ActivePlexPart("1", part_file, part_file.rsplit("/", 1)[0])] if not part_file.lower().endswith(".strm") else []
        key_to_dirs, _ = _build_section_folder_index(local, section_type=section_type, locations=locations)
        folded_mp = fold_parts(path_parts(mp_dir))
        hits: set[str] = set()
        if section_type == "show" and len(folded_mp) >= 2:
            hits.update(key_to_dirs.get(folded_mp[-2:], ()))
        hits.update(key_to_dirs.get(folded_mp[-1:], ()))
        return sorted(hits)[0] if hits else None

    nfd_name = unicodedata.normalize("NFD", "ドラえもん (2020)")
    nfc_name = unicodedata.normalize("NFC", "ドラえもん (2020)")
    assert nfd_name != nfc_name

    # Unicode NFD/NFC 与大小写差异应命中
    assert (
        _lookup(
            f"/plex/tv/{nfd_name}/SEASON 1/ep01.mp4",
            section_type="show",
            locations=["/plex/tv", "/plex/tv-strm"],
            mp_dir=f"/mp/tv/{nfc_name}/season 1",
        )
        == f"/plex/tv/{nfd_name}/SEASON 1"
    )
    # 忽略 .strm，只认本地登记
    assert (
        _lookup(
            f"/plex/tv-strm/{nfc_name}/Season 1/ep01.strm",
            section_type="show",
            locations=["/plex/tv", "/plex/tv-strm"],
            mp_dir=f"/mp/tv/{nfc_name}/Season 1",
        )
        is None
    )
    # 不同剧的相同 Season 1 不会误中
    assert (
        _lookup(
            "/plex/tv/Other Show (2020)/Season 1/ep01.mp4",
            section_type="show",
            locations=["/plex/tv", "/plex/tv-strm"],
            mp_dir="/mp/tv/My Show (2020)/Season 1",
        )
        is None
    )
    # 电影原盘目录可穿透 BDMV/STREAM 匹配到电影文件夹
    assert (
        _lookup(
            "/plex/movies/Avatar (2009)/BDMV/STREAM/00000.m2ts",
            section_type="movie",
            locations=["/plex/movies", "/plex/movies-strm"],
            mp_dir="/mp/movies/avatar (2009)",
        )
        == "/plex/movies/Avatar (2009)"
    )
    # Windows Plex 盘符路径不得错误拼接前导斜杠
    assert (
        _lookup(
            "D:/Media/Movies/Matrix (1999)/Matrix (1999).mp4",
            section_type="movie",
            locations=["D:/Media/Movies", "D:/Media/STRM"],
            mp_dir="/mp/movies/Matrix (1999)",
        )
        == "D:/Media/Movies/Matrix (1999)"
    )
    assert (
        _lookup(
            "E:/Shows/Breaking Bad (2008)/Season 1/S01E01.mp4",
            section_type="show",
            locations=["E:/Shows", "E:/Shows-STRM"],
            mp_dir="/mp/tv/Breaking Bad (2008)/Season 1",
        )
        == "E:/Shows/Breaking Bad (2008)/Season 1"
    )


def test_legacy_history_without_storage_field_defaults_to_local_and_ignores_music_photo() -> None:
    client = _ScriptedPlexClient()
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None)  # type: ignore[arg-type]
    mgr.start(active=True)
    try:
        # 只有单目录影视库、多目录音乐库与多目录照片库：不补空文件夹，但删除成功仍发局部扫描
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
        plan_single = mgr.plan_event({"dest": "/mp/movies/A/A.mp4", "destination_status": "deleted"})
        assert plan_single is not None and plan_single.allow_recreate is False
        assert mgr.plan_event({"dest": "/mp/movies/A/A.mp4", "destination_status": "failed"}) is None

        # 读配置出错时按不确定照补
        mgr.update_context(_ctx([], config_read_error=True))
        plan_err = mgr.plan_event({"dest": "/mp/movies/A/A.mp4", "destination_status": "deleted"})
        assert plan_err is not None and plan_err.allow_recreate is True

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


def test_unfound_waits_settle_and_all_multi_root_servers_idle_across_restart(tmp_path: Path) -> None:
    """一开始未找到的空文件夹，需最后一次补回满 30 秒且所有多目录库读到且整台 Plex 不在扫描才清理。"""
    assert UNFOUND_SETTLE_SECONDS == 30.0
    clock = _FakeClock(start=10_000.0)
    mp_root = tmp_path / "mp-movies"
    mp_root.mkdir()
    mv_dir = mp_root / "Unmatched (2020)"
    persisted: list[dict[str, Any]] = []

    client = _ScriptedPlexClient()
    client.section_parts[("LabPlex", "5")] = []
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

        # 未满 30 秒：不删，且安排精确等到满 30 秒再检查，不提前查扫描状态
        summary = mgr1.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir()
        assert summary.next_poll_seconds == UNFOUND_SETTLE_SECONDS
        assert client.scan_status_calls == []
        assert persisted and persisted[0]["recreated_at"] == 10_000.0
    finally:
        mgr1.stop()

    # 过 20 秒重启：recreated_at 沿用 10_000.0，仍未满 30 秒
    clock.advance(20.0)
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
        summary_pre = mgr2.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir()
        assert summary_pre.next_poll_seconds == 10.0

        # 满 30 秒，但启用的 Plex 读不到媒体库 -> 留着
        clock.advance(10.0)
        unreadable_ctx = _ctx([_srv("LabPlex", [], synced_at=None, lib_error="连接超时")], roots=(str(mp_root),))
        mgr2.update_context(unreadable_ctx)
        s_unreadable = mgr2.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir()
        assert s_unreadable.needs_library_refresh is True

        # 媒体库恢复可读，但 Plex 正在扫描 -> 继续留着并退避轮询
        mgr2.update_context(readable_ctx)
        client.scanning["LabPlex"] = True
        s_scanning = mgr2.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir()
        assert s_scanning.next_poll_seconds == 5.0

        # Plex 扫完空闲 -> 立即清理
        client.scanning["LabPlex"] = False
        s_done = mgr2.process_pending_once({"LabPlex": ep})
        assert not mv_dir.exists()
        assert persisted == []
        assert s_done.next_poll_seconds is None
    finally:
        mgr2.stop()


def test_found_still_registered_requires_scan_sent_settle_idle_then_query(tmp_path: Path) -> None:
    """找到但扫描刚发出、未满 2 分钟、仍在扫描或发扫失败均不得删，扫完且之后查过一次才删。"""
    clock = _FakeClock(start=20_000.0)
    mp_root = tmp_path / "mp-movies"
    mp_root.mkdir()
    mv_dir = mp_root / "DupCopy (2022)"

    client = _ScriptedPlexClient()
    other_copy = ActivePlexPart("77", "/plex/disk2/DupCopy (2022)/DupCopy (2022).mp4", "/plex/disk2/DupCopy (2022)")
    client.section_parts[("LabPlex", "5")] = [other_copy]
    client.item_parts[("LabPlex", "5", "77")] = [other_copy]

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None, clock=clock)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _ctx([_srv("LabPlex", [PlexLibraryInfo(id="5", title="Hybrid", type="movie", locations=["/plex/disk1", "/plex/disk2", "/plex/strm"], is_multi_root=True)])], roots=(str(mp_root),))
    )
    try:
        plan = mgr.plan_event({"dest": str(mv_dir / "DupCopy (2022).mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan is not None
        mgr.execute_plan_on_fs_thread(plan)

        # 1. 发扫一直失败：哪怕过了 30 分钟也绝不能删
        client.refresh_error["LabPlex"] = PlexClientError("连接失败")
        mgr.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir()
        assert mgr.get_status().pending_cleanups[0].last_error is not None
        clock.advance(1800.0)
        s_fail = mgr.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir(), "局部扫描一直没发成，不得清理！"
        assert s_fail.next_poll_seconds is not None and s_fail.next_poll_seconds <= 60.0

        # 2. 恢复后发扫成功（此时距 recreated_at 已过 30 分钟，但距 scan_sent_at 刚 0 秒！）：绝不能删，且旧告警应清除
        client.refresh_error.clear()
        mgr.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir(), "扫描刚发出，绝不能按 recreated_at 立即删！"
        assert mgr.get_status().pending_cleanups[0].last_error is None

        # 3. 发扫后 119 秒，即使 Plex 空闲：未满 2 分钟不得删
        clock.advance(SCAN_SETTLE_SECONDS - 1.0)
        s_119 = mgr.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir()
        assert s_119.next_poll_seconds == 1.0

        # 4. 满 2 分钟，但 Plex 仍在扫描（例如另一库大扫描）：继续等、退避轮询、不得删
        clock.advance(1.0)
        client.scanning["LabPlex"] = True
        s_busy1 = mgr.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir(), "Plex 仍在扫描，不得删除！"
        assert s_busy1.next_poll_seconds == 5.0

        clock.advance(60.0)
        s_busy2 = mgr.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir()
        assert s_busy2.next_poll_seconds == 10.0

        clock.advance(1000.0)
        s_busy3 = mgr.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir()
        assert s_busy3.next_poll_seconds == 60.0

        # 5. Plex 扫完空闲，但条目查询本身出错：不得删，且重置 scan_sent_at 以便恢复后重发扫描
        client.scanning["LabPlex"] = False
        client.item_error["LabPlex"] = PlexClientError("临时断连")
        mgr.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir(), "扫完后的查询出错，不得清理！"

        # 6. 恢复后重新发扫 -> 刚重发 0 秒不得删 -> 再满 2 分钟 + 扫完 + 之后查询成功 -> 清理，且严格先查扫描状态再查条目
        client.item_error.clear()
        mgr.process_pending_once({"LabPlex": ep})
        assert mv_dir.is_dir()
        clock.advance(SCAN_SETTLE_SECONDS)
        client.call_log.clear()
        mgr.process_pending_once({"LabPlex": ep})
        assert not mv_dir.exists()
        assert client.call_log == ["scan_status:LabPlex", "items:LabPlex:5"]
    finally:
        mgr.stop()


def test_plex_outage_and_plugin_disable_recovery_never_delete_before_scan(tmp_path: Path) -> None:
    """阻断测试：Plex 停机很久后恢复、插件停用很久后重启，只要 Plex 仍有登记均先发扫再等确认。"""
    clock = _FakeClock(start=50_000.0)
    mp_root = tmp_path / "mp-movies"
    mp_root.mkdir()
    dir_outage = mp_root / "OutageMovie (2021)"
    dir_disable = mp_root / "DisableMovie (2021)"
    persisted: list[dict[str, Any]] = []

    client = _ScriptedPlexClient()
    p_out = ActivePlexPart("101", "/plex/local/OutageMovie (2021)/OutageMovie (2021).mp4", "/plex/local/OutageMovie (2021)")
    p_dis = ActivePlexPart("102", "/plex/local/DisableMovie (2021)/DisableMovie (2021).mp4", "/plex/local/DisableMovie (2021)")
    client.section_parts[("LabPlex", "5")] = [p_out, p_dis]
    client.item_parts[("LabPlex", "5", "101")] = [p_out]
    client.item_parts[("LabPlex", "5", "102")] = [p_dis]

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    readable_ctx = _ctx(
        [_srv("LabPlex", [PlexLibraryInfo(id="5", title="H", type="movie", locations=["/plex/local", "/plex/strm"], is_multi_root=True)])],
        roots=(str(mp_root),),
    )

    # A. Plex 停机时删片，停机超过 24 小时后恢复
    mgr1 = DeleteSyncManager(
        client=client,  # type: ignore[arg-type]
        save_pending=lambda p: (persisted.clear(), persisted.extend(p)),
        wake_worker=lambda: None,
        clock=clock,
    )
    mgr1.start(active=True)
    mgr1.update_context(readable_ctx)
    try:
        plan_o = mgr1.plan_event({"dest": str(dir_outage / "OutageMovie (2021).mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan_o is not None
        mgr1.execute_plan_on_fs_thread(plan_o)

        client.section_error["LabPlex"] = PlexClientError("Plex 停机中")
        mgr1.process_pending_once({"LabPlex": ep})
        clock.advance(26 * 3600.0)
        mgr1.process_pending_once({"LabPlex": ep})
        assert dir_outage.is_dir(), "Plex 停机期间绝不得删！"

        # Plex 恢复上线：首次定位找到并立刻发扫，但尚未确认消失前绝不因为停机超过 2 分钟/24 小时就秒删
        client.section_error.clear()
        mgr1.process_pending_once({"LabPlex": ep})
        assert ("LabPlex", "5", "/plex/local/OutageMovie (2021)") in client.refresh_calls
        assert dir_outage.is_dir(), "刚恢复发出局部扫描，未确认消失前必须保留！"

        # Plex 扫描完成、本地登记消失 -> 立刻清理
        client.item_parts[("LabPlex", "5", "101")] = []
        mgr1.process_pending_once({"LabPlex": ep})
        assert not dir_outage.exists()

        # B. 补回 DisableMovie 后插件停用超过 24 小时，重启恢复
        plan_d = mgr1.plan_event({"dest": str(dir_disable / "DisableMovie (2021).mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan_d is not None
        mgr1.execute_plan_on_fs_thread(plan_d)
        mgr1.flush_pending()
    finally:
        mgr1.stop()

    clock.advance(25 * 3600.0)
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
        # 重启后首次运行：在 Plex 里找到了登记 -> 必须发局部扫描并等待，绝不能直接删！
        mgr2.process_pending_once({"LabPlex": ep})
        assert ("LabPlex", "5", "/plex/local/DisableMovie (2021)") in client.refresh_calls
        assert dir_disable.is_dir(), "插件停用重启后本地登记仍在，刚发扫不得删！"

        # Plex 扫完移除本地登记 -> 立即清理
        client.item_parts[("LabPlex", "5", "102")] = []
        mgr2.process_pending_once({"LabPlex": ep})
        assert not dir_disable.exists()
    finally:
        mgr2.stop()


def test_concurrent_season2_mkdir_recovers_when_background_rmdir_deletes_show_dir(tmp_path: Path, monkeypatch) -> None:
    """后台删完第一季正要删剧目录时前台补第二季，不丢第二季且不误删剧目录。"""
    clock = _FakeClock()
    mp_root = tmp_path / "mp-tv"
    mp_root.mkdir()
    show_dir = mp_root / "Andor (2022)"
    s1_dir = show_dir / "Season 1"
    s2_dir = show_dir / "Season 2"

    client = _ScriptedPlexClient()
    p1 = ActivePlexPart("11", "/plex/tv/Andor (2022)/Season 1/S01E01.mp4", "/plex/tv/Andor (2022)/Season 1")
    client.section_parts[("LabPlex", "6")] = [p1]
    client.item_parts[("LabPlex", "6", "11")] = []

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None, clock=clock)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _ctx([_srv("LabPlex", [PlexLibraryInfo(id="6", title="TV", type="show", locations=["/plex/tv", "/plex/s"], is_multi_root=True)])], roots=(str(mp_root),))
    )

    real_rmdir = os.rmdir
    real_mkdir = os.mkdir
    rmdir_before_show = threading.Event()
    mkdir_scanned_missing = threading.Event()
    show_removed = threading.Event()
    injected_race = {"done": False}

    def synced_rmdir(path: str) -> None:
        if path == str(show_dir) and not injected_race["done"]:
            # 1. 后台刚删完 Season 1，正准备删剧目录时先让前台进场计算 missing=[Season 2]
            rmdir_before_show.set()
            assert mkdir_scanned_missing.wait(timeout=3.0)
            real_rmdir(path)
            injected_race["done"] = True
            show_removed.set()
            return
        real_rmdir(path)

    def synced_mkdir(path: str) -> None:
        if path == str(s2_dir) and not show_removed.is_set():
            # 2. 前台已经确认剧目录存在、正要 mkdir(Season 2) 时，放行后台先删剧目录 -> 必触发 FileNotFoundError
            mkdir_scanned_missing.set()
            assert show_removed.wait(timeout=3.0)
        real_mkdir(path)

    monkeypatch.setattr(os, "rmdir", synced_rmdir)
    monkeypatch.setattr(os, "mkdir", synced_mkdir)
    try:
        plan1 = mgr.plan_event({"dest": str(s1_dir / "S01E01.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan1 is not None and mgr.execute_plan_on_fs_thread(plan1) is True

        bg = threading.Thread(target=lambda: mgr.process_pending_once({"LabPlex": ep}))
        bg.start()
        assert rmdir_before_show.wait(timeout=3.0)

        plan2 = mgr.plan_event({"dest": str(s2_dir / "S02E01.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan2 is not None
        ok = mgr.execute_plan_on_fs_thread(plan2)
        bg.join(timeout=3.0)

        assert injected_race["done"] is True
        assert ok is True
        assert s2_dir.is_dir(), "并发删剧目录后，Season 2 必须重试重算缺失层并真实补回！"
        assert str(s2_dir) in mgr.pending_dirs()
    finally:
        mkdir_scanned_missing.set()
        show_removed.set()
        mgr.stop()


def test_rmdir_rechecks_generation_before_removing_parent_dir(tmp_path: Path, monkeypatch) -> None:
    """后台删完内层季目录后若同条目被重新补回（generation 递增），删外层剧目录前必须中止。"""
    clock = _FakeClock()
    mp_root = tmp_path / "mp-tv"
    mp_root.mkdir()
    show_dir = mp_root / "Severance (2022)"
    s1_dir = show_dir / "Season 1"

    client = _ScriptedPlexClient()
    p1 = ActivePlexPart("21", "/plex/tv/Severance (2022)/Season 1/S01E01.mp4", "/plex/tv/Severance (2022)/Season 1")
    client.section_parts[("LabPlex", "6")] = [p1]
    client.item_parts[("LabPlex", "6", "21")] = []

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None, clock=clock)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _ctx([_srv("LabPlex", [PlexLibraryInfo(id="6", title="TV", type="show", locations=["/plex/tv", "/plex/s"], is_multi_root=True)])], roots=(str(mp_root),))
    )

    s1_removed = threading.Event()
    allow_continue = threading.Event()
    real_rmdir = os.rmdir
    removed_paths: list[str] = []

    def hooked_rmdir(path: str) -> None:
        removed_paths.append(path)
        real_rmdir(path)
        if path == str(s1_dir):
            s1_removed.set()
            assert allow_continue.wait(timeout=3.0)

    monkeypatch.setattr(os, "rmdir", hooked_rmdir)
    try:
        plan1 = mgr.plan_event({"dest": str(s1_dir / "S01E01.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan1 is not None and mgr.execute_plan_on_fs_thread(plan1) is True

        bg = threading.Thread(target=lambda: mgr.process_pending_once({"LabPlex": ep}))
        bg.start()
        assert s1_removed.wait(timeout=3.0)

        # 前台重新补回 Season 1 -> generation 递增
        assert mgr.execute_plan_on_fs_thread(plan1) is True
        allow_continue.set()
        bg.join(timeout=3.0)

        assert str(show_dir) not in removed_paths, "generation 已递增，后台不得再对剧目录调用 os.rmdir！"
        assert s1_dir.is_dir()
        assert str(s1_dir) in mgr.pending_dirs()
    finally:
        allow_continue.set()
        mgr.stop()


def test_host_change_deleted_library_pruning_windows_index_and_second_batch_debounce(tmp_path: Path) -> None:
    """覆盖同名换台重定位、删多目录库裁剪跟踪、Windows 盘符索引命中以及第二批删除重新获得 2 秒防抖。"""
    clock = _FakeClock(start=1000.0)
    mp_root = tmp_path / "mp-movies"
    mp_root.mkdir()
    mv1 = mp_root / "Matrix (1999)"
    mv2 = mp_root / "Tenet (2020)"

    client = _ScriptedPlexClient()
    p_win = ActivePlexPart("1", "D:/Media/Local/Matrix (1999)/Matrix (1999).mp4", "D:/Media/Local/Matrix (1999)")
    p_sec8 = ActivePlexPart("2", "D:/Media/Other/Matrix (1999)/Matrix (1999).mp4", "D:/Media/Other/Matrix (1999)")
    client.section_parts[("LabPlex", "5")] = [p_win]
    client.section_parts[("LabPlex", "8")] = [p_sec8]
    client.item_parts[("LabPlex", "5", "1")] = [p_win]
    client.item_parts[("LabPlex", "8", "2")] = [p_sec8]

    ep1 = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    ep2 = PlexServerEndpoint("LabPlex", "http://10.0.0.2:32400", "tok")
    lib5 = PlexLibraryInfo(id="5", title="M1", type="movie", locations=["D:/Media/Local", "D:/Media/STRM"], is_multi_root=True)
    lib8 = PlexLibraryInfo(id="8", title="M2", type="movie", locations=["D:/Media/Other", "D:/Media/STRM2"], is_multi_root=True)

    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None, clock=clock)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(_ctx([_srv("LabPlex", [lib5, lib8], host=ep1.host)], roots=(str(mp_root),)))
    try:
        # 1. Windows 盘符路径经索引定位命中，触发局部扫描且不加错前导斜杠
        p1 = mgr.plan_event({"dest": str(mv1 / "Matrix (1999).mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert p1 is not None and mgr.execute_plan_on_fs_thread(p1) is True
        clock.advance(2.0)
        mgr.process_pending_once({"LabPlex": ep1})
        assert ("LabPlex", "5", "D:/Media/Local/Matrix (1999)") in client.refresh_calls
        assert ("LabPlex", "8", "D:/Media/Other/Matrix (1999)") in client.refresh_calls

        # 2. 第一批定位取走后，第二批新事件必须重新获得完整的 2 秒防抖合并窗口
        p2 = mgr.plan_event({"dest": str(mv2 / "Tenet (2020).mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert p2 is not None and mgr.execute_plan_on_fs_thread(p2) is True
        assert mgr.unlocated_debounce_remaining(2.0) == 2.0

        # 3. 待办期间 Plex 删除了库 8，且库 5 已确认消失 -> 自动裁掉库 8 跟踪并收尾 mv1
        client.item_parts[("LabPlex", "5", "1")] = []
        mgr.update_context(_ctx([_srv("LabPlex", [lib5], host=ep1.host)], roots=(str(mp_root),)))
        mgr.process_pending_once({"LabPlex": ep1})
        assert not mv1.exists()

        # 4. 同名服务器换了新地址 host -> 清掉旧定位结果，下轮重新扫新服务器
        client.section_calls.clear()
        p_new = ActivePlexPart("9", "/new-plex/Tenet (2020)/Tenet (2020).mp4", "/new-plex/Tenet (2020)")
        client.section_parts[("LabPlex", "5")] = [p_new]
        client.item_parts[("LabPlex", "5", "9")] = []
        lib5_new = PlexLibraryInfo(id="5", title="M1", type="movie", locations=["/new-plex", "/new-strm"], is_multi_root=True)
        mgr.update_context(_ctx([_srv("LabPlex", [lib5_new], host=ep2.host)], roots=(str(mp_root),)))
        mgr.process_pending_once({"LabPlex": ep2})
        assert ("LabPlex", "5") in client.section_calls
        assert ("LabPlex", "5", "/new-plex/Tenet (2020)") in client.refresh_calls
        assert not mv2.exists()
    finally:
        mgr.stop()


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

        # 4. 正常运行清理已消失的 del_b1，剩余未找到项按剩余等待时间安排下轮唤醒
        summary = mgr.process_pending_once({"LabPlex": ep})
        assert not del_b1.exists()
        assert summary.next_poll_seconds is not None and summary.next_poll_seconds > 0.0
    finally:
        db_release.set()
        mgr.stop()


def test_single_episode_and_single_root_always_trigger_local_scan_without_recreating_folder(tmp_path: Path) -> None:
    """只要删除成功就发局部扫描：单目录库与单集（文件夹仍在磁盘）均不补文件夹，但立即发送局部扫描。"""
    clock = _FakeClock(start=30_000.0)
    mp_movies = tmp_path / "mp-movies"
    mp_tv = tmp_path / "mp-tv"
    mp_movies.mkdir()
    season_dir = mp_tv / "Succession (2018)" / "Season 1"
    season_dir.mkdir(parents=True)
    # 删掉 E01，E02 还在季目录里 -> 文件夹并未消失
    (season_dir / "Succession - S01E02.mp4").write_bytes(b"ep2")
    mv_dir = mp_movies / "SingleRootMovie (2023)"

    client = _ScriptedPlexClient()
    p_mv = ActivePlexPart("10", "/plex/m/SingleRootMovie (2023)/SingleRootMovie (2023).mp4", "/plex/m/SingleRootMovie (2023)")
    p_ep = ActivePlexPart("20", "/plex/tv/Succession (2018)/Season 1/Succession - S01E01.mp4", "/plex/tv/Succession (2018)/Season 1")
    client.section_parts[("LabPlex", "1")] = [p_mv]
    client.section_parts[("LabPlex", "2")] = [p_ep]

    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    persisted: list[dict[str, Any]] = []
    mgr = DeleteSyncManager(
        client=client,  # type: ignore[arg-type]
        save_pending=lambda p: (persisted.clear(), persisted.extend(p)),
        wake_worker=lambda: None,
        clock=clock,
    )
    mgr.start(active=True)
    mgr.update_context(
        _ctx(
            [
                _srv(
                    "LabPlex",
                    [
                        PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/plex/m"], is_multi_root=False),
                        PlexLibraryInfo(id="2", title="TV", type="show", locations=["/plex/tv"], is_multi_root=False),
                    ],
                )
            ],
            roots=(str(mp_movies), str(mp_tv)),
        )
    )
    try:
        # 1. 单目录库删电影：不补空文件夹，但发局部扫描且不写入持久化待清理目录
        plan_mv = mgr.plan_event({"dest": str(mv_dir / "SingleRootMovie (2023).mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan_mv is not None and plan_mv.allow_recreate is False
        assert mgr.execute_plan_on_fs_thread(plan_mv) is True
        assert not mv_dir.exists()
        assert mgr.pending_dirs() == []
        assert mgr.has_pending() is True

        # 2. 删单集（文件夹仍存在）：不补目录，发局部扫描
        plan_ep = mgr.plan_event({"dest": str(season_dir / "Succession - S01E01.mp4"), "dest_storage": "local", "destination_status": "deleted"})
        assert plan_ep is not None and mgr.execute_plan_on_fs_thread(plan_ep) is True
        assert mgr.pending_dirs() == []

        summary = mgr.process_pending_once({"LabPlex": ep})
        assert ("LabPlex", "1", "/plex/m/SingleRootMovie (2023)") in client.refresh_calls
        assert ("LabPlex", "2", "/plex/tv/Succession (2018)/Season 1") in client.refresh_calls
        assert client.item_calls == [] and client.scan_status_calls == []
        assert mgr.has_pending() is False
        assert summary.next_poll_seconds is None
        assert persisted == []
    finally:
        mgr.stop()


def test_movie_delete_only_scans_movie_libs_and_show_delete_only_scans_show_libs(tmp_path: Path) -> None:
    """删电影只查电影库、删剧集只查剧集库，无法判断类型时查两类库。"""
    clock = _FakeClock()
    mp_movies = tmp_path / "mp-movies"
    mp_tv = tmp_path / "mp-tv"
    mp_anime = tmp_path / "mp-anime"
    mp_untyped = tmp_path / "mp-untyped"
    for d in (mp_movies, mp_tv, mp_anime, mp_untyped):
        d.mkdir()

    client = _ScriptedPlexClient()
    client.section_parts[("LabPlex", "5")] = [
        ActivePlexPart("1", "/plex/m/Oppenheimer (2023)/Oppenheimer (2023).mp4", "/plex/m/Oppenheimer (2023)")
    ]
    client.section_parts[("LabPlex", "6")] = [
        ActivePlexPart("2", "/plex/tv/Shogun (2024)/Season 1/S01E01.mp4", "/plex/tv/Shogun (2024)/Season 1"),
        ActivePlexPart("3", "/plex/tv/FlatAnime/01.mp4", "/plex/tv/FlatAnime"),
        ActivePlexPart("4", "/plex/tv/FlatShow/01.mp4", "/plex/tv/FlatShow"),
    ]
    ep = PlexServerEndpoint("LabPlex", "http://127.0.0.1:32400", "tok")
    mgr = DeleteSyncManager(client=client, save_pending=lambda _: None, wake_worker=lambda: None, clock=clock)  # type: ignore[arg-type]
    mgr.start(active=True)
    mgr.update_context(
        _ctx(
            [
                _srv(
                    "LabPlex",
                    [
                        PlexLibraryInfo(id="5", title="Movies", type="movie", locations=["/plex/m"], is_multi_root=False),
                        PlexLibraryInfo(id="6", title="TV", type="show", locations=["/plex/tv"], is_multi_root=False),
                    ],
                )
            ],
            roots=(str(mp_movies), str(mp_tv), str(mp_anime), str(mp_untyped)),
            dir_types=((str(mp_movies), "movie"), (str(mp_anime), "show")),
        )
    )
    try:
        # 1. 删电影 -> 只读电影库 5，绝不读剧集库 6
        p_mv = mgr.plan_event({"dest": str(mp_movies / "Oppenheimer (2023)" / "Oppenheimer (2023).mp4"), "destination_status": "deleted"})
        assert p_mv is not None and p_mv.media_kind == "movie"
        mgr.execute_plan_on_fs_thread(p_mv)
        mgr.process_pending_once({"LabPlex": ep})
        assert client.section_calls == [("LabPlex", "5")]
        assert client.refresh_calls == [("LabPlex", "5", "/plex/m/Oppenheimer (2023)")]

        # 2. 删剧集（未配 media_type，按 Season 识别）-> 只读剧集库 6，绝不读电影库 5
        client.section_calls.clear()
        client.refresh_calls.clear()
        p_tv = mgr.plan_event({"dest": str(mp_tv / "Shogun (2024)" / "Season 1" / "S01E01.mp4"), "destination_status": "deleted"})
        assert p_tv is not None and p_tv.media_kind == "show"
        mgr.execute_plan_on_fs_thread(p_tv)
        mgr.process_pending_once({"LabPlex": ep})
        assert client.section_calls == [("LabPlex", "6")]
        assert client.refresh_calls == [("LabPlex", "6", "/plex/tv/Shogun (2024)/Season 1")]

        # 3. 无 Season / SxxExx 命名但在目录配置为剧集（mp-anime）-> 只读剧集库 6
        client.section_calls.clear()
        client.refresh_calls.clear()
        p_an = mgr.plan_event({"dest": str(mp_anime / "FlatAnime" / "01.mp4"), "destination_status": "deleted"})
        assert p_an is not None and p_an.media_kind == "show"
        mgr.execute_plan_on_fs_thread(p_an)
        mgr.process_pending_once({"LabPlex": ep})
        assert client.section_calls == [("LabPlex", "6")]
        assert client.refresh_calls == [("LabPlex", "6", "/plex/tv/FlatAnime")]

        # 4. 既未配目录类型也无季集命名（mp-untyped）-> media_kind 为 None，两类库都查并命中无季剧集
        client.section_calls.clear()
        client.refresh_calls.clear()
        p_unk = mgr.plan_event({"dest": str(mp_untyped / "FlatShow" / "01.mp4"), "destination_status": "deleted"})
        assert p_unk is not None and p_unk.media_kind is None
        mgr.execute_plan_on_fs_thread(p_unk)
        mgr.process_pending_once({"LabPlex": ep})
        assert set(client.section_calls) == {("LabPlex", "5"), ("LabPlex", "6")}
        assert client.refresh_calls == [("LabPlex", "6", "/plex/tv/FlatShow")]
    finally:
        mgr.stop()
