"""
释放本地增强单测：5 星收藏跳过、合集跳过与可选合集汇总、作品级保留本地键、本地库搜索接口。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

from app.plugins.cirvel.release_filters import fallback_kept_item
from app.plugins.cirvel.schemas import PendingJob, ReleaseConfirmRequest, ReleaseKeepLocalRequest, ReleaseKeptItem
from app.plugins.cirvel.torrents import DownloaderClient
from app.schemas.system import MediaServerConf, ServiceInfo
from tests.v3.cirvel._helpers import FakeClock, FakeDownloaderClient, FakeDownloaderHelper, make_plugin


def _ms_helper(libs: list[tuple[str, str, str, str]] | None = None, server_id: str = "srv-rel"):
    rows = libs or [("1", "电影库", "movie", "/movies"), ("2", "剧集库", "show", "/shows")]
    secs = [SimpleNamespace(key=k, title=t, type=tp, locations=[loc]) for k, t, tp, loc in rows]
    inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier=server_id), _libraries=secs)
    conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK"})
    svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
    return SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})


def _dl_client() -> DownloaderClient:
    return DownloaderClient(
        helper_factory=lambda: FakeDownloaderHelper({"QB": ("qbittorrent", FakeDownloaderClient(torrents=[], files_by_hash={}), True)}),
        remove_torrents_fn=lambda **kw: True,
    )


def _mc(items: list[dict[str, Any]]) -> tuple[int, dict[str, Any]]:
    return 200, {"MediaContainer": {"totalSize": len(items), "Metadata": items}}


def _dup_movie(rk: str, title: str, path: str, size: int, tmdb: int | None, pid: int, mid: int) -> dict[str, Any]:
    return {"section_id": 1, "rating_key": rk, "title": title, "year": 2020, "guids": [f"tmdb://{tmdb}"] if tmdb else [], "local_parts": [{"part_id": pid, "media_id": mid, "file": path, "size": size}], "strm_parts": [{"part_id": pid + 1, "media_id": mid + 1000}]}


def _dup_ep(rk: str, gp_rk: str, show: str, s: int, e: int, path: str, size: int, tmdb: int | None, pid: int, mid: int) -> dict[str, Any]:
    return {"section_id": 2, "rating_key": rk, "grandparent_rating_key": gp_rk, "title": f"Ep {e}", "show_title": show, "year": 2021, "season": s, "episode": e, "guids": [f"tmdb://{tmdb * 100 + s * 10 + e}"] if tmdb else [], "show_guids": [f"tmdb://{tmdb}"] if tmdb else [], "local_parts": [{"part_id": pid, "media_id": mid, "file": path, "size": size}], "strm_parts": [{"part_id": pid + 1, "media_id": mid + 1000}]}


def test_release_skip_favorites_collections_live_recheck_and_fail_closed(tmp_path: Path) -> None:
    """校验 5 星收藏/合集跳过（排除智能合集与父剧去重批读）、删除前实时复核拦截与失败 fail-closed。"""
    files = {name: tmp_path / f"{name}.mkv" for name in ("FavMovie", "OkMovie", "ColMovie", "FavE1", "FavE2", "StarE1", "OkE2")}
    for p in files.values():
        p.write_bytes(b"X" * 4096)

    state: dict[str, Any] = {"ok_rating": 8.0, "show_cols": [], "star_mid": False, "fail_meta": False}
    deleted, show_batch_calls = [], []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/1/collections":
            return _mc([{"title": "4K 珍藏"}, {"title": "经典必留"}, {"title": "智能合集", "smart": "1"}])
        if path == "/library/sections/2/collections":
            return _mc([{"title": "经典必留"}, {"title": "日漫收藏"}])
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "movie":
            return 200, {"items": [
                _dup_movie("101", "FavMovie", str(files["FavMovie"]), 4096, 1001, 11, 101),
                _dup_movie("102", "OkMovie", str(files["OkMovie"]), 4096, 1002, 21, 102),
                _dup_movie("103", "ColMovie", str(files["ColMovie"]), 4096, 1003, 31, 103),
            ], "next_after_id": None}
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "show":
            return 200, {"items": [
                _dup_ep("201", "200", "FavShow", 1, 1, str(files["FavE1"]), 4096, 2001, 41, 201),
                _dup_ep("202", "200", "FavShow", 1, 2, str(files["FavE2"]), 4096, 2001, 51, 202),
                _dup_ep("301", "300", "NormalShow", 1, 1, str(files["StarE1"]), 4096, 3001, 61, 301),
                _dup_ep("302", "300", "NormalShow", 1, 2, str(files["OkE2"]), 4096, 3001, 71, 302),
            ], "next_after_id": None}
        if path == "/library/all":
            if state["fail_meta"]:
                return 500, {"error": "plex_down"}
            ids = set(str(query.get("id") or "").split(","))
            if query.get("type") == "1":
                rows = {
                    "101": {"ratingKey": "101", "librarySectionID": "1", "title": "FavMovie", "userRating": 10.0, "Media": [{"id": 101, "Part": [{"id": 11, "file": str(files["FavMovie"])}]}]},
                    "102": {"ratingKey": "102", "librarySectionID": "1", "title": "OkMovie", "userRating": state["ok_rating"], "Media": [{"id": 102, "Part": [{"id": 21, "file": str(files["OkMovie"])}]}]},
                    "103": {"ratingKey": "103", "librarySectionID": "1", "title": "ColMovie", "Collection": [{"tag": "4K 珍藏"}], "Media": [{"id": 103, "Part": [{"id": 31, "file": str(files["ColMovie"])}]}]},
                }
                return _mc([rows[k] for k in ids if k in rows])
            if query.get("type") == "2":
                show_batch_calls.append(str(query.get("id") or ""))
                rows = {
                    "200": {"ratingKey": "200", "librarySectionID": "2", "title": "FavShow", "userRating": 10.0},
                    "300": {"ratingKey": "300", "librarySectionID": "2", "title": "NormalShow", "userRating": 6.0, "Collection": [{"tag": c} for c in state["show_cols"]]},
                }
                return _mc([rows[k] for k in ids if k in rows])
            if query.get("type") == "4":
                rows = {
                    "301": {"ratingKey": "301", "grandparentRatingKey": "300", "librarySectionID": "2", "title": "Ep 1", "parentIndex": 1, "index": 1, "userRating": 10.0, "Media": [{"id": 301, "Part": [{"id": 61, "file": str(files["StarE1"])}]}]},
                    "302": {"ratingKey": "302", "grandparentRatingKey": "300", "librarySectionID": "2", "title": "Ep 2", "parentIndex": 1, "index": 2, "userRating": 4.0, "Media": [{"id": 302, "Part": [{"id": 71, "file": str(files["OkE2"])}]}]},
                }
                return _mc([rows[k] for k in ids if k in rows])
        if path == "/cirvel/api/v1/strm/check":
            if body.get("local_part_id") == 21 and state["star_mid"]:
                state["ok_rating"] = 10.0
            return 200, {"status": "usable", "size": 4096}
        if method == "DELETE" and path.startswith("/library/metadata/"):
            deleted.append(path)
            if "/102/" in path and files["OkMovie"].exists():
                files["OkMovie"].unlink()
            if "/302/" in path and files["OkE2"].exists():
                files["OkE2"].unlink()
            return 200, {}
        return _mc([])

    plugin, _, _, sched = make_plugin(handler, downloader_client=_dl_client(), ms_helper_factory=_ms_helper, clock=FakeClock(1766700000.0))
    plugin.init_plugin({"enabled": True, "plugin_key": "r" * 48, "release_local_enabled": True, "release_local_min_days": 0, "release_local_include_unseeded": True, "release_local_skip_favorites": True, "release_local_skip_collections": ["4K 珍藏"]})

    st = plugin.get_status().release_local
    assert st.skip_favorites is True and st.skip_collections == ["4K 珍藏"]
    assert st.available_collections == ["4K 珍藏", "日漫收藏", "经典必留"]

    assert plugin._release.get_preview().state == "building"
    sched[-1][1]()
    ready = plugin._release.get_preview()
    assert {g.title for g in ready.groups} == {"OkMovie", "NormalShow S01E02"}
    assert len(show_batch_calls) == 1 and set(show_batch_calls[0].split(",")) == {"200", "300"}

    state["show_cols"] = ["经典必留"]
    plugin._release.get_preview(skip_collections=["4K 珍藏", "经典必留"])
    sched[-1][1]()
    assert {g.title for g in plugin._release.get_preview(skip_collections=["4K 珍藏", "经典必留"]).groups} == {"OkMovie"}
    state["show_cols"] = []

    state["star_mid"] = True
    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=0, include_unseeded=True)))
    plugin._release.run_cycle(trigger="manual")
    assert "/library/metadata/102/media/102" not in deleted and "/library/metadata/302/media/302" in deleted
    assert files["OkMovie"].exists() and not files["OkE2"].exists()

    state.update(ok_rating=8.0, star_mid=False, fail_meta=True)
    plugin._release.reset_cooldown()
    plugin._release.run_cycle(trigger="manual")
    assert "/library/metadata/102/media/102" not in deleted and files["OkMovie"].exists()
    plugin.stop_service()


def test_release_confirm_loosening_resets_and_status_collections_stoploss() -> None:
    """M5：放宽跳过收藏/合集重置确认状态；未开释放本地不拉合集，单服首错即止损并保留缓存。"""
    col_calls, fail_cols = [], {"on": False}

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path.endswith("/collections"):
            col_calls.append(path)
            return (500, {"error": "offline"}) if fail_cols["on"] else _mc([{"title": "4K 珍藏"}, {"title": "经典必留"}])
        return _mc([])

    clock = FakeClock(1766700000.0)
    plugin, _, _, _ = make_plugin(handler, ms_helper_factory=_ms_helper, clock=clock)
    base_cfg = {"enabled": True, "plugin_key": "m" * 48, "release_local_enabled": True, "release_local_min_days": 7, "release_local_include_unseeded": False}

    plugin.init_plugin({**base_cfg, "release_local_enabled": False})
    assert plugin.get_status().release_local.available_collections == [] and col_calls == []

    plugin.init_plugin({**base_cfg, "release_local_skip_favorites": True, "release_local_skip_collections": ["4K 珍藏"]})
    assert plugin.get_status().release_local.available_collections == ["4K 珍藏", "经典必留"] and len(col_calls) == 2

    col_calls.clear()
    fail_cols["on"] = True
    clock.advance(400.0)
    assert plugin.get_status().release_local.available_collections == ["4K 珍藏", "经典必留"]
    assert col_calls == ["/library/sections/1/collections"]

    for bad_req in (
        ReleaseConfirmRequest(min_seeding_days=7, include_unseeded=False, skip_favorites=False),
        ReleaseConfirmRequest(min_seeding_days=7, include_unseeded=False, skip_collections=[]),
    ):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(plugin.api_release_confirm(bad_req))
        assert exc.value.status_code == 409

    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7, include_unseeded=False, skip_favorites=True, skip_collections=["4K 珍藏"])))
    st_conf = plugin.get_status().release_local
    assert st_conf.confirmed is True and st_conf.confirmed_skip_favorites is True and st_conf.confirmed_skip_collections == ["4K 珍藏"]

    # 收窄（增合集）保持确认并更新已确认合集；放宽（移合集或关收藏）清确认与已确认筛选快照
    plugin.init_plugin({**base_cfg, "release_local_skip_favorites": True, "release_local_skip_collections": ["4K 珍藏", "经典必留"]})
    st_tight = plugin.get_status().release_local
    assert st_tight.confirmed is True and st_tight.confirmed_skip_favorites is True and st_tight.confirmed_skip_collections == ["4K 珍藏", "经典必留"]
    plugin.init_plugin({**base_cfg, "release_local_skip_favorites": True, "release_local_skip_collections": ["4K 珍藏"]})
    st_loose = plugin.get_status().release_local
    assert st_loose.confirmed is False and st_loose.confirmed_skip_favorites is None and st_loose.confirmed_skip_collections == []

    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7, include_unseeded=False)))
    assert plugin.get_status().release_local.confirmed is True
    plugin.init_plugin({**base_cfg, "release_local_skip_favorites": False, "release_local_skip_collections": ["4K 珍藏"]})
    st_unfav = plugin.get_status().release_local
    assert st_unfav.confirmed is False and st_unfav.confirmed_skip_favorites is None and st_unfav.confirmed_skip_collections == []
    plugin.stop_service()


def test_partial_delete_resume_only_rechecks_pending_files(tmp_path: Path) -> None:
    """M4：分库两集删完首集后中断，续删仅复核待删剩余集 802，不查已删首集 801。"""
    media_dir = tmp_path / "shows" / "Demo"
    media_dir.mkdir(parents=True)
    ep1, ep2 = media_dir / "S01E01.mkv", media_dir / "S01E02.mkv"
    ep2.write_bytes(b"Z" * 2048)
    (media_dir / "poster.jpg").write_bytes(b"img")

    checked_ep_ids, deleted_paths = [], []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 2048}
        if path == "/library/all" and query.get("type") == "4":
            checked_ep_ids.append(str(query.get("id") or ""))
            if "802" in str(query.get("id") or "").split(","):
                return _mc([{"ratingKey": "802", "grandparentRatingKey": "800", "librarySectionID": "2", "title": "Ep 2", "parentIndex": 1, "index": 2, "userRating": 6.0, "Media": [{"id": 802, "Part": [{"id": 22, "file": str(ep2)}]}]}])
        if path == "/library/all" and query.get("type") == "2":
            return _mc([{"ratingKey": "800", "librarySectionID": "2", "title": "Demo", "userRating": 6.0, "Collection": []}])
        if method == "DELETE" and path == "/library/metadata/802/media/802":
            deleted_paths.append(path)
            ep2.unlink()
            return 200, {}
        return _mc([])

    plugin, _, _, _ = make_plugin(handler, downloader_client=_dl_client(), ms_helper_factory=_ms_helper)
    plugin._release._media_roots = plugin._release._dl_roots = lambda: (str(tmp_path / "shows"),)
    plugin.init_plugin({"enabled": True, "plugin_key": "p" * 48, "release_local_enabled": True, "release_local_min_days": 0, "release_local_include_unseeded": True, "release_local_skip_favorites": True, "release_local_skip_collections": ["4K 珍藏"]})
    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=0, include_unseeded=True)))

    def _fspec(ep: int, fpath: Path, rk: str, mid: int, lpid: int) -> dict[str, Any]:
        return {"title": f"Demo S01E0{ep}", "unit_key": f"tv:themoviedb:13960{ep}:S01:E0{ep}", "local_mp_path": str(fpath), "local_size": 2048, "section_id": "2", "section_type": "show", "rating_key": rk, "grandparent_rating_key": "800", "media_id": mid, "local_part_id": lpid, "strm_part_id": lpid + 100, "history_id": None, "download_hash": None}

    plugin._store.put_job(PendingJob(
        job_id="release_cleanup_partial1", kind="release_cleanup", title="Demo", media_type="tv", created_at=100.0, manual_retry_only=True,
        payload={"group_id": "partial1", "server_id": "srv-rel", "server_name": "MainPlex", "poster": None, "guids": ["tmdb://1396"], "media_freed_bytes": 4096, "files": [_fspec(1, ep1, "801", 801, 21), _fspec(2, ep2, "802", 802, 22)], "source_specs": [], "covered_paths": [], "torrent_refs": [], "cov_fids": [], "fallback_transfer_ts": 0.0, "plex_deleted": False},
    ))
    assert plugin._release.process_cleanup_job("release_cleanup_partial1", allow_resume_plex_delete=True) is True
    assert checked_ep_ids == ["802"] and deleted_paths == ["/library/metadata/802/media/802"]
    plugin.stop_service()


def test_work_level_kept_keys_and_release_search(tmp_path: Path) -> None:
    """校验作品级保留键（含新季自动保护、缓存预览即时剔除、M8 回填标题）与 GET /release/search（排纯 STRM、多库去重、上限 20）。"""
    paths = {k: tmp_path / f"{k}.mkv" for k in ("s1", "s2", "unm_ep", "unm_mv")}
    for p in paths.values():
        p.write_bytes(b"Y" * 2048)
    s2_arrived = {"on": False}

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "movie":
            return 200, {"items": [_dup_movie("700", "HomeVideo", str(paths["unm_mv"]), 2048, None, 1, 700)], "next_after_id": None}
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "show":
            items = [_dup_ep("801", "800", "ShowA", 1, 1, str(paths["s1"]), 2048, 1396, 11, 801), _dup_ep("901", "900", "UnmatchedShow", 1, 1, str(paths["unm_ep"]), 2048, None, 31, 901)]
            if s2_arrived["on"]:
                items.append(_dup_ep("802", "800", "ShowA", 2, 1, str(paths["s2"]), 2048, 1396, 21, 802))
            return 200, {"items": items, "next_after_id": None}
        if path == "/library/sections/1/all" and query.get("type") == "1":
            if query.get("title") == "批量":
                return _mc([{"ratingKey": str(1000 + i), "title": f"批量电影 {i:02d}", "year": 2020, "Guid": [{"id": f"tmdb://{5000 + i}"}], "Media": [{"id": i, "Part": [{"id": i, "file": f"/movies/b{i}.mkv"}]}]} for i in range(25)])
            return _mc([
                {"ratingKey": "700", "title": "星际穿越", "year": 2014, "Guid": [{"id": "tmdb://157336"}], "Media": [{"id": 1, "Part": [{"id": 1, "file": "/movies/a.mkv"}]}]},
                {"ratingKey": "701", "title": "星际纯STRM", "year": 2009, "Guid": [{"id": "tmdb://13475"}], "Media": [{"id": 2, "Part": [{"id": 2, "file": "/strm/b.strm"}]}]},
                {"ratingKey": "702", "title": "星际无编号", "year": 2022, "Media": [{"id": 3, "Part": [{"id": 3, "file": "/movies/c.mkv"}]}]},
            ])
        if path in {"/library/sections/2/all", "/library/sections/3/all"} and query.get("type") == "2" and query.get("title") != "批量":
            return _mc([{"ratingKey": "800" if path.endswith("/2/all") else "900", "title": "星际牛仔", "year": 1998, "Guid": [{"id": "tmdb://30991"}]}])
        return _mc([])

    two_show_libs = lambda: _ms_helper([("1", "电影库", "movie", "/movies"), ("2", "剧集库A", "show", "/showsA"), ("3", "剧集库B", "show", "/showsB")])
    plugin, adapter, _, sched = make_plugin(handler, downloader_client=_dl_client(), ms_helper_factory=two_show_libs)
    plugin.init_plugin({"enabled": True, "plugin_key": "w" * 48, "release_local_enabled": True, "release_local_min_days": 0, "release_local_include_unseeded": True})

    # 1. 作品级保留键覆盖全季与新入库 S02E01 + 缓存预览即时剔除 + M8 裸键回填剧名
    plugin._release.get_preview()
    sched[-1][1]()
    assert {g.title for g in plugin._release.get_preview().groups} == {"ShowA S01E01", "UnmatchedShow S01E01", "HomeVideo"}

    asyncio.run(plugin.api_release_keep(ReleaseKeepLocalRequest(items=[ReleaseKeptItem(title="ShowA", year=2021, media_type="tv", unit_keys=["tv:themoviedb:1396"])])))
    assert {g.title for g in plugin._release.get_preview().groups} == {"UnmatchedShow S01E01", "HomeVideo"}
    asyncio.run(plugin.api_release_keep(ReleaseKeepLocalRequest(unit_keys=["plex:show:srv-rel:900", "plex:movie:srv-rel:700"])))
    assert plugin._release.get_preview().groups == []

    s2_arrived["on"] = True
    plugin._release._invalidate_preview()
    plugin._release.get_preview()
    sched[-1][1]()
    assert plugin._release.get_preview().groups == []

    plugin._store.update_release_state(lambda rl: rl.update({"kept_unit_keys": ["tv:themoviedb:1396"], "kept_items": []}))
    plugin._release._invalidate_preview()
    plugin._release.get_preview()
    sched[-1][1]()
    kept_bf = plugin.get_status().release_local.kept_items
    assert len(kept_bf) == 1 and kept_bf[0].title == "ShowA"
    assert fallback_kept_item("tv:themoviedb:1396").title == "剧集（TMDB 1396）"
    assert fallback_kept_item("plex:movie:srv-rel:700").title == "电影（Plex #700）"
    assert fallback_kept_item("plex:show:srv-rel:900").title == "剧集（Plex #900）"

    # 2. GET /release/search：空词 0 请求、排除纯 STRM、跨库等价键 already_kept=True、上限 20
    adapter.calls.clear()
    assert asyncio.run(plugin.api_release_search(q="   ", limit=20)).data == [] and adapter.calls == []

    asyncio.run(plugin.api_release_keep(ReleaseKeepLocalRequest(unit_keys=["plex:show:srv-rel:900"])))
    by_key = {it.unit_key: it for it in asyncio.run(plugin.api_release_search(q="星际", limit=20)).data}
    assert set(by_key.keys()) == {"movie:themoviedb:157336", "plex:movie:srv-rel:702", "tv:themoviedb:30991"}
    assert "movie:themoviedb:13475" not in by_key and by_key["tv:themoviedb:30991"].already_kept is True
    assert by_key["movie:themoviedb:157336"].already_kept is False and by_key["plex:movie:srv-rel:702"].media_type == "movie"
    assert len(asyncio.run(plugin.api_release_search(q="批量", limit=20)).data) == 20
    plugin.stop_service()
