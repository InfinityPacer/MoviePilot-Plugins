"""
MoviePilot 目录与 Plex 目录前缀自动推导、严格核对与双向路径换算。

所有自动推导结果均须经本地磁盘真实文件存在性与大小核对；遇到空目录、
同名多候选或嵌套歧义时一律不猜测，列为待用户补充项。
"""

from __future__ import annotations

import os
from collections import deque
from dataclasses import dataclass
from typing import Iterable, Optional, Protocol

from .client import PlexFileSample, normalize_posix_path
from .schemas import PlexLibraryInfo, ResolvedPathMapping, UnresolvedPathMapping

# 在配置的本地媒体库根目录下向下搜寻子根目录时的最大深度与目录数上限。
_SUBDIR_SEARCH_MAX_DEPTH = 3
_SUBDIR_SEARCH_MAX_DIRS = 500


@dataclass(frozen=True, slots=True)
class ManualPathMapping:
    """
    用户手动补充的目录对应规则。
    """

    plex_path: str
    mp_path: str
    server_name: Optional[str] = None


@dataclass(frozen=True, slots=True)
class FileStatInfo:
    """
    本地文件核对使用的最小 stat 结果。
    """

    is_file: bool
    is_dir: bool
    size: int


class LocalFileSystem(Protocol):
    """
    供目录推导与单测替换的本地文件系统只读端口。
    """

    def stat(self, path: str) -> Optional[FileStatInfo]:
        """
        返回路径的 stat 摘要；不存在或访问失败时返回 None。
        """
        ...

    def iter_subdirs(self, path: str) -> list[str]:
        """
        列举直接子目录的规范化路径列表；不可读时返回空列表。
        """
        ...


class OsLocalFileSystem:
    """
    基于标准库 os 的本地文件系统只读实现。
    """

    def stat(self, path: str) -> Optional[FileStatInfo]:
        try:
            st = os.stat(path)
        except OSError:
            return None
        mode = st.st_mode
        import stat as stat_mod

        return FileStatInfo(
            is_file=stat_mod.S_ISREG(mode),
            is_dir=stat_mod.S_ISDIR(mode),
            size=st.st_size,
        )

    def iter_subdirs(self, path: str) -> list[str]:
        subdirs: list[str] = []
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            normalized = normalize_posix_path(entry.path)
                            if normalized:
                                subdirs.append(normalized)
                    except OSError:
                        continue
        except OSError:
            return []
        subdirs.sort()
        return subdirs


def path_parts(path: str) -> tuple[str, ...]:
    """
    把规范化后的 POSIX 路径拆分为组件元组（不含前导空串）。
    """
    normalized = normalize_posix_path(path)
    if not normalized or normalized == "/":
        return ()
    return tuple(part for part in normalized.split("/") if part)


def is_subpath(child: str, parent: str) -> bool:
    """
    判断 child 是否严格位于 parent 目录之下（不相等）。
    """
    c_norm = normalize_posix_path(child)
    p_norm = normalize_posix_path(parent)
    if not c_norm or not p_norm or c_norm == p_norm:
        return False
    if p_norm == "/":
        return c_norm.startswith("/")
    return c_norm.startswith(p_norm + "/")


def is_same_or_subpath(child: str, parent: str) -> bool:
    """
    判断 child 是否等于 parent 或位于其之下。
    """
    c_norm = normalize_posix_path(child)
    p_norm = normalize_posix_path(parent)
    if not c_norm or not p_norm:
        return False
    return c_norm == p_norm or is_subpath(c_norm, p_norm)


def replace_prefix(path: str, old_prefix: str, new_prefix: str) -> Optional[str]:
    """
    按完整路径组件边界把 old_prefix 替换为 new_prefix。
    """
    p_norm = normalize_posix_path(path)
    old_norm = normalize_posix_path(old_prefix)
    new_norm = normalize_posix_path(new_prefix)
    if not p_norm or not old_norm or not new_norm:
        return None
    if p_norm == old_norm:
        return new_norm
    if old_norm == "/":
        if not p_norm.startswith("/"):
            return None
        rel = p_norm.lstrip("/")
        return normalize_posix_path(f"{new_norm}/{rel}")
    if not p_norm.startswith(old_norm + "/"):
        return None
    rel = p_norm[len(old_norm) + 1:]
    if new_norm == "/":
        return normalize_posix_path("/" + rel)
    return normalize_posix_path(f"{new_norm}/{rel}")


