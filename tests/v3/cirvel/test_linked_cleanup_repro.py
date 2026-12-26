"""
联动清理边界场景回归、并发一致性与千种批量性能测试。

覆盖追加下载、花絮与屏蔽词、无记录合并动态、下载器离线写动态、并发收任务与执行、
忽略防写回、零进度重规划、在线读文件清单失败重试及 1000 个种子一次删 40 集压测。
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Optional
from unittest.mock import MagicMock, patch

import pytest
import requests
from requests.adapters import BaseAdapter

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.client import CirvelHttpClient
from app.plugins.cirvel.downloader_bridge import DownloaderBridge
from app.plugins.cirvel.linked_cleanup import LinkedCleanupManager
from app.plugins.cirvel.schemas import (
    IntegrationEvent,
    IntegrationEventItem,
    IntegrationEventPart,
    PlexLibraryInfo,
    PlexServerStatus,
)
from app.schemas.system import MediaServerConf

from tests.v3.cirvel.test_linked_cleanup import (
    _FakeDownloaderHelper,
    _FakeQbClient,
    _FakeTrClient,
    _FakeTrFile,
    _dispatch,
    _make_event,
    _make_manager,
    _seed_history,
    _write_file,
)


@pytest.fixture(autouse=True)
def _clean_db() -> None:
    TransferHistoryOper().truncate()
    DownloadHistoryOper().truncate_files()
    DownloadHistoryOper().truncate()


def test_appended_downloading_episode_with_tmp_ext_keeps_torrent(tmp_path: Path) -> None:
    """整季包加选 E02 正在下（.!qB）时删 E01：按下载器选中视频判断，保留种子与附带文件，E01 设不下载。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "tv"
    lib_root.mkdir(parents=True)

    pack = dl_root / "qb" / "AppendShow.S01"
    e1, e2_tmp, nfo = pack / "E01.mp4", pack / "E02.mp4.!qB", pack / "tvshow.nfo"
    _write_file(e1, b"E" * 2000)
    _write_file(e2_tmp, b"partial")
    _write_file(nfo, b"<tvshow/>")
    d1 = lib_root / "AppendShow (2025)" / "Season 01" / "AppendShow - S01E01.mp4"
    _write_file(d1, b"E" * 2000)
    hid1 = _seed_history(src=e1, dest=d1, mtype="电视剧", title="AppendShow", seasons="S01", episodes="E01", downloader="qb", download_hash="h-append")
    d1.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(
        thash="h-append", name="AppendShow.S01", save_path=(dl_root / "qb").as_posix(),
        files=[
            {"id": 0, "name": "AppendShow.S01/E01.mp4", "size": 2000, "priority": 1},
            {"id": 1, "name": "AppendShow.S01/E02.mp4", "size": 2000, "priority": 1},
            {"id": 2, "name": "AppendShow.S01/tvshow.nfo", "size": nfo.stat().st_size, "priority": 1},
        ],
        state="downloading", progress=0.5, amount_left=1000, completion_on=1700090000,
    )
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper)

    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-append", plex_path="/plex/AppendShow (2025)/Season 01/AppendShow - S01E01.mp4", size=2000, item_type="episode", show_title="AppendShow", season=1, episode=1)])
    assert not e1.exists() and TransferHistoryOper().get(hid1) is None
    assert "h-append" in qb.torrents and qb.set_files_calls == [("h-append", [0], 0)]
    assert nfo.exists() and e2_tmp.exists()


