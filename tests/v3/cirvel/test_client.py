"""
Cirvel HTTP 客户端单测：服务器三态识别、令牌头隔离、媒体库采样、局部扫描与 deletedAt 判定。
"""

from __future__ import annotations

import json

import httpx2
import pytest

from app.plugins.cirvel.client import (
    CirvelHttpClient,
    PlexClientError,
    PlexServerEndpoint,
    normalize_host,
    normalize_posix_path,
)


def _make_client(handler) -> CirvelHttpClient:
    return CirvelHttpClient(transport=httpx2.MockTransport(handler))


def test_endpoint_redacts_token_and_normalizes_host() -> None:
    endpoint = PlexServerEndpoint(name="LabPlex", host="[::1]:32400/", token="secret-token-xyz")
    assert endpoint.host == "http://[::1]:32400"
    assert "secret-token-xyz" not in repr(endpoint)
    assert normalize_host("https://plex.example:32400/") == "https://plex.example:32400"
    assert normalize_posix_path("/plex-media//hybrid\\tv-local/") == "/plex-media/hybrid/tv-local"
    assert normalize_posix_path("/") == "/"


def test_probe_identifies_cirvel_integration_and_sends_token_only_in_header() -> None:
    seen_requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen_requests.append(request)
        assert "X-Plex-Token" not in str(request.url)
        assert request.headers.get("X-Plex-Token") == "admin-token"
        if request.url.path == "/cirvel/api/runtime/integration/v1/info":
            return httpx2.Response(
                200,
                json={
                    "api_version": 1,
                    "server_id": "machine-0155",
                    "version": "0.1.55",
                    "boot_id": "boot-abc",
                    "latest_cursor": 42,
                    "features": ["media.deleted"],
                    "future_field": "ignored",
                },
            )
        return httpx2.Response(404)

    client = _make_client(handler)
    try:
        endpoint = PlexServerEndpoint(name="CirvelNew", host="http://127.0.0.1:32400", token="admin-token")
        result = client.probe_server(endpoint)
        assert result.kind == "cirvel_integration"
        assert result.server_id == "machine-0155"
        assert result.cirvel_version == "0.1.55"
        assert result.api_version == 1
        assert result.boot_id == "boot-abc"
        assert result.latest_cursor == 42
        assert result.features == ("media.deleted",)
        assert len(seen_requests) == 1
    finally:
        client.close()


def test_probe_identifies_legacy_cirvel_without_integration_v1() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/cirvel/api/runtime/integration/v1/info":
            return httpx2.Response(404, json={"error": "not_found"})
        if request.url.path == "/cirvel/health":
            return httpx2.Response(200, json={"status": "ok", "plexWeb": "4.160.0"})
        if request.url.path == "/identity":
            return httpx2.Response(
                200,
                json={"MediaContainer": {"machineIdentifier": "machine-0151", "version": "1.43.6"}},
            )
        return httpx2.Response(500)

    client = _make_client(handler)
    try:
        endpoint = PlexServerEndpoint(name="CirvelOld", host="http://[::1]:32400", token="tok")
        result = client.probe_server(endpoint)
        assert result.kind == "cirvel_legacy"
        assert result.server_id == "machine-0151"
        assert result.plex_version == "1.43.6"
        assert result.error is None
    finally:
        client.close()


def test_probe_identifies_official_plex_json_and_xml_identity() -> None:
    xml_body = '<?xml version="1.0" encoding="UTF-8"?><MediaContainer machineIdentifier="plex-xml-id" version="1.43.6"/>'

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path in {"/cirvel/api/runtime/integration/v1/info", "/cirvel/health"}:
            return httpx2.Response(404, text="<html><body>404 Not Found</body></html>")
        if request.url.path == "/identity":
            return httpx2.Response(200, text=xml_body, headers={"Content-Type": "application/xml"})
        return httpx2.Response(500)

    client = _make_client(handler)
    try:
        endpoint = PlexServerEndpoint(name="Official", host="http://127.0.0.1:32400", token="tok")
        result = client.probe_server(endpoint)
        assert result.kind == "official_plex"
        assert result.server_id == "plex-xml-id"
        assert result.plex_version == "1.43.6"
    finally:
        client.close()


@pytest.mark.parametrize(
    "status_code,body,expected_substr",
    [
        (403, {"error": "unclaimed", "message": "服务器还没有认领"}, "unclaimed"),
        (401, {"error": "admin_required", "message": "需要管理员权限"}, "admin_required"),
        (403, {"error": "secure_required"}, "secure_required"),
        (503, {"error": "plex_unavailable"}, "plex_unavailable"),
    ],
)
def test_probe_returns_unknown_on_auth_unclaimed_or_server_errors(
    status_code: int,
    body: dict,
    expected_substr: str,
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status_code, json=body)

    client = _make_client(handler)
    try:
        endpoint = PlexServerEndpoint(name="S", host="http://127.0.0.1:32400", token="tok")
        result = client.probe_server(endpoint)
        assert result.kind == "unknown"
        assert result.error and expected_substr in result.error
    finally:
        client.close()


def test_probe_returns_unknown_on_network_error_or_broken_proxy() -> None:
    def net_fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    client = _make_client(net_fail)
    try:
        endpoint = PlexServerEndpoint(name="Down", host="http://127.0.0.1:32400", token="tok")
        result = client.probe_server(endpoint)
        assert result.kind == "unknown"
        assert result.error is not None
    finally:
        client.close()

    # 全部路径均 404（非存活 Plex 实例）不得误判为官方 Plex。
    broken = _make_client(lambda _req: httpx2.Response(404))
    try:
        res = broken.probe_server(PlexServerEndpoint(name="Broken", host="http://127.0.0.1:32400", token="tok"))
        assert res.kind == "unknown"
    finally:
        broken.close()