def derive_mount_prefix_pair(plex_root: str, mp_root: str) -> Optional[tuple[str, str]]:
    """
    去除已核对路径对末尾相同的路径段，得到潜在的挂载前缀对应关系。

    例如 ("/plex-media/local/movies", "/mp-data/media/local/movies") -> ("/plex-media", "/mp-data/media")。
    若两边路径完全相同则返回 None（同路径已直接作为候选验证）。
    """
    p_norm = normalize_posix_path(plex_root)
    m_norm = normalize_posix_path(mp_root)
    if not p_norm or not m_norm or p_norm == m_norm:
        return None
    if not (p_norm.startswith("/") and m_norm.startswith("/")):
        return None
    p_parts = list(path_parts(p_norm))
    m_parts = list(path_parts(m_norm))
    while p_parts and m_parts and p_parts[-1] == m_parts[-1]:
        p_parts.pop()
        m_parts.pop()
    p_prefix = "/" + "/".join(p_parts) if p_parts else "/"
    m_prefix = "/" + "/".join(m_parts) if m_parts else "/"
    if p_prefix == m_prefix:
        return None
    return p_prefix, m_prefix


def parse_manual_mappings(raw: object) -> list[ManualPathMapping]:
    """
    解析配置中的手动目录对应规则。

    支持多行文本（每行 ``Plex目录 => MoviePilot目录`` 或 ``服务器名 | Plex目录 => MoviePilot目录``）
    以及字典列表（``[{"server": ..., "plex_path": ..., "mp_path": ...}]``）。
    """
    mappings: list[ManualPathMapping] = []
    if isinstance(raw, list):
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            plex_path = normalize_posix_path(str(entry.get("plex_path") or ""))
            mp_path = normalize_posix_path(str(entry.get("mp_path") or ""))
            server_raw = entry.get("server") or entry.get("server_name")
            server_name = str(server_raw).strip() if isinstance(server_raw, str) and server_raw.strip() else None
            if plex_path and mp_path:
                mappings.append(ManualPathMapping(plex_path=plex_path, mp_path=mp_path, server_name=server_name))
        return mappings

    if not isinstance(raw, str):
        return mappings

    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        server_name: Optional[str] = None
        if "|" in line:
            left, rest = line.split("|", 1)
            if left.strip():
                server_name = left.strip()
            line = rest.strip()
        if "=>" in line:
            plex_part, mp_part = line.split("=>", 1)
        elif "->" in line:
            plex_part, mp_part = line.split("->", 1)
        else:
            continue
        plex_path = normalize_posix_path(plex_part)
        mp_path = normalize_posix_path(mp_part)
        if plex_path and mp_path:
            mappings.append(ManualPathMapping(plex_path=plex_path, mp_path=mp_path, server_name=server_name))
    return mappings


def _match_manual_mapping(
    server_name: str,
    plex_root: str,
    manual_mappings: list[ManualPathMapping],
) -> Optional[str]:
    """
    为指定服务器的 plex_root 查找最具体的手动映射；指定服务器名的规则优先于全局规则。
    """
    best_key: Optional[tuple[int, int]] = None
    best_mp: Optional[str] = None
    for rule in manual_mappings:
        if rule.server_name is not None and rule.server_name != server_name:
            continue
        if not is_same_or_subpath(plex_root, rule.plex_path):
            continue
        mapped = replace_prefix(plex_root, rule.plex_path, rule.mp_path)
        if not mapped:
            continue
        specificity = (1 if rule.server_name == server_name else 0, len(path_parts(rule.plex_path)))
        if best_key is None or specificity > best_key:
            best_key = specificity
            best_mp = mapped
    return best_mp


@dataclass(frozen=True, slots=True)
class _CandidateScore:
    mp_root: str
    matched: int
    missing: int
    conflicts: int


