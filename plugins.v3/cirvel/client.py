"""
Plex 与 Cirvel 只读探测、媒体库查询、局部扫描与 integration/v1 客户端。

基于宿主 RequestUtils 复用 MoviePilot 一致的内网 HTTPS 策略，令牌仅经 X-Plex-Token 请求头传递。
"""

from __future__ import annotations

import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Optional, TypeVar
from urllib.parse import urlsplit

import requests
from pydantic import BaseModel

from app.sdk.network import RequestUtils

from .schemas import IntegrationEventsPage, IntegrationInfo, PlexLibraryInfo, ServerKind

# 只处理电影与剧集媒体库，不扫描音乐库与照片库。
SUPPORTED_SECTION_TYPES: dict[str, int] = {"movie": 1, "show": 4}

# 裁剪与文件路径无关的节点与属性，减轻大库分页查询负担。
_PLEX_EXCLUDE_ELEMENTS = (
    "Genre,Country,Rating,Collection,Director,Writer,Role,Producer,"
    "Similar,Style,Mood,Format,Guid,Image,OriginalImage"
)
_PLEX_EXCLUDE_FIELDS = (
    "summary,tagline,originalTitle,art,thumb,parentArt,parentThumb,"
    "grandparentArt,grandparentThumb,banner,viewOffset,viewCount,lastViewedAt"
)

_ModelT = TypeVar("_ModelT", bound=BaseModel)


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
    if scheme not in {"http", "https"} or not parsed.hostname or (port is not None and not (0 < port <= 65535)):
        return ""
    host_part = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    return f"{scheme}://{host_part}{f':{port}' if port is not None else ''}"


def normalize_posix_path(path: str) -> str:
    """规范化绝对路径，统一正斜杠并去除多余斜杠。"""
    raw = (path or "").strip().replace("\\", "/")
    if not raw:
        return ""
    return PurePosixPath("/" + raw.lstrip("/")).as_posix() if raw.startswith("/") else PurePosixPath(raw).as_posix()


def path_parts(path: str) -> tuple[str, ...]:
    norm = normalize_posix_path(path)
    return tuple(s for s in PurePosixPath(norm).parts if s and s != "/") if norm else ()


def fold_parts(parts: Sequence[str]) -> tuple[str, ...]:
    return tuple(s.casefold() if s.isascii() else unicodedata.normalize("NFC", s).casefold() for s in parts)


def is_relative_to(path: str, ancestor: str, *, strict: bool = False) -> bool:
    p, a = normalize_posix_path(path), normalize_posix_path(ancestor)
    if not p or not a or (strict and p == a):
        return False
    return p.startswith("/") if a == "/" else (p == a or p.startswith(a + "/"))


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_truthy_flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return False


@dataclass(frozen=True, slots=True)
class PlexServerEndpoint:
    name: str
    host: str
    token: str = field(repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "host", normalize_host(self.host))
        object.__setattr__(self, "token", (self.token or "").strip())


@dataclass(frozen=True, slots=True)
class ActivePlexPart:
    rating_key: str
    part_file: str
    plex_dir: str


@dataclass(frozen=True, slots=True)
class ServerProbeResult:
    kind: ServerKind
    server_id: Optional[str] = None
    cirvel_version: Optional[str] = None
    error: Optional[str] = None


