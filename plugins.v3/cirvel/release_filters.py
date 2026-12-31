"""
释放本地的高级过滤与作品级保留辅助：
- Plex 5 星收藏（userRating == 10.0）与合集跳过（预览批查 + 删除前实时复核）；
- 作品级保留本地键（电影 movie:<src>:<id> / plex:movie:<srv>:<rk>，整部剧 tv:<src>:<id> / plex:show:<srv>:<rk>）；
- Plex 本地库电影与父剧搜索（GET /release/search）与可选合集列表汇总。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any, Literal, Optional

from app.schemas.types import MediaSource

from .plex_api import SUPPORTED_SECTION_TYPES, PlexApi, PlexClientError, PlexServerEndpoint
from .schemas import PlexServerStatus, ReleaseKeptItem, ReleaseSearchItem
from .store import (
    fold_name,
    normalize_media_source,
    parse_work_guids,
    split_title_year,
)

_SOURCE_LABELS: dict[str, str] = {
    "themoviedb": "TMDB",
    "tmdb": "TMDB",
    "imdb": "IMDb",
    "tvdb": "TVDB",
    "douban": "豆瓣",
}


def is_favorite_rating(user_rating: Optional[float]) -> bool:
    """Plex 5 星收藏在接口中表现为 userRating == 10.0。"""
    return user_rating is not None and float(user_rating) >= 10.0


def collections_intersect(item_collections: Sequence[str], skip_collections_folded: frozenset[str]) -> bool:
    if not skip_collections_folded:
        return False
    return any(fold_name(c) in skip_collections_folded for c in item_collections if c)


def work_external_keys(
    media_type: Literal["movie", "tv"],
    guids: Sequence[str],
    *,
    media_source: Optional[str] = None,
    media_id: Optional[str] = None,
) -> list[str]:
    """生成作品级外部编号保留键列表（顺序：TMDB > IMDb > TVDB > 豆瓣 > 显式来源）。"""
    tmdb_id, imdb_id, tvdb_id, douban_id = parse_work_guids(guids)
    pairs: list[tuple[str, str]] = []
    if tmdb_id is not None:
        pairs.append((MediaSource.TMDB.value, str(tmdb_id)))
    if imdb_id:
        pairs.append((MediaSource.IMDb.value, imdb_id))
    if tvdb_id:
        pairs.append((MediaSource.TVDB.value, tvdb_id))
    if douban_id:
        pairs.append((MediaSource.Douban.value, douban_id))
    if (norm_src := normalize_media_source(media_source)) and (mid := str(media_id or "").strip()):
        pairs.append((norm_src, mid))
    return list(dict.fromkeys(f"{media_type}:{src}:{mid}" for src, mid in pairs))


def work_unit_key(
    media_type: Literal["movie", "tv"],
    server_id: str,
    rating_key: str,
    guids: Sequence[str],
    *,
    media_source: Optional[str] = None,
    media_id: Optional[str] = None,
) -> str:
    """为电影或整部剧生成首选作品级保留键。"""
    if ext := work_external_keys(media_type, guids, media_source=media_source, media_id=media_id):
        return ext[0]
    plex_kind = "movie" if media_type == "movie" else "show"
    return f"plex:{plex_kind}:{server_id}:{rating_key}"


def work_match_keys(
    media_type: Literal["movie", "tv"],
    server_id: str,
    rating_key: Optional[str],
    guids: Sequence[str],
    *,
    media_source: Optional[str] = None,
    media_id: Optional[str] = None,
) -> set[str]:
    """返回该电影或整部剧可命中的全部作品级保留键集合。"""
    keys = set(work_external_keys(media_type, guids, media_source=media_source, media_id=media_id))
    if server_id and rating_key:
        plex_kind = "movie" if media_type == "movie" else "show"
        keys.add(f"plex:{plex_kind}:{server_id}:{rating_key}")
    return keys


def candidate_match_keys(cand: Any) -> set[str]:
    """汇总候选条目自身的单条目键与其所属电影/整剧的作品级保留键。"""
    keys: set[str] = {cand.unit_key}
    if cand.section_type == "movie":
        keys.update(
            work_match_keys(
                "movie",
                cand.server_id,
                cand.rating_key,
                cand.guids,
                media_source=cand.media_source,
                media_id=cand.media_id_str,
            )
        )
    else:
        keys.update(
            work_match_keys(
                "tv",
                cand.server_id,
                cand.grandparent_rating_key,
                cand.show_guids,
                media_source=cand.media_source,
                media_id=cand.media_id_str,
            )
        )
    return keys


def fallback_kept_item(unit_key: str) -> ReleaseKeptItem:
    """为遗留或尚未拿到片名元数据的保留键构造可读展示项（兼容作品级与单集级键）。"""
    if unit_key.startswith("file:"):
        raw_path = unit_key[5:]
        stem = PurePosixPath(raw_path).stem or PurePosixPath(raw_path).name or raw_path
        title, year = split_title_year(stem)
        return ReleaseKeptItem(title=title or unit_key, year=year, unit_keys=[unit_key])
    parts = unit_key.split(":")
    if unit_key.startswith("movie:") and len(parts) >= 3:
        src = _SOURCE_LABELS.get(parts[1].lower(), parts[1].upper())
        return ReleaseKeptItem(title=f"电影（{src} {parts[2]}）", media_type="movie", unit_keys=[unit_key])
    if unit_key.startswith("tv:") and len(parts) == 3:
        src = _SOURCE_LABELS.get(parts[1].lower(), parts[1].upper())
        return ReleaseKeptItem(title=f"剧集（{src} {parts[2]}）", media_type="tv", unit_keys=[unit_key])
    if unit_key.startswith("tv:") and len(parts) >= 5:
        src = _SOURCE_LABELS.get(parts[1].lower(), parts[1].upper())
        se = f"{parts[3]}{parts[4]}".strip()
        label = f"剧集（{src} {parts[2]}）"
        return ReleaseKeptItem(title=f"{label} {se}".strip(), media_type="tv", unit_keys=[unit_key])
    if unit_key.startswith("plex:movie:") and len(parts) >= 4:
        return ReleaseKeptItem(title=f"电影（Plex #{parts[3]}）", media_type="movie", unit_keys=[unit_key])
    if unit_key.startswith("plex:show:") and len(parts) >= 4:
        return ReleaseKeptItem(title=f"剧集（Plex #{parts[3]}）", media_type="tv", unit_keys=[unit_key])
    if unit_key.startswith("plex:") and len(parts) >= 4:
        return ReleaseKeptItem(title=f"Plex 条目 #{parts[3]}", unit_keys=[unit_key])
    return ReleaseKeptItem(title=unit_key, unit_keys=[unit_key])


def apply_plex_skip_filters(
    *,
    plex_api: PlexApi,
    candidates: Sequence[Any],
    endpoints: Mapping[str, PlexServerEndpoint],
    skip_favorites: bool,
    skip_collections: Sequence[str],
    notes: list[str],
) -> None:
    """
    批量向 Plex 核对 5 星收藏与合集过滤，命中的候选标 skip_by_filter=True；
    任一批量读取出错时严格 fail-closed 标 blocked_reason='blocked_retry'，绝不漏放收藏片。
    """
    skip_cols = frozenset(fold_name(c) for c in skip_collections if c)
    if not skip_favorites and not skip_cols:
        return
    need_cols = bool(skip_cols)

    by_server: dict[str, list[Any]] = {}
    for cand in candidates:
        by_server.setdefault(cand.server_name, []).append(cand)

    for srv_name, srv_cands in by_server.items():
        ep = endpoints.get(srv_name)
        if ep is None:
            for cand in srv_cands:
                cand.blocked_reason = "blocked_retry"
            continue

        movies = [c for c in srv_cands if c.section_type == "movie"]
        if movies:
            movie_rks = list(dict.fromkeys(c.rating_key for c in movies))
            try:
                movie_map = plex_api.fetch_items_by_keys(
                    ep, None, "movie", movie_rks, include_collections=need_cols
                )
            except PlexClientError as exc:
                notes.append(f"Plex「{srv_name}」核对电影收藏与合集失败：{exc}")
                for cand in movies:
                    cand.blocked_reason = "blocked_retry"
            else:
                for cand in movies:
                    info = movie_map.get(cand.rating_key)
                    if info is None:
                        cand.blocked_reason = "blocked_retry"
                    elif (skip_favorites and is_favorite_rating(info.user_rating)) or (
                        need_cols and collections_intersect(info.collections, skip_cols)
                    ):
                        cand.skip_by_filter = True

        shows = [c for c in srv_cands if c.section_type == "show"]
        if not shows:
            continue

        ep_map: dict[str, Any] = {}
        missing_gp_rks = list(dict.fromkeys(c.rating_key for c in shows if not c.grandparent_rating_key))
        if missing_gp_rks:
            try:
                ep_map.update(plex_api.fetch_items_by_keys(ep, None, "show", missing_gp_rks))
            except PlexClientError as exc:
                notes.append(f"Plex「{srv_name}」补读剧集父剧编号失败：{exc}")
                for cand in shows:
                    if not cand.grandparent_rating_key:
                        cand.blocked_reason = "blocked_retry"
            else:
                for cand in shows:
                    if not cand.grandparent_rating_key and (ep_info := ep_map.get(cand.rating_key)) is not None:
                        cand.grandparent_rating_key = ep_info.grandparent_rating_key

        gp_rks = list(dict.fromkeys(c.grandparent_rating_key for c in shows if c.grandparent_rating_key))
        if gp_rks:
            try:
                show_map = plex_api.fetch_shows_by_keys(ep, gp_rks, include_collections=need_cols)
            except PlexClientError as exc:
                notes.append(f"Plex「{srv_name}」核对剧集收藏与合集失败：{exc}")
                for cand in shows:
                    cand.blocked_reason = "blocked_retry"
                continue
            for cand in shows:
                if not cand.grandparent_rating_key or (show_info := show_map.get(cand.grandparent_rating_key)) is None:
                    cand.blocked_reason = "blocked_retry"
                elif (skip_favorites and is_favorite_rating(show_info.user_rating)) or (
                    need_cols and collections_intersect(show_info.collections, skip_cols)
                ):
                    cand.skip_by_filter = True
        else:
            for cand in shows:
                cand.blocked_reason = "blocked_retry"

        if skip_favorites:
            need_ep_cands = [c for c in shows if not c.skip_by_filter and c.blocked_reason is None]
            to_fetch = list(dict.fromkeys(c.rating_key for c in need_ep_cands if c.rating_key not in ep_map))
            if to_fetch:
                try:
                    ep_map.update(plex_api.fetch_items_by_keys(ep, None, "show", to_fetch))
                except PlexClientError as exc:
                    notes.append(f"Plex「{srv_name}」核对单集收藏失败：{exc}")
                    for cand in need_ep_cands:
                        if cand.rating_key not in ep_map:
                            cand.blocked_reason = "blocked_retry"
            for cand in need_ep_cands:
                if cand.blocked_reason is not None:
                    continue
                ep_info = ep_map.get(cand.rating_key)
                if ep_info is None:
                    cand.blocked_reason = "blocked_retry"
                elif is_favorite_rating(ep_info.user_rating):
                    cand.skip_by_filter = True


def verify_files_not_skipped_live(
    *,
    plex_api: PlexApi,
    ep: PlexServerEndpoint,
    files: Sequence[Mapping[str, Any]],
    skip_favorites: bool,
    skip_collections: Sequence[str],
) -> Optional[str]:
    """真正调用 Plex 删除前实时复核 5 星收藏与合集；命中或查询异常时返回跳过原因，通过返回 None。"""
    skip_cols = frozenset(fold_name(c) for c in skip_collections if c)
    if not skip_favorites and not skip_cols:
        return None
    need_cols = bool(skip_cols)

    movie_rks = list(dict.fromkeys(str(f["rating_key"]) for f in files if f.get("section_type") == "movie"))
    if movie_rks:
        try:
            movie_map = plex_api.fetch_items_by_keys(
                ep, None, "movie", movie_rks, include_collections=need_cols
            )
        except PlexClientError:
            return "删除前复核 Plex 收藏或合集状态失败，已跳过释放"
        for rk in movie_rks:
            info = movie_map.get(rk)
            if info is None:
                return "删除前未能核对 Plex 条目收藏或合集状态，已跳过释放"
            if skip_favorites and is_favorite_rating(info.user_rating):
                return "该影片已在 Plex 中标记收藏，已跳过释放"
            if need_cols and collections_intersect(info.collections, skip_cols):
                return "该影片属于已跳过合集，已跳过释放"

    show_files = [f for f in files if f.get("section_type") == "show"]
    if not show_files:
        return None

    ep_rks = list(dict.fromkeys(str(f["rating_key"]) for f in show_files))
    ep_map: dict[str, Any] = {}
    need_ep_lookup = skip_favorites or any(not f.get("grandparent_rating_key") for f in show_files)
    if need_ep_lookup:
        try:
            ep_map = plex_api.fetch_items_by_keys(ep, None, "show", ep_rks)
        except PlexClientError:
            return "删除前复核 Plex 剧集收藏状态失败，已跳过释放"
        for rk in ep_rks:
            ep_info = ep_map.get(rk)
            if ep_info is None:
                return "删除前未能核对 Plex 单集收藏状态，已跳过释放"
            if skip_favorites and is_favorite_rating(ep_info.user_rating):
                return "该单集已在 Plex 中标记收藏，已跳过释放"

    gp_rks: list[str] = []
    for f in show_files:
        gp = str(f.get("grandparent_rating_key") or "").strip()
        if not gp and (ep_info := ep_map.get(str(f["rating_key"]))) is not None:
            gp = str(ep_info.grandparent_rating_key or "").strip()
        if not gp:
            return "删除前未能确定剧集所属父剧，已跳过释放"
        if gp not in gp_rks:
            gp_rks.append(gp)

    try:
        show_map = plex_api.fetch_shows_by_keys(ep, gp_rks, include_collections=need_cols)
    except PlexClientError:
        return "删除前复核 Plex 父剧收藏或合集状态失败，已跳过释放"
    for gp in gp_rks:
        show_info = show_map.get(gp)
        if show_info is None:
            return "删除前未能核对 Plex 父剧收藏或合集状态，已跳过释放"
        if skip_favorites and is_favorite_rating(show_info.user_rating):
            return "该剧集已在 Plex 中标记收藏，已跳过释放"
        if need_cols and collections_intersect(show_info.collections, skip_cols):
            return "该剧集属于已跳过合集，已跳过释放"
    return None


def fetch_available_collections(
    plex_api: PlexApi,
    servers: Sequence[PlexServerStatus],
    endpoints: Mapping[str, PlexServerEndpoint],
) -> tuple[bool, list[str]]:
    """汇总全部已同步 Plex 电影与剧集库的可选合集名；单台服务器首错即停读其余库。"""
    names: set[str] = set()
    succeeded = 0
    had_error = False
    for srv in servers:
        if srv.libraries_synced_at is None or srv.libraries_error is not None or srv.name not in endpoints:
            continue
        ep = endpoints[srv.name]
        for lib in srv.libraries:
            if lib.type not in SUPPORTED_SECTION_TYPES:
                continue
            try:
                names.update(plex_api.fetch_section_collections(ep, lib.id))
                succeeded += 1
            except PlexClientError:
                had_error = True
                break
    if had_error and succeeded == 0:
        return False, []
    return True, sorted(names)


def search_plex_local_works(
    plex_api: PlexApi,
    servers: Sequence[PlexServerStatus],
    endpoints: Mapping[str, PlexServerEndpoint],
    query: str,
    kept_keys: set[str],
    *,
    limit: int = 20,
) -> list[ReleaseSearchItem]:
    """按关键词搜索已连 Plex 物理库中的电影与父剧，返回至多 20 条去重作品级候选。"""
    kw = (query or "").strip()
    if not kw:
        return []
    cap = max(1, min(20, int(limit)))
    kw_fold = fold_name(kw)
    by_key: dict[str, ReleaseSearchItem] = {}
    succeeded = 0
    last_err: Optional[PlexClientError] = None

    for srv in servers:
        if not srv.server_id or srv.libraries_synced_at is None or srv.libraries_error is not None:
            continue
        ep = endpoints.get(srv.name)
        if ep is None:
            continue
        for lib in srv.libraries:
            if lib.type not in SUPPORTED_SECTION_TYPES:
                continue
            sec_type: Literal["movie", "show"] = "movie" if lib.type == "movie" else "show"
            try:
                hits = plex_api.search_section_works(ep, lib.id, sec_type, kw, limit=cap)
                succeeded += 1
            except PlexClientError as exc:
                last_err = exc
                continue
            for hit in hits:
                if sec_type == "movie" and not hit.has_local_part:
                    continue
                mtype: Literal["movie", "tv"] = "movie" if sec_type == "movie" else "tv"
                uk = work_unit_key(mtype, srv.server_id, hit.rating_key, hit.guids)
                mkeys = work_match_keys(mtype, srv.server_id, hit.rating_key, hit.guids)
                is_kept = bool(mkeys & kept_keys)
                if (existing := by_key.get(uk)) is not None:
                    if is_kept and not existing.already_kept:
                        by_key[uk] = existing.model_copy(update={"already_kept": True})
                    continue
                title, year = split_title_year(hit.title, hit.year)
                by_key[uk] = ReleaseSearchItem(
                    unit_key=uk,
                    title=title or hit.title,
                    year=year,
                    media_type=mtype,
                    server_name=srv.name,
                    library_title=lib.title,
                    already_kept=is_kept,
                )

    if succeeded == 0 and last_err is not None:
        raise ValueError(f"搜索 Plex 媒体库失败：{last_err}")

    def _sort_key(item: ReleaseSearchItem) -> tuple[int, str, int]:
        tf = fold_name(item.title)
        rank = 0 if tf == kw_fold else (1 if tf.startswith(kw_fold) else 2)
        return (rank, tf, -(item.year or 0))

    return sorted(by_key.values(), key=_sort_key)[:cap]
