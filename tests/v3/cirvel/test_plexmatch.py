"""
生成 .plexmatch 行为单测（经生产入口 parse_transfer_complete / handle_transfer_target / api_backfill_plexmatch）。

覆盖：剧集根目录写入与电影/网盘跳过、拒绝写入分类目录/类型目录/媒体库根目录、
季目录支持「特别篇」「SPs」且不误伤名为「SP」的剧、按记录补全遇到同目录多编号跳过、
写入前核对目标文件仍在、写盘报错不连累后续刷新、只读单次提示（不可重试）及空文件夹清理共存。
"""

from __future__ import annotations

import asyncio
import errno
import os
import stat
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.client import CirvelHttpClient
from app.plugins.cirvel.delete_sync import CachedLibraryContext, DeleteSyncManager
from app.plugins.cirvel.plexmatch import (
    PLEXMATCH_FILENAME,
    PLEXMATCH_MARKER,
    PlexMatchManager,
    classify_plexmatch_content,
    render_plexmatch,
    resolve_show_root,
)
from app.plugins.cirvel.schemas import CleanupTaskActionRequest, PlexLibraryInfo, PlexServerStatus
from app.plugins.cirvel.transfer_refresh import parse_transfer_complete
from app.schemas.file import FileItem
from app.schemas.query import QueryPage, TransferHistorySnapshot
from app.schemas.transfer import TransferInfo
from app.schemas.types import EventType, MediaSource, MediaType
from app.sdk.events import Event


def _tv_event(
    path: str,
    *,
    tmdb_id: int | None = 1396,
    storage: str = "local",
    media_type: MediaType = MediaType.TV,
    is_dir: bool = False,
    category: str | None = None,
) -> dict:
    return {
        "mediainfo": SimpleNamespace(
            type=media_type,
            tmdb_id=tmdb_id,
            media_source=MediaSource.TMDB if tmdb_id else None,
            media_id=str(tmdb_id) if tmdb_id else None,
            title="Breaking Bad",
            year="2008",
            category=category,
        ),
        "transferinfo": TransferInfo(
            success=True,
            target_item=FileItem(storage=storage, type="dir" if is_dir else "file", path=path),
            target_diritem=FileItem(storage=storage, type="dir", path=path if is_dir else str(Path(path).parent)),
            file_list_new=[path],
        ),
    }


def test_resolve_show_root_category_type_guards_and_special_season_names():
    roots = ("/media/tv",)
    assert resolve_show_root("/media/tv/Show (2024)/Season 01/S01E01.mkv", configured_local_roots=roots) == "/media/tv/Show (2024)"
    assert resolve_show_root("/media/tv/Show (2024)/Specials/S00E01.mkv", configured_local_roots=roots) == "/media/tv/Show (2024)"
    # 支持「特别篇」与「SPs」，但不把剧名「SP」误判为季目录。
    assert resolve_show_root("/media/tv/Show (2024)/特别篇/S00E01.mkv", configured_local_roots=roots) == "/media/tv/Show (2024)"
    assert resolve_show_root("/media/tv/Show (2024)/SPs/S00E01.mkv", configured_local_roots=roots) == "/media/tv/Show (2024)"
    assert resolve_show_root("/media/tv/SP/SP - S01E01.mkv", configured_local_roots=roots) == "/media/tv/SP"

    # 拒绝写入媒体库根目录、类型目录（电视剧/TV 等）或二级分类目录（国产剧）。
    assert resolve_show_root("/media/tv/Season 01/S01E01.mkv", configured_local_roots=roots) is None
    assert resolve_show_root("/media/电视剧/S01E01.mkv", configured_local_roots=("/media",)) is None
    assert resolve_show_root("/media/tv/国产剧/S01E01.mkv", configured_local_roots=roots, category="国产剧") is None
    assert resolve_show_root("/media/tv/国产剧/Season 01/S01E01.mkv", configured_local_roots=roots, category="国产剧") is None
    assert resolve_show_root("/media/tv/国产剧/狂飙 (2023)/Season 01/S01E01.mkv", configured_local_roots=roots, category="国产剧") == "/media/tv/国产剧/狂飙 (2023)"

    assert classify_plexmatch_content(render_plexmatch(1396)) == ("managed", 1396)
    assert classify_plexmatch_content("tmdbid: 1396\n") == ("single_tmdb", 1396)
    assert classify_plexmatch_content("title: Custom\ntmdbid: 1396\n") == ("user_content", None)
    assert classify_plexmatch_content(f"{PLEXMATCH_MARKER}\ntmdbid: 1396\nyear: 2008\n") == ("user_content", None)


