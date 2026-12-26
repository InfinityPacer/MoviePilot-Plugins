"""
Cirvel 联动清理（1E）行为单测。

使用真实 SQLite TransferHistoryOper / DownloadHistoryOper 与真实临时文件系统验证：
四种认种方式（各正反）、整季包逐集删、换位主种、同名同字节数但文件不同、保护标签、下载中、
下载器连不上/查询错误标志/停用、掉盘、软链接、大小与修改时间不符、同名多条记录、只删 STRM、
执行到一半重启续做、重启期间重新下载/重新整理作废清单、以及历史页删源后的同目录辅种收尾。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import pytest

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.plugins.cirvel.downloader_bridge import DownloaderBridge
from app.plugins.cirvel.linked_cleanup import LinkedCleanupManager
from app.plugins.cirvel.schemas import IntegrationEvent, IntegrationEventItem, IntegrationEventPart
from app.schemas.file import FileItem
from app.schemas.system import DownloaderConf, ServiceInfo


@dataclass
class _FakeTrFile:
    id: int
    name: str
    size: int
    selected: bool = True
    completed: int = 0


class _FakeQbClient:
    def __init__(self) -> None:
        self.torrents: dict[str, dict[str, Any]] = {}
        self.files: dict[str, Optional[list[dict[str, Any]]]] = {}
        self.error_flag: bool = False
        self.deleted_calls: list[tuple[Optional[bool], Any]] = []

    def add_torrent(
        self,
        *,
        thash: str,
        name: str,
        save_path: str,
        files: list[dict[str, Any]],
        tags: str = "",
        state: str = "uploading",
        progress: float = 1.0,
        amount_left: int = 0,
        total_size: Optional[int] = None,
        seeding_time: int = 86400,
    ) -> None:
        total = total_size if total_size is not None else sum(int(f["size"]) for f in files)
        self.torrents[thash.lower()] = {
            "hash": thash.lower(),
            "name": name,
            "save_path": save_path,
            "content_path": f"{save_path.rstrip('/')}/{name}",
            "total_size": total,
            "size": sum(int(f["size"]) for f in files if int(f.get("priority", 1)) > 0),
            "tags": tags,
            "state": state,
            "progress": progress,
            "amount_left": amount_left,
            "seeding_time": seeding_time,
        }
        self.files[thash.lower()] = [dict(f) for f in files]

    def get_torrents(self, ids: Any = None, status: Any = None, tags: Any = None):
        if self.error_flag:
            return [], True
        items = list(self.torrents.values())
        if ids:
            wanted = {ids.lower()} if isinstance(ids, str) else {i.lower() for i in ids}
            items = [t for t in items if t["hash"] in wanted]
        return [dict(t) for t in items], False

    def get_files(self, tid: str):
        if self.error_flag:
            return None
        raw = self.files.get(tid.lower())
        return None if raw is None else [dict(f) for f in raw]

    def delete_torrents(self, delete_file: Optional[bool], ids: Any) -> bool:
        self.deleted_calls.append((delete_file, ids))
        targets = [ids.lower()] if isinstance(ids, str) else [i.lower() for i in ids]
        for tid in targets:
            self.torrents.pop(tid, None)
            self.files.pop(tid, None)
        return True


class _FakeTrClient:
    def __init__(self) -> None:
        self.torrents: dict[str, SimpleNamespace] = {}
        self.files: dict[str, Optional[list[_FakeTrFile]]] = {}
        self.error_flag: bool = False
        self.deleted_calls: list[tuple[Optional[bool], Any]] = []

    def add_torrent(
        self,
        *,
        thash: str,
        name: str,
        download_dir: str,
        files: list[_FakeTrFile],
        labels: Optional[list[str]] = None,
        status: str = "seeding",
        percent_done: float = 1.0,
        left_until_done: int = 0,
        total_size: Optional[int] = None,
        error: int = 0,
    ) -> None:
        total = total_size if total_size is not None else sum(f.size for f in files)
        self.torrents[thash.lower()] = SimpleNamespace(
            hashString=thash.lower(),
            name=name,
            download_dir=download_dir,
            total_size=total,
            labels=list(labels or []),
            status=status,
            percent_done=percent_done,
            left_until_done=left_until_done,
            error=error,
            seconds_seeding=86400,
        )
        self.files[thash.lower()] = list(files)

    def get_torrents(self, ids: Any = None, status: Any = None, tags: Any = None):
        if self.error_flag:
            return [], True
        items = list(self.torrents.values())
        if ids:
            wanted = {ids.lower()} if isinstance(ids, str) else {i.lower() for i in ids}
            items = [t for t in items if t.hashString in wanted]
        return items, False

    def get_files(self, tid: str):
        if self.error_flag:
            return None
        raw = self.files.get(tid.lower())
        return None if raw is None else list(raw)

    def delete_torrents(self, delete_file: Optional[bool], ids: Any) -> bool:
        self.deleted_calls.append((delete_file, ids))
        targets = [ids.lower()] if isinstance(ids, str) else [i.lower() for i in ids]
        for tid in targets:
            self.torrents.pop(tid, None)
            self.files.pop(tid, None)
        return True


class _FakeDownloaderHelper:
    def __init__(self) -> None:
        self._configs: dict[str, DownloaderConf] = {}
        self._services: dict[str, ServiceInfo] = {}

    def register(
        self,
        name: str,
        dl_type: str,
        client: Any,
        *,
        path_mapping: Optional[list[tuple[str, str]]] = None,
        enabled: bool = True,
        online: bool = True,
    ) -> None:
        conf = DownloaderConf(
            name=name,
            type=dl_type,
            enabled=enabled,
            path_mapping=list(path_mapping or []),
        )
        if enabled:
            self._configs[name] = conf
        else:
            self._configs.pop(name, None)
        if enabled and online and client is not None:
            self._services[name] = ServiceInfo(name=name, instance=client, module=None, type=dl_type, config=conf)
        else:
            self._services.pop(name, None)

    def get_configs(self, include_disabled: bool = False) -> dict[str, DownloaderConf]:
        return dict(self._configs)

    def get_services(self, type_filter: Optional[str] = None, name_filters: Optional[list[str]] = None) -> dict[str, ServiceInfo]:
        return dict(self._services)

    def get_service(self, name: Optional[str], type_filter: Optional[str] = None) -> Optional[ServiceInfo]:
        return self._services.get(name or "")


def _write_file(path: Path, content: bytes, *, mtime: Optional[float] = None) -> os.stat_result:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return os.lstat(path)


def _fileitem_dict(path: Path, *, storage: str = "local") -> dict[str, Any]:
    st = os.lstat(path)
    return FileItem(
        storage=storage,
        type="file",
        path=path.as_posix(),
        name=path.name,
        basename=path.stem,
        extension=path.suffix.lstrip("."),
        size=st.st_size,
        modify_time=st.st_mtime,
        modify_time_ns=st.st_mtime_ns,
        fileid=f"{st.st_dev}:{st.st_ino}",
    ).model_dump()


def _seed_history(
    *,
    src: Path,
    dest: Path,
    src_fileitem: Optional[dict[str, Any]] = None,
    dest_fileitem: Optional[dict[str, Any]] = None,
    src_storage: str = "local",
    dest_storage: str = "local",
    mode: str = "link",
    mtype: str = "电影",
    title: str = "The Matrix",
    year: str = "1999",
    seasons: Optional[str] = None,
    episodes: Optional[str] = None,
    downloader: Optional[str] = "qb",
    download_hash: Optional[str] = "hash-primary",
    status: bool = True,
    add_download_file: bool = True,
) -> int:
    h_oper = TransferHistoryOper()
    h_oper.add(
        src=src.as_posix(),
        src_storage=src_storage,
        src_fileitem=src_fileitem or (_fileitem_dict(src, storage=src_storage) if src.exists() else {}),
        dest=dest.as_posix(),
        dest_storage=dest_storage,
        dest_fileitem=dest_fileitem or (_fileitem_dict(dest, storage=dest_storage) if dest.exists() else {}),
        mode=mode,
        type=mtype,
        title=title,
        year=year,
        seasons=seasons,
        episodes=episodes,
        downloader=downloader,
        download_hash=download_hash,
        status=status,
    )
    rec = h_oper.get_by_src(src.as_posix(), src_storage)
    assert rec is not None
    if add_download_file:
        d_oper = DownloadHistoryOper()
        d_oper.add_files(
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
    return int(rec.id)


def _make_event(
    *,
    event_id: str,
    plex_path: str,
    size: Optional[int],
    item_type: str = "movie",
    title: str = "The Matrix",
    show_title: Optional[str] = None,
    season: Optional[int] = None,
    episode: Optional[int] = None,
    kind: str = "local",
    remaining_parts: Optional[list[IntegrationEventPart]] = None,
    cursor: int = 1,
) -> IntegrationEvent:
    return IntegrationEvent(
        cursor=cursor,
        event_id=event_id,
        type="media.deleted",
        time=1766700000,
        request_id=f"req-{event_id}",
        item=IntegrationEventItem(
            type=item_type,
            title=title,
            show_title=show_title,
            year=1999,
            season=season,
            episode=episode,
            library_id="1",
        ),
        deleted_parts=[IntegrationEventPart(path=plex_path, kind=kind, size=size)],
        remaining_parts=list(remaining_parts or []),
    )


def _make_manager(
    helper: _FakeDownloaderHelper,
    *,
    library_roots: list[str],
    store: Optional[dict[str, Any]] = None,
    protected_tags: Optional[list[str]] = None,
    clock_box: Optional[list[float]] = None,
    on_save_manifests: Optional[Any] = None,
) -> tuple[LinkedCleanupManager, dict[str, Any]]:
    data = store if store is not None else {}
    now_box = clock_box if clock_box is not None else [1000.0]

    def _save_m(p: list[dict[str, Any]]) -> None:
        data["manifests"] = p
        if on_save_manifests is not None:
            on_save_manifests(p)

    mgr = LinkedCleanupManager(
        downloader_bridge=DownloaderBridge(helper_factory=lambda: helper),  # type: ignore[arg-type]
        library_roots_provider=lambda: list(library_roots),
        save_manifests=_save_m,
        save_retries=lambda p: data.__setitem__("retries", p),
        save_processed_ids=lambda p: data.__setitem__("processed", p),
        save_download_deleted=lambda p: data.__setitem__("dd", p),
        save_state_log=lambda p: data.__setitem__("log", p),
        clock=lambda: now_box[0],
    )
    mgr.load_persisted(
        raw_manifests=data.get("manifests"),
        raw_retries=data.get("retries"),
        raw_processed_ids=data.get("processed"),
        raw_download_deleted=data.get("dd"),
        raw_state_log=data.get("log"),
    )
    mgr.configure(enabled=True, protected_tags=["H&R"] if protected_tags is None else protected_tags)
    return mgr, data


@pytest.fixture(autouse=True)
def _clean_db() -> None:
    TransferHistoryOper().truncate()
    DownloadHistoryOper().truncate_files()
    DownloadHistoryOper().truncate()


def test_rule1_same_path_positive_and_unrelated_negative(tmp_path: Path) -> None:
    """规则 1 正反：同路径主种与同目录辅种（经路径映射）均删除且 delete_file=False，无关种子不动。"""
    dl_root = tmp_path / "mp-downloads"
    lib_root = tmp_path / "mp-media" / "movies"
    lib_root.mkdir(parents=True)

    src = dl_root / "shared" / "The.Matrix.1999" / "The.Matrix.1999.mp4"
    other_src = dl_root / "other" / "Other.Movie.2020" / "Other.Movie.2020.mp4"
    _write_file(src, b"matrix-video-bytes", mtime=1700000000.0)
    _write_file(other_src, b"other-movie-bytes!!", mtime=1700000000.0)
    dest = lib_root / "The Matrix (1999)" / "The Matrix (1999).mp4"
    dest.parent.mkdir(parents=True)
    os.link(src, dest)
    hid = _seed_history(src=src, dest=dest, downloader="qb", download_hash="h-qb-main")
    dest.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(
        thash="h-qb-main",
        name="The.Matrix.1999",
        save_path="/downloads/shared",
        files=[{"id": 0, "name": "The.Matrix.1999/The.Matrix.1999.mp4", "size": len(b"matrix-video-bytes"), "priority": 1}],
    )
    qb.add_torrent(
        thash="h-qb-unrelated",
        name="Other.Movie.2020",
        save_path="/downloads/other",
        files=[{"id": 0, "name": "Other.Movie.2020/Other.Movie.2020.mp4", "size": len(b"other-movie-bytes!!"), "priority": 1}],
    )
    tr = _FakeTrClient()
    tr.add_torrent(
        thash="h-tr-same-dir",
        name="The.Matrix.1999.Cross",
        download_dir="/downloads/shared",
        files=[_FakeTrFile(id=0, name="The.Matrix.1999/The.Matrix.1999.mp4", size=len(b"matrix-video-bytes"))],
    )

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb, path_mapping=[(dl_root.as_posix(), "/downloads")])
    helper.register("tr", "transmission", tr, path_mapping=[(dl_root.as_posix(), "/downloads")])
    mgr, _ = _make_manager(helper, library_roots=[lib_root.as_posix()])

    ev = _make_event(
        event_id="ev-r1",
        plex_path="/plex-movies/The Matrix (1999)/The Matrix (1999).mp4",
        size=len(b"matrix-video-bytes"),
    )
    mgr.handle_events("id:srv1", [ev])

    assert not src.exists()
    assert other_src.exists()
    assert "h-qb-main" not in qb.torrents
    assert "h-qb-unrelated" in qb.torrents
    assert "h-tr-same-dir" not in tr.torrents
    assert qb.deleted_calls == [(False, "h-qb-main")]
    assert tr.deleted_calls == [(False, "h-tr-same-dir")]
    assert TransferHistoryOper().get(hid) is None
    assert all(r.state == 0 for r in DownloadHistoryOper().get_files_by_fullpath(src.as_posix()))
    assert len(mgr.get_status().recent_activities) == 1


def test_rule2_hardlink_positive_and_symlink_or_copy_negative(tmp_path: Path) -> None:
    """规则 2 正反：真实硬链接辅种一并清理，指向源文件的软链接和独立副本不按硬链接清理。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)

    src = dl_root / "qb" / "MovieA" / "MovieA.mp4"
    hardlink_copy = dl_root / "tr-hl" / "Renamed.Hardlink" / "hl.mp4"
    symlink_copy = dl_root / "tr-sym" / "Sym.Movie" / "sym.mp4"
    separate_copy = dl_root / "tr-sep" / "Different.Name" / "sep.mp4"

    payload = b"hardlink-test-video-data"
    _write_file(src, payload, mtime=1700000100.0)
    hardlink_copy.parent.mkdir(parents=True)
    os.link(src, hardlink_copy)
    symlink_copy.parent.mkdir(parents=True)
    os.symlink(src, symlink_copy)
    _write_file(separate_copy, payload, mtime=1700000200.0)

    dest = lib_root / "Movie A (2021)" / "Movie A (2021).mp4"
    dest.parent.mkdir(parents=True)
    os.link(src, dest)
    hid = _seed_history(src=src, dest=dest, downloader="qb", download_hash="h-main")
    dest.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(
        thash="h-main",
        name="MovieA",
        save_path=f"{dl_root.as_posix()}/qb",
        files=[{"id": 0, "name": "MovieA/MovieA.mp4", "size": len(payload), "priority": 1}],
    )
    tr = _FakeTrClient()
    tr.add_torrent(
        thash="h-hl",
        name="Renamed.Hardlink",
        download_dir=f"{dl_root.as_posix()}/tr-hl",
        files=[_FakeTrFile(id=0, name="Renamed.Hardlink/hl.mp4", size=len(payload))],
    )
    tr.add_torrent(
        thash="h-sym",
        name="Sym.Movie",
        download_dir=f"{dl_root.as_posix()}/tr-sym",
        files=[_FakeTrFile(id=0, name="Sym.Movie/sym.mp4", size=len(payload))],
    )
    tr.add_torrent(
        thash="h-sep",
        name="Different.Name",
        download_dir=f"{dl_root.as_posix()}/tr-sep",
        files=[_FakeTrFile(id=0, name="Different.Name/sep.mp4", size=len(payload))],
        total_size=len(payload) + 100,  # 总字节数不同，规则 4 也不命中
    )

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    mgr, _ = _make_manager(helper, library_roots=[lib_root.as_posix()])

    mgr.handle_events(
        "id:srv1",
        [_make_event(event_id="ev-r2", plex_path="/plex/Movie A (2021)/Movie A (2021).mp4", size=len(payload))],
    )

    assert not src.exists()
    assert not hardlink_copy.exists()
    assert symlink_copy.is_symlink()
    assert separate_copy.exists()
    assert "h-main" not in qb.torrents
    assert "h-hl" not in tr.torrents
    assert "h-sym" in tr.torrents
    assert "h-sep" in tr.torrents
    assert tr.deleted_calls == [(False, "h-hl")]
    assert TransferHistoryOper().get(hid) is None


