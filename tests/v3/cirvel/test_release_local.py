"""
活跃种子入口版「释放本地（只留 STRM）」全路径单测与回归：
- history.py 批量 hash IN 与 ux_transferhistory_src_storage B-tree 前缀范围查询 EXPLAIN QUERY PLAN 守门；
- 主种已删仅剩同目录文件夹辅种前缀反查、跨下载器传递闭包去重与 rTorrent 无 completed_at 回退整理时间；
- 3 项 I/O 优化（st_nlink 扣除 dest 硬链接零 get_files 风暴、24 集季包单轮缓存、guid= 优先）；
- 轻量后台 building/ready 预览 + 草稿 protected_tags（不落盘）+ 错误 30s 恢复 + 翻页保留 seeding_groups；
- 零持久化内存冷却 _cooldown_until（<=2048、library.new 清空唤醒）与 _resume_after_gid 环形断点续跑；
- Phase 1/2 media_unlinked + (local_dev, local_ino) 防洗版误删、常规 15s 等待不进「等你决定」、
  ignore_job_or_attention 拒绝删除 release_phase2 与窗口期防重入；
- 401 admin_required 在线自愈、429 quiet_hours、unsafe、网盘较小项「仍然释放」清字幕记录与多集同 STRM 去重。
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from app.db.oper.transferhistory import TransferHistoryOper
from app.db.uow import run_sync_transaction
from app.plugins.cirvel.cleanup import LocalCleanup
from app.plugins.cirvel.delete_sync import DeleteSync
from app.plugins.cirvel.history import (
    build_transfers_by_hash_stmt,
    build_transfers_by_hashes_stmt,
    build_transfers_by_identity_stmt,
    build_transfers_by_src_prefix_stmt,
    fetch_transfer_by_id,
    fetch_transfers_by_hashes,
    fetch_transfers_by_src_prefix,
)
from app.plugins.cirvel.notify import Notifier
from app.plugins.cirvel.plex_api import PlexServerEndpoint
from app.plugins.cirvel.release_local import (
    JOB_ID_RELEASE_429,
    JOB_ID_RELEASE_MANUAL,
    _MAX_COOLDOWN_ENTRIES,
    ReleaseLocal,
)
from app.plugins.cirvel.schemas import CleanupTaskActionRequest, PlexLibraryInfo, PlexServerStatus, ReleaseConfirmRequest
from app.plugins.cirvel.store import DATA_KEY_ACTIVITY_LOG, DATA_KEY_RUNTIME_STATE, StateStore
from app.plugins.cirvel.torrents import DownloaderClient
from app.schemas.system import MediaServerConf, ServiceInfo
from tests.v3.cirvel._helpers import (
    FakeClock,
    FakeDownloaderClient,
    FakeDownloaderHelper,
    insert_transfer_row,
    make_plugin,
    make_test_plex_api,
)


def _explain_stmt(stmt: Any) -> str:
    def _run(session):
        sql = stmt.compile(dialect=session.get_bind().dialect, compile_kwargs={"literal_binds": True})
        return " | ".join(str(r) for r in session.execute(text(f"EXPLAIN QUERY PLAN {sql}")).all())

    return run_sync_transaction(_run)


def test_real_production_sql_explain_query_plan_batch_hash_and_src_prefix(tmp_path: Path) -> None:
    """EXPLAIN QUERY PLAN 校验批量 hash IN 与 B-tree 前缀范围查询均精确走索引，零全表扫描。"""
    p_hash = _explain_stmt(build_transfers_by_hash_stmt("AaBb1122"))
    assert "ix_transferhistory_download_hash" in p_hash and "SCAN transferhistory" not in p_hash

    p_hashes = _explain_stmt(build_transfers_by_hashes_stmt(["AaBb1122", "CcDd3344"]))
    assert "ix_transferhistory_download_hash" in p_hashes and "SCAN transferhistory" not in p_hashes

    p_prefix = _explain_stmt(build_transfers_by_src_prefix_stmt("/downloads/Movie.2024"))
    assert "ux_transferhistory_src_storage" in p_prefix and "SCAN transferhistory" not in p_prefix

    p_ident = _explain_stmt(build_transfers_by_identity_stmt(media_source="themoviedb", media_id="157336"))
    assert "ix_transferhistory_media_identity" in p_ident and "SCAN transferhistory" not in p_ident

    # 精确前缀边界测试：匹配目录内文件与精确文件，不误匹配同名兄弟前缀或非本地源
    base = tmp_path / "downloads" / "Movie.2024"
    id_exact = insert_transfer_row(
        src=str(base), dest=str(tmp_path / "m" / "exact.mkv"), src_storage="local", dest_storage="local",
        download_hash="H_EXACT",
    )
    id_child = insert_transfer_row(
        src=str(base / "Movie.mkv"), dest=str(tmp_path / "m" / "child.mkv"), src_storage="local", dest_storage="local",
        download_hash="h_child",
    )
    id_nested = insert_transfer_row(
        src=str(base / "BDMV" / "00001.m2ts"), dest=str(tmp_path / "m" / "nested.mkv"), src_storage="local",
        dest_storage="local", download_hash="h_child",
    )
    id_sibling_dash = insert_transfer_row(
        src=f"{base}-Remux/Movie.mkv", dest=str(tmp_path / "m" / "dash.mkv"), src_storage="local", dest_storage="local",
    )
    id_sibling_zero = insert_transfer_row(
        src=f"{base}0/Movie.mkv", dest=str(tmp_path / "m" / "zero.mkv"), src_storage="local", dest_storage="local",
    )
    id_cloud_src = insert_transfer_row(
        src=str(base / "Cloud.mkv"), dest=str(tmp_path / "m" / "cloud.mkv"), src_storage="115", dest_storage="local",
    )
    id_cloud_dest = insert_transfer_row(
        src=str(base / "ToCloud.mkv"), dest="/cloud/ToCloud.mkv", src_storage="local", dest_storage="115",
    )

    pref_rows = fetch_transfers_by_src_prefix(str(base), dest_local_only=True)
    pref_ids = {r.id for r in pref_rows}
    assert {id_exact, id_child, id_nested} == pref_ids
    assert not (pref_ids & {id_sibling_dash, id_sibling_zero, id_cloud_src, id_cloud_dest})

    # 批量 hash 查库含大小写规范化
    hash_rows = fetch_transfers_by_hashes(["h_exact", "H_CHILD"], batch_size=1, dest_local_only=True)
    assert {r.id for r in hash_rows} == {id_exact, id_child, id_nested}


def test_confirmation_state_machine_409_and_no_persisted_cursor_or_retry_units() -> None:
    """确认状态机与 409 保持有效，且 runtime_state 不再持久化 scan_cursor / retry_units / last_full_reset_at。"""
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

    rl_persisted = store[DATA_KEY_RUNTIME_STATE]["release_local"]
    assert set(rl_persisted.keys()) == {"confirmed", "confirmed_min_days", "kept_unit_keys", "small_confirms"}

    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 14})
    assert plugin.get_status().release_local.confirmed is True

    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 3})
    assert plugin.get_status().release_local.confirmed is False
    assert plugin.get_status().release_local.kept_local_count == 1

    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": False, "release_local_min_days": 7})
    assert plugin.get_status().release_local.confirmed is False
    assert plugin.get_status().release_local.confirmed_min_days is None
    assert set(store.keys()) <= {DATA_KEY_RUNTIME_STATE, DATA_KEY_ACTIVITY_LOG}
    plugin.stop_service()


def test_release_full_lifecycle_phase1_phase2_guards_no_decision_noise_and_wash_upgrade_protection(tmp_path: Path) -> None:
    """
    端到端 + Phase 2 两处 P0 修复 + 防重入回归：
    - 常规 15s 等待 Plex 摘除期间不写 last_reason，绝不进入状态页「等你决定」；
    - ignore_job_or_attention 拒绝删除 release_phase2；
    - Phase 1→Phase 2 窗口期内 run_cycle / get_preview 显式跳过在途 history_id 与种子哈希；
    - Phase 1 成功删除后窗口期洗版写入新文件（不同 inode），Phase 2 绝不误删新文件且不清理其目录；
    - 双线程并发竞争 Phase 2 互斥执行且 freed_bytes 精确无双计。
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
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [
                {"ratingKey": "600", "title": "Matrix", "year": 1999, "Guid": [{"id": "tmdb://603"}], "Media": media_list},
            ]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[{"hash": "mx11", "name": "Matrix.1999", "size": 4096, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_dir), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"mx11": [{"id": 0, "name": "Matrix/Matrix.mkv", "size": 4096, "priority": 1}]},
    )
    helper = FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)})
    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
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
        exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7)

    before_keys = set(data.keys())
    prev_building = rel.get_preview(min_seeding_days=7)
    assert prev_building.state == "building" and prev_building.total == 0
    rel.build_preview_snapshot(7)
    prev_ready = rel.get_preview(min_seeding_days=7)
    assert prev_ready.state == "ready" and prev_ready.total == 1 and prev_ready.total_groups == 1 and prev_ready.groups[0].title == "Matrix"
    assert set(data.keys()) == before_keys

    rel.confirm_release(min_seeding_days=7)
    rel.run_cycle(trigger="manual")
    assert strm_check_calls == [{"strm_part_id": 456, "local_part_id": 123, "trigger": "manual"}]
    assert not dest_file.exists() and src_file.exists()
    p2_jobs = store.list_jobs(kinds=frozenset({"release_phase2"}))
    assert len(p2_jobs) == 1
    p2_id = p2_jobs[0].job_id
    assert p2_jobs[0].payload["files"][0]["media_unlinked"] is True
    assert p2_jobs[0].payload["files"][0]["local_ino"] is not None

    # 1. 常规 15s 等待 Plex 摘除：不写 last_reason，绝不进入 cleanup.get_status().attention_items「等你决定」
    clock.advance(16.0)
    assert rel.process_phase2_job(p2_id) is False
    p2_waiting = store.get_job(p2_id)
    assert p2_waiting is not None and p2_waiting.last_reason is None
    assert not any(a.item_id == f"task:{p2_id}" for a in cleanup.get_status().attention_items)

    # 2. ignore_job_or_attention 拒绝删除 release_phase2
    assert store.ignore_job_or_attention(f"task:{p2_id}") is False
    assert store.ignore_job_or_attention(p2_id) is False
    assert store.get_job(p2_id) is not None

    # 3. 窗口期内即使新文件出现，run_cycle 与 get_preview 均跳过在途 release_phase2 的 history_id 与种子哈希
    rel.build_preview_snapshot(7)
    assert rel.get_preview(min_seeding_days=7).total == 0
    rel.run_cycle(trigger="scheduled")
    assert len(strm_check_calls) == 1

    # 4. 连续超时（>8次）后才进入 disk_offline 等待类（「待继续」），仍不可忽略
    for _ in range(8):
        clock.advance(16.0)
        assert rel.process_phase2_job(p2_id) is False
    p2_timed_out = store.get_job(p2_id)
    assert p2_timed_out is not None and p2_timed_out.category == "disk_offline" and p2_timed_out.last_reason is not None
    assert store.ignore_job_or_attention(f"task:{p2_id}") is False

    # 5. 重启恢复 + 双线程并发竞争 Phase 2
    local_detached[0] = True
    store2 = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    store2.load()
    rel._store = store2
    rel._cleanup._store = store2
    clock.advance(601.0)

    barrier = threading.Barrier(2)
    results: list[bool] = []

    def _worker() -> None:
        barrier.wait()
        results.append(rel.process_phase2_job(p2_id))

    t1, t2 = threading.Thread(target=_worker), threading.Thread(target=_worker)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert results == [True, True]
    assert len(strm_check_calls) == 1
    assert qb.removed_hashes == [("mx11", False)]
    assert not src_file.exists()
    assert fetch_transfer_by_id(local_hid) is None
    assert fetch_transfer_by_id(cloud_hid) is not None
    assert len(sent_msgs) == 1 and sent_msgs[0]["notice_type"] == "media_deleted"
    recent = store2.list_recent()
    assert recent[0].freed_bytes == 8192
    assert sum(f.freed_size for f in recent[0].deleted_files) == 8192


