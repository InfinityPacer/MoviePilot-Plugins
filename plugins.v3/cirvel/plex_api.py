"""
薄 Plex 接口客户端与 Cirvel 对外只读接口客户端。

复用宿主 MediaServerHelper 读取配置、令牌、身份与物理媒体库清单（排除 Cirvel 虚拟库），
单点 _request 合并 X-Plex-Token，仅提供作品点查、/library/all 按编号批读（电影/剧根/单集）、
GET /cirvel/api/v1/strm/duplicates 游标分页、局部刷新、/activities、
带 X-Cirvel-Skip-Hook: 1 的 DELETE、单页抽样（Start: 0, Size: 200）
与 POST /cirvel/api/v1/strm/check，严禁任何 /library/all 分页循环与无条件整库分页。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Literal, Optional
from urllib.parse import parse_qs, unquote, urlsplit

import requests

from app.db.oper.mediaserver import MediaServerOper
from app.schemas.system import MediaServerConf
from app.schemas.types import MediaSource, MediaType
from app.sdk.logging import logger
from app.sdk.network import RequestUtils
from app.sdk.services import MediaServerHelper

from .schemas import PlexLibraryInfo, PlexServerStatus
from .store import (
    fold_name,
    is_ascii_digits,
    is_relative_to,
    is_vlib_path,
    is_work_aux_dir,
    matches_work_folder_name,
    normalize_host,
    normalize_posix_path,
    path_parts,
)

SUPPORTED_SECTION_TYPES: dict[str, int] = {"movie": 1, "show": 4}
_EXTERNAL_GUID_SCHEMES = frozenset({"tmdb", "imdb", "tvdb"})
_IGNORED_GUID_SCHEMES = frozenset({"local", "plex"})
_EX_EL = "Genre,Country,Rating,Collection,Director,Writer,Role,Producer,Similar,Style,Mood,Format,Image,OriginalImage"
_EX_EL_WITH_COLLECTION = (
    "Genre,Country,Rating,Director,Writer,Role,Producer,Similar,Style,Mood,Format,Image,OriginalImage"
)
_EX_FD = (
    "summary,tagline,art,thumb,parentArt,parentThumb,"
    "grandparentArt,grandparentThumb,banner,viewOffset,viewCount,lastViewedAt"
)
_METADATA_KEY_RE = re.compile(r"^(?:/library/metadata/)?(\d+)(?:/children)?/?$")
_ART_META_PATH_RE = re.compile(r"^/library/metadata/[1-9]\d*/(?:art|thumb|poster|banner)(?:/\d+)?$")
_MAX_ART_BYTES = 2 * 1024 * 1024


def _is_safe_plex_art_path(cleaned: str) -> bool:
    if (
        not cleaned
        or not cleaned.startswith("/")
        or cleaned.startswith("//")
        or "\\" in cleaned
        or any(ch.isspace() or ord(ch) < 32 for ch in cleaned)
    ):
        return False
    try:
        parts = urlsplit(cleaned)
    except ValueError:
        return False
    if parts.scheme or parts.netloc or parts.fragment:
        return False
    decoded_path = unquote(parts.path)
    if ".." in decoded_path or "\\" in decoded_path or any(ord(ch) < 32 for ch in decoded_path):
        return False
    q = parse_qs(parts.query, keep_blank_values=True)
    if _ART_META_PATH_RE.match(decoded_path):
        return "url" not in q
    if decoded_path != "/photo/:/transcode":
        return False
    urls = q.get("url")
    if not urls or len(urls) != 1:
        return False
    inner_raw = urls[0]
    if not inner_raw or inner_raw.startswith("//") or "\\" in inner_raw:
        return False
    try:
        inner = urlsplit(inner_raw)
    except ValueError:
        return False
    if inner.scheme or inner.netloc or inner.fragment:
        return False
    inner_path = unquote(inner.path)
    if ".." in inner_path or "\\" in inner_path or any(ord(ch) < 32 for ch in inner_path):
        return False
    return bool(_ART_META_PATH_RE.match(inner_path))


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _pos_int(raw: Any) -> Optional[int]:
    if _is_int(raw) and raw > 0:
        return int(raw)
    if isinstance(raw, str) and is_ascii_digits(s := raw.strip()) and int(s) > 0:
        return int(s)
    return None


def _is_smart_collection(raw: Any) -> bool:
    if raw is True or (_is_int(raw) and raw == 1):
        return True
    return isinstance(raw, str) and raw.strip().lower() in {"1", "true", "yes"}


def normalize_plex_rating_key(raw: Any) -> Optional[str]:
    """统一解析纯数字与 /library/metadata/<id>(/children) 形式的 Plex 条目编号。"""
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip()
    if not (m := _METADATA_KEY_RE.match(text)):
        return None
    val = int(m.group(1))
    return str(val) if val > 0 else None


def _parse_user_rating(raw: Any) -> Optional[float]:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw.strip())
        except ValueError:
            return None
    return None


def _canonical_collections(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return ()
    return tuple(
        dict.fromkeys(
            tag
            for e in raw
            if isinstance(e, Mapping)
            and isinstance(t := e.get("tag"), str)
            and (tag := t.strip())
        )
    )


def _canonical_guids(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return ()
    return tuple(
        dict.fromkeys(
            c
            for e in raw
            if isinstance(s := (e.get("id") if isinstance(e, Mapping) else e), str)
            and (c := s.strip().lower())
            and not c.startswith("local://")
        )
    )


def _source_to_guid(media_source: Optional[str], media_id: Optional[str]) -> Optional[str]:
    if not media_source or not media_id or not (mid := str(media_id).strip()):
        return None
    src = str(media_source.value if hasattr(media_source, "value") else media_source).strip().lower()
    p = {"themoviedb": "tmdb", "tmdb": "tmdb", "imdb": "imdb", "thetvdb": "tvdb", "tvdb": "tvdb"}.get(src)
    return f"{p}://{mid.lower()}" if p else None


def _guid_by_source(guids: Sequence[str]) -> dict[str, set[str]]:
    by_src: dict[str, set[str]] = {}
    for raw in guids:
        c = (raw or "").strip().lower()
        if not c or "://" not in c:
            continue
        scheme, val = c.split("://", 1)
        if scheme and val and scheme not in _IGNORED_GUID_SCHEMES:
            by_src.setdefault(scheme, set()).add(val)
    return by_src


def guids_compatible(left: Sequence[str], right: Sequence[str]) -> bool:
    """判断两组外部编号是否不存在同源冲突；任一方缺编号或仅含不同来源编号时视为不冲突。"""
    lm, rm = _guid_by_source(left), _guid_by_source(right)
    return all(bool(lm[s] & rm[s]) for s in (lm.keys() & rm.keys()))


def guids_share_external_id(left: Sequence[str], right: Sequence[str]) -> bool:
    """判断两组外部编号共享至少一个规范外部编号（tmdb/imdb/tvdb）且不存在任何同源冲突。"""
    lm, rm = _guid_by_source(left), _guid_by_source(right)
    common = lm.keys() & rm.keys()
    return bool(common & _EXTERNAL_GUID_SCHEMES) and all(bool(lm[s] & rm[s]) for s in common)


@dataclass(frozen=True, slots=True)
class PlexServerEndpoint:
    name: str
    host: str
    token: str = field(repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "host", normalize_host(self.host))
        object.__setattr__(self, "token", (self.token or "").strip())


@dataclass(frozen=True, slots=True)
class PlexPartInfo:
    part_id: Optional[int]
    part_file: str
    plex_dir: str
    size: Optional[int]
    is_strm: bool
    media_id: Optional[int] = None
    media_part_count: int = 1


@dataclass(frozen=True, slots=True)
class PlexShowInfo:
    rating_key: str
    section_id: str
    title: str
    year: Optional[int]
    guids: tuple[str, ...]
    user_rating: Optional[float] = None
    collections: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PlexWorkSearchHit:
    rating_key: str
    section_id: str
    section_type: Literal["movie", "show"]
    title: str
    year: Optional[int]
    guids: tuple[str, ...]
    has_local_part: bool = True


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
    grandparent_rating_key: Optional[str] = None
    user_rating: Optional[float] = None
    collections: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class StrmCheckResult:
    status: Literal[
        "usable",
        "unavailable",
        "unsafe",
        "unknown",
        "rate_limited",
        "host_paused",
        "queue_busy",
        "quiet_hours",
        "admin_required",
        "unclaimed",
        "secure_required",
        "unsupported_server",
        "error",
    ]
    size: Optional[int] = None
    reason: str = ""
    message: str = ""
    retry_after: Optional[int] = None
    http_status: int = 200


CirvelConfigErrorKind = Literal["admin_required", "unclaimed", "secure_required", "unsupported_server"]
_DUPLICATES_503_MESSAGES: dict[str, str] = {
    "snapshot_building": "Cirvel 正在建立媒体库快照，请稍后重试",
    "plex_schema_unsupported": "当前 Plex 数据库结构暂不受支持，请检查 Cirvel 版本后重试",
    "plex_db_unavailable": "Cirvel 暂时无法读取 Plex 媒体库数据库，请稍后重试",
    "runtime_unavailable": "Cirvel 运行时服务暂不可用，请稍后重试",
    "plex_unavailable": "Plex 服务暂不可用，请稍后重试",
    "env_limited": "当前 Cirvel 运行环境受限，暂时无法读取多版本条目",
}


class PlexClientError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        error_code: str = "",
        attention_code: Optional[CirvelConfigErrorKind] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.attention_code = attention_code


class PlexApi:
    """薄 Plex 客户端：复用 MediaServerHelper，唯一 _request 合并令牌头，无整库分页接口。"""

    def __init__(
        self,
        *,
        timeout: float = 10.0,
        client_identifier: str = "moviepilot-plugin-cirvel",
        session_factory: Optional[Callable[[], requests.Session]] = None,
        mediaserver_helper_factory: Callable[[], MediaServerHelper] = MediaServerHelper,
        mediaserver_oper_factory: Callable[[], MediaServerOper] = MediaServerOper,
    ) -> None:
        self._timeout = timeout
        self._client_id = client_identifier
        self._session_factory = session_factory
        self._ms_helper_factory = mediaserver_helper_factory
        self._ms_oper_factory = mediaserver_oper_factory

    @contextmanager
    def _http_scope(self, *, use_session: bool = False, timeout: Optional[float] = None) -> Iterator[RequestUtils]:
        eff = self._timeout if timeout is None else timeout
        custom = self._session_factory() if self._session_factory else None
        http = (
            RequestUtils(session=custom, timeout=eff, verify=False)
            if custom
            else RequestUtils(use_session=use_session, timeout=eff, verify=False)
        )
        try:
            yield http
        finally:
            http.close()
            if custom:
                custom.close()

    def _request(
        self,
        ep: PlexServerEndpoint,
        method: Literal["get", "post", "delete"],
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
        extra_headers: Optional[dict[str, str]] = None,
        timeout: Optional[float] = None,
        http: Optional[RequestUtils] = None,
        stream: bool = False,
    ) -> requests.Response:
        if not ep.host:
            raise PlexClientError("媒体服务器地址为空或格式无效")
        eff = self._timeout if timeout is None else timeout
        if http is None:
            with self._http_scope(timeout=eff) as scoped:
                return self._request(
                    ep,
                    method,
                    path,
                    params=params,
                    json_body=json_body,
                    extra_headers=extra_headers,
                    timeout=eff,
                    http=scoped,
                    stream=stream,
                )
        headers = {
            "Accept": "application/json",
            "X-Plex-Client-Identifier": self._client_id,
            **({"X-Plex-Token": ep.token} if ep.token else {}),
            **(extra_headers or {}),
        }
        url = f"{ep.host}{path}"
        try:
            if method == "get":
                resp = http.get_res(
                    url,
                    params=params,
                    headers=headers,
                    allow_redirects=False,
                    raise_exception=True,
                    timeout=eff,
                    stream=stream,
                )
            elif method == "delete":
                resp = http.delete_res(
                    url, params=params, headers=headers, allow_redirects=False, raise_exception=True, timeout=eff
                )
            else:
                resp = http.post_res(
                    url,
                    params=params,
                    json=json_body,
                    headers=headers,
                    allow_redirects=False,
                    raise_exception=True,
                    timeout=eff,
                )
        except requests.exceptions.Timeout as exc:
            raise PlexClientError("连接超时，请检查服务是否在线") from exc
        except requests.exceptions.RequestException as exc:
            raise PlexClientError("暂时无法连接到服务，请检查服务状态与网络") from exc
        if resp is None:
            raise PlexClientError("请求未收到有效应答")
        return resp

    @staticmethod
    def _json_dict(resp: requests.Response) -> dict[str, Any]:
        try:
            p = resp.json()
            return p if isinstance(p, dict) else {}
        except ValueError:
            return {}

    @classmethod
    def _http_error(cls, resp: requests.Response, action: str) -> PlexClientError:
        code = str(cls._json_dict(resp).get("error") or "").strip()
        if resp.status_code == 401:
            msg = f"{action}被拒绝，请检查 Plex 令牌是否有效"
        elif resp.status_code == 403:
            msg = f"{action}受限，请先完成 Plex 认领" if code == "unclaimed" else f"{action}没有权限，请检查管理员令牌"
        else:
            msg = f"{action}返回 HTTP {resp.status_code}"
        return PlexClientError(msg, status_code=resp.status_code)

    @staticmethod
    def _build_library_info(
        sec_id: str, title: str, sec_type: str, raw_locs: Sequence[str]
    ) -> Optional[PlexLibraryInfo]:
        """构造物理媒体库信息：剔除 /cirvel/vlib 虚拟位置，纯虚拟库返回 None。"""
        norm_locs = list(dict.fromkeys(n for loc in raw_locs if (n := normalize_posix_path(loc))))
        locs = [n for n in norm_locs if not is_vlib_path(n)]
        if norm_locs and not locs:
            return None
        return PlexLibraryInfo(
            id=sec_id, title=title or sec_id, type=sec_type.lower(), locations=locs, is_multi_root=len(locs) > 1
        )

    def read_config_signature(self) -> Optional[tuple[tuple[str, str, str], ...]]:
        """纯内存读取宿主 Plex (name, host, token) 签名，用于配置或令牌变化时自动失效缓存。"""
        try:
            confs = self._ms_helper_factory().get_configs() or {}
        except Exception:  # noqa: BLE001
            return None
        items = []
        for c in confs.values():
            if isinstance(c, MediaServerConf) and str(c.type or "").strip().lower() == "plex" and c.name:
                cfg = c.config if isinstance(c.config, dict) else {}
                items.append(
                    (str(c.name), normalize_host(str(cfg.get("host") or "")), str(cfg.get("token") or "").strip())
                )
        return tuple(sorted(items))

    def discover_servers(
        self, *, force_http: bool = False
    ) -> tuple[bool, list[PlexServerStatus], dict[str, PlexServerEndpoint]]:
        try:
            helper = self._ms_helper_factory()
            confs = sorted(
                (
                    c
                    for c in (helper.get_configs() or {}).values()
                    if isinstance(c, MediaServerConf) and str(c.type or "").strip().lower() == "plex" and c.name
                ),
                key=lambda c: c.name or "",
            )
            services = helper.get_services(type_filter="plex") or {}
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Cirvel 读取媒体服务器配置失败：{exc}")
            return False, [], {}
        statuses, endpoints = [], {}
        for conf in confs:
            cfg = conf.config if isinstance(conf.config, dict) else {}
            ep = PlexServerEndpoint(str(conf.name), str(cfg.get("host") or ""), str(cfg.get("token") or ""))
            endpoints[ep.name], svc = ep, services.get(ep.name)
            sid, libs, err, lib_err, synced, libs_loaded = None, [], None, None, None, False
            if not force_http and svc and svc.instance:
                if (
                    isinstance(mid := getattr(getattr(svc.instance, "_plex", None), "machineIdentifier", None), str)
                    and mid.strip()
                ):
                    sid = mid.strip()
                if isinstance(raw_libs := getattr(svc.instance, "_libraries", None), Sequence) and raw_libs:
                    libs = [
                        lib
                        for s in raw_libs
                        if str(getattr(s, "key", "") or "").strip()
                        and (
                            lib := self._build_library_info(
                                str(s.key).strip(),
                                str(getattr(s, "title", s.key)).strip(),
                                str(getattr(s, "type", "")).strip(),
                                [str(loc or "") for loc in (getattr(s, "locations", None) or ())],
                            )
                        )
                        is not None
                    ]
                    libs_loaded = True
                    synced = 1.0 if sid else None
            if not ep.host or not ep.token:
                err = lib_err = "Plex 地址或令牌未填写完整"
            else:
                if sid is None or force_http:
                    sid, err = self.fetch_server_identity(ep)
                if sid and (not libs_loaded or force_http):
                    try:
                        libs, synced, lib_err = self.fetch_libraries(ep), 1.0, None
                    except PlexClientError as exc:
                        lib_err = str(exc)
                elif not sid:
                    lib_err = err or "无法读取 Plex 身份标识"
            statuses.append(
                PlexServerStatus(
                    name=ep.name,
                    host=ep.host,
                    server_id=sid,
                    error=err,
                    libraries=libs,
                    libraries_synced_at=synced,
                    libraries_error=lib_err,
                )
            )
        return True, statuses, endpoints

    def fetch_server_identity(self, ep: PlexServerEndpoint) -> tuple[Optional[str], Optional[str]]:
        if not ep.host or not ep.token:
            return None, "Plex 地址或令牌未填写完整"
        try:
            resp = self._request(ep, "get", "/identity")
        except PlexClientError as exc:
            return None, str(exc)
        if resp.status_code == 200:
            if (
                isinstance(mc := self._json_dict(resp).get("MediaContainer"), dict)
                and isinstance(mid := mc.get("machineIdentifier"), str)
                and mid.strip()
            ):
                return mid.strip(), None
            if (text := (resp.text or "").strip()).startswith("<"):
                try:
                    if mid := (ET.fromstring(text).attrib.get("machineIdentifier") or "").strip():
                        return mid, None
                except ET.ParseError:
                    pass
        return None, str(self._http_error(resp, "确认 Plex 身份"))

    def fetch_libraries(self, ep: PlexServerEndpoint) -> list[PlexLibraryInfo]:
        resp = self._request(ep, "get", "/library/sections")
        if resp.status_code != 200:
            raise self._http_error(resp, "读取媒体库列表")
        dirs = (self._json_dict(resp).get("MediaContainer") or {}).get("Directory") or []
        return [
            lib
            for e in (dirs if isinstance(dirs, list) else ())
            if isinstance(e, dict)
            and e.get("key") is not None
            and (
                lib := self._build_library_info(
                    str(e["key"]).strip(),
                    str(e.get("title") or e["key"]).strip(),
                    str(e.get("type") or "").strip(),
                    [str(loc.get("path") or "") for loc in (e.get("Location") or ()) if isinstance(loc, dict)],
                )
            )
            is not None
        ]

    def _query_metadata_once(
        self,
        ep: PlexServerEndpoint,
        path: str,
        params: dict[str, Any],
        action: str,
        http: Optional[RequestUtils] = None,
        *,
        timeout: Optional[float] = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        resp = self._request(
            ep,
            "get",
            path,
            params={"excludeElements": _EX_EL, "excludeFields": _EX_FD, **params},
            timeout=timeout,
            http=http,
        )
        if resp.status_code != 200:
            raise self._http_error(resp, action)
        mc = self._json_dict(resp).get("MediaContainer")
        if not isinstance(mc, dict):
            raise PlexClientError(f"Plex 返回的{action}格式异常")
        raw_meta = mc.get("Metadata")
        items = [m for m in raw_meta if isinstance(m, dict)] if isinstance(raw_meta, list) else []
        return mc, items

    def _query_section_once(
        self,
        ep: PlexServerEndpoint,
        sec_id: str,
        params: dict[str, Any],
        action: str,
        http: Optional[RequestUtils] = None,
    ) -> tuple[int, list[dict[str, Any]]]:
        mc, items = self._query_metadata_once(ep, f"/library/sections/{sec_id}/all", params, action, http)
        return (int(mc["totalSize"]) if _is_int(mc.get("totalSize")) else len(items)), items

    @staticmethod
    def _extract_items(
        raw_items: Sequence[dict[str, Any]],
        *,
        section_id: Optional[str],
        section_type: str,
        show_guids: tuple[str, ...] = (),
    ) -> list[PlexMediaItemInfo]:
        out = []
        for raw in raw_items:
            if raw.get("deletedAt") or not (rk := normalize_plex_rating_key(raw.get("ratingKey"))):
                continue
            sec_id = (
                section_id
                if section_id is not None
                else str(raw.get("librarySectionID") if raw.get("librarySectionID") is not None else "").strip()
            )
            parts: list[PlexPartInfo] = []
            for m in raw.get("Media") if isinstance(raw.get("Media"), list) else ():
                if not isinstance(m, dict) or m.get("deletedAt"):
                    continue
                raw_parts = [
                    p
                    for p in (m.get("Part") if isinstance(m.get("Part"), list) else ())
                    if isinstance(p, dict) and not p.get("deletedAt")
                ]
                part_count = len(raw_parts)
                for p in raw_parts:
                    pf = normalize_posix_path(str(p.get("file") or ""))
                    if not pf or is_vlib_path(pf):
                        continue
                    psz = int(p["size"]) if _is_int(p.get("size")) and p["size"] >= 0 else None
                    parts.append(
                        PlexPartInfo(
                            part_id=_pos_int(p.get("id")),
                            part_file=pf,
                            plex_dir=normalize_posix_path(PurePosixPath(pf).parent.as_posix()),
                            size=psz,
                            is_strm=pf.lower().endswith(".strm"),
                            media_id=_pos_int(m.get("id")),
                            media_part_count=part_count,
                        )
                    )
            if parts:
                out.append(
                    PlexMediaItemInfo(
                        rating_key=rk,
                        section_id=sec_id,
                        section_type=section_type,
                        title=str(raw.get("title") or "").strip(),
                        show_title=str(raw.get("grandparentTitle") or "").strip() or None,
                        year=int(raw["year"]) if _is_int(raw.get("year")) else None,
                        season=int(raw["parentIndex"]) if _is_int(raw.get("parentIndex")) else None,
                        episode=int(raw["index"]) if _is_int(raw.get("index")) else None,
                        guids=_canonical_guids(raw.get("Guid")),
                        show_guids=show_guids,
                        parts=tuple(parts),
                        grandparent_rating_key=normalize_plex_rating_key(raw.get("grandparentRatingKey")),
                        user_rating=_parse_user_rating(raw.get("userRating")),
                        collections=_canonical_collections(raw.get("Collection")),
                    )
                )
        return out

    def _classify_cirvel_config_error(
        self,
        ep: PlexServerEndpoint,
        status_code: int,
        err: str,
        *,
        native_plex_msg: str,
        allow_404_probe: bool = True,
        http: Optional[RequestUtils] = None,
    ) -> Optional[tuple[CirvelConfigErrorKind, str, str]]:
        """识别 Cirvel 对外接口四类配置阻断，404 时探测 /cirvel/health 区分旧版 Cirvel 与原生 Plex。"""
        if status_code == 401 and err == "admin_required":
            return (
                "admin_required",
                "admin_required",
                "MoviePilot 里的 Plex 令牌不是服务器管理员令牌，请在 MoviePilot 系统设置更换 Plex 管理员令牌后再试",
            )
        if status_code == 403 and err == "unclaimed":
            return (
                "unclaimed",
                "unclaimed",
                "Plex 服务器尚未完成认领，请在 Plex 完成服务器认领后再使用释放本地",
            )
        if status_code == 403 and err == "secure_required":
            return (
                "secure_required",
                "secure_required",
                "Plex 服务器要求安全连接（HTTPS），请在 MoviePilot 系统设置将 Plex 地址改为 HTTPS 后再试",
            )
        if status_code == 404 and allow_404_probe:
            is_cirvel = False
            try:
                is_cirvel = self._request(ep, "get", "/cirvel/health", timeout=5.0, http=http).status_code == 200
            except PlexClientError:
                pass
            return (
                "unsupported_server",
                "cirvel_outdated" if is_cirvel else "native_plex",
                "当前 Cirvel 版本过旧，请升级后再使用释放本地" if is_cirvel else native_plex_msg,
            )
        return None

    @staticmethod
    def _parse_strm_duplicate_item(raw: Any, *, media_type: Literal["movie", "show"]) -> Optional[PlexMediaItemInfo]:
        """映射 Cirvel 多版本条目，过滤异常本地路径，仅保留同时含有效本地与 STRM Part 的项。"""
        if not isinstance(raw, dict):
            return None
        sec_int = _pos_int(raw.get("section_id"))
        if sec_int is None or not (rk := normalize_plex_rating_key(raw.get("rating_key"))):
            return None
        local_parts: list[PlexPartInfo] = []
        raw_locals = raw.get("local_parts")
        for p in raw_locals if isinstance(raw_locals, list) else ():
            if not isinstance(p, dict):
                continue
            part_id = _pos_int(p.get("part_id"))
            media_id = _pos_int(p.get("media_id"))
            pf = normalize_posix_path(str(p.get("file") or ""))
            if part_id is None or media_id is None or not pf or is_vlib_path(pf) or pf.lower().endswith(".strm"):
                continue
            psz = int(p["size"]) if _is_int(p.get("size")) and p["size"] >= 0 else None
            local_parts.append(
                PlexPartInfo(
                    part_id=part_id,
                    part_file=pf,
                    plex_dir=normalize_posix_path(PurePosixPath(pf).parent.as_posix()),
                    size=psz,
                    is_strm=False,
                    media_id=media_id,
                    media_part_count=1,
                )
            )
        strm_parts: list[PlexPartInfo] = []
        raw_strms = raw.get("strm_parts")
        for p in raw_strms if isinstance(raw_strms, list) else ():
            if not isinstance(p, dict):
                continue
            part_id = _pos_int(p.get("part_id"))
            if part_id is None:
                continue
            strm_parts.append(
                PlexPartInfo(
                    part_id=part_id,
                    part_file="",
                    plex_dir="",
                    size=None,
                    is_strm=True,
                    media_id=_pos_int(p.get("media_id")),
                    media_part_count=1,
                )
            )
        if not local_parts or not strm_parts:
            return None
        return PlexMediaItemInfo(
            rating_key=rk,
            section_id=str(sec_int),
            section_type=media_type,
            title=str(raw.get("title") or "").strip(),
            show_title=str(raw.get("show_title") or "").strip() or None,
            year=int(raw["year"]) if _is_int(raw.get("year")) else None,
            season=int(raw["season"]) if _is_int(raw.get("season")) else None,
            episode=int(raw["episode"]) if _is_int(raw.get("episode")) else None,
            guids=_canonical_guids(raw.get("guids")),
            show_guids=_canonical_guids(raw.get("show_guids")),
            parts=(*local_parts, *strm_parts),
            grandparent_rating_key=normalize_plex_rating_key(raw.get("grandparent_rating_key")),
        )

    def fetch_strm_duplicates(
        self,
        ep: PlexServerEndpoint,
        *,
        media_type: Literal["movie", "show"],
        limit: int = 500,
    ) -> list[PlexMediaItemInfo]:
        """经 Cirvel 只读游标接口 /cirvel/api/v1/strm/duplicates 分页拉取同条目多版本候选。"""
        if media_type not in SUPPORTED_SECTION_TYPES:
            raise ValueError(f"unsupported media_type: {media_type}")
        step = max(1, min(500, int(limit)))
        after_id = 0
        seen: set[tuple[str, str]] = set()
        results: list[PlexMediaItemInfo] = []
        with self._http_scope(use_session=True, timeout=40.0) as http:
            while True:
                resp = self._request(
                    ep,
                    "get",
                    "/cirvel/api/v1/strm/duplicates",
                    params={"media_type": media_type, "after_id": after_id, "limit": step},
                    timeout=40.0,
                    http=http,
                )
                body = self._json_dict(resp)
                if resp.status_code != 200:
                    err = str(body.get("error") or "").strip()
                    msg = str(body.get("message") or "").strip()
                    if cfg_err := self._classify_cirvel_config_error(
                        ep,
                        resp.status_code,
                        err,
                        native_plex_msg="当前直连原生 Plex 而非 Cirvel，无法使用释放本地",
                        http=http,
                    ):
                        att_code, reason, detail = cfg_err
                        raise PlexClientError(
                            detail,
                            status_code=resp.status_code,
                            error_code=reason,
                            attention_code=att_code,
                        )
                    if resp.status_code == 503:
                        detail = _DUPLICATES_503_MESSAGES.get(err) or msg or "Cirvel 服务暂不可用，请稍后重试"
                        raise PlexClientError(detail, status_code=503, error_code=err)
                    if resp.status_code == 504:
                        raise PlexClientError(
                            "读取多版本条目超时，请稍后重试",
                            status_code=504,
                            error_code=err or "upstream_timeout",
                        )
                    if resp.status_code == 401:
                        detail = msg or "读取多版本条目被拒绝，请检查 Plex 令牌是否有效"
                    elif resp.status_code == 403:
                        detail = msg or "读取多版本条目没有权限，请检查管理员令牌"
                    else:
                        detail = msg or f"读取多版本条目返回 HTTP {resp.status_code}"
                    raise PlexClientError(detail, status_code=resp.status_code, error_code=err)

                raw_items = body.get("items")
                if not isinstance(raw_items, list):
                    raise PlexClientError("Cirvel 返回的多版本条目格式异常", status_code=200)
                for raw in raw_items:
                    info = self._parse_strm_duplicate_item(raw, media_type=media_type)
                    if info is None:
                        continue
                    key = (info.section_id, info.rating_key)
                    if key not in seen:
                        seen.add(key)
                        results.append(info)
                next_raw = body.get("next_after_id")
                if next_raw is None:
                    break
                if not _is_int(next_raw) or next_raw <= 0 or next_raw <= after_id:
                    break
                after_id = next_raw
        return results

    def _fetch_raw_by_keys(
        self,
        ep: PlexServerEndpoint,
        path: str,
        plex_type: Literal[1, 2, 4],
        rating_keys: Sequence[str],
        *,
        action: str,
        batch_size: int = 50,
        include_collections: bool = False,
    ) -> list[dict[str, Any]]:
        """复用既有 Plex 路由按逗号分隔编号分批点查，不触发 foreground。"""
        unique = list(dict.fromkeys(rk for k in rating_keys if (rk := normalize_plex_rating_key(k))))
        if not unique:
            return []
        raw_all: list[dict[str, Any]] = []
        step = max(1, int(batch_size))
        # 大库首次冷盘 type=2 批读会触发 PMS MetadataCounterCache 重建（50 万库 SSD 实测 8.3s），放宽至 30s 防机械盘超时。
        with self._http_scope(use_session=True, timeout=30.0) as http:
            for i in range(0, len(unique), step):
                chunk = unique[i : i + step]
                params: dict[str, Any] = {
                    "type": plex_type,
                    "id": ",".join(chunk),
                    "includeGuids": 1,
                    "X-Plex-Container-Start": 0,
                    "X-Plex-Container-Size": len(chunk),
                }
                if include_collections:
                    params["excludeElements"] = _EX_EL_WITH_COLLECTION
                _, raw = self._query_metadata_once(ep, path, params, action, http, timeout=30.0)
                raw_all.extend(raw)
        return raw_all

    def fetch_items_by_keys(
        self,
        ep: PlexServerEndpoint,
        section_id: Optional[str],
        section_type: str,
        rating_keys: Sequence[str],
        *,
        batch_size: int = 50,
        include_collections: bool = False,
    ) -> dict[str, PlexMediaItemInfo]:
        """按编号批读电影（type=1）或单集（type=4）；section_id 为空时走 /library/all 返回真实物理库。"""
        mtype = SUPPORTED_SECTION_TYPES.get(section_type)
        if mtype is None:
            return {}
        sec = (section_id or "").strip() or None
        path = f"/library/sections/{sec}/all" if sec else "/library/all"
        raw = self._fetch_raw_by_keys(
            ep,
            path,
            mtype,  # type: ignore[arg-type]
            rating_keys,
            action="条目点查",
            batch_size=batch_size,
            include_collections=include_collections,
        )
        return {
            info.rating_key: info
            for info in self._extract_items(raw, section_id=sec, section_type=section_type)
            if info.section_id
        }

    def fetch_shows_by_keys(
        self,
        ep: PlexServerEndpoint,
        rating_keys: Sequence[str],
        *,
        batch_size: int = 50,
        include_collections: bool = False,
    ) -> dict[str, PlexShowInfo]:
        """经 /library/all?type=2&id=...&includeGuids=1 批读剧根的真实物理库与现役外部编号。"""
        raw = self._fetch_raw_by_keys(
            ep,
            "/library/all",
            2,
            rating_keys,
            action="剧集身份点查",
            batch_size=batch_size,
            include_collections=include_collections,
        )
        out: dict[str, PlexShowInfo] = {}
        for item in raw:
            if item.get("deletedAt") or not (rk := normalize_plex_rating_key(item.get("ratingKey"))):
                continue
            sec_id = str(item.get("librarySectionID") if item.get("librarySectionID") is not None else "").strip()
            if not sec_id:
                continue
            out[rk] = PlexShowInfo(
                rating_key=rk,
                section_id=sec_id,
                title=str(item.get("title") or "").strip(),
                year=int(item["year"]) if _is_int(item.get("year")) else None,
                guids=_canonical_guids(item.get("Guid")),
                user_rating=_parse_user_rating(item.get("userRating")),
                collections=_canonical_collections(item.get("Collection")),
            )
        return out

    def fetch_show_episodes(
        self,
        ep: PlexServerEndpoint,
        section_id: str,
        show_rk: str,
        *,
        season: Optional[int] = None,
        show_guids: tuple[str, ...] = (),
    ) -> list[PlexMediaItemInfo]:
        if not (rk := normalize_plex_rating_key(show_rk)):
            return []
        base_params: dict[str, Any] = {
            "type": 4,
            "show.id": rk,
            "includeGuids": 1,
        }
        if season is not None:
            base_params["season.index"] = int(season)
        step = 500
        max_pages = 20
        start = 0
        pages = 0
        raw_all: list[dict[str, Any]] = []
        with self._http_scope(use_session=True) as http:
            while pages < max_pages:
                params = {
                    **base_params,
                    "X-Plex-Container-Start": start,
                    "X-Plex-Container-Size": step,
                }
                total, raw = self._query_section_once(ep, section_id, params, "单剧分集", http)
                if not raw:
                    break
                raw_all.extend(raw)
                start += len(raw)
                pages += 1
                if start >= total or len(raw) < step:
                    break
        filtered = [
            m
            for m in raw_all
            if not m.get("grandparentRatingKey") or normalize_plex_rating_key(m.get("grandparentRatingKey")) == rk
        ]
        return self._extract_items(filtered, section_id=section_id, section_type="show", show_guids=show_guids)

    def find_work_items(
        self,
        ep: PlexServerEndpoint,
        server: PlexServerStatus,
        *,
        media_type: Literal["movie", "show"],
        title: Optional[str] = None,
        original_title: Optional[str] = None,
        year: Optional[int] = None,
        media_source: Optional[str] = None,
        media_id: Optional[str] = None,
        guids: Sequence[str] = (),
        season: Optional[int] = None,
        episode: Optional[int] = None,
        filename_stem: Optional[str] = None,
        section_ids: Optional[Sequence[str]] = None,
        strict_errors: bool = False,
    ) -> list[PlexMediaItemInfo]:
        """多版本作品点查：MediaServerItem 索引快路 -> 单库优先 guid=，未命中或无 guid 再回退 title=/filename_stem=。"""
        wanted = list(
            dict.fromkeys(
                [
                    *(g.strip().lower() for g in guids if isinstance(g, str) and g.strip()),
                    *([g] if (g := _source_to_guid(media_source, media_id)) else []),
                ]
            )
        )
        cand_libs = [
            lib for lib in server.libraries if lib.type == media_type and (not section_ids or lib.id in section_ids)
        ]
        if not cand_libs:
            return []
        found: dict[tuple[str, str], PlexMediaItemInfo] = {}
        seen_shows: dict[tuple[str, str], bool] = {}

        def _add_show(sec_id: str, show_rk: str, sg: tuple[str, ...]) -> bool:
            key = (sec_id, show_rk)
            if key in seen_shows:
                return seen_shows[key]
            added = False
            for it in self.fetch_show_episodes(ep, sec_id, show_rk, season=season, show_guids=sg):
                if episode is None or it.episode is None or it.episode == episode:
                    found[(sec_id, it.rating_key)] = it
                    added = True
            seen_shows[key] = added
            return added

        try:
            ms_src = (
                MediaSource(media_source) if media_source and media_source in {s.value for s in MediaSource} else None
            )
            cached = self._ms_oper_factory().exists(
                server=server.name,
                media_source=ms_src,
                media_id=media_id,
                title=title,
                year=year,
                mtype=MediaType.MOVIE.value if media_type == "movie" else MediaType.TV.value,
            )
        except Exception:  # noqa: BLE001
            cached = None
        cand_lib_ids = {lib.id for lib in cand_libs}
        if cached and (cached_rk := normalize_plex_rating_key(cached.item_id)):
            if media_type == "movie":
                for info in self.fetch_items_by_keys(ep, None, "movie", [cached_rk]).values():
                    if info.section_id in cand_lib_ids and guids_compatible(info.guids, wanted):
                        found[(info.section_id, info.rating_key)] = info
            else:
                for show in self.fetch_shows_by_keys(ep, [cached_rk]).values():
                    if show.section_id in cand_lib_ids and guids_compatible(show.guids, wanted):
                        _add_show(show.section_id, show.rating_key, show.guids or tuple(wanted))

        ptype = 1 if media_type == "movie" else 2
        terms = list(
            dict.fromkeys(t.strip() for t in (title, original_title, filename_stem) if isinstance(t, str) and t.strip())
        )

        def _consume_raw(lib: PlexLibraryInfo, raw_meta: Sequence[dict[str, Any]]) -> bool:
            matched_any = False
            for raw in raw_meta:
                if raw.get("deletedAt") or not (rk := str(raw.get("ratingKey") or "").strip()):
                    continue
                ig = _canonical_guids(raw.get("Guid"))
                if not guids_compatible(ig, wanted):
                    continue
                if not wanted and year and _is_int(raw.get("year")) and int(raw["year"]) != year:
                    continue
                if media_type == "movie":
                    extracted = self._extract_items([raw], section_id=lib.id, section_type="movie")
                    for info in extracted:
                        found[(lib.id, info.rating_key)] = info
                    if extracted:
                        matched_any = True
                else:
                    if _add_show(lib.id, rk, ig):
                        matched_any = True
            return matched_any

        last_err: Optional[PlexClientError] = None
        with self._http_scope(use_session=True) as http:
            for lib in cand_libs:
                lib_hit = False
                lib_err: Optional[PlexClientError] = None
                if wanted:
                    for g in wanted:
                        q_guid: dict[str, Any] = {
                            "type": ptype,
                            "guid": g,
                            "includeGuids": 1,
                            "X-Plex-Container-Start": 0,
                            "X-Plex-Container-Size": 50,
                        }
                        try:
                            _, raw_meta = self._query_section_once(ep, lib.id, q_guid, "作品点查", http)
                        except PlexClientError as exc:
                            if strict_errors:
                                raise
                            lib_err = exc
                            continue
                        if _consume_raw(lib, raw_meta):
                            lib_hit = True
                            lib_err = None
                            break
                if lib_hit:
                    continue
                for term in terms:
                    q_term: dict[str, Any] = {
                        "type": ptype,
                        "title": term,
                        "includeGuids": 1,
                        "X-Plex-Container-Start": 0,
                        "X-Plex-Container-Size": 50,
                    }
                    if year and not wanted:
                        q_term["year"] = year
                    try:
                        _, raw_meta = self._query_section_once(ep, lib.id, q_term, "作品点查", http)
                    except PlexClientError as exc:
                        if strict_errors:
                            raise
                        lib_err = exc
                        continue
                    if _consume_raw(lib, raw_meta):
                        lib_err = None
                        break
                if lib_err is not None:
                    last_err = lib_err
        if last_err is not None:
            raise last_err
        return list(found.values())

    def fetch_section_collections(self, ep: PlexServerEndpoint, section_id: str) -> list[str]:
        """单页读取指定媒体库下的 Plex 合集名称列表，用于释放本地跳过合集配置。"""
        resp = self._request(
            ep,
            "get",
            f"/library/sections/{section_id}/collections",
            params={"X-Plex-Container-Start": 0, "X-Plex-Container-Size": 200},
        )
        if resp.status_code != 200:
            raise self._http_error(resp, "读取媒体库合集列表")
        mc = self._json_dict(resp).get("MediaContainer")
        if not isinstance(mc, dict):
            raise PlexClientError("Plex 返回的媒体库合集列表格式异常")
        entries = mc.get("Metadata") if isinstance(mc.get("Metadata"), list) else mc.get("Directory")
        if not isinstance(entries, list):
            return []
        names = {
            title
            for entry in entries
            if isinstance(entry, Mapping)
            and not _is_smart_collection(entry.get("smart"))
            and isinstance(raw_title := entry.get("title"), str)
            and (title := raw_title.strip())
        }
        return sorted(names)

    def search_section_works(
        self,
        ep: PlexServerEndpoint,
        section_id: str,
        section_type: Literal["movie", "show"],
        query: str,
        *,
        limit: int = 20,
    ) -> list[PlexWorkSearchHit]:
        """单页按片名检索指定媒体库的电影或父剧，返回作品级候选供保留本地搜索框选用。"""
        kw = (query or "").strip()
        if not kw or section_type not in SUPPORTED_SECTION_TYPES:
            return []
        ptype = 1 if section_type == "movie" else 2
        _, raw_items = self._query_section_once(
            ep,
            section_id,
            {
                "type": ptype,
                "title": kw,
                "includeGuids": 1,
                "X-Plex-Container-Start": 0,
                "X-Plex-Container-Size": max(1, min(50, int(limit))),
            },
            "媒体库搜索",
        )
        hits: list[PlexWorkSearchHit] = []
        for raw in raw_items:
            if raw.get("deletedAt") or not (rk := normalize_plex_rating_key(raw.get("ratingKey"))):
                continue
            title = str(raw.get("title") or "").strip()
            if not title:
                continue
            has_local = True
            if section_type == "movie" and isinstance(raw.get("Media"), list):
                file_paths = [
                    pf
                    for m in raw["Media"]
                    if isinstance(m, dict) and not m.get("deletedAt")
                    for p in (m.get("Part") if isinstance(m.get("Part"), list) else ())
                    if isinstance(p, dict)
                    and not p.get("deletedAt")
                    and (pf := normalize_posix_path(str(p.get("file") or "")))
                    and not is_vlib_path(pf)
                ]
                has_local = any(not pf.lower().endswith(".strm") for pf in file_paths) if file_paths else False
            hits.append(
                PlexWorkSearchHit(
                    rating_key=rk,
                    section_id=section_id,
                    section_type=section_type,
                    title=title,
                    year=int(raw["year"]) if _is_int(raw.get("year")) else None,
                    guids=_canonical_guids(raw.get("Guid")),
                    has_local_part=has_local,
                )
            )
        return hits

    def fetch_section_recent_parts(
        self, ep: PlexServerEndpoint, section_id: str, section_type: str, *, limit: int = 100
    ) -> tuple[list[PlexPartInfo], bool]:
        if (mtype := SUPPORTED_SECTION_TYPES.get(section_type)) is None:
            raise PlexClientError(f"媒体库类型 {section_type} 不在查询范围内")
        total, raw = self._query_section_once(
            ep,
            section_id,
            {
                "type": mtype,
                "sort": "updatedAt:desc",
                "X-Plex-Container-Start": 0,
                "X-Plex-Container-Size": max(1, min(500, int(limit))),
            },
            "最近变动",
        )
        return [
            p for it in self._extract_items(raw, section_id=section_id, section_type=section_type) for p in it.parts
        ], total <= len(raw)

    def _sample_single_page(
        self, ep: PlexServerEndpoint, section_id: str, section_type: str
    ) -> list[PlexMediaItemInfo]:
        if (mtype := SUPPORTED_SECTION_TYPES.get(section_type)) is None:
            return []
        _, raw = self._query_section_once(
            ep, section_id, {"type": mtype, "X-Plex-Container-Start": 0, "X-Plex-Container-Size": 200}, "单页抽样"
        )
        return self._extract_items(raw, section_id=section_id, section_type=section_type)

    def sample_section_strm_paths(
        self, ep: PlexServerEndpoint, section_id: str, section_type: str, *, prefix: str, limit: int = 5
    ) -> list[str]:
        if not (norm := normalize_posix_path(prefix)) or is_vlib_path(norm):
            return []
        found, seen = [], set()
        for it in self._sample_single_page(ep, section_id, section_type):
            wk = it.show_title or it.rating_key if section_type == "show" else it.rating_key
            if wk in seen:
                continue
            for p in it.parts:
                if p.is_strm and is_relative_to(p.part_file, norm, strict=True) and p.part_file not in found:
                    seen.add(wk)
                    found.append(p.part_file)
                    if len(found) >= limit:
                        return found
                    break
        return found

    def sample_section_strm_subdirs(
        self, ep: PlexServerEndpoint, section_id: str, section_type: str, *, parent: str
    ) -> list[str]:
        """单页抽样父目录下的分类级 STRM 子目录，排除单部电影/剧集目录及季、光盘与花絮子目录。"""
        if not (norm := normalize_posix_path(parent)) or is_vlib_path(norm):
            return []
        plen = len(path_parts(norm))
        works_by_cand: dict[str, set[str]] = {}
        titles_by_cand: dict[str, set[str]] = {}
        deeper_by_cand: set[str] = set()
        for it in self._sample_single_page(ep, section_id, section_type):
            if section_type == "show":
                raw_title = (it.show_title or "").strip()
                wkey = (
                    f"g:{it.grandparent_rating_key}"
                    if it.grandparent_rating_key
                    else (f"s:{fold_name(raw_title)}" if raw_title else f"r:{it.rating_key}")
                )
            else:
                raw_title = (it.title or "").strip()
                wkey = f"m:{fold_name(raw_title)}:{it.year or ''}" if raw_title else f"r:{it.rating_key}"
            ftitle = fold_name(raw_title) if raw_title else ""
            for p in it.parts:
                if not (p.is_strm and is_relative_to(p.plex_dir, norm, strict=True)):
                    continue
                if len(segs := path_parts(p.plex_dir)) < plen + 1:
                    continue
                cand_name = segs[plen]
                if is_work_aux_dir(cand_name):
                    continue
                cand = "/" + "/".join(segs[: plen + 1])
                works_by_cand.setdefault(cand, set()).add(wkey)
                if ftitle:
                    titles_by_cand.setdefault(cand, set()).add(ftitle)
                rem = segs[plen + 1 :]
                if rem and not is_work_aux_dir(rem[0]):
                    deeper_by_cand.add(cand)
        return sorted(
            cand
            for cand, works in works_by_cand.items()
            if len(works) >= 2
            or (
                cand in deeper_by_cand
                and not matches_work_folder_name(PurePosixPath(cand).name, titles_by_cand.get(cand, set()))
            )
        )

    def refresh_section_path(self, ep: PlexServerEndpoint, section_id: str, plex_dir: str) -> None:
        resp = self._request(
            ep, "get", f"/library/sections/{section_id}/refresh", params={"path": normalize_posix_path(plex_dir)}
        )
        if not (200 <= resp.status_code < 300):
            raise self._http_error(resp, "发起 Plex 局部扫描")

    def is_server_scanning(self, ep: PlexServerEndpoint) -> bool:
        with self._http_scope(use_session=True) as http:
            sec = self._request(ep, "get", "/library/sections", http=http)
            if sec.status_code != 200:
                raise self._http_error(sec, "检查媒体库扫描状态")
            if any(
                isinstance(e, dict) and str(e.get("refreshing") or "").strip().lower() in {"1", "true", "yes"}
                for e in ((self._json_dict(sec).get("MediaContainer") or {}).get("Directory") or ())
            ):
                return True
            act = self._request(ep, "get", "/activities", http=http)
            if act.status_code != 200:
                raise self._http_error(act, "检查 Plex 扫描活动")
            return any(
                isinstance(a, dict) and str(a.get("type") or "").strip() == "library.update.section"
                for a in ((self._json_dict(act).get("MediaContainer") or {}).get("Activity") or ())
            )

    def delete_media_version(
        self, ep: PlexServerEndpoint, rating_key: str, media_id: int
    ) -> Literal["deleted", "not_found", "forbidden", "bad_request"]:
        rk = normalize_plex_rating_key(rating_key) or str(rating_key).strip()
        resp = self._request(
            ep, "delete", f"/library/metadata/{rk}/media/{media_id}", extra_headers={"X-Cirvel-Skip-Hook": "1"}
        )
        if (
            out := {200: "deleted", 204: "deleted", 404: "not_found", 403: "forbidden", 400: "bad_request"}.get(
                resp.status_code
            )
        ) is not None:
            return out  # type: ignore[return-value]
        raise self._http_error(resp, "从 Plex 移除媒体版本")

    def check_strm(
        self,
        ep: PlexServerEndpoint,
        *,
        strm_part_id: int,
        local_part_id: int,
        trigger: Literal["scheduled", "manual"] = "scheduled",
    ) -> StrmCheckResult:
        if strm_part_id <= 0 or local_part_id <= 0 or strm_part_id == local_part_id:
            return StrmCheckResult("error", reason="invalid_request", message="无效的 Part 编号", http_status=400)
        try:
            resp = self._request(
                ep,
                "post",
                "/cirvel/api/v1/strm/check",
                json_body={"strm_part_id": int(strm_part_id), "local_part_id": int(local_part_id), "trigger": trigger},
                timeout=40.0,
            )
        except PlexClientError as exc:
            return StrmCheckResult(
                "unknown", reason="timeout" if "超时" in str(exc) else "remote_error", message=str(exc), http_status=504
            )
        body = self._json_dict(resp)
        err, msg = str(body.get("error") or "").strip(), str(body.get("message") or "").strip()
        if resp.status_code == 200:
            st = str(body.get("status") or "").strip()
            if st == "usable" and _is_int(body.get("size")) and int(body["size"]) > 0:
                return StrmCheckResult("usable", size=int(body["size"]), http_status=200)
            if st in {"unavailable", "unsafe", "unknown"}:
                return StrmCheckResult(
                    st,  # type: ignore[arg-type]
                    reason=str(body.get("reason") or ""),
                    message=msg,
                    http_status=200,
                )
            return StrmCheckResult("error", reason="invalid_response", message="核验接口返回格式异常", http_status=200)
        if resp.status_code == 429:
            ra_s = (resp.headers.get("Retry-After") or "").strip()
            ra = int(ra_s) if ra_s.isdigit() and int(ra_s) > 0 else (15 if err == "queue_busy" else 600)
            status_429 = err if err in {"rate_limited", "host_paused", "queue_busy", "quiet_hours"} else "rate_limited"
            return StrmCheckResult(
                status_429,  # type: ignore[arg-type]
                reason=err,
                message=msg,
                retry_after=ra,
                http_status=429,
            )
        if cfg_err := self._classify_cirvel_config_error(
            ep,
            resp.status_code,
            err,
            native_plex_msg="当前直连原生 Plex 而非 Cirvel，无法校验网盘 STRM",
            allow_404_probe=(err != "part_not_found"),
        ):
            att_code, reason, detail = cfg_err
            return StrmCheckResult(att_code, reason=reason, message=detail, http_status=resp.status_code)
        return StrmCheckResult(
            "error",
            reason=err or f"http_{resp.status_code}",
            message=msg or f"HTTP {resp.status_code}",
            http_status=resp.status_code,
        )

    def fetch_art_bytes(self, ep: PlexServerEndpoint, art_path: str) -> Optional[bytes]:
        cleaned = (art_path or "").strip()
        if not _is_safe_plex_art_path(cleaned):
            return None
        try:
            with self._http_scope(timeout=10.0) as scoped:
                resp = self._request(
                    ep,
                    "get",
                    cleaned,
                    extra_headers={"Accept": "image/*"},
                    timeout=10.0,
                    http=scoped,
                    stream=True,
                )
                try:
                    if resp.status_code != 200:
                        return None
                    cl = resp.headers.get("Content-Length")
                    if cl and cl.strip().isdigit() and int(cl.strip()) > _MAX_ART_BYTES:
                        return None
                    chunks: list[bytes] = []
                    total = 0
                    for chunk in resp.iter_content(chunk_size=65536):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > _MAX_ART_BYTES:
                            return None
                        chunks.append(chunk)
                    return b"".join(chunks) if total > 0 else None
                finally:
                    resp.close()
        except (PlexClientError, requests.RequestException):
            return None
