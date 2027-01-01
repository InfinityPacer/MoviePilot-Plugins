"""
通知三级图片闭环与入库辅助（局部刷新零整库回退、点查补订阅、.plexmatch）单测。
"""

from __future__ import annotations

import copy
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.plugins.cirvel.library import (
    PlexMatch,
    SubscribeBackfill,
    TransferRefresh,
    classify_plexmatch_content,
    parse_transfer_complete,
)
from app.plugins.cirvel.notify import (
    NOTICE_TYPE_DELETE,
    NOTICE_TYPE_PLAY,
    Notifier,
    _detect_temp_image_suffix,
    build_card_activity,
    build_plugin_notification_types,
    card_to_notification,
    safe_whitelisted_image_url,
)
from app.plugins.cirvel.plex_api import PlexServerEndpoint
from app.plugins.cirvel.schemas import PlexLibraryInfo, PlexServerStatus
from app.plugins.cirvel.store import StateStore
from app.schemas.types import MediaImageType, MediaSource, MediaType
from tests.v3.cirvel._helpers import FakeClock, insert_transfer_row, make_test_plex_api

HOOK_FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "moviepilot-hook-v1.json"


def test_three_tier_image_fallback_deferred_cleanup_and_non_duplicate_labels(tmp_path: Path) -> None:
    """
    1. 白名单 URL -> obtain_specific_image -> TEMP_PATH 临时图不立即 unlink（兼容免打扰队列），
       改为写新图或生命周期钩子按 >24h / 最近 32 张上限清理；
    2. card.subtitle 落入首段 NotificationBlock(title=None, text=subtitle)，与「播放」/「删除」rows 零重名。
    """
    assert safe_whitelisted_image_url("data:image/jpeg;base64,AAAA") is None
    assert safe_whitelisted_image_url("https://plex.tv/art.jpg?X-Plex-Token=SECRET") is None
    assert safe_whitelisted_image_url("https://image.tmdb.org/t/p/w1280/ok.jpg") is not None

    ntypes = build_plugin_notification_types()
    by_type = {t.type: t for t in ntypes}
    assert {"ingest_library", "ingest_summary", "media_play", "media_deleted", "server_alert"} <= set(by_type)
    # 全部样本通知字段均无重名标签，且含 subtitle 的样本其首段块承载副标题
    for nt in ntypes:
        assert nt.sample is not None and nt.sample.content is not None
        labels = [f.label for f in nt.sample.content.fields]
        assert len(labels) == len(set(labels)), f"{nt.type} 出现重复字段标签：{labels}"
    # 核对更新后的播放、删除、故障预览样本
    play_sample_content = by_type[NOTICE_TYPE_PLAY].sample.content
    assert play_sample_content is not None
    assert [(f.label, f.value) for f in play_sample_content.fields] == [
        ("设备", "Apple TV · Infuse"),
        ("位置", "上海"),
        ("播放", "1080p 原画 · 网盘直连"),
    ]
    del_sample = by_type[NOTICE_TYPE_DELETE].sample
    assert del_sample is not None and del_sample.content is not None
    assert del_sample.title == "张三移除了《星际穿越》的本地版本"
    assert del_sample.content.fields == []
    assert del_sample.content.blocks[0].text == "媒体库里还有 STRM 版本"
    alert_sample = by_type["server_alert"].sample
    assert alert_sample is not None and alert_sample.content is not None
    assert "后台每小时请求上限" in alert_sample.content.blocks[1].text

    play_prep = card_to_notification(
        {
            "kind": "play",
            "title": "小明正在看《星际穿越》",
            "subtitle": "从第 15 分钟接着看",
            "rows": [
                {"label": "设备", "value": "Apple TV · Infuse"},
                {"label": "位置", "value": "上海"},
                {"label": "播放", "value": "1080p 原画 · 网盘直连"},
            ],
            "quotes": [],
            "footer": "PLEX",
        },
        notice_type=NOTICE_TYPE_PLAY,
    )
    assert play_prep is not None
    assert [f.label for f in play_prep.content.fields] == ["设备", "位置", "播放"]
    assert play_prep.content.blocks[0].title is None and play_prep.content.blocks[0].text == "从第 15 分钟接着看"
    # 仅 Telegram rich_html 保留 <footer>PLEX</footer>，其余渠道（企业微信/飞书/Markdown/纯文本）均去掉末尾服务器名
    from app.schemas.notification import NotificationTextFormat

    rich_html = play_prep.content.render(NotificationTextFormat.RICH_HTML)
    assert "<footer>PLEX</footer>" in rich_html
    assert rich_html.index("从第 15 分钟接着看") < rich_html.index("<table")
    for fmt in (
        NotificationTextFormat.MARKDOWN,
        NotificationTextFormat.CARD_MARKDOWN,
        NotificationTextFormat.MRKDWN,
    ):
        rendered = play_prep.content.render(fmt)
        assert "PLEX" not in rendered
        assert rendered.index("从第 15 分钟接着看") < rendered.index("设备")
    plain = play_prep.content.plain_text()
    assert "PLEX" not in plain
    assert plain.index("从第 15 分钟接着看") < plain.index("设备：Apple TV · Infuse")
    assert play_prep.content.footer == "PLEX"
    assert play_prep.plain_text.startswith("从第 15 分钟接着看\n\n设备：Apple TV · Infuse")
    assert "PLEX" not in play_prep.plain_text

    del_prep = card_to_notification(
        {
            "kind": "deleted",
            "title": "张三移除了《星际穿越》的本地版本",
            "subtitle": "媒体库里还有 STRM 版本",
            "rows": [],
            "quotes": [],
        },
        notice_type=NOTICE_TYPE_DELETE,
    )
    assert del_prep is not None
    assert del_prep.content.fields == []
    assert del_prep.content.blocks[0].title is None and del_prep.content.blocks[0].text == "媒体库里还有 STRM 版本"

    sent: list[dict[str, Any]] = []
    api, _ = make_test_plex_api(lambda *a: (200, b"\xff\xd8\xffARTBYTES"), include_headers=True)

    notifier = Notifier(
        post_message_fn=lambda **kw: sent.append(kw),
        obtain_specific_image_fn=lambda **kw: "https://image.tmdb.org/t/p/w1280/fallback.jpg",
        plex_api=api,
        temp_dir_provider=lambda: tmp_path,
    )
    notifier.configure(ingest=True, play=True, delete=True, alert=True)
    notifier.deliver_card("library.new", {"Extra": {"card": {"kind": "movie", "title": "A", "image_url": "https://image.tmdb.org/t/p/w1280/a.jpg", "rows": [], "quotes": []}}})
    assert sent[-1]["image"] == "https://image.tmdb.org/t/p/w1280/a.jpg" and sent[-1]["native_image"] is False

    notifier.deliver_card("library.new", {"Extra": {"guids": ["tmdb://157336"], "card": {"kind": "movie", "title": "B", "rows": [], "quotes": []}}})
    assert sent[-1]["image"] == "https://image.tmdb.org/t/p/w1280/fallback.jpg" and sent[-1]["native_image"] is False

    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "SECRET_TOK")
    notifier3 = Notifier(
        post_message_fn=lambda **kw: sent.append(kw),
        obtain_specific_image_fn=lambda **kw: None,
        plex_api=api,
        temp_dir_provider=lambda: tmp_path,
    )
    notifier3.configure(ingest=True, play=True, delete=True, alert=True)
    notifier3.deliver_card(
        "media.deleted",
        {"Extra": {"art_path": "/library/metadata/1/art/99", "card": {"kind": "deleted", "title": "Home Video", "rows": [], "quotes": []}}},
        endpoint=ep,
    )
    assert sent[-1]["native_image"] is True
    queued_img = Path(str(sent[-1]["image"]))
    assert "SECRET_TOK" not in str(queued_img) and not str(queued_img).startswith("data:")
    # 关键：deliver_card 返回后临时图仍保留在磁盘，供免打扰时段异步发送队列读取
    assert queued_img.exists()

    # 清理规则 1：超过 24 小时的旧临时图在下次写入或生命周期清理时被删，新图保留
    stale_file = tmp_path / "cirvel-notify-old24h.jpg"
    stale_file.write_bytes(b"\xff\xd8\xffOLD")
    old_ts = time.time() - 25 * 3600.0
    os.utime(stale_file, (old_ts, old_ts))
    assert notifier3.cleanup_temp_images() == 1
    assert not stale_file.exists() and queued_img.exists()

    # 清理规则 2：超出最近 32 张上限时按最旧 mtime 淘汰，始终保留最近 32 张（含刚写的新图）
    now_ts = time.time()
    for i in range(35):
        f = tmp_path / f"cirvel-notify-cap{i:02d}.jpg"
        f.write_bytes(b"\xff\xd8\xffX")
        os.utime(f, (now_ts - 1000 + i, now_ts - 1000 + i))
    notifier3.deliver_card(
        "media.deleted",
        {"Extra": {"art_path": "/library/metadata/1/art/100", "card": {"kind": "deleted", "title": "Home Video 2", "rows": [], "quotes": []}}},
        endpoint=ep,
    )
    remaining = [p for p in tmp_path.glob("cirvel-notify-*") if p.suffix in {".jpg", ".png"}]
    assert len(remaining) == 32
    assert Path(str(sent[-1]["image"])).exists()

    # 回归 P-BE5：PNG 魔数写 .png、HTML 畸形头拒写、清理覆盖 .jpg 与 .png
    notifier3.deliver_card(
        "media.deleted",
        {"Extra": {"card": {"kind": "deleted", "title": "PNG Art", "rows": [], "quotes": []}}},
        thumb_bytes=b"\x89PNG\r\n\x1a\nFAKEPNG",
    )
    png_path = Path(str(sent[-1]["image"]))
    assert sent[-1]["native_image"] is True and png_path.suffix == ".png" and png_path.exists()

    notifier3.deliver_card(
        "media.deleted",
        {"Extra": {"card": {"kind": "deleted", "title": "Bad HTML", "rows": [], "quotes": []}}},
        thumb_bytes=b"<html><body>502 Bad Gateway</body></html>",
    )
    assert sent[-1]["native_image"] is False and sent[-1]["image"] is None

    old_png = tmp_path / "cirvel-notify-old24h.png"
    old_png.write_bytes(b"\x89PNG\r\n\x1a\nOLD")
    os.utime(old_png, (old_ts, old_ts))
    assert notifier3.cleanup_temp_images() >= 1
    assert not old_png.exists() and png_path.exists()