def test_tv_writes_plexmatch_checks_target_exists_and_skips_movie_and_cloud(tmp_path: Path):
    tv_root = tmp_path / "tv"
    show_dir = tv_root / "Breaking Bad (2008)"
    ep_file = show_dir / "Season 01" / "Breaking Bad - S01E01.mkv"
    ep_file.parent.mkdir(parents=True)
    ep_file.write_bytes(b"v")

    movie_dir = tmp_path / "movies" / "Inception (2010)"
    movie_file = movie_dir / "Inception (2010).mkv"
    movie_file.parent.mkdir(parents=True)
    movie_file.write_bytes(b"v")

    mgr = PlexMatchManager()
    assert mgr.enabled is False
    assert mgr.handle_transfer_target(parse_transfer_complete(_tv_event(str(ep_file))), configured_local_roots=(str(tv_root),)) is None

    mgr.configure(enabled=True)
    # 正常本地剧集：写入 0644 权限 .plexmatch。
    assert mgr.handle_transfer_target(parse_transfer_complete(_tv_event(str(ep_file), tmdb_id=1396)), configured_local_roots=(str(tv_root),)) == "written"
    pm_file = show_dir / PLEXMATCH_FILENAME
    assert pm_file.read_text(encoding="utf-8") == render_plexmatch(1396)
    assert stat.S_IMODE(pm_file.stat().st_mode) == 0o644

    # 目标文件在写入前已不存在（刚被删除）时，绝不写进空目录。
    gone_show = tv_root / "Deleted Show (2025)"
    gone_ep = gone_show / "Season 01" / "Deleted - S01E01.mkv"
    gone_ep.parent.mkdir(parents=True)
    assert mgr.handle_transfer_target(parse_transfer_complete(_tv_event(str(gone_ep), tmdb_id=8888)), configured_local_roots=(str(tv_root),)) is None
    assert not (gone_show / PLEXMATCH_FILENAME).exists()

    # 电影与网盘不写。
    assert mgr.handle_transfer_target(parse_transfer_complete(_tv_event(str(movie_file), tmdb_id=27205, media_type=MediaType.MOVIE)), configured_local_roots=(str(tmp_path / "movies"),)) is None
    assert not (movie_dir / PLEXMATCH_FILENAME).exists()
    assert parse_transfer_complete(_tv_event(str(ep_file), tmdb_id=1396, storage="u115")) is None


def test_existing_file_update_and_user_content_preservation(tmp_path: Path):
    show_dir = tmp_path / "Show (2024)"
    show_dir.mkdir()
    pm_file = show_dir / PLEXMATCH_FILENAME
    mgr = PlexMatchManager()
    mgr.configure(enabled=True)

    pm_file.write_text("tmdbid: 100\n", encoding="utf-8")
    assert mgr.ensure_plexmatch(str(show_dir), 100) == "unchanged"
    assert mgr.ensure_plexmatch(str(show_dir), 200) == "updated"
    assert pm_file.read_text(encoding="utf-8") == render_plexmatch(200)

    custom = "title: My Custom Title\ntmdbid: 200\nyear: 2024\n"
    pm_file.write_text(custom, encoding="utf-8")
    assert mgr.ensure_plexmatch(str(show_dir), 999) == "skipped_user_content"
    assert pm_file.read_text(encoding="utf-8") == custom


