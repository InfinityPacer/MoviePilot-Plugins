"""
通用订阅查询/动作接口、剧集组汇总与 Plex 删空自动取消订阅单测。
"""

from __future__ import annotations

import asyncio
import json
import threading
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from starlette.requests import Request

from app.application.chain.context import configure_chain_runtime_context_provider, get_chain_runtime_context
from app.application.subscription.delete import SyncDeleteSubscribeCommand
from app.application.subscription.mutation import SyncSubscriptionMutationService
from app.chain.subscribe import SubscribeChain
from app.db.adapters.outbox import SqlAlchemyOutboxDispatchStore, SqlAlchemyOutboxStager
from app.db.adapters.subscription import SessionSubscriptionRepository, TransactionalSubscriptionRepository
from app.db.models.subscribe import Subscribe, subscription_identity_key
from app.db.oper.subscribe import SubscribeOper
from app.db.session import SessionFactory
from app.db.uow import SqlAlchemyUnitOfWork, run_sync_transaction
from app.plugins.cirvel.history import build_tv_episode_groups_stmt
from app.plugins.cirvel.schemas import IntegrationEvent
from app.schemas.system import MediaServerConf, ServiceInfo
from app.schemas.types import MediaSource, MediaType, MessageType, SystemConfigKey
from tests.v3.cirvel._helpers import insert_transfer_row, make_plugin
from tests.v3.cirvel.test_plugin_and_hooks import _asgi_post_hook, _build_plugin_app


@contextmanager
def _session_scope(builder: Any):
    session = SessionFactory()
    try:
        yield builder(session, SessionSubscriptionRepository(session), SqlAlchemyUnitOfWork(session), SqlAlchemyOutboxStager(session), SqlAlchemyOutboxDispatchStore(SessionFactory))
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _wire_real_subscription_chain_context():
    """将测试会话内的 ChainRuntimeContext 接到隔离 SQLite，真实校验订阅表约束与事务。"""
    orig = get_chain_runtime_context()
    new_ctx = replace(
        orig,
        subscription_repository=TransactionalSubscriptionRepository(SessionFactory, None),  # type: ignore[arg-type]
        sync_subscription_mutation_scope=lambda: _session_scope(
            lambda _s, r, u, o, d: SyncSubscriptionMutationService(repository=r, unit_of_work=u, outbox=o, dispatch_store=d, publish_modified=lambda _p: None)
        ),
        sync_subscription_delete_scope=lambda: _session_scope(
            lambda _s, r, u, o, d: SyncDeleteSubscribeCommand(repository=r, unit_of_work=u, publish_deleted=lambda _p: None, report_deleted=lambda _p: True, outbox=o, dispatch_store=d)
        ),
    )
    configure_chain_runtime_context_provider(lambda: new_ctx)
    try:
        yield
    finally:
        configure_chain_runtime_context_provider(lambda: orig)


def _post(endpoint: Any, path: str, body: Any, *, key: str = "") -> tuple[int, dict[str, Any]]:
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else b""
    headers = [(b"content-type", b"application/json")] + ([(b"x-cirvel-key", key.encode("utf-8"))] if key else [])
    sent = [False]

    async def receive():
        if sent[0]:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent[0] = True
        return {"type": "http.request", "body": raw, "more_body": False}

    resp = asyncio.run(endpoint(Request({"type": "http", "method": "POST", "path": path, "headers": headers}, receive)))
    return resp.status_code, json.loads(resp.body) if resp.body else {}


def _insert_sub(**kwargs: Any) -> int:
    defaults: dict[str, Any] = {
        "name": "测试作品", "year": "2024", "type": MediaType.TV.value, "media_source": MediaSource.TMDB.value,
        "media_id": "1396", "season": 1, "total_episode": 10, "start_episode": 1, "lack_episode": 10, "note": [],
        "state": "R", "username": "admin", "best_version": 0, "episode_priority": {}, "filter_groups": [],
        "episode_group": None, "date": "2026-01-01 00:00:00", **kwargs,
    }
    if isinstance(defaults.get("media_source"), MediaSource):
        defaults["media_source"] = defaults["media_source"].value
    defaults["identity_key"] = subscription_identity_key(defaults)
    return run_sync_transaction(lambda s: (row := Subscribe(**defaults), s.add(row), s.flush(), int(row.id))[-1])