def test_short_transferred_episode_kept_while_untransferred_extras_cleaned(tmp_path: Path) -> None:
    """有成功整理记录的短正片与超十分之一未整理普通视频均保留种子；命中屏蔽词、常见花絮名或不到十分之一的未整理视频不拦移除。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "tv"
    lib_root.mkdir(parents=True)

    # 1. 不到十分之一但有成功整理记录的短正片 -> 必须保留种子
    pack = dl_root / "qb" / "ShortEp.S01"
    e1, e2_short = pack / "E01.mp4", pack / "E02.mp4"
    _write_file(e1, b"A" * 4000)
    _write_file(e2_short, b"B" * 200)  # < 4000 / 10，但有成功整理记录 -> 仍是正片
    d1 = lib_root / "ShortEp (2025)" / "Season 01" / "ShortEp - S01E01.mp4"
    d2 = lib_root / "ShortEp (2025)" / "Season 01" / "ShortEp - S01E02.mp4"
    _write_file(d1, b"A" * 4000)
    _write_file(d2, b"B" * 200)
    _seed_history(src=e1, dest=d1, mtype="电视剧", title="ShortEp", seasons="S01", episodes="E01", downloader="qb", download_hash="h-short")
    _seed_history(src=e2_short, dest=d2, mtype="电视剧", title="ShortEp", seasons="S01", episodes="E02", downloader="qb", download_hash="h-short")
    d1.unlink()

    # 2. 未整理但名字普通且大小占 20%（> 1/10，原 1/2 会误判）-> 现在仍算正片，保留种子
    pack2 = dl_root / "qb" / "QuarterEp.S01"
    q1, q2 = pack2 / "E01.mp4", pack2 / "E02.mp4"
    _write_file(q1, b"Q" * 4000)
    _write_file(q2, b"R" * 800)  # 20% >= 10%，且名字普通
    dq1 = lib_root / "QuarterEp (2025)" / "Season 01" / "QuarterEp - S01E01.mp4"
    _write_file(dq1, b"Q" * 4000)
    _seed_history(src=q1, dest=dq1, mtype="电视剧", title="QuarterEp", seasons="S01", episodes="E01", downloader="qb", download_hash="h-quarter")
    dq1.unlink()

    # 3. 命中 TransferExcludeWords、常见花絮目录名与不到十分之一的未整理视频 -> 均不算正片，移除种子并清干净
    pack3 = dl_root / "qb" / "BonusFilm"
    bf_main = pack3 / "BonusFilm.mp4"
    bf_word = pack3 / "BonusFilm.导演访谈.mp4"      # 占 30%，命中用户整理屏蔽词「导演访谈」
    bf_dir = pack3 / "SPs" / "NCOP01.mkv"           # 占 30%，命中常见花絮目录名 SPs
    bf_tiny = pack3 / "clip_99.mp4"                 # 占 5%（< 1/10）
    _write_file(bf_main, b"M" * 4000)
    _write_file(bf_word, b"W" * 1200)
    _write_file(bf_dir, b"D" * 1200)
    _write_file(bf_tiny, b"T" * 200)
    dbf = lib_root / "BonusFilm (2025)" / "BonusFilm (2025).mp4"
    _write_file(dbf, b"M" * 4000)
    _seed_history(src=bf_main, dest=dbf, title="BonusFilm", downloader="qb", download_hash="h-bonus")
    dbf.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-short", name="ShortEp.S01", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "ShortEp.S01/E01.mp4", "size": 4000, "priority": 1}, {"id": 1, "name": "ShortEp.S01/E02.mp4", "size": 200, "priority": 1}])
    qb.add_torrent(thash="h-quarter", name="QuarterEp.S01", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "QuarterEp.S01/E01.mp4", "size": 4000, "priority": 1}, {"id": 1, "name": "QuarterEp.S01/E02.mp4", "size": 800, "priority": 1}])
    qb.add_torrent(
        thash="h-bonus", name="BonusFilm", save_path=(dl_root / "qb").as_posix(),
        files=[
            {"id": 0, "name": "BonusFilm/BonusFilm.mp4", "size": 4000, "priority": 1},
            {"id": 1, "name": "BonusFilm/BonusFilm.导演访谈.mp4", "size": 1200, "priority": 1},
            {"id": 2, "name": "BonusFilm/SPs/NCOP01.mkv", "size": 1200, "priority": 1},
            {"id": 3, "name": "BonusFilm/clip_99.mp4", "size": 200, "priority": 1},
        ],
    )
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper, exclude_words=["导演访谈"])

    _dispatch(mgr, "id:srv1", [
        _make_event(event_id="ev-short", cursor=1, plex_path="/plex/ShortEp (2025)/Season 01/ShortEp - S01E01.mp4", size=4000, item_type="episode", show_title="ShortEp", season=1, episode=1),
        _make_event(event_id="ev-quarter", cursor=2, plex_path="/plex/QuarterEp (2025)/Season 01/QuarterEp - S01E01.mp4", size=4000, item_type="episode", show_title="QuarterEp", season=1, episode=1),
        _make_event(event_id="ev-bonus", cursor=3, plex_path="/plex/BonusFilm (2025)/BonusFilm (2025).mp4", size=4000),
    ])
    assert not e1.exists() and e2_short.exists() and "h-short" in qb.torrents
    assert not q1.exists() and q2.exists() and "h-quarter" in qb.torrents
    assert not pack3.exists() and "h-bonus" not in qb.torrents


def test_unmatched_history_goes_to_recent_merged_per_request_not_attention() -> None:
    """没有整理记录的写进最近动态，同一次删除请求合成一条，不进需要处理。"""
    helper = _FakeDownloaderHelper()
    mgr, _ = _make_manager(helper)

    def mk(ev_id: str, req_id: str, path: str, ep: int) -> IntegrationEvent:
        return IntegrationEvent(
            cursor=ep, event_id=ev_id, type="media.deleted", time=1766700000, request_id=req_id,
            item=IntegrationEventItem(type="episode", title=f"E0{ep}", show_title="UnmatchedShow", season=1, episode=ep, library_id="1"),
            deleted_parts=[IntegrationEventPart(path=path, kind="local", size=1000)],
        )

    _dispatch(mgr, "id:srv1", [
        mk("ev-u1", "req-season-del", "/plex/UnmatchedShow (2025)/Season 01/S01E01.mp4", 1),
        mk("ev-u2", "req-season-del", "/plex/UnmatchedShow (2025)/Season 01/S01E02.mp4", 2),
        mk("ev-u3", "req-season-del", "/plex/UnmatchedShow (2025)/Season 01/S01E03.mp4", 3),
        mk("ev-u4", "req-other-del", "/plex/OtherUnmatched (2025)/Season 01/S01E01.mp4", 4),
    ])
    status = mgr.get_status()
    assert status.attention_items == []
    assert len(status.recent_activities) == 2
    by_req = {a.activity_id: a for a in status.recent_activities}
    assert by_req["unmatched:id:srv1:req-season-del"].item_count == 3
    assert "3" in by_req["unmatched:id:srv1:req-season-del"].summary
    assert by_req["unmatched:id:srv1:req-other-del"].item_count == 1


def test_other_downloader_offline_still_cleans_primary_and_notes_offline(tmp_path: Path) -> None:
    """其他下载器离线时不进需要处理，把未处理说明写进本次最近动态；恢复后新动态不再带离线说明。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    src = dl_root / "qb" / "OfflineOther" / "OfflineOther.mp4"
    dest = lib_root / "OfflineOther (2025)" / "OfflineOther (2025).mp4"
    _write_file(src, b"offline-other-bytes")
    _write_file(dest, b"offline-other-bytes")
    hid = _seed_history(src=src, dest=dest, title="OfflineOther", downloader="qb", download_hash="h-oo")
    dest.unlink()

    src2 = dl_root / "qb" / "RecoverNext" / "RecoverNext.mp4"
    dest2 = lib_root / "RecoverNext (2025)" / "RecoverNext (2025).mp4"
    _write_file(src2, b"recover-next-bytes!")
    _write_file(dest2, b"recover-next-bytes!")
    hid2 = _seed_history(src=src2, dest=dest2, title="RecoverNext", downloader="qb", download_hash="h-oo2")
    dest2.unlink()

    qb, tr = _FakeQbClient(), _FakeTrClient()
    qb.add_torrent(thash="h-oo", name="OfflineOther", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "OfflineOther/OfflineOther.mp4", "size": src.stat().st_size, "priority": 1}])
    qb.add_torrent(thash="h-oo2", name="RecoverNext", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "RecoverNext/RecoverNext.mp4", "size": src2.stat().st_size, "priority": 1}])
    tr.error_flag = True

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    mgr, _ = _make_manager(helper)

    # 1. tr 离线时照常清 qb，不进需要处理，把离线说明写入本次最近动态
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-oo", cursor=1, plex_path="/plex/OfflineOther (2025)/OfflineOther (2025).mp4", size=src.stat().st_size)])
    assert not src.exists() and "h-oo" not in qb.torrents and TransferHistoryOper().get(hid) is None
    st1 = mgr.get_status()
    assert st1.attention_items == []
    assert "tr" in st1.recent_activities[0].summary and "离线" in st1.recent_activities[0].summary

    # 2. tr 恢复后下一次清理的动态不再带离线说明
    tr.error_flag = False
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-oo2", cursor=2, plex_path="/plex/RecoverNext (2025)/RecoverNext (2025).mp4", size=src2.stat().st_size)])
    assert not src2.exists() and "h-oo2" not in qb.torrents and TransferHistoryOper().get(hid2) is None
    assert "离线" not in mgr.get_status().recent_activities[0].summary