def test_rule3_moved_primary_positive_and_negative(tmp_path: Path) -> None:
    """规则 3 正反：换过保存位置的主种唯一命中并清理；换下载器/改名/多文件匹配不删。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)

    # 正例：主种从 /dl/old 换到了 /dl/moved，原 src 已不在，新位置保留原大小与修改时间
    old_src = dl_root / "old" / "Interstellar.2014" / "Interstellar.2014.mp4"
    moved_src = dl_root / "moved" / "Interstellar.2014" / "Interstellar.2014.mp4"
    payload = b"interstellar-moved-bytes"
    _write_file(old_src, payload, mtime=1700000300.0)
    src_item = _fileitem_dict(old_src)
    dest = lib_root / "Interstellar (2014)" / "Interstellar (2014).mp4"
    _write_file(dest, payload, mtime=1700000300.0)
    hid = _seed_history(src=old_src, dest=dest, src_fileitem=src_item, downloader="qb", download_hash="h-moved")
    dest.unlink()
    moved_src.parent.mkdir(parents=True)
    old_src.rename(moved_src)

    qb = _FakeQbClient()
    qb.add_torrent(
        thash="h-moved",
        name="Interstellar.2014",
        save_path=(dl_root / "moved").as_posix(),
        files=[{"id": 0, "name": "Interstellar.2014/Interstellar.2014.mp4", "size": len(payload), "priority": 1}],
    )
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper, library_roots=[lib_root.as_posix()])

    mgr.handle_events(
        "id:srv1",
        [_make_event(event_id="ev-r3-ok", plex_path="/plex/Interstellar (2014)/Interstellar (2014).mp4", size=len(payload))],
    )
    assert not moved_src.exists()
    assert "h-moved" not in qb.torrents
    assert qb.deleted_calls == [(False, "h-moved")]
    assert TransferHistoryOper().get(hid) is None

    # 反例 1：同一 hash 在另一台下载器里（下载器与记录不一致）-> 不认，不删
    old_src2 = dl_root / "old2" / "Dune.2021" / "Dune.2021.mp4"
    moved_src2 = dl_root / "moved2" / "Dune.2021" / "Dune.2021.mp4"
    _write_file(old_src2, payload, mtime=1700000400.0)
    src_item2 = _fileitem_dict(old_src2)
    dest2 = lib_root / "Dune (2021)" / "Dune (2021).mp4"
    _write_file(dest2, payload, mtime=1700000400.0)
    hid2 = _seed_history(src=old_src2, dest=dest2, src_fileitem=src_item2, downloader="qb", download_hash="h-wrong-dl")
    dest2.unlink()
    moved_src2.parent.mkdir(parents=True)
    old_src2.rename(moved_src2)

    tr = _FakeTrClient()
    tr.add_torrent(
        thash="h-wrong-dl",
        name="Dune.2021",
        download_dir=(dl_root / "moved2").as_posix(),
        files=[_FakeTrFile(id=0, name="Dune.2021/Dune.2021.mp4", size=len(payload))],
    )
    helper.register("tr", "transmission", tr)

    mgr.handle_events(
        "id:srv1",
        [_make_event(event_id="ev-r3-wrong-dl", plex_path="/plex/Dune (2021)/Dune (2021).mp4", size=len(payload))],
    )
    assert moved_src2.exists()
    assert "h-wrong-dl" in tr.torrents
    assert TransferHistoryOper().get(hid2) is not None

    # 反例 2：同下载器同 hash 但主种里有两个文件都匹配末尾路径与大小 -> 不删并告警
    old_src3 = dl_root / "a" / "b" / "ep.mp4"
    moved_src3_a = dl_root / "m3" / "b" / "ep.mp4"
    moved_src3_b = dl_root / "m3" / "a" / "b" / "ep.mp4"
    _write_file(old_src3, payload, mtime=1700000500.0)
    src_item3 = _fileitem_dict(old_src3)
    dest3 = lib_root / "DupMovie (2022)" / "DupMovie (2022).mp4"
    _write_file(dest3, payload, mtime=1700000500.0)
    hid3 = _seed_history(src=old_src3, dest=dest3, src_fileitem=src_item3, downloader="qb", download_hash="h-ambig")
    dest3.unlink()
    old_src3.unlink()
    _write_file(moved_src3_a, payload, mtime=1700000500.0)
    _write_file(moved_src3_b, payload, mtime=1700000500.0)

    qb.add_torrent(
        thash="h-ambig",
        name="AmbigPack",
        save_path=(dl_root / "m3").as_posix(),
        files=[
            {"id": 0, "name": "b/ep.mp4", "size": len(payload), "priority": 1},
            {"id": 1, "name": "a/b/ep.mp4", "size": len(payload), "priority": 1},
        ],
    )
    mgr.handle_events(
        "id:srv1",
        [_make_event(event_id="ev-r3-ambig", plex_path="/plex/DupMovie (2022)/DupMovie (2022).mp4", size=len(payload))],
    )
    assert moved_src3_a.exists() and moved_src3_b.exists()
    assert "h-ambig" in qb.torrents
    assert TransferHistoryOper().get(hid3) is not None


def test_rule4_same_name_size_positive_with_download_deleted_snapshot_and_different_files_negative(
    tmp_path: Path,
) -> None:
    """规则 4 正反：另存一份的辅种（含主种已删走 DownloadDeleted 快照）清理；同名同总字节数但内部文件不同的种子不动。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "tv"
    lib_root.mkdir(parents=True)

    e1_bytes = b"A" * 1000
    e2_bytes = b"B" * 2000

    # 主种（已被主程序移除，仅保留本地源文件与 DownloadDeleted 快照）
    src_e1 = dl_root / "qb" / "Sherlock.S01" / "E01.mp4"
    _write_file(src_e1, e1_bytes, mtime=1700001000.0)
    dest_e1 = lib_root / "Sherlock (2010)" / "Season 01" / "Sherlock - S01E01.mp4"
    _write_file(dest_e1, e1_bytes, mtime=1700001000.0)
    hid = _seed_history(
        src=src_e1,
        dest=dest_e1,
        mtype="电视剧",
        title="Sherlock",
        seasons="S01",
        episodes="E01",
        downloader="qb",
        download_hash="h-primary-gone",
    )
    dest_e1.unlink()

    # 另存一份的真辅种（TR，同名同总字节数 3000，文件相对路径与大小完全一致）
    tr_copy_e1 = dl_root / "tr-copy" / "Sherlock.S01" / "E01.mp4"
    tr_copy_e2 = dl_root / "tr-copy" / "Sherlock.S01" / "E02.mp4"
    _write_file(tr_copy_e1, e1_bytes, mtime=1700009999.0)  # 另存副本 mtime 可独立不同
    _write_file(tr_copy_e2, e2_bytes, mtime=1700009999.0)

    # 名称与总字节数完全相同（3000），但内部文件不同（E01 1500 + E02 1500）-> 绝对不删！
    fake_same_1 = dl_root / "tr-fake" / "Sherlock.S01" / "E01.mp4"
    fake_same_2 = dl_root / "tr-fake" / "Sherlock.S01" / "E02.mp4"
    _write_file(fake_same_1, b"X" * 1500)
    _write_file(fake_same_2, b"Y" * 1500)

    # 改过种子名但总字节数相同 -> 不删，列在需要处理中
    renamed_file = dl_root / "tr-renamed" / "Renamed.Pack" / "E01.mp4"
    _write_file(renamed_file, e1_bytes)

    qb = _FakeQbClient()  # 主种已不在 qb 中
    tr = _FakeTrClient()
    tr.add_torrent(
        thash="h-tr-copy",
        name="Sherlock.S01",
        download_dir=(dl_root / "tr-copy").as_posix(),
        files=[
            _FakeTrFile(id=0, name="Sherlock.S01/E01.mp4", size=1000),
            _FakeTrFile(id=1, name="Sherlock.S01/E02.mp4", size=2000),
        ],
        total_size=3000,
    )
    tr.add_torrent(
        thash="h-tr-diff-files",
        name="Sherlock.S01",
        download_dir=(dl_root / "tr-fake").as_posix(),
        files=[
            _FakeTrFile(id=0, name="Sherlock.S01/E01.mp4", size=1500),
            _FakeTrFile(id=1, name="Sherlock.S01/E02.mp4", size=1500),
        ],
        total_size=3000,
    )
    tr.add_torrent(
        thash="h-tr-renamed",
        name="Renamed.Pack",
        download_dir=(dl_root / "tr-renamed").as_posix(),
        files=[
            _FakeTrFile(id=0, name="Renamed.Pack/E01.mp4", size=1000),
            _FakeTrFile(id=1, name="Renamed.Pack/E02.mp4", size=2000),
        ],
        total_size=3000,
    )

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    mgr, _ = _make_manager(helper, library_roots=[lib_root.as_posix()])

    # 模拟主程序提前广播了 DownloadDeleted 快照
    mgr.record_download_deleted(
        {
            "hash": "h-primary-gone",
            "torrents": [
                {
                    "downloader": "qb",
                    "hash": "h-primary-gone",
                    "title": "Sherlock.S01",
                    "size": 3000,
                    "save_path": (dl_root / "qb").as_posix(),
                    "content_path": (dl_root / "qb" / "Sherlock.S01").as_posix(),
                }
            ],
        }
    )

    mgr.handle_events(
        "id:srv1",
        [
            _make_event(
                event_id="ev-r4",
                plex_path="/plex/tv/Sherlock (2010)/Season 01/Sherlock - S01E01.mp4",
                size=1000,
                item_type="episode",
                title="E01",
                show_title="Sherlock",
                season=1,
                episode=1,
            )
        ],
    )

    assert not src_e1.exists()
    assert not tr_copy_e1.exists()
    assert tr_copy_e2.exists()
    assert "h-tr-copy" in tr.torrents  # E02 还在，整季包辅种保留
    assert fake_same_1.exists() and fake_same_2.exists()
    assert "h-tr-diff-files" in tr.torrents
    assert renamed_file.exists() and "h-tr-renamed" in tr.torrents
    assert TransferHistoryOper().get(hid) is None
    assert any("Renamed.Pack" in a.title for a in mgr.get_status().attention_items)