def test_obtain_image_from_guids_uses_media_type_not_card_action(tmp_path: Path) -> None:
    """剧集播放、停止与删除补图按实际媒体类别传 MediaType.TV，不被卡片动作名 play/stop/deleted 误导成电影。"""
    fixture = json.loads(HOOK_FIXTURE_PATH.read_text(encoding="utf-8"))
    samples = fixture["hook"]["samples"]

    calls: list[dict[str, Any]] = []
    sent: list[dict[str, Any]] = []

    def _obtain(*, mediaid: int, mtype: MediaType, image_type: MediaImageType) -> str:
        calls.append({"mediaid": mediaid, "mtype": mtype, "image_type": image_type})
        return f"https://image.tmdb.org/t/p/w1280/{mtype.name.lower()}-{mediaid}.jpg"

    notifier = Notifier(
        post_message_fn=lambda **kw: sent.append(kw),
        obtain_specific_image_fn=_obtain,
        temp_dir_provider=lambda: tmp_path,
    )
    notifier.configure(ingest=True, play=True, delete=True, alert=True)

    # 1. 剧集播放（直接取同步样例 media_play，去 image_url）：card.kind="play" 但 Metadata.type="episode" -> TV
    tv_play = copy.deepcopy(samples["media_play"])
    tv_play["Extra"]["card"].pop("image_url", None)
    assert notifier.deliver_card("media.play", tv_play) is True
    assert calls[-1] == {"mediaid": 19885, "mtype": MediaType.TV, "image_type": MediaImageType.Backdrop}
    assert sent[-1]["image"] == "https://image.tmdb.org/t/p/w1280/tv-19885.jpg"

    # 2. 剧集停止：card.kind="stop" 但 Metadata.type="episode" -> TV
    tv_stop = copy.deepcopy(tv_play)
    tv_stop["event"] = "media.stop"
    tv_stop["Extra"]["card"]["kind"] = "stop"
    assert notifier.deliver_card("media.stop", tv_stop) is True
    assert calls[-1] == {"mediaid": 19885, "mtype": MediaType.TV, "image_type": MediaImageType.Backdrop}

    # 3. 剧集删除卡：Extra.kind="deleted_card", card.kind="deleted", Metadata.type="show" -> TV
    tv_deleted = {
        "event": "media.deleted",
        "Metadata": {"type": "show", "title": "已删除剧集", "Guid": [{"id": "tmdb://19885"}]},
        "Extra": {
            "kind": "deleted_card",
            "guids": ["tmdb://19885"],
            "movie_count": 0,
            "show_count": 1,
            "episode_count": 3,
            "card": {"kind": "deleted", "title": "已删除 3 集", "rows": [], "quotes": []},
        },
    }
    assert notifier.deliver_card("media.deleted", tv_deleted) is True
    assert calls[-1] == {"mediaid": 19885, "mtype": MediaType.TV, "image_type": MediaImageType.Backdrop}

    # 4. 剧集删除卡缺 Metadata 时按 show_count / movie_count 仍判 TV
    tv_deleted_no_meta = {
        "event": "media.deleted",
        "Extra": {
            "kind": "deleted_card",
            "guids": ["tmdb://19885"],
            "movie_count": 0,
            "show_count": 1,
            "episode_count": 2,
            "card": {"kind": "deleted", "title": "已删除 2 集", "rows": [], "quotes": []},
        },
    }
    assert notifier.deliver_card("media.deleted", tv_deleted_no_meta) is True
    assert calls[-1] == {"mediaid": 19885, "mtype": MediaType.TV, "image_type": MediaImageType.Backdrop}

    # 5. 电影删除卡（直接取同步样例 media_deleted_card，去 image_url）-> MOVIE
    movie_deleted = copy.deepcopy(samples["media_deleted_card"])
    movie_deleted["Extra"]["card"].pop("image_url", None)
    assert notifier.deliver_card("media.deleted", movie_deleted) is True
    assert calls[-1] == {"mediaid": 157336, "mtype": MediaType.MOVIE, "image_type": MediaImageType.Backdrop}

    # 6. 电影播放 -> MOVIE
    movie_play = {
        "event": "media.play",
        "Metadata": {"type": "movie", "title": "星际穿越", "Guid": [{"id": "tmdb://157336"}]},
        "Extra": {"guids": ["tmdb://157336"], "card": {"kind": "play", "title": "正在看《星际穿越》", "rows": [], "quotes": []}},
    }
    assert notifier.deliver_card("media.play", movie_play) is True
    assert calls[-1] == {"mediaid": 157336, "mtype": MediaType.MOVIE, "image_type": MediaImageType.Backdrop}

    # 7. send_release_summary 无海报或非白名单海报时复用 guids + media_type 走 obtain_specific_image 补图
    assert notifier.send_release_summary(
        titles=["NoHistMovie"],
        file_count=1,
        freed_bytes=4096,
        server_name="MainPlex",
        poster="http://local.lan/not-whitelisted.jpg",
        guids=["tmdb://603"],
        media_type="movie",
    ) is True
    assert calls[-1] == {"mediaid": 603, "mtype": MediaType.MOVIE, "image_type": MediaImageType.Backdrop}
    assert sent[-1]["image"] == "https://image.tmdb.org/t/p/w1280/movie-603.jpg"
    assert sent[-1]["native_image"] is False

    assert notifier.send_release_summary(
        titles=["NoHistShow"],
        file_count=3,
        freed_bytes=8192,
        server_name="MainPlex",
        poster=None,
        guids=["tmdb://83867"],
        media_type="tv",
    ) is True
    assert calls[-1] == {"mediaid": 83867, "mtype": MediaType.TV, "image_type": MediaImageType.Backdrop}
    assert sent[-1]["image"] == "https://image.tmdb.org/t/p/w1280/tv-83867.jpg"


