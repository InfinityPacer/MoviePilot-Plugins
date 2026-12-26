"""
1G 释放本地（只留 STRM）与第八节末尾媒体库附属文件共用清理单测。

覆盖：
- 第八节全部条件一正一反（记录/源/移动方式/无种子满期、同库与分库 STRM、qB/TR/rTorrent 做种时长、保护标签、下载中、整季包缺一集 STRM）
- /release/list、/release/result 匿名接口契约与 /release/preview、/release/confirm、/release/confirm-small 管理员接口
- 首次清单未确认不执行、网盘比本地小需用户确认、checked_at 超 2 小时与重复结果去重
- 四步执行每一步后重启续做（不重头不跳步）、Plex 迟迟不去掉本地版本、STRM 不见立即中止报错、零调用 /library/metadata/{id}
- 第八节末尾媒体库残留附属文件收拾（电影海报/nfo/.plexmatch、整季逐集删、同目录有 STRM 的混合库）
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import MagicMock, patch

import pytest

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.downloader_bridge import DownloaderBridge
from app.plugins.cirvel.schemas import IntegrationEvent, IntegrationEventItem, IntegrationEventPart
from app.schemas.system import MediaServerConf

from tests.v3.cirvel._helpers import make_test_client
from tests.v3.cirvel.test_hook_receiver import _FIXTURE, _mount_plugin
from tests.v3.cirvel.test_linked_cleanup import (
    _FakeDownloaderHelper,
    _FakeQbClient,
    _FakeTrClient,
    _FakeTrFile,
    _seed_history,
    _write_file,
)


def _fmt_date(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def _seed_dated_history(
    *,
    src: Path,
    dest: Path,
    date_ts: float,
    mode: str = "link",
    mtype: str = "电影",
    title: str = "Film",
    year: str = "2024",
    seasons: Optional[str] = None,
    episodes: Optional[str] = None,
    downloader: Optional[str] = "qb",
    download_hash: Optional[str] = "h-1",
    src_storage: str = "local",
    dest_storage: str = "local",
    status: bool = True,
    image: Optional[str] = "https://img/poster.jpg",
) -> int:
    from app.db.models.transferhistory import TransferHistory
    from tests.v3.cirvel.test_linked_cleanup import _fileitem_dict

    h_oper = TransferHistoryOper()
    h_oper.add(
        src=src.as_posix(),
        src_storage=src_storage,
        src_fileitem=_fileitem_dict(src, storage=src_storage) if src.exists() else {},
        dest=dest.as_posix(),
        dest_storage=dest_storage,
        dest_fileitem=_fileitem_dict(dest, storage=dest_storage) if dest.exists() else {},
        mode=mode,
        type=mtype,
        title=title,
        year=year,
        seasons=seasons,
        episodes=episodes,
        image=image,
        downloader=downloader,
        download_hash=download_hash,
        status=status,
    )
    rec = h_oper.get_by_src(src.as_posix(), src_storage)
    assert rec is not None
    hid = int(rec.id)
    h_oper._execute_sync_write(lambda session: session.query(TransferHistory).filter_by(id=hid).update({"date": _fmt_date(date_ts)}))
    if downloader:
        DownloadHistoryOper().add_files(
            [
                {
                    "downloader": downloader,
                    "download_hash": download_hash,
                    "fullpath": src.as_posix(),
                    "savepath": src.parent.as_posix(),
                    "filepath": src.name,
                    "torrentname": title,
                    "state": 1,
                }
            ]
        )
    return hid


def _make_release_plugin(
    plex_handler: Any,
    helper: _FakeDownloaderHelper,
    *,
    store: Optional[dict[str, Any]] = None,
    clock_box: Optional[list[float]] = None,
) -> tuple[Cirvel, dict[str, Any], list[tuple[str, str, dict[str, Any]]]]:
    def _checked_handler(host: str, path: str, query: dict[str, Any]) -> tuple[int, Any]:
        assert not path.startswith("/library/metadata/"), f"禁止调用 Plex 条目详情接口：{path}"
        return plex_handler(host, path, query)

    http_client, adapter = make_test_client(_checked_handler)

    data_store = store if store is not None else {}
    now_box = clock_box if clock_box is not None else [1_766_700_000.0]
    plugin = Cirvel(
        http_client=http_client,
        downloader_bridge=DownloaderBridge(helper_factory=lambda: helper),  # type: ignore[arg-type]
        clock=lambda: now_box[0],
    )
    plugin.save_data = lambda k, v, plugin_id=None: data_store.__setitem__(k, v)
    async def _asave(k: str, v: Any, plugin_id: Any = None) -> None:
        data_store[k] = v
    plugin.async_save_data = _asave  # type: ignore[method-assign]
    plugin.get_data = lambda k=None, plugin_id=None: data_store.get(k) if k else dict(data_store)
    plugin.update_config = lambda _cfg, plugin_id=None: True
    return plugin, data_store, adapter.calls


@pytest.fixture(autouse=True)
def _clean_db() -> None:
    TransferHistoryOper().truncate()
    DownloadHistoryOper().truncate_files()
    DownloadHistoryOper().truncate()


def test_release_conditions_positive_negative_same_and_cross_lib_and_season_pack(tmp_path: Path) -> None:
    """第八节全部条件一正一反：同库/分库 STRM、qB/TR/rTorrent 做种时长、整季包缺一集 STRM、保护标签、下载中、移动方式与无种子。"""
    now = 1_766_700_000.0
    eight_days = 8 * 86400.0
    two_days = 2 * 86400.0
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]

    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media"
    (lib_root / "movies").mkdir(parents=True)
    (lib_root / "tv").mkdir(parents=True)

    qb = _FakeQbClient()
    tr = _FakeTrClient()

    class _FakeRt:
        def __init__(self) -> None:
            self.torrents: dict[str, dict[str, Any]] = {}
            self.files: dict[str, list[dict[str, Any]]] = {}
        def is_inactive(self) -> bool:
            return False
        def reconnect(self) -> None:
            pass
        def get_torrents(self, ids: Any = None, status: Any = None, tags: Any = None):
            return list(self.torrents.values()), False
        def get_files(self, tid: str):
            return self.files.get(tid)

    rt = _FakeRt()
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    helper.register("rt", "rtorrent", rt)

    # 1. 正例 A：同库电影，qB 做种 8 天（seeding_time）
    s_qb = dl_root / "qb" / "QbOk" / "QbOk.mp4"
    d_qb = lib_root / "movies" / "QbOk (2024)" / "QbOk (2024).mp4"
    _write_file(s_qb, b"A" * 4000)
    d_qb.parent.mkdir(parents=True)
    os.link(s_qb, d_qb)
    _seed_dated_history(src=s_qb, dest=d_qb, date_ts=now - eight_days, title="QbOk", downloader="qb", download_hash="h-qb-ok")
    qb.add_torrent(thash="h-qb-ok", name="QbOk", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "QbOk/QbOk.mp4", "size": 4000, "priority": 1}], completion_on=int(now - eight_days))
    qb.torrents["h-qb-ok"]["seeding_time"] = int(eight_days)

    # 2. 正例 B：分库电影（外部编号 imdb://tt111），Transmission 用 doneDate 推算 8 天
    s_tr = dl_root / "tr" / "TrCross" / "TrCross.mp4"
    d_tr = lib_root / "movies" / "TrCross (2024)" / "TrCross (2024).mp4"
    _write_file(s_tr, b"B" * 3500)
    d_tr.parent.mkdir(parents=True)
    os.link(s_tr, d_tr)
    _seed_dated_history(src=s_tr, dest=d_tr, date_ts=now - eight_days, title="TrCross", downloader="tr", download_hash="h-tr-ok")
    tr.add_torrent(thash="h-tr-ok", name="TrCross", download_dir=(dl_root / "tr").as_posix(), files=[_FakeTrFile(id=0, name="TrCross/TrCross.mp4", size=3500)], done_date=int(now - eight_days))

    # 3. 正例 C：移动方式整理（无本地源文件、无种子，整理满 8 天）
    d_mv = lib_root / "movies" / "MoveOk (2024)" / "MoveOk (2024).mp4"
    _write_file(d_mv, b"M" * 3000)
    hid_mv = _seed_dated_history(src=dl_root / "gone" / "MoveOk.mp4", dest=d_mv, date_ts=now - eight_days, mode="move", title="MoveOk", downloader=None, download_hash=None)

    # 4. 正例 D：分库剧集整季包（2 集全有 STRM，按剧 Guid + 季 + 集匹配，成 1 组）
    se1, se2 = dl_root / "qb" / "GoodShow.S01" / "E01.mp4", dl_root / "qb" / "GoodShow.S01" / "E02.mp4"
    de1 = lib_root / "tv" / "GoodShow (2024)" / "Season 01" / "GoodShow - S01E01.mp4"
    de2 = lib_root / "tv" / "GoodShow (2024)" / "Season 01" / "GoodShow - S01E02.mp4"
    _write_file(se1, b"1" * 2000)
    _write_file(se2, b"2" * 2100)
    de1.parent.mkdir(parents=True)
    os.link(se1, de1)
    os.link(se2, de2)
    _seed_dated_history(src=se1, dest=de1, date_ts=now - eight_days, mtype="电视剧", title="GoodShow", seasons="S01", episodes="E01", downloader="qb", download_hash="h-good-s1")
    _seed_dated_history(src=se2, dest=de2, date_ts=now - eight_days, mtype="电视剧", title="GoodShow", seasons="S01", episodes="E02", downloader="qb", download_hash="h-good-s1")
    qb.add_torrent(thash="h-good-s1", name="GoodShow.S01", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "GoodShow.S01/E01.mp4", "size": 2000, "priority": 1}, {"id": 1, "name": "GoodShow.S01/E02.mp4", "size": 2100, "priority": 1}], completion_on=int(now - eight_days))
    qb.torrents["h-good-s1"]["seeding_time"] = int(eight_days)

    # 5. 反例集合：
    # (a) 整季包缺 1 集 STRM -> 整包不动
    be1, be2 = dl_root / "qb" / "MissingEp.S01" / "E01.mp4", dl_root / "qb" / "MissingEp.S01" / "E02.mp4"
    dbe1 = lib_root / "tv" / "MissingEp (2024)" / "Season 01" / "MissingEp - S01E01.mp4"
    dbe2 = lib_root / "tv" / "MissingEp (2024)" / "Season 01" / "MissingEp - S01E02.mp4"
    _write_file(be1, b"3" * 2000)
    _write_file(be2, b"4" * 2000)
    dbe1.parent.mkdir(parents=True)
    os.link(be1, dbe1)
    os.link(be2, dbe2)
    _seed_dated_history(src=be1, dest=dbe1, date_ts=now - eight_days, mtype="电视剧", title="MissingEp", seasons="S01", episodes="E01", downloader="qb", download_hash="h-miss-s1")
    _seed_dated_history(src=be2, dest=dbe2, date_ts=now - eight_days, mtype="电视剧", title="MissingEp", seasons="S01", episodes="E02", downloader="qb", download_hash="h-miss-s1")
    qb.add_torrent(thash="h-miss-s1", name="MissingEp.S01", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "MissingEp.S01/E01.mp4", "size": 2000, "priority": 1}, {"id": 1, "name": "MissingEp.S01/E02.mp4", "size": 2000, "priority": 1}], completion_on=int(now - eight_days))
    qb.torrents["h-miss-s1"]["seeding_time"] = int(eight_days)

    # (b) 做种未满 7 天（仅 2 天）
    s_short, d_short = dl_root / "qb" / "TooNew" / "TooNew.mp4", lib_root / "movies" / "TooNew (2024)" / "TooNew (2024).mp4"
    _write_file(s_short, b"N" * 2000)
    d_short.parent.mkdir(parents=True)
    os.link(s_short, d_short)
    _seed_dated_history(src=s_short, dest=d_short, date_ts=now - two_days, title="TooNew", downloader="qb", download_hash="h-short")
    qb.add_torrent(thash="h-short", name="TooNew", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "TooNew/TooNew.mp4", "size": 2000, "priority": 1}], completion_on=int(now - two_days))
    qb.torrents["h-short"]["seeding_time"] = int(two_days)

    # (c) 带保护标签 H&R
    s_hr, d_hr = dl_root / "qb" / "HrBlock" / "HrBlock.mp4", lib_root / "movies" / "HrBlock (2024)" / "HrBlock (2024).mp4"
    _write_file(s_hr, b"H" * 2000)
    d_hr.parent.mkdir(parents=True)
    os.link(s_hr, d_hr)
    _seed_dated_history(src=s_hr, dest=d_hr, date_ts=now - eight_days, title="HrBlock", downloader="qb", download_hash="h-hr")
    qb.add_torrent(thash="h-hr", name="HrBlock", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "HrBlock/HrBlock.mp4", "size": 2000, "priority": 1}], tags="H&R", completion_on=int(now - eight_days))
    qb.torrents["h-hr"]["seeding_time"] = int(eight_days)

    # (d) rTorrent 取不到做种时长 -> 不自动释放
    s_rt, d_rt = dl_root / "rt" / "RtNoTime" / "RtNoTime.mp4", lib_root / "movies" / "RtNoTime (2024)" / "RtNoTime (2024).mp4"
    _write_file(s_rt, b"R" * 2000)
    d_rt.parent.mkdir(parents=True)
    os.link(s_rt, d_rt)
    _seed_dated_history(src=s_rt, dest=d_rt, date_ts=now - eight_days, title="RtNoTime", downloader="rt", download_hash="h-rt-notime")
    rt.torrents["h-rt-notime"] = {"hash": "h-rt-notime", "name": "RtNoTime", "total_size": 2000, "save_path": (dl_root / "rt" / "RtNoTime").as_posix(), "content_path": (dl_root / "rt" / "RtNoTime").as_posix(), "tags": "", "complete": 1}
    rt.files["h-rt-notime"] = [{"id": 0, "name": "RtNoTime.mp4", "size": 2000, "priority": 1}]

    # (e) 正在下载中 -> 不动
    s_dl, d_dl = dl_root / "qb" / "ActiveDl" / "ActiveDl.mp4", lib_root / "movies" / "ActiveDl (2024)" / "ActiveDl (2024).mp4"
    _write_file(s_dl, b"D" * 2000)
    d_dl.parent.mkdir(parents=True)
    os.link(s_dl, d_dl)
    _seed_dated_history(src=s_dl, dest=d_dl, date_ts=now - eight_days, title="ActiveDl", downloader="qb", download_hash="h-active-dl")
    qb.add_torrent(thash="h-active-dl", name="ActiveDl", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "ActiveDl/ActiveDl.mp4", "size": 2000, "priority": 1}], state="downloading", progress=0.8, amount_left=400, completion_on=int(now - eight_days))
    qb.torrents["h-active-dl"]["seeding_time"] = int(eight_days)

    # (f) 无种子整理未满 7 天 -> 不动
    d_new_single = lib_root / "movies" / "NewSingle (2024)" / "NewSingle (2024).mp4"
    _write_file(d_new_single, b"S" * 2000)
    _seed_dated_history(src=dl_root / "gone" / "NewSingle.mp4", dest=d_new_single, date_ts=now - two_days, mode="move", title="NewSingle", downloader=None, download_hash=None)

    def plex_handler(_h: str, path: str, query: dict[str, Any]):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {
                "MediaContainer": {
                    "Directory": [
                        {"key": "1", "title": "Hybrid Movies", "type": "movie", "Location": [{"path": "/plex/movies-local"}, {"path": "/plex/movies-strm"}]},
                        {"key": "2", "title": "STRM Movies", "type": "movie", "Location": [{"path": "/plex/strm-only-movies"}]},
                        {"key": "3", "title": "Local TV", "type": "show", "Location": [{"path": "/plex/tv-local"}]},
                        {"key": "4", "title": "STRM TV", "type": "show", "Location": [{"path": "/plex/tv-strm"}]},
                    ]
                }
            }
        if path == "/library/sections/1/all":
            meta = [
                {"ratingKey": "101", "title": "QbOk", "year": 2024, "Media": [
                    {"id": 1, "Part": [{"id": 1001, "file": "/plex/movies-local/QbOk (2024)/QbOk (2024).mp4", "size": 4000}]},
                    {"id": 2, "Part": [{"id": 2001, "file": "/plex/movies-strm/QbOk (2024)/QbOk (2024).strm", "size": 4000}]},
                ]},
                {"ratingKey": "102", "title": "TrCross", "year": 2024, "Guid": [{"id": "imdb://tt111"}], "Media": [
                    {"id": 3, "Part": [{"id": 1002, "file": "/plex/movies-local/TrCross (2024)/TrCross (2024).mp4", "size": 3500}]},
                ]},
                {"ratingKey": "103", "title": "MoveOk", "year": 2024, "Media": [
                    {"id": 4, "Part": [{"id": 1003, "file": "/plex/movies-local/MoveOk (2024)/MoveOk (2024).mp4", "size": 3000}]},
                    {"id": 5, "Part": [{"id": 2003, "file": "/plex/movies-strm/MoveOk (2024)/MoveOk (2024).strm", "size": 3000}]},
                ]},
                {"ratingKey": "104", "title": "TooNew", "year": 2024, "Media": [
                    {"id": 6, "Part": [{"id": 1004, "file": "/plex/movies-local/TooNew (2024)/TooNew (2024).mp4", "size": 2000}]},
                    {"id": 7, "Part": [{"id": 2004, "file": "/plex/movies-strm/TooNew (2024)/TooNew (2024).strm", "size": 2000}]},
                ]},
                {"ratingKey": "105", "title": "HrBlock", "year": 2024, "Media": [
                    {"id": 8, "Part": [{"id": 1005, "file": "/plex/movies-local/HrBlock (2024)/HrBlock (2024).mp4", "size": 2000}]},
                    {"id": 9, "Part": [{"id": 2005, "file": "/plex/movies-strm/HrBlock (2024)/HrBlock (2024).strm", "size": 2000}]},
                ]},
                {"ratingKey": "106", "title": "RtNoTime", "year": 2024, "Media": [
                    {"id": 10, "Part": [{"id": 1006, "file": "/plex/movies-local/RtNoTime (2024)/RtNoTime (2024).mp4", "size": 2000}]},
                    {"id": 11, "Part": [{"id": 2006, "file": "/plex/movies-strm/RtNoTime (2024)/RtNoTime (2024).strm", "size": 2000}]},
                ]},
                {"ratingKey": "107", "title": "ActiveDl", "year": 2024, "Media": [
                    {"id": 12, "Part": [{"id": 1007, "file": "/plex/movies-local/ActiveDl (2024)/ActiveDl (2024).mp4", "size": 2000}]},
                    {"id": 13, "Part": [{"id": 2007, "file": "/plex/movies-strm/ActiveDl (2024)/ActiveDl (2024).strm", "size": 2000}]},
                ]},
                {"ratingKey": "108", "title": "NewSingle", "year": 2024, "Media": [
                    {"id": 14, "Part": [{"id": 1008, "file": "/plex/movies-local/NewSingle (2024)/NewSingle (2024).mp4", "size": 2000}]},
                    {"id": 15, "Part": [{"id": 2008, "file": "/plex/movies-strm/NewSingle (2024)/NewSingle (2024).strm", "size": 2000}]},
                ]},
            ]
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        if path == "/library/sections/2/all":
            # 分库 STRM 电影库：匹配 imdb://tt111
            meta = [
                {"ratingKey": "202", "title": "TrCross", "year": 2024, "Guid": [{"id": "imdb://tt111"}], "Media": [
                    {"id": 20, "Part": [{"id": 2002, "file": "/plex/strm-only-movies/TrCross (2024)/TrCross (2024).strm", "size": 3500}]},
                ]},
            ]
            return 200, {"MediaContainer": {"totalSize": 1, "size": 1, "Metadata": meta}}
        if path == "/library/sections/3/all":
            if str(query.get("type")) == "2":
                shows = [
                    {"ratingKey": "300", "title": "GoodShow", "Guid": [{"id": "tmdb://999"}]},
                    {"ratingKey": "310", "title": "MissingEp", "Guid": [{"id": "tmdb://888"}]},
                ]
                return 200, {"MediaContainer": {"totalSize": 2, "size": 2, "Metadata": shows}}
            eps = [
                {"ratingKey": "301", "grandparentRatingKey": "300", "grandparentTitle": "GoodShow", "title": "E01", "parentIndex": 1, "index": 1, "Media": [
                    {"id": 31, "Part": [{"id": 1301, "file": "/plex/tv-local/GoodShow (2024)/Season 01/GoodShow - S01E01.mp4", "size": 2000}]},
                ]},
                {"ratingKey": "302", "grandparentRatingKey": "300", "grandparentTitle": "GoodShow", "title": "E02", "parentIndex": 1, "index": 2, "Media": [
                    {"id": 32, "Part": [{"id": 1302, "file": "/plex/tv-local/GoodShow (2024)/Season 01/GoodShow - S01E02.mp4", "size": 2100}]},
                ]},
                {"ratingKey": "311", "grandparentRatingKey": "310", "grandparentTitle": "MissingEp", "title": "E01", "parentIndex": 1, "index": 1, "Media": [
                    {"id": 33, "Part": [{"id": 1311, "file": "/plex/tv-local/MissingEp (2024)/Season 01/MissingEp - S01E01.mp4", "size": 2000}]},
                ]},
                {"ratingKey": "312", "grandparentRatingKey": "310", "grandparentTitle": "MissingEp", "title": "E02", "parentIndex": 1, "index": 2, "Media": [
                    {"id": 34, "Part": [{"id": 1312, "file": "/plex/tv-local/MissingEp (2024)/Season 01/MissingEp - S01E02.mp4", "size": 2000}]},
                ]},
            ]
            return 200, {"MediaContainer": {"totalSize": len(eps), "size": len(eps), "Metadata": eps}}
        if path == "/library/sections/4/all":
            if str(query.get("type")) == "2":
                shows = [
                    {"ratingKey": "400", "title": "GoodShow", "Guid": [{"id": "tmdb://999"}]},
                    {"ratingKey": "410", "title": "MissingEp", "Guid": [{"id": "tmdb://888"}]},
                ]
                return 200, {"MediaContainer": {"totalSize": 2, "size": 2, "Metadata": shows}}
            # GoodShow 两集全有 STRM；MissingEp 只有 E01 有 STRM、缺 E02！
            eps = [
                {"ratingKey": "401", "grandparentRatingKey": "400", "grandparentTitle": "GoodShow", "title": "E01", "parentIndex": 1, "index": 1, "Media": [
                    {"id": 41, "Part": [{"id": 2301, "file": "/plex/tv-strm/GoodShow (2024)/Season 01/GoodShow - S01E01.strm", "size": 2000}]},
                ]},
                {"ratingKey": "402", "grandparentRatingKey": "400", "grandparentTitle": "GoodShow", "title": "E02", "parentIndex": 1, "index": 2, "Media": [
                    {"id": 42, "Part": [{"id": 2302, "file": "/plex/tv-strm/GoodShow (2024)/Season 01/GoodShow - S01E02.strm", "size": 2100}]},
                ]},
                {"ratingKey": "411", "grandparentRatingKey": "410", "grandparentTitle": "MissingEp", "title": "E01", "parentIndex": 1, "index": 1, "Media": [
                    {"id": 43, "Part": [{"id": 2311, "file": "/plex/tv-strm/MissingEp (2024)/Season 01/MissingEp - S01E01.strm", "size": 2000}]},
                ]},
            ]
            return 200, {"MediaContainer": {"totalSize": len(eps), "size": len(eps), "Metadata": eps}}
        return 404, {}

    plugin, _, calls = _make_release_plugin(plex_handler, helper, clock_box=[now])
    ms_configs = {"HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})}

    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = []
        plugin.init_plugin({"enabled": True, "release_local_enabled": True, "release_local_min_days": 7})
        try:
            plugin.refresh_servers_and_libraries()
            key = plugin.get_status().connection.plugin_key

            # 普通用户调 3 个管理员接口一律 403
            user_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=False))
            assert user_client.get("/api/v1/plugin/Cirvel/release/preview").status_code == 403
            assert user_client.post("/api/v1/plugin/Cirvel/release/confirm").status_code == 403
            assert user_client.post("/api/v1/plugin/Cirvel/release/confirm-small", json={"group_id": "g", "action": "keep_local"}).status_code == 403

            admin_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=True))
            # POST /status 返回真实 features.release_local=True
            st_r = admin_client.post(_FIXTURE["status"]["path"], json={"server_uuid": known_uuid}, headers={_FIXTURE["header"]: key})
            assert st_r.status_code == 200 and st_r.json()["features"]["release_local"] is True

            # 首次未确认前：preview 可看到精确 4 组与预计腾出空间，但 /release/list 必须返回空 groups！
            prev_r = admin_client.get("/api/v1/plugin/Cirvel/release/preview")
            assert prev_r.status_code == 200 and prev_r.json()["success"] is True
            pdata = prev_r.json()["data"]
            assert pdata["confirmed"] is False and pdata["total_groups"] == 4
            assert {g["title"] for g in pdata["groups"]} == {"QbOk", "TrCross", "MoveOk", "GoodShow"}
            assert pdata["total_estimated_freed_bytes"] == 4000 + 3500 + 3000 + 2000 + 2100

            list_before = admin_client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers={_FIXTURE["header"]: key})
            assert list_before.status_code == 200 and list_before.json() == {"groups": []}

            # 用户确认首次清单后：/release/list 返回按 1G-contract.md 格式组装的 4 组（含 Plex 视角 local_path）
            assert admin_client.post("/api/v1/plugin/Cirvel/release/confirm").status_code == 200
            list_after = admin_client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers={_FIXTURE["header"]: key})
            assert list_after.status_code == 200
            groups = list_after.json()["groups"]
            assert len(groups) == 4
            by_part = {f["strm_part_id"]: f for g in groups for f in g["files"]}
            assert by_part[2001] == {"strm_part_id": 2001, "local_path": "/plex/movies-local/QbOk (2024)/QbOk (2024).mp4", "local_size": 4000}
            assert by_part[2002] == {"strm_part_id": 2002, "local_path": "/plex/movies-local/TrCross (2024)/TrCross (2024).mp4", "local_size": 3500}
            assert by_part[2003]["local_size"] == 3000
            assert 2301 in by_part and 2302 in by_part and 2311 not in by_part
            # 确认 MoveOk 的无种子 group_id 格式
            assert any(g["group_id"] == f"single:{hid_mv}" for g in groups)
            # 确认零调用 /library/metadata/{id}
            assert not any(p.startswith("/library/metadata/") for _, p, _ in calls)
        finally:
            plugin.stop_service()


def test_release_small_cloud_confirm_stale_dedup_and_four_step_restart_recovery(tmp_path: Path) -> None:
    """网盘较小需用户确认、超 2 小时与重复结果处理、四步每步后重启续做、Plex 迟迟不去掉本地与移动整理全流程。"""
    now_box = [1_766_700_000.0]
    eight_days = 8 * 86400.0
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]

    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)

    # 1. 小网盘测试片（本地 5000，网盘 3000）+ 刮削海报/.nfo/.plexmatch + qB 主种 + TR 同目录辅种
    s1 = dl_root / "shared" / "SmallCloud" / "SmallCloud.mp4"
    d1_dir = lib_root / "SmallCloud (2024)"
    d1 = d1_dir / "SmallCloud (2024).mp4"
    _write_file(s1, b"S" * 5000)
    d1_dir.mkdir(parents=True)
    os.link(s1, d1)
    _write_file(d1_dir / "poster.jpg", b"jpg")
    _write_file(d1_dir / "SmallCloud (2024).nfo", b"<movie/>")
    _write_file(d1_dir / ".plexmatch", b"title: SmallCloud\n")
    hid1 = _seed_dated_history(src=s1, dest=d1, date_ts=now_box[0] - eight_days, title="SmallCloud", downloader="qb", download_hash="h-sc-qb")

    # 2. 移动方式整理片（无本地源文件、无种子）
    d2_dir = lib_root / "MoveRel (2024)"
    d2 = d2_dir / "MoveRel (2024).mp4"
    _write_file(d2, b"M" * 4000)
    _write_file(d2_dir / "poster.jpg", b"jpg")
    hid2 = _seed_dated_history(src=dl_root / "gone" / "MoveRel.mp4", dest=d2, date_ts=now_box[0] - eight_days, mode="move", title="MoveRel", downloader=None, download_hash=None)

    qb, tr = _FakeQbClient(), _FakeTrClient()
    qb.add_torrent(thash="h-sc-qb", name="SmallCloud", save_path=(dl_root / "shared").as_posix(), files=[{"id": 0, "name": "SmallCloud/SmallCloud.mp4", "size": 5000, "priority": 1}], completion_on=int(now_box[0] - eight_days))
    qb.torrents["h-sc-qb"]["seeding_time"] = int(eight_days)
    tr.add_torrent(thash="h-sc-tr", name="SmallCloud.Cross", download_dir=(dl_root / "shared").as_posix(), files=[_FakeTrFile(id=0, name="SmallCloud/SmallCloud.mp4", size=5000)], done_date=int(now_box[0] - eight_days))
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)

    plex_state = {"local_1_present": True, "local_2_present": True, "strm_1_present": True, "strm_2_present": True, "scans": []}

    def plex_handler(_h: str, path: str, query: dict[str, Any]):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Hybrid Movies", "type": "movie", "Location": [{"path": "/plex/local"}, {"path": "/plex/strm"}]}]}}
        if path == "/library/sections/1/refresh":
            plex_state["scans"].append(query.get("path"))
            return 200, {}
        if path == "/library/sections/1/all":
            m1_parts = []
            if plex_state["local_1_present"]:
                m1_parts.append({"id": 1, "Part": [{"id": 11, "file": "/plex/local/SmallCloud (2024)/SmallCloud (2024).mp4", "size": 5000}]})
            if plex_state["strm_1_present"]:
                m1_parts.append({"id": 2, "Part": [{"id": 21, "file": "/plex/strm/SmallCloud (2024)/SmallCloud (2024).strm", "size": 3000}]})
            m2_parts = []
            if plex_state["local_2_present"]:
                m2_parts.append({"id": 3, "Part": [{"id": 12, "file": "/plex/local/MoveRel (2024)/MoveRel (2024).mp4", "size": 4000}]})
            if plex_state["strm_2_present"]:
                m2_parts.append({"id": 4, "Part": [{"id": 22, "file": "/plex/strm/MoveRel (2024)/MoveRel (2024).strm", "size": 4000}]})
            all_meta = [
                {"ratingKey": "10", "title": "SmallCloud", "year": 2024, "Media": m1_parts},
                {"ratingKey": "20", "title": "MoveRel", "year": 2024, "Media": m2_parts},
            ]
            if "id" in query:
                wanted = set(str(query["id"]).split(","))
                all_meta = [m for m in all_meta if m["ratingKey"] in wanted]
            return 200, {"MediaContainer": {"totalSize": len(all_meta), "size": len(all_meta), "Metadata": all_meta}}
        return 404, {}

    shared_store: dict[str, Any] = {}
    ms_configs = {"HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})}

    def boot_plugin() -> Cirvel:
        p, _, _ = _make_release_plugin(plex_handler, helper, store=shared_store, clock_box=now_box)
        p.systemconfig = MagicMock()
        p.systemconfig.get.return_value = []
        p._configured_roots = (lib_root.as_posix(),)
        p._download_roots = (dl_root.as_posix(),)
        p._enabled = True
        p._ready = True
        p._release_local_enabled = True
        p._plugin_key = "k" * 48
        p._release_local.load_persisted(shared_store.get("release_local_state"))
        p._linked_cleanup.load_persisted(raw_tasks=shared_store.get("cleanup_tasks"), raw_state_log=shared_store.get("cleanup_state_log"))
        p._release_local.configure(enabled=True, min_seeding_days=7)
        with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
            mock_ms.return_value.get_configs.return_value = ms_configs
            p.refresh_servers_and_libraries()
        p._configured_roots = (lib_root.as_posix(),)
        p._download_roots = (dl_root.as_posix(),)
        return p

    p1 = boot_plugin()
    client = _mount_plugin(p1, token_user=SimpleNamespace(super_user=True))
    auth = {_FIXTURE["header"]: "k" * 48}
    assert client.post("/api/v1/plugin/Cirvel/release/confirm").status_code == 200

    groups = client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers=auth).json()["groups"]
    g_small = next(g for g in groups if g["files"][0]["strm_part_id"] == 21)
    g_move = next(g for g in groups if g["files"][0]["strm_part_id"] == 22)

    # 1. checked_at 超 24 小时 -> 200 忽略不建单（3 小时内仍有效）
    r_stale = client.post(
        "/api/v1/plugin/Cirvel/release/result",
        json={"server_uuid": known_uuid, "group_id": g_small["group_id"], "checked_at": int(now_box[0] - 86500), "files": [{"strm_part_id": 21, "status": "ok", "size": 5000}]},
        headers=auth,
    )
    assert r_stale.status_code == 200 and r_stale.json()["reason"] == "stale_check"

    # 2. 网盘比本地小（3000 < 5000，且 3 小时前的检查结果仍在 24 小时内）-> 绝不自动释放，进入 release_confirm 待确认
    r_sm = client.post(
        "/api/v1/plugin/Cirvel/release/result",
        json={"server_uuid": known_uuid, "group_id": g_small["group_id"], "checked_at": int(now_box[0] - 10800), "files": [{"strm_part_id": 21, "status": "ok", "size": 3000}]},
        headers=auth,
    )
    assert r_sm.status_code == 200 and r_sm.json()["status"] == "needs_confirmation"
    assert d1.exists() and s1.exists()
    assert any(a.category == "release_confirm" for a in p1.get_status().linked_cleanup.attention_items)

    # 用户点「仍然释放」且结果 <= 24 小时、条件仍满足 -> 直接建释放任务并唤醒，不必等下一轮；重投 /release/result 去重
    r_force = client.post("/api/v1/plugin/Cirvel/release/confirm-small", json={"group_id": g_small["group_id"], "action": "force_release"})
    assert r_force.status_code == 200 and r_force.json()["success"] is True
    assert "已开始释放" in r_force.json()["message"]
    assert len(r_force.json()["data"]["active_jobs"]) == 1
    r_dup = client.post(
        "/api/v1/plugin/Cirvel/release/result",
        json={"server_uuid": known_uuid, "group_id": g_small["group_id"], "checked_at": int(now_box[0]), "files": [{"strm_part_id": 21, "status": "ok", "size": 3000}]},
        headers=auth,
    )
    assert r_dup.status_code == 200 and r_dup.json()["status"] == "duplicate"

    # 同时接受移动方式整理的片子
    r_mv = client.post(
        "/api/v1/plugin/Cirvel/release/result",
        json={"server_uuid": known_uuid, "group_id": g_move["group_id"], "checked_at": int(now_box[0]), "files": [{"strm_part_id": 22, "status": "ok", "size": 4000}]},
        headers=auth,
    )
    assert r_mv.status_code == 200 and r_mv.json()["status"] == "accepted"

    # Step 1：只删媒体库视频，留目录与海报，发局部扫描 -> 进入 wait_plex
    p1._release_local.process_active_jobs()
    assert not d1.exists() and d1_dir.exists() and (d1_dir / "poster.jpg").exists() and s1.exists()
    assert not d2.exists() and d2_dir.exists() and (d2_dir / "poster.jpg").exists()
    assert all(j.phase == "wait_plex" for j in p1._release_local.get_status().active_jobs)
    assert len(plex_state["scans"]) == 2

    # 模拟第 1 步后重启！Plex 迟迟不去掉本地版本 -> 绝不跳步、源文件与种子完好；35 秒不催扫且不进需要处理，满 2 分钟才补发扫描（#1 #2）
    now_box[0] += 35.0
    p2 = boot_plugin()
    p2._release_local.process_active_jobs()
    assert s1.exists() and "h-sc-qb" in qb.torrents and "h-sc-tr" in tr.torrents and TransferHistoryOper().get(hid1) is not None
    assert (d1_dir / "poster.jpg").exists() and len(plex_state["scans"]) == 2
    assert not any(a.item_id.startswith("release_job:") for a in p2.get_status().linked_cleanup.attention_items)
    now_box[0] += 90.0
    p2._release_local.process_active_jobs()
    assert len(plex_state["scans"]) >= 4
    assert all(j.phase == "wait_plex" for j in p2._release_local.get_status().active_jobs)

    # Plex 终于去掉本地版本且 STRM 仍在 -> Step 2 完成后立刻模拟重启，验证 Step 3 续做
    plex_state["local_1_present"] = False
    plex_state["local_2_present"] = False
    now_box[0] += 10.0

    p3 = boot_plugin()
    p3._release_local.process_active_jobs(should_stop=lambda: any(j.phase == "cleanup_companions" for j in p3._release_local.get_status().active_jobs))
    assert any(j.phase == "cleanup_companions" for j in p3._release_local.get_status().active_jobs)
    assert s1.exists() and (d1_dir / "poster.jpg").exists()

    # Step 3 完成后再次模拟重启 -> 验证直接从 Step 4 (cleanup_source) 续做不重头也不跳步（空目录交 delete_sync 等 Plex 确认后再删）
    p4 = boot_plugin()
    p4._release_local.process_active_jobs(should_stop=lambda: any(j.phase == "cleanup_source" for j in p4._release_local.get_status().active_jobs))
    assert any(j.phase == "cleanup_source" for j in p4._release_local.get_status().active_jobs)
    assert not (d1_dir / "poster.jpg").exists() and not (d1_dir / ".plexmatch").exists() and s1.exists() and TransferHistoryOper().get(hid1) is not None
    assert any(p.mp_dir == d1_dir.as_posix() for p in p4._delete_sync.get_status().pending_cleanups)

    # 重启 p5 完成第 4 步：源文件、主辅种、整理记录全部收尾
    p5 = boot_plugin()
    p5._release_local.process_active_jobs()
    assert not (d2_dir / "poster.jpg").exists()
    assert not s1.exists() and qb.torrents == {} and tr.torrents == {}
    assert TransferHistoryOper().get(hid1) is None and TransferHistoryOper().get(hid2) is None
    assert p5._release_local.get_status().active_jobs == []
    rel_acts = [a for a in p5.get_status().linked_cleanup.recent_activities if a.kind == "release_local"]
    assert len(rel_acts) == 2
    by_t = {a.title: a for a in rel_acts}
    assert by_t["SmallCloud"].freed_bytes >= 5000
    assert by_t["MoveRel"].freed_bytes >= 4000


def test_release_pauses_and_recovers_when_strm_vanishes_midway_and_drops_before_start(tmp_path: Path) -> None:
    """#2 & #3 & #6：动手前 STRM 不见静默取消不打扰；本地删完后 STRM 暂时消失则停步每 10 分钟重查，回来后（即使 Plex STRM 大小变化）继续完成。"""
    now_box = [1_766_700_000.0]
    eight_days = 8 * 86400.0
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    dl_root, lib_root = tmp_path / "dl", tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)

    src = dl_root / "qb" / "VanishStrm" / "VanishStrm.mp4"
    mdir = lib_root / "VanishStrm (2024)"
    dest = mdir / "VanishStrm (2024).mp4"
    _write_file(src, b"V" * 4000)
    mdir.mkdir(parents=True)
    os.link(src, dest)
    _write_file(mdir / "poster.jpg", b"jpg")
    hid = _seed_dated_history(src=src, dest=dest, date_ts=now_box[0] - eight_days, title="VanishStrm", downloader="qb", download_hash="h-vs")

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-vs", name="VanishStrm", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "VanishStrm/VanishStrm.mp4", "size": 4000, "priority": 1}], completion_on=int(now_box[0] - eight_days))
    qb.torrents["h-vs"]["seeding_time"] = int(eight_days)
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)

    state: dict[str, Any] = {"local_ok": True, "strm_ok": True, "strm_size": None, "local_size": 4000}

    def plex_handler(_h: str, path: str, query: dict[str, Any]):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Hybrid", "type": "movie", "Location": [{"path": "/plex/l"}, {"path": "/plex/s"}]}]}}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            media = []
            if state["local_ok"]:
                media.append({"id": 1, "Part": [{"id": 11, "file": "/plex/l/VanishStrm (2024)/VanishStrm (2024).mp4", "size": state["local_size"]}]})
            if state["strm_ok"]:
                part: dict[str, Any] = {"id": 21, "file": "/plex/s/VanishStrm (2024)/VanishStrm (2024).strm"}
                if state["strm_size"] is not None:
                    part["size"] = state["strm_size"]
                media.append({"id": 2, "Part": [part]})
            meta = [{"ratingKey": "55", "title": "VanishStrm", "year": 2024, "Media": media}] if media else []
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        return 404, {}

    plugin, _, _ = _make_release_plugin(plex_handler, helper, clock_box=now_box)
    plugin.systemconfig = MagicMock()
    plugin.systemconfig.get.return_value = []
    plugin._enabled = True
    plugin._ready = True
    plugin._plugin_key = "k" * 48
    plugin._release_local.configure(enabled=True, min_seeding_days=7)
    plugin._release_local.confirm_initial_list()
    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = {"HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})}
        plugin.refresh_servers_and_libraries()
    plugin._configured_roots = (lib_root.as_posix(),)
    plugin._download_roots = (dl_root.as_posix(),)

    client = _mount_plugin(plugin)
    auth = {_FIXTURE["header"]: "k" * 48}
    # A0. 无 STRM 时评估直接跳过，完全不巡检下载器（#5）
    dl_calls = {"n": 0}
    orig_inspect = plugin._release_local._downloaders.inspect_all

    def spy_inspect():
        dl_calls["n"] += 1
        return orig_inspect()

    plugin._release_local._downloaders.inspect_all = spy_inspect  # type: ignore[method-assign]
    state["strm_ok"] = False
    assert client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers=auth).json()["groups"] == []
    assert dl_calls["n"] == 0
    state["strm_ok"] = True

    gid = client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers=auth).json()["groups"][0]["group_id"]

    # A. 动手前 STRM 不见 / 校验结果过期 -> 静默取消，不删任何文件，不进需要处理（#2 + #6）
    assert client.post(
        "/api/v1/plugin/Cirvel/release/result",
        json={"server_uuid": known_uuid, "group_id": gid, "checked_at": int(now_box[0]), "files": [{"strm_part_id": 21, "status": "ok", "size": 4000}]},
        headers=auth,
    ).status_code == 200
    state["strm_ok"] = False
    plugin._release_local.process_active_jobs()
    assert dest.exists() and src.exists() and plugin._release_local.get_status().active_jobs == []
    assert plugin.get_status().linked_cleanup.attention_items == []

    # 校验结果超 24 小时过期同样静默取消不打扰（超过 2 小时仍有效）
    state["strm_ok"] = True
    gid = client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers=auth).json()["groups"][0]["group_id"]
    assert client.post(
        "/api/v1/plugin/Cirvel/release/result",
        json={"server_uuid": known_uuid, "group_id": gid, "checked_at": int(now_box[0]), "files": [{"strm_part_id": 21, "status": "ok", "size": 4000}]},
        headers=auth,
    ).status_code == 200
    now_box[0] += 86500.0
    plugin._release_local.process_active_jobs()
    assert dest.exists() and src.exists() and plugin._release_local.get_status().active_jobs == []
    assert plugin.get_status().linked_cleanup.attention_items == []

    # C. 仍然释放遇到超 24 小时或条件变化（例如加了 H&R）不立刻建单，应答写明等下一轮
    admin_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=True))
    gid = client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers=auth).json()["groups"][0]["group_id"]
    assert client.post(
        "/api/v1/plugin/Cirvel/release/result",
        json={"server_uuid": known_uuid, "group_id": gid, "checked_at": int(now_box[0]), "files": [{"strm_part_id": 21, "status": "ok", "size": 2000}]},
        headers=auth,
    ).json()["status"] == "needs_confirmation"
    now_box[0] += 86500.0
    r_exp = admin_client.post("/api/v1/plugin/Cirvel/release/confirm-small", json={"group_id": gid, "action": "force_release"})
    assert r_exp.status_code == 200 and r_exp.json()["success"] is True
    assert "超过 24 小时" in r_exp.json()["message"] and r_exp.json()["data"]["active_jobs"] == []

    # 重新收到更小结果，此时给种子加上 H&R 令条件不再满足 -> 点「仍然释放」不立刻建单，应答写明条件已变化等下一轮
    assert client.post(
        "/api/v1/plugin/Cirvel/release/result",
        json={"server_uuid": known_uuid, "group_id": gid, "checked_at": int(now_box[0]), "files": [{"strm_part_id": 21, "status": "ok", "size": 1500}]},
        headers=auth,
    ).json()["status"] == "needs_confirmation"
    qb.torrents["h-vs"]["tags"] = "H&R"
    r_chg = admin_client.post("/api/v1/plugin/Cirvel/release/confirm-small", json={"group_id": gid, "action": "force_release"})
    assert r_chg.status_code == 200 and r_chg.json()["success"] is True
    assert "条件已变化" in r_chg.json()["message"] and r_chg.json()["data"]["active_jobs"] == []
    qb.torrents["h-vs"]["tags"] = ""

    # 确认记录绑定当时的本地大小：本地文件换过（洗版成 6000 字节的新文件覆盖同一目标路径）必须重新询问；没换过（4000 字节）不再多问直接接受
    src_upg = dl_root / "qb" / "VanishStrm.4K" / "VanishStrm.4K.mp4"
    _write_file(src_upg, b"U" * 6000)
    dest.unlink()
    os.link(src_upg, dest)
    hid_upg = _seed_dated_history(src=src_upg, dest=dest, date_ts=now_box[0] - eight_days, title="VanishStrm", downloader="qb", download_hash="h-vs-4k")
    qb.add_torrent(thash="h-vs-4k", name="VanishStrm.4K", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "VanishStrm.4K/VanishStrm.4K.mp4", "size": 6000, "priority": 1}], completion_on=int(now_box[0] - eight_days))
    qb.torrents["h-vs-4k"]["seeding_time"] = int(eight_days)
    state["local_size"] = 6000
    gid_upg = client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers=auth).json()["groups"][0]["group_id"]
    r_reask = client.post(
        "/api/v1/plugin/Cirvel/release/result",
        json={"server_uuid": known_uuid, "group_id": gid_upg, "checked_at": int(now_box[0]), "files": [{"strm_part_id": 21, "status": "ok", "size": 1500}]},
        headers=auth,
    )
    assert r_reask.status_code == 200 and r_reask.json()["status"] == "needs_confirmation"
    plugin._release_local._small_confirm_items.pop(gid_upg, None)
    TransferHistoryOper().delete(hid_upg)
    qb.torrents.pop("h-vs-4k", None)

    dest.unlink()
    os.link(src, dest)
    state["local_size"] = 4000
    assert client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers=auth).status_code == 200
    r_no_reask = client.post(
        "/api/v1/plugin/Cirvel/release/result",
        json={"server_uuid": known_uuid, "group_id": gid, "checked_at": int(now_box[0]), "files": [{"strm_part_id": 21, "status": "ok", "size": 1500}]},
        headers=auth,
    )
    assert r_no_reask.status_code == 200 and r_no_reask.json()["status"] == "accepted"
    plugin._release_local._active_jobs.clear()
    plugin._release_local._confirmed_small_groups.clear()

    # B. 恢复后正常动手：Step 1 删完本地视频进入 wait_plex，此时 STRM 暂时消失 -> 停在 wait_plex 每 10 分钟重查，绝不放弃也不删源文件
    state["strm_ok"] = True
    gid = client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers=auth).json()["groups"][0]["group_id"]
    assert client.post(
        "/api/v1/plugin/Cirvel/release/result",
        json={"server_uuid": known_uuid, "group_id": gid, "checked_at": int(now_box[0]), "files": [{"strm_part_id": 21, "status": "ok", "size": 4000}]},
        headers=auth,
    ).status_code == 200
    plugin._release_local.process_active_jobs()
    assert not dest.exists() and src.exists()

    state["local_ok"] = False
    state["strm_ok"] = False
    now_box[0] += 10.0
    plugin._release_local.process_active_jobs()
    assert src.exists() and "h-vs" in qb.torrents and TransferHistoryOper().get(hid) is not None
    assert (mdir / "poster.jpg").exists() and len(plugin._release_local.get_status().active_jobs) == 1
    assert any("STRM" in a.reason and "10 分钟" in a.reason for a in plugin.get_status().linked_cleanup.attention_items)

    # 未满 10 分钟不提前重查；满 10 分钟后 STRM 回到 Plex 且 Plex 分析出了新大小（#3 不比 Plex STRM 大小）-> 顺利完成释放！
    state["strm_ok"] = True
    state["strm_size"] = 987654
    now_box[0] += 300.0
    plugin._release_local.process_active_jobs()
    assert src.exists()
    now_box[0] += 310.0
    plugin._release_local.process_active_jobs()
    assert not src.exists() and not (mdir / "poster.jpg").exists() and qb.torrents == {} and TransferHistoryOper().get(hid) is None
    assert any(p.mp_dir == mdir.as_posix() for p in plugin._delete_sync.get_status().pending_cleanups)
    assert plugin._release_local.get_status().active_jobs == []