def _ms_helper_multi(server_id: str = "uuid-main"):
    secs = [SimpleNamespace(key=k, title=t, type=tp, locations=[loc]) for k, t, tp, loc in (("1", "Movies", "movie", "/media/movies"), ("2", "Shows A", "show", "/media/shows"), ("3", "Shows B", "show", "/media/anime"))]
    inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier=server_id), _libraries=secs)
    conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK"})
    svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
    return SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})


def test_subscriptions_query_auth_limits_matching_priority_and_web_urls() -> None:
    """校验 /subscriptions/query 鉴权、50 条上限、episode_group、season=0 特别篇、多用户优先级与外链。"""
    key, list_calls = "q" * 48, [0]
    real_chain = SubscribeChain()
    orig_list = real_chain.subscription_repository.list
    real_chain.subscription_repository = SimpleNamespace(
        list=lambda state=None: (list_calls.__setitem__(0, list_calls[0] + 1), orig_list(state))[1],
        get=real_chain.subscription_repository.get,
    )
    plugin, _, _, _ = make_plugin(lambda *a: (200, {}), subscribe_chain_factory=lambda: real_chain, ms_helper_factory=_ms_helper_multi)
    plugin.init_plugin({"enabled": True, "plugin_key": key})
    q_fn = plugin.api_cirvel_subscriptions_query

    assert _post(q_fn, "/subscriptions/query", {"items": []}, key="")[0] == 401
    assert _post(q_fn, "/subscriptions/query", {"items": []}, key="bad")[0] == 401
    assert _post(q_fn, "/subscriptions/query", {"items": []}, key=key) == (200, {"items": {}}) and list_calls[0] == 0
    over = [{"key": f"k{i}", "media_type": "movie", "tmdb_id": i + 1} for i in range(51)]
    assert _post(q_fn, "/subscriptions/query", {"items": over}, key=key) == (400, {"error": "invalid_payload"})

    _insert_sub(name="葬送的芙莉莲", year="2023", media_id="209867", season=2, episode_group="65a1b2c3", state="R")
    _insert_sub(name="神探夏洛克", year="2010", media_id="19885", season=0, state="S")
    _insert_sub(name="沙丘", year="2021", type=MediaType.MOVIE.value, media_id="438631", season=None, state="S", best_version=1, username="u1")
    _insert_sub(name="沙丘", year="2021", type=MediaType.MOVIE.value, media_id="438631", season=None, state="R", best_version=0, username="u2")
    _insert_sub(name="绝命毒师", year="2008", media_id="1396", season=1, state="R", best_version=0, username="u1")
    _insert_sub(name="绝命毒师", year="2008", media_id="1396", season=1, state="R", best_version=1, username="u2")
    _insert_sub(name="漫长的季节", year="2023", media_source=MediaSource.Douban, media_id="35426925", season=1, state="R")

    items = [
        {"key": "eg-tv", "media_type": "tv", "tmdb_id": 209867, "season": 2, "title": "葬送的芙莉莲", "year": 2023},
        {"key": "sp-tv", "media_type": "tv", "tmdb_id": 19885, "season": 0, "title": "神探夏洛克", "year": 2010},
        {"key": "sp-s1", "media_type": "tv", "tmdb_id": 19885, "season": 1, "title": "神探夏洛克", "year": 2010},
        {"key": "dune", "media_type": "movie", "tmdb_id": 438631, "title": "沙丘", "year": 2021},
        {"key": "bb", "media_type": "tv", "tmdb_id": 1396, "season": 1, "title": "绝命毒师", "year": 2008},
        {"key": "douban", "media_type": "tv", "douban_id": "35426925", "season": 1},
        {"key": "title-fb", "media_type": "tv", "tmdb_id": 999999, "title": "漫长的季节", "year": 2023, "season": 1},
        {"key": "conflict", "media_type": "movie", "tmdb_id": 777777, "title": "沙丘", "year": 2021},
        {"key": "unsub", "media_type": "movie", "tmdb_id": 157336, "imdb_id": "tt0816692", "title": "星际穿越", "year": 2014},
        {"key": "tvdb", "media_type": "tv", "tvdb_id": "81189", "title": "纯TVDB剧", "year": 2020, "season": 1},
        {"key": "bad-imdb", "media_type": "movie", "imdb_id": "not-an-imdb", "title": "非法IMDb", "year": 2020},
        {"key": "ok-imdb", "media_type": "movie", "imdb_id": "tt0816692", "title": "合法IMDb", "year": 2014},
    ]

    with patch("app.plugins.cirvel.subscriptions.host_settings") as mock_settings:
        mock_settings.APP_DOMAIN = ""
        code, body = _post(q_fn, "/subscriptions/query", {"items": items}, key=key)
        assert code == 200 and list_calls[0] == 1
        res = body["items"]
        assert res["eg-tv"] == {"mode": "subscribe", "paused": False, "episode_group": "65a1b2c3", "web_path": "/subscribe/tv", "web_url": None}
        assert res["sp-tv"] == {"mode": "subscribe", "paused": True, "episode_group": None, "web_path": "/subscribe/tv", "web_url": None}
        assert res["sp-s1"]["mode"] == "none" and res["conflict"]["mode"] == "none"
        assert res["dune"] == {"mode": "subscribe", "paused": False, "episode_group": None, "web_path": "/subscribe/movie", "web_url": None}
        assert res["bb"] == {"mode": "upgrade", "paused": False, "episode_group": None, "web_path": "/subscribe/tv", "web_url": None}
        assert res["douban"]["mode"] == "subscribe" and res["title-fb"]["mode"] == "subscribe"
        assert res["unsub"]["mode"] == "none" and res["unsub"]["web_path"].startswith("/media?media_source=themoviedb&media_id=157336")
        assert res["tvdb"]["web_path"] is None and res["tvdb"]["web_url"] is None and res["bad-imdb"]["web_path"] is None
        assert res["ok-imdb"]["web_path"].startswith("/media?media_source=imdb&media_id=tt0816692")

        mock_settings.APP_DOMAIN = "https://mp.example.com/"
        _, ubody = _post(q_fn, "/subscriptions/query", {"items": [items[0], items[8]]}, key=key)
        assert ubody["items"]["eg-tv"]["web_url"] == "https://mp.example.com/subscribe/tv"
        assert ubody["items"]["unsub"]["web_url"].startswith("https://mp.example.com/media?")

        mock_settings.APP_DOMAIN = "not-a-valid-domain"
        _, bbody = _post(q_fn, "/subscriptions/query", {"items": [items[0]]}, key=key)
        assert bbody["items"]["eg-tv"]["web_url"] is None

    plugin.init_plugin({"enabled": False, "plugin_key": key})
    assert _post(q_fn, "/subscriptions/query", {"items": []}, key=key)[0] == 404
    plugin.stop_service()


