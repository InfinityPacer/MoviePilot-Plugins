"""
Cirvel 联动清理核心行为单测。

使用真实 SQLite（经宿主 app.sdk.queries 读取、Oper 写入）、真实宿主路径换算
（_DownloaderBase.normalize_return_path）与真实临时文件系统，覆盖全部核心规则及正反对照。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import pytest

from app.db.oper.downloadhistory import DownloadHistoryOper
from app.db.oper.transferhistory import TransferHistoryOper
from app.modules import _DownloaderBase
from app.plugins.cirvel.downloader_bridge import DownloaderBridge
from app.plugins.cirvel.linked_cleanup import LinkedCleanupManager
from app.plugins.cirvel.schemas import IntegrationEvent, IntegrationEventItem, IntegrationEventPart
from app.schemas.file import FileItem
from app.schemas.system import DownloaderConf, ServiceInfo


class _HostPathMapper(_DownloaderBase):
    """直接继承宿主 _DownloaderBase，走真实的 normalize_return_path 路径换算。"""

    def __init__(self, configs: dict[str, DownloaderConf]) -> None:
        self._configs = configs

    def get_config(self, name: Optional[str] = None) -> Optional[DownloaderConf]:
        return self._configs.get(name or "")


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
        self.fail_get_files: bool = False
        self.fail_set_files: bool = False
        self.fail_delete: bool = False
        self.deleted_calls: list[tuple[Optional[bool], Any]] = []
        self.set_files_calls: list[tuple[str, list[int], int]] = []
        self.on_set_files: Optional[Any] = None

    def is_inactive(self) -> bool:
        return False

    def reconnect(self) -> None:
        pass

    def add_torrent(
        self,
        *,
        thash: str,
        name: str,
        save_path: str,
        files: Optional[list[dict[str, Any]]] = None,
        tags: str = "",
        state: str = "uploading",
        progress: float = 1.0,
        amount_left: int = 0,
        total_size: Optional[int] = None,
        completion_on: Optional[int] = None,
    ) -> None:
        flist = list(files or [])
        total = total_size if total_size is not None else sum(int(f["size"]) for f in flist)
        self.torrents[thash.lower()] = {
            "hash": thash.lower(),
            "name": name,
            "save_path": save_path,
            "content_path": f"{save_path.rstrip('/')}/{name}",
            "total_size": total,
            "size": sum(int(f["size"]) for f in flist if int(f.get("priority", 1)) > 0),
            "tags": tags,
            "state": state,
            "progress": progress,
            "amount_left": amount_left,
            "completion_on": 0 if completion_on is None else completion_on,
        }
        self.files[thash.lower()] = None if files is None else [dict(f) for f in flist]

    def get_torrents(self, ids: Any = None, status: Any = None, tags: Any = None):
        if self.error_flag:
            return [], True
        items = list(self.torrents.values())
        if ids:
            wanted = {ids.lower()} if isinstance(ids, str) else {i.lower() for i in ids}
            items = [t for t in items if t["hash"] in wanted]
        return [dict(t) for t in items], False

    def get_files(self, tid: str):
        if self.error_flag or self.fail_get_files:
            return None
        raw = self.files.get(tid.lower())
        return None if raw is None else [dict(f) for f in raw]

    def set_files(self, *, torrent_hash: str, file_ids: list[int], priority: int = 0) -> bool:
        self.set_files_calls.append((torrent_hash.lower(), list(file_ids), int(priority)))
        if self.on_set_files is not None:
            self.on_set_files(torrent_hash.lower(), list(file_ids), int(priority))
        if self.error_flag or self.fail_set_files:
            return False
        raw = self.files.get(torrent_hash.lower())
        if raw is None:
            return False
        id_set = set(file_ids)
        for item in raw:
            if item.get("id") in id_set:
                item["priority"] = int(priority)
        return True

    def delete_torrents(self, delete_file: Optional[bool], ids: Any) -> bool:
        self.deleted_calls.append((delete_file, ids))
        if self.error_flag or self.fail_delete:
            return False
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
        self.fail_get_files: bool = False
        self.fail_unwanted: bool = False
        self.fail_delete: bool = False
        self.deleted_calls: list[tuple[Optional[bool], Any]] = []
        self.unwanted_calls: list[tuple[str, list[int]]] = []
        self.on_unwanted: Optional[Any] = None

    def is_inactive(self) -> bool:
        return False

    def reconnect(self) -> None:
        pass

    def add_torrent(
        self,
        *,
        thash: str,
        name: str,
        download_dir: str,
        files: Optional[list[_FakeTrFile]] = None,
        labels: Optional[list[str]] = None,
        status: str = "seeding",
        percent_done: float = 1.0,
        left_until_done: int = 0,
        total_size: Optional[int] = None,
        error: int = 0,
        done_date: Any = None,
    ) -> None:
        flist = list(files or [])
        total = total_size if total_size is not None else sum(f.size for f in flist)
        if isinstance(done_date, datetime):
            done_dt, done_ts = done_date, int(done_date.timestamp())
        elif isinstance(done_date, (int, float)) and done_date > 0:
            done_dt, done_ts = datetime.fromtimestamp(done_date, tz=timezone.utc), int(done_date)
        else:
            done_dt, done_ts = None, 0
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
            done_date=done_dt,
            fields={"doneDate": done_ts, "leftUntilDone": left_until_done, "percentDone": percent_done},
        )
        self.files[thash.lower()] = None if files is None else list(flist)

    def get_torrents(self, ids: Any = None, status: Any = None, tags: Any = None):
        if self.error_flag:
            return [], True
        items = list(self.torrents.values())
        if ids:
            wanted = {ids.lower()} if isinstance(ids, str) else {i.lower() for i in ids}
            items = [t for t in items if t.hashString in wanted]
        return items, False

    def get_files(self, tid: str):
        if self.error_flag or self.fail_get_files:
            return None
        raw = self.files.get(tid.lower())
        return None if raw is None else list(raw)

    def set_unwanted_files(self, tid: str, file_ids: list[int]) -> bool:
        self.unwanted_calls.append((tid.lower(), list(file_ids)))
        if self.on_unwanted is not None:
            self.on_unwanted(tid.lower(), list(file_ids))
        if self.error_flag or self.fail_unwanted:
            return False
        raw = self.files.get(tid.lower())
        if raw is None:
            return False
        id_set = set(file_ids)
        for item in raw:
            if item.id in id_set:
                item.selected = False
        return True

    def delete_torrents(self, delete_file: Optional[bool], ids: Any) -> bool:
        self.deleted_calls.append((delete_file, ids))
        if self.error_flag or self.fail_delete:
            return False
        targets = [ids.lower()] if isinstance(ids, str) else [i.lower() for i in ids]
        for tid in targets:
            self.torrents.pop(tid, None)
            self.files.pop(tid, None)
        return True


class _FakeDownloaderHelper:
    def __init__(self) -> None:
        self._configs: dict[str, DownloaderConf] = {}
        self._all_configs: dict[str, DownloaderConf] = {}
        self._services: dict[str, ServiceInfo] = {}
        self._host_mapper = _HostPathMapper(self._configs)

    def register(
        self,
        name: str,
        dl_type: str,
        client: Any,
        *,
        path_mapping: Optional[list[tuple[str, str]]] = None,
        enabled: bool = True,
        online: bool = True,
        module: Any = ...,
    ) -> None:
        conf = DownloaderConf(name=name, type=dl_type, enabled=enabled, path_mapping=list(path_mapping or []))
        self._all_configs[name] = conf
        if enabled:
            self._configs[name] = conf
        else:
            self._configs.pop(name, None)
        if enabled and online and client is not None:
            mod = self._host_mapper if module is ... else module
            self._services[name] = ServiceInfo(name=name, instance=client, module=mod, type=dl_type, config=conf)
        else:
            self._services.pop(name, None)

    def remove(self, name: str) -> None:
        self._all_configs.pop(name, None)
        self._configs.pop(name, None)
        self._services.pop(name, None)

    def get_configs(self, include_disabled: bool = False) -> dict[str, DownloaderConf]:
        return dict(self._all_configs if include_disabled else self._configs)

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
    image: Optional[str] = None,
    add_download_file: bool = True,
    date_ts: Optional[float] = None,
) -> int:
    h_oper = TransferHistoryOper()
    h_oper.add(
        src=src.as_posix(),
        src_storage=src_storage,
        src_fileitem=src_fileitem if src_fileitem is not None else (_fileitem_dict(src, storage=src_storage) if src.exists() else {}),
        dest=dest.as_posix(),
        dest_storage=dest_storage,
        dest_fileitem=dest_fileitem if dest_fileitem is not None else (_fileitem_dict(dest, storage=dest_storage) if dest.exists() else {}),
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
    # 默认整理时间早于测试夹具事件时刻（1766700000 = 2025-12-25），避免把历史夹具误当成删后重整理。
    from app.db.models.transferhistory import TransferHistory
    from app.db.session import SessionFactory

    date_str = datetime.fromtimestamp(date_ts).strftime("%Y-%m-%d %H:%M:%S") if date_ts is not None else "2025-12-20 00:00:00"
    with SessionFactory() as db:
        row = db.query(TransferHistory).filter(TransferHistory.id == rec.id).first()
        assert row is not None
        row.date = date_str
        db.commit()
    if add_download_file:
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
    request_id: Optional[str] = None,
) -> IntegrationEvent:
    return IntegrationEvent(
        event_id=event_id,
        type="media.deleted",
        time=1766700000,
        request_id=request_id or f"req-{event_id}",
        item=IntegrationEventItem(
            type=item_type, title=title, show_title=show_title, year=1999, season=season, episode=episode, library_id="1"
        ),
        deleted_parts=[IntegrationEventPart(path=plex_path, kind=kind, size=size)],
        remaining_parts=list(remaining_parts or []),
    )


def _make_manager(
    helper: _FakeDownloaderHelper,
    *,
    store: Optional[dict[str, Any]] = None,
    protected_tags: Optional[list[str]] = None,
    clock_box: Optional[list[float]] = None,
    on_save_tasks: Optional[Any] = None,
    servers: Optional[list[Any]] = None,
    roots: Optional[list[str]] = None,
    exclude_words: Optional[list[str]] = None,
) -> tuple[LinkedCleanupManager, dict[str, Any]]:
    data = store if store is not None else {}
    now_box = clock_box if clock_box is not None else [1000.0]

    def _save_t(p: list[dict[str, Any]]) -> None:
        if on_save_tasks is not None:
            on_save_tasks(p)
        data["tasks"] = p

    mgr = LinkedCleanupManager(
        downloader_bridge=DownloaderBridge(helper_factory=lambda: helper),  # type: ignore[arg-type]
        servers_provider=lambda: list(servers or ()),
        roots_provider=lambda: list(roots or ()),
        exclude_words_provider=lambda: list(exclude_words or ()),
        save_tasks=_save_t,
        save_processed_events=lambda p: data.__setitem__("processed", p),
        save_state_log=lambda p: data.__setitem__("log", p),
        clock=lambda: now_box[0],
    )
    mgr.load_persisted(
        raw_tasks=data.get("tasks"),
        raw_processed_events=data.get("processed"),
        raw_state_log=data.get("log"),
    )
    mgr.configure(enabled=True, protected_tags=["H&R"] if protected_tags is None else protected_tags)
    return mgr, data


def _dispatch(
    mgr: LinkedCleanupManager,
    server_key: str,
    events: list[IntegrationEvent],
    *,
    should_stop: Any = lambda: False,
    after_task: Any = lambda: None,
) -> None:
    """走生产入口：先落盘接收事件，再推进待办队列。"""
    mgr.accept_events(server_key, events)
    mgr.process_pending(should_stop=should_stop, after_task=after_task)


@pytest.fixture(autouse=True)
def _clean_db() -> None:
    TransferHistoryOper().truncate()
    DownloadHistoryOper().truncate_files()
    DownloadHistoryOper().truncate()


def test_rule1_same_path_with_real_host_path_mapping_and_unrelated_negative(tmp_path: Path) -> None:
    """同路径认种正反：真实宿主 normalize_return_path 换算映射后清理同路径主辅种（delete_file=False），无关种子不动。"""
    dl_root = tmp_path / "mp-downloads"
    lib_root = tmp_path / "mp-media" / "movies"
    lib_root.mkdir(parents=True)

    src = dl_root / "shared" / "The.Matrix.1999" / "The.Matrix.1999.mp4"
    other_src = dl_root / "other" / "Other.Movie.2020" / "Other.Movie.2020.mp4"
    _write_file(src, b"matrix-video-bytes")
    _write_file(other_src, b"other-movie-bytes!!")
    dest = lib_root / "The Matrix (1999)" / "The Matrix (1999).mp4"
    dest.parent.mkdir(parents=True)
    os.link(src, dest)
    hid = _seed_history(src=src, dest=dest, downloader="qb", download_hash="h-qb-main")
    dest.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-qb-main", name="The.Matrix.1999", save_path="/downloads/shared", files=[{"id": 0, "name": "The.Matrix.1999/The.Matrix.1999.mp4", "size": len(b"matrix-video-bytes"), "priority": 1}])
    qb.add_torrent(thash="h-qb-unrelated", name="Other.Movie.2020", save_path="/downloads/other", files=[{"id": 0, "name": "Other.Movie.2020/Other.Movie.2020.mp4", "size": len(b"other-movie-bytes!!"), "priority": 1}])
    tr = _FakeTrClient()
    tr.add_torrent(thash="h-tr-same-dir", name="The.Matrix.1999.Cross", download_dir="/downloads/shared", files=[_FakeTrFile(id=0, name="The.Matrix.1999/The.Matrix.1999.mp4", size=len(b"matrix-video-bytes"))])

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb, path_mapping=[(dl_root.as_posix(), "/downloads")])
    helper.register("tr", "transmission", tr, path_mapping=[(dl_root.as_posix(), "/downloads")])
    mgr, _ = _make_manager(helper)

    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-r1", plex_path="/plex-movies/The Matrix (1999)/The Matrix (1999).mp4", size=len(b"matrix-video-bytes"))])

    assert not src.exists() and other_src.exists()
    assert "h-qb-main" not in qb.torrents and "h-qb-unrelated" in qb.torrents and "h-tr-same-dir" not in tr.torrents
    assert qb.deleted_calls == [(False, "h-qb-main")] and tr.deleted_calls == [(False, "h-tr-same-dir")]
    assert TransferHistoryOper().get(hid) is None
    assert all(r.state == 0 for r in DownloadHistoryOper().get_files_by_fullpath(src.as_posix()))


def test_rule2_hardlink_positive_and_symlink_or_copy_negative(tmp_path: Path) -> None:
    """硬链接认种正反：真实硬链接辅种一并清理，软链接与独立副本不动。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)

    payload = b"hardlink-test-video-data"
    src = dl_root / "qb" / "MovieA" / "MovieA.mp4"
    hardlink_copy = dl_root / "tr-hl" / "Renamed.Hardlink" / "hl.mp4"
    symlink_copy = dl_root / "tr-sym" / "Sym.Movie" / "sym.mp4"
    separate_copy = dl_root / "tr-sep" / "Different.Name" / "sep.mp4"

    _write_file(src, payload)
    hardlink_copy.parent.mkdir(parents=True)
    os.link(src, hardlink_copy)
    symlink_copy.parent.mkdir(parents=True)
    os.symlink(src, symlink_copy)
    _write_file(separate_copy, payload)

    dest = lib_root / "Movie A (2021)" / "Movie A (2021).mp4"
    dest.parent.mkdir(parents=True)
    os.link(src, dest)
    hid = _seed_history(src=src, dest=dest, downloader="qb", download_hash="h-main")
    dest.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-main", name="MovieA", save_path=f"{dl_root.as_posix()}/qb", files=[{"id": 0, "name": "MovieA/MovieA.mp4", "size": len(payload), "priority": 1}])
    tr = _FakeTrClient()
    tr.add_torrent(thash="h-hl", name="Renamed.Hardlink", download_dir=f"{dl_root.as_posix()}/tr-hl", files=[_FakeTrFile(id=0, name="Renamed.Hardlink/hl.mp4", size=len(payload))])
    tr.add_torrent(thash="h-sym", name="Sym.Movie", download_dir=f"{dl_root.as_posix()}/tr-sym", files=[_FakeTrFile(id=0, name="Sym.Movie/sym.mp4", size=len(payload))])
    tr.add_torrent(thash="h-sep", name="Different.Name", download_dir=f"{dl_root.as_posix()}/tr-sep", files=[_FakeTrFile(id=0, name="Different.Name/sep.mp4", size=len(payload))], total_size=len(payload) + 100)

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    mgr, _ = _make_manager(helper)

    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-r2", plex_path="/plex/Movie A (2021)/Movie A (2021).mp4", size=len(payload))])

    assert not src.exists() and not hardlink_copy.exists()
    assert symlink_copy.is_symlink() and separate_copy.exists()
    assert "h-main" not in qb.torrents and "h-hl" not in tr.torrents
    assert "h-sym" in tr.torrents and "h-sep" in tr.torrents
    assert TransferHistoryOper().get(hid) is None


