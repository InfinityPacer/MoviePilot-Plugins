"""
薄 Plex 接口单测、v1-strm-check.json / v1-strm-duplicates.json 跨仓契约校验与架构红线 AST 守门。
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.plugins.cirvel.plex_api import (
    PlexClientError,
    PlexServerEndpoint,
    guids_compatible,
    guids_share_external_id,
    normalize_plex_rating_key,
)
from app.plugins.cirvel.schemas import PlexLibraryInfo, PlexServerStatus
from app.schemas.system import MediaServerConf, ServiceInfo
from tests.v3.cirvel._helpers import make_test_plex_api

PLUGIN_DIR = Path(__file__).resolve().parents[3] / "plugins.v3" / "cirvel"
FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "v1-strm-check.json"
DUP_FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "v1-strm-duplicates.json"
DUP_NATIVE_FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "plex-duplicate-native.json"


def test_plex_api_forbids_unbounded_library_pagination() -> None:
    """守门：禁止任何 /library/all 分页循环与无条件整库分页，仅允许 fetch_strm_duplicates 访问 /cirvel/api/v1/strm/duplicates。"""
    src = (PLUGIN_DIR / "plex_api.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    method_names = {n.name for n in funcs}
    forbidden = {
        "fetch_section_active_parts",
        "iter_section_media_items",
        "_iter_section_active_pages",
        "fetch_section_shows",
        "collect_section_strm_dirs",
        "fetch_duplicate_items",
    }
    assert not (method_names & forbidden), f"发现禁止的整库或旧版分页接口：{method_names & forbidden}"
    while_owners = [fn.name for fn in funcs if any(isinstance(sub, ast.While) for sub in ast.walk(fn))]
    assert while_owners == ["fetch_strm_duplicates", "fetch_show_episodes"], (
        f"只允许 fetch_strm_duplicates 与 fetch_show_episodes 存在有界分页循环：{while_owners}"
    )
    dup_fn = next(fn for fn in funcs if fn.name == "fetch_strm_duplicates")
    dup_src = ast.get_source_segment(src, dup_fn) or ""
    assert '"/cirvel/api/v1/strm/duplicates"' in dup_src
    assert "after_id" in dup_src and "next_after_id" in dup_src
    assert '"/library/all"' not in dup_src and '"/library/sections/' not in dup_src
    ep_fn = next(fn for fn in funcs if fn.name == "fetch_show_episodes")
    ep_src = ast.get_source_segment(src, ep_fn) or ""
    assert '"show.id"' in ep_src and "max_pages" in ep_src
    library_all_owners = {
        fn.name for fn in funcs if '"/library/all"' in (ast.get_source_segment(src, fn) or "")
    }
    assert library_all_owners <= {"fetch_items_by_keys", "fetch_shows_by_keys"}, (
        f"禁止除编号批读外的任何 /library/all 访问：{library_all_owners}"
    )
    for bad in ("file%3D=", "/folder", "refresh_library_by_items", '"duplicate": 1', "duplicate=1"):
        assert bad not in src, f"plex_api.py 出现禁用 Plex 路径/调用：{bad}"


def test_plugin_wide_architecture_red_lines() -> None:
    """全插件后端守门：禁调三处宿主禁区、零 time.sleep 原地等、零私有常驻大循环、零 /proc/mounts fuse 误杀。"""
    forbidden_calls = ("refresh_library_by_items", "delete_media_file", "list_transfer_history")
    for py_file in sorted(PLUGIN_DIR.glob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=py_file.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in forbidden_calls:
                pytest.fail(f"{py_file.name}:{node.lineno} 禁止调用宿主接口 {node.attr}")
            if isinstance(node, ast.ImportFrom) and node.module == "app.sdk.queries":
                imported = {a.name for a in node.names}
                assert "list_transfer_history" not in imported, f"{py_file.name} 禁止导入 list_transfer_history"
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "sleep":
                pytest.fail(f"{py_file.name}:{node.lineno} 禁止原地 sleep")
        assert "_worker_thread" not in text and "_background_loop" not in text
        assert "/proc/mounts" not in text


def test_discover_servers_reuses_mediaserver_helper_without_extra_http() -> None:
    """宿主 MediaServerHelper 已连接时直接复用 machineIdentifier 与媒体库，不发多余 HTTP。"""
    def handler(method: str, host: str, path: str, query: dict, body: Any):
        raise AssertionError(f"已连接服务不应再发 HTTP：{method} {path}")

    fake_sec = SimpleNamespace(key="1", title="电影", type="movie", locations=["/media/movies", "/media/strm"])
    fake_inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier="mid-host-1"), _libraries=[fake_sec])
    conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK1"})
    svc = ServiceInfo(name="MainPlex", type="plex", instance=fake_inst, config=conf)
    helper = SimpleNamespace(
        get_configs=lambda: {"MainPlex": conf},
        get_services=lambda type_filter=None: {"MainPlex": svc},
    )
    api, adapter = make_test_plex_api(handler, ms_helper_factory=lambda: helper)
    ok, statuses, endpoints = api.discover_servers(force_http=False)
    assert ok is True
    assert len(statuses) == 1
    assert statuses[0].server_id == "mid-host-1"
    assert statuses[0].libraries[0].is_multi_root is True
    assert endpoints["MainPlex"].token == "TOK1"
    assert api.read_config_signature() == (("MainPlex", "http://plex:32400", "TOK1"),)
    assert adapter.calls == []


def test_find_work_items_filters_deleted_vlib_and_checks_guids() -> None:
    """find_work_items 点查过滤 deletedAt、/cirvel/vlib/ 与冲突外部编号。"""
    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        assert headers["X-Plex-Token"] == "TOK"
        if path == "/library/sections/1/all" and query.get("guid") == "tmdb://157336":
            return 200, {"MediaContainer": {"totalSize": 3, "Metadata": [
                {
                    "ratingKey": "700", "title": "Interstellar", "year": 2014,
                    "Guid": [{"id": "tmdb://157336"}],
                    "Media": [
                        {"id": 10, "Part": [{"id": 123, "file": "/media/movies/Interstellar (2014)/Interstellar.mkv", "size": 5000}]},
                        {"id": 11, "Part": [{"id": 456, "file": "/media/strm/Interstellar (2014)/Interstellar.strm", "size": 5000}]},
                        {"id": 12, "deletedAt": 1700000000, "Part": [{"id": 789, "file": "/media/movies/deleted.mkv", "size": 5000}]},
                        {"id": 13, "Part": [{"id": 790, "file": "/cirvel/vlib/movies/borrowed.mkv", "size": 5000}]},
                    ],
                },
                {
                    "ratingKey": "701", "title": "Interstellar", "year": 2014,
                    "Guid": [{"id": "tmdb://999999"}],
                    "Media": [{"id": 14, "Part": [{"id": 791, "file": "/media/movies/wrong.mkv", "size": 5000}]}],
                },
            ]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    fake_oper = SimpleNamespace(exists=lambda **kw: None)
    api, adapter = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: fake_oper)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/media/movies"])])
    items = api.find_work_items(
        ep, srv, media_type="movie", title="Interstellar", year=2014,
        media_source="themoviedb", media_id="157336", filename_stem="Interstellar.2014.4K",
    )
    assert len(items) == 1
    assert items[0].rating_key == "700"
    assert [p.part_id for p in items[0].parts] == [123, 456]
    # I/O 优化 ③：单库内 guid= 命中后不再回退发 title= / filename_stem=
    assert len(adapter.calls) == 1 and adapter.calls[0]["query"].get("guid") == "tmdb://157336"


def test_find_work_items_falls_back_to_title_only_when_guid_misses() -> None:
    """guid= 在单库内未命中时才回退查 title=，命中后不继续查 filename_stem=。"""
    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/1/all" and query.get("title") == "FallbackTitle":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "705", "title": "FallbackTitle", "year": 2020,
                "Media": [{"id": 15, "Part": [{"id": 795, "file": "/media/movies/FallbackTitle.mkv", "size": 5000}]}],
            }]}}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, adapter = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    srv = PlexServerStatus(name="MainPlex", host="http://plex:32400", server_id="s1", libraries=[PlexLibraryInfo(id="1", title="Movies", type="movie", locations=["/media/movies"])])
    items = api.find_work_items(
        ep, srv, media_type="movie", title="FallbackTitle", year=2020,
        media_source="themoviedb", media_id="55555", filename_stem="Fallback.2020.Remux",
    )
    assert [it.rating_key for it in items] == ["705"]
    assert [c["query"].get("guid") or c["query"].get("title") for c in adapter.calls] == [
        "tmdb://55555",
        "FallbackTitle",
    ]


def test_sample_strm_single_page_only_and_delete_skip_hook_header() -> None:
    """网盘对应抽样只请求 Start=0, Size=200 一页；删版本必带 X-Cirvel-Skip-Hook: 1。"""
    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if method == "DELETE":
            assert headers.get("X-Cirvel-Skip-Hook") == "1"
            assert headers.get("X-Plex-Token") == "TOK"
            return 204, ""
        assert query.get("X-Plex-Container-Start") == "0"
        assert query.get("X-Plex-Container-Size") == "200"
        return 200, {"MediaContainer": {"totalSize": 9999, "Metadata": [
            {"ratingKey": "1", "title": "A", "Media": [{"id": 1, "Part": [{"id": 1, "file": "/strm/movies/A/a.strm"}]}]},
        ]}}

    api, adapter = make_test_plex_api(handler, include_headers=True)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    paths = api.sample_section_strm_paths(ep, "1", "movie", prefix="/strm/movies", limit=5)
    assert paths == ["/strm/movies/A/a.strm"]
    assert len(adapter.calls) == 1
    assert api.delete_media_version(ep, "1", 1) == "deleted"


def test_sample_section_strm_subdirs_excludes_work_and_aux_leaf_dirs() -> None:
    """子目录候选保留多作品分类目录与单作品上层分类目录，排除单片/单剧目录及季、光盘与花絮目录。"""
    movie_meta = [
        {
            "ratingKey": "101",
            "title": "93国际列车大劫案：莫斯科行动",
            "year": 2023,
            "Media": [
                {
                    "id": 1,
                    "Part": [
                        {
                            "id": 1,
                            "file": "/Volumes/data/mp/media/电影/华语电影/93国际列车大劫案.2023/93国际列车.strm",
                        }
                    ],
                }
            ],
        },
        {
            "ratingKey": "102",
            "title": "9413",
            "year": 1998,
            "Media": [
                {
                    "id": 2,
                    "Part": [{"id": 2, "file": "/Volumes/data/mp/media/电影/华语电影/9413.1998.1080p/9413.strm"}],
                }
            ],
        },
        {
            "ratingKey": "103",
            "title": "A计划",
            "year": 1983,
            "Media": [
                {
                    "id": 3,
                    "Part": [{"id": 3, "file": "/Volumes/data/mp/media/电影/华语电影/A计划.1983/A计划.1080p.strm"}],
                },
                {
                    "id": 4,
                    "Part": [{"id": 4, "file": "/Volumes/data/mp/media/电影/华语电影/A计划.1983/A计划.4K.strm"}],
                },
            ],
        },
        {
            "ratingKey": "104",
            "title": "A计划续集",
            "year": 1987,
            "Media": [
                {
                    "id": 5,
                    "Part": [
                        {
                            "id": 5,
                            "file": "/Volumes/data/mp/media/电影/华语电影/A计划续集 (1987)/BDMV/STREAM/00001.strm",
                        }
                    ],
                }
            ],
        },
        {
            "ratingKey": "105",
            "title": "千与千寻",
            "year": 2001,
            "Media": [
                {
                    "id": 6,
                    "Part": [
                        {"id": 6, "file": "/Volumes/data/mp/media/电影/动画电影/千与千寻 (2001)/千与千寻.strm"}
                    ],
                }
            ],
        },
        {
            "ratingKey": "106",
            "title": "短片甲",
            "year": 2022,
            "Media": [
                {"id": 7, "Part": [{"id": 7, "file": "/Volumes/data/mp/media/电影/平铺短片/短片甲.strm"}]}
            ],
        },
        {
            "ratingKey": "107",
            "title": "短片乙",
            "year": 2024,
            "Media": [
                {"id": 8, "Part": [{"id": 8, "file": "/Volumes/data/mp/media/电影/平铺短片/短片乙.strm"}]}
            ],
        },
    ]
    tv_meta = [
        {
            "ratingKey": "201",
            "grandparentRatingKey": "200",
            "grandparentTitle": "漫长的季节",
            "title": "第 1 集",
            "parentIndex": 1,
            "index": 1,
            "Media": [
                {
                    "id": 21,
                    "Part": [
                        {
                            "id": 21,
                            "file": "/Volumes/data/mp/media/电视剧/国产剧/漫长的季节 (2023)/Season 01/S01E01.strm",
                        }
                    ],
                }
            ],
        },
        {
            "ratingKey": "202",
            "grandparentRatingKey": "200",
            "grandparentTitle": "漫长的季节",
            "title": "第 2 集",
            "parentIndex": 1,
            "index": 2,
            "Media": [
                {
                    "id": 22,
                    "Part": [
                        {
                            "id": 22,
                            "file": "/Volumes/data/mp/media/电视剧/国产剧/漫长的季节 (2023)/Season 01/S01E02.strm",
                        }
                    ],
                }
            ],
        },
        {
            "ratingKey": "205",
            "grandparentRatingKey": "204",
            "grandparentTitle": "繁花",
            "title": "第 1 集",
            "parentIndex": 1,
            "index": 1,
            "Media": [
                {
                    "id": 25,
                    "Part": [{"id": 25, "file": "/Volumes/data/mp/media/电视剧/国产剧/繁花 (2023)/S01E01.strm"}],
                }
            ],
        },
        {
            "ratingKey": "301",
            "grandparentRatingKey": "300",
            "grandparentTitle": "葬送的芙莉莲",
            "title": "第 1 集",
            "parentIndex": 1,
            "index": 1,
            "Media": [
                {
                    "id": 31,
                    "Part": [
                        {
                            "id": 31,
                            "file": "/Volumes/data/mp/media/电视剧/动漫/葬送的芙莉莲 (2023)/Season 01/S01E01.strm",
                        }
                    ],
                }
            ],
        },
    ]

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/1/all":
            return 200, {"MediaContainer": {"totalSize": len(movie_meta), "Metadata": movie_meta}}
        if path == "/library/sections/2/all":
            return 200, {"MediaContainer": {"totalSize": len(tv_meta), "Metadata": tv_meta}}
        raise AssertionError(f"意外请求：{method} {path}")

    api, _ = make_test_plex_api(handler, include_headers=True)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")

    # 电影总目录下可继续选到分类子目录（含仅 1 部电影的分类与平铺多片分类）
    assert api.sample_section_strm_subdirs(ep, "1", "movie", parent="/Volumes/data/mp/media/电影") == [
        "/Volumes/data/mp/media/电影/动画电影",
        "/Volumes/data/mp/media/电影/华语电影",
        "/Volumes/data/mp/media/电影/平铺短片",
    ]
    # 进入分类目录后不再把单片目录或 BDMV 子目录列为候选
    assert api.sample_section_strm_subdirs(ep, "1", "movie", parent="/Volumes/data/mp/media/电影/华语电影") == []
    assert api.sample_section_strm_subdirs(ep, "1", "movie", parent="/Volumes/data/mp/media/电影/动画电影") == []
    assert api.sample_section_strm_subdirs(ep, "1", "movie", parent="/Volumes/data/mp/media/电影/平铺短片") == []

    # 剧集总目录下可继续选到分类目录，进入分类或单剧目录后不再列出单剧目录或 Season 01
    assert api.sample_section_strm_subdirs(ep, "2", "show", parent="/Volumes/data/mp/media/电视剧") == [
        "/Volumes/data/mp/media/电视剧/动漫",
        "/Volumes/data/mp/media/电视剧/国产剧",
    ]
    assert api.sample_section_strm_subdirs(ep, "2", "show", parent="/Volumes/data/mp/media/电视剧/国产剧") == []
    assert api.sample_section_strm_subdirs(ep, "2", "show", parent="/Volumes/data/mp/media/电视剧/动漫") == []
    assert (
        api.sample_section_strm_subdirs(
            ep, "2", "show", parent="/Volumes/data/mp/media/电视剧/国产剧/漫长的季节 (2023)"
        )
        == []
    )


def test_v1_strm_check_contract_fixture() -> None:
    """对照 W2-A 同源契约样例 tests/v3/cirvel/fixtures/v1-strm-check.json 逐项校验 check_strm。"""
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    ep_spec = fixture["endpoint"]
    assert ep_spec["method"] == "POST"
    assert ep_spec["path"] == "/cirvel/api/v1/strm/check"
    assert ep_spec["auth"]["header"] == "X-Plex-Token"
    assert ep_spec["auth"]["non_admin_status"] == 401
    assert ep_spec["auth"]["non_admin_error"] == "admin_required"
    assert fixture["triggers"] == ["scheduled", "manual"]

    ep = PlexServerEndpoint("MainPlex", "http://cirvel:32400", "ADMIN_TOK")

    # 客户端本地拦截无效 part_id（<=0 或相同）
    bad_api, bad_adapter = make_test_plex_api(lambda *a: (500, {}), include_headers=True)
    for bad_req in fixture["requests"]["invalid"]:
        spid = int(bad_req.get("strm_part_id") or 0)
        lpid = int(bad_req.get("local_part_id") or 0)
        if spid <= 0 or lpid <= 0 or spid == lpid:
            assert bad_api.check_strm(ep, strm_part_id=spid, local_part_id=lpid).status == "error"
    assert bad_adapter.calls == []

    # 200 四类响应：usable / unavailable / unsafe / unknown
    resps = fixture["responses"]
    req_sched = fixture["requests"]["explicit_scheduled"]

    def _call_with(status_code: int, resp_body: dict[str, Any], resp_headers: dict[str, str] | None = None, *, trigger: str = "scheduled"):
        def _handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
            assert method == ep_spec["method"] and path == ep_spec["path"]
            assert headers[ep_spec["auth"]["header"]] == "ADMIN_TOK"
            assert body == {"strm_part_id": req_sched["strm_part_id"], "local_part_id": req_sched["local_part_id"], "trigger": trigger}
            return status_code, resp_body, (resp_headers or {})

        api, _ = make_test_plex_api(_handler, include_headers=True)
        return api.check_strm(
            ep,
            strm_part_id=req_sched["strm_part_id"],
            local_part_id=req_sched["local_part_id"],
            trigger=trigger,  # type: ignore[arg-type]
        )

    r_usable = _call_with(200, resps["usable"])
    assert r_usable.status == "usable" and r_usable.size == resps["usable"]["size"]

    for kind in ("unavailable", "unsafe", "unknown"):
        sample = resps[kind]["sample"]
        r_sample = _call_with(200, sample)
        assert r_sample.status == kind and r_sample.reason == sample["reason"]
        for reason in resps[kind]["reasons"]:
            r_reason = _call_with(200, {"status": kind, "reason": reason})
            assert r_reason.status == kind and r_reason.reason == reason

    # 401 admin_required：即使反代返回简短 message，仍固定输出含 MoviePilot 管理员令牌指引的文案
    assert "admin_required" in fixture["errors"]["401"]
    r_401 = _call_with(401, {"error": "admin_required", "message": "需要 Plex 服务器管理员权限"})
    assert r_401.status == "admin_required"
    assert "MoviePilot" in r_401.message and "管理员令牌" in r_401.message

    # 403 unclaimed / secure_required：返回明确可操作状态
    for code_403 in fixture["errors"]["403"]:
        r_403 = _call_with(403, {"error": code_403, "message": code_403})
        assert r_403.status == code_403 and r_403.http_status == 403 and r_403.message

    # 429 四类限流码与 Retry-After
    assert fixture["errors"]["429"]["retry_after_header"] is True
    for idx, code_429 in enumerate(fixture["errors"]["429"]["codes"], start=1):
        ra_val = 15 * idx
        r_429 = _call_with(429, {"error": code_429, "message": code_429}, {"Retry-After": str(ra_val)})
        assert r_429.status == code_429 and r_429.retry_after == ra_val

    # 404 part_not_found vs 旧版 Cirvel vs 原生 Plex
    assert "part_not_found" in fixture["errors"]["404"]
    r_pnf = _call_with(404, {"error": "part_not_found"})
    assert r_pnf.status == "error" and r_pnf.reason == "part_not_found"

    # 503 / 504
    for code_503 in fixture["errors"]["503"]:
        assert _call_with(503, {"error": code_503}).status == "error"
    for code_504 in fixture["errors"]["504"]:
        assert _call_with(504, {"error": code_504}).status == "error"

    def _old_cirvel(method, host, path, headers, query, body):
        if path == "/cirvel/health":
            return 200, {"ok": True}
        return 404, {"error": "not_found"}

    api_old, _ = make_test_plex_api(_old_cirvel, include_headers=True)
    res_old = api_old.check_strm(ep, strm_part_id=456, local_part_id=123, trigger="manual")
    assert res_old.status == "unsupported_server" and res_old.reason == "cirvel_outdated"

    api_native, _ = make_test_plex_api(lambda *a: (404, {}), include_headers=True)
    res_native = api_native.check_strm(ep, strm_part_id=456, local_part_id=123, trigger="manual")
    assert res_native.status == "unsupported_server" and res_native.reason == "native_plex"


def test_v1_strm_duplicates_contract_fixture_pagination_and_errors() -> None:
    """对照跨仓契约样例 v1-strm-duplicates.json 校验游标分页、空页续翻、非递增保护与 401/403/404/503/504 错误。"""
    fixture = json.loads(DUP_FIXTURE_PATH.read_text(encoding="utf-8"))
    assert fixture["schema"] == 1
    ep_spec = fixture["endpoint"]
    assert ep_spec["method"] == "GET"
    assert ep_spec["path"] == "/cirvel/api/v1/strm/duplicates"
    assert ep_spec["auth"]["header"] == "X-Plex-Token"
    assert ep_spec["auth"]["non_admin_status"] == 401
    assert ep_spec["auth"]["non_admin_error"] == "admin_required"
    assert fixture["media_types"] == ["movie", "show"]
    assert fixture["limits"] == {"default": 500, "min": 1, "max": 500}
    assert {"default_movie", "paged_show", "invalid"} <= set(fixture["queries"].keys())

    ep = PlexServerEndpoint("MainPlex", "http://cirvel:32400", "ADMIN_TOK")
    resps = fixture["responses"]

    # 1. empty 响应
    def _empty_handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        assert method == "GET" and path == ep_spec["path"]
        assert headers["X-Plex-Token"] == "ADMIN_TOK"
        assert query == {"media_type": "movie", "after_id": "0", "limit": "500"}
        return 200, resps["empty"]

    api_empty, ad_empty = make_test_plex_api(_empty_handler, include_headers=True)
    assert api_empty.fetch_strm_duplicates(ep, media_type="movie") == []
    assert len(ad_empty.calls) == 1

    # 2. movie_page 游标分页：含空 items 但 next_after_id 非空中间页、去重与异常 Part 过滤
    movie_tail = {
        "media_type": "movie",
        "items": [
            # 与第一页重复的 (1, 1001) -> 应去重
            resps["movie_page"]["items"][0],
            # 异常本地路径（空、虚拟库、.strm 结尾）-> 应被过滤
            {
                "section_id": 1,
                "rating_key": 1601,
                "title": "BadLocal",
                "show_title": None,
                "year": 2024,
                "season": None,
                "episode": None,
                "grandparent_rating_key": None,
                "guids": [],
                "show_guids": [],
                "local_parts": [
                    {"media_id": 7001, "part_id": 8001, "file": "", "size": 100},
                    {"media_id": 7002, "part_id": 8002, "file": "/cirvel/vlib/1/x.mkv", "size": 100},
                    {"media_id": 7003, "part_id": 8003, "file": "/media/movies/fake.strm", "size": 100},
                ],
                "strm_parts": [{"media_id": 7004, "part_id": 8004}],
            },
            # 缺 STRM Part -> 应被过滤
            {
                "section_id": 1,
                "rating_key": 1602,
                "title": "NoStrm",
                "show_title": None,
                "year": 2024,
                "season": None,
                "episode": None,
                "grandparent_rating_key": None,
                "guids": [],
                "show_guids": [],
                "local_parts": [{"media_id": 7005, "part_id": 8005, "file": "/media/movies/ok.mkv", "size": 100}],
                "strm_parts": [],
            },
            # 正常第二部电影
            {
                "section_id": 1,
                "rating_key": 1603,
                "title": "第二部",
                "show_title": None,
                "year": 2025,
                "season": None,
                "episode": None,
                "grandparent_rating_key": None,
                "guids": ["TMDB://200001", "local://ignored"],
                "show_guids": [],
                "local_parts": [
                    {"media_id": 7010, "part_id": 8010, "file": "/media/movies/Two/two.mkv", "size": 1024}
                ],
                "strm_parts": [{"media_id": 7011, "part_id": 8011}],
            },
        ],
        "next_after_id": None,
    }

    def _paged_movie_handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        assert path == ep_spec["path"] and query["media_type"] == "movie"
        aid = query["after_id"]
        if aid == "0":
            return 200, resps["movie_page"]
        if aid == "1001":
            return 200, {"media_type": "movie", "items": [], "next_after_id": 1500}
        if aid == "1500":
            return 200, movie_tail
        raise AssertionError(f"意外游标：{aid}")

    api_m, ad_m = make_test_plex_api(_paged_movie_handler, include_headers=True)
    movies = api_m.fetch_strm_duplicates(ep, media_type="movie", limit=200)
    assert [c["query"]["after_id"] for c in ad_m.calls] == ["0", "1001", "1500"]
    assert [m.rating_key for m in movies] == ["1001", "1603"]
    assert movies[0].section_id == "1" and movies[0].section_type == "movie"
    assert movies[0].guids == ("imdb://tt0816692", "tmdb://157336") and movies[0].show_guids == ()
    assert [(p.part_id, p.media_id, p.is_strm, p.part_file, p.size, p.media_part_count) for p in movies[0].parts] == [
        (9001, 5001, False, "/media/movies/潮汐之间 (2024)/潮汐之间.mkv", 4831838208, 1),
        (9002, 5002, True, "", None, 1),
    ]
    assert movies[1].guids == ("tmdb://200001",)

    # 3. show_page：校验权威 show_guids、季集与父剧 rating_key
    api_s, _ = make_test_plex_api(lambda *a: (200, resps["show_page"]), include_headers=True)
    shows = api_s.fetch_strm_duplicates(ep, media_type="show")
    assert len(shows) == 1
    sh = shows[0]
    assert sh.section_id == "2" and sh.rating_key == "2005" and sh.grandparent_rating_key == "2000"
    assert sh.section_type == "show" and sh.show_title == "风声之外" and sh.season == 1 and sh.episode == 1
    assert sh.guids == ("tmdb://900101",)
    assert sh.show_guids == ("imdb://tt1234567", "tmdb://1396", "tvdb://81189")
    assert [p.part_id for p in sh.parts if not p.is_strm] == [9101]
    assert [p.part_id for p in sh.parts if p.is_strm] == [9102]
    assert all(p.part_file == "" and p.plex_dir == "" and p.size is None for p in sh.parts if p.is_strm)

    # 4. 非递增 / 非正整数游标防御跳出，避免死循环
    for bad_next in (1001, 500, 0, -1, True, "2000"):
        def _loop_handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any, bn=bad_next):
            if query["after_id"] == "0":
                return 200, resps["movie_page"]
            return 200, {"media_type": "movie", "items": [], "next_after_id": bn}

        api_loop, ad_loop = make_test_plex_api(_loop_handler, include_headers=True)
        got = api_loop.fetch_strm_duplicates(ep, media_type="movie")
        assert [m.rating_key for m in got] == ["1001"] and len(ad_loop.calls) == 2

    # 5. 错误响应：401 / 403 / 404（旧版 Cirvel vs 原生 Plex）/ 503 / 504 / 400
    api_401, _ = make_test_plex_api(lambda *a: (401, {"error": "admin_required", "message": "denied"}), include_headers=True)
    with pytest.raises(PlexClientError) as exc_401:
        api_401.fetch_strm_duplicates(ep, media_type="movie")
    assert exc_401.value.status_code == 401 and exc_401.value.attention_code == "admin_required"
    assert "MoviePilot" in str(exc_401.value) and "管理员令牌" in str(exc_401.value)

    for code_401 in ("admin_unverified", "plex_config_unreadable"):
        assert code_401 in fixture["errors"]["401"]
        api_401_other, _ = make_test_plex_api(lambda *a, c=code_401: (401, {"error": c}), include_headers=True)
        with pytest.raises(PlexClientError) as exc_other:
            api_401_other.fetch_strm_duplicates(ep, media_type="movie")
        assert exc_other.value.status_code == 401 and exc_other.value.attention_code is None

    for code_403 in fixture["errors"]["403"]:
        api_403, _ = make_test_plex_api(lambda *a, c=code_403: (403, {"error": c}), include_headers=True)
        with pytest.raises(PlexClientError) as exc_403:
            api_403.fetch_strm_duplicates(ep, media_type="movie")
        assert exc_403.value.status_code == 403 and exc_403.value.attention_code == code_403

    def _old_cirvel(method, host, path, headers, query, body):
        if path == "/cirvel/health":
            return 200, {"ok": True}
        return 404, {"error": "not_found"}

    api_old, _ = make_test_plex_api(_old_cirvel, include_headers=True)
    with pytest.raises(PlexClientError) as exc_old:
        api_old.fetch_strm_duplicates(ep, media_type="movie")
    assert exc_old.value.status_code == 404 and exc_old.value.attention_code == "unsupported_server"
    assert exc_old.value.error_code == "cirvel_outdated" and "升级" in str(exc_old.value)

    api_native, _ = make_test_plex_api(lambda *a: (404, {}), include_headers=True)
    with pytest.raises(PlexClientError) as exc_native:
        api_native.fetch_strm_duplicates(ep, media_type="movie")
    assert exc_native.value.status_code == 404 and exc_native.value.attention_code == "unsupported_server"
    assert exc_native.value.error_code == "native_plex" and "原生 Plex" in str(exc_native.value)

    for code_503 in fixture["errors"]["503"]["codes"]:
        api_503, _ = make_test_plex_api(lambda *a, c=code_503: (503, {"error": c}), include_headers=True)
        with pytest.raises(PlexClientError) as exc_503:
            api_503.fetch_strm_duplicates(ep, media_type="movie")
        assert exc_503.value.status_code == 503 and exc_503.value.attention_code is None
        if code_503 == "snapshot_building":
            assert str(exc_503.value) == "Cirvel 正在建立媒体库快照，请稍后重试"

    for code_504 in fixture["errors"]["504"]:
        api_504, _ = make_test_plex_api(lambda *a, c=code_504: (504, {"error": c}), include_headers=True)
        with pytest.raises(PlexClientError) as exc_504:
            api_504.fetch_strm_duplicates(ep, media_type="movie")
        assert exc_504.value.status_code == 504 and exc_504.value.attention_code is None


def test_point_lookups_native_fixture_and_rating_key_normalization() -> None:
    """对照真实脱敏 PMS 样本 plex-duplicate-native.json 校验编号归一化、分库点查与多 Part 计数。"""
    assert normalize_plex_rating_key("11") == "11"
    assert normalize_plex_rating_key("/library/metadata/11") == "11"
    assert normalize_plex_rating_key("/library/metadata/29/children") == "29"
    assert normalize_plex_rating_key("/library/metadata/29/children/") == "29"
    assert normalize_plex_rating_key("") is None
    assert normalize_plex_rating_key("/library/sections/1") is None

    native = json.loads(DUP_NATIVE_FIXTURE_PATH.read_text(encoding="utf-8"))
    movie_p1 = native["1"]
    movie_multi_part = {
        "MediaContainer": {
            "size": 1,
            "totalSize": 1,
            "offset": 0,
            "Metadata": [
                {
                    "ratingKey": "12",
                    "type": "movie",
                    "librarySectionID": 5,
                    "year": 2026,
                    "title": "DemoTwo",
                    "Media": [
                        {
                            "id": 90,
                            "Part": [
                                {"id": 91, "size": 1000, "file": "/library/local/DemoTwo/cd1.mp4"},
                                {"id": 92, "size": 1000, "file": "/library/local/DemoTwo/cd2.mp4"},
                            ],
                        },
                        {"id": 95, "Part": [{"id": 96, "size": 84, "file": "/library/cloud/DemoTwo/DemoTwo.strm"}]},
                    ],
                }
            ],
        }
    }
    ep_p1 = {
        "MediaContainer": {**native["4"]["MediaContainer"], "totalSize": 1},
    }

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/all":
            assert query.get("includeGuids") == "1"
            assert "duplicate" not in query
            if query.get("id"):
                ids = set(str(query["id"]).split(","))
                if query.get("type") == "1":
                    meta = []
                    if "11" in ids:
                        meta.extend(movie_p1["MediaContainer"]["Metadata"])
                    if "12" in ids:
                        meta.extend(movie_multi_part["MediaContainer"]["Metadata"])
                    return 200, {"MediaContainer": {"totalSize": len(meta), "Metadata": meta}}
                if query.get("type") == "4" and "31" in ids:
                    return 200, ep_p1
                if query.get("type") == "2" and "29" in ids:
                    return 200, {
                        "MediaContainer": {
                            "totalSize": 1,
                            "Metadata": [
                                {
                                    "ratingKey": "29",
                                    "type": "show",
                                    "librarySectionID": 6,
                                    "year": 2026,
                                    "title": "Series",
                                    "Guid": [{"id": "tmdb://83867"}],
                                }
                            ],
                        }
                    }
        if path == "/library/sections/5/all" and query.get("id") == "11,404":
            return 200, movie_p1
        if path == "/library/sections/6/all" and query.get("show.id") == "29":
            return 200, ep_p1
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, adapter = make_test_plex_api(
        handler,
        include_headers=True,
        ms_oper_factory=lambda: SimpleNamespace(
            exists=lambda **kw: SimpleNamespace(item_id="/library/metadata/29/children", library="8801")
        ),
    )
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")

    # fetch_items_by_keys 兼容按库点查与 /library/all 跨库批读，省略已销毁条目（零 GET /library/metadata/）
    by_sec_keys = api.fetch_items_by_keys(ep, "5", "movie", ["/library/metadata/11", "404"])
    assert list(by_sec_keys.keys()) == ["11"]
    by_all_movies = api.fetch_items_by_keys(ep, None, "movie", ["/library/metadata/11", "12", "404"])
    assert list(by_all_movies.keys()) == ["11", "12"]
    assert by_all_movies["11"].section_id == "5" and by_all_movies["11"].year == 2026
    assert [(p.part_id, p.media_id, p.is_strm, p.media_part_count) for p in by_all_movies["11"].parts] == [
        (7, 7, False, 1),
        (16, 16, True, 1),
    ]
    assert [(p.part_id, p.media_part_count) for p in by_all_movies["12"].parts if not p.is_strm] == [(91, 2), (92, 2)]
    by_all_eps = api.fetch_items_by_keys(ep, None, "show", ["31", "404"])
    assert list(by_all_eps.keys()) == ["31"] and by_all_eps["31"].section_id == "6"
    by_all_shows = api.fetch_shows_by_keys(ep, ["/library/metadata/29/children", "999999"])
    assert list(by_all_shows.keys()) == ["29"]
    assert by_all_shows["29"].section_id == "6" and by_all_shows["29"].guids == ("tmdb://83867",)
    assert not any(c["method"] == "GET" and c["path"].startswith("/library/metadata/") for c in adapter.calls)

    # find_work_items 对被虚拟库覆写 library=8801 的缓存剧经 /library/all?type=2 定位真实库 6，不访问 8801
    srv = PlexServerStatus(
        name="MainPlex",
        host="http://plex:32400",
        server_id="s1",
        libraries=[PlexLibraryInfo(id="6", title="TV", type="show", locations=["/library/local"])],
    )
    found_show_eps = api.find_work_items(ep, srv, media_type="show", title="Series", section_ids=["6"])
    assert [e.rating_key for e in found_show_eps] == ["31"] and found_show_eps[0].show_guids == ("tmdb://83867",)
    assert any(c["path"] == "/library/sections/6/all" and c["query"].get("show.id") == "29" for c in adapter.calls)
    assert not any("/library/sections/8801" in c["path"] for c in adapter.calls)


def test_virtual_libraries_excluded_and_guid_matching_contracts() -> None:
    """discover_servers 与 fetch_libraries 均剔除 Cirvel 虚拟库；外部编号严控共享与同源冲突。"""
    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/identity":
            return 200, {"MediaContainer": {"machineIdentifier": "mid-vlib"}}
        if path == "/library/sections":
            return 200, {
                "MediaContainer": {
                    "Directory": [
                        {"key": "1", "title": "本地电影", "type": "movie", "Location": [{"path": "/media/movies"}, {"path": "/cirvel/vlib/1"}]},
                        {"key": "8801", "title": "规则虚拟库", "type": "movie", "Location": [{"path": "/cirvel/vlib/8801"}]},
                        {"key": "8802", "title": "来源虚拟库", "type": "show", "Location": [{"path": "/cirvel/vlib/8802"}]},
                    ]
                }
            }
        raise AssertionError(f"意外请求：{method} {path}")

    fake_libs = [
        SimpleNamespace(key="1", title="本地电影", type="movie", locations=["/media/movies", "/cirvel/vlib/1"]),
        SimpleNamespace(key="8801", title="规则虚拟库", type="movie", locations=["/cirvel/vlib/8801"]),
        SimpleNamespace(key="8802", title="来源虚拟库", type="show", locations=["/cirvel/vlib/8802"]),
    ]
    fake_inst = SimpleNamespace(_plex=SimpleNamespace(machineIdentifier="mid-vlib"), _libraries=fake_libs)
    conf = MediaServerConf(name="MainPlex", type="plex", enabled=True, config={"host": "http://plex:32400", "token": "TOK"})
    svc = ServiceInfo(name="MainPlex", type="plex", instance=fake_inst, config=conf)
    helper = SimpleNamespace(get_configs=lambda: {"MainPlex": conf}, get_services=lambda type_filter=None: {"MainPlex": svc})

    api, adapter = make_test_plex_api(handler, include_headers=True, ms_helper_factory=lambda: helper)
    ok, statuses, endpoints = api.discover_servers(force_http=False)
    assert ok is True and adapter.calls == []
    assert [(lib.id, lib.locations) for lib in statuses[0].libraries] == [("1", ["/media/movies"])]

    http_libs = api.fetch_libraries(endpoints["MainPlex"])
    assert [(lib.id, lib.locations) for lib in http_libs] == [("1", ["/media/movies"])]

    # 宿主缓存全部为虚拟库时不应退回 HTTP 重拉
    only_vlib_inst = SimpleNamespace(
        _plex=SimpleNamespace(machineIdentifier="mid-vlib"),
        _libraries=[SimpleNamespace(key="8801", title="规则虚拟库", type="movie", locations=["/cirvel/vlib/8801"])],
    )
    only_vlib_svc = ServiceInfo(name="MainPlex", type="plex", instance=only_vlib_inst, config=conf)
    only_vlib_helper = SimpleNamespace(
        get_configs=lambda: {"MainPlex": conf},
        get_services=lambda type_filter=None: {"MainPlex": only_vlib_svc},
    )
    api2, adapter2 = make_test_plex_api(handler, include_headers=True, ms_helper_factory=lambda: only_vlib_helper)
    ok2, statuses2, _ = api2.discover_servers(force_http=False)
    assert ok2 is True and statuses2[0].libraries == [] and adapter2.calls == []

    # 外部编号：共享规范编号、缺编号/异源不猜、同源冲突必拒（即使另一来源重合）
    assert guids_share_external_id(("TMDB://100",), ("tmdb://100", "imdb://tt1")) is True
    assert guids_share_external_id((), ("tmdb://100",)) is False
    assert guids_share_external_id(("imdb://tt1",), ("tmdb://100",)) is False
    assert guids_share_external_id(("local://1", "plex://movie/a"), ("local://1", "plex://movie/a")) is False
    assert guids_share_external_id(("tmdb://100", "tvdb://10005"), ("tmdb://100", "tvdb://10006")) is False
    assert guids_compatible((), ("tvdb://10005",)) is True
    assert guids_compatible(("imdb://tt1",), ("tvdb://10005",)) is True
    assert guids_compatible(("tvdb://10005",), ("tvdb://10006",)) is False
    assert guids_compatible(("tmdb://100", "tvdb://10005"), ("tmdb://100", "tvdb://10006")) is False


def test_find_work_items_raises_on_partial_or_total_library_error() -> None:
    """回归 D3：候选库请求抛 PlexClientError 且该库未命中时，不得静默伪装成空或残缺结果。"""
    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/1/all" and query.get("guid") == "tmdb://157336":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{
                "ratingKey": "10", "title": "Interstellar", "year": 2014,
                "Guid": [{"id": "tmdb://157336"}],
                "Media": [{"id": 1, "Part": [{"id": 100, "file": "/local/Interstellar.mkv"}]}],
            }]}}
        if path == "/library/sections/2/all":
            return 500, {"error": "internal"}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, _ = make_test_plex_api(handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None))
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    srv_two = PlexServerStatus(
        name="MainPlex",
        host="http://plex:32400",
        server_id="s1",
        libraries=[
            PlexLibraryInfo(id="1", title="Local", type="movie", locations=["/local"]),
            PlexLibraryInfo(id="2", title="STRM", type="movie", locations=["/strm"]),
        ],
    )
    with pytest.raises(PlexClientError):
        api.find_work_items(ep, srv_two, media_type="movie", title="Interstellar", year=2014, media_source="themoviedb", media_id="157336")

    srv_one_err = PlexServerStatus(
        name="MainPlex",
        host="http://plex:32400",
        server_id="s1",
        libraries=[PlexLibraryInfo(id="2", title="STRM", type="movie", locations=["/strm"])],
    )
    with pytest.raises(PlexClientError):
        api.find_work_items(ep, srv_one_err, media_type="movie", title="Interstellar", year=2014)


def test_fetch_show_episodes_pagination_over_500_and_art_path_guard() -> None:
    """单剧分集支持 >500 集有界翻页（<=500 仅 1 次请求，硬上限 20 页），fetch_art_bytes 严控合法图片前缀。"""
    total_eps = 1150

    def _make_ep(idx: int) -> dict[str, Any]:
        return {
            "ratingKey": str(10000 + idx),
            "grandparentRatingKey": "777",
            "title": f"Ep {idx}",
            "grandparentTitle": "LongAnime",
            "parentIndex": 1,
            "index": idx,
            "Media": [{"id": 20000 + idx, "Part": [{"id": 30000 + idx, "file": f"/tv/LongAnime/S01E{idx:04d}.mkv", "size": 100}]}],
        }

    def paged_handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        assert path == "/library/sections/2/all"
        assert query["type"] == "4" and query["show.id"] == "777" and query["season.index"] == "1"
        start = int(query["X-Plex-Container-Start"])
        size = int(query["X-Plex-Container-Size"])
        assert size == 500
        batch = [_make_ep(i) for i in range(start + 1, min(total_eps, start + size) + 1)]
        return 200, {"MediaContainer": {"totalSize": total_eps, "Metadata": batch}}

    api, adapter = make_test_plex_api(paged_handler, include_headers=True)
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")
    eps = api.fetch_show_episodes(ep, "2", "777", season=1, show_guids=("tmdb://37854",))
    assert len(eps) == total_eps
    assert [c["query"]["X-Plex-Container-Start"] for c in adapter.calls] == ["0", "500", "1000"]
    assert eps[0].episode == 1 and eps[-1].episode == total_eps and eps[-1].show_guids == ("tmdb://37854",)

    # <= 500 集仅请求 1 次
    def single_handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        batch = [_make_ep(i) for i in range(1, 501)]
        return 200, {"MediaContainer": {"totalSize": 500, "Metadata": batch}}

    api_one, ad_one = make_test_plex_api(single_handler, include_headers=True)
    assert len(api_one.fetch_show_episodes(ep, "2", "777", season=1)) == 500
    assert len(ad_one.calls) == 1

    # 异常服务端永远返回满页时按 max_pages=20 硬上限停住
    def runaway_handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        start = int(query["X-Plex-Container-Start"])
        batch = [_make_ep(i) for i in range(start + 1, start + 501)]
        return 200, {"MediaContainer": {"totalSize": 999999, "Metadata": batch}}

    api_cap, ad_cap = make_test_plex_api(runaway_handler, include_headers=True)
    assert len(api_cap.fetch_show_episodes(ep, "2", "777")) == 10000
    assert len(ad_cap.calls) == 20

    # fetch_art_bytes 仅允许受控 /photo/:/transcode?url=/library/metadata/... 与直连 /library/metadata/...
    art_api, art_ad = make_test_plex_api(lambda *a: (200, b"\x89PNG\r\n\x1a\nOK"), include_headers=True)
    for bad_path in (
        "",
        "http://evil.example/art.jpg",
        "//evil.example/library/metadata/1/art/99",
        "/status/sessions",
        "/:/prefs",
        "/library/metadata/1/children",
        "/library/metadata/0/thumb/1",
        "/library/metadata/abc/thumb/1",
        "/library/metadata/1/art/../children",
        "/library/metadata/1/art/%2e%2e/children",
        "/library/metadata/1/thumb/99?url=http://127.0.0.1:8080/secret",
        "/photo/:/transcode",
        "/photo/:/transcode?width=320",
        "/photo/:/transcode?width=320&url=http%3A%2F%2F127.0.0.1%3A8080%2Fsecret",
        "/photo/:/transcode?width=320&url=%2F%2Fevil.example%2Fa.jpg",
        "/photo/:/transcode?width=320&url=%2Flibrary%2Fmetadata%2F1%2Fart%2F%252e%252e%2Fchildren",
        "/photo/:/transcode?width=320&url=%2F%3A%2Fprefs",
        "/photo/:/transcode?url=%2Flibrary%2Fmetadata%2F1%2Fthumb&url=%2Fstatus%2Fsessions",
        "/photo/:/transcodeEvil",
        "/library/metadata/1/thumb/99\r\nX-Injected: 1",
    ):
        assert art_api.fetch_art_bytes(ep, bad_path) is None
    assert art_ad.calls == []

    for ok_path in (
        "/photo/:/transcode?width=320&url=%2Flibrary%2Fmetadata%2F1%2Fthumb%2F99",
        "/library/metadata/1/art/99",
        "/library/metadata/123/thumb/456",
        "/library/metadata/123/poster",
        "/library/metadata/123/banner?t=1",
    ):
        assert art_api.fetch_art_bytes(ep, ok_path) == b"\x89PNG\r\n\x1a\nOK"
    assert len(art_ad.calls) == 5

    over_api, _ = make_test_plex_api(lambda *a: (200, b"A" * (2 * 1024 * 1024 + 1)), include_headers=True)
    assert over_api.fetch_art_bytes(ep, "/library/metadata/1/poster") is None


def test_plex_api_collections_search_user_rating_and_strict_errors() -> None:
    """校验 fetch_section_collections 排除智能合集、search_section_works、userRating/Collection 批读与 strict_errors/空季防短路。"""
    ep = PlexServerEndpoint("MainPlex", "http://plex:32400", "TOK")

    def handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/1/collections":
            return 200, {
                "MediaContainer": {
                    "Metadata": [
                        {"title": "4K 珍藏", "smart": "0"},
                        {"title": "经典必留"},
                        {"title": "4K 珍藏", "smart": False},
                        {"title": "智能高分", "smart": "1"},
                        {"title": "智能近期", "smart": 1},
                        {"title": "智能推荐", "smart": True},
                    ]
                }
            }
        if path == "/library/sections/1/all" and query.get("title") == "星际":
            return 200, {
                "MediaContainer": {
                    "totalSize": 2,
                    "Metadata": [
                        {
                            "ratingKey": "10", "title": "星际穿越", "year": 2014, "Guid": [{"id": "tmdb://157336"}],
                            "Media": [{"id": 1, "Part": [{"id": 1, "file": "/movies/a.mkv"}]}],
                        },
                        {
                            "ratingKey": "11", "title": "星际纯STRM", "year": 2015, "Guid": [{"id": "tmdb://157337"}],
                            "Media": [{"id": 2, "Part": [{"id": 2, "file": "/strm/b.strm"}]}],
                        },
                    ],
                }
            }
        if path == "/library/all" and query.get("type") == "2":
            assert "Collection" not in str(query.get("excludeElements") or "")
            return 200, {
                "MediaContainer": {
                    "totalSize": 1,
                    "Metadata": [
                        {
                            "ratingKey": "500", "librarySectionID": "2", "title": "绝命毒师", "year": 2008,
                            "Guid": [{"id": "tmdb://1396"}], "userRating": 10.0,
                            "Collection": [{"tag": "神剧合集"}],
                        }
                    ],
                }
            }
        if path == "/library/sections/2/all":
            return 500, {"error": "boom"}
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api, adapter = make_test_plex_api(
        handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None)
    )
    assert api.fetch_section_collections(ep, "1") == ["4K 珍藏", "经典必留"]

    hits = api.search_section_works(ep, "1", "movie", "星际", limit=20)
    assert [(h.rating_key, h.has_local_part) for h in hits] == [("10", True), ("11", False)]

    shows = api.fetch_shows_by_keys(ep, ["500"], include_collections=True)
    assert shows["500"].user_rating == 10.0 and shows["500"].collections == ("神剧合集",)

    srv = PlexServerStatus(
        name="MainPlex", host="http://plex:32400", server_id="s1",
        libraries=[
            PlexLibraryInfo(id="2", title="Shows A", type="show", locations=["/s1"]),
            PlexLibraryInfo(id="3", title="Shows B", type="show", locations=["/s2"]),
        ],
        libraries_synced_at=1.0,
    )
    adapter.calls.clear()
    with pytest.raises(PlexClientError):
        api.find_work_items(
            ep, srv, media_type="show", title="绝命毒师", guids=["tmdb://1396", "tvdb://81189"],
            season=1, strict_errors=True,
        )
    assert len(adapter.calls) == 1, "strict_errors=True 首错立即中止，不再继续后续 guid 或标题查询"

    # M3：guid 命中一个缺目标季的空季剧条目时不得提前短路，继续按 title 命中另一个存有第 1 季的同剧条目
    def split_season_handler(method: str, host: str, path: str, headers: dict, query: dict, body: Any):
        if path == "/library/sections/2/all" and query.get("guid") == "tmdb://1396":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "601", "title": "绝命毒师", "Guid": [{"id": "tmdb://1396"}]}]}}
        if path == "/library/sections/2/all" and query.get("show.id") == "601":
            return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}
        if path == "/library/sections/2/all" and query.get("title") == "绝命毒师":
            return 200, {"MediaContainer": {"totalSize": 1, "Metadata": [{"ratingKey": "602", "title": "绝命毒师", "Guid": []}]}}
        if path == "/library/sections/2/all" and query.get("show.id") == "602":
            return 200, {
                "MediaContainer": {
                    "totalSize": 1,
                    "Metadata": [{
                        "ratingKey": "6021", "grandparentRatingKey": "602", "parentIndex": 1, "index": 3,
                        "Media": [{"id": 1, "Part": [{"id": 1, "file": "/s1/S01E03.mkv"}]}],
                    }],
                }
            }
        return 200, {"MediaContainer": {"totalSize": 0, "Metadata": []}}

    api_split, _ = make_test_plex_api(
        split_season_handler, include_headers=True, ms_oper_factory=lambda: SimpleNamespace(exists=lambda **kw: None)
    )
    srv_one = PlexServerStatus(
        name="MainPlex", host="http://plex:32400", server_id="s1",
        libraries=[PlexLibraryInfo(id="2", title="Shows A", type="show", locations=["/s1"])],
        libraries_synced_at=1.0,
    )
    found_eps = api_split.find_work_items(
        ep, srv_one, media_type="show", title="绝命毒师", guids=["tmdb://1396"], season=1, strict_errors=True
    )
    assert len(found_eps) == 1 and found_eps[0].rating_key == "6021"
