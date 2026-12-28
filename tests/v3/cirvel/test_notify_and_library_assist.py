"""
通知三级图片闭环（Bug ⑤）与入库辅助（局部刷新零整库回退、点查补订阅、.plexmatch）单测。
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.plugins.cirvel.library_assist import (
    PlexMatchManager,
    SubscribeBackfillManager,
    TransferRefreshManager,
    classify_plexmatch_content,
    parse_transfer_complete,
)
from app.plugins.cirvel.notify_relay import NotifyRelay, build_plugin_notification_types, safe_whitelisted_image_url
from app.plugins.cirvel.plex_gateway import PlexServerEndpoint
from app.plugins.cirvel.schemas import PlexLibraryInfo, PlexServerStatus
from app.plugins.cirvel.state_store import CirvelStateStore
from app.schemas.types import MediaSource, MediaType
from tests.v3.cirvel._helpers import FakeClock, insert_transfer_row, make_test_gateway


def test_bug5_three_tier_image_fallback_and_forbidden_urls(tmp_path: Path) -> None:
    """Bug ⑤：白名单公网 URL -> obtain_specific_image -> TEMP_PATH 临时文件用完即删；严禁 Base64 或带 Token Plex URL。"""
    # 拒绝 Base64 和带 X-Plex-Token 的 URL
    assert safe_whitelisted_image_url("data:image/jpeg;base64,AAAA") is None
    assert safe_whitelisted_image_url("https://plex.tv/art.jpg?X-Plex-Token=SECRET") is None
    assert safe_whitelisted_image_url("https://image.tmdb.org/t/p/w1280/ok.jpg") is not None

    # 5 类通知类型声明含 media_deleted
    types = {t.type for t in build_plugin_notification_types()}
    assert {"ingest_library", "ingest_summary", "media_play", "media_deleted", "server_alert"} <= types

    sent: list[dict[str, Any]] = []
    gw, _ = make_test_gateway(lambda *a: (200, b"\xff\xd8\xffARTBYTES"), include_headers=True)

    # 1 级：白名单公网 URL
    relay = NotifyRelay(post_message_fn=lambda **kw: sent.append(kw), obtain_specific_image_fn=lambda **kw: "https://image.tmdb.org/t/p/w1280/fallback.jpg", gateway=gw, temp_dir_provider=lambda: tmp_path)
    relay.configure(ingest=True, play=True, delete=True, alert=True)
    relay.deliver_card("library.new", {"Extra": {"card": {"kind": "movie", "title": "A", "image_url": "https://image.tmdb.org/t/p/w1280/a.jpg", "rows": [], "quotes": []}}})
    assert sent[-1]["image"] == "https://image.tmdb.org/t/p/w1280/a.jpg" and sent[-1]["native_image"] is False

    # 2 级：无公网图但有 TMDB GUID -> 调 obtain_specific_image
    relay.deliver_card("library.new", {"Extra": {"guids": ["tmdb://157336"], "card": {"kind": "movie", "title": "B", "rows": [], "quotes": []}}})
    assert sent[-1]["image"] == "https://image.tmdb.org/t/p/w1280/fallback.jpg" and sent[-1]["native_image"] is False

    # 3 级：无公网图也无外部编号 -> 拉 Extra.art_path 写 TEMP_PATH 临时文件，native_image=True，发完即删
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "SECRET_TOK")
    seen_exists = []

    def _capture_and_check(**kw: Any) -> None:
        img = kw.get("image")
        seen_exists.append(bool(img and Path(img).exists()))
        assert "SECRET_TOK" not in str(img) and not str(img).startswith("data:")
        sent.append(kw)

    relay3 = NotifyRelay(post_message_fn=_capture_and_check, obtain_specific_image_fn=lambda **kw: None, gateway=gw, temp_dir_provider=lambda: tmp_path)
    relay3.configure(ingest=True, play=True, delete=True, alert=True)
    relay3.deliver_card("media.deleted", {"Extra": {"art_path": "/library/metadata/1/art/99", "card": {"kind": "deleted", "title": "Home Video", "rows": [], "quotes": []}}}, endpoint=ep)
    assert seen_exists == [True]
    assert sent[-1]["native_image"] is True
    assert list(tmp_path.glob("cirvel-notify-*.jpg")) == []


def test_transfer_refresh_point_verify_no_full_scan(tmp_path: Path) -> None:
    """整理后局部刷新仅查最近变动页与 find_work_items 点查，绝不整库翻页。"""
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

    gw, _ = make_test_gateway(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "movies")])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    tr = TransferRefreshManager(gateway=gw, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), roots_provider=lambda: (str(tmp_path / "movies"),), schedule_once=lambda *a: True, clock=clock, debounce_seconds=5.0, verify_delay_seconds=300.0)

    target = parse_transfer_complete({"transferinfo": {"success": True, "target_item": {"path": str(video), "storage": "local", "type": "file"}}, "mediainfo": {"type": MediaType.MOVIE, "title": "Inception", "year": 2010, "tmdb_id": 27205}})
    assert target is not None
    tr.enqueue_target(target)
    clock.advance(6.0)
    tr.process_due_refreshes()
    assert refreshed == [str(media_dir)]

    clock.advance(301.0)
    tr.process_due_verifies()
    assert tr.get_status().attention_items == []  # 点查确认已入库，无误报


def test_subscribe_backfill_and_plexmatch_narrow_backfill(tmp_path: Path) -> None:
    """补订阅点查零全库分页；.plexmatch 保护用户内容并走窄列主键游标补全。"""
    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/2/all" and query.get("guid") == "tmdb://19885":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "500", "title": "Sherlock", "Guid": [{"id": "tmdb://19885"}]}]}}
        if path == "/library/sections/2/all" and query.get("show.id") == "500":
            return 200, {"MediaContainer": {"totalSize": 2, "Metadata": [
                {"ratingKey": "501", "grandparentRatingKey": "500", "parentIndex": 1, "index": 1, "Media": [{"id": 1, "Part": [{"id": 1, "file": "/tv/S01E01.mkv"}]}]},
                {"ratingKey": "502", "grandparentRatingKey": "500", "parentIndex": 1, "index": 2, "Media": [{"id": 2, "Part": [{"id": 2, "file": "/tv/S01E02.mkv"}]}]},
            ]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    gw, _ = make_test_gateway(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    data: dict[str, Any] = {}
    store = CirvelStateStore(get_data=data.get, save_data=data.__setitem__, clock=FakeClock())
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="2", title="Shows", type="show", locations=["/tv"])], libraries_synced_at=1.0)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    sub = SimpleNamespace(id=7, name="Sherlock", year="2010", type=MediaType.TV.value, media_source=MediaSource.TMDB, media_id="19885", season=1, poster=None)
    backfilled: list[list[int]] = []
    fake_chain = SimpleNamespace(
        subscription_repository=SimpleNamespace(list=lambda: [sub], get=lambda sid: sub),
        backfill_existing_episodes=lambda s, eps, **kw: (backfilled.append(list(eps)), {"accepted": list(eps)})[1],
    )
    sb = SubscribeBackfillManager(gateway=gw, store=store, servers_provider=lambda: ([srv], {"MainPlex": ep}), subscribe_chain_factory=lambda: fake_chain, clock=FakeClock())
    assert sb.backfill_subscriptions(None) is True
    assert backfilled == [[1, 2]]
    assert store.is_subscribe_backfill_done() is True

    # .plexmatch 测试：保留用户自定义内容 + 写入 0644 + 窄列补全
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

    pm = PlexMatchManager(store=store, clock=FakeClock())
    pm.configure(enabled=True)
    summary = pm.backfill_from_transfer_history(configured_local_roots=(str(tv_root),))
    assert summary.written >= 1 and summary.skipped_user_content >= 1
    assert "tmdbid: 19885" in (show_a.parent / ".plexmatch").read_text(encoding="utf-8")
    assert (os.stat(show_a.parent / ".plexmatch").st_mode & 0o777) == 0o644
    assert "title: My Custom" in (show_b.parent / ".plexmatch").read_text(encoding="utf-8")
