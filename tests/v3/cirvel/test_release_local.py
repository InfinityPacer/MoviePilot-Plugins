"""
媒体库中心版「释放本地（只留 STRM）」全路径单测与回归：
- 单条 SQL 分库 JOIN 查询与整理历史索引 EXPLAIN QUERY PLAN 守门；
- 确认状态机（含 include_unseeded 扩范围重确认 / 收窄保留、409、精简持久键与无 small_confirm_items）；
- 同条目经 Cirvel 只读游标接口 GET /cirvel/api/v1/strm/duplicates、分库 MediaServerItem（含 /library/metadata/<id>(/children)
  与电视剧共同季集）统一候选流；
- 单文件字节数严格相等（更小、更大、多 Part 全部跳过）、Plex 原生单版本 DELETE（带 X-Cirvel-Skip-Hook: 1）
  与复用 fetch_items_by_keys 删后验证（零 GET /library/metadata/<rk> 触发 foreground）；
- 整理历史清空后凭硬链接 (dev, ino) 认领种子、保留键彻底独立于整理历史、整季包全组 unit_keys 保留后拆组不误删；
- include_unseeded 默认跳过无种、开启后仅删媒体库本地版不动源与种、物理释放字节不虚报、下载器离线绝不当无种；
- Plex 403/400 与删后核验失败绝不清源、release_cleanup 崩溃恢复与重试/忽略；
- 整季包完整正片、洗版防护、跨下载器传递闭包、在播避让、单文件多集、401/403/429/unsafe、预览缓存与冷却续跑。
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, table, text

from app.db.oper.transferhistory import TransferHistoryOper
from app.db.uow import run_sync_transaction
from app.plugins.cirvel.cleanup import LocalCleanup
from app.plugins.cirvel.delete_sync import DeleteSync
from app.plugins.cirvel.history import (
    build_split_library_rows_stmt,
    build_transfers_by_hash_stmt,
    build_transfers_by_identity_stmt,
    fetch_split_library_rows,
    fetch_transfer_by_id,
)
from app.plugins.cirvel.notify import Notifier
from app.plugins.cirvel.plex_api import PlexServerEndpoint
from app.plugins.cirvel.release_local import (
    JOB_ID_RELEASE_429,
    JOB_ID_RELEASE_MANUAL,
    _MAX_COOLDOWN_ENTRIES,
    ReleaseLocal,
)
from app.plugins.cirvel.schemas import (
    CleanupTaskActionRequest,
    PlexLibraryInfo,
    PlexServerStatus,
    ReleaseConfirmRequest,
    ReleaseKeepLocalRequest,
    ReleaseKeptItem,
    ReleasePreviewGroup,
    ReleaseRestoreKeptRequest,
)
from app.plugins.cirvel.store import DATA_KEY_ACTIVITY_LOG, DATA_KEY_RUNTIME_STATE, StateStore
from app.plugins.cirvel.torrents import DownloaderClient
from app.schemas.system import MediaServerConf, ServiceInfo
from tests.v3.cirvel._helpers import (
    FakeClock,
    FakeDownloaderClient,
    FakeDownloaderHelper,
    insert_mediaserver_row,
    insert_transfer_row,
    make_plugin,
    make_test_plex_api,
)

def _dup_item(
    *,
    section_id: int,
    rating_key: int,
    title: str,
    local_parts: list[dict[str, Any]],
    strm_parts: list[dict[str, Any]],
    show_title: str | None = None,
    year: int | None = None,
    season: int | None = None,
    episode: int | None = None,
    grandparent_rating_key: int | None = None,
    guids: list[str] | None = None,
    show_guids: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "section_id": section_id,
        "rating_key": rating_key,
        "title": title,
        "show_title": show_title,
        "year": year,
        "season": season,
        "episode": episode,
        "grandparent_rating_key": grandparent_rating_key,
        "guids": list(guids or ()),
        "show_guids": list(show_guids or ()),
        "local_parts": local_parts,
        "strm_parts": strm_parts,
    }


def _dup_page(media_type: str, items: list[dict[str, Any]], *, next_after_id: int | None = None) -> dict[str, Any]:
    return {"media_type": media_type, "items": items, "next_after_id": next_after_id}


def _explain_stmt(stmt: Any) -> str:
    def _run(session):
        sql = stmt.compile(dialect=session.get_bind().dialect, compile_kwargs={"literal_binds": True})
        return " | ".join(str(r) for r in session.execute(text(f"EXPLAIN QUERY PLAN {sql}")).all())

    return run_sync_transaction(_run)


def _clear_transfer_history() -> None:
    th = table("transferhistory")
    run_sync_transaction(lambda s: s.execute(delete(th)))


def _make_release_stack(
    *,
    handler: Any,
    dl_entries: dict[str, tuple[str, FakeDownloaderClient, bool]],
    srv_list: list[PlexServerStatus],
    endpoints: dict[str, PlexServerEndpoint],
    media_roots: tuple[str, ...],
    download_roots: tuple[str, ...],
    clock: FakeClock,
    delete_notify: bool = False,
    sched_log: list[tuple[str, Any, str, float]] | None = None,
    servers_provider: Any = None,
):
    api, adapter = make_test_plex_api(
        handler,
        include_headers=True,
        ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None),
    )
    data: dict[str, Any] = {}
    store = StateStore(get_data=data.get, save_data=data.__setitem__, clock=clock)
    sent_msgs: list[dict[str, Any]] = []
    notifier = Notifier(post_message_fn=lambda **kw: sent_msgs.append(kw), plex_api=api)
    notifier.configure(ingest=False, play=False, delete=delete_notify, alert=False)
    helper = FakeDownloaderHelper(dl_entries)

    def _remove(*, hashs: str, delete_file: bool, downloader: str) -> bool:
        return dl_entries[downloader][1].delete_torrents(delete_file=delete_file, ids=hashs)

    dl = DownloaderClient(helper_factory=lambda: helper, remove_torrents_fn=_remove)
    sp = servers_provider or (lambda: (srv_list, endpoints))
    ds = DeleteSync(
        plex_api=api,
        store=store,
        servers_provider=sp,
        roots_provider=lambda: (media_roots, ()),
        schedule_once=lambda *a: True,
        clock=clock,
    )
    cleanup = LocalCleanup(
        store=store,
        downloaders=dl,
        delete_sync=ds,
        roots_provider=lambda: (*download_roots, *media_roots),
        media_roots_provider=lambda: media_roots,
        exclude_words_provider=lambda: (),
        clock=clock,
    )
    sched = sched_log if sched_log is not None else []
    rel = ReleaseLocal(
        store=store,
        plex_api=api,
        downloaders=dl,
        cleanup=cleanup,
        notifier=notifier,
        servers_provider=sp,
        media_roots_provider=lambda: media_roots,
        download_roots_provider=lambda: download_roots,
        schedule_once=lambda j, f, n, d: sched.append((j, f, n, d)) or True,
        clock=clock,
    )
    return rel, cleanup, store, data, adapter, sent_msgs, sched


def test_real_sql_explain_query_plan_split_library_single_join_and_history_indexes() -> None:
    """EXPLAIN QUERY PLAN 守门：单条分库 JOIN 与整理历史查询均走索引且零全表扫描。"""
    p_hash = _explain_stmt(build_transfers_by_hash_stmt("AaBb1122"))
    assert "ix_transferhistory_download_hash" in p_hash and "SCAN transferhistory" not in p_hash

    p_ident = _explain_stmt(build_transfers_by_identity_stmt(media_source="themoviedb", media_id="157336"))
    assert "ix_transferhistory_media_identity" in p_ident and "SCAN transferhistory" not in p_ident

    # 填充样本并执行 ANALYZE，校验单条分库 JOIN 子查询走索引且兼容虚拟库覆写 library 为同值
    insert_mediaserver_row(server="MainPlex", library="1", item_id="/library/metadata/11", item_type="电影", media_source="themoviedb", media_id="157336")
    insert_mediaserver_row(server="MainPlex", library="2", item_id="/library/metadata/22", item_type="电影", media_source="themoviedb", media_id="157336")
    insert_mediaserver_row(server="MainPlex", library="8801", item_id="/library/metadata/51", item_type="电影", media_source="themoviedb", media_id="157337")
    insert_mediaserver_row(server="MainPlex", library="8801", item_id="/library/metadata/52", item_type="电影", media_source="themoviedb", media_id="157337")
    insert_mediaserver_row(server="MainPlex", library="1", item_id="/library/metadata/13", item_type="电影", media_source="themoviedb", media_id="999999")
    insert_mediaserver_row(server="OtherPlex", library="2", item_id="/library/metadata/99", item_type="电影", media_source="themoviedb", media_id="999999")
    insert_mediaserver_row(server="MainPlex", library="3", item_id="/library/metadata/300/children", item_type="电视剧", media_source="themoviedb", media_id="83867", seasoninfo={"1": [1, 2]})
    insert_mediaserver_row(server="MainPlex", library="4", item_id="400", item_type="电视剧", media_source="themoviedb", media_id="83867", seasoninfo={"1": [2, 3]})
    run_sync_transaction(lambda s: s.execute(text("ANALYZE")))

    p_split = _explain_stmt(build_split_library_rows_stmt("MainPlex"))
    assert "SCAN mediaserveritem" not in p_split
    assert (
        "ix_mediaserveritem_media_identity_type" in p_split
        or "ix_mediaserveritem_library_browse" in p_split
        or "ux_mediaserveritem_server_item_id" in p_split
    )

    split_rows = fetch_split_library_rows("MainPlex")
    assert {(r.library, r.item_id, r.media_id) for r in split_rows} == {
        ("1", "/library/metadata/11", "157336"),
        ("2", "/library/metadata/22", "157336"),
        ("8801", "/library/metadata/51", "157337"),
        ("8801", "/library/metadata/52", "157337"),
        ("3", "/library/metadata/300/children", "83867"),
        ("4", "400", "83867"),
    }


def test_confirmation_state_machine_include_unseeded_409_and_persisted_keys() -> None:
    """确认状态机覆盖 include_unseeded 扩范围失效/收窄保留、409 冲突与精简持久键（无 small_confirms）。"""
    plugin, _, store, sched = make_plugin(lambda *a: (200, {}))
    plugin.init_plugin({
        "enabled": True,
        "plugin_key": "k" * 48,
        "release_local_enabled": True,
        "release_local_min_days": 7,
        "release_local_include_unseeded": False,
    })

    st = plugin.get_status()
    assert st.release_local.confirmed is False
    assert st.release_local.include_unseeded is False
    assert not hasattr(st.release_local, "small_confirm_items")
    assert any(a.title == "待确认释放清单" and a.category == "release_unconfirmed" for a in st.linked_cleanup.attention_items)

    # 天数不一致或 include_unseeded 不一致均回 409
    with pytest.raises(HTTPException) as exc_days:
        asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=5, include_unseeded=False)))
    assert exc_days.value.status_code == 409
    with pytest.raises(HTTPException) as exc_inc:
        asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7, include_unseeded=True)))
    assert exc_inc.value.status_code == 409

    res = asyncio.run(
        plugin.api_release_confirm(
            ReleaseConfirmRequest(min_seeding_days=7, include_unseeded=False, keep_local_unit_keys=["movie:themoviedb:99"])
        )
    )
    assert res.success is True and res.data.confirmed is True and res.data.confirmed_min_days == 7
    assert res.data.include_unseeded is False and res.data.kept_local_count == 1
    assert len(res.data.kept_items) == 1 and res.data.kept_items[0].unit_keys == ["movie:themoviedb:99"]
    assert any(jid == JOB_ID_RELEASE_MANUAL and delay == 0.0 for jid, _, _, delay in sched)

    rl_persisted = store[DATA_KEY_RUNTIME_STATE]["release_local"]
    assert set(rl_persisted.keys()) == {
        "confirmed", "confirmed_min_days", "confirmed_include_unseeded",
        "confirmed_skip_favorites", "confirmed_skip_collections",
        "kept_unit_keys", "kept_items",
    }

    # 调高天数保留确认；扩范围开启 include_unseeded 失效确认
    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "release_local_enabled": True, "release_local_min_days": 14, "release_local_include_unseeded": False,
    })
    assert plugin.get_status().release_local.confirmed is True

    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "release_local_enabled": True, "release_local_min_days": 14, "release_local_include_unseeded": True,
    })
    assert plugin.get_status().release_local.confirmed is False
    assert plugin.get_status().release_local.kept_local_count == 1

    # 确认 include_unseeded=True 后收窄为 False 保持确认且同步更新 confirmed_include_unseeded=False
    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=14, include_unseeded=True)))
    assert plugin.get_status().release_local.confirmed is True
    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "release_local_enabled": True, "release_local_min_days": 14, "release_local_include_unseeded": False,
    })
    assert plugin.get_status().release_local.confirmed is True
    assert store[DATA_KEY_RUNTIME_STATE]["release_local"]["confirmed_include_unseeded"] is False

    # 再次扩回 True 必须重新确认；调低天数或停用均清空确认但保留 kept_unit_keys
    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "release_local_enabled": True, "release_local_min_days": 14, "release_local_include_unseeded": True,
    })
    assert plugin.get_status().release_local.confirmed is False

    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "release_local_enabled": False, "release_local_min_days": 7, "release_local_include_unseeded": False,
    })
    assert plugin.get_status().release_local.confirmed is False
    assert plugin.get_status().release_local.confirmed_min_days is None
    assert plugin.get_status().release_local.kept_local_count == 1
    assert set(store.keys()) <= {DATA_KEY_RUNTIME_STATE, DATA_KEY_ACTIVITY_LOG}
    plugin.stop_service()


def test_same_item_mixed_strict_byte_equality_native_delete_and_physical_freed_bytes(tmp_path: Path) -> None:
    """
    同条目混合（基于 Cirvel /cirvel/api/v1/strm/duplicates）：
    - 更小、更大与异常路径本地条目均跳过，无 small_confirm_items；
    - 仅单文件字节严格相等时调用 DELETE /library/metadata/{rk}/media/{mid}（带 X-Cirvel-Skip-Hook: 1）；
    - 零 GET /library/metadata/ 触发 foreground，零 /library/all?duplicate=1；
    - 物理释放字节按 inode 准确核算：硬链接 4096（不双计），复制 6000；不碰网盘整理记录并清已消失伴随字幕记录。
    """
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    # 1. 硬链接电影（4096 B）+ 伴随字幕 + 网盘记录
    dl_hl = tmp_path / "downloads" / "DemoHL"
    m_hl = tmp_path / "media" / "DemoHL (2026)"
    dl_hl.mkdir(parents=True)
    m_hl.mkdir(parents=True)
    src_hl = dl_hl / "DemoHL.mkv"
    src_srt = dl_hl / "DemoHL.chs.srt"
    dest_hl = m_hl / "DemoHL.mkv"
    dest_srt = m_hl / "DemoHL.chs.srt"
    src_hl.write_bytes(b"H" * 4096)
    src_srt.write_bytes(b"sub")
    os.link(src_hl, dest_hl)
    os.link(src_srt, dest_srt)
    st_hl = os.lstat(src_hl)
    hid_hl = insert_transfer_row(
        src=str(src_hl), dest=str(dest_hl), dest_storage="local", title="DemoHL", year="2026",
        media_source="themoviedb", media_id="603", date=old_date,
        src_fileitem={"size": st_hl.st_size, "fileid": f"{st_hl.st_dev}:{st_hl.st_ino}"},
        downloader="QB1", download_hash="hl_hash",
    )
    hid_srt = insert_transfer_row(
        src=str(src_srt), dest=str(dest_srt), dest_storage="local", title="DemoHL", year="2026",
        media_source="themoviedb", media_id="603", date=old_date,
        downloader="QB1", download_hash="hl_hash",
    )
    hid_cloud = insert_transfer_row(
        src=str(dl_hl / "DemoHL_cloud.mkv"), dest="/cloud/DemoHL/DemoHL.mkv", dest_storage="115",
        title="DemoHL", year="2026", media_source="themoviedb", media_id="603", date=old_date,
    )

    # 2. 复制电影（3000 B，独立 inode -> 物理释放 6000 B）
    dl_cp = tmp_path / "downloads" / "DemoCopy"
    m_cp = tmp_path / "media" / "DemoCopy (2026)"
    dl_cp.mkdir(parents=True)
    m_cp.mkdir(parents=True)
    src_cp = dl_cp / "DemoCopy.mkv"
    dest_cp = m_cp / "DemoCopy.mkv"
    src_cp.write_bytes(b"C" * 3000)
    dest_cp.write_bytes(b"C" * 3000)
    st_cp = os.lstat(src_cp)
    insert_transfer_row(
        src=str(src_cp), dest=str(dest_cp), dest_storage="local", mode="copy", title="DemoCopy", year="2026",
        media_source="themoviedb", media_id="604", date=old_date,
        src_fileitem={"size": st_cp.st_size, "fileid": f"{st_cp.st_dev}:{st_cp.st_ino}"},
        downloader="QB1", download_hash="cp_hash",
    )

    # 3. 体积不等（更小、更大）与多 Part 本地电影 -> 均跳过
    m_small = tmp_path / "media" / "Smaller (2026)" / "Smaller.mkv"
    m_larger = tmp_path / "media" / "Larger (2026)" / "Larger.mkv"
    m_multi = tmp_path / "media" / "SplitCD (2026)" / "SplitCD.cd1.mkv"
    for p in (m_small, m_larger, m_multi):
        p.parent.mkdir(parents=True)
        p.write_bytes(b"X" * 4096)

    deleted_media_ids: set[tuple[str, int]] = set()
    skip_hook_headers: list[str] = []
    strm_check_sizes = {16: 4096, 26: 3000, 36: 3999, 46: 4097}

    def _movie_dup_list() -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        if ("11", 7) not in deleted_media_ids:
            items.append(
                _dup_item(
                    section_id=5, rating_key=11, title="DemoHL", year=2026, guids=["tmdb://603"],
                    local_parts=[{"media_id": 7, "part_id": 7, "file": str(dest_hl), "size": 4096}],
                    strm_parts=[{"media_id": 16, "part_id": 16}],
                )
            )
        if ("12", 17) not in deleted_media_ids:
            items.append(
                _dup_item(
                    section_id=5, rating_key=12, title="DemoCopy", year=2026, guids=["tmdb://604"],
                    local_parts=[{"media_id": 17, "part_id": 17, "file": str(dest_cp), "size": 3000}],
                    strm_parts=[{"media_id": 26, "part_id": 26}],
                )
            )
        items.extend([
            _dup_item(
                section_id=5, rating_key=13, title="Smaller", year=2026, guids=["tmdb://605"],
                local_parts=[{"media_id": 27, "part_id": 27, "file": str(m_small), "size": 4096}],
                strm_parts=[{"media_id": 36, "part_id": 36}],
            ),
            _dup_item(
                section_id=5, rating_key=14, title="Larger", year=2026, guids=["tmdb://606"],
                local_parts=[{"media_id": 37, "part_id": 37, "file": str(m_larger), "size": 4096}],
                strm_parts=[{"media_id": 46, "part_id": 46}],
            ),
            # 异常本地路径（虚拟库 / .strm 后缀）不得进入候选
            _dup_item(
                section_id=5, rating_key=15, title="SplitCD", year=2026, guids=["tmdb://607"],
                local_parts=[
                    {"media_id": 47, "part_id": 47, "file": "/cirvel/vlib/5/SplitCD.mkv", "size": 4096},
                    {"media_id": 48, "part_id": 48, "file": "/library/cloud/SplitCD/SplitCD.strm", "size": 84},
                ],
                strm_parts=[{"media_id": 56, "part_id": 56}],
            ),
        ])
        return items

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "movie":
            return 200, _dup_page("movie", _movie_dup_list())
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": strm_check_sizes[body["strm_part_id"]]}
        if method == "DELETE" and path.startswith("/library/metadata/"):
            skip_hook_headers.append(headers.get("X-Cirvel-Skip-Hook", ""))
            segs = path.strip("/").split("/")
            rk, mid = segs[2], int(segs[4])
            deleted_media_ids.add((rk, mid))
            if rk == "11":
                dest_hl.unlink(missing_ok=True)
                dest_srt.unlink(missing_ok=True)
            elif rk == "12":
                dest_cp.unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[
            {"hash": "hl_hash", "name": "DemoHL", "size": 4099, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_hl), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "cp_hash", "name": "DemoCopy", "size": 3000, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_cp), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "hl_hash": [{"id": 0, "name": "DemoHL/DemoHL.mkv", "size": 4096, "priority": 1}, {"id": 1, "name": "DemoHL/DemoHL.chs.srt", "size": 3, "priority": 1}],
            "cp_hash": [{"id": 0, "name": "DemoCopy/DemoCopy.mkv", "size": 3000, "priority": 1}],
        },
    )
    srv = PlexServerStatus(
        name="MainPlex", host="http://plex:32400", server_id="s1",
        libraries=[PlexLibraryInfo(id="5", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/library/cloud"])],
        libraries_synced_at=1.0,
    )
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    rel, _, store, _, adapter, sent_msgs, _ = _make_release_stack(
        handler=handler,
        dl_entries={"QB1": ("qbittorrent", qb, True)},
        srv_list=[srv],
        endpoints={"MainPlex": ep},
        media_roots=(str(tmp_path / "media"),),
        download_roots=(str(tmp_path / "downloads"),),
        clock=clock,
        delete_notify=True,
    )
    rel.configure(enabled=True, min_seeding_days=7, include_unseeded=True)
    rel.build_preview_snapshot(7, include_unseeded=True)
    prev = rel.get_preview(min_seeding_days=7, include_unseeded=True)
    assert prev.state == "ready" and prev.include_unseeded is True
    by_title = {g.title: g for g in prev.groups}
    assert "SplitCD" not in by_title, "多 Part 本地 Media 不得进入候选"
    assert by_title["DemoHL"].estimated_freed_bytes == 4096
    assert by_title["DemoCopy"].estimated_freed_bytes == 6000
    assert by_title["DemoHL"].unit_keys == ["movie:themoviedb:603"]

    rel.confirm_release(min_seeding_days=7, include_unseeded=True)
    rel.run_cycle(trigger="manual")

    assert skip_hook_headers == ["1", "1"]
    assert not any(c["method"] == "GET" and c["path"].startswith("/library/metadata/") for c in adapter.calls)
    assert not any(c["path"] == "/library/all" and "duplicate" in c["query"] for c in adapter.calls)
    assert not dest_hl.exists() and not src_hl.exists()
    assert not dest_cp.exists() and not src_cp.exists()
    assert m_small.exists() and m_larger.exists() and m_multi.exists()
    assert set(qb.removed_hashes) == {("hl_hash", False), ("cp_hash", False)}
    assert fetch_transfer_by_id(hid_hl) is None
    assert fetch_transfer_by_id(hid_srt) is None
    assert fetch_transfer_by_id(hid_cloud) is not None
    acts = {a.title: a for a in store.list_recent()}
    assert acts["DemoHL"].freed_bytes == 4099  # 4096 video + 3 srt (hardlink 不双计)
    assert acts["DemoCopy"].freed_bytes == 6000  # 3000 media + 3000 src
    # 每轮释放按服务器合并发送一条汇总通知，不按组刷屏
    assert len(sent_msgs) == 1 and sent_msgs[0]["notice_type"] == "media_deleted"
    assert "2 部" in sent_msgs[0]["title"]
    assert "DemoHL" in sent_msgs[0]["rich_content"].plain_text()
    assert "DemoCopy" in sent_msgs[0]["rich_content"].plain_text()


def test_split_library_movie_and_tv_common_seasons_and_empty_verify_after_destroy(tmp_path: Path) -> None:
    """分库电影与剧集（含 /library/metadata/<id>(/children) 与共同季集）：按编号点查、删后销毁空返回视为已摘除。"""
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    dl_m = tmp_path / "downloads" / "SplitMovie"
    loc_m = tmp_path / "local_movies" / "SplitMovie (2024)"
    dl_tv = tmp_path / "downloads" / "SplitShow"
    loc_tv = tmp_path / "local_tv" / "SplitShow" / "Season 01"
    for d in (dl_m, loc_m, dl_tv, loc_tv):
        d.mkdir(parents=True)
    src_m, dst_m = dl_m / "SplitMovie.mkv", loc_m / "SplitMovie.mkv"
    src_e2, dst_e2 = dl_tv / "S01E02.mkv", loc_tv / "S01E02.mkv"
    src_m.write_bytes(b"M" * 4096)
    os.link(src_m, dst_m)
    src_e2.write_bytes(b"E" * 2048)
    os.link(src_e2, dst_e2)

    st_m, st_e2 = os.lstat(src_m), os.lstat(src_e2)
    insert_transfer_row(
        src=str(src_m), dest=str(dst_m), dest_storage="local", title="SplitMovie", year="2024",
        media_source="themoviedb", media_id="7001", date=old_date,
        src_fileitem={"size": st_m.st_size, "fileid": f"{st_m.st_dev}:{st_m.st_ino}"},
        downloader="QB1", download_hash="sm_h1",
    )
    insert_transfer_row(
        src=str(src_e2), dest=str(dst_e2), dest_storage="local", type="电视剧", title="SplitShow", year="2024",
        media_source="themoviedb", media_id="7002", seasons="S01", episodes="E02", date=old_date,
        src_fileitem={"size": st_e2.st_size, "fileid": f"{st_e2.st_dev}:{st_e2.st_ino}"},
        downloader="QB1", download_hash="stv_h2",
    )

    # 同一服务器 MP 同步的双库 MediaServerItem（含 /library/metadata/<id> 与 /children）
    insert_mediaserver_row(server="MainPlex", library="1", item_id="/library/metadata/101", item_type="电影", title="SplitMovie", year="2024", media_source="themoviedb", media_id="7001")
    insert_mediaserver_row(server="MainPlex", library="2", item_id="/library/metadata/201", item_type="电影", title="SplitMovie", year="2024", media_source="themoviedb", media_id="7001")
    insert_mediaserver_row(server="MainPlex", library="3", item_id="/library/metadata/300/children", item_type="电视剧", title="SplitShow", year="2024", media_source="themoviedb", media_id="7002", seasoninfo={"1": [1, 2], "2": [1]})
    insert_mediaserver_row(server="MainPlex", library="4", item_id="400", item_type="电视剧", title="SplitShow", year="2024", media_source="themoviedb", media_id="7002", seasoninfo={"1": [2, 3], "3": [1]})

    destroyed_rks: set[str] = set()
    queried_seasons: list[str] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/duplicates":
            return 200, _dup_page(str(query.get("media_type") or "movie"), [])
        if path == "/library/all" and query.get("id"):
            ids = set(str(query["id"]).split(","))
            if query.get("type") == "1":
                meta = []
                if "101" in ids and "101" not in destroyed_rks:
                    meta.append({"ratingKey": "101", "librarySectionID": 1, "title": "SplitMovie", "year": 2024, "Guid": [{"id": "tmdb://7001"}], "Media": [{"id": 11, "Part": [{"id": 111, "size": 4096, "file": str(dst_m)}]}]})
                if "201" in ids:
                    meta.append({"ratingKey": "201", "librarySectionID": 2, "title": "SplitMovie", "year": 2024, "Guid": [{"id": "tmdb://7001"}], "Media": [{"id": 21, "Part": [{"id": 211, "size": 84, "file": "/strm_movies/SplitMovie.strm"}]}]})
                return 200, {"MediaContainer": {"totalSize": len(meta), "Metadata": meta}}
            if query.get("type") == "2":
                meta = []
                if "300" in ids:
                    meta.append({"ratingKey": "300", "type": "show", "librarySectionID": 3, "title": "SplitShow", "year": 2024, "Guid": [{"id": "tmdb://7002"}]})
                if "400" in ids:
                    meta.append({"ratingKey": "400", "type": "show", "librarySectionID": 4, "title": "SplitShow", "year": 2024, "Guid": [{"id": "tmdb://7002"}]})
                return 200, {"MediaContainer": {"totalSize": len(meta), "Metadata": meta}}
        if path == "/library/sections/1/all" and query.get("id"):
            if "101" in query["id"].split(",") and "101" not in destroyed_rks:
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "101", "title": "SplitMovie", "year": 2024, "Guid": [{"id": "tmdb://7001"}], "Media": [{"id": 11, "Part": [{"id": 111, "size": 4096, "file": str(dst_m)}]}]}]}}
            return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}
        if path == "/library/sections/2/all" and query.get("id") and "201" in query["id"].split(","):
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "201", "title": "SplitMovie", "year": 2024, "Guid": [{"id": "tmdb://7001"}], "Media": [{"id": 21, "Part": [{"id": 211, "size": 84, "file": "/strm_movies/SplitMovie.strm"}]}]}]}}
        if path == "/library/sections/3/all":
            if query.get("show.id") == "300":
                queried_seasons.append(str(query.get("season.index")))
                return 200, {"MediaContainer": {"totalSize": 2, "Metadata": [
                    {"ratingKey": "301", "grandparentRatingKey": "300", "grandparentTitle": "SplitShow", "title": "Ep1", "parentIndex": 1, "index": 1, "Media": [{"id": 31, "Part": [{"id": 311, "size": 2048, "file": str(loc_tv / "S01E01.mkv")}]}]},
                    {"ratingKey": "302", "grandparentRatingKey": "300", "grandparentTitle": "SplitShow", "title": "Ep2", "parentIndex": 1, "index": 2, "Media": [{"id": 32, "Part": [{"id": 312, "size": 2048, "file": str(dst_e2)}]}]},
                ]}}
            if query.get("id") and "302" in query["id"].split(",") and "302" not in destroyed_rks:
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "302", "grandparentRatingKey": "300", "parentIndex": 1, "index": 2, "Media": [{"id": 32, "Part": [{"id": 312, "size": 2048, "file": str(dst_e2)}]}]}]}}
            return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}
        if path == "/library/sections/4/all":
            if query.get("show.id") == "400":
                queried_seasons.append(str(query.get("season.index")))
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [
                    {"ratingKey": "402", "grandparentRatingKey": "400", "grandparentTitle": "SplitShow", "title": "Ep2", "parentIndex": 1, "index": 2, "Media": [{"id": 42, "Part": [{"id": 412, "size": 90, "file": "/strm_tv/SplitShow/S01E02.strm"}]}]},
                ]}}
            if query.get("id") and "402" in query["id"].split(","):
                return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "402", "grandparentRatingKey": "400", "parentIndex": 1, "index": 2, "Media": [{"id": 42, "Part": [{"id": 412, "size": 90, "file": "/strm_tv/SplitShow/S01E02.strm"}]}]}]}}
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 4096 if body["strm_part_id"] == 211 else 2048}
        if method == "DELETE" and path.startswith("/library/metadata/"):
            rk = path.strip("/").split("/")[2]
            destroyed_rks.add(rk)
            if rk == "101":
                dst_m.unlink(missing_ok=True)
            elif rk == "302":
                dst_e2.unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[
            {"hash": "sm_h1", "name": "SplitMovie", "size": 4096, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_m), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "stv_h2", "name": "SplitShow.E02", "size": 2048, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_tv), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "sm_h1": [{"id": 0, "name": "SplitMovie/SplitMovie.mkv", "size": 4096, "priority": 1}],
            "stv_h2": [{"id": 0, "name": "SplitShow/S01E02.mkv", "size": 2048, "priority": 1}],
        },
    )
    srv = PlexServerStatus(
        name="MainPlex", host="http://plex:32400", server_id="s1",
        libraries=[
            PlexLibraryInfo(id="1", title="LocalMovies", type="movie", locations=[str(tmp_path / "local_movies")]),
            PlexLibraryInfo(id="2", title="StrmMovies", type="movie", locations=["/strm_movies"]),
            PlexLibraryInfo(id="3", title="LocalTV", type="show", locations=[str(tmp_path / "local_tv")]),
            PlexLibraryInfo(id="4", title="StrmTV", type="show", locations=["/strm_tv"]),
        ],
        libraries_synced_at=1.0,
    )
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    rel, _, _, _, adapter, _, _ = _make_release_stack(
        handler=handler,
        dl_entries={"QB1": ("qbittorrent", qb, True)},
        srv_list=[srv],
        endpoints={"MainPlex": ep},
        media_roots=(str(tmp_path / "local_movies"), str(tmp_path / "local_tv")),
        download_roots=(str(tmp_path / "downloads"),),
        clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7, include_unseeded=False)
    rel.confirm_release(min_seeding_days=7, include_unseeded=False)
    rel.run_cycle(trigger="manual")

    assert set(queried_seasons) == {"1"}, f"仅可查询两库共同季，实际查询季：{queried_seasons}"
    assert any(c["path"] == "/library/all" and c["query"].get("type") == "1" and c["query"].get("id") for c in adapter.calls)
    assert any(c["path"] == "/library/all" and c["query"].get("type") == "2" and c["query"].get("id") for c in adapter.calls)
    assert not any(c["method"] == "GET" and c["path"].startswith("/library/metadata/") for c in adapter.calls)
    assert not dst_m.exists() and not src_m.exists()
    assert not dst_e2.exists() and not src_e2.exists()
    assert set(qb.removed_hashes) == {("sm_h1", False), ("stv_h2", False)}


def test_split_library_vlib_overwrite_source_vlib_and_live_guid_guards(tmp_path: Path) -> None:
    """
    分库与虚拟库/现役外部编号回归（对应碳审 #4、#5）：
    1. 规则虚拟库 8801 覆写两库 MediaServerItem.library、来源虚拟库 8802 共存，且 Plex/MP 挂载前缀不同：
       不访问虚拟库与外部源、不按库循环猜测，经 /library/all(type=1/2) 定位真实物理库并解析跨挂载本地文件；
    2. 同物理库双条目不扩大为分库配对；无共同现役电影或剧级外部编号（空编号/异源/重匹配）绝不猜且不拉分集；
    3. 剧集无重叠季集时不请求分集；同剧同季集下同源单集外部编号冲突（如 DVD vs 播出序）绝不配对。
    """
    clock = FakeClock(1766700000.0)
    mp_movies = tmp_path / "mp_local_movies"
    mp_tv = tmp_path / "mp_local_tv"
    m_ok = mp_movies / "VlibMovie (2024)" / "VlibMovie.mkv"
    m_same_sec = mp_movies / "SameSec (2024)" / "SameSec.mkv"
    m_unmatched = mp_movies / "Unmatched (2024)" / "Unmatched.mkv"
    m_disjoint = mp_movies / "Disjoint (2024)" / "Disjoint.mkv"
    tv_e2 = mp_tv / "VlibShow" / "Season 01" / "S01E02.mkv"
    tv_e5_conflict = mp_tv / "VlibShow" / "Season 01" / "S01E05.mkv"
    tv_e6_mixed_conflict = mp_tv / "VlibShow" / "Season 01" / "S01E06.mkv"
    for p in (m_ok, m_same_sec, m_unmatched, m_disjoint, tv_e2, tv_e5_conflict, tv_e6_mixed_conflict):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"V" * 4096)

    # 1. 电影：8801 覆写两库；同物理库双条目；取消匹配；异源无共同编号
    insert_mediaserver_row(server="MainPlex", library="8801", item_id="/library/metadata/101", item_type="电影", title="VlibMovie", media_source="themoviedb", media_id="7101")
    insert_mediaserver_row(server="MainPlex", library="8801", item_id="/library/metadata/201", item_type="电影", title="VlibMovie", media_source="themoviedb", media_id="7101")
    insert_mediaserver_row(server="MainPlex", library="8801", item_id="102", item_type="电影", title="SameSec", media_source="themoviedb", media_id="7102")
    insert_mediaserver_row(server="MainPlex", library="8801", item_id="103", item_type="电影", title="SameSec", media_source="themoviedb", media_id="7102")
    insert_mediaserver_row(server="MainPlex", library="1", item_id="104", item_type="电影", title="Unmatched", media_source="themoviedb", media_id="7104")
    insert_mediaserver_row(server="MainPlex", library="2", item_id="204", item_type="电影", title="Unmatched", media_source="themoviedb", media_id="7104")
    insert_mediaserver_row(server="MainPlex", library="1", item_id="105", item_type="电影", title="Disjoint", media_source="themoviedb", media_id="7105")
    insert_mediaserver_row(server="MainPlex", library="2", item_id="205", item_type="电影", title="Disjoint", media_source="themoviedb", media_id="7105")

    # 2. 剧集：8801 覆写（含正常 E02 + 单集冲突 E05/E06）；异源无共同剧编号；无重叠季集
    insert_mediaserver_row(server="MainPlex", library="8801", item_id="/library/metadata/300/children", item_type="电视剧", title="VlibShow", media_source="themoviedb", media_id="7200", seasoninfo={"1": [2, 5, 6]})
    insert_mediaserver_row(server="MainPlex", library="8801", item_id="400", item_type="电视剧", title="VlibShow", media_source="themoviedb", media_id="7200", seasoninfo={"1": [2, 5, 6]})
    insert_mediaserver_row(server="MainPlex", library="3", item_id="310", item_type="电视剧", title="DisjointShow", media_source="themoviedb", media_id="7210", seasoninfo={"1": [1]})
    insert_mediaserver_row(server="MainPlex", library="4", item_id="410", item_type="电视剧", title="DisjointShow", media_source="themoviedb", media_id="7210", seasoninfo={"1": [1]})
    insert_mediaserver_row(server="MainPlex", library="3", item_id="320", item_type="电视剧", title="NoOverlapShow", media_source="themoviedb", media_id="7220", seasoninfo={"1": [1]})
    insert_mediaserver_row(server="MainPlex", library="4", item_id="420", item_type="电视剧", title="NoOverlapShow", media_source="themoviedb", media_id="7220", seasoninfo={"2": [1]})

    movie_catalog = {
        "101": {"ratingKey": "101", "librarySectionID": 1, "title": "VlibMovie", "year": 2024, "Guid": [{"id": "tmdb://7101"}], "Media": [{"id": 11, "Part": [{"id": 111, "size": 4096, "file": "/plex/local_movies/VlibMovie (2024)/VlibMovie.mkv"}]}]},
        "201": {"ratingKey": "201", "librarySectionID": 2, "title": "VlibMovie", "year": 2024, "Guid": [{"id": "tmdb://7101"}], "Media": [{"id": 21, "Part": [{"id": 211, "size": 84, "file": "/strm_movies/VlibMovie.strm"}]}]},
        "102": {"ratingKey": "102", "librarySectionID": 1, "title": "SameSec", "year": 2024, "Guid": [{"id": "tmdb://7102"}], "Media": [{"id": 12, "Part": [{"id": 112, "size": 4096, "file": "/plex/local_movies/SameSec (2024)/SameSec.mkv"}]}]},
        "103": {"ratingKey": "103", "librarySectionID": 1, "title": "SameSec", "year": 2024, "Guid": [{"id": "tmdb://7102"}], "Media": [{"id": 13, "Part": [{"id": 113, "size": 84, "file": "/plex/local_movies/SameSec (2024)/SameSec.strm"}]}]},
        "104": {"ratingKey": "104", "librarySectionID": 1, "title": "Unmatched", "year": 2024, "Guid": [], "Media": [{"id": 14, "Part": [{"id": 114, "size": 4096, "file": "/plex/local_movies/Unmatched (2024)/Unmatched.mkv"}]}]},
        "204": {"ratingKey": "204", "librarySectionID": 2, "title": "Unmatched", "year": 2024, "Guid": [{"id": "tmdb://7104"}], "Media": [{"id": 24, "Part": [{"id": 214, "size": 84, "file": "/strm_movies/Unmatched.strm"}]}]},
        "105": {"ratingKey": "105", "librarySectionID": 1, "title": "Disjoint", "year": 2024, "Guid": [{"id": "imdb://tt7105"}], "Media": [{"id": 15, "Part": [{"id": 115, "size": 4096, "file": "/plex/local_movies/Disjoint (2024)/Disjoint.mkv"}]}]},
        "205": {"ratingKey": "205", "librarySectionID": 2, "title": "Disjoint", "year": 2024, "Guid": [{"id": "tmdb://7105"}], "Media": [{"id": 25, "Part": [{"id": 215, "size": 84, "file": "/strm_movies/Disjoint.strm"}]}]},
    }
    show_catalog = {
        "300": {"ratingKey": "300", "type": "show", "librarySectionID": 3, "title": "VlibShow", "year": 2024, "Guid": [{"id": "tmdb://7200"}]},
        "400": {"ratingKey": "400", "type": "show", "librarySectionID": 4, "title": "VlibShow", "year": 2024, "Guid": [{"id": "tmdb://7200"}]},
        "310": {"ratingKey": "310", "type": "show", "librarySectionID": 3, "title": "DisjointShow", "year": 2024, "Guid": [{"id": "tmdb://7210"}]},
        "410": {"ratingKey": "410", "type": "show", "librarySectionID": 4, "title": "DisjointShow", "year": 2024, "Guid": [{"id": "imdb://tt7210"}]},
        "320": {"ratingKey": "320", "type": "show", "librarySectionID": 3, "title": "NoOverlapShow", "year": 2024, "Guid": [{"id": "tmdb://7220"}]},
        "420": {"ratingKey": "420", "type": "show", "librarySectionID": 4, "title": "NoOverlapShow", "year": 2024, "Guid": [{"id": "tmdb://7220"}]},
    }
    ep_queried_shows: list[tuple[str, str]] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        assert "/library/sections/8801" not in path and "/library/sections/8802" not in path, f"禁止访问虚拟库：{path}"
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "mid-vlib"}}
        if path == "/library/sections":
            return 200, {
                "MediaContainer": {
                    "Directory": [
                        {"key": "1", "title": "LocalMovies", "type": "movie", "Location": [{"path": "/plex/local_movies"}]},
                        {"key": "2", "title": "StrmMovies", "type": "movie", "Location": [{"path": "/strm_movies"}]},
                        {"key": "3", "title": "LocalTV", "type": "show", "Location": [{"path": "/plex/local_tv"}]},
                        {"key": "4", "title": "StrmTV", "type": "show", "Location": [{"path": "/strm_tv"}]},
                        {"key": "8801", "title": "RuleVlib", "type": "movie", "Location": [{"path": "/cirvel/vlib/8801"}]},
                        {"key": "8802", "title": "SourceVlib", "type": "show", "Location": [{"path": "/cirvel/vlib/8802"}]},
                    ]
                }
            }
        if path == "/cirvel/api/v1/strm/duplicates":
            return 200, _dup_page(str(query.get("media_type") or "movie"), [])
        if path == "/library/all" and query.get("id"):
            ids = str(query["id"]).split(",")
            if query.get("type") == "1":
                meta = [movie_catalog[k] for k in ids if k in movie_catalog]
                return 200, {"MediaContainer": {"totalSize": len(meta), "Metadata": meta}}
            if query.get("type") == "2":
                meta = [show_catalog[k] for k in ids if k in show_catalog]
                return 200, {"MediaContainer": {"totalSize": len(meta), "Metadata": meta}}
        if path == "/library/sections/3/all" and query.get("show.id"):
            ep_queried_shows.append(("3", str(query["show.id"])))
            return 200, {
                "MediaContainer": {
                    "totalSize": 3,
                    "Metadata": [
                        {"ratingKey": "302", "grandparentRatingKey": "300", "grandparentTitle": "VlibShow", "title": "Ep2", "parentIndex": 1, "index": 2, "Guid": [{"id": "tvdb://10002"}], "Media": [{"id": 32, "Part": [{"id": 312, "size": 4096, "file": "/plex/local_tv/VlibShow/Season 01/S01E02.mkv"}]}]},
                        {"ratingKey": "305", "grandparentRatingKey": "300", "grandparentTitle": "VlibShow", "title": "Ep5", "parentIndex": 1, "index": 5, "Guid": [{"id": "tvdb://10005"}], "Media": [{"id": 35, "Part": [{"id": 315, "size": 4096, "file": "/plex/local_tv/VlibShow/Season 01/S01E05.mkv"}]}]},
                        {"ratingKey": "306", "grandparentRatingKey": "300", "grandparentTitle": "VlibShow", "title": "Ep6", "parentIndex": 1, "index": 6, "Guid": [{"id": "tmdb://60006"}, {"id": "tvdb://10006"}], "Media": [{"id": 36, "Part": [{"id": 316, "size": 4096, "file": "/plex/local_tv/VlibShow/Season 01/S01E06.mkv"}]}]},
                    ],
                }
            }
        if path == "/library/sections/4/all" and query.get("show.id"):
            ep_queried_shows.append(("4", str(query["show.id"])))
            return 200, {
                "MediaContainer": {
                    "totalSize": 3,
                    "Metadata": [
                        {"ratingKey": "402", "grandparentRatingKey": "400", "grandparentTitle": "VlibShow", "title": "Ep2", "parentIndex": 1, "index": 2, "Guid": [{"id": "tvdb://10002"}], "Media": [{"id": 42, "Part": [{"id": 412, "size": 90, "file": "/strm_tv/VlibShow/S01E02.strm"}]}]},
                        {"ratingKey": "405", "grandparentRatingKey": "400", "grandparentTitle": "VlibShow", "title": "Ep5", "parentIndex": 1, "index": 5, "Guid": [{"id": "tvdb://10006"}], "Media": [{"id": 45, "Part": [{"id": 415, "size": 90, "file": "/strm_tv/VlibShow/S01E05.strm"}]}]},
                        {"ratingKey": "406", "grandparentRatingKey": "400", "grandparentTitle": "VlibShow", "title": "Ep6", "parentIndex": 1, "index": 6, "Guid": [{"id": "tmdb://60006"}, {"id": "tvdb://10007"}], "Media": [{"id": 46, "Part": [{"id": 416, "size": 90, "file": "/strm_tv/VlibShow/S01E06.strm"}]}]},
                    ],
                }
            }
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK"})
    ms_helper = SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {})
    api, adapter = make_test_plex_api(
        handler,
        include_headers=True,
        ms_helper_factory=lambda: ms_helper,
        ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None),
    )
    ok, discovered_srvs, discovered_eps = api.discover_servers(force_http=True)
    assert ok is True and {lib.id for lib in discovered_srvs[0].libraries} == {"1", "2", "3", "4"}

    rel, _, _, _, adapter2, _, _ = _make_release_stack(
        handler=handler,
        dl_entries={},
        srv_list=discovered_srvs,
        endpoints=discovered_eps,
        media_roots=(str(mp_movies), str(mp_tv)),
        download_roots=(str(tmp_path / "downloads"),),
        clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=0, include_unseeded=True)
    rel.build_preview_snapshot(0, include_unseeded=True)
    preview = rel.get_preview(min_seeding_days=0, include_unseeded=True)

    # 仅 VlibMovie 与 VlibShow S01E02 通过：跨挂载解析成功、同库/空编号/异源/单集冲突全部被拦截
    assert preview.state == "ready"
    assert sorted(f for g in preview.groups for f in g.files) == sorted([str(m_ok), str(tv_e2)])
    assert ep_queried_shows == [("3", "300"), ("4", "400")]
    assert not any(c["path"].startswith("/library/sections/1/all") or c["path"].startswith("/library/sections/2/all") for c in adapter2.calls)
    assert not any("/library/sections/8801" in c["path"] or "/library/sections/8802" in c["path"] for c in adapter2.calls)
    assert not any(c["method"] == "GET" and c["path"].startswith("/library/metadata/") for c in adapter2.calls)

    # 单物理库 + 来源虚拟库（8802 已排除）：不进入分库点查、零外部源请求
    one_real_srv = PlexServerStatus(
        name="MainPlex",
        host="http://plex:32400",
        server_id="mid-vlib",
        libraries=[PlexLibraryInfo(id="1", title="LocalMovies", type="movie", locations=["/plex/local_movies"])],
        libraries_synced_at=1.0,
    )
    rel_single, _, _, _, adapter_single, _, _ = _make_release_stack(
        handler=handler,
        dl_entries={},
        srv_list=[one_real_srv],
        endpoints=discovered_eps,
        media_roots=(str(mp_movies),),
        download_roots=(str(tmp_path / "downloads"),),
        clock=clock,
    )
    rel_single.configure(enabled=True, min_seeding_days=0, include_unseeded=True)
    rel_single.build_preview_snapshot(0, include_unseeded=True)
    preview_single = rel_single.get_preview(min_seeding_days=0, include_unseeded=True)
    assert preview_single.state == "ready" and preview_single.groups == []
    assert not any(c["path"] == "/library/all" and c["query"].get("id") for c in adapter_single.calls)


def test_kept_keys_survive_history_clear_season_pack_split_hardlink_no_history_and_crash_recovery(
    tmp_path: Path,
) -> None:
    """
    核心守门回归：
    1. 影片与单集在有整理历史时标记保留 -> 清空整理历史后再跑（含无种）仍保持原键不被删除；
    2. 整季包通过预览返回的 unit_keys（无单键 unit_key）标记保留 -> 种子消失且开启 include_unseeded 拆组后，
       全季每一集均受保护不被误删；
    3. 未保留的硬链接影片在整理历史完全清空后，仍凭 (dev, ino) 认领跨下载器种子并干净释放；
    4. 删前落盘的 release_cleanup 任务崩溃恢复：未删成则放弃清源，已删成且 STRM 保留则补清源不碰媒体文件。
    """
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    # A. 保留电影 + 保留单集
    kept_m = tmp_path / "media" / "KeepMovie (2020)" / "KeepMovie.mkv"
    kept_e = tmp_path / "media" / "KeepShow" / "Season 01" / "KeepShow.S01E01.mkv"
    kept_m.parent.mkdir(parents=True)
    kept_e.parent.mkdir(parents=True)
    kept_m.write_bytes(b"K" * 4096)
    kept_e.write_bytes(b"E" * 2048)
    insert_transfer_row(
        src=str(tmp_path / "downloads" / "km.mkv"), dest=str(kept_m), dest_storage="local",
        title="KeepMovie", year="2020", media_source="imdb", media_id="tt9999999", date=old_date,
    )
    insert_transfer_row(
        src=str(tmp_path / "downloads" / "ke.mkv"), dest=str(kept_e), dest_storage="local",
        type="电视剧", title="KeepShow", year="2020", media_source="imdb", media_id="tt8888888",
        seasons="S01", episodes="E01-E02", date=old_date,
    )
    insert_mediaserver_row(server="MainPlex", library="2", item_id="/library/metadata/800/children", item_type="电视剧", title="KeepShow", year="2020", media_source="themoviedb", media_id="88001", seasoninfo={"1": [1]})

    # B. 整季包（2 集共享种子 pack_keep）
    dl_pk = tmp_path / "downloads" / "KeepPack"
    m_pk = tmp_path / "media" / "PackKeepShow" / "Season 01"
    dl_pk.mkdir(parents=True)
    m_pk.mkdir(parents=True)
    pk_s1, pk_s2 = dl_pk / "S01E01.mkv", dl_pk / "S01E02.mkv"
    pk_d1, pk_d2 = m_pk / "S01E01.mkv", m_pk / "S01E02.mkv"
    for s, d in ((pk_s1, pk_d1), (pk_s2, pk_d2)):
        s.write_bytes(b"P" * 2048)
        os.link(s, d)
    insert_mediaserver_row(server="MainPlex", library="2", item_id="/library/metadata/810/children", item_type="电视剧", title="PackKeepShow", year="2022", media_source="themoviedb", media_id="88010", seasoninfo={"1": [1, 2]})

    # C. 无历史硬链接电影（跨 QB1 + QB2 硬链接）
    dl_q1 = tmp_path / "downloads" / "q1" / "NoHist"
    dl_q2 = tmp_path / "downloads" / "q2" / "NoHist"
    m_nh = tmp_path / "media" / "NoHist (2023)"
    for d in (dl_q1, dl_q2, m_nh):
        d.mkdir(parents=True)
    nh_s1 = dl_q1 / "NoHist.mkv"
    nh_s1.write_bytes(b"N" * 4096)
    nh_s2 = dl_q2 / "NoHist.mkv"
    os.link(nh_s1, nh_s2)
    nh_d = m_nh / "NoHist.mkv"
    os.link(nh_s1, nh_d)

    deleted_rks: set[str] = set()

    def _movies_dups() -> list[dict[str, Any]]:
        out = [
            _dup_item(
                section_id=1, rating_key=10, title="KeepMovie", year=2020, guids=["tmdb://88000"],
                local_parts=[{"media_id": 11, "part_id": 111, "file": str(kept_m), "size": 4096}],
                strm_parts=[{"media_id": 12, "part_id": 112}],
            )
        ]
        if "20" not in deleted_rks:
            out.append(
                _dup_item(
                    section_id=1, rating_key=20, title="NoHist", year=2023, guids=["tmdb://88020"],
                    local_parts=[{"media_id": 21, "part_id": 211, "file": str(nh_d), "size": 4096}],
                    strm_parts=[{"media_id": 22, "part_id": 222}],
                )
            )
        return out

    def _eps_dups() -> list[dict[str, Any]]:
        return [
            _dup_item(
                section_id=2, rating_key=801, title="Ep1", show_title="KeepShow", season=1, episode=1,
                grandparent_rating_key=800, guids=["tmdb://98001"], show_guids=["tmdb://88001"],
                local_parts=[{"media_id": 81, "part_id": 811, "file": str(kept_e), "size": 2048}],
                strm_parts=[{"media_id": 82, "part_id": 812}],
            ),
            _dup_item(
                section_id=2, rating_key=811, title="Ep1", show_title="PackKeepShow", season=1, episode=1,
                grandparent_rating_key=810, guids=["tmdb://98101"], show_guids=["tmdb://88010"],
                local_parts=[{"media_id": 91, "part_id": 911, "file": str(pk_d1), "size": 2048}],
                strm_parts=[{"media_id": 92, "part_id": 912}],
            ),
            _dup_item(
                section_id=2, rating_key=812, title="Ep2", show_title="PackKeepShow", season=1, episode=2,
                grandparent_rating_key=810, guids=["tmdb://98102"], show_guids=["tmdb://88010"],
                local_parts=[{"media_id": 93, "part_id": 913, "file": str(pk_d2), "size": 2048}],
                strm_parts=[{"media_id": 94, "part_id": 914}],
            ),
        ]

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/duplicates":
            mt = str(query.get("media_type") or "movie")
            return 200, _dup_page(mt, _movies_dups() if mt == "movie" else _eps_dups())
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 4096 if body["local_part_id"] in {111, 211} else 2048}
        if method == "DELETE" and path.startswith("/library/metadata/"):
            rk = path.strip("/").split("/")[2]
            deleted_rks.add(rk)
            if rk == "20":
                nh_d.unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb1 = FakeDownloaderClient(
        torrents=[
            {"hash": "pk_h", "name": "KeepPack", "size": 4096, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_pk), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "nh_h1", "name": "NoHist", "size": 4096, "save_path": str(tmp_path / "downloads" / "q1"), "content_path": str(dl_q1), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "pk_h": [{"id": 0, "name": "KeepPack/S01E01.mkv", "size": 2048, "priority": 1}, {"id": 1, "name": "KeepPack/S01E02.mkv", "size": 2048, "priority": 1}],
            "nh_h1": [{"id": 0, "name": "NoHist/NoHist.mkv", "size": 4096, "priority": 1}],
        },
    )
    qb2 = FakeDownloaderClient(
        torrents=[{"hash": "nh_h2", "name": "NoHist.XS", "size": 4096, "save_path": str(tmp_path / "downloads" / "q2"), "content_path": str(dl_q2), "completion_on": int(clock.now - 9 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"nh_h2": [{"id": 0, "name": "NoHist/NoHist.mkv", "size": 4096, "priority": 1}]},
    )
    srv = PlexServerStatus(
        name="MainPlex", host="http://plex:32400", server_id="s1",
        libraries=[
            PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"]),
            PlexLibraryInfo(id="2", title="TV", type="show", locations=[str(tmp_path / "media"), "/strm"]),
        ],
        libraries_synced_at=1.0,
    )
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    rel, _, store, _, _, _, _ = _make_release_stack(
        handler=handler,
        dl_entries={"QB1": ("qbittorrent", qb1, True), "QB2": ("qbittorrent", qb2, True)},
        srv_list=[srv],
        endpoints={"MainPlex": ep},
        media_roots=(str(tmp_path / "media"),),
        download_roots=(str(tmp_path / "downloads"),),
        clock=clock,
    )

    # 1. 有整理历史与同步表时预览：unit_keys 仅用 Plex 自身条目编号，彻底独立于 MP 同步表和整理记录
    assert "unit_key" not in ReleasePreviewGroup.model_fields
    assert "unit_keys" in ReleasePreviewGroup.model_fields
    rel.configure(enabled=True, min_seeding_days=7, include_unseeded=True)
    rel.build_preview_snapshot(7, include_unseeded=True)
    prev = rel.get_preview(min_seeding_days=7, include_unseeded=True)
    by_title = {g.title: g for g in prev.groups}
    assert by_title["KeepMovie"].unit_keys == ["movie:themoviedb:88000"]
    assert by_title["KeepShow S01E01"].unit_keys == ["tv:themoviedb:98001:S01:E01"]
    assert by_title["PackKeepShow"].unit_keys == ["tv:themoviedb:98101:S01:E01", "tv:themoviedb:98102:S01:E02"]

    keep_keys = [
        *by_title["KeepMovie"].unit_keys,
        *by_title["KeepShow S01E01"].unit_keys,
        *by_title["PackKeepShow"].unit_keys,
    ]
    rel.confirm_release(min_seeding_days=7, include_unseeded=True, keep_local_unit_keys=keep_keys)

    # 2. 同时清空整理历史与 MediaServerItem 同步表，并删掉整季包种子让 PackKeepShow 拆成 2 个无种单集！
    _clear_transfer_history()
    run_sync_transaction(lambda s: s.execute(delete(table("mediaserveritem"))))
    qb1.torrents = [t for t in qb1.torrents if t["hash"] != "pk_h"]
    rel.build_preview_snapshot(7, include_unseeded=True)
    prev_after = rel.get_preview(min_seeding_days=7, include_unseeded=True)
    assert [g.title for g in prev_after.groups] == ["NoHist"]

    # 2b. 反向再重新同步回 MediaServerItem（模拟先无同步后同步），保留键依旧稳定不被删
    insert_mediaserver_row(server="MainPlex", library="2", item_id="/library/metadata/800/children", item_type="电视剧", title="KeepShow", year="2020", media_source="themoviedb", media_id="88001", seasoninfo={"1": [1]})
    insert_mediaserver_row(server="MainPlex", library="2", item_id="/library/metadata/810/children", item_type="电视剧", title="PackKeepShow", year="2022", media_source="themoviedb", media_id="88010", seasoninfo={"1": [1, 2]})

    # 3. 执行释放：KeepMovie、KeepShow S01E01、PackKeepShow 两集全部完好；无历史硬链接 NoHist 跨双下载器释放干净
    rel.run_cycle(trigger="manual")
    assert kept_m.exists() and kept_e.exists() and pk_d1.exists() and pk_d2.exists()
    assert not nh_d.exists() and not nh_s1.exists() and not nh_s2.exists()
    assert qb1.removed_hashes == [("nh_h1", False)] and qb2.removed_hashes == [("nh_h2", False)]
    assert store.list_recent()[0].freed_bytes == 4096

    # 4. 崩溃恢复测试：构造删前落盘的 release_cleanup（plex_deleted=False）
    # 4a. 本地文件仍在盘上 -> 判定 Plex 未删成，直接清除任务，不动种子与源
    cr_src = tmp_path / "downloads" / "cr1" / "Cr1.mkv"
    cr_dst = tmp_path / "media" / "Cr1" / "Cr1.mkv"
    cr_src.parent.mkdir(parents=True)
    cr_dst.parent.mkdir(parents=True)
    cr_src.write_bytes(b"C" * 1024)
    os.link(cr_src, cr_dst)
    qb1.torrents.append({"hash": "cr1_h", "name": "Cr1", "size": 1024, "save_path": str(tmp_path / "downloads"), "content_path": str(cr_src.parent), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""})
    qb1.files_by_hash["cr1_h"] = [{"id": 0, "name": "cr1/Cr1.mkv", "size": 1024, "priority": 1}]
    from app.plugins.cirvel.schemas import PendingJob

    st_cr = os.lstat(cr_src)
    store.put_job(PendingJob(
        job_id="release_cleanup_cr1", kind="release_cleanup", title="Cr1", created_at=clock.now,
        payload={
            "group_id": "cr1", "server_id": "s1", "server_name": "MainPlex", "plex_deleted": False,
            "media_freed_bytes": 0, "fallback_transfer_ts": 0.0, "guids": ["tmdb://88020"],
            "covered_paths": [str(cr_src)],
            "files": [{"title": "Cr1", "unit_key": "movie:themoviedb:88020", "local_mp_path": str(cr_dst), "local_size": 1024, "local_dev": st_cr.st_dev, "section_id": "1", "section_type": "movie", "rating_key": "20", "media_id": 21, "local_part_id": 211, "local_plex_path": str(cr_dst), "strm_section_id": "1", "strm_rating_key": "20", "strm_part_id": 222, "strm_path": "/strm/NoHist.strm"}],
            "source_specs": [{"src_path": str(cr_src), "downloader": "QB1", "download_hash": "cr1_h", "src_size": 1024, "local_size": 1024, "src_dev": st_cr.st_dev, "src_ino": st_cr.st_ino}],
            "history_ids": [], "torrent_refs": [["QB1", "cr1_h"]],
        },
    ))
    assert rel.process_cleanup_job("release_cleanup_cr1") is True
    assert store.get_job("release_cleanup_cr1") is None
    assert cr_src.exists() and ("cr1_h", False) not in qb1.removed_hashes

    # 4b. 模拟 Plex 已删盘且已摘库、STRM 保留但删后瞬间崩溃 -> 重启恢复补清种子与源（若下载器离线则留待重试且可忽略）
    cr_dst.unlink()
    store.put_job(PendingJob(
        job_id="release_cleanup_cr2", kind="release_cleanup", title="Cr2", created_at=clock.now,
        payload={
            "group_id": "cr2", "server_id": "s1", "server_name": "MainPlex", "plex_deleted": False,
            "media_freed_bytes": 0, "fallback_transfer_ts": 0.0, "guids": ["tmdb://88020"],
            "covered_paths": [str(cr_src)],
            "files": [{"title": "Cr2", "unit_key": "movie:themoviedb:88020", "local_mp_path": str(cr_dst), "local_size": 1024, "local_dev": st_cr.st_dev, "section_id": "1", "section_type": "movie", "rating_key": "20", "media_id": 21, "local_part_id": 211, "local_plex_path": str(nh_d), "strm_section_id": "1", "strm_rating_key": "20", "strm_part_id": 222, "strm_path": "/strm/NoHist.strm"}],
            "source_specs": [{"src_path": str(cr_src), "downloader": "QB1", "download_hash": "cr1_h", "src_size": 1024, "local_size": 1024, "src_dev": st_cr.st_dev, "src_ino": st_cr.st_ino}],
            "history_ids": [], "torrent_refs": [["QB1", "cr1_h"]],
        },
    ))
    qb1.online = False
    assert rel.process_cleanup_job("release_cleanup_cr2") is False
    stuck = store.get_job("release_cleanup_cr2")
    assert stuck is not None and stuck.payload["plex_deleted"] is True and stuck.category == "downloader_offline"
    qb1.online = True
    clock.advance(601.0)
    rel.process_due_jobs()
    assert store.get_job("release_cleanup_cr2") is None
    assert not cr_src.exists() and ("cr1_h", False) in qb1.removed_hashes


def test_include_unseeded_media_only_delete_offline_guard_and_cross_mount_resolution(tmp_path: Path) -> None:
    """
    无种与跨容器路径解析：
    - 默认 include_unseeded=False 跳过无种；预览草稿 include_unseeded=True 不改已保存配置；
    - 开启后仅删媒体库本地版，不动无法确认的源与种；存在其他硬链接时物理释放为 0；
    - 存在离线下载器时绝不把无种/归属不明条目当无种释放；
    - Plex 挂载路径经媒体库根映射 MP 本地根唯一命中，无法定位时跳过提示且不当无种。
    """
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    mp_root = tmp_path / "mp_movies"
    dl_root = tmp_path / "downloads"
    (mp_root / "Solo (2022)").mkdir(parents=True)
    (mp_root / "ExtraLink (2022)").mkdir(parents=True)
    dl_root.mkdir(parents=True)

    solo_dst = mp_root / "Solo (2022)" / "Solo.mkv"
    solo_src = dl_root / "Solo.mkv"  # 同盘遗留源文件，但已无做种任务
    solo_dst.write_bytes(b"S" * 4096)
    solo_src.write_bytes(b"S" * 4096)
    insert_transfer_row(
        src=str(solo_src), dest=str(solo_dst), dest_storage="local", mode="copy",
        title="Solo", year="2022", media_source="themoviedb", media_id="9101", date=old_date,
    )

    # 硬链接到非下载器目录的未知副本（nlink == 2），无整理记录 -> 仅删媒体库版本，物理释放应为 0
    extra_other = tmp_path / "backup_keep" / "ExtraLink.mkv"
    extra_other.parent.mkdir(parents=True)
    extra_other.write_bytes(b"E" * 3000)
    extra_dst = mp_root / "ExtraLink (2022)" / "ExtraLink.mkv"
    os.link(extra_other, extra_dst)

    deleted_rks: set[str] = set()

    def _movies() -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if "10" not in deleted_rks:
            out.append(
                _dup_item(
                    section_id=1, rating_key=10, title="Solo", year=2022, guids=["tmdb://9101"],
                    local_parts=[{"media_id": 1, "part_id": 101, "file": "/plex_movies/Solo (2022)/Solo.mkv", "size": 4096}],
                    strm_parts=[{"media_id": 2, "part_id": 102}],
                )
            )
        if "20" not in deleted_rks:
            out.append(
                _dup_item(
                    section_id=1, rating_key=20, title="ExtraLink", year=2022, guids=["tmdb://9102"],
                    local_parts=[{"media_id": 3, "part_id": 201, "file": "/plex_movies/ExtraLink (2022)/ExtraLink.mkv", "size": 3000}],
                    strm_parts=[{"media_id": 4, "part_id": 202}],
                )
            )
        out.append(
            _dup_item(
                section_id=1, rating_key=30, title="Unmapped", year=2022, guids=["tmdb://9103"],
                local_parts=[{"media_id": 5, "part_id": 301, "file": "/unmapped_mount/Unmapped/Unmapped.mkv", "size": 2048}],
                strm_parts=[{"media_id": 6, "part_id": 302}],
            )
        )
        return out

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "movie":
            return 200, _dup_page("movie", _movies())
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 4096 if body["local_part_id"] == 101 else 3000}
        if method == "DELETE" and path.startswith("/library/metadata/"):
            rk = path.strip("/").split("/")[2]
            deleted_rks.add(rk)
            if rk == "10":
                solo_dst.unlink(missing_ok=True)
            elif rk == "20":
                extra_dst.unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(torrents=[], files_by_hash={}, online=True)
    srv = PlexServerStatus(
        name="MainPlex", host="http://plex:32400", server_id="s1",
        libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/plex_movies", "/plex_strm"])],
        libraries_synced_at=1.0,
    )
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    rel, _, store, _, _, _, _ = _make_release_stack(
        handler=handler,
        dl_entries={"QB1": ("qbittorrent", qb, True)},
        srv_list=[srv],
        endpoints={"MainPlex": ep},
        media_roots=(str(mp_root),),
        download_roots=(str(dl_root),),
        clock=clock,
    )

    # 1. 默认 include_unseeded=False：不释放无种；草稿预览 include_unseeded=True 显示候选但不修改保存值
    rel.configure(enabled=True, min_seeding_days=7, include_unseeded=False)
    rel.build_preview_snapshot(7, include_unseeded=False)
    prev_off = rel.get_preview(min_seeding_days=7, include_unseeded=False)
    assert prev_off.groups == []
    assert any("Unmapped" in n for n in prev_off.skipped_notes)

    rel.build_preview_snapshot(7, include_unseeded=True)
    prev_draft = rel.get_preview(min_seeding_days=7, include_unseeded=True)
    by_t = {g.title: g for g in prev_draft.groups}
    assert set(by_t.keys()) == {"Solo", "ExtraLink"}
    assert by_t["Solo"].seeding_days == 10.0 and by_t["Solo"].torrent_names == [] and by_t["Solo"].estimated_freed_bytes == 4096
    assert by_t["ExtraLink"].seeding_days is None and by_t["ExtraLink"].estimated_freed_bytes == 0
    assert rel.include_unseeded is False

    # 2. 开启 include_unseeded=True，但下载器离线 -> 绝不当无种释放
    rel.configure(enabled=True, min_seeding_days=7, include_unseeded=True)
    rel.confirm_release(min_seeding_days=7, include_unseeded=True)
    qb.online = False
    rel.run_cycle(trigger="manual")
    assert solo_dst.exists() and extra_dst.exists()

    # 3. 下载器在线 -> 仅删媒体库本地版，不动 solo_src 与 extra_other，ExtraLink 物理释放为 0
    qb.online = True
    clock.advance(601.0)
    rel.run_cycle(trigger="manual")
    assert not solo_dst.exists() and solo_src.exists()
    assert not extra_dst.exists() and extra_other.exists()
    acts = {a.title: a for a in store.list_recent()}
    assert acts["Solo"].freed_bytes == 4096 and acts["Solo"].removed_torrents == []
    assert acts["ExtraLink"].freed_bytes == 0


def test_plex_delete_403_400_and_post_delete_failure_never_clean_sources(tmp_path: Path) -> None:
    """Plex 禁删 403、只读 400、删后文件仍在盘或 STRM 丢失时绝不清理下载源与种子，修复重试可自愈。"""
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    dl_dir = tmp_path / "downloads" / "PermFilm"
    m_dir = tmp_path / "media" / "PermFilm (2024)"
    dl_dir.mkdir(parents=True)
    m_dir.mkdir(parents=True)
    src = dl_dir / "PermFilm.mkv"
    dst = m_dir / "PermFilm.mkv"
    src.write_bytes(b"P" * 4096)
    os.link(src, dst)
    st = os.lstat(src)
    hid = insert_transfer_row(
        src=str(src), dest=str(dst), dest_storage="local", title="PermFilm", year="2024",
        media_source="themoviedb", media_id="9301", date=old_date,
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="QB1", download_hash="perm_h1",
    )

    mode = ["forbidden"]

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "mid-perm"}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Movies", "type": "movie", "Location": [{"path": str(tmp_path / "media")}, {"path": "/strm"}]}]}}
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "movie":
            if mode[0] == "done":
                return 200, _dup_page("movie", [])
            return 200, _dup_page(
                "movie",
                [
                    _dup_item(
                        section_id=1, rating_key=50, title="PermFilm", year=2024, guids=["tmdb://9301"],
                        local_parts=[{"media_id": 51, "part_id": 511, "file": str(dst), "size": 4096}],
                        strm_parts=[{"media_id": 52, "part_id": 512}],
                    )
                ],
            )
        if path == "/library/sections/1/all" and query.get("id"):
            if mode[0] == "strm_gone":
                return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}
            ml = [{"id": 52, "Part": [{"id": 512, "size": 84, "file": "/strm/PermFilm.strm"}]}]
            if mode[0] == "still_on_disk":
                ml.insert(0, {"id": 51, "Part": [{"id": 511, "size": 4096, "file": str(dst)}]})
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "50", "title": "PermFilm", "Media": ml}]}}
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 4096}
        if method == "DELETE":
            if mode[0] == "forbidden":
                return 403, {"error": "forbidden"}
            if mode[0] == "readonly":
                return 400, {"error": "bad_request"}
            if mode[0] == "still_on_disk":
                return 200, ""
            dst.unlink(missing_ok=True)
            if mode[0] == "ok":
                mode[0] = "done"
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[{"hash": "perm_h1", "name": "PermFilm", "size": 4096, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_dir), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"perm_h1": [{"id": 0, "name": "PermFilm/PermFilm.mkv", "size": 4096, "priority": 1}]},
    )

    def _ms_helper():
        sec = SimpleNamespace(key="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])
        inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier="mid-perm"), _libraries=[sec])
        conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK"})
        svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
        return SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})

    dl = DownloaderClient(
        helper_factory=lambda: FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)}),
        remove_torrents_fn=lambda **kw: qb.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]),
    )
    plugin, _, _, sched = make_plugin(
        handler, clock=clock, downloader_client=dl,
        ms_helper_factory=_ms_helper, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None),
    )
    plugin.init_plugin({"enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True, "release_local_min_days": 7})
    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7, include_unseeded=False)))

    # 1. 403 禁删媒体
    plugin._release.run_cycle(trigger="manual")
    assert dst.exists() and src.exists() and qb.removed_hashes == [] and fetch_transfer_by_id(hid) is not None
    assert plugin._store.list_jobs(kinds=frozenset({"release_cleanup"})) == []
    assert any(a.item_id == "release_delete_forbidden:mid-perm" and a.retryable for a in plugin.get_status().linked_cleanup.attention_items)

    # 2. 400 本地目录只读 -> 归类为 manual_check（状态页「等你决定」，而非自动继续）
    mode[0] = "readonly"
    plugin._release.run_cycle(trigger="manual")
    assert dst.exists() and src.exists() and qb.removed_hashes == []
    ro_att = next(a for a in plugin.get_status().linked_cleanup.attention_items if a.item_id.startswith("release_delete_readonly:"))
    assert ro_att.category == "manual_check" and ro_att.retryable is True

    # 3. 200 但本地文件仍在盘上 -> 绝不清源，且不可重试异常归类为 manual_check
    mode[0] = "still_on_disk"
    sched.clear()
    assert plugin.api_retry_task(CleanupTaskActionRequest(task_id=ro_att.item_id)).success is True
    next(fn for jid, fn, _, _ in sched if jid == JOB_ID_RELEASE_MANUAL)()
    assert dst.exists() and src.exists() and qb.removed_hashes == [] and fetch_transfer_by_id(hid) is not None
    vf_att = next(a for a in plugin.get_status().linked_cleanup.attention_items if a.item_id.startswith("release_verify_failed:"))
    assert vf_att.category == "manual_check" and vf_att.retryable is False

    # 4. 正常 200 删后经本地 check_path_gone 确认文件消失 -> 完成清源与删种
    mode[0] = "ok"
    plugin._release.reset_cooldown()
    plugin._release.run_cycle(trigger="manual")
    assert not dst.exists() and not src.exists() and qb.removed_hashes == [("perm_h1", False)]
    assert fetch_transfer_by_id(hid) is None
    plugin.stop_service()


def test_season_pack_wash_upgrade_rtorrent_cross_closure_multi_ep_and_io_guard(tmp_path: Path) -> None:
    """
    综合业务约束回归：
    - 24 集整季包缺 1 集 STRM 整组等待，全部就绪才释放，草稿 protected_tags 不落盘；
    - 整季包取消勾选 E01 后剩余 E02 照常释放；
    - 主种已删仅剩同目录 rTorrent 辅种回退按整理时间算做满；无历史且无 completed_at 时 rTorrent 满期门禁不误放；
    - 普通硬链接 st_nlink==2 零无关种子 get_files 风暴；
    - 洗版同 dest（旧 30d + 新 1d H&R）绝不删新版本；
    - 跨下载器硬链接传递闭包按最晚做满、在播避让、多 STRM 坏链回退；
    - 单文件多集 S01E01-E02 须全集均有 STRM 才释放。
    """
    clock = FakeClock(1766700000.0)
    d30 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 30 * 86400))
    d10 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))
    d1 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 1 * 86400))

    dl_root = tmp_path / "downloads"
    m_root = tmp_path / "media"

    # A. 主种已删仅剩同目录 rTorrent 辅种（纯硬链接 nlink==2）
    dl_xs = dl_root / "FolderXS"
    m_xs = m_root / "CrossMovie (2021)"
    dl_xs.mkdir(parents=True)
    m_xs.mkdir(parents=True)
    xs_src, xs_dst = dl_xs / "CrossMovie.mkv", m_xs / "CrossMovie.mkv"
    xs_src.write_bytes(b"X" * 4096)
    os.link(xs_src, xs_dst)
    st_xs = os.lstat(xs_src)
    insert_transfer_row(
        src=str(xs_src), dest=str(xs_dst), dest_storage="local", title="CrossMovie", year="2021",
        media_source="themoviedb", media_id="51001", date=d10,
        src_fileitem={"size": st_xs.st_size, "fileid": f"{st_xs.st_dev}:{st_xs.st_ino}"},
        downloader="QB_Main", download_hash="deleted_main_h",
    )

    # B. 洗版电影（旧 30d + 新 1d H&R）
    dl_up_old, dl_up_new, m_up = dl_root / "UpOld", dl_root / "UpNew", m_root / "UpFilm (2020)"
    for d in (dl_up_old, dl_up_new, m_up):
        d.mkdir(parents=True)
    up_src, up_dst = dl_up_new / "UpFilm.mkv", m_up / "UpFilm.mkv"
    up_src.write_bytes(b"U" * 4000)
    os.link(up_src, up_dst)
    st_up = os.lstat(up_src)
    insert_transfer_row(src=str(dl_up_old / "UpFilm.mkv"), dest=str(up_dst), dest_storage="local", title="UpFilm", year="2020", media_source="themoviedb", media_id="51002", date=d30, downloader="QB_Main", download_hash="up_old")
    insert_transfer_row(src=str(up_src), dest=str(up_dst), dest_storage="local", title="UpFilm", year="2020", media_source="themoviedb", media_id="51002", date=d1, src_fileitem={"size": st_up.st_size, "fileid": f"{st_up.st_dev}:{st_up.st_ino}"}, downloader="QB_Main", download_hash="up_hr")

    # C. 2 集整季包（初始 E01 无 STRM -> 整组等待；取消勾选 E01 后 E02 释放）
    dl_pk, m_pk = dl_root / "TwoPack", m_root / "TwoShow" / "Season 01"
    dl_pk.mkdir(parents=True)
    m_pk.mkdir(parents=True)
    e1_s, e2_s = dl_pk / "S01E01.mkv", dl_pk / "S01E02.mkv"
    e1_d, e2_d = m_pk / "S01E01.mkv", m_pk / "S01E02.mkv"
    for s, d in ((e1_s, e1_d), (e2_s, e2_d)):
        s.write_bytes(b"T" * 3000)
        os.link(s, d)
    st_e1, st_e2 = os.lstat(e1_s), os.lstat(e2_s)
    hid_e1 = insert_transfer_row(src=str(e1_s), dest=str(e1_d), dest_storage="local", type="电视剧", title="TwoShow", year="2022", media_source="themoviedb", media_id="51003", seasons="S01", episodes="E01", date=d10, src_fileitem={"size": st_e1.st_size, "fileid": f"{st_e1.st_dev}:{st_e1.st_ino}"}, downloader="QB_Main", download_hash="pack2")
    insert_transfer_row(src=str(e2_s), dest=str(e2_d), dest_storage="local", type="电视剧", title="TwoShow", year="2022", media_source="themoviedb", media_id="51003", seasons="S01", episodes="E02", date=d10, src_fileitem={"size": st_e2.st_size, "fileid": f"{st_e2.st_dev}:{st_e2.st_ino}"}, downloader="QB_Main", download_hash="pack2")

    # D. 单文件多集 S01E01-E02（E02 无 STRM 时阻断，补上 E02 STRM 后一起释放）
    dl_dbl, m_dbl = dl_root / "DoubleEp", m_root / "DoubleEp" / "Season 01"
    dl_dbl.mkdir(parents=True)
    m_dbl.mkdir(parents=True)
    dbl_s, dbl_d = dl_dbl / "DoubleEp.S01E01-E02.mkv", m_dbl / "DoubleEp.S01E01-E02.mkv"
    dbl_s.write_bytes(b"D" * 3500)
    os.link(dbl_s, dbl_d)
    st_dbl = os.lstat(dbl_s)
    insert_transfer_row(src=str(dbl_s), dest=str(dbl_d), dest_storage="local", type="电视剧", title="DoubleEp", year="2023", media_source="themoviedb", media_id="51004", seasons="S01", episodes="E01-E02", date=d10, src_fileitem={"size": st_dbl.st_size, "fileid": f"{st_dbl.st_dev}:{st_dbl.st_ino}"}, downloader="QB_Main", download_hash="dbl_h")

    # E. 无关种子验证零 get_files RPC
    unrel_dir = dl_root / "Unrelated"
    unrel_dir.mkdir(parents=True)
    (unrel_dir / "unrel.mkv").write_bytes(b"Z" * 1024)

    ep2_dbl_has_strm = [False]
    checked_strms: list[int] = []
    deleted_rks: set[str] = set()

    def _movies_dups() -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if "511" not in deleted_rks:
            out.append(
                _dup_item(
                    section_id=1, rating_key=511, title="CrossMovie", year=2021, guids=["tmdb://51001"],
                    local_parts=[{"media_id": 11, "part_id": 5111, "file": str(xs_dst), "size": 4096}],
                    strm_parts=[{"media_id": 12, "part_id": 5112}, {"media_id": 13, "part_id": 5113}],
                )
            )
        out.append(
            _dup_item(
                section_id=1, rating_key=512, title="UpFilm", year=2020, guids=["tmdb://51002"],
                local_parts=[{"media_id": 21, "part_id": 5121, "file": str(up_dst), "size": 4000}],
                strm_parts=[{"media_id": 22, "part_id": 5122}],
            )
        )
        return out

    def _eps() -> list[dict[str, Any]]:
        e2_media = [{"id": 32, "Part": [{"id": 5132, "size": 84, "file": "/strm/TwoShow/E02.strm"}]}]
        if "532" not in deleted_rks:
            e2_media.insert(0, {"id": 31, "Part": [{"id": 5131, "size": 3000, "file": str(e2_d)}]})
        d1_media = [{"id": 42, "Part": [{"id": 5142, "size": 84, "file": "/strm/DoubleEp/S01E01-E02.strm"}]}]
        if "541" not in deleted_rks:
            d1_media.insert(0, {"id": 41, "Part": [{"id": 5141, "size": 3500, "file": str(dbl_d)}]})
        d2_media = []
        if "542" not in deleted_rks:
            d2_media.append({"id": 43, "Part": [{"id": 5143, "size": 3500, "file": str(dbl_d)}]})
        if ep2_dbl_has_strm[0]:
            d2_media.append({"id": 44, "Part": [{"id": 5144, "size": 84, "file": "/strm/DoubleEp/S01E01-E02.strm"}]})
        return [
            {"ratingKey": "532", "grandparentRatingKey": "530", "grandparentTitle": "TwoShow", "title": "Ep2", "type": "episode", "librarySectionID": 2, "parentIndex": 1, "index": 2, "Media": e2_media},
            {"ratingKey": "541", "grandparentRatingKey": "540", "grandparentTitle": "DoubleEp", "title": "Ep1", "type": "episode", "librarySectionID": 2, "parentIndex": 1, "index": 1, "Media": d1_media},
            {"ratingKey": "542", "grandparentRatingKey": "540", "grandparentTitle": "DoubleEp", "title": "Ep2", "type": "episode", "librarySectionID": 2, "parentIndex": 1, "index": 2, "Media": d2_media},
        ]

    def _eps_dups() -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if "532" not in deleted_rks:
            out.append(
                _dup_item(
                    section_id=2, rating_key=532, title="Ep2", show_title="TwoShow", season=1, episode=2,
                    grandparent_rating_key=530, show_guids=["tmdb://51003"],
                    local_parts=[{"media_id": 31, "part_id": 5131, "file": str(e2_d), "size": 3000}],
                    strm_parts=[{"media_id": 32, "part_id": 5132}],
                )
            )
        if "541" not in deleted_rks:
            out.append(
                _dup_item(
                    section_id=2, rating_key=541, title="Ep1", show_title="DoubleEp", season=1, episode=1,
                    grandparent_rating_key=540, show_guids=["tmdb://51004"],
                    local_parts=[{"media_id": 41, "part_id": 5141, "file": str(dbl_d), "size": 3500}],
                    strm_parts=[{"media_id": 42, "part_id": 5142}],
                )
            )
        if "542" not in deleted_rks and ep2_dbl_has_strm[0]:
            out.append(
                _dup_item(
                    section_id=2, rating_key=542, title="Ep2", show_title="DoubleEp", season=1, episode=2,
                    grandparent_rating_key=540, show_guids=["tmdb://51004"],
                    local_parts=[{"media_id": 43, "part_id": 5143, "file": str(dbl_d), "size": 3500}],
                    strm_parts=[{"media_id": 44, "part_id": 5144}],
                )
            )
        return out

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/cirvel/api/v1/strm/duplicates":
            mt = str(query.get("media_type") or "movie")
            return 200, _dup_page(mt, _movies_dups() if mt == "movie" else _eps_dups())
        if path == "/library/sections/2/all" and query.get("show.id") == "540":
            items = [e for e in _eps() if e["grandparentRatingKey"] == "540"]
            return 200, {"MediaContainer": {"totalSize": len(items), "Metadata": items}}
        if path == "/cirvel/api/v1/strm/check":
            spid = body["strm_part_id"]
            checked_strms.append(spid)
            if spid == 5112:
                return 200, {"status": "unavailable", "reason": "missing"}
            sizes = {5113: 4096, 5132: 3000, 5142: 3500, 5144: 3500}
            return 200, {"status": "usable", "size": sizes[spid]}
        if method == "DELETE" and path.startswith("/library/metadata/"):
            rk = path.strip("/").split("/")[2]
            deleted_rks.add(rk)
            if rk == "511":
                xs_dst.unlink(missing_ok=True)
            elif rk == "532":
                e2_d.unlink(missing_ok=True)
            elif rk in {"541", "542"}:
                dbl_d.unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[
            {"hash": "up_old", "name": "UpOld", "size": 4000, "save_path": str(dl_root), "content_path": str(dl_up_old), "completion_on": int(clock.now - 30 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "up_hr", "name": "UpNew", "size": 4000, "save_path": str(dl_root), "content_path": str(dl_up_new), "completion_on": int(clock.now - 86400), "amount_left": 0, "state": "uploading", "tags": "H&R"},
            {"hash": "pack2", "name": "TwoPack", "size": 6000, "save_path": str(dl_root), "content_path": str(dl_pk), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": "KeepDraft"},
            {"hash": "dbl_h", "name": "DoubleEp", "size": 3500, "save_path": str(dl_root), "content_path": str(dl_dbl), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "unrel_0", "name": "Unrelated", "size": 1024, "save_path": str(dl_root), "content_path": str(unrel_dir), "completion_on": int(clock.now - 20 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "up_old": [{"id": 0, "name": "UpOld/UpFilm.mkv", "size": 4000, "priority": 1}],
            "up_hr": [{"id": 0, "name": "UpNew/UpFilm.mkv", "size": 4000, "priority": 1}],
            "pack2": [{"id": 0, "name": "TwoPack/S01E01.mkv", "size": 3000, "priority": 1}, {"id": 1, "name": "TwoPack/S01E02.mkv", "size": 3000, "priority": 1}],
            "dbl_h": [{"id": 0, "name": "DoubleEp/DoubleEp.S01E01-E02.mkv", "size": 3500, "priority": 1}],
            "unrel_0": [{"id": 0, "name": "Unrelated/unrel.mkv", "size": 1024, "priority": 1}],
        },
    )
    rt = FakeDownloaderClient(
        torrents=[{"hash": "rt_xs", "name": "FolderXS", "size": 4096, "save_path": str(dl_xs), "content_path": str(dl_xs), "complete": "1", "tags": ""}],
        files_by_hash={"rt_xs": [{"id": 0, "name": "CrossMovie.mkv", "size": 4096, "priority": 1}]},
        dl_type="rtorrent",
    )
    unrel_hits: list[str] = []
    orig_get_files = qb.get_files
    qb.get_files = lambda th: (unrel_hits.append(th) if th.lower() == "unrel_0" else None) or orig_get_files(th)  # type: ignore[method-assign]

    srv = PlexServerStatus(
        name="MainPlex", host="http://plex:32400", server_id="s1",
        libraries=[
            PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(m_root), "/strm"]),
            PlexLibraryInfo(id="2", title="TV", type="show", locations=[str(m_root), "/strm"]),
        ],
        libraries_synced_at=1.0,
    )
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    rel, cleanup, _, _, _, _, _ = _make_release_stack(
        handler=handler,
        dl_entries={"QB_Main": ("qbittorrent", qb, True), "RT_XS": ("rtorrent", rt, True)},
        srv_list=[srv],
        endpoints={"MainPlex": ep},
        media_roots=(str(m_root),),
        download_roots=(str(dl_root),),
        clock=clock,
    )
    cleanup.configure(enabled=False, protected_tags=["H&R"])
    rel.configure(enabled=True, min_seeding_days=7, include_unseeded=False)

    # 1. 预览：CrossMovie 入选（rTorrent 回退整理时间），UpFilm 受洗版 H&R 挡住，TwoShow 缺 E01 STRM 挡住，DoubleEp 缺 E02 挡住，无关种子 0 RPC
    rel.build_preview_snapshot(7)
    prev = rel.get_preview(min_seeding_days=7)
    assert [g.title for g in prev.groups] == ["CrossMovie"]
    assert unrel_hits == []

    # 2. 取消勾选 TwoShow E01 并删记录 -> 草稿 protected_tags="H&R,KeepDraft" 排除 TwoShow 且不落盘
    TransferHistoryOper().delete(hid_e1)
    qb.files_by_hash["pack2"][0]["priority"] = 0
    rel.build_preview_snapshot(7, frozenset({"h&r", "keepdraft"}))
    assert [g.title for g in rel.get_preview(min_seeding_days=7, protected_tags="H&R,KeepDraft").groups] == ["CrossMovie"]
    assert cleanup.protected_tags == ["H&R"]

    # 3. 执行：不拦截在播 -> CrossMovie（坏链回退 5113）与 TwoShow E02 均释放；UpFilm/DoubleEp 保留
    rel.confirm_release(min_seeding_days=7, include_unseeded=False)
    rel.run_cycle(trigger="manual")
    assert 5112 in checked_strms and 5113 in checked_strms
    assert not xs_dst.exists() and not xs_src.exists() and rt.removed_hashes == [("rt_xs", False)]
    assert not e2_d.exists() and not e2_s.exists()
    assert up_dst.exists() and dbl_d.exists()

    # 4. 补上 DoubleEp E02 STRM + library.new 清冷却 -> DoubleEp 双集核验后释放
    ep2_dbl_has_strm[0] = True
    rel.notify_library_new({})
    rel.run_cycle(trigger="scheduled")
    assert 5142 in checked_strms and 5144 in checked_strms
    assert not dbl_d.exists() and not dbl_s.exists()
    assert up_dst.exists() and up_src.exists()
    assert unrel_hits == []


def test_401_admin_self_heal_403_429_unsafe_and_release_only_deferred_cross_seed(tmp_path: Path) -> None:
    """401 admin_required 不重启自愈、403/429/unsafe 处理，以及仅开释放本地时的离线辅种补清与同根阻断。"""
    clock = FakeClock(1766700000.0)
    d10 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    dl_on = tmp_path / "downloads" / "on" / "HealFilm"
    dl_off = tmp_path / "downloads" / "off" / "HealFilm_XS"
    m_dir = tmp_path / "media" / "HealFilm (2022)"
    for d in (dl_on, dl_off, m_dir):
        d.mkdir(parents=True)
    src_on = dl_on / "HealFilm.mkv"
    src_on.write_bytes(b"H" * 4096)
    src_off = dl_off / "HealFilm.XS.mkv"
    os.link(src_on, src_off)
    dst = m_dir / "HealFilm.mkv"
    dst.write_bytes(b"H" * 4096)
    st = os.lstat(src_on)
    insert_transfer_row(
        src=str(src_on), dest=str(dst), dest_storage="local", title="HealFilm", year="2022",
        media_source="themoviedb", media_id="92001", date=d10,
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="QB_On", download_hash="heal1",
    )

    current_token = ["USER_TOK"]
    check_mode = ["admin"]
    detached = [False]

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        tok = headers.get("X-Plex-Token", "")
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "mid-rel"}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Movies", "type": "movie", "Location": [{"path": str(tmp_path / "media")}, {"path": "/strm"}]}]}}
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "movie":
            if check_mode[0] == "admin" and tok != "ADMIN_TOK":
                return 401, {"error": "admin_required", "message": "需要管理员"}
            if detached[0]:
                return 200, _dup_page("movie", [])
            return 200, _dup_page(
                "movie",
                [
                    _dup_item(
                        section_id=1, rating_key=920, title="HealFilm", year=2022, guids=["tmdb://92001"],
                        local_parts=[{"media_id": 1, "part_id": 9201, "file": str(dst), "size": 4096}],
                        strm_parts=[{"media_id": 2, "part_id": 9202}],
                    )
                ],
            )
        if path == "/library/sections/1/all" and query.get("id"):
            ml = [{"id": 2, "Part": [{"id": 9202, "size": 84, "file": "/strm/HealFilm.strm"}]}]
            if not detached[0]:
                ml.insert(0, {"id": 1, "Part": [{"id": 9201, "size": 4096, "file": str(dst)}]})
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "920", "title": "HealFilm", "Media": ml}]}}
        if path == "/cirvel/api/v1/strm/check":
            if check_mode[0] == "admin" and tok != "ADMIN_TOK":
                return 401, {"error": "admin_required", "message": "需要管理员"}
            if check_mode[0] == "unclaimed":
                return 403, {"error": "unclaimed", "message": "unclaimed"}
            if check_mode[0] == "quiet_hours":
                return 429, {"error": "quiet_hours", "message": "非维护时段"}, {"Retry-After": "900"}
            if check_mode[0] == "unsafe":
                return 200, {"status": "unsafe", "reason": "local_on_remote_mount"}
            return 200, {"status": "usable", "size": 4096}
        if method == "DELETE":
            detached[0] = True
            dst.unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb_on = FakeDownloaderClient(
        torrents=[{"hash": "heal1", "name": "HealFilm", "size": 4096, "save_path": str(tmp_path / "downloads" / "on"), "content_path": str(dl_on), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"heal1": [{"id": 0, "name": "HealFilm/HealFilm.mkv", "size": 4096, "priority": 1}]},
        online=True,
    )
    qb_off = FakeDownloaderClient(
        torrents=[{"hash": "heal_xs", "name": "HealFilm.XS", "size": 4096, "save_path": str(tmp_path / "downloads" / "off"), "content_path": str(dl_off), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"heal_xs": [{"id": 0, "name": "HealFilm_XS/HealFilm.XS.mkv", "size": 4096, "priority": 1}]},
        online=False,
    )
    helper = FakeDownloaderHelper({"QB_On": ("qbittorrent", qb_on, True), "QB_Off": ("qbittorrent", qb_off, True)})

    def _ms_helper():
        sec = SimpleNamespace(key="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])
        inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier="mid-rel"), _libraries=[sec])
        conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": current_token[0]})
        svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
        return SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})

    dl = DownloaderClient(
        helper_factory=lambda: helper,
        remove_torrents_fn=lambda **kw: (qb_on if kw["downloader"] == "QB_On" else qb_off).delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]),
    )
    plugin, _, _, sched = make_plugin(
        handler, clock=clock, downloader_client=dl,
        ms_helper_factory=_ms_helper, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None),
    )
    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "linked_cleanup_enabled": False,
        "release_local_enabled": True,
        "release_local_min_days": 7,
    })
    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7, include_unseeded=False)))

    # 方案 A：QB_Off 离线 -> 跳过本轮释放，预览明确提示离线下载器名称
    plugin._release.build_preview_snapshot(7)
    prev_off = plugin._release.get_preview(min_seeding_days=7)
    assert prev_off.groups == [] and any("QB_Off" in n for n in prev_off.skipped_notes)
    plugin._release.run_cycle(trigger="manual")
    assert dst.exists() and src_on.exists() and src_off.exists()

    # QB_Off 恢复上线 -> 依次验证 401 -> 403 -> 429 -> unsafe -> 自愈释放并一次清净双下载器与异目录硬链接
    qb_off.online = True
    plugin._release.reset_cooldown()
    plugin._release.run_cycle(trigger="manual")
    assert any(a.item_id == "release_admin_required" and a.category == "admin_required" for a in plugin.get_status().linked_cleanup.attention_items)

    current_token[0] = "ADMIN_TOK"
    check_mode[0] = "unclaimed"
    sched.clear()
    assert plugin.api_retry_task(CleanupTaskActionRequest(task_id="release_admin_required")).success is True
    next(fn for jid, fn, _, _ in sched if jid == JOB_ID_RELEASE_MANUAL)()
    assert any(a.item_id == "release_unclaimed" and a.category == "manual_check" for a in plugin.get_status().linked_cleanup.attention_items)

    check_mode[0] = "quiet_hours"
    sched.clear()
    plugin._release.run_cycle(trigger="scheduled")
    assert any(j == JOB_ID_RELEASE_429 and d == 900.0 for j, _, _, d in sched)

    check_mode[0] = "unsafe"
    clock.advance(901.0)
    plugin._release.run_cycle(trigger="scheduled")
    assert any(a.category == "unsafe" for a in plugin._store.list_attention())

    check_mode[0] = "ok"
    plugin._release.reset_cooldown()
    plugin._release.run_cycle(trigger="manual")
    assert not dst.exists() and not src_on.exists() and not src_off.exists()
    assert qb_on.removed_hashes == [("heal1", False)] and qb_off.removed_hashes == [("heal_xs", False)]
    remaining_att_ids = {a.item_id for a in plugin.get_status().linked_cleanup.attention_items}
    assert "release_admin_required" not in remaining_att_ids
    assert "release_unclaimed" not in remaining_att_ids
    assert not any(i.startswith(("release_unsafe:", "release_verify_failed:")) for i in remaining_att_ids)
    plugin.stop_service()


def test_preview_error_pagination_cooldown_cap_circular_resume_and_library_new_wakeup(tmp_path: Path) -> None:
    """预览异常 30s 恢复、分页保留 seeding_groups、50 组上限环形续跑、冷却上限 2048 与 library.new 唤醒。"""
    clock = FakeClock(1766700000.0)
    m_root = tmp_path / "media"
    dl_root = tmp_path / "downloads"
    m_root.mkdir()
    dl_root.mkdir()

    torrents: list[dict[str, Any]] = []
    files_by_hash: dict[str, list[dict[str, Any]]] = {}
    dest_files: dict[int, Path] = {}
    deleted_rks: set[str] = set()

    for i in range(60):
        td, md = dl_root / f"Item_{i:03d}", m_root / f"Item_{i:03d} (2020)"
        td.mkdir()
        md.mkdir()
        sf, df = td / f"Item_{i:03d}.mkv", md / f"Item_{i:03d}.mkv"
        sf.write_bytes(b"I" * 1024)
        os.link(sf, df)
        st = os.lstat(sf)
        h = f"hash_{i:03d}"
        age = 2 if i == 59 else 30  # 59 号仍在做种中，供预览 seeding_groups 验证
        cts = int(clock.now - age * 86400 + i * 60)
        insert_transfer_row(
            src=str(sf), dest=str(df), dest_storage="local", title=f"Item_{i:03d}", year="2020",
            media_source="themoviedb", media_id=str(40000 + i),
            date=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(cts)),
            src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
            downloader="QB1", download_hash=h,
        )
        torrents.append({
            "hash": h, "name": f"Item_{i:03d}", "size": 1024, "save_path": str(dl_root),
            "content_path": str(td), "completion_on": cts, "amount_left": 0, "state": "uploading", "tags": "",
        })
        files_by_hash[h] = [{"id": 0, "name": f"Item_{i:03d}/Item_{i:03d}.mkv", "size": 1024, "priority": 1}]
        dest_files[i] = df

    zero_fixed = [False]
    check_calls: list[int] = []

    def _all_movies() -> list[dict[str, Any]]:
        out = []
        for idx in range(60):
            rk = str(idx + 1)
            if rk in deleted_rks:
                continue
            out.append(
                _dup_item(
                    section_id=1, rating_key=idx + 1, title=f"Item_{idx:03d}", year=2020,
                    guids=[f"tmdb://{40000 + idx}"],
                    local_parts=[{"media_id": 1, "part_id": 4000 + idx, "file": str(dest_files[idx]), "size": 1024}],
                    strm_parts=[{"media_id": 2, "part_id": 5000 + idx}],
                )
            )
        return out

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "movie":
            return 200, _dup_page("movie", _all_movies())
        if path == "/cirvel/api/v1/strm/check":
            pid = body["strm_part_id"]
            check_calls.append(pid)
            idx = pid - 5000
            if idx < 54 and not (idx == 0 and zero_fixed[0]):
                return 200, {"status": "unavailable", "reason": "missing"}
            return 200, {"status": "usable", "size": 1024}
        if method == "DELETE":
            rk = path.strip("/").split("/")[2]
            deleted_rks.add(rk)
            dest_files[int(rk) - 1].unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(torrents=torrents, files_by_hash=files_by_hash)
    srv_ok = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(m_root), "/strm"])], libraries_synced_at=1.0)
    srv_bad = PlexServerStatus(name="BadPlex", host="http://bad:32400", server_id=None, error="连接超时")
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    boom = [True]

    def _srv_provider():
        if boom[0]:
            raise RuntimeError("transient server failure")
        return [srv_ok, srv_bad], {"MainPlex": ep}

    rel, _, _, _, _, _, _ = _make_release_stack(
        handler=handler,
        dl_entries={"QB1": ("qbittorrent", qb, True)},
        srv_list=[srv_ok],
        endpoints={"MainPlex": ep},
        media_roots=(str(m_root),),
        download_roots=(str(dl_root),),
        clock=clock,
        servers_provider=_srv_provider,
    )
    rel.configure(enabled=True, min_seeding_days=7, include_unseeded=False)

    # 1. 预览异常 30s 缓存与恢复 + 分页保留 seeding_groups + confirm/restore 失效缓存
    assert rel.get_preview(min_seeding_days=7).state == "building"
    rel.build_preview_snapshot(7)
    with pytest.raises(ValueError, match="transient server failure"):
        rel.get_preview(min_seeding_days=7)

    clock.advance(31.0)
    boom[0] = False
    rel.get_preview(min_seeding_days=7)
    rel.build_preview_snapshot(7)
    p1 = rel.get_preview(min_seeding_days=7, limit=10)
    assert p1.state == "ready" and p1.total_groups == 59 and len(p1.groups) == 10 and p1.next_cursor == "10"
    assert len(p1.seeding_groups) == 1 and p1.seeding_groups[0].title == "Item_059"
    assert any("BadPlex" in n for n in p1.skipped_notes)
    p2 = rel.get_preview(min_seeding_days=7, cursor="50", limit=10)
    assert len(p2.groups) == 9 and p2.next_cursor is None and len(p2.seeding_groups) == 1

    rel.confirm_release(min_seeding_days=7, include_unseeded=False, keep_local_unit_keys=["movie:themoviedb:40058"])
    assert rel._preview.state == "idle"
    restored, _ = rel.restore_kept(["movie:themoviedb:40058"])
    assert restored == 1 and rel._preview.state == "idle"

    # 2. 50 组单轮上限 + 冷却表跳排：前 50 个坏 STRM 冷却后，下一轮立即释放后排 54..58
    rel.run_cycle(trigger="scheduled")
    assert len(rel._cooldown_until) == 50
    assert all(dest_files[i].exists() for i in range(54, 59))

    rel.run_cycle(trigger="scheduled")
    assert all(not dest_files[i].exists() for i in range(54, 59)), "后排正常条目不得被前排坏 STRM 饿死"
    assert dest_files[59].exists()

    # 冷却期内不重复调 check_strm
    prev_checks = len(check_calls)
    clock.advance(15.0)
    rel.run_cycle(trigger="scheduled")
    assert len(check_calls) == prev_checks

    # library.new 清空冷却表，0 号修复后即时释放
    zero_fixed[0] = True
    rel.notify_library_new({})
    assert rel._cooldown_until == {}
    rel.run_cycle(trigger="scheduled")
    assert not dest_files[0].exists()

    # 内存冷却表上限 2,048 守门
    for n in range(_MAX_COOLDOWN_ENTRIES + 50):
        rel._set_cooldown(f"torrent:cap_{n}", clock.now + 3600.0 + n, clock.now)
    assert len(rel._cooldown_until) == _MAX_COOLDOWN_ENTRIES


def test_delete_timeout_and_partial_season_pack_interruption_whole_pack_guard_and_manual_retry(
    tmp_path: Path,
) -> None:
    """
    首审 #1 回归：
    1. 单片 DELETE 超时（结果未明）：绝不抛弃既有 release_cleanup 任务，后台复核确认已删后自动完成清源；
    2. 整季包删完 1/3 后在第 2 集遇 400 中断：整包保护（不拆种、不直接删盘、不发完成动态/通知），
       明确提示中断位置与数量，周期轮绝不自动补删；
    3. 手动重试共用同一套「慢核验后实时门禁 -> Plex 原生单版本 DELETE -> 删后复核」路径：
       慢核验期间新增保留或保护标签会阻断删除；问题解除后手动重试跳过已删第 1 集，删完第 2/3 集后整包清源。
    """
    import requests

    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    # A. 单片超时（Plex 后台实际删完，但 HTTP 超时）
    dl_to = tmp_path / "downloads" / "TimeoutMovie"
    m_to = tmp_path / "media" / "TimeoutMovie (2024)"
    dl_to.mkdir(parents=True)
    m_to.mkdir(parents=True)
    to_src, to_dst = dl_to / "TimeoutMovie.mkv", m_to / "TimeoutMovie.mkv"
    to_src.write_bytes(b"T" * 4096)
    os.link(to_src, to_dst)
    st_to = os.lstat(to_src)
    insert_transfer_row(
        src=str(to_src), dest=str(to_dst), dest_storage="local", title="TimeoutMovie", year="2024",
        media_source="themoviedb", media_id="66001", date=old_date,
        src_fileitem={"size": st_to.st_size, "fileid": f"{st_to.st_dev}:{st_to.st_ino}"},
        downloader="QB1", download_hash="to_h",
    )

    # B. 3 集整季包（Ep1 成功，Ep2 返回 400 中断）
    dl_sp = tmp_path / "downloads" / "ThreePack"
    m_sp = tmp_path / "media" / "ThreeShow" / "Season 01"
    dl_sp.mkdir(parents=True)
    m_sp.mkdir(parents=True)
    sp_srcs, sp_dsts = [], []
    for i in range(1, 4):
        sf, df = dl_sp / f"S01E0{i}.mkv", m_sp / f"S01E0{i}.mkv"
        sf.write_bytes(b"S" * 2048)
        os.link(sf, df)
        st = os.lstat(sf)
        sp_srcs.append(sf)
        sp_dsts.append(df)
        insert_transfer_row(
            src=str(sf), dest=str(df), dest_storage="local", type="电视剧", title="ThreeShow", year="2024",
            media_source="themoviedb", media_id="66002", seasons="S01", episodes=f"E0{i}", date=old_date,
            src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
            downloader="QB1", download_hash="sp3_h",
        )

    deleted_rks: set[str] = set()
    ep2_readonly = [True]
    mutate_on_retry_check = [False]
    session_calls: list[str] = []

    def _movie_dups() -> list[dict[str, Any]]:
        if "10" in deleted_rks:
            return []
        return [
            _dup_item(
                section_id=1, rating_key=10, title="TimeoutMovie", year=2024, guids=["tmdb://66001"],
                local_parts=[{"media_id": 11, "part_id": 1001, "file": str(to_dst), "size": 4096}],
                strm_parts=[{"media_id": 12, "part_id": 1002}],
            )
        ]

    def _ep_dups() -> list[dict[str, Any]]:
        out = []
        for idx in range(1, 4):
            rk = str(20 + idx)
            if rk in deleted_rks:
                continue
            out.append(
                _dup_item(
                    section_id=2, rating_key=20 + idx, title=f"Ep{idx}", show_title="ThreeShow",
                    season=1, episode=idx, grandparent_rating_key=20,
                    guids=[f"tmdb://{66200 + idx}"], show_guids=["tmdb://66002"],
                    local_parts=[{"media_id": 20 + idx, "part_id": 2000 + idx, "file": str(sp_dsts[idx - 1]), "size": 2048}],
                    strm_parts=[{"media_id": 30 + idx, "part_id": 2100 + idx}],
                )
            )
        return out

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "mid-int"}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [
                {"key": "1", "title": "Movies", "type": "movie", "Location": [{"path": str(tmp_path / "media")}, {"path": "/strm"}]},
                {"key": "2", "title": "TV", "type": "show", "Location": [{"path": str(tmp_path / "media")}, {"path": "/strm"}]},
            ]}}
        if path == "/status/sessions":
            session_calls.append("sessions")
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/duplicates":
            mt = str(query.get("media_type") or "movie")
            return 200, _dup_page(mt, _movie_dups() if mt == "movie" else _ep_dups())
        if path == "/cirvel/api/v1/strm/check":
            if mutate_on_retry_check[0] and body["local_part_id"] == 2002:
                # 模拟慢核验期间用户给种子加上保护标签，实时门禁须在核验后拦截
                qb.torrents[0]["tags"] = "H&R"
            return 200, {"status": "usable", "size": 4096 if body["local_part_id"] == 1001 else 2048}
        if method == "DELETE":
            rk = path.strip("/").split("/")[2]
            if rk == "10":
                deleted_rks.add("10")
                to_dst.unlink(missing_ok=True)
                raise requests.exceptions.Timeout("read timed out")
            if rk == "22" and ep2_readonly[0]:
                return 400, {"error": "bad_request"}
            deleted_rks.add(rk)
            sp_dsts[int(rk) - 21].unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[
            {"hash": "sp3_h", "name": "ThreePack", "size": 6144, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_sp), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "to_h", "name": "TimeoutMovie", "size": 4096, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_to), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "sp3_h": [{"id": i - 1, "name": f"ThreePack/S01E0{i}.mkv", "size": 2048, "priority": 1} for i in range(1, 4)],
            "to_h": [{"id": 0, "name": "TimeoutMovie/TimeoutMovie.mkv", "size": 4096, "priority": 1}],
        },
    )

    def _ms_helper():
        s1 = SimpleNamespace(key="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])
        s2 = SimpleNamespace(key="2", title="TV", type="show", locations=[str(tmp_path / "media"), "/strm"])
        inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier="mid-int"), _libraries=[s1, s2])
        conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK"})
        svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
        return SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})

    dl = DownloaderClient(
        helper_factory=lambda: FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)}),
        remove_torrents_fn=lambda **kw: qb.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]),
    )
    plugin, _, _, sched = make_plugin(
        handler, clock=clock, downloader_client=dl,
        ms_helper_factory=_ms_helper, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None),
    )
    sent_msgs: list[dict[str, Any]] = []
    plugin.post_message = lambda **kw: sent_msgs.append(kw)
    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48, "release_local_enabled": True,
        "release_local_min_days": 7, "delete_notify_enabled": True,
    })
    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7, include_unseeded=False)))
    plugin._release.run_cycle(trigger="manual")

    # 1. TimeoutMovie 任务未抛弃；ThreeShow 删 1/3 中断后整包保留（零拆种、零删源、零假完成通知，归类 manual_check）
    jobs = {j.title: j for j in plugin._store.list_jobs(kinds=frozenset({"release_cleanup"}))}
    assert "TimeoutMovie" in jobs and jobs["TimeoutMovie"].manual_retry_only is False
    assert "ThreeShow" in jobs and jobs["ThreeShow"].manual_retry_only is True
    assert jobs["ThreeShow"].category == "manual_check"
    assert "1/3" in (jobs["ThreeShow"].last_reason or "") and "ThreeShow S01E02" in (jobs["ThreeShow"].last_reason or "")
    assert not sp_dsts[0].exists() and sp_dsts[1].exists() and sp_dsts[2].exists()
    assert all(sf.exists() for sf in sp_srcs)
    assert qb.removed_hashes == [] and qb.unwanted_calls == []
    assert plugin._store.list_recent() == [] and sent_msgs == []

    # 2. 周期运行：自动复核 TimeoutMovie 确认 Plex 已删并完成清源；绝不自动补删 ThreeShow 剩余集
    clock.advance(35.0)
    plugin._release.process_due_jobs()
    assert not to_src.exists() and qb.removed_hashes == [("to_h", False)]
    assert sp_dsts[1].exists() and sp_dsts[2].exists() and all(sf.exists() for sf in sp_srcs)
    assert plugin._store.get_job(jobs["ThreeShow"].job_id) is not None

    # 3. 解除只读后手动重试，但在慢核验期间触发保护标签 -> 实时门禁必须在慢核验后阻断，绝不删剩余集
    ep2_readonly[0] = False
    mutate_on_retry_check[0] = True
    sched.clear()
    assert plugin.api_retry_task(CleanupTaskActionRequest(task_id=f"task:{jobs['ThreeShow'].job_id}")).success is True
    next(fn for jid, fn, _, _ in sched if jid == jobs["ThreeShow"].job_id)()
    assert sp_dsts[1].exists() and sp_dsts[2].exists() and all(sf.exists() for sf in sp_srcs)
    assert ("sp3_h", False) not in qb.removed_hashes
    stuck_sp = plugin._store.get_job(jobs["ThreeShow"].job_id)
    assert stuck_sp is not None and stuck_sp.manual_retry_only is True and "保护标签" in (stuck_sp.last_reason or "")

    # 4. 移除保护标签后再次手动重试 -> 跳过已删 Ep1，删完 Ep2/Ep3 并整包清理源与种子
    mutate_on_retry_check[0] = False
    qb.torrents[0]["tags"] = ""
    sched.clear()
    assert plugin.api_retry_task(CleanupTaskActionRequest(task_id=f"task:{jobs['ThreeShow'].job_id}")).success is True
    next(fn for jid, fn, _, _ in sched if jid == jobs["ThreeShow"].job_id)()
    assert not sp_dsts[1].exists() and not sp_dsts[2].exists() and not any(sf.exists() for sf in sp_srcs)
    assert ("sp3_h", False) in qb.removed_hashes and qb.unwanted_calls == []
    assert plugin._store.get_job(jobs["ThreeShow"].job_id) is None
    plugin.stop_service()


def test_direct_same_path_seeding_nlink1_tvdb_enum_live_pre_delete_guards_and_429_respect(tmp_path: Path) -> None:
    """
    首审 #3、#4、#5、#8 回归：
    1. 媒体库同路径直接做种（nlink==1、无整理记录、带 H&R）在 include_unseeded=True 时绝不当无种误删；
    2. TVDB 来源（MediaSource.TVDB == 'tvdb'）复制整理且片名不同，仍能凭 tvdb 编号匹配整理记录与种子；
    3. 慢核验期间用户关闭开关、新增保留、开始播放或加保护标签，删前实时门禁立即拦截；
    4. 429 续跑等待期内定时轮直接跳过（零全量扫描），到期后保留 manual trigger 不被降级。
    """
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    # A. 媒体库直接做种（nlink == 1，无整理记录，带 H&R）
    m_direct = tmp_path / "media" / "DirectSeed (2024)"
    m_direct.mkdir(parents=True)
    direct_file = m_direct / "DirectSeed.mkv"
    direct_file.write_bytes(b"D" * 4096)
    assert os.lstat(direct_file).st_nlink == 1

    # B. TVDB 来源复制整理（片名不同，只能靠 MediaSource.TVDB='tvdb' 命中整理记录）
    dl_tvdb = tmp_path / "downloads" / "TvdbWork"
    m_tvdb = tmp_path / "media" / "TvdbPlexTitle (2023)"
    dl_tvdb.mkdir(parents=True)
    m_tvdb.mkdir(parents=True)
    tvdb_src, tvdb_dst = dl_tvdb / "TvdbWork.mkv", m_tvdb / "TvdbWork.mkv"
    tvdb_src.write_bytes(b"V" * 3000)
    tvdb_dst.write_bytes(b"V" * 3000)
    st_tv = os.lstat(tvdb_src)
    insert_transfer_row(
        src=str(tvdb_src), dest=str(tvdb_dst), dest_storage="local", mode="copy",
        title="CompletelyDifferentChineseTitle", year="2023",
        media_source="tvdb", media_id="778899", date=old_date,
        src_fileitem={"size": st_tv.st_size, "fileid": f"{st_tv.st_dev}:{st_tv.st_ino}"},
        downloader="QB1", download_hash="tvdb_h",
    )

    deleted_rks: set[str] = set()
    mid_flight_action: list[str] = ["none"]
    triggers_seen: list[str] = []
    check_429 = [False]
    dup_calls = [0]

    def _movies() -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if "10" not in deleted_rks:
            out.append(
                _dup_item(
                    section_id=1, rating_key=10, title="DirectSeed", year=2024, guids=["tmdb://77001"],
                    local_parts=[{"media_id": 1, "part_id": 101, "file": str(direct_file), "size": 4096}],
                    strm_parts=[{"media_id": 2, "part_id": 102}],
                )
            )
        if "20" not in deleted_rks:
            out.append(
                _dup_item(
                    section_id=1, rating_key=20, title="TvdbPlexTitle", year=2023, guids=["tvdb://778899"],
                    local_parts=[{"media_id": 3, "part_id": 201, "file": str(tvdb_dst), "size": 3000}],
                    strm_parts=[{"media_id": 4, "part_id": 202}],
                )
            )
        return out

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "movie":
            dup_calls[0] += 1
            return 200, _dup_page("movie", _movies())
        if path == "/cirvel/api/v1/strm/check":
            triggers_seen.append(body["trigger"])
            if check_429[0]:
                return 429, {"error": "rate_limited", "message": "额度已满"}, {"Retry-After": "1800"}
            act = mid_flight_action[0]
            if act == "keep":
                store.update_release_state(lambda s: s["kept_unit_keys"].append("movie:tvdb:778899"))
            elif act == "disable":
                rel.configure(enabled=False, min_seeding_days=7, include_unseeded=True)
            return 200, {"status": "usable", "size": 4096 if body["local_part_id"] == 101 else 3000}
        if method == "DELETE":
            rk = path.strip("/").split("/")[2]
            deleted_rks.add(rk)
            (direct_file if rk == "10" else tvdb_dst).unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[
            {"hash": "direct_h", "name": "DirectSeed (2024)", "size": 4096, "save_path": str(tmp_path / "media"), "content_path": str(m_direct), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": "H&R"},
            {"hash": "tvdb_h", "name": "TvdbWork", "size": 3000, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_tvdb), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "direct_h": [{"id": 0, "name": "DirectSeed (2024)/DirectSeed.mkv", "size": 4096, "priority": 1}],
            "tvdb_h": [{"id": 0, "name": "TvdbWork/TvdbWork.mkv", "size": 3000, "priority": 1}],
        },
    )
    srv = PlexServerStatus(
        name="MainPlex", host="http://plex:32400", server_id="s1",
        libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])],
        libraries_synced_at=1.0,
    )
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    rel, _, store, _, _, _, _ = _make_release_stack(
        handler=handler,
        dl_entries={"QB1": ("qbittorrent", qb, True)},
        srv_list=[srv],
        endpoints={"MainPlex": ep},
        media_roots=(str(tmp_path / "media"),),
        download_roots=(str(tmp_path / "downloads"),),
        clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7, include_unseeded=True)
    rel.confirm_release(min_seeding_days=7, include_unseeded=True)

    # 1. DirectSeed（nlink==1，无历史，带 H&R）必须认领为做种受保护，绝不当无种删除；核验期间用户新增保留 -> 删前拦截
    mid_flight_action[0] = "keep"
    rel.run_cycle(trigger="manual")
    assert direct_file.exists() and tvdb_dst.exists() and tvdb_src.exists()
    rel.restore_kept(["movie:tvdb:778899"])

    # 2. 核验期间用户关闭释放 -> 立即终止整轮，绝不删除
    mid_flight_action[0] = "disable"
    rel.run_cycle(trigger="manual")
    assert tvdb_dst.exists() and tvdb_src.exists()

    # 4. 重新开启确认后遇 manual 429 -> 1800s 内的定时轮直接返回（0 次 duplicate 查询），到期定时轮保持 manual 不降级
    rel.configure(enabled=True, min_seeding_days=7, include_unseeded=True)
    rel.confirm_release(min_seeding_days=7, include_unseeded=True)
    mid_flight_action[0] = "none"
    check_429[0] = True
    rel.run_cycle(trigger="manual")
    assert triggers_seen[-1] == "manual"
    dup_before = dup_calls[0]
    clock.advance(600.0)
    rel.run_cycle(trigger="scheduled")
    assert dup_calls[0] == dup_before, "429 等待期内定时轮不得空跑全量扫描"
    assert store.get_job(JOB_ID_RELEASE_429) is not None

    # 满 1800s 后即便是定时入口触发，也沿用原 manual trigger 并完成 TVDB 与解保护后的 DirectSeed 释放
    check_429[0] = False
    qb.torrents[0]["tags"] = ""
    clock.advance(1201.0)
    rel.run_cycle(trigger="scheduled")
    assert triggers_seen[-1] == "manual"
    assert not tvdb_dst.exists() and not tvdb_src.exists() and ("tvdb_h", False) in qb.removed_hashes
    assert not direct_file.exists() and ("direct_h", False) in qb.removed_hashes
    acts = {a.title: a for a in store.list_recent()}
    assert acts["DirectSeed"].freed_bytes == 4096
    assert acts["TvdbPlexTitle"].freed_bytes == 6000


def test_cross_seed_deferred_and_cleanup_enforce_seeding_downloading_pack_vanished_and_summary_image(
    tmp_path: Path,
) -> None:
    """
    Carbon #2 与 #8 回归：
    1. 异目录硬链接辅种且整理记录清空：主种在 QB_On（满 15 天）完成释放后，离线恢复的 QB_Off 辅种仍须满足
       做种天数、非下载中、整包正片完整与释放启用/确认权限（与手动删权限分离）；
       - 未满天数（1 天 < 14 天）或正在下载：保留辅种与硬链接源文件，满期后才自动补清；
       - 缺部分的整季/合集包辅种：整包保护，绝不拆种或删源，转 manual_check 提示；
       - 恢复时辅种已消失：绝不凭空删除异目录硬链接文件；
       - 整季 2 集辅种全部覆盖时合并单条延迟任务，恢复上线后整包清净；
    2. 中途种子消失不可视作仍获授权：删前门禁拦截，删后清源阶段也不误删无主源文件；
    3. 无整理历史（无 poster）释放通知携带作品外部编号与媒体类型，复用 Notifier 二级补图。
    """
    clock = FakeClock(1766700000.0)

    # A. 电影：无整理历史，QB_On (15d) + QB_Off 异目录硬链接 (1d 未满 14d -> 满期后再清)
    dl_on_m = tmp_path / "downloads" / "on" / "XSeedMovie"
    dl_off_m = tmp_path / "downloads" / "off" / "XSeedMovie_XS"
    m_movie = tmp_path / "media" / "XSeedMovie (2024)"
    for d in (dl_on_m, dl_off_m, m_movie):
        d.mkdir(parents=True)
    m_src_on = dl_on_m / "XSeedMovie.mkv"
    m_src_on.write_bytes(b"M" * 4096)
    m_src_off = dl_off_m / "XSeedMovie.XS.mkv"
    os.link(m_src_on, m_src_off)
    m_dst = m_movie / "XSeedMovie.mkv"
    os.link(m_src_on, m_dst)

    # B. 电影：中途种子消失（测试删前门禁拦截 + 删后清源阶段不删无主源）
    dl_on_v = tmp_path / "downloads" / "on" / "VanishMovie"
    m_vanish = tmp_path / "media" / "VanishMovie (2024)"
    dl_on_v.mkdir(parents=True)
    m_vanish.mkdir(parents=True)
    v_src = dl_on_v / "VanishMovie.mkv"
    v_src.write_bytes(b"V" * 3000)
    v_dst = m_vanish / "VanishMovie.mkv"
    os.link(v_src, v_dst)

    # C. 电影：QB_Off 上是合集包辅种（含另一部未覆盖正片 -> 整包保护不拆种不删源）
    dl_on_p = tmp_path / "downloads" / "on" / "PackSolo"
    dl_off_p = tmp_path / "downloads" / "off" / "CollectionPack"
    m_pack = tmp_path / "media" / "PackSolo (2024)"
    for d in (dl_on_p, dl_off_p, m_pack):
        d.mkdir(parents=True)
    p_src_on = dl_on_p / "PackSolo.mkv"
    p_src_on.write_bytes(b"P" * 4096)
    p_src_off = dl_off_p / "PackSolo.mkv"
    os.link(p_src_on, p_src_off)
    p_other_off = dl_off_p / "OtherMovie.mkv"
    p_other_off.write_bytes(b"O" * 4096)
    p_dst = m_pack / "PackSolo.mkv"
    os.link(p_src_on, p_dst)

    # D. 2 集整季包：QB_On + QB_Off 异目录硬链接整季辅种 -> 单条延迟任务覆盖全部 2 集并整包清理
    dl_on_s = tmp_path / "downloads" / "on" / "TwoSeasonOn"
    dl_off_s = tmp_path / "downloads" / "off" / "TwoSeasonOff"
    m_tv = tmp_path / "media" / "SeasonCross" / "Season 01"
    for d in (dl_on_s, dl_off_s, m_tv):
        d.mkdir(parents=True)
    s_on_files, s_off_files, s_dsts = [], [], []
    for i in (1, 2):
        f_on = dl_on_s / f"S01E0{i}.mkv"
        f_on.write_bytes(b"E" * 2048)
        f_off = dl_off_s / f"S01E0{i}.mkv"
        os.link(f_on, f_off)
        f_dst = m_tv / f"S01E0{i}.mkv"
        os.link(f_on, f_dst)
        s_on_files.append(f_on)
        s_off_files.append(f_off)
        s_dsts.append(f_dst)
    deleted_rks: set[str] = set()
    vanish_during_check = [True]

    def _movies() -> list[dict[str, Any]]:
        specs = [
            (10, "XSeedMovie", "tmdb://88100", 11, 101, 12, 102, m_dst, 4096),
            (20, "VanishMovie", "tmdb://88200", 21, 201, 22, 202, v_dst, 3000),
            (30, "PackSolo", "tmdb://88300", 31, 301, 32, 302, p_dst, 4096),
        ]
        out = []
        for rk, title, guid, lm, lp, sm, sp, dst, sz in specs:
            if str(rk) in deleted_rks:
                continue
            out.append(
                _dup_item(
                    section_id=1, rating_key=rk, title=title, year=2024, guids=[guid],
                    local_parts=[{"media_id": lm, "part_id": lp, "file": str(dst), "size": sz}],
                    strm_parts=[{"media_id": sm, "part_id": sp}],
                )
            )
        return out

    def _eps() -> list[dict[str, Any]]:
        out = []
        for idx in (1, 2):
            rk = str(500 + idx)
            if rk in deleted_rks:
                continue
            out.append(
                _dup_item(
                    section_id=2, rating_key=500 + idx, title=f"Ep{idx}", show_title="SeasonCross",
                    year=2024, season=1, episode=idx, grandparent_rating_key=500,
                    guids=[f"tmdb://{99500 + idx}"], show_guids=["tmdb://88500"],
                    local_parts=[{"media_id": 50 + idx, "part_id": 500 + idx, "file": str(s_dsts[idx - 1]), "size": 2048}],
                    strm_parts=[{"media_id": 60 + idx, "part_id": 600 + idx}],
                )
            )
        return out

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "mid-xs"}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [
                {"key": "1", "title": "Movies", "type": "movie", "Location": [{"path": str(tmp_path / "media")}, {"path": "/strm"}]},
                {"key": "2", "title": "TV", "type": "show", "Location": [{"path": str(tmp_path / "media")}, {"path": "/strm"}]},
            ]}}
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/duplicates":
            mt = str(query.get("media_type") or "movie")
            return 200, _dup_page(mt, _movies() if mt == "movie" else _eps())
        if path == "/cirvel/api/v1/strm/check":
            if vanish_during_check[0] and body["local_part_id"] == 201:
                # 慢核验期间模拟 VanishMovie 种子中途消失 -> 删前实时门禁必须拦截，绝不当仍获授权
                qb_on.torrents = [t for t in qb_on.torrents if t["hash"] != "v_h"]
            sizes = {101: 4096, 201: 3000, 301: 4096, 501: 2048, 502: 2048}
            return 200, {"status": "usable", "size": sizes[body["local_part_id"]]}
        if method == "DELETE":
            rk = path.strip("/").split("/")[2]
            deleted_rks.add(rk)
            mapping = {"10": m_dst, "20": v_dst, "30": p_dst, "501": s_dsts[0], "502": s_dsts[1]}
            mapping[rk].unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb_on = FakeDownloaderClient(
        torrents=[
            {"hash": "m_on", "name": "XSeedMovie", "size": 4096, "save_path": str(tmp_path / "downloads" / "on"), "content_path": str(dl_on_m), "completion_on": int(clock.now - 15 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "v_h", "name": "VanishMovie", "size": 3000, "save_path": str(tmp_path / "downloads" / "on"), "content_path": str(dl_on_v), "completion_on": int(clock.now - 15 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "p_on", "name": "PackSolo", "size": 4096, "save_path": str(tmp_path / "downloads" / "on"), "content_path": str(dl_on_p), "completion_on": int(clock.now - 15 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "s_on", "name": "TwoSeasonOn", "size": 4096, "save_path": str(tmp_path / "downloads" / "on"), "content_path": str(dl_on_s), "completion_on": int(clock.now - 15 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "m_on": [{"id": 0, "name": "XSeedMovie/XSeedMovie.mkv", "size": 4096, "priority": 1}],
            "v_h": [{"id": 0, "name": "VanishMovie/VanishMovie.mkv", "size": 3000, "priority": 1}],
            "p_on": [{"id": 0, "name": "PackSolo/PackSolo.mkv", "size": 4096, "priority": 1}],
            "s_on": [{"id": 0, "name": "TwoSeasonOn/S01E01.mkv", "size": 2048, "priority": 1}, {"id": 1, "name": "TwoSeasonOn/S01E02.mkv", "size": 2048, "priority": 1}],
        },
        online=True,
    )
    qb_off = FakeDownloaderClient(
        torrents=[
            {"hash": "m_off", "name": "XSeedMovie.XS", "size": 4096, "save_path": str(tmp_path / "downloads" / "off"), "content_path": str(dl_off_m), "completion_on": int(clock.now - 1 * 86400), "amount_left": 100, "state": "downloading", "tags": ""},
            {"hash": "p_off", "name": "CollectionPack", "size": 8192, "save_path": str(tmp_path / "downloads" / "off"), "content_path": str(dl_off_p), "completion_on": int(clock.now - 20 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "s_off", "name": "TwoSeasonOff", "size": 4096, "save_path": str(tmp_path / "downloads" / "off"), "content_path": str(dl_off_s), "completion_on": int(clock.now - 20 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "m_off": [{"id": 0, "name": "XSeedMovie_XS/XSeedMovie.XS.mkv", "size": 4096, "priority": 1}],
            "p_off": [{"id": 0, "name": "CollectionPack/PackSolo.mkv", "size": 4096, "priority": 1}, {"id": 1, "name": "CollectionPack/OtherMovie.mkv", "size": 4096, "priority": 1}],
            "s_off": [{"id": 0, "name": "TwoSeasonOff/S01E01.mkv", "size": 2048, "priority": 1}, {"id": 1, "name": "TwoSeasonOff/S01E02.mkv", "size": 2048, "priority": 1}],
        },
        online=False,
    )
    helper = FakeDownloaderHelper({"QB_On": ("qbittorrent", qb_on, True), "QB_Off": ("qbittorrent", qb_off, True)})

    def _ms_helper():
        s1 = SimpleNamespace(key="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])
        s2 = SimpleNamespace(key="2", title="TV", type="show", locations=[str(tmp_path / "media"), "/strm"])
        inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier="mid-xs"), _libraries=[s1, s2])
        conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK"})
        svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
        return SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})

    dl = DownloaderClient(
        helper_factory=lambda: helper,
        remove_torrents_fn=lambda **kw: (qb_on if kw["downloader"] == "QB_On" else qb_off).delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]),
    )
    plugin, _, _, _ = make_plugin(
        handler, clock=clock, downloader_client=dl,
        ms_helper_factory=_ms_helper, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None),
    )
    sent_msgs: list[dict[str, Any]] = []
    obtain_calls: list[dict[str, Any]] = []
    plugin.post_message = lambda **kw: sent_msgs.append(kw)
    plugin._notifier._obtain_img = lambda **kw: (obtain_calls.append(kw), "https://image.tmdb.org/t/p/w1280/rel.jpg")[1]
    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "linked_cleanup_enabled": True, "release_local_enabled": True,
        "release_local_min_days": 14, "delete_notify_enabled": True,
    })
    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=14, include_unseeded=False)))

    # 1. 方案 A：QB_Off 离线时整轮跳过，任何本地版和源都不动
    vanish_during_check[0] = False
    plugin._release.run_cycle(trigger="manual")
    assert m_dst.exists() and p_dst.exists() and v_dst.exists() and all(f.exists() for f in s_dsts)

    # 2. QB_Off 恢复上线：
    #    - TwoSeason（双下载器 2 集全覆盖且均满 14 天）一次整包清理；
    #    - CollectionPack（QB_Off 合集包缺 OtherMovie）整包保留不拆种；
    #    - XSeedMovie（QB_Off 辅种正在下载中）整组暂缓；
    #    - VanishMovie 核验期间种子消失 -> 清源阶段识别种子已不在，绝不误删无主源文件 v_src；
    #    - 无整理历史的通知携带外部编号复用二级补图。
    qb_off.online = True
    vanish_during_check[0] = True
    plugin._release.run_cycle(trigger="manual")
    assert v_src.exists(), "清源阶段关联种子消失不得误删下载源文件"
    assert m_dst.exists() and m_src_on.exists() and m_src_off.exists()
    assert p_dst.exists() and p_src_on.exists() and p_src_off.exists() and p_other_off.exists()
    assert all(not f.exists() for f in s_dsts)
    assert all(not f.exists() for f in s_on_files) and all(not f.exists() for f in s_off_files)
    assert ("s_on", False) in qb_on.removed_hashes and ("s_off", False) in qb_off.removed_hashes
    assert qb_off.unwanted_calls == []
    assert len(sent_msgs) == 1 and sent_msgs[0]["image"] == "https://image.tmdb.org/t/p/w1280/rel.jpg"
    # 两部无整理历史的作品（SeasonCross 88500 与 VanishMovie 88200）各补一次海报写入动态，汇总通知直接复用不再重查
    assert len(obtain_calls) == 2
    assert {c["mediaid"] for c in obtain_calls} == {88500, 88200}
    assert all(a.poster == "https://image.tmdb.org/t/p/w1280/rel.jpg" for a in plugin._store.list_recent())

    # 3. XSeedMovie.XS 下完但仅做种 1 天（未满 14 天）-> 仍保留；推进 14 天做满 -> 一次性释放并清理双下载器
    qb_off.torrents[0]["amount_left"] = 0
    qb_off.torrents[0]["state"] = "uploading"
    clock.advance(601.0)
    plugin._release.reset_cooldown()
    plugin._release.run_cycle(trigger="manual")
    assert m_dst.exists() and m_src_off.exists() and ("m_off", False) not in qb_off.removed_hashes

    clock.advance(14 * 86400.0)
    plugin._release.reset_cooldown()
    plugin._release.run_cycle(trigger="manual")
    assert not m_dst.exists() and not m_src_on.exists() and not m_src_off.exists()
    assert ("m_on", False) in qb_on.removed_hashes and ("m_off", False) in qb_off.removed_hashes

    # 4. 删后清源阶段：已进清源的 release_cleanup 遇下载器离线暂停，且即便中途关闭释放开关，恢复上线后仍能安全收尾（铁律 3 ②）
    from app.plugins.cirvel.schemas import PendingJob

    dl_fin = tmp_path / "downloads" / "on" / "FinishAfterDisable"
    dl_fin.mkdir(parents=True)
    fin_src = dl_fin / "FinishAfterDisable.mkv"
    fin_src.write_bytes(b"F" * 4096)
    st_fin = os.lstat(fin_src)
    qb_on.torrents.append({
        "hash": "fin_h", "name": "FinishAfterDisable", "size": 4096,
        "save_path": str(tmp_path / "downloads" / "on"), "content_path": str(dl_fin),
        "completion_on": int(clock.now - 20 * 86400), "amount_left": 0, "state": "uploading", "tags": "",
    })
    qb_on.files_by_hash["fin_h"] = [{"id": 0, "name": "FinishAfterDisable/FinishAfterDisable.mkv", "size": 4096, "priority": 1}]
    fin_job = PendingJob(
        job_id="release_cleanup_finish_after_disable", kind="release_cleanup", title="FinishAfterDisable",
        created_at=clock.now, retry_after=clock.now - 1.0,
        payload={
            "group_id": "fin_after_disable", "server_id": "mid-xs", "server_name": "MainPlex", "plex_deleted": True,
            "media_freed_bytes": 4096, "fallback_transfer_ts": 0.0, "guids": ["tmdb://88777"],
            "covered_paths": [str(fin_src)],
            "files": [{"title": "FinishAfterDisable", "unit_key": "movie:themoviedb:88777", "local_mp_path": str(tmp_path / "media" / "FinishAfterDisable.mkv"), "local_size": 4096, "local_dev": st_fin.st_dev, "section_id": "1", "section_type": "movie", "rating_key": "77", "media_id": 71, "local_part_id": 701, "local_plex_path": str(tmp_path / "media" / "FinishAfterDisable.mkv"), "strm_section_id": "1", "strm_rating_key": "77", "strm_part_id": 702, "strm_path": "/strm/FinishAfterDisable.strm", "history_id": None}],
            "source_specs": [{"src_path": str(fin_src), "downloader": "QB_On", "download_hash": "fin_h", "src_size": 4096, "local_size": 4096, "src_dev": st_fin.st_dev, "src_ino": st_fin.st_ino}],
            "torrent_refs": [["QB_On", "fin_h"]],
        },
    )
    plugin._store.put_job(fin_job)
    qb_off.online = False
    plugin._release.process_due_jobs()
    paused_fin = plugin._store.get_job("release_cleanup_finish_after_disable")
    assert paused_fin is not None and paused_fin.category == "downloader_offline"
    assert "QB_Off" in (paused_fin.last_reason or "") and fin_src.exists()

    # 中途关闭释放开关后下载器恢复上线 -> 仍在清源阶段的任务照常收尾清净
    plugin._release.configure(enabled=False, min_seeding_days=14, release_flag=False)
    qb_off.online = True
    clock.advance(601.0)
    plugin._release.process_due_jobs()
    assert not fin_src.exists() and ("fin_h", False) in qb_on.removed_hashes
    assert plugin._store.get_job("release_cleanup_finish_after_disable") is None

    # 5. 删后清源阶段种子消失（cleanup_release_sources）：绝不误删无主源文件
    st_v = os.lstat(v_src)
    orphan_job = PendingJob(
        job_id="release_cleanup_orphan", kind="release_cleanup", title="VanishMovie", created_at=clock.now,
        payload={
            "group_id": "orphan", "server_id": "mid-xs", "server_name": "MainPlex", "plex_deleted": True,
            "media_freed_bytes": 0, "fallback_transfer_ts": 0.0, "guids": ["tmdb://88200"],
            "covered_paths": [str(v_src)],
            "files": [{"title": "VanishMovie", "unit_key": "movie:themoviedb:88200", "local_mp_path": str(v_dst), "local_size": 3000, "local_dev": st_v.st_dev, "section_id": "1", "section_type": "movie", "rating_key": "20", "media_id": 21, "local_part_id": 201, "local_plex_path": str(v_dst), "strm_section_id": "1", "strm_rating_key": "20", "strm_part_id": 202, "strm_path": "/strm/VanishMovie.strm", "history_id": None}],
            "source_specs": [{"src_path": str(v_src), "downloader": "QB_On", "download_hash": "v_h", "src_size": 3000, "local_size": 3000, "src_dev": st_v.st_dev, "src_ino": st_v.st_ino}],
            "torrent_refs": [["QB_On", "v_h"]],
        },
    )
    plugin._store.put_job(orphan_job)
    assert plugin._release.process_cleanup_job("release_cleanup_orphan") is True
    assert v_src.exists(), "清源阶段关联种子消失不得误删下载源文件"

    # 6. 在线清源阶段新发现未满天数/缺部分整包辅种：拒绝清源与删种，按重试/manual_check 分类保留
    dl_on_c = tmp_path / "downloads" / "on" / "LateCross"
    dl_on_c.mkdir(parents=True)
    lc_src = dl_on_c / "LateCross.mkv"
    lc_src.write_bytes(b"L" * 4096)
    lc_other = dl_on_c / "LateOther.mkv"
    lc_other.write_bytes(b"X" * 4096)
    st_lc = os.lstat(lc_src)
    qb_on.torrents.append({
        "hash": "lc_h", "name": "LateCross", "size": 8192,
        "save_path": str(tmp_path / "downloads" / "on"), "content_path": str(dl_on_c),
        "completion_on": int(clock.now - 1 * 86400), "amount_left": 0, "state": "uploading", "tags": "",
    })
    qb_on.files_by_hash["lc_h"] = [
        {"id": 0, "name": "LateCross/LateCross.mkv", "size": 4096, "priority": 1},
        {"id": 1, "name": "LateCross/LateOther.mkv", "size": 4096, "priority": 1},
    ]
    lc_job = PendingJob(
        job_id="release_cleanup_lc", kind="release_cleanup", title="LateCross", created_at=clock.now,
        payload={
            "group_id": "lc", "server_id": "mid-xs", "server_name": "MainPlex", "plex_deleted": True,
            "media_freed_bytes": 0, "fallback_transfer_ts": 0.0, "guids": ["tmdb://88400"],
            "covered_paths": [str(lc_src)],
            "files": [{"title": "LateCross", "unit_key": "movie:themoviedb:88400", "local_mp_path": str(tmp_path / "media" / "LateCross.mkv"), "local_size": 4096, "local_dev": st_lc.st_dev, "section_id": "1", "section_type": "movie", "rating_key": "40", "media_id": 41, "local_part_id": 401, "local_plex_path": str(tmp_path / "media" / "LateCross.mkv"), "strm_section_id": "1", "strm_rating_key": "40", "strm_part_id": 402, "strm_path": "/strm/LateCross.strm", "history_id": None}],
            "source_specs": [{"src_path": str(lc_src), "downloader": "QB_On", "download_hash": "lc_h", "src_size": 4096, "local_size": 4096, "src_dev": st_lc.st_dev, "src_ino": st_lc.st_ino}],
            "torrent_refs": [["QB_On", "lc_h"]],
        },
    )
    plugin._store.put_job(lc_job)
    assert plugin._release.process_cleanup_job("release_cleanup_lc") is False
    held_unmatured = plugin._store.get_job("release_cleanup_lc")
    assert held_unmatured is not None and held_unmatured.category == "torrent_active" and not held_unmatured.manual_retry_only
    assert lc_src.exists() and ("lc_h", False) not in qb_on.removed_hashes
    # 满期后仍因缺 LateOther.mkv 被整包保护 -> manual_check 且 manual_retry_only=True
    clock.advance(14 * 86400.0)
    assert plugin._release.process_cleanup_job("release_cleanup_lc") is False
    held_pack = plugin._store.get_job("release_cleanup_lc")
    assert held_pack is not None and held_pack.category == "manual_check" and held_pack.manual_retry_only is True
    assert lc_src.exists() and lc_other.exists() and qb_on.unwanted_calls == []
    plugin._store.remove_job("release_cleanup_lc")

    # 8. process_due_jobs 到期批跑多个 release_cleanup 时按服务器合并发 1 条汇总通知
    sent_msgs.clear()
    for idx, (gid, title, rk, guid) in enumerate((("b1", "BatchOne", "61", "tmdb://88601"), ("b2", "BatchTwo", "62", "tmdb://88602"))):
        plugin._store.put_job(
            PendingJob(
                job_id=f"release_cleanup_{gid}", kind="release_cleanup", title=title, media_type="movie",
                created_at=clock.now, retry_after=clock.now - 1.0,
                payload={
                    "group_id": gid, "server_id": "mid-xs", "server_name": "MainPlex", "plex_deleted": True,
                    "media_freed_bytes": 1024 * (idx + 1), "fallback_transfer_ts": 0.0, "guids": [guid],
                    "covered_paths": [],
                    "files": [{"title": title, "unit_key": f"movie:themoviedb:8860{idx + 1}", "local_mp_path": str(tmp_path / "media" / f"{title}.mkv"), "local_size": 1024 * (idx + 1), "local_dev": st_v.st_dev, "section_id": "1", "section_type": "movie", "rating_key": rk, "media_id": 600 + idx, "local_part_id": 700 + idx, "local_plex_path": str(tmp_path / "media" / f"{title}.mkv"), "strm_section_id": "1", "strm_rating_key": rk, "strm_part_id": 800 + idx, "strm_path": f"/strm/{title}.strm", "history_id": None}],
                    "source_specs": [], "torrent_refs": [],
                },
            )
        )
    plugin._release.process_due_jobs()
    assert len(sent_msgs) == 1 and sent_msgs[0]["title"] == "已释放 2 部影视的本地空间"
    assert sent_msgs[0]["rich_content"].fields == []
    assert "媒体库仍可播放 STRM 版本" in sent_msgs[0]["rich_content"].blocks[0].text
    assert sent_msgs[0]["image"] == "https://image.tmdb.org/t/p/w1280/rel.jpg"
    plugin.stop_service()


def test_d2_remote_unmounted_cross_seed_with_cov_fids_on_first_run_and_manual_retry(tmp_path: Path) -> None:
    """回归 D2：远端未挂载路径辅种通过 mpaths 与持久化 cov_fids，首轮释放与半途中断手动续删均正常通过整包校验。"""
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    dl_local = tmp_path / "downloads" / "RemotePack"
    m_show = tmp_path / "media" / "RemoteShow" / "Season 01"
    dl_local.mkdir(parents=True)
    m_show.mkdir(parents=True)
    srcs, dsts = [], []
    for i in (1, 2):
        sf, df = dl_local / f"S01E0{i}.mkv", m_show / f"S01E0{i}.mkv"
        sf.write_bytes(b"R" * 2048)
        os.link(sf, df)
        st = os.lstat(sf)
        srcs.append(sf)
        dsts.append(df)
        insert_transfer_row(
            src=str(sf), dest=str(df), dest_storage="local", type="电视剧",
            title="RemoteShow", year="2024", media_source="themoviedb", media_id="74001",
            seasons="S01", episodes=f"E0{i}", date=old_date,
            src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
            downloader="QB_Local", download_hash="rem_loc",
        )

    ep2_fail = [True]
    deleted_rks: set[str] = set()

    def _eps() -> list[dict[str, Any]]:
        out = []
        for i in (1, 2):
            rk = str(70 + i)
            if rk in deleted_rks:
                continue
            out.append(
                _dup_item(
                    section_id=2, rating_key=70 + i, title=f"Ep{i}", show_title="RemoteShow",
                    season=1, episode=i, grandparent_rating_key=70,
                    guids=[f"tmdb://{74010 + i}"], show_guids=["tmdb://74001"],
                    local_parts=[{"media_id": 70 + i, "part_id": 700 + i, "file": str(dsts[i - 1]), "size": 2048}],
                    strm_parts=[{"media_id": 80 + i, "part_id": 800 + i}],
                )
            )
        return out

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "show":
            return 200, _dup_page("show", _eps())
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 2048}
        if method == "DELETE":
            rk = path.strip("/").split("/")[2]
            if rk == "72" and ep2_fail[0]:
                return 400, {"error": "bad_request"}
            deleted_rks.add(rk)
            dsts[int(rk) - 71].unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    # QB_Remote 指向本机未挂载的远端路径 /unmounted_remote/RemotePack，os.lstat 必然不存在
    qb_local = FakeDownloaderClient(
        torrents=[{"hash": "rem_loc", "name": "RemotePack", "size": 4096, "save_path": str(tmp_path / "downloads"), "content_path": str(dl_local), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"rem_loc": [
            {"id": 0, "name": "RemotePack/S01E01.mkv", "size": 2048, "priority": 1},
            {"id": 1, "name": "RemotePack/S01E02.mkv", "size": 2048, "priority": 1},
        ]},
    )
    qb_remote = FakeDownloaderClient(
        torrents=[{"hash": "rem_xseed", "name": "RemotePack", "size": 4096, "save_path": "/unmounted_remote", "content_path": "/unmounted_remote/RemotePack", "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""}],
        files_by_hash={"rem_xseed": [
            {"id": 10, "name": "RemotePack/S01E01.mkv", "size": 2048, "priority": 1},
            {"id": 11, "name": "RemotePack/S01E02.mkv", "size": 2048, "priority": 1},
        ]},
    )
    srv = PlexServerStatus(
        name="MainPlex", host="http://plex:32400", server_id="s1",
        libraries=[PlexLibraryInfo(id="2", title="TV", type="show", locations=[str(tmp_path / "media"), "/strm"])],
        libraries_synced_at=1.0,
    )
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    rel, _, store, _, _, _, _ = _make_release_stack(
        handler=handler,
        dl_entries={"QB_Local": ("qbittorrent", qb_local, True), "QB_Remote": ("qbittorrent", qb_remote, True)},
        srv_list=[srv],
        endpoints={"MainPlex": ep},
        media_roots=(str(tmp_path / "media"),),
        download_roots=(str(tmp_path / "downloads"),),
        clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7, include_unseeded=False)
    rel.confirm_release(min_seeding_days=7, include_unseeded=False)

    # 1. 首轮：Ep1 成功、Ep2 400 中断 -> 任务持久化包含远端辅种的 cov_fids 与 covered_paths
    rel.run_cycle(trigger="manual")
    jobs = store.list_jobs(kinds=frozenset({"release_cleanup"}))
    assert len(jobs) == 1
    assert ["QB_Remote", "rem_xseed", [10, 11]] in jobs[0].payload["cov_fids"]
    assert "/unmounted_remote/RemotePack/S01E01.mkv" in jobs[0].payload["covered_paths"]
    assert not dsts[0].exists() and dsts[1].exists()

    # 2. 解除 400 后手动续删 -> 经 cov_fids + covered_paths 通过删前门禁并整包清掉本地与远端辅种
    ep2_fail[0] = False
    assert rel.process_cleanup_job(jobs[0].job_id, allow_resume_plex_delete=True) is True
    assert not dsts[1].exists() and all(not s.exists() for s in srcs)
    assert ("rem_loc", False) in qb_local.removed_hashes
    assert ("rem_xseed", False) in qb_remote.removed_hashes
    assert store.get_job(jobs[0].job_id) is None


def test_manual_release_preserves_trigger_and_shows_offline_wait_until_recovery(tmp_path: Path) -> None:
    """下载器离线时点击确认保留 manual 触发并展示等待原因，恢复后重试或下轮周期均沿用 manual 完成释放。"""
    clock = FakeClock(1766700000.0)
    d10 = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    # 两部电影分别覆盖「点击立即重试恢复」与「下载器查询抛错后下轮周期自动恢复」
    dl1 = tmp_path / "downloads" / "on" / "OfflineOne"
    dl2 = tmp_path / "downloads" / "on" / "OfflineTwo"
    m1 = tmp_path / "media" / "OfflineOne (2024)"
    m2 = tmp_path / "media" / "OfflineTwo (2024)"
    for p in (dl1, dl2, m1, m2):
        p.mkdir(parents=True)
    src1, dst1 = dl1 / "OfflineOne.mkv", m1 / "OfflineOne.mkv"
    src2, dst2 = dl2 / "OfflineTwo.mkv", m2 / "OfflineTwo.mkv"
    src1.write_bytes(b"A" * 4096)
    os.link(src1, dst1)
    src2.write_bytes(b"B" * 4096)
    os.link(src2, dst2)
    st1, st2 = os.lstat(src1), os.lstat(src2)
    insert_transfer_row(
        src=str(src1), dest=str(dst1), dest_storage="local", type="电影", title="OfflineOne", year="2024",
        media_source="themoviedb", media_id="99101", date=d10,
        src_fileitem={"size": st1.st_size, "fileid": f"{st1.st_dev}:{st1.st_ino}"},
        downloader="QB_On", download_hash="off_h1",
    )
    insert_transfer_row(
        src=str(src2), dest=str(dst2), dest_storage="local", type="电影", title="OfflineTwo", year="2024",
        media_source="themoviedb", media_id="99102", date=d10,
        src_fileitem={"size": st2.st_size, "fileid": f"{st2.st_dev}:{st2.st_ino}"},
        downloader="QB_On", download_hash="off_h2",
    )

    active_rks: set[str] = {"991"}
    deleted_rks: set[str] = set()
    triggers_seen: list[str] = []

    def _movie_dup(rk: int, title: str, tmdb: str, dst: Path, mid: int, lpid: int, spid: int) -> dict[str, Any]:
        return _dup_item(
            section_id=1, rating_key=rk, title=title, year=2024, guids=[f"tmdb://{tmdb}"],
            local_parts=[{"media_id": mid, "part_id": lpid, "file": str(dst), "size": 4096}],
            strm_parts=[{"media_id": mid + 10, "part_id": spid}],
        )

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "mid-off"}}
        if path == "/library/sections":
            return 200, {"MediaContainer": {"Directory": [{"key": "1", "title": "Movies", "type": "movie", "Location": [{"path": str(tmp_path / "media")}, {"path": "/strm"}]}]}}
        if path == "/status/sessions":
            return 200, {"MediaContainer": {"Metadata": []}}
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "movie":
            items = []
            if "991" in active_rks and "991" not in deleted_rks:
                items.append(_movie_dup(991, "OfflineOne", "99101", dst1, 1, 9911, 9912))
            if "992" in active_rks and "992" not in deleted_rks:
                items.append(_movie_dup(992, "OfflineTwo", "99102", dst2, 2, 9921, 9922))
            return 200, _dup_page("movie", items)
        if path == "/cirvel/api/v1/strm/check":
            trig = str(body["trigger"])
            triggers_seen.append(trig)
            # 模拟静默时段：只有 manual 触发能放行，scheduled 会被 429 quiet_hours 挡住
            if trig != "manual":
                return 429, {"error": "quiet_hours", "message": "非维护时段"}, {"Retry-After": "900"}
            return 200, {"status": "usable", "size": 4096}
        if method == "DELETE":
            rk = path.strip("/").split("/")[2]
            deleted_rks.add(rk)
            (dst1 if rk == "991" else dst2).unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb_on = FakeDownloaderClient(
        torrents=[
            {"hash": "off_h1", "name": "OfflineOne", "size": 4096, "save_path": str(tmp_path / "downloads" / "on"), "content_path": str(dl1), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "off_h2", "name": "OfflineTwo", "size": 4096, "save_path": str(tmp_path / "downloads" / "on"), "content_path": str(dl2), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "off_h1": [{"id": 0, "name": "OfflineOne/OfflineOne.mkv", "size": 4096, "priority": 1}],
            "off_h2": [{"id": 0, "name": "OfflineTwo/OfflineTwo.mkv", "size": 4096, "priority": 1}],
        },
        online=True,
    )
    qb_off = FakeDownloaderClient(torrents=[], files_by_hash={}, online=False)
    helper = FakeDownloaderHelper({"QB_On": ("qbittorrent", qb_on, True), "QB_Off": ("qbittorrent", qb_off, True)})
    helper_broken = [False]

    def _helper_factory():
        if helper_broken[0]:
            raise RuntimeError("boom")
        return helper

    def _ms_helper():
        sec = SimpleNamespace(key="1", title="Movies", type="movie", locations=[str(tmp_path / "media"), "/strm"])
        inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier="mid-off"), _libraries=[sec])
        conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK"})
        svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
        return SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})

    dl = DownloaderClient(
        helper_factory=_helper_factory,
        remove_torrents_fn=lambda **kw: qb_on.delete_torrents(delete_file=kw["delete_file"], ids=kw["hashs"]),
    )
    plugin, _, _, sched = make_plugin(
        handler, clock=clock, downloader_client=dl,
        ms_helper_factory=_ms_helper, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None),
    )
    plugin.init_plugin({
        "enabled": True, "plugin_key": "k" * 48,
        "linked_cleanup_enabled": False,
        "release_local_enabled": True,
        "release_local_min_days": 7,
    })

    # 1. 下载器 QB_Off 离线时点击确认 -> 不丢 manual 标记，且状态页可见 downloader_offline 等待原因
    sched.clear()
    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7, include_unseeded=False)))
    first_created = clock.now
    next(fn for jid, fn, _, _ in sched if jid == JOB_ID_RELEASE_MANUAL)()
    assert dst1.exists() and src1.exists()
    job = plugin._store.get_job(JOB_ID_RELEASE_MANUAL)
    assert job is not None and job.kind == "release_run"
    assert job.payload.get("trigger") == "manual"
    assert job.category == "downloader_offline" and "QB_Off" in (job.last_reason or "")
    assert job.retry_after == first_created + 600.0

    st = plugin.get_status()
    assert any(t.job_id == JOB_ID_RELEASE_MANUAL and t.category == "downloader_offline" for t in st.linked_cleanup.tasks)
    att = next(a for a in st.linked_cleanup.attention_items if a.item_id == f"task:{JOB_ID_RELEASE_MANUAL}")
    assert att.title == "自动释放本地" and att.category == "downloader_offline" and att.retryable is True
    assert "QB_Off" in att.reason

    # 离线期间周期轮经过不冲掉 manual 标记与原创建时间
    clock.advance(300.0)
    plugin._release.run_cycle(trigger="scheduled")
    job_still = plugin._store.get_job(JOB_ID_RELEASE_MANUAL)
    assert job_still is not None and job_still.payload.get("trigger") == "manual"
    assert job_still.created_at == first_created

    # 2. QB_Off 恢复上线后点状态页「立即重试」-> 沿用 manual 通过静默时段完成释放并清除待办
    qb_off.online = True
    sched.clear()
    assert plugin.api_retry_task(CleanupTaskActionRequest(task_id=att.item_id)).success is True
    next(fn for jid, fn, _, _ in sched if jid == JOB_ID_RELEASE_MANUAL)()
    assert triggers_seen == ["manual"]
    assert not dst1.exists() and not src1.exists() and ("off_h1", False) in qb_on.removed_hashes
    assert plugin._store.get_job(JOB_ID_RELEASE_MANUAL) is None
    st_after = plugin.get_status()
    assert not any(t.job_id == JOB_ID_RELEASE_MANUAL for t in st_after.linked_cleanup.tasks)
    assert not any(a.item_id == f"task:{JOB_ID_RELEASE_MANUAL}" for a in st_after.linked_cleanup.attention_items)

    # 3. inspect_all 抛 DownloaderQueryError 时点击确认 -> 同样保留 manual 与离线原因；恢复后下轮周期自动沿用 manual 完成
    active_rks.add("992")
    helper_broken[0] = True
    sched.clear()
    asyncio.run(plugin.api_release_confirm(ReleaseConfirmRequest(min_seeding_days=7, include_unseeded=False)))
    next(fn for jid, fn, _, _ in sched if jid == JOB_ID_RELEASE_MANUAL)()
    assert dst2.exists() and src2.exists()
    err_job = plugin._store.get_job(JOB_ID_RELEASE_MANUAL)
    assert err_job is not None and err_job.category == "downloader_offline"
    assert err_job.payload.get("trigger") == "manual" and "下载器" in (err_job.last_reason or "")
    assert any(a.item_id == f"task:{JOB_ID_RELEASE_MANUAL}" and a.category == "downloader_offline" for a in plugin.get_status().linked_cleanup.attention_items)

    helper_broken[0] = False
    clock.advance(601.0)
    plugin._release.run_cycle(trigger="scheduled")
    assert triggers_seen[-1] == "manual"
    assert not dst2.exists() and not src2.exists() and ("off_h2", False) in qb_on.removed_hashes
    assert plugin._store.get_job(JOB_ID_RELEASE_MANUAL) is None

    # 4. 纯周期触发遇离线不误升为 manual，且普通 429 续跑（last_reason=None）不冒出到状态页等待列表
    qb_off.online = False
    plugin._release.run_cycle(trigger="scheduled")
    sched_off = plugin._store.get_job(JOB_ID_RELEASE_MANUAL)
    assert sched_off is not None and sched_off.payload.get("trigger") == "scheduled"
    assert sched_off.category == "downloader_offline" and "QB_Off" in (sched_off.last_reason or "")

    qb_off.online = True
    deleted_rks.discard("992")
    dl2.mkdir(parents=True, exist_ok=True)
    m2.mkdir(parents=True, exist_ok=True)
    src2.write_bytes(b"B" * 4096)
    os.link(src2, dst2)
    qb_on.torrents.append({
        "hash": "off_h2", "name": "OfflineTwo", "size": 4096,
        "save_path": str(tmp_path / "downloads" / "on"), "content_path": str(dl2),
        "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": "",
    })
    plugin._release.run_cycle(trigger="scheduled")
    assert triggers_seen[-1] == "scheduled"
    assert dst2.exists() and src2.exists()
    job_429 = plugin._store.get_job(JOB_ID_RELEASE_429)
    assert job_429 is not None and job_429.last_reason is None
    st_429 = plugin.get_status()
    assert not any(t.job_id == JOB_ID_RELEASE_429 for t in st_429.linked_cleanup.tasks)
    assert not any(a.item_id == f"task:{JOB_ID_RELEASE_429}" for a in st_429.linked_cleanup.attention_items)
    plugin.stop_service()


def test_same_item_show_guids_without_mediaserver_sync_and_duplicates_error_attentions(tmp_path: Path) -> None:
    """
    /cirvel/api/v1/strm/duplicates 端到端回归：
    1. 同条目剧集直接带 show_guids，在 mediaserveritem 完全为空且片名不同、复制整理（无硬链接）时，
       仍能命中整理历史认领种子完成释放，并将父剧外部编号交给 Notifier 二级补图；
    2. 新落盘 release_cleanup 不含 strm_path 冗余键，且兼容含旧 strm_path 键的存量任务续删；
    3. 503 snapshot_building 仅记入预览说明且不写永久告警；401/403/404 在预览仅写 notes、
       在 run_cycle 发出对应配置告警；修好配置后即使候选库为空（200 items=[]）也能自动清除旧告警。
    """
    clock = FakeClock(1766700000.0)
    old_date = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock.now - 10 * 86400))

    dl_dir = tmp_path / "downloads" / "BetweenTides"
    m_dir = tmp_path / "media" / "Between Tides (2025)" / "Season 01"
    dl_dir.mkdir(parents=True)
    m_dir.mkdir(parents=True)
    src = dl_dir / "Between.Tides.S01E01.mkv"
    dst = m_dir / "Between.Tides.S01E01.mkv"
    src.write_bytes(b"T" * 4096)
    dst.write_bytes(b"T" * 4096)  # copy 模式：无硬链接，必须凭 show_guids 命中整理历史
    st = os.lstat(src)
    hid = insert_transfer_row(
        src=str(src), dest=str(dst), dest_storage="local", mode="copy", type="电视剧",
        title="中文译名完全不同", year="2025", media_source="tvdb", media_id="81189",
        seasons="S01", episodes="E01", date=old_date,
        src_fileitem={"size": st.st_size, "fileid": f"{st.st_dev}:{st.st_ino}"},
        downloader="QB1", download_hash="bt_h1",
    )

    dup_mode = ["ok"]
    deleted = [False]
    recorded_jobs: list[dict[str, Any]] = []

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/cirvel/health":
            return (200, {"ok": True}) if dup_mode[0] == "404_outdated" else (404, {})
        if path == "/cirvel/api/v1/strm/duplicates":
            m = dup_mode[0]
            if m == "503_snapshot":
                return 503, {"error": "snapshot_building"}
            if m == "401_admin":
                return 401, {"error": "admin_required"}
            if m == "403_unclaimed":
                return 403, {"error": "unclaimed"}
            if m == "403_secure":
                return 403, {"error": "secure_required"}
            if m in {"404_outdated", "404_native"}:
                return 404, {"error": "not_found"}
            if m == "empty" or deleted[0] or query.get("media_type") != "show":
                return 200, _dup_page(str(query.get("media_type") or "show"), [])
            return 200, _dup_page(
                "show",
                [
                    _dup_item(
                        section_id=2, rating_key=1055, title="Pilot", show_title="Between Tides",
                        year=2025, season=1, episode=1, grandparent_rating_key=1001,
                        guids=["tmdb://500101", "tvdb://900101"],
                        show_guids=["imdb://tt1234567", "tmdb://1396", "tvdb://81189"],
                        local_parts=[{"media_id": 2055, "part_id": 3055, "file": str(dst), "size": 4096}],
                        strm_parts=[{"media_id": 2056, "part_id": 3056}],
                    )
                ],
            )
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 4096}
        if method == "DELETE" and path == "/library/metadata/1055/media/2055":
            deleted[0] = True
            dst.unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[{
            "hash": "bt_h1", "name": "BetweenTides", "size": 4096,
            "save_path": str(tmp_path / "downloads"), "content_path": str(dl_dir),
            "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": "",
        }],
        files_by_hash={"bt_h1": [{"id": 0, "name": "BetweenTides/Between.Tides.S01E01.mkv", "size": 4096, "priority": 1}]},
    )
    srv = PlexServerStatus(
        name="MainPlex", host="http://cirvel:32400", server_id="s1",
        libraries=[PlexLibraryInfo(id="2", title="TV", type="show", locations=[str(tmp_path / "media")])],
        libraries_synced_at=1.0,
    )
    ep = PlexServerEndpoint("MainPlex", "http://cirvel:32400", "ADMIN_TOK")
    rel, _, store, _, _, sent_msgs, _ = _make_release_stack(
        handler=handler,
        dl_entries={"QB1": ("qbittorrent", qb, True)},
        srv_list=[srv],
        endpoints={"MainPlex": ep},
        media_roots=(str(tmp_path / "media"),),
        download_roots=(str(tmp_path / "downloads"),),
        clock=clock,
        delete_notify=True,
    )
    obtain_calls: list[dict[str, Any]] = []
    rel._notifier._obtain_img = lambda **kw: (obtain_calls.append(kw), "https://image.tmdb.org/t/p/w1280/show.jpg")[1]
    orig_put_job = store.put_job

    def _spy_put_job(job: Any) -> None:
        if job.kind == "release_cleanup":
            recorded_jobs.append(job.model_dump(mode="json"))
        orig_put_job(job)

    store.put_job = _spy_put_job  # type: ignore[method-assign]
    rel.configure(enabled=True, min_seeding_days=7, include_unseeded=False)
    rel.confirm_release(min_seeding_days=7, include_unseeded=False)

    # 1. 同条目剧集（零 MediaServerItem）：经 show_guids 命中整理历史并补图完成释放，且任务载荷无 strm_path
    rel.run_cycle(trigger="manual")
    assert not dst.exists() and not src.exists()
    assert qb.removed_hashes == [("bt_h1", False)]
    assert fetch_transfer_by_id(hid) is None
    assert recorded_jobs and all(
        "strm_path" not in f and all("strm_path" not in sc for sc in f.get("strm_candidates") or ())
        for j in recorded_jobs
        for f in j["payload"]["files"]
    )
    assert len(sent_msgs) == 1 and sent_msgs[0]["image"] == "https://image.tmdb.org/t/p/w1280/show.jpg"
    assert len(obtain_calls) == 1 and str(obtain_calls[0].get("mediaid")) == "1396"

    # 2. 503 snapshot_building：预览展示清晰中文说明，run_cycle 不写永久配置告警
    dup_mode[0] = "503_snapshot"
    rel.build_preview_snapshot(7)
    prev_503 = rel.get_preview(min_seeding_days=7)
    assert any("Cirvel 正在建立媒体库快照，请稍后重试" in n for n in prev_503.skipped_notes)
    rel.run_cycle(trigger="scheduled")
    assert store.list_attention() == []

    # 3. 401/403/404 配置阻断：预览只写 skipped_notes 不落告警；run_cycle 写入对应配置告警
    cases = [
        ("401_admin", "release_admin_required", "admin_required", "管理员令牌"),
        ("403_unclaimed", "release_unclaimed", "manual_check", "认领"),
        ("403_secure", "release_secure_required", "manual_check", "HTTPS"),
        ("404_outdated", "release_unsupported_server", "manual_check", "升级"),
        ("404_native", "release_unsupported_server", "manual_check", "原生 Plex"),
    ]
    for mode_key, exp_id, exp_cat, exp_word in cases:
        store.clear_attention(
            "release_admin_required",
            "release_unclaimed",
            "release_secure_required",
            "release_unsupported_server",
        )
        dup_mode[0] = mode_key
        rel.build_preview_snapshot(7)
        prev = rel.get_preview(min_seeding_days=7)
        assert any(exp_word in n for n in prev.skipped_notes)
        assert store.list_attention() == []

        rel.run_cycle(trigger="scheduled")
        att = next(a for a in store.list_attention() if a.item_id == exp_id)
        assert att.category == exp_cat and att.retryable is True and exp_word in att.reason

    # 4. 配置恢复后即使候选库为空（200 items=[]、未进入 check_strm）也自动清除所有旧配置告警
    dup_mode[0] = "empty"
    rel.run_cycle(trigger="scheduled")
    assert store.list_attention() == []


def test_hr_groups_do_not_starve_trailing_group_and_submount_dev_mismatch_blocks_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    1. 前排 55 个 H&R 保护组（未发远端 STRM 核验）不消耗 50 组探测名额，尾部的可释放组同轮立即被核验并释放；
    2. check_path_gone 与 _check_local_files_gone 在父目录或空挂载点 st_dev 不匹配时一律返回 unreadable，
       删超时后子挂载/磁盘掉线绝不误判已删进而误删下载源与种子。
    """
    from app.plugins.cirvel import store as store_mod
    from app.plugins.cirvel.store import check_path_gone

    # --- 场景 1：55 个 H&R 组不饿死第 56 个可释放组 ---
    clock = FakeClock(1766700000.0)
    media_root = tmp_path / "media"
    dl_root = tmp_path / "downloads"
    media_root.mkdir()
    dl_root.mkdir()

    torrents: list[dict[str, Any]] = []
    files_by_hash: dict[str, list[dict[str, Any]]] = {}
    dup_items: list[dict[str, Any]] = []
    dst_by_rk: dict[str, Path] = {}

    for i in range(56):
        is_hr = i < 55
        name = f"Movie{i:02d}"
        dl_dir = dl_root / name
        m_dir = media_root / name
        dl_dir.mkdir()
        m_dir.mkdir()
        src_f = dl_dir / f"{name}.mkv"
        src_f.write_bytes(b"X" * 2048)
        dst_f = m_dir / f"{name}.mkv"
        os.link(src_f, dst_f)
        h = f"h_{i:02d}"
        torrents.append(
            {
                "hash": h,
                "name": name,
                "size": 2048,
                "save_path": str(dl_root),
                "content_path": str(dl_dir),
                # H&R 组更早完成，排在列表最前
                "completion_on": int(clock.now - (30 - (0 if is_hr else 10)) * 86400 + i),
                "amount_left": 0,
                "state": "uploading",
                "tags": "H&R" if is_hr else "",
            }
        )
        files_by_hash[h] = [{"id": 0, "name": f"{name}/{name}.mkv", "size": 2048, "priority": 1}]
        rk = 1000 + i
        dst_by_rk[str(rk)] = dst_f
        dup_items.append(
            _dup_item(
                section_id=1,
                rating_key=rk,
                title=name,
                year=2024,
                guids=[f"tmdb://{50000 + i}"],
                local_parts=[{"media_id": 2000 + i, "part_id": 3000 + i, "file": str(dst_f), "size": 2048}],
                strm_parts=[{"media_id": 4000 + i, "part_id": 5000 + i}],
            )
        )

    checked_parts: list[int] = []
    deleted_rks: set[str] = set()

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/cirvel/api/v1/strm/duplicates":
            mt = str(query.get("media_type") or "movie")
            return 200, _dup_page(mt, dup_items if mt == "movie" else [])
        if path == "/cirvel/api/v1/strm/check":
            checked_parts.append(int(body["local_part_id"]))
            return 200, {"status": "usable", "size": 2048}
        if method == "DELETE":
            rk = path.strip("/").split("/")[2]
            deleted_rks.add(rk)
            dst_by_rk[rk].unlink(missing_ok=True)
            return 200, ""
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(torrents=torrents, files_by_hash=files_by_hash)
    srv = PlexServerStatus(
        name="MainPlex",
        host="http://cirvel:32400",
        server_id="s1",
        libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(media_root)])],
        libraries_synced_at=1.0,
    )
    ep = PlexServerEndpoint("MainPlex", "http://cirvel:32400", "ADMIN_TOK")
    rel, _, store, _, _, _, _ = _make_release_stack(
        handler=handler,
        dl_entries={"QB1": ("qbittorrent", qb, True)},
        srv_list=[srv],
        endpoints={"MainPlex": ep},
        media_roots=(str(media_root),),
        download_roots=(str(dl_root),),
        clock=clock,
    )
    rel.configure(enabled=True, min_seeding_days=7, include_unseeded=False)
    rel.confirm_release(min_seeding_days=7, include_unseeded=False)
    rel.run_cycle(trigger="scheduled")

    # 前 55 个 H&R 组未进入远端核验，第 56 个（Movie55）同轮直接释放
    assert checked_parts == [3055]
    assert deleted_rks == {"1055"}
    assert not dst_by_rk["1055"].exists()
    assert not (dl_root / "Movie55" / "Movie55.mkv").exists()
    assert qb.removed_hashes == [("h_55", False)]
    assert all(dst_by_rk[str(1000 + i)].exists() for i in range(55))

    # --- 场景 2：删除超时后异 st_dev 空挂载点或非空父目录下子挂载掉线 -> unreadable，绝不清源 ---
    mount_parent = tmp_path / "mnt"
    submount = mount_parent / "movies"
    other_dir = mount_parent / "other"
    submount.mkdir(parents=True)
    other_dir.mkdir(parents=True)
    real_dev = os.stat(submount).st_dev
    fake_offline_dev = real_dev + 999

    # 2a. 空挂载点 st_dev 不匹配 -> 无论 allow_empty_root 真假均返回 unreadable
    missing_in_sub = str(submount / "Ghost (2024)" / "Ghost.mkv")
    assert check_path_gone(missing_in_sub, roots=(str(submount),), allow_empty_root=False, expected_dev=fake_offline_dev) == "unreadable"
    assert check_path_gone(missing_in_sub, roots=(str(submount),), allow_empty_root=True, expected_dev=fake_offline_dev) == "unreadable"
    # 同设备号空目录仍正常判 gone
    assert check_path_gone(missing_in_sub, roots=(str(submount),), allow_empty_root=False, expected_dev=real_dev) == "gone"

    # 2b. 父目录 /mnt 非空（含 other/），子挂载 /mnt/movies 已卸载成 /mnt 同设备空目录或已不存在 -> expected_dev 不符必判 unreadable
    assert check_path_gone(missing_in_sub, roots=(str(mount_parent),), allow_empty_root=False, expected_dev=fake_offline_dev) == "unreadable"
    submount.rmdir()
    assert check_path_gone(missing_in_sub, roots=(str(mount_parent),), allow_empty_root=False, expected_dev=fake_offline_dev) == "unreadable"

    # 2c. 端到端：Plex DELETE 超时后本地盘掉线（目录 st_dev 变更），复核返回 unreadable 且保留下载源与种子
    dl_to = tmp_path / "dl_timeout" / "TimeoutFilm"
    media_to = tmp_path / "media_timeout" / "TimeoutFilm"
    dl_to.mkdir(parents=True)
    media_to.mkdir(parents=True)
    src_to = dl_to / "TimeoutFilm.mkv"
    src_to.write_bytes(b"T" * 4096)
    dst_to = media_to / "TimeoutFilm.mkv"
    os.link(src_to, dst_to)
    orig_dev = os.stat(dst_to).st_dev

    def timeout_handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/cirvel/api/v1/strm/duplicates":
            mt = str(query.get("media_type") or "movie")
            if mt != "movie":
                return 200, _dup_page(mt, [])
            return 200, _dup_page(
                mt,
                [
                    _dup_item(
                        section_id=1,
                        rating_key=9001,
                        title="TimeoutFilm",
                        year=2024,
                        guids=["tmdb://99001"],
                        local_parts=[{"media_id": 9101, "part_id": 9201, "file": str(dst_to), "size": 4096}],
                        strm_parts=[{"media_id": 9102, "part_id": 9202}],
                    )
                ],
            )
        if path == "/cirvel/api/v1/strm/check":
            return 200, {"status": "usable", "size": 4096}
        if method == "DELETE":
            # 模拟连接超时且随后本地盘卸载（文件从视图消失）
            dst_to.unlink()
            import requests

            raise requests.exceptions.ReadTimeout("plex timeout")
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb_to = FakeDownloaderClient(
        torrents=[
            {
                "hash": "h_to",
                "name": "TimeoutFilm",
                "size": 4096,
                "save_path": str(tmp_path / "dl_timeout"),
                "content_path": str(dl_to),
                "completion_on": int(clock.now - 15 * 86400),
                "amount_left": 0,
                "state": "uploading",
                "tags": "",
            }
        ],
        files_by_hash={"h_to": [{"id": 0, "name": "TimeoutFilm/TimeoutFilm.mkv", "size": 4096, "priority": 1}]},
    )
    srv_to = PlexServerStatus(
        name="MainPlex",
        host="http://cirvel:32400",
        server_id="s_to",
        libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=[str(tmp_path / "media_timeout")])],
        libraries_synced_at=1.0,
    )
    rel_to, _, store_to, _, _, _, _ = _make_release_stack(
        handler=timeout_handler,
        dl_entries={"QB1": ("qbittorrent", qb_to, True)},
        srv_list=[srv_to],
        endpoints={"MainPlex": ep},
        media_roots=(str(tmp_path / "media_timeout"),),
        download_roots=(str(tmp_path / "dl_timeout"),),
        clock=clock,
    )
    rel_to.configure(enabled=True, min_seeding_days=7, include_unseeded=False)
    rel_to.confirm_release(min_seeding_days=7, include_unseeded=False)
    rel_to.run_cycle(trigger="manual")

    jobs = store_to.list_jobs(kinds=frozenset({"release_cleanup"}))
    assert len(jobs) == 1 and jobs[0].payload["plex_deleted"] is False
    assert src_to.exists() and qb_to.removed_hashes == []

    # 复核期间模拟挂载点已掉线到不同设备（_probe_dir 返回异 dev）
    orig_probe = store_mod._probe_dir
    monkeypatch.setattr(
        store_mod,
        "_probe_dir",
        lambda path: (orig_probe(path)[0], orig_dev + 777) if orig_probe(path)[0] in {"empty", "nonempty"} else orig_probe(path),
    )
    clock.advance(60.0)
    assert rel_to.process_cleanup_job(jobs[0].job_id) is False
    assert src_to.exists(), "异 st_dev 掉盘复核绝不能误删下载源文件"
    assert qb_to.removed_hashes == [], "异 st_dev 掉盘复核绝不能误删种子"
    stuck = store_to.get_job(jobs[0].job_id)
    assert stuck is not None and stuck.category == "disk_offline"