def test_subscriptions_action_all_six_actions_and_async_search() -> None:
    """校验 /subscriptions/action 六类动作、异步搜索、M1/M6/M7 边界与参数校验。"""
    key = "a" * 48
    add_calls: list[dict[str, Any]] = []
    search_calls: list[dict[str, Any]] = []

    class _TestChain(SubscribeChain):
        def add(self, **kwargs: Any):
            add_calls.append(dict(kwargs))
            sid = _insert_sub(
                name=kwargs.get("title") or "新建", year=str(kwargs.get("year") or ""),
                type=kwargs["mtype"].value, media_source=kwargs.get("media_source") or MediaSource.TMDB,
                media_id=str(kwargs.get("media_id") or "1"), season=kwargs.get("season"),
                episode_group=kwargs.get("episode_group"), best_version=int(kwargs.get("best_version") or 0),
                total_episode=12 if kwargs["mtype"] == MediaType.TV else 0,
                lack_episode=12 if kwargs["mtype"] == MediaType.TV else 0, state="N",
            )
            return sid, "新增订阅成功"

        def search(self, **kwargs: Any):
            search_calls.append(dict(kwargs))

    plugin, _, _, sched = make_plugin(lambda *a: (200, {}), subscribe_chain_factory=_TestChain, ms_helper_factory=_ms_helper_multi)
    plugin.init_plugin({"enabled": True, "plugin_key": key})
    plugin.systemconfig.get = lambda k: ["4K-HDR-洗版"] if k == SystemConfigKey.BestVersionFilterRuleGroups else None
    act = lambda body, k=key: _post(plugin.api_cirvel_subscriptions_action, "/subscriptions/action", body, key=k)
    oper = SubscribeOper()

    # 1. subscribe 新建（不传 note/best_version，带 episode_group）+ 异步搜索
    code, body = act({"action": "subscribe", "work": {"media_type": "tv", "tmdb_id": 209867, "title": "葬送的芙莉莲", "year": 2023, "season": 2, "episode_group": "65a1b2c3"}})
    assert code == 200 and body["status"]["mode"] == "subscribe" and body["status"]["episode_group"] == "65a1b2c3"
    assert "note" not in add_calls[-1] and "best_version" not in add_calls[-1] and add_calls[-1]["episode_group"] == "65a1b2c3"
    assert search_calls == [] and len(sched) == 1
    sched[-1][1]()
    assert search_calls[-1] == {"sid": oper.list()[0].id, "state": None, "manual": True}

    # 2. backfill_missing：新建 best_version=0；已有剔除缺集/清 priority/写组；空 missing 全清；撞组跳过
    code, body = act({"action": "backfill_missing", "work": {"media_type": "tv", "tmdb_id": 1396, "title": "绝命毒师", "year": 2008, "season": 1}, "missing_episodes": [3, 5]})
    assert code == 200 and add_calls[-1]["best_version"] == 0 and body["status"]["mode"] == "subscribe"

    sid_bb = _insert_sub(name="老友记", year="1994", media_id="1668", season=1, total_episode=6, lack_episode=0, note=[1, 2, 3, 4, 5, 6], episode_priority={"1": 100, "2": 100, "3": 100, "5": 90}, current_priority=100, state="S", best_version=1)
    assert act({"action": "backfill_missing", "work": {"media_type": "tv", "tmdb_id": 1668, "season": 1, "episode_group": "eg-friends"}, "missing_episodes": [3, 5]})[0] == 200
    sub_bb = oper.get(sid_bb)
    assert sub_bb.note == [1, 2, 4, 6] and sub_bb.episode_priority == {"1": 100, "2": 100} and sub_bb.current_priority is None
    assert sub_bb.lack_episode == 2 and sub_bb.state == "R" and sub_bb.episode_group == "eg-friends"

    assert act({"action": "backfill_missing", "work": {"media_type": "tv", "tmdb_id": 1668, "season": 1}})[0] == 200
    sub_bb2 = oper.get(sid_bb)
    assert sub_bb2.note == [] and sub_bb2.episode_priority == {} and sub_bb2.lack_episode == 6

    sid_plain = _insert_sub(name="海贼王", year="1999", media_id="37854", season=1, total_episode=5, note=[1, 2, 3])
    _insert_sub(name="海贼王", year="1999", media_id="37854", season=1, total_episode=5, note=[1], state="S", episode_group="eg-taken")
    assert act({"action": "backfill_missing", "work": {"media_type": "tv", "tmdb_id": 37854, "season": 1, "episode_group": "eg-taken"}, "missing_episodes": [2]})[0] == 200
    assert oper.get(sid_plain).episode_group is None

    # 3. upgrade：已有补默认洗版组、保留自定义组；新建传 best_version=1
    sid_up = _insert_sub(name="星际穿越", year="2014", type=MediaType.MOVIE.value, media_id="157336", season=None, total_episode=1, lack_episode=0, current_priority=80, episode_priority={"1": 80}, state="S")
    code, body = act({"action": "upgrade", "work": {"media_type": "movie", "tmdb_id": 157336, "title": "星际穿越", "year": 2014}})
    sub_up = oper.get(sid_up)
    assert code == 200 and body["status"]["mode"] == "upgrade" and sub_up.best_version == 1 and sub_up.current_priority is None
    assert sub_up.episode_priority == {} and sub_up.lack_episode == 1 and sub_up.state == "R" and sub_up.filter_groups == ["4K-HDR-洗版"]

    code, body = act({"action": "upgrade", "work": {"media_type": "movie", "tmdb_id": 603, "title": "黑客帝国", "year": 1999}})
    assert code == 200 and add_calls[-1]["best_version"] == 1 and body["status"]["mode"] == "upgrade"

    sid_fg = _insert_sub(name="阿凡达", year="2009", type=MediaType.MOVIE.value, media_id="19995", season=None, total_episode=1, lack_episode=0, filter_groups=["自定义高码"])
    assert act({"action": "upgrade", "work": {"media_type": "movie", "tmdb_id": 19995, "title": "阿凡达", "year": 2009}})[0] == 200
    assert oper.get(sid_fg).filter_groups == ["自定义高码"]

    # 4. 鉴权、非法载荷、M1（纯 TVDB）、M7（分集洗版展开基线）、M6（跨源命中与并发消失）
    assert act({"action": "subscribe", "work": {"media_type": "movie", "tmdb_id": 1}}, k="wrong")[0] == 401
    for bad in ({"action": "bad_act", "work": {"media_type": "movie", "tmdb_id": 1}}, {"action": "subscribe", "work": {"media_type": "tv", "tmdb_id": 1}}, *({"action": "backfill_missing", "work": {"media_type": "tv", "tmdb_id": 1668, "season": 1}, "missing_episodes": m} for m in ([None], [""], [3, None], [0], [-2], ["٣"]))):
        assert act(bad)[0] == 400

    assert act({"action": "subscribe", "work": {"media_type": "tv", "tvdb_id": "81189", "title": "纯TVDB剧", "year": 2020, "season": 1}})[0] == 200
    assert add_calls[-1]["media_source"] is None and add_calls[-1]["media_id"] is None and add_calls[-1]["title"] == "纯TVDB剧"

    sid_bv = _insert_sub(name="权力的游戏", year="2011", media_id="1399", season=1, total_episode=6, lack_episode=0, note=[1, 2, 3, 4, 5, 6], episode_priority={}, current_priority=100, state="S", best_version=1, best_version_full=0)
    assert act({"action": "backfill_missing", "work": {"media_type": "tv", "tmdb_id": 1399, "season": 1}, "missing_episodes": [3, 5]})[0] == 200
    sub_bv = oper.get(sid_bv)
    assert sub_bv.note == [1, 2, 4, 6] and sub_bv.episode_priority == {"1": 100, "2": 100, "4": 100, "6": 100} and sub_bv.current_priority is None

    sid_cross = _insert_sub(name="跨源命中剧", year="2022", media_id="55501", season=1, total_episode=4, lack_episode=0, note=[1, 2, 3, 4], state="S")
    cross_work = {"media_type": "tv", "douban_id": "999888", "title": "豆瓣别名", "year": 2022, "season": 1}
    plugin._subscriptions._chain_factory = type("_CrossHit", (_TestChain,), {"add": lambda self, **kw: (add_calls.append(dict(kw)), (sid_cross, "订阅已存在"))[1]})
    assert act({"action": "upgrade", "work": cross_work})[0] == 200
    assert oper.get(sid_cross).best_version == 1 and oper.get(sid_cross).filter_groups == ["4K-HDR-洗版"]
    assert act({"action": "backfill_missing", "work": cross_work, "missing_episodes": [2]})[0] == 200
    assert oper.get(sid_cross).note == [1, 3, 4] and oper.get(sid_cross).lack_episode == 1

    _insert_sub(name="并发消失片", year="2024", type=MediaType.MOVIE.value, media_id="66601", season=None, state="S")
    delete_on_update = {"do": False}
    vanish_cm = contextmanager(lambda: (yield SimpleNamespace(update=lambda sid, *a, **kw: (oper.delete(sid) if delete_on_update["do"] else None, None)[1])))
    plugin._subscriptions._chain_factory = lambda: (c := _TestChain(), setattr(c, "sync_subscription_mutation_scope", vanish_cm), c)[2]
    assert act({"action": "resume", "work": {"media_type": "movie", "tmdb_id": 66601}})[0] == 404
    delete_on_update["do"] = True
    add_before = len(add_calls)
    code, body = act({"action": "subscribe", "work": {"media_type": "movie", "tmdb_id": 66601, "title": "并发消失片", "year": 2024}})
    assert code == 200 and len(add_calls) == add_before + 1 and body["status"]["paused"] is False
    plugin._subscriptions._chain_factory = _TestChain

    # 5. search / resume 404 & 正常流 + cancel 幂等删除
    missing = {"media_type": "movie", "tmdb_id": 987654, "title": "不存在"}
    assert act({"action": "search", "work": missing})[0] == 404 and act({"action": "resume", "work": missing})[0] == 404

    sid_p = _insert_sub(name="盗梦空间", year="2010", type=MediaType.MOVIE.value, media_id="27205", season=None, state="S")
    w_p = {"media_type": "movie", "tmdb_id": 27205}
    assert act({"action": "resume", "work": w_p})[0] == 200 and oper.get(sid_p).state == "R"
    assert act({"action": "search", "work": w_p})[0] == 200
    for _ in range(2):
        code, body = act({"action": "cancel", "work": w_p})
        assert code == 200 and body["status"]["mode"] == "none" and oper.get(sid_p) is None
    plugin.stop_service()