def test_transfer_refresh_point_verify_no_full_scan(tmp_path: Path) -> None:
    """整理后局部刷新仅查最近变动页与 find_work_items 点查，不整库翻页。"""
    media_dir = tmp_path / "movies" / "Inception (2010)"
    media_dir.mkdir(parents=True)
    video = media_dir / "Inception.mkv"
    video.write_bytes(b"I" * 1024)

    clock = FakeClock(5000.0)
    refreshed: list[str] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/1/refresh":
            refreshed.append(query.get("path", ""))
            return 200, {}
        if path == "/library/sections/1/all" and query.get("sort") == "updatedAt:desc":
            return 200, {"MediaContainer": {"totalSize": 500000, "Metadata": []}}
        if path == "/library/sections/1/all" and query.get("guid") == "tmdb://27205":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "1", "title": "Inception", "year": 2010, "Guid": [{"id": "tmdb://27205"}], "Media": [{"id": 1, "Part": [{"id": 1, "file": str(video)}]}]}]}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "refreshing": False}]}}
        if path == "/activities":
            return 200, {"MediaContainer": {"Activity": []}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "movies")])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    tr = TransferRefresh(plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: (str(tmp_path / "movies"),), schedule_once=lambda *a: True, clock=clock, debounce_seconds=5.0, verify_delay_seconds=300.0)

    target = parse_transfer_complete({"transferinfo": {"success": True, "target_item": {"path": str(video), "storage": "local", "type": "file"}}, "mediainfo": {"type": MediaType.MOVIE, "title": "Inception", "year": 2010, "tmdb_id": 27205}})
    assert target is not None
    tr.enqueue_target(target)
    clock.advance(6.0)
    tr.process_due_refreshes()
    assert refreshed == [str(media_dir)]

    clock.advance(301.0)
    tr.process_due_verifies()
    assert tr.get_status().attention_items == []


