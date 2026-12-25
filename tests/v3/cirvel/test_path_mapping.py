"""
MoviePilot 与 Plex 目录前缀自动推导、歧义保护与双向匹配单测。
"""

from __future__ import annotations

from pathlib import Path

from app.plugins.cirvel.client import PlexFileSample
from app.plugins.cirvel.path_mapping import (
    derive_mount_prefix_pair,
    infer_server_path_mappings,
    match_mp_path_to_libraries,
    parse_manual_mappings,
)
from app.plugins.cirvel.schemas import PlexLibraryInfo


def _touch(path: Path, size: int = 100) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def test_different_prefix_auto_derives_all_roots_from_configured_dirs(tmp_path: Path) -> None:
    mp_root = tmp_path / "mp-data" / "media"
    _touch(mp_root / "local/movies/Spirited Away (2001)/Spirited Away (2001).mp4", 1024)
    _touch(mp_root / "local/tv/Planet Earth (2006)/Season 1/Planet Earth - S01E01.mp4", 2048)
    _touch(mp_root / "hybrid/movies-local/Interstellar (2014)/Interstellar (2014).mp4", 4096)
    _touch(mp_root / "hybrid/movies-strm/Interstellar (2014)/Interstellar (2014).strm", 42)
    _touch(mp_root / "hybrid/tv-local/Band of Brothers (2001)/Season 1/E01.mp4", 3072)
    _touch(mp_root / "hybrid/tv-strm/Band of Brothers (2001)/Season 1/E01.strm", 48)

    libraries = [
        PlexLibraryInfo(id="1", title="Local Movies", type="movie", locations=["/plex-media/local/movies"], is_multi_root=False),
        PlexLibraryInfo(id="2", title="Local TV", type="show", locations=["/plex-media/local/tv"], is_multi_root=False),
        PlexLibraryInfo(
            id="5",
            title="Hybrid Movies",
            type="movie",
            locations=["/plex-media/hybrid/movies-local", "/plex-media/hybrid/movies-strm"],
            is_multi_root=True,
        ),
        PlexLibraryInfo(
            id="6",
            title="Hybrid TV",
            type="show",
            locations=["/plex-media/hybrid/tv-local", "/plex-media/hybrid/tv-strm"],
            is_multi_root=True,
        ),
    ]
    samples_by_root = {
        "/plex-media/local/movies": [
            PlexFileSample("/plex-media/local/movies/Spirited Away (2001)/Spirited Away (2001).mp4", "Spirited Away (2001)/Spirited Away (2001).mp4", 1024, False)
        ],
        "/plex-media/local/tv": [
            PlexFileSample("/plex-media/local/tv/Planet Earth (2006)/Season 1/Planet Earth - S01E01.mp4", "Planet Earth (2006)/Season 1/Planet Earth - S01E01.mp4", 2048, False)
        ],
        "/plex-media/hybrid/movies-local": [
            PlexFileSample("/plex-media/hybrid/movies-local/Interstellar (2014)/Interstellar (2014).mp4", "Interstellar (2014)/Interstellar (2014).mp4", 4096, False)
        ],
        # STRM 在 Cirvel 下 size 为远端视频字节数，不等于本地 .strm 文件大小，仍须按存在性通过核对。
        "/plex-media/hybrid/movies-strm": [
            PlexFileSample("/plex-media/hybrid/movies-strm/Interstellar (2014)/Interstellar (2014).strm", "Interstellar (2014)/Interstellar (2014).strm", 8_000_000_000, True)
        ],
        "/plex-media/hybrid/tv-local": [
            PlexFileSample("/plex-media/hybrid/tv-local/Band of Brothers (2001)/Season 1/E01.mp4", "Band of Brothers (2001)/Season 1/E01.mp4", 3072, False)
        ],
        "/plex-media/hybrid/tv-strm": [
            PlexFileSample("/plex-media/hybrid/tv-strm/Band of Brothers (2001)/Season 1/E01.strm", "Band of Brothers (2001)/Season 1/E01.strm", 2_000_000_000, True)
        ],
    }

    resolved, unresolved = infer_server_path_mappings(
        server_name="LabPlex",
        libraries=libraries,
        samples_by_root=samples_by_root,
        configured_local_roots=[str(mp_root / "local/movies"), str(mp_root / "local/tv")],
        history_local_dests=[],
        manual_mappings=[],
    )
    assert unresolved == []
    by_plex = {item.plex_root: item.mp_root for item in resolved}
    assert by_plex == {
        "/plex-media/local/movies": str(mp_root / "local/movies"),
        "/plex-media/local/tv": str(mp_root / "local/tv"),
        "/plex-media/hybrid/movies-local": str(mp_root / "hybrid/movies-local"),
        "/plex-media/hybrid/movies-strm": str(mp_root / "hybrid/movies-strm"),
        "/plex-media/hybrid/tv-local": str(mp_root / "hybrid/tv-local"),
        "/plex-media/hybrid/tv-strm": str(mp_root / "hybrid/tv-strm"),
    }


