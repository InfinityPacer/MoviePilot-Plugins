"""
Cirvel HTTP 客户端单测：URL 脱敏、内网 HTTPS verify=False、只读探测、电影/剧集库分页、
条目无 Media 容忍、翻页重复编号检测与分区 id 筛选参数校验。
"""

from __future__ import annotations

import json
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from requests.adapters import BaseAdapter

from app.plugins.cirvel.client import (
    SUPPORTED_SECTION_TYPES,
    CirvelHttpClient,
    PlexClientError,
    PlexServerEndpoint,
    normalize_host,
    normalize_posix_path,
)


class _RecordedRequest:
    def __init__(self, req: requests.PreparedRequest, verify: Any, timeout: Any) -> None:
        self.method = req.method or "GET"
        self.url = req.url or ""
        parts = urlsplit(self.url)
        self.path = parts.path
        self.query = {k: v[0] if len(v) == 1 else v for k, v in parse_qs(parts.query).items()}
        self.headers = dict(req.headers)
        self.verify = verify
        self.timeout = timeout


class _MockAdapter(BaseAdapter):
    def __init__(self, handler: Callable[[_RecordedRequest], tuple[int, Any] | requests.Response]) -> None:
        super().__init__()
        self._handler = handler
        self.calls: list[_RecordedRequest] = []

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        rec = _RecordedRequest(request, verify=verify, timeout=timeout)
        self.calls.append(rec)
        result = self._handler(rec)
        if isinstance(result, requests.Response):
            return result
        status, body = result
        resp = requests.Response()
        resp.status_code = status
        resp.url = request.url or ""
        if isinstance(body, (dict, list)):
            resp._content = json.dumps(body, ensure_ascii=False).encode("utf-8")
            resp.headers["Content-Type"] = "application/json"
        elif isinstance(body, bytes):
            resp._content = body
        elif isinstance(body, str):
            resp._content = body.encode("utf-8")
        else:
            resp._content = b""
        return resp

    def close(self) -> None:
        pass


def _make_client(
    handler: Callable[[_RecordedRequest], tuple[int, Any] | requests.Response],
) -> tuple[CirvelHttpClient, _MockAdapter]:
    adapter = _MockAdapter(handler)

    def factory() -> requests.Session:
        session = requests.Session()
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    return CirvelHttpClient(session_factory=factory), adapter


def test_supported_sections_only_include_movie_and_show() -> None:
    assert set(SUPPORTED_SECTION_TYPES.keys()) == {"movie", "show"}


def test_normalize_host_strips_userinfo_path_query_and_preserves_ipv6() -> None:
    assert normalize_host("http://user:pass@192.168.1.10:32400/web/index.html?X-Plex-Token=SECRET#top") == "http://192.168.1.10:32400"
    assert normalize_host("https://plex.local/plex/?token=abc") == "https://plex.local"
    assert normalize_host("http://[::1]:32400/web") == "http://[::1]:32400"
    assert normalize_host("127.0.0.1:32400/") == "http://127.0.0.1:32400"
    assert normalize_host("http://bad:99999") == ""
    assert normalize_host("") == ""


def test_normalize_posix_path() -> None:
    assert normalize_posix_path("///mp-data//media/./movies/") == "/mp-data/media/movies"
    assert normalize_posix_path("C:\\media\\shows\\") == "C:/media/shows"
    assert normalize_posix_path("/") == "/"
    assert normalize_posix_path("") == ""


def test_lan_https_uses_host_request_utils_with_verify_false_and_header_only_token() -> None:
    client, adapter = _make_client(
        lambda req: (200, {"MediaContainer": {"machineIdentifier": "lan-plex-id"}})
        if req.path == "/identity"
        else (404, {})
    )
    ep = PlexServerEndpoint(name="LanPlex", host="https://192.168.10.20:32400/web?X-Plex-Token=LEAKED", token="SUPER_SECRET")
    assert ep.host == "https://192.168.10.20:32400"
    assert "SUPER_SECRET" not in repr(ep)
    assert "LEAKED" not in ep.host

    res = client.probe_server(ep)
    assert res.kind == "not_cirvel"
    assert res.server_id == "lan-plex-id"
    assert res.error and "Cirvel" in res.error
    assert adapter.calls
    for call in adapter.calls:
        assert call.method == "GET"
        assert call.verify is False
        assert call.headers.get("X-Plex-Token") == "SUPER_SECRET"
        assert "SUPER_SECRET" not in call.url
        assert "LEAKED" not in call.url


