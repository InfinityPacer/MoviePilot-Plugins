"""
剧集整理完成后在剧根目录生成与维护 .plexmatch。

按 Plex 官方文档，.plexmatch 仅用于剧集库，电影不生成。
已有文件若由本插件写入或仅含一行 tmdbid，则在编号变化时更新；包含用户自定义内容时保持不动。
拒绝写入媒体库根目录、类型目录、分类目录及包含多个不同 TMDB 编号的混放目录；
只读或无写权限时仅提示一次（不可重试）。
"""

from __future__ import annotations

import errno
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any, Literal, Optional

from app.schemas.query import TransferHistoryFilter
from app.schemas.types import MediaSource, MediaType
from app.sdk.logging import logger
from app.sdk.queries import list_transfer_history

from .cleanup_executor import (
    AttentionStore,
    dir_tree_has_media,
    host_video_extensions,
    is_local_storage,
    parse_positive_int,
    query_transfer_history,
    split_title_year,
)
from .client import fold_name, is_relative_to, normalize_posix_path
from .delete_sync import _SEASON_DIR_RE, _parent
from .schemas import AttentionItem, PlexMatchBackfillSummary, PlexMatchStatus
from .transfer_refresh import ParsedTransferTarget

PLEXMATCH_FILENAME = ".plexmatch"
PLEXMATCH_MARKER = "# Managed by Cirvel"
_TMDB_LINE_RE = re.compile(r"^tmdbid\s*:\s*(\d+)$", re.IGNORECASE)
_TYPE_DIR_NAMES = frozenset({"电视剧", "剧集", "电影", "tv", "tv shows", "shows", "series", "movie", "movies"})

WriteOutcome = Literal[
    "written",
    "updated",
    "unchanged",
    "skipped_user_content",
    "skipped_missing_dir",
    "failed",
]


def render_plexmatch(tmdb_id: int) -> str:
    return f"{PLEXMATCH_MARKER}\ntmdbid: {int(tmdb_id)}\n"


def classify_plexmatch_content(
    content: str,
) -> tuple[Literal["managed", "single_tmdb", "user_content"], Optional[int]]:
    """仅当非空行为「本插件标记 + 一行 tmdbid」或「仅一行 tmdbid」时允许更新。"""
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    if not lines or len(lines) > 2:
        return "user_content", None
    if len(lines) == 1:
        match = _TMDB_LINE_RE.match(lines[0])
        return ("single_tmdb", int(match.group(1))) if (match and int(match.group(1)) > 0) else ("user_content", None)

    marker_count = 0
    found_id: Optional[int] = None
    for line in lines:
        if line == PLEXMATCH_MARKER:
            marker_count += 1
        elif (match := _TMDB_LINE_RE.match(line)) is not None and int(match.group(1)) > 0:
            found_id = int(match.group(1))
        else:
            return "user_content", None
    return ("managed", found_id) if (marker_count == 1 and found_id is not None) else ("user_content", None)


def resolve_show_root(
    target_path: str,
    *,
    is_dir_target: bool = False,
    configured_local_roots: Sequence[str] = (),
    category: Optional[str] = None,
) -> Optional[str]:
    """从整理目标路径推导剧集根目录，拒绝写入媒体库根目录、类型目录或二级分类目录。"""
    norm_target = normalize_posix_path(target_path)
    if not norm_target or norm_target == "/":
        return None
    parent_dir = norm_target if is_dir_target else _parent(norm_target)
    if not parent_dir or parent_dir == "/":
        return None

    candidate = parent_dir
    if _SEASON_DIR_RE.match(PurePosixPath(parent_dir).name):
        if (above := _parent(parent_dir)) and above != "/":
            candidate = above
    elif (above := _parent(parent_dir)) and above != "/" and _SEASON_DIR_RE.match(PurePosixPath(above).name):
        if (above2 := _parent(above)) and above2 != "/":
            candidate = above2

    if not candidate or candidate == "/":
        return None
    for raw_root in configured_local_roots:
        if (norm_root := normalize_posix_path(raw_root)) and is_relative_to(norm_root, candidate):
            return None
    leaf_folded = fold_name(PurePosixPath(candidate).name.strip())
    if leaf_folded in _TYPE_DIR_NAMES:
        return None
    if category:
        cat_parts = {fold_name(seg.strip()) for seg in str(category).replace("\\", "/").split("/") if seg.strip()}
        if leaf_folded in cat_parts:
            return None
    return candidate


