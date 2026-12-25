"""
Plex 与 Cirvel 只读 HTTP 探测、媒体库查询、局部扫描与 integration/v1 客户端。
"""

from __future__ import annotations

import threading
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx2

from .schemas import (
    IntegrationEventsPage,
    IntegrationInfo,
    PlexLibraryInfo,
    ServerKind,
)

# Plex 媒体库类型到 /all?type= 查询编号的映射。
SECTION_MEDIA_TYPE_MAP: dict[str, int] = {
    "movie": 1,
    "show": 4,
    "artist": 10,
    "music": 10,
}


def normalize_host(host: str) -> str:
    """
    规范化 Plex 服务根地址，保留 IPv6 形式并去除末尾斜杠。
    """
    cleaned = (host or "").strip()
    if not cleaned:
        return ""
    if not cleaned.startswith(("http://", "https://")):
        cleaned = f"http://{cleaned}"
    return cleaned.rstrip("/")


def normalize_posix_path(path: str) -> str:
    """
    规范化 POSIX 风格路径，去除冗余斜杠与尾部斜杠（根路径除外）。
    """
    raw = (path or "").strip().replace("\\", "/")
    if not raw:
        return ""
    leading_slash = raw.startswith("/")
    parts = [part for part in raw.split("/") if part and part != "."]
    if leading_slash:
        return "/" + "/".join(parts)
    return "/".join(parts)


@dataclass(frozen=True, slots=True)
class PlexServerEndpoint:
    """
    单个 Plex 媒体服务器连接端点；序列化输出始终隐藏访问令牌。
    """

    name: str
    host: str
    token: str = field(repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "host", normalize_host(self.host))
        object.__setattr__(self, "token", (self.token or "").strip())


@dataclass(frozen=True, slots=True)
class PlexFileSample:
    """
    从 Plex 媒体库采样的单个文件路径与大小信息。
    """

    plex_file: str
    rel_path: str
    size: Optional[int]
    is_strm: bool


@dataclass(frozen=True, slots=True)
class ServerProbeResult:
    """
    单次只读探测得到的服务器类型与基础元数据。
    """

    kind: ServerKind
    server_id: Optional[str] = None
    cirvel_version: Optional[str] = None
    plex_version: Optional[str] = None
    api_version: Optional[int] = None
    boot_id: Optional[str] = None
    latest_cursor: Optional[int] = None
    features: tuple[str, ...] = ()
    error: Optional[str] = None