def test_probe_distinguishes_not_cirvel_legacy_integration_and_unknown() -> None:
    client1, _ = _make_client(
        lambda req: (
            200,
            {
                "api_version": 1,
                "server_id": "srv-int",
                "version": "0.1.55",
                "boot_id": "boot-1",
                "latest_cursor": 12,
                "features": ["media.deleted"],
                "future_field": "ignored",
            },
        )
        if req.path == "/cirvel/api/runtime/integration/v1/info"
        else (404, {})
    )
    res1 = client1.probe_server(PlexServerEndpoint("S1", "http://127.0.0.1:32400", "tok"))
    assert res1.kind == "cirvel_integration"
    assert res1.server_id == "srv-int"
    assert res1.cirvel_version == "0.1.55"

    def legacy_handler(req: _RecordedRequest):
        if req.path == "/cirvel/health":
            return 200, {"status": "ok"}
        if req.path == "/identity":
            return 200, '<MediaContainer machineIdentifier="srv-legacy"/>'
        return 404, {}

    client2, _ = _make_client(legacy_handler)
    res2 = client2.probe_server(PlexServerEndpoint("S2", "http://127.0.0.1:32400", "tok"))
    assert res2.kind == "cirvel_legacy"
    assert res2.server_id == "srv-legacy"

    client3, _ = _make_client(lambda _req: (403, {"error": "unclaimed"}))
    res3 = client3.probe_server(PlexServerEndpoint("S3", "http://127.0.0.1:32400", "SECRET_TOK"))
    assert res3.kind == "unknown"
    assert res3.error and "认领" in res3.error
    assert "SECRET_TOK" not in res3.error


def test_fetch_section_active_parts_large_paginated_library_and_skips_missing_media_item() -> None:
    total_strm = 3050
    items: list[dict[str, Any]] = [
        {
            "ratingKey": str(i),
            "Media": [{"id": i, "Part": [{"file": f"/plex/strm/Movie {i:04d}/Movie {i:04d}.strm"}]}],
        }
        for i in range(1, total_strm + 1)
    ]
    # 夹入一条没有 Media 的异常条目，应按无文件跳过而不让整库失败
    items.append({"ratingKey": "9000"})
    items.append(
        {
            "ratingKey": "9001",
            "Media": [
                {"id": 90011, "Part": [{"file": "/plex/local/Target A (2020)/Target A (2020).mp4"}]},
                {"id": 90012, "deletedAt": 1798000000, "Part": [{"file": "/plex/local/SoftDel (2020)/SoftDel.mp4"}]},
            ],
        }
    )

    def handler(req: _RecordedRequest):
        assert req.path == "/library/sections/5/all"
        assert "excludeElements" in req.query and "excludeFields" in req.query
        start = int(req.query["X-Plex-Container-Start"])
        size = int(req.query["X-Plex-Container-Size"])
        chunk = items[start : start + size]
        return 200, {"MediaContainer": {"totalSize": len(items), "size": len(chunk), "Metadata": chunk}}

    client, adapter = _make_client(handler)
    ep = PlexServerEndpoint("Plex", "http://127.0.0.1:32400", "tok")
    parts = client.fetch_section_active_parts(ep, "5", "movie", page_size=500)

    assert len(adapter.calls) == 7
    files = {p.part_file for p in parts}
    assert "/plex/local/Target A (2020)/Target A (2020).mp4" in files
    assert "/plex/local/SoftDel (2020)/SoftDel.mp4" not in files
    assert len(files) == total_strm + 1