def _evaluate_candidate(
    mp_root: str,
    samples: list[PlexFileSample],
    fs: LocalFileSystem,
) -> Optional[_CandidateScore]:
    """
    用真实磁盘文件逐条核对候选 MoviePilot 目录。

    非 STRM 文件若 Plex 给出了正字节大小且与本地文件大小不一致，记为硬冲突直接淘汰；
    STRM 文件在 Cirvel 下 size 可能为远端视频大小，因此仅校验相对路径处存在常规文件。
    """
    root_stat = fs.stat(mp_root)
    if root_stat is None or not root_stat.is_dir:
        return None
    matched = 0
    missing = 0
    conflicts = 0
    prefix = "/" if mp_root == "/" else mp_root + "/"
    for sample in samples:
        candidate_file = normalize_posix_path(prefix + sample.rel_path)
        st = fs.stat(candidate_file)
        if st is None or not st.is_file:
            missing += 1
            continue
        if not sample.is_strm and sample.size is not None and sample.size > 0 and st.size != sample.size:
            conflicts += 1
            continue
        matched += 1
    return _CandidateScore(mp_root=mp_root, matched=matched, missing=missing, conflicts=conflicts)


def _discover_configured_subdirs(
    configured_roots: Iterable[str],
    fs: LocalFileSystem,
) -> list[str]:
    """
    收集 MoviePilot 配置的本地媒体库根目录及其有限深度子目录作为搜索边界。
    """
    discovered: list[str] = []
    seen: set[str] = set()
    for raw_root in configured_roots:
        root = normalize_posix_path(raw_root)
        if not root or root in seen:
            continue
        root_stat = fs.stat(root)
        if root_stat is None or not root_stat.is_dir:
            continue
        queue: deque[tuple[str, int]] = deque([(root, 0)])
        visited_for_root = 0
        while queue and visited_for_root < _SUBDIR_SEARCH_MAX_DIRS:
            current, depth = queue.popleft()
            if current in seen:
                continue
            seen.add(current)
            discovered.append(current)
            visited_for_root += 1
            if depth >= _SUBDIR_SEARCH_MAX_DEPTH:
                continue
            for sub in fs.iter_subdirs(current):
                if sub not in seen:
                    queue.append((sub, depth + 1))
    return discovered


def _candidates_from_history(
    samples: list[PlexFileSample],
    history_dests: list[str],
) -> set[str]:
    """
    用成功整理历史的本地目标路径末尾匹配样本相对路径，反推候选 MoviePilot 根目录。
    """
    candidates: set[str] = set()
    if not samples or not history_dests:
        return candidates
    rel_suffixes = ["/" + sample.rel_path for sample in samples if sample.rel_path]
    for dest in history_dests:
        for suffix in rel_suffixes:
            if dest.endswith(suffix):
                prefix = dest[: -len(suffix)] or "/"
                candidates.add(normalize_posix_path(prefix))
    return candidates


def _candidates_from_dirs(
    samples: list[PlexFileSample],
    search_dirs: list[str],
    fs: LocalFileSystem,
) -> set[str]:
    """
    在配置的本地媒体库目录及其子目录中查找命中任一样本相对路径的候选根目录。
    """
    candidates: set[str] = set()
    if not samples or not search_dirs:
        return candidates
    # 先用样本相对路径定位至少命中一条文件的目录，完整样本校验与唯一性判断在后一步统一完成。
    for directory in search_dirs:
        prefix = "/" if directory == "/" else directory + "/"
        for sample in samples:
            st = fs.stat(normalize_posix_path(prefix + sample.rel_path))
            if st is not None and st.is_file:
                candidates.add(directory)
                break
    return candidates


def _is_strong_unique_match(score: _CandidateScore, total_samples: int) -> bool:
    """
    判断唯一候选是否达到足够可信的样本匹配度。

    全部样本命中（含单文件库 1/1），或至少有 2 个不同文件通过路径与大小核对且 0 冲突时，
    视为可信（兼容 Plex 中刚删除整季剧集尚未扫清而临时占满半数以上样本槽位的场景）。
    """
    if score.conflicts > 0 or score.matched <= 0:
        return False
    return score.matched == total_samples or score.matched >= 2


def _reason_detail(reason: str, candidates: list[str]) -> str:
    if reason == "no_media_files":
        return "Plex 该目录下尚无媒体文件，无法自动核对目录对应，可等待入库或手动补充"
    if reason == "multiple_candidates":
        joined = "、".join(candidates)
        return f"在 MoviePilot 中发现多个候选目录（{joined}），为避免误判未自动选择，请手动指定"
    if reason == "insufficient_match":
        return "候选目录仅匹配少量文件样本，无法确认对应关系，请手动指定"
    return "未在 MoviePilot 本地目录中找到与该 Plex 目录匹配的文件，请手动补充"