def test_old_history_without_mtime_or_fileid_cleans_by_size(tmp_path: Path) -> None:
    """放宽正常场景：没有修改时间与文件编号的旧整理记录，只要大小一致照常清理。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    src = dl_root / "old" / "OldRecord.mp4"
    dest = lib_root / "OldRecord (2018)" / "OldRecord (2018).mp4"
    _write_file(src, b"old-record-video-bytes", mtime=1700999999.0)
    _write_file(dest, b"old-record-video-bytes", mtime=1600000000.0)
    # 旧记录 src_fileitem / dest_fileitem 只有 size，没有 modify_time / modify_time_ns / fileid
    hid = _seed_history(
        src=src, dest=dest,
        src_fileitem={"storage": "local", "path": src.as_posix(), "size": src.stat().st_size},
        dest_fileitem={"storage": "local", "path": dest.as_posix(), "size": src.stat().st_size},
        title="OldRecord", downloader="qb", download_hash="h-oldrec",
    )
    dest.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-oldrec", name="OldRecord.mp4", save_path=(dl_root / "old").as_posix(), files=[{"id": 0, "name": "OldRecord.mp4", "size": src.stat().st_size, "priority": 1}])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper)

    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-oldrec", plex_path="/plex/OldRecord (2018)/OldRecord (2018).mp4", size=src.stat().st_size)])
    assert not src.exists() and "h-oldrec" not in qb.torrents and TransferHistoryOper().get(hid) is None


def test_already_deleted_source_with_empty_torrent_and_subdir_cleans_both(tmp_path: Path) -> None:
    """源文件早已删掉（含子目录已删），只剩空种子或无种子，均照常移除空种子并清整理记录。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"already-gone-bytes"

    # (a) 源文件已删，但 qB 里还剩一个空种子 -> 照常认出并移除空种子、清记录
    save_dir = dl_root / "qb"
    src1 = save_dir / "EmptySeed" / "EmptySeed.mp4"
    dest1 = lib_root / "EmptySeed (2025)" / "EmptySeed (2025).mp4"
    _write_file(src1, payload)
    _write_file(dest1, payload)
    hid1 = _seed_history(src=src1, dest=dest1, title="EmptySeed", downloader="qb", download_hash="h-empty")
    dest1.unlink()
    src1.unlink()

    # (b) 源文件和任务子目录和种子都早已删掉，下载根目录仍在 -> 照常清记录
    src2 = save_dir / "GoneAll" / "GoneAll.mp4"
    dest2 = lib_root / "GoneAll (2025)" / "GoneAll (2025).mp4"
    _write_file(src2, payload)
    _write_file(dest2, payload)
    hid2 = _seed_history(src=src2, dest=dest2, title="GoneAll", downloader="qb", download_hash="h-goneall")
    dest2.unlink()
    src2.unlink()
    src2.parent.rmdir()

    # (c) 0 选中文件（全部 priority=0）-> 直接移除种子不死循环
    src3 = save_dir / "ZeroSel" / "ZeroSel.mp4"
    dest3 = lib_root / "ZeroSel (2025)" / "ZeroSel (2025).mp4"
    _write_file(src3, payload)
    _write_file(dest3, payload)
    hid3 = _seed_history(src=src3, dest=dest3, title="ZeroSel", downloader="qb", download_hash="h-zero")
    dest3.unlink()
    src3.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-empty", name="EmptySeed", save_path=save_dir.as_posix(), files=[{"id": 0, "name": "EmptySeed/EmptySeed.mp4", "size": len(payload), "priority": 1}])
    qb.add_torrent(thash="h-zero", name="ZeroSel", save_path=save_dir.as_posix(), files=[{"id": 0, "name": "ZeroSel/ZeroSel.mp4", "size": len(payload), "priority": 0}])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper)

    _dispatch(mgr, "id:srv1", [
        _make_event(event_id="ev-e1", cursor=1, plex_path="/plex/EmptySeed (2025)/EmptySeed (2025).mp4", size=len(payload)),
        _make_event(event_id="ev-e2", cursor=2, plex_path="/plex/GoneAll (2025)/GoneAll (2025).mp4", size=len(payload)),
        _make_event(event_id="ev-e3", cursor=3, plex_path="/plex/ZeroSel (2025)/ZeroSel (2025).mp4", size=len(payload)),
    ])
    assert qb.torrents == {}
    assert TransferHistoryOper().get(hid1) is None and TransferHistoryOper().get(hid2) is None and TransferHistoryOper().get(hid3) is None


def test_path_matching_never_drops_below_two_levels_or_mixes_servers(tmp_path: Path) -> None:
    """路径匹配绝不少于两级，且剧集缩至两级只看事件所属那台 Plex 的库目录（含正反对照）。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media"
    lib_root.mkdir()
    payload = b"path-depth-bytes"

    # 反例：另一台服务器 srv-other 有库 /plex/B，事件来自 srv-main 删除 /plex/B/a.mp4，绝不能误删 /A/a.mp4
    src_a, dest_a = dl_root / "a" / "a.mp4", lib_root / "A" / "a.mp4"
    _write_file(src_a, payload)
    _write_file(dest_a, payload)
    hid_a = _seed_history(src=src_a, dest=dest_a, title="A", downloader=None, download_hash=None)
    dest_a.unlink()

    # 正例：事件所属服务器 srv-main 的剧集库为 /plex/tv，无季目录 /plex/tv/FlatShow/S01E01.mp4 降为两级匹配
    src_ep, dest_ep = dl_root / "ep" / "S01E01.mp4", lib_root / "mp-tv" / "FlatShow" / "S01E01.mp4"
    _write_file(src_ep, payload)
    _write_file(dest_ep, payload)
    hid_ep = _seed_history(src=src_ep, dest=dest_ep, mtype="电视剧", title="FlatShow", seasons="S01", episodes="E01", downloader=None, download_hash=None)
    dest_ep.unlink()

    srv_other = PlexServerStatus(name="Other", host="http://other:32400", server_id="srv-other", libraries=[PlexLibraryInfo(id="1", title="M", type="movie", locations=["/plex/B"])])
    srv_main = PlexServerStatus(name="Main", host="http://main:32400", server_id="srv-main", libraries=[PlexLibraryInfo(id="1", title="TV", type="show", locations=["/plex/tv"])])
    helper = _FakeDownloaderHelper()
    mgr, _ = _make_manager(helper, servers=[srv_other, srv_main])

    _dispatch(mgr, "id:srv-main", [
        _make_event(event_id="ev-no-degrade", cursor=1, plex_path="/plex/B/a.mp4", size=len(payload)),
        _make_event(event_id="ev-flat-ep", cursor=2, plex_path="/plex/tv/FlatShow/S01E01.mp4", size=len(payload), item_type="episode", show_title="FlatShow", season=1, episode=1),
    ])
    assert src_a.exists() and TransferHistoryOper().get(hid_a) is not None
    assert not src_ep.exists() and TransferHistoryOper().get(hid_ep) is None


def test_host_path_mapping_failure_raises_without_custom_fallback(tmp_path: Path) -> None:
    """宿主 normalize_return_path 报错时绝不回退自写映射，主下载器视为查询失败并暂停。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    src = dl_root / "FallM" / "FallM.mp4"
    dest = lib_root / "FallM (2025)" / "FallM (2025).mp4"
    _write_file(src, b"fallback-bytes")
    _write_file(dest, b"fallback-bytes")
    hid = _seed_history(src=src, dest=dest, title="FallM", downloader="qb", download_hash="h-fb")
    dest.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-fb", name="FallM", save_path="/downloads", files=[{"id": 0, "name": "FallM/FallM.mp4", "size": src.stat().st_size, "priority": 1}])

    class _BrokenMod:
        def normalize_return_path(self, _p: Path, _dl: str) -> str:
            raise RuntimeError("broken")

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb, path_mapping=[(dl_root.as_posix(), "/downloads")], module=_BrokenMod())
    mgr, _ = _make_manager(helper)
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-fb", plex_path="/plex/FallM (2025)/FallM (2025).mp4", size=src.stat().st_size)])
    assert src.exists() and "h-fb" in qb.torrents and TransferHistoryOper().get(hid) is not None


