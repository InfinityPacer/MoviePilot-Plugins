"""
Cirvel 插件测试共用替身、HTTP 适配器、可控时钟与数据库辅助函数。
"""

from __future__ import annotations

import io
import json
import time
from types import SimpleNamespace
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlsplit

import requests
from requests.adapters import BaseAdapter

from app.db.oper.transferhistory import TransferHistoryOper
from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.plex_api import PlexApi
from app.plugins.cirvel.torrents import DownloaderClient
from app.schemas.system import DownloaderConf, ServiceInfo


class FakePlexAdapter(BaseAdapter):
    """拦截 Plex / Cirvel HTTP 请求并记录完整调用轨迹。"""

    def __init__(self, handler: Callable[..., tuple[int, Any] | tuple[int, Any, dict[str, str]]], *, include_headers: bool = False) -> None:
        super().__init__()
        self._handler = handler
        self._include_headers = include_headers
        self.calls: list[dict[str, Any]] = []

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        parts = urlsplit(request.url or "")
        query = {k: v[0] if len(v) == 1 else v for k, v in parse_qs(parts.query).items()}
        body = None
        if request.body:
            raw = request.body.decode("utf-8") if isinstance(request.body, bytes) else str(request.body)
            try:
                body = json.loads(raw)
            except ValueError:
                body = raw
        self.calls.append({
            "method": request.method,
            "host": parts.hostname or "",
            "path": parts.path,
            "query": query,
            "headers": dict(request.headers),
            "body": body,
        })
        if self._include_headers:
            res = self._handler(request.method, parts.hostname or "", parts.path, dict(request.headers), query, body)
        else:
            res = self._handler(request.method, parts.hostname or "", parts.path, query, body)
        if len(res) == 3:
            status, payload, resp_headers = res
        else:
            status, payload = res
            resp_headers = {}
        resp = requests.Response()
        resp.status_code = status
        resp.url = request.url or ""
        resp.headers.update(resp_headers)
        if isinstance(payload, bytes):
            raw_bytes = payload
        elif isinstance(payload, (dict, list)):
            raw_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        else:
            raw_bytes = str(payload).encode("utf-8")
        resp.raw = io.BytesIO(raw_bytes)
        if not stream:
            resp._content = raw_bytes
            resp._content_consumed = True
        return resp

    def close(self) -> None:
        pass