def test_rule3_moved_primary_positive_and_negative(tmp_path: Path) -> None:
    """换位主种正反：同下载器同哈希换位主种唯一命中清理；不同下载器不认该种子；同种子内多文件匹配不删。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"interstellar-moved-bytes"

    # 正例
    old_src = dl_root / "old" / "Interstellar.2014" / "Interstellar.2014.mp4"
    moved_src = dl_root / "moved" / "Interstellar.2014" / "Interstellar.2014.mp4"
    _write_file(old_src, payload)
    src_item = _fileitem_dict(old_src)
    dest = lib_root / "Interstellar (2014)" / "Interstellar (2014).mp4"
    _write_file(dest, payload)
    hid = _seed_history(src=old_src, dest=dest, src_fileitem=src_item, downloader="qb", download_hash="h-moved")
    dest.unlink()
    moved_src.parent.mkdir(parents=True)
    old_src.rename(moved_src)

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-moved", name="Interstellar.2014", save_path=(dl_root / "moved").as_posix(), files=[{"id": 0, "name": "Interstellar.2014/Interstellar.2014.mp4", "size": len(payload), "priority": 1}])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper)

    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-r3-ok", plex_path="/plex/Interstellar (2014)/Interstellar (2014).mp4", size=len(payload))])
    assert not moved_src.exists() and "h-moved" not in qb.torrents and TransferHistoryOper().get(hid) is None

    # 反例 1：同一 hash 在另一台下载器里 -> 不认该种子、不删其文件（原位置已删，记录照常清）
    old_src2 = dl_root / "old2" / "Dune.2021" / "Dune.2021.mp4"
    moved_src2 = dl_root / "moved2" / "Dune.2021" / "Dune.2021.mp4"
    _write_file(old_src2, payload)
    src_item2 = _fileitem_dict(old_src2)
    dest2 = lib_root / "Dune (2021)" / "Dune (2021).mp4"
    _write_file(dest2, payload)
    _seed_history(src=old_src2, dest=dest2, src_fileitem=src_item2, downloader="qb", download_hash="h-wrong-dl")
    dest2.unlink()
    moved_src2.parent.mkdir(parents=True)
    old_src2.rename(moved_src2)

    tr = _FakeTrClient()
    tr.add_torrent(thash="h-wrong-dl", name="Dune.2021", download_dir=(dl_root / "moved2").as_posix(), files=[_FakeTrFile(id=0, name="Dune.2021/Dune.2021.mp4", size=len(payload))])
    helper.register("tr", "transmission", tr)
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-r3-wrong-dl", plex_path="/plex/Dune (2021)/Dune (2021).mp4", size=len(payload))])
    assert moved_src2.exists() and "h-wrong-dl" in tr.torrents

    # 反例 2：同下载器同 hash 但主种内两个文件匹配 -> 不删
    old_src3 = dl_root / "a" / "b" / "ep.mp4"
    m3a, m3b = dl_root / "m3" / "b" / "ep.mp4", dl_root / "m3" / "a" / "b" / "ep.mp4"
    _write_file(old_src3, payload)
    src_item3 = _fileitem_dict(old_src3)
    dest3 = lib_root / "DupMovie (2022)" / "DupMovie (2022).mp4"
    _write_file(dest3, payload)
    hid3 = _seed_history(src=old_src3, dest=dest3, src_fileitem=src_item3, downloader="qb", download_hash="h-ambig")
    dest3.unlink()
    old_src3.unlink()
    _write_file(m3a, payload)
    _write_file(m3b, payload)
    qb.add_torrent(thash="h-ambig", name="AmbigPack", save_path=(dl_root / "m3").as_posix(), files=[{"id": 0, "name": "b/ep.mp4", "size": len(payload), "priority": 1}, {"id": 1, "name": "a/b/ep.mp4", "size": len(payload), "priority": 1}])
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-r3-ambig", plex_path="/plex/DupMovie (2022)/DupMovie (2022).mp4", size=len(payload))])
    assert m3a.exists() and m3b.exists() and "h-ambig" in qb.torrents and TransferHistoryOper().get(hid3) is not None


def test_rule4_same_name_size_with_download_deleted_snapshot_and_diff_files_negative(tmp_path: Path) -> None:
    """同名同总大小辅种正反：另存一份的辅种（含 DownloadDeleted 快照）清理；文件大小不同或改名种子不动。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "tv"
    lib_root.mkdir(parents=True)

    e1_bytes, e2_bytes = b"A" * 1000, b"B" * 2000
    src_e1 = dl_root / "qb" / "Sherlock.S01" / "E01.mp4"
    _write_file(src_e1, e1_bytes)
    dest_e1 = lib_root / "Sherlock (2010)" / "Season 01" / "Sherlock - S01E01.mp4"
    _write_file(dest_e1, e1_bytes)
    hid = _seed_history(src=src_e1, dest=dest_e1, mtype="电视剧", title="Sherlock", seasons="S01", episodes="E01", downloader="qb", download_hash="h-primary-gone")
    dest_e1.unlink()

    tr_copy_e1, tr_copy_e2 = dl_root / "tr-copy" / "Sherlock.S01" / "E01.mp4", dl_root / "tr-copy" / "Sherlock.S01" / "E02.mp4"
    _write_file(tr_copy_e1, e1_bytes)
    _write_file(tr_copy_e2, e2_bytes)
    fake_1, fake_2 = dl_root / "tr-fake" / "Sherlock.S01" / "E01.mp4", dl_root / "tr-fake" / "Sherlock.S01" / "E02.mp4"
    _write_file(fake_1, b"X" * 1500)
    _write_file(fake_2, b"Y" * 1500)
    renamed_file = dl_root / "tr-renamed" / "Renamed.Pack" / "E01.mp4"
    _write_file(renamed_file, e1_bytes)

    qb = _FakeQbClient()
    tr = _FakeTrClient()
    tr.add_torrent(thash="h-tr-copy", name="Sherlock.S01", download_dir=(dl_root / "tr-copy").as_posix(), files=[_FakeTrFile(id=0, name="Sherlock.S01/E01.mp4", size=1000), _FakeTrFile(id=1, name="Sherlock.S01/E02.mp4", size=2000)], total_size=3000)
    tr.add_torrent(thash="h-tr-diff-files", name="Sherlock.S01", download_dir=(dl_root / "tr-fake").as_posix(), files=[_FakeTrFile(id=0, name="Sherlock.S01/E01.mp4", size=1500), _FakeTrFile(id=1, name="Sherlock.S01/E02.mp4", size=1500)], total_size=3000)
    tr.add_torrent(thash="h-tr-renamed", name="Renamed.Pack", download_dir=(dl_root / "tr-renamed").as_posix(), files=[_FakeTrFile(id=0, name="Renamed.Pack/E01.mp4", size=1000), _FakeTrFile(id=1, name="Renamed.Pack/E02.mp4", size=2000)], total_size=3000)

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    mgr, _ = _make_manager(helper)
    mgr.record_download_deleted({"hash": "h-primary-gone", "torrents": [{"downloader": "qb", "hash": "h-primary-gone", "title": "Sherlock.S01", "size": 3000, "save_path": (dl_root / "qb").as_posix(), "content_path": (dl_root / "qb" / "Sherlock.S01").as_posix()}]})

    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-r4", plex_path="/plex/tv/Sherlock (2010)/Season 01/Sherlock - S01E01.mp4", size=1000, item_type="episode", title="E01", show_title="Sherlock", season=1, episode=1)])

    assert not src_e1.exists() and not tr_copy_e1.exists() and tr_copy_e2.exists()
    assert "h-tr-copy" in tr.torrents and "h-tr-diff-files" in tr.torrents and "h-tr-renamed" in tr.torrents
    assert fake_1.exists() and renamed_file.exists() and TransferHistoryOper().get(hid) is None


def test_season_pack_episode_by_episode_keeps_torrents_until_last_episode(tmp_path: Path) -> None:
    """整季包逐集删：前两集设为不下载并保留种子，最后一集删完后按 delete_file=False 全部移除。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "tv"
    lib_root.mkdir(parents=True)

    ep_data = [("E01", b"ep1-data-11111"), ("E02", b"ep2-data-22222"), ("E03", b"ep3-data-33333")]
    hids, dests, srcs_main, srcs_copy = {}, {}, {}, {}
    for ep, data in ep_data:
        s_main = dl_root / "shared" / "Show.S01" / f"{ep}.mp4"
        s_copy = dl_root / "copy" / "Show.S01" / f"{ep}.mp4"
        d_path = lib_root / "Show (2024)" / "Season 01" / f"Show - S01{ep}.mp4"
        _write_file(s_main, data)
        _write_file(s_copy, data)
        d_path.parent.mkdir(parents=True, exist_ok=True)
        os.link(s_main, d_path)
        hids[ep] = _seed_history(src=s_main, dest=d_path, mtype="电视剧", title="Show", seasons="S01", episodes=ep, downloader="qb", download_hash="h-main")
        srcs_main[ep], srcs_copy[ep], dests[ep] = s_main, s_copy, d_path

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-main", name="Show.S01", save_path=(dl_root / "shared").as_posix(), files=[{"id": i, "name": f"Show.S01/{ep}.mp4", "size": len(d), "priority": 1} for i, (ep, d) in enumerate(ep_data)])
    tr = _FakeTrClient()
    tr_files = [_FakeTrFile(id=i, name=f"Show.S01/{ep}.mp4", size=len(d)) for i, (ep, d) in enumerate(ep_data)]
    tr.add_torrent(thash="h-same-dir", name="Show.S01.Same", download_dir=(dl_root / "shared").as_posix(), files=[_FakeTrFile(id=f.id, name=f.name, size=f.size) for f in tr_files])
    tr.add_torrent(thash="h-sep-copy", name="Show.S01", download_dir=(dl_root / "copy").as_posix(), files=[_FakeTrFile(id=f.id, name=f.name, size=f.size) for f in tr_files])

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    mgr, _ = _make_manager(helper)

    for idx, (ep, data) in enumerate(ep_data[:2], start=1):
        dests[ep].unlink()
        _dispatch(mgr, "id:srv1", [_make_event(event_id=f"ev-s-{ep}", plex_path=f"/plex/tv/Show (2024)/Season 01/Show - S01{ep}.mp4", size=len(data), item_type="episode", title=ep, show_title="Show", season=1, episode=idx)])
        assert not srcs_main[ep].exists() and not srcs_copy[ep].exists() and TransferHistoryOper().get(hids[ep]) is None
        assert "h-main" in qb.torrents and "h-same-dir" in tr.torrents and "h-sep-copy" in tr.torrents
        assert mgr.get_status().attention_items == []
        assert "E03.mp4" in mgr.get_status().recent_activities[0].summary

    ep, data = ep_data[2]
    dests[ep].unlink()
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-s-E03", plex_path="/plex/tv/Show (2024)/Season 01/Show - S01E03.mp4", size=len(data), item_type="episode", title="E03", show_title="Show", season=1, episode=3)])
    assert qb.torrents == {} and tr.torrents == {}
    assert qb.deleted_calls == [(False, "h-main")] and sorted(tr.deleted_calls) == [(False, "h-same-dir"), (False, "h-sep-copy")]


def test_blocks_protected_tag_never_completed_primary_dl_error_disabled_and_recovers(tmp_path: Path) -> None:
    """保护标签、从未下完、主下载器出错或停用均拦住等待，条件恢复后自动继续；非主下载器出错不阻断。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"guarded-movie-payload"

    def make_case(tag: str, dl_hash: str) -> tuple[Path, int, IntegrationEvent]:
        s = dl_root / tag / f"{tag}.mp4"
        d = lib_root / f"{tag} (2020)" / f"{tag} (2020).mp4"
        _write_file(s, payload)
        _write_file(d, payload)
        hid = _seed_history(src=s, dest=d, title=tag, downloader="qb", download_hash=dl_hash)
        d.unlink()
        return s, hid, _make_event(event_id=f"ev-{tag}", plex_path=f"/plex/{tag} (2020)/{tag} (2020).mp4", size=len(payload))

    qb, tr = _FakeQbClient(), _FakeTrClient()
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    clock_box = [2000.0]
    mgr, _ = _make_manager(helper, clock_box=clock_box)

    # 1. 保护标签（忽略大小写）
    s_hr, hid_hr, ev_hr = make_case("HRMovie", "h-hr-main")
    qb.add_torrent(thash="h-hr-main", name="HRMovie", save_path=(dl_root / "HRMovie").as_posix(), files=[{"id": 0, "name": "HRMovie.mp4", "size": len(payload), "priority": 1}])
    tr.add_torrent(thash="h-hr-cross", name="HRMovie.Cross", download_dir=(dl_root / "HRMovie").as_posix(), files=[_FakeTrFile(id=0, name="HRMovie.mp4", size=len(payload))], labels=["h&r"])
    _dispatch(mgr, "id:srv1", [ev_hr])
    assert s_hr.exists() and TransferHistoryOper().get(hid_hr) is not None
    assert any("保护标签" in a.reason for a in mgr.get_status().attention_items)

    # 2. 从未下完过
    s_dl, hid_dl, ev_dl = make_case("DLMovie", "h-dl-main")
    qb.add_torrent(thash="h-dl-main", name="DLMovie", save_path=(dl_root / "DLMovie").as_posix(), files=[{"id": 0, "name": "DLMovie.mp4", "size": len(payload), "priority": 1}], state="downloading", progress=0.5, amount_left=10, completion_on=-1)
    _dispatch(mgr, "id:srv1", [ev_dl])
    assert s_dl.exists() and TransferHistoryOper().get(hid_dl) is not None

    # 3. 整理记录对应的主下载器 qb 出错 -> 拦住并退避，恢复后继续
    s_err, hid_err, ev_err = make_case("ErrMovie", "h-err-main")
    qb.add_torrent(thash="h-err-main", name="ErrMovie", save_path=(dl_root / "ErrMovie").as_posix(), files=[{"id": 0, "name": "ErrMovie.mp4", "size": len(payload), "priority": 1}])
    qb.error_flag = True
    _dispatch(mgr, "id:srv1", [ev_err])
    assert s_err.exists() and TransferHistoryOper().get(hid_err) is not None
    qb.error_flag = False
    clock_box[0] += 60.0
    mgr.process_pending()
    assert not s_err.exists() and "h-err-main" not in qb.torrents and TransferHistoryOper().get(hid_err) is None

    # 4. 整理记录对应的旧下载器已停用或删除 -> 不等，直接在现有启用下载器里找并清理
    s_dis, hid_dis, ev_dis = make_case("DisMovie", "h-dis-main")
    tr.add_torrent(thash="h-dis-in-tr", name="DisMovie", download_dir=(dl_root / "DisMovie").as_posix(), files=[_FakeTrFile(id=0, name="DisMovie.mp4", size=len(payload))])
    helper.register("qb", "qbittorrent", qb, enabled=False)
    _dispatch(mgr, "id:srv1", [ev_dis])
    assert not s_dis.exists() and "h-dis-in-tr" not in tr.torrents and TransferHistoryOper().get(hid_dis) is None

    # 去掉保护标签、完成下载，重新启用 qb：未满 10 分钟（距 2000 已过 60 秒，再加 539 秒为 2599）不提前跑，满 600 秒自动清完
    tr.torrents["h-hr-cross"].labels = []
    qb.torrents["h-dl-main"].update({"state": "uploading", "progress": 1.0, "amount_left": 0, "completion_on": 1700001234})
    helper.register("qb", "qbittorrent", qb, enabled=True)
    assert any("每 10 分钟" in a.reason for a in mgr.get_status().attention_items)
    clock_box[0] += 539.0
    mgr.process_pending()
    assert s_hr.exists() and s_dl.exists()
    clock_box[0] += 1.0
    mgr.process_pending()
    assert not s_hr.exists() and not s_dl.exists()
    assert qb.torrents == {} and tr.torrents == {}
    assert TransferHistoryOper().get(hid_hr) is None and TransferHistoryOper().get(hid_dl) is None
    assert mgr.get_status().tasks == []