def test_persist_failure_never_deletes_even_after_process_pending(tmp_path: Path) -> None:
    """accept_events 整批落盘成功才返回；保存失败绝不更新内存，后续 process_pending 也不得删文件。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    src = dl_root / "SF" / "SF.mp4"
    dest = lib_root / "SF (2025)" / "SF (2025).mp4"
    _write_file(src, b"save-fail")
    _write_file(dest, b"save-fail")
    hid = _seed_history(src=src, dest=dest, title="SF", downloader="qb", download_hash="h-sf")
    dest.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-sf", name="SF", save_path=dl_root.as_posix(), files=[{"id": 0, "name": "SF/SF.mp4", "size": src.stat().st_size, "priority": 1}])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)

    def fail_save(_p: Any) -> None:
        raise OSError("disk full")

    mgr, _ = _make_manager(helper, on_save_tasks=fail_save)
    with pytest.raises(OSError):
        mgr.accept_events("id:srv1", [_make_event(event_id="ev-sf", plex_path="/plex/SF (2025)/SF (2025).mp4", size=src.stat().st_size)])
    assert src.exists()
    mgr.process_pending()
    assert src.exists() and "h-sf" in qb.torrents and TransferHistoryOper().get(hid) is not None

    # 正常保存：accept_events 仅落盘任务并返回新建数量，不立刻删文件；process_pending 再执行清理
    store_ok: dict[str, Any] = {}
    mgr_ok, _ = _make_manager(helper, store=store_ok)
    accepted = mgr_ok.accept_events("id:srv1", [_make_event(event_id="ev-sf", plex_path="/plex/SF (2025)/SF (2025).mp4", size=src.stat().st_size)])
    assert accepted == 1 and len(store_ok.get("tasks") or []) == 1 and src.exists()
    mgr_ok.process_pending()
    assert not src.exists() and "h-sf" not in qb.torrents and TransferHistoryOper().get(hid) is None


def test_multi_part_event_independent_tasks_and_crash_replay_dedup(tmp_path: Path) -> None:
    """同事件两版本各自独立任务不互相清除；崩溃后重放同一事件不二次处理。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)

    s4k, s2k = dl_root / "4k" / "DualVer.4K.mp4", dl_root / "2k" / "DualVer.2K.mp4"
    d4k, d2k = lib_root / "DualVer (2025)" / "DualVer.4K.mp4", lib_root / "DualVer (2025)" / "DualVer.2K.mp4"
    _write_file(s4k, b"4k-payload-data")
    _write_file(s2k, b"2k-payload")
    _write_file(d4k, b"4k-payload-data")
    _write_file(d2k, b"2k-payload")
    hid4k = _seed_history(src=s4k, dest=d4k, title="DualVer", downloader="qb", download_hash="h-4k")
    hid2k = _seed_history(src=s2k, dest=d2k, title="DualVer", downloader=None, download_hash=None)
    d4k.unlink()
    d2k.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-4k", name="DualVer.4K.mp4", save_path=(dl_root / "4k").as_posix(), files=[{"id": 0, "name": "DualVer.4K.mp4", "size": s4k.stat().st_size, "priority": 1}], tags="H&R")
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    clock_box = [1000.0]
    store: dict[str, Any] = {}
    mgr, _ = _make_manager(helper, store=store, clock_box=clock_box)

    ev = IntegrationEvent(
        cursor=1, event_id="ev-dual", type="media.deleted", time=1766700000,
        item=IntegrationEventItem(type="movie", title="DualVer", year=2025, library_id="1"),
        deleted_parts=[
            IntegrationEventPart(path="/plex/DualVer (2025)/DualVer.4K.mp4", kind="local", size=s4k.stat().st_size),
            IntegrationEventPart(path="/plex/DualVer (2025)/DualVer.2K.mp4", kind="local", size=s2k.stat().st_size),
        ],
    )
    _dispatch(mgr, "id:srv1", [ev])
    assert s4k.exists() and not s2k.exists() and TransferHistoryOper().get(hid2k) is None

    # 1 小时后 H&R 仍在 -> 4K 任务继续保留；再 1 小时去标签 -> 4K 自动清完
    clock_box[0] += 3600.0
    mgr.process_pending()
    assert s4k.exists() and len(mgr.get_status().tasks) == 1
    qb.torrents["h-4k"]["tags"] = ""
    clock_box[0] += 3600.0
    mgr.process_pending()
    assert not s4k.exists() and "h-4k" not in qb.torrents and TransferHistoryOper().get(hid4k) is None

    # 重建实例后重放同一事件（模拟游标未推进崩溃）-> 已记住事件编号，绝不二次处理新文件
    _write_file(s2k, b"2k-payload")
    _write_file(d2k, b"2k-payload")
    hid_new = _seed_history(src=s2k, dest=d2k, title="DualVer", downloader=None, download_hash=None)
    d2k.unlink()
    mgr2, _ = _make_manager(helper, store=store, clock_box=clock_box)
    _dispatch(mgr2, "id:srv1", [ev])
    assert s2k.exists() and TransferHistoryOper().get(hid_new) is not None