class FakeClock:
    def __init__(self, start: float = 1766700000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_test_plex_api(
    handler: Callable[..., Any],
    *,
    include_headers: bool = False,
    ms_helper_factory: Any = None,
    ms_oper_factory: Any = None,
) -> tuple[PlexApi, FakePlexAdapter]:
    adapter = FakePlexAdapter(handler, include_headers=include_headers)

    def factory() -> requests.Session:
        s = requests.Session()
        s.mount("http://", adapter)
        s.mount("https://", adapter)
        return s

    kwargs: dict[str, Any] = {"session_factory": factory}
    if ms_helper_factory is not None:
        kwargs["mediaserver_helper_factory"] = ms_helper_factory
    if ms_oper_factory is not None:
        kwargs["mediaserver_oper_factory"] = ms_oper_factory
    return PlexApi(**kwargs), adapter


class FakeDownloaderClient:
    def __init__(
        self,
        *,
        torrents: list[dict[str, Any]],
        files_by_hash: dict[str, list[dict[str, Any]]],
        online: bool = True,
        dl_type: str = "qbittorrent",
    ) -> None:
        self.torrents = list(torrents)
        self.files_by_hash = {k.lower(): list(v) for k, v in files_by_hash.items()}
        self.online = online
        self.dl_type = dl_type
        self.removed_hashes: list[tuple[str, bool]] = []
        self.unwanted_calls: list[tuple[str, list[int]]] = []

    def is_inactive(self) -> bool:
        return not self.online

    def reconnect(self) -> None:
        pass

    def transfer_info(self) -> Any:
        return {"dl_info_speed": 0} if self.online else None

    def get_torrents(self, ids: Any = None) -> tuple[list[dict[str, Any]], bool]:
        if not self.online:
            return [], True
        if ids is not None:
            target = str(ids).lower()
            hits = [t for t in self.torrents if str(t.get("hash") or t.get("hashString") or "").lower() == target]
            return hits, False
        return list(self.torrents), False

    def get_files(self, torrent_hash: str) -> list[dict[str, Any]]:
        if not self.online:
            raise RuntimeError("offline")
        return list(self.files_by_hash.get(torrent_hash.lower(), []))

    def set_files(self, torrent_hash: str, file_ids: list[int], priority: int = 0) -> bool:
        self.unwanted_calls.append((torrent_hash.lower(), list(file_ids)))
        for f in self.files_by_hash.get(torrent_hash.lower(), []):
            fid = f.get("id", f.get("index"))
            if fid in file_ids:
                f["priority"] = priority
        return True

    def set_unwanted_files(self, tid: str, file_ids: list[int]) -> bool:
        self.unwanted_calls.append((tid.lower(), list(file_ids)))
        for f in self.files_by_hash.get(tid.lower(), []):
            fid = f.get("id", f.get("index"))
            if fid in file_ids:
                f["selected"] = False
        return True

    def delete_torrents(self, delete_file: bool, ids: str) -> bool:
        self.removed_hashes.append((ids.lower(), delete_file))
        self.torrents = [t for t in self.torrents if str(t.get("hash") or t.get("hashString") or "").lower() != ids.lower()]
        return True


class FakeDownloaderHelper:
    def __init__(self, entries: dict[str, tuple[str, FakeDownloaderClient, bool]]) -> None:
        self._entries = entries

    def get_configs(self, include_disabled: bool = False) -> dict[str, DownloaderConf]:
        return {
            name: DownloaderConf(name=name, type=dt, enabled=en, config={})
            for name, (dt, _cli, en) in self._entries.items()
            if include_disabled or en
        }

    def _make_svc(self, name: str, dt: str, cli: FakeDownloaderClient, en: bool) -> ServiceInfo:
        mod = SimpleNamespace(normalize_return_path=lambda p, _n: str(p))
        return ServiceInfo(name=name, type=dt, instance=cli, module=mod, config=DownloaderConf(name=name, type=dt, enabled=en, config={}))

    def get_services(self) -> dict[str, ServiceInfo]:
        return {name: self._make_svc(name, dt, cli, en) for name, (dt, cli, en) in self._entries.items() if en}

    def get_service(self, name: str) -> Optional[ServiceInfo]:
        if name not in self._entries:
            return None
        dt, cli, en = self._entries[name]
        return self._make_svc(name, dt, cli, en)


def make_plugin(
    handler: Callable[..., Any],
    *,
    store: Optional[dict[str, Any]] = None,
    clock: Any = None,
    downloader_client: Optional[DownloaderClient] = None,
    cloud_storage: Any = None,
    subscribe_chain_factory: Any = None,
    ms_helper_factory: Any = None,
    ms_oper_factory: Any = None,
    schedule_log: Optional[list[tuple[str, Callable[[], Any], str, float]]] = None,
    settle_seconds: float = 15.0,
) -> tuple[Cirvel, FakePlexAdapter, dict[str, Any], list[tuple[str, Callable[[], Any], str, float]]]:
    api, adapter = make_test_plex_api(
        handler, include_headers=True, ms_helper_factory=ms_helper_factory, ms_oper_factory=ms_oper_factory,
    )
    data_store = store if store is not None else {}
    sched = schedule_log if schedule_log is not None else []

    def _sched(job_id: str, func: Callable[[], Any], name: str, delay_seconds: float = 0.0) -> bool:
        sched.append((job_id, func, name, delay_seconds))
        return True

    kwargs: dict[str, Any] = {
        "plex_api": api,
        "downloader_client": downloader_client,
        "cloud_storage": cloud_storage,
        "schedule_once_fn": _sched,
        "delete_sync_settle_seconds": settle_seconds,
        "clock": clock or FakeClock(),
    }
    if subscribe_chain_factory is not None:
        kwargs["subscribe_chain_factory"] = subscribe_chain_factory

    plugin = Cirvel(**kwargs)
    plugin.save_data = lambda key, val, plugin_id=None: data_store.__setitem__(key, val)
    plugin.get_data = lambda key=None, plugin_id=None: data_store.get(key) if key else dict(data_store)
    plugin.update_config = lambda cfg, plugin_id=None: True
    return plugin, adapter, data_store, sched


def insert_transfer_row(**kwargs: Any) -> int:
    """向隔离测试 SQLite 写入一条整理记录并返回主键 id。"""
    oper = TransferHistoryOper()
    defaults: dict[str, Any] = {
        "src_storage": "local",
        "dest_storage": "local",
        "mode": "link",
        "type": "电影",
        "title": "Interstellar",
        "year": "2014",
        "media_source": "themoviedb",
        "media_id": "157336",
        "status": True,
        "date": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(1766000000)),
    }
    defaults.update(kwargs)
    custom_date = defaults.get("date")
    oper.add(**defaults)
    rec = oper.get_by_src(defaults["src"], defaults["src_storage"])
    assert rec is not None
    if custom_date is not None:
        from sqlalchemy import Integer, String, column, table, update
        from app.db.uow import run_sync_transaction

        th = table("transferhistory", column("id", Integer), column("date", String))
        run_sync_transaction(lambda s: s.execute(update(th).where(th.c.id == rec.id).values(date=custom_date)))
    return int(rec.id)


def insert_mediaserver_row(**kwargs: Any) -> None:
    """向隔离测试 SQLite 的 mediaserveritem 表写入一条同步记录。"""
    from app.db.oper.mediaserver import MediaServerOper

    defaults: dict[str, Any] = {
        "server": "MainPlex",
        "library": "1",
        "item_type": "电影",
        "title": "Demo",
        "year": "2026",
        "media_source": "themoviedb",
        "media_id": "1001",
        "seasoninfo": {},
    }
    defaults.update(kwargs)
    assert MediaServerOper().upsert(**defaults) in {True, False}
