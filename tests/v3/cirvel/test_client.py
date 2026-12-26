"""
Cirvel HTTP 客户端单测：URL 脱敏、内网 HTTPS verify=False、只读探测、大库分页与残缺应答防御。
"""

from __future__ import annotations

import json
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from requests.adapters import BaseAdapter

from app.plugins.cirvel.client import (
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
        self.scheme = parts.scheme
        self.host = parts.hostname or ""
        self.port = parts.port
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

    try:
        res = client.probe_server(ep)
    finally:
        client.close()

    assert res.kind == "official_plex"
    assert res.server_id == "lan-plex-id"
    assert adapter.calls
    for call in adapter.calls:
        assert call.method == "GET"
        assert call.verify is False
        assert call.headers.get("X-Plex-Token") == "SUPER_SECRET"
        assert "SUPER_SECRET" not in call.url
        assert "LEAKED" not in call.url


def test_probe_distinguishes_official_legacy_integration_and_unknown() -> None:
    # 1. Cirvel 0.1.55+（含未知扩展字段，应忽略）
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

    # 2. 旧版 Cirvel（无 integration/v1，有 /cirvel/health）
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

    # 3. 403 unclaimed -> unknown（不泄露令牌）
    client3, _ = _make_client(lambda _req: (403, {"error": "unclaimed"}))
    res3 = client3.probe_server(PlexServerEndpoint("S3", "http://127.0.0.1:32400", "SECRET_TOK"))
    assert res3.kind == "unknown"
    assert res3.error and "认领" in res3.error
    assert "SECRET_TOK" not in res3.error

    # 4. 连接异常 -> unknown
    def fail_conn(_req: _RecordedRequest):
        raise requests.exceptions.ConnectionError("refused")

    client4, _ = _make_client(fail_conn)
    res4 = client4.probe_server(PlexServerEndpoint("S4", "http://127.0.0.1:32400", "tok"))
    assert res4.kind == "unknown"
    assert res4.error


def test_fetch_section_active_parts_large_paginated_library_skips_deleted_at() -> None:
    total_strm = 3050
    items: list[dict[str, Any]] = [
        {
            "ratingKey": str(i),
            "Media": [{"id": i, "Part": [{"file": f"/plex/strm/Movie {i:04d}/Movie {i:04d}.strm"}]}],
        }
        for i in range(1, total_strm + 1)
    ]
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
        assert "excludeElements" in req.query
        assert "excludeFields" in req.query
        start = int(req.query["X-Plex-Container-Start"])
        size = int(req.query["X-Plex-Container-Size"])
        chunk = items[start : start + size]
        return 200, {"MediaContainer": {"totalSize": len(items), "size": len(chunk), "Metadata": chunk}}

    client, adapter = _make_client(handler)
    ep = PlexServerEndpoint("Plex", "http://127.0.0.1:32400", "tok")
    parts = client.fetch_section_active_parts(ep, "5", "movie", page_size=500)

    assert len(adapter.calls) == 7  # 3051 items / 500 = 7 pages
    files = {p.part_file for p in parts}
    assert "/plex/local/Target A (2020)/Target A (2020).mp4" in files
    assert "/plex/local/SoftDel (2020)/SoftDel.mp4" not in files
    assert len(files) == total_strm + 1


@pytest.mark.parametrize(
    "case",
    [
        "empty_with_positive_total",
        "missing_metadata_with_positive_total",
        "total_changes_mid_pagination",
        "size_mismatch",
        "missing_total_size",
        "item_missing_media",
        "media_missing_part",
        "http_500",
    ],
)
def test_fetch_section_active_parts_rejects_incomplete_or_mutating_responses(case: str) -> None:
    page_calls = {"n": 0}

    def handler(req: _RecordedRequest):
        page_calls["n"] += 1
        if case == "empty_with_positive_total":
            return 200, {"MediaContainer": {"totalSize": 900, "size": 0, "Metadata": []}}
        if case == "missing_metadata_with_positive_total":
            return 200, {"MediaContainer": {"totalSize": 900, "size": 0}}
        if case == "total_changes_mid_pagination":
            if page_calls["n"] == 1:
                meta = [{"ratingKey": "1", "Media": [{"Part": [{"file": "/a/1.mp4"}]}]}]
                return 200, {"MediaContainer": {"totalSize": 2, "size": 1, "Metadata": meta}}
            meta = [{"ratingKey": "2", "Media": [{"Part": [{"file": "/a/2.mp4"}]}]}]
            return 200, {"MediaContainer": {"totalSize": 3, "size": 1, "Metadata": meta}}
        if case == "size_mismatch":
            meta = [{"ratingKey": "1", "Media": [{"Part": [{"file": "/a/1.mp4"}]}]}]
            return 200, {"MediaContainer": {"totalSize": 2, "size": 2, "Metadata": meta}}
        if case == "missing_total_size":
            return 200, {"MediaContainer": {"size": 0, "Metadata": []}}
        if case == "item_missing_media":
            return 200, {"MediaContainer": {"totalSize": 1, "size": 1, "Metadata": [{"ratingKey": "1"}]}}
        if case == "media_missing_part":
            return 200, {"MediaContainer": {"totalSize": 1, "size": 1, "Metadata": [{"ratingKey": "1", "Media": [{}]}]}}
        return 500, {"error": "boom"}

    client, _ = _make_client(handler)
    ep = PlexServerEndpoint("Plex", "http://127.0.0.1:32400", "tok")
    with pytest.raises(PlexClientError):
        client.fetch_section_active_parts(ep, "5", "movie", page_size=1)


def test_fetch_section_items_active_parts_filters_by_id_skips_deleted_at_and_rejects_corruption() -> None:
    def handler(req: _RecordedRequest):
        assert req.path == "/library/sections/6/all"
        assert not req.path.startswith("/library/metadata/")
        assert req.query.get("type") == "4"
        assert "excludeElements" in req.query and "excludeFields" in req.query
        ids = req.query.get("id")
        if ids == "10,11":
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

    assert all(not call.path.startswith("/library/metadata/") for call in adapter.calls)