def test_season_pack_episode_by_episode_keeps_torrents_until_last_episode(tmp_path: Path) -> None:
    """整季包逐集删：前两集删文件清记录但保留全部三个种子，最后一集删完才按 delete_file=False 全部移除。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "tv"
    lib_root.mkdir(parents=True)

    ep_data = [("E01", b"ep1-data-111"), ("E02", b"ep2-data-2222"), ("E03", b"ep3-data-33333")]
    hids: dict[str, int] = {}
    dests: dict[str, Path] = {}
    srcs_main: dict[str, Path] = {}
    srcs_copy: dict[str, Path] = {}

    for ep, data in ep_data:
        s_main = dl_root / "shared" / "Show.S01" / f"{ep}.mp4"
        s_copy = dl_root / "copy" / "Show.S01" / f"{ep}.mp4"
        d_path = lib_root / "Show (2024)" / "Season 01" / f"Show - S01{ep}.mp4"
        _write_file(s_main, data, mtime=1700002000.0)
        _write_file(s_copy, data, mtime=1700002100.0)
        d_path.parent.mkdir(parents=True, exist_ok=True)
        os.link(s_main, d_path)
        hids[ep] = _seed_history(
            src=s_main,
            dest=d_path,
            mtype="电视剧",
            title="Show",
            seasons="S01",
            episodes=ep,
            downloader="qb",
            download_hash="h-main",
        )
        srcs_main[ep], srcs_copy[ep], dests[ep] = s_main, s_copy, d_path

    qb = _FakeQbClient()
    qb_files = [{"id": i, "name": f"Show.S01/{ep}.mp4", "size": len(d), "priority": 1} for i, (ep, d) in enumerate(ep_data)]
    qb.add_torrent(thash="h-main", name="Show.S01", save_path=(dl_root / "shared").as_posix(), files=qb_files)

    tr = _FakeTrClient()
    tr_files = [_FakeTrFile(id=i, name=f"Show.S01/{ep}.mp4", size=len(d)) for i, (ep, d) in enumerate(ep_data)]
    tr.add_torrent(thash="h-same-dir", name="Show.S01.Same", download_dir=(dl_root / "shared").as_posix(), files=tr_files)
    tr.add_torrent(thash="h-sep-copy", name="Show.S01", download_dir=(dl_root / "copy").as_posix(), files=tr_files)

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    mgr, _ = _make_manager(helper, library_roots=[lib_root.as_posix()])

    # 第 1、2 集：源文件与另存副本删除、历史清理，但 3 颗种子全部保留
    for idx, (ep, data) in enumerate(ep_data[:2], start=1):
        dests[ep].unlink()
        mgr.handle_events(
            "id:srv1",
            [
                _make_event(
                    event_id=f"ev-s-{ep}",
                    cursor=idx,
                    plex_path=f"/plex/tv/Show (2024)/Season 01/Show - S01{ep}.mp4",
                    size=len(data),
                    item_type="episode",
                    title=ep,
                    show_title="Show",
                    season=1,
                    episode=idx,
                )
            ],
        )
        assert not srcs_main[ep].exists() and not srcs_copy[ep].exists()
        assert TransferHistoryOper().get(hids[ep]) is None
        assert "h-main" in qb.torrents
        assert "h-same-dir" in tr.torrents
        assert "h-sep-copy" in tr.torrents

    # 第 3 集：删完后 3 颗种子全部无剩余文件，全部以 delete_file=False 移除
    ep, data = ep_data[2]
    dests[ep].unlink()
    mgr.handle_events(
        "id:srv1",
        [
            _make_event(
                event_id="ev-s-E03",
                cursor=3,
                plex_path="/plex/tv/Show (2024)/Season 01/Show - S01E03.mp4",
                size=len(data),
                item_type="episode",
                title="E03",
                show_title="Show",
                season=1,
                episode=3,
            )
        ],
    )
    assert not srcs_main["E03"].exists() and not srcs_copy["E03"].exists()
    assert TransferHistoryOper().get(hids["E03"]) is None
    assert qb.torrents == {}
    assert tr.torrents == {}
    assert qb.deleted_calls == [(False, "h-main")]
    assert sorted(tr.deleted_calls) == [(False, "h-same-dir"), (False, "h-sep-copy")]


def test_blocks_protected_tag_downloading_downloader_error_disabled_and_recovers(tmp_path: Path) -> None:
    """保护标签、下载中、下载器错误标志、下载器停用均一样不删；下载器恢复后重试成功。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"guarded-movie-payload"

    def make_case(tag: str, dl_hash: str) -> tuple[Path, int, IntegrationEvent]:
        s = dl_root / tag / f"{tag}.mp4"
        d = lib_root / f"{tag} (2020)" / f"{tag} (2020).mp4"
        _write_file(s, payload, mtime=1700003000.0)
        _write_file(d, payload, mtime=1700003000.0)
        hid = _seed_history(src=s, dest=d, title=tag, downloader="qb", download_hash=dl_hash)
        d.unlink()
        ev = _make_event(event_id=f"ev-{tag}", plex_path=f"/plex/{tag} (2020)/{tag} (2020).mp4", size=len(payload))
        return s, hid, ev

    qb = _FakeQbClient()
    tr = _FakeTrClient()
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    clock_box = [2000.0]
    mgr, _ = _make_manager(helper, library_roots=[lib_root.as_posix()], clock_box=clock_box)

    # 1. 保护标签（辅种带 h&r，忽略大小写）：整单一样不删，并入每小时重查队列
    s_hr, hid_hr, ev_hr = make_case("HRMovie", "h-hr-main")
    qb.add_torrent(thash="h-hr-main", name="HRMovie", save_path=(dl_root / "HRMovie").as_posix(), files=[{"id": 0, "name": "HRMovie.mp4", "size": len(payload), "priority": 1}])
    tr.add_torrent(thash="h-hr-cross", name="HRMovie.Cross", download_dir=(dl_root / "HRMovie").as_posix(), files=[_FakeTrFile(id=0, name="HRMovie.mp4", size=len(payload))], labels=["h&r"])
    mgr.handle_events("id:srv1", [ev_hr])
    assert s_hr.exists() and "h-hr-main" in qb.torrents and "h-hr-cross" in tr.torrents and TransferHistoryOper().get(hid_hr) is not None
    assert any("保护标签" in a.reason for a in mgr.get_status().attention_items)
    hr_retry = next(r for r in mgr.get_status().pending_retries if r.retry_id == "plex:ev-HRMovie:0")
    assert hr_retry.retry_after == 2000.0 + 3600.0

    # 2. 下载中：一样不删，并入每小时重查队列
    s_dl, hid_dl, ev_dl = make_case("DLMovie", "h-dl-main")
    qb.add_torrent(thash="h-dl-main", name="DLMovie", save_path=(dl_root / "DLMovie").as_posix(), files=[{"id": 0, "name": "DLMovie.mp4", "size": len(payload), "priority": 1}], state="downloading", progress=0.5, amount_left=10)
    mgr.handle_events("id:srv1", [ev_dl])
    assert s_dl.exists() and "h-dl-main" in qb.torrents and TransferHistoryOper().get(hid_dl) is not None
    assert any("下载中" in a.reason for a in mgr.get_status().attention_items)
    dl_retry = next(r for r in mgr.get_status().pending_retries if r.retry_id == "plex:ev-DLMovie:0")
    assert dl_retry.retry_after == 2000.0 + 3600.0

    # 3. 另一台已启用下载器返回错误标志（绝不当成没有种子！）：一样不删并入短期重试，恢复后成功
    s_err, hid_err, ev_err = make_case("ErrMovie", "h-err-main")
    qb.add_torrent(thash="h-err-main", name="ErrMovie", save_path=(dl_root / "ErrMovie").as_posix(), files=[{"id": 0, "name": "ErrMovie.mp4", "size": len(payload), "priority": 1}])
    tr.error_flag = True
    mgr.handle_events("id:srv1", [ev_err])
    assert s_err.exists() and "h-err-main" in qb.torrents and TransferHistoryOper().get(hid_err) is not None
    err_retry = next(r for r in mgr.get_status().pending_retries if r.retry_id == "plex:ev-ErrMovie:0")
    assert err_retry.retry_after == 2000.0 + 15.0

    # 恢复 TR 并推进 60 秒：仅 ErrMovie 到期清理，HRMovie/DLMovie 尚未满 1 小时不重查
    tr.error_flag = False
    clock_box[0] += 60.0
    mgr.process_pending()
    assert not s_err.exists() and "h-err-main" not in qb.torrents and TransferHistoryOper().get(hid_err) is None
    assert s_hr.exists() and s_dl.exists()

    # 4. 整理记录对应的下载器已停用：一样不删，并入每小时重查队列
    s_dis, hid_dis, ev_dis = make_case("DisMovie", "h-dis-main")
    qb.add_torrent(thash="h-dis-main", name="DisMovie", save_path=(dl_root / "DisMovie").as_posix(), files=[{"id": 0, "name": "DisMovie.mp4", "size": len(payload), "priority": 1}])
    helper.register("qb", "qbittorrent", qb, enabled=False)
    mgr.handle_events("id:srv1", [ev_dis])
    assert s_dis.exists() and TransferHistoryOper().get(hid_dis) is not None
    assert any("已停用" in a.reason for a in mgr.get_status().attention_items)
    dis_retry = next(r for r in mgr.get_status().pending_retries if r.retry_id == "plex:ev-DisMovie:0")
    assert dis_retry.retry_after == clock_box[0] + 3600.0

    # 去掉保护标签、完成下载、重新启用 qb，满 1 小时后三项全部自动重查并清理完成
    tr.torrents["h-hr-cross"].labels = []
    qb.torrents["h-dl-main"].update({"state": "uploading", "progress": 1.0, "amount_left": 0})
    helper.register("qb", "qbittorrent", qb, enabled=True)
    clock_box[0] += 3600.0
    mgr.process_pending()
    assert not s_hr.exists() and not s_dl.exists() and not s_dis.exists()
    assert qb.torrents == {} and tr.torrents == {}
    assert TransferHistoryOper().get(hid_hr) is None
    assert TransferHistoryOper().get(hid_dl) is None
    assert TransferHistoryOper().get(hid_dis) is None
    assert mgr.get_status().pending_retries == []