def test_plex_delete_companion_cleanup_movie_season_and_hybrid_strm(tmp_path: Path) -> None:
    """第八节末尾：Plex 删完后共用代码收拾电影海报/nfo/.plexmatch、整季逐集删与同目录混合库 STRM。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media"
    (lib_root / "movies").mkdir(parents=True)
    (lib_root / "tv").mkdir(parents=True)
    (lib_root / "hybrid").mkdir(parents=True)

    helper = _FakeDownloaderHelper()
    plugin, _, _ = _make_release_plugin(lambda *_a: (404, {}), helper)
    plugin._configured_roots = ((lib_root / "movies").as_posix(), (lib_root / "tv").as_posix(), (lib_root / "hybrid").as_posix())
    plugin._download_roots = (dl_root.as_posix(),)
    plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"])

    # 1. 带海报/.nfo/.plexmatch 的电影：删完后清空附属文件，留着空电影目录交 delete_sync
    sm = dl_root / "m" / "Scraped.mp4"
    m_dir = lib_root / "movies" / "Scraped (2024)"
    dm = m_dir / "Scraped (2024).mp4"
    _write_file(sm, b"movie-data")
    _write_file(dm, b"movie-data")
    _write_file(m_dir / "poster.jpg", b"jpg")
    _write_file(m_dir / "Scraped (2024).nfo", b"<movie/>")
    _write_file(m_dir / ".plexmatch", b"title: Scraped\n")
    _seed_history(src=sm, dest=dm, title="Scraped", downloader=None, download_hash=None)
    dm.unlink()

    plugin._linked_cleanup.accept_events("id:srv1", [
        IntegrationEvent(
            event_id="ev-comp-m", type="media.deleted", time=1766700000,
            item=IntegrationEventItem(type="movie", title="Scraped", year=2024),
            deleted_parts=[IntegrationEventPart(path="/plex/Scraped (2024)/Scraped (2024).mp4", kind="local", size=len(b"movie-data"))],
        )
    ])
    plugin._linked_cleanup.process_pending()
    assert not sm.exists()
    assert not (m_dir / "poster.jpg").exists() and not (m_dir / "Scraped (2024).nfo").exists() and not (m_dir / ".plexmatch").exists()
    assert m_dir.exists()  # 留着空文件夹交给 delete_sync 等 Plex 扫完后再 rmdir
    assert any(p.mp_dir == m_dir.as_posix() for p in plugin._delete_sync.get_status().pending_cleanups)

    # 2. 整季逐集删：删 E01 时只删 E01 同名附属，删完 E02 时连 Season 01 和剧目录 .plexmatch/tvshow.nfo 一并清干净并登记空目录
    se1, se2 = dl_root / "tv" / "E01.mp4", dl_root / "tv" / "E02.mp4"
    show_dir = lib_root / "tv" / "MiniShow (2024)"
    s1_dir = show_dir / "Season 01"
    de1, de2 = s1_dir / "MiniShow - S01E01.mp4", s1_dir / "MiniShow - S01E02.mp4"
    _write_file(se1, b"ep1-body")
    _write_file(se2, b"ep2-body")
    _write_file(de1, b"ep1-body")
    _write_file(de2, b"ep2-body")
    _write_file(s1_dir / "MiniShow - S01E01.nfo", b"<ep1/>")
    _write_file(s1_dir / "MiniShow - S01E01-thumb.jpg", b"t1")
    _write_file(s1_dir / "MiniShow - S01E02.nfo", b"<ep2/>")
    _write_file(s1_dir / ".plexmatch", b"season: 1\n")
    _write_file(show_dir / "tvshow.nfo", b"<tvshow/>")
    _write_file(show_dir / "poster.jpg", b"poster")
    _write_file(show_dir / ".plexmatch", b"title: MiniShow\n")
    _seed_history(src=se1, dest=de1, mtype="电视剧", title="MiniShow", seasons="S01", episodes="E01", downloader=None, download_hash=None)
    _seed_history(src=se2, dest=de2, mtype="电视剧", title="MiniShow", seasons="S01", episodes="E02", downloader=None, download_hash=None)

    de1.unlink()
    plugin._linked_cleanup.accept_events("id:srv1", [
        IntegrationEvent(
            event_id="ev-comp-e1", type="media.deleted", time=1766700001,
            item=IntegrationEventItem(type="episode", title="E01", show_title="MiniShow", season=1, episode=1),
            deleted_parts=[IntegrationEventPart(path="/plex/MiniShow (2024)/Season 01/MiniShow - S01E01.mp4", kind="local", size=len(b"ep1-body"))],
        )
    ])
    plugin._linked_cleanup.process_pending()
    assert not (s1_dir / "MiniShow - S01E01.nfo").exists() and not (s1_dir / "MiniShow - S01E01-thumb.jpg").exists()
    assert (s1_dir / "MiniShow - S01E02.nfo").exists() and (s1_dir / ".plexmatch").exists() and (show_dir / "tvshow.nfo").exists()

    de2.unlink()
    plugin._linked_cleanup.accept_events("id:srv1", [
        IntegrationEvent(
            event_id="ev-comp-e2", type="media.deleted", time=1766700002,
            item=IntegrationEventItem(type="episode", title="E02", show_title="MiniShow", season=1, episode=2),
            deleted_parts=[IntegrationEventPart(path="/plex/MiniShow (2024)/Season 01/MiniShow - S01E02.mp4", kind="local", size=len(b"ep2-body"))],
        )
    ])
    plugin._linked_cleanup.process_pending()
    assert not (s1_dir / "MiniShow - S01E02.nfo").exists() and not (s1_dir / ".plexmatch").exists()
    assert not (show_dir / "tvshow.nfo").exists() and not (show_dir / "poster.jpg").exists() and not (show_dir / ".plexmatch").exists()
    pend_s1 = next(p for p in plugin._delete_sync.get_status().pending_cleanups if p.mp_dir == s1_dir.as_posix())
    assert show_dir.as_posix() in pend_s1.created_dirs

    # 3. 同目录有同名 STRM 的混合库：删本地版本后绝不动 .strm、共用海报及同主名外挂字幕
    sh = dl_root / "hyb" / "HybFilm.mp4"
    h_dir = lib_root / "hybrid" / "HybFilm (2024)"
    dh = h_dir / "HybFilm (2024).mp4"
    h_strm = h_dir / "HybFilm (2024).strm"
    _write_file(sh, b"hyb-body")
    _write_file(dh, b"hyb-body")
    _write_file(h_strm, b"http://example/hyb.mp4\n")
    _write_file(h_dir / "poster.jpg", b"keep-poster")
    _write_file(h_dir / "HybFilm (2024).zh.srt", b"sub")
    _seed_history(src=sh, dest=dh, title="HybFilm", downloader=None, download_hash=None)
    dh.unlink()

    plugin._linked_cleanup.accept_events("id:srv1", [
        IntegrationEvent(
            event_id="ev-comp-hyb", type="media.deleted", time=1766700003,
            item=IntegrationEventItem(type="movie", title="HybFilm", year=2024),
            deleted_parts=[IntegrationEventPart(path="/plex/HybFilm (2024)/HybFilm (2024).mp4", kind="local", size=len(b"hyb-body"))],
            remaining_parts=[IntegrationEventPart(path="/plex/HybFilm (2024)/HybFilm (2024).strm", kind="strm", size=len(b"hyb-body"))],
        )
    ])
    plugin._linked_cleanup.process_pending()
    assert h_strm.exists() and (h_dir / "poster.jpg").exists() and (h_dir / "HybFilm (2024).zh.srt").exists()
    assert not any(p.mp_dir == h_dir.as_posix() for p in plugin._delete_sync.get_status().pending_cleanups)

    # 4. #4 目录树检查：剧名/第一集.mp4 与 剧名/Season 2/S02E01.mp4 并存，删掉第一集绝不能清掉整剧海报与 .plexmatch
    s_flat = dl_root / "tv" / "FlatEp1.mp4"
    mix_show = lib_root / "tv" / "MixedLayoutShow (2024)"
    d_flat = mix_show / "MixedLayoutShow - S01E01.mp4"
    d_s2 = mix_show / "Season 2" / "MixedLayoutShow - S02E01.mp4"
    _write_file(s_flat, b"flat-ep1")
    _write_file(d_flat, b"flat-ep1")
    _write_file(d_s2, b"s2-ep1")
    _write_file(mix_show / "MixedLayoutShow - S01E01.nfo", b"<ep1/>")
    _write_file(mix_show / "poster.jpg", b"show-poster")
    _write_file(mix_show / ".plexmatch", b"title: MixedLayoutShow\n")
    _seed_history(src=s_flat, dest=d_flat, mtype="电视剧", title="MixedLayoutShow", seasons="S01", episodes="E01", downloader=None, download_hash=None)
    d_flat.unlink()

    plugin._linked_cleanup.accept_events("id:srv1", [
        IntegrationEvent(
            event_id="ev-comp-tree", type="media.deleted", time=1766700004,
            item=IntegrationEventItem(type="episode", title="E01", show_title="MixedLayoutShow", season=1, episode=1),
            deleted_parts=[IntegrationEventPart(path="/plex/tv/MixedLayoutShow (2024)/MixedLayoutShow - S01E01.mp4", kind="local", size=len(b"flat-ep1"))],
        )
    ])
    plugin._linked_cleanup.process_pending()
    assert not (mix_show / "MixedLayoutShow - S01E01.nfo").exists()
    assert (mix_show / "poster.jpg").exists() and (mix_show / ".plexmatch").exists() and d_s2.exists()


def test_release_fixture_contract_auth_404_503_and_all_samples() -> None:
    """直接消费双仓共享样本 fixtures/moviepilot-hook-v1.json 的 release 节校验全部接口与状态码契约。"""
    rel = _FIXTURE["release"]
    list_path = rel["list"]["path"]
    res_path = rel["result"]["path"]
    header = _FIXTURE["header"]
    samples = rel["result"]["samples"]
    known_uuid = rel["list"]["request"]["server_uuid"]

    now = float(samples["all_ok"]["checked_at"]) + 60.0
    helper = _FakeDownloaderHelper()
    plugin, _, _ = _make_release_plugin(lambda *_a: (404, {}), helper, clock_box=[now])
    plugin._enabled = True
    plugin._ready = True
    plugin._plugin_key = "k" * 48
    plugin._release_local.configure(enabled=True, min_seeding_days=7)
    plugin._release_local.confirm_initial_list()

    # 预置两个与样本对应的缓存释放组，直接喂全部 4 个样本
    from app.plugins.cirvel.release_local import _CandidateGroup
    from app.plugins.cirvel.schemas import ReleaseGroupFileSpec

    def _spec(pid: int, lpath: str, lsize: int, hid: int) -> ReleaseGroupFileSpec:
        return ReleaseGroupFileSpec(
            history_id=hid, title="Sample", local_mp_path=lpath, local_plex_path=lpath, local_size=lsize,
            plex_server_name="HomePlex", plex_server_id=known_uuid,
            local_section_id="1", local_section_type="movie", local_rating_key="1", local_plex_dir="/media",
            strm_section_id="1", strm_section_type="movie", strm_rating_key="1", strm_part_id=pid, strm_path="/strm/a.strm",
        )

    plugin._release_local._cached_groups["torrent:0123456789abcdef0123456789abcdef01234567"] = _CandidateGroup(
        group_id="torrent:0123456789abcdef0123456789abcdef01234567", title="The Office", year=2005, media_type="tv",
        poster=None, server_id=known_uuid, server_name="HomePlex", seeding_seconds=8 * 86400,
        torrent_names=["Office.S01"], estimated_freed_bytes=1000,
        files=[
            _spec(123, "/media/shows/The Office/Season 01/S01E01.mkv", 4831838208, 1),
            _spec(124, "/media/shows/The Office/Season 01/S01E02.mkv", 4912046080, 2),
        ],
    )
    plugin._release_local._cached_groups["file:history-42"] = _CandidateGroup(
        group_id="file:history-42", title="Interstellar", year=2014, media_type="movie",
        poster=None, server_id=known_uuid, server_name="HomePlex", seeding_seconds=8 * 86400,
        torrent_names=[], estimated_freed_bytes=9876543210,
        files=[_spec(205, "/media/movies/Interstellar (2014)/Interstellar.mkv", 9876543210, 42)],
    )

    client = _mount_plugin(plugin)
    auth = {header: "k" * 48}

    # 1. 鉴权失败 -> 401；未就绪 -> 503；坏载荷 -> 400
    assert client.post(list_path, json=rel["list"]["request"]).status_code == rel["list"]["responses"]["unauthorized"]["status"]
    assert client.post(res_path, json=samples["all_ok"], headers={header: "bad"}).status_code == rel["result"]["responses"]["unauthorized"]
    assert client.post(res_path, json={"bad": 1}, headers=auth).status_code == 400

    plugin._ready = False
    assert client.post(list_path, json=rel["list"]["request"], headers=auth).status_code == rel["list"]["responses"]["temporary_unavailable"]["status"]
    assert client.post(res_path, json=samples["all_ok"], headers=auth).status_code == rel["result"]["responses"]["temporary_unavailable"]
    plugin._ready = True

    # 2. 喂全部 4 个共享样本：unknown / unsafe / stopped_on_unavailable / all_ok
    r_unk = client.post(res_path, json=samples["unknown"], headers=auth)
    assert r_unk.status_code == 200 and r_unk.json()["status"] == "skipped"
    assert plugin.get_status().linked_cleanup.attention_items == []

    r_uns = client.post(res_path, json=samples["unsafe"], headers=auth)
    assert r_uns.status_code == 200 and r_uns.json()["status"] == "skipped"
    assert any("同一块盘" in a.reason for a in plugin.get_status().linked_cleanup.attention_items)

    r_unav = client.post(res_path, json=samples["stopped_on_unavailable"], headers=auth)
    assert r_unav.status_code == 200 and r_unav.json()["status"] == "skipped"
    assert any("打不开" in a.reason for a in plugin.get_status().linked_cleanup.attention_items)

    r_ok = client.post(res_path, json=samples["all_ok"], headers=auth)
    assert r_ok.status_code == 200 and r_ok.json()["status"] == "accepted"
    assert len(plugin._release_local.get_status().active_jobs) == 1
    # #6 检查通过后应自动清除该组旧的 release_unavail 提示
    assert not any(a.item_id == f"release_unavail:{samples['all_ok']['group_id']}" for a in plugin.get_status().linked_cleanup.attention_items)

    # #6 用户忽略 release_unsafe 提示 -> 将媒体库路径记入保留本地，不再重复出现
    assert plugin.api_ignore_task(SimpleNamespace(task_id=f"release_unsafe:{samples['unsafe']['group_id']}")).success is True  # type: ignore[arg-type]
    assert "/media/movies/Interstellar (2014)/Interstellar.mkv" in plugin._release_local._kept_local_paths

    # 3. 停用插件 -> 404
    plugin._enabled = False
    assert client.post(list_path, json=rel["list"]["request"], headers=auth).status_code == 404
    assert client.post(res_path, json=samples["all_ok"], headers=auth).status_code == rel["result"]["responses"]["plugin_disabled_or_uninstalled"]


def test_both_switches_step4_retry_isolation_companion_history_ignore_and_confirm_keep_local(tmp_path: Path) -> None:
    """#1 #5 #8 #12：双开时 Step 4 失败一次不被联动清理抢删，恢复后连同附带字幕记录全清；忽略按已停止收尾；/release/confirm 支持 keep_local_group_ids。"""
    now_box = [1_766_700_000.0]
    eight_days = 8 * 86400.0
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    dl_root, lib_root = tmp_path / "dl", tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)

    # 电影 A：含附带字幕整理记录，用于测双开 + Step 4 临时失败 + 恢复全清
    sa_dir = dl_root / "qb" / "DualFilmA"
    sa, sa_srt = sa_dir / "DualFilmA.mp4", sa_dir / "DualFilmA.zh.srt"
    da_dir = lib_root / "DualFilmA (2024)"
    da, da_srt = da_dir / "DualFilmA (2024).mp4", da_dir / "DualFilmA (2024).zh.srt"
    _write_file(sa, b"A" * 4000)
    _write_file(sa_srt, b"1\n00:00:00,000 --> 00:00:01,000\nhi\n")
    da_dir.mkdir(parents=True)
    os.link(sa, da)
    os.link(sa_srt, da_srt)
    hid_a = _seed_dated_history(src=sa, dest=da, date_ts=now_box[0] - eight_days, title="DualFilmA", downloader="qb", download_hash="h-da")
    hid_a_srt = _seed_dated_history(src=sa_srt, dest=da_srt, date_ts=now_box[0] - eight_days, title="DualFilmA", downloader="qb", download_hash="h-da")

    # 电影 B：用于测 Step 4 忽略后按「已停止」收尾，不报「已释放」
    sb_dir = dl_root / "qb" / "DualFilmB"
    sb = sb_dir / "DualFilmB.mp4"
    db_dir = lib_root / "DualFilmB (2024)"
    db = db_dir / "DualFilmB (2024).mp4"
    _write_file(sb, b"B" * 4000)
    db_dir.mkdir(parents=True)
    os.link(sb, db)
    hid_b = _seed_dated_history(src=sb, dest=db, date_ts=now_box[0] - eight_days, title="DualFilmB", downloader="qb", download_hash="h-db")

    # 电影 C：在 /release/confirm 里通过 keep_local_group_ids 排除
    sc_dir = dl_root / "qb" / "KeepFilmC"
    sc = sc_dir / "KeepFilmC.mp4"
    dc_dir = lib_root / "KeepFilmC (2024)"
    dc = dc_dir / "KeepFilmC (2024).mp4"
    _write_file(sc, b"C" * 4000)
    dc_dir.mkdir(parents=True)
    os.link(sc, dc)
    _seed_dated_history(src=sc, dest=dc, date_ts=now_box[0] - eight_days, title="KeepFilmC", downloader="qb", download_hash="h-dc")

    # 电影 D：无 STRM -> 评估时直接跳过不找种子
    sd = dl_root / "qb" / "NoStrmD" / "NoStrmD.mp4"
    dd = lib_root / "NoStrmD (2024)" / "NoStrmD (2024).mp4"
    _write_file(sd, b"D" * 4000)
    dd.parent.mkdir(parents=True)
    os.link(sd, dd)
    _seed_dated_history(src=sd, dest=dd, date_ts=now_box[0] - eight_days, title="NoStrmD", downloader="qb", download_hash="h-dd")

    qb = _FakeQbClient()
    for th, name, files in [
        ("h-da", "DualFilmA", [{"id": 0, "name": "DualFilmA/DualFilmA.mp4", "size": 4000, "priority": 1}, {"id": 1, "name": "DualFilmA/DualFilmA.zh.srt", "size": sa_srt.stat().st_size, "priority": 1}]),
        ("h-db", "DualFilmB", [{"id": 0, "name": "DualFilmB/DualFilmB.mp4", "size": 4000, "priority": 1}]),
        ("h-dc", "KeepFilmC", [{"id": 0, "name": "KeepFilmC/KeepFilmC.mp4", "size": 4000, "priority": 1}]),
    ]:
        qb.add_torrent(thash=th, name=name, save_path=(dl_root / "qb").as_posix(), files=files, completion_on=int(now_box[0] - eight_days))
        qb.torrents[th]["seeding_time"] = int(eight_days)
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)

    pstate = {"local_a": True, "local_b": True}

    def plex_handler(_h: str, path: str, query: dict[str, Any]):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Hybrid", "type": "movie", "Location": [{"path": "/plex/l"}, {"path": "/plex/s"}]}]}}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            meta = [
                {"ratingKey": "1", "title": "DualFilmA", "year": 2024, "Media": ([{"id": 1, "Part": [{"id": 11, "file": "/plex/l/DualFilmA (2024)/DualFilmA (2024).mp4", "size": 4000}]}] if pstate["local_a"] else []) + [{"id": 2, "Part": [{"id": 21, "file": "/plex/s/DualFilmA (2024)/DualFilmA (2024).strm"}]}]},
                {"ratingKey": "2", "title": "DualFilmB", "year": 2024, "Media": ([{"id": 3, "Part": [{"id": 12, "file": "/plex/l/DualFilmB (2024)/DualFilmB (2024).mp4", "size": 4000}]}] if pstate["local_b"] else []) + [{"id": 4, "Part": [{"id": 22, "file": "/plex/s/DualFilmB (2024)/DualFilmB (2024).strm"}]}]},
                {"ratingKey": "3", "title": "KeepFilmC", "year": 2024, "Media": [{"id": 5, "Part": [{"id": 13, "file": "/plex/l/KeepFilmC (2024)/KeepFilmC (2024).mp4", "size": 4000}]}, {"id": 6, "Part": [{"id": 23, "file": "/plex/s/KeepFilmC (2024)/KeepFilmC (2024).strm"}]}]},
                {"ratingKey": "4", "title": "NoStrmD", "year": 2024, "Media": [{"id": 7, "Part": [{"id": 14, "file": "/plex/l/NoStrmD (2024)/NoStrmD (2024).mp4", "size": 4000}]}]},
            ]
            if "id" in query:
                wanted = set(str(query["id"]).split(","))
                meta = [m for m in meta if m["ratingKey"] in wanted]
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        return 404, {}

    plugin, _, _ = _make_release_plugin(plex_handler, helper, clock_box=now_box)
    plugin.systemconfig = MagicMock()
    plugin.systemconfig.get.return_value = []
    plugin._enabled = True
    plugin._ready = True
    plugin._plugin_key = "k" * 48
    plugin._linked_cleanup.configure(enabled=True, protected_tags=["H&R"])
    plugin._release_local.configure(enabled=True, min_seeding_days=7)
    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = {"HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})}
        plugin.refresh_servers_and_libraries()
    plugin._configured_roots = (lib_root.as_posix(),)
    plugin._download_roots = (dl_root.as_posix(),)

    admin_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=True))
    auth = {_FIXTURE["header"]: "k" * 48}

    # #12 首次清单确认：不传 body 与空列表照旧确认；传 keep_local_group_ids 把指定组的媒体库路径记入 _kept_local_paths（删掉种子后仍保留本地！）
    prev = admin_client.get("/api/v1/plugin/Cirvel/release/preview").json()["data"]
    gid_c = next(g["group_id"] for g in prev["groups"] if g["title"] == "KeepFilmC")
    assert admin_client.post("/api/v1/plugin/Cirvel/release/confirm").status_code == 200
    assert admin_client.post("/api/v1/plugin/Cirvel/release/confirm", json={}).status_code == 200
    assert len(admin_client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers=auth).json()["groups"]) == 3
    assert admin_client.post("/api/v1/plugin/Cirvel/release/confirm", json={"keep_local_group_ids": [gid_c]}).status_code == 200
    assert dc.as_posix() in plugin._release_local._kept_local_paths
    assert plugin.get_status().release_local.kept_local_count == 1
    # 模拟用户事后从 qB 删掉 KeepFilmC 的种子 -> 变为无种子单文件，因按文件路径保留，绝不会重新进释放清单！
    qb.torrents.pop("h-dc", None)
    groups = admin_client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers=auth).json()["groups"]
    assert all(g["files"][0]["strm_part_id"] != 23 for g in groups) and len(groups) == 2

    # 保留本地可全部恢复（管理员鉴权）：多集季目录按 1 部计；恢复后重新进清单，不建删除任务也不删文件
    plugin._release_local._kept_local_paths.update({
        "/media/tv/KeptShow (2024)/Season 01/KeptShow - S01E01.mkv",
        "/media/tv/KeptShow (2024)/Season 01/KeptShow - S01E02.mkv",
    })
    assert plugin.get_status().release_local.kept_local_count == 2
    non_admin_client = _mount_plugin(plugin, token_user=SimpleNamespace(super_user=False))
    assert non_admin_client.post("/api/v1/plugin/Cirvel/release/restore-kept").status_code == 403
    r_restore = admin_client.post("/api/v1/plugin/Cirvel/release/restore-kept")
    assert r_restore.status_code == 200 and r_restore.json()["success"] is True
    assert "2 部" in r_restore.json()["message"] and r_restore.json()["data"]["kept_local_count"] == 0
    assert r_restore.json()["data"]["active_jobs"] == [] and dc.exists()
    groups_after_restore = admin_client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers=auth).json()["groups"]
    assert any(g["files"][0]["strm_part_id"] == 23 for g in groups_after_restore) and len(groups_after_restore) == 3
    # 恢复后重新保留 KeepFilmC 以继续验证剩余两组释放流程
    assert admin_client.post("/api/v1/plugin/Cirvel/release/confirm", json={"keep_local_group_ids": [next(g["group_id"] for g in groups_after_restore if g["files"][0]["strm_part_id"] == 23)]}).status_code == 200
    groups = admin_client.post("/api/v1/plugin/Cirvel/release/list", json={"server_uuid": known_uuid}, headers=auth).json()["groups"]
    assert len(groups) == 2

    gid_a = next(g["group_id"] for g in groups if g["files"][0]["strm_part_id"] == 21)
    gid_b = next(g["group_id"] for g in groups if g["files"][0]["strm_part_id"] == 22)
    for gid, pid in ((gid_a, 21), (gid_b, 22)):
        assert admin_client.post(
            "/api/v1/plugin/Cirvel/release/result",
            json={"server_uuid": known_uuid, "group_id": gid, "checked_at": int(now_box[0]), "files": [{"strm_part_id": pid, "status": "ok", "size": 4000}]},
            headers=auth,
        ).status_code == 200

    # #5 批次共用一份下载器快照：2 个释放任务在 Step 1 共用同一次 inspect_all
    inspect_calls = {"n": 0}
    orig_inspect = plugin._release_local._downloaders.inspect_all

    def spy_inspect():
        inspect_calls["n"] += 1
        return orig_inspect()

    plugin._release_local._downloaders.inspect_all = spy_inspect  # type: ignore[method-assign]
    plugin._release_local.process_active_jobs()
    assert inspect_calls["n"] == 1

    # Step 2 放行 -> Step 3 -> Step 4：让 qB 删除种子先失败一次（触发任务留在 cleanup_tasks）
    pstate["local_a"] = False
    pstate["local_b"] = False
    qb.fail_delete = True
    now_box[0] += 10.0
    plugin._release_local.process_active_jobs()

    # #1 回归：任务 kind="release_source"，联动清理绝不认领或清空它！
    tasks_mid = plugin.get_status().linked_cleanup.tasks
    assert len(tasks_mid) == 2 and all(t.kind == "release_source" for t in tasks_mid)
    plugin._linked_cleanup.process_pending()
    assert len(plugin.get_status().linked_cleanup.tasks) == 2
    assert len(plugin._release_local.get_status().active_jobs) == 2

    # 对 DualFilmB 的 release_source 任务点忽略 -> 推进后按「已停止」收尾，不写「已释放」，种子与记录保留
    tid_b = next(t.task_id for t in tasks_mid if t.title == "DualFilmB")
    assert plugin._linked_cleanup.ignore_task(tid_b) is True

    # qB 恢复 -> 通过界面带 task: 前缀的重试编号立即唤醒 DualFilmA（O8），连同附带字幕整理记录一起清净；DualFilmB 已删源文件后忽略写明部分已清理（X15）
    tid_a = next(t.task_id for t in tasks_mid if t.title == "DualFilmA")
    qb.fail_delete = False
    assert plugin.api_retry_task(SimpleNamespace(task_id=f"task:{tid_a}")).success is True  # type: ignore[arg-type]
    plugin._release_local.process_active_jobs()
    assert not sa.exists() and not sa_srt.exists() and "h-da" not in qb.torrents
    assert TransferHistoryOper().get(hid_a) is None and TransferHistoryOper().get(hid_a_srt) is None
    now_box[0] += 610.0
    plugin._release_local.process_active_jobs()
    assert "h-db" in qb.torrents and TransferHistoryOper().get(hid_b) is not None
    acts_by_t = {a.title: a for a in plugin.get_status().linked_cleanup.recent_activities}
    assert "已释放" in acts_by_t["DualFilmA"].summary and acts_by_t["DualFilmA"].item_count == 1
    assert "已停止" in acts_by_t["DualFilmB"].summary and "部分源文件或种子已清理" in acts_by_t["DualFilmB"].summary and "已释放" not in acts_by_t["DualFilmB"].summary


