"""
Cirvel 插件后端源码格式卫生守门单测：
- 断言 plugins.v3/cirvel/*.py 每行长度 <= 120 字符（仅豁免不可折行的长 URL 字面量或纯链接注释）；
- 断言 token 级别不存在分号（;）拼多条语句。
"""

from __future__ import annotations

import ast
import re
import tokenize
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[3] / "plugins.v3" / "cirvel"
MAX_LINE_LENGTH = 120
_URL_RE = re.compile(r"https?://\S+")


def _is_exempt_url_line(line: str, line_tokens: list[tokenize.TokenInfo]) -> bool:
    """仅豁免包含不可折行长 URL 字符串字面量或纯链接注释的行。"""
    stripped = line.strip()
    if stripped.startswith("#"):
        without_urls = _URL_RE.sub("", stripped).strip("# \t")
        return bool(_URL_RE.search(stripped)) and len(without_urls) <= 40
    for tok in line_tokens:
        if tok.type == tokenize.STRING and _URL_RE.search(tok.string):
            inner = tok.string.strip("\"'")
            if " " not in inner and len(inner) >= 60:
                return True
    return False


def test_plugin_backend_line_width_and_no_semicolon_statements() -> None:
    """守门：plugins.v3/cirvel/*.py 行宽 <= 120 且零分号拼行。"""
    py_files = sorted(PLUGIN_DIR.glob("*.py"))
    assert py_files, "未找到 plugins.v3/cirvel/*.py"

    overlong: list[str] = []
    semicolons: list[str] = []

    for py_file in py_files:
        raw_text = py_file.read_text(encoding="utf-8")
        ast.parse(raw_text, filename=py_file.name)

        tokens_by_line: dict[int, list[tokenize.TokenInfo]] = {}
        with py_file.open("rb") as fh:
            for tok in tokenize.tokenize(fh.readline):
                if tok.type == tokenize.OP and tok.string == ";":
                    semicolons.append(f"{py_file.name}:{tok.start[0]}:{tok.start[1]}")
                tokens_by_line.setdefault(tok.start[0], []).append(tok)

        for lineno, line in enumerate(raw_text.splitlines(), start=1):
            if len(line) > MAX_LINE_LENGTH and not _is_exempt_url_line(line, tokens_by_line.get(lineno, [])):
                overlong.append(f"{py_file.name}:{lineno} ({len(line)} chars): {line[:100]}...")

    assert not semicolons, "发现禁止的分号拼多条语句：\n" + "\n".join(semicolons)
    assert not overlong, f"发现超过 {MAX_LINE_LENGTH} 字符的行：\n" + "\n".join(overlong)
