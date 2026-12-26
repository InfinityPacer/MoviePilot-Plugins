"""
Plex 只读身份识别、媒体库查询与局部扫描客户端。

基于宿主 RequestUtils 复用 MoviePilot 一致的内网 HTTPS 策略，令牌仅经 X-Plex-Token 请求头传递。
"""

from __future__ import annotations

import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Optional
from urllib.parse import urlsplit

import requests

from app.sdk.network import RequestUtils

from .schemas import PlexLibraryInfo

# 只处理电影与剧集媒体库，不扫描音乐库与照片库。
SUPPORTED_SECTION_TYPES: dict[str, int] = {"movie": 1, "show": 4}

# 裁剪与文件路径无关的节点与属性，减轻大库分页查询负担。
_PLEX_EXCLUDE_ELEMENTS = (
    "Genre,Country,Rating,Collection,Director,Writer,Role,Producer,"
    "Similar,Style,Mood,Format,Guid,Image,OriginalImage"
)
_PLEX_EXCLUDE_ELEMENTS_KEEP_GUID = (
    "Genre,Country,Rating,Collection,Director,Writer,Role,Producer,"
    "Similar,Style,Mood,Format,Image,OriginalImage"
)
_PLEX_EXCLUDE_FIELDS = (
    "summary,tagline,originalTitle,art,thumb,parentArt,parentThumb,"
    "grandparentArt,grandparentThumb,banner,viewOffset,viewCount,lastViewedAt"
)
_PLEX_SHOW_EXCLUDE_FIELDS = (
    "summary,tagline,art,thumb,parentArt,parentThumb,"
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


_VLIB_PREFIX = "/cirvel/vlib"


def is_vlib_path(path: str) -> bool:
    """判断路径是否位于 Cirvel 虚拟库下。"""
    norm = normalize_posix_path(path)
    return norm == _VLIB_PREFIX or norm.startswith(f"{_VLIB_PREFIX}/")


def fold_name(name: str) -> str:
    return name.casefold() if name.isascii() else unicodedata.normalize("NFC", name).casefold()


def fold_parts(parts: Sequence[str]) -> tuple[str, ...]:
    return tuple(fold_name(s) for s in parts)


def is_relative_to(path: str, ancestor: str, *, strict: bool = False) -> bool:
    p, a = normalize_posix_path(path), normalize_posix_path(ancestor)
    if not p or not a or (strict and p == a):
        return False
    return p.startswith("/") if a == "/" else (p == a or p.startswith(a + "/"))


def parse_plex_guids(raw_guids: Any) -> tuple[Optional[int], Optional[str], Optional[str]]:
    """解析 Plex Guid 列表（对象或字符串）中的 TMDB、IMDb、TVDB 外部编号。"""
    tmdb_id: Optional[int] = None
    imdb_id: Optional[str] = None
    tvdb_id: Optional[str] = None
    if not isinstance(raw_guids, Sequence) or isinstance(raw_guids, (str, bytes)):
        return tmdb_id, imdb_id, tvdb_id
    for entry in raw_guids:
        text = entry.get("id") if isinstance(entry, dict) else (entry if isinstance(entry, str) else "")
        if not isinstance(text, str):
            continue
        cleaned = text.strip()
        lowered = cleaned.lower()
        if lowered.startswith("tmdb://"):
            val = cleaned[7:].strip()
            if val.isdigit() and int(val) > 0:
                tmdb_id = int(val)
        elif lowered.startswith("imdb://"):
            val = cleaned[7:].strip()
            if val:
                imdb_id = val
        elif lowered.startswith("tvdb://"):
            val = cleaned[7:].strip()
            if val:
                tvdb_id = val
    return tmdb_id, imdb_id, tvdb_id


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _pos_int(raw: Any) -> Optional[int]:
    if _is_int(raw) and raw > 0:
        return int(raw)
    return int(raw) if isinstance(raw, str) and raw.isdigit() and int(raw) > 0 else None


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
class PlexShowSummary:
    """Plex 剧集列表条目摘要，用于按外部编号或片名匹配订阅。"""

    rating_key: str
    title: str
    original_title: Optional[str] = None
    year: Optional[int] = None
    tmdb_id: Optional[int] = None
    imdb_id: Optional[str] = None
    tvdb_id: Optional[str] = None


@dataclass(frozen=True, slots=True)
class PlexPartInfo:
    part_id: Optional[int]
    part_file: str
    plex_dir: str
    size: Optional[int]
    is_strm: bool
    media_id: Optional[int] = None


@dataclass(frozen=True, slots=True)
class PlexMediaItemInfo:
    rating_key: str
    section_id: str
    section_type: str
    title: str
    show_title: Optional[str]
    year: Optional[int]
    season: Optional[int]
    episode: Optional[int]
    guids: tuple[str, ...]
    show_guids: tuple[str, ...]
    parts: tuple[PlexPartInfo, ...]


@dataclass(frozen=True, slots=True)
class ServerIdentityResult:
    server_id: Optional[str] = None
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

    def _send(
        self,
        endpoint: PlexServerEndpoint,
        method: Literal["get", "delete"],
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        extra_headers: Optional[dict[str, str]] = None,
        http: Optional[RequestUtils] = None,
    ) -> requests.Response:
        if not endpoint.host:
            raise PlexClientError("媒体服务器地址为空或格式无效")
        if http is None:
            with self._http_scope(use_session=False) as scoped:
                return self._send(endpoint, method, path, params=params, extra_headers=extra_headers, http=scoped)
        headers = {"Accept": "application/json", "X-Plex-Client-Identifier": self._client_identifier, **(extra_headers or {})}
        if endpoint.token:
            headers["X-Plex-Token"] = endpoint.token
        fn = http.get_res if method == "get" else http.delete_res
        try:
            response = fn(f"{endpoint.host}{path}", params=params, headers=headers, allow_redirects=False, raise_exception=True, timeout=self._timeout)
        except requests.exceptions.Timeout as exc:
            raise PlexClientError("连接超时，请检查服务是否在线") from exc
        except requests.exceptions.RequestException as exc:
            raise PlexClientError("暂时无法连接到服务，请检查服务状态与网络") from exc
        if response is None:
            raise PlexClientError("请求未收到有效应答")
        return response

    def _get(self, endpoint: PlexServerEndpoint, path: str, *, params: Optional[dict[str, Any]] = None, http: Optional[RequestUtils] = None) -> requests.Response:
        return self._send(endpoint, "get", path, params=params, http=http)

    def delete_media_version(
        self,
        endpoint: PlexServerEndpoint,
        rating_key: str,
        media_id: int,
    ) -> Literal["deleted", "not_found", "forbidden", "bad_request"]:
        """请 Plex 移除单个媒体版本，附带 X-Cirvel-Skip-Hook 避免 Cirvel 回推 media.deleted。"""
        resp = self._send(endpoint, "delete", f"/library/metadata/{rating_key}/media/{media_id}", extra_headers={"X-Cirvel-Skip-Hook": "1"})
        outcomes: dict[int, Literal["deleted", "not_found", "forbidden", "bad_request"]] = {
            200: "deleted", 204: "deleted", 404: "not_found", 403: "forbidden", 400: "bad_request",
        }
        if (result := outcomes.get(resp.status_code)) is not None:
            return result
        raise self._http_error(resp, "从 Plex 移除 STRM 版本")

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

    def fetch_server_identity(self, endpoint: PlexServerEndpoint) -> ServerIdentityResult:
        """只读访问 Plex `/identity` 获取服务器 machineIdentifier，用于核对 Cirvel 推来的 Server.uuid。"""
        if not endpoint.host or not endpoint.token:
            return ServerIdentityResult(error="Plex 地址或令牌未填写完整")
        try:
            id_resp = self._get(endpoint, "/identity")
        except PlexClientError as exc:
            return ServerIdentityResult(error=str(exc))
        mid = self._parse_identity(id_resp)
        if mid:
            return ServerIdentityResult(server_id=mid)
        return ServerIdentityResult(error=str(self._http_error(id_resp, "确认 Plex 身份")))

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

    def _iter_section_active_pages(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        section_type: str,
        *,
        page_size: int = 500,
    ) -> Iterator[tuple[list[Any], dict[str, list[ActivePlexPart]]]]:
        """按页流式读取单个电影/剧集库的有效文件记录，不把全库条目一次囤进内存。"""
        media_type = SUPPORTED_SECTION_TYPES.get(section_type)
        if media_type is None:
            raise PlexClientError(f"媒体库类型 {section_type} 不在查询范围内")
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
                    return
                yield raw_meta, self._extract_active_parts(raw_meta, seen_keys=seen_keys)
                start += len(raw_meta)
                if start >= total_size:
                    return

    def fetch_section_active_parts(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        section_type: str,
        *,
        page_size: int = 500,
    ) -> list[ActivePlexPart]:
        """分页读取单个电影/剧集库的有效文件记录，翻页中总数或顺序变化不作废，翻到最后一页即视为完整。"""
        parts: list[ActivePlexPart] = []
        for _raw_meta, page_parts in self._iter_section_active_pages(endpoint, section_id, section_type, page_size=page_size):
            for item_parts in page_parts.values():
                parts.extend(item_parts)
        return parts

    def sample_section_strm_paths(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        section_type: str,
        *,
        prefix: str,
        limit: int = 5,
        page_size: int = 200,
    ) -> list[str]:
        """按页抽样指定目录前缀下的 `.strm` 路径，每部剧或每部电影只取一条，凑够即停。"""
        norm_prefix = normalize_posix_path(prefix)
        if section_type not in SUPPORTED_SECTION_TYPES or not norm_prefix or is_vlib_path(norm_prefix):
            return []

        found: list[str] = []
        seen_works: set[str] = set()
        seen_paths: set[str] = set()
        for raw_meta, page_parts in self._iter_section_active_pages(endpoint, section_id, section_type, page_size=page_size):
            work_by_rk: dict[str, str] = {}
            if section_type == "show":
                for raw in raw_meta:
                    if isinstance(raw, dict) and (rk := str(raw.get("ratingKey") or "").strip()):
                        wk = str(
                            raw.get("grandparentRatingKey")
                            or raw.get("grandparentTitle")
                            or raw.get("parentRatingKey")
                            or rk
                        ).strip()
                        work_by_rk[rk] = wk or rk
            for rk, item_parts in page_parts.items():
                work_key = work_by_rk.get(rk, rk) if section_type == "show" else rk
                if work_key in seen_works:
                    continue
                for part in item_parts:
                    norm = part.part_file
                    if not norm or not norm.lower().endswith(".strm") or is_vlib_path(norm):
                        continue
                    if is_relative_to(norm, norm_prefix, strict=True) and norm not in seen_paths:
                        seen_works.add(work_key)
                        seen_paths.add(norm)
                        found.append(norm)
                        if len(found) >= limit:
                            return found
                        break
        return found

    def collect_section_strm_dirs(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        section_type: str,
        *,
        page_size: int = 500,
    ) -> frozenset[str]:
        """按页流式扫描单个库内所有非虚拟库 `.strm` 所在目录，仅保留目录路径不囤文件对象。"""
        if section_type not in SUPPORTED_SECTION_TYPES:
            return frozenset()
        dirs: set[str] = set()
        for _raw_meta, page_parts in self._iter_section_active_pages(endpoint, section_id, section_type, page_size=page_size):
            for item_parts in page_parts.values():
                for part in item_parts:
                    norm = part.part_file
                    if not norm or not norm.lower().endswith(".strm") or is_vlib_path(norm):
                        continue
                    parent = normalize_posix_path(PurePosixPath(norm).parent.as_posix())
                    if parent:
                        dirs.add(parent)
        return frozenset(dirs)

    @staticmethod
    def _extract_guids(raw_item: dict[str, Any]) -> tuple[str, ...]:
        out: list[str] = []
        raw_guids = raw_item.get("Guid")
        if isinstance(raw_guids, list):
            for entry in raw_guids:
                if isinstance(entry, dict) and isinstance(gid := entry.get("id"), str):
                    cleaned = gid.strip().lower()
                    if cleaned and not cleaned.startswith("local://") and cleaned not in out:
                        out.append(cleaned)
        return tuple(out)

    @classmethod
    def _extract_media_items(
        cls,
        metadata_list: list[Any],
        *,
        section_id: str,
        section_type: str,
        show_guids_by_key: Optional[dict[str, tuple[str, ...]]] = None,
        seen_keys: Optional[set[str]] = None,
    ) -> list[PlexMediaItemInfo]:
        items: list[PlexMediaItemInfo] = []
        for raw in metadata_list:
            if not isinstance(raw, dict):
                raise PlexClientError("Plex 返回的条目格式异常")
            rk = str(raw.get("ratingKey") or "").strip()
            if not rk:
                raise PlexClientError("Plex 返回的条目缺少编号，稍后重新确认")
            if seen_keys is not None:
                if rk in seen_keys:
                    continue
                seen_keys.add(rk)
            parts: list[PlexPartInfo] = []
            media_list = raw.get("Media")
            if isinstance(media_list, list):
                for media in media_list:
                    if not isinstance(media, dict) or media.get("deletedAt"):
                        continue
                    mid, part_list = _pos_int(media.get("id")), media.get("Part")
                    if not isinstance(part_list, list):
                        continue
                    for part in part_list:
                        if not isinstance(part, dict) or not (pfile := normalize_posix_path(str(part.get("file") or ""))):
                            continue
                        raw_sz = part.get("size")
                        parts.append(PlexPartInfo(
                            part_id=_pos_int(part.get("id")),
                            part_file=pfile,
                            plex_dir=normalize_posix_path(PurePosixPath(pfile).parent.as_posix()),
                            size=int(raw_sz) if _is_int(raw_sz) and raw_sz >= 0 else None,
                            is_strm=pfile.lower().endswith(".strm"),
                            media_id=mid,
                        ))
            if not parts:
                continue
            gp_key = str(raw.get("grandparentRatingKey") or "").strip()
            show_guids = (show_guids_by_key or {}).get(gp_key, ()) if gp_key else ()
            year = raw.get("year") if _is_int(raw.get("year")) else None
            season = raw.get("parentIndex") if _is_int(raw.get("parentIndex")) else None
            episode = raw.get("index") if _is_int(raw.get("index")) else None
            items.append(PlexMediaItemInfo(
                rating_key=rk,
                section_id=section_id,
                section_type=section_type,
                title=str(raw.get("title") or "").strip(),
                show_title=str(raw.get("grandparentTitle") or "").strip() or None,
                year=year,
                season=season,
                episode=episode,
                guids=cls._extract_guids(raw),
                show_guids=show_guids,
                parts=tuple(parts),
            ))
        return items

    def iter_section_media_items(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        section_type: str,
        *,
        page_size: int = 500,
        include_guids: bool = True,
    ) -> Iterator[PlexMediaItemInfo]:
        """流式分页读取电影/剧集列表（含外部编号与 Part.id），逐条产出以免把整库条目囤在内存。"""
        media_type = SUPPORTED_SECTION_TYPES.get(section_type)
        if media_type is None:
            return
        show_guids_by_key: dict[str, tuple[str, ...]] = {}
        with self._http_scope(use_session=True) as http:
            if include_guids and section_type == "show":
                start = 0
                seen_shows: set[str] = set()
                while True:
                    resp = self._get(
                        endpoint,
                        f"/library/sections/{section_id}/all",
                        params={
                            "type": 2,
                            "includeGuids": 1,
                            "X-Plex-Container-Start": start,
                            "X-Plex-Container-Size": page_size,
                            "excludeElements": _PLEX_EXCLUDE_ELEMENTS_KEEP_GUID,
                            "excludeFields": _PLEX_EXCLUDE_FIELDS,
                        },
                        http=http,
                    )
                    total, raw_shows = self._parse_media_container(resp, "剧集列表", start=start)
                    if total == 0 or not raw_shows:
                        break
                    for sh in raw_shows:
                        if isinstance(sh, dict) and (sk := str(sh.get("ratingKey") or "").strip()) and sk not in seen_shows:
                            seen_shows.add(sk)
                            if g := self._extract_guids(sh):
                                show_guids_by_key[sk] = g
                    start += len(raw_shows)
                    if start >= total:
                        break

            seen_keys: set[str] = set()
            start = 0
            while True:
                params: dict[str, Any] = {
                    "type": media_type,
                    "X-Plex-Container-Start": start,
                    "X-Plex-Container-Size": page_size,
                    "excludeElements": _PLEX_EXCLUDE_ELEMENTS_KEEP_GUID if include_guids else _PLEX_EXCLUDE_ELEMENTS,
                    "excludeFields": _PLEX_EXCLUDE_FIELDS,
                }
                if include_guids:
                    params["includeGuids"] = 1
                resp = self._get(
                    endpoint,
                    f"/library/sections/{section_id}/all",
                    params=params,
                    http=http,
                )
                total, raw_meta = self._parse_media_container(resp, "媒体库内容", start=start)
                if total == 0 or not raw_meta:
                    break
                for item in self._extract_media_items(
                    raw_meta, section_id=section_id, section_type=section_type,
                    show_guids_by_key=show_guids_by_key, seen_keys=seen_keys,
                ):
                    yield item
                start += len(raw_meta)
                if start >= total:
                    break

    def fetch_section_items_media_info(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        section_type: str,
        rating_keys: Sequence[str],
        *,
        batch_size: int = 50,
    ) -> dict[str, PlexMediaItemInfo]:
        """经 `/library/sections/{id}/all?id=...` 批量查询指定条目的 Part.id/size 与文件状态，绝不访问条目详情。"""
        media_type = SUPPORTED_SECTION_TYPES.get(section_type)
        if media_type is None:
            raise PlexClientError(f"媒体库类型 {section_type} 不在查询范围内")
        unique_keys = list(dict.fromkeys(str(k).strip() for k in rating_keys if str(k).strip()))
        if not unique_keys:
            return {}
        result: dict[str, PlexMediaItemInfo] = {}
        step = max(1, int(batch_size))
        with self._http_scope(use_session=True) as http:
            for idx in range(0, len(unique_keys), step):
                chunk = unique_keys[idx : idx + step]
                resp = self._get(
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
                total, raw_meta = self._parse_media_container(resp, "条目查询")
                if total == 0:
                    continue
                if len(raw_meta) != total:
                    raise PlexClientError("Plex 返回的条目查询结果不完整")
                for info in self._extract_media_items(raw_meta, section_id=section_id, section_type=section_type):
                    result[info.rating_key] = info
        return result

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

    def fetch_section_recent_parts(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        section_type: str,
        *,
        limit: int = 100,
    ) -> tuple[list[ActivePlexPart], bool]:
        """按 updatedAt 倒序只读一页最近变动的文件记录，返回 ``(parts, is_complete)``。"""
        media_type = SUPPORTED_SECTION_TYPES.get(section_type)
        if media_type is None:
            raise PlexClientError(f"媒体库类型 {section_type} 不在查询范围内")
        page_size = max(1, int(limit))
        response = self._get(
            endpoint,
            f"/library/sections/{section_id}/all",
            params={
                "type": media_type,
                "sort": "updatedAt:desc",
                "X-Plex-Container-Start": 0,
                "X-Plex-Container-Size": page_size,
                "excludeElements": _PLEX_EXCLUDE_ELEMENTS,
                "excludeFields": _PLEX_EXCLUDE_FIELDS,
            },
        )
        total_size, raw_meta = self._parse_media_container(response, "媒体库最近变动", start=0)
        if total_size == 0 or not raw_meta:
            return [], True
        parts = [p for item_parts in self._extract_active_parts(raw_meta).values() for p in item_parts]
        return parts, total_size <= len(raw_meta)

    def fetch_section_shows(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        *,
        page_size: int = 500,
    ) -> list[PlexShowSummary]:
        """分页读取剧集库剧目列表及外部编号，经列表接口查询避免触发详情分析读网盘。"""
        shows: list[PlexShowSummary] = []
        seen_keys: set[str] = set()
        start = 0

        with self._http_scope(use_session=True) as http:
            while True:
                response = self._get(
                    endpoint,
                    f"/library/sections/{section_id}/all",
                    params={
                        "type": 2,
                        "includeGuids": 1,
                        "X-Plex-Container-Start": start,
                        "X-Plex-Container-Size": page_size,
                        "excludeElements": _PLEX_EXCLUDE_ELEMENTS_KEEP_GUID,
                        "excludeFields": _PLEX_SHOW_EXCLUDE_FIELDS,
                    },
                    http=http,
                )
                total_size, raw_meta = self._parse_media_container(response, "剧集列表", start=start)
                if total_size == 0 or not raw_meta:
                    return shows
                for item in raw_meta:
                    if not isinstance(item, dict):
                        raise PlexClientError("Plex 返回的剧集条目格式异常")
                    rk = str(item.get("ratingKey") or "").strip()
                    if not rk or rk in seen_keys:
                        continue
                    seen_keys.add(rk)
                    tmdb_id, imdb_id, tvdb_id = parse_plex_guids(item.get("Guid"))
                    raw_year = item.get("year")
                    year = int(raw_year) if _is_int(raw_year) and raw_year > 0 else None
                    orig = str(item.get("originalTitle") or "").strip() or None
                    shows.append(
                        PlexShowSummary(
                            rating_key=rk,
                            title=str(item.get("title") or "").strip(),
                            original_title=orig,
                            year=year,
                            tmdb_id=tmdb_id,
                            imdb_id=imdb_id,
                            tvdb_id=tvdb_id,
                        )
                    )
                start += len(raw_meta)
                if start >= total_size:
                    return shows

    @staticmethod
    def _has_active_episode_media(item: dict[str, Any]) -> bool:
        """过滤无 Media 节点或已进回收站（deletedAt）的单集。"""
        media_list = item.get("Media")
        if media_list is None:
            return False
        if not isinstance(media_list, list):
            raise PlexClientError("Plex 返回的媒体信息格式异常")
        for media in media_list:
            if not isinstance(media, dict):
                raise PlexClientError("Plex 返回的媒体信息格式异常")
            if media.get("deletedAt"):
                continue
            part_list = media.get("Part")
            if isinstance(part_list, list) and any(
                isinstance(part, dict)
                and not part.get("deletedAt")
                and normalize_posix_path(str(part.get("file") or ""))
                for part in part_list
            ):
                return True
        return False

    def fetch_show_season_episodes(
        self,
        endpoint: PlexServerEndpoint,
        section_id: str,
        show_rating_key: str,
        *,
        page_size: int = 500,
    ) -> dict[int, list[int]]:
        """按 show.id 分页查询指定剧集各季已有集号。"""
        target_rk = str(show_rating_key or "").strip()
        if not target_rk:
            return {}
        season_map: dict[int, set[int]] = {}
        seen_keys: set[str] = set()
        start = 0

        with self._http_scope(use_session=True) as http:
            while True:
                response = self._get(
                    endpoint,
                    f"/library/sections/{section_id}/all",
                    params={
                        "type": 4,
                        "show.id": target_rk,
                        "X-Plex-Container-Start": start,
                        "X-Plex-Container-Size": page_size,
                        "excludeElements": _PLEX_EXCLUDE_ELEMENTS,
                        "excludeFields": _PLEX_EXCLUDE_FIELDS,
                    },
                    http=http,
                )
                total_size, raw_meta = self._parse_media_container(response, "剧集分集列表", start=start)
                if total_size == 0 or not raw_meta:
                    break
                for item in raw_meta:
                    if not isinstance(item, dict):
                        raise PlexClientError("Plex 返回的分集条目格式异常")
                    rk = str(item.get("ratingKey") or "").strip()
                    if rk:
                        if rk in seen_keys:
                            continue
                        seen_keys.add(rk)
                    gp_rk = str(item.get("grandparentRatingKey") or "").strip()
                    if gp_rk and gp_rk != target_rk:
                        continue
                    if not self._has_active_episode_media(item):
                        continue
                    s_idx = item.get("parentIndex")
                    e_idx = item.get("index")
                    if not _is_int(s_idx) or not _is_int(e_idx) or e_idx <= 0:
                        continue
                    season_map.setdefault(int(s_idx), set()).add(int(e_idx))
                start += len(raw_meta)
                if start >= total_size:
                    break
        return {s: sorted(eps) for s, eps in sorted(season_map.items())}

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