def test_blocks_drop_mount_size_mismatch_multiple_records_strm_only_and_cloud_source(tmp_path: Path) -> None:
    """掉盘（所在根目录为空）、大小不符、同名多条、保留本地时只删 STRM、网盘源正常跳过不进需要处理。"""
    dl_root = tmp_path / "dl"
    lib_a, lib_b = tmp_path / "media-a" / "movies", tmp_path / "media-b" / "movies"
    lib_a.mkdir(parents=True)
    lib_b.mkdir(parents=True)
    payload = b"safety-boundary-bytes"

    empty_mount = tmp_path / "empty-dropped-mount"
    empty_mount.mkdir()
    qb = _FakeQbClient()
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper, roots=[empty_mount.as_posix(), dl_root.as_posix(), lib_a.as_posix(), lib_b.as_posix()])

    # 1. 掉盘：所在的下载根目录为空 -> 拦住并等待重试
    fake_src = empty_mount / "Drop.mp4"
    dest_drop = lib_a / "Drop (2020)" / "Drop (2020).mp4"
    _write_file(dest_drop, payload)
    hid_drop = _seed_history(
        src=fake_src,
        dest=dest_drop,
        src_fileitem={"storage": "local", "path": fake_src.as_posix(), "size": len(payload)},
        title="Drop",
        downloader=None,
        download_hash=None,
        add_download_file=False,
    )
    dest_drop.unlink()
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-drop", plex_path="/plex/Drop (2020)/Drop (2020).mp4", size=len(payload))])
    assert TransferHistoryOper().get(hid_drop) is not None
    assert len(mgr.get_status().tasks) == 1

    # 2. 大小不符 -> 不删
    src_sz = dl_root / "sz" / "SizeMismatch.mp4"
    dest_sz = lib_a / "SizeMismatch (2020)" / "SizeMismatch (2020).mp4"
    _write_file(src_sz, payload)
    _write_file(dest_sz, payload)
    hid_sz = _seed_history(src=src_sz, dest=dest_sz, title="SizeMismatch", downloader=None, download_hash=None)
    dest_sz.unlink()
    _write_file(src_sz, payload + b"!")
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-sz", plex_path="/plex/SizeMismatch (2020)/SizeMismatch (2020).mp4", size=len(payload))])
    assert src_sz.exists() and TransferHistoryOper().get(hid_sz) is not None

    # 3. 同名记录多条 -> 两条都消失时不删；另一库仍在盘时唯一命中清理
    src_d1, src_d2 = dl_root / "dup1" / "Twin.mp4", dl_root / "dup2" / "Twin.mp4"
    dest_d1, dest_d2 = lib_a / "Twin (2020)" / "Twin (2020).mp4", lib_b / "Twin (2020)" / "Twin (2020).mp4"
    _write_file(src_d1, payload)
    _write_file(src_d2, payload)
    _write_file(dest_d1, payload)
    _write_file(dest_d2, payload)
    hid_d1 = _seed_history(src=src_d1, dest=dest_d1, title="Twin", downloader=None, download_hash=None)
    hid_d2 = _seed_history(src=src_d2, dest=dest_d2, title="Twin", downloader=None, download_hash=None)
    dest_d1.unlink()
    dest_d2.unlink()
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-dup-both", plex_path="/plex/Twin (2020)/Twin (2020).mp4", size=len(payload))])
    assert src_d1.exists() and src_d2.exists()
    _write_file(dest_d2, payload)
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-dup-one", plex_path="/plex/Twin (2020)/Twin (2020).mp4", size=len(payload))])
    assert not src_d1.exists() and src_d2.exists() and TransferHistoryOper().get(hid_d1) is None and TransferHistoryOper().get(hid_d2) is not None

    # 4. 只删 STRM 版本 -> 本地源文件、种子、记录都不动
    src_strm = dl_root / "strm-case" / "Hybrid.mp4"
    dest_strm = lib_a / "Hybrid (2020)" / "Hybrid (2020).mp4"
    _write_file(src_strm, payload)
    _write_file(dest_strm, payload)
    hid_strm = _seed_history(src=src_strm, dest=dest_strm, title="Hybrid", downloader="qb", download_hash="h-strm")
    qb.add_torrent(thash="h-strm", name="Hybrid.mp4", save_path=(dl_root / "strm-case").as_posix(), files=[{"id": 0, "name": "Hybrid.mp4", "size": len(payload), "priority": 1}])
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-strm-only", plex_path="/plex/strm/Hybrid (2020)/Hybrid (2020).strm", size=len(payload), kind="strm", remaining_parts=[IntegrationEventPart(path="/plex/local/Hybrid (2020)/Hybrid (2020).mp4", kind="local", size=len(payload))])])
    assert src_strm.exists() and "h-strm" in qb.torrents and TransferHistoryOper().get(hid_strm) is not None

    # 5. 失败记录不认；媒体库文件仍在盘不删；网盘源正常跳过不进需要处理
    src_fail, dest_fail = dl_root / "fail" / "FailM.mp4", lib_a / "FailM (2020)" / "FailM (2020).mp4"
    _write_file(src_fail, payload)
    _write_file(dest_fail, payload)
    hid_fail = _seed_history(src=src_fail, dest=dest_fail, title="FailM", downloader=None, download_hash=None, status=False)
    dest_fail.unlink()
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-fail", plex_path="/plex/FailM (2020)/FailM (2020).mp4", size=len(payload))])
    assert src_fail.exists() and TransferHistoryOper().get(hid_fail) is not None

    dest_cloud = lib_a / "CloudSrc (2020)" / "CloudSrc (2020).mp4"
    _write_file(dest_cloud, payload)
    hid_cloud = _seed_history(src=Path("/cloud/CloudSrc.mp4"), dest=dest_cloud, src_storage="u115", src_fileitem={"storage": "u115", "path": "/cloud/CloudSrc.mp4", "size": len(payload)}, title="CloudSrc", downloader=None, download_hash=None, add_download_file=False)
    dest_cloud.unlink()
    before_att = len(mgr.get_status().attention_items)
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-cloud", plex_path="/plex/CloudSrc (2020)/CloudSrc (2020).mp4", size=len(payload))])
    assert TransferHistoryOper().get(hid_cloud) is not None
    assert len(mgr.get_status().attention_items) == before_att


