"""
Plex 与 Cirvel 只读探测、媒体库查询、局部扫描与 integration/v1 客户端。

基于宿主 RequestUtils 复用 MoviePilot 一致的内网 HTTPS 连接策略，令牌仅经 X-Plex-Token 请求头传递。
"""

from __future__ import annotations

import threading
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Optional
from urllib.parse import urlsplit

import requests

from app.sdk.network import RequestUtils

from .schemas import IntegrationEventsPage, IntegrationInfo, PlexLibraryInfo, ServerKind

# 仅查询可能包含 MoviePilot 整理媒体的库类型，照片库等不查不等。
SUPPORTED_SECTION_TYPES: dict[str, int] = {"movie": 1, "show": 4, "artist": 10, "music": 10}

# 裁剪与文件路径无关的演职员、流派、图片与观看状态节点，减轻大库查询负担。
_PLEX_EXCLUDE_ELEMENTS = (
    "Genre,Country,Rating,Collection,Director,Writer,Role,Producer,"
    "Similar,Style,Mood,Format,Guid,Image,OriginalImage"
)
_PLEX_EXCLUDE_FIELDS = (
    "summary,tagline,originalTitle,art,thumb,parentArt,parentThumb,"
    "grandparentArt,grandparentThumb,banner,viewOffset,viewCount,lastViewedAt"
)


def normalize_host(host: str) -> str:
    """提取协议、主机与端口，剥离 userinfo、路径、查询串与片段。"""
    cleaned = (host or "").strip()
    if not cleaned:
        return ""
    if not cleaned.startswith(("http://", "https://")):
        cleaned = f"http://{cleaned}"
    try:
        parsed = urlsplit(cleaned)
        port = parsed.port
    except ValueError:
        return ""
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    if port is not None and not (0 < port <= 65535):
        return ""
    host_part = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    return f"{scheme}://{host_part}{f':{port}' if port is not None else ''}"


def normalize_posix_path(path: str) -> str:
    """用标准库 PurePosixPath 规范化路径，折叠多余斜杠并去尾斜杠。"""
    raw = (path or "").strip().replace("\\", "/")
    if not raw:
        return ""
    if raw.startswith("/"):
        return PurePosixPath("/" + raw.lstrip("/")).as_posix()
    normalized = PurePosixPath(raw).as_posix()
    return "" if normalized == "." else normalized


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True, slots=True)
class PlexServerEndpoint:
    """单个 Plex 连接端点，调试输出隐藏访问令牌。"""

    name: str
    host: str
    token: str = field(repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "host", normalize_host(self.host))
        object.__setattr__(self, "token", (self.token or "").strip())


@dataclass(frozen=True, slots=True)
class ActivePlexPart:
    """Plex 中一条未标记 deletedAt 的有效文件记录。"""

    rating_key: str
    part_file: str
    plex_dir: str


@dataclass(frozen=True, slots=True)
class ServerProbeResult:
    """单次只读探测得到的服务器形态与基础信息。"""

    kind: ServerKind
    server_id: Optional[str] = None
    cirvel_version: Optional[str] = None
    error: Optional[str] = None