class PlexClientError(RuntimeError):
    """
    与 Plex 或 Cirvel 通信失败或收到非预期响应时抛出。
    """

    def __init__(self, message: str, *, status_code: Optional[int] = None, error_code: Optional[str] = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code


class CirvelHttpClient:
    """
    基于 HTTPX2 的 Plex/Cirvel HTTP 客户端，令牌仅经请求头发送，不写入 URL 或日志。
    """

    def __init__(
        self,
        *,
        timeout: float = 10.0,
        client_identifier: str = "moviepilot-plugin-cirvel",
        transport: Optional[httpx2.BaseTransport] = None,
    ) -> None:
        self._timeout = timeout
        self._client_identifier = client_identifier
        self._transport = transport
        self._client_lock = threading.Lock()
        self._client: Optional[httpx2.Client] = None

    def _get_client(self) -> httpx2.Client:
        with self._client_lock:
            if self._client is None:
                self._client = httpx2.Client(
                    timeout=self._timeout,
                    follow_redirects=False,
                    trust_env=False,
                    transport=self._transport,
                )
            return self._client

    def close(self) -> None:
        """
        关闭底层连接池；后续若插件重新启用会按需重建，避免子模块持有已关闭客户端。
        """
        with self._client_lock:
            client = self._client
            self._client = None
        if client is not None:
            client.close()

    def _headers(self, endpoint: PlexServerEndpoint) -> dict[str, str]:
        """
        构造标准请求头；令牌仅通过 X-Plex-Token 头传递。
        """
        headers = {
            "Accept": "application/json",
            "X-Plex-Client-Identifier": self._client_identifier,
        }
        if endpoint.token:
            headers["X-Plex-Token"] = endpoint.token
        return headers

    def _request(
        self,
        endpoint: PlexServerEndpoint,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> httpx2.Response:
        if not endpoint.host:
            raise PlexClientError("媒体服务器地址为空")
        url = f"{endpoint.host}{path}"
        client = self._get_client()
        try:
            return client.request(
                method,
                url,
                params=params,
                headers=self._headers(endpoint),
                timeout=timeout if timeout is not None else self._timeout,
            )
        except httpx2.RequestError as exc:
            raise PlexClientError(f"请求失败：{exc.__class__.__name__}") from exc

    @staticmethod
    def _parse_json_object(response: httpx2.Response) -> Optional[dict[str, Any]]:
        try:
            payload = response.json()
        except ValueError:
            return None
        return payload if isinstance(payload, dict) else None

    @classmethod
    def _extract_error_detail(cls, response: httpx2.Response) -> tuple[Optional[str], str]:
        payload = cls._parse_json_object(response)
        if payload:
            code = payload.get("error")
            message = payload.get("message")
            if isinstance(code, str) and code.strip():
                clean_code = code.strip()
                if isinstance(message, str) and message.strip():
                    return clean_code, f"HTTP {response.status_code} ({clean_code}: {message.strip()})"
                return clean_code, f"HTTP {response.status_code} ({clean_code})"
        return None, f"HTTP {response.status_code}"

    @classmethod
    def _parse_identity_response(cls, response: httpx2.Response) -> tuple[Optional[str], Optional[str]]:
        """
        从 /identity 的 JSON 或 XML 响应中提取 machineIdentifier 与版本。
        """
        if response.status_code != 200:
            return None, None
        payload = cls._parse_json_object(response)
        if payload:
            container = payload.get("MediaContainer")
            if isinstance(container, dict):
                machine_id = container.get("machineIdentifier")
                version = container.get("version")
                if isinstance(machine_id, str) and machine_id.strip():
                    return machine_id.strip(), str(version).strip() if version else None
        text = response.text.strip()
        if text.startswith("<"):
            try:
                root = ET.fromstring(text)
            except ET.ParseError:
                return None, None
            machine_id = root.attrib.get("machineIdentifier")
            version = root.attrib.get("version")
            if machine_id and machine_id.strip():
                return machine_id.strip(), version.strip() if version else None
        return None, None

    def fetch_identity(self, endpoint: PlexServerEndpoint) -> tuple[Optional[str], Optional[str]]:
        """
        只读查询 Plex `/identity`，返回 `(machineIdentifier, plex_version)`。
        """
        response = self._request(endpoint, "GET", "/identity")
        return self._parse_identity_response(response)

    def probe_server(self, endpoint: PlexServerEndpoint) -> ServerProbeResult:
        """
        只读识别单个 Plex 服务器类型：官方 Plex、旧版 Cirvel、支持 integration/v1 的 Cirvel 或未知。

        探测不修改服务器任何状态；遇到认证受限、未认领、5xx 或网络异常时返回 unknown，由调用方稍后重试。
        """
        if not endpoint.host or not endpoint.token:
            return ServerProbeResult(kind="unknown", error="Plex 地址或令牌未配置")

        try:
            info_resp = self._request(endpoint, "GET", "/cirvel/api/runtime/integration/v1/info")
        except PlexClientError as exc:
            return ServerProbeResult(kind="unknown", error=str(exc))

        if info_resp.status_code == 200:
            payload = self._parse_json_object(info_resp)
            if payload is None:
                return ServerProbeResult(kind="unknown", error="integration/v1/info 返回非 JSON 内容")
            try:
                info = IntegrationInfo.model_validate(payload)
            except Exception as exc:  # noqa: BLE001
                return ServerProbeResult(kind="unknown", error=f"integration/v1/info 结构无效：{exc}")
            if info.api_version < 1 or not info.boot_id.strip():
                return ServerProbeResult(kind="unknown", error="integration/v1/info 缺少有效版本或启动标识")
            return ServerProbeResult(
                kind="cirvel_integration",
                server_id=info.server_id,
                cirvel_version=info.version,
                api_version=info.api_version,
                boot_id=info.boot_id,
                latest_cursor=info.latest_cursor,
                features=tuple(info.features),
            )

        if info_resp.status_code != 404:
            _, detail = self._extract_error_detail(info_resp)
            return ServerProbeResult(kind="unknown", error=f"探测 integration/v1 失败：{detail}")

        # 404 可能是官方 Plex，也可能是没有 integration/v1 的旧版 Cirvel；通过只读 /cirvel/health 区分。
        try:
            health_resp = self._request(endpoint, "GET", "/cirvel/health")
        except PlexClientError as exc:
            return ServerProbeResult(kind="unknown", error=str(exc))

        if health_resp.status_code == 200:
            health_payload = self._parse_json_object(health_resp)
            if health_payload and isinstance(health_payload.get("status"), str) and health_payload["status"].strip():
                server_id: Optional[str] = None
                plex_version: Optional[str] = None
                try:
                    server_id, plex_version = self.fetch_identity(endpoint)
                except PlexClientError:
                    pass
                return ServerProbeResult(
                    kind="cirvel_legacy",
                    server_id=server_id,
                    plex_version=plex_version,
                )
            return ServerProbeResult(kind="unknown", error="/cirvel/health 响应内容无效")

        if health_resp.status_code != 404:
            _, detail = self._extract_error_detail(health_resp)
            return ServerProbeResult(kind="unknown", error=f"探测 /cirvel/health 失败：{detail}")

        # 两个 Cirvel 端点均返回 404，再核对 /identity 确认为存活的官方 Plex 实例。
        try:
            identity_resp = self._request(endpoint, "GET", "/identity")
        except PlexClientError as exc:
            return ServerProbeResult(kind="unknown", error=str(exc))

        machine_id, plex_version = self._parse_identity_response(identity_resp)
        if machine_id:
            return ServerProbeResult(
                kind="official_plex",
                server_id=machine_id,
                plex_version=plex_version,
            )
        _, detail = self._extract_error_detail(identity_resp)
        return ServerProbeResult(kind="unknown", error=f"探测 Plex /identity 失败：{detail}")

    def fetch_libraries(self, endpoint: PlexServerEndpoint) -> list[PlexLibraryInfo]:
        """
        拉取 Plex 全部媒体库及其根目录列表。
        """
        response = self._request(endpoint, "GET", "/library/sections")
        if response.status_code != 200:
            code, detail = self._extract_error_detail(response)
            raise PlexClientError(
                f"读取 Plex 媒体库列表失败：{detail}",
                status_code=response.status_code,
                error_code=code,
            )
        payload = self._parse_json_object(response)
        if not payload or not isinstance(payload.get("MediaContainer"), dict):
            raise PlexClientError("Plex 媒体库列表响应格式无效")
        directories = payload["MediaContainer"].get("Directory") or []
        if not isinstance(directories, list):
            raise PlexClientError("Plex 媒体库列表缺少 Directory 数组")

        libraries: list[PlexLibraryInfo] = []
        for entry in directories:
            if not isinstance(entry, dict):
                continue
            key = entry.get("key")
            if key is None:
                continue
            sec_id = str(key).strip()
            title = str(entry.get("title") or sec_id).strip()
            sec_type = str(entry.get("type") or "").strip().lower()
            raw_locations = entry.get("Location") or []
            seen: set[str] = set()
            locations: list[str] = []
            if isinstance(raw_locations, list):
                for loc in raw_locations:
                    if not isinstance(loc, dict):
                        continue
                    normalized = normalize_posix_path(str(loc.get("path") or ""))
                    if normalized and normalized not in seen:
                        seen.add(normalized)
                        locations.append(normalized)
            libraries.append(
                PlexLibraryInfo(
                    id=sec_id,
                    title=title,
                    type=sec_type,
                    locations=locations,
                    is_multi_root=len(locations) > 1,
                )
            )
        return libraries

    def fetch_section_samples(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        section_type: str,
        locations: list[str],
        *,
        samples_per_root: int = 10,
        page_size: int = 200,
        max_pages: int = 10,
    ) -> dict[str, list[PlexFileSample]]:
        """
        分页采样媒体库内的有效文件路径（跳过已带 deletedAt 的软删条目），供目录前缀推导核对使用。
        """
        media_type_int = SECTION_MEDIA_TYPE_MAP.get(section_type)
        normalized_roots = [normalize_posix_path(loc) for loc in locations if normalize_posix_path(loc)]
        result: dict[str, list[PlexFileSample]] = {root: [] for root in normalized_roots}
        if media_type_int is None or not normalized_roots:
            return result

        seen_files: dict[str, set[str]] = {root: set() for root in normalized_roots}
        start = 0
        for _ in range(max_pages):
            response = self._request(
                endpoint,
                "GET",
                f"/library/sections/{section_id}/all",
                params={
                    "type": media_type_int,
                    "X-Plex-Container-Start": start,
                    "X-Plex-Container-Size": page_size,
                },
            )
            if response.status_code != 200:
                code, detail = self._extract_error_detail(response)
                raise PlexClientError(
                    f"采样 Plex 媒体库 {section_id} 失败：{detail}",
                    status_code=response.status_code,
                    error_code=code,
                )
            payload = self._parse_json_object(response)
            if not payload or not isinstance(payload.get("MediaContainer"), dict):
                raise PlexClientError(f"Plex 媒体库 {section_id} 采样响应格式无效")
            container = payload["MediaContainer"]
            metadata_list = container.get("Metadata") or []
            if not isinstance(metadata_list, list):
                break
            for item in metadata_list:
                if not isinstance(item, dict):
                    continue
                for media in item.get("Media") or []:
                    if not isinstance(media, dict):
                        continue
                    if media.get("deletedAt"):
                        continue
                    for part in media.get("Part") or []:
                        if not isinstance(part, dict):
                            continue
                        part_file = normalize_posix_path(str(part.get("file") or ""))
                        if not part_file:
                            continue
                        raw_size = part.get("size")
                        size = int(raw_size) if isinstance(raw_size, int) and raw_size >= 0 else None
                        is_strm = part_file.lower().endswith(".strm")
                        for root in normalized_roots:
                            if len(result[root]) >= samples_per_root:
                                continue
                            prefix = "/" if root == "/" else root + "/"
                            if not part_file.startswith(prefix):
                                continue
                            rel_path = part_file[len(prefix):]
                            if not rel_path or part_file in seen_files[root]:
                                continue
                            seen_files[root].add(part_file)
                            result[root].append(
                                PlexFileSample(
                                    plex_file=part_file,
                                    rel_path=rel_path,
                                    size=size,
                                    is_strm=is_strm,
                                )
                            )
            if all(len(samples) >= samples_per_root for samples in result.values()):
                break
            total_size = container.get("totalSize")
            page_count = len(metadata_list)
            if page_count == 0:
                break
            start += page_count
            if isinstance(total_size, int) and start >= total_size:
                break
            if total_size is None and page_count < page_size:
                break
        return result

    def refresh_section_path(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        plex_dir: str,
    ) -> None:
        """
        向 Plex 指定媒体库子目录发起一次局部扫描。
        """
        normalized_dir = normalize_posix_path(plex_dir)
        response = self._request(
            endpoint,
            "GET",
            f"/library/sections/{section_id}/refresh",
            params={"path": normalized_dir},
        )
        if not (200 <= response.status_code < 300):
            code, detail = self._extract_error_detail(response)
            raise PlexClientError(
                f"触发 Plex 局部扫描失败：{detail}",
                status_code=response.status_code,
                error_code=code,
            )

    def has_active_local_media(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        section_type: str,
        plex_dir: str,
        *,
        page_size: int = 500,
    ) -> bool:
        """
        检查 Plex 媒体库在指定目录下是否仍有未标记 deletedAt 的本地媒体版本。

        任何网络错误、非 200 状态或畸形响应均抛出 PlexClientError，绝不按「已不存在」处理。
        """
        media_type_int = SECTION_MEDIA_TYPE_MAP.get(section_type)
        if media_type_int is None:
            raise PlexClientError(f"不支持检查媒体库类型：{section_type}")

        normalized_dir = normalize_posix_path(plex_dir)
        if not normalized_dir:
            raise PlexClientError("待检查的 Plex 目录为空")
        dir_prefix = "/" if normalized_dir == "/" else normalized_dir + "/"

        start = 0
        while True:
            response = self._request(
                endpoint,
                "GET",
                f"/library/sections/{section_id}/all",
                params={
                    "type": media_type_int,
                    "X-Plex-Container-Start": start,
                    "X-Plex-Container-Size": page_size,
                },
            )
            if response.status_code != 200:
                code, detail = self._extract_error_detail(response)
                raise PlexClientError(
                    f"查询 Plex 媒体库 {section_id} 失败：{detail}",
                    status_code=response.status_code,
                    error_code=code,
                )
            payload = self._parse_json_object(response)
            if not payload or not isinstance(payload.get("MediaContainer"), dict):
                raise PlexClientError(f"Plex 媒体库 {section_id} 响应格式无效")
            container = payload["MediaContainer"]
            metadata_list = container.get("Metadata") or []
            if not isinstance(metadata_list, list):
                raise PlexClientError(f"Plex 媒体库 {section_id} 缺少有效 Metadata 列表")

            for item in metadata_list:
                if not isinstance(item, dict):
                    continue
                for media in item.get("Media") or []:
                    if not isinstance(media, dict):
                        continue
                    # 关掉自动清空回收站时 Plex 会在 Media 上写 deletedAt 软删标记，视为本地版本已脱钩。
                    if media.get("deletedAt"):
                        continue
                    for part in media.get("Part") or []:
                        if not isinstance(part, dict):
                            continue
                        part_file = normalize_posix_path(str(part.get("file") or ""))
                        if not part_file:
                            continue
                        if part_file == normalized_dir or part_file.startswith(dir_prefix):
                            return True

            total_size = container.get("totalSize")
            page_count = len(metadata_list)
            if page_count == 0:
                return False
            start += page_count
            if isinstance(total_size, int):
                if start >= total_size:
                    return False
            elif page_count < page_size:
                return False

    def fetch_integration_info(self, endpoint: PlexServerEndpoint) -> IntegrationInfo:
        """
        读取 Cirvel `integration/v1/info`。
        """
        response = self._request(endpoint, "GET", "/cirvel/api/runtime/integration/v1/info")
        if response.status_code != 200:
            code, detail = self._extract_error_detail(response)
            raise PlexClientError(
                f"读取 Cirvel integration/v1/info 失败：{detail}",
                status_code=response.status_code,
                error_code=code,
            )
        payload = self._parse_json_object(response)
        if payload is None:
            raise PlexClientError("Cirvel integration/v1/info 返回非 JSON 内容")
        try:
            return IntegrationInfo.model_validate(payload)
        except Exception as exc:  # noqa: BLE001
            raise PlexClientError(f"Cirvel integration/v1/info 解析失败：{exc}") from exc

    def fetch_integration_events(
        self,
        endpoint: PlexServerEndpoint,
        *,
        after: int,
        limit: int = 100,
    ) -> IntegrationEventsPage:
        """
        从 Cirvel `integration/v1/events` 拉取指定游标之后的事件页。
        """
        clamped_limit = max(1, min(int(limit), 200))
        response = self._request(
            endpoint,
            "GET",
            "/cirvel/api/runtime/integration/v1/events",
            params={"after": max(0, int(after)), "limit": clamped_limit},
        )
        if response.status_code != 200:
            code, detail = self._extract_error_detail(response)
            raise PlexClientError(
                f"拉取 Cirvel 事件失败：{detail}",
                status_code=response.status_code,
                error_code=code,
            )
        payload = self._parse_json_object(response)
        if payload is None:
            raise PlexClientError("Cirvel integration/v1/events 返回非 JSON 内容")
        try:
            return IntegrationEventsPage.model_validate(payload)
        except Exception as exc:  # noqa: BLE001
            raise PlexClientError(f"Cirvel integration/v1/events 解析失败：{exc}") from exc