def test_crash_resume_and_history_change_invalidation(tmp_path: Path) -> None:
    """执行到一半重启后照单续做完成；整理记录被改写后自动取消清理。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"crash-resume-payload"

    src1, src2 = dl_root / "a" / "CrashMovie" / "CrashMovie.mp4", dl_root / "b" / "CrashMovie" / "CrashMovie.mp4"
    _write_file(src1, payload)
    _write_file(src2, payload)
    dest = lib_root / "CrashMovie (2023)" / "CrashMovie (2023).mp4"
    _write_file(dest, payload)
    hid = _seed_history(src=src1, dest=dest, title="CrashMovie", downloader="qb", download_hash="h-c1")
    dest.unlink()

    qb, tr = _FakeQbClient(), _FakeTrClient()
    qb.add_torrent(thash="h-c1", name="CrashMovie", save_path=(dl_root / "a").as_posix(), files=[{"id": 0, "name": "CrashMovie/CrashMovie.mp4", "size": len(payload), "priority": 1}])
    tr.add_torrent(thash="h-c2", name="CrashMovie", download_dir=(dl_root / "b").as_posix(), files=[_FakeTrFile(id=0, name="CrashMovie/CrashMovie.mp4", size=len(payload))])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)

    store: dict[str, Any] = {}
    stop_after_one = {"n": 0}

    def on_save(tasks: list[dict[str, Any]]) -> None:
        if tasks and sum(1 for f in tasks[0].get("files", []) if f.get("done")) == 1:
            stop_after_one["n"] += 1

    mgr1, _ = _make_manager(helper, store=store, on_save_tasks=on_save)
    _dispatch(mgr1, "id:srv1", [_make_event(event_id="ev-crash", plex_path="/plex/CrashMovie (2023)/CrashMovie (2023).mp4", size=len(payload))], should_stop=lambda: stop_after_one["n"] >= 1)
    assert not src1.exists() and src2.exists() and "h-c1" in qb.torrents and TransferHistoryOper().get(hid) is not None

    mgr2, _ = _make_manager(helper, store=store)
    mgr2.process_pending()
    assert not src2.exists() and qb.torrents == {} and tr.torrents == {} and TransferHistoryOper().get(hid) is None and store["tasks"] == []

    # 整理记录变动 -> 取消删除记录
    src_b = dl_root / "mut" / "MutMovie.mp4"
    dest_b = lib_root / "MutMovie (2023)" / "MutMovie (2023).mp4"
    _write_file(src_b, payload)
    _write_file(dest_b, payload)
    hid_b = _seed_history(src=src_b, dest=dest_b, title="MutMovie", downloader="qb", download_hash="h-mut")
    dest_b.unlink()
    qb.add_torrent(thash="h-mut", name="MutMovie.mp4", save_path=(dl_root / "mut").as_posix(), files=[{"id": 0, "name": "MutMovie.mp4", "size": len(payload), "priority": 1}], tags="H&R")

    store_b: dict[str, Any] = {}
    clock_b = [1000.0]
    mgr_b1, _ = _make_manager(helper, store=store_b, clock_box=clock_b)
    _dispatch(mgr_b1, "id:srv1", [_make_event(event_id="ev-mut", plex_path="/plex/MutMovie (2023)/MutMovie (2023).mp4", size=len(payload))])
    assert src_b.exists()

    # 等待期间同 ID 记录被重新整理改写 -> 取消清理并写入最近动态，不进需要处理
    TransferHistoryOper().update_download_hash(hid_b, "h-new-hash")
    qb.torrents["h-mut"]["tags"] = ""
    clock_b[0] += 600.0
    mgr_b2, _ = _make_manager(helper, store=store_b, clock_box=clock_b)
    mgr_b2.process_pending()
    assert src_b.exists() and "h-mut" in qb.torrents and TransferHistoryOper().get(hid_b) is not None
    assert mgr_b2.get_status().attention_items == []
    assert any("无需处理" in a.summary for a in mgr_b2.get_status().recent_activities)


def test_companions_extras_same_folder_skip_rtorrent_and_companion_history(tmp_path: Path) -> None:
    """电影字幕海报/样片特典/txt 全清；同目录有其他种子跳过步骤 4；rTorrent 止于上级；附带记录同步清。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media"
    (lib_root / "movies").mkdir(parents=True)
    (lib_root / "tv").mkdir(parents=True)
    vid = b"V" * 2000

    qb, tr = _FakeQbClient(), _FakeTrClient()
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    mgr, _ = _make_manager(helper)

    # 1. 带字幕、海报、nfo、txt、样片与特典文件夹的电影 -> 全部清干净，附带记录也清，媒体库海报不动
    save_m = dl_root / "qb-m"
    m_dir = save_m / "FullMovie"
    m_vid, m_srt, m_jpg, m_nfo, m_txt = m_dir / "FullMovie.mp4", m_dir / "FullMovie.zh.srt", m_dir / "poster.jpg", m_dir / "FullMovie.nfo", m_dir / "README.txt"
    m_sample, m_extra = m_dir / "Sample" / "sample.mp4", m_dir / "Extras" / "MakingOf.mkv"
    _write_file(m_vid, vid)
    _write_file(m_srt, b"1\n00:00:00,000 --> 00:00:01,000\nhi\n")
    _write_file(m_jpg, b"\xff\xd8\xff\xd9")
    _write_file(m_nfo, b"<movie/>")
    _write_file(m_txt, b"release notes")
    _write_file(m_sample, b"S" * 300)   # < 2000/2 且无整理记录 -> 非正片
    _write_file(m_extra, b"E" * 500)    # < 2000/2 且无整理记录 -> 非正片

    lib_m_dir = lib_root / "movies" / "FullMovie (2024)"
    d_vid, d_srt, d_jpg = lib_m_dir / "FullMovie (2024).mp4", lib_m_dir / "FullMovie (2024).zh.srt", lib_m_dir / "poster.jpg"
    _write_file(d_vid, vid)
    _write_file(d_srt, b"1\n00:00:00,000 --> 00:00:01,000\nhi\n")
    _write_file(d_jpg, b"\xff\xd8\xff\xd9")
    hid_v = _seed_history(src=m_vid, dest=d_vid, title="FullMovie", downloader="qb", download_hash="h-full")
    hid_s = _seed_history(src=m_srt, dest=d_srt, title="FullMovie")
    hid_j = _seed_history(src=m_jpg, dest=d_jpg, title="FullMovie")
    d_vid.unlink()
    d_srt.unlink()

    qb.add_torrent(
        thash="h-full", name="FullMovie", save_path=save_m.as_posix(),
        files=[
            {"id": 0, "name": "FullMovie/FullMovie.mp4", "size": len(vid), "priority": 1},
            {"id": 1, "name": "FullMovie/FullMovie.zh.srt", "size": m_srt.stat().st_size, "priority": 1},
            {"id": 2, "name": "FullMovie/poster.jpg", "size": m_jpg.stat().st_size, "priority": 1},
            {"id": 3, "name": "FullMovie/FullMovie.nfo", "size": m_nfo.stat().st_size, "priority": 1},
            {"id": 4, "name": "FullMovie/README.txt", "size": m_txt.stat().st_size, "priority": 1},
            {"id": 5, "name": "FullMovie/Sample/sample.mp4", "size": 300, "priority": 1},
            {"id": 6, "name": "FullMovie/Extras/MakingOf.mkv", "size": 500, "priority": 1},
        ],
    )
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-full", plex_path="/plex/FullMovie (2024)/FullMovie (2024).mp4", size=len(vid))])
    assert not m_dir.exists() and save_m.exists() and "h-full" not in qb.torrents
    assert TransferHistoryOper().get(hid_v) is None and TransferHistoryOper().get(hid_s) is None and TransferHistoryOper().get(hid_j) is None
    assert d_jpg.exists()  # 媒体库海报不动

    # 2. 同文件夹里还有别的种子 -> 移除第一个种子后跳过步骤 4（保留共用 tvshow.nfo 与目录）
    save_sh = dl_root / "shared-comp"
    sh_dir = save_sh / "SharedShow"
    e1, e2, shared_nfo = sh_dir / "S01E01.mp4", sh_dir / "S02E01.mp4", sh_dir / "tvshow.nfo"
    _write_file(e1, vid)
    _write_file(e2, vid + b"2")
    _write_file(shared_nfo, b"<tvshow/>")
    e1_dest = lib_root / "tv" / "SharedShow (2024)" / "Season 01" / "SharedShow - S01E01.mp4"
    _write_file(e1_dest, vid)
    _seed_history(src=e1, dest=e1_dest, mtype="电视剧", title="SharedShow", seasons="S01", episodes="E01", downloader="qb", download_hash="h-s1-only")
    e1_dest.unlink()

    qb.add_torrent(thash="h-s1-only", name="SharedShow.S01", save_path=save_sh.as_posix(), files=[{"id": 0, "name": "SharedShow/S01E01.mp4", "size": len(vid), "priority": 1}, {"id": 1, "name": "SharedShow/tvshow.nfo", "size": shared_nfo.stat().st_size, "priority": 1}])
    tr.add_torrent(thash="h-all-seasons", name="SharedShow.Complete", download_dir=save_sh.as_posix(), files=[_FakeTrFile(id=0, name="SharedShow/S02E01.mp4", size=len(vid) + 1), _FakeTrFile(id=1, name="SharedShow/tvshow.nfo", size=shared_nfo.stat().st_size)], labels=["H&R"])
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-shared-folder", plex_path="/plex/SharedShow (2024)/Season 01/SharedShow - S01E01.mp4", size=len(vid), item_type="episode", show_title="SharedShow", season=1, episode=1)])
    assert not e1.exists() and "h-s1-only" not in qb.torrents
    assert e2.exists() and shared_nfo.exists() and "h-all-seasons" in tr.torrents

    # 3. rTorrent 多文件保存目录即任务目录：移除后清掉空任务目录且上级目录保留
    rt_root = dl_root / "rt"
    rt_task = rt_root / "RtPack"
    rt_vid = rt_task / "Sub" / "RtPack.mp4"
    _write_file(rt_vid, vid)
    rt_dest = lib_root / "movies" / "RtPack (2024)" / "RtPack (2024).mp4"
    _write_file(rt_dest, vid)
    _seed_history(src=rt_vid, dest=rt_dest, title="RtPack", downloader="rt", download_hash="h-rt")
    rt_dest.unlink()

    class _FakeRt:
        def __init__(self) -> None:
            self.torrents = {"h-rt": {"hash": "h-rt", "name": "RtPack", "total_size": len(vid), "save_path": rt_task.as_posix(), "content_path": rt_task.as_posix(), "tags": "", "complete": 1}}
            self.deleted_calls: list[tuple[bool, Any]] = []
        def is_inactive(self) -> bool:
            return False
        def reconnect(self) -> None:
            pass
        def get_torrents(self, ids: Any = None, status: Any = None, tags: Any = None):
            return list(self.torrents.values()), False
        def get_files(self, tid: str):
            return [{"id": 0, "name": "Sub/RtPack.mp4", "size": len(vid), "priority": 1}] if tid in self.torrents else None
        def delete_torrents(self, delete_file: bool, ids: Any) -> bool:
            self.deleted_calls.append((delete_file, ids))
            self.torrents.pop(ids, None)
            return True

    rt = _FakeRt()
    helper.register("rt", "rtorrent", rt)
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-rt", plex_path="/plex/RtPack (2024)/RtPack (2024).mp4", size=len(vid))])
    assert not rt_task.exists() and rt_root.exists() and rt.deleted_calls == [(False, "h-rt")]


def test_history_deleted_cross_seed_unwant_remove_and_protected_retry(tmp_path: Path) -> None:
    """历史页删源收尾：整季包先设不下载、删空移除并清附带记录；共用目录有 H&R 辅种时保护附带文件，去标签后 1 小时收尾。"""
    dl_root = tmp_path / "dl"
    save_dir = dl_root / "shared"
    pack = save_dir / "HistSeason.S01"
    e1, e2, jpg = pack / "E01.mp4", pack / "E02.mp4", pack / "poster.jpg"
    _write_file(e2, b"E" * 1000)
    _write_file(jpg, b"poster")
    lib_jpg = tmp_path / "media" / "tv" / "HistSeason" / "poster.jpg"
    _write_file(lib_jpg, b"poster")
    hid_jpg = _seed_history(src=jpg, dest=lib_jpg, mtype="电视剧", title="HistSeason")

    qb, tr = _FakeQbClient(), _FakeTrClient()
    qb.add_torrent(thash="h-hs-qb", name="HistSeason.S01", save_path=save_dir.as_posix(), files=[{"id": 0, "name": "HistSeason.S01/E01.mp4", "size": 1000, "priority": 1}, {"id": 1, "name": "HistSeason.S01/E02.mp4", "size": 1000, "priority": 1}, {"id": 2, "name": "HistSeason.S01/poster.jpg", "size": 6, "priority": 1}])
    tr.add_torrent(thash="h-hs-tr", name="HistSeason.S01", download_dir=save_dir.as_posix(), files=[_FakeTrFile(id=0, name="HistSeason.S01/E01.mp4", size=1000), _FakeTrFile(id=1, name="HistSeason.S01/E02.mp4", size=1000), _FakeTrFile(id=2, name="HistSeason.S01/poster.jpg", size=6)], labels=["H&R"])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    clock_box = [10000.0]
    mgr, _ = _make_manager(helper, clock_box=clock_box)

    assert mgr.enqueue_history_deleted({"history_id": 1, "src": e1.as_posix(), "src_storage": "local", "source_status": "not_requested"}) is False
    assert mgr.enqueue_history_deleted({"history_id": 2, "src": e1.as_posix(), "src_storage": "local", "source_status": "failed"}) is False
    assert mgr.enqueue_history_deleted({
        "history_id": 101, "src": e1.as_posix(), "src_storage": "local",
        "dest": "/media/tv/HistSeason (2024)/Season 01/HistSeason - S01E01.mp4", "dest_storage": "local",
        "download_hash": "h-hs-qb", "source_status": "deleted", "history_deleted": True,
    }) is True
    mgr.process_pending()
    assert qb.set_files_calls == [("h-hs-qb", [0], 0)] and tr.unwanted_calls == []
    assert "h-hs-qb" in qb.torrents and "h-hs-tr" in tr.torrents and jpg.exists()

    # 删完最后一集 E02（source_status=already_missing 与 deleted 同样清理辅种）：无标签 qB 移除，H&R 留在同目录保护 poster.jpg
    e2.unlink()
    assert mgr.enqueue_history_deleted({
        "history_id": 102, "src": e2.as_posix(), "src_storage": "local",
        "dest": "/media/tv/HistSeason (2024)/Season 01/HistSeason - S01E02.mp4", "dest_storage": "local",
        "download_hash": "h-hs-qb", "source_status": "already_missing", "history_deleted": True,
    }) is True
    mgr.process_pending()
    assert "h-hs-qb" not in qb.torrents and "h-hs-tr" in tr.torrents and jpg.exists()

    # 去掉 H&R 并推进 1 小时 -> TR 也移除、poster.jpg 删掉、空目录清掉、poster 整理记录清掉；动态标题显示「剧名 · 第 1 季」与年份
    tr.torrents["h-hs-tr"].labels = []
    clock_box[0] += 3600.0
    mgr.process_pending()
    assert not jpg.exists() and not pack.exists() and tr.torrents == {} and TransferHistoryOper().get(hid_jpg) is None and lib_jpg.exists()
    hs_acts = [a for a in mgr.get_status().recent_activities if a.kind == "history_source_cleanup"]
    assert hs_acts and hs_acts[0].title == "HistSeason · 第 1 季" and hs_acts[0].year == 2024 and hs_acts[0].media_type == "tv"

    # 电影历史删源（记录已删，仅带原始文件名 src 与整理目标 dest）：动态显示作品名与年份而非原始文件名；无任何线索时退回文件名
    arr_src = save_dir / "Arrival.2016.1080p.WEB-DL-LAB.mp4"
    qb.add_torrent(thash="h-arr", name="Arrival.2016", save_path=save_dir.as_posix(), files=[{"id": 0, "name": "Arrival.2016.1080p.WEB-DL-LAB.mp4", "size": 500, "priority": 1}])
    assert mgr.enqueue_history_deleted({
        "history_id": 103, "src": arr_src.as_posix(), "src_storage": "local",
        "dest": "/media/movies/Arrival (2016)/Arrival (2016).mp4", "dest_storage": "local",
        "download_hash": "h-arr", "source_status": "deleted", "history_deleted": True,
    }) is True
    raw_src = save_dir / "RawOnly.1080p.mp4"
    qb.add_torrent(thash="h-raw", name="RawOnly", save_path=save_dir.as_posix(), files=[{"id": 0, "name": "RawOnly.1080p.mp4", "size": 500, "priority": 1}])
    assert mgr.enqueue_history_deleted({
        "history_id": 104, "src": raw_src.as_posix(), "src_storage": "local",
        "download_hash": "h-raw", "source_status": "deleted", "history_deleted": True,
    }) is True
    mgr.process_pending()
    by_act_title = {a.title: a for a in mgr.get_status().recent_activities if a.kind == "history_source_cleanup"}
    assert "Arrival" in by_act_title and by_act_title["Arrival"].year == 2016 and by_act_title["Arrival"].media_type == "movie"
    assert "RawOnly.1080p.mp4" in by_act_title


