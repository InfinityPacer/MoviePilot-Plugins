"""验证面向 V3 的版本校验在本地 push、PR 和 Release 三个入口保持一致。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
CHECKER = REPO_ROOT / ".github/scripts/check_plugin_versions.py"
PRE_PUSH = REPO_ROOT / ".githooks/pre-push"
PR_WORKFLOW = REPO_ROOT / ".github/workflows/plugin-gate.yml"
RELEASE_WORKFLOW = REPO_ROOT / ".github/workflows/release.yml"
TEST_RUNNER = REPO_ROOT / "tests/run.py"


def _write_fixture(
        repo: Path,
        *,
        old_version: str = "1.2.3",
        package_version: str = "1.3",
        source_version: str = "1.3",
        legacy_v3: bool = False,
        history: dict | None = None,
) -> None:
    """构造最小 V3 插件仓，隔离验证 checker 与 Hook 的退出码。"""
    plugin_dir = repo / "plugins.v3/example"
    plugin_dir.mkdir(parents=True)
    (repo / "package.v2.json").write_text(
        json.dumps(
            {
                "Example": {
                    "name": "示例",
                    "version": old_version,
                    "v3": legacy_v3,
                }
            }
        ),
        encoding="utf-8",
    )
    (repo / "package.v3.json").write_text(
        json.dumps(
            {
                "Example": {
                    "name": "示例",
                    "version": package_version,
                    "system_version": ">=3.0.0",
                    "history": (
                        history
                        if history is not None
                        else {f"v{package_version}": "适配 MoviePilot V3 发布契约"}
                    ),
                    "release": True,
                }
            }
        ),
        encoding="utf-8",
    )
    (plugin_dir / "__init__.py").write_text(
        "class Example:\n"
        f'    plugin_version = "{source_version}"\n',
        encoding="utf-8",
    )
    checker_target = repo / ".github/scripts/check_plugin_versions.py"
    checker_target.parent.mkdir(parents=True)
    shutil.copy2(CHECKER, checker_target)


def _run_checker(repo: Path, package_file: Path | str = "package.v3.json") -> subprocess.CompletedProcess[str]:
    """从指定目录运行 checker，便于覆盖 cwd 与 package 路径组合。"""
    return subprocess.run(
        ["python3", str(CHECKER), str(package_file)],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )


def _write_legacy_fixture(
        repo: Path,
        *,
        generation: str = "v2",
        package_version: str = "1.2",
        source_version: str = "1.2",
        v3: bool | None = None,
) -> Path:
    """构造一个可切换 V3 兼容位的旧代发布条目。"""
    package_name = "package.v2.json" if generation == "v2" else "package.json"
    source_base = "plugins.v2" if generation == "v2" else "plugins"
    metadata = {"version": package_version, "release": True}
    if v3 is not None:
        metadata["v3"] = v3
    package_path = repo / package_name
    package_path.write_text(json.dumps({"Example": metadata}), encoding="utf-8")
    plugin_dir = repo / source_base / "example"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "__init__.py").write_text(
        "class Example:\n"
        f'    plugin_version = "{source_version}"\n',
        encoding="utf-8",
    )
    return package_path


def test_checker_rejects_mismatched_versions(tmp_path: Path) -> None:
    """V3 package 与源码版本不一致时必须失败。"""
    _write_fixture(tmp_path, package_version="1.3", source_version="1.4")

    result = _run_checker(tmp_path)

    assert result.returncode == 1
    assert "版本不一致" in result.stdout


def test_checker_resolves_plugin_dir_relative_to_package_file(tmp_path: Path) -> None:
    """从其他 cwd 调用时，插件目录应相对 package 文件定位。"""
    repo = tmp_path / "repo"
    _write_fixture(repo)

    result = _run_checker(tmp_path, repo / "package.v3.json")

    assert result.returncode == 0, result.stdout + result.stderr


def test_checker_reports_missing_v3_plugin_dir(tmp_path: Path) -> None:
    """V3 索引插件缺少源码目录时应失败，避免发布项被静默跳过。"""
    _write_fixture(tmp_path)
    shutil.rmtree(tmp_path / "plugins.v3/example")

    result = _run_checker(tmp_path)

    assert result.returncode == 1
    assert "缺少插件目录" in result.stdout
    assert "plugins.v3/example" in result.stdout


def test_checker_reads_class_level_plugin_version_only(tmp_path: Path) -> None:
    """只接受类级 plugin_version，避免函数内局部变量被误识别。"""
    _write_fixture(tmp_path)
    (tmp_path / "plugins.v3/example/__init__.py").write_text(
        "def helper():\n"
        "    plugin_version = '1.3'\n"
        "    return plugin_version\n",
        encoding="utf-8",
    )

    result = _run_checker(tmp_path)

    assert result.returncode == 1
    assert "类级 plugin_version" in result.stdout


def test_checker_accepts_annotated_class_level_plugin_version(tmp_path: Path) -> None:
    """类级注解赋值的 plugin_version 也是有效声明。"""
    _write_fixture(tmp_path)
    (tmp_path / "plugins.v3/example/__init__.py").write_text(
        "class Example:\n"
        "    plugin_version: str = '1.3'\n",
        encoding="utf-8",
    )

    result = _run_checker(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr


def test_checker_accepts_minor_version_increase() -> None:
    """V3 沿用主版本并提升小版本时通过。"""
    result = _run_checker(REPO_ROOT)

    assert result.returncode == 0, result.stdout


def test_checker_validates_compatible_legacy_release(tmp_path: Path) -> None:
    """未声明 v3=false 的旧实现仍可发布，版本不一致必须失败。"""
    package_path = _write_legacy_fixture(tmp_path, source_version="1.3")

    result = _run_checker(tmp_path, package_path)

    assert result.returncode == 1
    assert "版本不一致" in result.stdout


def test_checker_validates_default_release_opted_into_v2(tmp_path: Path) -> None:
    """默认索引只有显式兼容 V2/V3 后才属于 V3 发布门禁。"""
    package_path = _write_legacy_fixture(
        tmp_path,
        generation="v1",
        source_version="1.3",
    )
    metadata = json.loads(package_path.read_text(encoding="utf-8"))
    metadata["Example"]["v2"] = True
    package_path.write_text(json.dumps(metadata), encoding="utf-8")

    result = _run_checker(tmp_path, package_path)

    assert result.returncode == 1
    assert "版本不一致" in result.stdout


def test_checker_skips_default_release_without_v2_or_v3_opt_in(tmp_path: Path) -> None:
    """普通 V1 条目不能仅因未声明 v3=false 就进入 V3 发布门禁。"""
    package_path = _write_legacy_fixture(
        tmp_path,
        generation="v1",
        source_version="9.9",
    )

    result = _run_checker(tmp_path, package_path)

    assert result.returncode == 0, result.stdout + result.stderr


def test_checker_skips_legacy_release_blocked_on_v3(tmp_path: Path) -> None:
    """v3=false 的旧实现只保留历史索引，不再参与 V3 发布门禁。"""
    package_path = _write_legacy_fixture(tmp_path, source_version="9.9", v3=False)

    result = _run_checker(tmp_path, package_path)

    assert result.returncode == 0, result.stdout + result.stderr


def test_default_index_plugins_all_have_a_v2_compatibility_path() -> None:
    """每个默认索引条目都必须有 V2 专用实现或显式声明 v2=true。"""
    default_package = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8"))
    v2_package = json.loads((REPO_ROOT / "package.v2.json").read_text(encoding="utf-8"))

    missing = sorted(
        plugin_id
        for plugin_id, metadata in default_package.items()
        if metadata.get("v2") is not True and plugin_id not in v2_package
    )

    assert missing == []


def test_checker_does_not_reapply_migration_version_rules(tmp_path: Path) -> None:
    """V3 独立发布后不再用旧代版本约束后续版本演进。"""
    _write_fixture(tmp_path, old_version="1.2.3", package_version="2.0", source_version="2.0")

    result = _run_checker(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr


def test_checker_requires_legacy_v3_block(tmp_path: Path) -> None:
    """存在专用 V3 副本时旧索引必须阻止回退加载。"""
    _write_fixture(tmp_path, legacy_v3=True)

    result = _run_checker(tmp_path)

    assert result.returncode == 1
    assert "必须声明 v3=false" in result.stdout


def test_checker_accepts_new_v3_only_plugin_without_legacy_entry(tmp_path: Path) -> None:
    """没有旧代同名实现的新 V3 插件无需伪造兼容条目。"""
    _write_fixture(tmp_path)
    (tmp_path / "package.v2.json").unlink()

    result = _run_checker(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr


def test_checker_accepts_default_index_as_v3_legacy_source(tmp_path: Path) -> None:
    """旧实现仍在默认 plugins 目录时，V3 检查应读取 package.json。"""
    _write_fixture(tmp_path)
    (tmp_path / "package.v2.json").write_text("{}", encoding="utf-8")
    (tmp_path / "package.json").write_text(
        json.dumps(
            {
                "Example": {
                    "version": "1.2.3",
                    "v2": True,
                    "v3": False,
                }
            }
        ),
        encoding="utf-8",
    )

    result = _run_checker(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr


def test_checker_accepts_current_only_history(tmp_path: Path) -> None:
    """V3 history 只保留当前版本时不成为发布门禁阻塞。"""
    _write_fixture(
        tmp_path,
        history={"v1.3": "当前版本"},
    )

    result = _run_checker(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr


def test_checker_accepts_history_with_prior_versions(tmp_path: Path) -> None:
    """V3 history 保留之前版本时仍可通过发布门禁。"""
    _write_fixture(
        tmp_path,
        history={"v1.3": "当前版本", "v1.2.3": "旧记录"},
    )

    result = _run_checker(tmp_path)

    assert result.returncode == 0, result.stdout + result.stderr


def test_pre_push_propagates_version_gate_failure(tmp_path: Path) -> None:
    """pre-push 必须传播 checker 非零状态。"""
    _write_fixture(tmp_path, package_version="1.3", source_version="1.4")
    hook_target = tmp_path / ".githooks/pre-push"
    hook_target.parent.mkdir(parents=True)
    shutil.copy2(PRE_PUSH, hook_target)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)

    result = subprocess.run(
        ["sh", ".githooks/pre-push"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 1
    assert "插件版本门禁失败" in result.stdout


def test_pre_push_accepts_matching_versions(tmp_path: Path) -> None:
    """V3 元数据与源码一致时 pre-push 应允许上传。"""
    _write_fixture(tmp_path)
    hook_target = tmp_path / ".githooks/pre-push"
    hook_target.parent.mkdir(parents=True)
    shutil.copy2(PRE_PUSH, hook_target)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)

    result = subprocess.run(
        ["sh", ".githooks/pre-push"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "插件版本门禁通过" in result.stdout


def test_pr_workflow_runs_v3_gates_for_every_main_pull_request() -> None:
    """Required Check 必须覆盖 V3 版本与真实测试，且不得使用 paths 过滤。"""
    workflow = PR_WORKFLOW.read_text(encoding="utf-8")

    assert "pull_request:" in workflow
    assert "branches:" in workflow
    assert "- main" in workflow
    assert "paths:" not in workflow
    assert "name: Plugin release gate" in workflow
    assert "python .github/scripts/check_plugin_versions.py package.json package.v2.json package.v3.json" in workflow
    assert "name: Plugin test gate" in workflow
    assert "ref: v3" in workflow
    assert "python tests/run.py" in workflow


def test_full_test_runner_includes_v3_and_compatible_v2_tests() -> None:
    """全量入口执行 CI、V3 专用实现和动态筛选的兼容 v2 实现。"""
    runner = TEST_RUNNER.read_text(encoding="utf-8")

    assert 'for generation in ("ci", "v3", "v2"):' in runner
    assert "compatible_v2_test_targets" in runner


def _git_commit_all(repo: Path, message: str) -> None:
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-q",
            "-m",
            message,
        ],
        cwd=repo,
        check=True,
    )


def test_checker_rejects_plugin_dir_changes_without_version_bump_after_release_tag(tmp_path: Path) -> None:
    """相对已存在的 <Plugin>_v<ver> tag 修改插件目录（含前端产物）但未递增版本号时必须失败，递增后放行。"""
    _write_fixture(tmp_path, package_version="0.1.1", source_version="0.1.1")
    dist_entry = tmp_path / "plugins.v3/example/frontend/dist/assets/remoteEntry.js"
    dist_entry.parent.mkdir(parents=True)
    dist_entry.write_text("console.log('v1')\n", encoding="utf-8")

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    _git_commit_all(tmp_path, "feat(example): release 0.1.1")
    subprocess.run(["git", "tag", "Example_v0.1.1"], cwd=tmp_path, check=True)

    # 与 tag 完全一致时通过。
    assert _run_checker(tmp_path).returncode == 0

    # 修改前端产物或后端文件但未递增版本号时必须被门禁拦截。
    dist_entry.write_text("console.log('v2-unbumped')\n", encoding="utf-8")
    _git_commit_all(tmp_path, "fix(example): patch dist without bumping")
    unbumped = _run_checker(tmp_path)
    assert unbumped.returncode == 1
    assert "Example_v0.1.1" in unbumped.stdout
    assert "必须递增 version 与 plugin_version" in unbumped.stdout

    # 同步递增 package.v3.json 与 __init__.py 版本号后通过。
    pkg = json.loads((tmp_path / "package.v3.json").read_text(encoding="utf-8"))
    pkg["Example"]["version"] = "0.1.2"
    pkg["Example"]["history"]["v0.1.2"] = "修复并升版"
    (tmp_path / "package.v3.json").write_text(json.dumps(pkg), encoding="utf-8")
    (tmp_path / "plugins.v3/example/__init__.py").write_text(
        'class Example:\n    plugin_version = "0.1.2"\n',
        encoding="utf-8",
    )
    _git_commit_all(tmp_path, "chore(example): bump to 0.1.2")
    bumped = _run_checker(tmp_path)
    assert bumped.returncode == 0, bumped.stdout + bumped.stderr


def test_release_workflow_forbids_overwriting_existing_tags() -> None:
    """发布工作流必须监听插件目录变更并严禁静默删除重打已发布 tag。"""
    workflow = RELEASE_WORKFLOW.read_text(encoding="utf-8")

    assert "'plugins.v3/**'" in workflow
    assert "gh release delete" not in workflow
    assert "git push origin :refs/tags/" not in workflow
    assert "Refusing to overwrite existing release/tag" in workflow


def test_checker_enforces_tag_immutability_across_v2_blocked_on_v3_and_isolates_nested_non_git_dir(
        tmp_path: Path,
) -> None:
    """跨代同名插件（v2 声明 v3=false, release=true）同样拦截已发 tag 未升版修改；嵌套非 Git 子目录不向上逃逸。"""
    _write_fixture(tmp_path, old_version="0.1.1", package_version="0.2.0", source_version="0.2.0")
    v2_pkg = json.loads((tmp_path / "package.v2.json").read_text(encoding="utf-8"))
    v2_pkg["Example"]["release"] = True
    (tmp_path / "package.v2.json").write_text(json.dumps(v2_pkg), encoding="utf-8")
    v2_dir = tmp_path / "plugins.v2/example"
    v2_dir.mkdir(parents=True)
    (v2_dir / "__init__.py").write_text('class Example:\n    plugin_version = "0.1.1"\n', encoding="utf-8")

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    _git_commit_all(tmp_path, "feat(example): release v2 0.1.1 and v3 0.2.0")
    subprocess.run(["git", "tag", "Example_v0.1.1"], cwd=tmp_path, check=True)
    subprocess.run(["git", "tag", "Example_v0.2.0"], cwd=tmp_path, check=True)

    # 嵌套在该 Git 仓库下的非 Git 临时子目录不应逃逸读取父仓库 tag。
    nested_non_git = tmp_path / "nested_sandbox"
    _write_fixture(nested_non_git, package_version="0.2.0", source_version="0.2.0")
    assert _run_checker(nested_non_git).returncode == 0
    shutil.rmtree(nested_non_git)

    # 修改 v2 目录未升版时必须被 package.v2.json 校验拦截，且不影响 v3。
    (v2_dir / "helper.py").write_text("X = 1\n", encoding="utf-8")
    _git_commit_all(tmp_path, "fix(example-v2): touch v2 without bump")
    assert _run_checker(tmp_path, "package.v3.json").returncode == 0
    v2_unbumped = _run_checker(tmp_path, "package.v2.json")
    assert v2_unbumped.returncode == 1
    assert "Example_v0.1.1" in v2_unbumped.stdout

    # 递增 v2 版本后通过。
    v2_pkg["Example"]["version"] = "0.1.2"
    (tmp_path / "package.v2.json").write_text(json.dumps(v2_pkg), encoding="utf-8")
    (v2_dir / "__init__.py").write_text('class Example:\n    plugin_version = "0.1.2"\n', encoding="utf-8")
    _git_commit_all(tmp_path, "chore(example-v2): bump to 0.1.2")
    assert _run_checker(tmp_path, "package.v2.json").returncode == 0


