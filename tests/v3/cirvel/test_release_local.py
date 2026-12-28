"""
极简版「释放本地（只留 STRM）」全路径单测与高危回归：
- 真实生产 SQL 语句（history.py）EXPLAIN QUERY PLAN 索引守门；
- 50 集整包 O(N) 去重评估与 retry_units 单槽占位、前 250 条历史已删连续翻页释放第 251 条；
- 无 /proc/mounts fuse 误杀（兼容 Unraid fuse.shfs / mergerfs）、Phase 2 并发互斥锁与 freed_size 去重；
- 预览异常退出 building、keep/confirm/restore 立即失效预览缓存、翻页保留 seeding_groups；
- 401 admin_required 不重启换令牌在线自愈闭环与 AttentionCategory 契约对齐。
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from app.db.uow import run_sync_transaction
from app.plugins.cirvel.cleanup import LocalCleanup
from app.plugins.cirvel.delete_sync import DeleteSync
from app.plugins.cirvel.history import (
    build_local_transfer_page_stmt,
    build_transfers_after_date_stmt,
    build_transfers_by_hash_stmt,
    build_transfers_by_identity_stmt,
    fetch_local_transfer_page,
    fetch_transfer_by_id,
)
from app.plugins.cirvel.notify import Notifier
from app.plugins.cirvel.plex_api import PlexServerEndpoint
from app.plugins.cirvel.release_local import JOB_ID_RELEASE_429, JOB_ID_RELEASE_MANUAL, ReleaseLocal
from app.plugins.cirvel.schemas import CleanupTaskActionRequest, PlexLibraryInfo, PlexServerStatus, ReleaseConfirmRequest
from app.plugins.cirvel.store import DATA_KEY_ACTIVITY_LOG, DATA_KEY_RUNTIME_STATE, MAX_RETRY_UNITS, StateStore
from app.plugins.cirvel.torrents import DownloaderClient
from app.schemas.system import MediaServerConf, ServiceInfo
from tests.v3.cirvel._helpers import FakeClock, FakeDownloaderClient, FakeDownloaderHelper, insert_transfer_row, make_plugin, make_test_plex_api


def _explain_stmt(stmt: Any) -> str:
    def _run(session):
        sql = stmt.compile(dialect=session.get_bind().dialect, compile_kwargs={"literal_binds": True})
        return " | ".join(str(r) for r in session.execute(text(f"EXPLAIN QUERY PLAN {sql}")).all())
    return run_sync_transaction(_run)


def test_real_production_sql_explain_query_plan_indexes_and_null_dest_storage(tmp_path: Path) -> None:
    """回归 3a：直接对 history.py 真实生产语句跑 EXPLAIN QUERY PLAN，确认全部走精确索引。"""
    p_page = _explain_stmt(build_local_transfer_page_stmt(cursor=("2025-01-01 00:00:00", 1), cutoff_date="2026-01-01 00:00:00", limit=200))
    assert "ix_transferhistory_status_date" in p_page and "SCAN transferhistory" not in p_page

    p_hash = _explain_stmt(build_transfers_by_hash_stmt("AaBb1122"))
    assert "ix_transferhistory_download_hash" in p_hash, f"fetch_transfers_by_hash 必须命中 download_hash 索引，实际：{p_hash}"
    assert "ix_transferhistory_status_date" not in p_hash

    p_date = _explain_stmt(build_transfers_after_date_stmt("2025-06-01 00:00:00"))
    assert "ix_transferhistory_date_id" in p_date, f"fetch_transfers_after_date 必须命中 date_id 索引，实际：{p_date}"

    p_ident = _explain_stmt(build_transfers_by_identity_stmt(media_source="themoviedb", media_id="157336"))
    assert "ix_transferhistory_media_identity" in p_ident, f"fetch_transfers_by_identity 必须命中 media_identity 索引，实际：{p_ident}"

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
    """开启未确认挂 release_unconfirmed、POST /release/confirm 409、冷重启保留 scan_cursor、调天数联动。"""
    plugin, _, store, sched = make_plugin(lambda *a: (200, {}))
    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 7})

    st = plugin.get_status()
    assert st.release_local.confirmed is False
    assert any(a.title == "待确认释放清单" and a.category == "release_unconfirmed" for a in st.linked_cleanup.attention_items)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=5)))
    assert exc.value.status_code == 409

    res = asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7, keep_local_unit_keys=["movie:themoviedb:99"])))
    assert res.success is True and res.data.confirmed is True and res.data.confirmed_min_days == 7
    assert res.data.kept_local_count == 1
    assert any(jid == JOB_ID_RELEASE_MANUAL and delay == 0.0 for jid, _, _, delay in sched)

    plugin._store.update_release_state(lambda s: s.__setitem__("scan_cursor", {"date": "2025-02-01 00:00:00", "id": 9}))
    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 14})
    assert plugin.get_status().release_local.confirmed is True
    assert plugin._store.get_release_state().get("scan_cursor") is None

    plugin._store.update_release_state(lambda s: s.__setitem__("scan_cursor", {"date": "2025-03-01 00:00:00", "id": 42}))
    restarted, _, _, _ = make_plugin(lambda *a: (200, {}), store=store)
    restarted.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 14})
    assert restarted._store.get_release_state().get("scan_cursor") == {"date": "2025-03-01 00:00:00", "id": 42}
    restarted.stop_service()

    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 3})
    assert plugin.get_status().release_local.confirmed is False
    assert plugin.get_status().release_local.kept_local_count == 1

    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": False, "release_local_min_days": 7})
    assert plugin.get_status().release_local.confirmed is False
    assert plugin.get_status().release_local.confirmed_min_days is None
    assert set(store.keys()) <= {DATA_KEY_RUNTIME_STATE, DATA_KEY_ACTIVITY_LOG}
    plugin.stop_service()


def test_release_full_lifecycle_phase1_phase2_concurrent_lock_and_freed_bytes_exact(tmp_path: Path) -> None:
    """
    端到端验证 + 回归 3（Phase 2 并发互斥锁与 freed_size 精确无双计）：
    - Phase 1 调 POST /cirvel/api/v1/strm/check，unlink 本地媒体文件并排 15s Phase 2；
    - Phase 2（含重启恢复与双线程并发竞争）绝不再调 v1/strm/check，仅移除一次种子、仅发 1 条汇总通知，
      且 deleted_files 各条目 freed_size 之和精确等于 total_freed（不双重计入）。
    """
    dl_dir = tmp_path / "downloads" / "Matrix"
    media_dir = tmp_path / "media" / "Matrix (1999)"
    dl_dir.mkdir(parents=True)
    media_dir.mkdir(parents=True)
    src_file = dl_dir / "Matrix.mkv"
    dest_file = media_dir / "Matrix.mkv"
    src_file.write_bytes(b"M" * 4096)
    dest_file.write_bytes(b"M" * 4096)  # 独立拷贝（nlink=1），媒体库 4096 + 源文件 4096 = 总计 8192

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
    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    sched: list[tuple[str, Any, str, float]] = []
    sent_msgs: list[dict[str, Any]] = []
    notifier = Notifier(post_message_fn=lambda **kw: sent_msgs.append(kw), plex_api=api)
    notifier.configure(ingest=False, play=False, delete=True, alert=False)
    dl = DownloaderClient(helper_factory=lambda: helper, remove_torrents_fn=lambda **kw: qb.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]))
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    ds = DeleteSync(plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(tmp_path / "media"),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanup(store=store, downloaders=dl, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(tmp_path / "downloads"), str(tmp_path / "media")), media_roots_provider=lambda: (str(tmp_path / "media"),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    rel = ReleaseLocal(
        store=store, plex_api=api, downloaders=dl, cleanup=cleanup, delete_sync=ds, notifier=notifier,
        servers_provider=lambda: ([srv], {"MainPlex": ep}),
        media_roots_provider=lambda: (str(tmp_path / "media"),), download_roots_provider=lambda: (str(tmp_path / "downloads"),),
        exclude_words_provider=lambda: (), schedule_once=lambda j, f, n, d: sched.append((j, f, n, d)) or True, clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7)

    from unittest.mock import patch
    before_keys = set(data.keys())
    with patch("app.plugins.cirvel.release_local.count_local_transfers", side_effect=AssertionError("get_preview 不得同步执行 COUNT(*)")):
        prev_building = rel.get_preview(min_seeding_days=7)
    assert prev_building.state == "building" and prev_building.total == 0
    rel.build_preview_snapshot(7)
    prev_ready = rel.get_preview(min_seeding_days=7)
    assert prev_ready.state == "ready" and prev_ready.total >= 1 and prev_ready.total_groups == 1 and prev_ready.groups[0].title == "Matrix"
    assert set(data.keys()) == before_keys

    rel.confirm_release(min_seeding_days=7)
    rel.run_cycle(trigger="manual")
    assert strm_check_calls == [{"strm_part_id": 456, "local_part_id": 123, "trigger": "manual"}]
    assert not dest_file.exists() and src_file.exists()
    p2_jobs = store.list_jobs(kinds=frozenset({"release_phase2"}))
    assert len(p2_jobs) == 1

    # 重启恢复 + 双线程并发竞争 process_phase2_job（模拟 15s once_job 与 600s 周期任务撞车）
    local_detached[0] = True
    store2 = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    store2.load()
    rel._store = store2
    rel._cleanup._store = store2
    clock.advance(20.0)

    barrier = threading.Barrier(2)
    results: list[bool] = []

    def _worker() -> None:
        barrier.wait()
        results.append(rel.process_phase2_job(p2_jobs[0].job_id))

    t1, t2 = threading.Thread(target=_worker), threading.Thread(target=_worker)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert results == [True, True]
    assert len(strm_check_calls) == 1
    assert qb.removed_hashes == [("mx11", False)]  # 仅移除一次
    assert not src_file.exists()
    assert fetch_transfer_by_id(local_hid) is None
    assert fetch_transfer_by_id(cloud_hid) is not None
    assert len(sent_msgs) == 1 and sent_msgs[0]["notice_type"] == "media_deleted"  # 仅发 1 条通知
    # 验证 freed_size 无双重计入（4096 媒体库 + 4096 源文件 = 8192）
    recent = store2.list_recent()
    assert recent[0].freed_bytes == 8192
    assert sum(f.freed_size for f in recent[0].deleted_files) == 8192


def test_50_episode_pack_single_eval_250_deleted_skip_preview_error_recovery_and_pagination(tmp_path: Path) -> None:
    """
    回归 3 + 回归 6：
    - 50 集整季包在预览与 run_cycle 中仅评估 1 轮，且 retry_units 仅占 1 槽；
    - 前 250 条已删历史记录在 confirm_release 后单轮 run_cycle 连续翻页越过并释放第 251 条；
    - 预览构建抛异常立即退出 building，故障恢复后正常重建；
    - confirm_release / restore_kept 立即失效预览缓存；翻页保留 seeding_groups；skipped_notes 含服务器异常。
    """
    clock = FakeClock(1766700000.0)
    old_date_pack = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 20 * 86400))
    dl_pack = tmp_path / "downloads" / "BigPack"
    tv_pack = tmp_path / "media" / "BigShow" / "Season 01"
    dl_pack.mkdir(parents=True)
    tv_pack.mkdir(parents=True)

    # 1. 构造 50 集整季包（尚无 STRM，验证预览与 run_cycle 只评估 1 次、retry_units 只占 1 槽）
    pack_files_meta = []
    for i in range(1, 51):
        sf = dl_pack / f"S01E{i:02d}.mkv"
        df = tv_pack / f"S01E{i:02d}.mkv"
        sf.write_bytes(b"P" * 1024)
        df.write_bytes(b"P" * 1024)
        st = os.lstat(sf)
        pack_files_meta.append({"id": i - 1, "name": f"BigPack/S01E{i:02d}.mkv", "size": 1024, "priority": 1})
        insert_transfer_row(
            src=str(sf), dest=str(df), dest_storage="local", type="电视剧", title="BigShow", year="2020",
            media_source="themoviedb", media_id="50000", seasons="S01", episodes=f"E{i:02d}",
            date=old_date_pack, src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
            downloader="QB1", download_hash="pack50",
        )

    # 2. 写入 250 条历史文件已删的旧记录（skip_permanent）+ 第 251 条有效本地电影（如 Unraid fuse.shfs 路径）
    for j in range(250):
        d_ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - (15 * 86400) + j))
        insert_transfer_row(
            src=str(tmp_path / f"gone_src_{j}.mkv"), dest=str(tmp_path / f"gone_dest_{j}.mkv"),
            dest_storage="local", mode="move", title=f"Gone{j}", year="2020",
            media_source="themoviedb", media_id=str(60000 + j), date=d_ts,
        )

    # 2 部有效就绪电影（M251 与 M252）+ 1 部未满期电影（M_Seeding）用于测试翻页保留 seeding_groups
    ready_dir_1 = tmp_path / "media" / "Movie251 (2021)"
    ready_dir_2 = tmp_path / "media" / "Movie252 (2021)"
    seed_dir = tmp_path / "media" / "SeedOnly (2024)"
    for d in (ready_dir_1, ready_dir_2, seed_dir):
        d.mkdir(parents=True)
    f251 = ready_dir_1 / "Movie251.mkv"
    f252 = ready_dir_2 / "Movie252.mkv"
    fseed = seed_dir / "SeedOnly.mkv"
    for f in (f251, f252, fseed):
        f.write_bytes(b"V" * 2048)

    d251 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))
    d252 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 9 * 86400))
    dseed = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 2 * 86400))
    insert_transfer_row(src=str(tmp_path / "s251.mkv"), dest=str(f251), dest_storage="local", mode="move", title="Movie251", year="2021", media_source="themoviedb", media_id="70251", date=d251)
    insert_transfer_row(src=str(tmp_path / "s252.mkv"), dest=str(f252), dest_storage="local", mode="move", title="Movie252", year="2021", media_source="themoviedb", media_id="70252", date=d252)
    insert_transfer_row(src=str(tmp_path / "sseed.mkv"), dest=str(fseed), dest_storage="local", mode="move", title="SeedOnly", year="2024", media_source="themoviedb", media_id="70999", date=dseed)

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 3000}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            g = query.get("guid")
            if g == "tmdb://70251":
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "251", "title": "Movie251", "year": 2021, "Guid": [{"id": "tmdb://70251"}], "Media": [{"id": 1, "Part": [{"id": 1251, "file": str(f251), "size": 2048}]}, {"id": 2, "Part": [{"id": 2251, "file": "/strm/Movie251.strm", "size": 3000}]}]}]}}
            if g == "tmdb://70252":
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "252", "title": "Movie252", "year": 2021, "Guid": [{"id": "tmdb://70252"}], "Media": [{"id": 3, "Part": [{"id": 1252, "file": str(f252), "size": 2048}]}, {"id": 4, "Part": [{"id": 2252, "file": "/strm/Movie252.strm", "size": 3000}]}]}]}}
            if g == "tmdb://70999":
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "999", "title": "SeedOnly", "year": 2024, "Guid": [{"id": "tmdb://70999"}], "Media": [{"id": 5, "Part": [{"id": 1999, "file": str(fseed), "size": 2048}]}, {"id": 6, "Part": [{"id": 2999, "file": "/strm/SeedOnly.strm", "size": 3000}]}]}]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[{"hash": "pack50", "name": "BigPack", "size": 50 * 1024, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_pack), "completion_on": int(clock.now - 20 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"pack50": pack_files_meta},
    )
    helper = FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)})
    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv_ok = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])], libraries_synced_at=1.0)
    srv_bad = PlexServerStatus(name="BadPlex", host="http://bad:32400", server_id=None, error="连接超时")
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    dl = DownloaderClient(helper_factory=lambda: helper)
    ds = DeleteSync(plex_api=api, store=store, servers_provider=lambda: ([srv_ok], {"MainPlex": ep}), roots_provider=lambda: ((str(tmp_path / "media"),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanup(store=store, downloaders=dl, delete_sync=ds, servers_provider=lambda: [srv_ok], roots_provider=lambda: (str(tmp_path / "downloads"), str(tmp_path / "media")), media_roots_provider=lambda: (str(tmp_path / "media"),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)

    boom = [True]

    def _srv_provider():
        if boom[0]:
            raise RuntimeError("transient server failure")
        return [srv_ok, srv_bad], {"MainPlex": ep}

    rel = ReleaseLocal(
        store=store, plex_api=api, downloaders=dl, cleanup=cleanup, delete_sync=ds,
        notifier=Notifier(post_message_fn=lambda **kw: None),
        servers_provider=_srv_provider, media_roots_provider=lambda: (str(tmp_path / "media"),),
        download_roots_provider=lambda: (str(tmp_path / "downloads"),), exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7)

    # A. 预览构建抛异常 -> 缓存 30s 错误态，下次 get_preview 直接抛 ValueError（不重返 building）
    p_start = rel.get_preview(min_seeding_days=7)
    assert p_start.state == "building"
    rel.build_preview_snapshot(7)
    assert rel._preview.state == "error"
    with pytest.raises(ValueError, match="transient server failure"):
        rel.get_preview(min_seeding_days=7)

    # B. 过 30s 缓存期后恢复预览：50 集整季包仅评估 1 轮，skipped_notes 含 BadPlex，翻页保留 seeding_groups
    clock.advance(31.0)
    boom[0] = False
    pack_eval_count = [0]
    orig_eval = rel._eval_group

    def _spy_eval(rec, **kw):
        if rec.download_hash == "pack50":
            pack_eval_count[0] += 1
        return orig_eval(rec, **kw)

    rel._eval_group = _spy_eval  # type: ignore[method-assign]
    rel.get_preview(min_seeding_days=7)
    rel.build_preview_snapshot(7)
    assert pack_eval_count[0] == 1, f"50 集整季包预览应仅评估 1 轮，实际 {pack_eval_count[0]}"

    page1 = rel.get_preview(min_seeding_days=7, limit=1)
    assert page1.state == "ready" and page1.total_groups == 2 and len(page1.groups) == 1 and page1.next_cursor == "1"
    assert len(page1.seeding_groups) == 1 and page1.seeding_groups[0].title == "SeedOnly"
    assert any("BadPlex" in n for n in page1.skipped_notes)

    page2 = rel.get_preview(min_seeding_days=7, cursor="1", limit=1)
    assert page2.state == "ready" and len(page2.groups) == 1 and page2.next_cursor is None
    assert len(page2.seeding_groups) == 1, "翻页（cursor>0）仍须保留返回 seeding_groups"

    # C. confirm_release(keep_local_unit_keys=...) 立即失效预览缓存；restore_kept 也立即失效预览缓存
    rel.confirm_release(min_seeding_days=7, keep_local_unit_keys=["movie:themoviedb:70252"])
    assert rel._preview.state == "idle", "confirm_release 变更保留项后必须立即失效预览缓存"
    rel.build_preview_snapshot(7)
    assert rel.get_preview(min_seeding_days=7).total_groups == 1  # 70252 被保留

    restored_cnt, _ = rel.restore_kept(["movie:themoviedb:70252"])
    assert restored_cnt == 1 and rel._preview.state == "idle", "restore_kept 后必须立即失效预览缓存"

    # D. run_cycle：50 集包仅评估 1 轮且 no_strm 不占 retry_units；连续翻页越过 250 条已删旧记录直接释放第 251/252 条，且按页落盘！
    pack_eval_count[0] = 0
    rt_writes = [0]
    orig_save_rt = store.save_runtime_state

    def _spy_save_rt() -> None:
        rt_writes[0] += 1
        orig_save_rt()

    store.save_runtime_state = _spy_save_rt  # type: ignore[method-assign]
    rel.run_cycle(trigger="manual")
    assert pack_eval_count[0] == 1, f"50 集整季包 run_cycle 应仅评估 1 轮，实际 {pack_eval_count[0]}"
    assert len(store.get_release_state()["retry_units"]) == 0, "no_strm 不应占用 retry_units"
    assert not f251.exists() and not f252.exists(), "单轮应连续越过 250 条 skip_permanent 并直接释放第 251/252 条"
    # 300+ 行扫描 + 2 次释放 Phase 1 落盘，按页批量落盘总写盘次数远小于行数（<= 20，绝非 300+）
    assert rt_writes[0] <= 20, f"游标应按页批量落盘，实际写盘 {rt_writes[0]} 次"


def test_401_admin_required_online_token_self_healing_without_restart(tmp_path: Path) -> None:
    """
    回归 5：401 admin_required 不重启插件换令牌在线自愈闭环：
    - 初始普通令牌触发 401 admin_required -> 挂 category='admin_required', retryable=True；
    - 不重启插件直接修改 MediaServerHelper 令牌为管理员令牌；
    - 调 POST /tasks/retry(task_id='release_admin_required') -> 自动采用新令牌核验通过完成释放并清除提醒。
    """
    media_dir = tmp_path / "media" / "HealFilm (2021)"
    media_dir.mkdir(parents=True)
    dest_file = media_dir / "HealFilm.mkv"
    dest_file.write_bytes(b"H" * 3000)

    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))
    insert_transfer_row(
        src=str(tmp_path / "src_heal.mkv"), dest=str(dest_file), dest_storage="local", mode="move",
        title="HealFilm", year="2021", media_source="themoviedb", media_id="81001", date=old_date,
    )

    current_token = ["USER_TOK"]
    seen_check_tokens: list[str] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        tok = headers.get("X-Plex-Token", "")
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "mid-heal"}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Movies", "type": "movie", "Location": [{"path": str(tmp_path / "media")}, {"path": "/strm"}]}]}}
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "810", "title": "HealFilm", "year": 2021, "Guid": [{"id": "tmdb://81001"}],
                "Media": [
                    {"id": 1, "Part": [{"id": 8101, "file": str(dest_file), "size": 3000}]},
                    {"id": 2, "Part": [{"id": 8102, "file": "/strm/HealFilm (2021)/HealFilm.strm", "size": 4000}]},
                ],
            }]}}
        if path == "/cirvel/api/v1/strm/check":
            seen_check_tokens.append(tok)
            if tok != "ADMIN_TOK":
                return 401, {"error": "admin_required", "message": "非管理员令牌"}
            return 200, {"status": "usable", "size": 4000}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    def _ms_helper():
        sec = SimpleNamespace(key="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])
        inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier="mid-heal"), _libraries=[sec])
        conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": current_token[0]})
        svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
        return SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})

    dl = DownloaderClient(helper_factory=lambda: FakeDownloaderHelper({}))
    plugin, _, _, sched = make_plugin(
        handler, clock=clock, downloader_client=dl,
        ms_helper_factory=_ms_helper, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None),
    )
    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 7})
    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7)))

    # 1. 普通令牌 -> 401 admin_required，挂 category="admin_required", retryable=True
    plugin._release.run_cycle(trigger="manual")
    assert seen_check_tokens == ["USER_TOK"]
    assert dest_file.exists()
    atts = plugin.get_status().linked_cleanup.attention_items
    admin_att = next((a for a in atts if a.item_id == "release_admin_required"), None)
    assert admin_att is not None and admin_att.category == "admin_required" and admin_att.retryable is True

    # 2. 不重启插件直接更新 MediaServerHelper 令牌 -> 点重试 api_retry_task 自愈！
    current_token[0] = "ADMIN_TOK"
    sched.clear()
    retry_resp = plugin.api_retry_task(CleanupTaskActionRequest(task_id="release_admin_required"))
    assert retry_resp.success is True
    retry_fns = [fn for jid, fn, _, _ in sched if jid == JOB_ID_RELEASE_MANUAL]
    assert len(retry_fns) == 1
    retry_fns[0]()

    assert seen_check_tokens == ["USER_TOK", "ADMIN_TOK"]
    assert not dest_file.exists()
    assert not any(a.item_id == "release_admin_required" for a in plugin.get_status().linked_cleanup.attention_items)
    plugin.stop_service()


def test_release_429_quiet_hours_unsafe_category_and_small_force_release(tmp_path: Path) -> None:
    """验证 429 quiet_hours、unsafe 类别对齐、带 .srt 的网盘较小项「仍然释放」一并清字幕整理记录与 retry_units <= 2000。"""
    dl_dir = tmp_path / "downloads" / "Tenet"
    media_dir = tmp_path / "media" / "Tenet (2020)"
    dl_dir.mkdir(parents=True)
    media_dir.mkdir(parents=True)
    src_file = dl_dir / "Tenet.mkv"
    src_srt = dl_dir / "Tenet.chs.srt"
    dest_file = media_dir / "Tenet.mkv"
    dest_srt = media_dir / "Tenet.chs.srt"
    src_file.write_bytes(b"T" * 5000)
    src_srt.write_bytes(b"1\n00:00:01,000 --> 00:00:02,000\ntenet\n")
    dest_file.write_bytes(b"T" * 5000)
    dest_srt.write_bytes(b"1\n00:00:01,000 --> 00:00:02,000\ntenet\n")

    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))
    st = os.lstat(src_file)
    hid_vid = insert_transfer_row(
        src=str(src_file), dest=str(dest_file), dest_storage="local", mode="link",
        title="Tenet", year="2020", media_source="themoviedb", media_id="577922", date=old_date,
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="QB1", download_hash="tenet_h1",
    )
    hid_srt = insert_transfer_row(
        src=str(src_srt), dest=str(dest_srt), dest_storage="local", mode="link",
        title="Tenet", year="2020", media_source="themoviedb", media_id="577922", date=old_date,
        downloader="QB1", download_hash="tenet_h1",
    )

    mode = ["quiet_hours"]
    tenet_detached = [False]
    triggers_seen: list[str] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/check":
            triggers_seen.append(body["trigger"])
            if mode[0] == "quiet_hours":
                return 429, {"error": "quiet_hours", "message": "非维护时段"}, {"Retry-After": "900"}
            if mode[0] == "unsafe":
                return 200, {"status": "unsafe", "reason": "local_on_remote_mount"}
            return 200, {"status": "usable", "size": 3000}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            ml = [{"id": 31, "Part": [{"id": 301, "file": "/strm/Tenet (2020)/Tenet.strm", "size": 3000}]}]
            if not tenet_detached[0]:
                ml.insert(0, {"id": 30, "Part": [{"id": 300, "file": str(dest_file), "size": 5000}]})
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "700", "title": "Tenet", "year": 2020, "Guid": [{"id": "tmdb://577922"}], "Media": ml,
            }]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[{"hash": "tenet_h1", "name": "Tenet", "size": 5036, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_dir), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"tenet_h1": [{"id": 0, "name": "Tenet/Tenet.mkv", "size": 5000, "priority": 1}, {"id": 1, "name": "Tenet/Tenet.chs.srt", "size": 36, "priority": 1}]},
    )
    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    sched: list[tuple[str, Any, str, float]] = []
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    dl = DownloaderClient(helper_factory=lambda: FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)}), remove_torrents_fn=lambda **kw: qb.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]))
    ds = DeleteSync(plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(tmp_path / "media"),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanup(store=store, downloaders=dl, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(tmp_path / "downloads"), str(tmp_path / "media")), media_roots_provider=lambda: (str(tmp_path / "media"),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    rel = ReleaseLocal(
        store=store, plex_api=api, downloaders=dl, cleanup=cleanup, delete_sync=ds,
        notifier=Notifier(post_message_fn=lambda **kw: None),
        servers_provider=lambda: ([srv], {"MainPlex": ep}), media_roots_provider=lambda: (str(tmp_path / "media"),),
        download_roots_provider=lambda: (str(tmp_path / "downloads"),), exclude_words_provider=lambda: (),
        schedule_once=lambda j, f, n, d: sched.append((j, f, n, d)) or True, clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=0)
    rel.confirm_release(min_seeding_days=0)

    rel.run_cycle(trigger="scheduled")
    assert triggers_seen == ["scheduled"]
    assert dest_file.exists()
    assert any(j == JOB_ID_RELEASE_429 and d == 900.0 for j, _, _, d in sched)

    # unsafe -> category="unsafe" 且跳过
    clock.advance(901.0)
    mode[0] = "unsafe"
    rel.run_cycle(trigger="scheduled")
    assert any(a.category == "unsafe" for a in store.list_attention())
    assert dest_file.exists()

    # 重新触发进入 small_confirms「等你决定」，保留 extra_history_ids（含 .srt 字幕整理记录）
    store.update_release_state(lambda s: s.__setitem__("scan_cursor", None))
    mode[0] = "small"
    rel.run_cycle(trigger="scheduled")
    smalls = rel.get_status().small_confirm_items
    assert len(smalls) == 1 and smalls[0].extra_history_ids == [hid_srt]
    gid = smalls[0].group_id

    dest_file.write_bytes(b"T" * 6000)
    ok_grew, msg_grew, _ = rel.decide_small_group(gid, "force_release")
    assert ok_grew is False and "变大" in msg_grew

    dest_file.write_bytes(b"T" * 5000)
    sched.clear()
    ok_go, _, _ = rel.decide_small_group(gid, "force_release")
    assert ok_go is True and triggers_seen[-1] == "manual"
    force_sched = [x for x in sched if x[0].startswith("release_force_")]
    assert len(force_sched) == 1 and force_sched[0][3] == 0.0
    force_sched[0][1]()
    assert not dest_file.exists()

    # 推进 Phase 2：验证「仍然释放」透传 extra_history_ids，视频与 .srt 字幕整理记录一并清除！
    p2_jobs = store.list_jobs(kinds=frozenset({"release_phase2"}))
    assert len(p2_jobs) == 1
    tenet_detached[0] = True
    clock.advance(20.0)
    assert rel.process_phase2_job(p2_jobs[0].job_id) is True
    assert fetch_transfer_by_id(hid_vid) is None
    assert fetch_transfer_by_id(hid_srt) is None, "网盘较小项点「仍然释放」也必须一并清理外挂字幕整理记录"

    from app.plugins.cirvel.history import TransferRow
    for i in range(MAX_RETRY_UNITS + 25):
        rel._reg_retry(f"h:{i}", retry_at=clock.now + i, reason="no_strm", rec=TransferRow(id=i))
    assert len(store.get_release_state()["retry_units"]) == MAX_RETRY_UNITS


def test_release_multi_episode_same_strm_size_dedup_and_targeted_library_new(tmp_path: Path) -> None:
    """单文件多集（S01E01-E02）全员 STRM 才释放、同 STRM 路径不重复叠加大小、library.new 精准唤醒。"""
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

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
            # 同一个多集 .strm 文件大小仅 2500（< 本地 4000），若错误叠加两次 2500+2500=5000 会绕过较小确认！
            return 200, {"status": "usable", "size": 2500}
        if path == "/library/sections/2/refresh":
            return 200, {}
        if path == "/library/sections/2/all" and query.get("type") == "2":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "90", "title": "DoubleEp", "Guid": [{"id": "tmdb://9001"}]}]}}
        if path == "/library/sections/2/all" and query.get("show.id") == "90":
            ep2_media = [{"id": 2, "Part": [{"id": 102, "file": str(multi_file), "size": 4000}]}]
            if ep2_has_strm[0]:
                # 指向同一个多集 STRM 路径（不同 part_id）
                ep2_media.append({"id": 4, "Part": [{"id": 202, "file": "/strm/tv/DoubleEp/S01/DoubleEp.S01E01-E02.strm", "size": 2500}]})
            return 200, {"MediaContainer": {"totalSize": 2, "Metadata": [
                {"ratingKey": "91", "grandparentRatingKey": "90", "parentIndex": 1, "index": 1, "Media": [
                    {"id": 1, "Part": [{"id": 101, "file": str(multi_file), "size": 4000}]},
                    {"id": 3, "Part": [{"id": 201, "file": "/strm/tv/DoubleEp/S01/DoubleEp.S01E01-E02.strm", "size": 2500}]},
                ]},
                {"ratingKey": "92", "grandparentRatingKey": "90", "parentIndex": 1, "index": 2, "Media": ep2_media},
            ]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="2", title="TV", type="show", locations=[str(tmp_path / "tv"), "/strm/tv"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    dl = DownloaderClient(helper_factory=lambda: FakeDownloaderHelper({}))
    ds = DeleteSync(plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(tmp_path / "tv"),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanup(store=store, downloaders=dl, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(tmp_path / "tv"),), media_roots_provider=lambda: (str(tmp_path / "tv"),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    rel = ReleaseLocal(
        store=store, plex_api=api, downloaders=dl, cleanup=cleanup, delete_sync=ds,
        notifier=Notifier(post_message_fn=lambda **kw: None),
        servers_provider=lambda: ([srv], {"MainPlex": ep}), media_roots_provider=lambda: (str(tmp_path / "tv"),),
        download_roots_provider=lambda: (str(tmp_path / "tv"),), exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7)
    rel.confirm_release(min_seeding_days=7)

    # 先放入一条无关作品的 no_strm 退避项，验证 library.new 不会把无关作品全标到期
    from app.plugins.cirvel.history import TransferRow
    rel._reg_retry("h:999999", retry_at=clock.now + 3600.0, reason="no_strm", rec=TransferRow(id=999999, media_id="88888", title="OtherShow"))

    rel.run_cycle(trigger="scheduled")
    assert multi_file.exists() and checked_pairs == []

    # 模拟 library.new 到达：按外部编号查整理记录将 DoubleEp 入队复查，无关 OtherShow 不受影响
    before_other = store.get_release_state()["retry_units"]["h:999999"]["retry_at"]
    ep2_has_strm[0] = True
    rel.notify_library_new({"Extra": {"guids": ["tmdb://9001"]}, "Metadata": {"grandparentTitle": "DoubleEp"}})
    assert store.get_release_state()["retry_units"]["h:999999"]["retry_at"] == before_other

    rel.run_cycle(trigger="scheduled")
    assert (201, 101) in checked_pairs and (202, 102) in checked_pairs
    assert multi_file.exists()
    assert len(rel.get_status().small_confirm_items) == 1
    assert rel.get_status().small_confirm_items[0].cloud_size == 2500


def test_release_offline_roots_overlap_vs_unrelated_upgrade_guard_subtitle_pack_and_phase2_retry(tmp_path: Path) -> None:
    """
    综合回归：
    1. 离线下载器按 downloader_roots 重叠判断：共用目录根退避 600s 护 H&R，无关目录根不挡住在线正常释放；
    2. 洗版同 dest（旧 30 天 + 新 1 天带 H&R）绝不删新版本文件；
    3. 带 .srt 外挂字幕整理记录的种子正常释放并在 Phase 2 一并清字幕整理记录；
    4. 整季包删掉代表集后，通过 hash:<hash> 键其余集仍能正常释放，且预览排除含保留项的整季包；
    5. Phase 2 若 Phase 1 本地文件未删成则补删，失败退避 600s 并出现在 cleanup.get_status() 待处理列表。
    """
    clock = FakeClock(1766700000.0)
    d30 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 30 * 86400))
    d10 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))
    d1 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 1 * 86400))

    shared_root = tmp_path / "downloads" / "shared"
    other_root = tmp_path / "downloads" / "unrelated"
    media_root = tmp_path / "media"

    # A. 洗版同 dest：旧 30 天记录 + 新 1 天 H&R 记录
    up_dl_old = shared_root / "Up_Old"
    up_dl_new = shared_root / "Up_New"
    up_media = media_root / "UpFilm (2020)"
    for d in (up_dl_old, up_dl_new, up_media, other_root):
        d.mkdir(parents=True)
    up_src_new = up_dl_new / "UpFilm.mkv"
    up_dest = up_media / "UpFilm.mkv"
    up_src_new.write_bytes(b"N" * 4000)
    up_dest.write_bytes(b"N" * 4000)
    st_up = os.lstat(up_src_new)
    insert_transfer_row(src=str(up_dl_old / "UpFilm.mkv"), dest=str(up_dest), dest_storage="local", mode="move", title="UpFilm", year="2020", media_source="themoviedb", media_id="61001", date=d30)
    insert_transfer_row(src=str(up_src_new), dest=str(up_dest), dest_storage="local", mode="link", title="UpFilm", year="2020", media_source="themoviedb", media_id="61001", date=d1, src_fileitem={"size": st_up.st_size, "fileid": f"{st_up.st_dev}:{st_up.st_ino}"}, downloader="QB_On", download_hash="up_hr")

    # B. 带 .srt 外挂字幕的电影（验证同目录离线下载器挡住 vs 无关目录离线下载器放行 + Phase 2 清字幕记录）
    sub_dl = shared_root / "SubMovie"
    sub_media = media_root / "SubMovie (2021)"
    sub_dl.mkdir(parents=True)
    sub_media.mkdir(parents=True)
    sub_src_vid = sub_dl / "SubMovie.mkv"
    sub_src_srt = sub_dl / "SubMovie.chs.srt"
    sub_dest_vid = sub_media / "SubMovie.mkv"
    sub_dest_srt = sub_media / "SubMovie.chs.srt"
    sub_src_vid.write_bytes(b"S" * 4096)
    sub_src_srt.write_bytes(b"1\n00:00:01,000 --> 00:00:02,000\nsub\n")
    sub_dest_vid.write_bytes(b"S" * 4096)
    sub_dest_srt.write_bytes(b"1\n00:00:01,000 --> 00:00:02,000\nsub\n")
    st_sub = os.lstat(sub_src_vid)
    hid_sub_vid = insert_transfer_row(src=str(sub_src_vid), dest=str(sub_dest_vid), dest_storage="local", title="SubMovie", year="2021", media_source="themoviedb", media_id="61002", date=d10, src_fileitem={"size": st_sub.st_size, "fileid": f"{st_sub.st_dev}:{st_sub.st_ino}"}, downloader="QB_On", download_hash="sub_h1")
    hid_sub_srt = insert_transfer_row(src=str(sub_src_srt), dest=str(sub_dest_srt), dest_storage="local", title="SubMovie", year="2021", media_source="themoviedb", media_id="61002", date=d10, downloader="QB_On", download_hash="sub_h1")

    # C. 2 集整季包（代表集 E01 被删后，剩余 E02 仍经 hash:pack2 正常释放；且任一集在 kept 中时不进预览）
    pk_dl = shared_root / "TwoPack"
    pk_media = media_root / "TwoShow" / "Season 01"
    pk_dl.mkdir(parents=True)
    pk_media.mkdir(parents=True)
    e1_src, e2_src = pk_dl / "S01E01.mkv", pk_dl / "S01E02.mkv"
    e1_dst, e2_dst = pk_media / "S01E01.mkv", pk_media / "S01E02.mkv"
    for f in (e1_src, e2_src, e1_dst, e2_dst):
        f.write_bytes(b"T" * 3000)
    st_e1, st_e2 = os.lstat(e1_src), os.lstat(e2_src)
    hid_e1 = insert_transfer_row(src=str(e1_src), dest=str(e1_dst), dest_storage="local", type="电视剧", title="TwoShow", year="2022", media_source="themoviedb", media_id="61003", seasons="S01", episodes="E01", date=d10, src_fileitem={"size": st_e1.st_size, "fileid": f"{st_e1.st_dev}:{st_e1.st_ino}"}, downloader="QB_On", download_hash="pack2")
    insert_transfer_row(src=str(e2_src), dest=str(e2_dst), dest_storage="local", type="电视剧", title="TwoShow", year="2022", media_source="themoviedb", media_id="61003", seasons="S01", episodes="E02", date=d10, src_fileitem={"size": st_e2.st_size, "fileid": f"{st_e2.st_dev}:{st_e2.st_ino}"}, downloader="QB_On", download_hash="pack2")

    sub_detached = [False]
    pack_playing = [True]

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": ([{"ratingKey": "931"}] if pack_playing[0] else [])}}
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 5000}
        if path == "/library/sections/1/refresh" or path == "/library/sections/2/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            g, rid = query.get("guid"), query.get("id")
            if g == "tmdb://61001" or rid == "910":
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "910", "title": "UpFilm", "year": 2020, "Guid": [{"id": "tmdb://61001"}], "Media": [{"id": 1, "Part": [{"id": 9101, "file": str(up_dest), "size": 4000}]}, {"id": 2, "Part": [{"id": 9102, "file": "/strm/UpFilm.strm", "size": 5000}]}]}]}}
            if g == "tmdb://61002" or rid == "920":
                ml = [{"id": 4, "Part": [{"id": 9202, "file": "/strm/SubMovie.strm", "size": 5000}]}]
                if not sub_detached[0]:
                    ml.insert(0, {"id": 3, "Part": [{"id": 9201, "file": str(sub_dest_vid), "size": 4096}]})
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "920", "title": "SubMovie", "year": 2021, "Guid": [{"id": "tmdb://61002"}], "Media": ml}]}}
        if path == "/library/sections/2/all":
            if query.get("type") == "2" and query.get("guid") == "tmdb://61003":
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "930", "title": "TwoShow", "year": 2022, "Guid": [{"id": "tmdb://61003"}]}]}}
            if query.get("show.id") == "930":
                return 200, {"MediaContainer": {"totalSize": 2, "Metadata": [
                    {"ratingKey": "931", "grandparentRatingKey": "930", "parentIndex": 1, "index": 1, "Media": [{"id": 5, "Part": [{"id": 9311, "file": str(e1_dst), "size": 3000}]}, {"id": 6, "Part": [{"id": 9312, "file": "/strm/TwoShow/E01.strm", "size": 5000}]}]},
                    {"ratingKey": "932", "grandparentRatingKey": "930", "parentIndex": 1, "index": 2, "Media": [{"id": 7, "Part": [{"id": 9321, "file": str(e2_dst), "size": 3000}]}, {"id": 8, "Part": [{"id": 9322, "file": "/strm/TwoShow/E02.strm", "size": 5000}]}]},
                ]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb_on = FakeDownloaderClient(
        torrents=[
            {"hash": "up_hr", "name": "UpFilm", "size": 4000, "save_path": str(shared_root), "content_path": str(up_dl_new), "completion_on": int(clock.now - 86400), "amount_left": 0, "state": "uploading", "tags": "H&R"},
            {"hash": "sub_h1", "name": "SubMovie", "size": 4130, "save_path": str(shared_root), "content_path": str(sub_dl), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "pack2", "name": "TwoPack", "size": 6000, "save_path": str(shared_root), "content_path": str(pk_dl), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "up_hr": [{"id": 0, "name": "Up_New/UpFilm.mkv", "size": 4000, "priority": 1}],
            "sub_h1": [{"id": 0, "name": "SubMovie/SubMovie.mkv", "size": 4096, "priority": 1}, {"id": 1, "name": "SubMovie/SubMovie.chs.srt", "size": 34, "priority": 1}],
            "pack2": [{"id": 0, "name": "TwoPack/S01E01.mkv", "size": 3000, "priority": 1}, {"id": 1, "name": "TwoPack/S01E02.mkv", "size": 3000, "priority": 1}],
        },
        online=True,
    )
    qb_off = FakeDownloaderClient(torrents=[], files_by_hash={}, online=False)
    helper = FakeDownloaderHelper({"QB_On": ("qbittorrent", qb_on, True), "QB_Off": ("qbittorrent", qb_off, True)})
    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[
        PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(media_root), "/strm"]),
        PlexLibraryInfo(id="2", title="TV", type="show", locations=[str(media_root), "/strm"]),
    ], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    dl = DownloaderClient(helper_factory=lambda: helper, remove_torrents_fn=lambda **kw: qb_on.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]))
    ds = DeleteSync(plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(media_root),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanup(store=store, downloaders=dl, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(shared_root), str(media_root)), media_roots_provider=lambda: (str(media_root),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    rel = ReleaseLocal(
        store=store, plex_api=api, downloaders=dl, cleanup=cleanup, delete_sync=ds,
        notifier=Notifier(post_message_fn=lambda **kw: None),
        servers_provider=lambda: ([srv], {"MainPlex": ep}), media_roots_provider=lambda: (str(media_root),),
        download_roots_provider=lambda: (str(shared_root),), exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7)

    # 1. 同目录根离线下载器（QB_Off 在 shared_root）-> 退避 600s，绝不释放 SubMovie 也不误删洗版新版本 UpFilm
    store.record_downloader_roots("QB_Off", [str(shared_root)])
    rel.confirm_release(min_seeding_days=7)
    rel.run_cycle(trigger="manual")
    assert up_dest.exists() and up_src_new.exists(), "洗版旧记录绝不可误删新版本"
    assert sub_dest_vid.exists(), "同目录根离线下载器必须暂缓释放"
    assert "hash:sub_h1" in store.get_release_state()["retry_units"]

    # 2. 改为无关目录根离线下载器（QB_Off 只在 unrelated）-> 在线下载器 SubMovie 照常释放（跳过 .srt 匹配），洗版 UpFilm 仍不动！
    store._dl_roots["QB_Off"] = [str(other_root)]
    # 验证预览排除任一集在 kept_unit_keys 中的整季包 TwoShow（E02 保留 -> 整包不进预览）
    store.update_release_state(lambda s: s["kept_unit_keys"].append("tv:themoviedb:61003:S01:E02"))
    rel.build_preview_snapshot(7)
    prev_titles = [g.title for g in rel.get_preview(min_seeding_days=7).groups]
    assert "TwoShow" not in prev_titles and "SubMovie" in prev_titles
    store.update_release_state(lambda s: s["kept_unit_keys"].clear())

    clock.advance(601.0)
    rel.run_cycle(trigger="manual")
    assert up_dest.exists() and up_src_new.exists(), "洗版新版本（1天 H&R）仍完好无损"
    assert not sub_dest_vid.exists(), "无关离线下载器不得挡住在线 SubMovie 释放（且 .srt 不阻断释放）"
    assert "hash:pack2" in store.get_release_state()["retry_units"], "整季包 TwoShow 应以 hash:pack2 占位"

    # 3. 模拟 Phase 2 时本地文件未删成且 unlink 抛 OSError -> 退避 600s 且出现在 cleanup.get_status() 待处理列表
    p2_job = store.list_jobs(kinds=frozenset({"release_phase2"}))[0]
    sub_dest_vid.write_bytes(b"S" * 4096)
    from unittest.mock import patch
    with patch("os.unlink", side_effect=OSError("disk busy")):
        assert rel.process_phase2_job(p2_job.job_id) is False
    stuck = store.get_job(p2_job.job_id)
    assert stuck is not None and stuck.category == "disk_offline" and (stuck.retry_after - clock.now) >= 599.0
    assert any(t.job_id == p2_job.job_id for t in cleanup.get_status().tasks)

    # 4. 恢复磁盘 -> Phase 2 补删文件并推进摘除 -> 同时清理视频与 .srt 字幕两条整理记录！
    assert rel.process_phase2_job(p2_job.job_id) is False  # 补删完成并重发刷扫
    assert not sub_dest_vid.exists()
    sub_detached[0] = True
    clock.advance(20.0)
    assert rel.process_phase2_job(p2_job.job_id) is True
    assert fetch_transfer_by_id(hid_sub_vid) is None
    assert fetch_transfer_by_id(hid_sub_srt) is None, "Phase 2 必须一并清理同组外挂字幕整理记录"

    # 5. 删掉 TwoShow 代表集 E01 整理记录 + 种子取消 E01 勾选 -> 停止播放后，hash:pack2 仍找到剩余 E02 并成功释放！
    from app.db.oper.transferhistory import TransferHistoryOper
    TransferHistoryOper().delete(hid_e1)
    qb_on.files_by_hash["pack2"][0]["priority"] = 0
    pack_playing[0] = False
    clock.advance(601.0)
    rel.run_cycle(trigger="scheduled")
    assert not e2_dst.exists(), "代表集 E01 被删后，剩余集 E02 仍须经 hash:pack2 正常释放"


def test_release_400_no_strm_does_not_starve_cursor_and_retry_full_still_advances(tmp_path: Path) -> None:
    """
    回归：
    - 400 部无 STRM 本地片排在前面，且 retry_units 已有 30 条到期项（超过重试单轮额度 25）甚至占满 2000 条时，
      新游标扫描拥有独立额度，持续推进并释放第 401 部有 STRM 的本地片；
    - 随后收到第 1 部的 library.new 后按作品编号查询整理记录精准入队，下轮即完成释放。
    """
    clock = FakeClock(1766700000.0)
    d10 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))
    media_root = tmp_path / "media"
    media_root.mkdir()

    # 400 部本地片（第 1..400 部先无 STRM），第 401 部有 STRM
    first_file = media_root / "LocalOnly_000 (2020)" / "LocalOnly_000.mkv"
    for i in range(400):
        d = media_root / f"LocalOnly_{i:03d} (2020)"
        d.mkdir()
        fp = d / f"LocalOnly_{i:03d}.mkv"
        fp.write_bytes(b"L" * 1024)
        insert_transfer_row(
            src=str(tmp_path / f"lo_src_{i}.mkv"), dest=str(fp), dest_storage="local", mode="move",
            title=f"LocalOnly_{i:03d}", year="2020", media_source="themoviedb", media_id=str(40000 + i),
            date=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 12 * 86400 + i)),
        )
    has_strm_dir = media_root / "HasStrm (2020)"
    has_strm_dir.mkdir()
    has_strm_file = has_strm_dir / "HasStrm.mkv"
    has_strm_file.write_bytes(b"H" * 2048)
    insert_transfer_row(
        src=str(tmp_path / "hs_src.mkv"), dest=str(has_strm_file), dest_storage="local", mode="move",
        title="HasStrm", year="2020", media_source="themoviedb", media_id="49999", date=d10,
    )

    first_has_strm = [False]

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 3000}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            g = query.get("guid")
            if g == "tmdb://49999":
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "499", "title": "HasStrm", "year": 2020, "Guid": [{"id": "tmdb://49999"}], "Media": [{"id": 1, "Part": [{"id": 4991, "file": str(has_strm_file), "size": 2048}]}, {"id": 2, "Part": [{"id": 4992, "file": "/strm/HasStrm.strm", "size": 3000}]}]}]}}
            if g == "tmdb://40000" and first_has_strm[0]:
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "400", "title": "LocalOnly_000", "year": 2020, "Guid": [{"id": "tmdb://40000"}], "Media": [{"id": 3, "Part": [{"id": 4001, "file": str(first_file), "size": 1024}]}, {"id": 4, "Part": [{"id": 4002, "file": "/strm/LocalOnly_000.strm", "size": 3000}]}]}]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(media_root), "/strm"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    dl = DownloaderClient(helper_factory=lambda: FakeDownloaderHelper({}))
    ds = DeleteSync(plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(media_root),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanup(store=store, downloaders=dl, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(media_root),), media_roots_provider=lambda: (str(media_root),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    rel = ReleaseLocal(
        store=store, plex_api=api, downloaders=dl, cleanup=cleanup, delete_sync=ds,
        notifier=Notifier(post_message_fn=lambda **kw: None),
        servers_provider=lambda: ([srv], {"MainPlex": ep}), media_roots_provider=lambda: (str(media_root),),
        download_roots_provider=lambda: (str(media_root),), exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7)
    rel.confirm_release(min_seeding_days=7)

    # 预填满 MAX_RETRY_UNITS 条未到期重试项，验证 retry_units 满时游标照样推进、且 no_strm 不占槽
    from app.plugins.cirvel.history import TransferRow
    for k in range(MAX_RETRY_UNITS):
        rel._reg_retry(f"h:{900000 + k}", retry_at=clock.now + 7200.0, reason="seeding", rec=TransferRow(id=900000 + k))

    # 每轮 50 组上限，跑 9 轮走完 400 部 no_strm 并释放第 401 部 HasStrm（绝不饿死！）
    for _ in range(9):
        rel.run_cycle(trigger="scheduled")
    assert not has_strm_file.exists(), "400 部 no_strm 且 retry_units 占满时，游标仍应正常推进并释放第 401 部"
    assert first_file.exists()

    # 收到第 1 部 LocalOnly_000 的 library.new -> 查整理记录精准入队，下一轮即释放！
    first_has_strm[0] = True
    rel.notify_library_new({"Extra": {"guids": ["tmdb://40000"]}, "Metadata": {"title": "LocalOnly_000", "year": 2020}})
    rel.run_cycle(trigger="scheduled")
    assert not first_file.exists(), "library.new 应按外部编号查整理记录将已越过的本地片入队复查并释放"


def test_release_unified_seeding_playback_avoid_multi_strm_fallback_and_restore_kept(tmp_path: Path) -> None:
    """多辅种按最晚做满、在播避让、多 STRM 坏一个自动试下一个、先确认后保存与恢复保留。"""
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
    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    dl = DownloaderClient(helper_factory=lambda: helper)
    ds = DeleteSync(plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(tmp_path / "media"),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanup(store=store, downloaders=dl, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(tmp_path / "downloads"), str(tmp_path / "media")), media_roots_provider=lambda: (str(tmp_path / "media"),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    rel = ReleaseLocal(
        store=store, plex_api=api, downloaders=dl, cleanup=cleanup, delete_sync=ds,
        notifier=Notifier(post_message_fn=lambda **kw: None),
        servers_provider=lambda: ([srv], {"MainPlex": ep}), media_roots_provider=lambda: (str(tmp_path / "media"),),
        download_roots_provider=lambda: (str(tmp_path / "downloads"),), exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock,
    )

    rel.configure(enabled=False, min_seeding_days=7)
    rel.confirm_release(min_seeding_days=7, keep_local_unit_keys=["movie:themoviedb:335984"])
    rel.configure(enabled=True, min_seeding_days=7)
    assert rel.get_status().confirmed is True and rel.get_status().kept_local_count == 1

    restored, st_after = rel.restore_kept(["movie:themoviedb:335984"])
    assert restored == 1 and st_after.kept_local_count == 0

    rel.run_cycle(trigger="scheduled")
    assert dest.exists() and checked_strms == []

    qb2.torrents[0]["completion_on"] = int(clock.now - 8 * 86400)
    clock.advance(4000.0)
    rel.run_cycle(trigger="scheduled")
    assert dest.exists() and checked_strms == []

    playing[0] = False
    clock.advance(700.0)
    rel.run_cycle(trigger="scheduled")
    assert checked_strms == [501, 502]
    assert not dest.exists()