def test_kept_torrent_unwants_after_unlink_retries_and_no_repeat_on_restart(tmp_path: Path) -> None:
    """保留种子先删文件再设不下载，失败走重试，已划掉项重启不重复调用；最后一集移除不再设不下载。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "tv"
    lib_root.mkdir(parents=True)
    pack = dl_root / "shared" / "UnwantShow.S01"
    e1, e2 = pack / "E01.mp4", pack / "E02.mp4"
    _write_file(e1, b"ep1-body-123456")
    _write_file(e2, b"ep2-body-abcdef")
    d1 = lib_root / "UnwantShow (2025)" / "Season 01" / "UnwantShow - S01E01.mp4"
    d2 = lib_root / "UnwantShow (2025)" / "Season 01" / "UnwantShow - S01E02.mp4"
    d1.parent.mkdir(parents=True, exist_ok=True)
    os.link(e1, d1)
    os.link(e2, d2)
    h1 = _seed_history(src=e1, dest=d1, mtype="电视剧", title="UnwantShow", seasons="S01", episodes="E01", downloader="qb", download_hash="h-uw-qb")
    h2 = _seed_history(src=e2, dest=d2, mtype="电视剧", title="UnwantShow", seasons="S01", episodes="E02", downloader="qb", download_hash="h-uw-qb")

    qb, tr = _FakeQbClient(), _FakeTrClient()
    qb.add_torrent(thash="h-uw-qb", name="UnwantShow.S01", save_path=(dl_root / "shared").as_posix(), files=[{"id": 0, "name": "UnwantShow.S01/E01.mp4", "size": e1.stat().st_size, "priority": 1}, {"id": 1, "name": "UnwantShow.S01/E02.mp4", "size": e2.stat().st_size, "priority": 1}])
    tr.add_torrent(thash="h-uw-tr", name="UnwantShow.S01", download_dir=(dl_root / "shared").as_posix(), files=[_FakeTrFile(id=0, name="UnwantShow.S01/E01.mp4", size=e1.stat().st_size), _FakeTrFile(id=1, name="UnwantShow.S01/E02.mp4", size=e2.stat().st_size)])

    seen_exists: list[bool] = []
    qb.on_set_files = lambda _h, _ids, _p: seen_exists.append(e1.exists())
    tr.on_unwanted = lambda _h, _ids: seen_exists.append(e1.exists())
    tr.fail_unwanted = True

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    clock_box = [20000.0]
    mgr, store = _make_manager(helper, clock_box=clock_box)

    d1.unlink()
    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-uw-1", plex_path="/plex/UnwantShow (2025)/Season 01/UnwantShow - S01E01.mp4", size=e1.stat().st_size, item_type="episode", show_title="UnwantShow", season=1, episode=1)])
    assert not e1.exists() and seen_exists and all(v is False for v in seen_exists)
    assert qb.set_files_calls == [("h-uw-qb", [0], 0)] and tr.unwanted_calls == [("h-uw-tr", [0])]
    assert TransferHistoryOper().get(h1) is not None

    tr.fail_unwanted = False
    clock_box[0] += 60.0
    mgr2, _ = _make_manager(helper, store=store, clock_box=clock_box)
    mgr2.process_pending()
    assert qb.set_files_calls == [("h-uw-qb", [0], 0)] and len(tr.unwanted_calls) == 2
    assert TransferHistoryOper().get(h1) is None

    d2.unlink()
    _dispatch(mgr2, "id:srv1", [_make_event(event_id="ev-uw-2", plex_path="/plex/UnwantShow (2025)/Season 01/UnwantShow - S01E02.mp4", size=e2.stat().st_size, item_type="episode", show_title="UnwantShow", season=1, episode=2)])
    assert not e2.exists() and not pack.exists() and qb.torrents == {} and tr.torrents == {} and TransferHistoryOper().get(h2) is None
    assert qb.set_files_calls == [("h-uw-qb", [0], 0)] and len(tr.unwanted_calls) == 2


def test_completion_guard_qb_tr_rtorrent(tmp_path: Path) -> None:
    """三种下载器统一规则：无完成时间且仍有剩余才算没下完；用已有文件添加的 100% 辅种（无完成时间但剩余为 0）照常放行。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "tv"
    lib_root.mkdir(parents=True)

    # 1. 曾下完过（有完成时间，校验缺块后 stalledDL）-> 放行删 E02 并设不下载
    pack_ok = dl_root / "ok" / "RecheckShow.S01"
    ok_e2, ok_e3 = pack_ok / "E02.mp4", pack_ok / "E03.mp4"
    _write_file(ok_e2, b"ok-e2-bytes")
    _write_file(ok_e3, b"ok-e3-bytes")
    d_ok2 = lib_root / "RecheckShow (2025)" / "Season 01" / "RecheckShow - S01E02.mp4"
    _write_file(d_ok2, b"ok-e2-bytes")
    hid_ok2 = _seed_history(src=ok_e2, dest=d_ok2, mtype="电视剧", title="RecheckShow", seasons="S01", episodes="E02", downloader="qb", download_hash="h-ok-qb")
    d_ok2.unlink()

    # 2. 用已有文件直接校验做种的 TR/qB 辅种（doneDate=0 / completion_on=0 且剩余字节为 0）-> 放行清理
    exist_src = dl_root / "exist" / "ExistingCross.mp4"
    _write_file(exist_src, b"existing-cross-seed")
    exist_dest = lib_root / "ExistingCross (2025)" / "ExistingCross (2025).mp4"
    _write_file(exist_dest, b"existing-cross-seed")
    hid_exist = _seed_history(src=exist_src, dest=exist_dest, title="ExistingCross", downloader="tr", download_hash="h-tr-exist")
    exist_dest.unlink()

    qb, tr = _FakeQbClient(), _FakeTrClient()
    qb.add_torrent(thash="h-ok-qb", name="RecheckShow.S01", save_path=(dl_root / "ok").as_posix(), files=[{"id": 0, "name": "RecheckShow.S01/E01.mp4", "size": 100, "priority": 0}, {"id": 1, "name": "RecheckShow.S01/E02.mp4", "size": ok_e2.stat().st_size, "priority": 1}, {"id": 2, "name": "RecheckShow.S01/E03.mp4", "size": ok_e3.stat().st_size, "priority": 1}], state="stalledDL", progress=0.996, amount_left=16384, completion_on=1700030000)
    tr.add_torrent(thash="h-ok-tr", name="RecheckShow.S01", download_dir=(dl_root / "ok").as_posix(), files=[_FakeTrFile(id=0, name="RecheckShow.S01/E01.mp4", size=100, selected=False), _FakeTrFile(id=1, name="RecheckShow.S01/E02.mp4", size=ok_e2.stat().st_size), _FakeTrFile(id=2, name="RecheckShow.S01/E03.mp4", size=ok_e3.stat().st_size)], status="downloading", percent_done=0.996, left_until_done=16384, done_date=datetime.fromtimestamp(1700030000, tz=timezone.utc))
    tr.add_torrent(thash="h-tr-exist", name="ExistingCross.mp4", download_dir=(dl_root / "exist").as_posix(), files=[_FakeTrFile(id=0, name="ExistingCross.mp4", size=exist_src.stat().st_size)], percent_done=1.0, left_until_done=0, done_date=0)
    qb.add_torrent(thash="h-qb-exist", name="ExistingCross.mp4", save_path=(dl_root / "exist").as_posix(), files=[{"id": 0, "name": "ExistingCross.mp4", "size": exist_src.stat().st_size, "priority": 1}], progress=1.0, amount_left=0, completion_on=0)

    # 3. 无完成时间且仍有剩余字节（qB / TR / rTorrent）-> 拦住
    nv_e1 = dl_root / "never" / "NeverShow.S01" / "E01.mp4"
    _write_file(nv_e1, b"nv-e1-bytes")
    d_nv1 = lib_root / "NeverShow (2025)" / "Season 01" / "NeverShow - S01E01.mp4"
    _write_file(d_nv1, b"nv-e1-bytes")
    hid_nv1 = _seed_history(src=nv_e1, dest=d_nv1, mtype="电视剧", title="NeverShow", seasons="S01", episodes="E01", downloader="qb", download_hash="h-nv-qb")
    d_nv1.unlink()
    qb.add_torrent(thash="h-nv-qb", name="NeverShow.S01", save_path=(dl_root / "never").as_posix(), files=[{"id": 0, "name": "NeverShow.S01/E01.mp4", "size": nv_e1.stat().st_size, "priority": 1}], state="error", progress=0.2, amount_left=4000, completion_on=-1)

    tr_nv = dl_root / "tr-never" / "TrNever.mp4"
    _write_file(tr_nv, b"tr-never-bytes")
    d_tr_nv = lib_root / "TrNever (2025)" / "TrNever (2025).mp4"
    _write_file(d_tr_nv, b"tr-never-bytes")
    hid_tr_nv = _seed_history(src=tr_nv, dest=d_tr_nv, title="TrNever", downloader="tr", download_hash="h-tr-nv")
    d_tr_nv.unlink()
    tr.add_torrent(thash="h-tr-nv", name="TrNever.mp4", download_dir=(dl_root / "tr-never").as_posix(), files=[_FakeTrFile(id=0, name="TrNever.mp4", size=tr_nv.stat().st_size)], status="downloading", percent_done=0.5, left_until_done=500, done_date=0)

    rt_e1 = dl_root / "rt" / "RtInc.S01" / "E01.mp4"
    _write_file(rt_e1, b"rt-e1-bytes")
    d_rt1 = lib_root / "RtInc (2025)" / "Season 01" / "RtInc - S01E01.mp4"
    _write_file(d_rt1, b"rt-e1-bytes")
    hid_rt1 = _seed_history(src=rt_e1, dest=d_rt1, mtype="电视剧", title="RtInc", seasons="S01", episodes="E01", downloader="rt", download_hash="h-rt-inc")
    d_rt1.unlink()

    class _FakeRtInc:
        def is_inactive(self) -> bool:
            return False
        def reconnect(self) -> None:
            pass
        def get_torrents(self, ids: Any = None, status: Any = None, tags: Any = None):
            return [{"hash": "h-rt-inc", "name": "RtInc.S01", "total_size": rt_e1.stat().st_size, "save_path": rt_e1.parent.as_posix(), "content_path": rt_e1.parent.as_posix(), "tags": "", "complete": 0}], False
        def get_files(self, tid: str):
            return [{"id": 0, "name": "E01.mp4", "size": rt_e1.stat().st_size, "priority": 1}]

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    helper.register("rt", "rtorrent", _FakeRtInc())
    mgr, _ = _make_manager(helper)

    _dispatch(mgr, "id:srv1", [
        _make_event(event_id="ev-ok2", plex_path="/plex/RecheckShow (2025)/Season 01/RecheckShow - S01E02.mp4", size=ok_e2.stat().st_size, item_type="episode", show_title="RecheckShow", season=1, episode=2),
        _make_event(event_id="ev-exist", plex_path="/plex/ExistingCross (2025)/ExistingCross (2025).mp4", size=exist_src.stat().st_size),
        _make_event(event_id="ev-nv1", plex_path="/plex/NeverShow (2025)/Season 01/NeverShow - S01E01.mp4", size=nv_e1.stat().st_size, item_type="episode", show_title="NeverShow", season=1, episode=1),
        _make_event(event_id="ev-tr-nv", plex_path="/plex/TrNever (2025)/TrNever (2025).mp4", size=tr_nv.stat().st_size),
        _make_event(event_id="ev-rt1", plex_path="/plex/RtInc (2025)/Season 01/RtInc - S01E01.mp4", size=rt_e1.stat().st_size, item_type="episode", show_title="RtInc", season=1, episode=1),
    ])
    assert not ok_e2.exists() and ok_e3.exists() and TransferHistoryOper().get(hid_ok2) is None
    assert qb.set_files_calls == [("h-ok-qb", [1], 0)] and tr.unwanted_calls == [("h-ok-tr", [1])]
    assert not exist_src.exists() and "h-tr-exist" not in tr.torrents and "h-qb-exist" not in qb.torrents and TransferHistoryOper().get(hid_exist) is None
    assert nv_e1.exists() and TransferHistoryOper().get(hid_nv1) is not None
    assert tr_nv.exists() and TransferHistoryOper().get(hid_tr_nv) is not None
    assert rt_e1.exists() and TransferHistoryOper().get(hid_rt1) is not None


def test_missing_size_matches_by_path_on_dest_and_source(tmp_path: Path) -> None:
    """两边都有大小才比大小，事件或记录任一侧缺大小时按路径匹配并清理源文件。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)

    # Case A: 事件缺 part_size=None，记录有大小 -> 按路径匹配并清理
    s1 = dl_root / "m1" / "NoEventSize.mp4"
    d1 = lib_root / "NoEventSize (2020)" / "NoEventSize (2020).mp4"
    _write_file(s1, b"event-no-size-bytes")
    _write_file(d1, b"event-no-size-bytes")
    hid1 = _seed_history(src=s1, dest=d1, title="NoEventSize", downloader="qb", download_hash="h-ns1")
    d1.unlink()

    # Case B: 旧记录 src_fileitem / dest_fileitem 都缺大小 -> 按路径匹配且源文件按路径清理
    s2 = dl_root / "m2" / "NoRecSize.mp4"
    d2 = lib_root / "NoRecSize (2018)" / "NoRecSize (2018).mp4"
    _write_file(s2, b"rec-no-size-bytes-12345")
    _write_file(d2, b"rec-no-size-bytes-12345")
    hid2 = _seed_history(
        src=s2,
        dest=d2,
        src_fileitem={"storage": "local", "path": s2.as_posix()},
        dest_fileitem={"storage": "local", "path": d2.as_posix()},
        title="NoRecSize",
        downloader="qb",
        download_hash="h-ns2",
    )
    d2.unlink()

    # Case C: 两边都有大小但不同 -> 依然拦住不删
    s3 = dl_root / "m3" / "BothSizeDiff.mp4"
    d3 = lib_root / "BothSizeDiff (2021)" / "BothSizeDiff (2021).mp4"
    _write_file(s3, b"original-10")
    _write_file(d3, b"original-10")
    hid3 = _seed_history(src=s3, dest=d3, title="BothSizeDiff", downloader=None, download_hash=None)
    d3.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-ns1", name="NoEventSize.mp4", save_path=(dl_root / "m1").as_posix(), files=[{"id": 0, "name": "NoEventSize.mp4", "size": s1.stat().st_size, "priority": 1}])
    qb.add_torrent(thash="h-ns2", name="NoRecSize.mp4", save_path=(dl_root / "m2").as_posix(), files=[{"id": 0, "name": "NoRecSize.mp4", "size": s2.stat().st_size, "priority": 1}])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper, roots=[dl_root.as_posix(), lib_root.as_posix()])

    _dispatch(mgr, "id:srv1", [
        _make_event(event_id="ev-ns1", plex_path="/plex/NoEventSize (2020)/NoEventSize (2020).mp4", size=None),
        _make_event(event_id="ev-ns2", plex_path="/plex/NoRecSize (2018)/NoRecSize (2018).mp4", size=s2.stat().st_size),
        _make_event(event_id="ev-ns3", plex_path="/plex/BothSizeDiff (2021)/BothSizeDiff (2021).mp4", size=9999),
    ])
    assert not s1.exists() and "h-ns1" not in qb.torrents and TransferHistoryOper().get(hid1) is None
    assert not s2.exists() and "h-ns2" not in qb.torrents and TransferHistoryOper().get(hid2) is None
    assert s3.exists() and TransferHistoryOper().get(hid3) is not None


def test_drop_mount_checks_root_only_and_allows_empty_intermediate_dirs(tmp_path: Path) -> None:
    """掉盘边界：中间文件夹空了不算掉盘；媒体库根目录读不到或下载根目录为空且无匹配设备号才算掉盘。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    unreadable_lib = tmp_path / "unmounted-lib"  # 根目录不存在（读不到）
    (dl_root / "other").mkdir(parents=True)
    (dl_root / "other" / "keep.bin").write_bytes(b"alive")
    (lib_root / "OtherMovie (2020)").mkdir(parents=True)

    # 1. 中间文件夹 SubCat/EmptyMid 空了，但根目录 dl_root 与 lib_root 非空可读 -> 正常清理
    src = dl_root / "SubCat" / "EmptyMid" / "Mid.mp4"
    dest = lib_root / "SubCat" / "Mid (2024)" / "Mid (2024).mp4"
    _write_file(src, b"mid-bytes")
    _write_file(dest, b"mid-bytes")
    hid = _seed_history(src=src, dest=dest, title="Mid", downloader=None, download_hash=None)
    dest.unlink()
    dest.parent.rmdir()  # lib_root/SubCat 现在是空中间文件夹
    src.unlink()
    src.parent.rmdir()   # dl_root/SubCat 现在也是空中间文件夹

    # 2. 媒体库根目录读不到（未挂载）-> 拦住并等待重试
    src_drop = dl_root / "drop" / "DropLib.mp4"
    _write_file(src_drop, b"drop-lib-bytes")
    dest_drop = unreadable_lib / "DropLib (2024)" / "DropLib (2024).mp4"
    hid_drop = _seed_history(
        src=src_drop,
        dest=dest_drop,
        dest_fileitem={"storage": "local", "path": dest_drop.as_posix(), "size": src_drop.stat().st_size},
        title="DropLib",
        downloader=None,
        download_hash=None,
    )

    helper = _FakeDownloaderHelper()
    mgr, _ = _make_manager(helper, roots=[dl_root.as_posix(), lib_root.as_posix(), unreadable_lib.as_posix()])
    _dispatch(mgr, "id:srv1", [
        _make_event(event_id="ev-mid-empty", plex_path="/plex/Mid (2024)/Mid (2024).mp4", size=len(b"mid-bytes")),
        _make_event(event_id="ev-drop-lib", plex_path="/plex/DropLib (2024)/DropLib (2024).mp4", size=src_drop.stat().st_size),
    ])
    assert TransferHistoryOper().get(hid) is None
    assert src_drop.exists() and TransferHistoryOper().get(hid_drop) is not None
    assert len(mgr.get_status().tasks) == 1