def test_phase2_skips_wash_upgrade_new_inode_and_companion_dir_cleanup(tmp_path: Path) -> None:
    """P0 回归：Phase 1 删成后窗口期内洗版写入同名新文件，Phase 2 绝不误删新文件也不清其目录。"""
    dl_dir = tmp_path / "downloads" / "WashFilm"
    media_dir = tmp_path / "media" / "WashFilm (2024)"
    dl_dir.mkdir(parents=True)
    media_dir.mkdir(parents=True)
    src_file = dl_dir / "WashFilm.mkv"
    dest_file = media_dir / "WashFilm.mkv"
    src_file.write_bytes(b"O" * 3000)
    dest_file.write_bytes(b"O" * 3000)

    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))
    st = os.lstat(src_file)
    old_hid = insert_transfer_row(
        src=str(src_file), dest=str(dest_file), dest_storage="local", title="WashFilm", year="2024",
        media_source="themoviedb", media_id="66101", date=old_date,
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="QB1", download_hash="wash1",
    )

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 4000}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "661", "title": "WashFilm", "year": 2024, "Guid": [{"id": "tmdb://66101"}],
                "Media": [
                    {"id": 1, "Part": [{"id": 6611, "file": str(dest_file), "size": 3000}]},
                    {"id": 2, "Part": [{"id": 6612, "file": "/strm/WashFilm (2024)/WashFilm.strm", "size": 4000}]},
                ],
            }]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[{"hash": "wash1", "name": "WashFilm", "size": 3000, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_dir), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"wash1": [{"id": 0, "name": "WashFilm/WashFilm.mkv", "size": 3000, "priority": 1}]},
    )
    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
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
        schedule_once=lambda *a: True, clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7)
    rel.confirm_release(min_seeding_days=7)
    rel.run_cycle(trigger="manual")
    assert not dest_file.exists()

    # 15s 窗口内洗版写入同名新文件与新外挂字幕
    new_tmp = media_dir / "WashFilm.new.mkv"
    new_tmp.write_bytes(b"N" * 8192)
    os.replace(new_tmp, dest_file)
    new_sub = media_dir / "WashFilm.chs.srt"
    new_sub.write_text("new sub", encoding="utf-8")

    p2_job = store.list_jobs(kinds=frozenset({"release_phase2"}))[0]
    clock.advance(20.0)
    assert rel.process_phase2_job(p2_job.job_id) is True
    assert dest_file.exists() and dest_file.read_bytes() == b"N" * 8192, "绝不可误删洗版新文件"
    assert new_sub.exists(), "洗版路径不可触发 cleanup_media_library_folder 删掉新字幕"
    assert not src_file.exists() and qb.removed_hashes == [("wash1", False)]
    assert fetch_transfer_by_id(old_hid) is None


