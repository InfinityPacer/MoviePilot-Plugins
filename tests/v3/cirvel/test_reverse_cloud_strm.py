"""
1H 反向清理单测：MoviePilot 历史页删掉网盘文件后，按目录对应反算 STRM 并请 Plex 移除单个版本。

覆盖 1H-reverse-cloud.md 与 1H-decisions.md 全部规则：
- 仅处理 dest_storage 为网盘且 destination_status 为 deleted / already_missing 的 HistoryDeleted
- 复用「同步删除网盘文件」开关（联动清理关闭时也生效）；无对应映射直接忽略不提示
- 两种 STRM 命名（片.strm 与 片.mp4.strm）、删除前严格核对网盘已不存在、仅用列表接口不碰详情接口
- DELETE /library/metadata/{id}/media/{media_id} 必带请求头 X-Cirvel-Skip-Hook: 1
- 单版本 STRM、混合条目（保留本地）、双网盘版本删其一、整季逐集删，动态文案写明留下什么
- 找不到静默结束、多于一个与 Plex 不可读均不动并写明原因
- Plex 403（未开允许删除媒体）与 400（目录只读）均不自动重试，按每台 Plex 合并成一条，重试时逐个再试
- 删到一半重启 MoviePilot 后从持久化任务无缝续做
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

import requests
from requests.adapters import BaseAdapter

from app.plugins.cirvel import Cirvel
from app.plugins.cirvel.client import CirvelHttpClient, PlexServerEndpoint
from app.plugins.cirvel.cloud_delete import CloudStorageAdapter
from app.plugins.cirvel.schemas import (
    CleanupTaskActionRequest,
    CloudPathMappingInput,
    PlexLibraryInfo,
    PlexServerStatus,
)
from app.schemas.system import StorageConf
from tests.v3.cirvel.test_cloud_delete import _FakeCloudChain, _FakeStorageHelper


def _make_reverse_plugin(
    plex_handler: Any,
    chain: _FakeCloudChain,
    *,
    servers: list[PlexServerStatus],
    endpoints: dict[str, PlexServerEndpoint],
    store: Optional[dict[str, Any]] = None,
    clock_box: Optional[list[float]] = None,
) -> tuple[Cirvel, dict[str, Any], list[tuple[str, str, str, dict[str, str]]]]:
    """构造带可观测 Plex HTTP 适配器与内存持久化的 Cirvel 插件实例。"""
    calls: list[tuple[str, str, str, dict[str, str]]] = []
    clock = (lambda: clock_box[0]) if clock_box is not None else time.time

    class _Adapter(BaseAdapter):
        def send(self, request, **kwargs):
            parts = urlsplit(request.url or "")
            q = {k: v[0] if len(v) == 1 else v for k, v in parse_qs(parts.query).items()}
            hdrs = {k: str(v) for k, v in (request.headers or {}).items()}
            method = (request.method or "GET").upper()
            calls.append((method, parts.hostname or "", parts.path, hdrs))
            if method == "GET":
                assert not parts.path.startswith("/library/metadata/"), f"禁止调用会触发分析的 Plex 详情接口：{parts.path}"
            code, body = plex_handler(method, parts.hostname or "", parts.path, q, hdrs)
            resp = requests.Response()
            resp.status_code = code
            resp.url = request.url or ""
            resp.headers["Content-Type"] = "application/json" if isinstance(body, (dict, list)) else "text/html"
            resp._content = json.dumps(body).encode("utf-8") if isinstance(body, (dict, list)) else str(body).encode("utf-8")
            return resp

        def close(self) -> None:
            pass

    def session_factory() -> requests.Session:
        s = requests.Session()
        a = _Adapter()
        s.mount("http://", a)
        s.mount("https://", a)
        return s

    backing = store if store is not None else {}
    storage_helper = _FakeStorageHelper([
        StorageConf(id="u115-1", name="115网盘", type="u115"),
        StorageConf(id="openlist-1", name="OpenList", type="openlist"),
    ])
    plugin = Cirvel(
        http_client=CirvelHttpClient(session_factory=session_factory),
        cloud_storage_adapter=CloudStorageAdapter(chain_factory=lambda: chain, helper_factory=lambda: storage_helper),
        clock=clock,
    )
    plugin.get_data = lambda k=None: backing if k is None else backing.get(k)  # type: ignore[method-assign]
    plugin.save_data = lambda k, v: backing.__setitem__(k, v)  # type: ignore[method-assign]
    plugin.update_config = lambda cfg: True  # type: ignore[method-assign]
    plugin._servers = {s.name: s.model_copy(deep=True) for s in servers}
    plugin._endpoints = dict(endpoints)
    plugin._enabled = True
    plugin._ready = True
    plugin._cloud_delete_enabled = True
    plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True, plugin_enabled=True)
    return plugin, backing, calls


def _default_servers() -> tuple[list[PlexServerStatus], dict[str, PlexServerEndpoint]]:
    srv = PlexServerStatus(
        name="HomePlex",
        host="http://plex1:32400",
        server_id="srv-uuid-1",
        libraries=[
            PlexLibraryInfo(id="1", title="STRM Movies", type="movie", locations=["/plex/strm/movies"], is_multi_root=False),
            PlexLibraryInfo(id="2", title="Hybrid Movies", type="movie", locations=["/plex/local/movies", "/plex/hybrid/movies-strm"], is_multi_root=True),
            PlexLibraryInfo(id="3", title="STRM TV", type="show", locations=["/plex/strm/tv"], is_multi_root=False),
        ],
        libraries_synced_at=1_767_000_000.0,
    )
    return [srv], {"HomePlex": PlexServerEndpoint("HomePlex", "http://plex1:32400", "tok1")}


def test_reverse_strm_single_hybrid_dual_and_tv_season_with_skip_hook_header() -> None:
    """覆盖纯 STRM（两种命名 + already_missing）、混合条目保本地、双 STRM 删其一、整季逐集删与请求头校验。"""
    chain = _FakeCloudChain()
    clock_box = [1_767_000_000.0]
    servers, endpoints = _default_servers()

    plex_items: dict[str, list[dict[str, Any]]] = {
        "1": [
            # 单版本纯 STRM（片.strm 命名）
            {"ratingKey": "101", "title": "SoloMovie", "year": 2024, "Media": [
                {"id": 1001, "Part": [{"id": 1001, "file": "/plex/strm/movies/SoloMovie (2024)/SoloMovie (2024).strm"}]},
            ]},
            # 单版本纯 STRM（片.mkv.strm 命名，测试 already_missing）
            {"ratingKey": "102", "title": "ExtMovie", "year": 2023, "Media": [
                {"id": 1002, "Part": [{"id": 1002, "file": "/plex/strm/movies/ExtMovie (2023)/ExtMovie (2023).mkv.strm"}]},
            ]},
            # 双网盘 STRM 合并条目，只删 1080p 保留 4K
            {"ratingKey": "103", "title": "DualCloud", "year": 2024, "Media": [
                {"id": 1003, "Part": [{"id": 1003, "file": "/plex/strm/movies/DualCloud (2024)/DualCloud - 1080p.strm"}]},
                {"id": 1004, "Part": [{"id": 1004, "file": "/plex/strm/movies/DualCloud (2024)/DualCloud - 4K.strm"}]},
            ]},
        ],
        "2": [
            # 混合条目：本地 mp4 + 网盘 STRM，只删 STRM 保留本地
            {"ratingKey": "201", "title": "HybridFilm", "year": 2024, "Media": [
                {"id": 2001, "Part": [{"id": 2001, "file": "/plex/local/movies/HybridFilm (2024)/HybridFilm (2024).mp4", "size": 5000}]},
                {"id": 2002, "Part": [{"id": 2002, "file": "/plex/hybrid/movies-strm/HybridFilm (2024)/HybridFilm (2024).mp4.strm"}]},
            ]},
        ],
        "3": [
            # 真实 Plex 单集条目常不带剧集发行年份，依赖 HistoryDeleted 事件携带的 year
            {"ratingKey": "301", "title": "Ep1", "grandparentTitle": "MiniShow", "parentIndex": 1, "index": 1, "Media": [
                {"id": 3001, "Part": [{"id": 3001, "file": "/plex/strm/tv/MiniShow (2024)/Season 01/MiniShow - S01E01.strm"}]},
            ]},
            {"ratingKey": "302", "title": "Ep2", "grandparentTitle": "MiniShow", "parentIndex": 1, "index": 2, "Media": [
                {"id": 3002, "Part": [{"id": 3002, "file": "/plex/strm/tv/MiniShow (2024)/Season 01/MiniShow - S01E02.mkv.strm"}]},
            ]},
        ],
    }
    deleted_calls: list[tuple[str, int, str]] = []

    def plex_handler(method: str, _host: str, path: str, _q: dict[str, Any], hdrs: dict[str, str]):
        if method == "GET" and path.startswith("/library/sections/") and path.endswith("/all"):
            sec_id = path.split("/")[3]
            meta = plex_items.get(sec_id, [])
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        if method == "DELETE" and "/media/" in path:
            parts = path.strip("/").split("/")
            rk, mid = parts[2], int(parts[4])
            deleted_calls.append((rk, mid, hdrs.get("X-Cirvel-Skip-Hook", "")))
            for sec_list in plex_items.values():
                for it in sec_list:
                    if it["ratingKey"] == rk:
                        it["Media"] = [m for m in it["Media"] if m["id"] != mid]
            return 200, ""
        return 404, {}

    plugin, _, calls = _make_reverse_plugin(plex_handler, chain, servers=servers, endpoints=endpoints, clock_box=clock_box)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="u115-1", cloud_prefix="/115/movies", server_id="srv-uuid-1"),
        CloudPathMappingInput(plex_prefix="/plex/hybrid/movies-strm", storage="u115-1", cloud_prefix="/115/hybrid-movies", server_id="srv-uuid-1"),
        CloudPathMappingInput(plex_prefix="/plex/strm/tv", storage="u115-1", cloud_prefix="/115/tv", server_id="srv-uuid-1"),
    ])

    # 仅开删网盘文件、关闭联动清理，经真实 HistoryDeleted 事件入口触发
    events = [
        {"history_id": 1, "dest_storage": "u115-1", "dest": "/115/movies/SoloMovie (2024)/SoloMovie (2024).mkv", "destination_status": "deleted"},
        {"history_id": 2, "dest_storage": "u115-1", "dest": "/115/movies/ExtMovie (2023)/ExtMovie (2023).mkv", "destination_status": "already_missing"},
        {"history_id": 3, "dest_storage": "u115-1", "dest": "/115/movies/DualCloud (2024)/DualCloud - 1080p.mkv", "destination_status": "deleted"},
        {"history_id": 4, "dest_storage": "u115-1", "dest": "/115/hybrid-movies/HybridFilm (2024)/HybridFilm (2024).mp4", "destination_status": "deleted"},
        {"history_id": 5, "dest_storage": "u115-1", "dest": "/115/tv/MiniShow (2024)/Season 01/MiniShow - S01E01.mkv", "year": "2024", "image": "https://example.com/mini.jpg", "destination_status": "deleted"},
        {"history_id": 6, "dest_storage": "u115-1", "dest": "/115/tv/MiniShow (2024)/Season 01/MiniShow - S01E02.mkv", "year": "2024", "image": "https://example.com/mini.jpg", "destination_status": "deleted"},
    ]
    for ev_data in events:
        asyncio.run(plugin.on_history_deleted(SimpleNamespace(event_data=ev_data)))  # type: ignore[arg-type]
    plugin._linked_cleanup.process_pending()

    # 所有 DELETE 均精确命中对应 media_id 且必带 X-Cirvel-Skip-Hook: 1
    assert deleted_calls == [
        ("101", 1001, "1"),
        ("102", 1002, "1"),
        ("103", 1003, "1"),
        ("201", 2002, "1"),
        ("301", 3001, "1"),
        ("302", 3002, "1"),
    ]
    # 混合条目本地版与双网盘条目 4K 版均完好保留
    assert [m["id"] for m in plex_items["1"][2]["Media"]] == [1004]
    assert [m["id"] for m in plex_items["2"][0]["Media"]] == [2001]
    # 零调用 GET /library/metadata/{id}
    assert not any(m == "GET" and p.startswith("/library/metadata/") for m, _, p, _ in calls)
    # 校验每个场景的动态文案：整季 2 集合并为 1 条「剧名 · 第 N 季」带集数，且统计里整季只计清理 1 次
    recent = plugin.get_status().linked_cleanup.recent_activities
    acts = {a.title: a for a in recent}
    assert acts["SoloMovie"].summary == "已从 Plex 移除 STRM 版本"
    assert acts["ExtMovie"].summary == "已从 Plex 移除 STRM 版本"
    assert acts["DualCloud"].summary == "已从 Plex 移除 STRM 版本，保留其余 1 个 STRM 版本"
    assert acts["HybridFilm"].summary == "已从 Plex 移除 STRM 版本，保留本地版本"
    assert "MiniShow · 第 1 季" in acts
    assert acts["MiniShow · 第 1 季"].year == 2024 and acts["MiniShow · 第 1 季"].media_type == "tv"
    assert acts["MiniShow · 第 1 季"].poster == "https://example.com/mini.jpg"
    assert acts["MiniShow · 第 1 季"].item_count == 2
    assert acts["MiniShow · 第 1 季"].summary == "已从 Plex 移除 2 集 STRM 版本"
    assert len(recent) == 5
    st_stats = plugin.get_status().stats
    assert st_stats.week_cleaned_count == 5 and st_stats.total_cleaned_count == 5
    assert plugin.get_status().linked_cleanup.attention_items == []


def test_reverse_strm_guards_ignored_cloud_still_present_missing_ambiguous_and_plex_error() -> None:
    """覆盖忽略条件、网盘仍在不动、Plex 找不到静默结束、多于一个阻断、Plex 不可读等待重试。"""
    chain = _FakeCloudChain()
    chain.add_file("u115-1", "/115/movies/StillThere (2024)/StillThere (2024).mkv", size=4096)
    clock_box = [1_767_000_000.0]
    servers, endpoints = _default_servers()
    plex_fail = {"fail": False}
    plex_items: list[dict[str, Any]] = [
        {"ratingKey": "11", "title": "StillThere", "year": 2024, "Media": [
            {"id": 111, "Part": [{"id": 111, "file": "/plex/strm/movies/StillThere (2024)/StillThere (2024).strm"}]},
        ]},
        # 同片在 Plex 里同时存在 片.strm 与 片.mkv.strm 两个版本 -> 多于一个不动并写明原因
        {"ratingKey": "12", "title": "DupStrm", "year": 2024, "Media": [
            {"id": 121, "Part": [{"id": 121, "file": "/plex/strm/movies/DupStrm (2024)/DupStrm (2024).strm"}]},
            {"id": 122, "Part": [{"id": 122, "file": "/plex/strm/movies/DupStrm (2024)/DupStrm (2024).mkv.strm"}]},
        ]},
        {"ratingKey": "13", "title": "RetryLater", "year": 2024, "Media": [
            {"id": 131, "Part": [{"id": 131, "file": "/plex/strm/movies/RetryLater (2024)/RetryLater (2024).strm"}]},
        ]},
    ]
    deleted: list[tuple[str, int]] = []

    def plex_handler(method: str, _host: str, path: str, _q: dict[str, Any], _hdrs: dict[str, str]):
        if method == "GET" and path == "/library/sections/1/all":
            if plex_fail["fail"]:
                return 500, {}
            return 200, {"MediaContainer": {"totalSize": len(plex_items), "size": len(plex_items), "Metadata": plex_items}}
        if method == "GET" and path.endswith("/all"):
            return 200, {"MediaContainer": {"totalSize": 0, "size": 0, "Metadata": []}}
        if method == "DELETE" and "/media/" in path:
            p = path.strip("/").split("/")
            deleted.append((p[2], int(p[4])))
            return 200, ""
        return 404, {}

    plugin, _, _ = _make_reverse_plugin(plex_handler, chain, servers=servers, endpoints=endpoints, clock_box=clock_box)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="u115-1", cloud_prefix="/115/movies", server_id="srv-uuid-1"),
    ])

    # 1. 不满足条件一律不建任务也不提示：本地、只删记录、删除失败、无目录对应
    for bad in (
        {"history_id": 10, "dest_storage": "local", "dest": "/local/m.mkv", "destination_status": "deleted"},
        {"history_id": 11, "dest_storage": "u115-1", "dest": "/115/movies/A/A.mkv", "destination_status": "not_requested"},
        {"history_id": 12, "dest_storage": "u115-1", "dest": "/115/movies/A/A.mkv", "destination_status": "failed"},
        {"history_id": 13, "dest_storage": "u115-1", "dest": "/115/unmapped/B/B.mkv", "destination_status": "deleted"},
    ):
        assert plugin._linked_cleanup.enqueue_history_deleted(bad) is False
    assert plugin.get_status().linked_cleanup.tasks == []
    assert plugin.get_status().linked_cleanup.attention_items == []

    # 2. 开关关闭时忽略
    plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=False, plugin_enabled=True)
    assert plugin._linked_cleanup.enqueue_history_deleted({"history_id": 14, "dest_storage": "u115-1", "dest": "/115/movies/A/A.mkv", "destination_status": "deleted"}) is False
    plugin._linked_cleanup.configure(enabled=False, protected_tags=["H&R"], cloud_delete_enabled=True, plugin_enabled=True)

    # 3. 网盘仍在、Plex 找不到、Plex 找到多于一个
    for ev in (
        {"history_id": 21, "dest_storage": "u115-1", "dest": "/115/movies/StillThere (2024)/StillThere (2024).mkv", "destination_status": "deleted"},
        {"history_id": 22, "dest_storage": "u115-1", "dest": "/115/movies/NotInPlex (2024)/NotInPlex (2024).mkv", "destination_status": "deleted"},
        {"history_id": 23, "dest_storage": "u115-1", "dest": "/115/movies/DupStrm (2024)/DupStrm (2024).mkv", "destination_status": "deleted"},
    ):
        assert plugin._linked_cleanup.enqueue_history_deleted(ev) is True
    plugin._linked_cleanup.process_pending()

    assert deleted == []
    atts = plugin.get_status().linked_cleanup.attention_items
    assert len(atts) == 1 and "DupStrm" in atts[0].title and "2 个匹配" in atts[0].reason

    # 4. Plex 读不到 -> 不动并写明原因，恢复后自动继续完成
    plex_fail["fail"] = True
    assert plugin._linked_cleanup.enqueue_history_deleted(
        {"history_id": 24, "dest_storage": "u115-1", "dest": "/115/movies/RetryLater (2024)/RetryLater (2024).mkv", "destination_status": "deleted"}
    ) is True
    plugin._linked_cleanup.process_pending()
    assert deleted == []
    assert any("RetryLater" in a.title and "读取 Plex" in a.reason for a in plugin.get_status().linked_cleanup.attention_items)

    plex_fail["fail"] = False
    clock_box[0] += 60.0
    plugin._linked_cleanup.process_pending()
    assert deleted == [("13", 131)]


def test_reverse_strm_403_and_400_no_auto_retry_per_server_merge_and_restart_resume() -> None:
    """Plex 403/400 不自动重试、按每台 Plex 各合成一条、点重试逐个再试，以及中途重启无缝续做。"""
    chain = _FakeCloudChain()
    clock_box = [1_767_000_000.0]
    srv1 = PlexServerStatus(
        name="HomePlex", host="http://plex1:32400", server_id="srv-1",
        libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/plex1/strm"], is_multi_root=False)],
        libraries_synced_at=clock_box[0],
    )
    srv2 = PlexServerStatus(
        name="RemotePlex", host="http://plex2:32400", server_id="srv-2",
        libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/plex2/strm"], is_multi_root=False)],
        libraries_synced_at=clock_box[0],
    )
    servers = [srv1, srv2]
    endpoints = {
        "HomePlex": PlexServerEndpoint("HomePlex", "http://plex1:32400", "tok1"),
        "RemotePlex": PlexServerEndpoint("RemotePlex", "http://plex2:32400", "tok2"),
    }
    mode_by_rk = {"1": 403, "2": 403, "3": 400, "4": 400, "5": 403, "6": 200}
    deleted: list[tuple[str, str, int]] = []
    plex1_meta = [
        {"ratingKey": "1", "title": "F1", "year": 2024, "Media": [{"id": 101, "Part": [{"id": 101, "file": "/plex1/strm/F1/F1.strm"}]}]},
        {"ratingKey": "2", "title": "F2", "year": 2024, "Media": [{"id": 102, "Part": [{"id": 102, "file": "/plex1/strm/F2/F2.strm"}]}]},
        {"ratingKey": "3", "title": "R1", "year": 2024, "Media": [{"id": 103, "Part": [{"id": 103, "file": "/plex1/strm/R1/R1.strm"}]}]},
        {"ratingKey": "4", "title": "R2", "year": 2024, "Media": [{"id": 104, "Part": [{"id": 104, "file": "/plex1/strm/R2/R2.strm"}]}]},
        {"ratingKey": "6", "title": "AfterRestart", "year": 2024, "Media": [{"id": 106, "Part": [{"id": 106, "file": "/plex1/strm/AfterRestart/AfterRestart.strm"}]}]},
    ]
    plex2_meta = [
        {"ratingKey": "5", "title": "S2F1", "year": 2024, "Media": [{"id": 205, "Part": [{"id": 205, "file": "/plex2/strm/S2F1/S2F1.strm"}]}]},
    ]

    def plex_handler(method: str, host: str, path: str, _q: dict[str, Any], hdrs: dict[str, str]):
        if method == "GET" and path == "/library/sections/1/all":
            meta = plex1_meta if host == "plex1" else plex2_meta
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        if method == "DELETE" and "/media/" in path:
            assert hdrs.get("X-Cirvel-Skip-Hook") == "1"
            p = path.strip("/").split("/")
            rk, mid = p[2], int(p[4])
            code = mode_by_rk[rk]
            if code == 200:
                deleted.append((host, rk, mid))
            return code, ""
        return 404, {}

    store: dict[str, Any] = {}
    plugin, _, _ = _make_reverse_plugin(plex_handler, chain, servers=servers, endpoints=endpoints, store=store, clock_box=clock_box)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex1/strm", storage="u115-1", cloud_prefix="/115/s1", server_id="srv-1"),
        CloudPathMappingInput(plex_prefix="/plex2/strm", storage="openlist-1", cloud_prefix="/ol/s2", server_id="srv-2"),
    ])

    for hid, stg, path in (
        (1, "u115-1", "/115/s1/F1/F1.mkv"),
        (2, "u115-1", "/115/s1/F2/F2.mkv"),
        (3, "u115-1", "/115/s1/R1/R1.mkv"),
        (4, "u115-1", "/115/s1/R2/R2.mkv"),
        (5, "openlist-1", "/ol/s2/S2F1/S2F1.mkv"),
    ):
        assert plugin._linked_cleanup.enqueue_history_deleted({"history_id": hid, "dest_storage": stg, "dest": path, "destination_status": "deleted"}) is True
    plugin._linked_cleanup.process_pending()

    # 5 个任务按每台 Plex 与错误类型精准合并成 3 条：HomePlex 403(2项)、HomePlex 400(2项)、RemotePlex 403(1项)
    atts = plugin.get_status().linked_cleanup.attention_items
    assert len(atts) == 3
    p1_403 = next(a for a in atts if "HomePlex" in a.reason and "允许删除媒体" in a.reason)
    p1_400 = next(a for a in atts if "HomePlex" in a.reason and "只读" in a.reason)
    p2_403 = next(a for a in atts if "RemotePlex" in a.reason and "允许删除媒体" in a.reason)
    assert "等 2 项" in p1_403.title and p1_403.retryable is True
    assert "等 2 项" in p1_400.title and p1_400.retryable is True
    assert p2_403.title == "S2F1" and p2_403.retryable is True

    # 推进 1 小时绝不自动重试，后台循环不空转
    clock_box[0] += 3600.0
    assert plugin._linked_cleanup.has_pending_work() is False
    assert plugin._linked_cleanup.next_retry_wait_seconds() is None
    plugin._linked_cleanup.process_pending()
    assert deleted == []

    # 模拟入队 AfterRestart 后尚未执行就重启 MoviePilot（同时带走持久化中的 403/400 任务）
    assert plugin._linked_cleanup.enqueue_history_deleted(
        {"history_id": 6, "dest_storage": "u115-1", "dest": "/115/s1/AfterRestart/AfterRestart.mkv", "destination_status": "deleted"}
    ) is True
    plugin2, _, _ = _make_reverse_plugin(plex_handler, chain, servers=servers, endpoints=endpoints, store=store, clock_box=clock_box)
    plugin2._linked_cleanup.load_persisted(
        raw_tasks=store.get("cleanup_tasks"),
        raw_processed_events=store.get("processed_event_ids"),
        raw_state_log=store.get("cleanup_state_log"),
        raw_cloud_mappings=store.get("cloud_mappings"),
    )

    # 重启后：新入队的 AfterRestart 自动续做完成；原 403/400 仍保持仅手动重试，不会自动重试
    plugin2._linked_cleanup.process_pending()
    assert deleted == [("plex1", "6", 106)]
    assert plugin2._linked_cleanup.has_pending_work() is False

    # 打开 HomePlex 允许删除媒体并点重试 -> F1 与 F2 逐个成功移除，其余 2 条提示不受影响
    mode_by_rk["1"] = mode_by_rk["2"] = 200
    assert plugin2.api_retry_task(CleanupTaskActionRequest(task_id=p1_403.item_id)).success is True
    assert plugin2._linked_cleanup.has_pending_work() is True
    plugin2._linked_cleanup.process_pending()
    assert deleted == [("plex1", "6", 106), ("plex1", "1", 101), ("plex1", "2", 102)]

    # 忽略 HomePlex 400 条目 -> R1 与 R2 一起移除
    assert plugin2.api_ignore_task(CleanupTaskActionRequest(task_id=p1_400.item_id)).success is True
    remain_atts = plugin2.get_status().linked_cleanup.attention_items
    assert len(remain_atts) == 1 and "RemotePlex" in remain_atts[0].reason


def test_reverse_strm_batch_scans_each_library_once_for_24_eps_same_item_multi_version_and_section_error() -> None:
    """24 集整季同时到期每个相关库只读一遍并全部移除；同条目多版本同批依次移除不失配；单库读失败仅影响该库任务并稍后重试。"""
    chain = _FakeCloudChain()
    clock_box = [1_767_000_000.0]
    servers, endpoints = _default_servers()

    tv_items = [
        {
            "ratingKey": f"5{ep:02d}", "title": f"Ep {ep}", "grandparentTitle": "LongShow",
            "year": 2024, "parentIndex": 1, "index": ep,
            "Media": [{"id": 5000 + ep, "Part": [{"id": 5000 + ep, "file": f"/plex/strm/tv/LongShow (2024)/Season 01/LongShow - S01E{ep:02d}.strm"}]}],
        }
        for ep in range(1, 25)
    ]
    mv_items = [
        # 同条目两个 STRM 版本在同一批里先后移除，第二个仍命中且最终动态不再误报保留第一个
        {
            "ratingKey": "601", "title": "BothVersions", "year": 2024,
            "Media": [
                {"id": 6001, "Part": [{"id": 6001, "file": "/plex/strm/movies/BothVersions (2024)/BothVersions - 1080p.strm"}]},
                {"id": 6002, "Part": [{"id": 6002, "file": "/plex/strm/movies/BothVersions (2024)/BothVersions - 4K.strm"}]},
            ],
        },
        {
            "ratingKey": "602", "title": "FailSecMovie", "year": 2024,
            "Media": [{"id": 6003, "Part": [{"id": 6003, "file": "/plex/strm/movies/FailSecMovie (2024)/FailSecMovie.strm"}]}],
        },
    ]
    list_counts: dict[str, int] = {"1": 0, "2": 0, "3": 0}
    deleted: list[tuple[str, int]] = []
    fail_sec = {"1": False}

    def plex_handler(method: str, _host: str, path: str, _q: dict[str, Any], hdrs: dict[str, str]):
        if method == "GET" and path.startswith("/library/sections/") and path.endswith("/all"):
            sec_id = path.split("/")[3]
            list_counts[sec_id] = list_counts.get(sec_id, 0) + 1
            if fail_sec.get(sec_id):
                return 500, {}
            meta = mv_items if sec_id == "1" else (tv_items if sec_id == "3" else [])
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        if method == "DELETE" and "/media/" in path:
            assert hdrs.get("X-Cirvel-Skip-Hook") == "1"
            p = path.strip("/").split("/")
            deleted.append((p[2], int(p[4])))
            return 200, ""
        return 404, {}

    plugin, _, _ = _make_reverse_plugin(plex_handler, chain, servers=servers, endpoints=endpoints, clock_box=clock_box)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/plex/strm/movies", storage="u115-1", cloud_prefix="/115/movies", server_id="srv-uuid-1"),
        CloudPathMappingInput(plex_prefix="/plex/strm/tv", storage="u115-1", cloud_prefix="/115/tv", server_id="srv-uuid-1"),
    ])

    # 1. 一季 24 集 + 同条目双 STRM 全部到期：相关电影库与剧集库各只读 1 遍，无关混合库读 0 遍
    for ep in range(1, 25):
        assert plugin._linked_cleanup.enqueue_history_deleted({
            "history_id": 100 + ep, "dest_storage": "u115-1",
            "dest": f"/115/tv/LongShow (2024)/Season 01/LongShow - S01E{ep:02d}.mkv",
            "destination_status": "deleted",
        }) is True
    for hid, fname in ((201, "BothVersions - 1080p.mkv"), (202, "BothVersions - 4K.mkv")):
        assert plugin._linked_cleanup.enqueue_history_deleted({
            "history_id": hid, "dest_storage": "u115-1",
            "dest": f"/115/movies/BothVersions (2024)/{fname}",
            "destination_status": "deleted",
        }) is True

    plugin._linked_cleanup.process_pending()

    assert list_counts == {"1": 1, "2": 0, "3": 1}
    assert len(deleted) == 26
    assert ("601", 6001) in deleted and ("601", 6002) in deleted
    for ep in range(1, 25):
        assert (f"5{ep:02d}", 5000 + ep) in deleted
    both_acts = [a.summary for a in plugin.get_status().linked_cleanup.recent_activities if a.title == "BothVersions"]
    assert set(both_acts) == {"已从 Plex 移除 STRM 版本，保留其余 1 个 STRM 版本", "已从 Plex 移除 STRM 版本"}
    # 24 集整季合并成 1 条「LongShow · 第 1 季」带集数，且统计里整季只计 1 次清理（加 BothVersions 2 次 = 共 3 次）
    long_acts = [a for a in plugin.get_status().linked_cleanup.recent_activities if a.title == "LongShow · 第 1 季"]
    assert len(long_acts) == 1 and long_acts[0].item_count == 24 and long_acts[0].summary == "已从 Plex 移除 24 集 STRM 版本"
    assert plugin.get_status().stats.week_cleaned_count == 3 and plugin.get_status().stats.total_cleaned_count == 3

    # 2. 电影库读库失败时，这一批同库多任务不重复撞库（仍只读 1 遍），均转稍后重试，恢复后成功
    fail_sec["1"] = True
    list_counts["1"] = 0
    deleted.clear()
    for hid, fname in ((301, "FailSecMovie.mkv"), (302, "FailSecMovie.mkv")):
        assert plugin._linked_cleanup.enqueue_history_deleted({
            "history_id": hid, "dest_storage": "u115-1",
            "dest": f"/115/movies/FailSecMovie (2024)/{fname}",
            "destination_status": "deleted",
        }) is True
    plugin._linked_cleanup.process_pending()

    assert list_counts["1"] == 1
    assert deleted == []
    assert len(plugin.get_status().linked_cleanup.tasks) == 2

    fail_sec["1"] = False
    clock_box[0] += 60.0
    plugin._linked_cleanup.process_pending()
    # 同批两条重复指向同一 media_id，第一条删后第二条见已移除直接收尾，不重复发 DELETE
    assert list_counts["1"] == 2
    assert deleted == [("602", 6003)]
    assert plugin.get_status().linked_cleanup.tasks == []


def test_reverse_strm_two_plex_servers_identical_paths_independent_and_no_repeat_on_retry() -> None:
    """两台 Plex 挂相同 /strm 路径时分别判断唯一并各自移除；单台多匹配/故障/403 不影响另一台，重试不重复已完成的服务器。"""
    chain = _FakeCloudChain()
    clock_box = [1_767_000_000.0]
    srv1 = PlexServerStatus(
        name="HomePlex", host="http://plex1:32400", server_id="srv-1",
        libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/strm/movies"], is_multi_root=False)],
        libraries_synced_at=clock_box[0],
    )
    srv2 = PlexServerStatus(
        name="RemotePlex", host="http://plex2:32400", server_id="srv-2",
        libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/strm/movies"], is_multi_root=False)],
        libraries_synced_at=clock_box[0],
    )
    servers = [srv1, srv2]
    endpoints = {
        "HomePlex": PlexServerEndpoint("HomePlex", "http://plex1:32400", "tok1"),
        "RemotePlex": PlexServerEndpoint("RemotePlex", "http://plex2:32400", "tok2"),
    }
    plex1_meta = [
        # SamePath：两台各 1 个相同路径 STRM -> 两台各自移除
        {"ratingKey": "10", "title": "SamePath", "year": 2024, "Media": [
            {"id": 1001, "Part": [{"id": 1001, "file": "/strm/movies/SamePath (2024)/SamePath (2024).strm"}]},
        ]},
        # OneDup：HomePlex 有 2 个匹配（歧义阻断），RemotePlex 只有 1 个（照常移除）
        {"ratingKey": "11", "title": "OneDup", "year": 2024, "Media": [
            {"id": 1011, "Part": [{"id": 1011, "file": "/strm/movies/OneDup (2024)/OneDup (2024).strm"}]},
            {"id": 1012, "Part": [{"id": 1012, "file": "/strm/movies/OneDup (2024)/OneDup (2024).mkv.strm"}]},
        ]},
        # OneFails：HomePlex 成功，RemotePlex 先 500 再 403，重试时 HomePlex 不重复 DELETE
        {"ratingKey": "12", "title": "OneFails", "year": 2024, "Media": [
            {"id": 1021, "Part": [{"id": 1021, "file": "/strm/movies/OneFails (2024)/OneFails (2024).strm"}]},
        ]},
    ]
    plex2_meta = [
        {"ratingKey": "20", "title": "SamePath", "year": 2024, "Media": [
            {"id": 2001, "Part": [{"id": 2001, "file": "/strm/movies/SamePath (2024)/SamePath (2024).strm"}]},
        ]},
        {"ratingKey": "21", "title": "OneDup", "year": 2024, "Media": [
            {"id": 2011, "Part": [{"id": 2011, "file": "/strm/movies/OneDup (2024)/OneDup (2024).strm"}]},
        ]},
        {"ratingKey": "22", "title": "OneFails", "year": 2024, "Media": [
            {"id": 2021, "Part": [{"id": 2021, "file": "/strm/movies/OneFails (2024)/OneFails (2024).strm"}]},
        ]},
    ]
    remote_fail_mode = {"code": 500}
    deleted: list[tuple[str, str, int]] = []

    def plex_handler(method: str, host: str, path: str, _q: dict[str, Any], hdrs: dict[str, str]):
        if method == "GET" and path == "/library/sections/1/all":
            meta = plex1_meta if host == "plex1" else plex2_meta
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        if method == "DELETE" and "/media/" in path:
            assert hdrs.get("X-Cirvel-Skip-Hook") == "1"
            p = path.strip("/").split("/")
            rk, mid = p[2], int(p[4])
            if host == "plex2" and rk == "22" and remote_fail_mode["code"] != 200:
                return remote_fail_mode["code"], ""
            deleted.append((host, rk, mid))
            return 200, ""
        return 404, {}

    plugin, _, _ = _make_reverse_plugin(plex_handler, chain, servers=servers, endpoints=endpoints, clock_box=clock_box)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/strm/movies", storage="u115-1", cloud_prefix="/115/movies", server_id="srv-1"),
        CloudPathMappingInput(plex_prefix="/strm/movies", storage="u115-1", cloud_prefix="/115/movies", server_id="srv-2"),
    ])

    # 1. SamePath：两台相同路径各自唯一移除，同批删除文件严查与父目录正向复核各只发 1 次（跨两台共享批次缓存）
    before_strict = len(chain.strict_calls)
    assert plugin._linked_cleanup.enqueue_history_deleted(
        {"history_id": 501, "dest_storage": "u115-1", "dest": "/115/movies/SamePath (2024)/SamePath (2024).mkv", "destination_status": "deleted"}
    ) is True
    plugin._linked_cleanup.process_pending()
    assert deleted == [("plex1", "10", 1001), ("plex2", "20", 2001)]
    new_strict = chain.strict_calls[before_strict:]
    assert new_strict == [
        ("u115-1", "/115/movies/SamePath (2024)/SamePath (2024).mkv"),
        ("u115-1", "/115/movies/SamePath (2024)"),
    ]
    assert plugin.get_status().linked_cleanup.attention_items == []

    # 2. OneDup：HomePlex 2 个匹配阻断并写明 HomePlex，RemotePlex 照常移除
    deleted.clear()
    assert plugin._linked_cleanup.enqueue_history_deleted(
        {"history_id": 502, "dest_storage": "u115-1", "dest": "/115/movies/OneDup (2024)/OneDup (2024).mkv", "destination_status": "deleted"}
    ) is True
    plugin._linked_cleanup.process_pending()
    assert deleted == [("plex2", "21", 2011)]
    dup_atts = [a for a in plugin.get_status().linked_cleanup.attention_items if "OneDup" in a.title]
    assert len(dup_atts) == 1 and "HomePlex" in dup_atts[0].reason and "2 个匹配" in dup_atts[0].reason

    # 3. OneFails：HomePlex 成功，RemotePlex 先 500 自动重试变成 403 手动重试；重试 RemotePlex 时 HomePlex 不重复执行
    deleted.clear()
    assert plugin._linked_cleanup.enqueue_history_deleted(
        {"history_id": 503, "dest_storage": "u115-1", "dest": "/115/movies/OneFails (2024)/OneFails (2024).mkv", "destination_status": "deleted"}
    ) is True
    plugin._linked_cleanup.process_pending()
    assert deleted == [("plex1", "12", 1021)]

    remote_fail_mode["code"] = 403
    clock_box[0] += 60.0
    plugin._linked_cleanup.process_pending()
    assert deleted == [("plex1", "12", 1021)]
    r403 = next(a for a in plugin.get_status().linked_cleanup.attention_items if "RemotePlex" in a.reason and "允许删除媒体" in a.reason)

    remote_fail_mode["code"] = 200
    assert plugin.api_retry_task(CleanupTaskActionRequest(task_id=r403.item_id)).success is True
    plugin._linked_cleanup.process_pending()
    assert deleted == [("plex1", "12", 1021), ("plex2", "22", 2021)]
    assert plugin.get_status().linked_cleanup.tasks == []


def test_reverse_strm_live_cloud_guard_nested_mapping_dual_episode_and_targeted_libs() -> None:
    """
    终审边界：
    1) 旧 第 1 集.mp4 与新 第 1 集.mkv 共用 第 1 集.strm 时保留 STRM（含 already_missing）；网盘不可读时重试不误删；
    2) /strm 与 /strm/anime 对应不同网盘时，删 /strm 旧盘不影响 /strm/anime 下的 STRM，删 /strm/anime 对应盘照常移除；
    3) 双集合一（S01E01-E02.strm 两集同路径）不算歧义，逐集移除且第二集 404 略过；
    4) 宽前缀映射 /strm 覆盖多库时，只扫描候选路径落入的那个库，不扫无关库。
    """
    chain = _FakeCloudChain()
    chain.add_file("u115-1", "/115/tv/UpgradeShow (2024)/Season 01/第 1 集.mkv", size=4000)
    chain.add_file("openlist-1", "/ol/anime/Eva (1995)/Eva (1995).mkv", size=3000)
    clock_box = [1_767_000_000.0]

    srv = PlexServerStatus(
        name="HomePlex", host="http://plex1:32400", server_id="srv-1",
        libraries=[
            PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/strm/movies"], is_multi_root=False),
            PlexLibraryInfo(id="2", title="Anime", type="movie", locations=["/strm/anime"], is_multi_root=False),
            PlexLibraryInfo(id="3", title="TV", type="show", locations=["/strm/tv"], is_multi_root=False),
        ],
        libraries_synced_at=clock_box[0],
    )
    endpoints = {"HomePlex": PlexServerEndpoint("HomePlex", "http://plex1:32400", "tok1")}
    plex_items: dict[str, list[dict[str, Any]]] = {
        "1": [
            {"ratingKey": "101", "title": "OnlyMovie", "year": 2024, "Media": [
                {"id": 1001, "Part": [{"id": 1001, "file": "/strm/movies/OnlyMovie (2024)/OnlyMovie (2024).strm"}]},
            ]},
        ],
        "2": [
            {"ratingKey": "201", "title": "Eva", "year": 1995, "Media": [
                {"id": 2001, "Part": [{"id": 2001, "file": "/strm/anime/Eva (1995)/Eva (1995).strm"}]},
            ]},
        ],
        "3": [
            {"ratingKey": "301", "title": "Ep1", "grandparentTitle": "UpgradeShow", "parentIndex": 1, "index": 1, "Media": [
                {"id": 3001, "Part": [{"id": 3001, "file": "/strm/tv/UpgradeShow (2024)/Season 01/第 1 集.strm"}]},
            ]},
            # 双集合一：两集指向同一个 .strm 文件路径
            {"ratingKey": "302", "title": "Ep1", "grandparentTitle": "DualEpShow", "parentIndex": 1, "index": 1, "Media": [
                {"id": 3002, "Part": [{"id": 3002, "file": "/strm/tv/DualEpShow (2024)/Season 01/DualEpShow - S01E01-E02.strm"}]},
            ]},
            {"ratingKey": "303", "title": "Ep2", "grandparentTitle": "DualEpShow", "parentIndex": 1, "index": 2, "Media": [
                {"id": 3003, "Part": [{"id": 3003, "file": "/strm/tv/DualEpShow (2024)/Season 01/DualEpShow - S01E01-E02.strm"}]},
            ]},
        ],
    }
    list_counts = {"1": 0, "2": 0, "3": 0}
    deleted: list[tuple[str, int]] = []

    def plex_handler(method: str, _host: str, path: str, _q: dict[str, Any], hdrs: dict[str, str]):
        if method == "GET" and path.startswith("/library/sections/") and path.endswith("/all"):
            sec_id = path.split("/")[3]
            list_counts[sec_id] = list_counts.get(sec_id, 0) + 1
            meta = plex_items.get(sec_id, [])
            return 200, {"MediaContainer": {"totalSize": len(meta), "size": len(meta), "Metadata": meta}}
        if method == "DELETE" and "/media/" in path:
            assert hdrs.get("X-Cirvel-Skip-Hook") == "1"
            p = path.strip("/").split("/")
            rk, mid = p[2], int(p[4])
            deleted.append((rk, mid))
            # 双集合一：移除第一集后，第二集返回 404（已随文件一起移除）
            if rk == "303":
                return 404, ""
            return 200, ""
        return 404, {}

    plugin, _, _ = _make_reverse_plugin(plex_handler, chain, servers=[srv], endpoints=endpoints, clock_box=clock_box)
    plugin._linked_cleanup.cloud_delete.save_mappings([
        CloudPathMappingInput(plex_prefix="/strm", storage="u115-1", cloud_prefix="/115", server_id="srv-1"),
        CloudPathMappingInput(plex_prefix="/strm/anime", storage="openlist-1", cloud_prefix="/ol/anime", server_id="srv-1"),
    ])

    # 1. 旧 第 1 集.mp4 删除（含 already_missing），目录里还有新 第 1 集.mkv -> 保留 第 1 集.strm，任务正常结束无待办
    for hid, st in ((1, "deleted"), (2, "already_missing")):
        assert plugin._linked_cleanup.enqueue_history_deleted({
            "history_id": hid, "dest_storage": "u115-1",
            "dest": "/115/tv/UpgradeShow (2024)/Season 01/第 1 集.mp4",
            "destination_status": st,
        }) is True
    plugin._linked_cleanup.process_pending()
    assert deleted == [] and plugin.get_status().linked_cleanup.tasks == [] and plugin.get_status().linked_cleanup.attention_items == []
    # 只扫描了 TV 库，Movies/Anime 未读
    assert list_counts == {"1": 0, "2": 0, "3": 1}

    # 2. 网盘暂时读不到目录 -> 按可重试错误留在任务表，绝不误删 STRM；恢复且新文件也已删后正常移除
    chain.list_none_dirs.add(("u115-1", "/115/tv/UpgradeShow (2024)/Season 01"))
    assert plugin._linked_cleanup.enqueue_history_deleted({
        "history_id": 3, "dest_storage": "u115-1",
        "dest": "/115/tv/UpgradeShow (2024)/Season 01/第 1 集.mp4",
        "destination_status": "deleted",
    }) is True
    plugin._linked_cleanup.process_pending()
    assert deleted == [] and len(plugin.get_status().linked_cleanup.tasks) == 1

    chain.list_none_dirs.clear()
    chain.files.pop(("u115-1", "/115/tv/UpgradeShow (2024)/Season 01/第 1 集.mkv"), None)
    clock_box[0] += 60.0
    plugin._linked_cleanup.process_pending()
    assert deleted == [("301", 3001)] and plugin.get_status().linked_cleanup.tasks == []

    # 3. 嵌套映射：删 u115:/115/anime/Eva -> 命中更深映射 /strm/anime -> openlist-1，保留 STRM；删 openlist-1:/ol/anime/Eva -> 移除 STRM
    deleted.clear()
    assert plugin._linked_cleanup.enqueue_history_deleted({
        "history_id": 4, "dest_storage": "u115-1",
        "dest": "/115/anime/Eva (1995)/Eva (1995).mkv",
        "destination_status": "deleted",
    }) is True
    plugin._linked_cleanup.process_pending()
    assert deleted == [] and plugin.get_status().linked_cleanup.attention_items == []

    chain.files.pop(("openlist-1", "/ol/anime/Eva (1995)/Eva (1995).mkv"), None)
    assert plugin._linked_cleanup.enqueue_history_deleted({
        "history_id": 5, "dest_storage": "openlist-1",
        "dest": "/ol/anime/Eva (1995)/Eva (1995).mkv",
        "destination_status": "deleted",
    }) is True
    plugin._linked_cleanup.process_pending()
    assert deleted == [("201", 2001)]

    # 4. 双集合一（两集指向同一 S01E01-E02.strm）不算歧义，逐集移除且第二集 404 略过；宽前缀只读目标库 Movies 不读无关库
    deleted.clear()
    list_counts = {"1": 0, "2": 0, "3": 0}
    assert plugin._linked_cleanup.enqueue_history_deleted({
        "history_id": 6, "dest_storage": "u115-1",
        "dest": "/115/tv/DualEpShow (2024)/Season 01/DualEpShow - S01E01-E02.mkv",
        "year": "2024", "destination_status": "deleted",
    }) is True
    plugin._linked_cleanup.process_pending()
    assert deleted == [("302", 3002), ("303", 3003)]
    assert list_counts == {"1": 0, "2": 0, "3": 1}
    assert plugin.get_status().linked_cleanup.attention_items == []

    deleted.clear()
    list_counts = {"1": 0, "2": 0, "3": 0}
    assert plugin._linked_cleanup.enqueue_history_deleted({
        "history_id": 7, "dest_storage": "u115-1",
        "dest": "/115/movies/OnlyMovie (2024)/OnlyMovie (2024).mkv",
        "destination_status": "deleted",
    }) is True
    plugin._linked_cleanup.process_pending()
    assert deleted == [("101", 1001)]
    assert list_counts == {"1": 1, "2": 0, "3": 0}