def test_empty_media_root_allowed_and_empty_download_root_checks_dev(tmp_path: Path) -> None:
    """删本地时媒体库根目录为空放行，删 STRM 时本地媒体库根目录为空须核对磁盘编号；下载根目录为空同样核对磁盘编号。"""
    only_lib = tmp_path / "only-lib"
    strm_empty_lib = tmp_path / "strm-empty-lib"
    only_dl_same = tmp_path / "only-dl-same"
    only_dl_diff = tmp_path / "only-dl-diff"
    only_dl_nodev = tmp_path / "only-dl-nodev"
    for d in (only_lib, strm_empty_lib, only_dl_same, only_dl_diff, only_dl_nodev):
        d.mkdir()
    same_dev = os.stat(only_dl_same).st_dev
    strm_lib_dev = os.stat(strm_empty_lib).st_dev
    payload = b"single-movie-bytes"

    # A. 删本地：媒体库根目录 only_lib 完全为空 -> 放行清理
    src_a = tmp_path / "dl-keep" / "OnlyFilm" / "OnlyFilm.mp4"
    _write_file(src_a, payload)
    dest_a = only_lib / "OnlyFilm (2024)" / "OnlyFilm (2024).mp4"
    _write_file(dest_a, payload)
    hid_a = _seed_history(src=src_a, dest=dest_a, title="OnlyFilm", downloader="qb", download_hash="h-only-a")
    dest_a.unlink()
    dest_a.parent.rmdir()
    assert list(only_lib.iterdir()) == []

    # B. 删 STRM 指向空本地媒体库根目录：设备号一致放行，设备号不一致按掉盘等待
    src_se_ok = tmp_path / "dl-keep" / "StrmDevOk.mp4"
    src_se_bad = tmp_path / "dl-keep" / "StrmDevBad.mp4"
    _write_file(src_se_ok, payload)
    _write_file(src_se_bad, payload)
    hid_se_ok = _seed_history(
        src=src_se_ok,
        dest=strm_empty_lib / "StrmDevOk (2024)" / "StrmDevOk (2024).mp4",
        dest_fileitem={"storage": "local", "path": (strm_empty_lib / "StrmDevOk (2024)" / "StrmDevOk (2024).mp4").as_posix(), "size": len(payload), "fileid": f"{strm_lib_dev}:11"},
        title="StrmDevOk", downloader=None, download_hash=None, add_download_file=False,
    )
    hid_se_bad = _seed_history(
        src=src_se_bad,
        dest=strm_empty_lib / "StrmDevBad (2024)" / "StrmDevBad (2024).mp4",
        dest_fileitem={"storage": "local", "path": (strm_empty_lib / "StrmDevBad (2024)" / "StrmDevBad (2024).mp4").as_posix(), "size": len(payload), "fileid": f"{strm_lib_dev + 88888}:11"},
        title="StrmDevBad", downloader=None, download_hash=None, add_download_file=False,
    )

    # C. 下载根目录 only_dl_same 为空，记录磁盘编号一致 -> 放行清记录
    src_b = only_dl_same / "SameDev.mp4"
    dest_b = only_lib / "SameDev (2024)" / "SameDev (2024).mp4"
    hid_b = _seed_history(
        src=src_b, dest=dest_b,
        src_fileitem={"storage": "local", "path": src_b.as_posix(), "size": len(payload), "fileid": f"{same_dev}:12345"},
        dest_fileitem={"storage": "local", "path": dest_b.as_posix(), "size": len(payload)},
        title="SameDev", downloader=None, download_hash=None, add_download_file=False,
    )

    # D. 下载根目录为空且磁盘编号不一致或缺少记录 -> 暂停等待
    src_c = only_dl_diff / "DiffDev.mp4"
    dest_c = only_lib / "DiffDev (2024)" / "DiffDev (2024).mp4"
    hid_c = _seed_history(
        src=src_c, dest=dest_c,
        src_fileitem={"storage": "local", "path": src_c.as_posix(), "size": len(payload), "fileid": f"{same_dev + 99999}:1"},
        dest_fileitem={"storage": "local", "path": dest_c.as_posix(), "size": len(payload)},
        title="DiffDev", downloader=None, download_hash=None, add_download_file=False,
    )
    src_d = only_dl_nodev / "NoDev.mp4"
    dest_d = only_lib / "NoDev (2024)" / "NoDev (2024).mp4"
    hid_d = _seed_history(
        src=src_d, dest=dest_d,
        src_fileitem={"storage": "local", "path": src_d.as_posix(), "size": len(payload)},
        dest_fileitem={"storage": "local", "path": dest_d.as_posix(), "size": len(payload)},
        title="NoDev", downloader=None, download_hash=None, add_download_file=False,
    )

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-only-a", name="OnlyFilm", save_path=(tmp_path / "dl-keep").as_posix(), files=[{"id": 0, "name": "OnlyFilm/OnlyFilm.mp4", "size": len(payload), "priority": 1}])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(
        helper,
        roots=[only_lib.as_posix(), strm_empty_lib.as_posix(), (tmp_path / "dl-keep").as_posix(), only_dl_same.as_posix(), only_dl_diff.as_posix(), only_dl_nodev.as_posix()],
    )

    _dispatch(mgr, "id:srv1", [
        _make_event(event_id="ev-only-a", plex_path="/plex/OnlyFilm (2024)/OnlyFilm (2024).mp4", size=len(payload)),
        _make_event(event_id="ev-se-ok", plex_path="/plex/strm/StrmDevOk (2024)/StrmDevOk (2024).strm", size=None, kind="strm"),
        _make_event(event_id="ev-se-bad", plex_path="/plex/strm/StrmDevBad (2024)/StrmDevBad (2024).strm", size=None, kind="strm"),
        _make_event(event_id="ev-only-b", plex_path="/plex/SameDev (2024)/SameDev (2024).mp4", size=len(payload)),
        _make_event(event_id="ev-only-c", plex_path="/plex/DiffDev (2024)/DiffDev (2024).mp4", size=len(payload)),
        _make_event(event_id="ev-only-d", plex_path="/plex/NoDev (2024)/NoDev (2024).mp4", size=len(payload)),
    ])
    assert not src_a.exists() and "h-only-a" not in qb.torrents and TransferHistoryOper().get(hid_a) is None
    assert not src_se_ok.exists() and TransferHistoryOper().get(hid_se_ok) is None
    assert src_se_bad.exists() and TransferHistoryOper().get(hid_se_bad) is not None
    assert TransferHistoryOper().get(hid_b) is None
    assert TransferHistoryOper().get(hid_c) is not None and TransferHistoryOper().get(hid_d) is not None
    assert len(mgr.get_status().tasks) == 3


def test_strm_delete_in_separate_library_skips_silently_when_local_record_present(tmp_path: Path) -> None:
    """分库删 STRM 且对上的成功记录里有本地目标仍在磁盘时，不动源与种，安静结束不进需要处理也不进动态。"""
    dl_root = tmp_path / "dl"
    local_lib = tmp_path / "media" / "local" / "movies"
    local_lib.mkdir(parents=True)
    payload = b"separate-lib-video-bytes"

    # Case A: 只有本地一条整理记录（本地目标仍在磁盘）
    s_a = dl_root / "a" / "OnlyLocalRec.mp4"
    d_a = local_lib / "OnlyLocalRec (2024)" / "OnlyLocalRec (2024).mp4"
    _write_file(s_a, payload)
    _write_file(d_a, payload)
    hid_a = _seed_history(src=s_a, dest=d_a, title="OnlyLocalRec", downloader="qb", download_hash="h-sep-a")

    # Case B: 同时存在本地记录（目标仍在磁盘）与网盘 u115 记录
    s_b_loc = dl_root / "b-loc" / "BothRecs.mp4"
    s_b_cloud = dl_root / "b-cloud" / "BothRecs.mkv"
    d_b_loc = local_lib / "BothRecs (2024)" / "BothRecs (2024).mp4"
    _write_file(s_b_loc, payload)
    _write_file(s_b_cloud, payload)
    _write_file(d_b_loc, payload)
    hid_b_loc = _seed_history(src=s_b_loc, dest=d_b_loc, title="BothRecs", downloader="qb", download_hash="h-sep-b-loc")
    hid_b_cloud = _seed_history(
        src=s_b_cloud,
        dest=Path("/115/movies/BothRecs (2024)/BothRecs (2024).mkv"),
        dest_storage="u115",
        dest_fileitem={"storage": "u115", "path": "/115/movies/BothRecs (2024)/BothRecs (2024).mkv", "size": len(payload)},
        title="BothRecs", downloader="qb", download_hash="h-sep-b-cloud",
    )

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-sep-a", name="OnlyLocalRec.mp4", save_path=(dl_root / "a").as_posix(), files=[{"id": 0, "name": "OnlyLocalRec.mp4", "size": len(payload), "priority": 1}])
    qb.add_torrent(thash="h-sep-b-loc", name="BothRecs.mp4", save_path=(dl_root / "b-loc").as_posix(), files=[{"id": 0, "name": "BothRecs.mp4", "size": len(payload), "priority": 1}])
    qb.add_torrent(thash="h-sep-b-cloud", name="BothRecs.mkv", save_path=(dl_root / "b-cloud").as_posix(), files=[{"id": 0, "name": "BothRecs.mkv", "size": len(payload), "priority": 1}])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper, roots=[dl_root.as_posix(), local_lib.as_posix()])

    # 分库删 STRM 时 Cirvel 的 remaining_parts 为空
    _dispatch(mgr, "id:srv1", [
        _make_event(event_id="ev-sep-a", plex_path="/plex/strm/OnlyLocalRec (2024)/OnlyLocalRec (2024).strm", size=None, kind="strm", remaining_parts=[]),
        _make_event(event_id="ev-sep-b", plex_path="/plex/strm/BothRecs (2024)/BothRecs (2024).strm", size=len(payload), kind="strm", remaining_parts=[]),
    ])
    assert s_a.exists() and d_a.exists() and "h-sep-a" in qb.torrents and TransferHistoryOper().get(hid_a) is not None
    assert s_b_loc.exists() and s_b_cloud.exists() and d_b_loc.exists()
    assert "h-sep-b-loc" in qb.torrents and "h-sep-b-cloud" in qb.torrents
    assert TransferHistoryOper().get(hid_b_loc) is not None and TransferHistoryOper().get(hid_b_cloud) is not None
    status = mgr.get_status()
    assert status.tasks == [] and status.attention_items == [] and status.recent_activities == []