def test_transfer_refresh_timer_always_picks_earliest_deadline(tmp_path: Path) -> None:
    """回归 P-BE2：enqueue_target / process_due_refreshes / process_due_verifies 调度一律取全队列最早到期剩余秒数。"""
    dir_a = tmp_path / "movies" / "Alpha (2020)"
    dir_b = tmp_path / "movies" / "Beta (2021)"
    dir_a.mkdir(parents=True)
    dir_b.mkdir(parents=True)
    vid_a = dir_a / "Alpha.mkv"
    vid_b = dir_b / "Beta.mkv"
    vid_a.write_bytes(b"A" * 512)
    vid_b.write_bytes(b"B" * 512)

    clock = FakeClock(1000.0)
    sched_calls: list[tuple[str, float]] = []
    scanning = [True]

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/1/refresh":
            return 200, {}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "refreshing": scanning[0]}]}}
        if path == "/activities":
            return 200, {"MediaContainer": {"Activity": []}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(
        name="MainPlex",
        host="http://plex:32400",
        server_id="s1",
        libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "movies")])],
        libraries_synced_at=1.0,
    )
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    tr = TransferRefresh(
        plex_api=api,
        store=store,
        servers_provider=lambda: ([srv], {"MainPlex": ep}),
        roots_provider=lambda: (str(tmp_path / "movies"),),
        schedule_once=lambda jid, _fn, _n, delay: sched_calls.append((jid, delay)) or True,
        clock=clock,
        debounce_seconds=5.0,
        verify_delay_seconds=300.0,
    )

    t_a = parse_transfer_complete({"transferinfo": {"success": True, "target_item": {"path": str(vid_a), "storage": "local", "type": "file"}}, "mediainfo": {"type": MediaType.MOVIE, "title": "Alpha", "year": 2020}})
    t_b = parse_transfer_complete({"transferinfo": {"success": True, "target_item": {"path": str(vid_b), "storage": "local", "type": "file"}}, "mediainfo": {"type": MediaType.MOVIE, "title": "Beta", "year": 2021}})

    # 1. t=1000 入队 A（ready_at=1005），t=1004 入队 B（ready_at=1009）-> 必须按最早到期的 A 约 1.0s，绝不用 B 覆盖成 5.0s
    tr.enqueue_target(t_a)
    assert sched_calls[-1] == ("transfer_refresh_due", 5.0)
    clock.advance(4.0)
    tr.enqueue_target(t_b)
    assert sched_calls[-1] == ("transfer_refresh_due", 1.0)

    # 2. t=1005 A 刷新进入核对（check_at=1305）；t=1290 B 刷新进入核对（check_at=1590）-> 核对定时器取 15.0s 而非 300.0s
    clock.advance(1.0)  # t=1005
    tr.process_due_refreshes()
    assert sched_calls[-1] == ("transfer_verify_due", 300.0)
    clock.advance(285.0)  # t=1290
    tr.process_due_refreshes()
    assert sched_calls[-1] == ("transfer_verify_due", 15.0)

    # 3. t=1305 A 因 Plex 仍在扫描顺延至 1605，但 B 将在 1590 到期 -> 下次核对延迟取 285.0s（B）而非 300.0s（A）
    clock.advance(15.0)  # t=1305
    tr.process_due_verifies()
    assert sched_calls[-1] == ("transfer_verify_due", 285.0)