def test_history_deleted_persisted_across_restart_and_aborts_when_source_reappeared(tmp_path: Path) -> None:
    """历史页待办落盘重启不丢；源文件重新出现时取消收尾不动种子。"""
    dl_root = tmp_path / "dl"
    src1 = dl_root / "shared" / "HP" / "HP.mp4"
    src1.parent.mkdir(parents=True)
    tr = _FakeTrClient()
    tr.add_torrent(thash="h-hp", name="HP", download_dir=(dl_root / "shared").as_posix(), files=[_FakeTrFile(id=0, name="HP/HP.mp4", size=100)])

    pack2 = dl_root / "shared" / "Reap"
    e1, e2 = pack2 / "E01.mp4", pack2 / "E02.mp4"
    _write_file(e1, b"reappeared")
    _write_file(e2, b"still-here")
    qb = _FakeQbClient()
    qb.add_torrent(thash="h-reap", name="Reap", save_path=(dl_root / "shared").as_posix(), files=[{"id": 0, "name": "Reap/E01.mp4", "size": e1.stat().st_size, "priority": 1}, {"id": 1, "name": "Reap/E02.mp4", "size": e2.stat().st_size, "priority": 1}])

    helper = _FakeDownloaderHelper()
    helper.register("tr", "transmission", tr)
    helper.register("qb", "qbittorrent", qb)
    store: dict[str, Any] = {}
    mgr1, _ = _make_manager(helper, store=store)
    assert mgr1.enqueue_history_deleted({"history_id": 301, "src": src1.as_posix(), "src_storage": "local", "source_status": "deleted"}) is True
    assert mgr1.enqueue_history_deleted({"history_id": 302, "src": e1.as_posix(), "src_storage": "local", "source_status": "deleted"}) is True

    # 重启新实例后执行
    mgr2, _ = _make_manager(helper, store=store)
    mgr2.process_pending()
    assert "h-hp" not in tr.torrents
    assert "h-reap" in qb.torrents and qb.set_files_calls == []


def test_resume_after_rmdir_and_multi_torrent_partial_rmdir(tmp_path: Path) -> None:
    """空目录清掉后中断续做不卡死；多种子清单第 1 个移除后第 2 个失败重试，第 1 个空目录也会清。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"multi-rmdir-bytes"

    s1, s2 = dl_root / "a" / "MR" / "MR.mp4", dl_root / "b" / "MR" / "MR.mp4"
    _write_file(s1, payload)
    _write_file(s2, payload)
    dest = lib_root / "MR (2025)" / "MR (2025).mp4"
    _write_file(dest, payload)
    hid = _seed_history(src=s1, dest=dest, title="MR", downloader="qb", download_hash="h-mr1")
    dest.unlink()

    qb, tr = _FakeQbClient(), _FakeTrClient()
    qb.add_torrent(thash="h-mr1", name="MR", save_path=(dl_root / "a").as_posix(), files=[{"id": 0, "name": "MR/MR.mp4", "size": len(payload), "priority": 1}])
    tr.add_torrent(thash="h-mr2", name="MR", download_dir=(dl_root / "b").as_posix(), files=[_FakeTrFile(id=0, name="MR/MR.mp4", size=len(payload))])
    orig_tr_del = tr.delete_torrents
    fail_once = {"v": True}

    def flaky_tr_del(delete_file, ids):
        if fail_once["v"]:
            fail_once["v"] = False
            return False
        return orig_tr_del(delete_file, ids)

    tr.delete_torrents = flaky_tr_del  # type: ignore[method-assign]
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)

    store: dict[str, Any] = {}
    clock_box = [1000.0]
    mgr1, _ = _make_manager(helper, store=store, clock_box=clock_box)
    _dispatch(mgr1, "id:srv1", [_make_event(event_id="ev-mr", plex_path="/plex/MR (2025)/MR (2025).mp4", size=len(payload))])
    assert "h-mr1" not in qb.torrents and "h-mr2" in tr.torrents and s1.parent.exists()

    # 重启并推进退避：TR 恢复移除，两个空目录全部 rmdir，记录删除
    clock_box[0] += 60.0
    mgr2, _ = _make_manager(helper, store=store, clock_box=clock_box)
    mgr2.process_pending()
    assert not s1.parent.exists() and not s2.parent.exists() and TransferHistoryOper().get(hid) is None


def test_disable_via_real_init_plugin_stops_in_flight_batch(tmp_path: Path) -> None:
    """走真实 init_plugin 关掉联动清理开关，进行中的批次在删下一个文件前停住。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)

    srcs: list[Path] = []
    events_json: list[dict[str, Any]] = []
    qb = _FakeQbClient()
    for i in range(6):
        s = dl_root / f"m{i}" / f"StopM{i}.mp4"
        d = lib_root / f"StopM{i} (2025)" / f"StopM{i} (2025).mp4"
        data = f"stop-movie-{i}".encode()
        _write_file(s, data)
        _write_file(d, data)
        _seed_history(src=s, dest=d, title=f"StopM{i}", downloader="qb", download_hash=f"h-sm-{i}")
        d.unlink()
        qb.add_torrent(thash=f"h-sm-{i}", name=f"StopM{i}.mp4", save_path=(dl_root / f"m{i}").as_posix(), files=[{"id": 0, "name": f"StopM{i}.mp4", "size": len(data), "priority": 1}])
        srcs.append(s)
        events_json.append({"cursor": i + 1, "event_id": f"ev-stop-{i}", "type": "media.deleted", "time": 1766700000, "item": {"type": "movie", "title": f"StopM{i}", "year": 2025, "library_id": "1"}, "deleted_parts": [{"path": f"/plex/StopM{i} (2025)/StopM{i} (2025).mp4", "kind": "local", "size": len(data)}], "remaining_parts": []})

    first_deleted = threading.Event()
    resume_gate = threading.Event()
    orig_del = qb.delete_torrents

    def slow_delete(delete_file: Optional[bool], ids: Any) -> bool:
        res = orig_del(delete_file, ids)
        if not first_deleted.is_set():
            first_deleted.set()
            resume_gate.wait(timeout=3.0)
        return res

    qb.delete_torrents = slow_delete  # type: ignore[method-assign]
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)

    class _Adapter(BaseAdapter):
        def send(self, request, **kwargs):
            resp = requests.Response()
            resp.status_code = 200
            resp.url = request.url or ""
            if "/integration/v1/info" in resp.url:
                body = {"api_version": 1, "server_id": "srv-s", "version": "0.1.55", "boot_id": "b1", "latest_cursor": 0, "features": ["media.deleted"]}
            elif "/integration/v1/events" in resp.url:
                body = {"boot_id": "b1", "latest_cursor": 6, "truncated": False, "events": events_json}
            else:
                body = {"MediaContainer": {"Directory": []}}
            resp._content = json.dumps(body).encode()
            return resp
        def close(self) -> None:
            pass

    def sess_factory() -> requests.Session:
        s = requests.Session()
        s.mount("http://", _Adapter())
        return s

    store: dict[str, Any] = {
        "event_cursors": {"id:srv-s": {"server_key": "id:srv-s", "server_name": "Lab", "server_id": "srv-s", "boot_id": "b1", "cursor": 0}},
        "linked_cleanup_active": True,
    }
    plugin = Cirvel(http_client=CirvelHttpClient(session_factory=sess_factory), downloader_bridge=DownloaderBridge(helper_factory=lambda: helper))  # type: ignore[arg-type]
    plugin.save_data = lambda k, v, plugin_id=None: store.__setitem__(k, v)
    plugin.get_data = lambda k=None, plugin_id=None: store.get(k) if k else dict(store)

    ms_configs = {"Lab": MediaServerConf(name="Lab", type="plex", enabled=True, config={"host": "http://127.0.0.1:32400", "token": "tok"})}
    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []
        plugin._poller._interval_seconds = 1
        plugin.init_plugin({"enabled": True, "linked_cleanup_enabled": True})
        try:
            assert first_deleted.wait(timeout=5.0)
            stopper = threading.Thread(target=lambda: plugin.init_plugin({"enabled": True, "linked_cleanup_enabled": False}))
            stopper.start()
            time.sleep(0.1)
            resume_gate.set()
            stopper.join(timeout=6.0)
            time.sleep(0.2)
            assert len([p for p in srcs if p.exists()]) >= 4
        finally:
            resume_gate.set()
            plugin.stop_service()