def test_blocks_drop_mount_symlink_mismatch_multiple_records_and_strm_only(tmp_path: Path) -> None:
    """掉盘、软链接、大小/修改时间不符、同名多条记录与只删 STRM 版本均按规则精准拦住或处理。"""
    dl_root = tmp_path / "dl"
    lib_a = tmp_path / "media-a" / "movies"
    lib_b = tmp_path / "media-b" / "movies"
    lib_a.mkdir(parents=True)
    lib_b.mkdir(parents=True)
    payload = b"safety-boundary-bytes"

    qb = _FakeQbClient()
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper, library_roots=[lib_a.as_posix(), lib_b.as_posix()])

    # 1. 掉盘：下载目录整个消失（不可读）-> 不删且记为重试
    src_drop = dl_root / "missing-disk" / "Drop.mp4"
    dest_drop = lib_a / "Drop (2020)" / "Drop (2020).mp4"
    _write_file(src_drop, payload, mtime=1700004000.0)
    _write_file(dest_drop, payload, mtime=1700004000.0)
    hid_drop = _seed_history(src=src_drop, dest=dest_drop, title="Drop", downloader="qb", download_hash="h-drop")
    qb.add_torrent(thash="h-drop", name="Drop.mp4", save_path=(dl_root / "missing-disk").as_posix(), files=[{"id": 0, "name": "Drop.mp4", "size": len(payload), "priority": 1}])
    dest_drop.unlink()
    src_drop.unlink()
    src_drop.parent.rmdir()  # 模拟整个下载盘掉线
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-drop", plex_path="/plex/Drop (2020)/Drop (2020).mp4", size=len(payload))])
    assert "h-drop" in qb.torrents and TransferHistoryOper().get(hid_drop) is not None
    assert any(r.retry_id.startswith("plex:ev-drop") for r in mgr.get_status().pending_retries)

    # 2. 源文件本身是软链接 -> 不删并列给用户
    real_target = dl_root / "real" / "target.mp4"
    _write_file(real_target, payload, mtime=1700004100.0)
    src_sym = dl_root / "sym" / "SymSrc.mp4"
    src_sym.parent.mkdir(parents=True)
    os.symlink(real_target, src_sym)
    dest_sym = lib_a / "SymSrc (2020)" / "SymSrc (2020).mp4"
    _write_file(dest_sym, payload, mtime=1700004100.0)
    hid_sym = _seed_history(
        src=src_sym,
        dest=dest_sym,
        src_fileitem=_fileitem_dict(real_target),
        title="SymSrc",
        downloader=None,
        download_hash=None,
    )
    dest_sym.unlink()
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-sym", plex_path="/plex/SymSrc (2020)/SymSrc (2020).mp4", size=len(payload))])
    assert src_sym.is_symlink() and real_target.exists() and TransferHistoryOper().get(hid_sym) is not None
    assert any("软链接" in a.reason for a in mgr.get_status().attention_items)

    # 3. 大小不符 / 修改时间不符 -> 都不删
    src_sz = dl_root / "sz" / "SizeMismatch.mp4"
    dest_sz = lib_a / "SizeMismatch (2020)" / "SizeMismatch (2020).mp4"
    _write_file(src_sz, payload, mtime=1700004200.0)
    _write_file(dest_sz, payload, mtime=1700004200.0)
    hid_sz = _seed_history(src=src_sz, dest=dest_sz, title="SizeMismatch", downloader=None, download_hash=None)
    dest_sz.unlink()
    _write_file(src_sz, payload + b"!", mtime=1700004200.0)
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-sz", plex_path="/plex/SizeMismatch (2020)/SizeMismatch (2020).mp4", size=len(payload))])
    assert src_sz.exists() and TransferHistoryOper().get(hid_sz) is not None

    src_mt = dl_root / "mt" / "MtimeMismatch.mp4"
    dest_mt = lib_a / "MtimeMismatch (2020)" / "MtimeMismatch (2020).mp4"
    _write_file(src_mt, payload, mtime=1700004300.0)
    _write_file(dest_mt, payload, mtime=1700004300.0)
    hid_mt = _seed_history(src=src_mt, dest=dest_mt, title="MtimeMismatch", downloader=None, download_hash=None)
    dest_mt.unlink()
    os.utime(src_mt, (1700009999.0, 1700009999.0))
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-mt", plex_path="/plex/MtimeMismatch (2020)/MtimeMismatch (2020).mp4", size=len(payload))])
    assert src_mt.exists() and TransferHistoryOper().get(hid_mt) is not None

    # 4. 同名记录多条：两条目标均不在盘 -> 不处理并列给用户；另一库仍在盘时唯一命中 -> 正常处理
    src_d1 = dl_root / "dup1" / "Twin.mp4"
    src_d2 = dl_root / "dup2" / "Twin.mp4"
    dest_d1 = lib_a / "Twin (2020)" / "Twin (2020).mp4"
    dest_d2 = lib_b / "Twin (2020)" / "Twin (2020).mp4"
    _write_file(src_d1, payload, mtime=1700004400.0)
    _write_file(src_d2, payload, mtime=1700004400.0)
    _write_file(dest_d1, payload, mtime=1700004400.0)
    _write_file(dest_d2, payload, mtime=1700004400.0)
    hid_d1 = _seed_history(src=src_d1, dest=dest_d1, title="Twin", downloader=None, download_hash=None)
    hid_d2 = _seed_history(src=src_d2, dest=dest_d2, title="Twin", downloader=None, download_hash=None)
    dest_d1.unlink()
    dest_d2.unlink()
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-dup-both", plex_path="/plex/Twin (2020)/Twin (2020).mp4", size=len(payload))])
    assert src_d1.exists() and src_d2.exists()
    assert TransferHistoryOper().get(hid_d1) is not None and TransferHistoryOper().get(hid_d2) is not None
    assert any("2 条" in a.reason for a in mgr.get_status().attention_items)

    # 恢复 lib_b 的文件后再次收到删除事件：仅 lib_a 不在盘 -> 唯一命中并清理 lib_a
    _write_file(dest_d2, payload, mtime=1700004400.0)
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-dup-one", plex_path="/plex/Twin (2020)/Twin (2020).mp4", size=len(payload))])
    assert not src_d1.exists() and src_d2.exists()
    assert TransferHistoryOper().get(hid_d1) is None and TransferHistoryOper().get(hid_d2) is not None

    # 不可自动恢复的永久阻断（软链接、大小不符、修改时间不符、同名多条）均不得入重试队列
    permanent_ids = {"plex:ev-sym:0", "plex:ev-sz:0", "plex:ev-mt:0", "plex:ev-dup-both:0"}
    assert permanent_ids.isdisjoint({r.retry_id for r in mgr.get_status().pending_retries})

    # 5. 只删 STRM 版本（本地版本还在）：源文件、种子与记录全部不动
    src_strm = dl_root / "strm-case" / "Hybrid.mp4"
    dest_strm = lib_a / "Hybrid (2020)" / "Hybrid (2020).mp4"
    _write_file(src_strm, payload, mtime=1700004500.0)
    _write_file(dest_strm, payload, mtime=1700004500.0)
    hid_strm = _seed_history(src=src_strm, dest=dest_strm, title="Hybrid", downloader="qb", download_hash="h-strm")
    qb.add_torrent(thash="h-strm", name="Hybrid.mp4", save_path=(dl_root / "strm-case").as_posix(), files=[{"id": 0, "name": "Hybrid.mp4", "size": len(payload), "priority": 1}])
    ev_strm_only = _make_event(
        event_id="ev-strm-only",
        plex_path="/plex/strm/Hybrid (2020)/Hybrid (2020).strm",
        size=len(payload),
        kind="strm",
        remaining_parts=[IntegrationEventPart(path="/plex/local/Hybrid (2020)/Hybrid (2020).mp4", kind="local", size=len(payload))],
    )
    mgr.handle_events("id:srv1", [ev_strm_only])
    assert src_strm.exists() and dest_strm.exists() and "h-strm" in qb.torrents and TransferHistoryOper().get(hid_strm) is not None