def test_subscribe_backfill_and_plexmatch_narrow_backfill(tmp_path: Path) -> None:
    """补订阅点查无全库分页；.plexmatch 保护用户内容并走窄列主键游标补全。"""
    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/2/all" and query.get("guid") == "tmdb://19885":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "500", "title": "Sherlock", "Guid": [{"id": "tmdb://19885"}]}]}}
        if path == "/library/sections/2/all" and query.get("show.id") == "500":
            return 200, {"MediaContainer": {"totalSize": 2, "Metadata": [
                {"ratingKey": "501", "grandparentRatingKey": "500", "parentIndex": 1, "index": 1, "Media": [{"id": 1, "Part": [{"id": 1, "file": "/tv/S01E01.mkv"}]}]},
                {"ratingKey": "502", "grandparentRatingKey": "500", "parentIndex": 1, "index": 2, "Media": [{"id": 2, "Part": [{"id": 2, "file": "/tv/S01E02.mkv"}]}]},
            ]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="2", title="Shows", type="show", locations=["/tv"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    sub = SimpleNamespace(id=7, name="Sherlock", year="2010", type=MediaType.TV.value, media_source=MediaSource.TMDB, media_id="19885", season=1, poster=None)
    backfilled: list[list[int]] = []
    fake_chain = SimpleNamespace(
        subscription_repository=SimpleNamespace(list=lambda: [sub], get=lambda sid: sub),
        backfill_existing_episodes=lambda s, eps, **kw: (backfilled.append(list(eps)), {"accepted": list(eps)})[1],
    )
    sb = SubscribeBackfill(plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), subscribe_chain_factory=lambda: fake_chain, clock=FakeClock())
    assert sb.backfill_subscriptions(None) is True
    assert backfilled == [[1, 2]]
    assert store.is_subscribe_backfill_done() is True
    sub_acts = store.list_subscribe_activities()
    assert len(sub_acts) == 1
    assert sub_acts[0].summary == "订阅进度漏记了 Plex 已有的第 1 至 2 集，已补标为已下载"

    # 带 episode_group 与 season=0 特别篇的订阅在 library.new 与全量补订阅中均不漏查，由宿主 backfill_existing_episodes 过滤范围
    eg_sub = SimpleNamespace(
        id=9, name="Frieren", year="2023", type=MediaType.TV.value,
        media_source=MediaSource.TMDB, media_id="209867", season=2, episode_group="65a1b2c3", poster=None,
    )
    sp_sub = SimpleNamespace(
        id=10, name="Frieren", year="2023", type=MediaType.TV.value,
        media_source=MediaSource.TMDB, media_id="209867", season=0, episode_group="65a1b2c3", poster=None,
    )
    eg_calls: list[tuple[int, list[int]]] = []
    eg_chain = SimpleNamespace(
        subscription_repository=SimpleNamespace(list=lambda: [eg_sub, sp_sub], get=lambda sid: eg_sub if sid == 9 else sp_sub),
        backfill_existing_episodes=lambda s, eps, **kw: (
            eg_calls.append((s.id, list(eps))),
            {"accepted": [e for e in eps if e <= 10]},
        )[1],
    )
    sb_eg = SubscribeBackfill(
        plex_api=api, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}),
        subscribe_chain_factory=lambda: eg_chain, clock=FakeClock(),
    )
    assert sb_eg.handle_library_new({
        "Metadata": {"type": "episode", "grandparentTitle": "Frieren", "year": 2023},
        "Extra": {"kind": "episode", "season": 2, "episodes": [1, 2, 11], "guids": ["tmdb://209867"]},
    }) is True
    assert sb_eg.handle_library_new({
        "Metadata": {"type": "episode", "grandparentTitle": "Frieren", "year": 2023},
        "Extra": {"kind": "episode", "season": 0, "episodes": [1], "guids": ["tmdb://209867"]},
    }) is True
    assert eg_calls == [(9, [1, 2, 11]), (10, [1])]

    tv_root = tmp_path / "tv"
    show_a = tv_root / "Sherlock (2010)" / "Season 01"
    show_b = tv_root / "CustomShow" / "Season 01"
    show_a.mkdir(parents=True)
    show_b.mkdir(parents=True)
    (show_a / "S01E01.mkv").write_bytes(b"a")
    (show_b / "S01E01.mkv").write_bytes(b"b")
    (show_b.parent / ".plexmatch").write_text("title: My Custom\ntmdbid: 999\n", encoding="utf-8")
    assert classify_plexmatch_content("title: My Custom\ntmdbid: 999\n")[0] == "user_content"

    insert_transfer_row(src=str(tmp_path / "pm_a.mkv"), dest=str(show_a / "S01E01.mkv"), dest_storage="local", type=MediaType.TV.value, media_source=MediaSource.TMDB.value, media_id="19885")
    insert_transfer_row(src=str(tmp_path / "pm_b.mkv"), dest=str(show_b / "S01E01.mkv"), dest_storage="local", type=MediaType.TV.value, media_source=MediaSource.TMDB.value, media_id="88888")

    pm = PlexMatch(store=store, clock=FakeClock())
    pm.configure(enabled=True)
    summary = pm.backfill_from_transfer_history(configured_local_roots=(str(tv_root),))
    assert summary.written >= 1 and summary.skipped_user_content >= 1
    assert "tmdbid: 19885" in (show_a.parent / ".plexmatch").read_text(encoding="utf-8")
    assert (os.stat(show_a.parent / ".plexmatch").st_mode & 0o777) == 0o644
    assert "title: My Custom" in (show_b.parent / ".plexmatch").read_text(encoding="utf-8")