def test_season_pack_keep_records_remaining_videos_in_recent_without_attention(tmp_path: Path) -> None:
    """整季包删一集留种不进需要处理，剩余视频名称写入本次最近动态。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "tv"
    lib_root.mkdir(parents=True)
    pack = dl_root / "qb" / "MultiEp.S01"
    eps = ["E01.mp4", "E02.mp4", "E03.mp4", "E04.mp4", "E05.mp4"]
    files = []
    for idx, name in enumerate(eps):
        p = pack / name
        _write_file(p, f"body-{idx}".encode() * 200)
        files.append({"id": idx, "name": f"MultiEp.S01/{name}", "size": p.stat().st_size, "priority": 1})
    d1 = lib_root / "MultiEp (2025)" / "Season 01" / "MultiEp - S01E01.mp4"
    _write_file(d1, (pack / "E01.mp4").read_bytes())
    _seed_history(src=pack / "E01.mp4", dest=d1, mtype="电视剧", title="MultiEp", seasons="S01", episodes="E01", downloader="qb", download_hash="h-mep")
    d1.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-mep", name="MultiEp.S01", save_path=(dl_root / "qb").as_posix(), files=files)
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper, roots=[dl_root.as_posix(), lib_root.as_posix()])

    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-mep-1", plex_path="/plex/MultiEp (2025)/Season 01/MultiEp - S01E01.mp4", size=files[0]["size"], item_type="episode", show_title="MultiEp", season=1, episode=1)])
    status = mgr.get_status()
    assert status.attention_items == []
    assert len(status.recent_activities) == 1
    summary = status.recent_activities[0].summary
    assert "E02.mp4" in summary and "E03.mp4" in summary and "E04.mp4" in summary and "4 个视频" in summary


def test_history_deleted_cleans_rule4_cross_seed_copy_via_download_deleted_snapshot(tmp_path: Path) -> None:
    """历史页删源时，也按主种快照的名称与总字节数清理别处的另存辅种（含逐集与保护标签）。"""
    dl_root = tmp_path / "dl"
    qb_pack = dl_root / "qb" / "CrossShow.S01"
    tr_pack = dl_root / "tr-copy" / "CrossShow.S01"
    hr_pack = dl_root / "tr-hr" / "CrossShow.S01"
    e1_bytes, e2_bytes = b"1" * 1200, b"2" * 1800

    qb_pack.mkdir(parents=True)
    _write_file(tr_pack / "E01.mp4", e1_bytes)
    _write_file(tr_pack / "E02.mp4", e2_bytes)
    _write_file(hr_pack / "E01.mp4", e1_bytes)
    _write_file(hr_pack / "E02.mp4", e2_bytes)

    tr = _FakeTrClient()
    tr.add_torrent(
        thash="h-tr-r4", name="CrossShow.S01", download_dir=(dl_root / "tr-copy").as_posix(),
        files=[_FakeTrFile(id=0, name="CrossShow.S01/E01.mp4", size=1200), _FakeTrFile(id=1, name="CrossShow.S01/E02.mp4", size=1800)],
        total_size=3000,
    )
    tr.add_torrent(
        thash="h-tr-hr", name="CrossShow.S01", download_dir=(dl_root / "tr-hr").as_posix(),
        files=[_FakeTrFile(id=0, name="CrossShow.S01/E01.mp4", size=1200), _FakeTrFile(id=1, name="CrossShow.S01/E02.mp4", size=1800)],
        total_size=3000, labels=["H&R"],
    )
    helper = _FakeDownloaderHelper()
    helper.register("tr", "transmission", tr)
    clock_box = [5000.0]
    mgr, _ = _make_manager(helper, clock_box=clock_box, roots=[dl_root.as_posix()])

    # MoviePilot 删 E01 时先移除 qB 主种并发出 DownloadDeleted 快照，再发出 HistoryDeleted
    mgr.record_download_deleted({
        "hash": "h-qb-main",
        "torrents": [{
            "downloader": "qb", "hash": "h-qb-main", "title": "CrossShow.S01", "size": 3000,
            "save_path": (dl_root / "qb").as_posix(), "content_path": qb_pack.as_posix(),
        }],
    })
    # 历史记录里还有同主种未删集时优先从整理记录取作品名、年份与海报，后续同批集数复用已有元数据
    _seed_history(
        src=qb_pack / "E02.mp4", dest=tmp_path / "media" / "tv" / "CrossShow (2023)" / "Season 01" / "E02.mp4",
        mtype="电视剧", title="CrossShow", year="2023", seasons="S01", episodes="E02",
        image="https://image.tmdb.org/t/p/w500/cross.jpg", downloader="qb", download_hash="h-qb-main",
    )
    assert mgr.enqueue_history_deleted({
        "history_id": 501, "src": (qb_pack / "E01.mp4").as_posix(), "src_storage": "local",
        "src_fileitem": {"size": 1200}, "download_hash": "h-qb-main", "source_status": "deleted", "history_deleted": True,
    }) is True
    mgr.process_pending()

    # 无标签的另存辅种 E01 副本被删并设不下载，E02 仍在；带 H&R 标签的另一份不动
    assert not (tr_pack / "E01.mp4").exists() and (tr_pack / "E02.mp4").exists()
    assert "h-tr-r4" in tr.torrents and tr.unwanted_calls == [("h-tr-r4", [0])]
    assert (hr_pack / "E01.mp4").exists() and "h-tr-hr" in tr.torrents

    # 删 E02（此时整理记录也已删掉）：从同批已有动态复用「CrossShow · 第 1 季」、年份与海报并合并
    TransferHistoryOper().truncate()
    assert mgr.enqueue_history_deleted({
        "history_id": 502, "src": (qb_pack / "E02.mp4").as_posix(), "src_storage": "local",
        "src_fileitem": {"size": 1800}, "download_hash": "h-qb-main", "source_status": "deleted", "history_deleted": True,
    }) is True
    mgr.process_pending()
    assert not tr_pack.exists() and "h-tr-r4" not in tr.torrents
    assert (hr_pack / "E02.mp4").exists() and "h-tr-hr" in tr.torrents
    cs_acts = [a for a in mgr.get_status().recent_activities if a.kind == "history_source_cleanup"]
    assert len(cs_acts) == 1 and cs_acts[0].title == "CrossShow · 第 1 季" and cs_acts[0].year == 2023
    assert cs_acts[0].poster == "https://image.tmdb.org/t/p/w500/cross.jpg" and cs_acts[0].item_count == 2

    # 去掉 H&R 标签（即便快照与主种都已不在），满 10 分钟后仍凭任务内缓存的主种锚点自动收尾
    mgr._download_deleted.clear()
    tr.torrents["h-tr-hr"].labels = []
    clock_box[0] += 600.0
    mgr.process_pending()
    assert not hr_pack.exists() and tr.torrents == {}

    # 下载任务删除快照只放内存、最多留最近 50 条、不落库也不存在 _flush_dd
    assert not hasattr(mgr, "_flush_dd") and not hasattr(mgr, "_save_download_deleted")
    for idx in range(60):
        clock_box[0] += 1.0
        mgr.record_download_deleted({
            "hash": f"h-cap-{idx:02d}",
            "torrents": [{"downloader": "qb", "hash": f"h-cap-{idx:02d}", "title": f"Pack.{idx:02d}", "size": 1000 + idx}],
        })
    assert len(mgr._download_deleted) == 50
    assert "h-cap-09" not in mgr._download_deleted and "h-cap-10" in mgr._download_deleted and "h-cap-59" in mgr._download_deleted


def test_strm_delete_without_local_remaining_matches_by_folder_and_stem_without_cloud_mapping(tmp_path: Path) -> None:
    """删 STRM 且无本地版本留下时，按末尾文件夹加主名匹配（不要求网盘映射）并清理本地源与种子。"""
    dl_root = tmp_path / "dl"
    payload = b"cloud-uploaded-video-bytes"

    # 1. 电影：源在本地，目标在网盘 u115（.mkv），Plex 删掉 .strm（未分析，size=None）且无本地留下
    s_mv = dl_root / "qb" / "CloudFilm.2024" / "CloudFilm.2024.mkv"
    _write_file(s_mv, payload)
    hid_mv = _seed_history(
        src=s_mv,
        dest=Path("/115/movies/CloudFilm (2024)/CloudFilm (2024).mkv"),
        dest_storage="u115",
        dest_fileitem={"storage": "u115", "path": "/115/movies/CloudFilm (2024)/CloudFilm (2024).mkv", "size": len(payload)},
        title="CloudFilm", downloader="qb", download_hash="h-strm-mv",
    )

    # 2. 剧集：.mkv.strm 命名，已分析大小一致，无本地留下
    s_ep = dl_root / "qb" / "CloudShow.S01" / "E01.mkv"
    _write_file(s_ep, payload)
    hid_ep = _seed_history(
        src=s_ep,
        dest=Path("/115/tv/CloudShow (2024)/Season 01/CloudShow - S01E01.mkv"),
        dest_storage="u115",
        dest_fileitem={"storage": "u115", "path": "/115/tv/CloudShow (2024)/Season 01/CloudShow - S01E01.mkv", "size": len(payload)},
        mtype="电视剧", title="CloudShow", seasons="S01", episodes="E01",
        downloader="qb", download_hash="h-strm-ep",
    )

    # 3. 反例：网盘源 -> 网盘目标，删 STRM 后记录留着且不进需要处理
    hid_csrc = _seed_history(
        src=Path("/115/src/PureCloud.mkv"),
        src_storage="u115",
        src_fileitem={"storage": "u115", "path": "/115/src/PureCloud.mkv", "size": len(payload)},
        dest=Path("/115/movies/PureCloud (2024)/PureCloud (2024).mkv"),
        dest_storage="u115",
        dest_fileitem={"storage": "u115", "path": "/115/movies/PureCloud (2024)/PureCloud (2024).mkv", "size": len(payload)},
        title="PureCloud", downloader=None, download_hash=None, add_download_file=False,
    )

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-strm-mv", name="CloudFilm.2024", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "CloudFilm.2024/CloudFilm.2024.mkv", "size": len(payload), "priority": 1}])
    qb.add_torrent(thash="h-strm-ep", name="CloudShow.S01", save_path=(dl_root / "qb").as_posix(), files=[{"id": 0, "name": "CloudShow.S01/E01.mkv", "size": len(payload), "priority": 1}])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper, roots=[dl_root.as_posix()])

    _dispatch(mgr, "id:srv1", [
        _make_event(event_id="ev-strm-mv", plex_path="/plex/strm/CloudFilm (2024)/CloudFilm (2024).strm", size=None, kind="strm", remaining_parts=[]),
        _make_event(event_id="ev-strm-ep", plex_path="/plex/strm/CloudShow (2024)/Season 01/CloudShow - S01E01.mkv.strm", size=len(payload), kind="strm", item_type="episode", show_title="CloudShow", season=1, episode=1, remaining_parts=[]),
        _make_event(event_id="ev-strm-csrc", plex_path="/plex/strm/PureCloud (2024)/PureCloud (2024).strm", size=None, kind="strm", remaining_parts=[]),
    ])
    assert not s_mv.exists() and "h-strm-mv" not in qb.torrents and TransferHistoryOper().get(hid_mv) is None
    assert not s_ep.exists() and "h-strm-ep" not in qb.torrents and TransferHistoryOper().get(hid_ep) is None
    assert TransferHistoryOper().get(hid_csrc) is not None
    assert mgr.get_status().attention_items == []


def test_zero_size_magnet_skipped_and_downloading_single_file_in_parent_does_not_block(tmp_path: Path) -> None:
    """跳过 0 字节未取元数据磁力任务；上级保存目录里有带 .!qB / .part 的正在下载单文件种子时不拦子目录附带清理。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    save_dir = dl_root / "shared"
    m_dir = save_dir / "CleanMovie"
    src, nfo = m_dir / "CleanMovie.mp4", m_dir / "CleanMovie.nfo"
    _write_file(src, b"clean-movie-body")
    _write_file(nfo, b"<movie/>")
    # 两个正在下载的单文件种子直接位于上级目录 save_dir 下，带 .!qB / .part 后缀
    qb_dl_tmp = save_dir / "OtherDl.mp4.!qB"
    tr_dl_tmp = save_dir / "AnotherDl.mp4.part"
    _write_file(qb_dl_tmp, b"partial-qb")
    _write_file(tr_dl_tmp, b"partial-tr")

    dest = lib_root / "CleanMovie (2025)" / "CleanMovie (2025).mp4"
    _write_file(dest, b"clean-movie-body")
    hid = _seed_history(src=src, dest=dest, title="CleanMovie", downloader="qb", download_hash="h-cm")
    dest.unlink()

    qb, tr = _FakeQbClient(), _FakeTrClient()
    qb.add_torrent(thash="h-cm", name="CleanMovie", save_path=save_dir.as_posix(), files=[{"id": 0, "name": "CleanMovie/CleanMovie.mp4", "size": src.stat().st_size, "priority": 1}, {"id": 1, "name": "CleanMovie/CleanMovie.nfo", "size": nfo.stat().st_size, "priority": 1}])
    qb.add_torrent(thash="h-magnet-0", name="PendingMagnet", save_path=save_dir.as_posix(), files=None, total_size=0, progress=0.0, amount_left=0)
    qb.add_torrent(thash="h-qb-single", name="OtherDl.mp4", save_path=save_dir.as_posix(), files=[{"id": 0, "name": "OtherDl.mp4", "size": 5000, "priority": 1}], state="downloading", progress=0.2, amount_left=4000, completion_on=-1)
    tr.add_torrent(thash="h-tr-single", name="AnotherDl.mp4", download_dir=save_dir.as_posix(), files=[_FakeTrFile(id=0, name="AnotherDl.mp4", size=5000)], status="downloading", percent_done=0.2, left_until_done=4000, done_date=0)
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    mgr, _ = _make_manager(helper, roots=[dl_root.as_posix(), lib_root.as_posix()])

    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-cm", plex_path="/plex/CleanMovie (2025)/CleanMovie (2025).mp4", size=src.stat().st_size)])
    assert not m_dir.exists() and "h-cm" not in qb.torrents and TransferHistoryOper().get(hid) is None
    assert qb_dl_tmp.exists() and tr_dl_tmp.exists() and "h-qb-single" in qb.torrents and "h-tr-single" in tr.torrents


