"""
整理后刷新 Plex 行为单测（经生产入口 parse_transfer_complete / enqueue_transfer_target / process_pending）。

逐条覆盖：整季防抖单扫、二级分类双盘比剧/影片层不扫错盘、平铺电影与同台多库全扫、
根目录映射内存缓存与库变化作废、服务器未就绪不取出待办与单条异常隔离、Plex 正在扫描顺延核对、
洗版已删文件过滤与原盘目录按目录核对、最近页按批量放大上限 500、手动重新检查与 AttentionStore.clear 多键清除。
"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.cleanup_executor import AttentionStore
from app.plugins.cirvel.client import PlexServerEndpoint
from app.plugins.cirvel.schemas import AttentionItem, CleanupTaskActionRequest, PlexLibraryInfo, PlexServerStatus
from app.plugins.cirvel.transfer_refresh import (
    DEFAULT_VERIFY_DELAY_SECONDS,
    TransferRefreshManager,
    parse_transfer_complete,
)
from app.schemas.file import FileItem
from app.schemas.system import MediaServerConf, TransferDirectoryConf
from app.schemas.transfer import TransferInfo
from app.schemas.types import MediaType, SystemConfigKey

from ._helpers import FakeClock, make_test_client


def _transfer_event(
    path: str,
    *,
    storage: str = "local",
    title: str = "Test Show",
    year: str = "2025",
    media_type: Any = MediaType.TV,
    success: bool = True,
    is_dir: bool = False,
    file_list_new: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "mediainfo": SimpleNamespace(type=media_type, title=title, year=year, title_year=f"{title} ({year})"),
        "transferinfo": TransferInfo(
            success=success,
            target_item=FileItem(storage=storage, type="dir" if is_dir else "file", path=path),
            target_diritem=FileItem(storage=storage, type="dir", path=path if is_dir else str(Path(path).parent)),
            file_list_new=file_list_new if file_list_new is not None else [path],
        ),
    }


def _parts_container(files: list[str], *, section_type: str = "show", total_size: int | None = None) -> dict[str, Any]:
    meta = [
        {"ratingKey": str(100 + idx), "type": "episode" if section_type == "show" else "movie", "Media": [{"Part": [{"file": f}]}]}
        for idx, f in enumerate(files)
    ]
    return {"MediaContainer": {"totalSize": len(meta) if total_size is None else total_size, "size": len(meta), "Metadata": meta}}


def _server(
    name: str, *, host: str = "http://cirvel:32400", libraries: list[PlexLibraryInfo], synced_at: float | None = 900.0
) -> tuple[PlexServerStatus, PlexServerEndpoint]:
    srv = PlexServerStatus(name=name, host=host, server_id="srv-1", libraries=libraries, libraries_synced_at=synced_at)
    return srv, PlexServerEndpoint(name=name, host=host, token="tok")


def _idle_response(path: str):
    if path == "/library/sections":
        return 200, {"MediaContainer": {"Directory": [{"key": "1", "refreshing": False}]}}
    if path == "/activities":
        return 200, {"MediaContainer": {"Activity": []}}
    return 404, {}


def test_default_verify_delay_and_attention_store_clears_all_keys():
    assert DEFAULT_VERIFY_DELAY_SECONDS == 300.0
    saved: list[Any] = []
    store = AttentionStore(save_log=saved.append)
    store.add(AttentionItem(item_id="k1", title="A", reason="r1", created_at=1.0))
    store.add(AttentionItem(item_id="k2", title="B", reason="r2", created_at=2.0))
    store.add(AttentionItem(item_id="k3", title="C", reason="r3", created_at=3.0))

    assert store.clear("k1", "k2") is True
    assert [a.item_id for a in store.list_items()] == ["k3"]


def test_season_burst_coalesces_into_single_partial_scan_and_verifies_once(tmp_path: Path):
    clock = FakeClock()
    tv_root = tmp_path / "media" / "tv"
    season_dir = tv_root / "Show (2025)" / "Season 01"
    season_dir.mkdir(parents=True)

    scanned_paths: list[str] = []
    plex_files: list[str] = []

    def handler(_host: str, path: str, query: dict[str, Any]):
        if path == "/library/sections/2/refresh":
            scanned_paths.append(query.get("path", ""))
            return 200, ""
        if path == "/library/sections/2/all":
            return 200, _parts_container(plex_files, section_type="show")
        return _idle_response(path)

    client, adapter = make_test_client(handler)
    mgr = TransferRefreshManager(client=client, clock=clock, debounce_seconds=5.0, verify_delay_seconds=300.0)
    srv, ep = _server("OfficialPlex", host="http://plex:32400", libraries=[PlexLibraryInfo(id="2", title="剧集", type="show", locations=[str(tv_root)])])

    expected = []
    for ep_no in range(1, 25):
        fp = season_dir / f"Show - S01E{ep_no:02d}.mkv"
        fp.write_bytes(b"v")
        expected.append(str(fp))
        assert mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(fp))))
        clock.advance(0.1)

    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})
    assert scanned_paths == []

    clock.advance(5.0)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})
    assert scanned_paths == [str(season_dir)]

    plex_files.extend(expected)
    clock.advance(300.0)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})

    assert not any("/library/metadata/" in p for _, p, _ in adapter.calls)
    assert mgr.get_status().attention_items == []
    assert not mgr.has_pending()


def test_two_disks_with_shared_category_folder_picks_disk_by_show_level(tmp_path: Path):
    """两块盘都有「国产剧」时，按剧那一层相对路径（国产剧/剧名）匹配，绝不扫错盘。"""
    clock = FakeClock()
    disk2_root = tmp_path / "mp-disk2" / "tv"
    (disk2_root / "国产剧" / "漫长的季节 (2023)" / "Season 01").mkdir(parents=True)
    (disk2_root / "国产剧" / "漫长的季节 (2023)" / "Season 01" / "S01E01.mkv").write_bytes(b"v")
    new_ep = disk2_root / "国产剧" / "新剧 (2025)" / "Season 01" / "新剧 - S01E01.mkv"
    new_ep.parent.mkdir(parents=True)
    new_ep.write_bytes(b"v")

    scanned: list[str] = []

    def handler(_host: str, path: str, query: dict[str, Any]):
        if path == "/library/sections/2/all":
            return 200, _parts_container(
                [
                    "/plex-disk1/tv/国产剧/狂飙 (2023)/Season 01/S01E01.mkv",
                    "/plex-disk1/tv/国产剧/三体 (2023)/Season 01/S01E01.mkv",
                    "/plex-disk1/tv/欧美剧/绝命毒师 (2008)/Season 01/S01E01.mkv",
                    "/plex-disk2/tv/国产剧/漫长的季节 (2023)/Season 01/S01E01.mkv",
                ],
                section_type="show",
            )
        if path == "/library/sections/2/refresh":
            scanned.append(query.get("path", ""))
            return 200, ""
        return _idle_response(path)

    client, _ = make_test_client(handler)
    mgr = TransferRefreshManager(client=client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=10.0)
    srv, ep = _server(
        "DualDisk",
        libraries=[PlexLibraryInfo(id="2", title="剧集", type="show", locations=["/plex-disk1/tv", "/plex-disk2/tv"], is_multi_root=True)],
    )

    assert mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(new_ep), title="新剧")))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep}, configured_local_roots=(str(disk2_root),))

    assert scanned == ["/plex-disk2/tv/国产剧/新剧 (2025)/Season 01"]


def test_flat_movie_at_library_root_and_multiple_libraries_sharing_dir_all_scanned(tmp_path: Path):
    """平铺电影（目标就是库根）与同台两个库共用同一目录时，两个库全部触发扫描。"""
    clock = FakeClock()
    movies_root = tmp_path / "movies"
    movies_root.mkdir()
    flat_movie = movies_root / "Flat (2025).mkv"
    flat_movie.write_bytes(b"v")

    scanned: list[tuple[str, str]] = []

    def handler(_host: str, path: str, query: dict[str, Any]):
        if path.endswith("/refresh"):
            scanned.append((path, query.get("path", "")))
            return 200, ""
        if path.endswith("/all"):
            return 200, _parts_container([str(flat_movie)], section_type="movie")
        return _idle_response(path)

    client, _ = make_test_client(handler)
    mgr = TransferRefreshManager(client=client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=10.0)
    srv, ep = _server(
        "Plex",
        libraries=[
            PlexLibraryInfo(id="1", title="电影", type="movie", locations=[str(movies_root)]),
            PlexLibraryInfo(id="3", title="家庭电影", type="movie", locations=[str(movies_root)]),
        ],
    )

    assert mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(flat_movie), title="Flat", media_type=MediaType.MOVIE)))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep}, configured_local_roots=(str(movies_root),))

    assert scanned == [
        ("/library/sections/1/refresh", str(movies_root)),
        ("/library/sections/3/refresh", str(movies_root)),
    ]


def test_root_mapping_cache_skips_repeat_queries_and_invalidates_on_library_change(tmp_path: Path):
    """对上的根目录记在内存里，下次直接复用零 /all 查询；该服库列表变化后作废重算。"""
    clock = FakeClock()
    local_root = tmp_path / "mp-shows"
    (local_root / "ExistShow (2024)" / "Season 01").mkdir(parents=True)
    (local_root / "ExistShow (2024)" / "Season 01" / "S01E01.mkv").write_bytes(b"v")
    ep1 = local_root / "ShowA (2025)" / "Season 01" / "ShowA - S01E01.mkv"
    ep2 = local_root / "ShowB (2025)" / "Season 01" / "ShowB - S01E01.mkv"
    ep3 = local_root / "ShowC (2025)" / "Season 01" / "ShowC - S01E01.mkv"
    for p in (ep1, ep2, ep3):
        p.parent.mkdir(parents=True)
        p.write_bytes(b"v")

    scanned: list[str] = []
    all_calls = 0

    def handler(_host: str, path: str, query: dict[str, Any]):
        nonlocal all_calls
        if path == "/library/sections/2/refresh":
            scanned.append(query.get("path", ""))
            return 200, ""
        if path == "/library/sections/2/all":
            all_calls += 1
            return 200, _parts_container(["/plex-v1/tv/ExistShow (2024)/Season 01/S01E01.mkv"], section_type="show", total_size=10000)
        if path == "/library/sections/9/refresh":
            scanned.append(query.get("path", ""))
            return 200, ""
        if path == "/library/sections/9/all":
            all_calls += 1
            return 200, _parts_container(["/plex-v2/tv/ExistShow (2024)/Season 01/S01E01.mkv"], section_type="show", total_size=10000)
        return _idle_response(path)

    client, _ = make_test_client(handler)
    mgr = TransferRefreshManager(client=client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=300.0)
    srv1, ep = _server("BigPlex", libraries=[PlexLibraryInfo(id="2", title="剧集", type="show", locations=["/plex-v1/tv"])])

    # 第一次：查 1 次样本页建立缓存。
    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(ep1), title="ShowA")))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv1], endpoints_by_name={srv1.name: ep}, configured_local_roots=(str(local_root),))
    assert scanned == ["/plex-v1/tv/ShowA (2025)/Season 01"]
    assert all_calls == 1

    # 第二次：直接命中内存缓存，0 次 /all 查询。
    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(ep2), title="ShowB")))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv1], endpoints_by_name={srv1.name: ep}, configured_local_roots=(str(local_root),))
    assert scanned == ["/plex-v1/tv/ShowA (2025)/Season 01", "/plex-v1/tv/ShowB (2025)/Season 01"]
    assert all_calls == 1

    # 服务器库列表变化：旧缓存作废，按新库重新对应。
    srv2, _ = _server("BigPlex", libraries=[PlexLibraryInfo(id="9", title="剧集新", type="show", locations=["/plex-v2/tv"])])
    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(ep3), title="ShowC")))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv2], endpoints_by_name={srv2.name: ep}, configured_local_roots=(str(local_root),))
    assert scanned[-1] == "/plex-v2/tv/ShowC (2025)/Season 01"
    assert all_calls == 2


def test_suffix_only_guess_scans_without_caching_root_mapping(tmp_path: Path):
    """仅凭末尾目录名猜中（同级命中数为 0）照常扫描但不进缓存；后续同级对上可纠正并开始缓存。"""
    clock = FakeClock()
    local_root = tmp_path / "mp-disk" / "tv"
    (local_root / "ExistShow (2024)" / "Season 01").mkdir(parents=True)
    (local_root / "ExistShow (2024)" / "Season 01" / "S01E01.mkv").write_bytes(b"v")
    ep1 = local_root / "ShowA (2025)" / "Season 01" / "ShowA - S01E01.mkv"
    ep2 = local_root / "ShowB (2025)" / "Season 01" / "ShowB - S01E01.mkv"
    ep3 = local_root / "ShowC (2025)" / "Season 01" / "ShowC - S01E01.mkv"
    for p in (ep1, ep2, ep3):
        p.parent.mkdir(parents=True)
        p.write_bytes(b"v")

    scanned: list[str] = []
    plex_files: list[str] = []
    all_calls = 0

    def handler(_host: str, path: str, query: dict[str, Any]):
        nonlocal all_calls
        if path == "/library/sections/2/refresh":
            scanned.append(query.get("path", ""))
            return 200, ""
        if path == "/library/sections/2/all":
            all_calls += 1
            return 200, _parts_container(plex_files, section_type="show")
        return _idle_response(path)

    client, _ = make_test_client(handler)
    mgr = TransferRefreshManager(client=client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=300.0)
    srv, ep = _server(
        "Plex",
        libraries=[PlexLibraryInfo(id="2", title="剧集", type="show", locations=["/plex-wrong/tv", "/plex-right/media"])],
    )

    # 第一次：库中尚无匹配同级目录，仅靠末尾 /tv 猜中，照常扫描但不写入 _root_cache。
    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(ep1), title="ShowA")))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep}, configured_local_roots=(str(local_root),))
    assert scanned == ["/plex-wrong/tv/ShowA (2025)/Season 01"]
    assert all_calls == 1

    # 同台服务器库列表未变，但真实目录 /plex-right/media 出现同级剧集：因上次未缓存，重新查询并切到正确目录且写入缓存。
    plex_files.append("/plex-right/media/ExistShow (2024)/Season 01/S01E01.mkv")
    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(ep2), title="ShowB")))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep}, configured_local_roots=(str(local_root),))
    assert scanned[-1] == "/plex-right/media/ShowB (2025)/Season 01"
    assert all_calls == 2

    # 第三次：已有 siblings > 0 缓存，直接命中，不再查 /all。
    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(ep3), title="ShowC")))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep}, configured_local_roots=(str(local_root),))
    assert scanned[-1] == "/plex-right/media/ShowC (2025)/Season 01"
    assert all_calls == 2


def test_cross_disk_continuing_show_upgrade_and_recheck_never_self_match_old_disk(tmp_path: Path):
    """跨盘续更、洗版换盘与重新检查不得靠本次条目文件夹自命中旧盘或污染根目录缓存。"""
    clock = FakeClock()

    # 场景 A：旧盘已有 ShowX S01E01，新盘尚无其他剧时整理 ShowX S01E02 到新盘 -> 绝不扫旧盘，也不把旧盘记进缓存。
    d2_tv = tmp_path / "mp-disk2" / "tv"
    showx_e2 = d2_tv / "ShowX (2024)" / "Season 01" / "ShowX - S01E02.mkv"
    showx_e2.parent.mkdir(parents=True)
    showx_e2.write_bytes(b"e2")
    fresh_show = d2_tv / "FreshShow (2025)" / "Season 01" / "FreshShow - S01E01.mkv"
    fresh_show.parent.mkdir(parents=True)
    fresh_show.write_bytes(b"fresh")

    scanned: list[str] = []
    plex_tv_parts = ["/plex-disk1/tv/ShowX (2024)/Season 01/ShowX - S01E01.mkv"]

    def tv_handler(_host: str, path: str, query: dict[str, Any]):
        if path == "/library/sections/2/refresh":
            scanned.append(query.get("path", ""))
            return 200, ""
        if path == "/library/sections/2/all":
            return 200, _parts_container(plex_tv_parts, section_type="show")
        return _idle_response(path)

    client, _ = make_test_client(tv_handler)
    mgr = TransferRefreshManager(client=client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=30.0)
    srv, ep = _server(
        "DualPlex",
        libraries=[PlexLibraryInfo(id="2", title="剧集", type="show", locations=["/plex-disk1/tv", "/plex-disk2/tv"], is_multi_root=True)],
    )

    # 新盘暂无其他剧：旧盘因只有 ShowX S01E01（不在新盘上）不得分，两盘平票不扫旧盘，出可重试提示。
    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(showx_e2), title="ShowX (2024)")))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep}, configured_local_roots=(str(d2_tv),))
    assert scanned == []
    unmatched = mgr.get_status().attention_items
    assert len(unmatched) == 1 and unmatched[0].retryable is True

    # 点击「重新检查」前新盘已有另一部剧 OtherShow：重新检查（mp_files 为空）仍不自命中旧盘，正确扫新盘并清提示。
    (d2_tv / "OtherShow (2023)" / "Season 01").mkdir(parents=True)
    (d2_tv / "OtherShow (2023)" / "Season 01" / "OtherShow - S01E01.mkv").write_bytes(b"v")
    plex_tv_parts.append("/plex-disk2/tv/OtherShow (2023)/Season 01/OtherShow - S01E01.mkv")
    assert mgr.retry_attention(unmatched[0].item_id) is True
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep}, configured_local_roots=(str(d2_tv),))
    assert scanned == ["/plex-disk2/tv/ShowX (2024)/Season 01"]

    # 续更之后向新盘整理全新剧 FreshShow：确认缓存指向新盘（绝非旧盘）。
    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(fresh_show), title="FreshShow (2025)")))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep}, configured_local_roots=(str(d2_tv),))
    assert scanned[-1] == "/plex-disk2/tv/FreshShow (2025)/Season 01"

    # 同盘首部剧续更：独立单剧新盘已有 S01E01 入库，续更 S01E02 时 S01E01 本地存在且非本次文件，仍能命中新盘。
    solo_tv = tmp_path / "mp-solo" / "tv"
    solo_e1 = solo_tv / "SoloShow (2025)" / "Season 01" / "SoloShow - S01E01.mkv"
    solo_e2 = solo_tv / "SoloShow (2025)" / "Season 01" / "SoloShow - S01E02.mkv"
    solo_e1.parent.mkdir(parents=True)
    solo_e1.write_bytes(b"e1")
    solo_e2.write_bytes(b"e2")
    solo_scanned: list[str] = []

    def solo_handler(_host: str, path: str, query: dict[str, Any]):
        if path == "/library/sections/2/refresh":
            solo_scanned.append(query.get("path", ""))
            return 200, ""
        if path == "/library/sections/2/all":
            return 200, _parts_container(["/plex-solo/tv/SoloShow (2025)/Season 01/SoloShow - S01E01.mkv"], section_type="show")
        return _idle_response(path)

    solo_client, _ = make_test_client(solo_handler)
    solo_mgr = TransferRefreshManager(client=solo_client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=30.0)
    solo_srv, solo_ep = _server(
        "SoloPlex",
        libraries=[PlexLibraryInfo(id="2", title="剧集", type="show", locations=["/plex-other/tv", "/plex-solo/tv"], is_multi_root=True)],
    )
    solo_mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(solo_e2), title="SoloShow (2025)")))
    clock.advance(1.5)
    solo_mgr.process_pending(servers=[solo_srv], endpoints_by_name={solo_srv.name: solo_ep}, configured_local_roots=(str(solo_tv),))
    assert solo_scanned == ["/plex-solo/tv/SoloShow (2025)/Season 01"]

    # 场景 B：电影洗版换盘（即使新版文件名与旧盘旧版完全相同，且用户点「重新检查」），也不自命中旧盘，准确扫新盘。
    d2_mv = tmp_path / "mp-disk2" / "movies"
    upgraded = d2_mv / "Blade (2024)" / "Blade (2024).mkv"
    upgraded.parent.mkdir(parents=True)
    upgraded.write_bytes(b"4k")
    (d2_mv / "KeepMovie (2022)").mkdir(parents=True)
    (d2_mv / "KeepMovie (2022)" / "KeepMovie (2022).mkv").write_bytes(b"v")
    mv_scanned: list[str] = []
    plex_mv_parts = [
        "/plex-disk1/movies/Blade (2024)/Blade (2024).mkv",
        "/plex-disk2/movies/KeepMovie (2022)/KeepMovie (2022).mkv",
    ]

    def mv_handler(_host: str, path: str, query: dict[str, Any]):
        if path == "/library/sections/1/refresh":
            mv_scanned.append(query.get("path", ""))
            return 200, ""
        if path == "/library/sections/1/all":
            return 200, _parts_container(plex_mv_parts, section_type="movie")
        return _idle_response(path)

    mv_client, _ = make_test_client(mv_handler)
    mv_mgr = TransferRefreshManager(client=mv_client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=15.0)
    mv_srv, mv_ep = _server(
        "DualMoviePlex",
        libraries=[PlexLibraryInfo(id="1", title="电影", type="movie", locations=["/plex-disk1/movies", "/plex-disk2/movies"], is_multi_root=True)],
    )
    mv_mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(upgraded), title="Blade (2024)", media_type=MediaType.MOVIE)))
    clock.advance(1.5)
    mv_mgr.process_pending(servers=[mv_srv], endpoints_by_name={mv_srv.name: mv_ep}, configured_local_roots=(str(d2_mv),))
    assert mv_scanned == ["/plex-disk2/movies/Blade (2024)"]

    # 洗版换盘后尚未扫到 -> 出提示 -> 点「重新检查」（media_kind=None 且 mp_files 空）仍扫新盘且不写错旧盘缓存。
    clock.advance(15.0)
    mv_mgr.process_pending(servers=[mv_srv], endpoints_by_name={mv_srv.name: mv_ep}, configured_local_roots=(str(d2_mv),))
    att = mv_mgr.get_status().attention_items[0]
    plex_mv_parts.append("/plex-disk2/movies/Blade (2024)/Blade (2024).mkv")
    assert mv_mgr.retry_attention(att.item_id) is True
    mv_mgr.process_pending(servers=[mv_srv], endpoints_by_name={mv_srv.name: mv_ep}, configured_local_roots=(str(d2_mv),))
    assert mv_scanned == ["/plex-disk2/movies/Blade (2024)", "/plex-disk2/movies/Blade (2024)"]
    clock.advance(15.0)
    mv_mgr.process_pending(servers=[mv_srv], endpoints_by_name={mv_srv.name: mv_ep}, configured_local_roots=(str(d2_mv),))
    assert mv_mgr.get_status().attention_items == []


def test_unsynced_servers_keep_pending_and_single_error_isolates_batch(tmp_path: Path):
    """服务器列表未好时不取出待办；同批一条出错只记日志，不影响其余目录。"""
    clock = FakeClock()
    mroot = tmp_path / "movies"
    f1 = mroot / "Good1 (2025)" / "Good1.mkv"
    f2 = mroot / "Good2 (2025)" / "Good2.mkv"
    for f in (f1, f2):
        f.parent.mkdir(parents=True)
        f.write_bytes(b"v")

    scanned: list[str] = []

    def handler(_host: str, path: str, query: dict[str, Any]):
        if path == "/library/sections/1/refresh":
            if "Good1" in query.get("path", ""):
                raise RuntimeError("boom")
            scanned.append(query.get("path", ""))
            return 200, ""
        return _idle_response(path)

    client, _ = make_test_client(handler)
    mgr = TransferRefreshManager(client=client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=30.0)
    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(f1), title="Good1", media_type=MediaType.MOVIE)))
    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(f2), title="Good2", media_type=MediaType.MOVIE)))
    clock.advance(2.0)

    # 服务器列表为空或未同步时，绝不取出待办，也不返回 0 导致后台空转。
    assert mgr.process_pending(servers=[], endpoints_by_name={}) is None
    assert mgr.has_pending()
    unsynced_srv, ep = _server("Plex", libraries=[], synced_at=None)
    assert mgr.process_pending(servers=[unsynced_srv], endpoints_by_name={unsynced_srv.name: ep}) is None
    assert mgr.has_pending()

    # 同步完成后正常处理：Good1 抛未预期异常不影响 Good2 扫描。
    ready_srv, ep = _server("Plex", libraries=[PlexLibraryInfo(id="1", title="电影", type="movie", locations=[str(mroot)])])
    mgr.process_pending(servers=[ready_srv], endpoints_by_name={ready_srv.name: ep})
    assert scanned == [str(f2.parent)]


def test_verify_defers_while_plex_scanning_without_full_scan_or_attention(tmp_path: Path):
    """核对时最近页未找到且 Plex 正在扫描，再等 5 分钟，不读整库也不提示。"""
    clock = FakeClock()
    mroot = tmp_path / "movies"
    mf = mroot / "Slow (2025)" / "Slow (2025).mkv"
    mf.parent.mkdir(parents=True)
    mf.write_bytes(b"v")

    scanning = True
    ingested = False

    def handler(_host: str, path: str, query: dict[str, Any]):
        if path == "/library/sections/1/refresh":
            return 200, ""
        if path == "/library/sections/1/all":
            files = [str(mf), "/other/Old.mkv"] if ingested else ["/other/Old.mkv"]
            return 200, _parts_container(files, section_type="movie", total_size=1000)
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "refreshing": scanning}]}}
        if path == "/activities":
            return 200, {"MediaContainer": {"Activity": []}}
        return 404, {}

    client, adapter = make_test_client(handler)
    mgr = TransferRefreshManager(client=client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=300.0)
    srv, ep = _server("Plex", libraries=[PlexLibraryInfo(id="1", title="电影", type="movie", locations=[str(mroot)])])

    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(mf), title="Slow", media_type=MediaType.MOVIE)))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})

    # 第一个 5 分钟：Plex 还在扫 -> 顺延 5 分钟，不读整库（无不带 sort 的 /all）、不出提示。
    clock.advance(300.0)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})
    assert mgr.get_status().attention_items == []
    assert mgr.has_pending()
    all_calls = [q for _, p, q in adapter.calls if p == "/library/sections/1/all"]
    assert len(all_calls) == 1 and all_calls[0].get("sort") == "updatedAt:desc"

    # 再过 5 分钟：Plex 扫完且文件已入库 -> 核对通过并清空队列。
    scanning = False
    ingested = True
    clock.advance(300.0)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})
    assert mgr.get_status().attention_items == []
    assert not mgr.has_pending()


def test_verify_skips_deleted_upgraded_files_checks_bluray_by_dir_and_scales_page_limit(tmp_path: Path):
    """核对前剔除洗版已删本地文件；原盘目录按目录核对；最近页条数按批量放大上限 500。"""
    clock = FakeClock()
    mroot = tmp_path / "movies"
    # 1. 洗版被删掉的旧文件
    upgraded_old = mroot / "Upgraded (2025)" / "Upgraded - 1080p.mkv"
    upgraded_old.parent.mkdir(parents=True)
    upgraded_old.write_bytes(b"v")
    # 2. 原盘目录（file_list_new 里有很多 .bdmv，不应逐文件比对）
    bdmv_dir = mroot / "BluRay (2025)"
    (bdmv_dir / "BDMV" / "STREAM").mkdir(parents=True)
    bdmv_m2ts = bdmv_dir / "BDMV" / "STREAM" / "00001.m2ts"
    bdmv_m2ts.write_bytes(b"v")
    # 3. 大批量 300 集触发最近页条数放大到上限 500
    tv_root = tmp_path / "tv"
    big_season = tv_root / "LongShow (2025)" / "Season 01"
    big_season.mkdir(parents=True)
    ep_files = []
    for i in range(1, 301):
        fp = big_season / f"LongShow - S01E{i:03d}.mkv"
        fp.write_bytes(b"v")
        ep_files.append(str(fp))

    tv_sizes_requested: list[str] = []

    def handler(_host: str, path: str, query: dict[str, Any]):
        if path.endswith("/refresh"):
            return 200, ""
        if path == "/library/sections/1/all":
            return 200, _parts_container([str(bdmv_m2ts)], section_type="movie")
        if path == "/library/sections/2/all":
            tv_sizes_requested.append(query.get("X-Plex-Container-Size", ""))
            return 200, _parts_container(ep_files, section_type="show")
        return _idle_response(path)

    client, _ = make_test_client(handler)
    mgr = TransferRefreshManager(client=client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=10.0)
    srv, ep = _server(
        "Plex",
        libraries=[
            PlexLibraryInfo(id="1", title="电影", type="movie", locations=[str(mroot)]),
            PlexLibraryInfo(id="2", title="剧集", type="show", locations=[str(tv_root)]),
        ],
    )

    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(upgraded_old), title="Upgraded", media_type=MediaType.MOVIE)))
    mgr.enqueue_transfer_target(
        parse_transfer_complete(
            _transfer_event(
                str(bdmv_dir),
                title="BluRay",
                media_type=MediaType.MOVIE,
                is_dir=True,
                file_list_new=[str(bdmv_dir / "BDMV" / "index.bdmv"), str(bdmv_m2ts)],
            )
        )
    )
    for fp in ep_files:
        mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(fp, title="LongShow")))

    clock.advance(1.5)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})

    # 洗版换掉了旧文件（本地已删除）。
    upgraded_old.unlink()
    clock.advance(10.0)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})

    assert mgr.get_status().attention_items == []
    assert tv_sizes_requested == ["500"]


def test_same_name_folder_on_two_disks_and_unmatched_skip_whole_scan(tmp_path: Path):
    clock = FakeClock()
    local_root = tmp_path / "mp" / "tv"
    new_ep = local_root / "SharedShow (2024)" / "Season 02" / "SharedShow - S02E01.mkv"
    new_ep.parent.mkdir(parents=True)
    new_ep.write_bytes(b"v")

    refresh_calls: list[str] = []

    def handler(_host: str, path: str, _query: dict[str, Any]):
        if path.endswith("/refresh"):
            refresh_calls.append(path)
            return 200, ""
        if path == "/library/sections/2/all":
            return 200, _parts_container(
                [
                    "/plex-disk1/tv/SharedShow (2024)/Season 01/S01E01.mkv",
                    "/plex-disk2/tv/SharedShow (2024)/Season 01/S01E01.mkv",
                ],
                section_type="show",
            )
        return _idle_response(path)

    client, _ = make_test_client(handler)
    mgr = TransferRefreshManager(client=client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=10.0)
    srv, ep = _server(
        "DualDiskPlex",
        libraries=[PlexLibraryInfo(id="2", title="剧集", type="show", locations=["/plex-disk1/tv", "/plex-disk2/tv"], is_multi_root=True)],
    )

    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(new_ep), title="SharedShow")))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep}, configured_local_roots=(str(local_root),))

    assert refresh_calls == []
    items = mgr.get_status().attention_items
    assert len(items) == 1 and items[0].retryable is True
    assert items[0].item_id == f"refresh_unmatched:{local_root.as_posix()}" and items[0].location == local_root.as_posix()

    # 同一未对应目标根目录下再来另一部剧，仍只保留 1 条提示（例如 Emby 用户目录不刷屏）
    other_ep = local_root / "AnotherEmbyShow (2025)" / "Season 01" / "AnotherEmbyShow - S01E01.mkv"
    other_ep.parent.mkdir(parents=True)
    other_ep.write_bytes(b"v")
    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(other_ep), title="AnotherEmbyShow")))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep}, configured_local_roots=(str(local_root),))
    assert len(mgr.get_status().attention_items) == 1

    # 忽略该根目录后持久化并在重启后生效，同一根目录下的新整理不再提示；另一个未对应根目录仍单独提示 1 条
    persisted_log: list[dict[str, Any]] = []
    mgr._save_log = persisted_log.append
    assert mgr.ignore_attention(items[0].item_id) is True
    assert persisted_log and local_root.as_posix() in persisted_log[-1]["ignored_unmatched_roots"]

    mgr2 = TransferRefreshManager(client=client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=10.0)
    mgr2.load_persisted(persisted_log[-1])
    third_ep = local_root / "ThirdEmbyShow (2025)" / "Season 01" / "ThirdEmbyShow - S01E01.mkv"
    third_ep.parent.mkdir(parents=True)
    third_ep.write_bytes(b"v")
    mgr2.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(third_ep), title="ThirdEmbyShow")))
    clock.advance(1.5)
    mgr2.process_pending(servers=[srv], endpoints_by_name={srv.name: ep}, configured_local_roots=(str(local_root),))
    assert mgr2.get_status().attention_items == []

    other_root = tmp_path / "jellyfin" / "movies"
    jf_mv = other_root / "JellyMovie (2025)" / "JellyMovie (2025).mkv"
    jf_mv.parent.mkdir(parents=True)
    jf_mv.write_bytes(b"v")
    mgr2.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(jf_mv), title="JellyMovie", media_type=MediaType.MOVIE)))
    clock.advance(1.5)
    mgr2.process_pending(servers=[srv], endpoints_by_name={srv.name: ep}, configured_local_roots=(str(local_root), str(other_root)))
    jf_items = mgr2.get_status().attention_items
    assert len(jf_items) == 1 and jf_items[0].item_id == f"refresh_unmatched:{other_root.as_posix()}"


def test_verify_once_and_manual_recheck_clears_attention(tmp_path: Path):
    clock = FakeClock()
    mroot = tmp_path / "movies"
    mf = mroot / "Ghost (2025)" / "Ghost (2025).mkv"
    mf.parent.mkdir(parents=True)
    mf.write_bytes(b"v")

    all_calls = 0
    scan_calls = 0
    plex_files: list[str] = []

    def handler(_host: str, path: str, _query: dict[str, Any]):
        nonlocal all_calls, scan_calls
        if path == "/library/sections/1/refresh":
            scan_calls += 1
            return 200, ""
        if path == "/library/sections/1/all":
            all_calls += 1
            return 200, _parts_container(plex_files, section_type="movie")
        return _idle_response(path)

    client, adapter = make_test_client(handler)
    mgr = TransferRefreshManager(client=client, clock=clock, debounce_seconds=1.0, verify_delay_seconds=15.0)
    srv, ep = _server("Plex", libraries=[PlexLibraryInfo(id="1", title="电影", type="movie", locations=[str(mroot)])])

    mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event(str(mf), title="Ghost", media_type=MediaType.MOVIE)))
    clock.advance(1.5)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})
    clock.advance(15.0)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})

    items = mgr.get_status().attention_items
    assert len(items) == 1 and items[0].retryable is True
    clock.advance(600.0)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})
    assert scan_calls == 1 and all_calls == 1

    plex_files.append(str(mf.parent / "Ghost (2025) - Fixed.mkv"))
    assert mgr.retry_attention(items[0].item_id) is True
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})
    clock.advance(15.0)
    mgr.process_pending(servers=[srv], endpoints_by_name={srv.name: ep})
    assert scan_calls == 2 and all_calls == 2
    assert mgr.get_status().attention_items == []
    assert not any("/library/metadata/" in p for _, p, _ in adapter.calls)


def test_cloud_storage_and_music_and_disabled_switch_are_skipped():
    clock = FakeClock()
    client, _ = make_test_client(lambda *_: (200, {}))
    mgr = TransferRefreshManager(client=client, clock=clock)

    assert parse_transfer_complete(_transfer_event("/115/tv/Show/Season 01/S01E01.mkv", storage="u115")) is None
    assert parse_transfer_complete(_transfer_event("/media/music/Album/01.flac", media_type=MediaType.MUSIC)) is None
    assert parse_transfer_complete(_transfer_event("/media/tv/Show/Season 01/S01E01.mkv", success=False)) is None
    mgr.configure(enabled=False)
    assert not mgr.enqueue_transfer_target(parse_transfer_complete(_transfer_event("/media/tv/Show/Season 01/S01E01.mkv")))


def test_plugin_wires_transfer_complete_retry_without_linked_cleanup(tmp_path: Path):
    mroot = tmp_path / "mp-data" / "movies"
    mf = mroot / "Matrix (1999)" / "Matrix (1999).mkv"
    mf.parent.mkdir(parents=True)
    mf.write_bytes(b"v")

    scanned: list[str] = []
    plex_files: list[str] = []

    def handler(_host: str, path: str, query: dict[str, Any]):
        if path in ("/cirvel/api/runtime/integration/v1/info", "/cirvel/health"):
            return 404, {}
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "plex-official-id"}}
        if path == "/library/sections":
            return 200, {
                "MediaContainer": {
                    "Directory": [{"key": "1", "title": "Movies", "type": "movie", "refreshing": False, "Location": [{"path": "/plex-media/movies"}]}]
                }
            }
        if path == "/activities":
            return 200, {"MediaContainer": {"Activity": []}}
        if path == "/library/sections/1/refresh":
            scanned.append(query.get("path", ""))
            return 200, ""
        if path == "/library/sections/1/all":
            return 200, _parts_container(plex_files, section_type="movie")
        return 404, {}

    client, _ = make_test_client(handler)
    store: dict[str, Any] = {}
    plugin = Cirvel(http_client=client, transfer_debounce_seconds=0.05, transfer_verify_delay_seconds=0.1)
    plugin.save_data = lambda k, v, plugin_id=None: store.__setitem__(k, v)
    plugin.get_data = lambda k=None, plugin_id=None: store.get(k) if k else dict(store)

    ms_confs = {"OfficialPlex": MediaServerConf(name="OfficialPlex", type="plex", enabled=True, config={"host": "http://plex-official:32400", "token": "tok"})}
    dirs = [TransferDirectoryConf(library_path=str(mroot), library_storage="local", media_type="电影")]

    with (
        patch("app.plugins.cirvel.MediaServerHelper") as ms_cls,
        patch.object(plugin.systemconfig, "get", side_effect=lambda k: dirs if k == SystemConfigKey.Directories else []),
    ):
        ms_cls.return_value.get_configs.return_value = ms_confs
        plugin.init_plugin({"enabled": True, "linked_cleanup_enabled": False, "transfer_refresh_enabled": True, "subscribe_backfill_enabled": False})
        try:
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline and not plugin.get_status().servers[0].libraries:
                time.sleep(0.02)
            plugin._transfer_refresh.enqueue_transfer_target(
                parse_transfer_complete(_transfer_event(str(mf), title="Matrix", media_type=MediaType.MOVIE))
            )
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline and not plugin.get_status().transfer_refresh.attention_items:
                time.sleep(0.03)

            att = plugin.get_status().transfer_refresh.attention_items[0]
            assert scanned == ["/plex-media/movies/Matrix (1999)"]

            plex_files.append("/plex-media/movies/Matrix (1999)/Matrix (1999).mkv")
            assert plugin.api_retry_task(CleanupTaskActionRequest(task_id=att.item_id)).success is True
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline and plugin.get_status().transfer_refresh.attention_items:
                time.sleep(0.03)
            assert len(scanned) == 2
            assert plugin.get_status().transfer_refresh.attention_items == []
        finally:
            plugin.stop_service()