def test_keep_local_immediate_persistence_preview_filtering_legacy_backfill_and_single_restore(tmp_path: Path) -> None:
    """
    POST /release/keep 与保留本地完整契约：
    1. POST /release/keep 路由已注册、分身实例拒绝、默认预览 limit 提升至 500；
    2. 立即持久化 kept_unit_keys 与 kept_items，不翻转 confirmed、不入队 release_run；
    3. 内存就绪预览即时剔除已保留条目（含 seeding_groups），传裸 unit_keys 自动补齐预览元数据，重复保留不产生副本；
    4. restore_kept 支持单条撤销与部分撤销并同步更新 kept_unit_keys/kept_items；
    5. 兼容 v0.1.0 仅有 kept_unit_keys 的旧状态：先返回可读兜底展示项，预览扫描命中后自动回填真实元数据。
    """
    clock = FakeClock(1766700000.0)
    m_root = tmp_path / "media"
    dl_root = tmp_path / "downloads"
    for name in ("KeepMovie", "ReleaseMovie", "SeedingMovie", "KeepShow"):
        (m_root / name).mkdir(parents=True)
        (dl_root / name).mkdir(parents=True)

    f_keep_m = m_root / "KeepMovie" / "KeepMovie.mkv"
    s_keep_m = dl_root / "KeepMovie" / "KeepMovie.mkv"
    s_keep_m.write_bytes(b"A" * 4096)
    os.link(s_keep_m, f_keep_m)

    f_rel_m = m_root / "ReleaseMovie" / "ReleaseMovie.mkv"
    s_rel_m = dl_root / "ReleaseMovie" / "ReleaseMovie.mkv"
    s_rel_m.write_bytes(b"B" * 3072)
    os.link(s_rel_m, f_rel_m)

    f_seed_m = m_root / "SeedingMovie" / "SeedingMovie.mkv"
    s_seed_m = dl_root / "SeedingMovie" / "SeedingMovie.mkv"
    s_seed_m.write_bytes(b"C" * 2048)
    os.link(s_seed_m, f_seed_m)

    f_ep1 = m_root / "KeepShow" / "S01E01.mkv"
    s_ep1 = dl_root / "KeepShow" / "S01E01.mkv"
    s_ep1.write_bytes(b"D" * 5120)
    os.link(s_ep1, f_ep1)

    f_ep2 = m_root / "KeepShow" / "S01E02.mkv"
    s_ep2 = dl_root / "KeepShow" / "S01E02.mkv"
    s_ep2.write_bytes(b"E" * 5120)
    os.link(s_ep2, f_ep2)

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "movie":
            return 200, _dup_page("movie", [
                _dup_item(
                    section_id=1, rating_key=10, title="KeepMovie", year=2020, guids=["tmdb://91001"],
                    local_parts=[{"media_id": 100, "part_id": 101, "file": str(f_keep_m), "size": 4096}],
                    strm_parts=[{"media_id": 102, "part_id": 103, "file": "/strm/KeepMovie.strm"}],
                ),
                _dup_item(
                    section_id=1, rating_key=20, title="ReleaseMovie", year=2021, guids=["tmdb://91002"],
                    local_parts=[{"media_id": 200, "part_id": 201, "file": str(f_rel_m), "size": 3072}],
                    strm_parts=[{"media_id": 202, "part_id": 203, "file": "/strm/ReleaseMovie.strm"}],
                ),
                _dup_item(
                    section_id=1, rating_key=30, title="SeedingMovie", year=2022, guids=["tmdb://91003"],
                    local_parts=[{"media_id": 300, "part_id": 301, "file": str(f_seed_m), "size": 2048}],
                    strm_parts=[{"media_id": 302, "part_id": 303, "file": "/strm/SeedingMovie.strm"}],
                ),
            ])
        if path == "/cirvel/api/v1/strm/duplicates" and query.get("media_type") == "show":
            return 200, _dup_page("show", [
                _dup_item(
                    section_id=2, rating_key=41, title="Ep1", show_title="KeepShow", grandparent_rating_key=40,
                    year=2023, season=1, episode=1, guids=["tmdb://92001"], show_guids=["tmdb://92000"],
                    local_parts=[{"media_id": 410, "part_id": 411, "file": str(f_ep1), "size": 5120}],
                    strm_parts=[{"media_id": 412, "part_id": 413, "file": "/strm/KeepShow/S01E01.strm"}],
                ),
                _dup_item(
                    section_id=2, rating_key=42, title="Ep2", show_title="KeepShow", grandparent_rating_key=40,
                    year=2023, season=1, episode=2, guids=["tmdb://92002"], show_guids=["tmdb://92000"],
                    local_parts=[{"media_id": 420, "part_id": 421, "file": str(f_ep2), "size": 5120}],
                    strm_parts=[{"media_id": 422, "part_id": 423, "file": "/strm/KeepShow/S01E02.strm"}],
                ),
            ])
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    qb = FakeDownloaderClient(
        torrents=[
            {"hash": "h_km", "name": "KeepMovie", "size": 4096, "save_path": str(dl_root), "content_path": str(dl_root / "KeepMovie"), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "h_rm", "name": "ReleaseMovie", "size": 3072, "save_path": str(dl_root), "content_path": str(dl_root / "ReleaseMovie"), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "h_sm", "name": "SeedingMovie", "size": 2048, "save_path": str(dl_root), "content_path": str(dl_root / "SeedingMovie"), "completion_on": int(clock.now - 2 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
            {"hash": "h_ks", "name": "KeepShow", "size": 10240, "save_path": str(dl_root), "content_path": str(dl_root / "KeepShow"), "completion_on": int(clock.now - 10 * 86400), "amount_left": 0, "state": "uploading", "tags": ""},
        ],
        files_by_hash={
            "h_km": [{"id": 0, "name": "KeepMovie/KeepMovie.mkv", "size": 4096, "priority": 1}],
            "h_rm": [{"id": 0, "name": "ReleaseMovie/ReleaseMovie.mkv", "size": 3072, "priority": 1}],
            "h_sm": [{"id": 0, "name": "SeedingMovie/SeedingMovie.mkv", "size": 2048, "priority": 1}],
            "h_ks": [
                {"id": 0, "name": "KeepShow/S01E01.mkv", "size": 5120, "priority": 1},
                {"id": 1, "name": "KeepShow/S01E02.mkv", "size": 5120, "priority": 1},
            ],
        },
    )
    dl_client = DownloaderClient(
        helper_factory=lambda: FakeDownloaderHelper({"QB1": ("qbittorrent", qb, True)}),
        remove_torrents_fn=lambda **kw: qb.delete_torrents(delete_file=False, ids=kw["hashs"]),
    )
    sec1 = SimpleNamespace(key="1", title="Movies", type="movie", locations=[str(m_root), "/strm"])
    sec2 = SimpleNamespace(key="2", title="Shows", type="show", locations=[str(m_root), "/strm"])
    inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier="s1"), _libraries=[sec1, sec2])
    conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK"})
    svc = ServiceInfo(name="MainPlex", type="plex", instance=inst, config=conf)
    ms_helper = lambda: SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})

    plugin, _, store, sched = make_plugin(
        handler, clock=clock, downloader_client=dl_client, ms_helper_factory=ms_helper,
    )
    plugin._parse_directories = lambda: ((str(m_root),), (str(dl_root),), ())
    plugin.init_plugin({
        "enabled": True,
        "plugin_key": "k" * 48,
        "release_local_enabled": True,
        "release_local_min_days": 7,
        "release_local_include_unseeded": False,
    })

    # 1. 路由注册与默认 limit=500 + 分身保护
    routes = {(r["path"], tuple(r["methods"])) for r in plugin.get_api()}
    assert ("/release/keep", ("POST",)) in routes
    import inspect
    assert inspect.signature(ReleaseLocal.get_preview).parameters["limit"].default == 500
    assert inspect.signature(plugin.api_release_preview).parameters["limit"].default.default == 500

    plugin.is_clone = True
    clone_res = asyncio.run(plugin.api_release_keep(ReleaseKeepLocalRequest(unit_keys=["movie:themoviedb:91001"])))
    assert clone_res.success is False and "不支持分身" in (clone_res.message or "")
    plugin.is_clone = False

    # 构建预览快照
    plugin._release.build_preview_snapshot(7, include_unseeded=False)
    prev0 = plugin._release.get_preview(min_seeding_days=7, include_unseeded=False)
    assert prev0.state == "ready"
    assert {g.title for g in prev0.groups} == {"KeepMovie", "ReleaseMovie", "KeepShow"}
    assert [g.title for g in prev0.seeding_groups] == ["SeedingMovie"]
    show_group = next(g for g in prev0.groups if g.title == "KeepShow")

    # 2. POST /release/keep 传 items 立即持久化整季剧集，不翻转 confirmed、不启动 release_run，并即时更新内存预览
    sched.clear()
    keep_res = asyncio.run(
        plugin.api_release_keep(
            ReleaseKeepLocalRequest(
                items=[
                    ReleaseKeptItem(
                        title=show_group.title,
                        year=show_group.year,
                        media_type=show_group.media_type,
                        item_count=show_group.item_count,
                        estimated_freed_bytes=show_group.estimated_freed_bytes,
                        unit_keys=list(show_group.unit_keys),
                    )
                ]
            )
        )
    )
    assert keep_res.success is True
    assert keep_res.data.confirmed is False
    assert keep_res.data.confirmed_min_days is None
    assert keep_res.data.kept_local_count == 1
    assert len(keep_res.data.kept_items) == 1
    assert keep_res.data.kept_items[0].title == "KeepShow"
    assert keep_res.data.kept_items[0].item_count == 2
    assert keep_res.data.kept_items[0].estimated_freed_bytes == 10240
    assert keep_res.data.kept_items[0].unit_keys == ["tv:themoviedb:92001:S01:E01", "tv:themoviedb:92002:S01:E02"]
    assert plugin._store.get_job(JOB_ID_RELEASE_MANUAL) is None
    assert sched == []

    prev1 = plugin._release.get_preview(min_seeding_days=7, include_unseeded=False)
    assert prev1.state == "ready"
    assert {g.title for g in prev1.groups} == {"KeepMovie", "ReleaseMovie"}
    assert prev1.total_groups == 2 and prev1.total_estimated_freed_bytes == 4096 + 3072
    assert sched == []

    # 3. 传裸 unit_keys（覆盖 ready 组与 seeding 组）自动补齐元数据，重复保留不重复写入
    keep_raw_res = asyncio.run(
        plugin.api_release_keep(
            ReleaseKeepLocalRequest(unit_keys=["movie:themoviedb:91001", "movie:themoviedb:91003"])
        )
    )
    assert keep_raw_res.data.confirmed is False
    assert keep_raw_res.data.kept_local_count == 3
    by_title = {it.title: it for it in keep_raw_res.data.kept_items}
    assert by_title["KeepMovie"].year == 2020 and by_title["KeepMovie"].estimated_freed_bytes == 4096
    assert by_title["SeedingMovie"].year == 2022 and by_title["SeedingMovie"].estimated_freed_bytes == 2048

    dup_res = asyncio.run(
        plugin.api_release_keep(ReleaseKeepLocalRequest(unit_keys=["movie:themoviedb:91001"]))
    )
    assert dup_res.data.kept_local_count == 3 and len(dup_res.data.kept_items) == 3

    prev2 = plugin._release.get_preview(min_seeding_days=7, include_unseeded=False)
    assert prev2.state == "ready"
    assert [g.title for g in prev2.groups] == ["ReleaseMovie"]
    assert prev2.seeding_groups == []

    # 重载插件后保留项与元数据完整恢复
    plugin.init_plugin({
        "enabled": True,
        "plugin_key": "k" * 48,
        "release_local_enabled": True,
        "release_local_min_days": 7,
        "release_local_include_unseeded": False,
    })
    reloaded = plugin.get_status().release_local
    assert reloaded.confirmed is False
    assert reloaded.kept_local_count == 3
    assert {it.title for it in reloaded.kept_items} == {"KeepShow", "KeepMovie", "SeedingMovie"}

    # 4. 单条撤销 KeepShow（两集整组）与部分撤销，最后全量撤销
    undo_res = asyncio.run(
        plugin.api_release_restore_kept(
            ReleaseRestoreKeptRequest(unit_keys=["tv:themoviedb:92001:S01:E01", "tv:themoviedb:92002:S01:E02"])
        )
    )
    assert undo_res.success is True and "已恢复 1 项" in (undo_res.message or "")
    assert undo_res.data.kept_local_count == 2
    assert {it.title for it in undo_res.data.kept_items} == {"KeepMovie", "SeedingMovie"}
    assert "tv:themoviedb:92001:S01:E01" not in store[DATA_KEY_RUNTIME_STATE]["release_local"]["kept_unit_keys"]

    clear_all_res = asyncio.run(plugin.api_release_restore_kept(None))
    assert clear_all_res.success is True and clear_all_res.data.kept_local_count == 0
    assert clear_all_res.data.kept_items == []
    assert store[DATA_KEY_RUNTIME_STATE]["release_local"]["kept_unit_keys"] == []
    assert store[DATA_KEY_RUNTIME_STATE]["release_local"]["kept_items"] == []

    # 5. v0.1.0 遗留状态兼容（无 kept_items 字段）：先输出可读兜底，预览扫描命中后自动回填真实元数据
    store[DATA_KEY_RUNTIME_STATE]["release_local"] = {
        "confirmed": False,
        "confirmed_min_days": None,
        "confirmed_include_unseeded": False,
        "kept_unit_keys": [
            "movie:themoviedb:91002",
            "file:/media/movies/OldFilm (2019)/OldFilm (2019).mkv",
        ],
    }
    plugin.init_plugin({
        "enabled": True,
        "plugin_key": "k" * 48,
        "release_local_enabled": True,
        "release_local_min_days": 7,
        "release_local_include_unseeded": False,
    })
    legacy_st = plugin.get_status().release_local
    assert legacy_st.kept_local_count == 2
    assert legacy_st.kept_items[0].media_type == "movie" and "91002" in legacy_st.kept_items[0].title
    assert legacy_st.kept_items[1].title == "OldFilm" and legacy_st.kept_items[1].year == 2019

    plugin._release.build_preview_snapshot(7, include_unseeded=False)
    prev3 = plugin._release.get_preview(min_seeding_days=7, include_unseeded=False)
    assert "ReleaseMovie" not in {g.title for g in prev3.groups}
    backfilled = plugin.get_status().release_local
    assert backfilled.kept_local_count == 2
    assert backfilled.kept_items[0].title == "ReleaseMovie"
    assert backfilled.kept_items[0].year == 2021
    assert backfilled.kept_items[0].estimated_freed_bytes == 3072
    assert backfilled.kept_items[1].title == "OldFilm"
    plugin.stop_service()