@pytest.mark.parametrize(
    "case",
    [
        "empty_with_positive_total",
        "missing_metadata_with_positive_total",
        "size_mismatch",
        "missing_total_size",
        "http_500",
    ],
)
def test_fetch_section_active_parts_rejects_incomplete_responses(case: str) -> None:
    def handler(_req: _RecordedRequest):
        if case == "empty_with_positive_total":
            return 200, {"MediaContainer": {"totalSize": 900, "size": 0, "Metadata": []}}
        if case == "missing_metadata_with_positive_total":
            return 200, {"MediaContainer": {"totalSize": 900, "size": 0}}
        if case == "size_mismatch":
            return 200, {"MediaContainer": {"totalSize": 2, "size": 2, "Metadata": [{"ratingKey": "1", "Media": [{"Part": [{"file": "/a/1.mp4"}]}]}]}}
        if case == "missing_total_size":
            return 200, {"MediaContainer": {"size": 0, "Metadata": []}}
        return 500, {"error": "boom"}

    client, _ = _make_client(handler)
    ep = PlexServerEndpoint("Plex", "http://127.0.0.1:32400", "tok")
    with pytest.raises(PlexClientError):
        client.fetch_section_active_parts(ep, "5", "movie", page_size=1)


def test_fetch_section_active_parts_tolerates_total_and_order_changes_until_last_page() -> None:
    """翻页中途总数增减或条目移位重复时不作废，翻到最后一页即视为完整。"""
    ep = PlexServerEndpoint("Plex", "http://127.0.0.1:32400", "tok")

    # 1. 翻页途中总数增长（2 -> 3），继续翻到新末尾
    calls_grow = {"n": 0}

    def grow_handler(_req: _RecordedRequest):
        calls_grow["n"] += 1
        if calls_grow["n"] == 1:
            return 200, {"MediaContainer": {"totalSize": 2, "size": 1, "Metadata": [{"ratingKey": "1", "Media": [{"Part": [{"file": "/a/1.mp4"}]}]}]}}
        if calls_grow["n"] == 2:
            return 200, {"MediaContainer": {"totalSize": 3, "size": 1, "Metadata": [{"ratingKey": "2", "Media": [{"Part": [{"file": "/a/2.mp4"}]}]}]}}
        return 200, {"MediaContainer": {"totalSize": 3, "size": 1, "Metadata": [{"ratingKey": "3", "Media": [{"Part": [{"file": "/a/3.mp4"}]}]}]}}

    c_grow, _ = _make_client(grow_handler)
    assert [p.part_file for p in c_grow.fetch_section_active_parts(ep, "5", "movie", page_size=1)] == ["/a/1.mp4", "/a/2.mp4", "/a/3.mp4"]

    # 2. 翻页途中总数缩小导致下一页 start >= totalSize 且 Metadata 为空 -> 正常结束
    calls_shrink = {"n": 0}

    def shrink_handler(_req: _RecordedRequest):
        calls_shrink["n"] += 1
        if calls_shrink["n"] == 1:
            return 200, {"MediaContainer": {"totalSize": 2, "size": 1, "Metadata": [{"ratingKey": "1", "Media": [{"Part": [{"file": "/a/1.mp4"}]}]}]}}
        return 200, {"MediaContainer": {"totalSize": 1, "size": 0, "Metadata": []}}

    c_shrink, _ = _make_client(shrink_handler)
    assert [p.part_file for p in c_shrink.fetch_section_active_parts(ep, "5", "movie", page_size=1)] == ["/a/1.mp4"]

    # 3. 翻页途中顺序变化导致 ratingKey 跨页重复 -> 去重不报错
    calls_dup = {"n": 0}

    def dup_handler(_req: _RecordedRequest):
        calls_dup["n"] += 1
        if calls_dup["n"] == 1:
            return 200, {"MediaContainer": {"totalSize": 2, "size": 1, "Metadata": [{"ratingKey": "1", "Media": [{"Part": [{"file": "/a/1.mp4"}]}]}]}}
        return 200, {"MediaContainer": {"totalSize": 2, "size": 1, "Metadata": [{"ratingKey": "1", "Media": [{"Part": [{"file": "/a/1.mp4"}]}]}]}}

    c_dup, _ = _make_client(dup_handler)
    assert [p.part_file for p in c_dup.fetch_section_active_parts(ep, "5", "movie", page_size=1)] == ["/a/1.mp4"]