def test_strict_temp_image_magic_and_stateless_obtain_poster_url(tmp_path: Path) -> None:
    """_detect_temp_image_suffix 仅接受 PNG/JPEG 魔数，obtain_poster_url 按 TMDB 编号无状态补取海报。"""
    assert _detect_temp_image_suffix(b"\x89PNG\r\n\x1a\nrest") == ".png"
    assert _detect_temp_image_suffix(b"\xff\xd8\xff\xe0\x00\x10JFIF") == ".jpg"
    assert _detect_temp_image_suffix(b"\xff\xd8\xffOK") == ".jpg"
    for bad in (
        b"",
        b"\xff\xd8\xff",
        b"GIF89a123456",
        b"RIFF1234WEBP",
        b"%PDF-1.7",
        b"plain text error body",
        b"<html>502</html>",
    ):
        assert _detect_temp_image_suffix(bad) is None

    sent: list[dict[str, Any]] = []
    calls: list[dict[str, Any]] = []

    def _obtain(*, mediaid: int, mtype: MediaType, image_type: MediaImageType) -> str:
        calls.append({"mediaid": mediaid, "mtype": mtype, "image_type": image_type})
        if mediaid == 500:
            raise RuntimeError("tmdb timeout")
        if mediaid == 403:
            return "data:image/png;base64,AAAA"
        return f"https://image.tmdb.org/t/p/w500/{mtype.name.lower()}-{mediaid}.jpg"

    notifier = Notifier(
        post_message_fn=lambda **kw: sent.append(kw),
        obtain_specific_image_fn=_obtain,
        temp_dir_provider=lambda: tmp_path,
    )
    notifier.configure(ingest=True, play=True, delete=True, alert=True)

    # 非 PNG/JPEG 附件降级纯文本通知，不落临时图
    notifier.deliver_card(
        "media.deleted",
        {"Extra": {"card": {"kind": "deleted", "title": "NotImage", "rows": [], "quotes": []}}},
        thumb_bytes=b"plain text error body",
    )
    assert sent[-1]["image"] is None and sent[-1]["native_image"] is False
    assert list(tmp_path.glob("cirvel-notify-*")) == []

    # obtain_poster_url 正常补海报（电影/剧集）、过滤不安全 URL、异常或无 TMDB 编号静默返回 None
    assert notifier.obtain_poster_url(["imdb://tt1", "tmdb://157336"], "movie") == (
        "https://image.tmdb.org/t/p/w500/movie-157336.jpg"
    )
    assert calls[-1] == {"mediaid": 157336, "mtype": MediaType.MOVIE, "image_type": MediaImageType.Poster}
    assert notifier.obtain_poster_url(["tmdb://1396"], "tv") == "https://image.tmdb.org/t/p/w500/tv-1396.jpg"
    assert calls[-1] == {"mediaid": 1396, "mtype": MediaType.TV, "image_type": MediaImageType.Poster}
    assert notifier.obtain_poster_url(["imdb://tt999"], "movie") is None
    assert notifier.obtain_poster_url(["tmdb://500"], "movie") is None
    assert notifier.obtain_poster_url(["tmdb://403"], "movie") is None

    # obtain_backdrop_url 仅请求横版 Backdrop 且严守白名单公网 HTTPS 域名
    card_movie = {"kind": "movie", "title": "Dune"}
    assert notifier.obtain_backdrop_url(
        {"Extra": {"guids": ["tmdb://693134"], "card": card_movie}}, card_movie
    ) == "https://image.tmdb.org/t/p/w500/movie-693134.jpg"
    assert calls[-1] == {"mediaid": 693134, "mtype": MediaType.MOVIE, "image_type": MediaImageType.Backdrop}
    assert notifier.obtain_backdrop_url({"Extra": {"guids": ["imdb://tt1"]}}, card_movie) is None
    assert notifier.obtain_backdrop_url({"Extra": {"guids": ["tmdb://403"]}}, card_movie) is None


def test_lead_subtitle_ordering_quotes_collapsed_and_host_template_compat() -> None:
    """
    1. 有 subtitle 且有 fields 与 quotes 时，rich_html / markdown / card_markdown / mrkdwn / plain_text
       均保持 副标题 -> 字段表格 -> 折叠引用块 顺序，且 quotes 保持 collapsed=True；
    2. 无 subtitle（has_lead=False）且存在无标题 quote 与 fields 时，quote 不得被误提到字段之前；
    3. dataclasses.replace 与宿主 plugin_notice_variables 完整保留 blocks/fields 与 has_lead。
    """
    from dataclasses import replace

    from app.application.messaging.template.plugin import plugin_notice_variables
    from app.schemas.message import Message
    from app.schemas.notification import NotificationTextFormat

    movie_prep = card_to_notification(
        {
            "kind": "movie",
            "title": "星际穿越 (2014)",
            "subtitle": "新增科幻电影 · 评分 8.5 · 2 小时 49 分",
            "rows": [
                {"label": "画质", "value": "4K · 杜比视界 · HEVC"},
                {"label": "音轨", "value": "国语 · 英语 Atmos"},
            ],
            "quotes": [{"lines": ["近未来的地球已不适合耕种。"], "expandable": False}],
            "footer": "客厅 Plex",
        },
        notice_type="ingest_library",
    )
    assert movie_prep is not None
    assert getattr(movie_prep.content, "has_lead") is True
    assert movie_prep.content.blocks[0].text == "新增科幻电影 · 评分 8.5 · 2 小时 49 分"
    assert movie_prep.content.blocks[0].collapsed is False
    assert movie_prep.content.blocks[1].text == "近未来的地球已不适合耕种。"
    assert movie_prep.content.blocks[1].collapsed is True

    # rich_html：<h3>标题</h3><p>副标题</p><table...>字段</table><blockquote expandable>简介</blockquote><footer>页脚</footer>
    html = movie_prep.content.render(NotificationTextFormat.RICH_HTML)
    assert html.startswith("<h3>星际穿越 (2014)</h3><p>新增科幻电影 · 评分 8.5 · 2 小时 49 分</p><table")
    assert html.index("<p>新增科幻电影") < html.index("<table") < html.index("<blockquote expandable>近未来的地球")
    assert html.endswith("<footer>客厅 Plex</footer>")

    # markdown / card_markdown / mrkdwn / plain_text：副标题在字段前、简介在字段后、无页脚
    for fmt in (
        NotificationTextFormat.MARKDOWN,
        NotificationTextFormat.CARD_MARKDOWN,
        NotificationTextFormat.MRKDWN,
    ):
        rendered = movie_prep.content.render(fmt)
        assert rendered.index("新增科幻电影") < rendered.index("画质") < rendered.index("近未来的地球")
        assert "客厅 Plex" not in rendered
    plain = movie_prep.content.plain_text()
    assert plain.index("新增科幻电影") < plain.index("画质：4K") < plain.index("近未来的地球")
    assert "客厅 Plex" not in plain

    # 宿主自定义模板变量与 dataclasses.replace 兼容
    replaced = replace(movie_prep.content, title="自定义标题")
    assert getattr(replaced, "has_lead") is True
    assert replaced.render(NotificationTextFormat.RICH_HTML).startswith("<h3>自定义标题</h3><p>新增科幻电影")
    msg = Message(title=movie_prep.title, text=movie_prep.plain_text, rich_content=movie_prep.content)
    notice_vars = plugin_notice_variables(msg)
    assert notice_vars["blocks"][0]["text"] == "新增科幻电影 · 评分 8.5 · 2 小时 49 分"
    assert notice_vars["blocks"][1]["collapsed"] is True
    assert [f["label"] for f in notice_vars["fields"]] == ["画质", "音轨"]

    # has_lead=False：无 subtitle 但有无标题 quote 与 fields 时，字段必须在 quote 之前
    no_sub_prep = card_to_notification(
        {
            "kind": "movie",
            "title": "无副标题卡片",
            "rows": [{"label": "画质", "value": "1080P"}],
            "quotes": [{"lines": ["这是一段无标题引用"], "expandable": False}],
            "footer": "客厅 Plex",
        },
        notice_type="ingest_library",
    )
    assert no_sub_prep is not None
    assert getattr(no_sub_prep.content, "has_lead") is False
    assert len(no_sub_prep.content.blocks) == 1 and no_sub_prep.content.blocks[0].collapsed is True
    no_sub_html = no_sub_prep.content.render(NotificationTextFormat.RICH_HTML)
    assert no_sub_html.index("<table") < no_sub_html.index("<blockquote expandable>这是一段无标题引用")
    no_sub_md = no_sub_prep.content.render(NotificationTextFormat.MARKDOWN)
    assert no_sub_md.index("画质") < no_sub_md.index("这是一段无标题引用")
    no_sub_plain = no_sub_prep.content.plain_text()
    assert no_sub_plain.index("画质：1080P") < no_sub_plain.index("这是一段无标题引用")