def test_same_name_dirs_with_duplicate_files_never_guess(tmp_path: Path) -> None:
    disk1 = tmp_path / "disk1" / "movies"
    disk2 = tmp_path / "disk2" / "movies"
    _touch(disk1 / "Film (2020)/Film (2020).mp4", 512)
    _touch(disk2 / "Film (2020)/Film (2020).mp4", 512)

    libraries = [
        PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/plex/movies"], is_multi_root=False),
    ]
    samples = {
        "/plex/movies": [
            PlexFileSample("/plex/movies/Film (2020)/Film (2020).mp4", "Film (2020)/Film (2020).mp4", 512, False)
        ]
    }

    resolved, unresolved = infer_server_path_mappings(
        server_name="Plex",
        libraries=libraries,
        samples_by_root=samples,
        configured_local_roots=[str(disk1), str(disk2)],
        history_local_dests=[],
        manual_mappings=[],
    )
    assert resolved == []
    assert len(unresolved) == 1
    assert unresolved[0].reason == "multiple_candidates"
    assert set(unresolved[0].candidates) == {str(disk1), str(disk2)}


def test_same_name_dirs_distinguished_by_real_content_or_size(tmp_path: Path) -> None:
    disk1 = tmp_path / "disk1" / "movies"
    disk2 = tmp_path / "disk2" / "movies"
    _touch(disk1 / "Film (2020)/Film (2020).mp4", 512)
    # 同名文件但字节大小不同（硬冲突），不得混淆。
    _touch(disk2 / "Film (2020)/Film (2020).mp4", 999)

    libraries = [
        PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/plex/movies"], is_multi_root=False),
    ]
    samples = {
        "/plex/movies": [
            PlexFileSample("/plex/movies/Film (2020)/Film (2020).mp4", "Film (2020)/Film (2020).mp4", 512, False)
        ]
    }
    resolved, unresolved = infer_server_path_mappings(
        server_name="Plex",
        libraries=libraries,
        samples_by_root=samples,
        configured_local_roots=[str(disk1), str(disk2)],
        history_local_dests=[],
        manual_mappings=[],
    )
    assert unresolved == []
    assert len(resolved) == 1
    assert resolved[0].mp_root == str(disk1)


def test_nested_directories_resolve_exact_depth_and_reject_nested_ambiguity(tmp_path: Path) -> None:
    mp_media = tmp_path / "mp" / "media"
    _touch(mp_media / "movies/Avatar (2009)/Avatar (2009).mp4", 1000)
    _touch(mp_media / "tv/Dark (2017)/Season 1/E01.mp4", 2000)

    libraries = [
        PlexLibraryInfo(id="1", title="All Media", type="movie", locations=["/plex/media"], is_multi_root=False),
        PlexLibraryInfo(id="2", title="Movies Only", type="movie", locations=["/plex/media/movies"], is_multi_root=False),
    ]
    samples = {
        "/plex/media": [
            PlexFileSample("/plex/media/movies/Avatar (2009)/Avatar (2009).mp4", "movies/Avatar (2009)/Avatar (2009).mp4", 1000, False),
        ],
        "/plex/media/movies": [
            PlexFileSample("/plex/media/movies/Avatar (2009)/Avatar (2009).mp4", "Avatar (2009)/Avatar (2009).mp4", 1000, False),
        ],
    }

    resolved, unresolved = infer_server_path_mappings(
        server_name="Plex",
        libraries=libraries,
        samples_by_root=samples,
        configured_local_roots=[str(mp_media)],
        history_local_dests=[],
        manual_mappings=[],
    )
    assert unresolved == []
    by_plex = {item.plex_root: item.mp_root for item in resolved}
    assert by_plex["/plex/media"] == str(mp_media)
    assert by_plex["/plex/media/movies"] == str(mp_media / "movies")

    # 若嵌套子目录也出现同名相对路径副本（movies/Avatar...），两个候选都一致，绝不猜。
    _touch(mp_media / "movies/movies/Avatar (2009)/Avatar (2009).mp4", 1000)
    resolved2, unresolved2 = infer_server_path_mappings(
        server_name="Plex",
        libraries=libraries,
        samples_by_root=samples,
        configured_local_roots=[str(mp_media)],
        history_local_dests=[],
        manual_mappings=[],
    )
    assert any(u.plex_root == "/plex/media" and u.reason == "multiple_candidates" for u in unresolved2)
    assert any(u.plex_root == "/plex/media/movies" and u.reason == "multiple_candidates" for u in unresolved2)
    assert resolved2 == []