def test_db_error_backoff_no_chinese_full_scan_and_page_copy(tmp_path: Path) -> None:
    """数据库出错按任务退避；中文未命中不整表扫描；页面文案无原始异常、无分号、展示未显示条数、完成后自动消失。"""
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    helper = _FakeDownloaderHelper()
    clock_box = [1000.0]

    # 1. 数据库报错退避
    mgr_err = LinkedCleanupManager(
        downloader_bridge=DownloaderBridge(helper_factory=lambda: helper),  # type: ignore[arg-type]
        list_history_fn=lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("sqlite3.OperationalError: database is locked")),
        clock=lambda: clock_box[0],
    )
    mgr_err.configure(enabled=True, protected_tags=["H&R"])
    _dispatch(mgr_err, "id:srv1", [_make_event(event_id="ev-dberr", plex_path="/plex/DbErr (2025)/DbErr (2025).mp4", size=100)])
    wait_s = mgr_err.next_retry_wait_seconds()
    assert wait_s is not None and wait_s >= 15.0
    att_text = " ".join(a.reason for a in mgr_err.get_status().attention_items)
    assert "sqlite3" not in att_text and "OperationalError" not in att_text and "；" not in att_text and ";" not in att_text

    # 2. 中文未命中绝不触发 text=None 整表扫描
    full_scan = {"called": False}
    from app.sdk.queries import list_transfer_history as real_list

    def spy_list(flt, page):
        if flt.text is None and flt.src is None:
            full_scan["called"] = True
        return real_list(flt, page)

    mgr_zh = LinkedCleanupManager(
        downloader_bridge=DownloaderBridge(helper_factory=lambda: helper),  # type: ignore[arg-type]
        list_history_fn=spy_list,
        clock=lambda: clock_box[0],
    )
    mgr_zh.configure(enabled=True, protected_tags=["H&R"])
    _dispatch(mgr_zh, "id:srv1", [_make_event(event_id="ev-zh", plex_path="/plex/不存在的片 (2025)/不存在的片.mp4", size=500)])
    assert full_scan["called"] is False

    # 3. 超过 10 条提示未显示数量，且无分号
    plugin = Cirvel()
    plugin._enabled = True
    for i in range(13):
        plugin._linked_cleanup.executor.add_attention(item_id=f"att-{i}", title=f"Item {i}", reason="测试原因，请手动核对", retryable=False)
    page_text = "\n".join(el["props"]["text"] for el in plugin.get_page())
    assert "还有 3 条" in page_text and "；" not in page_text and ";" not in page_text