def test_crash_resume_and_redownload_invalidates_manifest(tmp_path: Path) -> None:
    """执行到一半重启后照单接着做；重启期间已删文件重现或记录变化时整张清单作废。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"crash-resume-payload"

    # 场景 A：执行到一半（删完文件 1，尚未删文件 2、种子与记录）模拟重启 -> 新实例续做完成
    src1 = dl_root / "a" / "CrashMovie" / "CrashMovie.mp4"
    src2 = dl_root / "b" / "CrashMovie" / "CrashMovie.mp4"
    _write_file(src1, payload, mtime=1700005000.0)
    _write_file(src2, payload, mtime=1700005001.0)
    dest = lib_root / "CrashMovie (2023)" / "CrashMovie (2023).mp4"
    _write_file(dest, payload, mtime=1700005000.0)
    hid = _seed_history(src=src1, dest=dest, title="CrashMovie", downloader="qb", download_hash="h-c1")
    dest.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-c1", name="CrashMovie", save_path=(dl_root / "a").as_posix(), files=[{"id": 0, "name": "CrashMovie/CrashMovie.mp4", "size": len(payload), "priority": 1}])
    tr = _FakeTrClient()
    tr.add_torrent(thash="h-c2", name="CrashMovie", download_dir=(dl_root / "b").as_posix(), files=[_FakeTrFile(id=0, name="CrashMovie/CrashMovie.mp4", size=len(payload))])

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)

    store: dict[str, Any] = {}
    stop_after_one = {"n": 0}

    def save_and_crash(payload_list: list[dict[str, Any]]) -> None:
        if payload_list and sum(1 for f in payload_list[0]["files"] if f["done"]) == 1:
            stop_after_one["n"] += 1

    mgr1, _ = _make_manager(helper, library_roots=[lib_root.as_posix()], store=store, on_save_manifests=save_and_crash)
    mgr1.handle_events(
        "id:srv1",
        [_make_event(event_id="ev-crash", plex_path="/plex/CrashMovie (2023)/CrashMovie (2023).mp4", size=len(payload))],
        should_stop=lambda: stop_after_one["n"] >= 1,
    )
    assert not src1.exists()
    assert src2.exists()
    assert "h-c1" in qb.torrents and "h-c2" in tr.torrents
    assert TransferHistoryOper().get(hid) is not None
    assert len(store["manifests"]) == 1

    # 重启新实例并续做：继续删完 src2、移除两颗种子、删除整理记录
    mgr2, _ = _make_manager(helper, library_roots=[lib_root.as_posix()], store=store)
    mgr2.process_pending()
    assert not src2.exists()
    assert qb.torrents == {} and tr.torrents == {}
    assert TransferHistoryOper().get(hid) is None
    assert store["manifests"] == []

    # 场景 B：重启期间已划掉的文件重新出现（用户重新下载）-> 整张清单作废，不动剩余文件、种子与记录
    src_b1 = dl_root / "ba" / "Redown" / "Redown.mp4"
    src_b2 = dl_root / "bb" / "Redown" / "Redown.mp4"
    _write_file(src_b1, payload, mtime=1700006000.0)
    _write_file(src_b2, payload, mtime=1700006001.0)
    dest_b = lib_root / "Redown (2023)" / "Redown (2023).mp4"
    _write_file(dest_b, payload, mtime=1700006000.0)
    hid_b = _seed_history(src=src_b1, dest=dest_b, title="Redown", downloader="qb", download_hash="h-b1")
    dest_b.unlink()

    qb.add_torrent(thash="h-b1", name="Redown", save_path=(dl_root / "ba").as_posix(), files=[{"id": 0, "name": "Redown/Redown.mp4", "size": len(payload), "priority": 1}])
    tr.add_torrent(thash="h-b2", name="Redown", download_dir=(dl_root / "bb").as_posix(), files=[_FakeTrFile(id=0, name="Redown/Redown.mp4", size=len(payload))])

    store_b: dict[str, Any] = {}
    stop_b = {"n": 0}

    def save_and_crash_b(payload_list: list[dict[str, Any]]) -> None:
        if payload_list and sum(1 for f in payload_list[0]["files"] if f["done"]) == 1:
            stop_b["n"] += 1

    mgr_b1, _ = _make_manager(helper, library_roots=[lib_root.as_posix()], store=store_b, on_save_manifests=save_and_crash_b)
    mgr_b1.handle_events(
        "id:srv1",
        [_make_event(event_id="ev-redown", plex_path="/plex/Redown (2023)/Redown (2023).mp4", size=len(payload))],
        should_stop=lambda: stop_b["n"] >= 1,
    )
    assert not src_b1.exists() and src_b2.exists()

    # 重启期间用户把 src_b1 重新下回来了！
    _write_file(src_b1, payload, mtime=1700009999.0)
    mgr_b2, _ = _make_manager(helper, library_roots=[lib_root.as_posix()], store=store_b)
    mgr_b2.process_pending()
    assert src_b1.exists() and src_b2.exists()
    assert "h-b1" in qb.torrents and "h-b2" in tr.torrents
    assert TransferHistoryOper().get(hid_b) is not None
    assert store_b["manifests"] == []
    assert any("作废" in a.reason for a in mgr_b2.get_status().attention_items)


def test_history_deleted_cleans_same_dir_cross_seed_and_respects_protected_tags(tmp_path: Path) -> None:
    """MoviePilot 历史页删源文件成功后，只按同位置收尾辅种：全空移除、有剩余保留、带保护标签保留。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media"
    lib_root.mkdir()
    payload = b"history-del-bytes"

    # 模拟 MoviePilot 已删掉源文件 movie_src（媒体库文件刻意仍在磁盘上，验证不要求媒体库文件不在）
    movie_dir = dl_root / "shared" / "Matrix"
    movie_dir.mkdir(parents=True)
    movie_src = movie_dir / "Matrix.mp4"
    still_in_lib = lib_root / "Matrix (1999)" / "Matrix (1999).mp4"
    _write_file(still_in_lib, payload)

    # 整季包：E01 已删，E02 仍在盘
    season_dir = dl_root / "shared" / "SeasonPack"
    ep1_src = season_dir / "E01.mp4"
    ep2_src = season_dir / "E02.mp4"
    _write_file(ep2_src, payload)

    qb = _FakeQbClient()
    tr = _FakeTrClient()
    # 同位置辅种 1（无保护标签，单文件已空 -> 应移除）
    tr.add_torrent(thash="h-tr-free", name="Matrix", download_dir=(dl_root / "shared").as_posix(), files=[_FakeTrFile(id=0, name="Matrix/Matrix.mp4", size=len(payload))])
    # 同位置辅种 2（带保护标签 H&R -> 必须保留）
    tr.add_torrent(thash="h-tr-hr", name="Matrix.HR", download_dir=(dl_root / "shared").as_posix(), files=[_FakeTrFile(id=0, name="Matrix/Matrix.mp4", size=len(payload))], labels=["H&R"])
    # 同位置整季包辅种（E02 还在 -> 必须保留）
    qb.add_torrent(
        thash="h-qb-season",
        name="SeasonPack",
        save_path=(dl_root / "shared").as_posix(),
        files=[
            {"id": 0, "name": "SeasonPack/E01.mp4", "size": len(payload), "priority": 1},
            {"id": 1, "name": "SeasonPack/E02.mp4", "size": len(payload), "priority": 1},
        ],
    )

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    mgr, _ = _make_manager(helper, library_roots=[lib_root.as_posix()])

    # source_status != "deleted" 不处理
    assert mgr.enqueue_history_deleted({"history_id": 1, "src": movie_src.as_posix(), "src_storage": "local", "source_status": "not_requested"}) is False
    assert mgr.enqueue_history_deleted({"history_id": 2, "src": movie_src.as_posix(), "src_storage": "local", "source_status": "already_missing"}) is False

    # 电影源文件已删：移除 h-tr-free（delete_file=False），保留 h-tr-hr
    assert mgr.enqueue_history_deleted({"history_id": 10, "src": movie_src.as_posix(), "src_storage": "local", "source_status": "deleted"}) is True
    # 整季包第 1 集已删：E02 仍在，保留 h-qb-season
    assert mgr.enqueue_history_deleted({"history_id": 11, "src": ep1_src.as_posix(), "src_storage": "local", "source_status": "deleted"}) is True
    mgr.process_pending()

    assert "h-tr-free" not in tr.torrents
    assert tr.deleted_calls == [(False, "h-tr-free")]
    assert "h-tr-hr" in tr.torrents
    assert "h-qb-season" in qb.torrents
    assert still_in_lib.exists()

    # 整季包第 2 集也删掉 -> 现在 h-qb-season 无剩余选中文件，移除（delete_file=False）
    ep2_src.unlink()
    assert mgr.enqueue_history_deleted({"history_id": 12, "src": ep2_src.as_posix(), "src_storage": "local", "source_status": "deleted"}) is True
    mgr.process_pending()
    assert "h-qb-season" not in qb.torrents
    assert qb.deleted_calls == [(False, "h-qb-season")]