class PlexClientError(RuntimeError):
    def __init__(self, message: str, *, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class CirvelHttpClient:
    """按单次调用或单轮分页创建并释放宿主 RequestUtils 会话，不保留跨线程连接池。"""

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

    @contextmanager
    def _http_scope(self, *, use_session: bool = False) -> Iterator[RequestUtils]:
        custom = self._session_factory() if self._session_factory is not None else None
        http = (
            RequestUtils(session=custom, timeout=self._timeout, verify=False)
            if custom is not None
            else RequestUtils(use_session=use_session, timeout=self._timeout, verify=False)
        )
        try:
            yield http
        finally:
            http.close()
            if custom is not None:
                custom.close()

    def _get(
        self,
        endpoint: PlexServerEndpoint,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        http: Optional[RequestUtils] = None,
    ) -> requests.Response:
        if not endpoint.host:
            raise PlexClientError("媒体服务器地址为空或格式无效")
        if http is None:
            with self._http_scope(use_session=False) as scoped:
                return self._get(endpoint, path, params=params, http=scoped)
        headers = {"Accept": "application/json", "X-Plex-Client-Identifier": self._client_identifier}
        if endpoint.token:
            headers["X-Plex-Token"] = endpoint.token
        try:
            response = http.get_res(
                f"{endpoint.host}{path}",
                params=params,
                headers=headers,
                allow_redirects=False,
                raise_exception=True,
                timeout=self._timeout,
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
            return mid.strip() if mid and mid.strip() else None
        return None

    @classmethod
    def _parse_media_container(cls, response: requests.Response, action: str, *, start: int = 0) -> tuple[int, list[Any]]:
        """校验 Plex 分页应答的 MediaContainer、totalSize、size 与 Metadata 列表。"""
        if response.status_code != 200:
            raise cls._http_error(response, action)
        payload = cls._json_dict(response)
        if not payload or not isinstance(payload.get("MediaContainer"), dict):
            raise PlexClientError(f"Plex 返回的{action}格式异常")
        container = payload["MediaContainer"]
        total_size = container.get("totalSize")
        if not _is_int(total_size) or total_size < 0:
            raise PlexClientError(f"Plex 返回的{action}缺少有效总数")
        raw_meta = container.get("Metadata")
        if total_size == 0:
            if raw_meta not in (None, []):
                raise PlexClientError(f"Plex 返回的{action}条数与总数不一致")
            return 0, []
        if start >= total_size and raw_meta in (None, []):
            return total_size, []
        if not isinstance(raw_meta, list) or not raw_meta:
            raise PlexClientError(f"Plex 返回的{action}内容不完整")
        declared = container.get("size")
        if declared is not None and (not _is_int(declared) or declared != len(raw_meta)):
            raise PlexClientError(f"Plex 返回的{action}当前页条数不一致")
        return total_size, raw_meta

    @staticmethod
    def _extract_active_parts(
        metadata_list: list[Any],
        *,
        seen_keys: Optional[set[str]] = None,
    ) -> dict[str, list[ActivePlexPart]]:
        """提取有效文件路径；单条缺少 Media 按无文件跳过，翻页遇到重复编号时直接去重跳过。"""
        by_key: dict[str, list[ActivePlexPart]] = {}
        for item in metadata_list:
            if not isinstance(item, dict):
                raise PlexClientError("Plex 返回的条目格式异常")
            rk = str(item.get("ratingKey") or "").strip()
            if not rk:
                raise PlexClientError("Plex 返回的条目缺少编号，稍后重新确认")
            if seen_keys is not None:
                if rk in seen_keys:
                    continue
                seen_keys.add(rk)
            media_list = item.get("Media")
            if media_list is None:
                continue
            if not isinstance(media_list, list):
                raise PlexClientError("Plex 返回的媒体信息格式异常")
            parts: list[ActivePlexPart] = []
            for media in media_list:
                if not isinstance(media, dict):
                    raise PlexClientError("Plex 返回的媒体信息格式异常")
                part_list = media.get("Part")
                if part_list is None or media.get("deletedAt"):
                    continue
                if not isinstance(part_list, list):
                    raise PlexClientError("Plex 返回的媒体文件列表格式异常")
                for part in part_list:
                    if not isinstance(part, dict):
                        raise PlexClientError("Plex 返回的文件记录格式异常")
                    part_file = normalize_posix_path(str(part.get("file") or ""))
                    if part_file:
                        parts.append(
                            ActivePlexPart(rk, part_file, normalize_posix_path(PurePosixPath(part_file).parent.as_posix()))
                        )
            if parts:
                by_key.setdefault(rk, []).extend(parts)
        return by_key

    def probe_server(self, endpoint: PlexServerEndpoint) -> ServerProbeResult:
        """只读识别 Cirvel（新版集成或旧版）、非 Cirvel 服务或未知状态。"""
        if not endpoint.host or not endpoint.token:
            return ServerProbeResult(kind="unknown", error="Plex 地址或令牌未填写完整")

        with self._http_scope(use_session=True) as http:
            try:
                info_resp = self._get(endpoint, "/cirvel/api/runtime/integration/v1/info", http=http)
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
                return ServerProbeResult("cirvel_integration", info.server_id, info.version)
            if info_resp.status_code != 404:
                return ServerProbeResult(kind="unknown", error=str(self._http_error(info_resp, "检查 Cirvel 服务状态")))

            try:
                health_resp = self._get(endpoint, "/cirvel/health", http=http)
            except PlexClientError as exc:
                return ServerProbeResult(kind="unknown", error=str(exc))
            if health_resp.status_code == 200:
                hp = self._json_dict(health_resp)
                if hp and isinstance(hp.get("status"), str) and hp["status"].strip():
                    server_id = None
                    try:
                        server_id = self._parse_identity(self._get(endpoint, "/identity", http=http))
                    except PlexClientError:
                        pass
                    return ServerProbeResult("cirvel_legacy", server_id)
                return ServerProbeResult(kind="unknown", error="服务返回的状态数据格式异常")
            if health_resp.status_code != 404:
                return ServerProbeResult(kind="unknown", error=str(self._http_error(health_resp, "检查服务状态")))

            try:
                id_resp = self._get(endpoint, "/identity", http=http)
            except PlexClientError as exc:
                return ServerProbeResult(kind="unknown", error=str(exc))
            mid = self._parse_identity(id_resp)
            if mid:
                return ServerProbeResult("not_cirvel", mid, error="当前连接的不是 Cirvel，需要配合 Cirvel 使用")
            return ServerProbeResult(kind="unknown", error=str(self._http_error(id_resp, "确认 Plex 身份")))

    def fetch_libraries(self, endpoint: PlexServerEndpoint) -> list[PlexLibraryInfo]:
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
        """分页读取单个电影/剧集库的有效文件记录，翻页中总数或顺序变化不作废，翻到最后一页即视为完整。"""
        media_type = SUPPORTED_SECTION_TYPES.get(section_type)
        if media_type is None:
            raise PlexClientError(f"媒体库类型 {section_type} 不在查询范围内")

        parts: list[ActivePlexPart] = []
        seen_keys: set[str] = set()
        start = 0

        with self._http_scope(use_session=True) as http:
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
                    http=http,
                )
                total_size, raw_meta = self._parse_media_container(response, "媒体库内容", start=start)
                if total_size == 0 or not raw_meta:
                    return parts
                for item_parts in self._extract_active_parts(raw_meta, seen_keys=seen_keys).values():
                    parts.extend(item_parts)
                start += len(raw_meta)
                if start >= total_size:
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
        """经 `/library/sections/{id}/all?id=...` 批量查询指定条目，不访问触发分析的条目详情。"""
        media_type = SUPPORTED_SECTION_TYPES.get(section_type)
        if media_type is None:
            raise PlexClientError(f"媒体库类型 {section_type} 不在查询范围内")

        unique_keys = list(dict.fromkeys(str(k).strip() for k in rating_keys if str(k).strip()))
        if not unique_keys:
            return {}

        result: dict[str, list[ActivePlexPart]] = {}
        step = max(1, int(batch_size))
        with self._http_scope(use_session=True) as http:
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
                    http=http,
                )
                total_size, raw_meta = self._parse_media_container(response, "条目查询")
                if total_size == 0:
                    continue
                if len(raw_meta) != total_size:
                    raise PlexClientError("Plex 返回的条目查询结果不完整")
                for rk, item_parts in self._extract_active_parts(raw_meta).items():
                    result.setdefault(rk, []).extend(item_parts)
        return result

    def refresh_section_path(self, endpoint: PlexServerEndpoint, section_id: str, plex_dir: str) -> None:
        response = self._get(
            endpoint,
            f"/library/sections/{section_id}/refresh",
            params={"path": normalize_posix_path(plex_dir)},
        )
        if not (200 <= response.status_code < 300):
            raise self._http_error(response, "发起 Plex 局部扫描")

    def is_server_scanning(self, endpoint: PlexServerEndpoint) -> bool:
        """
        只读判断该 Plex 服务器是否有任意媒体库扫描正在进行。

        Plex 内部使用全局串行扫描队列，另一库大扫描期间目标库自身的 refreshing 可能仍为 False，
        因此联合检查 /library/sections 的任意 refreshing 与 /activities 的 library.update.section。
        """
        with self._http_scope(use_session=True) as http:
            sec_resp = self._get(endpoint, "/library/sections", http=http)
            if sec_resp.status_code != 200:
                raise self._http_error(sec_resp, "检查媒体库扫描状态")
            sec_payload = self._json_dict(sec_resp)
            if not sec_payload or not isinstance(sec_payload.get("MediaContainer"), dict):
                raise PlexClientError("媒体库扫描状态应答格式异常")
            directories = sec_payload["MediaContainer"].get("Directory")
            if directories is None:
                directories = []
            if not isinstance(directories, list):
                raise PlexClientError("媒体库扫描状态缺少目录清单")
            for entry in directories:
                if not isinstance(entry, dict):
                    raise PlexClientError("媒体库扫描状态条目格式异常")
                if _is_truthy_flag(entry.get("refreshing")):
                    return True

            act_resp = self._get(endpoint, "/activities", http=http)
            if act_resp.status_code != 200:
                raise self._http_error(act_resp, "检查 Plex 扫描活动")
            act_payload = self._json_dict(act_resp)
            if not act_payload or not isinstance(act_payload.get("MediaContainer"), dict):
                raise PlexClientError("Plex 扫描活动应答格式异常")
            activities = act_payload["MediaContainer"].get("Activity")
            if activities is None:
                return False
            if not isinstance(activities, list):
                raise PlexClientError("Plex 扫描活动列表格式异常")
            for act in activities:
                if not isinstance(act, dict):
                    raise PlexClientError("Plex 扫描活动条目格式异常")
                if str(act.get("type") or "").strip() == "library.update.section":
                    return True
            return False

    def _get_model(
        self,
        endpoint: PlexServerEndpoint,
        path: str,
        model_cls: type[_ModelT],
        action: str,
        *,
        params: Optional[dict[str, Any]] = None,
    ) -> _ModelT:
        response = self._get(endpoint, path, params=params)
        if response.status_code != 200:
            raise self._http_error(response, action)
        payload = self._json_dict(response)
        if payload is None:
            raise PlexClientError(f"{action}应答格式异常")
        try:
            return model_cls.model_validate(payload)
        except Exception as exc:  # noqa: BLE001
            raise PlexClientError(f"{action}缺少必要字段") from exc

    def fetch_integration_info(self, endpoint: PlexServerEndpoint) -> IntegrationInfo:
        return self._get_model(endpoint, "/cirvel/api/runtime/integration/v1/info", IntegrationInfo, "读取 Cirvel 集成信息")

    def fetch_integration_events(
        self,
        endpoint: PlexServerEndpoint,
        *,
        after: int,
        limit: int = 100,
    ) -> IntegrationEventsPage:
        return self._get_model(
            endpoint,
            "/cirvel/api/runtime/integration/v1/events",
            IntegrationEventsPage,
            "拉取 Cirvel 事件",
            params={"after": max(0, int(after)), "limit": max(1, min(int(limit), 200))},
        )