def test_prefix_lookup_when_main_torrent_deleted_rtorrent_fallback_and_io_optimizations(tmp_path: Path) -> None:
    """
    综合验收调整 1 核心机制与 3 项 I/O 优化：
    1. 主种已删仅剩同目录文件夹辅种 -> 走 ux_transferhistory_src_storage 前缀查询精准命中并释放；
    2. rTorrent 无 completed_at -> 回退按整理时间算做满天数；
    3. I/O 优化 ①：普通硬链接 st_nlink == 2 扣除已知 dest_inode，零 find_hardlink_matches / 零无关种子 get_files；
    4. I/O 优化 ②：24 集整季包单轮仅调 1 次 find_work_items；
    5. 预览支持草稿 protected_tags（不落盘、立即按草稿过滤）。
    """
    clock = FakeClock(1766700000.0)
    d10 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    # A. 主种已删，仅剩同目录 rTorrent 文件夹辅种（无 completed_at，靠整理时间达标）
    dl_xseed = tmp_path / "downloads" / "FolderCrossSeed"
    media_xseed = tmp_path / "media" / "CrossMovie (2021)"
    dl_xseed.mkdir(parents=True)
    media_xseed.mkdir(parents=True)
    xs_src = dl_xseed / "CrossMovie.mkv"
    xs_dest = media_xseed / "CrossMovie.mkv"
    xs_src.write_bytes(b"X" * 4096)
    os.link(xs_src, xs_dest)  # st_nlink == 2（纯本地硬链接，无第三份硬链接）
    assert os.lstat(xs_src).st_nlink == 2
    st_xs = os.lstat(xs_src)
    insert_transfer_row(
        src=str(xs_src), dest=str(xs_dest), dest_storage="local", title="CrossMovie", year="2021",
        media_source="themoviedb", media_id="51001", date=d10,
        src_fileitem={"size": st_xs.st_size, "fileid": f"{st_xs.st_dev}:{st_xs.st_ino}"},
        downloader="QB_Main", download_hash="deleted_main_hash",
    )

    # B. 24 集整季包（纯硬链接 st_nlink == 2，验证单轮只调 1 次 find_work_items 且草稿 protected_tags 生效）
    dl_pack = tmp_path / "downloads" / "SeasonPack24"
    tv_pack = tmp_path / "media" / "PackShow" / "Season 01"
    dl_pack.mkdir(parents=True)
    tv_pack.mkdir(parents=True)
    pack_files_meta = []
    pack_ep_meta = []
    for i in range(1, 25):
        sf = dl_pack / f"S01E{i:02d}.mkv"
        df = tv_pack / f"S01E{i:02d}.mkv"
        sf.write_bytes(b"P" * 2048)
        os.link(sf, df)
        stp = os.lstat(sf)
        pack_files_meta.append({"id": i - 1, "name": f"SeasonPack24/S01E{i:02d}.mkv", "size": 2048, "priority": 1})
        pack_ep_meta.append({
            "ratingKey": str(700 + i), "grandparentRatingKey": "700", "parentIndex": 1, "index": i,
            "Media": [
                {"id": 100 + i, "Part": [{"id": 1000 + i, "file": str(df), "size": 2048}]},
                {"id": 200 + i, "Part": [{"id": 2000 + i, "file": f"/strm/PackShow/S01E{i:02d}.strm", "size": 3000}]},
            ],
        })
        insert_transfer_row(
            src=str(sf), dest=str(df), dest_storage="local", type="电视剧", title="PackShow", year="2022",
            media_source="themoviedb", media_id="51002", seasons="S01", episodes=f"E{i:02d}", date=d10,
            src_fileitem={"size": stp.st_size, "fileid": f"{stp.st_dev}:{stp.st_ino}"},
            downloader="QB_Main", download_hash="pack24_h",
        )

    # C. 3 个无关活跃种子（未在 TransferHistory），验证绝不触发 get_files RPC
    unrelated_torrents = []
    unrelated_files = {}
    for k in range(3):
        ud = tmp_path / "downloads" / f"Unrelated_{k}"
        ud.mkdir(parents=True)
        uf = ud / f"unrel_{k}.mkv"
        uf.write_bytes(b"U" * 1024)
        h = f"unrel_{k}"
        unrelated_torrents.append({
            "hash": h, "name": f"Unrelated_{k}", "size": 1024, "save_path": str(tmp_path / "downloads"),
            "content_path": str(ud), "completion_on": int(clock.now - 20 * 86400), "amount_left": 0, "state": "uploading", "tags": "",
        })
        unrelated_files[h] = [{"id": 0, "name": f"Unrelated_{k}/unrel_{k}.mkv", "size": 1024, "priority": 1}]

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 5000}
        if path.endswith("/refresh"):
            return 200, {}
        if path == "/library/sections/1/all" and query.get("guid") == "tmdb://51001":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "511", "title": "CrossMovie", "year": 2021, "Guid": [{"id": "tmdb://51001"}],
                "Media": [
                    {"id": 1, "Part": [{"id": 5111, "file": str(xs_dest), "size": 4096}]},
                    {"id": 2, "Part": [{"id": 5112, "file": "/strm/CrossMovie.strm", "size": 5000}]},
                ],
            }]}}
        if path == "/library/sections/2/all":
            if query.get("type") == "2" and query.get("guid") == "tmdb://51002":
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "700", "title": "PackShow", "Guid": [{"id": "tmdb://51002"}]}]}}
            if query.get("show.id") == "700":
                return 200, {"MediaContainer": {"totalSize": 24, "Metadata": pack_ep_meta}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb_main = FakeDownloaderClient(
        torrents=[
            {
                "hash": "pack24_h", "name": "SeasonPack24", "size": 24 * 2048,
                "save_path": str(tmp_path / "downloads"), "content_path": str(dl_pack),
                "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": "KeepDraft",
            },
            *unrelated_torrents,
        ],
        files_by_hash={"pack24_h": pack_files_meta, **unrelated_files},
    )
    rt_xseed = FakeDownloaderClient(
        torrents=[{
            "hash": "rt_xs_hash", "name": "FolderCrossSeed", "size": 4096,
            "save_path": str(dl_xseed), "content_path": str(dl_xseed), "complete": "1", "tags": "",
        }],
        files_by_hash={"rt_xs_hash": [{"id": 0, "name": "CrossMovie.mkv", "size": 4096, "priority": 1}]},
        dl_type="rtorrent",
    )

    unrel_rpc_hits: list[str] = []
    orig_qb_get_files = qb_main.get_files

    def _spy_get_files(th: str):
        if th.lower().startswith("unrel_"):
            unrel_rpc_hits.append(th)
        return orig_qb_get_files(th)

    qb_main.get_files = _spy_get_files  # type: ignore[method-assign]

    helper = FakeDownloaderHelper({
        "QB_Main": ("qbittorrent", qb_main, True),
        "RT_XSeed": ("rtorrent", rt_xseed, True),
    })
    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    find_work_calls: list[tuple[Any, ...]] = []
    orig_find_work = api.find_work_items

    def _spy_find_work(*a, **kw):
        find_work_calls.append((kw.get("media_type"), kw.get("media_id"), kw.get("season")))
        return orig_find_work(*a, **kw)

    api.find_work_items = _spy_find_work  # type: ignore[method-assign]

    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[
        PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"]),
        PlexLibraryInfo(id="2", title="TV", type="show", locations=[str(tmp_path / "media"), "/strm"]),
    ], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    dl = DownloaderClient(helper_factory=lambda: helper)
    ds = DeleteSync(plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(tmp_path / "media"),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanup(store=store, downloaders=dl, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(tmp_path / "downloads"), str(tmp_path / "media")), media_roots_provider=lambda: (str(tmp_path / "media"),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    cleanup.configure(enabled=False, protected_tags=["H&R"])
    rel = ReleaseLocal(
        store=store, plex_api=api, downloaders=dl, cleanup=cleanup, delete_sync=ds,
        notifier=Notifier(post_message_fn=lambda **kw: None),
        servers_provider=lambda: ([srv], {"MainPlex": ep}), media_roots_provider=lambda: (str(tmp_path / "media"),),
        download_roots_provider=lambda: (str(tmp_path / "downloads"),), exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7)

    # 1. 默认保护标签 ["H&R"] 预览：两部都入选，且 24 集包仅调 1 次 find_work_items，3 个无关种子零 get_files RPC！
    rel.get_preview(min_seeding_days=7)
    rel.build_preview_snapshot(7)
    prev_default = rel.get_preview(min_seeding_days=7)
    assert prev_default.state == "ready"
    assert {g.title for g in prev_default.groups} == {"CrossMovie", "PackShow"}
    assert unrel_rpc_hits == [], f"普通硬链接 st_nlink==2 不得触发无关种子 get_files：{unrel_rpc_hits}"
    assert find_work_calls.count(("show", "51002", 1)) == 1, f"24 集季包应仅查 1 次 Plex，实际：{find_work_calls}"

    # 2. 草稿 protected_tags="H&R,KeepDraft" 预览：实时排除 PackShow，且不落盘修改 cleanup.protected_tags
    p_draft_build = rel.get_preview(min_seeding_days=7, protected_tags="H&R,KeepDraft")
    assert p_draft_build.state == "building"
    rel.build_preview_snapshot(7, frozenset({"h&r", "keepdraft"}))
    prev_draft = rel.get_preview(min_seeding_days=7, protected_tags="H&R,KeepDraft")
    assert prev_draft.state == "ready"
    assert [g.title for g in prev_draft.groups] == ["CrossMovie"]
    assert cleanup.protected_tags == ["H&R"], "草稿 protected_tags 不得落盘"

    # 3. 确认并执行：主种已删的 rTorrent 辅种 CrossMovie 经前缀查询命中并成功释放
    rel.confirm_release(min_seeding_days=7)
    find_work_calls.clear()
    rel.run_cycle(trigger="manual")
    assert not xs_dest.exists(), "主种已删仅剩同目录 rTorrent 辅种应通过前缀查询命中并按整理时间达标释放"
    assert find_work_calls.count(("show", "51002", 1)) == 1
    assert unrel_rpc_hits == []


def test_in_memory_cooldown_circular_resume_and_library_new_wakeup(tmp_path: Path) -> None:
    """
    回归 Carbon §1(c)：
    - 前排 55 部无 STRM / 坏 STRM 活跃种子不饿死后排 5 部正常种子；
    - 达单轮 50 组上限记录 _resume_after_gid 环形续跑；
    - 遇 429 queue_busy 断点续跑跳过已冷却条目；
    - library.new 清空内存 _cooldown_until 即时唤醒；
    - _cooldown_until 严格不超过 2,048 条上限。
    """
    clock = FakeClock(1766700000.0)
    media_root = tmp_path / "media"
    dl_root = tmp_path / "downloads"
    media_root.mkdir()
    dl_root.mkdir()

    torrents: list[dict[str, Any]] = []
    files_by_hash: dict[str, list[dict[str, Any]]] = {}
    dest_files: dict[int, Path] = {}

    for i in range(60):
        td = dl_root / f"Item_{i:03d}"
        md = media_root / f"Item_{i:03d} (2020)"
        td.mkdir()
        md.mkdir()
        sf = td / f"Item_{i:03d}.mkv"
        df = md / f"Item_{i:03d}.mkv"
        sf.write_bytes(b"I" * 1024)
        os.link(sf, df)
        st = os.lstat(sf)
        h = f"hash_{i:03d}"
        comp_ts = int(clock.now - (30 * 86400) + i * 60)
        insert_transfer_row(
            src=str(sf), dest=str(df), dest_storage="local", title=f"Item_{i:03d}", year="2020",
            media_source="themoviedb", media_id=str(40000 + i),
            date=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(comp_ts)),
            src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
            downloader="QB1", download_hash=h,
        )
        torrents.append({
            "hash": h, "name": f"Item_{i:03d}", "size": 1024, "save_path": str(dl_root),
            "content_path": str(td), "completion_on": comp_ts, "amount_left": 0, "state": "uploading", "tags": "",
        })
        files_by_hash[h] = [{"id": 0, "name": f"Item_{i:03d}/Item_{i:03d}.mkv", "size": 1024, "priority": 1}]
        dest_files[i] = df

    first_has_strm = [False]
    check_calls: list[int] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/cirvel/api/v1/strm/check":
            pid = body["strm_part_id"]
            check_calls.append(pid)
            # 前 5 部（0..4）若有 STRM 则 0 号可用，其余 50..54 是坏 STRM（unavailable -> 冷却 3600s）
            if 50 <= (pid - 5000) < 55:
                return 200, {"status": "unavailable", "reason": "missing"}
            return 200, {"status": "usable", "size": 2000}
        if path == "/library/sections/1/all":
            g = query.get("guid") or ""
            if g.startswith("tmdb://400"):
                idx = int(g.split("tmdb://")[1]) - 40000
                if idx >= 50 or (idx == 0 and first_has_strm[0]):
                    return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                        "ratingKey": str(idx + 1), "title": f"Item_{idx:03d}", "year": 2020,
                        "Guid": [{"id": g}],
                        "Media": [
                            {"id": 1, "Part": [{"id": 4000 + idx, "file": str(dest_files[idx]), "size": 1024}]},
                            {"id": 2, "Part": [{"id": 5000 + idx, "file": f"/strm/Item_{idx:03d}.strm", "size": 2000}]},
                        ],
                    }]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(torrents=torrents, files_by_hash=files_by_hash)
    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(media_root), "/strm"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    dl = DownloaderClient(helper_factory=lambda: FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)}))
    ds = DeleteSync(plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(media_root),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanup(store=store, downloaders=dl, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(dl_root), str(media_root)), media_roots_provider=lambda: (str(media_root),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    rel = ReleaseLocal(
        store=store, plex_api=api, downloaders=dl, cleanup=cleanup, delete_sync=ds,
        notifier=Notifier(post_message_fn=lambda **kw: None),
        servers_provider=lambda: ([srv], {"MainPlex": ep}), media_roots_provider=lambda: (str(media_root),),
        download_roots_provider=lambda: (str(dl_root),), exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7)
    rel.confirm_release(min_seeding_days=7)

    # 第 1 轮检查前 50 组（0..49 无 STRM -> 冷却 600s），保存 _resume_after_gid
    rel.run_cycle(trigger="scheduled")
    assert rel._resume_after_gid is not None
    assert len(rel._cooldown_until) == 50
    assert all(dest_files[i].exists() for i in range(55, 60))

    # 第 2 轮从断点环形续跑：50..54 坏 STRM 冷却 3600s，55..59 全部释放，且前排 0..49 冷却跳过
    rel.run_cycle(trigger="scheduled")
    assert all(not dest_files[i].exists() for i in range(55, 60)), "后排 5 部正常种子应立刻释放，绝不被前排坏 STRM 饿死"
    assert all(dest_files[i].exists() for i in range(50, 55))

    # 15s 后再跑一轮：50..54 处于 3600s 冷却内，不重复调用 check_strm
    prev_checks = len(check_calls)
    clock.advance(15.0)
    rel.run_cycle(trigger="scheduled")
    assert len(check_calls) == prev_checks

    # 收到 library.new -> 清空内存 _cooldown_until，第 0 部即时唤醒释放！
    first_has_strm[0] = True
    rel.notify_library_new({"Extra": {"guids": ["tmdb://40000"]}})
    assert rel._cooldown_until == {}
    rel.run_cycle(trigger="scheduled")
    assert not dest_files[0].exists()

    # 内存冷却表上限 2,048 条守门
    for n in range(_MAX_COOLDOWN_ENTRIES + 50):
        rel._set_cooldown(f"torrent:cap_{n}", clock.now + 3600.0 + n, clock.now)
    assert len(rel._cooldown_until) == _MAX_COOLDOWN_ENTRIES


def test_preview_error_recovery_and_pagination_keeps_seeding_groups(tmp_path: Path) -> None:
    """预览异常退出 building 缓存 30s 后可恢复；翻页保留 seeding_groups；confirm/restore 失效缓存。"""
    clock = FakeClock(1766700000.0)
    dl_root = tmp_path / "downloads"
    media_root = tmp_path / "media"
    torrents: list[dict[str, Any]] = []
    files_by_hash: dict[str, list[dict[str, Any]]] = {}
    specs = [
        ("Movie251", "70251", 10, "h251"),
        ("Movie252", "70252", 9, "h252"),
        ("SeedOnly", "70999", 2, "h999"),
    ]
    dests: dict[str, Path] = {}
    for title, mid, age_days, h in specs:
        dd = dl_root / title
        md = media_root / f"{title} (2021)"
        dd.mkdir(parents=True)
        md.mkdir(parents=True)
        sf = dd / f"{title}.mkv"
        df = md / f"{title}.mkv"
        sf.write_bytes(b"V" * 2048)
        os.link(sf, df)
        st = os.lstat(sf)
        cts = int(clock.now - age_days * 86400)
        insert_transfer_row(
            src=str(sf), dest=str(df), dest_storage="local", title=title, year="2021",
            media_source="themoviedb", media_id=mid, date=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(cts)),
            src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
            downloader="QB1", download_hash=h,
        )
        torrents.append({
            "hash": h, "name": title, "size": 2048, "save_path": str(dl_root),
            "content_path": str(dd), "completion_on": cts, "amount_left": 0, "state": "uploading", "tags": "",
        })
        files_by_hash[h] = [{"id": 0, "name": f"{title}/{title}.mkv", "size": 2048, "priority": 1}]
        dests[mid] = df

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/1/all":
            g = query.get("guid") or ""
            for title, mid, _, _ in specs:
                if g == f"tmdb://{mid}":
                    return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                        "ratingKey": mid, "title": title, "year": 2021, "Guid": [{"id": g}],
                        "Media": [
                            {"id": 1, "Part": [{"id": int(mid) * 10 + 1, "file": str(dests[mid]), "size": 2048}]},
                            {"id": 2, "Part": [{"id": int(mid) * 10 + 2, "file": f"/strm/{title}.strm", "size": 3000}]},
                        ],
                    }]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(torrents=torrents, files_by_hash=files_by_hash)
    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv_ok = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(media_root), "/strm"])], libraries_synced_at=1.0)
    srv_bad = PlexServerStatus(name="BadPlex", host="http://bad:32400", server_id=None, error="连接超时")
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    dl = DownloaderClient(helper_factory=lambda: FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)}))
    ds = DeleteSync(plex_api=api, store=store, servers_provider=lambda: ([srv_ok], {"MainPlex": ep}), roots_provider=lambda: ((str(media_root),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanup(store=store, downloaders=dl, delete_sync=ds, servers_provider=lambda: [srv_ok], roots_provider=lambda: (str(dl_root), str(media_root)), media_roots_provider=lambda: (str(media_root),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)

    boom = [True]

    def _srv_provider():
        if boom[0]:
            raise RuntimeError("transient server failure")
        return [srv_ok, srv_bad], {"MainPlex": ep}

    rel = ReleaseLocal(
        store=store, plex_api=api, downloaders=dl, cleanup=cleanup, delete_sync=ds,
        notifier=Notifier(post_message_fn=lambda **kw: None),
        servers_provider=_srv_provider, media_roots_provider=lambda: (str(media_root),),
        download_roots_provider=lambda: (str(dl_root),), exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7)

    assert rel.get_preview(min_seeding_days=7).state == "building"
    rel.build_preview_snapshot(7)
    assert rel._preview.state == "error"
    with pytest.raises(ValueError, match="transient server failure"):
        rel.get_preview(min_seeding_days=7)

    clock.advance(31.0)
    boom[0] = False
    rel.get_preview(min_seeding_days=7)
    rel.build_preview_snapshot(7)

    page1 = rel.get_preview(min_seeding_days=7, limit=1)
    assert page1.state == "ready" and page1.total_groups == 2 and len(page1.groups) == 1 and page1.next_cursor == "1"
    assert len(page1.seeding_groups) == 1 and page1.seeding_groups[0].title == "SeedOnly"
    assert any("BadPlex" in n for n in page1.skipped_notes)

    page2 = rel.get_preview(min_seeding_days=7, cursor="1", limit=1)
    assert page2.state == "ready" and len(page2.groups) == 1 and page2.next_cursor is None
    assert len(page2.seeding_groups) == 1

    rel.confirm_release(min_seeding_days=7, keep_local_unit_keys=["movie:themoviedb:70252"])
    assert rel._preview.state == "idle"
    rel.build_preview_snapshot(7)
    assert rel.get_preview(min_seeding_days=7).total_groups == 1

    restored_cnt, _ = rel.restore_kept(["movie:themoviedb:70252"])
    assert restored_cnt == 1 and rel._preview.state == "idle"


def test_401_admin_required_online_token_self_healing_without_restart(tmp_path: Path) -> None:
    """401 admin_required 不重启插件换令牌在线自愈闭环。"""
    dl_dir = tmp_path / "downloads" / "HealFilm"
    media_dir = tmp_path / "media" / "HealFilm (2021)"
    dl_dir.mkdir(parents=True)
    media_dir.mkdir(parents=True)
    src_file = dl_dir / "HealFilm.mkv"
    dest_file = media_dir / "HealFilm.mkv"
    src_file.write_bytes(b"H" * 3000)
    os.link(src_file, dest_file)
    st = os.lstat(src_file)

    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))
    insert_transfer_row(
        src=str(src_file), dest=str(dest_file), dest_storage="local", mode="link",
        title="HealFilm", year="2021", media_source="themoviedb", media_id="81001", date=old_date,
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="QB1", download_hash="heal_h1",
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
                return 401, {"error": "admin_required", "message": "需要 Plex 服务器管理员权限"}
            return 200, {"status": "usable", "size": 4000}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    def _ms_helper():
        sec = SimpleNamespace(key="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])
        inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier="mid-heal"), _libraries=[sec])
        conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": current_token[0]})
        svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
        return SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})

    qb = FakeDownloaderClient(
        torrents=[{"hash": "heal_h1", "name": "HealFilm", "size": 3000, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_dir), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"heal_h1": [{"id": 0, "name": "HealFilm/HealFilm.mkv", "size": 3000, "priority": 1}]},
    )
    dl = DownloaderClient(helper_factory=lambda: FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)}))
    plugin, _, _, sched = make_plugin(
        handler, clock=clock, downloader_client=dl,
        ms_helper_factory=_ms_helper, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None),
    )
    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 7})
    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7)))

    plugin._release.run_cycle(trigger="manual")
    assert seen_check_tokens == ["USER_TOK"]
    assert dest_file.exists()
    atts = plugin.get_status().linked_cleanup.attention_items
    admin_att = next((a for a in atts if a.item_id == "release_admin_required"), None)
    assert admin_att is not None and admin_att.category == "admin_required" and admin_att.retryable is True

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
    """验证 429 quiet_hours、unsafe 类别对齐与带 .srt 的网盘较小项「仍然释放」一并清字幕整理记录。"""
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

    clock.advance(901.0)
    mode[0] = "unsafe"
    rel.run_cycle(trigger="scheduled")
    assert any(a.category == "unsafe" for a in store.list_attention())
    assert dest_file.exists()

    clock.advance(3601.0)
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

    p2_jobs = store.list_jobs(kinds=frozenset({"release_phase2"}))
    assert len(p2_jobs) == 1
    tenet_detached[0] = True
    clock.advance(20.0)
    assert rel.process_phase2_job(p2_jobs[0].job_id) is True
    assert fetch_transfer_by_id(hid_vid) is None
    assert fetch_transfer_by_id(hid_srt) is None