def test_readonly_error_reports_once_and_not_retryable(tmp_path: Path):
    show_dir = tmp_path / "ReadOnlyShow (2025)"
    show_dir.mkdir()
    mgr = PlexMatchManager()
    mgr.configure(enabled=True)

    ro_err = OSError(errno.EROFS, "Read-only file system")
    with patch("app.plugins.cirvel.plexmatch.tempfile.mkstemp", side_effect=ro_err):
        assert mgr.ensure_plexmatch(str(show_dir), 1396) == "failed"
        show_dir2 = tmp_path / "ReadOnlyShow2 (2025)"
        show_dir2.mkdir()
        assert mgr.ensure_plexmatch(str(show_dir2), 2000) == "failed"

    items = mgr.get_status().attention_items
    assert len(items) == 1 and items[0].retryable is False
    assert items[0].title == "ReadOnlyShow（.plexmatch）" and items[0].year == 2025
    assert items[0].location == str(show_dir) and str(show_dir) not in items[0].reason

    plugin = Cirvel(http_client=CirvelHttpClient())
    plugin._enabled = True
    plugin._plexmatch = mgr
    assert plugin.api_retry_task(CleanupTaskActionRequest(task_id=items[0].item_id)).success is False


def test_backfill_skips_mixed_multi_id_and_category_dirs(tmp_path: Path):
    """按整理记录补全：同目录出现两个不同编号跳过、二级分类目录跳过、同文件重识别按最新编号写入。"""
    tv_root = tmp_path / "tv"
    # 1. 正常现存目录（含同一文件的旧编号历史，应按最新 1001 写入）
    live_show = tv_root / "Live Show (2025)"
    live_ep = live_show / "Season 01" / "S01E01.mkv"
    live_ep.parent.mkdir(parents=True)
    live_ep.write_bytes(b"v")

    # 2. 混放两部不同编号剧的目录（应跳过不写）
    mixed_show = tv_root / "MixedDir"
    mixed_ep1 = mixed_show / "ShowA - S01E01.mkv"
    mixed_ep2 = mixed_show / "ShowB - S01E01.mkv"
    mixed_show.mkdir(parents=True)
    mixed_ep1.write_bytes(b"v")
    mixed_ep2.write_bytes(b"v")

    # 3. 缺剧名文件夹直接落进二级分类「国产剧」（应跳过不写）
    cat_dir = tv_root / "国产剧"
    cat_ep = cat_dir / "S01E01.mkv"
    cat_dir.mkdir(parents=True)
    cat_ep.write_bytes(b"v")

    records = [
        TransferHistorySnapshot(id=10, status=True, type=MediaType.TV.value, media_source=MediaSource.TMDB, media_id="1001", dest=str(live_ep), dest_storage="local"),
        TransferHistorySnapshot(id=9, status=True, type=MediaType.TV.value, media_source=MediaSource.TMDB, media_id="9999", dest=str(live_ep), dest_storage="local"),
        TransferHistorySnapshot(id=8, status=True, type=MediaType.TV.value, media_source=MediaSource.TMDB, media_id="2001", dest=str(mixed_ep1), dest_storage="local"),
        TransferHistorySnapshot(id=7, status=True, type=MediaType.TV.value, media_source=MediaSource.TMDB, media_id="2002", dest=str(mixed_ep2), dest_storage="local"),
        TransferHistorySnapshot(id=6, status=True, type=MediaType.TV.value, media_source=MediaSource.TMDB, media_id="3001", dest=str(cat_ep), dest_storage="local", category="国产剧"),
    ]

    plugin = Cirvel(http_client=CirvelHttpClient())
    plugin._enabled = True
    plugin._configured_roots = (str(tv_root),)
    plugin._plexmatch = PlexMatchManager(
        list_history_fn=lambda _flt, _page: QueryPage(items=records, total=len(records), page=1, count=200)
    )
    resp = plugin.api_backfill_plexmatch()
    assert resp.success is True
    assert resp.data.written == 1
    assert (live_show / PLEXMATCH_FILENAME).read_text(encoding="utf-8") == render_plexmatch(1001)
    assert not (mixed_show / PLEXMATCH_FILENAME).exists()
    assert not (cat_dir / PLEXMATCH_FILENAME).exists()