def test_present_media_file_retries_later_and_upgraded_same_dest_uses_latest_record(tmp_path: Path) -> None:
    """媒体库文件仍在磁盘时先等 10 分钟再查；同一目标路径洗版多条成功记录只认最新一条（先去重再比大小）。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)

    # 1. 媒体库文件还在磁盘 -> 不直接放弃，等 10 分钟文件消失后自动清理
    s_wait = dl_root / "wait" / "WaitPresent.mp4"
    d_wait = lib_root / "WaitPresent (2024)" / "WaitPresent (2024).mp4"
    _write_file(s_wait, b"wait-present-bytes")
    _write_file(d_wait, b"wait-present-bytes")
    hid_wait = _seed_history(src=s_wait, dest=d_wait, title="WaitPresent", downloader="qb", download_hash="h-wp")

    # 2. 洗版同目标路径：先有 1080p 旧记录，后有 4K 新记录（相同 dest）
    s_old = dl_root / "old1080" / "UpgradeFilm.1080p.mp4"
    s_new = dl_root / "new4k" / "UpgradeFilm.4K.mp4"
    d_up = lib_root / "UpgradeFilm (2024)" / "UpgradeFilm (2024).mp4"
    _write_file(s_old, b"O" * 1000)
    _write_file(s_new, b"N" * 4000)
    _write_file(d_up, b"O" * 1000)
    hid_old = _seed_history(src=s_old, dest=d_up, title="UpgradeFilm", downloader=None, download_hash=None)
    _write_file(d_up, b"N" * 4000)
    hid_new = _seed_history(src=s_new, dest=d_up, title="UpgradeFilm", downloader="qb", download_hash="h-up-new")
    d_up.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-wp", name="WaitPresent.mp4", save_path=(dl_root / "wait").as_posix(), files=[{"id": 0, "name": "WaitPresent.mp4", "size": s_wait.stat().st_size, "priority": 1}])
    qb.add_torrent(thash="h-up-new", name="UpgradeFilm.4K.mp4", save_path=(dl_root / "new4k").as_posix(), files=[{"id": 0, "name": "UpgradeFilm.4K.mp4", "size": 4000, "priority": 1}])
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    clock_box = [1000.0]
    mgr, _ = _make_manager(helper, clock_box=clock_box, roots=[dl_root.as_posix(), lib_root.as_posix()])

    # 旧 1080p 大小不回退命中旧记录；无大小或新 4K 大小唯一命中最新记录
    _dispatch(mgr, "id:srv1", [
        _make_event(event_id="ev-wp", plex_path="/plex/WaitPresent (2024)/WaitPresent (2024).mp4", size=s_wait.stat().st_size),
        _make_event(event_id="ev-up-stale", plex_path="/plex/UpgradeFilm (2024)/UpgradeFilm (2024).mp4", size=1000),
        _make_event(event_id="ev-up-latest", plex_path="/plex/UpgradeFilm (2024)/UpgradeFilm (2024).mp4", size=None),
    ])
    assert s_wait.exists() and len(mgr.get_status().tasks) == 1
    assert s_old.exists() and TransferHistoryOper().get(hid_old) is not None
    assert not s_new.exists() and "h-up-new" not in qb.torrents and TransferHistoryOper().get(hid_new) is None

    # 媒体库文件随后从磁盘消失，10 分钟后重试自动清理完成
    d_wait.unlink()
    clock_box[0] += 600.0
    mgr.process_pending()
    assert not s_wait.exists() and "h-wp" not in qb.torrents and TransferHistoryOper().get(hid_wait) is None


def test_companion_cleanup_skips_unplanned_main_video_and_no_torrent_cleans_source_parent_dirs(tmp_path: Path) -> None:
    """附带清理不动未在源文件清单里的正片视频及其整理记录；无关联种子时向上清理源文件空文件夹止于下载根目录。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media"
    (lib_root / "tv").mkdir(parents=True)
    (lib_root / "movies").mkdir(parents=True)

    # 1. 种子里 E02 是已取消勾选的正片视频且文件与整理记录仍在 -> 移除种子后不碰 E02 与其整理记录
    pack = dl_root / "qb" / "KeepMain.S01"
    e1, e2, sample, jpg = pack / "E01.mp4", pack / "E02.mp4", pack / "Sample" / "sample.mp4", pack / "poster.jpg"
    _write_file(e1, b"1" * 2000)
    _write_file(e2, b"2" * 2000)
    _write_file(sample, b"S" * 100)
    _write_file(jpg, b"jpg")
    d1 = lib_root / "tv" / "KeepMain (2025)" / "Season 01" / "KeepMain - S01E01.mp4"
    d2 = lib_root / "tv" / "KeepMain (2025)" / "Season 01" / "KeepMain - S01E02.mp4"
    _write_file(d1, e1.read_bytes())
    _write_file(d2, e2.read_bytes())
    hid1 = _seed_history(src=e1, dest=d1, mtype="电视剧", title="KeepMain", seasons="S01", episodes="E01", downloader="qb", download_hash="h-km")
    hid2 = _seed_history(src=e2, dest=d2, mtype="电视剧", title="KeepMain", seasons="S01", episodes="E02", downloader="qb", download_hash="h-km")
    d1.unlink()

    # 2. 无关联种子的电影 -> 删完源文件后向上清理空目录，严格止于下载根目录
    lone_dir = dl_root / "sub" / "LoneMovie"
    s_lone = lone_dir / "LoneMovie.mp4"
    d_lone = lib_root / "movies" / "LoneMovie (2025)" / "LoneMovie (2025).mp4"
    _write_file(s_lone, b"lone-movie-bytes")
    _write_file(d_lone, b"lone-movie-bytes")
    hid_lone = _seed_history(src=s_lone, dest=d_lone, title="LoneMovie", downloader=None, download_hash=None)
    d_lone.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(
        thash="h-km", name="KeepMain.S01", save_path=(dl_root / "qb").as_posix(),
        files=[
            {"id": 0, "name": "KeepMain.S01/E01.mp4", "size": 2000, "priority": 1},
            {"id": 1, "name": "KeepMain.S01/E02.mp4", "size": 2000, "priority": 0},
            {"id": 2, "name": "KeepMain.S01/Sample/sample.mp4", "size": 100, "priority": 1},
            {"id": 3, "name": "KeepMain.S01/poster.jpg", "size": 3, "priority": 1},
        ],
    )
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper, roots=[dl_root.as_posix(), lib_root.as_posix()])

    _dispatch(mgr, "id:srv1", [
        _make_event(event_id="ev-km", plex_path="/plex/KeepMain (2025)/Season 01/KeepMain - S01E01.mp4", size=2000, item_type="episode", show_title="KeepMain", season=1, episode=1),
        _make_event(event_id="ev-lone", plex_path="/plex/LoneMovie (2025)/LoneMovie (2025).mp4", size=len(b"lone-movie-bytes")),
    ])
    assert not e1.exists() and not sample.exists() and not jpg.exists() and "h-km" not in qb.torrents and TransferHistoryOper().get(hid1) is None
    assert e2.exists() and TransferHistoryOper().get(hid2) is not None
    assert not s_lone.exists() and not (dl_root / "sub").exists() and dl_root.exists() and TransferHistoryOper().get(hid_lone) is None


def test_rule4_copy_expands_same_path_and_hardlink_peers_and_history_deleted_supports_hardlink_quiet_wait_and_restart(tmp_path: Path) -> None:
    """另存辅种展开同路径与硬链接共用种子并入守卫；历史页删源支持硬链接辅种、30 秒静默等快照与部分收尾重启续等。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"peer-expand-video-bytes"

    # A. Plex 删除：主种 A -> 另存副本 B -> 改名同路径 C(H&R) 与改名硬链接 D -> C 的保护标签同时拦住全部，去标签后全清
    s_a = dl_root / "qb-a" / "PeerFilm" / "PeerFilm.mp4"
    s_b = dl_root / "tr-b" / "PeerFilm" / "PeerFilm.mp4"
    s_d = dl_root / "tr-d" / "RenamedHL" / "hl.mp4"
    _write_file(s_a, payload)
    _write_file(s_b, payload)
    s_d.parent.mkdir(parents=True)
    os.link(s_b, s_d)
    d_a = lib_root / "PeerFilm (2025)" / "PeerFilm (2025).mp4"
    _write_file(d_a, payload)
    hid_a = _seed_history(src=s_a, dest=d_a, title="PeerFilm", downloader="qb", download_hash="h-pa")
    d_a.unlink()

    qb, tr = _FakeQbClient(), _FakeTrClient()
    qb.add_torrent(thash="h-pa", name="PeerFilm", save_path=(dl_root / "qb-a").as_posix(), files=[{"id": 0, "name": "PeerFilm/PeerFilm.mp4", "size": len(payload), "priority": 1}])
    tr.add_torrent(thash="h-pb", name="PeerFilm", download_dir=(dl_root / "tr-b").as_posix(), files=[_FakeTrFile(id=0, name="PeerFilm/PeerFilm.mp4", size=len(payload))])
    tr.add_torrent(thash="h-pc", name="RenamedSame", download_dir=(dl_root / "tr-b").as_posix(), files=[_FakeTrFile(id=0, name="PeerFilm/PeerFilm.mp4", size=len(payload))], labels=["H&R"])
    tr.add_torrent(thash="h-pd", name="RenamedHL", download_dir=(dl_root / "tr-d").as_posix(), files=[_FakeTrFile(id=0, name="RenamedHL/hl.mp4", size=len(payload))])

    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    helper.register("tr", "transmission", tr)
    clock_box = [1000.0]
    mgr, _ = _make_manager(helper, clock_box=clock_box, roots=[dl_root.as_posix(), lib_root.as_posix()])

    _dispatch(mgr, "id:srv1", [_make_event(event_id="ev-peer", plex_path="/plex/PeerFilm (2025)/PeerFilm (2025).mp4", size=len(payload))])
    assert s_a.exists() and s_b.exists() and s_d.exists() and "h-pb" in tr.torrents and "h-pc" in tr.torrents

    tr.torrents["h-pc"].labels = []
    clock_box[0] += 600.0
    mgr.process_pending()
    assert not s_a.exists() and not s_b.exists() and not s_d.exists()
    assert qb.torrents == {} and tr.torrents == {} and TransferHistoryOper().get(hid_a) is None

    # B. 历史页删源：通过 fileid 认出硬链接辅种；主种哈希无种子无快照时静默等 30 秒不进需要处理
    hl_orig = dl_root / "hl-orig" / "HistHL.mp4"
    hl_peer = dl_root / "hl-peer" / "OtherName.mp4"
    _write_file(hl_orig, payload)
    hl_peer.parent.mkdir(parents=True)
    os.link(hl_orig, hl_peer)
    orig_item = _fileitem_dict(hl_orig)
    hl_orig.unlink()
    tr.add_torrent(thash="h-hl-tr", name="OtherName.mp4", download_dir=(dl_root / "hl-peer").as_posix(), files=[_FakeTrFile(id=0, name="OtherName.mp4", size=len(payload))])

    assert mgr.enqueue_history_deleted({"history_id": 601, "src": hl_orig.as_posix(), "src_storage": "local", "src_fileitem": orig_item, "source_status": "deleted"}) is True
    mgr.process_pending()
    assert not hl_peer.exists() and "h-hl-tr" not in tr.torrents

    # 延迟到达的 DownloadDeleted 快照：30 秒静默等待，不进需要处理
    del_src = dl_root / "delay-qb" / "DelayPack" / "Delay.mp4"
    del_copy = dl_root / "delay-tr" / "DelayPack" / "Delay.mp4"
    del_src.parent.mkdir(parents=True)
    _write_file(del_copy, payload)
    tr.add_torrent(thash="h-delay-tr", name="DelayPack", download_dir=(dl_root / "delay-tr").as_posix(), files=[_FakeTrFile(id=0, name="DelayPack/Delay.mp4", size=len(payload))])
    assert mgr.enqueue_history_deleted({"history_id": 602, "src": del_src.as_posix(), "src_storage": "local", "src_fileitem": {"size": len(payload)}, "download_hash": "h-delay-qb", "source_status": "deleted"}) is True
    mgr.process_pending()
    assert del_copy.exists() and len(mgr.get_status().tasks) == 1 and mgr.get_status().attention_items == []
    mgr.record_download_deleted({"hash": "h-delay-qb", "torrents": [{"downloader": "qb", "hash": "h-delay-qb", "title": "DelayPack", "size": len(payload), "save_path": (dl_root / "delay-qb").as_posix(), "content_path": del_src.parent.as_posix()}]})
    clock_box[0] += 30.0
    mgr.process_pending()
    assert not del_copy.exists() and "h-delay-tr" not in tr.torrents

    # C. 历史页部分收尾在执行中途重启：post_exec_defer 持久化不丢，重启后继续等待 H&R 辅种
    part_src = dl_root / "part" / "PartPack" / "P.mp4"
    part_src.parent.mkdir(parents=True)
    (dl_root / "part" / "keep.bin").write_bytes(b"k")
    qb.add_torrent(thash="h-part-qb", name="PartPack", save_path=(dl_root / "part").as_posix(), files=[{"id": 0, "name": "PartPack/P.mp4", "size": len(payload), "priority": 1}])
    tr.add_torrent(thash="h-part-tr", name="PartPack", download_dir=(dl_root / "part").as_posix(), files=[_FakeTrFile(id=0, name="PartPack/P.mp4", size=len(payload))], labels=["H&R"])
    store_p: dict[str, Any] = {}
    mgr_p1, _ = _make_manager(helper, store=store_p, clock_box=clock_box, roots=[dl_root.as_posix()])
    assert mgr_p1.enqueue_history_deleted({"history_id": 603, "src": part_src.as_posix(), "src_storage": "local", "download_hash": "h-part-qb", "source_status": "deleted"}) is True
    # 移除 qB 种子后立刻模拟中断（不走内存回调）
    orig_qb_del = qb.delete_torrents
    stop_box = {"hit": False}

    def stop_after_qb(delete_file, ids):
        ok = orig_qb_del(delete_file=delete_file, ids=ids)
        stop_box["hit"] = True
        return ok

    qb.delete_torrents = stop_after_qb  # type: ignore[method-assign]
    mgr_p1.process_pending(should_stop=lambda: stop_box["hit"])
    assert "h-part-qb" not in qb.torrents and "h-part-tr" in tr.torrents and len(store_p.get("tasks") or []) == 1

    # 重启新实例继续执行 -> 完成收尾后仍自动回退到 waiting 等 H&R，去标签满 10 分钟后清掉 TR
    mgr_p2, _ = _make_manager(helper, store=store_p, clock_box=clock_box, roots=[dl_root.as_posix()])
    mgr_p2.process_pending()
    assert len(mgr_p2.get_status().tasks) == 1 and "h-part-tr" in tr.torrents
    tr.torrents["h-part-tr"].labels = []
    clock_box[0] += 600.0
    mgr_p2.process_pending()
    assert tr.torrents == {} and mgr_p2.get_status().tasks == []


def test_unwant_or_remove_failure_completes_when_torrent_already_gone(tmp_path: Path) -> None:
    """取消勾选或移除返回失败时复核种子：确认已不在则视为完成，仍在则继续等待重试。"""
    dl_root = tmp_path / "dl"
    lib_root = tmp_path / "media" / "movies"
    lib_root.mkdir(parents=True)
    payload = b"already-removed-bytes"

    s1, d1 = dl_root / "m1" / "GoneSeed.mp4", lib_root / "GoneSeed (2025)" / "GoneSeed (2025).mp4"
    s2, d2 = dl_root / "m2" / "StillSeed.mp4", lib_root / "StillSeed (2025)" / "StillSeed (2025).mp4"
    _write_file(s1, payload)
    _write_file(d1, payload)
    _write_file(s2, payload)
    _write_file(d2, payload)
    hid1 = _seed_history(src=s1, dest=d1, title="GoneSeed", downloader="qb", download_hash="h-gone")
    hid2 = _seed_history(src=s2, dest=d2, title="StillSeed", downloader="qb", download_hash="h-still")
    d1.unlink()
    d2.unlink()

    qb = _FakeQbClient()
    qb.add_torrent(thash="h-gone", name="GoneSeed.mp4", save_path=(dl_root / "m1").as_posix(), files=[{"id": 0, "name": "GoneSeed.mp4", "size": len(payload), "priority": 1}])
    qb.add_torrent(thash="h-still", name="StillSeed.mp4", save_path=(dl_root / "m2").as_posix(), files=[{"id": 0, "name": "StillSeed.mp4", "size": len(payload), "priority": 1}])

    def flaky_delete(delete_file, ids):
        qb.deleted_calls.append((delete_file, ids))
        if ids == "h-gone":
            # 模拟外部已删或上次其实已删成功，返回 False 但种子确实不在下载器里
            qb.torrents.pop("h-gone", None)
            qb.files.pop("h-gone", None)
            return False
        # h-still 仍在下载器里但接口失败 -> 必须重试
        return False

    qb.delete_torrents = flaky_delete  # type: ignore[method-assign]
    helper = _FakeDownloaderHelper()
    helper.register("qb", "qbittorrent", qb)
    mgr, _ = _make_manager(helper, roots=[dl_root.as_posix(), lib_root.as_posix()])

    _dispatch(mgr, "id:srv1", [
        _make_event(event_id="ev-gone-seed", plex_path="/plex/GoneSeed (2025)/GoneSeed (2025).mp4", size=len(payload)),
        _make_event(event_id="ev-still-seed", plex_path="/plex/StillSeed (2025)/StillSeed (2025).mp4", size=len(payload)),
    ])
    assert not s1.exists() and TransferHistoryOper().get(hid1) is None
    assert not s2.exists() and TransferHistoryOper().get(hid2) is not None and len(mgr.get_status().tasks) == 1
