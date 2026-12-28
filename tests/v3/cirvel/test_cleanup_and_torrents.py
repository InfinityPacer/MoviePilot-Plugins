"""
本地联动清理、持锁删种顺序、rTorrent 单集保护、内部删表与离线辅种补清（B5-8A）单测。
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

from app.db.oper.transferhistory import TransferHistoryOper
from app.plugins.cirvel.cleanup import LocalCleanupManager
from app.plugins.cirvel.delete_sync import DeleteSyncManager
from app.plugins.cirvel.history_query import delete_local_transfer_record, fetch_transfer_by_id
from app.plugins.cirvel.schemas import IntegrationEvent, IntegrationEventItem, IntegrationEventPart
from app.plugins.cirvel.state_store import CirvelStateStore
from app.plugins.cirvel.torrents import DownloaderBridge
from tests.v3.cirvel._helpers import FakeClock, FakeDownloaderClient, FakeDownloaderHelper, insert_transfer_row, make_test_gateway


def _make_cleanup(
    tmp_path: Path,
    *,
    dl_helper: FakeDownloaderHelper,
    remove_torrents_fn: Any,
    clock: FakeClock,
    store_dict: dict[str, Any] | None = None,
) -> tuple[LocalCleanupManager, CirvelStateStore, dict[str, Any]]:
    data = store_dict if store_dict is not None else {}
    store = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    bridge = DownloaderBridge(
        helper_factory=lambda: dl_helper,
        remove_torrents_fn=remove_torrents_fn,
        on_roots_observed=store.record_downloader_roots,
    )
    gw, _ = make_test_gateway(lambda *a: (200, {}))
    ds = DeleteSyncManager(
        gateway=gw, store=store, servers_provider=lambda: ([], {}),
        roots_provider=lambda: ((str(tmp_path / "media"),), ()),
        schedule_once=lambda *a: True, clock=clock,
    )
    mgr = LocalCleanupManager(
        store=store, downloaders=bridge, delete_sync=ds,
        servers_provider=lambda: (),
        roots_provider=lambda: (str(tmp_path / "downloads"), str(tmp_path / "media")),
        media_roots_provider=lambda: (str(tmp_path / "media"),),
        exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock,
    )
    mgr.configure(enabled=True, protected_tags=["H&R"])
    return mgr, store, data


def test_bug2_remove_torrent_via_chain_before_unlink_and_local_history_only(tmp_path: Path) -> None:
    """Bug ②：整包清理严格先调 ChainBase.remove_torrents(delete_file=False)，再 unlink 源文件，最后只删本地整理记录不碰网盘记录。"""
    dl_dir = tmp_path / "downloads" / "Interstellar"
    media_dir = tmp_path / "media" / "Interstellar (2014)"
    dl_dir.mkdir(parents=True)
    media_dir.mkdir(parents=True)
    src_file = dl_dir / "Interstellar.mkv"
    src_file.write_bytes(b"x" * 2048)
    dest_file = media_dir / "Interstellar.mkv"
    # 模拟 Plex 已删本地媒体文件，留着同目录非空确保目录可读
    (media_dir / "other.strm").write_text("http://example/1", encoding="utf-8")

    st = os.lstat(src_file)
    local_hid = insert_transfer_row(
        src=str(src_file), dest=str(dest_file), dest_storage="local",
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        dest_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:999"},
        downloader="QB1", download_hash="aabb11",
    )
    cloud_hid = insert_transfer_row(
        src=str(dl_dir / "cloud_copy.mkv"), dest="/cloud/Interstellar (2014)/Interstellar.mkv",
        dest_storage="115", downloader="QB1", download_hash="aabb11",
    )

    events_order: list[str] = []
    qb = FakeDownloaderClient(
        torrents=[{"hash": "aabb11", "name": "Interstellar", "size": 2048, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_dir), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"aabb11": [{"id": 0, "name": "Interstellar/Interstellar.mkv", "size": 2048, "priority": 1}]},
    )
    helper = FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)})

    def fake_chain_remove(*, hashs: str, delete_file: bool, downloader: str) -> bool:
        assert delete_file is False
        # 关键断言：删种时源文件必须仍在磁盘上（先删种再 unlink）！
        assert src_file.exists(), "必须先移除种子再 unlink 源文件"
        events_order.append(f"remove_torrent:{downloader}:{hashs}")
        return qb.delete_torrents(delete_file=False, ids=hashs)

    orig_unlink = os.unlink

    def spy_unlink(path: Any) -> None:
        events_order.append(f"unlink:{Path(path).name}")
        orig_unlink(path)

    clock = FakeClock()
    mgr, store, _ = _make_cleanup(tmp_path, dl_helper=helper, remove_torrents_fn=fake_chain_remove, clock=clock)
    ev = IntegrationEvent(
        event_id="ev-1", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="Interstellar", year=2014, guids=["tmdb://157336"]),
        deleted_parts=[IntegrationEventPart(path=str(dest_file), kind="local", size=2048)],
    )
    jobs = mgr.build_plex_delete_jobs("id:s1", ev)
    assert len(jobs) == 1
    store.put_job(jobs[0])

    with patch("os.unlink", side_effect=spy_unlink):
        mgr.process_due_jobs()

    assert events_order == ["remove_torrent:QB1:aabb11", "unlink:Interstellar.mkv"]
    assert not src_file.exists()
    assert not dl_dir.exists()  # 专属空目录已清理
    # 本地整理记录已内部删除，网盘整理记录完好无损！
    assert fetch_transfer_by_id(local_hid) is None
    assert fetch_transfer_by_id(cloud_hid) is not None
    # 明确验证内部删表拒绝删网盘记录
    assert delete_local_transfer_record(cloud_hid) is False
    assert fetch_transfer_by_id(cloud_hid) is not None


def test_bug2_single_episode_unwanted_holds_lock_and_rtorrent_retains_source(tmp_path: Path) -> None:
    """Bug ②：qB 整季删单集显式持 downloader_task_locks.hold 后再 unlink；rTorrent 整季删单集不取消勾选且保留源文件避免停种。"""
    dl_qb = tmp_path / "downloads" / "qb_pack"
    dl_rt = tmp_path / "downloads" / "rt_pack"
    media_dir = tmp_path / "media" / "Show" / "Season 01"
    for d in (dl_qb, dl_rt, media_dir):
        d.mkdir(parents=True)
    ep1_qb = dl_qb / "S01E01.mkv"
    ep2_qb = dl_qb / "S01E02.mkv"
    ep1_rt = dl_rt / "S01E01.mkv"
    ep2_rt = dl_rt / "S01E02.mkv"
    for f in (ep1_qb, ep2_qb, ep1_rt, ep2_rt):
        f.write_bytes(b"v" * 4096)
    (media_dir / "S01E02.mkv").write_bytes(b"v" * 4096)

    # 1. qB 场景：显式持锁取消勾选后再 unlink
    st_qb = os.lstat(ep1_qb)
    hid_qb = insert_transfer_row(
        src=str(ep1_qb), dest=str(media_dir / "S01E01.mkv"), dest_storage="local", type="电视剧", title="Show",
        media_source="themoviedb", media_id="555", seasons="S01", episodes="E01",
        src_fileitem={"size": st_qb.st_size, "fileid": f"{st_qb.st_dev}:{st_qb.st_ino}"},
        downloader="QB1", download_hash="qbh1",
    )
    qb = FakeDownloaderClient(
        torrents=[{"hash": "qbh1", "name": "Show.S01", "size": 8192, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_qb), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"qbh1": [{"id": 0, "name": "qb_pack/S01E01.mkv", "size": 4096, "priority": 1}, {"id": 1, "name": "qb_pack/S01E02.mkv", "size": 4096, "priority": 1}]},
    )
    held_keys: list[list[str]] = []

    @contextmanager
    def spy_hold(keys):
        held_keys.append(list(keys))
        assert ep1_qb.exists(), "取消勾选持锁时源文件必须尚未被 unlink"
        yield

    mgr_qb, store_qb, _ = _make_cleanup(tmp_path, dl_helper=FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)}), remove_torrents_fn=lambda **kw: True, clock=FakeClock())
    ev_qb = IntegrationEvent(event_id="ev-qb-ep1", type="media.deleted", time=1766700000, item=IntegrationEventItem(type="episode", show_title="Show", season=1, episode=1, guids=["tmdb://555"]), deleted_parts=[IntegrationEventPart(path=str(media_dir / "S01E01.mkv"), kind="local", size=4096)])
    for j in mgr_qb.build_plex_delete_jobs("id:s1", ev_qb):
        store_qb.put_job(j)
    with patch("app.plugins.cirvel.torrents.downloader_task_locks.hold", side_effect=spy_hold):
        mgr_qb.process_due_jobs()

    assert held_keys == [["qbh1"]]
    assert qb.unwanted_calls == [("qbh1", [0])]
    assert not ep1_qb.exists()
    assert ep2_qb.exists()
    assert fetch_transfer_by_id(hid_qb) is None

    # 2. rTorrent 场景：整季包删单集不做取消勾选且保留源文件避免停种
    media_rt = tmp_path / "media" / "RTShow" / "Season 01"
    media_rt.mkdir(parents=True)
    (media_rt / "S01E02.mkv").write_bytes(b"v" * 4096)
    st_rt = os.lstat(ep1_rt)
    insert_transfer_row(
        src=str(ep1_rt), dest=str(media_rt / "S01E01.mkv"), dest_storage="local", type="电视剧", title="RTShow",
        media_source="themoviedb", media_id="666", seasons="S01", episodes="E01",
        src_fileitem={"size": st_rt.st_size, "fileid": f"{st_rt.st_dev}:{st_rt.st_ino}"},
        downloader="RT1", download_hash="rth1",
    )
    rt = FakeDownloaderClient(
        torrents=[{"hash": "rth1", "name": "rt_pack", "size": 8192, "save_path": str(dl_rt), "content_path": str(dl_rt), "complete": "1", "tags": ""}],
        files_by_hash={"rth1": [{"id": 0, "name": "S01E01.mkv", "size": 4096, "priority": 1}, {"id": 1, "name": "S01E02.mkv", "size": 4096, "priority": 1}]},
        dl_type="rtorrent",
    )
    mgr_rt, store_rt, _ = _make_cleanup(tmp_path, dl_helper=FakeDownloaderHelper({"RT1": ("rtorrent", rt, True)}), remove_torrents_fn=lambda **kw: True, clock=FakeClock())
    ev_rt = IntegrationEvent(event_id="ev-rt-ep1", type="media.deleted", time=1766700000, item=IntegrationEventItem(type="episode", show_title="RTShow", season=1, episode=1, guids=["tmdb://666"]), deleted_parts=[IntegrationEventPart(path=str(media_rt / "S01E01.mkv"), kind="local", size=4096)])
    for j in mgr_rt.build_plex_delete_jobs("id:s1", ev_rt):
        store_rt.put_job(j)
    mgr_rt.process_due_jobs()

    assert rt.unwanted_calls == []
    assert rt.removed_hashes == []
    assert ep1_rt.exists(), "rTorrent 整季包删单集在整包删完前必须保留源文件避免停种"


def test_bug3_b5_8a_offline_cross_seed_deferred_and_different_dir_hardlink_cleanup(tmp_path: Path) -> None:
    """Bug ③ (B5-8A)：无关辅种下载器离线时不阻塞在线清理，上线后按 (dev, ino) 核对并清理异目录硬链接辅种。"""
    dir_online = tmp_path / "downloads" / "dl1" / "Dune"
    dir_offline = tmp_path / "downloads" / "dl2_other" / "Dune_XSeed"
    media_dir = tmp_path / "media" / "Dune (2021)"
    for d in (dir_online, dir_offline, media_dir):
        d.mkdir(parents=True)
    src_online = dir_online / "Dune.mkv"
    src_online.write_bytes(b"D" * 3072)
    # 异目录硬链接辅种（相同 st_dev, st_ino，不同目录和文件名）
    src_offline_hl = dir_offline / "Dune.AltName.mkv"
    os.link(src_online, src_offline_hl)
    (media_dir / "keep.strm").write_text("http://example/dune", encoding="utf-8")

    st = os.lstat(src_online)
    insert_transfer_row(
        src=str(src_online), dest=str(media_dir / "Dune.mkv"), dest_storage="local", title="Dune", year="2021",
        media_source="themoviedb", media_id="438631",
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="DL_Online", download_hash="on11",
    )

    dl_on = FakeDownloaderClient(
        torrents=[{"hash": "on11", "name": "Dune.2021", "size": 3072, "save_path": str(tmp_path / "downloads" / "dl1"), "content_path": str(dir_online), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"on11": [{"id": 0, "name": "Dune/Dune.mkv", "size": 3072, "priority": 1}]},
        online=True,
    )
    dl_off = FakeDownloaderClient(
        torrents=[{"hash": "off22", "name": "Dune.OtherName", "size": 3072, "save_path": str(tmp_path / "downloads" / "dl2_other"), "content_path": str(dir_offline), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"off22": [{"id": 0, "name": "Dune_XSeed/Dune.AltName.mkv", "size": 3072, "priority": 1}]},
        online=False,
    )
    helper = FakeDownloaderHelper({"DL_Online": ("qbittorrent", dl_on, True), "DL_Offline": ("qbittorrent", dl_off, True)})

    def _remove(*, hashs: str, delete_file: bool, downloader: str) -> bool:
        cli = dl_on if downloader == "DL_Online" else dl_off
        return cli.delete_torrents(delete_file=delete_file, ids=hashs)

    clock = FakeClock()
    mgr, store, _ = _make_cleanup(tmp_path, dl_helper=helper, remove_torrents_fn=_remove, clock=clock)
    # 预先记录 DL_Offline 曾在线过
    store.record_downloader_roots("DL_Offline", [str(tmp_path / "downloads" / "dl2_other")])

    ev = IntegrationEvent(
        event_id="ev-dune", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="Dune", year=2021, guids=["tmdb://438631"]),
        deleted_parts=[IntegrationEventPart(path=str(media_dir / "Dune.mkv"), kind="local", size=3072)],
    )
    for j in mgr.build_plex_delete_jobs("id:s1", ev):
        store.put_job(j)

    # 1. DL_Offline 离线：在线侧立刻清完，同时写 deferred_cross_seed 进 pending_jobs
    mgr.process_due_jobs()
    assert not src_online.exists()
    assert dl_on.removed_hashes == [("on11", False)]
    assert src_offline_hl.exists()  # 离线侧尚未处理
    xseed_jobs = store.list_jobs(kinds=frozenset({"deferred_cross_seed"}))
    assert len(xseed_jobs) == 1
    assert xseed_jobs[0].payload["offline_downloaders"] == ["DL_Offline"]
    assert xseed_jobs[0].payload["src_dev"] == st.st_dev
    assert xseed_jobs[0].payload["src_ino"] == st.st_ino

    # 2. DL_Offline 恢复上线并到重试时间 -> 按 (dev, ino) 精准匹配异目录硬链接辅种并移除种子 + 删硬链接！
    dl_off.online = True
    clock.advance(601.0)
    mgr.process_due_jobs()
    assert dl_off.removed_hashes == [("off22", False)]
    assert not src_offline_hl.exists()
    assert store.list_jobs(kinds=frozenset({"deferred_cross_seed"})) == []


def test_protected_tag_defers_and_never_connected_offline_downloader_prompts(tmp_path: Path) -> None:
    """命中保护标签暂不删除、去掉后自动续做；从未连上过的离线下载器在待办里明确提示。"""
    dl_dir = tmp_path / "downloads" / "GuardFilm"
    media_dir = tmp_path / "media" / "GuardFilm (2022)"
    dl_dir.mkdir(parents=True)
    media_dir.mkdir(parents=True)
    src = dl_dir / "GuardFilm.mkv"
    src.write_bytes(b"G" * 2048)
    (media_dir / "keep.strm").write_text("http://example/g", encoding="utf-8")
    st = os.lstat(src)
    insert_transfer_row(
        src=str(src), dest=str(media_dir / "GuardFilm.mkv"), dest_storage="local",
        title="GuardFilm", year="2022", media_source="themoviedb", media_id="777",
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="QB1", download_hash="g11",
    )
    qb = FakeDownloaderClient(
        torrents=[{"hash": "g11", "name": "GuardFilm", "size": 2048, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_dir), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": "H&R"}],
        files_by_hash={"g11": [{"id": 0, "name": "GuardFilm/GuardFilm.mkv", "size": 2048, "priority": 1}]},
    )
    dl_never = FakeDownloaderClient(torrents=[], files_by_hash={}, online=False)
    helper = FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True), "NeverDL": ("qbittorrent", dl_never, True)})
    clock = FakeClock()
    mgr, store, _ = _make_cleanup(tmp_path, dl_helper=helper, remove_torrents_fn=lambda **kw: qb.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]), clock=clock)
    ev = IntegrationEvent(
        event_id="ev-guard", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="GuardFilm", year=2022, guids=["tmdb://777"]),
        deleted_parts=[IntegrationEventPart(path=str(media_dir / "GuardFilm.mkv"), kind="local", size=2048)],
    )
    for j in mgr.build_plex_delete_jobs("id:s1", ev):
        store.put_job(j)

    # 1. 命中保护标签 H&R -> 暂不删除，挂保护标签提示
    mgr.process_due_jobs()
    assert src.exists()
    assert any(a.category == "protected_tag" for a in mgr.get_status().attention_items)

    # 2. 去掉保护标签并到期 -> 在线侧立刻清理，且从未连上过的 NeverDL 明确提示
    qb.torrents[0]["tags"] = ""
    clock.advance(601.0)
    mgr.process_due_jobs()
    assert not src.exists()
    assert any("从未连接成功" in a.reason for a in mgr.get_status().attention_items)