def test_delete_sync_empty_dir_cleanup_not_blocked_by_plexmatch(tmp_path: Path):
    tv_root = tmp_path / "tv"
    show_dir = tv_root / "Show (2024)"
    season_dir = show_dir / "Season 01"
    ep_file = season_dir / "Show - S01E01.mkv"
    season_dir.mkdir(parents=True)
    ep_file.write_bytes(b"v")

    pm = PlexMatchManager()
    pm.configure(enabled=True)
    assert pm.ensure_plexmatch(str(show_dir), 1396) == "written"

    ep_file.unlink()
    season_dir.rmdir()
    (show_dir / PLEXMATCH_FILENAME).unlink()
    show_dir.rmdir()

    now = [1000.0]
    ds = DeleteSyncManager(client=CirvelHttpClient(), save_pending=lambda _: None, wake_worker=lambda: None, clock=lambda: now[0], unfound_settle_seconds=1.0)
    srv = PlexServerStatus(
        name="Plex", host="http://plex:32400",
        libraries=[PlexLibraryInfo(id="2", title="TV", type="show", locations=["/plex/tv", "/plex/strm/tv"], is_multi_root=True)],
        libraries_synced_at=900.0,
    )
    ds.update_context(CachedLibraryContext(servers=(srv,), configured_local_roots=(str(tv_root),)))
    ds.start(active=True)
    try:
        plan = ds.plan_event({"dest": str(ep_file), "dest_storage": "local", "destination_status": "deleted", "type": "电视剧"})
        assert plan is not None and ds.execute_plan_on_fs_thread(plan) is True
        summary = pm.backfill_from_transfer_history(configured_local_roots=(str(tv_root),))
        assert summary.written == 0 and not (show_dir / PLEXMATCH_FILENAME).exists()
        assert ds._rmdir_entry(str(season_dir), 1, should_stop=lambda: False) is True
        assert not show_dir.exists()
    finally:
        ds.stop()


def test_plexmatch_error_does_not_block_refresh_and_normal_order_writes_first(tmp_path: Path):
    tv_root = tmp_path / "tv"
    show_dir = tv_root / "Order Show (2025)"
    ep_file = show_dir / "Season 01" / "Order Show - S01E01.mkv"
    ep_file.parent.mkdir(parents=True)
    ep_file.write_bytes(b"v")

    plugin = Cirvel(http_client=CirvelHttpClient())
    plugin._enabled = True
    plugin._configured_roots = (str(tv_root),)
    plugin._plexmatch.configure(enabled=True)
    plugin._transfer_refresh.configure(enabled=True)

    pm_existed_at_enqueue = []
    orig_enqueue = plugin._transfer_refresh.enqueue_transfer_target

    def spy_enqueue(*args, **kwargs):
        pm_existed_at_enqueue.append((show_dir / PLEXMATCH_FILENAME).exists())
        return orig_enqueue(*args, **kwargs)

    plugin._transfer_refresh.enqueue_transfer_target = spy_enqueue  # type: ignore[method-assign]
    asyncio.run(plugin.on_transfer_complete(Event(EventType.TransferComplete, _tv_event(str(ep_file), tmdb_id=7788))))
    assert pm_existed_at_enqueue == [True]
    assert (show_dir / PLEXMATCH_FILENAME).read_text(encoding="utf-8") == render_plexmatch(7788)

    # 即使写 .plexmatch 抛未预期异常，后面的局部刷新入队依然照常执行。
    plugin._plexmatch.handle_transfer_target = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("fs error"))  # type: ignore[method-assign]
    ep2 = show_dir / "Season 01" / "Order Show - S01E02.mkv"
    ep2.write_bytes(b"v")
    asyncio.run(plugin.on_transfer_complete(Event(EventType.TransferComplete, _tv_event(str(ep2), tmdb_id=7788))))
    assert len(pm_existed_at_enqueue) == 2