def test_send_release_summary_four_states_without_rows(tmp_path: Path) -> None:
    """释放本地汇总通知不输出 rows 表格，覆盖单部（单/多文件）、多部（含超 5 部截断）、0 字节硬链接与空片名四态。"""
    sent: list[dict[str, Any]] = []
    notifier = Notifier(post_message_fn=lambda **kw: sent.append(kw), temp_dir_provider=lambda: tmp_path)
    notifier.configure(ingest=False, play=False, delete=True, alert=False)

    # 1. 单部 1 文件且腾出空间
    assert notifier.send_release_summary(titles=["星际穿越"], file_count=1, freed_bytes=2 * 1024**3, server_name="客厅 Plex") is True
    msg1 = sent[-1]
    assert msg1["title"] == "《星际穿越》已释放本地空间"
    assert msg1["rich_content"].fields == []
    assert [b.text for b in msg1["rich_content"].blocks] == ["移除本地文件，腾出 2 GB，媒体库仍可播放 STRM 版本"]

    # 2. 单部多文件（如整季剧集）且腾出空间
    assert notifier.send_release_summary(titles=["神探夏洛克"], file_count=6, freed_bytes=12 * 1024**3, server_name="客厅 Plex") is True
    msg2 = sent[-1]
    assert msg2["title"] == "《神探夏洛克》已释放本地空间"
    assert msg2["rich_content"].fields == []
    assert [b.text for b in msg2["rich_content"].blocks] == ["移除 6 个本地文件，腾出 12 GB，媒体库仍可播放 STRM 版本"]

    # 3. 多部（超过 5 部列前 5 部 + 「 等」）
    titles6 = ["片一", "片二", "片三", "片四", "片五", "片六"]
    assert notifier.send_release_summary(titles=titles6, file_count=8, freed_bytes=30 * 1024**3, server_name="客厅 Plex") is True
    msg3 = sent[-1]
    assert msg3["title"] == "已释放 6 部影视的本地空间"
    assert msg3["rich_content"].fields == []
    assert msg3["rich_content"].blocks[0].text == "共移除 8 个本地文件，腾出 30 GB，媒体库仍可播放 STRM 版本"
    assert msg3["rich_content"].blocks[1].text == "片一 · 片二 · 片三 · 片四 · 片五 等"
    assert msg3["rich_content"].blocks[1].collapsed is True

    # 4. 0 字节硬链接（单部 / 多部 / 空片名）
    assert notifier.send_release_summary(titles=["硬链电影"], file_count=1, freed_bytes=0) is True
    assert sent[-1]["title"] == "《硬链电影》已移除本地版本"
    assert sent[-1]["rich_content"].fields == []
    assert sent[-1]["rich_content"].blocks[0].text == "文件还有其他硬链接，暂未腾出空间，媒体库仍可播放 STRM 版本"

    assert notifier.send_release_summary(titles=["片甲", "片乙"], file_count=2, freed_bytes=0) is True
    assert sent[-1]["title"] == "已移除 2 部影视的本地版本"
    assert sent[-1]["rich_content"].blocks[0].text == "文件还有其他硬链接，暂未腾出空间，媒体库仍可播放 STRM 版本"
    assert sent[-1]["rich_content"].blocks[1].text == "片甲 · 片乙"

    assert notifier.send_release_summary(titles=["  ", ""], file_count=3, freed_bytes=0) is True
    assert sent[-1]["title"] == "已移除 3 个本地文件"
    assert sent[-1]["rich_content"].blocks[0].text == "文件还有其他硬链接，暂未腾出空间，媒体库仍可播放 STRM 版本"

    # 5. 空片名且腾出空间
    assert notifier.send_release_summary(titles=[], file_count=2, freed_bytes=1024**3) is True
    assert sent[-1]["title"] == "已释放 2 个本地文件"
    assert sent[-1]["rich_content"].fields == []
    assert [b.text for b in sent[-1]["rich_content"].blocks] == ["腾出 1 GB，媒体库仍可播放 STRM 版本"]