def test_release_multi_episode_same_strm_size_dedup_and_library_new_wakeup(tmp_path: Path) -> None:
    """单文件多集（S01E01-E02）全员 STRM 才释放、同 STRM 路径不重复叠加大小、library.new 清冷却即时唤醒。"""
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    dl_dir = tmp_path / "downloads" / "DoubleEp"
    tv_dir = tmp_path / "tv" / "DoubleEp" / "Season 01"
    dl_dir.mkdir(parents=True)
    tv_dir.mkdir(parents=True)
    src_multi = dl_dir / "DoubleEp.S01E01-E02.mkv"
    multi_file = tv_dir / "DoubleEp.S01E01-E02.mkv"
    src_multi.write_bytes(b"E" * 4000)
    os.link(src_multi, multi_file)
    st = os.lstat(src_multi)
    insert_transfer_row(
        src=str(src_multi), dest=str(multi_file), dest_storage="local", mode="link",
        type="电视剧", title="DoubleEp", year="2023", media_source="themoviedb", media_id="9001",
        seasons="S01", episodes="E01-E02", date=old_date,
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="QB1", download_hash="dbl_h1",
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
                ep2_media.append({"id": 4, "Part": [{"id": 202, "file": "/strm/tv/DoubleEp/S01/DoubleEp.S01E01-E02.strm", "size": 2500}]})
            return 200, {"MediaContainer": {"totalSize": 2, "Metadata": [
                {"ratingKey": "91", "grandparentRatingKey": "90", "parentIndex": 1, "index": 1, "Media": [
                    {"id": 1, "Part": [{"id": 101, "file": str(multi_file), "size": 4000}]},
                    {"id": 3, "Part": [{"id": 201, "file": "/strm/tv/DoubleEp/S01/DoubleEp.S01E01-E02.strm", "size": 2500}]},
                ]},
                {"ratingKey": "92", "grandparentRatingKey": "90", "parentIndex": 1, "index": 2, "Media": ep2_media},
            ]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[{"hash": "dbl_h1", "name": "DoubleEp", "size": 4000, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_dir), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"dbl_h1": [{"id": 0, "name": "DoubleEp/DoubleEp.S01E01-E02.mkv", "size": 4000, "priority": 1}]},
    )
    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="2", title="TV", type="show", locations=[str(tmp_path / "tv"), "/strm/tv"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    dl = DownloaderClient(helper_factory=lambda: FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)}))
    ds = DeleteSync(plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: ((str(tmp_path / "tv"),), ()), schedule_once=lambda *a: True, clock=clock)
    cleanup = LocalCleanup(store=store, downloaders=dl, delete_sync=ds, servers_provider=lambda: [srv], roots_provider=lambda: (str(tmp_path / "downloads"), str(tmp_path / "tv")), media_roots_provider=lambda: (str(tmp_path / "tv"),), exclude_words_provider=lambda: (), schedule_once=lambda *a: True, clock=clock)
    rel = ReleaseLocal(
        store=store, plex_api=api, downloaders=dl, cleanup=cleanup, delete_sync=ds,
        notifier=Notifier(post_message_fn=lambda **kw: None),
        servers_provider=lambda: ([srv], {"MainPlex": ep}), media_roots_provider=lambda: (str(tmp_path / "tv"),),
        download_roots_provider=lambda: (str(tmp_path / "downloads"),), exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7)
    rel.confirm_release(min_seeding_days=7)

    rel.run_cycle(trigger="scheduled")
    assert multi_file.exists() and checked_pairs == []
    assert len(rel._cooldown_until) == 1

    ep2_has_strm[0] = True
    rel.notify_library_new({"Extra": {"guids": ["tmdb://9001"]}, "Metadata": {"grandparentTitle": "DoubleEp"}})
    assert rel._cooldown_until == {}

    rel.run_cycle(trigger="scheduled")
    assert (201, 101) in checked_pairs and (202, 102) in checked_pairs
    assert multi_file.exists()
    assert len(rel.get_status().small_confirm_items) == 1
    assert rel.get_status().small_confirm_items[0].cloud_size == 2500