class PlexClientError(RuntimeError):
    """与 Plex 或 Cirvel 通信失败、权限受拒或应答残缺时抛出。"""

    def __init__(self, message: str, *, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class CirvelHttpClient:
    """
    面向 Plex 与 Cirvel 的只读与局部扫描 HTTP 客户端。

    每线程持有一个宿主 RequestUtils 会话（默认 verify=False），兼顾内网 HTTPS 兼容与多线程安全。
    """

    def __init__(
        self,
        *,
        timeout: float = 10.0,
        client_identifier: str = "moviepilot-plugin-cirvel",
        session_factory: Optional[Callable[[], requests.Session]] = None,
    ) -> None:
        self._timeout = timeout
        self._client_identifier = client_identifier
        self._session_factory = session_factory
        self._local = threading.local()
        self._http_lock = threading.Lock()
        self._closables: list[Any] = []

    def _get_http(self) -> RequestUtils:
        http = getattr(self._local, "http", None)
        if http is None:
            if self._session_factory is not None:
                session = self._session_factory()
                http = RequestUtils(session=session, timeout=self._timeout, verify=False)
                with self._http_lock:
                    self._closables.extend((http, session))
            else:
                http = RequestUtils(use_session=True, timeout=self._timeout, verify=False)
                with self._http_lock:
                    self._closables.append(http)
            self._local.http = http
        return http

    def close(self) -> None:
        """关闭全部线程持有的连接池，后续使用时按需重建。"""
        with self._http_lock:
            closables = list(self._closables)
            self._closables.clear()
        self._local = threading.local()
        for item in closables:
            try:
                item.close()
            except Exception:  # noqa: BLE001
                pass

    def _headers(self, endpoint: PlexServerEndpoint) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "X-Plex-Client-Identifier": self._client_identifier,
        }
        if endpoint.token:
            headers["X-Plex-Token"] = endpoint.token
        return headers

    def _get(
        self,
        endpoint: PlexServerEndpoint,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> requests.Response:
        if not endpoint.host:
            raise PlexClientError("媒体服务器地址为空或格式无效")
        try:
            response = self._get_http().get_res(
                f"{endpoint.host}{path}",
                params=params,
                headers=self._headers(endpoint),
                allow_redirects=False,
                raise_exception=True,
                timeout=timeout if timeout is not None else self._timeout,
            )
        except requests.exceptions.Timeout as exc:
            raise PlexClientError("连接超时，请检查服务是否在线") from exc
        except requests.exceptions.RequestException as exc:
            raise PlexClientError("暂时无法连接到服务，请检查服务状态与网络") from exc
        if response is None:
            raise PlexClientError("请求未收到有效应答")
        return response

    @staticmethod
    def _json_dict(response: requests.Response) -> Optional[dict[str, Any]]:
        try:
            payload = response.json()
        except ValueError:
            return None
        return payload if isinstance(payload, dict) else None

    @classmethod
    def _http_error(cls, response: requests.Response, action: str) -> PlexClientError:
        payload = cls._json_dict(response)
        code = payload.get("error").strip() if payload and isinstance(payload.get("error"), str) else ""
        if response.status_code == 401:
            msg = f"{action}被拒绝，请检查 MoviePilot 中填写的 Plex 令牌是否有效"
        elif response.status_code == 403:
            msg = f"{action}受限，请先完成 Plex 认领后再试" if code == "unclaimed" else f"{action}没有权限，请检查管理员令牌"
        elif response.status_code >= 500:
            msg = f"{action}时服务返回异常（HTTP {response.status_code}），稍后会自动重试"
        else:
            msg = f"{action}返回 HTTP {response.status_code}"
        return PlexClientError(msg, status_code=response.status_code)

    @classmethod
    def _parse_identity(cls, response: requests.Response) -> Optional[str]:
        if response.status_code != 200:
            return None
        payload = cls._json_dict(response)
        if payload and isinstance(payload.get("MediaContainer"), dict):
            mid = payload["MediaContainer"].get("machineIdentifier")
            if isinstance(mid, str) and mid.strip():
                return mid.strip()
        text = (response.text or "").strip()
        if text.startswith("<"):
            try:
                mid = ET.fromstring(text).attrib.get("machineIdentifier")
            except ET.ParseError:
                return None
            if mid and mid.strip():
                return mid.strip()
        return None

    @staticmethod
    def _extract_active_parts(metadata_list: list[Any]) -> dict[str, list[ActivePlexPart]]:
        by_key: dict[str, list[ActivePlexPart]] = {}
        for item in metadata_list:
            if not isinstance(item, dict):
                raise PlexClientError("Plex 返回的条目格式异常")
            rk = str(item.get("ratingKey") or "").strip()
            media_list = item.get("Media")
            if not rk or not isinstance(media_list, list):
                raise PlexClientError("Plex 返回的条目缺少媒体信息，稍后重新确认")
            parts: list[ActivePlexPart] = []
            for media in media_list:
                if not isinstance(media, dict):
                    raise PlexClientError("Plex 返回的媒体信息格式异常")
                part_list = media.get("Part")
                if not isinstance(part_list, list):
                    raise PlexClientError("Plex 返回的媒体条目缺少文件清单，稍后重新确认")
                # 关闭自动清空回收站时 Plex 会在 Media 上写 deletedAt，视为本地版本已摘除。
                if media.get("deletedAt"):
                    continue
                for part in part_list:
                    if not isinstance(part, dict):
                        raise PlexClientError("Plex 返回的文件记录格式异常")
                    part_file = normalize_posix_path(str(part.get("file") or ""))
                    if not part_file:
                        continue
                    parts.append(
                        ActivePlexPart(
                            rating_key=rk,
                            part_file=part_file,
                            plex_dir=normalize_posix_path(PurePosixPath(part_file).parent.as_posix()),
                        )
                    )
            if parts:
                by_key.setdefault(rk, []).extend(parts)
        return by_key

    def probe_server(self, endpoint: PlexServerEndpoint) -> ServerProbeResult:
        """只读识别官方 Plex、旧版 Cirvel、支持 integration/v1 的 Cirvel 或未知。"""
        if not endpoint.host or not endpoint.token:
            return ServerProbeResult(kind="unknown", error="Plex 地址或令牌未填写完整")

        try:
            info_resp = self._get(endpoint, "/cirvel/api/runtime/integration/v1/info")
        except PlexClientError as exc:
            return ServerProbeResult(kind="unknown", error=str(exc))

        if info_resp.status_code == 200:
            payload = self._json_dict(info_resp)
            if payload is None:
                return ServerProbeResult(kind="unknown", error="服务返回的 Cirvel 信息格式异常")
            try:
                info = IntegrationInfo.model_validate(payload)
            except Exception:  # noqa: BLE001
                return ServerProbeResult(kind="unknown", error="服务返回的 Cirvel 信息字段不完整")
            if info.api_version < 1 or not info.boot_id.strip():
                return ServerProbeResult(kind="unknown", error="服务返回的 Cirvel 版本或启动信息无效")
            return ServerProbeResult(kind="cirvel_integration", server_id=info.server_id, cirvel_version=info.version)

        if info_resp.status_code != 404:
            return ServerProbeResult(kind="unknown", error=str(self._http_error(info_resp, "检查 Cirvel 服务状态")))

        try:
            health_resp = self._get(endpoint, "/cirvel/health")
        except PlexClientError as exc:
            return ServerProbeResult(kind="unknown", error=str(exc))

        if health_resp.status_code == 200:
            hp = self._json_dict(health_resp)
            if hp and isinstance(hp.get("status"), str) and hp["status"].strip():
                server_id: Optional[str] = None
                try:
                    server_id = self._parse_identity(self._get(endpoint, "/identity"))
                except PlexClientError:
                    pass
                return ServerProbeResult(kind="cirvel_legacy", server_id=server_id)
            return ServerProbeResult(kind="unknown", error="服务返回的状态数据格式异常")

        if health_resp.status_code != 404:
            return ServerProbeResult(kind="unknown", error=str(self._http_error(health_resp, "检查服务状态")))

        try:
            id_resp = self._get(endpoint, "/identity")
        except PlexClientError as exc:
            return ServerProbeResult(kind="unknown", error=str(exc))

        machine_id = self._parse_identity(id_resp)
        if machine_id:
            return ServerProbeResult(kind="official_plex", server_id=machine_id)
        return ServerProbeResult(kind="unknown", error=str(self._http_error(id_resp, "确认 Plex 身份")))

    def fetch_libraries(self, endpoint: PlexServerEndpoint) -> list[PlexLibraryInfo]:
        """拉取 Plex 全部媒体库及其根目录列表。"""
        response = self._get(endpoint, "/library/sections")
        if response.status_code != 200:
            raise self._http_error(response, "读取媒体库列表")
        payload = self._json_dict(response)
        if not payload or not isinstance(payload.get("MediaContainer"), dict):
            raise PlexClientError("媒体库列表应答格式异常")
        directories = payload["MediaContainer"].get("Directory")
        if directories is None:
            directories = []
        if not isinstance(directories, list):
            raise PlexClientError("媒体库列表缺少目录清单")

        libraries: list[PlexLibraryInfo] = []
        for entry in directories:
            if not isinstance(entry, dict) or entry.get("key") is None:
                continue
            sec_id = str(entry["key"]).strip()
            locations: list[str] = []
            for loc in entry.get("Location") or []:
                if isinstance(loc, dict):
                    norm = normalize_posix_path(str(loc.get("path") or ""))
                    if norm and norm not in locations:
                        locations.append(norm)
            libraries.append(
                PlexLibraryInfo(
                    id=sec_id,
                    title=str(entry.get("title") or sec_id).strip(),
                    type=str(entry.get("type") or "").strip().lower(),
                    locations=locations,
                    is_multi_root=len(locations) > 1,
                )
            )
        return libraries

    def fetch_section_active_parts(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        section_type: str,
        *,
        page_size: int = 500,
    ) -> list[ActivePlexPart]:
        """
        分页读取单个媒体库的全部有效文件记录。

        严格校验 totalSize、size 与翻页期间总数一致性，任何残缺或总数变化均抛错。
        """
        media_type = SUPPORTED_SECTION_TYPES.get(section_type)
        if media_type is None:
            raise PlexClientError(f"媒体库类型 {section_type} 不在查询范围内")

        parts: list[ActivePlexPart] = []
        start = 0
        expected_total: Optional[int] = None
        items_seen = 0

        while True:
            response = self._get(
                endpoint,
                f"/library/sections/{section_id}/all",
                params={
                    "type": media_type,
                    "X-Plex-Container-Start": start,
                    "X-Plex-Container-Size": page_size,
                    "excludeElements": _PLEX_EXCLUDE_ELEMENTS,
                    "excludeFields": _PLEX_EXCLUDE_FIELDS,
                },
            )
            if response.status_code != 200:
                raise self._http_error(response, "读取媒体库内容")
            payload = self._json_dict(response)
            if not payload or not isinstance(payload.get("MediaContainer"), dict):
                raise PlexClientError("Plex 返回的媒体库应答格式异常")
            container = payload["MediaContainer"]
            total_size = container.get("totalSize")
            if not _is_int(total_size) or total_size < 0:
                raise PlexClientError("Plex 返回的媒体库缺少有效条目总数")
            if expected_total is None:
                expected_total = total_size
            elif total_size != expected_total:
                raise PlexClientError("读取媒体库期间条目总数发生变化，稍后重新确认")

            raw_meta = container.get("Metadata")
            if expected_total == 0:
                if raw_meta not in (None, []):
                    raise PlexClientError("Plex 返回的媒体库条数与总数不一致")
                return []
            if not isinstance(raw_meta, list) or not raw_meta:
                raise PlexClientError("Plex 分页应答内容不完整")
            declared = container.get("size")
            if declared is not None and (not _is_int(declared) or declared != len(raw_meta)):
                raise PlexClientError("Plex 返回的当前页条数与实际内容不一致")

            for item_parts in self._extract_active_parts(raw_meta).values():
                parts.extend(item_parts)
            items_seen += len(raw_meta)
            start += len(raw_meta)
            if start >= expected_total:
                if items_seen != expected_total:
                    raise PlexClientError("Plex 返回的媒体库条数与总数不一致")
                return parts

    def fetch_section_items_active_parts(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        section_type: str,
        rating_keys: Sequence[str],
        *,
        batch_size: int = 50,
    ) -> dict[str, list[ActivePlexPart]]:
        """
        按条目编号经分区筛选接口 `/library/sections/{id}/all?id=...` 批量查询有效文件记录。

        不使用 `/library/metadata/{id}` 详情接口，避免触发 Plex 与 Cirvel 对未分析 STRM 的媒体分析。
        """
        media_type = SUPPORTED_SECTION_TYPES.get(section_type)
        if media_type is None:
            raise PlexClientError(f"媒体库类型 {section_type} 不在查询范围内")

        unique_keys = list(dict.fromkeys(str(k).strip() for k in rating_keys if str(k).strip()))
        if not unique_keys:
            return {}

        result: dict[str, list[ActivePlexPart]] = {}
        step = max(1, int(batch_size))
        for idx in range(0, len(unique_keys), step):
            chunk = unique_keys[idx : idx + step]
            response = self._get(
                endpoint,
                f"/library/sections/{section_id}/all",
                params={
                    "type": media_type,
                    "id": ",".join(chunk),
                    "X-Plex-Container-Start": 0,
                    "X-Plex-Container-Size": len(chunk),
                    "excludeElements": _PLEX_EXCLUDE_ELEMENTS,
                    "excludeFields": _PLEX_EXCLUDE_FIELDS,
                },
            )
            if response.status_code != 200:
                raise self._http_error(response, "查询媒体条目状态")
            payload = self._json_dict(response)
            if not payload or not isinstance(payload.get("MediaContainer"), dict):
                raise PlexClientError("Plex 返回的条目查询格式异常")
            container = payload["MediaContainer"]
            total_size = container.get("totalSize")
            if not _is_int(total_size) or total_size < 0:
                raise PlexClientError("Plex 返回的条目查询缺少有效总数")
            raw_meta = container.get("Metadata")
            if total_size == 0:
                if raw_meta not in (None, []):
                    raise PlexClientError("Plex 返回的条目数量与总数不一致")
                continue
            if not isinstance(raw_meta, list) or len(raw_meta) != total_size:
                raise PlexClientError("Plex 返回的条目查询结果不完整")
            declared = container.get("size")
            if declared is not None and (not _is_int(declared) or declared != len(raw_meta)):
                raise PlexClientError("Plex 返回的条目查询条数不一致")

            for rk, item_parts in self._extract_active_parts(raw_meta).items():
                result.setdefault(rk, []).extend(item_parts)
        return result

    def refresh_section_path(self, endpoint: PlexServerEndpoint, section_id: str, plex_dir: str) -> None:
        """向 Plex 指定媒体库的单个文件夹发起局部扫描。"""
        response = self._get(
            endpoint,
            f"/library/sections/{section_id}/refresh",
            params={"path": normalize_posix_path(plex_dir)},
        )
        if not (200 <= response.status_code < 300):
            raise self._http_error(response, "发起 Plex 局部扫描")

    def fetch_integration_info(self, endpoint: PlexServerEndpoint) -> IntegrationInfo:
        """读取 Cirvel `integration/v1/info`。"""
        response = self._get(endpoint, "/cirvel/api/runtime/integration/v1/info")
        if response.status_code != 200:
            raise self._http_error(response, "读取 Cirvel 集成信息")
        payload = self._json_dict(response)
        if payload is None:
            raise PlexClientError("Cirvel 集成信息应答格式异常")
        try:
            return IntegrationInfo.model_validate(payload)
        except Exception as exc:  # noqa: BLE001
            raise PlexClientError("Cirvel 集成信息缺少必要字段") from exc

    def fetch_integration_events(
        self,
        endpoint: PlexServerEndpoint,
        *,
        after: int,
        limit: int = 100,
    ) -> IntegrationEventsPage:
        """从 Cirvel `integration/v1/events` 拉取指定游标之后的事件页。"""
        response = self._get(
            endpoint,
            "/cirvel/api/runtime/integration/v1/events",
            params={"after": max(0, int(after)), "limit": max(1, min(int(limit), 200))},
        )
        if response.status_code != 200:
            raise self._http_error(response, "拉取 Cirvel 事件")
        payload = self._json_dict(response)
        if payload is None:
            raise PlexClientError("Cirvel 事件应答格式异常")
        try:
            return IntegrationEventsPage.model_validate(payload)
        except Exception as exc:  # noqa: BLE001
            raise PlexClientError("Cirvel 事件应答缺少必要字段") from exc