def test_episode_groups_priority_narrow_sql_and_no_stale_fallback() -> None:
    """校验 /episode-groups 窄列查询、Subscribe > TransferHistory 优先级与最新为空绝不回退旧组。"""
    assert [c.name for c in build_tv_episode_groups_stmt().selected_columns] == ["id", "media_source", "media_id", "episode_group"]

    for src, dest, mtype, mid, eg, ok in (
        ("/dl/bb1.mkv", "/tv/bb/S01E01.mkv", MediaType.TV.value, "1396", "eg-hist-old", True),
        ("/dl/fr1.mkv", "/tv/fr/S01E01.mkv", MediaType.TV.value, "209867", "eg-hist", True),
        ("/dl/sh1.mkv", "/tv/sh/S01E01.mkv", MediaType.TV.value, "19885", "eg-sh-old", True),
        ("/dl/sh2.mkv", "/tv/sh/S01E02.mkv", MediaType.TV.value, "19885", "eg-sh-new", True),
        ("/dl/of1.mkv", "/tv/of/S01E01.mkv", MediaType.TV.value, "2316", "eg-of-old", True),
        ("/dl/of2.mkv", "/tv/of/S01E02.mkv", MediaType.TV.value, "2316", None, True),
        ("/dl/mv1.mkv", "/movies/m.mkv", MediaType.MOVIE.value, "157336", "eg-movie", True),
        ("/dl/fail1.mkv", "/tv/f/S01E01.mkv", MediaType.TV.value, "8888", "eg-fail", False),
    ):
        insert_transfer_row(src=src, dest=dest, type=mtype, media_source=MediaSource.TMDB.value, media_id=mid, episode_group=eg, status=ok)

    _insert_sub(name="绝命毒师", media_id="1396", season=1, episode_group="eg-sub-now")
    _insert_sub(name="葬送的芙莉莲", media_id="209867", season=1, episode_group="eg-sub-old", date="2026-01-01 00:00:00")
    _insert_sub(name="葬送的芙莉莲", media_id="209867", season=2, episode_group=None, date="2026-02-01 00:00:00")

    key = "g" * 48
    plugin, _, _, _ = make_plugin(lambda *a: (200, {}), ms_helper_factory=_ms_helper_multi)
    plugin.init_plugin({"enabled": True, "plugin_key": key})
    assert _post(plugin.api_cirvel_episode_groups, "/episode-groups", {}, key="bad")[0] == 401
    assert _post(plugin.api_cirvel_episode_groups, "/episode-groups", {}, key=key) == (200, {"groups": {"1396": "eg-sub-now", "19885": "eg-sh-new"}})
    plugin.stop_service()