def test_release_300_jobs_concurrency_limit_2min_rescan_wait_attention_and_default_clock(tmp_path: Path) -> None:
    """#1 #2 #3：300 个任务同时等 Plex 不超 5 个、Plex 请求受控且全部完成；STRM 缺失不占名额且立即提示；正常等待/扫描与查询临时失败满 10 分钟才进需要处理；默认 clock 为 time.time。"""
    import time as _time
    from app.plugins.cirvel.client import PlexServerEndpoint
    from app.plugins.cirvel.release_local import ReleaseLocalManager, _CandidateGroup
    from app.plugins.cirvel.schemas import PlexLibraryInfo, PlexServerStatus, ReleaseGroupFileSpec

    # #3 默认 clock 为 time.time
    mgr_default = ReleaseLocalManager(
        http_client=MagicMock(),
        downloader_bridge=MagicMock(),
        executor=MagicMock(),
        delete_sync=MagicMock(),
        servers_provider=lambda: [],
        endpoints_provider=lambda: {},
        roots_provider=lambda: [],
        download_roots_provider=lambda: [],
        exclude_words_provider=lambda: [],
        is_non_main_feature_fn=lambda *_a, **_kw: False,
        resolve_source_and_torrents_fn=lambda *_a, **_kw: ({}, {}, {}, {}),
        build_cleanup_plan_parts_fn=lambda *_a, **_kw: ([], [], []),
    )
    assert abs(mgr_default._clock() - _time.time()) < 5.0

    # A. 300 个任务全流程：同时处于 wait_plex 绝不超过 5 个，每轮 Plex 请求受控，最终全部完成
    now_box = [1_766_800_000.0]
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    lib_root = tmp_path / "media300"
    lib_root.mkdir()

    # 用内存假历史避免 300 次 SQLite 建行开销，专注测试调度器与状态机行为
    fake_hist: dict[int, Any] = {}
    scanned_rks: set[str] = set()
    cleared_rks: set[str] = set()
    plex_counts = {"scans": 0, "queries": 0}
    tick_plex_reqs: list[int] = []
    dir_to_rk: dict[str, str] = {}

    for i in range(1, 301):
        mdir = lib_root / f"Bulk_{i:03d} (2024)"
        dest = mdir / f"Bulk_{i:03d} (2024).mp4"
        _write_file(dest, b"B" * 128)
        dir_to_rk[f"/plex/l/Bulk_{i:03d} (2024)"] = str(i)
        fake_hist[i] = SimpleNamespace(
            id=i, status=True, src=None, src_storage="local", src_fileitem=None,
            dest=dest.as_posix(), dest_storage="local", dest_fileitem={"size": 128},
            mode="move", type="电影", title=f"Bulk_{i:03d}", year="2024",
            seasons=None, episodes=None, image=None, date="2025-12-01 00:00:00",
            downloader=None, download_hash=None,
        )

    def plex_300(_h: str, path: str, query: dict[str, Any]):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Hybrid", "type": "movie", "Location": [{"path": "/plex/l"}, {"path": "/plex/s"}]}]}}
        if path == "/library/sections/1/refresh":
            plex_counts["scans"] += 1
            loc = str(query.get("path") or "")
            if (rk := dir_to_rk.get(loc)) is not None:
                scanned_rks.add(rk)
            return 200, {}
        if path == "/library/sections/1/all":
            plex_counts["queries"] += 1
            wanted = [x for x in str(query.get("id") or "").split(",") if x]
            meta = []
            for rk in wanted:
                idx = int(rk)
                media = []
                if rk not in cleared_rks:
                    media.append({"id": idx * 2, "Part": [{"id": idx * 2, "file": f"/plex/l/Bulk_{idx:03d} (2024)/Bulk_{idx:03d} (2024).mp4", "size": 128}]})
                media.append({"id": idx * 2 + 1, "Part": [{"id": 10000 + idx, "file": f"/plex/s/Bulk_{idx:03d} (2024)/Bulk_{idx:03d} (2024).strm"}]})
                meta.append({"ratingKey": rk, "title": f"Bulk_{idx:03d}", "year": 2024, "Media": media})
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        return 404, {}

    helper = _FakeDownloaderHelper()
    plugin, _store, _ = _make_release_plugin(plex_300, helper, clock_box=now_box)
    plugin._release_local._get_history_fn = lambda hid: fake_hist.get(hid)
    plugin._linked_cleanup._executor._get_history_fn = lambda hid: fake_hist.get(hid)
    fake_hoper = MagicMock()
    fake_hoper.delete.side_effect = lambda hid: fake_hist.pop(hid, None)
    plugin._linked_cleanup._executor._transfer_history_factory = lambda: fake_hoper
    plugin._enabled = True
    plugin._ready = True
    plugin._release_local.configure(enabled=True, min_seeding_days=7)
    plugin._release_local.confirm_initial_list()
    plugin._servers["HomePlex"] = PlexServerStatus(
        name="HomePlex", host="http://plex:32400", server_id=known_uuid, online=True,
        libraries=[PlexLibraryInfo(id="1", title="Hybrid", type="movie", locations=["/plex/l", "/plex/s"], is_multi_root=True)],
    )
    plugin._endpoints["HomePlex"] = PlexServerEndpoint("HomePlex", "http://plex:32400", "tok")
    plugin._configured_roots = (lib_root.as_posix(),)

    for i in range(1, 301):
        gid = f"single:{i}"
        dest_p = (lib_root / f"Bulk_{i:03d} (2024)" / f"Bulk_{i:03d} (2024).mp4").as_posix()
        plugin._release_local._cached_groups[gid] = _CandidateGroup(
            group_id=gid, title=f"Bulk_{i:03d}", year=2024, media_type="movie", poster=None,
            server_id=known_uuid, server_name="HomePlex", seeding_seconds=8 * 86400.0,
            torrent_names=[], estimated_freed_bytes=128,
            files=[ReleaseGroupFileSpec(
                history_id=i, title=f"Bulk_{i:03d}", local_mp_path=dest_p,
                local_plex_path=f"/plex/l/Bulk_{i:03d} (2024)/Bulk_{i:03d} (2024).mp4", local_size=128,
                plex_server_name="HomePlex", plex_server_id=known_uuid,
                local_section_id="1", local_section_type="movie", local_rating_key=str(i),
                local_plex_dir=f"/plex/l/Bulk_{i:03d} (2024)",
                strm_section_id="1", strm_section_type="movie", strm_rating_key=str(i),
                strm_part_id=10000 + i, strm_path=f"/plex/s/Bulk_{i:03d} (2024)/Bulk_{i:03d} (2024).strm",
            )],
        )
        code, body = plugin._release_local.handle_release_result(
            server_uuid=known_uuid, group_id=gid, checked_at=int(now_box[0]),
            files_result=[{"strm_part_id": 10000 + i, "status": "ok", "size": 128}],
        )
        assert code == 200 and body["status"] == "accepted"

    max_waiting = 0
    for tick in range(120):
        before_total = plex_counts["scans"] + plex_counts["queries"]
        plugin._release_local.process_active_jobs()
        tick_plex_reqs.append((plex_counts["scans"] + plex_counts["queries"]) - before_total)
        jobs = plugin._release_local.get_status().active_jobs
        waiting_now = sum(1 for j in jobs if j.phase == "wait_plex" and not j.strm_missing_paused)
        max_waiting = max(max_waiting, waiting_now)
        assert waiting_now <= 5
        if tick == 0:
            # 首批只启动 5 个，其余 295 个未删文件且 next_wait_seconds 返回 5 秒而非 0（避免忙轮询）
            assert waiting_now == 5
            assert (lib_root / "Bulk_006 (2024)" / "Bulk_006 (2024).mp4").exists()
            assert plugin._release_local.next_wait_seconds() == pytest.approx(5.0, abs=0.5)
            assert plugin._release_local.attention_items() == []
        if not jobs:
            break
        # 模拟 Plex 完成已扫描目录的刷新
        cleared_rks.update(scanned_rks)
        now_box[0] += 5.0

    assert plugin._release_local.get_status().active_jobs == []
    assert max_waiting == 5
    assert max(tick_plex_reqs) <= 20  # 每轮最多完成 5 个（2 次查）+ 启动新 5 个（1 次查 + 1 次扫）= 20 次上限
    assert plex_counts["scans"] == 300
    assert plex_counts["queries"] <= 950
    assert fake_hist == {}
    assert all(not (lib_root / f"Bulk_{i:03d} (2024)" / f"Bulk_{i:03d} (2024).mp4").exists() for i in range(1, 301))
    assert len(plugin._delete_sync.get_status().pending_cleanups) == 300

    # B. #1 & #2：STRM 缺失不占名额且立即进需要处理；正常等待/扫描失败/查询失败未满 10 分钟不进需要处理，满 10 分钟后才提示；排队过期静默取消
    now_box2 = [1_766_900_000.0]
    lib2 = tmp_path / "media_edge"
    lib2.mkdir()
    edge_hist: dict[int, Any] = {}
    edge_cfg: dict[str, Any] = {"fail_scan_rks": {"2"}, "fail_query_rks": {"3"}, "strm_missing_rks": set()}
    scan_count_by_rk: dict[str, int] = {}

    for i in range(1, 8):
        d = lib2 / f"Edge_{i} (2024)" / f"Edge_{i} (2024).mp4"
        _write_file(d, b"E" * 128)
        edge_hist[i] = SimpleNamespace(
            id=i, status=True, src=None, src_storage="local", src_fileitem=None,
            dest=d.as_posix(), dest_storage="local", dest_fileitem={"size": 128},
            mode="move", type="电影", title=f"Edge_{i}", year="2024",
            seasons=None, episodes=None, image=None, date="2025-12-01 00:00:00",
            downloader=None, download_hash=None,
        )

    def plex_edge(_h: str, path: str, query: dict[str, Any]):
        if path == "/library/sections/1/refresh":
            loc = str(query.get("path") or "")
            rk = loc.rsplit("Edge_", 1)[-1].split(" ", 1)[0]
            scan_count_by_rk[rk] = scan_count_by_rk.get(rk, 0) + 1
            return (500, {}) if rk in edge_cfg["fail_scan_rks"] else (200, {})
        if path == "/library/sections/1/all":
            wanted = [x for x in str(query.get("id") or "").split(",") if x]
            if any(rk in edge_cfg["fail_query_rks"] for rk in wanted):
                return 500, {}
            meta = []
            for rk in wanted:
                idx = int(rk)
                media = [{"id": idx * 2, "Part": [{"id": idx * 2, "file": f"/plex/l/Edge_{idx} (2024)/Edge_{idx} (2024).mp4", "size": 128}]}]
                if rk not in edge_cfg["strm_missing_rks"]:
                    media.append({"id": idx * 2 + 1, "Part": [{"id": 20000 + idx, "file": f"/plex/s/Edge_{idx} (2024)/Edge_{idx} (2024).strm"}]})
                meta.append({"ratingKey": rk, "title": f"Edge_{idx}", "year": 2024, "Media": media})
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        return 404, {}

    p2, _, _ = _make_release_plugin(plex_edge, helper, clock_box=now_box2)
    p2._release_local._get_history_fn = lambda hid: edge_hist.get(hid)
    p2._enabled = True
    p2._ready = True
    p2._release_local.configure(enabled=True, min_seeding_days=7)
    p2._release_local.confirm_initial_list()
    p2._servers["HomePlex"] = PlexServerStatus(
        name="HomePlex", host="http://plex:32400", server_id=known_uuid, online=True,
        libraries=[PlexLibraryInfo(id="1", title="Hybrid", type="movie", locations=["/plex/l", "/plex/s"], is_multi_root=True)],
    )
    p2._endpoints["HomePlex"] = PlexServerEndpoint("HomePlex", "http://plex:32400", "tok")
    p2._configured_roots = (lib2.as_posix(),)

    # 先让 Edge_3 启动前能通过检查（进入 wait_plex 后再注入查询失败），接 7 个任务
    edge_cfg["fail_query_rks"].clear()
    for i in range(1, 8):
        gid = f"single:{i}"
        dest_p = (lib2 / f"Edge_{i} (2024)" / f"Edge_{i} (2024).mp4").as_posix()
        p2._release_local._cached_groups[gid] = _CandidateGroup(
            group_id=gid, title=f"Edge_{i}", year=2024, media_type="movie", poster=None,
            server_id=known_uuid, server_name="HomePlex", seeding_seconds=8 * 86400.0,
            torrent_names=[], estimated_freed_bytes=128,
            files=[ReleaseGroupFileSpec(
                history_id=i, title=f"Edge_{i}", local_mp_path=dest_p,
                local_plex_path=f"/plex/l/Edge_{i} (2024)/Edge_{i} (2024).mp4", local_size=128,
                plex_server_name="HomePlex", plex_server_id=known_uuid,
                local_section_id="1", local_section_type="movie", local_rating_key=str(i),
                local_plex_dir=f"/plex/l/Edge_{i} (2024)",
                strm_section_id="1", strm_section_type="movie", strm_rating_key=str(i),
                strm_part_id=20000 + i, strm_path=f"/plex/s/Edge_{i} (2024)/Edge_{i} (2024).strm",
            )],
        )
        p2._release_local.handle_release_result(
            server_uuid=known_uuid, group_id=gid, checked_at=int(now_box2[0]),
            files_result=[{"strm_part_id": 20000 + i, "status": "ok", "size": 128}],
        )

    # Tick 0：前 5 个启动进入 wait_plex（Edge_2 扫描失败，Edge_1/3/4/5 正常等待），Edge_6/7 排队未删文件
    p2._release_local.process_active_jobs()
    assert (lib2 / "Edge_6 (2024)" / "Edge_6 (2024).mp4").exists()
    assert (lib2 / "Edge_7 (2024)" / "Edge_7 (2024).mp4").exists()
    assert p2._release_local.attention_items() == []  # 扫描失败未满 10 分钟不提示

    # Tick 1 (+20s)：Edge_1 STRM 消失、Edge_3 查询失败 -> Edge_1 立即提示且让出名额启动 Edge_6！Edge_2/3/4/5 均不提示
    edge_cfg["strm_missing_rks"].add("1")
    edge_cfg["fail_query_rks"].add("3")
    now_box2[0] += 20.0
    p2._release_local.process_active_jobs()
    att_titles = {a.title for a in p2._release_local.attention_items()}
    assert att_titles == {"Edge_1"}
    assert not (lib2 / "Edge_6 (2024)" / "Edge_6 (2024).mp4").exists()  # Edge_1 不占名额，Edge_6 立刻补位！
    assert (lib2 / "Edge_7 (2024)" / "Edge_7 (2024).mp4").exists()  # 仍满 5 个，Edge_7 继续排队

    # Tick 2 (+590s，总计 610s > 10 分钟)：正常等待(Edge_4/5)、扫描失败(Edge_2)、查询失败(Edge_3) 全部进入需要处理；满 2 分钟催扫生效
    now_box2[0] += 590.0
    p2._release_local.process_active_jobs()
    att_titles2 = {a.title for a in p2._release_local.attention_items()}
    assert {"Edge_1", "Edge_2", "Edge_3", "Edge_4", "Edge_5"}.issubset(att_titles2)
    assert scan_count_by_rk["4"] >= 2

    # Tick 3 (+7000s，总计 ~2 小时仍在 24 小时有效期内)：排队中的 Edge_7 仍留在队列中；推进到 > 24 小时后静默取消
    now_box2[0] += 7000.0
    p2._release_local.process_active_jobs()
    assert (lib2 / "Edge_7 (2024)" / "Edge_7 (2024).mp4").exists()
    assert any(j.title == "Edge_7" for j in p2._release_local.get_status().active_jobs)

    now_box2[0] += 80000.0
    p2._release_local.process_active_jobs()
    assert (lib2 / "Edge_7 (2024)" / "Edge_7 (2024).mp4").exists()
    assert not any(j.title == "Edge_7" for j in p2._release_local.get_status().active_jobs)
    assert not any(a.title == "Edge_7" for a in p2._release_local.attention_items())