class PlexMatchManager:
    """管理剧集 .plexmatch 生成、按整理记录补全与只读/权限一次性提示。"""

    def __init__(
        self,
        *,
        list_history_fn: Callable[..., Any] = list_transfer_history,
        save_log: Callable[[dict[str, Any]], None] = lambda _: None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._list_history_fn = list_history_fn
        self._attention = AttentionStore(save_log=save_log, log_label=".plexmatch 提示")
        self._clock = clock
        self._lock = threading.RLock()
        self._enabled = False
        self._reported_error_keys: set[str] = set()

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def configure(self, *, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled)

    def load_persisted(self, raw: Any) -> None:
        items = self._attention.load(raw)
        with self._lock:
            self._reported_error_keys = {a.item_id for a in items}

    def ignore_attention(self, item_id: str) -> bool:
        return self._attention.ignore(item_id)

    def get_status(self) -> PlexMatchStatus:
        return PlexMatchStatus(enabled=self.enabled, attention_items=self._attention.list_items())

    def _error_key(self, show_root: str, exc: OSError) -> str:
        if exc.errno == errno.EROFS:
            try:
                return f"plexmatch_ro:{os.stat(show_root).st_dev}"
            except OSError:
                return f"plexmatch_ro:{show_root}"
        return f"plexmatch_perm:{show_root}"

    def _report_write_error_once(self, show_root: str, exc: OSError) -> None:
        key = self._error_key(show_root, exc)
        with self._lock:
            if key in self._reported_error_keys:
                return
            self._reported_error_keys.add(key)
        reason = (
            "媒体库所在存储为只读，无法写入 .plexmatch，请检查挂载权限"
            if exc.errno == errno.EROFS
            else "没有目录写入权限，无法写入 .plexmatch，请检查目录读写权限"
        )
        clean_name, show_year = split_title_year(PurePosixPath(show_root).name)
        logger.warning(f"Cirvel 写入 .plexmatch 受限（{show_root}）：{exc}")
        self._attention.add(
            AttentionItem(
                item_id=key,
                title=f"{clean_name}（.plexmatch）",
                year=show_year,
                reason=reason,
                location=show_root,
                retryable=False,
                created_at=self._clock(),
            )
        )

    def _clear_write_error(self, show_root: str) -> None:
        with self._lock:
            if not self._reported_error_keys:
                return
        keys = [f"plexmatch_perm:{show_root}", f"plexmatch_ro:{show_root}"]
        try:
            keys.append(f"plexmatch_ro:{os.stat(show_root).st_dev}")
        except OSError:
            pass
        with self._lock:
            for key in keys:
                self._reported_error_keys.discard(key)
        self._attention.clear(*keys)

    def ensure_plexmatch(self, show_root: str, tmdb_id: int) -> WriteOutcome:
        """在指定本地剧集根目录写入或按规则更新 .plexmatch。"""
        norm_root = normalize_posix_path(show_root)
        if not norm_root or not os.path.isdir(norm_root):
            return "skipped_missing_dir"
        target_path = f"{norm_root.rstrip('/')}/{PLEXMATCH_FILENAME}"

        existed = False
        if os.path.lexists(target_path):
            if os.path.islink(target_path) or os.path.isdir(target_path):
                return "skipped_user_content"
            try:
                with open(target_path, "r", encoding="utf-8") as fh:
                    existing_text = fh.read()
            except UnicodeDecodeError:
                return "skipped_user_content"
            except OSError as exc:
                self._report_write_error_once(norm_root, exc)
                return "failed"

            kind, existing_id = classify_plexmatch_content(existing_text)
            if kind == "user_content":
                return "skipped_user_content"
            if existing_id == int(tmdb_id):
                self._clear_write_error(norm_root)
                return "unchanged"
            existed = True

        content = render_plexmatch(int(tmdb_id))
        tmp_path: Optional[str] = None
        try:
            fd, tmp_path = tempfile.mkstemp(prefix=".plexmatch.tmp.", dir=norm_root)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
            # mkstemp 默认 0600，跨容器以不同 UID 运行的 Plex 会读不到 .plexmatch。
            os.chmod(tmp_path, 0o644)
            os.replace(tmp_path, target_path)
            tmp_path = None
        except OSError as exc:
            if tmp_path is not None:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            self._report_write_error_once(norm_root, exc)
            return "failed"

        self._clear_write_error(norm_root)
        return "updated" if existed else "written"

    def handle_transfer_target(
        self, target: Optional[ParsedTransferTarget], *, configured_local_roots: Sequence[str] = ()
    ) -> Optional[WriteOutcome]:
        if not self.enabled or target is None or target.media_kind != "show" or target.tmdb_id is None:
            return None
        if not os.path.lexists(target.target_path):
            return None
        show_root = resolve_show_root(
            target.target_path,
            is_dir_target=target.is_dir,
            configured_local_roots=configured_local_roots,
            category=target.category,
        )
        return self.ensure_plexmatch(show_root, target.tmdb_id) if show_root else None

    def backfill_from_transfer_history(self, *, configured_local_roots: Sequence[str] = ()) -> PlexMatchBackfillSummary:
        """按成功整理记录一次性补全现存本地剧集目录的 .plexmatch；同一目录含多个编号时跳过。"""
        summary = PlexMatchBackfillSummary()
        seen_dests: set[str] = set()
        ids_by_root: dict[str, set[int]] = {}
        rows = query_transfer_history(
            self._list_history_fn,
            TransferHistoryFilter(
                status=True,
                media_types=(MediaType.TV,),
                media_sources=(MediaSource.TMDB,),
                require_media_identity=True,
            ),
        )
        for rec in rows:
            if rec.status is not True or not is_local_storage(rec.dest_storage) or rec.media_source != MediaSource.TMDB:
                continue
            tmdb_id = parse_positive_int(rec.media_id)
            dest = normalize_posix_path(str(rec.dest or ""))
            if tmdb_id is None or not dest:
                continue
            summary.scanned_records += 1
            # 同一目标文件按最新成功记录去重，避免重识别前的旧编号被误判为多剧混放。
            if dest in seen_dests:
                continue
            seen_dests.add(dest)
            dest_map = rec.dest_fileitem if isinstance(rec.dest_fileitem, Mapping) else {}
            is_dir = dest_map.get("type") == "dir" or str(rec.dest or "").strip().endswith("/")
            show_root = resolve_show_root(
                dest,
                is_dir_target=is_dir,
                configured_local_roots=configured_local_roots,
                category=rec.category,
            )
            if show_root:
                ids_by_root.setdefault(show_root, set()).add(tmdb_id)

        video_exts = host_video_extensions()
        for show_root, tmdb_ids in ids_by_root.items():
            summary.checked_dirs += 1
            if len(tmdb_ids) > 1 or not os.path.isdir(show_root) or not dir_tree_has_media(show_root, video_exts, on_error=False):
                summary.skipped_missing_dir += 1
                continue
            outcome = self.ensure_plexmatch(show_root, next(iter(tmdb_ids)))
            setattr(summary, outcome, getattr(summary, outcome) + 1)
        return summary
