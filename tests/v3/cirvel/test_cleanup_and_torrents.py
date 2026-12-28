"""
本地联动清理、持锁删种顺序、rTorrent 单集保护、离线辅种补清、
H&R 保护标签 blocked_paths / Rule 4 传递认种、洗版去重与 TorrentIndex inode 缓存单测。
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from starlette.requests import Request

from app.plugins.cirvel.cleanup import LocalCleanup
from app.plugins.cirvel.cloud import CloudStorage
from app.plugins.cirvel.delete_sync import DeleteSync
from app.plugins.cirvel.history import delete_local_transfer_record, delete_transfer_record, fetch_transfer_by_id
from app.plugins.cirvel.schemas import IntegrationEvent, IntegrationEventItem, IntegrationEventPart
from app.plugins.cirvel.store import StateStore
from app.plugins.cirvel.torrents import DownloaderClient
from app.schemas.file import FileItem
from app.schemas.system import MediaServerConf, ServiceInfo
from tests.v3.cirvel._helpers import (
    FakeClock,
    FakeDownloaderClient,
    FakeDownloaderHelper,
    insert_transfer_row,
    make_plugin,
    make_test_plex_api,
)


def _make_cleanup(
    tmp_path: Path,
    *,
    dl_helper: FakeDownloaderHelper,
    remove_torrents_fn: Any,
    clock: FakeClock,
    store_dict: dict[str, Any] | None = None,
) -> tuple[LocalCleanup, StateStore, dict[str, Any]]:
    data = store_dict if store_dict is not None else {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    dl = DownloaderClient(
        helper_factory=lambda: dl_helper,
        remove_torrents_fn=remove_torrents_fn,
        on_roots_observed=store.record_downloader_roots,
    )
    api, _ = make_test_plex_api(lambda *a: (200, {}))
    ds = DeleteSync(
        plex_api=api, store=store, servers_provider=lambda: ([], {}),
        roots_provider=lambda: ((str(tmp_path / "media"),), ()),
        schedule_once=lambda *a: True, clock=clock,
    )
    mgr = LocalCleanup(
        store=store, downloaders=dl, delete_sync=ds,
        servers_provider=lambda: (),
        roots_provider=lambda: (str(tmp_path / "downloads"), str(tmp_path / "media")),
        media_roots_provider=lambda: (str(tmp_path / "media"),),
        exclude_words_provider=lambda: (),
        schedule_once=lambda *a: True, clock=clock,
    )
    mgr.configure(enabled=True, protected_tags=["H&R"])
    return mgr, store, data


def test_remove_torrent_via_chain_before_unlink_and_local_history_only(tmp_path: Path) -> None:
    """整包清理先调 ChainBase.remove_torrents(delete_file=False)，再 unlink 源文件，最后只删本地整理记录不碰网盘记录。"""
    dl_dir = tmp_path / "downloads" / "Interstellar"
    media_dir = tmp_path / "media" / "Interstellar (2014)"
    dl_dir.mkdir(parents=True)
    media_dir.mkdir(parents=True)
    src_file = dl_dir / "Interstellar.mkv"
    src_file.write_bytes(b"x" * 2048)
    dest_file = media_dir / "Interstellar.mkv"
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

    with (
        patch("os.unlink", side_effect=spy_unlink),
        patch("app.sdk.events.eventmanager.send_event") as spy_send_event,
    ):
        mgr.process_due_jobs()

    assert events_order == ["remove_torrent:QB1:aabb11", "unlink:Interstellar.mkv"]
    assert not src_file.exists()
    assert not dl_dir.exists()
    assert fetch_transfer_by_id(local_hid) is None
    assert fetch_transfer_by_id(cloud_hid) is not None
    assert delete_local_transfer_record(cloud_hid) is False
    assert delete_transfer_record(cloud_hid, allow_cloud=False) is False
    assert fetch_transfer_by_id(cloud_hid) is not None
    assert spy_send_event.call_count == 0


class _FakeCloudChainForCleanup:
    def __init__(self, files: dict[tuple[str, str], FileItem]) -> None:
        self.files = dict(files)
        self.deleted_items: list[FileItem] = []

    def get_file_item_strict(self, storage: str, path: Path) -> FileItem | None:
        return self.files.get((storage, str(path)))

    def list_files(self, fileitem: FileItem, recursion: bool = False) -> list[FileItem]:
        prefix = str(fileitem.path).rstrip("/") + "/"
        return [
            it
            for (st, p), it in self.files.items()
            if st == fileitem.storage and p.startswith(prefix) and "/" not in p[len(prefix) :]
        ]

    def delete_file(self, item: FileItem) -> bool:
        self.deleted_items.append(item)
        self.files.pop((item.storage, str(item.path)), None)
        return True

    def delete_media_file(self, *a: Any, **kw: Any) -> bool:
        raise AssertionError("严禁调用 StorageChain.delete_media_file！")


class _FakeStorageHelperForCleanup:
    def get_storagies(self):
        return [SimpleNamespace(id="115", name="115网盘", type="u115")]

    def get_storage(self, sid: str):
        return SimpleNamespace(id="115", name="115网盘", type="u115") if sid in {"115", "u115"} else None


def _hook_multipart(payload: dict[str, Any], *, key: str) -> Request:
    boundary = "----CirvelCleanupBoundary"
    raw = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="payload"\r\n'
        f"Content-Type: application/json\r\n\r\n"
        f"{json.dumps(payload, ensure_ascii=False)}\r\n--{boundary}--\r\n"
    ).encode("utf-8")
    headers = [
        (b"content-type", f"multipart/form-data; boundary={boundary}".encode()),
        (b"x-cirvel-key", key.encode("utf-8")),
    ]
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent = True
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request({"type": "http", "method": "POST", "path": "/hook", "headers": headers}, receive)


def _plex_helper_for_cleanup(server_id: str = "uuid-cloud"):
    sec = SimpleNamespace(key="1", title="Movies", type="movie", locations=["/media/movies", "/media/strm"])
    inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier=server_id), _libraries=[sec])
    conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK"})
    svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
    return SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})


def test_plex_delete_strm_cleans_cloud_record_with_both_cloud_delete_switches_and_no_loop(tmp_path: Path) -> None:
    """
    仅网盘（STRM 删除）全链路验证：
    1. cloud_delete_enabled=False 且无目录对应：清对应网盘整理记录、本地下载源与种子，不动网盘原片与其他网盘记录，零 HistoryDeleted；
    2. 网盘到网盘整理（src_storage="115"）：无本地下载源/种子权限，仍清对应网盘整理记录，不查下载器、不删 DownloadFiles；
    3. cloud_delete_enabled=True 且配置目录对应：同步清网盘整理记录、本地源/种子与网盘原片，零 HistoryDeleted。
    """
    dl_root = tmp_path / "downloads"
    dir_off = dl_root / "OnlyCloud"
    dir_on = dl_root / "WithCloudDel"
    for d in (dir_off, dir_on):
        d.mkdir(parents=True)
    (dl_root / "keep.txt").write_text("alive", encoding="utf-8")
    src_off = dir_off / "OnlyCloud.mkv"
    src_off.write_bytes(b"A" * 2048)
    src_on = dir_on / "WithCloudDel.mkv"
    src_on.write_bytes(b"B" * 3072)

    st_off = os.lstat(src_off)
    hid_off = insert_transfer_row(
        src=str(src_off), dest="/cloud/movies/OnlyCloud (2022)/OnlyCloud.mkv",
        src_storage="local", dest_storage="115", title="OnlyCloud", year="2022",
        media_source="themoviedb", media_id="61001",
        src_fileitem={"size": st_off.st_size, "fileid": f"{st_off.st_dev}:{st_off.st_ino}"},
        dest_fileitem={"size": st_off.st_size}, downloader="QB1", download_hash="cldoff1",
    )
    hid_other_cloud = insert_transfer_row(
        src=str(dl_root / "OnlyCloud.4K.mkv"), dest="/cloud/movies/OnlyCloud (2022)/OnlyCloud.4K.mkv",
        src_storage="local", dest_storage="115", title="OnlyCloud", year="2022",
        media_source="themoviedb", media_id="61001", dest_fileitem={"size": 8192},
    )
    hid_c2c = insert_transfer_row(
        src="/cloud_inbox/CloudInbox.mkv", dest="/cloud/movies/CloudInbox (2023)/CloudInbox.mkv",
        src_storage="115", dest_storage="115", title="CloudInbox", year="2023",
        media_source="themoviedb", media_id="61002", dest_fileitem={"size": 4096},
    )
    st_on = os.lstat(src_on)
    hid_on = insert_transfer_row(
        src=str(src_on), dest="/cloud/movies/WithCloudDel (2023)/WithCloudDel.mkv",
        src_storage="local", dest_storage="115", title="WithCloudDel", year="2023",
        media_source="themoviedb", media_id="61003",
        src_fileitem={"size": st_on.st_size, "fileid": f"{st_on.st_dev}:{st_on.st_ino}"},
        dest_fileitem={"size": st_on.st_size}, downloader="QB1", download_hash="cldon1",
    )

    qb = FakeDownloaderClient(
        torrents=[
            {"hash": "cldoff1", "name": "OnlyCloud", "size": 2048, "save_path": str(dl_root), "content_path": str(dir_off), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "cldon1", "name": "WithCloudDel", "size": 3072, "save_path": str(dl_root), "content_path": str(dir_on), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "cldoff1": [{"id": 0, "name": "OnlyCloud/OnlyCloud.mkv", "size": 2048, "priority": 1}],
            "cldon1": [{"id": 0, "name": "WithCloudDel/WithCloudDel.mkv", "size": 3072, "priority": 1}],
        },
    )
    dl_client = DownloaderClient(
        helper_factory=lambda: FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)}),
        remove_torrents_fn=lambda **kw: qb.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]),
    )
    chain = _FakeCloudChainForCleanup({
        ("115", "/cloud/movies/OnlyCloud (2022)"): FileItem(storage="115", type="dir", path="/cloud/movies/OnlyCloud (2022)", name="OnlyCloud (2022)"),
        ("115", "/cloud/movies/OnlyCloud (2022)/OnlyCloud.mkv"): FileItem(storage="115", type="file", path="/cloud/movies/OnlyCloud (2022)/OnlyCloud.mkv", name="OnlyCloud.mkv", size=2048),
        ("115", "/cloud/movies/WithCloudDel (2023)"): FileItem(storage="115", type="dir", path="/cloud/movies/WithCloudDel (2023)", name="WithCloudDel (2023)"),
        ("115", "/cloud/movies/WithCloudDel (2023)/WithCloudDel.mkv"): FileItem(storage="115", type="file", path="/cloud/movies/WithCloudDel (2023)/WithCloudDel.mkv", name="WithCloudDel.mkv", size=3072),
    })
    storage = CloudStorage(chain_factory=lambda: chain, helper_factory=_FakeStorageHelperForCleanup)
    clock = FakeClock()
    key = "f" * 48
    plugin, _, _, _ = make_plugin(
        lambda *a: (200, {}), clock=clock, downloader_client=dl_client,
        cloud_storage=storage, ms_helper_factory=_plex_helper_for_cleanup,
    )
    plugin._get_cleanup_roots = lambda: (str(dl_root),)

    # 1. cloud_delete_enabled=False 且不配目录对应 -> 清网盘记录、源文件与种子，不动网盘原片与其他网盘记录
    plugin.init_plugin({
        "enabled": True, "plugin_key": key,
        "linked_cleanup_enabled": True, "cloud_delete_enabled": False, "cloud_mappings": [],
    })
    ev_off = {
        "event": "media.deleted", "Server": {"title": "MainPlex", "uuid": "uuid-cloud"},
        "Extra": {
            "event_id": "ev-cld-off", "request_id": "req-cld-off", "time": int(clock.now),
            "item": {"type": "movie", "title": "OnlyCloud", "year": 2022, "guids": ["tmdb://61001"]},
            "deleted_parts": [{"path": "/media/strm/OnlyCloud (2022)/OnlyCloud.strm", "kind": "strm", "size": 2048}],
            "remaining_parts": [],
        },
    }
    with patch("app.sdk.events.eventmanager.send_event") as spy_events:
        resp = asyncio.run(plugin.api_cirvel_hook(_hook_multipart(ev_off, key=key)))
        assert resp.status_code == 200
        plugin._run_pending_cleanup_now()
    assert fetch_transfer_by_id(hid_off) is None
    assert fetch_transfer_by_id(hid_other_cloud) is not None
    assert not src_off.exists() and not dir_off.exists()
    assert ("cldoff1", False) in qb.removed_hashes
    assert chain.deleted_items == []
    assert ("115", "/cloud/movies/OnlyCloud (2022)/OnlyCloud.mkv") in chain.files
    assert spy_events.call_count == 0

    # 2. 网盘到网盘记录（src_storage="115"）：仅清记录，不查下载器、不删 DownloadFiles
    ev_c2c = {
        "event": "media.deleted", "Server": {"title": "MainPlex", "uuid": "uuid-cloud"},
        "Extra": {
            "event_id": "ev-c2c", "request_id": "req-c2c", "time": int(clock.now),
            "item": {"type": "movie", "title": "CloudInbox", "year": 2023, "guids": ["tmdb://61002"]},
            "deleted_parts": [{"path": "/media/strm/CloudInbox (2023)/CloudInbox.strm", "kind": "strm", "size": 4096}],
            "remaining_parts": [],
        },
    }
    with (
        patch.object(dl_client, "inspect_all", side_effect=AssertionError("非本地源不应访问下载器")),
        patch("app.plugins.cirvel.history.DownloadHistoryOper.delete_file_by_fullpath") as spy_dl_del,
        patch("app.sdk.events.eventmanager.send_event") as spy_events_c2c,
    ):
        resp_c2c = asyncio.run(plugin.api_cirvel_hook(_hook_multipart(ev_c2c, key=key)))
        assert resp_c2c.status_code == 200
        plugin._run_pending_cleanup_now()
    assert fetch_transfer_by_id(hid_c2c) is None
    assert spy_dl_del.call_count == 0
    assert spy_events_c2c.call_count == 0

    # 3. cloud_delete_enabled=True 且配置目录对应 -> 同批清网盘记录、本地源/种子与网盘原片
    plugin.init_plugin({
        "enabled": True, "plugin_key": key,
        "linked_cleanup_enabled": True, "cloud_delete_enabled": True,
        "cloud_mappings": [{"plex_prefix": "/media/strm", "storage": "115", "cloud_prefix": "/cloud/movies"}],
    })
    ev_on = {
        "event": "media.deleted", "Server": {"title": "MainPlex", "uuid": "uuid-cloud"},
        "Extra": {
            "event_id": "ev-cld-on", "request_id": "req-cld-on", "time": int(clock.now),
            "item": {"type": "movie", "title": "WithCloudDel", "year": 2023, "guids": ["tmdb://61003"]},
            "deleted_parts": [{"path": "/media/strm/WithCloudDel (2023)/WithCloudDel.strm", "kind": "strm", "size": 3072}],
            "remaining_parts": [],
        },
    }
    with patch("app.sdk.events.eventmanager.send_event") as spy_events_on:
        resp_on = asyncio.run(plugin.api_cirvel_hook(_hook_multipart(ev_on, key=key)))
        assert resp_on.status_code == 200
        plugin._run_pending_cleanup_now()
    assert fetch_transfer_by_id(hid_on) is None
    assert not src_on.exists()
    assert ("cldon1", False) in qb.removed_hashes
    assert [it.path for it in chain.deleted_items] == ["/cloud/movies/WithCloudDel (2023)/WithCloudDel.mkv"]
    assert spy_events_on.call_count == 0
    plugin.stop_service()


def test_plex_delete_strm_mixed_keeps_local_and_separates_record_vs_source_permissions(tmp_path: Path) -> None:
    """
    混合库权限分离：
    1. Plex 删 STRM 且 remaining_parts 保留本地版：清对应网盘整理记录，但绝不删本地记录/本地片/下载源/种子/DownloadFiles；
    2. 分库场景（remaining_parts 为空但同片本地文件仍在磁盘）：同样只清网盘记录，不动本地记录/下载源/种子；
    3. 混合库同时删本地与 STRM：两条整理记录及各自本地下载源均正常清理，且无云记录时不产生误报动态。
    """
    dl_root = tmp_path / "downloads"
    media_root = tmp_path / "media"
    for d in (dl_root / "loc", dl_root / "cld", dl_root / "sep", dl_root / "both_loc", dl_root / "both_cld",
              media_root / "Mixed (2021)", media_root / "SepLib (2021)", media_root / "BothDel (2021)"):
        d.mkdir(parents=True)
    (dl_root / "keep.txt").write_text("alive", encoding="utf-8")

    # 1. 混合保留本地（remaining_parts 含本地版）
    loc_media = media_root / "Mixed (2021)" / "Mixed.mkv"
    loc_media.write_bytes(b"L" * 2048)
    loc_src = dl_root / "loc" / "Mixed.mkv"
    loc_src.write_bytes(b"L" * 2048)
    cld_src = dl_root / "cld" / "Mixed.mkv"
    cld_src.write_bytes(b"C" * 2048)

    hid_mix_loc = insert_transfer_row(
        src=str(loc_src), dest=str(loc_media), dest_storage="local", title="Mixed", year="2021",
        media_source="themoviedb", media_id="62001", dest_fileitem={"size": 2048},
        downloader="QB1", download_hash="mixloc1",
    )
    hid_mix_cld = insert_transfer_row(
        src=str(cld_src), dest="/cloud/Mixed (2021)/Mixed.mkv", dest_storage="115", title="Mixed", year="2021",
        media_source="themoviedb", media_id="62001", dest_fileitem={"size": 2048},
        downloader="QB1", download_hash="mixcld1",
    )
    hid_mix_other = insert_transfer_row(
        src=str(dl_root / "Mixed.4K.mkv"), dest="/cloud/Mixed (2021)/Mixed.4K.mkv", dest_storage="115",
        title="Mixed", year="2021", media_source="themoviedb", media_id="62001", dest_fileitem={"size": 4096},
    )

    # 2. 分库场景（remaining_parts 为空，但磁盘仍有本地文件）
    sep_media = media_root / "SepLib (2021)" / "SepLib.mkv"
    sep_media.write_bytes(b"S" * 2048)
    sep_src = dl_root / "sep" / "SepLib.mkv"
    sep_src.write_bytes(b"S" * 2048)
    hid_sep_loc = insert_transfer_row(
        src=str(dl_root / "sep_loc.mkv"), dest=str(sep_media), dest_storage="local", title="SepLib", year="2021",
        media_source="themoviedb", media_id="62002", dest_fileitem={"size": 2048},
    )
    hid_sep_cld = insert_transfer_row(
        src=str(sep_src), dest="/cloud/SepLib (2021)/SepLib.mkv", dest_storage="115", title="SepLib", year="2021",
        media_source="themoviedb", media_id="62002", dest_fileitem={"size": 2048},
        downloader="QB1", download_hash="sepcld1",
    )

    # 3. 同次删除本地与 STRM（本地 dest 已删）
    both_loc_src = dl_root / "both_loc" / "BothDel.mkv"
    both_loc_src.write_bytes(b"B" * 2048)
    both_cld_src = dl_root / "both_cld" / "BothDel.mkv"
    both_cld_src.write_bytes(b"B" * 2048)
    (media_root / "BothDel (2021)" / "keep.txt").write_text("alive", encoding="utf-8")
    hid_both_loc = insert_transfer_row(
        src=str(both_loc_src), dest=str(media_root / "BothDel (2021)" / "BothDel.mkv"), dest_storage="local",
        title="BothDel", year="2021", media_source="themoviedb", media_id="62003", dest_fileitem={"size": 2048},
    )
    hid_both_cld = insert_transfer_row(
        src=str(both_cld_src), dest="/cloud/BothDel (2021)/BothDel.mkv", dest_storage="115",
        title="BothDel", year="2021", media_source="themoviedb", media_id="62003", dest_fileitem={"size": 2048},
    )

    qb = FakeDownloaderClient(
        torrents=[
            {"hash": "mixloc1", "name": "Mixed.Loc", "size": 2048, "save_path": str(dl_root / "loc"), "content_path": str(loc_src), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "mixcld1", "name": "Mixed.Cld", "size": 2048, "save_path": str(dl_root / "cld"), "content_path": str(cld_src), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "sepcld1", "name": "SepLib.Cld", "size": 2048, "save_path": str(dl_root / "sep"), "content_path": str(sep_src), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "mixloc1": [{"id": 0, "name": "Mixed.mkv", "size": 2048, "priority": 1}],
            "mixcld1": [{"id": 0, "name": "Mixed.mkv", "size": 2048, "priority": 1}],
            "sepcld1": [{"id": 0, "name": "SepLib.mkv", "size": 2048, "priority": 1}],
        },
    )
    helper = FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)})
    clock = FakeClock()
    mgr, store, _ = _make_cleanup(
        tmp_path, dl_helper=helper,
        remove_torrents_fn=lambda **kw: qb.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]),
        clock=clock,
    )

    # 执行场景 1：混合保留本地
    ev_mix = IntegrationEvent(
        event_id="ev-mix-keep-local", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="Mixed", year=2021, guids=["tmdb://62001"]),
        deleted_parts=[IntegrationEventPart(path="/media/strm/Mixed (2021)/Mixed.strm", kind="strm", size=2048)],
        remaining_parts=[IntegrationEventPart(path=str(loc_media), kind="local", size=2048)],
    )
    jobs_mix = mgr.build_plex_delete_jobs("id:s1", ev_mix)
    assert len(jobs_mix) == 1
    assert jobs_mix[0].payload["has_remaining_local"] is True
    assert jobs_mix[0].payload["paired_deleted_local"] is False
    for removed_key in ("allow_cloud_record", "cloud_record_only", "allow_source_cleanup", "silent_unmatched"):
        assert removed_key not in jobs_mix[0].payload
    store.put_jobs(jobs_mix)
    with (
        patch("app.plugins.cirvel.history.DownloadHistoryOper.delete_file_by_fullpath") as spy_dl_del,
        patch("app.sdk.events.eventmanager.send_event") as spy_ev,
    ):
        mgr.process_due_jobs()
    assert fetch_transfer_by_id(hid_mix_cld) is None
    assert fetch_transfer_by_id(hid_mix_loc) is not None
    assert fetch_transfer_by_id(hid_mix_other) is not None
    assert loc_media.exists() and loc_src.exists() and cld_src.exists()
    assert qb.removed_hashes == []
    assert spy_dl_del.call_count == 0 and spy_ev.call_count == 0

    # 执行场景 2：分库本地仍在磁盘
    ev_sep = IntegrationEvent(
        event_id="ev-sep-keep-local", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="SepLib", year=2021, guids=["tmdb://62002"]),
        deleted_parts=[IntegrationEventPart(path="/media/strm/SepLib (2021)/SepLib.strm", kind="strm", size=2048)],
        remaining_parts=[],
    )
    store.put_jobs(mgr.build_plex_delete_jobs("id:s1", ev_sep))
    mgr.process_due_jobs()
    assert fetch_transfer_by_id(hid_sep_cld) is None
    assert fetch_transfer_by_id(hid_sep_loc) is not None
    assert sep_media.exists() and sep_src.exists()
    assert qb.removed_hashes == []

    # 执行场景 3：混合同时删本地和 STRM
    ev_both = IntegrationEvent(
        event_id="ev-both-del", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="BothDel", year=2021, guids=["tmdb://62003"]),
        deleted_parts=[
            IntegrationEventPart(path=str(media_root / "BothDel (2021)" / "BothDel.mkv"), kind="local", size=2048),
            IntegrationEventPart(path="/media/strm/BothDel (2021)/BothDel.strm", kind="strm", size=2048),
        ],
        remaining_parts=[],
    )
    jobs_both = mgr.build_plex_delete_jobs("id:s1", ev_both)
    assert len(jobs_both) == 2
    assert jobs_both[0].payload["part_kind"] == "local" and jobs_both[0].payload["paired_deleted_local"] is False
    assert jobs_both[1].payload["part_kind"] == "strm" and jobs_both[1].payload["has_remaining_local"] is False
    assert jobs_both[1].payload["paired_deleted_local"] is True
    store.put_jobs(jobs_both)
    mgr.process_due_jobs()
    assert fetch_transfer_by_id(hid_both_loc) is None
    assert fetch_transfer_by_id(hid_both_cld) is None
    assert not both_loc_src.exists() and not both_cld_src.exists()

    # 混合同时删本地和外部 STRM（无对应网盘记录）时，STRM 任务静默结束，不写入误报未匹配说明
    ext_dir = media_root / "ExtStrm (2021)"
    ext_dir.mkdir(parents=True)
    (ext_dir / "keep.txt").write_text("alive", encoding="utf-8")
    ext_src = dl_root / "ExtStrm.mkv"
    ext_src.write_bytes(b"E" * 2048)
    hid_ext_loc = insert_transfer_row(
        src=str(ext_src), dest=str(ext_dir / "ExtStrm.mkv"), dest_storage="local",
        title="ExtStrm", year="2021", media_source="themoviedb", media_id="62004", dest_fileitem={"size": 2048},
    )
    ev_ext_both = IntegrationEvent(
        event_id="ev-ext-both", request_id="req-ext-both", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="ExtStrm", year=2021, guids=["tmdb://62004"]),
        deleted_parts=[
            IntegrationEventPart(path=str(ext_dir / "ExtStrm.mkv"), kind="local", size=2048),
            IntegrationEventPart(path="/media/strm/ExtStrm (2021)/ExtStrm.strm", kind="strm", size=2048),
        ],
        remaining_parts=[],
    )
    store.put_jobs(mgr.build_plex_delete_jobs("id:s1", ev_ext_both))
    mgr.process_due_jobs()
    assert fetch_transfer_by_id(hid_ext_loc) is None
    assert not ext_src.exists()
    ext_acts = [a for a in store.list_recent() if a.title == "ExtStrm"]
    assert len(ext_acts) == 1
    assert not any("没有找到对应的整理记录" in n for n in ext_acts[0].kept_notes)


def test_plex_delete_strm_non_unique_match_and_remaining_strm_conflict_do_not_delete(tmp_path: Path) -> None:
    """
    删 STRM 候选优先级与防误删守门（含 B2 回归）：
    1. 唯一网盘记录与历史残留已删本地记录并存 -> 优先清网盘记录及对应下载源/种子，不误报歧义、不删旧本地记录与源；
    2. 两个网盘（115 与 alipan）并存（即使同有失效本地记录）-> 判歧义，所有记录与源均不动并挂不可重试提醒；
    3. 无后缀 STRM 对应同网盘 .mkv 与 .mp4 两条记录 -> 判歧义，均不动；
    4. 0 匹配 -> 无关网盘记录不动；
    5. 删 Conflict.strm 但 remaining_parts 留 Conflict.mkv.strm（同有失效本地记录）-> 不清网盘记录，也不回退误删失效本地记录；
    6. 网盘记录已在删片后重新整理（同有失效本地记录）-> 不清网盘记录，也不回退误删失效本地记录；
    7. 匹配本地记录所在存储不可读（掉盘）且并存唯一网盘记录 -> 暂缓并保留重试任务，不误清网盘记录与源。
    """
    dl_root = tmp_path / "downloads"
    media_root = tmp_path / "media"
    for d in (
        dl_root,
        dl_root / "mig_cld",
        media_root / "Migrated (2022)",
        media_root / "Ambig (2022)",
        media_root / "Conflict (2022)",
        media_root / "ReCloud (2022)",
    ):
        d.mkdir(parents=True)
    # 保持 media_root 非空以便 check_path_gone 判定历史已删本地记录为 gone 而非掉盘
    (media_root / "keep.txt").write_text("alive", encoding="utf-8")

    src_mig_loc = dl_root / "Migrated_old_loc.mkv"
    src_mig_cld = dl_root / "mig_cld" / "Migrated.mkv"
    src_115 = dl_root / "Ambig_115.mkv"
    src_ali = dl_root / "Ambig_ali.mkv"
    src_ambig_loc = dl_root / "Ambig_stale_loc.mkv"
    src_conf = dl_root / "Conflict.mkv"
    src_conf_loc = dl_root / "Conflict_stale_loc.mkv"
    src_re_cld = dl_root / "ReCloud_cld.mkv"
    src_re_loc = dl_root / "ReCloud_stale_loc.mkv"
    src_off_cld = dl_root / "OffDisk_cld.mkv"
    for f in (
        src_mig_loc, src_mig_cld, src_115, src_ali, src_ambig_loc,
        src_conf, src_conf_loc, src_re_cld, src_re_loc, src_off_cld,
    ):
        f.write_bytes(b"X" * 2048)

    clock = FakeClock()
    st_mig = os.lstat(src_mig_cld)
    hid_mig_stale_loc = insert_transfer_row(
        src=str(src_mig_loc), dest=str(media_root / "Migrated (2022)" / "Migrated.mkv"), dest_storage="local",
        title="Migrated", year="2022", media_source="themoviedb", media_id="63000", dest_fileitem={"size": 2048},
    )
    hid_mig_cld = insert_transfer_row(
        src=str(src_mig_cld), dest="/cloud/Migrated (2022)/Migrated.mkv", dest_storage="115",
        title="Migrated", year="2022", media_source="themoviedb", media_id="63000",
        src_fileitem={"size": st_mig.st_size, "fileid": f"{st_mig.st_dev}:{st_mig.st_ino}"},
        dest_fileitem={"size": 2048}, downloader="QB1", download_hash="migcld1",
    )

    hid_115 = insert_transfer_row(
        src=str(src_115), dest="/cloud/Ambig (2022)/Ambig.mkv", dest_storage="115",
        title="Ambig", year="2022", media_source="themoviedb", media_id="63001", dest_fileitem={"size": 2048},
    )
    hid_ali = insert_transfer_row(
        src=str(src_ali), dest="/cloud/Ambig (2022)/Ambig.mkv", dest_storage="alipan",
        title="Ambig", year="2022", media_source="themoviedb", media_id="63001", dest_fileitem={"size": 2048},
    )
    hid_ambig_stale_loc = insert_transfer_row(
        src=str(src_ambig_loc), dest=str(media_root / "Ambig (2022)" / "Ambig.mkv"), dest_storage="local",
        title="Ambig", year="2022", media_source="themoviedb", media_id="63001", dest_fileitem={"size": 2048},
    )
    hid_ext_mkv = insert_transfer_row(
        src=str(dl_root / "DualExt.mkv"), dest="/cloud/DualExt (2022)/DualExt.mkv", dest_storage="115",
        title="DualExt", year="2022", media_source="themoviedb", media_id="63002", dest_fileitem={"size": 2048},
    )
    hid_ext_mp4 = insert_transfer_row(
        src=str(dl_root / "DualExt.mp4"), dest="/cloud/DualExt (2022)/DualExt.mp4", dest_storage="115",
        title="DualExt", year="2022", media_source="themoviedb", media_id="63002", dest_fileitem={"size": 2048},
    )
    hid_unmatched_peer = insert_transfer_row(
        src=str(dl_root / "OtherVer.4K.mkv"), dest="/cloud/OtherVer (2022)/OtherVer.4K.mkv", dest_storage="115",
        title="OtherVer", year="2022", media_source="themoviedb", media_id="63003", dest_fileitem={"size": 4096},
    )
    hid_conf = insert_transfer_row(
        src=str(src_conf), dest="/cloud/Conflict (2022)/Conflict.mkv", dest_storage="115",
        title="Conflict", year="2022", media_source="themoviedb", media_id="63004", dest_fileitem={"size": 2048},
    )
    hid_conf_stale_loc = insert_transfer_row(
        src=str(src_conf_loc), dest=str(media_root / "Conflict (2022)" / "Conflict.mkv"), dest_storage="local",
        title="Conflict", year="2022", media_source="themoviedb", media_id="63004", dest_fileitem={"size": 2048},
    )
    hid_re_cld = insert_transfer_row(
        src=str(src_re_cld), dest="/cloud/ReCloud (2022)/ReCloud.mkv", dest_storage="115",
        title="ReCloud", year="2022", media_source="themoviedb", media_id="63005", dest_fileitem={"size": 2048},
        date=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now + 120)),
    )
    hid_re_stale_loc = insert_transfer_row(
        src=str(src_re_loc), dest=str(media_root / "ReCloud (2022)" / "ReCloud.mkv"), dest_storage="local",
        title="ReCloud", year="2022", media_source="themoviedb", media_id="63005", dest_fileitem={"size": 2048},
        date=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 120)),
    )
    # 离线本地盘目录为空挂载点（不配置内容），使 check_path_gone 判定为 unreadable
    offline_root = tmp_path / "offline_media"
    offline_root.mkdir()
    hid_off_loc = insert_transfer_row(
        src=str(dl_root / "OffDisk_loc.mkv"), dest=str(offline_root / "OffDisk (2022)" / "OffDisk.mkv"),
        dest_storage="local", title="OffDisk", year="2022", media_source="themoviedb", media_id="63006",
        dest_fileitem={"size": 2048},
    )
    hid_off_cld = insert_transfer_row(
        src=str(src_off_cld), dest="/cloud/OffDisk (2022)/OffDisk.mkv", dest_storage="115",
        title="OffDisk", year="2022", media_source="themoviedb", media_id="63006", dest_fileitem={"size": 2048},
    )

    qb = FakeDownloaderClient(
        torrents=[
            {
                "hash": "migcld1", "name": "Migrated", "size": 2048,
                "save_path": str(dl_root), "content_path": str(dl_root / "mig_cld"),
                "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": "",
            },
        ],
        files_by_hash={"migcld1": [{"id": 0, "name": "mig_cld/Migrated.mkv", "size": 2048, "priority": 1}]},
    )
    mgr, store, _ = _make_cleanup(
        tmp_path,
        dl_helper=FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)}),
        remove_torrents_fn=lambda **kw: qb.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]),
        clock=clock,
    )
    mgr._roots_provider = lambda: (str(dl_root), str(media_root), str(offline_root))

    for ev in (
        IntegrationEvent(
            event_id="ev-b2-migrated", type="media.deleted", time=int(clock.now),
            item=IntegrationEventItem(type="movie", title="Migrated", year=2022, guids=["tmdb://63000"]),
            deleted_parts=[IntegrationEventPart(path="/media/strm/Migrated (2022)/Migrated.strm", kind="strm", size=2048)],
        ),
        IntegrationEvent(
            event_id="ev-ambig-storage", type="media.deleted", time=int(clock.now),
            item=IntegrationEventItem(type="movie", title="Ambig", year=2022, guids=["tmdb://63001"]),
            deleted_parts=[IntegrationEventPart(path="/media/strm/Ambig (2022)/Ambig.strm", kind="strm", size=2048)],
        ),
        IntegrationEvent(
            event_id="ev-ambig-ext", type="media.deleted", time=int(clock.now),
            item=IntegrationEventItem(type="movie", title="DualExt", year=2022, guids=["tmdb://63002"]),
            deleted_parts=[IntegrationEventPart(path="/media/strm/DualExt (2022)/DualExt.strm", kind="strm", size=2048)],
        ),
        IntegrationEvent(
            event_id="ev-zero-match", type="media.deleted", time=int(clock.now),
            item=IntegrationEventItem(type="movie", title="OtherVer", year=2022, guids=["tmdb://63003"]),
            deleted_parts=[IntegrationEventPart(path="/media/strm/OtherVer (2022)/OtherVer.1080p.strm", kind="strm", size=2048)],
        ),
        IntegrationEvent(
            event_id="ev-rem-strm-conflict", type="media.deleted", time=int(clock.now),
            item=IntegrationEventItem(type="movie", title="Conflict", year=2022, guids=["tmdb://63004"]),
            deleted_parts=[IntegrationEventPart(path="/media/strm/Conflict (2022)/Conflict.strm", kind="strm", size=2048)],
            remaining_parts=[IntegrationEventPart(path="/media/strm/Conflict (2022)/Conflict.mkv.strm", kind="strm", size=2048)],
        ),
        IntegrationEvent(
            event_id="ev-retransfer-cloud", type="media.deleted", time=int(clock.now),
            item=IntegrationEventItem(type="movie", title="ReCloud", year=2022, guids=["tmdb://63005"]),
            deleted_parts=[IntegrationEventPart(path="/media/strm/ReCloud (2022)/ReCloud.strm", kind="strm", size=2048)],
        ),
        IntegrationEvent(
            event_id="ev-offline-local-disk", type="media.deleted", time=int(clock.now),
            item=IntegrationEventItem(type="movie", title="OffDisk", year=2022, guids=["tmdb://63006"]),
            deleted_parts=[IntegrationEventPart(path="/media/strm/OffDisk (2022)/OffDisk.strm", kind="strm", size=2048)],
        ),
    ):
        store.put_jobs(mgr.build_plex_delete_jobs("id:s1", ev))

    mgr.process_due_jobs()

    # 1. B2 回归：唯一网盘记录与其下载源/种子正常清理，历史失效本地记录与源不受影响
    assert fetch_transfer_by_id(hid_mig_cld) is None
    assert not src_mig_cld.exists()
    assert ("migcld1", False) in qb.removed_hashes
    assert fetch_transfer_by_id(hid_mig_stale_loc) is not None
    assert src_mig_loc.exists()

    # 2-7. 多网盘候选、0 匹配、剩余 STRM 冲突、重新整理、存储不可读均不误清网盘也不回退误删本地记录
    for hid in (
        hid_115, hid_ali, hid_ambig_stale_loc, hid_ext_mkv, hid_ext_mp4,
        hid_unmatched_peer, hid_conf, hid_conf_stale_loc, hid_re_cld, hid_re_stale_loc,
        hid_off_loc, hid_off_cld,
    ):
        assert fetch_transfer_by_id(hid) is not None
    for fp in (src_115, src_ali, src_ambig_loc, src_conf, src_conf_loc, src_re_cld, src_re_loc, src_off_cld):
        assert fp.exists()
    ambig_atts = [a for a in store.list_attention() if "无法确定" in a.reason and not a.retryable]
    assert len(ambig_atts) == 2
    off_jobs = [j for j in store.list_jobs() if j.payload.get("part_path") == "/media/strm/OffDisk (2022)/OffDisk.strm"]
    assert len(off_jobs) == 1 and off_jobs[0].category == "disk_offline"

    # 剩余 STRM 只占用 mp4，排除后仅 mkv 对应被删版本。
    ev = IntegrationEvent(
        event_id="ev-resolved-ext", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="DualExt", year=2022, guids=["tmdb://63002"]),
        deleted_parts=[IntegrationEventPart(path="/media/strm/DualExt (2022)/DualExt.strm", kind="strm")],
        remaining_parts=[IntegrationEventPart(path="/media/strm/DualExt (2022)/DualExt.mp4.strm", kind="strm", size=2048)],
    )
    store.put_jobs(mgr.build_plex_delete_jobs("id:s1", ev))
    mgr.process_due_jobs()
    assert fetch_transfer_by_id(hid_ext_mkv) is None
    assert fetch_transfer_by_id(hid_ext_mp4) is not None


def test_single_episode_unwanted_holds_lock_and_rtorrent_retains_source(tmp_path: Path) -> None:
    """qB 整季删单集显式持 downloader_task_locks.hold 后再 unlink；rTorrent 整季删单集不取消勾选且保留源文件。"""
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
    assert ep1_rt.exists()


def test_offline_cross_seed_deferred_and_different_dir_hardlink_cleanup(tmp_path: Path) -> None:
    """无关辅种下载器离线时不阻塞在线清理，上线后按 (dev, ino) 核对并清理异目录硬链接辅种。"""
    dir_online = tmp_path / "downloads" / "dl1" / "Dune"
    dir_offline = tmp_path / "downloads" / "dl2_other" / "Dune_XSeed"
    media_dir = tmp_path / "media" / "Dune (2021)"
    for d in (dir_online, dir_offline, media_dir):
        d.mkdir(parents=True)
    src_online = dir_online / "Dune.mkv"
    src_online.write_bytes(b"D" * 3072)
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
    store.record_downloader_roots("DL_Offline", [str(tmp_path / "downloads" / "dl2_other")])

    ev = IntegrationEvent(
        event_id="ev-dune", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="Dune", year=2021, guids=["tmdb://438631"]),
        deleted_parts=[IntegrationEventPart(path=str(media_dir / "Dune.mkv"), kind="local", size=3072)],
    )
    for j in mgr.build_plex_delete_jobs("id:s1", ev):
        store.put_job(j)

    mgr.process_due_jobs()
    assert not src_online.exists()
    assert dl_on.removed_hashes == [("on11", False)]
    assert src_offline_hl.exists()
    xseed_jobs = store.list_jobs(kinds=frozenset({"deferred_cross_seed"}))
    assert len(xseed_jobs) == 1
    assert xseed_jobs[0].payload["offline_downloaders"] == ["DL_Offline"]

    dl_off.online = True
    clock.advance(601.0)
    mgr.process_due_jobs()
    assert dl_off.removed_hashes == [("off22", False)]
    assert not src_offline_hl.exists()
    assert store.list_jobs(kinds=frozenset({"deferred_cross_seed"})) == []


def test_history_source_cleanup_hr_blocked_paths_and_rule4_transitive_protection(tmp_path: Path) -> None:
    """
    回归 2：历史删源 + Rule 4 另存目录 + 传递认种（同路径无标签种子 + H&R 保护种子，以及硬链接无标签辅种）：
    - Rule 4 命中另存路径后传递发现同路径上的 H&R 种子（不同标题），该种子与同路径普通种子全部留存，磁盘文件绝不 unlink；
    - 无冲突的独立硬链接辅种可清理（仅减硬链接计数，不影响 H&R 文件）；
    - 重抛 protected_tag 前 anchor 持久化进待办，后续去掉 H&R 标签重试可完成收尾。
    """
    dl_root = tmp_path / "downloads"
    dir_deleted = dl_root / "orig" / "Solaris"
    dir_r4 = dl_root / "alt_save" / "Solaris"
    dir_hl_free = dl_root / "free_hl" / "Solaris_HL"
    for d in (dir_deleted, dir_r4, dir_hl_free):
        d.mkdir(parents=True)
    # 保持 dl_root 非空以便 check_path_gone 判定原文件已删而非掉盘
    (dl_root / "orig" / "keep.txt").write_text("alive", encoding="utf-8")

    # 原源路径已被 MoviePilot 删掉；另存路径有一份文件 + 独立硬链接
    src_gone = dir_deleted / "Solaris.mkv"
    r4_file = dir_r4 / "Solaris.mkv"
    r4_file.write_bytes(b"S" * 4096)
    free_hl_file = dir_hl_free / "Solaris.FreeHL.mkv"
    os.link(r4_file, free_hl_file)
    assert os.lstat(r4_file).st_nlink == 2

    # 3 个种子：
    # 1) t_r4（无标签，标题与原种相同 -> 由 Rule 4 命中 r4_file）
    # 2) t_hr（带 H&R 标签，改了种子名但指向同一 r4_file -> 只能由 Rule 4 后的传递 candidates_for_paths 发现！）
    # 3) t_hl_free（无标签，改了种子名且在另一目录硬链接 -> 由 Rule 4 后的传递 find_hardlink_matches 发现！）
    qb = FakeDownloaderClient(
        torrents=[
            {"hash": "r4_ok", "name": "Solaris.1972", "size": 4096, "save_path": str(dl_root / "alt_save"), "content_path": str(dir_r4), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "hr_same", "name": "Solaris.Renamed.HR", "size": 4096, "save_path": str(dl_root / "alt_save"), "content_path": str(dir_r4), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": "H&R"},
            {"hash": "hl_free", "name": "Solaris.FreeHL", "size": 4096, "save_path": str(dl_root / "free_hl"), "content_path": str(dir_hl_free), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "r4_ok": [{"id": 0, "name": "Solaris/Solaris.mkv", "size": 4096, "priority": 1}],
            "hr_same": [{"id": 0, "name": "Solaris/Solaris.mkv", "size": 4096, "priority": 1}],
            "hl_free": [{"id": 0, "name": "Solaris_HL/Solaris.FreeHL.mkv", "size": 4096, "priority": 1}],
        },
    )
    helper = FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)})
    clock = FakeClock()
    mgr, store, _ = _make_cleanup(tmp_path, dl_helper=helper, remove_torrents_fn=lambda **kw: qb.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]), clock=clock)

    # 通过 DownloadDeleted 快照提供原已删种子的 anchor
    mgr.record_download_deleted({
        "hash": "orig_deleted_hash",
        "torrents": [{"hash": "orig_deleted_hash", "downloader": "QB1", "title": "Solaris.1972", "size": 4096, "save_path": str(dl_root / "orig"), "content_path": str(dir_deleted)}],
    })
    job = mgr.enqueue_history_source_deleted({
        "history_id": 501, "title": "Solaris", "year": "1972", "type": "电影",
        "src": str(src_gone), "src_storage": "local", "source_status": "deleted",
        "src_fileitem": {"size": 4096}, "downloader": "QB1", "download_hash": "orig_deleted_hash",
    })
    assert job is not None

    mgr.process_due_jobs()
    # 关键断言：带 H&R 的 r4_file 绝不被 unlink，且共用 r4_file 的 r4_ok 与 hr_same 均未移除
    assert r4_file.exists(), "H&R 保护种子所在文件绝不可被 unlink"
    assert ("hr_same", False) not in qb.removed_hashes
    assert ("r4_ok", False) not in qb.removed_hashes
    # 独立硬链接路径上的无标签辅种已安全清理
    assert ("hl_free", False) in qb.removed_hashes
    assert not free_hl_file.exists()
    # 待办保留且已持久化 anchor（即使内存 _dd_snaps 丢失，重启后依然能按 anchor 找回）
    remaining = store.get_job(job.job_id)
    assert remaining is not None and remaining.category == "protected_tag"
    assert remaining.payload.get("anchor") == ["Solaris.1972", 4096, "Solaris/Solaris.mkv"]

    # 清除内存快照并摘掉 H&R 标签后重试 -> 靠持久化的 anchor 完成收尾
    mgr._dd_snaps.clear()
    for t in qb.torrents:
        t["tags"] = ""
    clock.advance(601.0)
    mgr.process_due_jobs()
    assert not r4_file.exists()
    assert store.get_job(job.job_id) is None


def test_upgrade_latest_by_dest_dedup_tv_two_dir_tail_and_inode_cache(tmp_path: Path) -> None:
    """
    回归 4a：洗版同 dest 两条 status=True 不报歧义（自动选最新 id）；
    不同剧集的 Season 01/S01E01.mkv 不串匹配；TorrentIndex 按设备缓存 (dev, ino) 避免重复 lstat。
    """
    dl_dir = tmp_path / "downloads"
    media_movie = tmp_path / "media" / "UpgradeFilm (2020)"
    show_a = tmp_path / "media" / "ShowA" / "Season 01"
    show_b = tmp_path / "media" / "ShowB" / "Season 01"
    for d in (dl_dir, media_movie, show_a, show_b):
        d.mkdir(parents=True)

    # 洗版场景：同一 dest 有旧记录 id_old 与新记录 id_new（均为 status=True）
    old_src = dl_dir / "UpgradeFilm_old.mkv"
    new_src = dl_dir / "UpgradeFilm_new.mkv"
    new_src.write_bytes(b"N" * 2048)
    dest_movie = media_movie / "UpgradeFilm.mkv"
    (media_movie / "keep.strm").write_text("http://example/u", encoding="utf-8")

    st_new = os.lstat(new_src)
    id_old = insert_transfer_row(
        src=str(old_src), dest=str(dest_movie), dest_storage="local", title="UpgradeFilm", year="2020",
        media_source="themoviedb", media_id="30001", date="2025-01-01 00:00:00",
        dest_fileitem={"size": 2048, "fileid": f"{st_new.st_dev}:1"},
    )
    id_new = insert_transfer_row(
        src=str(new_src), dest=str(dest_movie), dest_storage="local", title="UpgradeFilm", year="2020",
        media_source="themoviedb", media_id="30001", date="2025-02-01 00:00:00",
        src_fileitem={"size": st_new.st_size, "fileid": f"{st_new.st_dev}:{st_new.st_ino}"},
        dest_fileitem={"size": 2048, "fileid": f"{st_new.st_dev}:2"},
    )

    # 两部不同剧集均有 Season 01/S01E01.mkv，确保不会因只比对 Season 01 而误删 ShowB
    src_b = dl_dir / "ShowB_S01E01.mkv"
    src_b.write_bytes(b"B" * 2048)
    (show_a / "keep.strm").write_text("x", encoding="utf-8")
    (show_b / "keep.strm").write_text("x", encoding="utf-8")
    insert_transfer_row(
        src=str(src_b), dest=str(show_b / "S01E01.mkv"), dest_storage="local", type="电视剧",
        title="ShowB", year="2021", media_source="themoviedb", media_id="40002", seasons="S01", episodes="E01",
    )

    helper = FakeDownloaderHelper({})
    clock = FakeClock()
    mgr, store, _ = _make_cleanup(tmp_path, dl_helper=helper, remove_torrents_fn=lambda **kw: True, clock=clock)

    # 1. 洗版删片不报歧义，精准清理最新 id_new 与 new_src
    ev_up = IntegrationEvent(
        event_id="ev-up", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="UpgradeFilm", year=2020, guids=["tmdb://30001"]),
        deleted_parts=[IntegrationEventPart(path=str(dest_movie), kind="local", size=2048)],
    )
    for j in mgr.build_plex_delete_jobs("id:s1", ev_up):
        store.put_job(j)
    mgr.process_due_jobs()
    assert not new_src.exists()
    assert fetch_transfer_by_id(id_new) is None
    assert fetch_transfer_by_id(id_old) is not None
    assert not any("无法确定" in a.reason for a in store.list_attention())

    # 2. ShowA 的 Season 01/S01E01.mkv 删除绝不误匹配 ShowB/Season 01/S01E01.mkv
    ev_tv = IntegrationEvent(
        event_id="ev-tv-a", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="episode", show_title="ShowB", season=1, episode=1, guids=["tmdb://40002"]),
        deleted_parts=[IntegrationEventPart(path=str(show_a / "S01E01.mkv"), kind="local", size=2048)],
    )
    for j in mgr.build_plex_delete_jobs("id:s1", ev_tv):
        store.put_job(j)
    mgr.process_due_jobs()
    assert src_b.exists(), "剧集必须比对末两级目录 ShowA/Season 01，绝不可误删 ShowB"

    # 3. TorrentIndex (dev, ino) 惰性缓存：连续查询硬链接只构建一次索引（不再重复 lstat）
    hl_dir = dl_dir / "pack_cache"
    hl_dir.mkdir()
    f1 = hl_dir / "ep1.mkv"
    f1.write_bytes(b"C" * 1024)
    st1 = os.lstat(f1)
    qb = FakeDownloaderClient(
        torrents=[{"hash": "c1", "name": "pack_cache", "size": 1024, "save_path": str(dl_dir), "content_path": str(hl_dir), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"c1": [{"id": 0, "name": "pack_cache/ep1.mkv", "size": 1024, "priority": 1}]},
    )
    idx = DownloaderClient(helper_factory=lambda: FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)})).inspect_all()
    lstat_calls = [0]
    orig_lstat = os.lstat

    def _spy_lstat(p):
        lstat_calls[0] += 1
        return orig_lstat(p)

    with patch("os.lstat", side_effect=_spy_lstat):
        m1 = idx.find_hardlink_matches(file_size=1024, file_dev=st1.st_dev, file_ino=st1.st_ino)
        first_count = lstat_calls[0]
        m2 = idx.find_hardlink_matches(file_size=1024, file_dev=st1.st_dev, file_ino=st1.st_ino)
        second_count = lstat_calls[0]
    assert len(m1) == 1 and len(m2) == 1
    assert first_count >= 1 and second_count == first_count, "第二次查询应命中内存 inode 索引，零额外 lstat"


def test_protected_tag_defers_and_never_connected_offline_downloader_prompts(tmp_path: Path) -> None:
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

    mgr.process_due_jobs()
    assert src.exists()
    assert any(a.category == "protected_tag" for a in mgr.get_status().attention_items)

    # 去掉保护标签后，因 NeverDL 从未连上记录目录根 -> 暂缓删源并明确提示「从未连接成功」
    qb.torrents[0]["tags"] = ""
    clock.advance(601.0)
    mgr.process_due_jobs()
    assert src.exists(), "存在从未连接记录根目录的离线下载器时应暂缓删源"
    assert any("从未连接成功" in a.reason for a in mgr.get_status().attention_items)

    # 当 NeverDL 记录了无关根目录（或上线）后 -> 在线侧立刻放行清理并挂延迟辅种待办
    store.record_downloader_roots("NeverDL", [str(tmp_path / "other_unrelated_disk")])
    clock.advance(601.0)
    mgr.process_due_jobs()
    assert not src.exists()


def test_plex_delete_offline_shared_root_defers_subtitle_history_and_301_ep_long_show(tmp_path: Path) -> None:
    """
    回归：
    1. 源文件落在离线下载器已知根目录内时，Plex 删片暂缓删源，防止误伤离线 H&R 辅种；
    2. 删掉媒体库随同外挂字幕时，一并清理字幕的本地整理记录；
    3. 301 集长剧删第 1 集（最老主键）不被 200 条上限截断，精准匹配并清理。
    """
    shared_root = tmp_path / "downloads" / "shared"
    dl_movie = shared_root / "SharedFilm"
    media_movie = tmp_path / "media" / "SharedFilm (2022)"
    for d in (dl_movie, media_movie):
        d.mkdir(parents=True)
    src_movie = dl_movie / "SharedFilm.mkv"
    src_sub = dl_movie / "SharedFilm.chs.srt"
    dest_movie = media_movie / "SharedFilm.mkv"
    dest_sub = media_movie / "SharedFilm.chs.srt"
    src_movie.write_bytes(b"M" * 4096)
    src_sub.write_bytes(b"1\n00:00:01,000 --> 00:00:02,000\nhi\n")
    dest_sub.write_bytes(b"1\n00:00:01,000 --> 00:00:02,000\nhi\n")
    # 模拟媒体文件已被 Plex 删除，外挂字幕仍留媒体目录等待随同清理

    st = os.lstat(src_movie)
    hid_vid = insert_transfer_row(
        src=str(src_movie), dest=str(dest_movie), dest_storage="local", title="SharedFilm", year="2022",
        media_source="themoviedb", media_id="91001",
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="QB1", download_hash="sh11",
    )
    hid_sub = insert_transfer_row(
        src=str(src_sub), dest=str(dest_sub), dest_storage="local", title="SharedFilm", year="2022",
        media_source="themoviedb", media_id="91001",
        downloader="QB1", download_hash="sh11",
    )

    qb_on = FakeDownloaderClient(
        torrents=[{"hash": "sh11", "name": "SharedFilm", "size": 4096, "save_path": str(shared_root), "content_path": str(dl_movie), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"sh11": [
            {"id": 0, "name": "SharedFilm/SharedFilm.mkv", "size": 4096, "priority": 1},
            {"id": 1, "name": "SharedFilm/SharedFilm.chs.srt", "size": 34, "priority": 1},
        ]},
        online=True,
    )
    qb_off = FakeDownloaderClient(torrents=[], files_by_hash={}, online=False)
    helper = FakeDownloaderHelper({"QB1": ("qbittorrent", qb_on, True), "QB_Off": ("qbittorrent", qb_off, True)})
    clock = FakeClock()
    mgr, store, _ = _make_cleanup(tmp_path, dl_helper=helper, remove_torrents_fn=lambda **kw: qb_on.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]), clock=clock)
    # QB_Off 曾记录共用同一目录根 shared_root
    store.record_downloader_roots("QB_Off", [str(shared_root)])

    ev = IntegrationEvent(
        event_id="ev-shared", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="movie", title="SharedFilm", year=2022, guids=["tmdb://91001"]),
        deleted_parts=[IntegrationEventPart(path=str(dest_movie), kind="local", size=4096)],
    )
    for j in mgr.build_plex_delete_jobs("id:s1", ev):
        store.put_job(j)

    # 1. QB_Off 离线且与 src_movie 共用目录根 -> 暂缓删源不误伤
    mgr.process_due_jobs()
    assert src_movie.exists() and qb_on.removed_hashes == []
    assert fetch_transfer_by_id(hid_vid) is not None and fetch_transfer_by_id(hid_sub) is not None

    # 2. QB_Off 上线后 -> 正常删视频、随同字幕文件，并同时删掉视频与外挂字幕两条整理记录！
    qb_off.online = True
    clock.advance(601.0)
    mgr.process_due_jobs()
    assert not src_movie.exists() and not dest_sub.exists()
    assert fetch_transfer_by_id(hid_vid) is None
    assert fetch_transfer_by_id(hid_sub) is None

    # 3. 301 集长剧删第 1 集（id 最小），不被 200 条截断
    long_dl = tmp_path / "downloads" / "LongShow"
    long_media = tmp_path / "media" / "LongShow" / "Season 01"
    long_dl.mkdir(parents=True)
    long_media.mkdir(parents=True)
    (long_media / "keep.strm").write_text("x", encoding="utf-8")
    ep1_src = long_dl / "LongShow.S01E01.mkv"
    ep1_src.write_bytes(b"L" * 2048)
    ep1_dest = long_media / "LongShow.S01E01.mkv"
    st1 = os.lstat(ep1_src)
    hid_ep1 = insert_transfer_row(
        src=str(ep1_src), dest=str(ep1_dest), dest_storage="local", type="电视剧",
        title="LongShow", year="2015", media_source="themoviedb", media_id="30100",
        seasons="S01", episodes="E01",
        src_fileitem={"size": st1.st_size, "fileid": f"{st1.st_dev}:{st1.st_ino}"},
    )
    for ep_no in range(2, 302):
        insert_transfer_row(
            src=str(long_dl / f"LongShow.S01E{ep_no:03d}.mkv"),
            dest=str(long_media / f"LongShow.S01E{ep_no:03d}.mkv"),
            dest_storage="local", type="电视剧", title="LongShow", year="2015",
            media_source="themoviedb", media_id="30100", seasons="S01", episodes=f"E{ep_no:03d}",
        )
    ev_ep1 = IntegrationEvent(
        event_id="ev-ep1-301", type="media.deleted", time=int(clock.now),
        item=IntegrationEventItem(type="episode", show_title="LongShow", year=2015, season=1, episode=1, guids=["tmdb://30100"]),
        deleted_parts=[IntegrationEventPart(path=str(ep1_dest), kind="local", size=2048)],
    )
    for j in mgr.build_plex_delete_jobs("id:s1", ev_ep1):
        store.put_job(j)
    mgr.process_due_jobs()
    assert not ep1_src.exists()
    assert fetch_transfer_by_id(hid_ep1) is None


def test_history_source_and_deferred_xseed_offline_root_protection(tmp_path: Path) -> None:
    """
    Carbon §3 P0 回归：
    1. _run_history_source 对 safe_vfiles 检查 offline_root_conflicts，离线下载器共用目录根或从未连上时不误删；
    2. _run_deferred_xseed 部分离线（online 且 still_off 非空）时将落在 still_off 根目录内（或从未连上）的路径
       纳入 blocked_paths，保护仍离线下载器的 H&R 文件，全部恢复后再完成收尾。
    """
    dl_root = tmp_path / "downloads"
    dir_orig = dl_root / "orig" / "Arrival"
    dir_shared = dl_root / "shared_off" / "Arrival"
    dir_free = dl_root / "free_online" / "Arrival_HL"
    for d in (dir_orig, dir_shared, dir_free):
        d.mkdir(parents=True)
    (dl_root / "orig" / "keep.txt").write_text("ok", encoding="utf-8")

    src_gone = dir_orig / "Arrival.mkv"
    shared_file = dir_shared / "Arrival.mkv"
    shared_file.write_bytes(b"A" * 4096)
    free_file = dir_free / "Arrival.Free.mkv"
    os.link(shared_file, free_file)

    qb_on = FakeDownloaderClient(
        torrents=[
            {"hash": "arr_shared", "name": "Arrival.2016", "size": 4096, "save_path": str(dl_root / "shared_off"), "content_path": str(dir_shared), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "arr_free", "name": "Arrival.Free", "size": 4096, "save_path": str(dl_root / "free_online"), "content_path": str(dir_free), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "arr_shared": [{"id": 0, "name": "Arrival/Arrival.mkv", "size": 4096, "priority": 1}],
            "arr_free": [{"id": 0, "name": "Arrival_HL/Arrival.Free.mkv", "size": 4096, "priority": 1}],
        },
        online=True,
    )
    qb_off = FakeDownloaderClient(
        torrents=[
            {"hash": "arr_off_hr", "name": "Arrival.HR", "size": 4096, "save_path": str(dl_root / "shared_off"), "content_path": str(dir_shared), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": "H&R"},
        ],
        files_by_hash={"arr_off_hr": [{"id": 0, "name": "Arrival/Arrival.mkv", "size": 4096, "priority": 1}]},
        online=False,
    )
    helper = FakeDownloaderHelper({
        "QB_On": ("qbittorrent", qb_on, True),
        "QB_Off": ("qbittorrent", qb_off, True),
    })

    def _remove(*, hashs: str, delete_file: bool, downloader: str) -> bool:
        cli = qb_on if downloader == "QB_On" else qb_off
        return cli.delete_torrents(delete_file=delete_file, ids=hashs)

    clock = FakeClock()
    mgr, store, _ = _make_cleanup(tmp_path, dl_helper=helper, remove_torrents_fn=_remove, clock=clock)
    store.record_downloader_roots("QB_Off", [str(dl_root / "shared_off")])

    mgr.record_download_deleted({
        "hash": "orig_arr_hash",
        "torrents": [{"hash": "orig_arr_hash", "downloader": "QB_On", "title": "Arrival.2016", "size": 4096, "save_path": str(dl_root / "orig"), "content_path": str(dir_orig)}],
    })
    job = mgr.enqueue_history_source_deleted({
        "history_id": 701, "title": "Arrival", "year": "2016", "type": "电影",
        "src": str(src_gone), "src_storage": "local", "source_status": "deleted",
        "src_fileitem": {"size": 4096}, "downloader": "QB_On", "download_hash": "orig_arr_hash",
    })
    assert job is not None

    # 1. QB_Off 离线且共用 shared_off 根目录 -> shared_file 绝不删，arr_shared 暂缓，独立 free_file 可安全清
    mgr.process_due_jobs()
    assert shared_file.exists(), "_run_history_source 必须保护落在离线下载器目录根内的 safe_vfiles"
    assert ("arr_shared", False) not in qb_on.removed_hashes
    assert not free_file.exists() and ("arr_free", False) in qb_on.removed_hashes
    assert store.get_job(job.job_id) is not None

    # 2. _run_deferred_xseed 部分离线场景：DL_A 恢复上线（与仍离线的 DL_B 共用 shared_off），DL_C 从未记录根目录
    dir_part = dl_root / "part_shared" / "PartFilm"
    dir_part.mkdir(parents=True)
    part_file = dir_part / "PartFilm.mkv"
    part_file.write_bytes(b"P" * 4096)
    st_p = os.lstat(part_file)

    dl_a = FakeDownloaderClient(
        torrents=[{"hash": "pa1", "name": "PartFilm", "size": 4096, "save_path": str(dl_root / "part_shared"), "content_path": str(dir_part), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"pa1": [{"id": 0, "name": "PartFilm/PartFilm.mkv", "size": 4096, "priority": 1}]},
        online=True,
    )
    dl_b = FakeDownloaderClient(
        torrents=[{"hash": "pb1", "name": "PartFilm.HR", "size": 4096, "save_path": str(dl_root / "part_shared"), "content_path": str(dir_part), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": "H&R"}],
        files_by_hash={"pb1": [{"id": 0, "name": "PartFilm/PartFilm.mkv", "size": 4096, "priority": 1}]},
        online=False,
    )
    helper2 = FakeDownloaderHelper({
        "DL_A": ("qbittorrent", dl_a, True),
        "DL_B": ("qbittorrent", dl_b, True),
    })

    def _remove2(*, hashs: str, delete_file: bool, downloader: str) -> bool:
        cli = dl_a if downloader == "DL_A" else dl_b
        return cli.delete_torrents(delete_file=delete_file, ids=hashs)

    mgr2, store2, _ = _make_cleanup(tmp_path, dl_helper=helper2, remove_torrents_fn=_remove2, clock=clock)
    store2.record_downloader_roots("DL_B", [str(dl_root / "part_shared")])
    from app.plugins.cirvel.schemas import PendingJob

    parent = PendingJob(job_id="p_part", kind="plex_delete", title="PartFilm", created_at=clock.now)
    mgr2.enqueue_deferred_cross_seed(
        parent=parent,
        offline_dls=["DL_A", "DL_B"],
        src_path=str(part_file),
        stat_info=(st_p.st_dev, st_p.st_ino, st_p.st_size),
        anchor=("PartFilm", 4096, "PartFilm/PartFilm.mkv"),
        h_hash="pa1",
    )
    clock.advance(601.0)
    mgr2.process_due_jobs()
    # DL_A 已移种，但 part_file 落在仍离线的 DL_B 目录根内 -> 纳入 blocked_paths，文件完好保住 DL_B 的 H&R！
    assert ("pa1", False) in dl_a.removed_hashes
    assert part_file.exists(), "部分离线时落在 still_off 根目录内的文件绝不可提前删除"
    xjob = store2.get_job("xseed:p_part")
    assert xjob is not None and xjob.payload["offline_downloaders"] == ["DL_B"]

    # DL_B 上线且去掉 H&R 后 -> 彻底移除 DL_B 种子与 part_file
    dl_b.online = True
    dl_b.torrents[0]["tags"] = ""
    clock.advance(601.0)
    mgr2.process_due_jobs()
    assert ("pb1", False) in dl_b.removed_hashes
    assert not part_file.exists()
    assert store2.get_job("xseed:p_part") is None

    # 3. still_off 含从未记录目录根的下载器 -> 同样暂缓删源
    dir_nv = dl_root / "never_seen_case" / "NVFilm"
    dir_nv.mkdir(parents=True)
    nv_file = dir_nv / "NVFilm.mkv"
    nv_file.write_bytes(b"N" * 4096)
    st_nv = os.lstat(nv_file)
    dl_on3 = FakeDownloaderClient(
        torrents=[{"hash": "nv1", "name": "NVFilm", "size": 4096, "save_path": str(dl_root / "never_seen_case"), "content_path": str(dir_nv), "completion_on": 1700000000, "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"nv1": [{"id": 0, "name": "NVFilm/NVFilm.mkv", "size": 4096, "priority": 1}]},
        online=True,
    )
    dl_nv_off = FakeDownloaderClient(torrents=[], files_by_hash={}, online=False)
    helper3 = FakeDownloaderHelper({
        "DL_On3": ("qbittorrent", dl_on3, True),
        "DL_Never": ("qbittorrent", dl_nv_off, True),
    })
    mgr3, store3, _ = _make_cleanup(
        tmp_path, dl_helper=helper3,
        remove_torrents_fn=lambda **kw: dl_on3.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]),
        clock=clock,
    )
    mgr3.enqueue_deferred_cross_seed(
        parent=PendingJob(job_id="p_nv", kind="plex_delete", title="NVFilm", created_at=clock.now),
        offline_dls=["DL_On3", "DL_Never"],
        src_path=str(nv_file),
        stat_info=(st_nv.st_dev, st_nv.st_ino, st_nv.st_size),
        anchor=("NVFilm", 4096, "NVFilm/NVFilm.mkv"),
        h_hash="nv1",
    )
    clock.advance(601.0)
    mgr3.process_due_jobs()
    assert nv_file.exists(), "still_off 含从未记录目录根的离线下载器时必须暂缓删源"
    # DL_Never 恢复上线且没有该种子 -> 之前暂缓的 deferred_paths 最终安全清理不泄漏
    dl_nv_off.online = True
    clock.advance(601.0)
    mgr3.process_due_jobs()
    assert not nv_file.exists()
    assert store3.get_job("xseed:p_nv") is None