def test_fetch_section_items_active_parts_verifies_pagination_params_and_skips_deleted_at() -> None:
    def handler(req: _RecordedRequest):
        assert req.path == "/library/sections/6/all"
        assert req.query.get("type") == "4"
        assert req.query.get("X-Plex-Container-Start") == "0"
        assert "excludeElements" in req.query and "excludeFields" in req.query
        ids = req.query.get("id")
        if ids == "10,11":
            assert req.query.get("X-Plex-Container-Size") == "2"
            return 200, {
                "MediaContainer": {
                    "totalSize": 1,
                    "size": 1,
                    "Metadata": [
                        {
                            "ratingKey": "10",
                            "Media": [
                                {"id": 1, "deletedAt": 1798000000, "Part": [{"file": "/plex/a/Show/Season 1/e1.mp4"}]},
                                {"id": 2, "Part": [{"file": "/plex/b/Show/Season 1/e1.mp4"}]},
                            ],
                        }
                    ],
                }
            }
        if ids == "99":
            assert req.query.get("X-Plex-Container-Size") == "1"
            return 200, {"MediaContainer": {"totalSize": 0, "size": 0}}
        return 200, {"MediaContainer": {"totalSize": 2, "size": 1, "Metadata": [{"ratingKey": "50", "Media": [{"Part": []}]}]}}

    client, adapter = _make_client(handler)
    ep = PlexServerEndpoint("Plex", "http://127.0.0.1:32400", "tok")

    res = client.fetch_section_items_active_parts(ep, "6", "show", ["10", "11"])
    assert set(res.keys()) == {"10"}
    assert [p.part_file for p in res["10"]] == ["/plex/b/Show/Season 1/e1.mp4"]
    assert client.fetch_section_items_active_parts(ep, "6", "show", ["99"]) == {}
    with pytest.raises(PlexClientError):
        client.fetch_section_items_active_parts(ep, "6", "show", ["50"])
    with pytest.raises(PlexClientError):
        client.fetch_section_items_active_parts(ep, "8", "artist", ["1"])
    assert all(not call.path.startswith("/library/metadata/") for call in adapter.calls)


def test_is_server_scanning_combines_all_sections_refreshing_and_activities() -> None:
    ep = PlexServerEndpoint("Plex", "http://127.0.0.1:32400", "tok")

    # 1. 全部库 refreshing=False 且 /activities 只有非扫描活动 -> False
    client_idle, ad_idle = _make_client(
        lambda req: (
            (200, {"MediaContainer": {"Directory": [{"key": "1", "refreshing": False}, {"key": "5", "refreshing": 0}]}})
            if req.path == "/library/sections"
            else (
                200,
                {
                    "MediaContainer": {
                        "size": 1,
                        "Activity": [{"uuid": "a1", "type": "library.update.item.metadata"}],
                    }
                },
            )
        )
    )
    assert client_idle.is_server_scanning(ep) is False
    assert [c.path for c in ad_idle.calls] == ["/library/sections", "/activities"]
    assert all(not c.path.startswith("/library/metadata/") for c in ad_idle.calls)

    # 2. 任意库（哪怕不是目标库）refreshing=True -> 立即返回 True 且短路不请求 /activities
    client_sec_busy, ad_sec_busy = _make_client(
        lambda req: (200, {"MediaContainer": {"Directory": [{"key": "1", "refreshing": True}, {"key": "5", "refreshing": False}]}})
    )
    assert client_sec_busy.is_server_scanning(ep) is True
    assert [c.path for c in ad_sec_busy.calls] == ["/library/sections"]

    # 3. /library/sections 均 False，但 /activities 含 library.update.section -> True
    client_act_busy, _ = _make_client(
        lambda req: (
            (200, {"MediaContainer": {"Directory": [{"key": "5", "refreshing": False}]}})
            if req.path == "/library/sections"
            else (
                200,
                {
                    "MediaContainer": {
                        "size": 1,
                        "Activity": [{"uuid": "u1", "type": "library.update.section", "Context": {"librarySectionID": "5"}}],
                    }
                },
            )
        )
    )
    assert client_act_busy.is_server_scanning(ep) is True

    # 4. 任一接口返回 500 或结构异常均抛 PlexClientError
    client_err1, _ = _make_client(lambda _req: (500, {}))
    with pytest.raises(PlexClientError):
        client_err1.is_server_scanning(ep)

    client_err2, _ = _make_client(
        lambda req: (200, {"MediaContainer": {"Directory": []}})
        if req.path == "/library/sections"
        else (503, {})
    )
    with pytest.raises(PlexClientError):
        client_err2.is_server_scanning(ep)