def test_release_offline_roots_upgrade_guard_subtitle_pack_and_phase2_retry_same_inode(tmp_path: Path) -> None:
    """
    综合回归：
    1. 同目录根离线下载器退避护 H&R，无关目录根不挡在线释放；
    2. 洗版同 dest（旧 30 天 + 新 1 天带 H&R）绝不删新版本文件；
    3. Phase 1 unlink 失败（media_unlinked=False，原 inode 仍在）-> Phase 2 补删并一并清外挂字幕整理记录；
    4. 整季包删掉 E01 后剩余 E02 照常释放；任一集保留本地时整组排除预览。
    """
    clock = FakeClock(1766700000.0)
    d30 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 30 * 86400))
    d10 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))
    d1 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 1 * 86400))

    shared_root = tmp_path / "downloads" / "shared"
    other_root = tmp_path / "downloads" / "unrelated"
    media_root = tmp_path / "media"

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
    insert_transfer_row(src=str(up_dl_old / "UpFilm.mkv"), dest=str(up_dest), dest_storage="local", mode="link", title="UpFilm", year="2020", media_source="themoviedb", media_id="61001", date=d30, downloader="QB_On", download_hash="up_old")
    insert_transfer_row(src=str(up_src_new), dest=str(up_dest), dest_storage="local", mode="link", title="UpFilm", year="2020", media_source="themoviedb", media_id="61001", date=d1, src_fileitem={"size": st_up.st_size, "fileid": f"{st_up.st_dev}:{st_up.st_ino}"}, downloader="QB_On", download_hash="up_hr")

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
            {"hash": "up_old", "name": "UpFilm_Old", "size": 4000, "save_path": str(shared_root), "content_path": str(up_dl_old), "completion_on": int(clock.now - 30 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "up_hr", "name": "UpFilm", "size": 4000, "save_path": str(shared_root), "content_path": str(up_dl_new), "completion_on": int(clock.now - 86400), "amount_left": 0, "state": "uploading", "tags": "H&R"},
            {"hash": "sub_h1", "name": "SubMovie", "size": 4130, "save_path": str(shared_root), "content_path": str(sub_dl), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "pack2", "name": "TwoPack", "size": 6000, "save_path": str(shared_root), "content_path": str(pk_dl), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "up_old": [{"id": 0, "name": "Up_Old/UpFilm.mkv", "size": 4000, "priority": 1}],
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

    # 1. 同目录根离线下载器 -> 暂缓释放
    store.record_downloader_roots("QB_Off", [str(shared_root)])
    rel.confirm_release(min_seeding_days=7)
    rel.run_cycle(trigger="manual")
    assert up_dest.exists() and up_src_new.exists()
    assert sub_dest_vid.exists()

    # 2. 改为无关目录根 -> 预览排除含 kept 的 TwoShow，允许 SubMovie 进入释放
    store._dl_roots["QB_Off"] = [str(other_root)]
    store.update_release_state(lambda s: s["kept_unit_keys"].append("tv:themoviedb:61003:S01:E02"))
    rel.build_preview_snapshot(7)
    prev_titles = [g.title for g in rel.get_preview(min_seeding_days=7).groups]
    assert "TwoShow" not in prev_titles and "SubMovie" in prev_titles
    store.update_release_state(lambda s: s["kept_unit_keys"].clear())

    # 3. 模拟 Phase 1 unlink 抛 OSError（media_unlinked=False，原 inode 仍在盘上）
    clock.advance(601.0)
    with patch("os.unlink", side_effect=OSError("disk busy")):
        rel.run_cycle(trigger="manual")
    assert up_dest.exists() and up_src_new.exists()
    assert sub_dest_vid.exists(), "Phase 1 遇磁盘忙时原文件留在盘上"
    p2_job = store.list_jobs(kinds=frozenset({"release_phase2"}))[0]
    assert p2_job.payload["files"][0]["media_unlinked"] is False

    # Phase 2 遇磁盘仍忙 -> 退避 600s 且以 disk_offline 出现在待处理列表
    with patch("os.unlink", side_effect=OSError("disk busy")):
        assert rel.process_phase2_job(p2_job.job_id) is False
    stuck = store.get_job(p2_job.job_id)
    assert stuck is not None and stuck.category == "disk_offline" and (stuck.retry_after - clock.now) >= 599.0
    assert any(t.job_id == p2_job.job_id for t in cleanup.get_status().tasks)

    # 4. 恢复磁盘 -> Phase 2 按原 inode 补删成功（不写 last_reason），摘除后一并清字幕记录
    assert rel.process_phase2_job(p2_job.job_id) is False
    assert not sub_dest_vid.exists()
    p2_after_retry = store.get_job(p2_job.job_id)
    assert p2_after_retry is not None and p2_after_retry.last_reason is None
    sub_detached[0] = True
    clock.advance(20.0)
    assert rel.process_phase2_job(p2_job.job_id) is True
    assert fetch_transfer_by_id(hid_sub_vid) is None
    assert fetch_transfer_by_id(hid_sub_srt) is None

    # 5. 删掉 TwoShow E01 并取消勾选后停止播放 -> 剩余 E02 正常释放
    TransferHistoryOper().delete(hid_e1)
    qb_on.files_by_hash["pack2"][0]["priority"] = 0
    pack_playing[0] = False
    clock.advance(601.0)
    rel.run_cycle(trigger="scheduled")
    assert not e2_dst.exists()


def test_release_cross_downloader_closure_playback_avoid_multi_strm_fallback_and_restore_kept(tmp_path: Path) -> None:
    """跨下载器多辅种传递闭包（按最晚做满、全员无 H&R）、在播避让、多 STRM 坏链回退与恢复保留。"""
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
    os.link(src1, dest)  # st_nlink == 3（含跨目录硬链接辅种 src2，触发 find_hardlink_matches 发现 QB2）
    assert os.lstat(src1).st_nlink == 3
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
        torrents=[{"hash": "b2", "name": "Blade.XSeed", "size": 4000, "save_path": str(tmp_path / "downloads" / "dl2"), "content_path": str(dl2), "completion_on": qb2_done_ts[0], "amount_left": 0, "state": "uploading", "tags": "H&R"}],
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

    # QB2 带 H&R 且未满期 -> 传递闭包阻断整组
    rel.run_cycle(trigger="scheduled")
    assert dest.exists() and checked_strms == []

    # 去掉 H&R 但仍未满期 -> 仍等待
    qb2.torrents[0]["tags"] = ""
    clock.advance(700.0)
    rel.run_cycle(trigger="scheduled")
    assert dest.exists() and checked_strms == []

    # QB2 满期但正在播放 -> 冷却 600s 避让
    qb2.torrents[0]["completion_on"] = int(clock.now - 8 * 86400)
    rel.run_cycle(trigger="scheduled")
    assert dest.exists() and checked_strms == []

    # 停止播放并过冷却 -> 自动试 501（坏链）再试 502（可用）并释放
    playing[0] = False
    clock.advance(700.0)
    rel.run_cycle(trigger="scheduled")
    assert checked_strms == [501, 502]
    assert not dest.exists()


def test_release_only_deferred_cross_seed_runs_without_linked_cleanup_and_403_attentions(tmp_path: Path) -> None:
    """
    Carbon §3 & §4.1 回归：
    1. 仅开启 release_local_enabled（linked_cleanup_enabled=False）时，释放本地产生的 deferred_cross_seed
       携带 source='release_local'，下载器恢复后由 cleanup.process_due_jobs 正常补清，不永久卡死；
    2. 403 unclaimed 与 403 secure_required 挂 manual_check 提示并停止本轮空转，点击重试可自愈。
    """
    clock = FakeClock(1766700000.0)
    d10 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    dl_on_dir = tmp_path / "downloads" / "on" / "OnlyRel"
    dl_off_dir = tmp_path / "downloads" / "off" / "OnlyRel_XS"
    media_dir = tmp_path / "media" / "OnlyRel (2022)"
    for d in (dl_on_dir, dl_off_dir, media_dir):
        d.mkdir(parents=True)
    src_on = dl_on_dir / "OnlyRel.mkv"
    src_on.write_bytes(b"R" * 4096)
    src_off = dl_off_dir / "OnlyRel.XS.mkv"
    os.link(src_on, src_off)
    dest = media_dir / "OnlyRel.mkv"
    dest.write_bytes(b"R" * 4096)
    st = os.lstat(src_on)
    insert_transfer_row(
        src=str(src_on), dest=str(dest), dest_storage="local", title="OnlyRel", year="2022",
        media_source="themoviedb", media_id="92001", date=d10,
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="QB_On", download_hash="orel1",
    )

    check_mode = ["unclaimed"]
    detached = [False]

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "mid-rel"}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Movies", "type": "movie", "Location": [{"path": str(tmp_path / "media")}, {"path": "/strm"}]}]}}
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            ml = [{"id": 2, "Part": [{"id": 9202, "file": "/strm/OnlyRel.strm", "size": 5000}]}]
            if not detached[0]:
                ml.insert(0, {"id": 1, "Part": [{"id": 9201, "file": str(dest), "size": 4096}]})
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "920", "title": "OnlyRel", "year": 2022, "Guid": [{"id": "tmdb://92001"}], "Media": ml,
            }]}}
        if path == "/cirvel/api/v1/strm/check":
            if check_mode[0] == "unclaimed":
                return 403, {"error": "unclaimed", "message": "server unclaimed"}
            if check_mode[0] == "secure_required":
                return 403, {"error": "secure_required", "message": "https required"}
            return 200, {"status": "usable", "size": 5000}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb_on = FakeDownloaderClient(
        torrents=[{"hash": "orel1", "name": "OnlyRel", "size": 4096, "save_path": str(tmp_path / "downloads" / "on"), "content_path": str(dl_on_dir), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"orel1": [{"id": 0, "name": "OnlyRel/OnlyRel.mkv", "size": 4096, "priority": 1}]},
        online=True,
    )
    qb_off = FakeDownloaderClient(
        torrents=[{"hash": "orel_xs", "name": "OnlyRel.XS", "size": 4096, "save_path": str(tmp_path / "downloads" / "off"), "content_path": str(dl_off_dir), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"orel_xs": [{"id": 0, "name": "OnlyRel_XS/OnlyRel.XS.mkv", "size": 4096, "priority": 1}]},
        online=False,
    )
    helper = FakeDownloaderHelper({
        "QB_On": ("qbittorrent", qb_on, True),
        "QB_Off": ("qbittorrent", qb_off, True),
    })

    def _remove(*, hashs: str, delete_file: bool, downloader: str) -> bool:
        cli = qb_on if downloader == "QB_On" else qb_off
        return cli.delete_torrents(delete_file=delete_file, ids=hashs)

    def _ms_helper():
        sec = SimpleNamespace(key="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])
        inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier="mid-rel"), _libraries=[sec])
        conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "ADMIN"})
        svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
        return SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})

    dl = DownloaderClient(helper_factory=lambda: helper, remove_torrents_fn=_remove)
    plugin, _, _, sched = make_plugin(
        handler, clock=clock, downloader_client=dl,
        ms_helper_factory=_ms_helper, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None),
    )
    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "linked_cleanup_enabled": False,
        "release_local_enabled": True,
        "release_local_min_days": 7,
    })
    plugin._store.record_downloader_roots("QB_Off", [str(tmp_path / "downloads" / "off")])
    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7)))

    # 1. 403 unclaimed -> 挂 manual_check 提示
    plugin._release.run_cycle(trigger="manual")
    assert any(a.item_id == "release_unclaimed" and a.category == "manual_check" and a.retryable for a in plugin.get_status().linked_cleanup.attention_items)

    # 2. 403 secure_required -> 挂 manual_check 提示
    check_mode[0] = "secure_required"
    plugin._release.run_cycle(trigger="manual")
    assert any(a.item_id == "release_secure_required" and a.category == "manual_check" and a.retryable for a in plugin.get_status().linked_cleanup.attention_items)

    # 3. 恢复 200 并通过 api_retry_task 触发 -> 清除 403 提示并进入 Phase 1/2
    check_mode[0] = "ok"
    sched.clear()
    assert plugin.api_retry_task(CleanupTaskActionRequest(task_id="release_secure_required")).success is True
    retry_fns = [fn for jid, fn, _, _ in sched if jid == JOB_ID_RELEASE_MANUAL]
    assert len(retry_fns) == 1
    retry_fns[0]()
    assert not dest.exists()
    atts_after = {a.item_id for a in plugin.get_status().linked_cleanup.attention_items}
    assert "release_unclaimed" not in atts_after and "release_secure_required" not in atts_after

    # 4. 推进 Phase 2：QB_On 清理，为无关离线的 QB_Off 登记 source='release_local' 的 deferred_cross_seed
    p2_job = plugin._store.list_jobs(kinds=frozenset({"release_phase2"}))[0]
    detached[0] = True
    clock.advance(20.0)
    assert plugin._release.process_phase2_job(p2_job.job_id) is True
    assert not src_on.exists() and qb_on.removed_hashes == [("orel1", False)]
    xseed_jobs = plugin._store.list_jobs(kinds=frozenset({"deferred_cross_seed"}))
    assert len(xseed_jobs) == 1 and xseed_jobs[0].payload.get("source") == "release_local"

    # 5. QB_Off 恢复上线，尽管 linked_cleanup_enabled=False，周期清理仍自动补清 QB_Off 辅种与异目录硬链接！
    assert plugin._cleanup.enabled is False and plugin._release.enabled is True
    qb_off.online = True
    clock.advance(601.0)
    plugin._cleanup.process_due_jobs()
    assert qb_off.removed_hashes == [("orel_xs", False)]
    assert not src_off.exists()
    assert plugin._store.list_jobs(kinds=frozenset({"deferred_cross_seed"})) == []
    plugin.stop_service()
