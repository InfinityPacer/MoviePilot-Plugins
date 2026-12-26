"""
补订阅集数行为单测（经生产入口 enqueue_subscribe_added / request_full_backfill / enqueue_library_new / process_pending）。

逐条覆盖：按片名认必须两边有年份且相等、缺季号推送忽略、无 Media 与 Part.deletedAt 集不算已有、
新订阅与全量失败 10 分钟后重试（含宿主抛错）、插件停用再启用重跑全量、library.new 进后台队列立即返回、
以及真实共享样本与 SQLite 持久化。
"""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from app.application.subscription.contract import SubscriptionSnapshot
from app.chain.subscribe import SubscribeChain
from app.db.oper.subscribe import SubscribeOper
from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.client import PlexServerEndpoint
from app.plugins.cirvel.schemas import PlexLibraryInfo, PlexServerStatus
from app.plugins.cirvel.subscribe_backfill import DEFAULT_RETRY_DELAY_SECONDS, SubscribeBackfillManager, format_episode_ranges
from app.schemas.system import MediaServerConf
from app.schemas.types import MediaSource, MediaType, SystemConfigKey

from ._helpers import FakeClock, make_test_client

_LIBRARY_NEW_SAMPLES_PATH = Path(__file__).parent / "fixtures" / "library-new-samples.json"


class _InMemorySubscribeRepo:
    def __init__(self, items: list[SubscriptionSnapshot]) -> None:
        self._items: dict[int, SubscriptionSnapshot] = {s.id: s for s in items}
        self.updates: list[tuple[int, dict[str, Any]]] = []

    def list(self) -> list[SubscriptionSnapshot]:
        return list(self._items.values())

    def get(self, subscribe_id: int) -> SubscriptionSnapshot | None:
        return self._items.get(subscribe_id)

    def update(self, subscribe_id: int, payload: Any) -> SubscriptionSnapshot:
        data = payload.to_payload() if hasattr(payload, "to_payload") else dict(payload)
        self.updates.append((subscribe_id, data))
        updated = replace(self._items[subscribe_id], **data)
        self._items[subscribe_id] = updated
        return updated


def _make_real_subscribe_chain(repo: _InMemorySubscribeRepo) -> SubscribeChain:
    chain = SubscribeChain()
    chain.subscription_repository = repo  # type: ignore[assignment]

    class _Mutation:
        def update(self, subscribe_id: int, update_data: dict[str, Any], _actor: Any, **_kwargs: Any):
            return SimpleNamespace(snapshot=repo.update(subscribe_id, update_data))

    @contextmanager
    def _mutation_scope():
        yield _Mutation()

    chain.sync_subscription_mutation_scope = _mutation_scope  # type: ignore[method-assign]
    chain.refresh_subscribe_progress = lambda sub, scene="cirvel": {  # type: ignore[method-assign]
        "scene": scene,
        "updated": False,
        "fields": [],
        "subscribe": sub,
    }
    return chain


def _sub(
    sub_id: int,
    *,
    name: str = "Breaking Bad",
    year: str | None = "2008",
    season: int = 1,
    total_episode: int = 12,
    start_episode: int = 1,
    note: list[int] | None = None,
    media_source: MediaSource | None = MediaSource.TMDB,
    media_id: str | None = "1396",
    best_version: int = 0,
    episode_priority: dict[str, int] | None = None,
    sub_type: str = MediaType.TV.value,
) -> SubscriptionSnapshot:
    return SubscriptionSnapshot(
        id=sub_id, name=name, year=year, type=sub_type, season=season,
        total_episode=total_episode, start_episode=start_episode,
        lack_episode=max(0, total_episode - len(note or [])), note=list(note or []),
        media_source=media_source, media_id=media_id, best_version=best_version,
        episode_priority=episode_priority, state="R",
    )


def _plex_server(name: str = "Plex") -> tuple[PlexServerStatus, PlexServerEndpoint]:
    srv = PlexServerStatus(
        name=name, host="http://plex:32400", server_id="srv-uuid-1",
        libraries=[PlexLibraryInfo(id="2", title="剧集", type="show", locations=["/media/tv"])],
        libraries_synced_at=100.0,
    )
    return srv, PlexServerEndpoint(name=name, host="http://plex:32400", token="tok")