def test_empty_plex_root_is_never_guessed_unless_manual_mapping_provided(tmp_path: Path) -> None:
    empty_local = tmp_path / "mp" / "movies"
    empty_local.mkdir(parents=True)
    libraries = [
        PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/plex/movies"], is_multi_root=False),
    ]
    resolved, unresolved = infer_server_path_mappings(
        server_name="Plex",
        libraries=libraries,
        samples_by_root={"/plex/movies": []},
        configured_local_roots=[str(empty_local)],
        history_local_dests=[],
        manual_mappings=[],
    )
    assert resolved == []
    assert len(unresolved) == 1
    assert unresolved[0].reason == "no_media_files"

    manual = parse_manual_mappings(f"Plex | /plex/movies => {empty_local}")
    resolved2, unresolved2 = infer_server_path_mappings(
        server_name="Plex",
        libraries=libraries,
        samples_by_root={"/plex/movies": []},
        configured_local_roots=[],
        history_local_dests=[],
        manual_mappings=manual,
    )
    assert unresolved2 == []
    assert len(resolved2) == 1
    assert resolved2[0].source == "manual"
    assert resolved2[0].mp_root == str(empty_local)


def test_history_only_and_same_path_and_longest_prefix_matching(tmp_path: Path) -> None:
    same_dir = tmp_path / "same" / "movies"
    _touch(same_dir / "Dune (2021)/Dune (2021).mp4", 777)

    libraries = [
        PlexLibraryInfo(id="1", title="Same", type="movie", locations=[str(same_dir)], is_multi_root=False),
    ]
    resolved, unresolved = infer_server_path_mappings(
        server_name="LocalPlex",
        libraries=libraries,
        samples_by_root={
            str(same_dir): [
                PlexFileSample(f"{same_dir}/Dune (2021)/Dune (2021).mp4", "Dune (2021)/Dune (2021).mp4", 777, False)
            ]
        },
        configured_local_roots=[],
        history_local_dests=[],
        manual_mappings=[],
    )
    assert unresolved == []
    assert resolved[0].mp_root == str(same_dir)

    assert derive_mount_prefix_pair("/plex-media/local/movies", "/mp-data/media/local/movies") == (
        "/plex-media",
        "/mp-data/media",
    )
    assert derive_mount_prefix_pair("/same/movies", "/same/movies") is None

    # 根目录自身不会被当作影片目录匹配，子目录按最长前缀命中。
    matches_root = match_mp_path_to_libraries(
        str(same_dir),
        libraries_by_server={"LocalPlex": libraries},
        resolved_mappings=resolved,
    )
    assert matches_root == []
    matches_child = match_mp_path_to_libraries(
        f"{same_dir}/Dune (2021)",
        libraries_by_server={"LocalPlex": libraries},
        resolved_mappings=resolved,
    )
    assert len(matches_child) == 1
    assert matches_child[0].plex_path == f"{same_dir}/Dune (2021)"


def test_unique_candidate_resolves_even_when_deleted_season_leaves_stale_plex_samples(tmp_path: Path) -> None:
    mp_tv = tmp_path / "mp" / "tv"
    _touch(mp_tv / "Band of Brothers (2001)/Season 1/E01.mp4", 300)
    _touch(mp_tv / "Band of Brothers (2001)/Season 1/E02.mp4", 301)

    libraries = [
        PlexLibraryInfo(id="6", title="Hybrid TV", type="show", locations=["/plex/tv"], is_multi_root=True),
    ]
    # 模拟 8 条刚删掉尚未扫清的旧剧集样本 + 2 条仍在盘的真实样本（0 冲突、唯一候选）。
    samples = {
        "/plex/tv": [
            PlexFileSample(f"/plex/tv/DeletedShow/Season 1/E{i:02d}.mp4", f"DeletedShow/Season 1/E{i:02d}.mp4", 500, False)
            for i in range(1, 9)
        ]
        + [
            PlexFileSample("/plex/tv/Band of Brothers (2001)/Season 1/E01.mp4", "Band of Brothers (2001)/Season 1/E01.mp4", 300, False),
            PlexFileSample("/plex/tv/Band of Brothers (2001)/Season 1/E02.mp4", "Band of Brothers (2001)/Season 1/E02.mp4", 301, False),
        ]
    }
    resolved, unresolved = infer_server_path_mappings(
        server_name="LabPlex",
        libraries=libraries,
        samples_by_root=samples,
        configured_local_roots=[str(mp_tv)],
        history_local_dests=[],
        manual_mappings=[],
    )
    assert unresolved == []
    assert len(resolved) == 1
    assert resolved[0].mp_root == str(mp_tv)
    assert resolved[0].matched_samples == 2
    assert resolved[0].total_samples == 10