@pytest.mark.parametrize("with_hardlink", [False, True])
def test_benchmark_1000_torrents_delete_40_episodes(tmp_path: Path, with_hardlink: bool) -> None:
    """压测：1000 个种子一次删 40 集，分别测量无硬链接与有硬链接的耗时与下载器请求数。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "tv"
    lib_root.mkdir(parents=True)
    pack_dir = dl_root / "qb" / "MegaShow.S01"
    hl_dir = dl_root / "tr-hl" / "MegaShow.S01.HL"

    qb, tr = _FakeQbClient(), _FakeTrClient()
    counts = {"get_torrents": 0, "get_files": 0, "set_files": 0, "delete_torrents": 0}
    orig_qb_gt, orig_qb_gf, orig_qb_sf, orig_qb_dt = qb.get_torrents, qb.get_files, qb.set_files, qb.delete_torrents
    orig_tr_gt, orig_tr_gf, orig_tr_uw, orig_tr_dt = tr.get_torrents, tr.get_files, tr.set_unwanted_files, tr.delete_torrents

    def _wrap_gt(orig):
        def fn(*a, **kw):
            counts["get_torrents"] += 1
            return orig(*a, **kw)
        return fn

    def _wrap_gf(orig):
        def fn(*a, **kw):
            counts["get_files"] += 1
            return orig(*a, **kw)
        return fn

    def _wrap_sf(orig):
        def fn(*a, **kw):
            counts["set_files"] += 1
            return orig(*a, **kw)
        return fn

    def _wrap_dt(orig):
        def fn(*a, **kw):
            counts["delete_torrents"] += 1
            return orig(*a, **kw)
        return fn

    qb.get_torrents, qb.get_files, qb.set_files, qb.delete_torrents = _wrap_gt(orig_qb_gt), _wrap_gf(orig_qb_gf), _wrap_sf(orig_qb_sf), _wrap_dt(orig_qb_dt)  # type: ignore[method-assign]
    tr.get_torrents, tr.get_files, tr.set_unwanted_files, tr.delete_torrents = _wrap_gt(orig_tr_gt), _wrap_gf(orig_tr_gf), _wrap_sf(orig_tr_uw), _wrap_dt(orig_tr_dt)  # type: ignore[method-assign]

    qb_files, tr_hl_files, events = [], [], []
    for i in range(1, 41):
        ep = f"E{i:02d}"
        data = (f"mega-ep-{i:02d}-" * 500).encode()  # ~6000 bytes
        s = pack_dir / f"{ep}.mp4"
        d = lib_root / "MegaShow (2025)" / "Season 01" / f"MegaShow - S01{ep}.mp4"
        _write_file(s, data)
        if with_hardlink:
            hl_path = hl_dir / f"{ep}.hl.mp4"
            hl_path.parent.mkdir(parents=True, exist_ok=True)
            os.link(s, hl_path)
            tr_hl_files.append(_FakeTrFile(id=i - 1, name=f"MegaShow.S01.HL/{ep}.hl.mp4", size=len(data)))
        d.parent.mkdir(parents=True, exist_ok=True)
        os.link(s, d)
        _seed_history(src=s, dest=d, mtype="电视剧", title="MegaShow", seasons="S01", episodes=ep, downloader="qb", download_hash="h-mega-qb")
        d.unlink()
        qb_files.append({"id": i - 1, "name": f"MegaShow.S01/{ep}.mp4", "size": len(data), "priority": 1})
        events.append(_make_event(event_id=f"ev-m-{i}", cursor=i, plex_path=f"/plex/MegaShow (2025)/Season 01/MegaShow - S01{ep}.mp4", size=len(data), item_type="episode", show_title="MegaShow", season=1, episode=i))

    qb.add_torrent(thash="h-mega-qb", name="MegaShow.S01", save_path=(dl_root / "qb").as_posix(), files=qb_files)
    if with_hardlink:
        tr.add_torrent(thash="h-mega-tr-hl", name="MegaShow.S01.HL", download_dir=(dl_root / "tr-hl").as_posix(), files=tr_hl_files)

    # 其余 998~999 个无关种子分布在真实目录中（含部分大于单集大小的单文件种子与小于单集大小的种子）
    noise_qb_dir = dl_root / "qb"
    noise_tr_dir = dl_root / "tr"
    for n in range(499):
        nf = noise_qb_dir / f"NoiseQ.{n:03d}.mp4"
        _write_file(nf, b"Q" * (2000 if n % 2 == 0 else 8000))
        qb.add_torrent(thash=f"h-nq-{n:03d}", name=nf.name, save_path=noise_qb_dir.as_posix(), files=[{"id": 0, "name": nf.name, "size": nf.stat().st_size, "priority": 1}])
    tr_noise_count = 499 if with_hardlink else 500
    for n in range(tr_noise_count):
        nf = noise_tr_dir / f"NoiseT.{n:03d}.mp4"
        _write_file(nf, b"T" * (2000 if n % 2 == 0 else 8000))
        tr.add_torrent(thash=f"h-nt-{n:03d}", name=nf.name, download_dir=noise_tr_dir.as_posix(), files=[_FakeTrFile(id=0, name=nf.name, size=nf.stat().st_size)])

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    yields = {"n": 0}
    mgr, _ = _make_manager(helper)

    t0 = time.perf_counter()
    _dispatch(mgr, "id:srv1", events, after_task=lambda: yields.__setitem__("n", yields["n"] + 1))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert "h-mega-qb" not in qb.torrents and not pack_dir.exists()
    if with_hardlink:
        assert "h-mega-tr-hl" not in tr.torrents and not hl_dir.exists()
    assert yields["n"] == 40
    assert counts["get_torrents"] == 2
    assert counts["get_files"] <= (2 if with_hardlink else 1)
    print(f"[BENCH hardlink={with_hardlink}] elapsed={elapsed_ms:.1f}ms counts={counts}")


def test_concurrent_accept_and_execute_40_episodes_never_loses_tasks(tmp_path: Path) -> None:
    """并发一边收任务一边执行，整季 40 集任务落盘与换表串行不互相覆盖，一条不丢。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "tv"
    lib_root.mkdir(parents=True)
    hids, srcs, events = [], [], []
    for i in range(1, 41):
        data = f"conc-ep-{i:02d}".encode() * 50
        s = dl_root / "conc" / f"Conc.S01E{i:02d}.mp4"
        d = lib_root / "Conc (2025)" / "Season 01" / f"Conc - S01E{i:02d}.mp4"
        _write_file(s, data)
        _write_file(d, data)
        hids.append(_seed_history(src=s, dest=d, mtype="电视剧", title="Conc", seasons="S01", episodes=f"E{i:02d}", downloader=None, download_hash=None))
        d.unlink()
        srcs.append(s)
        events.append(_make_event(event_id=f"ev-c-{i}", cursor=i, plex_path=f"/plex/Conc (2025)/Season 01/Conc - S01E{i:02d}.mp4", size=len(data), item_type="episode", show_title="Conc", season=1, episode=i))

    helper = _FakeDownloaderHelper()
    store: dict[str, Any] = {}
    mgr, _ = _make_manager(
        helper, store=store, roots=[dl_root.as_posix(), lib_root.as_posix()],
        on_save_tasks=lambda _p: time.sleep(0.002),
    )

    done_producing = threading.Event()

    def producer() -> None:
        for ev in events:
            mgr.accept_events("id:srv1", [ev])
        done_producing.set()

    def consumer() -> None:
        while not done_producing.is_set() or mgr.has_pending_work():
            mgr.process_pending()
            time.sleep(0.001)

    t1, t2 = threading.Thread(target=producer), threading.Thread(target=consumer)
    t1.start()
    t2.start()
    t1.join(timeout=15.0)
    t2.join(timeout=15.0)
    assert all(not p.exists() for p in srcs)
    assert all(TransferHistoryOper().get(h) is None for h in hids)
    assert mgr.get_status().tasks == []