def test_failed_history_ignored_media_still_exists_and_cloud_source_kept(tmp_path: Path) -> None:
    """失败记录不认；媒体库文件仍在盘不删；网盘源文件不动且整理记录保留。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"extra-guards-payload"

    qb = _FakeQbClient()
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper, library_roots=[lib_root.as_posix()])

    # 1. 失败记录（status=False，例如拒绝覆盖）不认
    src_fail = dl_root / "fail" / "FailMovie.mp4"
    dest_fail = lib_root / "FailMovie (2020)" / "FailMovie (2020).mp4"
    _write_file(src_fail, payload, mtime=1700007000.0)
    _write_file(dest_fail, payload, mtime=1700007000.0)
    hid_fail = _seed_history(src=src_fail, dest=dest_fail, title="FailMovie", downloader=None, download_hash=None, status=False)
    dest_fail.unlink()
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-fail", plex_path="/plex/FailMovie (2020)/FailMovie (2020).mp4", size=len(payload))])
    assert src_fail.exists() and TransferHistoryOper().get(hid_fail) is not None

    # 2. 媒体库文件其实还在磁盘上 -> 不删
    src_still = dl_root / "still" / "StillHere.mp4"
    dest_still = lib_root / "StillHere (2020)" / "StillHere (2020).mp4"
    _write_file(src_still, payload, mtime=1700007100.0)
    _write_file(dest_still, payload, mtime=1700007100.0)
    hid_still = _seed_history(src=src_still, dest=dest_still, title="StillHere", downloader=None, download_hash=None)
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-still", plex_path="/plex/StillHere (2020)/StillHere (2020).mp4", size=len(payload))])
    assert src_still.exists() and dest_still.exists() and TransferHistoryOper().get(hid_still) is not None
    assert any("仍在磁盘上" in a.reason for a in mgr.get_status().attention_items)

    # 3. 源文件在网盘存储 -> 不删源文件且整理记录保留
    cloud_src = Path("/cloud/dl/CloudSrc.mp4")
    dest_cloud = lib_root / "CloudSrc (2020)" / "CloudSrc (2020).mp4"
    _write_file(dest_cloud, payload, mtime=1700007200.0)
    hid_cloud = _seed_history(
        src=cloud_src,
        dest=dest_cloud,
        src_storage="u115",
        src_fileitem={"storage": "u115", "path": cloud_src.as_posix(), "size": len(payload), "modify_time": 1700007200.0},
        title="CloudSrc",
        downloader=None,
        download_hash=None,
        add_download_file=False,
    )
    dest_cloud.unlink()
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-cloud", plex_path="/plex/CloudSrc (2020)/CloudSrc (2020).mp4", size=len(payload))])
    assert TransferHistoryOper().get(hid_cloud) is not None
    assert any("网盘存储" in a.reason for a in mgr.get_status().attention_items)


def test_resume_invalidates_when_history_mutated_and_blocks_when_tag_added_or_dev_changed(tmp_path: Path) -> None:
    """续做时同 ID 整理记录变化（重新整理）整单作废；新增保护标签或目录挂载变化时拒绝继续。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"resume-hardening-bytes"

    # 场景 1：重启期间记录同 ID 内容被改（重新整理更新了 date/download_hash）-> 清单作废
    src1 = dl_root / "m1" / "Retransfer.mp4"
    _write_file(src1, payload, mtime=1700008000.0)
    dest1 = lib_root / "Retransfer (2024)" / "Retransfer (2024).mp4"
    _write_file(dest1, payload, mtime=1700008000.0)
    hid1 = _seed_history(src=src1, dest=dest1, title="Retransfer", downloader="qb", download_hash="h-old")
    dest1.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-old", name="Retransfer.mp4", save_path=(dl_root / "m1").as_posix(), files=[{"id": 0, "name": "Retransfer.mp4", "size": len(payload), "priority": 1}])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)

    store: dict[str, Any] = {}
    mgr1, _ = _make_manager(helper, library_roots=[lib_root.as_posix()], store=store)
    # 先规划并持久化清单，但在删除前就停机（模拟清单落盘瞬间重启）
    mgr1.handle_events(
        "id:srv1",
        [_make_event(event_id="ev-rt", plex_path="/plex/Retransfer (2024)/Retransfer (2024).mp4", size=len(payload))],
        should_stop=lambda: bool(store.get("manifests")),
    )
    assert src1.exists() and len(store["manifests"]) == 1

    # 同 ID 整理记录的 download_hash 变更（模拟同源重新整理复用原记录 ID）
    TransferHistoryOper().update_download_hash(hid1, "h-new-retransfer")
    mgr2, _ = _make_manager(helper, library_roots=[lib_root.as_posix()], store=store)
    mgr2.process_pending()
    assert src1.exists() and "h-old" in qb.torrents and TransferHistoryOper().get(hid1) is not None
    assert store["manifests"] == []
    assert any("作废" in a.reason for a in mgr2.get_status().attention_items)

    # 场景 2：重启期间目录设备号变化（掉盘空挂载点）与新增保护标签均拦截续做
    src2 = dl_root / "m2" / "MidTag.mp4"
    _write_file(src2, payload, mtime=1700008100.0)
    dest2 = lib_root / "MidTag (2024)" / "MidTag (2024).mp4"
    _write_file(dest2, payload, mtime=1700008100.0)
    hid2 = _seed_history(src=src2, dest=dest2, title="MidTag", downloader="qb", download_hash="h-tag2")
    dest2.unlink()
    qb.add_torrent(thash="h-tag2", name="MidTag.mp4", save_path=(dl_root / "m2").as_posix(), files=[{"id": 0, "name": "MidTag.mp4", "size": len(payload), "priority": 1}])

    store2: dict[str, Any] = {}
    clock_box = [5000.0]
    mgr3, _ = _make_manager(helper, library_roots=[lib_root.as_posix()], store=store2, clock_box=clock_box)
    mgr3.handle_events(
        "id:srv1",
        [_make_event(event_id="ev-mt2", plex_path="/plex/MidTag (2024)/MidTag (2024).mp4", size=len(payload))],
        should_stop=lambda: bool(store2.get("manifests")),
    )
    assert len(store2["manifests"]) == 1

    # 模拟挂载设备号变化 -> 不删并保留清单重试
    orig_dev = store2["manifests"][0]["files"][0]["save_path_dev"]
    store2["manifests"][0]["files"][0]["save_path_dev"] = orig_dev + 99999
    mgr4, _ = _make_manager(helper, library_roots=[lib_root.as_posix()], store=store2, clock_box=clock_box)
    mgr4.process_pending()
    assert src2.exists() and "h-tag2" in qb.torrents and len(store2["manifests"]) == 1

    # 恢复设备号，但给种子打上保护标签 -> 同样暂停继续，不删文件与种子
    store2["manifests"][0]["files"][0]["save_path_dev"] = orig_dev
    qb.torrents["h-tag2"]["tags"] = "H&R"
    clock_box[0] += 120.0
    mgr5, _ = _make_manager(helper, library_roots=[lib_root.as_posix()], store=store2, clock_box=clock_box)
    mgr5.process_pending()
    assert src2.exists() and "h-tag2" in qb.torrents and TransferHistoryOper().get(hid2) is not None
    assert any("保护标签" in a.reason for a in mgr5.get_status().attention_items)


