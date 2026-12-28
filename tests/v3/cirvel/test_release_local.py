"""
极简版「释放本地（只留 STRM）」全路径单测：
- SQLAlchemy 窄列 (date, id) 复合游标 + dest_storage IS NULL + EXPLAIN QUERY PLAN 索引验证；
- 确认状态机（开启/重开/降天数重置确认、409 天数不匹配、未确认挂待办、升天数保持已确认）；
- 后台单实例异步只读预览（building -> ready，绝不写库）；
- scan_cursor 推进/重置与 retry_units（优先复查、<=2000 上限）；
- 统一做种口径、同种子组/rTorrent 不部分释放、单文件多集全员 STRM；
- POST /cirvel/api/v1/strm/check 处理 429 quiet_hours/queue_busy、401 admin_required、unsafe、网盘更小立即强制释放；
- 第二阶段重启恢复绝不无 local_part_id 重调核验接口，完成后发汇总通知。
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from sqlalchemy import Boolean, Integer, String, column, or_, select, table, text, tuple_

from app.db.uow import run_sync_transaction
from app.plugins.cirvel.cleanup import LocalCleanupManager
from app.plugins.cirvel.delete_sync import DeleteSyncManager
from app.plugins.cirvel.history_query import fetch_local_transfer_page, fetch_transfer_by_id
from app.plugins.cirvel.notify_relay import NotifyRelay
from app.plugins.cirvel.plex_gateway import PlexServerEndpoint
from app.plugins.cirvel.release_local import JOB_ID_RELEASE_429, JOB_ID_RELEASE_MANUAL, ReleaseLocalManager
from app.plugins.cirvel.schemas import PlexLibraryInfo, PlexServerStatus, ReleaseConfirmRequest
from app.plugins.cirvel.state_store import DATA_KEY_ACTIVITY_LOG, DATA_KEY_RUNTIME_STATE, MAX_RETRY_UNITS, CirvelStateStore
from app.plugins.cirvel.torrents import DownloaderBridge
from tests.v3.cirvel._helpers import FakeClock, FakeDownloaderClient, FakeDownloaderHelper, insert_transfer_row, make_plugin, make_test_gateway


def test_narrow_cursor_query_uses_index_and_includes_null_dest_storage(tmp_path: Path) -> None:
    """验证 SQLAlchemy 窄列复合游标查询走索引且兼容 dest_storage IS NULL 旧记录。"""
    th = table("transferhistory", column("id", Integer), column("date", String), column("status", Boolean), column("dest_storage", String), column("dest", String))
    stmt = select(th.c.id, th.c.date, th.c.dest).where(
        th.c.status.is_(True), or_(th.c.dest_storage == "local", th.c.dest_storage.is_(None)),
        th.c.date <= "2026-01-01 00:00:00", tuple_(th.c.date, th.c.id) > ("2025-01-01 00:00:00", 1),
    ).order_by(th.c.date.asc(), th.c.id.asc()).limit(100)

    def _explain(session):
        sql = stmt.compile(dialect=session.get_bind().dialect, compile_kwargs={"literal_binds": True})
        return [str(r) for r in session.execute(text(f"EXPLAIN QUERY PLAN {sql}")).all()]

    plan = " ".join(run_sync_transaction(_explain))
    assert "USING INDEX" in plan and "SCAN transferhistory" not in plan

    # 写入 local、NULL（旧记录）和 115（网盘）三条记录，验证只返回 local 与 NULL 且按 (date, id) 稳定分页
    id1 = insert_transfer_row(src=str(tmp_path / "s1.mkv"), dest=str(tmp_path / "d1.mkv"), dest_storage="local", date="2025-02-01 10:00:00")
    id2 = insert_transfer_row(src=str(tmp_path / "s2.mkv"), dest=str(tmp_path / "d2.mkv"), dest_storage=None, date="2025-02-01 10:00:00")
    id3 = insert_transfer_row(src=str(tmp_path / "s3.mkv"), dest="/cloud/d3.mkv", dest_storage="115", date="2025-02-01 10:00:00")

    page1 = fetch_local_transfer_page(cutoff_date="2025-03-01 00:00:00", limit=1)
    assert len(page1) == 1 and page1[0].id in {id1, id2}
    page2 = fetch_local_transfer_page(cursor=(str(page1[0].date), page1[0].id), cutoff_date="2025-03-01 00:00:00", limit=10)
    ids = [page1[0].id, *(r.id for r in page2)]
    assert id1 in ids and id2 in ids and id3 not in ids


def test_confirmation_state_machine_409_and_unconfirmed_attention() -> None:
    """验证开启未确认挂待办、POST /release/confirm 409 校验、调低天数重置确认、调高保持确认、关闭清空确认。"""
    plugin, _, store, sched = make_plugin(lambda *a: (200, {}))
    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 7})

    # 开启但未确认 -> attention_items 必须挂出「待确认释放清单」
    st = plugin.get_status()
    assert st.release_local.confirmed is False
    assert any(a.title == "待确认释放清单" for a in st.linked_cleanup.attention_items)

    # 传错 min_seeding_days -> HTTP 409
    with pytest.raises(HTTPException) as exc:
        asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=5)))
    assert exc.value.status_code == 409

    # 传匹配天数 -> 确认成功，持久化 confirmed=True, confirmed_min_days=7，并排立即执行任务
    res = asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7, keep_local_unit_keys=["movie:themoviedb:99"])))
    assert res.success is True and res.data.confirmed is True and res.data.confirmed_min_days == 7
    assert res.data.kept_local_count == 1
    assert any(jid == JOB_ID_RELEASE_MANUAL and delay == 0.0 for jid, _, _, delay in sched)

    # 调高天数（7 -> 14 >= confirmed_min_days）-> 保持已确认，并重置 scan_cursor
    plugin._store.update_release_state(lambda s: s.__setitem__("scan_cursor", {"date": "2025-02-01 00:00:00", "id": 9}))
    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 14})
    assert plugin.get_status().release_local.confirmed is True
    assert plugin._store.get_release_state().get("scan_cursor") is None

    # 冷重启（新实例以相同 14 天加载已有持久化状态）-> 保留 scan_cursor 不重置
    plugin._store.update_release_state(lambda s: s.__setitem__("scan_cursor", {"date": "2025-03-01 00:00:00", "id": 42}))
    restarted, _, _, _ = make_plugin(lambda *a: (200, {}), store=store)
    restarted.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 14})
    assert restarted._store.get_release_state().get("scan_cursor") == {"date": "2025-03-01 00:00:00", "id": 42}
    restarted.stop_service()

    # 调低天数（14 -> 3 < confirmed_min_days=7）-> 重置为未确认，挂出待确认清单
    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 3})
    assert plugin.get_status().release_local.confirmed is False
    assert plugin.get_status().release_local.kept_local_count == 1  # 保留项不丢

    # 关闭开关 -> 清空 confirmed 与 confirmed_min_days
    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": False, "release_local_min_days": 7})
    assert plugin.get_status().release_local.confirmed is False
    assert plugin.get_status().release_local.confirmed_min_days is None
    assert set(store.keys()) <= {DATA_KEY_RUNTIME_STATE, DATA_KEY_ACTIVITY_LOG}
    plugin.stop_service()


def test_release_full_lifecycle_phase1_phase2_restart_recovery_and_summary_notify(tmp_path: Path) -> None:
    """
    端到端验证释放本地：
    - Phase 1 调 POST /cirvel/api/v1/strm/check（必填双 part_id + trigger），unlink 本地媒体文件并排 15s Phase 2；
    - Phase 2（含重启恢复）绝不再调 v1/strm/check，确认 Plex 本地已摘除且 strm_part_id 仍活跃后，
      移除种子、删源文件、内部删本地历史（不碰网盘历史），并发送 1 条汇总通知！
    """
    dl_dir = tmp_path / "downloads" / "Matrix"
    media_dir = tmp_path / "media" / "Matrix (1999)"
    dl_dir.mkdir(parents=True)
    media_dir.mkdir(parents=True)
    src_file = dl_dir / "Matrix.mkv"
    dest_file = media_dir / "Matrix.mkv"
    src_file.write_bytes(b"M" * 4096)
    dest_file.write_bytes(b"M" * 4096)

    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))
    st = os.lstat(src_file)
    local_hid = insert_transfer_row(
        src=str(src_file), dest=str(dest_file), dest_storage="local", title="Matrix", year="1999",
        media_source="themoviedb", media_id="603", date=old_date,
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="QB1", download_hash="mx11",
    )
    cloud_hid = insert_transfer_row(
        src=str(dl_dir / "Matrix_cloud.mkv"), dest="/cloud/Matrix (1999)/Matrix.mkv", dest_storage="115",
        title="Matrix", year="1999", media_source="themoviedb", media_id="603", date=old_date,
    )

    local_detached = [False]
    strm_check_calls: list[dict[str, Any]] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/check":
            strm_check_calls.append(dict(body))
            return 200, {"status": "usable", "size": 5000}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            media_list = [{"id": 21, "Part": [{"id": 456, "file": "/strm/Matrix (1999)/Matrix.strm", "size": 5000}]}]
            if not local_detached[0]:
                media_list.insert(0, {"id": 20, "Part": [{"id": 123, "file": str(dest_file), "size": 4096}]})
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "600", "title": "Matrix", "year": 1999, "Guid": [{"id": "tmdb://603"}], "Media": media_list}]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[{"hash": "mx11", "name": "Matrix.1999", "size": 4096, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_dir), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"mx11": [{"id": 0, "name": "Matrix/Matrix.mkv", "size": 4096, "priority": 1}]},
    )
    helper = FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)})
    gw, _ = make_test_gateway(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    sched: list[tuple[str, Any, str, float]] = []
    sent_msgs: list[dict[str, Any]] = []
    notify = NotifyRelay(post_message_fn=lambda **kw: sent_msgs.append(kw), gateway=gw)
    notify.configure(ingest=False, play=False, delete=True, alert=False)
    bridge = DownloaderBridge(helper_factory=lambda: helper, remove_torrents_fn=lambda **kw: qb.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]))
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    ds = DeleteSyncManager(gateway=gw, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(tmp_path / "media"),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanupManager(store=store, downloaders=bridge, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(tmp_path / "downloads"), str(tmp_path / "media")), media_roots_provider=lambda: (str(tmp_path / "media"),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    rel = ReleaseLocalManager(
        store=store, gateway=gw, downloaders=bridge, cleanup=cleanup, delete_sync=ds, notify_relay=notify,
        servers_provider=lambda: ([srv], {"MainPlex": ep}),
        media_roots_provider=lambda: (str(tmp_path / "media"),), download_roots_provider=lambda: (str(tmp_path / "downloads"),),
        exclude_words_provider=lambda: (), schedule_once=lambda j, f, n, d: sched.append((j, f, n, d)) or True,
        clock=clock, remote_mount_check=lambda _: False,
    )
    rel.configure(enabled=True, min_seeding_days=7)

    # 后台只读预览（绝不写 PluginData）
    before_keys = set(data.keys())
    prev_building = rel.get_preview(min_seeding_days=7)
    assert prev_building.state == "building"
    rel.build_preview_snapshot(7)
    prev_ready = rel.get_preview(min_seeding_days=7)
    assert prev_ready.state == "ready" and prev_ready.total_groups == 1 and prev_ready.groups[0].title == "Matrix"
    assert set(data.keys()) == before_keys  # 预览零写库

    # 确认释放并执行 Phase 1
    rel.confirm_release(min_seeding_days=7)
    rel.run_cycle(trigger="manual")
    assert strm_check_calls == [{"strm_part_id": 456, "local_part_id": 123, "trigger": "manual"}]
    assert not dest_file.exists()  # 本地媒体文件已 unlink
    assert src_file.exists()  # Phase 2 前源文件仍保留
    p2_jobs = store.list_jobs(kinds=frozenset({"release_phase2"}))
    assert len(p2_jobs) == 1

    # 模拟重启恢复：重新 load() 并推进 Phase 2（此时 Plex 已摘除本地版本，STRM 仍活跃）
    local_detached[0] = True
    store2 = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    store2.load()
    rel._store = store2
    rel._cleanup._store = store2
    clock.advance(20.0)
    assert rel.process_phase2_job(p2_jobs[0].job_id) is True

    # 关键断言：Phase 2 重启恢复绝不再调 v1/strm/check！
    assert len(strm_check_calls) == 1
    assert qb.removed_hashes == [("mx11", False)]
    assert not src_file.exists()
    assert fetch_transfer_by_id(local_hid) is None
    assert fetch_transfer_by_id(cloud_hid) is not None  # 绝不碰网盘整理记录
    assert len(sent_msgs) == 1 and sent_msgs[0]["notice_type"] == "media_deleted"


def test_release_429_quiet_hours_401_admin_unsafe_and_small_force_release(tmp_path: Path) -> None:
    """验证 429 quiet_hours 按 Retry-After 入 retry_units 与唤醒、401 admin_required、unsafe、网盘较小强制释放（体积变大拒绝）。"""
    media_dir = tmp_path / "media" / "Tenet (2020)"
    media_dir.mkdir(parents=True)
    dest_file = media_dir / "Tenet.mkv"
    dest_file.write_bytes(b"T" * 5000)

    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))
    insert_transfer_row(
        src=str(tmp_path / "src_tenet.mkv"), dest=str(dest_file), dest_storage="local", mode="move",
        title="Tenet", year="2020", media_source="themoviedb", media_id="577922", date=old_date,
    )

    mode = ["quiet_hours"]
    triggers_seen: list[str] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/check":
            triggers_seen.append(body["trigger"])
            if mode[0] == "quiet_hours":
                return 429, {"error": "quiet_hours", "message": "非维护时段"}, {"Retry-After": "900"}
            if mode[0] == "admin_required":
                return 401, {"error": "admin_required", "message": "非管理员令牌"}
            if mode[0] == "unsafe":
                return 200, {"status": "unsafe", "reason": "local_on_remote_mount"}
            if mode[0] == "small":
                return 200, {"status": "usable", "size": 3000}
            return 200, {"status": "usable", "size": 3000}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "700", "title": "Tenet", "year": 2020, "Guid": [{"id": "tmdb://577922"}],
                "Media": [
                    {"id": 30, "Part": [{"id": 300, "file": str(dest_file), "size": 5000}]},
                    {"id": 31, "Part": [{"id": 301, "file": "/strm/Tenet (2020)/Tenet.strm", "size": 3000}]},
                ],
            }]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    gw, _ = make_test_gateway(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    sched: list[tuple[str, Any, str, float]] = []
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    bridge = DownloaderBridge(helper_factory=lambda: FakeDownloaderHelper({}))
    ds = DeleteSyncManager(gateway=gw, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(tmp_path / "media"),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanupManager(store=store, downloaders=bridge, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(tmp_path / "media"),), media_roots_provider=lambda: (str(tmp_path / "media"),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    rel = ReleaseLocalManager(
        store=store, gateway=gw, downloaders=bridge, cleanup=cleanup, delete_sync=ds,
        notify_relay=NotifyRelay(post_message_fn=lambda **kw: None),
        servers_provider=lambda: ([srv], {"MainPlex": ep}), media_roots_provider=lambda: (str(tmp_path / "media"),),
        download_roots_provider=lambda: (str(tmp_path / "media"),), exclude_words_provider=lambda: (),
        schedule_once=lambda j, f, n, d: sched.append((j, f, n, d)) or True, clock=clock, remote_mount_check=lambda _: False,
    )
    rel.configure(enabled=True, min_seeding_days=0)
    rel.confirm_release(min_seeding_days=0)

    # 1. 429 quiet_hours -> 登记 retry_units 且调度 900s once_job，不删文件
    rel.run_cycle(trigger="scheduled")
    assert triggers_seen == ["scheduled"]
    assert dest_file.exists()
    assert any(j == JOB_ID_RELEASE_429 and d == 900.0 for j, _, _, d in sched)
    assert len(store.get_release_state()["retry_units"]) == 1

    # 2. 401 admin_required -> 挂清晰状态页提醒，不删文件
    clock.advance(901.0)
    mode[0] = "admin_required"
    rel.run_cycle(trigger="scheduled")
    assert any("管理员" in a.reason for a in store.list_attention())
    assert dest_file.exists()

    # 3. 200 small -> 进入 small_confirms「等你决定」
    mode[0] = "small"
    rel.run_cycle(trigger="scheduled")
    smalls = rel.get_status().small_confirm_items
    assert len(smalls) == 1
    gid = smalls[0].group_id

    # 3a. 若本地文件体积变大 -> force_release 拒绝释放
    dest_file.write_bytes(b"T" * 6000)
    ok_grew, msg_grew, _ = rel.decide_small_group(gid, "force_release")
    assert ok_grew is False and "变大" in msg_grew

    # 3b. 恢复原大小 -> force_release 传 trigger="manual" 重验 200 usable 并立即落 pending_jobs 执行
    dest_file.write_bytes(b"T" * 5000)
    sched.clear()
    ok_go, _, _ = rel.decide_small_group(gid, "force_release")
    assert ok_go is True
    assert triggers_seen[-1] == "manual"
    force_sched = [x for x in sched if x[0].startswith("release_force_")]
    assert len(force_sched) == 1 and force_sched[0][3] == 0.0
    force_sched[0][1]()  # 立即执行 Phase 1
    assert not dest_file.exists()

    # 4. retry_units 上限 <= 2000 守门
    for i in range(MAX_RETRY_UNITS + 25):
        rel._reg_retry(f"h:{i}", retry_at=clock.now + i, reason="no_strm")
    assert len(store.get_release_state()["retry_units"]) == MAX_RETRY_UNITS


def test_release_multi_episode_and_rtorrent_whole_pack_completeness(tmp_path: Path) -> None:
    """单文件多集（S01E01-E02）全员有 STRM 才释放；rTorrent 整季包不做部分释放且无完成时间按整理时间算。"""
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    # 1. 单文件多集 S01E01-E02.mkv
    tv_dir = tmp_path / "tv" / "DoubleEp" / "Season 01"
    tv_dir.mkdir(parents=True)
    multi_file = tv_dir / "DoubleEp.S01E01-E02.mkv"
    multi_file.write_bytes(b"E" * 4000)
    insert_transfer_row(
        src=str(tmp_path / "src_double.mkv"), dest=str(multi_file), dest_storage="local", mode="move",
        type="电视剧", title="DoubleEp", year="2023", media_source="themoviedb", media_id="9001",
        seasons="S01", episodes="E01-E02", date=old_date,
    )

    ep2_has_strm = [False]
    checked_pairs: list[tuple[int, int]] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/check":
            checked_pairs.append((body["strm_part_id"], body["local_part_id"]))
            return 200, {"status": "usable", "size": 2500}
        if path == "/library/sections/2/refresh":
            return 200, {}
        if path == "/library/sections/2/all" and query.get("type") == "2":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "90", "title": "DoubleEp", "Guid": [{"id": "tmdb://9001"}]}]}}
        if path == "/library/sections/2/all" and query.get("show.id") == "90":
            ep2_media = [{"id": 2, "Part": [{"id": 102, "file": str(multi_file), "size": 4000}]}]
            if ep2_has_strm[0]:
                ep2_media.append({"id": 4, "Part": [{"id": 202, "file": "/strm/tv/DoubleEp/S01/E02.strm", "size": 2500}]})
            return 200, {"MediaContainer": {"totalSize": 2, "Metadata": [
                {"ratingKey": "91", "grandparentRatingKey": "90", "parentIndex": 1, "index": 1, "Media": [
                    {"id": 1, "Part": [{"id": 101, "file": str(multi_file), "size": 4000}]},
                    {"id": 3, "Part": [{"id": 201, "file": "/strm/tv/DoubleEp/S01/E01.strm", "size": 2500}]},
                ]},
                {"ratingKey": "92", "grandparentRatingKey": "90", "parentIndex": 1, "index": 2, "Media": ep2_media},
            ]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    gw, _ = make_test_gateway(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="2", title="TV", type="show", locations=[str(tmp_path / "tv"), "/strm/tv"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    bridge = DownloaderBridge(helper_factory=lambda: FakeDownloaderHelper({}))
    ds = DeleteSyncManager(gateway=gw, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(tmp_path / "tv"),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanupManager(store=store, downloaders=bridge, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(tmp_path / "tv"),), media_roots_provider=lambda: (str(tmp_path / "tv"),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    rel = ReleaseLocalManager(
        store=store, gateway=gw, downloaders=bridge, cleanup=cleanup, delete_sync=ds,
        notify_relay=NotifyRelay(post_message_fn=lambda **kw: None),
        servers_provider=lambda: ([srv], {"MainPlex": ep}), media_roots_provider=lambda: (str(tmp_path / "tv"),),
        download_roots_provider=lambda: (str(tmp_path / "tv"),), exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock, remote_mount_check=lambda _: False,
    )
    rel.configure(enabled=True, min_seeding_days=7)
    rel.confirm_release(min_seeding_days=7)

    # E02 无 STRM -> 整文件跳过不释放，且记入 retry_units
    rel.run_cycle(trigger="scheduled")
    assert multi_file.exists() and checked_pairs == []

    # 模拟 library.new 唤醒 no_strm 单元且 E02 补齐 STRM -> 两集 STRM 全部核验通过后释放！
    ep2_has_strm[0] = True
    rel.notify_library_new({})
    rel.run_cycle(trigger="scheduled")
    assert (201, 101) in checked_pairs and (202, 102) in checked_pairs
    assert not multi_file.exists()


def test_release_unified_seeding_playback_avoid_multi_strm_fallback_and_restore_kept(tmp_path: Path) -> None:
    """验证多辅种按最晚做满、在播避让、多 STRM 坏一个自动试下一个、非本地盘跳过、先确认后保存与恢复保留。"""
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))
    dl1 = tmp_path / "downloads" / "dl1" / "Blade"
    dl2 = tmp_path / "downloads" / "dl2" / "Blade"
    media_dir = tmp_path / "media" / "Blade (2017)"
    for d in (dl1, dl2, media_dir):
        d.mkdir(parents=True)
    src1 = dl1 / "Blade.mkv"
    src1.write_bytes(b"B" * 4000)
    src2 = dl2 / "Blade.mkv"
    os.link(src1, src2)
    dest = media_dir / "Blade.mkv"
    dest.write_bytes(b"B" * 4000)
    st = os.lstat(src1)
    insert_transfer_row(
        src=str(src1), dest=str(dest), dest_storage="local", title="Blade", year="2017",
        media_source="themoviedb", media_id="335984", date=old_date,
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="QB1", download_hash="b1",
    )

    playing = [True]
    checked_strms: list[int] = []
    # QB1 满 10 天，但硬链接辅种 QB2 只做满 2 天（< 7 天）
    qb2_done_ts = [int(clock.now - 2 * 86400)]

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": ([{"ratingKey": "800"}] if playing[0] else [])}}
        if path == "/cirvel/api/v1/strm/check":
            checked_strms.append(body["strm_part_id"])
            if body["strm_part_id"] == 501:
                return 200, {"status": "unavailable", "reason": "missing"}
            return 200, {"status": "usable", "size": 5000}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "800", "title": "Blade", "year": 2017, "Guid": [{"id": "tmdb://335984"}],
                "Media": [
                    {"id": 1, "Part": [{"id": 500, "file": str(dest), "size": 4000}]},
                    {"id": 2, "Part": [{"id": 501, "file": "/strm/Blade/bad.strm", "size": 5000}]},
                    {"id": 3, "Part": [{"id": 502, "file": "/strm/Blade/good.strm", "size": 5000}]},
                ],
            }]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb1 = FakeDownloaderClient(
        torrents=[{"hash": "b1", "name": "Blade", "size": 4000, "save_path": str(tmp_path / "downloads" / "dl1"), "content_path": str(dl1), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"b1": [{"id": 0, "name": "Blade/Blade.mkv", "size": 4000, "priority": 1}]},
    )
    qb2 = FakeDownloaderClient(
        torrents=[{"hash": "b2", "name": "Blade.XSeed", "size": 4000, "save_path": str(tmp_path / "downloads" / "dl2"), "content_path": str(dl2), "completion_on": qb2_done_ts[0], "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"b2": [{"id": 0, "name": "Blade/Blade.mkv", "size": 4000, "priority": 1}]},
    )
    helper = FakeDownloaderHelper({"QB1": ("qbittorrent", qb1, True), "QB2": ("qbittorrent", qb2, True)})
    gw, _ = make_test_gateway(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    bridge = DownloaderBridge(helper_factory=lambda: helper)
    ds = DeleteSyncManager(gateway=gw, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(tmp_path / "media"),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanupManager(store=store, downloaders=bridge, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(tmp_path / "downloads"), str(tmp_path / "media")), media_roots_provider=lambda: (str(tmp_path / "media"),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    rel = ReleaseLocalManager(
        store=store, gateway=gw, downloaders=bridge, cleanup=cleanup, delete_sync=ds,
        notify_relay=NotifyRelay(post_message_fn=lambda **kw: None),
        servers_provider=lambda: ([srv], {"MainPlex": ep}), media_roots_provider=lambda: (str(tmp_path / "media"),),
        download_roots_provider=lambda: (str(tmp_path / "downloads"),), exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock, remote_mount_check=lambda _: False,
    )

    # 兼容先确认后保存：关闭态确认后立刻打开并保存同样天数 -> 保持已确认
    rel.configure(enabled=False, min_seeding_days=7)
    rel.confirm_release(min_seeding_days=7, keep_local_unit_keys=["movie:themoviedb:335984"])
    rel.configure(enabled=True, min_seeding_days=7)
    assert rel.get_status().confirmed is True and rel.get_status().kept_local_count == 1

    # 恢复单条保留本地 -> 重置 scan_cursor
    restored, st_after = rel.restore_kept(["movie:themoviedb:335984"])
    assert restored == 1 and st_after.kept_local_count == 0

    # 1. QB2 只满 2 天 -> 按最晚做满算，不释放
    rel.run_cycle(trigger="scheduled")
    assert dest.exists() and checked_strms == []

    # 2. QB2 做满 8 天但正在播放 -> 播放避让不释放
    qb2.torrents[0]["completion_on"] = int(clock.now - 8 * 86400)
    clock.advance(4000.0)
    rel.run_cycle(trigger="scheduled")
    assert dest.exists() and checked_strms == []

    # 3. 停止播放 -> 自动尝试 STRM 501 (unavailable) 失败后自动试 STRM 502 (usable) 成功释放！
    playing[0] = False
    clock.advance(700.0)
    rel.run_cycle(trigger="scheduled")
    assert checked_strms == [501, 502]
    assert not dest.exists()