def test_fetch_libraries_and_samples_skip_deleted_media() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/library/sections":
            return httpx2.Response(
                200,
                json={
                    "MediaContainer": {
                        "Directory": [
                            {
                                "key": "1",
                                "title": "Local Movies",
                                "type": "movie",
                                "Location": [{"path": "/plex-media/local/movies"}],
                            },
                            {
                                "key": "5",
                                "title": "Hybrid Movies",
                                "type": "movie",
                                "Location": [
                                    {"path": "/plex-media/hybrid/movies-local"},
                                    {"path": "/plex-media/hybrid/movies-strm"},
                                ],
                            },
                        ]
                    }
                },
            )
        if request.url.path == "/library/sections/5/all":
            return httpx2.Response(
                200,
                json={
                    "MediaContainer": {
                        "totalSize": 1,
                        "Metadata": [
                            {
                                "ratingKey": "10",
                                "Media": [
                                    {
                                        "id": 100,
                                        "deletedAt": 1798234698,
                                        "Part": [{"file": "/plex-media/hybrid/movies-local/Old/Old.mp4", "size": 111}],
                                    },
                                    {
                                        "id": 101,
                                        "Part": [{"file": "/plex-media/hybrid/movies-local/Active/Active.mp4", "size": 222}],
                                    },
                                    {
                                        "id": 102,
                                        "Part": [{"file": "/plex-media/hybrid/movies-strm/Active/Active.strm", "size": 99999}],
                                    },
                                ],
                            }
                        ],
                    }
                },
            )
        return httpx2.Response(404)

    client = _make_client(handler)
    try:
        ep = PlexServerEndpoint(name="LabPlex", host="http://127.0.0.1:32400", token="tok")
        libs = client.fetch_libraries(ep)
        assert len(libs) == 2
        assert libs[0].is_multi_root is False
        assert libs[1].is_multi_root is True

        samples = client.fetch_section_samples(ep, "5", "movie", libs[1].locations)
        local_samples = samples["/plex-media/hybrid/movies-local"]
        strm_samples = samples["/plex-media/hybrid/movies-strm"]
        assert [s.rel_path for s in local_samples] == ["Active/Active.mp4"]
        assert local_samples[0].size == 222
        assert local_samples[0].is_strm is False
        assert [s.rel_path for s in strm_samples] == ["Active/Active.strm"]
        assert strm_samples[0].is_strm is True
    finally:
        client.close()


def test_has_active_local_media_handles_deleted_at_and_raises_on_error() -> None:
    mode = {"state": "active"}

    def handler(request: httpx2.Request) -> httpx2.Response:
        if mode["state"] == "error":
            return httpx2.Response(503, json={"error": "plex_unavailable"})
        if mode["state"] == "active":
            media = [
                {"id": 1, "Part": [{"file": "/plex-media/hybrid/tv-local/Show/Season 1/E01.mp4"}]},
                {"id": 2, "Part": [{"file": "/plex-media/hybrid/tv-strm/Show/Season 1/E01.strm"}]},
            ]
        elif mode["state"] == "soft_deleted":
            media = [
                {
                    "id": 1,
                    "deletedAt": 1798234698,
                    "Part": [{"file": "/plex-media/hybrid/tv-local/Show/Season 1/E01.mp4"}],
                },
                {"id": 2, "Part": [{"file": "/plex-media/hybrid/tv-strm/Show/Season 1/E01.strm"}]},
            ]
        else:
            media = [
                {"id": 2, "Part": [{"file": "/plex-media/hybrid/tv-strm/Show/Season 1/E01.strm"}]},
            ]
        return httpx2.Response(
            200,
            json={"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "1", "Media": media}]}},
        )

    client = _make_client(handler)
    ep = PlexServerEndpoint(name="LabPlex", host="http://127.0.0.1:32400", token="tok")
    try:
        assert client.has_active_local_media(ep, "6", "show", "/plex-media/hybrid/tv-local/Show/Season 1") is True

        mode["state"] = "soft_deleted"
        assert client.has_active_local_media(ep, "6", "show", "/plex-media/hybrid/tv-local/Show/Season 1") is False

        mode["state"] = "hard_deleted"
        assert client.has_active_local_media(ep, "6", "show", "/plex-media/hybrid/tv-local/Show/Season 1") is False

        mode["state"] = "error"
        with pytest.raises(PlexClientError):
            client.has_active_local_media(ep, "6", "show", "/plex-media/hybrid/tv-local/Show/Season 1")

        # close 后按需重建，避免重载时持有已关闭连接池。
        client.close()
        mode["state"] = "hard_deleted"
        assert client.has_active_local_media(ep, "6", "show", "/plex-media/hybrid/tv-local/Show/Season 1") is False
    finally:
        client.close()


def test_refresh_section_path_sends_encoded_path_param() -> None:
    captured: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        captured.append(request)
        return httpx2.Response(200, text=json.dumps({}))

    client = _make_client(handler)
    try:
        ep = PlexServerEndpoint(name="LabPlex", host="http://127.0.0.1:32400", token="tok")
        client.refresh_section_path(ep, "6", "/plex-media/hybrid/tv-local/琅琊榜 (2015)/Season 1")
        assert len(captured) == 1
        assert captured[0].url.path == "/library/sections/6/refresh"
        assert captured[0].url.params.get("path") == "/plex-media/hybrid/tv-local/琅琊榜 (2015)/Season 1"
    finally:
        client.close()