def test_companion_files_movie_season_shared_symlink_sample_and_empty_dir_rmdir(tmp_path: Path) -> None:
    """附带文件清理、共享附带保护、软链接附带不删、样片留种说明与空文件夹 rmdir（含 rTorrent 上一级边界）。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media"
    (lib_root / "movies").mkdir(parents=True)
    (lib_root / "tv").mkdir(parents=True)
    vid = b"movie-video-bytes-0123456789"

    qb = _FakeQbClient()
    tr = _FakeTrClient()
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    mgr, store = _make_manager(helper, library_roots=[(lib_root / "movies").as_posix(), (lib_root / "tv").as_posix()])

    # 1. 电影带 .nfo / .srt / .jpg：全部随清单删除，种子移除，空任务目录 rmdir 掉且保存目录本身保留
    save_m = dl_root / "qb-m"
    m_dir = save_m / "CompMovie"
    m_vid = m_dir / "CompMovie.mp4"
    m_nfo = m_dir / "CompMovie.nfo"
    m_srt = m_dir / "CompMovie.zh.srt"
    m_jpg = m_dir / "poster.jpg"
    _write_file(m_vid, vid, mtime=1700010000.0)
    _write_file(m_nfo, b"<movie/>")
    _write_file(m_srt, b"1\n00:00:00,000 --> 00:00:01,000\nhi\n")
    _write_file(m_jpg, b"\xff\xd8\xff\xd9")
    m_dest = lib_root / "movies" / "CompMovie (2024)" / "CompMovie (2024).mp4"
    _write_file(m_dest, vid, mtime=1700010000.0)
    hid_m = _seed_history(src=m_vid, dest=m_dest, title="CompMovie", downloader="qb", download_hash="h-comp-m")
    m_dest.unlink()

    qb.add_torrent(
        thash="h-comp-m",
        name="CompMovie",
        save_path=save_m.as_posix(),
        files=[
            {"id": 0, "name": "CompMovie/CompMovie.mp4", "size": len(vid), "priority": 1},
            {"id": 1, "name": "CompMovie/CompMovie.nfo", "size": m_nfo.stat().st_size, "priority": 1},
            {"id": 2, "name": "CompMovie/CompMovie.zh.srt", "size": m_srt.stat().st_size, "priority": 1},
            {"id": 3, "name": "CompMovie/poster.jpg", "size": m_jpg.stat().st_size, "priority": 1},
        ],
    )
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-comp-m", plex_path="/plex/CompMovie (2024)/CompMovie (2024).mp4", size=len(vid))])
    assert not m_vid.exists() and not m_nfo.exists() and not m_srt.exists() and not m_jpg.exists()
    assert not m_dir.exists() and save_m.exists()
    assert "h-comp-m" not in qb.torrents and TransferHistoryOper().get(hid_m) is None

    # 2. 种子带样片（sample.mp4）：样片也是视频，种子与 .nfo 都保留并说明原因；主片记录清掉
    save_s = dl_root / "qb-sample"
    s_dir = save_s / "SampleMovie"
    s_vid = s_dir / "SampleMovie.mp4"
    s_sample = s_dir / "Sample" / "sample.mp4"
    s_nfo = s_dir / "SampleMovie.nfo"
    _write_file(s_vid, vid, mtime=1700010100.0)
    _write_file(s_sample, b"sample-video")
    _write_file(s_nfo, b"<movie/>")
    s_dest = lib_root / "movies" / "SampleMovie (2024)" / "SampleMovie (2024).mp4"
    _write_file(s_dest, vid, mtime=1700010100.0)
    hid_s = _seed_history(src=s_vid, dest=s_dest, title="SampleMovie", downloader="qb", download_hash="h-sample")
    s_dest.unlink()
    qb.add_torrent(
        thash="h-sample",
        name="SampleMovie",
        save_path=save_s.as_posix(),
        files=[
            {"id": 0, "name": "SampleMovie/SampleMovie.mp4", "size": len(vid), "priority": 1},
            {"id": 1, "name": "SampleMovie/Sample/sample.mp4", "size": len(b"sample-video"), "priority": 1},
            {"id": 2, "name": "SampleMovie/SampleMovie.nfo", "size": s_nfo.stat().st_size, "priority": 1},
        ],
    )
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-sample", plex_path="/plex/SampleMovie (2024)/SampleMovie (2024).mp4", size=len(vid))])
    assert not s_vid.exists() and s_sample.exists() and s_nfo.exists() and "h-sample" in qb.torrents
    assert TransferHistoryOper().get(hid_s) is None
    assert any("sample.mp4" in a.reason for a in mgr.get_status().attention_items)

    # 3. 共享附带文件不被删（单季种与全剧种共用 tvshow.nfo）；软链接附带不删且保留种子
    save_sh = dl_root / "shared-comp"
    sh_dir = save_sh / "SharedShow"
    e1 = sh_dir / "S01E01.mp4"
    e2 = sh_dir / "S02E01.mp4"
    shared_nfo = sh_dir / "tvshow.nfo"
    _write_file(e1, vid, mtime=1700010200.0)
    _write_file(e2, vid + b"2", mtime=1700010200.0)
    _write_file(shared_nfo, b"<tvshow/>")
    e1_dest = lib_root / "tv" / "SharedShow (2024)" / "Season 01" / "SharedShow - S01E01.mp4"
    _write_file(e1_dest, vid, mtime=1700010200.0)
    _seed_history(src=e1, dest=e1_dest, mtype="电视剧", title="SharedShow", seasons="S01", episodes="E01", downloader="qb", download_hash="h-s1-only")
    e1_dest.unlink()
    qb.add_torrent(
        thash="h-s1-only",
        name="SharedShow.S01",
        save_path=save_sh.as_posix(),
        files=[
            {"id": 0, "name": "SharedShow/S01E01.mp4", "size": len(vid), "priority": 1},
            {"id": 1, "name": "SharedShow/tvshow.nfo", "size": shared_nfo.stat().st_size, "priority": 1},
        ],
    )
    tr.add_torrent(
        thash="h-all-seasons",
        name="SharedShow.Complete",
        download_dir=save_sh.as_posix(),
        files=[
            _FakeTrFile(id=0, name="SharedShow/S01E01.mp4", size=len(vid)),
            _FakeTrFile(id=1, name="SharedShow/S02E01.mp4", size=len(vid) + 1),
            _FakeTrFile(id=2, name="SharedShow/tvshow.nfo", size=shared_nfo.stat().st_size),
        ],
    )
    mgr.handle_events(
        "id:srv1",
        [_make_event(event_id="ev-shared-nfo", plex_path="/plex/SharedShow (2024)/Season 01/SharedShow - S01E01.mp4", size=len(vid), item_type="episode", show_title="SharedShow", season=1, episode=1)],
    )
    assert not e1.exists() and e2.exists() and shared_nfo.exists() and "h-all-seasons" in tr.torrents

    # 软链接附带文件不删
    save_sym = dl_root / "qb-symc"
    sym_dir = save_sym / "SymComp"
    sym_vid = sym_dir / "SymComp.mp4"
    real_nfo = dl_root / "outside.nfo"
    sym_nfo = sym_dir / "SymComp.nfo"
    _write_file(sym_vid, vid, mtime=1700010300.0)
    _write_file(real_nfo, b"<keep/>")
    os.symlink(real_nfo, sym_nfo)
    sym_dest = lib_root / "movies" / "SymComp (2024)" / "SymComp (2024).mp4"
    _write_file(sym_dest, vid, mtime=1700010300.0)
    _seed_history(src=sym_vid, dest=sym_dest, title="SymComp", downloader="qb", download_hash="h-symc")
    sym_dest.unlink()
    qb.add_torrent(
        thash="h-symc",
        name="SymComp",
        save_path=save_sym.as_posix(),
        files=[
            {"id": 0, "name": "SymComp/SymComp.mp4", "size": len(vid), "priority": 1},
            {"id": 1, "name": "SymComp/SymComp.nfo", "size": real_nfo.stat().st_size, "priority": 1},
        ],
    )
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-symc", plex_path="/plex/SymComp (2024)/SymComp (2024).mp4", size=len(vid))])
    assert not sym_vid.exists() and sym_nfo.is_symlink() and real_nfo.exists() and "h-symc" in qb.torrents
    assert any("附带文件是软链接" in a.reason for a in mgr.get_status().attention_items)

    # 4. rTorrent 多文件保存目录即任务目录：移除种子后按上一级为边界清掉空任务目录，不删上级目录，也不删非空目录
    rt_root = dl_root / "rt"
    rt_task = rt_root / "RtPack"
    rt_sub = rt_task / "Sub"
    rt_vid = rt_sub / "RtPack.mp4"
    _write_file(rt_vid, vid, mtime=1700010400.0)
    rt_dest = lib_root / "movies" / "RtPack (2024)" / "RtPack (2024).mp4"
    _write_file(rt_dest, vid, mtime=1700010400.0)
    _seed_history(src=rt_vid, dest=rt_dest, title="RtPack", downloader="rt", download_hash="h-rt")
    rt_dest.unlink()

    class _FakeRt:
        def __init__(self) -> None:
            self.torrents = {
                "h-rt": {
                    "hash": "h-rt",
                    "name": "RtPack",
                    "total_size": len(vid),
                    "save_path": rt_task.as_posix(),
                    "content_path": rt_task.as_posix(),
                    "tags": "",
                    "complete": 1,
                }
            }
            self.deleted_calls: list[tuple[bool, Any]] = []

        def get_torrents(self, ids: Any = None, status: Any = None, tags: Any = None):
            items = list(self.torrents.values())
            if ids:
                wanted = {ids.lower()} if isinstance(ids, str) else {i.lower() for i in ids}
                items = [t for t in items if t["hash"] in wanted]
            return items, False

        def get_files(self, tid: str):
            return [{"id": 0, "name": "Sub/RtPack.mp4", "size": len(vid), "priority": 1}] if tid in self.torrents else None

        def delete_torrents(self, delete_file: bool, ids: Any) -> bool:
            self.deleted_calls.append((delete_file, ids))
            self.torrents.pop(ids, None)
            return True

    rt = _FakeRt()
    helper.register("rt", "rtorrent", rt)
    mgr.handle_events("id:srv1", [_make_event(event_id="ev-rt", plex_path="/plex/RtPack (2024)/RtPack (2024).mp4", size=len(vid))])
    assert not rt_vid.exists() and not rt_sub.exists() and not rt_task.exists() and rt_root.exists()
    assert rt.deleted_calls == [(False, "h-rt")]


def test_history_deleted_cleans_companion_files_empty_dirs_and_hourly_retries_protected(tmp_path: Path) -> None:
    """历史页删源收尾同样清理附带文件与空文件夹，并保护被 H&R 辅种共用的附带文件，去标签满 1 小时后自动收尾。"""
    dl_root = tmp_path / "dl"
    save_dir = dl_root / "shared"
    task_dir = save_dir / "HistComp"
    src_vid = task_dir / "HistComp.mp4"
    comp_nfo = task_dir / "HistComp.nfo"
    _write_file(comp_nfo, b"<movie/>")  # 视频已由宿主删掉，仅剩附带文件 .nfo

    tr = _FakeTrClient()
    tr.add_torrent(
        thash="h-hist-hr",
        name="HistComp.HR",
        download_dir=save_dir.as_posix(),
        files=[
            _FakeTrFile(id=0, name="HistComp/HistComp.mp4", size=100),
            _FakeTrFile(id=1, name="HistComp/HistComp.nfo", size=comp_nfo.stat().st_size),
        ],
        labels=["H&R"],
    )
    qb = _FakeQbClient()
    qb.add_torrent(
        thash="h-hist-free",
        name="HistComp",
        save_path=save_dir.as_posix(),
        files=[
            {"id": 0, "name": "HistComp/HistComp.mp4", "size": 100, "priority": 1},
            {"id": 1, "name": "HistComp/HistComp.nfo", "size": comp_nfo.stat().st_size, "priority": 1},
        ],
    )
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    clock_box = [10000.0]
    mgr, _ = _make_manager(helper, library_roots=[tmp_path.as_posix()], clock_box=clock_box)

    # 首次执行：TR 带 H&R 留存 -> 共用 .nfo 必须保护不删，两颗种子都暂留，且入每小时重查
    assert mgr.enqueue_history_deleted({"history_id": 88, "src": src_vid.as_posix(), "src_storage": "local", "source_status": "deleted"}) is True
    mgr.process_pending()
    assert comp_nfo.exists() and "h-hist-hr" in tr.torrents and "h-hist-free" in qb.torrents
    assert len(mgr.get_status().pending_retries) == 1
    assert mgr.get_status().pending_retries[0].retry_after == 13600.0

    # 去掉 H&R 并推进满 1 小时 -> 删除 .nfo、移除两颗种子并 rmdir 清空 HistComp 目录，save_dir 保留
    tr.torrents["h-hist-hr"].labels = []
    clock_box[0] += 3600.0
    mgr.process_pending()
    assert not comp_nfo.exists() and not task_dir.exists() and save_dir.exists()
    assert tr.torrents == {} and qb.torrents == {}
    assert mgr.get_status().pending_retries == []


def test_batch_shares_single_full_downloader_read_and_targets_manifest_torrents_only(tmp_path: Path) -> None:
    """批量删除 10 集（200 个种子）：规划阶段整批每下载器仅全量读 1 次，无关种子不拉文件清单。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "tv"
    lib_root.mkdir(parents=True)
    pack_dir = dl_root / "shared" / "BatchShow.S01"
    pack_dir.mkdir(parents=True)

    qb = _FakeQbClient()
    tr = _FakeTrClient()
    counts = {"qb_all": 0, "qb_ids": 0, "qb_files": 0, "tr_all": 0, "tr_ids": 0, "tr_files": 0}
    orig_qb_gt, orig_qb_gf = qb.get_torrents, qb.get_files
    orig_tr_gt, orig_tr_gf = tr.get_torrents, tr.get_files

    def spy_qb_gt(ids=None, **kw):
        counts["qb_ids" if ids else "qb_all"] += 1
        return orig_qb_gt(ids=ids, **kw)

    def spy_qb_gf(tid):
        counts["qb_files"] += 1
        return orig_qb_gf(tid)

    def spy_tr_gt(ids=None, **kw):
        counts["tr_ids" if ids else "tr_all"] += 1
        return orig_tr_gt(ids=ids, **kw)

    def spy_tr_gf(tid):
        counts["tr_files"] += 1
        return orig_tr_gf(tid)

    qb.get_torrents, qb.get_files = spy_qb_gt, spy_qb_gf  # type: ignore[method-assign]
    tr.get_torrents, tr.get_files = spy_tr_gt, spy_tr_gf  # type: ignore[method-assign]

    qb_files, events = [], []
    for i in range(1, 11):
        ep = f"E{i:02d}"
        data = f"batch-ep-{i:02d}".encode()
        s = pack_dir / f"{ep}.mp4"
        d = lib_root / "BatchShow (2025)" / "Season 01" / f"BatchShow - S01{ep}.mp4"
        _write_file(s, data, mtime=1700020000.0)
        d.parent.mkdir(parents=True, exist_ok=True)
        os.link(s, d)
        _seed_history(src=s, dest=d, mtype="电视剧", title="BatchShow", seasons="S01", episodes=ep, downloader="qb", download_hash="h-batch")
        d.unlink()
        qb_files.append({"id": i - 1, "name": f"BatchShow.S01/{ep}.mp4", "size": len(data), "priority": 1})
        events.append(_make_event(event_id=f"ev-b-{i}", cursor=i, plex_path=f"/plex/BatchShow (2025)/Season 01/BatchShow - S01{ep}.mp4", size=len(data), item_type="episode", show_title="BatchShow", season=1, episode=i))

    qb.add_torrent(thash="h-batch", name="BatchShow.S01", save_path=(dl_root / "shared").as_posix(), files=qb_files)
    for n in range(99):
        qb.add_torrent(thash=f"h-qn-{n:03d}", name=f"NoiseQ.{n}", save_path=(dl_root / "nq").as_posix(), files=[{"id": 0, "name": f"NoiseQ.{n}/a.mp4", "size": 5000 + n, "priority": 1}])
    for n in range(100):
        tr.add_torrent(thash=f"h-tn-{n:03d}", name=f"NoiseT.{n}", download_dir=(dl_root / "nt").as_posix(), files=[_FakeTrFile(id=0, name=f"NoiseT.{n}/a.mp4", size=6000 + n)])

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    mgr, _ = _make_manager(helper, library_roots=[lib_root.as_posix()])

    mgr.handle_events("id:srv1", events)
    assert "h-batch" not in qb.torrents and not pack_dir.exists()
    assert counts["qb_all"] == 1 and counts["tr_all"] == 1
    assert counts["qb_ids"] == 10 and counts["tr_ids"] == 0
    assert counts["qb_files"] == 11 and counts["tr_files"] == 0