def infer_server_path_mappings(
    *,
    server_name: str,
    libraries: list[PlexLibraryInfo],
    samples_by_root: dict[str, list[PlexFileSample]],
    configured_local_roots: Iterable[str],
    history_local_dests: Iterable[str],
    manual_mappings: list[ManualPathMapping],
    fs: Optional[LocalFileSystem] = None,
) -> tuple[list[ResolvedPathMapping], list[UnresolvedPathMapping]]:
    """
    为单个 Plex 服务器推导全部媒体库根目录与 MoviePilot 本地目录的对应关系。

    规则：
    1. 手动映射始终优先。
    2. 自动推导只接受经本地磁盘文件存在性与大小校验通过的候选。
    3. 存在多个一致候选（同名目录重复副本、嵌套目录歧义等）或无文件样本时绝不猜测。
    4. 已唯一证实的根目录对可提出挂载前缀假设，再对其他 Plex 根目录用真实文件二次核对。
    """
    filesystem = fs or OsLocalFileSystem()

    # 汇总每个 plex_root 关联的媒体库名称（保序去重）。
    root_libraries: dict[str, list[str]] = {}
    for lib in libraries:
        for loc in lib.locations:
            normalized = normalize_posix_path(loc)
            if not normalized:
                continue
            names = root_libraries.setdefault(normalized, [])
            if lib.title not in names:
                names.append(lib.title)

    ordered_roots = list(root_libraries.keys())
    resolved_by_root: dict[str, ResolvedPathMapping] = {}
    candidate_pool: dict[str, set[str]] = {root: set() for root in ordered_roots}

    # 第一步：应用手动配置映射。
    for plex_root in ordered_roots:
        manual_mp = _match_manual_mapping(server_name, plex_root, manual_mappings)
        if manual_mp:
            samples = samples_by_root.get(plex_root, [])
            score = _evaluate_candidate(manual_mp, samples, filesystem) if samples else None
            resolved_by_root[plex_root] = ResolvedPathMapping(
                server_name=server_name,
                plex_root=plex_root,
                mp_root=manual_mp,
                source="manual",
                library_names=list(root_libraries[plex_root]),
                matched_samples=score.matched if score else 0,
                total_samples=len(samples),
            )

    # 准备历史路径与本地搜索目录（仅在仍有待自动推导目录时扫描）。
    pending_roots = [root for root in ordered_roots if root not in resolved_by_root]
    normalized_history = [
        normalize_posix_path(dest)
        for dest in history_local_dests
        if normalize_posix_path(dest)
    ]
    search_dirs = _discover_configured_subdirs(configured_local_roots, filesystem) if pending_roots else []

    # 第二步：收集直接证据候选（整理历史、配置媒体库及有限深度子目录、同路径直连）。
    for plex_root in pending_roots:
        samples = samples_by_root.get(plex_root, [])
        if not samples:
            continue
        pool = candidate_pool[plex_root]
        pool.update(_candidates_from_history(samples, normalized_history))
        pool.update(_candidates_from_dirs(samples, search_dirs, filesystem))
        # 同路径部署时（例如容器内两边路径前缀相同），直接将 plex_root 本身纳入候选池并走同一核对逻辑。
        root_stat = filesystem.stat(plex_root)
        if root_stat is not None and root_stat.is_dir:
            pool.add(plex_root)

    def _try_resolve_pending() -> bool:
        progressed = False
        for plex_root in ordered_roots:
            if plex_root in resolved_by_root:
                continue
            samples = samples_by_root.get(plex_root, [])
            if not samples:
                continue
            eligible: list[_CandidateScore] = []
            for cand in sorted(candidate_pool[plex_root]):
                score = _evaluate_candidate(cand, samples, filesystem)
                if score is not None and score.conflicts == 0 and score.matched > 0:
                    eligible.append(score)
            if len(eligible) == 1 and _is_strong_unique_match(eligible[0], len(samples)):
                winner = eligible[0]
                resolved_by_root[plex_root] = ResolvedPathMapping(
                    server_name=server_name,
                    plex_root=plex_root,
                    mp_root=winner.mp_root,
                    source="auto",
                    library_names=list(root_libraries[plex_root]),
                    matched_samples=winner.matched,
                    total_samples=len(samples),
                )
                progressed = True
        return progressed

    _try_resolve_pending()

    # 第三步：基于已证实映射推导挂载前缀并做不动点迭代，每个新候选仍须经真实文件校验与唯一性检查。
    for _ in range(max(1, len(ordered_roots))):
        derived_prefixes: set[tuple[str, str]] = set()
        for mapping in resolved_by_root.values():
            pair = derive_mount_prefix_pair(mapping.plex_root, mapping.mp_root)
            if pair is not None:
                derived_prefixes.add(pair)
        if not derived_prefixes:
            break
        added_candidate = False
        for plex_root in ordered_roots:
            if plex_root in resolved_by_root:
                continue
            samples = samples_by_root.get(plex_root, [])
            if not samples:
                continue
            for plex_prefix, mp_prefix in sorted(derived_prefixes):
                if not is_same_or_subpath(plex_root, plex_prefix):
                    continue
                proposed = replace_prefix(plex_root, plex_prefix, mp_prefix)
                if proposed and proposed not in candidate_pool[plex_root]:
                    candidate_pool[plex_root].add(proposed)
                    added_candidate = True
        progressed = _try_resolve_pending()
        if not progressed and not added_candidate:
            break

    # 第四步：汇总最终已确定与待补充清单。
    resolved: list[ResolvedPathMapping] = []
    unresolved: list[UnresolvedPathMapping] = []
    for plex_root in ordered_roots:
        if plex_root in resolved_by_root:
            resolved.append(resolved_by_root[plex_root])
            continue
        samples = samples_by_root.get(plex_root, [])
        if not samples:
            reason = "no_media_files"
            candidates: list[str] = []
        else:
            eligible_scores: list[_CandidateScore] = []
            for cand in sorted(candidate_pool[plex_root]):
                score = _evaluate_candidate(cand, samples, filesystem)
                if score is not None and score.conflicts == 0 and score.matched > 0:
                    eligible_scores.append(score)
            candidates = [score.mp_root for score in eligible_scores]
            if len(eligible_scores) > 1:
                reason = "multiple_candidates"
            elif len(eligible_scores) == 1:
                reason = "insufficient_match"
            else:
                reason = "not_found_locally"
        unresolved.append(
            UnresolvedPathMapping(
                server_name=server_name,
                plex_root=plex_root,
                library_names=list(root_libraries[plex_root]),
                reason=reason,
                detail=_reason_detail(reason, candidates),
                candidates=candidates,
            )
        )

    return resolved, unresolved