def test_ignored_task_not_resurrected_and_zero_progress_executing_replans(tmp_path: Path) -> None:
    """执行中途被忽略的任务不再写回且在删下一个文件前停住；零进度 executing 任务重试时重新规划。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"ignore-mid-exec-bytes"

    # 1. 2 个待删文件：删完第 1 个刚要落盘前并发忽略 -> 不删第 2 个、不把旧任务写回
    s1, s2 = dl_root / "a" / "IgnMid" / "IgnMid.mp4", dl_root / "b" / "IgnMid" / "IgnMid.mp4"
    _write_file(s1, payload)
    _write_file(s2, payload)
    d1 = lib_root / "IgnMid (2025)" / "IgnMid (2025).mp4"
    _write_file(d1, payload)
    hid1 = _seed_history(src=s1, dest=d1, title="IgnMid", downloader="qb", download_hash="h-ig1")
    d1.unlink()

    qb, tr = _FakeQbClient(), _FakeTrClient()
    qb.add_torrent(thash="h-ig1", name="IgnMid", save_path=(dl_root / "a").as_posix(), files=[{"id": 0, "name": "IgnMid/IgnMid.mp4", "size": len(payload), "priority": 1}])
    tr.add_torrent(thash="h-ig2", name="IgnMid", download_dir=(dl_root / "b").as_posix(), files=[_FakeTrFile(id=0, name="IgnMid/IgnMid.mp4", size=len(payload))])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)

    mgr, _ = _make_manager(helper, roots=[dl_root.as_posix(), lib_root.as_posix()])
    orig_save = mgr.executor.save_task

    def deterministic_save(task):
        res = orig_save(task)
        if task.phase == "executing" and sum(1 for f in task.files if f.done) == 1:
            mgr.ignore_task(task.task_id)
        return res

    mgr.executor.save_task = deterministic_save  # type: ignore[method-assign]
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-ign-mid", plex_path="/plex/IgnMid (2025)/IgnMid (2025).mp4", size=len(payload))])
    assert not s1.exists() and s2.exists() and "h-ig1" in qb.torrents and TransferHistoryOper().get(hid1) is not None
    assert mgr.get_status().tasks == []

    # 2. 零进度 executing 任务（重启/重试前用户加了 H&R 标签）-> 重新计算并遵守新 H&R 标签
    s_rp, d_rp = dl_root / "rp" / "Replan.mp4", lib_root / "Replan (2025)" / "Replan (2025).mp4"
    _write_file(s_rp, payload)
    _write_file(d_rp, payload)
    hid_rp = _seed_history(src=s_rp, dest=d_rp, title="Replan", downloader="qb", download_hash="h-rp")
    d_rp.unlink()
    qb.add_torrent(thash="h-rp", name="Replan.mp4", save_path=(dl_root / "rp").as_posix(), files=[{"id": 0, "name": "Replan.mp4", "size": len(payload), "priority": 1}])

    store_rp: dict[str, Any] = {}
    stop_at_exec = {"hit": False}

    def on_save_rp(tasks: list[dict[str, Any]]) -> None:
        if tasks and tasks[0].get("phase") == "executing":
            stop_at_exec["hit"] = True

    mgr_rp1, _ = _make_manager(helper, store=store_rp, on_save_tasks=on_save_rp, roots=[dl_root.as_posix(), lib_root.as_posix()])
    _dispatch(mgr_rp1, "id:srv1", [_make_event(event_id="ev-rp", plex_path="/plex/Replan (2025)/Replan (2025).mp4", size=len(payload))], should_stop=lambda: stop_at_exec["hit"])
    assert s_rp.exists() and store_rp["tasks"][0]["phase"] == "executing"
    assert all(not f["done"] for f in store_rp["tasks"][0]["files"])

    # 重启前给种子打上 H&R -> 重启后重新规划应被 H&R 拦住不删
    qb.torrents["h-rp"]["tags"] = "H&R"
    mgr_rp2, _ = _make_manager(helper, store=store_rp, roots=[dl_root.as_posix(), lib_root.as_posix()])
    mgr_rp2.process_pending()
    assert s_rp.exists() and "h-rp" in qb.torrents and TransferHistoryOper().get(hid_rp) is not None


def test_online_downloader_get_files_error_and_unrecorded_dl_all_offline_retry(tmp_path: Path) -> None:
    """在线下载器读文件清单失败一律稍后重试（不区分主次）；记录未写下载器且全部下载器离线同样重试。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"get-files-retry-bytes"

    # A. 主下载器 qb 正常，但在线的 tr 读文件清单失败 -> 暂不清理，tr 恢复后一并清理
    s_a, d_a = dl_root / "shared" / "GfFilm" / "GfFilm.mp4", lib_root / "GfFilm (2025)" / "GfFilm (2025).mp4"
    _write_file(s_a, payload)
    _write_file(d_a, payload)
    hid_a = _seed_history(src=s_a, dest=d_a, title="GfFilm", downloader="qb", download_hash="h-gf-qb")
    d_a.unlink()

    qb, tr = _FakeQbClient(), _FakeTrClient()
    qb.add_torrent(thash="h-gf-qb", name="GfFilm", save_path=(dl_root / "shared").as_posix(), files=[{"id": 0, "name": "GfFilm/GfFilm.mp4", "size": len(payload), "priority": 1}])
    tr.add_torrent(thash="h-gf-tr", name="GfFilm.Cross", download_dir=(dl_root / "shared").as_posix(), files=[_FakeTrFile(id=0, name="GfFilm/GfFilm.mp4", size=len(payload))])
    tr.fail_get_files = True

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    clock_box = [1000.0]
    mgr, _ = _make_manager(helper, clock_box=clock_box, roots=[dl_root.as_posix(), lib_root.as_posix()])

    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-gf", cursor=1, plex_path="/plex/GfFilm (2025)/GfFilm (2025).mp4", size=len(payload))])
    assert s_a.exists() and "h-gf-qb" in qb.torrents and "h-gf-tr" in tr.torrents and TransferHistoryOper().get(hid_a) is not None

    tr.fail_get_files = False
    clock_box[0] += 60.0
    mgr.process_pending()
    assert not s_a.exists() and qb.torrents == {} and tr.torrents == {} and TransferHistoryOper().get(hid_a) is None

    # B. 整理记录没写 downloader，且全部已启用下载器均离线 -> 等待重试，不跳过认种直接删
    s_b, d_b = dl_root / "nodl" / "NoDlFilm.mp4", lib_root / "NoDlFilm (2025)" / "NoDlFilm (2025).mp4"
    _write_file(s_b, payload)
    _write_file(d_b, payload)
    hid_b = _seed_history(src=s_b, dest=d_b, title="NoDlFilm", downloader=None, download_hash=None)
    d_b.unlink()
    qb.error_flag = True
    tr.error_flag = True
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-nodl", cursor=2, plex_path="/plex/NoDlFilm (2025)/NoDlFilm (2025).mp4", size=len(payload))])
    assert s_b.exists() and TransferHistoryOper().get(hid_b) is not None and len(mgr.get_status().tasks) == 1

    qb.error_flag = False
    clock_box[0] += 60.0
    mgr.process_pending()
    assert not s_b.exists() and TransferHistoryOper().get(hid_b) is None