def test_format_episode_ranges_and_retry_default():
    assert DEFAULT_RETRY_DELAY_SECONDS == 600.0
    assert format_episode_ranges(list(range(1, 13))) == "已有第 1 至 12 集，不再重复下载"
    assert format_episode_ranges([5]) == "已有第 5 集，不再重复下载"
    assert format_episode_ranges([1, 2, 3, 5, 7, 8, 7]) == "已有第 1 至 3、5、7 至 8 集，不再重复下载"


def test_title_match_requires_both_years_and_skips_missing_media_or_trashed_part():
    """按片名认必须两边都有年份且相等；无 Media 节点或 Part.deletedAt 的集不算已有。"""
    repo = _InMemorySubscribeRepo(
        [
            _sub(1, name="Dune", year="2024", media_source=None, media_id=None, total_episode=6),
            _sub(2, name="Dune", year=None, media_source=None, media_id=None, total_episode=6),
            _sub(3, name="NoYearShow", year="2024", media_source=None, media_id=None, total_episode=6),
        ]
    )

    def handler(_host: str, path: str, query: dict[str, Any]):
        if path == "/library/sections/2/all" and query.get("type") == "2":
            return 200, {
                "MediaContainer": {
                    "totalSize": 3,
                    "size": 3,
                    "Metadata": [
                        {"ratingKey": "501", "title": "Dune", "year": 2000},
                        {"ratingKey": "502", "title": "Dune", "year": 2024},
                        {"ratingKey": "503", "title": "NoYearShow"},
                    ],
                }
            }
        if path == "/library/sections/2/all" and query.get("type") == "4":
            if query.get("show.id") == "502":
                eps = [
                    {"ratingKey": "601", "grandparentRatingKey": "502", "parentIndex": 1, "index": 1, "Media": [{"Part": [{"file": "/tv/Dune/S01E01.mkv"}]}]},
                    # 无 Media 节点的空壳条目 -> 不算已有
                    {"ratingKey": "602", "grandparentRatingKey": "502", "parentIndex": 1, "index": 2},
                    # Part 级 deletedAt -> 不算已有
                    {"ratingKey": "603", "grandparentRatingKey": "502", "parentIndex": 1, "index": 3, "Media": [{"Part": [{"file": "/tv/Dune/S01E03.mkv", "deletedAt": 1700000000}]}]},
                    # Media 级 deletedAt -> 不算已有
                    {"ratingKey": "604", "grandparentRatingKey": "502", "parentIndex": 1, "index": 4, "Media": [{"deletedAt": 1700000000, "Part": [{"file": "/tv/Dune/S01E04.mkv"}]}]},
                ]
                return 200, {"MediaContainer": {"totalSize": len(eps), "size": len(eps), "Metadata": eps}}
            return 200, {"MediaContainer": {"totalSize": 1, "size": 1, "Metadata": [{"ratingKey": "701", "grandparentRatingKey": query["show.id"], "parentIndex": 1, "index": 1, "Media": [{"Part": [{"file": "/tv/x.mkv"}]}]}]}}
        return 404, {}

    client, adapter = make_test_client(handler)
    mgr = SubscribeBackfillManager(client=client, subscribe_chain_factory=lambda: _make_real_subscribe_chain(repo))
    srv, ep = _plex_server()

    mgr.request_full_backfill()
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})

    assert not any("/library/metadata/" in p for _, p, _ in adapter.calls)
    # 只有两边有年份且同为 2024 的订阅 1 命中 502，且仅第 1 集有有效非回收站文件。
    assert repo.get(1).note == [1]
    assert repo.get(2).note == []
    assert repo.get(3).note == []