@dataclass(frozen=True, slots=True)
class MatchedLibraryTarget:
    """
    某个 MoviePilot 路径命中的单个 Plex 媒体库及其对应路径边界。
    """

    server_name: str
    section_id: str
    section_type: str
    library_title: str
    is_multi_root: bool
    mp_root: str
    plex_root: str
    plex_path: str


def match_mp_path_to_libraries(
    mp_path: str,
    *,
    libraries_by_server: dict[str, list[PlexLibraryInfo]],
    resolved_mappings: list[ResolvedPathMapping],
) -> list[MatchedLibraryTarget]:
    """
    将 MoviePilot 侧路径按每个 Plex 媒体库的最长前缀匹配换算到对应 Plex 路径。

    仅匹配严格位于媒体库根目录之下的子路径（不把根目录自身当作影片目录）。
    """
    normalized_mp = normalize_posix_path(mp_path)
    if not normalized_mp:
        return []

    mappings_by_server_root: dict[tuple[str, str], ResolvedPathMapping] = {
        (item.server_name, normalize_posix_path(item.plex_root)): item
        for item in resolved_mappings
    }

    matches: list[MatchedLibraryTarget] = []
    for server_name, libraries in libraries_by_server.items():
        for library in libraries:
            best_len = -1
            best_match: Optional[MatchedLibraryTarget] = None
            for loc in library.locations:
                plex_root = normalize_posix_path(loc)
                mapping = mappings_by_server_root.get((server_name, plex_root))
                if mapping is None:
                    continue
                mp_root = normalize_posix_path(mapping.mp_root)
                if not is_subpath(normalized_mp, mp_root):
                    continue
                depth = len(path_parts(mp_root))
                if depth > best_len:
                    plex_path = replace_prefix(normalized_mp, mp_root, plex_root)
                    if not plex_path:
                        continue
                    best_len = depth
                    best_match = MatchedLibraryTarget(
                        server_name=server_name,
                        section_id=library.id,
                        section_type=library.type,
                        library_title=library.title,
                        is_multi_root=library.is_multi_root,
                        mp_root=mp_root,
                        plex_root=plex_root,
                        plex_path=plex_path,
                    )
            if best_match is not None:
                matches.append(best_match)
    return matches