def test_delete_cancel_subscribe_gate_strict_plex_check_concurrency_and_notifications() -> None:
    """校验删片取消订阅闸门、实时重读新库防误退订、strict_errors 中止、12 集并发单发通知与特别篇。"""
    key, plex_mode, sent_msgs = "d" * 48, {"mode": "error_on_lib3", "sections": "base"}, []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections":
            if plex_mode["sections"] == "error":
                return 500, {"error": "sections_boom"}
            dirs = [
                {"key": "1", "title": "Movies", "type": "movie", "Location": [{"path": "/media/movies"}]},
                {"key": "2", "title": "Shows A", "type": "show", "Location": [{"path": "/media/shows"}]},
                {"key": "3", "title": "Shows B", "type": "show", "Location": [{"path": "/media/anime"}]},
            ]
            if plex_mode["sections"] == "with_new_lib4":
                dirs.append({"key": "4", "title": "New Shows C", "type": "show", "Location": [{"path": "/media/new"}]})
            return 200, {"MediaContainer": {"Directory": dirs}}
        if plex_mode["mode"] == "error_on_lib3" and path == "/library/sections/3/all":
            return 500, {"error": "plex_boom"}
        alive_map = {"alive_in_lib3": ("/library/sections/3/all", "500", "501", 2, "/tv/S01E02.mkv"), "alive_in_new_lib4": ("/library/sections/4/all", "700", "701", 5, "/new/S01E05.mkv")}
        if (spec := alive_map.get(plex_mode["mode"])) and path == spec[0]:
            if query.get("guid") == "tmdb://1396":
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": spec[1], "title": "绝命毒师", "Guid": [{"id": "tmdb://1396"}]}]}}
            if query.get("show.id") == spec[1]:
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": spec[2], "grandparentRatingKey": spec[1], "parentIndex": 1, "index": spec[3], "Media": [{"id": 1, "Part": [{"id": 1, "file": spec[4]}]}]}]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    plugin, _, _, _ = make_plugin(handler, ms_helper_factory=_ms_helper_multi, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    plugin.post_message = lambda **kw: sent_msgs.append(kw)
    plugin.init_plugin({"enabled": True, "plugin_key": key, "linked_cleanup_enabled": False, "cloud_delete_enabled": False, "delete_cancel_subscribe_enabled": True})
    app, oper = _build_plugin_app(plugin), SubscribeOper()

    sid_s1 = _insert_sub(name="绝命毒师", year="2008", media_id="1396", season=1, episode_group="eg-bb")
    sid_s2 = _insert_sub(name="绝命毒师", year="2008", media_id="1396", season=2, episode_group="eg-bb")
    sid_sp = _insert_sub(name="神探夏洛克", year="2010", media_id="19885", season=0, poster="https://image.tmdb.org/t/p/w500/sp-poster.jpg")
    sid_mv = _insert_sub(name="星际穿越", year="2014", type=MediaType.MOVIE.value, media_id="157336", season=None, poster="https://image.tmdb.org/t/p/w500/mv-poster.jpg", backdrop="https://image.tmdb.org/t/p/w1280/mv-backdrop.jpg")

    def _del_ep(eid: str, *, tmdb: int, show: str, season: int, ep: int, rem: list[dict] | None = None) -> dict[str, Any]:
        return {"event": "media.deleted", "Server": {"title": "MainPlex", "uuid": "uuid-main"}, "Extra": {"event_id": eid, "time": 1766700100, "item": {"type": "episode", "show_title": show, "year": 2008, "season": season, "episode": ep, "guids": [f"tmdb://{tmdb}"]}, "deleted_parts": [{"path": f"/media/shows/{show}/S{season:02d}E{ep:02d}.mkv", "kind": "local", "size": 1000}], "remaining_parts": rem or []}}

    # 1-3. 有剩余版本 / strict_errors 500 / 另一库或缓存外新建 4 号库仍有存活 / 拉库报错均不退订且不污染缓存
    for eid, mode, secs, rem in (("ev-rem", "error_on_lib3", "base", [{"path": "/strm/S01E01.strm", "kind": "strm"}]), ("ev-err", "error_on_lib3", "base", None), ("ev-alive", "alive_in_lib3", "base", None), ("ev-new-lib", "alive_in_new_lib4", "with_new_lib4", None), ("ev-sec-err", "empty", "error", None)):
        plex_mode.update(mode=mode, sections=secs)
        assert asyncio.run(_asgi_post_hook(app, _del_ep(eid, tmdb=1396, show="绝命毒师", season=1, ep=1, rem=rem), key=key)).status_code == 200
        assert oper.get(sid_s1) is not None and sent_msgs == []
    assert plugin._store.list_jobs() == [] and all(len(s.libraries) == 3 for s in plugin._get_cached_servers())

    # 4. 12 集并发删空第 1 季 -> 只删 1 次、不动第 2 季、仅发 1 条订阅通知
    plex_mode.update(mode="empty", sections="base")
    barrier, results, lock = threading.Barrier(12, timeout=5.0), [], threading.Lock()

    def _worker(ep_num: int) -> None:
        ev = IntegrationEvent.model_validate({"event_id": f"conc-ep-{ep_num}", "type": "media.deleted", "item": {"type": "episode", "show_title": "绝命毒师", "year": 2008, "season": 1, "episode": ep_num, "guids": ["tmdb://1396"]}, "deleted_parts": [{"path": f"/media/shows/bb/S01E{ep_num:02d}.mkv", "kind": "local"}], "remaining_parts": []})
        barrier.wait()
        ok = plugin._subscriptions.handle_plex_deleted_cancel("uuid-main", ev)
        with lock:
            results.append(ok)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(1, 13)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10.0)
    assert results.count(True) == 1 and oper.get(sid_s1) is None and oper.get(sid_s2) is not None
    assert len(sent_msgs) == 1 and sent_msgs[0]["mtype"] == MessageType.Subscribe and sent_msgs[0]["title"] == "已停止追更《绝命毒师》第 1 季"

    # 5-6. season=0 特别篇（无 backdrop 回退 poster）与电影删空通知（优先 16:9 backdrop）
    assert asyncio.run(_asgi_post_hook(app, _del_ep("ev-sp", tmdb=19885, show="神探夏洛克", season=0, ep=1), key=key)).status_code == 200
    assert oper.get(sid_sp) is None and sent_msgs[-1]["title"] == "已停止追更《神探夏洛克》特别篇" and sent_msgs[-1]["image"] == "https://image.tmdb.org/t/p/w500/sp-poster.jpg"

    mv_payload = {"event": "media.deleted", "Server": {"title": "MainPlex", "uuid": "uuid-main"}, "Extra": {"event_id": "ev-mv-1", "time": 1766700200, "item": {"type": "movie", "title": "星际穿越", "year": 2014, "guids": ["tmdb://157336"]}, "deleted_parts": [{"path": "/media/movies/Interstellar.mkv", "kind": "local"}], "remaining_parts": []}}
    assert asyncio.run(_asgi_post_hook(app, mv_payload, key=key)).status_code == 200
    assert oper.get(sid_mv) is None and sent_msgs[-1]["title"] == "已取消订阅《星际穿越》" and sent_msgs[-1]["image"] == "https://image.tmdb.org/t/p/w1280/mv-backdrop.jpg" and plugin._store.list_jobs() == []
    plugin.stop_service()