def test_library_new_runs_via_background_queue_and_rejects_missing_season():
    """library.new 入口立即入队返回不阻塞，缺季号与电影不处理，共享样本在后台完成补集。"""
    samples = json.loads(_LIBRARY_NEW_SAMPLES_PATH.read_text(encoding="utf-8"))
    repo = _InMemorySubscribeRepo(
        [
            _sub(20, name="神探夏洛克", year="2010", season=1, total_episode=3, note=[], media_source=MediaSource.TMDB, media_id="19885", best_version=1, episode_priority={"1": 90}),
            _sub(21, name="神探夏洛克", year="2010", season=2, total_episode=3, note=[], media_source=MediaSource.TMDB, media_id="19885"),
        ]
    )
    client, _ = make_test_client(lambda *_: (200, {}))
    mgr = SubscribeBackfillManager(client=client, subscribe_chain_factory=lambda: _make_real_subscribe_chain(repo))

    # 电影与缺少 season 的推送直接拒绝。
    assert mgr.enqueue_library_new(samples["library_new_movie"]) is False
    no_season = json.loads(json.dumps(samples["library_new_episode"]))
    del no_season["Extra"]["season"]
    assert mgr.enqueue_library_new(no_season) is False

    # 合法单集与整季推送：入队立刻返回，调用时还不写库；后台 process_pending 再真正落盘。
    assert mgr.enqueue_library_new(samples["library_new_episode"]) is True
    assert mgr.enqueue_library_new(samples["library_new_season"]) is True
    assert repo.get(20).note == []

    mgr.process_pending(servers=[], endpoints_by_name={})
    assert repo.get(20).note == [1, 2, 3]
    assert repo.get(20).episode_priority == {"1": 90}
    assert repo.get(21).note == []
    acts = mgr.get_status().recent_activities
    assert [a.summary for a in acts] == ["已有第 2 至 3 集，不再重复下载", "已有第 1 集，不再重复下载"]


def test_library_new_parses_once_on_enqueue_and_uses_parsed_item():
    """library.new 在入队时完成一次解析：缺识别信息直接拒收，入队后改原载荷不影响后台消费。"""
    samples = json.loads(_LIBRARY_NEW_SAMPLES_PATH.read_text(encoding="utf-8"))
    repo = _InMemorySubscribeRepo(
        [_sub(25, name="神探夏洛克", year="2010", season=1, total_episode=3, note=[], media_source=MediaSource.TMDB, media_id="19885")]
    )
    client, _ = make_test_client(lambda *_: (200, {}))
    woke = 0

    def wake():
        nonlocal woke
        woke += 1

    mgr = SubscribeBackfillManager(client=client, subscribe_chain_factory=lambda: _make_real_subscribe_chain(repo), wake_worker=wake)

    # 既无 guids 也无剧名：入队阶段直接拒收，不入队也不唤醒后台线程。
    unidentifiable = json.loads(json.dumps(samples["library_new_season"]))
    unidentifiable["Extra"]["guids"] = []
    unidentifiable["Metadata"]["grandparentTitle"] = ""
    assert mgr.enqueue_library_new(unidentifiable) is False
    assert mgr.has_pending() is False
    assert woke == 0

    # 合法载荷入队后，原地篡改调用方字典嵌套字段，后台消费仍按已解析内容完成补集。
    payload = json.loads(json.dumps(samples["library_new_season"]))
    assert mgr.enqueue_library_new(payload) is True
    assert woke == 1
    payload["Extra"]["episodes"].clear()
    payload["Extra"]["guids"].clear()
    payload["Metadata"]["grandparentTitle"] = ""

    mgr.process_pending(servers=[], endpoints_by_name={})
    assert repo.get(25).note == [1, 2, 3]


def test_failed_new_subscribe_and_host_error_retry_after_ten_minutes():
    """新订阅查询失败或宿主 backfill_existing_episodes 抛错均留在队列，10 分钟后重试成功。"""
    clock = FakeClock()
    repo = _InMemorySubscribeRepo([_sub(30, note=[], total_episode=6)])
    mode = {"plex_fail": True, "host_fail": False}

    def handler(_host: str, path: str, query: dict[str, Any]):
        if mode["plex_fail"]:
            return 500, {"error": "plex error"}
        if path == "/library/sections/2/all" and query.get("type") == "2":
            return 200, {"MediaContainer": {"totalSize": 1, "size": 1, "Metadata": [{"ratingKey": "500", "title": "Breaking Bad", "year": 2008, "Guid": [{"id": "tmdb://1396"}]}]}}
        if path == "/library/sections/2/all" and query.get("type") == "4":
            return 200, {"MediaContainer": {"totalSize": 2, "size": 2, "Metadata": [
                {"ratingKey": "601", "grandparentRatingKey": "500", "parentIndex": 1, "index": 1, "Media": [{"Part": [{"file": "/tv/BB/S01E01.mkv"}]}]},
                {"ratingKey": "602", "grandparentRatingKey": "500", "parentIndex": 1, "index": 2, "Media": [{"Part": [{"file": "/tv/BB/S01E02.mkv"}]}]},
            ]}}
        return 404, {}

    def chain_factory():
        c = _make_real_subscribe_chain(repo)
        if mode["host_fail"]:
            c.backfill_existing_episodes = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("db locked"))  # type: ignore[method-assign]
        return c

    client, _ = make_test_client(handler)
    mgr = SubscribeBackfillManager(client=client, subscribe_chain_factory=chain_factory, clock=clock, retry_delay_seconds=600.0)
    srv, ep = _plex_server()

    # 1. Plex 查询失败：留在队列，设置 10 分钟退避。
    assert mgr.enqueue_subscribe_added({"subscribe_id": 30})
    wait = mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})
    assert wait == 600.0
    assert mgr.has_pending() is True
    assert repo.get(30).note == []

    # 10 分钟前不重复打 Plex。
    mode["plex_fail"] = False
    mode["host_fail"] = True
    clock.advance(300.0)
    wait = mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})
    assert wait == 300.0

    # 2. 满 10 分钟后重试，宿主接口抛错同样算失败，再等 10 分钟。
    clock.advance(300.0)
    wait = mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})
    assert wait == 600.0
    assert mgr.has_pending() is True

    # 3. 再满 10 分钟恢复后补录成功并出队。
    mode["host_fail"] = False
    clock.advance(600.0)
    wait = mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})
    assert wait is None
    assert mgr.has_pending() is False
    assert repo.get(30).note == [1, 2]