def test_release_local_recovers_when_strm_vanishes_and_returns_with_new_rating_key(tmp_path: Path):
    """本地媒体已删后 STRM 短暂消失导致 Plex 清掉旧条目并重新扫出新 ratingKey 时，应按原库 STRM 路径找回并继续完成。"""
    now_box = [1_760_000_000.0]
    src = tmp_path / "dl" / "Vanish.2024" / "Vanish.2024.mp4"
    dest = tmp_path / "lib" / "Vanish (2024)" / "Vanish (2024).mp4"
    _write_file(src, b"V" * 2048)
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.link(src, dest)
    hid = _seed_dated_history(
        src=src, dest=dest, date_ts=now_box[0] - 10 * 86400,
        title="Vanish", year="2024", downloader="qb", download_hash="h-vanish",
    )
    qb = _FakeQbClient()
    qb.add_torrent(
        thash="h-vanish", name="Vanish.2024", save_path=(tmp_path / "dl").as_posix(),
        files=[{"id": 0, "name": "Vanish.2024/Vanish.2024.mp4", "size": 2048, "priority": 1}],
        completion_on=int(now_box[0] - 10 * 86400),
    )
    qb.torrents["h-vanish"]["seeding_time"] = 10 * 86400
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    known_uuid = "uuid-vanish-test-1"
    plex_state: dict[str, Any] = {
        "items": {
            "50": {
                "ratingKey": "50", "title": "Vanish", "year": 2024,
                "Media": [
                    {"id": 501, "Part": [{"id": 501, "file": "/plex/l/Vanish (2024)/Vanish (2024).mp4", "size": 2048}]},
                    {"id": 502, "Part": [{"id": 502, "file": "/plex/s/Vanish (2024)/Vanish (2024).strm"}]},
                ],
            }
        }
    }

    def plex(_h: str, path: str, query: dict[str, Any]):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Hybrid", "type": "movie", "Location": [{"path": "/plex/l"}, {"path": "/plex/s"}]}]}}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            wanted = [x for x in str(query.get("id") or "").split(",") if x]
            meta = [plex_state["items"][rk] for rk in wanted if rk in plex_state["items"]] if wanted else list(plex_state["items"].values())
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        return 404, {}

    plugin, _, _ = _make_release_plugin(plex, helper, clock_box=now_box)
    ms_configs = {"HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})}
    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = ms_configs
        plugin.systemconfig = MagicMock()
        plugin.systemconfig.get.return_value = [{"library_path": (tmp_path / "lib").as_posix(), "download_path": (tmp_path / "dl").as_posix()}]
        plugin.init_plugin({"enabled": True, "linked_cleanup_enabled": True, "release_local_enabled": True, "release_local_min_days": 7})
        try:
            plugin.refresh_servers_and_libraries()
            plugin._release_local.confirm_initial_list()

            lst = plugin._release_local.build_release_list(known_uuid)
            assert len(lst["groups"]) == 1
            gid = lst["groups"][0]["group_id"]
            code, res = plugin._release_local.handle_release_result(
                server_uuid=known_uuid, group_id=gid, checked_at=int(now_box[0]),
                files_result=[{"strm_part_id": 502, "status": "ok", "size": 2048}],
            )
            assert code == 200 and res["status"] == "accepted"

            # Step 1 删除本地文件并进入 wait_plex
            plugin._release_local.process_active_jobs()
            assert not dest.exists() and src.exists()

            # 模拟 Plex 扫描时 STRM 短暂消失，旧条目 ratingKey=50 整个被清掉 -> 必须暂停保护源/种/记录
            plex_state["items"].clear()
            now_box[0] += 10.0
            plugin._release_local.process_active_jobs()
            assert src.exists() and "h-vanish" in qb.torrents and TransferHistoryOper().get(hid) is not None
            jobs = plugin._release_local.get_status().active_jobs
            assert len(jobs) == 1 and jobs[0].strm_missing_paused is True
            assert any(a.title == "Vanish" and "STRM" in a.reason for a in plugin._release_local.attention_items())

            # 模拟 STRM 恢复后被 Plex 扫成新条目 ratingKey=99（part_id=999），重试后应找回并走完剩余步骤
            plex_state["items"]["99"] = {
                "ratingKey": "99", "title": "Vanish", "year": 2024,
                "Media": [{"id": 999, "Part": [{"id": 999, "file": "/plex/s/Vanish (2024)/Vanish (2024).strm"}]}],
            }
            assert plugin._release_local.retry_item_now(f"release_job:{jobs[0].job_id}") is True
            plugin._release_local.process_active_jobs()
            assert not dest.exists() and not src.exists()
            assert any(p.mp_dir == dest.parent.as_posix() for p in plugin._delete_sync.get_status().pending_cleanups)
            assert "h-vanish" not in qb.torrents
            assert TransferHistoryOper().get(hid) is None
            assert plugin._release_local.get_status().active_jobs == []
        finally:
            plugin.stop_service()


def test_release_review_downloader_guards_step4_offline_protected_disabled_tracker_and_empty_dl_root(tmp_path: Path) -> None:
    """覆盖 O1/O4/O5/O9/C-B5/X2/X5/X7/C：第 4 步离线与新增保护标签、多下载器单台离线隔离、停用与移除下载器、Tracker 报错与缺文件、空下载根盘号、改名另存辅种、关开关清空提示。"""
    now_box = [1_767_100_000.0]
    eight_days = 8 * 86400.0
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    dl_root, lib_root = tmp_path / "dl", tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)

    # 1. Step 4 离线 + Step 4 新增保护标签（qB 主下载器）
    s_s4 = dl_root / "qb" / "Step4Guard" / "Step4Guard.mp4"
    d_s4 = lib_root / "Step4Guard (2024)" / "Step4Guard (2024).mp4"
    _write_file(s_s4, b"A" * 4000)
    d_s4.parent.mkdir(parents=True)
    os.link(s_s4, d_s4)
    hid_s4 = _seed_dated_history(src=s_s4, dest=d_s4, date_ts=now_box[0] - eight_days, title="Step4Guard", downloader="qb", download_hash="h-s4")

    # 2. 改名另存辅种（X7）：qB 主种与 tr 另存辅种同名同总大小，但辅种内文件改名且不同 inode
    s_r4_a = dl_root / "qb" / "RenamedPack" / "orig_ep1.mp4"
    s_r4_b = dl_root / "tr_alt" / "RenamedPack" / "renamed_ep1.mp4"
    d_r4 = lib_root / "RenamedPack (2024)" / "RenamedPack (2024).mp4"
    _write_file(s_r4_a, b"R" * 4100)
    _write_file(s_r4_b, b"R" * 4100)
    d_r4.parent.mkdir(parents=True)
    os.link(s_r4_a, d_r4)
    _seed_dated_history(src=s_r4_a, dest=d_r4, date_ts=now_box[0] - eight_days, title="RenamedPack", downloader="qb", download_hash="h-r4-qb")

    # 3. qB missingFiles 与 TR Tracker 报错(error=1/2) 放行，TR 本地错误(error=3) 阻断（O5）
    s_miss = dl_root / "qb" / "MissFile" / "MissFile.mp4"
    d_miss = lib_root / "MissFile (2024)" / "MissFile (2024).mp4"
    _write_file(s_miss, b"M" * 4200)
    d_miss.parent.mkdir(parents=True)
    os.link(s_miss, d_miss)
    _seed_dated_history(src=s_miss, dest=d_miss, date_ts=now_box[0] - eight_days, title="MissFile", downloader="qb", download_hash="h-miss")
    s_miss.unlink()  # 模拟用户自己删掉源文件，qB 标 missingFiles

    s_tr_ok = dl_root / "tr" / "TrTrackErr" / "TrTrackErr.mp4"
    d_tr_ok = lib_root / "TrTrackErr (2024)" / "TrTrackErr (2024).mp4"
    _write_file(s_tr_ok, b"T" * 4300)
    d_tr_ok.parent.mkdir(parents=True)
    os.link(s_tr_ok, d_tr_ok)
    _seed_dated_history(src=s_tr_ok, dest=d_tr_ok, date_ts=now_box[0] - eight_days, title="TrTrackErr", downloader="tr", download_hash="h-tr-trk")

    s_tr_loc = dl_root / "tr" / "TrLocalErr" / "TrLocalErr.mp4"
    d_tr_loc = lib_root / "TrLocalErr (2024)" / "TrLocalErr (2024).mp4"
    _write_file(s_tr_loc, b"L" * 4400)
    d_tr_loc.parent.mkdir(parents=True)
    os.link(s_tr_loc, d_tr_loc)
    _seed_dated_history(src=s_tr_loc, dest=d_tr_loc, date_ts=now_box[0] - eight_days, title="TrLocalErr", downloader="tr", download_hash="h-tr-loc")

    # 4. 停用下载器与移除下载器（X5）+ 空下载目录盘号（C-B5-3）
    empty_dl_root = tmp_path / "empty_dl"
    empty_dl_root.mkdir()
    s_emp = empty_dl_root / "EmptyDl" / "EmptyDl.mp4"
    d_emp = lib_root / "EmptyDl (2024)" / "EmptyDl (2024).mp4"
    _write_file(s_emp, b"E" * 4500)
    d_emp.parent.mkdir(parents=True)
    os.link(s_emp, d_emp)
    hid_emp = _seed_dated_history(src=s_emp, dest=d_emp, date_ts=now_box[0] - eight_days, title="EmptyDl", downloader="old_dl", download_hash="h-old")
    s_emp.unlink()
    s_emp.parent.rmdir()  # empty_dl_root 彻底为空，仅靠 src_dev 判 gone

    qb, tr = _FakeQbClient(), _FakeTrClient()
    qb.add_torrent(thash="h-s4", name="Step4Guard", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "Step4Guard/Step4Guard.mp4", "size": 4000, "priority": 1}], completion_on=int(now_box[0] - eight_days))
    qb.torrents["h-s4"]["seeding_time"] = int(eight_days)
    qb.add_torrent(thash="h-r4-qb", name="RenamedPack", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "RenamedPack/orig_ep1.mp4", "size": 4100, "priority": 1}], completion_on=int(now_box[0] - eight_days))
    qb.torrents["h-r4-qb"]["seeding_time"] = int(eight_days)
    tr.add_torrent(thash="h-r4-tr", name="RenamedPack", download_dir=(dl_root / "tr_alt").as_posix(), files=[_FakeTrFile(id=0, name="RenamedPack/renamed_ep1.mp4", size=4100)], done_date=int(now_box[0] - eight_days))
    qb.add_torrent(thash="h-miss", name="MissFile", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "MissFile/MissFile.mp4", "size": 4200, "priority": 1}], state="missingFiles", completion_on=int(now_box[0] - eight_days))
    qb.torrents["h-miss"]["seeding_time"] = int(eight_days)
    tr.add_torrent(thash="h-tr-trk", name="TrTrackErr", download_dir=(dl_root / "tr").as_posix(), files=[_FakeTrFile(id=0, name="TrTrackErr/TrTrackErr.mp4", size=4300)], done_date=int(now_box[0] - eight_days))
    tr.torrents["h-tr-trk"].error = 2  # Tracker 错误不挡
    tr.add_torrent(thash="h-tr-loc", name="TrLocalErr", download_dir=(dl_root / "tr").as_posix(), files=[_FakeTrFile(id=0, name="TrLocalErr/TrLocalErr.mp4", size=4400)], done_date=int(now_box[0] - eight_days))
    tr.torrents["h-tr-loc"].error = 3  # 本地错误阻断

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    helper.register("old_dl", "qbittorrent", _FakeQbClient(), enabled=False)

    pstate = {"s4_local": True, "emp_local": True}
    entries = [
        ("1", "Step4Guard", 4000, 11, 21, "s4_local"),
        ("2", "RenamedPack", 4100, 12, 22, None),
        ("3", "MissFile", 4200, 13, 23, None),
        ("4", "TrTrackErr", 4300, 14, 24, None),
        ("5", "TrLocalErr", 4400, 15, 25, None),
        ("6", "EmptyDl", 4500, 16, 26, "emp_local"),
    ]

    def plex_handler(_h: str, path: str, query: dict[str, Any]):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Hybrid", "type": "movie", "Location": [{"path": "/plex/l"}, {"path": "/plex/s"}]}]}}
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections/1/all":
            meta = []
            for rk, name, sz, lpid, spid, flag in entries:
                media = []
                if flag is None or pstate[flag]:
                    media.append({"id": lpid, "Part": [{"id": lpid, "file": f"/plex/l/{name} (2024)/{name} (2024).mp4", "size": sz}]})
                media.append({"id": spid, "Part": [{"id": spid, "file": f"/plex/s/{name} (2024)/{name} (2024).strm"}]})
                meta.append({"ratingKey": rk, "title": name, "year": 2024, "Media": media})
            if "id" in query:
                wanted = set(str(query["id"]).split(","))
                meta = [m for m in meta if m["ratingKey"] in wanted]
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        return 404, {}

    plugin, _, _ = _make_release_plugin(plex_handler, helper, clock_box=now_box)
    plugin.systemconfig = MagicMock()
    plugin.systemconfig.get.return_value = []
    plugin._enabled = True
    plugin._ready = True
    plugin._release_local.configure(enabled=True, min_seeding_days=7)
    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = {"HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})}
        plugin.refresh_servers_and_libraries()
    plugin._configured_roots = (lib_root.as_posix(),)
    plugin._download_roots = (dl_root.as_posix(), empty_dl_root.as_posix())
    plugin._release_local.confirm_initial_list()

    # A. 评估结果：RenamedPack(X7)、MissFile(O5)、TrTrackErr(O5)、Step4Guard 通过；TrLocalErr(O5) 与停用下载器 EmptyDl(X5) 被拦
    prev = plugin._release_local.preview_candidates()
    titles = {g.title for g in prev.groups}
    assert titles == {"Step4Guard", "RenamedPack", "MissFile", "TrTrackErr"}
    assert any("old_dl" in n and "已停用" in n for n in prev.skipped_notes)

    # B. 移除 old_dl 配置后，EmptyDl 按无种子处理且空下载目录凭 src_dev 走通全部四步（X5 + C-B5-3）
    helper.remove("old_dl")
    lst_b = plugin._release_local.build_release_list(known_uuid)["groups"]
    g_emp = next(g for g in lst_b if g["files"][0]["strm_part_id"] == 26)
    assert plugin._release_local.handle_release_result(
        server_uuid=known_uuid, group_id=g_emp["group_id"], checked_at=int(now_box[0]),
        files_result=[{"strm_part_id": 26, "status": "ok", "size": 4500}],
    )[1]["status"] == "accepted"
    plugin._release_local.process_active_jobs()
    pstate["emp_local"] = False
    now_box[0] += 10.0
    plugin._release_local.process_active_jobs()
    assert not d_emp.exists() and TransferHistoryOper().get(hid_emp) is None

    # C. 多台下载器停一台（tr 离线），qB 的 Step4Guard 照常开始，第 4 步前再把 qB 下线 -> 停步写明哪台离线，绝不删源和记录（O1 + O4 + O9）
    tr.error_flag = True
    lst_c = plugin._release_local.build_release_list(known_uuid)["groups"]
    assert not any(g["files"][0]["strm_part_id"] == 24 for g in lst_c)  # tr 的跳过
    g_s4 = next(g for g in lst_c if g["files"][0]["strm_part_id"] == 21)  # qb 的照常进清单
    assert plugin._release_local.handle_release_result(
        server_uuid=known_uuid, group_id=g_s4["group_id"], checked_at=int(now_box[0]),
        files_result=[{"strm_part_id": 21, "status": "ok", "size": 4000}],
    )[1]["status"] == "accepted"
    plugin._release_local.process_active_jobs()
    assert not d_s4.exists() and s_s4.exists()

    # Step 2 完成但 qB 离线 -> Step 4 绝不删源与记录，last_error 带真实离线原因且 10 分钟后才重试
    pstate["s4_local"] = False
    qb.error_flag = True
    now_box[0] += 10.0
    plugin._release_local.process_active_jobs()
    assert s_s4.exists() and "h-s4" in qb.torrents and TransferHistoryOper().get(hid_s4) is not None
    jobs_s4 = plugin._release_local.get_status().active_jobs
    assert len(jobs_s4) == 1 and jobs_s4[0].phase == "cleanup_source"
    assert "qb" in (jobs_s4[0].last_error or "") and (jobs_s4[0].retry_after - now_box[0]) == pytest.approx(600.0, abs=1.0)

    # 关开关后 attention_items() 必须为空（C）
    plugin._release_local.configure(enabled=False, min_seeding_days=7)
    assert plugin._release_local.attention_items() == []
    plugin._release_local.configure(enabled=True, min_seeding_days=7)

    # qB 恢复但等待期间被打上保护标签 H&R -> Step 4 守卫拦截，不删源/种/记录（O1 + X2）
    qb.error_flag = False
    qb.torrents["h-s4"]["tags"] = "H&R"
    now_box[0] += 610.0
    plugin._release_local.process_active_jobs()
    assert s_s4.exists() and "h-s4" in qb.torrents and TransferHistoryOper().get(hid_s4) is not None
    assert "保护标签" in (plugin._release_local.get_status().active_jobs[0].last_error or "")

    # 去掉保护标签且保持 tr 离线 -> Step 4 成功清理源/qB 种子/记录，并在动态注明 tr 离线未处理辅种（O4）
    qb.torrents["h-s4"]["tags"] = ""
    now_box[0] += 610.0
    plugin._release_local.process_active_jobs()
    assert not s_s4.exists() and "h-s4" not in qb.torrents and TransferHistoryOper().get(hid_s4) is None
    act_s4 = next(a for a in plugin.get_status().linked_cleanup.recent_activities if a.title == "Step4Guard")
    assert "tr" in act_s4.summary and "离线" in act_s4.summary


def test_release_review_plex_matching_multi_strm_deleted_at_and_midpack_size_change(tmp_path: Path) -> None:
    """覆盖 C-B2/X9/C-B3/O7/X8/X10/O11/C-B7-1/X3前半：同库不跨条目、反向唯一、双 STRM 换备选与失败排末尾、单文件双集、deletedAt 软删、删前逐文件比大小。"""
    now_box = [1_767_200_000.0]
    eight_days = 8 * 86400.0
    known_uuid = _FIXTURE["status"]["request"]["server_uuid"]
    lib_root = tmp_path / "media"
    (lib_root / "m").mkdir(parents=True)
    (lib_root / "m2").mkdir(parents=True)
    (lib_root / "tv").mkdir(parents=True)

    # 1. 同库不同条目（导演剪辑版，无自身 STRM，同库另一条目有 STRM 且同 tmdb://78）-> 绝不跨条目匹配（C-B2/X9）
    d_ed = lib_root / "m" / "BladeDC (1982)" / "BladeDC (1982).mp4"
    _write_file(d_ed, b"D" * 3000)
    _seed_dated_history(src=tmp_path / "gone" / "BladeDC.mp4", dest=d_ed, date_ts=now_box[0] - eight_days, mode="move", title="BladeDC", downloader=None, download_hash=None)

    # 2. 两条整理记录撞上同一个 Plex 文件 -> 反向不唯一，两条全部跳过（C-B3）
    d_dup1 = lib_root / "m" / "SameTail (2024)" / "SameTail (2024).mp4"
    d_dup2 = lib_root / "m2" / "SameTail (2024)" / "SameTail (2024).mp4"
    _write_file(d_dup1, b"U" * 3100)
    _write_file(d_dup2, b"U" * 3100)
    _seed_dated_history(src=tmp_path / "gone" / "u1.mp4", dest=d_dup1, date_ts=now_box[0] - eight_days, mode="move", title="SameTail1", downloader=None, download_hash=None)
    _seed_dated_history(src=tmp_path / "gone" / "u2.mp4", dest=d_dup2, date_ts=now_box[0] - eight_days, mode="move", title="SameTail2", downloader=None, download_hash=None)

    # 3. 双 STRM 电影（part 301 坏、302 好）+ 单 STRM 坏电影（part 401）+ 正常电影（part 501）（O7/X8/X10）
    d_dual = lib_root / "m" / "DualStrm (2024)" / "DualStrm (2024).mp4"
    d_bad1 = lib_root / "m" / "BadSingle (2024)" / "BadSingle (2024).mp4"
    d_good = lib_root / "m" / "GoodOrder (2024)" / "GoodOrder (2024).mp4"
    for p, ch, sz, title in ((d_dual, b"2", 3200, "DualStrm"), (d_bad1, b"B", 3300, "BadSingle"), (d_good, b"G", 3400, "GoodOrder")):
        _write_file(p, ch * sz)
        _seed_dated_history(src=tmp_path / "gone" / f"{title}.mp4", dest=p, date_ts=now_box[0] - eight_days, mode="move", title=title, downloader=None, download_hash=None)

    # 4. 单文件双集（O11）：两集都有 STRM 才放行；缺一集 STRM 时拦住
    d_mep_ok = lib_root / "tv" / "MultiEpOk (2024)" / "Season 01" / "MultiEpOk - S01E01-E02.mp4"
    d_mep_miss = lib_root / "tv" / "MultiEpMiss (2024)" / "Season 01" / "MultiEpMiss - S01E01-E02.mp4"
    _write_file(d_mep_ok, b"O" * 3500)
    _write_file(d_mep_miss, b"X" * 3600)
    _seed_dated_history(src=tmp_path / "gone" / "mep1.mp4", dest=d_mep_ok, date_ts=now_box[0] - eight_days, mode="move", mtype="电视剧", title="MultiEpOk", seasons="S01", episodes="E01-E02", downloader=None, download_hash=None)
    _seed_dated_history(src=tmp_path / "gone" / "mep2.mp4", dest=d_mep_miss, date_ts=now_box[0] - eight_days, mode="move", mtype="电视剧", title="MultiEpMiss", seasons="S01", episodes="E01-E02", downloader=None, download_hash=None)

    # 5. 关自动清空回收站（Metadata.deletedAt / Part.deletedAt）（C-B7-1）与删前逐文件比大小（X3 前半）
    d_delat = lib_root / "m" / "SoftTrash (2024)" / "SoftTrash (2024).mp4"
    _write_file(d_delat, b"S" * 3700)
    hid_delat = _seed_dated_history(src=tmp_path / "gone" / "SoftTrash.mp4", dest=d_delat, date_ts=now_box[0] - eight_days, mode="move", title="SoftTrash", downloader=None, download_hash=None)

    pstate = {"delat_meta_deleted": False, "delat_strm_part_deleted": False}

    def plex_handler(_h: str, path: str, query: dict[str, Any]):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": known_uuid}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [
                {"key": "1", "title": "Hybrid Movies", "type": "movie", "Location": [{"path": "/plex/m"}, {"path": "/plex/ms"}]},
                {"key": "2", "title": "STRM Only Movies", "type": "movie", "Location": [{"path": "/plex/cross"}]},
                {"key": "3", "title": "Hybrid TV", "type": "show", "Location": [{"path": "/plex/tv"}, {"path": "/plex/tvs"}]},
            ]}}
        if path.endswith("/refresh"):
            return 200, {}
        if path == "/library/sections/1/all":
            meta = [
                # 同库另一个条目带 tmdb://78 和 STRM，而 BladeDC 同带 tmdb://78 但无 STRM
                {"ratingKey": "10", "title": "BladeOriginal", "year": 1982, "Guid": [{"id": "tmdb://78"}], "Media": [
                    {"id": 100, "Part": [{"id": 100, "file": "/plex/ms/BladeOriginal (1982)/BladeOriginal (1982).strm"}]},
                ]},
                {"ratingKey": "11", "title": "BladeDC", "year": 1982, "Guid": [{"id": "tmdb://78"}], "Media": [
                    {"id": 110, "Part": [{"id": 110, "file": "/plex/m/BladeDC (1982)/BladeDC (1982).mp4", "size": 3000}]},
                ]},
                {"ratingKey": "20", "title": "SameTail", "year": 2024, "Media": [
                    {"id": 200, "Part": [{"id": 200, "file": "/plex/m/SameTail (2024)/SameTail (2024).mp4", "size": 3100}]},
                    {"id": 201, "Part": [{"id": 201, "file": "/plex/ms/SameTail (2024)/SameTail (2024).strm"}]},
                ]},
                {"ratingKey": "30", "title": "DualStrm", "year": 2024, "Media": [
                    {"id": 300, "Part": [{"id": 300, "file": "/plex/m/DualStrm (2024)/DualStrm (2024).mp4", "size": 3200}]},
                    {"id": 301, "Part": [{"id": 301, "file": "/plex/ms/DualStrm (2024)/DualStrm-bad.strm"}]},
                    {"id": 302, "Part": [{"id": 302, "file": "/plex/ms/DualStrm (2024)/DualStrm-good.strm"}]},
                ]},
                {"ratingKey": "40", "title": "BadSingle", "year": 2024, "Media": [
                    {"id": 400, "Part": [{"id": 400, "file": "/plex/m/BadSingle (2024)/BadSingle (2024).mp4", "size": 3300}]},
                    {"id": 401, "Part": [{"id": 401, "file": "/plex/ms/BadSingle (2024)/BadSingle (2024).strm"}]},
                ]},
                {"ratingKey": "50", "title": "GoodOrder", "year": 2024, "Media": [
                    {"id": 500, "Part": [{"id": 500, "file": "/plex/m/GoodOrder (2024)/GoodOrder (2024).mp4", "size": 3400}]},
                    {"id": 501, "Part": [{"id": 501, "file": "/plex/ms/GoodOrder (2024)/GoodOrder (2024).strm"}]},
                ]},
                {
                    "ratingKey": "60", "title": "SoftTrash", "year": 2024, "Guid": [{"id": "tmdb://6060"}],
                    **({"deletedAt": 1767200010} if pstate["delat_meta_deleted"] else {}),
                    "Media": [{"id": 600, "Part": [{"id": 600, "file": "/plex/m/SoftTrash (2024)/SoftTrash (2024).mp4", "size": 3700}]}],
                },
            ]
            if "id" in query:
                wanted = set(str(query["id"]).split(","))
                meta = [m for m in meta if m["ratingKey"] in wanted]
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        if path == "/library/sections/2/all":
            part601: dict[str, Any] = {"id": 601, "file": "/plex/cross/SoftTrash (2024)/SoftTrash (2024).strm"}
            if pstate["delat_strm_part_deleted"]:
                part601["deletedAt"] = 1767200011
            meta = [{"ratingKey": "61", "title": "SoftTrash", "year": 2024, "Guid": [{"id": "tmdb://6060"}], "Media": [{"id": 601, "Part": [part601]}]}]
            if "id" in query:
                wanted = set(str(query["id"]).split(","))
                meta = [m for m in meta if m["ratingKey"] in wanted]
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        if path == "/library/sections/3/all":
            if query.get("type") == "2":
                return 200, {"MediaContainer": {"totalSize": 0, "size": 0, "Metadata": []}}
            meta = [
                # 单文件双集：两集都有 STRM
                {"ratingKey": "71", "title": "Ep1", "grandparentTitle": "MultiEpOk", "parentIndex": 1, "index": 1, "Media": [
                    {"id": 710, "Part": [{"id": 710, "file": "/plex/tv/MultiEpOk (2024)/Season 01/MultiEpOk - S01E01-E02.mp4", "size": 3500}]},
                    {"id": 711, "Part": [{"id": 711, "file": "/plex/tvs/MultiEpOk (2024)/Season 01/MultiEpOk - S01E01-E02.strm"}]},
                ]},
                {"ratingKey": "72", "title": "Ep2", "grandparentTitle": "MultiEpOk", "parentIndex": 1, "index": 2, "Media": [
                    {"id": 720, "Part": [{"id": 720, "file": "/plex/tv/MultiEpOk (2024)/Season 01/MultiEpOk - S01E01-E02.mp4", "size": 3500}]},
                    {"id": 721, "Part": [{"id": 721, "file": "/plex/tvs/MultiEpOk (2024)/Season 01/MultiEpOk - S01E01-E02.strm"}]},
                ]},
                # 单文件双集：第 2 集没有 STRM -> 整文件不放行
                {"ratingKey": "81", "title": "Ep1", "grandparentTitle": "MultiEpMiss", "parentIndex": 1, "index": 1, "Media": [
                    {"id": 810, "Part": [{"id": 810, "file": "/plex/tv/MultiEpMiss (2024)/Season 01/MultiEpMiss - S01E01-E02.mp4", "size": 3600}]},
                    {"id": 811, "Part": [{"id": 811, "file": "/plex/tvs/MultiEpMiss (2024)/Season 01/MultiEpMiss - S01E01-E02.strm"}]},
                ]},
                {"ratingKey": "82", "title": "Ep2", "grandparentTitle": "MultiEpMiss", "parentIndex": 1, "index": 2, "Media": [
                    {"id": 820, "Part": [{"id": 820, "file": "/plex/tv/MultiEpMiss (2024)/Season 01/MultiEpMiss - S01E01-E02.mp4", "size": 3600}]},
                ]},
            ]
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        return 404, {}

    helper = _FakeDownloaderHelper()
    plugin, _, _ = _make_release_plugin(plex_handler, helper, clock_box=now_box)
    plugin.systemconfig = MagicMock()
    plugin.systemconfig.get.return_value = []
    plugin._enabled = True
    plugin._ready = True
    plugin._release_local.configure(enabled=True, min_seeding_days=7)
    with patch("app.plugins.cirvel.MediaServerHelper") as mock_ms:
        mock_ms.return_value.get_configs.return_value = {"HomePlex": MediaServerConf(name="HomePlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})}
        plugin.refresh_servers_and_libraries()
    plugin._configured_roots = (lib_root.as_posix(),)
    plugin._release_local.confirm_initial_list()

    # A. 校验筛选结果：BladeDC(同库跨条目) / SameTail(反向不唯一) / MultiEpMiss(缺一集 STRM) 均排除；MultiEpOk / SoftTrash(分库) / DualStrm / BadSingle / GoodOrder 入选
    prev = plugin._release_local.preview_candidates()
    assert {g.title for g in prev.groups} == {"DualStrm", "BadSingle", "GoodOrder", "MultiEpOk", "SoftTrash"}

    # B. 双 STRM 第 1 个坏(301) -> 下一轮自动改选第 2 个好 STRM(302)；单 STRM 坏(401) -> 下一轮排到清单最后（O7/X8/X10）
    lst1 = plugin._release_local.build_release_list(known_uuid)["groups"]
    g_dual = next(g for g in lst1 if g["files"][0]["strm_part_id"] == 301)
    g_bad1 = next(g for g in lst1 if g["files"][0]["strm_part_id"] == 401)
    plugin._release_local.handle_release_result(server_uuid=known_uuid, group_id=g_dual["group_id"], checked_at=int(now_box[0]), files_result=[{"strm_part_id": 301, "status": "unavailable"}])
    plugin._release_local.handle_release_result(server_uuid=known_uuid, group_id=g_bad1["group_id"], checked_at=int(now_box[0]), files_result=[{"strm_part_id": 401, "status": "unavailable"}])

    lst2 = plugin._release_local.build_release_list(known_uuid)["groups"]
    g_dual2 = next(g for g in lst2 if g["group_id"] == g_dual["group_id"])
    assert g_dual2["files"][0]["strm_part_id"] == 302  # 自动切换到第二个好 STRM
    assert lst2[-1]["group_id"] == g_bad1["group_id"]  # 唯一 STRM 失败的排到最后

    # C. 关自动清空回收站（C-B7-1）：分库 STRM 带 Part.deletedAt 判缺失、分库本地带 Metadata.deletedAt 判已移除
    g_st = next(g for g in lst2 if g["files"][0]["strm_part_id"] == 601)
    assert plugin._release_local.handle_release_result(server_uuid=known_uuid, group_id=g_st["group_id"], checked_at=int(now_box[0]), files_result=[{"strm_part_id": 601, "status": "ok", "size": 3700}])[1]["status"] == "accepted"
    plugin._release_local.process_active_jobs()
    assert not d_delat.exists()

    pstate["delat_meta_deleted"] = True
    pstate["delat_strm_part_deleted"] = True
    now_box[0] += 10.0
    plugin._release_local.process_active_jobs()
    # STRM Part 标 deletedAt -> 判为 STRM 缺失并停步保护记录
    assert TransferHistoryOper().get(hid_delat) is not None and plugin._release_local.get_status().active_jobs[0].strm_missing_paused is True

    # STRM 恢复而本地 Metadata 仍标 deletedAt -> 判本地已移除并完成释放！
    pstate["delat_strm_part_deleted"] = False
    now_box[0] += 610.0
    plugin._release_local.process_active_jobs()
    assert TransferHistoryOper().get(hid_delat) is None and plugin._release_local.get_status().active_jobs == []

    # D. 整季包删到一半（第 1 集已删），第 2 集被换成了不同大小的新文件 -> 删前比大小停手并写明原因，不删新文件（X3 前半）
    from app.plugins.cirvel.schemas import ReleaseGroupFileSpec, ReleaseJob

    ep1 = lib_root / "tv" / "MidPack (2024)" / "Season 01" / "MidPack - S01E01.mp4"
    ep2 = lib_root / "tv" / "MidPack (2024)" / "Season 01" / "MidPack - S01E02.mp4"
    _write_file(ep2, b"N" * 9999)  # 与登记的 2000 字节不符
    job_mid = ReleaseJob(
        job_id="rel:midpack:1", group_id="torrent:midpack", title="MidPack", year=2024, media_type="tv",
        server_id=known_uuid, server_name="HomePlex", checked_at=int(now_box[0]), created_at=now_box[0],
        phase="delete_media",
        files=[
            ReleaseGroupFileSpec(
                history_id=901, title="MidPack S01E01", local_mp_path=ep1.as_posix(), local_plex_path="/plex/tv/MidPack/E01.mp4",
                local_size=2000, plex_server_name="HomePlex", plex_server_id=known_uuid,
                local_section_id="3", local_section_type="show", local_rating_key="91", local_plex_dir="/plex/tv/MidPack",
                strm_section_id="3", strm_section_type="show", strm_rating_key="91", strm_part_id=911, strm_path="/plex/tvs/MidPack/E01.strm",
                media_deleted=True,
            ),
            ReleaseGroupFileSpec(
                history_id=902, title="MidPack S01E02", local_mp_path=ep2.as_posix(), local_plex_path="/plex/tv/MidPack/E02.mp4",
                local_size=2000, plex_server_name="HomePlex", plex_server_id=known_uuid,
                local_section_id="3", local_section_type="show", local_rating_key="92", local_plex_dir="/plex/tv/MidPack",
                strm_section_id="3", strm_section_type="show", strm_rating_key="92", strm_part_id=912, strm_path="/plex/tvs/MidPack/E02.strm",
                media_deleted=False,
            ),
        ],
    )
    plugin._release_local._active_jobs[job_mid.job_id] = job_mid
    plugin._release_local.process_active_jobs()
    assert ep2.exists()  # 替换后的新文件完好未删
    assert plugin._release_local.get_status().active_jobs == []
    assert any("MidPack" in a.title and "大小已变化" in a.reason for a in plugin.get_status().linked_cleanup.attention_items)