def test_obtain_summary_posters_interleave_dedup_whitelist_budget_and_store_roundtrip(tmp_path: Path) -> None:
    """汇总补图交错取电影/剧集、按 (media_type, tmdb_id) 去重、仅留白名单、受 2.5s 预算与 4 张上限约束，且落盘向后兼容。"""
    from unittest.mock import patch

    calls: list[tuple[MediaType, int]] = []

    def _obtain(*, mediaid: int, mtype: MediaType, image_type: MediaImageType) -> str | None:
        assert image_type == MediaImageType.Poster
        calls.append((mtype, mediaid))
        if mediaid == 900:
            return "http://insecure.example.com/non-whitelist.jpg"
        if mediaid == 901:
            return "https://image.tmdb.org/t/p/w500/dup.jpg"
        if mediaid == 902:
            return "https://image.tmdb.org/t/p/w500/dup.jpg"
        return f"https://image.tmdb.org/t/p/w500/{mtype.name.lower()}-{mediaid}.jpg"

    notifier = Notifier(
        post_message_fn=lambda **_: None,
        obtain_specific_image_fn=_obtain,
        temp_dir_provider=lambda: tmp_path,
    )

    # 1. 电影/剧集交错抓取（m0, s0, m1, s1），跳过无 TMDB 编号/重复 (media_type, tmdb_id) 项；
    # 电影与剧集允许相同数字 tmdb_id（TMDB 电影/剧集独立命名空间），非白名单 URL 与重复 URL 均不计入结果，上限 4 张。
    extra = {
        "kind": "summary",
        "movies": [
            {"guids": ["imdb://tt0001"]},
            {"guids": ["tmdb://101"]},
            {"guids": ["tmdb://101"]},
            {"guids": ["tmdb://900"]},
            {"guids": ["tmdb://902"]},
            {"guids": ["tmdb://102"]},
        ],
        "shows": [
            {"guids": ["tmdb://101"]},
            {"guids": ["tmdb://901"]},
            {"guids": ["tmdb://202"]},
            {"guids": ["tmdb://203"]},
        ],
    }
    posters = notifier.obtain_summary_posters(extra, limit=4)
    assert posters == [
        "https://image.tmdb.org/t/p/w500/movie-101.jpg",
        "https://image.tmdb.org/t/p/w500/tv-101.jpg",
        "https://image.tmdb.org/t/p/w500/dup.jpg",
        "https://image.tmdb.org/t/p/w500/tv-202.jpg",
    ]
    # 调用顺序：m(101) -> s(101) -> m(900 被白名单过滤) -> s(901 得 dup.jpg) -> m(902 重复 URL 跳过) -> s(202 凑满 4 张停止)
    assert calls == [
        (MediaType.MOVIE, 101),
        (MediaType.TV, 101),
        (MediaType.MOVIE, 900),
        (MediaType.TV, 901),
        (MediaType.MOVIE, 902),
        (MediaType.TV, 202),
    ]

    # 2. 2.5s 总预算耗尽时立即截断，不再继续外调
    calls.clear()
    ticks = iter([100.0, 100.5, 102.6, 103.0])
    with patch("app.plugins.cirvel.notify.time.monotonic", side_effect=lambda: next(ticks)):
        budgeted = notifier.obtain_summary_posters(
            {"movies": [{"guids": ["tmdb://301"]}, {"guids": ["tmdb://302"]}], "shows": [{"guids": ["tmdb://401"]}]},
            limit=4,
        )
    assert budgeted == ["https://image.tmdb.org/t/p/w500/movie-301.jpg"]
    assert calls == [(MediaType.MOVIE, 301)]

    # 3. build_card_activity 在 summary 时接受 card/extra 中最多 4 张白名单海报，非白名单丢弃；非 summary 不读取 posters
    sum_act = build_card_activity(
        {
            "kind": "summary",
            "title": "新增 6 部影视",
            "posters": [
                "https://image.tmdb.org/t/p/w500/c1.jpg",
                "http://evil.local/bad.jpg",
                "https://assets.fanart.tv/fanart/c2.jpg",
            ],
        },
        event_id="sum-posters-1",
        completed_at=1000.0,
        extra={
            "kind": "summary",
            "movie_count": 4,
            "show_count": 2,
            "posters": [
                "https://image.tmdb.org/t/p/w500/c1.jpg",
                "https://metadata-static.plex.tv/c3.jpg",
                "https://image.tmdb.org/t/p/w500/c4.jpg",
                "https://image.tmdb.org/t/p/w500/c5.jpg",
            ],
        },
    )
    assert sum_act.backdrop is None
    assert sum_act.posters == [
        "https://image.tmdb.org/t/p/w500/c1.jpg",
        "https://assets.fanart.tv/fanart/c2.jpg",
        "https://metadata-static.plex.tv/c3.jpg",
        "https://image.tmdb.org/t/p/w500/c4.jpg",
    ]
    single_act = build_card_activity(
        {
            "kind": "movie",
            "title": "星际穿越 (2014)",
            "image_url": "https://image.tmdb.org/t/p/w1280/bd.jpg",
            "posters": ["https://image.tmdb.org/t/p/w500/ignored.jpg"],
        },
        event_id="single-1",
        completed_at=1001.0,
    )
    assert single_act.posters == []

    # 4. StateStore 落盘与重载保留 posters，同时兼容缺少 posters 字段的旧动态记录
    bucket: dict[str, Any] = {}
    store1 = StateStore(get_data=bucket.get, save_data=bucket.__setitem__, clock=FakeClock(2000.0))
    store1.add_recent(sum_act)
    # 注入一条旧版无 posters 字段的持久化活动验证向后兼容
    legacy_raw = single_act.model_dump(mode="json")
    legacy_raw.pop("posters", None)
    bucket["activity_log"]["recent_activities"].insert(0, legacy_raw)

    store2 = StateStore(get_data=bucket.get, save_data=bucket.__setitem__, clock=FakeClock(2005.0))
    store2.load()
    reloaded = {a.activity_id: a for a in store2.list_recent()}
    assert reloaded["ingest:sum-posters-1"].posters == sum_act.posters
    assert reloaded["ingest:single-1"].posters == []