def test_plugin_disable_and_reenable_triggers_full_backfill_and_offline_does_not_spin():
    """插件先离线后恢复不空转；停用再启用后全量补一次；library.new 经插件入口异步入队完成。"""
    repo = _InMemorySubscribeRepo([_sub(50, note=[], total_episode=4)])
    state = {"online": False, "identity_calls": 0, "sections_calls": 0, "shows_calls": 0}

    def handler(_host: str, path: str, query: dict[str, Any]):
        if path == "/identity":
            state["identity_calls"] += 1
            return (200, {"MediaContainer": {"machineIdentifier": "plex-id-1"}}) if state["online"] else (503, {})
        if path == "/library/sections":
            state["sections_calls"] += 1
            if not state["online"]:
                return 503, {"error": "offline"}
            return 200, {"MediaContainer": {"Directory": [{"key": "2", "title": "Shows", "type": "show", "Location": [{"path": "/media/tv"}]}]}}
        if path == "/library/sections/2/all" and query.get("type") == "2":
            state["shows_calls"] += 1
            return 200, {"MediaContainer": {"totalSize": 1, "size": 1, "Metadata": [{"ratingKey": "500", "title": "Breaking Bad", "year": 2008, "Guid": [{"id": "tmdb://1396"}]}]}}
        if path == "/library/sections/2/all" and query.get("type") == "4":
            return 200, {"MediaContainer": {"totalSize": 2, "size": 2, "Metadata": [
                {"ratingKey": "601", "grandparentRatingKey": "500", "parentIndex": 1, "index": 1, "Media": [{"Part": [{"file": "/tv/BB/S01E01.mkv"}]}]},
                {"ratingKey": "602", "grandparentRatingKey": "500", "parentIndex": 1, "index": 2, "Media": [{"Part": [{"file": "/tv/BB/S01E02.mkv"}]}]},
            ]}}
        return 404, {}

    client, _ = make_test_client(handler)
    store: dict[str, Any] = {}
    plugin = Cirvel(http_client=client, subscribe_chain_factory=lambda: _make_real_subscribe_chain(repo))
    plugin.save_data = lambda k, v, plugin_id=None: store.__setitem__(k, v)
    plugin.get_data = lambda k=None, plugin_id=None: store.get(k) if k else dict(store)
    ms_confs = {"Plex": MediaServerConf(name="Plex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "tok"})}

    with (
        patch("app.plugins.cirvel.MediaServerHelper") as ms_cls,
        patch.object(plugin.systemconfig, "get", side_effect=lambda k: [] if k == SystemConfigKey.Directories else []),
    ):
        ms_cls.return_value.get_configs.return_value = ms_confs
        plugin.init_plugin({"enabled": True, "subscribe_backfill_enabled": True})
        try:
            # 1. 启动时 Plex 离线：/identity 失败后不查媒体库、不标记完成、不空转。
            time.sleep(0.2)
            assert store.get("subscribe_backfill_active") is not True
            assert state["identity_calls"] == 1 and state["sections_calls"] == 0 and state["shows_calls"] == 0

            # 2. 恢复在线后完成全量补集并标记完成。
            state["online"] = True
            plugin.refresh_servers_and_libraries()
            dl = time.monotonic() + 3.0
            while time.monotonic() < dl and store.get("subscribe_backfill_active") is not True:
                time.sleep(0.03)
            assert repo.get(50).note == [1, 2]
            assert state["shows_calls"] == 1

            # 3. 插件停用再启用：清空标记并在重新启用后全量再补一次。
            plugin.init_plugin({"enabled": False, "subscribe_backfill_enabled": True})
            assert store.get("subscribe_backfill_active") is False

            plugin.init_plugin({"enabled": True, "subscribe_backfill_enabled": True})
            dl = time.monotonic() + 3.0
            while time.monotonic() < dl and state["shows_calls"] < 2:
                time.sleep(0.03)
            assert state["shows_calls"] == 2

            # 4. 经真实 /hook 异步入队 library.new，立即返回 200，后台完成第 3 集补录。
            from tests.v3.cirvel.test_hook_receiver import _mount_plugin, _post_hook_multipart

            async def _asave(k: str, v: Any, plugin_id: Any = None) -> None:
                store[k] = v

            plugin.async_save_data = _asave  # type: ignore[method-assign]
            http_test = _mount_plugin(plugin)
            auth = {"X-Cirvel-Key": plugin.get_status().connection.plugin_key}
            resp = _post_hook_multipart(
                http_test,
                {
                    "event": "library.new",
                    "Server": {"title": "Plex", "uuid": "plex-id-1"},
                    "Metadata": {"type": "episode", "grandparentTitle": "Breaking Bad", "year": 2008},
                    "Extra": {"event_id": "sub-ev-3", "kind": "episode", "guids": ["tmdb://1396"], "season": 1, "episodes": [3]},
                },
                headers=auth,
            )
            assert resp.status_code == 200
            dl = time.monotonic() + 3.0
            while time.monotonic() < dl and repo.get(50).note != [1, 2, 3]:
                time.sleep(0.03)
            assert repo.get(50).note == [1, 2, 3]
        finally:
            plugin.stop_service()


def test_real_sqlite_subscribe_chain_backfill_persists_note():
    """直接走宿主真实 SQLite 订阅表与 SubscribeChain.backfill_existing_episodes。"""
    from app.db.adapters.subscription import TransactionalSubscriptionRepository
    from app.db.session import SessionFactory, async_session_scope
    from app.startup.composition.subscription import sync_subscription_mutation_scope

    sub_id, _ = SubscribeOper().add(
        {"media_source": MediaSource.TMDB.value, "media_id": "24680", "season": 1},
        {
            "name": "Real SQLite Show", "year": "2025", "type": MediaType.TV.value,
            "media_source": MediaSource.TMDB.value, "media_id": "24680", "season": 1,
            "total_episode": 8, "start_episode": 1, "lack_episode": 8, "note": [], "state": "R",
        },
    )
    assert sub_id > 0

    def _build_chain() -> SubscribeChain:
        c = SubscribeChain()
        c.subscription_repository = TransactionalSubscriptionRepository(SessionFactory, async_session_scope)
        c.sync_subscription_mutation_scope = sync_subscription_mutation_scope
        c.refresh_subscribe_progress = lambda sub, scene="cirvel": {"scene": scene, "updated": False, "fields": [], "subscribe": sub}  # type: ignore[method-assign]
        return c

    try:
        client, _ = make_test_client(lambda *_: (200, {}))
        mgr = SubscribeBackfillManager(client=client, subscribe_chain_factory=_build_chain)
        assert mgr.enqueue_library_new(
            {
                "event": "library.new",
                "Metadata": {"type": "show", "grandparentTitle": "Real SQLite Show", "year": 2025},
                "Extra": {"kind": "season", "guids": ["tmdb://24680"], "season": 1, "episodes": [1, 2, 3, 4, 5]},
            }
        ) is True
        mgr.process_pending(servers=[], endpoints_by_name={})
        persisted = _build_chain().subscription_repository.get(sub_id)
        assert persisted is not None and persisted.note == [1, 2, 3, 4, 5]
        assert mgr.get_status().recent_activities[0].summary == "已有第 1 至 5 集，不再重复下载"
    finally:
        SubscribeOper().delete(sub_id)
